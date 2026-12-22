#!/usr/bin/env python3
"""Shared runtime for Ring ingress and dog-walk automation.

The deployed entry points are ``ring-event-listener.py`` and
``dog-walk-automation.py``. This compatibility module holds their shared
implementation while the two LaunchAgents keep provider ingress separate from
dog-walk policy.

Do not run this shared module directly; use one of the two role-specific entry
points.
"""

import asyncio
import faulthandler
import importlib.util
import json
import os
import queue
import re
import signal
import socket
import stat
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path

# Enable faulthandler for SIGUSR1 — dumps all thread tracebacks to stderr
faulthandler.enable()
faulthandler.register(signal.SIGUSR1, all_threads=True)

# ---------------------------------------------------------------------------
# Stderr dedup/rate-limit guard
# ---------------------------------------------------------------------------
# Why: a broken FCM connection inside ring_doorbell/firebase_messaging can enter
# a tight exception loop that writes the same traceback to stderr thousands of
# times per second. On 2026-04-14 this filled 703GB before the disk was full.
# Mitigation: wrap stderr so consecutive duplicate lines collapse into a count,
# and bytes/sec is capped. After a sustained spam window, force-exit so launchd
# restarts us (KeepAlive=true) with the logfile rotated by the wrapper.

_STDERR_MAX_BPS = 64 * 1024        # 64KB/sec sustained
_STDERR_SPAM_WINDOW_SEC = 60       # window for spam detection
_STDERR_SPAM_EXIT_BYTES = 16 * 1024 * 1024  # 16MB in 60s → self-exit
_STDERR_DEDUP_FLUSH_SEC = 5        # flush summary for suppressed lines every 5s


class _DedupStderr:
    """Stderr wrapper that dedupes consecutive identical lines and rate-limits bytes.

    Installed over FD 2 via os.dup2 so library code (including asyncio's default
    exception handler) is also throttled. Forces process exit if stderr spam
    exceeds _STDERR_SPAM_EXIT_BYTES inside _STDERR_SPAM_WINDOW_SEC — launchd
    will restart us fresh.
    """

    def __init__(self, real):
        self._real = real
        self._lock = threading.Lock()
        self._last_line = ""
        self._dup_count = 0
        self._last_flush = time.monotonic()
        self._window_bytes = 0
        self._window_start = time.monotonic()

    def _emit(self, data: str) -> None:
        try:
            self._real.write(data)
            self._real.flush()
        except Exception:
            pass

    def _flush_dup(self) -> None:
        if self._dup_count > 1:
            self._emit(f"[stderr-dedup] suppressed {self._dup_count - 1} "
                       f"duplicate lines\n")
        self._dup_count = 0
        self._last_flush = time.monotonic()

    def write(self, data):
        if not data:
            return 0
        if isinstance(data, bytes):
            try:
                data = data.decode("utf-8", errors="replace")
            except Exception:
                data = repr(data)
        with self._lock:
            now = time.monotonic()
            # Spam window accounting → self-exit on sustained runaway
            if now - self._window_start > _STDERR_SPAM_WINDOW_SEC:
                self._window_start = now
                self._window_bytes = 0
            self._window_bytes += len(data)
            if self._window_bytes > _STDERR_SPAM_EXIT_BYTES:
                self._emit(
                    f"[stderr-dedup] FATAL: stderr spam {self._window_bytes}B "
                    f"in {_STDERR_SPAM_WINDOW_SEC}s — forcing exit so launchd "
                    f"restarts us\n"
                )
                os._exit(1)

            # Rate-limit: if a burst exceeds the sustained cap, drop silently
            if self._window_bytes > _STDERR_MAX_BPS * _STDERR_SPAM_WINDOW_SEC:
                return len(data)

            for line in data.splitlines(keepends=True):
                if line == self._last_line:
                    self._dup_count += 1
                    # Flush a running count every few seconds so log isn't silent
                    if now - self._last_flush > _STDERR_DEDUP_FLUSH_SEC:
                        self._flush_dup()
                        self._emit(line)
                        self._last_line = line
                        self._dup_count = 1
                else:
                    if self._dup_count > 1:
                        self._flush_dup()
                    self._emit(line)
                    self._last_line = line
                    self._dup_count = 1
        return len(data)

    def flush(self):
        with self._lock:
            if self._dup_count > 1:
                self._flush_dup()
            try:
                self._real.flush()
            except Exception:
                pass

    def fileno(self):
        return self._real.fileno()

    def isatty(self):
        try:
            return self._real.isatty()
        except Exception:
            return False


def _install_stderr_guard() -> None:
    """Route FD 2 through a pipe into a dedup/rate-limit pump thread.

    dup2 onto FD 2 guarantees even C-extension writes (os.write(2, ...)) are
    caught — Python-level sys.stderr reassignment alone wouldn't cover them.
    """
    real_stderr_fd = os.dup(2)
    real_stderr = os.fdopen(real_stderr_fd, "w", buffering=1, encoding="utf-8",
                            errors="replace")
    dedup = _DedupStderr(real_stderr)

    r_fd, w_fd = os.pipe()
    os.dup2(w_fd, 2)
    os.close(w_fd)
    # Keep sys.stderr pointing at the same FD (now the pipe write end)
    sys.stderr = os.fdopen(2, "w", buffering=1, encoding="utf-8",
                           errors="replace", closefd=False)

    def pump():
        with os.fdopen(r_fd, "rb", buffering=0) as reader:
            buf = b""
            while True:
                chunk = reader.read(4096)
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    dedup.write(line.decode("utf-8", errors="replace") + "\n")
                if len(buf) > 65536:
                    # oversized line without newline — flush what we have
                    dedup.write(buf.decode("utf-8", errors="replace"))
                    buf = b""

    t = threading.Thread(target=pump, name="stderr-dedup-pump", daemon=True)
    t.start()


if __name__ == "__main__":
    _install_stderr_guard()

# Use venv packages (Ring doorbell library for FCM push events)
VENV_SITE = Path.home() / ".openclaw/ring/venv/lib"
for p in VENV_SITE.glob("python*/site-packages"):
    sys.path.insert(0, str(p))

import aiohttp
from ring_doorbell import Auth, Ring, RingEvent, RingEventListener
from ring_doorbell.listen.listenerconfig import RingEventListenerConfig


_FCM_BASE64_COMPAT_MARKER = "_openclaw_webpush_base64_padding_compat"
_FCM_BASE64_VALUE_RE = re.compile(r"^[A-Za-z0-9_+/-]+={0,2}$")


def _pad_fcm_webpush_base64(value: str) -> str:
    """Extract and normalize the first encoded Web Push header parameter."""

    if not isinstance(value, str) or not value or len(value) > 4096:
        raise ValueError("invalid FCM Web Push base64 value")
    encoded_value = value.partition(";")[0].strip()
    if _FCM_BASE64_VALUE_RE.fullmatch(encoded_value) is None:
        raise ValueError("invalid FCM Web Push base64 value")
    unpadded = encoded_value.rstrip("=")
    if len(unpadded) % 4 == 1:
        raise ValueError("invalid FCM Web Push base64 length")
    return unpadded + ("=" * (-len(unpadded) % 4))


def _install_fcm_base64_compat() -> bool:
    """Teach firebase-messaging 0.4.x to accept unpadded Web Push keys.

    Ring forwards the ``crypto-key`` and ``salt`` header values as received.
    firebase-messaging 0.4.5 passes their full parameter tails directly to
    Python's strict decoder and also omits required base64 padding. Keep the
    upstream decryption path intact and normalize only the first encoded value
    from those two public header inputs before it runs.
    """

    from firebase_messaging import FcmPushClient

    if getattr(FcmPushClient, _FCM_BASE64_COMPAT_MARKER, False):
        return False
    original_decrypt = getattr(FcmPushClient, "_decrypt_raw_data", None)
    if not callable(original_decrypt):
        raise RuntimeError("FCM client does not expose its Web Push decoder")

    def decrypt_with_padded_headers(
        credentials: dict[str, dict[str, str]],
        crypto_key_str: str,
        salt_str: str,
        raw_data: bytes,
    ) -> bytes:
        return original_decrypt(
            credentials,
            _pad_fcm_webpush_base64(crypto_key_str),
            _pad_fcm_webpush_base64(salt_str),
            raw_data,
        )

    FcmPushClient._decrypt_raw_data = staticmethod(decrypt_with_padded_headers)
    setattr(FcmPushClient, _FCM_BASE64_COMPAT_MARKER, True)
    return True

# Config
CONFIG_DIR = Path.home() / ".config" / "ring"
TOKEN_FILE = CONFIG_DIR / "token-cache.json"
FCM_CREDS_FILE = Path.home() / ".openclaw/dog-walk/fcm-credentials.json"
HOME_EVENTCTL = os.environ.get(
    "HOME_EVENTCTL", str(Path.home() / ".openclaw/bin/home-eventctl")
).strip() or str(Path.home() / ".openclaw/bin/home-eventctl")
HOME_EVENTS_RING_ENABLED = os.environ.get("HOME_EVENTS_RING_ENABLED", "0") == "1"
RING_HOME_EVENT_STATUS = Path(
    os.environ.get(
        "HOME_EVENTS_RING_STATUS",
        str(Path.home() / ".openclaw/home-events/state/ring-producer.json"),
    )
)

OPENCLAW_CLI = "/opt/homebrew/bin/openclaw"
OPENCLAW_NODE_BIN = "/Users/dbochman/.local/share/openclaw/runtimes/node-v24.22.1-darwin-arm64/bin"
IMESSAGE_SEND_TIMEOUT_SECONDS = 20
DING_SEND_TIMEOUT_SECONDS = 45
IMESSAGE_MAX_RECEIPT_BYTES = 64 * 1024
IMSG_MAX_MESSAGE_BYTES = 4096
_dylan_chat_id = os.environ.get("DYLAN_CHAT_ID", "").strip()
DYLAN_IMESSAGE_TARGET = os.environ.get("OPENCLAW_DYLAN_IMESSAGE_TARGET", "").strip()
if not DYLAN_IMESSAGE_TARGET and _dylan_chat_id.isdigit():
    DYLAN_IMESSAGE_TARGET = f"chat_id:{_dylan_chat_id}"
USER_AGENT = "OpenClaw/1.0"

# Ring provider IDs are used only to bind events to safe local aliases. They
# must never appear in logs or normalized home-event fields.
RING_EVENT_DEVICES = {
    684794187: {"site": "crosstown", "entity_alias": "front_door"},
    697442349: {"site": "cabin", "entity_alias": "front_door"},
    760125217: {"site": "cabin", "entity_alias": "driveway"},
}
DOORBELL_LOCATIONS = {
    doorbot_id: binding["site"]
    for doorbot_id, binding in RING_EVENT_DEVICES.items()
    if binding["entity_alias"] == "front_door"
}


def _ring_inventory_has_unbound_devices(devices) -> bool:
    """Fail closed when any current FCM-capable video device is unbound."""
    try:
        # The FCM listener covers stickup cameras as well as doorbells.
        video_devices = devices.video_devices
    except AttributeError:
        # Compatibility with older SDK collections that predate video_devices.
        try:
            video_devices = [
                *devices.doorbots,
                *devices.authorized_doorbots,
                *getattr(devices, "stickup_cams", ()),
            ]
        except Exception:
            return True
    except Exception:
        return True

    try:
        if callable(video_devices):
            video_devices = video_devices()
        inventory = tuple(video_devices)
    except Exception:
        return True
    if not inventory:
        return True

    provider_ids = set()
    for device in inventory:
        try:
            provider_id = device.id
        except Exception:
            return True
        if (
            not isinstance(provider_id, int)
            or isinstance(provider_id, bool)
            or provider_id <= 0
        ):
            return True
        provider_ids.add(provider_id)
    return not provider_ids.issubset(RING_EVENT_DEVICES)


OPENCLAW_BIN = str(Path.home() / ".openclaw/bin")
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "bin"))

STATE_FILE = Path.home() / ".openclaw/dog-walk/state.json"
HISTORY_DIR = Path.home() / ".openclaw/dog-walk/history"
ROUTES_DIR = Path.home() / ".openclaw/dog-walk/routes"

# State file serialization lock
_state_lock = threading.Lock()
# Serialize changes to each historical walk record.
_route_locks_guard = threading.Lock()
_route_locks: dict[str, threading.RLock] = {}

# Main event loop reference — set in main(), used by on_event() for thread-safe bridging
_main_loop: asyncio.AbstractEventLoop | None = None

# Dedup: track recent Ring provider/device event identities. Keep them longer
# than the reconciliation window so a quiet device cannot be recovered twice.
_recent_events: dict[str, float] = {}
_DEDUP_WINDOW = 20 * 60

# The FCM callback and asyncio event loop only perform a nonblocking memory
# enqueue. A dedicated daemon thread owns all home-event subprocess I/O.
_RING_HOME_EVENT_QUEUE_MAX = 256
_RING_HOME_EVENT_PUBLISH_TIMEOUT = 10
_RING_HOME_EVENT_PUBLISH_ATTEMPTS = 2
_RING_BACKFILL_AFTER_SECONDS = 60
_RING_BACKFILL_MAX_SECONDS = 15 * 60
_RING_RECONCILE_INTERVAL_SECONDS = 5 * 60
_RING_RECONCILE_HISTORY_LIMIT = 20
_RING_STATUS_COMPONENTS = frozenset({"delivery", "bindings", "ingress"})
_RING_STATUS_HEALTHS = frozenset({"unknown", "ok", "degraded"})
_RING_STATUS_RETRY_INITIAL_SECONDS = 5.0
_RING_STATUS_RETRY_MAX_SECONDS = 5 * 60.0


class _RingHomeEventPublisher:
    """Nonblocking Ring-to-home-events handoff with safe operational counters."""

    def __init__(
        self,
        command: str,
        *,
        runner=None,
        status_path: Path | None = None,
    ) -> None:
        self._command = command
        self._runner = runner or subprocess.run
        self._status_path = status_path or RING_HOME_EVENT_STATUS
        self._queue: queue.Queue[dict] = queue.Queue(
            maxsize=_RING_HOME_EVENT_QUEUE_MAX
        )
        self._thread: threading.Thread | None = None
        self._start_lock = threading.Lock()
        self._counter_lock = threading.Lock()
        self._dirty = threading.Event()
        self._generation = 0
        self._component_health = {
            "delivery": "unknown",
            "bindings": "unknown",
            "ingress": "unknown",
        }
        self._binding_reconciliation_pending = False
        self._status_loaded = False
        self._status_retry_delay = _RING_STATUS_RETRY_INITIAL_SECONDS
        self._status_retry_not_before = 0.0
        self._status_persist_failure_logged = False
        self._counters = {
            "accepted": 0,
            "published": 0,
            "failed": 0,
            "dropped": 0,
            "quarantined": 0,
        }

    def start(self) -> None:
        """Start the single publisher worker once."""
        with self._start_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            try:
                self._load_status()
            except Exception:
                self._record_health(
                    component="delivery",
                    health="degraded",
                )
                self._log_result("status_load_failure")
            self._thread = threading.Thread(
                target=self._run,
                name="ring-home-event-publisher",
                daemon=True,
            )
            self._thread.start()

    def submit(self, payload: dict) -> bool:
        """Accept one event without blocking the callback/event-loop path."""
        try:
            self._queue.put_nowait(payload)
        except queue.Full:
            self._increment("dropped")
            return False
        self._increment("accepted")
        return True

    def quarantine_unknown_device(self) -> None:
        """Count an event whose provider device has no safe local binding."""
        self._increment("quarantined")

    def reconcile_device_bindings(self, *, has_unbound_devices: bool) -> None:
        """Record whether the current Ring inventory is completely bound.

        Provider identities remain outside the persisted status. A clean
        inventory clears only the active binding issue; cumulative quarantine
        history remains untouched.
        """
        if not isinstance(has_unbound_devices, bool):
            raise TypeError("has_unbound_devices must be a bool")
        self._record_health(
            component="bindings",
            health="degraded" if has_unbound_devices else "ok",
        )

    def record_ingress_health(self, *, healthy: bool) -> None:
        """Track whether Ring events are arriving through live FCM."""

        if not isinstance(healthy, bool):
            raise TypeError("healthy must be a bool")
        self._record_health(
            component="ingress",
            health="ok" if healthy else "degraded",
        )

    def counters(self) -> dict[str, int]:
        with self._counter_lock:
            return dict(self._counters)

    def _health_locked(self) -> str:
        if (
            self._binding_reconciliation_pending
            or "degraded" in self._component_health.values()
        ):
            return "degraded"
        return "ok"

    def _record_health(self, *, component: str, health: str) -> None:
        if component not in _RING_STATUS_COMPONENTS:
            raise ValueError("invalid_ring_status_component")
        if health not in _RING_STATUS_HEALTHS - {"unknown"}:
            raise ValueError("invalid_ring_status_health")
        with self._counter_lock:
            self._component_health[component] = health
            if component == "bindings":
                self._binding_reconciliation_pending = False
            self._generation += 1
            self._dirty.set()

    def _increment(self, name: str) -> None:
        with self._counter_lock:
            self._counters[name] += 1
            self._generation += 1
            if name in {"failed", "dropped"}:
                self._component_health["delivery"] = "degraded"
            elif name == "published":
                self._component_health["delivery"] = "ok"
            elif name == "quarantined":
                self._component_health["bindings"] = "degraded"
                self._binding_reconciliation_pending = False
            self._dirty.set()

    def _load_status(self) -> None:
        if self._status_loaded:
            return
        self._status_loaded = True
        path = self._status_path
        if not path.exists() and not path.is_symlink():
            return
        metadata = path.lstat()
        if (
            path.is_symlink()
            or not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_size <= 0
            or metadata.st_size > 16 * 1024
        ):
            raise ValueError("unsafe_ring_status")
        value = json.loads(path.read_text(encoding="utf-8"))
        if (
            not isinstance(value, dict)
            or set(value) != {
                "schema_version",
                "updated_at",
                "health",
                "counters",
            }
            or value.get("schema_version") != 1
            or value.get("health") not in {"ok", "degraded"}
            or not isinstance(value.get("updated_at"), str)
            or not isinstance(value.get("counters"), dict)
            or set(value["counters"]) != set(self._counters)
            or any(
                not isinstance(counter, int)
                or isinstance(counter, bool)
                or counter < 0
                or counter > 10**12
                for counter in value["counters"].values()
            )
        ):
            raise ValueError("invalid_ring_status")
        updated_at = datetime.fromisoformat(
            value["updated_at"].replace("Z", "+00:00")
        )
        if updated_at.tzinfo is None:
            raise ValueError("invalid_ring_status_time")

        components = {
            "delivery": "unknown",
            "bindings": "unknown",
            "ingress": "unknown",
        }
        counters = value["counters"]
        if value["health"] == "degraded":
            if counters["failed"] or counters["dropped"]:
                components["delivery"] = "degraded"
            elif counters["quarantined"]:
                # Cumulative v1 counters cannot prove whether the binding
                # fault is still active. Keep aggregate health degraded until
                # startup reconciles the current video inventory.
                self._binding_reconciliation_pending = True
            else:
                # A valid degraded v1 status with no diagnostic counter has an
                # unknown active cause. Keep it degraded until a good publish.
                components["delivery"] = "degraded"

        with self._counter_lock:
            for name, counter in value["counters"].items():
                self._counters[name] += counter
            self._component_health = dict(components)

    def _persist_status(self) -> None:
        path = self._status_path
        directory = path.parent
        directory_metadata = directory.lstat()
        if (
            directory.is_symlink()
            or not stat.S_ISDIR(directory_metadata.st_mode)
            or directory_metadata.st_uid != os.getuid()
            or stat.S_IMODE(directory_metadata.st_mode) != 0o700
        ):
            raise ValueError("unsafe_ring_status_directory")
        if path.exists() or path.is_symlink():
            metadata = path.lstat()
            if (
                path.is_symlink()
                or not stat.S_ISREG(metadata.st_mode)
                or metadata.st_uid != os.getuid()
                or stat.S_IMODE(metadata.st_mode) != 0o600
            ):
                raise ValueError("unsafe_ring_status")
        with self._counter_lock:
            generation = self._generation
            counters = dict(self._counters)
            health = self._health_locked()
        value = {
            "schema_version": 1,
            "updated_at": datetime.now(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z"),
            "health": health,
            "counters": counters,
        }
        encoded = (
            json.dumps(value, separators=(",", ":"), sort_keys=True) + "\n"
        ).encode("utf-8")
        temporary = directory / f".{path.name}.{uuid.uuid4().hex}.tmp"
        descriptor = -1
        try:
            descriptor = os.open(
                temporary,
                os.O_WRONLY
                | os.O_CREAT
                | os.O_EXCL
                | getattr(os, "O_NOFOLLOW", 0),
                0o600,
            )
            os.fchmod(descriptor, 0o600)
            view = memoryview(encoded)
            while view:
                written = os.write(descriptor, view)
                view = view[written:]
            os.fsync(descriptor)
            os.close(descriptor)
            descriptor = -1
            os.replace(temporary, path)
            directory_descriptor = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(directory_descriptor)
            finally:
                os.close(directory_descriptor)
            with self._counter_lock:
                if self._generation == generation:
                    self._dirty.clear()
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            temporary.unlink(missing_ok=True)

    def _persist_status_if_due(self, *, now: float | None = None) -> bool:
        """Persist dirty status with bounded retries and one log per outage."""
        if not self._dirty.is_set():
            self._status_retry_delay = _RING_STATUS_RETRY_INITIAL_SECONDS
            self._status_retry_not_before = 0.0
            self._status_persist_failure_logged = False
            return True

        current = time.monotonic() if now is None else now
        if current < self._status_retry_not_before:
            return False
        try:
            self._persist_status()
        except Exception:
            if not self._status_persist_failure_logged:
                self._log_result("status_persist_failure")
                self._status_persist_failure_logged = True
            self._status_retry_not_before = current + self._status_retry_delay
            self._status_retry_delay = min(
                self._status_retry_delay * 2,
                _RING_STATUS_RETRY_MAX_SECONDS,
            )
            return False

        self._status_retry_delay = _RING_STATUS_RETRY_INITIAL_SECONDS
        self._status_retry_not_before = 0.0
        self._status_persist_failure_logged = False
        return True

    def _log_result(self, result: str) -> None:
        counters = self.counters()
        try:
            log(
                "HOME EVENTS: ring publisher "
                f"result={result} accepted={counters['accepted']} "
                f"published={counters['published']} failed={counters['failed']} "
                f"dropped={counters['dropped']} "
                f"quarantined={counters['quarantined']}"
            )
        except Exception:
            # Logging must not terminate the publisher worker.
            pass

    def _publish(self, payload: dict) -> bool:
        try:
            completed = self._runner(
                [self._command, "enqueue", "--source", "ring"],
                input=json.dumps(
                    payload, separators=(",", ":"), sort_keys=True
                ) + "\n",
                text=True,
                capture_output=True,
                timeout=_RING_HOME_EVENT_PUBLISH_TIMEOUT,
                check=False,
            )
            return completed.returncode == 0
        except Exception:
            return False

    def _run(self) -> None:
        while True:
            try:
                payload = self._queue.get(timeout=5)
            except queue.Empty:
                if self._dirty.is_set():
                    self._persist_status_if_due()
                continue
            try:
                published = False
                for _attempt in range(_RING_HOME_EVENT_PUBLISH_ATTEMPTS):
                    if self._publish(payload):
                        published = True
                        break
                if published:
                    self._increment("published")
                    self._log_result("success")
                else:
                    self._increment("failed")
                    self._log_result("failure")
                self._persist_status_if_due()
            finally:
                self._queue.task_done()


_ring_home_event_publisher = _RingHomeEventPublisher(HOME_EVENTCTL)

# Return monitoring state
_return_poll_task: asyncio.Task | None = None
_return_monitor_active: bool = False
# Inbox directory for external processes (dog-walk-start) to request return monitoring.
_INBOX_DIR = Path.home() / ".openclaw/dog-walk/inbox"
_INBOX_POLL_INTERVAL = 5  # seconds
_INBOX_MAX_AGE = 7200  # 2 hours

# The independent Ring listener still publishes legacy hints. Accept and
# discard those datagrams without coupling either service to the other.
RING_AUTOMATION_SOCKET = Path(
    os.environ.get(
        "OPENCLAW_RING_AUTOMATION_SOCKET",
        str(Path.home() / ".openclaw/dog-walk/ring-automation.sock"),
    )
)
_RING_AUTOMATION_SIGNAL_MAX_BYTES = 512
_RING_AUTOMATION_SIGNAL_MAX_AGE_SECONDS = 90
_RING_AUTOMATION_SIGNAL_SITES = frozenset(DOORBELL_LOCATIONS.values())


def log(msg: str) -> None:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}\n"
    sys.stdout.write(line)
    sys.stdout.flush()


# ---------------------------------------------------------------------------
# State management
# ---------------------------------------------------------------------------

def _read_state() -> dict:
    try:
        if STATE_FILE.exists():
            return json.loads(STATE_FILE.read_text())
    except Exception as e:
        log(f"WARNING: Failed to read state file: {e}")
    return {}


def _write_state(state: dict, event_type: str = "state_update") -> None:
    # Drop retired collar metadata on the next real event. Leave history intact.
    for key in list(state):
        if key.startswith(("home_location", "skip_", "candidate_")):
            state.pop(key)
    state["event_type"] = event_type
    state["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)

    tmp_path = STATE_FILE.with_suffix(".tmp")
    data = json.dumps(state, indent=2)
    with open(tmp_path, "w") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(str(tmp_path), str(STATE_FILE))

    HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    history_file = HISTORY_DIR / f"{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.jsonl"
    with open(history_file, "a") as f:
        f.write(json.dumps(state) + "\n")
        f.flush()


def _update_state_dog_walk(
    location: str,
    event: str,
    people: int = 0,
    dogs: int = 0,
    return_signal: str | None = None,
    roomba_result: dict | None = None,
    walkers: list[str] | None = None,
) -> None:
    with _state_lock:
        state = _read_state()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        walk = state.get("dog_walk") or {}
        roombas = state.get("roombas") or {}
        loc_roombas = roombas.get(location) or {}

        if event == "departure":
            walk_id = _make_walk_id(location, now)
            walk = {
                "active": True,
                "walk_id": walk_id,
                "location": location,
                "origin_location": location,
                "departed_at": now,
                "returned_at": None,
                "people": people,
                "dogs": dogs,
                "walkers": None,
                "return_signal": None,
                "walk_duration_minutes": None,
                "distance_m": None,
                "point_count": 0,
            }
            route_summary = _init_walk_route(
                walk_id,
                origin_location=location,
                started_at=now,
            )
            walk["distance_m"] = route_summary["distance_m"]
            walk["point_count"] = route_summary["point_count"]
            # Tracking a walk does not imply that a cleaner was started.
            started = bool(roomba_result and roomba_result.get("success"))
            loc_roombas = {
                "status": "running" if started else "unknown",
                "started_at": now if started else None,
                "docked_at": None,
                "trigger": "dog_walk_departure",
            }
        elif event in ("dock", "dock_timeout"):
            walk["active"] = False
            walk.setdefault("origin_location", walk.get("location") or location)
            walk["returned_at"] = now
            walk["return_signal"] = return_signal
            departed_at = walk.get("departed_at")
            if departed_at:
                try:
                    departed = datetime.strptime(departed_at, "%Y-%m-%dT%H:%M:%SZ")
                    returned = datetime.strptime(now, "%Y-%m-%dT%H:%M:%SZ")
                    walk["walk_duration_minutes"] = round(
                        (returned - departed).total_seconds() / 60, 1
                    )
                except ValueError:
                    pass
            route_summary = _finalize_walk_route(
                walk_id=walk.get("walk_id"),
                origin_location=walk.get("origin_location") or location,
                started_at=walk.get("departed_at"),
                ended_at=now,
                return_signal=return_signal,
            )
            if route_summary:
                walk["distance_m"] = route_summary["distance_m"]
                walk["point_count"] = route_summary["point_count"]
            docked = bool(roomba_result and roomba_result.get("success"))
            loc_roombas["status"] = "docked" if docked else "unknown"
            loc_roombas["docked_at"] = now if docked else None
            if event == "dock_timeout":
                loc_roombas["trigger"] = "timeout_fallback"
        elif event == "walkers_detected":
            walk["walkers"] = walkers
        if roomba_result is not None:
            loc_roombas["last_command_result"] = roomba_result

        roombas[location] = loc_roombas
        state["dog_walk"] = walk
        state["roombas"] = roombas
        _write_state(state, event_type=event)
    log(f"STATE: dog_walk event={event} location={location}")


def _update_state_return_monitor(
    location: str, event: str, network_detail: dict | None = None
) -> None:
    with _state_lock:
        state = _read_state()
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        monitoring = state.get("return_monitoring") or {}

        if event == "start":
            monitoring = {
                "active": True,
                "location": location,
                "started_at": now,
                "polls": 0,
                "last_poll_at": None,
                "last_network_check": None,
            }
        elif event == "poll":
            monitoring["polls"] = monitoring.get("polls", 0) + 1
            monitoring["last_poll_at"] = now
            if network_detail:
                monitoring["last_network_check"] = network_detail
        elif event == "stop":
            monitoring["active"] = False

        state["return_monitoring"] = monitoring
        _write_state(state, event_type=f"return_{event}")


# ---------------------------------------------------------------------------
# Route persistence
# ---------------------------------------------------------------------------

def _make_walk_id(location: str, started_at: str) -> str:
    stamp = started_at.replace("-", "").replace(":", "")
    return f"{stamp}-{location}-{uuid.uuid4().hex[:8]}"


def _route_path(walk_id: str | None, origin_location: str | None, started_at: str | None) -> Path | None:
    if not walk_id or not origin_location or not started_at:
        return None
    return ROUTES_DIR / origin_location / started_at[:10] / f"{walk_id}.json"


def _route_lock(path: Path) -> threading.RLock:
    key = str(path.absolute())
    with _route_locks_guard:
        lock = _route_locks.get(key)
        if lock is None:
            lock = threading.RLock()
            _route_locks[key] = lock
        return lock


def _write_json_file(path: Path, data: dict) -> None:
    """Atomically replace one route file while holding its per-route lock."""
    with _route_lock(path):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = path.with_name(
            f".{path.name}.{os.getpid()}.{threading.get_ident()}.{uuid.uuid4().hex}.tmp"
        )
        try:
            with open(tmp_path, "w", encoding="utf-8") as f:
                f.write(json.dumps(data, indent=2))
                f.flush()
                os.fsync(f.fileno())
            os.replace(str(tmp_path), str(path))
            try:
                directory_fd = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
            except OSError:
                # Atomic replacement already completed; there is no safe rollback.
                pass
        finally:
            try:
                tmp_path.unlink()
            except OSError:
                pass


def _read_json_file(path: Path) -> dict | None:
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None


def _new_route(walk_id: str, origin_location: str, started_at: str) -> dict:
    return {
        "walk_id": walk_id,
        "origin_location": origin_location,
        "started_at": started_at,
        "ended_at": None,
        "return_signal": None,
        "distance_m": None,
        "point_count": 0,
        "end_location": None,
        "is_interhome_transit": False,
        "points": [],
    }


def _read_or_new_route(
    path: Path, walk_id: str, origin_location: str, started_at: str
) -> dict:
    existing = _read_json_file(path)
    if not isinstance(existing, dict):
        return _new_route(walk_id, origin_location, started_at)
    route = _new_route(walk_id, origin_location, started_at)
    route.update(existing)
    if not isinstance(route.get("points"), list):
        route["points"] = []
    return route


def _init_walk_route(
    walk_id: str,
    origin_location: str,
    started_at: str,
) -> dict:
    path = _route_path(walk_id, origin_location, started_at)
    if not path:
        return {"distance_m": None, "point_count": 0}

    with _route_lock(path):
        route = _read_or_new_route(path, walk_id, origin_location, started_at)
        _write_json_file(path, route)

    return {"distance_m": route["distance_m"], "point_count": route["point_count"]}


def _finalize_walk_route(
    walk_id: str | None,
    origin_location: str | None,
    started_at: str | None,
    ended_at: str,
    return_signal: str | None,
) -> dict | None:
    path = _route_path(walk_id, origin_location, started_at)
    if not path:
        return None

    with _route_lock(path):
        route = _read_or_new_route(path, walk_id, origin_location, started_at)
        route["ended_at"] = ended_at
        route["return_signal"] = return_signal
        _write_json_file(path, route)
    return {"distance_m": route["distance_m"], "point_count": route["point_count"]}


# ---------------------------------------------------------------------------
# Ring auth helpers
# ---------------------------------------------------------------------------

def load_ring_token() -> dict | None:
    if TOKEN_FILE.exists():
        try:
            return json.loads(TOKEN_FILE.read_text())
        except (json.JSONDecodeError, KeyError):
            pass
    return None


def save_ring_token(token_data: dict) -> None:
    TOKEN_FILE.write_text(json.dumps(token_data))
    TOKEN_FILE.chmod(0o600)


def load_fcm_credentials() -> dict | None:
    if FCM_CREDS_FILE.exists():
        try:
            return json.loads(FCM_CREDS_FILE.read_text())
        except (json.JSONDecodeError, KeyError):
            pass
    return None


def save_fcm_credentials(creds: dict) -> None:
    FCM_CREDS_FILE.parent.mkdir(parents=True, exist_ok=True)
    FCM_CREDS_FILE.write_text(json.dumps(creds))
    FCM_CREDS_FILE.chmod(0o600)
    log("FCM credentials updated")


# ---------------------------------------------------------------------------
# iMessage via imsg
# ---------------------------------------------------------------------------

def send_imessage(text: str, *, timeout: int = IMESSAGE_SEND_TIMEOUT_SECONDS) -> bool | None:
    """Return True for a validated receipt, False before send, None if uncertain."""
    if not DYLAN_IMESSAGE_TARGET:
        log("ERROR sending iMessage: protected Dylan chat target is unavailable")
        return False

    prefix = "chat_id:"
    chat_id = DYLAN_IMESSAGE_TARGET.removeprefix(prefix)
    if (
        not DYLAN_IMESSAGE_TARGET.startswith(prefix)
        or not 1 <= len(chat_id) <= 18
        or chat_id[0] == "0"
        or any(character < "0" or character > "9" for character in chat_id)
    ):
        log("ERROR sending iMessage: protected Dylan chat target is invalid")
        return False
    if (
        not isinstance(text, str)
        or not text
        or len(text.encode("utf-8")) > IMSG_MAX_MESSAGE_BYTES
        or any(ord(character) < 0x20 for character in text)
    ):
        log("ERROR sending iMessage: message contract is invalid")
        return False

    child_env = {
        "HOME": str(Path.home()),
        "PATH": f"{OPENCLAW_NODE_BIN}:/opt/homebrew/bin:/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
    }
    for key in ("OPENCLAW_GATEWAY_TOKEN", "OPENCLAW_GATEWAY_PASSWORD"):
        value = os.environ.get(key, "")
        if value:
            child_env[key] = value
    if not any(key in child_env for key in ("OPENCLAW_GATEWAY_TOKEN", "OPENCLAW_GATEWAY_PASSWORD")):
        log("ERROR sending iMessage: gateway authentication is unavailable")
        return False

    try:
        result = subprocess.run(
            [
                OPENCLAW_CLI,
                "message",
                "send",
                "--channel",
                "imessage",
                "--target",
                f"chat_id:{chat_id}",
                "--message",
                text,
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=child_env,
        )
    except subprocess.TimeoutExpired:
        log("WARNING: iMessage channel request timed out")
        return None
    except UnicodeError:
        log("WARNING: iMessage channel receipt is unreadable")
        return None
    except OSError:
        log("ERROR sending iMessage: channel command unavailable")
        return False

    if result.returncode != 0:
        log("WARNING: iMessage channel exited without confirmed success")
        return None
    # The CLI may emit diagnostics on stderr alongside a valid receipt.
    # Require exactly one JSON document on stdout, including pretty-printed JSON.
    try:
        if not result.stdout or len(result.stdout.encode("utf-8")) > IMESSAGE_MAX_RECEIPT_BYTES:
            raise ValueError
        payload = json.loads(result.stdout)
    except (ValueError, RecursionError):
        log("WARNING: iMessage channel receipt is invalid")
        return None
    expected_keys = {"action", "channel", "dryRun", "handledBy", "payload"}
    channel_payload = payload.get("payload") if isinstance(payload, dict) else None
    channel_result = (
        channel_payload.get("result") if isinstance(channel_payload, dict) else None
    )
    top_message_id = payload.get("messageId") if isinstance(payload, dict) else None
    nested_message_id = (
        channel_result.get("messageId") if isinstance(channel_result, dict) else None
    )
    message_id = top_message_id or nested_message_id
    via = channel_payload.get("via") if isinstance(channel_payload, dict) else None
    delivery_status = (
        channel_payload.get("deliveryStatus")
        if isinstance(channel_payload, dict)
        else None
    )
    transport_valid = via == "gateway" or (
        via == "direct" and delivery_status == "sent"
    )
    if (
        not isinstance(payload, dict)
        or not expected_keys.issubset(payload)
        or set(payload) - (expected_keys | {"messageId"})
        or payload.get("action") != "send"
        or payload.get("channel") != "imessage"
        or payload.get("dryRun") is not False
        or payload.get("handledBy") != "core"
        or not isinstance(channel_payload, dict)
        or channel_payload.get("channel") != "imessage"
        or channel_payload.get("to") != f"chat_id:{chat_id}"
        or not transport_valid
        or not isinstance(channel_result, dict)
        or not isinstance(message_id, str)
        or not 1 <= len(message_id) <= 128
        or any(ord(character) < 0x20 for character in message_id)
        or message_id == "unknown"
        or (
            top_message_id is not None
            and nested_message_id is not None
            and top_message_id != nested_message_id
        )
    ):
        log("WARNING: iMessage channel receipt is invalid")
        return None
    return True


# ---------------------------------------------------------------------------
# Roomba control
# ---------------------------------------------------------------------------

def run_roomba_command(location: str, action: str) -> dict:
    """Network observation and return tracking belong to this service."""
    if location not in ("cabin", "crosstown"):
        return {"success": False, "results": [], "skipped": "no_command"}
    env = os.environ.copy()
    env["PATH"] = f"{OPENCLAW_BIN}:{env.get('PATH', '')}"

    def run(command):
        return subprocess.run(command, capture_output=True, text=True, env=env,
                              timeout=90 if command[1] == "dock" else 45)

    try:
        from roomba_automation import RoombaController
    except ImportError:
        log("Roomba controller unavailable")
        return {"success": False, "results": [], "error": "controller_unavailable"}
    result = RoombaController(site=location, command_runner=run).walk(action)
    outcome = result.get("skipped") or result.get("error") or (
        "accepted" if result["success"] else "failed"
    )
    log(f"Roomba {action} for {location}: {outcome}")
    return result


def _check_roomba_dock_status(location: str) -> dict:
    """Check if roombas at a location are actually on the dock.

    Returns {"all_docked": bool, "robots": {name: {"docked": bool, "status": str}}}
    """
    env = os.environ.copy()
    env["PATH"] = f"{OPENCLAW_BIN}:{env.get('PATH', '')}"
    robots = {}

    if location == "crosstown":
        try:
            r = subprocess.run(
                ["crosstown-roomba", "status"],
                capture_output=True, timeout=30, env=env,
            )
            output = r.stdout.decode()
            # Parse multi-robot output — each robot separated by blank line
            for block in output.split("\n\n"):
                block = block.strip()
                if not block:
                    continue
                name = block.split(":")[0].strip() if ":" in block else "unknown"
                status_line = ""
                for line in block.split("\n"):
                    if "Status:" in line:
                        status_line = line.split("Status:")[1].strip()
                        break
                docked = "on dock" in status_line.lower() or "charging" in status_line.lower()
                robots[name] = {"docked": docked, "status": status_line}
        except Exception as e:
            log(f"DOCK VERIFY: Status check failed: {e}")
            return {"all_docked": False, "robots": {}, "error": str(e)}
    elif location == "cabin":
        for name in ("floomba", "philly"):
            try:
                r = subprocess.run(
                    ["roomba", "status", name],
                    capture_output=True, timeout=30, env=env,
                )
                output = r.stdout.decode()
                docked = "docking" in output.lower() or "dock" in output.lower()
                robots[name] = {"docked": docked, "status": output.strip()[:200]}
            except Exception as e:
                robots[name] = {"docked": False, "status": f"error: {e}"}

    all_docked = bool(robots) and all(r["docked"] for r in robots.values())
    return {"all_docked": all_docked, "robots": robots}


def _verify_dock_and_retry(location: str) -> None:
    """Background task: wait 3 minutes, check if roombas actually docked, retry if not.

    Runs in a daemon thread so it doesn't block the return monitor exit.
    """
    VERIFY_DELAY = 180  # 3 minutes
    MAX_RETRIES = 2

    time.sleep(VERIFY_DELAY)

    for attempt in range(MAX_RETRIES):
        status = _check_roomba_dock_status(location)
        if status.get("all_docked"):
            log(f"DOCK VERIFY: All roombas at {location} confirmed on dock")
            with _state_lock:
                state = _read_state()
                roombas = state.get("roombas", {})
                loc_roombas = roombas.get(location, {})
                loc_roombas["dock_verified"] = True
                roombas[location] = loc_roombas
                state["roombas"] = roombas
                _write_state(state, event_type="dock_verified")
            return

        not_docked = [
            f"{name} ({info['status']})"
            for name, info in status.get("robots", {}).items()
            if not info["docked"]
        ]
        log(f"DOCK VERIFY: Attempt {attempt + 1} — not docked: {', '.join(not_docked)}")

        # Retry dock
        retry_result = run_roomba_command(location, "dock")
        log(f"DOCK VERIFY: Retry dock result: {retry_result}")

        with _state_lock:
            state = _read_state()
            roombas = state.get("roombas", {})
            loc_roombas = roombas.get(location, {})
            loc_roombas["dock_verified"] = False
            loc_roombas["dock_retry_count"] = attempt + 1
            loc_roombas["last_command_result"] = retry_result
            roombas[location] = loc_roombas
            state["roombas"] = roombas
            _write_state(state, event_type="dock_retry")

        if attempt < MAX_RETRIES - 1:
            time.sleep(VERIFY_DELAY)

    # Final check after last retry
    time.sleep(VERIFY_DELAY)
    final_status = _check_roomba_dock_status(location)
    if final_status.get("all_docked"):
        log(f"DOCK VERIFY: All roombas at {location} confirmed on dock after retries")
        with _state_lock:
            state = _read_state()
            roombas = state.get("roombas", {})
            loc_roombas = roombas.get(location, {})
            loc_roombas["dock_verified"] = True
            roombas[location] = loc_roombas
            state["roombas"] = roombas
            _write_state(state, event_type="dock_verified")
    else:
        not_docked = [
            f"{name} ({info['status']})"
            for name, info in final_status.get("robots", {}).items()
            if not info["docked"]
        ]
        log(f"DOCK VERIFY: FAILED after {MAX_RETRIES} retries — still not docked: {', '.join(not_docked)}")
        send_imessage(f"\u26a0\ufe0f Roombas at {location} didn't dock after {MAX_RETRIES} retries: {', '.join(not_docked)}")


# ---------------------------------------------------------------------------
# Network presence (return monitoring only)
# ---------------------------------------------------------------------------

_NETWORK_OBSERVATION_MAX_AGE_SECONDS = 300
_TRACKED_RESIDENTS = frozenset({"dylan", "julia"})


def _parse_network_observation(raw: str, location: str) -> dict[str, dict]:
    observation = json.loads(raw)
    if not isinstance(observation, dict) or observation.get("error"):
        raise ValueError("observation is not a successful object")
    if observation.get("location") != location:
        raise ValueError("observation location mismatch")

    observed_at_raw = observation.get("timestamp")
    if not isinstance(observed_at_raw, str):
        raise ValueError("observation timestamp missing")
    observed_at = datetime.fromisoformat(observed_at_raw.replace("Z", "+00:00"))
    if observed_at.tzinfo is None:
        raise ValueError("observation timestamp lacks timezone")
    age_s = (datetime.now(timezone.utc) - observed_at).total_seconds()
    if age_s > _NETWORK_OBSERVATION_MAX_AGE_SECONDS or age_s < -60:
        raise ValueError("observation timestamp is outside the freshness window")

    presence = observation.get("presence")
    if not isinstance(presence, dict) or not presence:
        raise ValueError("observation presence is missing")
    people: dict[str, dict] = {}
    for person, info in presence.items():
        if (not isinstance(person, str) or not person
                or not isinstance(info, dict)
                or type(info.get("present")) is not bool):
            raise ValueError("observation presence entry is malformed")
        people[person] = {"present": info["present"]}
    return people


def _run_network_observation(location: str) -> dict:
    """Run a side-effect-free network observation and validate its response."""
    if location == "crosstown":
        command = [
            "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5",
            "dylans-macbook-pro",
            "~/.openclaw/workspace/scripts/presence-detect.sh", "observe", "crosstown",
        ]
        timeout = 90
    elif location == "cabin":
        script = str(Path.home() / ".openclaw/workspace/scripts/presence-detect.sh")
        command = [script, "observe", "cabin"]
        timeout = 60
    else:
        return {"ok": False, "people": {}, "error": "unknown_location"}

    try:
        result = subprocess.run(
            command, capture_output=True, timeout=timeout, text=True,
        )
        if result.returncode != 0:
            log(f"NETWORK OBSERVE: {location} failed (rc={result.returncode})")
            return {"ok": False, "people": {}, "error": "command_failed"}
        people = _parse_network_observation(result.stdout, location)
        return {"ok": True, "people": people}
    except (json.JSONDecodeError, TypeError, ValueError) as e:
        log(f"NETWORK OBSERVE: invalid {location} response: {e}")
        return {"ok": False, "people": {}, "error": "invalid_observation"}
    except Exception as e:
        log(f"NETWORK OBSERVE: {location} error: {e}")
        return {"ok": False, "people": {}, "error": "observation_unavailable"}


def _check_network_presence(location: str) -> dict:
    """Check network presence without mutating correlated presence state."""
    observation = _run_network_observation(location)
    if not observation["ok"]:
        return {
            "ok": False,
            "any_present": False,
            "people": {},
            "error": observation["error"],
        }

    people = observation["people"]
    any_present = any(info["present"] for info in people.values())
    for person, info in people.items():
        if info["present"]:
            log(f"NETWORK CHECK: {person} detected on {location} network")
    if not any_present:
        log(f"NETWORK CHECK: no one on {location} network")
    return {"ok": True, "any_present": any_present, "people": people}


def _people_at_location(location: str) -> set[str]:
    """Read presence state to determine who was recently at this location.

    Uses the sticky presence model — once detected at a location, a person stays
    there until detected elsewhere. Returns lowercase names.
    """
    try:
        presence_file = Path.home() / ".openclaw/presence/state.json"
        if not presence_file.exists():
            return {"dylan", "julia"}
        state = json.loads(presence_file.read_text())
        people = state.get("people", {})
        at_location = set()
        for name, info in people.items():
            if (
                name.casefold() in _TRACKED_RESIDENTS
                and info.get("location", "").lower() == location.lower()
            ):
                at_location.add(name.lower())
        return at_location if at_location else {"dylan", "julia"}
    except Exception as e:
        log(f"WHO LEFT: error reading presence state: {e}")
        return {"dylan", "julia"}


def _recently_present_on_network(location: str) -> set[str]:
    """Check the last saved scan to see who was recently on the local network.

    Reads the periodic scan file written by presence-detect.sh.  Returns
    lowercase names of people whose phone was present AND the scan is less
    than 1 hour old.  This prevents flagging someone as a "walker" when
    they left for work hours ago and simply aren't on WiFi.
    """
    RECENCY_S = 3600  # 1 hour
    scan_file = Path.home() / f".openclaw/presence/{location}-scan.json"
    try:
        if not scan_file.exists():
            return set()
        data = json.loads(scan_file.read_text())
        ts_str = data.get("timestamp", "")
        if not ts_str:
            return set()
        scan_ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        age_s = (datetime.now(timezone.utc) - scan_ts).total_seconds()
        if age_s > RECENCY_S:
            log(f"WHO LEFT: last {location} scan is {int(age_s)}s old (>{RECENCY_S}s), skipping recency check")
            return set()
        presence = data.get("presence", {})
        return {name.lower() for name, info in presence.items() if info.get("present")}
    except Exception as e:
        log(f"WHO LEFT: error reading last scan for {location}: {e}")
        return set()


def _detect_who_left(location: str) -> list[str]:
    """Determine who left by checking who's absent from the network.

    Cross-references three sources:
    1. Sticky presence state → who was at this location (candidates)
    2. Fresh ARP/WiFi scan → who is currently absent from the network
    3. Last saved periodic scan → who was recently present (within 1 hour)

    A person is only counted as a walker if they are:
    - A candidate (presence state says they were at this location), AND
    - Absent from the fresh scan, AND
    - Recently present on the network (seen within the last hour)

    This prevents false walker detection when someone left for work hours
    ago — their phone is absent but they weren't recently on the network.
    """
    # Who was at this location before the walk started?
    candidates = _people_at_location(location)
    log(f"WHO LEFT: candidates at {location} (from presence state): {sorted(candidates)}")

    # Who was recently on the network? (from last periodic scan, within 1 hour)
    recently_present = _recently_present_on_network(location)
    log(f"WHO LEFT: recently present on {location} network: {sorted(recently_present)}")

    observation = _run_network_observation(location)
    if not observation["ok"]:
        log(f"WHO LEFT: read-only network observation unavailable at {location}; "
            "not inferring walkers")
        return []

    presence = {
        person.lower(): info for person, info in observation["people"].items()
    }
    missing_candidates = candidates - presence.keys()
    if missing_candidates:
        log(f"WHO LEFT: observation omitted candidates {sorted(missing_candidates)}; "
            "not inferring walkers")
        return []

    absent_from_network = {
        person for person, info in presence.items() if not info["present"]
    }
    walkers = absent_from_network & candidates & recently_present
    still_home = candidates - absent_from_network
    absent_but_not_recent = (absent_from_network & candidates) - recently_present

    if still_home:
        log(f"WHO LEFT: still on network at {location}: {sorted(still_home)}")
    if absent_but_not_recent:
        log(f"WHO LEFT: absent but not recently on network (excluded): "
            f"{sorted(absent_but_not_recent)}")

    return sorted(walkers)


# ---------------------------------------------------------------------------
# Manual walk return monitoring
# ---------------------------------------------------------------------------

async def _send_imessage_async(text: str, *, timeout: int = IMESSAGE_SEND_TIMEOUT_SECONDS) -> bool | None:
    return await asyncio.to_thread(send_imessage, text, timeout=timeout)


async def _run_roomba_command_async(location: str, action: str) -> dict:
    return await asyncio.to_thread(run_roomba_command, location, action)


async def _update_state_return_monitor_async(
    location: str,
    event: str,
    network_detail: dict | None = None,
) -> None:
    await asyncio.to_thread(
        _update_state_return_monitor, location, event, network_detail,
    )


async def _update_state_dog_walk_async(location: str, event: str, **kwargs) -> None:
    await asyncio.to_thread(_update_state_dog_walk, location, event, **kwargs)


async def _return_poll_loop(location: str) -> None:
    """Monitor only a manually started walk. Dock on Wi-Fi return or timeout."""
    global _return_monitor_active
    started = time.monotonic()
    deadline = started + 7200
    try:
        # Keep the existing two-minute walker check and ten-minute grace period
        # for phones that linger on the home network after departure.
        await asyncio.sleep(120)
        try:
            walkers = await asyncio.to_thread(_detect_who_left, location)
            await _update_state_dog_walk_async(location, "walkers_detected", walkers=walkers)
        except Exception:
            log("RETURN MONITOR: walker identification unavailable")
        await asyncio.sleep(max(0, started + 600 - time.monotonic()))

        signal = "timeout"
        while time.monotonic() < deadline:
            try:
                observation = await asyncio.to_thread(_check_network_presence, location)
            except Exception:
                observation = {"ok": False, "any_present": False, "error": "observation_failed"}
            try:
                await _update_state_return_monitor_async(location, "poll", network_detail=observation)
            except Exception:
                log("RETURN MONITOR: unable to save poll")
            if observation.get("ok") and observation.get("any_present"):
                signal = "network_wifi"
                break
            await asyncio.sleep(min(30, max(0, deadline - time.monotonic())))

        log(f"RETURN MONITOR: docking at {location} ({signal})")
        if signal == "timeout":
            try:
                await _send_imessage_async(f"⏰ Walk tracking timed out after 2 hours — docking Roombas at {location}.")
            except Exception:
                log("RETURN MONITOR: timeout notice failed")
        try:
            result = await _run_roomba_command_async(location, "dock")
        except Exception:
            result = {"success": False, "results": [], "error": "dock_failed"}
        threading.Thread(
            target=_verify_dock_and_retry, args=(location,),
            daemon=True, name=f"dock-verify-{location}",
        ).start()
        event = "dock_timeout" if signal == "timeout" else "dock"
        await _update_state_dog_walk_async(location, event, return_signal=signal, roomba_result=result)
    finally:
        _return_monitor_active = False
        await _update_state_return_monitor_async(location, "stop")


def start_return_monitor(location: str) -> None:
    global _return_poll_task, _return_monitor_active
    if _return_poll_task and not _return_poll_task.done():
        _return_poll_task.cancel()
    _return_monitor_active = True
    _update_state_return_monitor(location, "start")
    _return_poll_task = asyncio.create_task(_return_poll_loop(location))


def stop_return_monitor() -> None:
    global _return_poll_task, _return_monitor_active
    _return_monitor_active = False
    if _return_poll_task and not _return_poll_task.done():
        _return_poll_task.cancel()
        _return_poll_task = None
    _update_state_return_monitor("", "stop")


# ---------------------------------------------------------------------------
# Inbox polling (dog-walk-start IPC)
# ---------------------------------------------------------------------------

async def _inbox_poll_loop() -> None:
    """Watch inbox directory for return-monitor requests from external processes."""
    _INBOX_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        try:
            for fpath in _INBOX_DIR.iterdir():
                if not fpath.name.endswith(".json"):
                    continue
                try:
                    data = json.loads(fpath.read_text())
                    fpath.unlink()
                except (json.JSONDecodeError, OSError) as e:
                    log(f"INBOX: bad file {fpath.name}: {e}")
                    fpath.unlink(missing_ok=True)
                    continue

                location = data.get("location")
                requested_at = data.get("requested_at", "")
                if location not in ("cabin", "crosstown"):
                    log("INBOX: invalid location")
                    continue

                try:
                    req_dt = datetime.fromisoformat(requested_at.replace("Z", "+00:00"))
                    age = (datetime.now(req_dt.tzinfo) - req_dt).total_seconds()
                    if req_dt.tzinfo is None or not -60 <= age <= _INBOX_MAX_AGE:
                        log(f"INBOX: ignoring stale request for {location} (age={int(age)}s)")
                        continue
                except (ValueError, AttributeError):
                    continue

                if _return_monitor_active:
                    log(f"INBOX: return monitor already active, ignoring request for {location}")
                    continue

                log(f"INBOX: starting return monitor for {location}")
                await _update_state_dog_walk_async(
                    location, "departure",
                    people=0, dogs=0,
                    roomba_result={"success": data.get("start_failed", False) is False,
                                   "results": [], "source": "dog-walk-start"},
                )
                start_return_monitor(location)
        except Exception as e:
            log(f"INBOX: error: {e}")

        await asyncio.sleep(_INBOX_POLL_INTERVAL)


# ---------------------------------------------------------------------------
# Ring -> dog-walk local signal boundary
# ---------------------------------------------------------------------------

def _ring_automation_parent_is_safe(*, create: bool = False) -> bool:
    parent = RING_AUTOMATION_SOCKET.parent
    if create:
        try:
            parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError:
            return False
    try:
        metadata = parent.lstat()
    except OSError:
        return False
    if (
        create
        and stat.S_ISDIR(metadata.st_mode)
        and not parent.is_symlink()
        and metadata.st_uid == os.getuid()
        and stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        try:
            parent.chmod(0o700)
            metadata = parent.lstat()
        except OSError:
            return False
    return (
        stat.S_ISDIR(metadata.st_mode)
        and not parent.is_symlink()
        and metadata.st_uid == os.getuid()
        and stat.S_IMODE(metadata.st_mode) == 0o700
    )


def _send_ring_automation_signal(site: str) -> bool:
    """Send one nonblocking, privacy-minimized person-motion signal."""
    if site not in _RING_AUTOMATION_SIGNAL_SITES:
        return False
    if not _ring_automation_parent_is_safe():
        log("RING SIGNAL: dog-walk automation boundary unavailable")
        return False
    try:
        metadata = RING_AUTOMATION_SOCKET.lstat()
        if (
            RING_AUTOMATION_SOCKET.is_symlink()
            or not stat.S_ISSOCK(metadata.st_mode)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600
        ):
            raise ValueError("unsafe_socket")
        payload = json.dumps(
            {
                "schema_version": 1,
                "signal": "person_motion",
                "site": site,
                "observed_at": _utc_timestamp(time.time()),
            },
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
        if len(payload) > _RING_AUTOMATION_SIGNAL_MAX_BYTES:
            raise ValueError("oversize_signal")
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.setblocking(False)
            client.sendto(payload, str(RING_AUTOMATION_SOCKET))
    except (OSError, ValueError):
        log("RING SIGNAL: dog-walk automation delivery failed")
        return False
    log(f"RING SIGNAL: delivered person motion site={site}")
    return True


_ring_automation_signal_sender = _send_ring_automation_signal


def _decode_ring_automation_signal(payload: bytes, *, now: datetime | None = None) -> str:
    if not payload or len(payload) > _RING_AUTOMATION_SIGNAL_MAX_BYTES:
        raise ValueError("invalid_signal_size")
    try:
        value = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("invalid_signal_json") from exc
    if (
        not isinstance(value, dict)
        or set(value) != {"schema_version", "signal", "site", "observed_at"}
        or value.get("schema_version") != 1
        or value.get("signal") != "person_motion"
        or value.get("site") not in _RING_AUTOMATION_SIGNAL_SITES
        or not isinstance(value.get("observed_at"), str)
    ):
        raise ValueError("invalid_signal_contract")
    try:
        observed_at = datetime.fromisoformat(value["observed_at"].replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("invalid_signal_time") from exc
    if observed_at.tzinfo is None:
        raise ValueError("invalid_signal_time")
    current = now or datetime.now(timezone.utc)
    age = (current.astimezone(timezone.utc) - observed_at.astimezone(timezone.utc)).total_seconds()
    if age < -5 or age > _RING_AUTOMATION_SIGNAL_MAX_AGE_SECONDS:
        raise ValueError("stale_signal")
    return value["site"]


async def _ring_automation_signal_loop() -> None:
    """Own the protected datagram endpoint used by Ring ingress."""
    while True:
        endpoint: socket.socket | None = None
        bound_inode: int | None = None
        try:
            if not _ring_automation_parent_is_safe(create=True):
                raise OSError("unsafe_signal_parent")
            if RING_AUTOMATION_SOCKET.exists() or RING_AUTOMATION_SOCKET.is_symlink():
                metadata = RING_AUTOMATION_SOCKET.lstat()
                if (
                    RING_AUTOMATION_SOCKET.is_symlink()
                    or not stat.S_ISSOCK(metadata.st_mode)
                    or metadata.st_uid != os.getuid()
                ):
                    raise OSError("unsafe_existing_signal_socket")
                RING_AUTOMATION_SOCKET.unlink()
            endpoint = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
            endpoint.setblocking(False)
            endpoint.bind(str(RING_AUTOMATION_SOCKET))
            RING_AUTOMATION_SOCKET.chmod(0o600)
            bound_inode = RING_AUTOMATION_SOCKET.lstat().st_ino
            log("RING SIGNAL: dog-walk automation boundary ready")
            loop = asyncio.get_running_loop()
            while True:
                payload = await loop.sock_recv(
                    endpoint, _RING_AUTOMATION_SIGNAL_MAX_BYTES + 1
                )
                try:
                    # Older Ring listeners send hints to this socket. Drain them
                    # during rollout. Motion cannot start or end a manual walk.
                    _decode_ring_automation_signal(payload)
                except ValueError:
                    log("RING SIGNAL: rejected invalid automation signal")
                    continue
        except asyncio.CancelledError:
            raise
        except OSError:
            log("RING SIGNAL: automation boundary failed; retrying")
            await asyncio.sleep(5)
        finally:
            if endpoint is not None:
                endpoint.close()
            try:
                metadata = RING_AUTOMATION_SOCKET.lstat()
                if (
                    bound_inode is not None
                    and metadata.st_ino == bound_inode
                    and metadata.st_uid == os.getuid()
                    and stat.S_ISSOCK(metadata.st_mode)
                ):
                    RING_AUTOMATION_SOCKET.unlink()
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Ring event handling (doorbell dings + return motion signal only)
# ---------------------------------------------------------------------------

def on_event(event: RingEvent) -> None:
    """Thin bridge from FCM callback thread to the main asyncio loop.

    Reads minimal event fields then hands off to the loop thread via
    call_soon_threadsafe. All mutable state is mutated on the loop thread only.
    """
    if event.is_update:
        return
    if _main_loop is None:
        log("WARNING: Ring event received before main loop is set — dropping")
        return
    _main_loop.call_soon_threadsafe(
        _process_ring_event_on_loop,
        event.id,
        event.kind,
        event.device_name,
        event.doorbot_id,
        event.state or "",
        event.now,
    )


def _process_ring_event_on_loop(
    event_id: int | str,
    kind: str,
    device: str,
    doorbot_id: int,
    state: str,
    occurred_at_epoch: float,
    force_backfill: bool = False,
) -> bool:
    """Process a Ring event on the asyncio loop thread.

    Called via call_soon_threadsafe from on_event().
    """
    now = time.time()

    # Dedup cleanup
    expired = [key for key, ts in _recent_events.items() if now - ts > _DEDUP_WINDOW]
    for key in expired:
        del _recent_events[key]

    dedupe_key = f"{doorbot_id}:{event_id}"
    if dedupe_key in _recent_events:
        return False
    _recent_events[dedupe_key] = now

    home_event = _normalize_ring_home_event(
        event_id=event_id,
        kind=kind,
        doorbot_id=doorbot_id,
        state=state,
        occurred_at_epoch=occurred_at_epoch,
        observed_at_epoch=now,
        force_backfill=force_backfill,
    )
    backfill = force_backfill or (
        _ring_event_age_seconds(occurred_at_epoch, now)
        > _RING_BACKFILL_AFTER_SECONDS
    )
    if home_event is not None and HOME_EVENTS_RING_ENABLED:
        if not backfill:
            _ring_home_event_publisher.record_ingress_health(healthy=True)
        _ring_home_event_publisher.submit(home_event)
        log(
            "Event: source=ring "
            f"type={home_event['event_type']} site={home_event['site']} "
            f"entity={home_event['entity_alias']}"
        )
    elif home_event is not None:
        log(
            "Event: source=ring "
            f"type={home_event['event_type']} site={home_event['site']} "
            "result=legacy_only reason=producer_disabled"
        )
    elif backfill and doorbot_id in RING_EVENT_DEVICES and kind in {"ding", "motion"}:
        log("Event: source=ring result=legacy_only reason=stale_backfill")
    elif doorbot_id not in RING_EVENT_DEVICES and kind in {"ding", "motion"}:
        if HOME_EVENTS_RING_ENABLED:
            _ring_home_event_publisher.quarantine_unknown_device()
        log("Event: source=ring result=legacy_only reason=unknown_device")
    else:
        log("Event: source=ring result=legacy_only reason=unsupported_event")

    if kind == "ding" and not backfill:
        asyncio.create_task(_handle_ding(DOORBELL_LOCATIONS.get(doorbot_id)))
    elif kind == "motion" and not backfill:
        _handle_motion(doorbot_id, state)
    return home_event is not None


@cache
def _ding_receipt_reader():
    # Only load the read-only reconciliation helper after an ambiguous send.
    # Ring ingress and direct alerts remain independent of journal availability.
    path = Path(__file__).resolve().parents[2] / "bin" / "home-event-delivery.py"
    spec = importlib.util.spec_from_file_location("ring_imessage_transport", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.reconcile_local_imessage


def _ding_receipt(message: str, attempted_at: datetime) -> str:
    try:
        return _ding_receipt_reader()(
            Path.home() / "Library" / "Messages" / "chat.db",
            DYLAN_IMESSAGE_TARGET, message, attempted_at,
        )
    except Exception:
        return "unavailable"


# Only safe site labels and attempt times, owned by the ingress event loop.
_last_ding_attempt: dict[str, datetime] = {}


async def _handle_ding(site: str | None) -> None:
    location = {"crosstown": "Crosstown", "cabin": "the Cabin"}.get(site)
    msg = (f"\U0001f514 The front doorbell rang at {location}." if location
           else "\U0001f514 Doorbell rang at an unknown location.")
    label = site if location else "unknown"
    log(f"NOTIFY: Ring doorbell message queued site={label}")
    attempted_at = datetime.now(timezone.utc)
    previous = _last_ding_attempt.get(label)
    _last_ding_attempt[label] = attempted_at
    sent = await _send_imessage_async(msg, timeout=DING_SEND_TIMEOUT_SECONDS)
    if sent is True:
        outcome = "sent via supervised channel"
    elif sent is False:
        outcome = "failed before send"
    else:
        # A timeout or malformed receipt can follow a successful send. Never resend.
        # Two presses can have identical text. Never attribute a nearby send's
        # receipt to this attempt (the local reader allows five seconds of skew).
        overlaps = previous is not None and attempted_at - previous <= timedelta(seconds=DING_SEND_TIMEOUT_SECONDS + 5)
        evidence = "ambiguous" if overlaps else await asyncio.to_thread(_ding_receipt, msg, attempted_at)
        if evidence in ("pending", "not_found"):
            await asyncio.sleep(5)
            evidence = await asyncio.to_thread(_ding_receipt, msg, attempted_at)
        if _last_ding_attempt[label] is not attempted_at:
            evidence = "ambiguous"
        outcome = {"delivered": "delivered via local receipt", "failed": "failed per local receipt"}.get(
            evidence, "delivery unconfirmed"
        )
    log(f"NOTIFY: Ring doorbell message {outcome} site={label}")


def _utc_timestamp(epoch: float) -> str:
    return (
        datetime.fromtimestamp(float(epoch), tz=timezone.utc)
        .isoformat(timespec="microseconds")
        .replace("+00:00", "Z")
    )


def _ring_event_age_seconds(occurred_at_epoch: float, observed_at_epoch: float) -> float:
    try:
        return max(0.0, float(observed_at_epoch) - float(occurred_at_epoch))
    except (TypeError, ValueError, OverflowError):
        return 0.0


def _normalize_ring_home_event(
    *,
    event_id: int | str,
    kind: str,
    doorbot_id: int,
    state: str,
    occurred_at_epoch: float,
    observed_at_epoch: float | None = None,
    force_backfill: bool = False,
) -> dict | None:
    """Return the strict, privacy-minimized home-event producer envelope."""
    binding = RING_EVENT_DEVICES.get(doorbot_id)
    if binding is None:
        return None

    attributes: dict[str, str | bool] = {}
    if kind == "ding":
        event_type = "entry.doorbell_rang"
    elif kind == "motion":
        if state.casefold() == "human":
            event_type = "entry.person_detected"
            attributes["classification"] = "person"
        else:
            event_type = "entry.motion_detected"
            attributes["classification"] = "motion"
    else:
        return None

    observed_epoch = time.time() if observed_at_epoch is None else observed_at_epoch
    observed_at = _utc_timestamp(observed_epoch)
    try:
        occurred_at = _utc_timestamp(occurred_at_epoch)
    except (OverflowError, TypeError, ValueError, OSError):
        occurred_at = observed_at
    age = _ring_event_age_seconds(occurred_at_epoch, observed_epoch)
    if age > _RING_BACKFILL_MAX_SECONDS:
        return None
    time_precision = "source"
    if force_backfill or age > _RING_BACKFILL_AFTER_SECONDS:
        time_precision = "backfill"
        attributes["backfill"] = True

    return {
        "schema_version": 1,
        # The bus hashes and discards this composite raw source identity.
        "source_event_id": f"{doorbot_id}:{event_id}",
        "event_type": event_type,
        "site": binding["site"],
        "entity_kind": "doorbell",
        "entity_alias": binding["entity_alias"],
        "occurred_at": occurred_at,
        "observed_at": observed_at,
        "time_precision": time_precision,
        "attributes": attributes,
    }


def _ring_history_event(device, record: object, *, now: float) -> dict | None:
    """Normalize one bounded provider-history record without retaining raw data."""
    if not isinstance(record, dict):
        return None
    try:
        doorbot_id = device.id
        device_name = device.name
    except Exception:
        return None
    if doorbot_id not in RING_EVENT_DEVICES or not isinstance(device_name, str):
        return None

    event_id = record.get("id")
    if isinstance(event_id, bool) or not (
        isinstance(event_id, int) and event_id > 0
        or isinstance(event_id, str)
        and event_id.isdigit()
        and 1 <= len(event_id) <= 32
    ):
        return None
    kind = record.get("kind")
    if kind not in {"ding", "motion"}:
        return None

    created_at = record.get("created_at")
    if isinstance(created_at, datetime):
        timestamp = created_at
    elif isinstance(created_at, str) and 1 <= len(created_at) <= 64:
        try:
            timestamp = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if timestamp.tzinfo is None:
        return None
    occurred_at_epoch = timestamp.astimezone(timezone.utc).timestamp()
    age = now - occurred_at_epoch
    if age < -5 or age > _RING_BACKFILL_MAX_SECONDS:
        return None

    cv_properties = record.get("cv_properties")
    if not isinstance(cv_properties, dict):
        cv_properties = {}
    detection_type = cv_properties.get("detection_type")
    person_detected = cv_properties.get("person_detected") is True or (
        isinstance(detection_type, str)
        and detection_type.casefold() in {"human", "person"}
    )
    return {
        "event_id": event_id,
        "kind": kind,
        "device": device_name,
        "doorbot_id": doorbot_id,
        "state": "human" if person_detected else "",
        "occurred_at_epoch": occurred_at_epoch,
    }


async def _reconcile_ring_history(doorbells) -> tuple[int, int]:
    """Recover only recent missed FCM events through bounded read-only history."""
    recovered = 0
    failures = 0
    observed_at = time.time()
    for device in tuple(doorbells):
        try:
            if device.id not in RING_EVENT_DEVICES:
                continue
            history = await device.async_history(limit=_RING_RECONCILE_HISTORY_LIMIT)
        except Exception:
            failures += 1
            continue
        if not isinstance(history, (list, tuple)):
            failures += 1
            continue
        for record in reversed(history):
            event = _ring_history_event(device, record, now=observed_at)
            if event is None:
                continue
            if _process_ring_event_on_loop(**event, force_backfill=True):
                recovered += 1
    if recovered:
        _ring_home_event_publisher.record_ingress_health(healthy=False)
    return recovered, failures


def _ring_listener_active(listener: object) -> bool:
    """Return whether the underlying FCM receiver still owns a live task."""

    try:
        if getattr(listener, "started") is not True:
            return False
        receiver = getattr(listener, "_receiver")
        if receiver is None or getattr(receiver, "do_listen") is not True:
            return False
        tasks = getattr(receiver, "tasks")
        return (
            isinstance(tasks, list)
            and bool(tasks)
            and all(not task.done() for task in tasks)
        )
    except (AttributeError, TypeError):
        return False


def _handle_motion(doorbot_id: int, state: str) -> None:
    """Forward front-door person motion across the local automation boundary."""
    try:
        person_detected = state.lower() == "human"
        location = DOORBELL_LOCATIONS.get(doorbot_id)
        if person_detected and location:
            _ring_automation_signal_sender(location)

    except Exception as e:
        log(f"ERROR handling motion: {e}")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

_ring: Ring | None = None


async def _start_dog_walk_automation() -> list[asyncio.Task]:
    """Start dog-walk policy tasks without creating a Ring connection."""
    log("Dog-walk automation starting...")

    return [
        asyncio.create_task(_ring_automation_signal_loop()),
        asyncio.create_task(_inbox_poll_loop()),
    ]


async def _run_ring_event_listener() -> None:
    """Own the one Ring FCM session and provider-ingress lifecycle."""
    global _ring, _main_loop
    _main_loop = asyncio.get_running_loop()
    if HOME_EVENTS_RING_ENABLED:
        _ring_home_event_publisher.start()

    log("Ring event listener starting...")

    # Auth
    token = load_ring_token()
    if not token:
        log("ERROR: No Ring token cache. Run 'ring status' first to authenticate.")
        sys.exit(1)

    auth = Auth(USER_AGENT, token=token, token_updater=save_ring_token)
    ring = Ring(auth)

    try:
        await ring.async_create_session()
    except Exception as e:
        log(f"ERROR: Ring session creation failed: {e}")
        sys.exit(1)

    await ring.async_update_data()
    _ring = ring

    devices = ring.devices()
    doorbells = list(devices.doorbots) + list(devices.authorized_doorbots)
    log(f"Monitoring {len(doorbells)} Ring doorbell(s)")
    if HOME_EVENTS_RING_ENABLED:
        _ring_home_event_publisher.reconcile_device_bindings(
            has_unbound_devices=_ring_inventory_has_unbound_devices(devices)
        )

    # FCM credentials
    fcm_creds = load_fcm_credentials()
    if _install_fcm_base64_compat():
        log("Applied FCM Web Push base64 compatibility")

    listener_config = RingEventListenerConfig.default_config()

    listener = RingEventListener(ring, credentials=fcm_creds,
                                 credentials_updated_callback=save_fcm_credentials,
                                 config=listener_config)
    listener.add_notification_callback(on_event)

    started = await listener.start(timeout=30)
    if not started:
        log("ERROR: Failed to start event listener (FCM registration failed)")
        sys.exit(1)

    log("Ring event listener started (bus publication + direct dings + dog-walk signal)")

    recovered, reconciliation_failures = await _reconcile_ring_history(doorbells)
    if recovered:
        log(f"Ring history reconciliation recovered {recovered} recent event(s)")
    if reconciliation_failures:
        log(
            "WARNING: Ring history reconciliation was incomplete "
            f"for {reconciliation_failures} bound device(s)"
        )

    # Watchdog — restart listener if FCM push receiver dies.
    # Poll every 60s with bounded exponential backoff on consecutive restart
    # failures to avoid hammering Ring/FCM when the service is down.
    try:
        restart_failures = 0
        last_heartbeat = 0.0
        next_reconciliation = time.monotonic() + _RING_RECONCILE_INTERVAL_SECONDS
        while True:
            await asyncio.sleep(60)
            if not _ring_listener_active(listener):
                _ring_home_event_publisher.record_ingress_health(healthy=False)
                backoff = min(60 * (2 ** restart_failures), 900)
                log(f"WARNING: Event listener died — attempting restart "
                    f"(backoff after {restart_failures} failures: {backoff}s)...")
                try:
                    fcm_creds = load_fcm_credentials()
                    listener = RingEventListener(ring, credentials=fcm_creds,
                                                 credentials_updated_callback=save_fcm_credentials,
                                                 config=listener_config)
                    listener.add_notification_callback(on_event)
                    restarted = await listener.start(timeout=30)
                    if restarted:
                        log("Event listener restarted successfully")
                        restart_failures = 0
                    else:
                        restart_failures += 1
                        log(f"ERROR: Event listener restart failed "
                            f"(#{restart_failures}) — waiting {backoff}s")
                        await asyncio.sleep(backoff)
                except Exception as e:
                    restart_failures += 1
                    log(f"ERROR: Event listener restart exception: {e} "
                        f"(#{restart_failures}) — waiting {backoff}s")
                    await asyncio.sleep(backoff)
            else:
                now = time.monotonic()
                if now >= next_reconciliation:
                    recovered, reconciliation_failures = (
                        await _reconcile_ring_history(doorbells)
                    )
                    next_reconciliation = (
                        time.monotonic() + _RING_RECONCILE_INTERVAL_SECONDS
                    )
                    if reconciliation_failures:
                        log(
                            "WARNING: Ring history reconciliation was incomplete "
                            f"for {reconciliation_failures} bound device(s)"
                        )
                    if recovered:
                        log(
                            "WARNING: Ring push gap recovered from recent history; "
                            "restarting listener"
                        )
                        try:
                            await listener.stop()
                            fcm_creds = load_fcm_credentials()
                            listener = RingEventListener(
                                ring,
                                credentials=fcm_creds,
                                credentials_updated_callback=save_fcm_credentials,
                                config=listener_config,
                            )
                            listener.add_notification_callback(on_event)
                            restarted = await listener.start(timeout=30)
                            if restarted:
                                restart_failures = 0
                                log("Event listener restarted after recovered push gap")
                            else:
                                restart_failures += 1
                                log("ERROR: Event listener restart after push gap failed")
                        except Exception:
                            restart_failures += 1
                            log("ERROR: Event listener restart after push gap failed")
                if now - last_heartbeat > 3600:
                    log("Heartbeat — listener still running")
                    last_heartbeat = now
    except asyncio.CancelledError:
        pass
    finally:
        await listener.stop()
        log("Ring event listener stopped")


async def ring_event_listener_main() -> None:
    """Dedicated Ring-ingress service entry point."""
    await _run_ring_event_listener()


async def dog_walk_automation_main() -> None:
    """Dedicated dog-walk policy service entry point."""
    tasks = await _start_dog_walk_automation()
    try:
        await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        log("Dog-walk automation stopped")


if __name__ == "__main__":
    log("FATAL: service-runtime.py is not a service entry point")
    sys.exit(2)
