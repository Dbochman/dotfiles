#!/usr/bin/env python3
"""OpenClaw Usage Dashboard — single-file HTTP server with embedded UI.

Serves a JSON API and Chart.js dashboard for OpenClaw token consumption,
API utilization, and agent activity metrics.
Reads JSONL snapshots from ~/.openclaw/usage-history/YYYY-MM-DD.jsonl

Intended for home-LAN and Tailscale-tailnet access; not public internet.
"""

import importlib.util
import json
import math
import os
import plistlib
import re
from functools import lru_cache
import signal
import sqlite3
import stat
import subprocess
import sys
import threading
import time
from xml.parsers.expat import ExpatError
from datetime import datetime, timedelta, timezone
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlparse, parse_qs
from urllib.request import urlopen

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from openclaw_cron_sqlite import connect as connect_cron

TRIAGE_SPEC = importlib.util.spec_from_file_location(
    "usage_dashboard_triage", Path(__file__).with_name("morning-triage.py")
)
triage = importlib.util.module_from_spec(TRIAGE_SPEC)
TRIAGE_SPEC.loader.exec_module(triage)

HISTORY_DIR = os.path.expanduser("~/.openclaw/usage-history")
PORT = 8551
MAX_HOURS = 8760  # 1 year
DOWNSAMPLE_THRESHOLD_HOURS = 168  # 7 days — beyond this, keep ~1 per hour


def load_snapshots(hours):
    """Load snapshots from JSONL files covering the requested time range."""
    hours = min(max(1, hours), MAX_HOURS)
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=hours)
    records = []

    num_days = hours // 24 + 2
    for i in range(num_days):
        day = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        path = os.path.join(HISTORY_DIR, f"{day}.jsonl")
        if not os.path.exists(path):
            continue
        try:
            with open(path) as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ts_str = rec.get("timestamp", "")
                    try:
                        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    except (ValueError, AttributeError):
                        continue
                    if ts >= cutoff:
                        records.append(rec)
        except OSError:
            continue

    records.sort(key=lambda r: r.get("timestamp", ""))

    if hours > DOWNSAMPLE_THRESHOLD_HOURS and len(records) > 1:
        records = _downsample_hourly(records)

    return records, hours


def _downsample_hourly(records):
    """Keep one snapshot per hour, merging activity/cron deltas so counts aren't lost."""
    buckets = {}
    extras = {}  # key -> list of activity dicts + cron_jobs from dropped snapshots
    for rec in records:
        ts_str = rec.get("timestamp", "")
        try:
            ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        except (ValueError, AttributeError):
            continue
        key = ts.strftime("%Y-%m-%d-%H")
        if key not in buckets:
            buckets[key] = rec
            extras[key] = []
        elif ts > datetime.fromisoformat(buckets[key]["timestamp"].replace("Z", "+00:00")):
            extras[key].append(buckets[key])
            buckets[key] = rec
        else:
            extras[key].append(rec)

    # Merge activity deltas and cron_jobs from dropped snapshots into the kept one
    for key, kept in buckets.items():
        cron_jobs = [
            job
            for snapshot in sorted([kept, *extras.get(key, [])], key=lambda item: item["timestamp"])
            for job in snapshot.get("cron_jobs", [])
        ]
        for dropped in extras.get(key, []):
            da = dropped.get("activity", {})
            if da:
                ka = kept.setdefault("activity", {})
                for field in ("agent_runs", "messages_sent", "messages_received",
                              "cron_runs", "errors", "gateway_restarts"):
                    ka[field] = ka.get(field, 0) + da.get(field, 0)
        if cron_jobs:
            kept["cron_jobs"] = cron_jobs

    return [buckets[k] for k in sorted(buckets.keys())]


def load_ccusage():
    """Load Codex CLI usage from ccusage-codex-*.json files."""
    import glob
    merged = {}  # date -> {totalTokens, inputTokens, outputTokens, ...}
    pattern = os.path.join(HISTORY_DIR, "ccusage-codex-*.json")
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path) as f:
                data = json.load(f)
            for day in data.get("daily", []):
                if not isinstance(day, dict):
                    continue
                date = _ccusage_day_key(day)
                if not date:
                    continue
                if date not in merged:
                    merged[date] = {"date": date, "source": "codex",
                                    "totalTokens": 0, "inputTokens": 0,
                                    "outputTokens": 0, "cacheCreationTokens": 0,
                                    "cacheReadTokens": 0, "reasoningOutputTokens": 0,
                                    "totalCost": 0, "machines": []}
                m = merged[date]
                m["totalTokens"] += _ccusage_number(day, "totalTokens")
                m["inputTokens"] += _ccusage_number(day, "inputTokens")
                m["outputTokens"] += _ccusage_number(day, "outputTokens")
                m["cacheCreationTokens"] += _ccusage_number(day, "cacheCreationTokens")
                m["cacheReadTokens"] += _ccusage_number(day, "cacheReadTokens")
                m["reasoningOutputTokens"] += _ccusage_number(
                    day, "reasoningOutputTokens"
                )
                cost_field = "costUSD" if "costUSD" in day else "totalCost"
                m["totalCost"] += _ccusage_number(day, cost_field)
                filename = os.path.basename(path)
                machine = filename[len("ccusage-codex-"):-len(".json")]
                if machine not in m["machines"]:
                    m["machines"].append(machine)
        except (json.JSONDecodeError, OSError):
            continue
    return sorted(merged.values(), key=lambda d: d["date"])


def _ccusage_day_key(day):
    """Return the current ccusage period key, with legacy date compatibility."""
    for field in ("period", "date"):
        value = day.get(field)
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            continue
        try:
            datetime.strptime(value, "%Y-%m-%d")
        except ValueError:
            continue
        return value
    return None


def _ccusage_number(day, field):
    value = day.get(field, 0)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value if math.isfinite(value) else 0


LAUNCHAGENT_DIR = os.path.expanduser("~/Library/LaunchAgents")


@lru_cache(maxsize=128)
def _read_plist(path, mtime_ns, size):
    # Only retain scheduling and diagnostic paths, never launchd environments.
    with open(path, "rb") as handle:
        data = plistlib.load(handle)
    keys = ("StandardOutPath", "StandardErrorPath", "StartInterval", "StartCalendarInterval",
            "KeepAlive", "RunAtLoad", "WatchPaths", "QueueDirectories")
    return {key: data[key] for key in keys if key in data} if isinstance(data, dict) else {}


def _plist_info(label):
    path = os.path.join(LAUNCHAGENT_DIR, label + ".plist")
    try:
        metadata = os.stat(path)
        return _read_plist(path, metadata.st_mtime_ns, metadata.st_size)
    except (OSError, ValueError, ExpatError, plistlib.InvalidFileException):
        return {}


def _next_calendar_match(spec, now):
    """Find next datetime matching a launchd StartCalendarInterval dict.

    launchd Weekday: 0 or 7 = Sunday, 1=Mon, ..., 6=Sat.
    Python isoweekday: 1=Mon, ..., 7=Sun. We map via `iso % 7` so Sun=0.
    """
    candidate = (now + timedelta(minutes=1)).replace(second=0, microsecond=0)
    end = candidate + timedelta(days=370)
    while candidate < end:
        if "Minute" in spec and candidate.minute != spec["Minute"]:
            candidate += timedelta(minutes=1); continue
        if "Hour" in spec and candidate.hour != spec["Hour"]:
            candidate += timedelta(minutes=1); continue
        if "Day" in spec and candidate.day != spec["Day"]:
            candidate += timedelta(minutes=1); continue
        if "Month" in spec and candidate.month != spec["Month"]:
            candidate += timedelta(minutes=1); continue
        if "Weekday" in spec:
            wd = candidate.isoweekday() % 7
            if wd != (spec["Weekday"] % 7):
                candidate += timedelta(minutes=1); continue
        return candidate
    return None


def _compute_next_run(plist, last_run_ts):
    """Return (next_run_iso, schedule_kind) for a plist dict."""
    if plist.get("KeepAlive"):
        return None, "keepalive"
    if plist.get("WatchPaths"):
        return None, "watch"
    interval = plist.get("StartInterval")
    if isinstance(interval, (int, float)) and interval > 0:
        if last_run_ts:
            nxt = last_run_ts + interval
            # If we've blown past the schedule, project forward to the next slot.
            now_ts = datetime.now(tz=timezone.utc).timestamp()
            if nxt < now_ts:
                missed = int((now_ts - last_run_ts) // interval) + 1
                nxt = last_run_ts + missed * interval
            return datetime.fromtimestamp(nxt, tz=timezone.utc).isoformat(), "interval"
        return None, "interval"
    cal = plist.get("StartCalendarInterval")
    if cal:
        # launchd accepts a single dict or a list of dicts.
        specs = cal if isinstance(cal, list) else [cal]
        now_local = datetime.now()
        candidates = [m for m in (_next_calendar_match(s, now_local) for s in specs) if m]
        if candidates:
            nxt_local = min(candidates)
            return nxt_local.astimezone(timezone.utc).isoformat(), "calendar"
        return None, "calendar"
    if plist.get("RunAtLoad"):
        return None, "runonce"
    return None, "unknown"


def get_launchagent_status():
    """Query launchctl for OpenClaw service status."""
    services = []
    try:
        result = subprocess.run(
            ["launchctl", "list"],
            capture_output=True, text=True, timeout=5
        )
        for line in result.stdout.splitlines():
            parts = line.split("\t")
            if len(parts) != 3:
                continue
            label = parts[2]
            if "openclaw" not in label.lower():
                continue
            pid_str, exit_str = parts[0], parts[1]
            if pid_str != "-":
                status = "running"
            else:
                status = "idle"
            try:
                last_exit = int(exit_str)
            except ValueError:
                last_exit = None

            plist = _plist_info(label)
            log_times = []
            for log_path in (plist.get("StandardOutPath"), plist.get("StandardErrorPath")):
                if not log_path:
                    continue
                try:
                    metadata = os.stat(log_path)
                    if stat.S_ISREG(metadata.st_mode):
                        log_times.append(metadata.st_mtime)
                except OSError:
                    pass
            log_activity = (
                datetime.fromtimestamp(max(log_times), tz=timezone.utc).isoformat()
                if log_times else None
            )
            next_run_iso, schedule_kind = _compute_next_run(plist, None)

            services.append({
                "label": label,
                "status": status,
                "last_exit": last_exit,
                # launchctl retains the previous process exit after a
                # KeepAlive service has restarted. It is diagnostic history,
                # not the health of the process that is currently running.
                "exit_relevant": status != "running",
                "last_run": None,
                "log_activity_at": log_activity,
                "next_run": next_run_iso,
                "schedule": schedule_kind,
                "interval_seconds": plist.get("StartInterval"),
            })
    except (subprocess.TimeoutExpired, OSError):
        pass
    services.sort(key=lambda s: s["label"])
    return services


_services_lock = threading.Lock()
_services_cache = {}


def cached_services():
    with _services_lock:
        if time.monotonic() >= _services_cache.get("expires", 0):
            _services_cache.update(services=get_launchagent_status(), expires=time.monotonic() + 20)
        return _services_cache["services"]


def finance_health(root=None, now=None):
    """Project only dated operational results, independently of the ledger contents."""
    root = root or Path.home() / ".openclaw"
    now = (now or datetime.now(triage.TIME_ZONE)).astimezone(triage.TIME_ZONE)
    result = {}
    for relative, hour, minute, sources in (
        ("finance-refresh/status.json", 6, 15, ("plaid", "crypto")),
        ("forecast-dashboard/forecast-ledger-capture-status.json", 7, 35, ("ledger",)),
    ):
        due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        try:
            with (root / relative).open("rb") as handle:
                receipt = json.loads(handle.read(16385))
            finished = datetime.fromisoformat(receipt["finished_at"].replace("Z", "+00:00"))
            if finished.tzinfo is None or finished > now + timedelta(minutes=1):
                raise ValueError
            finished = finished.astimezone(triage.TIME_ZONE)
        except (OSError, TypeError, AttributeError, KeyError, ValueError):
            result.update(dict.fromkeys(sources, "unavailable"))
            continue
        for source in sources:
            component = receipt if source == "ledger" else receipt.get("components", {})
            if source != "ledger" and isinstance(component, dict):
                component = component.get(source)
            status = component.get("status") if isinstance(component, dict) else None
            if status not in ("ok", "error", "skipped"):
                status = "unavailable"
            if source == "plaid" and status == "error" and component.get("reason") in (
                "NO_ACCOUNTS", "ITEM_LOGIN_REQUIRED", "USER_PERMISSION_REVOKED",
                "INSTITUTION_DOWN", "PRODUCT_NOT_READY", "INVALID_ACCESS_TOKEN",
            ):
                status += " (" + component["reason"] + ")"
            if finished < due:
                if now < due + timedelta(minutes=15) and finished >= due - timedelta(days=1):
                    status = "previous day " + status if finished.date() < now.date() else "pending"
                else:
                    status = "overdue"
            elif source == "ledger" and status == "ok" and receipt.get("observation_date") != now.date().isoformat():
                status = "date mismatch"
            result[source] = status
    return result


SECRETS_CACHE = os.path.expanduser("~/.openclaw/.secrets-cache")
OPENCLAW_CONFIG = os.path.expanduser("~/.openclaw/openclaw.json")
OPENCLAW_BIN = "/opt/homebrew/bin/openclaw"
IMSG_BIN = "/opt/homebrew/bin/imsg"
MESSAGES_DB = os.path.expanduser("~/Library/Messages/chat.db")
INGRESS_DB = os.path.expanduser("~/.openclaw/state/openclaw.sqlite")

# Gateway usage RPC cache (5-minute TTL)
_gw_usage_cache = {"data": None, "ts": 0}
_gw_usage_lock = threading.Lock()
GW_CACHE_TTL = 300  # seconds


def _finite_usage_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0
    return value if math.isfinite(value) else 0


def _normalize_gateway_usage(data):
    """Add stable daily aliases across gateway usage response versions."""
    if not isinstance(data, dict):
        return data
    aggregates = data.get("aggregates")
    if not isinstance(aggregates, dict):
        return data
    daily = aggregates.get("daily")
    if not isinstance(daily, list):
        return data

    normalized_daily = []
    for row in daily:
        if not isinstance(row, dict):
            continue
        normalized = dict(row)
        token_value = row.get("tokens", row.get("totalTokens", 0))
        cost_value = row.get("cost", row.get("totalCost", 0))
        normalized["totalTokens"] = _finite_usage_number(token_value)
        normalized["totalCost"] = _finite_usage_number(cost_value)
        normalized_daily.append(normalized)

    normalized_aggregates = dict(aggregates)
    normalized_aggregates["daily"] = normalized_daily
    normalized_data = dict(data)
    normalized_data["aggregates"] = normalized_aggregates
    return normalized_data


def fetch_gateway_usage():
    """Call `openclaw gateway call sessions.usage --json` with 5-min caching."""
    now = datetime.now(timezone.utc).timestamp()
    with _gw_usage_lock:
        if _gw_usage_cache["data"] and (now - _gw_usage_cache["ts"]) < GW_CACHE_TTL:
            return _gw_usage_cache["data"]

    # Build env with secrets
    env = os.environ.copy()
    env["PATH"] = "/Users/dbochman/.local/share/openclaw/runtimes/node-v24.22.1-darwin-arm64/bin:/opt/homebrew/bin:" + env.get("PATH", "")
    env["SSL_CERT_FILE"] = "/opt/homebrew/etc/ca-certificates/cert.pem"
    env["CURL_CA_BUNDLE"] = env["SSL_CERT_FILE"]
    env["NODE_OPTIONS"] = "--use-openssl-ca"
    env.pop("NODE_EXTRA_CA_CERTS", None)
    env.pop("NODE_USE_SYSTEM_CA", None)
    if os.path.exists(SECRETS_CACHE):
        try:
            for line in open(SECRETS_CACHE):
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, v = line.split("=", 1)
                    env[k] = v
        except OSError:
            pass

    try:
        result = subprocess.run(
            [OPENCLAW_BIN, "gateway", "call", "sessions.usage", "--json", "--timeout", "30000"],
            capture_output=True, text=True, timeout=35, env=env,
        )
        if result.returncode != 0:
            print(f"gateway usage RPC failed: {result.stderr[:200]}", file=sys.stderr, flush=True)
            return None
        data = _normalize_gateway_usage(json.loads(result.stdout))
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError) as e:
        print(f"gateway usage RPC error: {e}", file=sys.stderr, flush=True)
        return None

    with _gw_usage_lock:
        _gw_usage_cache["data"] = data
        _gw_usage_cache["ts"] = now
    return data


# Native iMessage health cache (60-second TTL). All probes are read-only, and
# all dashboard clients share one normalized result.
_imessage_health_cache = {"data": None, "ts": 0}
_imessage_health_lock = threading.Lock()
IMESSAGE_HEALTH_CACHE_TTL = 60
IMESSAGE_RESPONSE_WINDOW_HOURS = 168
IMESSAGE_MAX_RESPONSE_MS = 30 * 60 * 1000
IMESSAGE_SLOW_RESPONSE_MS = 2 * 60 * 1000
IMESSAGE_DIRECT_CHAT_STYLE = 45  # Messages chat.style value for one-to-one chats.
IMESSAGE_INGRESS_FRESH_SECONDS = 15 * 60
IMESSAGE_INGRESS_SLOW_MS = 30 * 1000


def _run_json_probe(command, timeout, env=None):
    """Run a local read-only probe and return parsed JSON, without raw errors."""
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=timeout, env=env,
        )
        if result.returncode != 0:
            return None
        data = json.loads(result.stdout)
        return data if isinstance(data, dict) else None
    except (subprocess.TimeoutExpired, OSError, json.JSONDecodeError):
        return None


def _gateway_is_live():
    """Check the local gateway health endpoint without credentials."""
    try:
        with urlopen("http://127.0.0.1:18789/health", timeout=2) as response:
            if response.status != 200:
                return False
            data = json.loads(response.read(4096))
        return isinstance(data, dict) and data.get("ok") is True and data.get("status") == "live"
    except (OSError, ValueError):
        return False


def _gateway_launchd_pid():
    """Return the current gateway LaunchAgent PID, if it is running."""
    try:
        result = subprocess.run(
            ["launchctl", "list", "ai.openclaw.gateway"],
            capture_output=True, text=True, timeout=2,
        )
    except (subprocess.TimeoutExpired, OSError):
        return None
    if result.returncode != 0:
        return None
    match = re.search(r'"PID"\s*=\s*(\d+)', result.stdout)
    if not match:
        match = re.search(r"\bpid\s*=\s*(\d+)", result.stdout, re.IGNORECASE)
    return int(match.group(1)) if match else None


def _gateway_imsg_worker_count(gateway_pid):
    """Count native imsg RPC workers descended from the live gateway process."""
    if not gateway_pid:
        return 0
    try:
        result = subprocess.run(
            ["ps", "-axo", "pid=,ppid=,command="],
            capture_output=True, text=True, timeout=2,
        )
    except (subprocess.TimeoutExpired, OSError):
        return 0
    if result.returncode != 0:
        return 0

    processes = {}
    for line in result.stdout.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) != 3:
            continue
        try:
            pid, parent_pid = int(parts[0]), int(parts[1])
        except ValueError:
            continue
        processes[pid] = (parent_pid, parts[2])

    def is_gateway_descendant(pid):
        seen = set()
        while pid in processes and pid not in seen:
            if pid == gateway_pid:
                return True
            seen.add(pid)
            pid = processes[pid][0]
        return pid == gateway_pid

    return sum(
        1
        for pid, (_, command) in processes.items()
        if re.search(r"(?:^|/)imsg\s+rpc(?:\s|$)", command)
        and is_gateway_descendant(pid)
    )


def _health_bool(value):
    """Keep only real JSON booleans in the public health response."""
    return value if isinstance(value, bool) else None


def _health_int(value):
    """Keep only real JSON integers in the public health response."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _health_text(value, max_length=64):
    """Return a bounded diagnostic label, never command output or stderr."""
    return value[:max_length] if isinstance(value, str) else None


def _imessage_runtime_behavior():
    """Read only the configured iMessage behaviors exposed by the dashboard."""
    behavior = {
        "available": False,
        "typing_mode": None,
        "send_read_receipts": None,
    }
    try:
        with open(OPENCLAW_CONFIG, encoding="utf-8") as config_file:
            config = json.load(config_file)
    except (OSError, ValueError, json.JSONDecodeError):
        return behavior
    if not isinstance(config, dict):
        return behavior

    session = config.get("session")
    agents = config.get("agents")
    agent_defaults = agents.get("defaults") if isinstance(agents, dict) else None
    channels = config.get("channels")
    imessage = channels.get("imessage") if isinstance(channels, dict) else None
    typing_mode = (
        _health_text(session.get("typingMode"), 24)
        if isinstance(session, dict) else None
    )
    if typing_mode is None and isinstance(agent_defaults, dict):
        typing_mode = _health_text(agent_defaults.get("typingMode"), 24)
    behavior.update({
        "available": True,
        "typing_mode": typing_mode,
        # OpenClaw enables these unless the channel setting is explicitly false.
        "send_read_receipts": not (
            isinstance(imessage, dict)
            and imessage.get("sendReadReceipts") is False
        ),
    })
    return behavior


def _apple_message_time(value):
    """Convert a Messages database timestamp to UTC ISO format."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    scale = 1_000_000_000 if abs(value) > 1_000_000_000_000 else 1
    apple_epoch = datetime(2001, 1, 1, tzinfo=timezone.utc)
    try:
        return (apple_epoch + timedelta(seconds=value / scale)).isoformat()
    except (OverflowError, ValueError):
        return None


def _apple_message_seconds(value):
    """Normalize a Messages timestamp to seconds since Apple's 2001 epoch."""
    if not isinstance(value, (int, float)) or isinstance(value, bool) or value <= 0:
        return None
    scale = 1_000_000_000 if abs(value) > 1_000_000_000_000 else 1
    return value / scale


def _nearest_rank_percentile(values, percentile):
    """Return a deterministic nearest-rank percentile from sorted milliseconds."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(len(ordered) * percentile) - 1)
    return ordered[index]


def _imessage_ingress_timing(rows, samples, observed_at):
    """Join bounded ingress metadata; never infer Apple database arrival time."""
    result = {
        "available": False,
        "state": "unavailable",
        "window_hours": 4,
        "truncated": False,
        "sample_count": 0,
        "last_observed_at": None,
        "last_observed_age_seconds": None,
        "latest_sent_to_ingress_ms": None,
        "sent_to_ingress_p95_ms": None,
        "reply_sample_count": 0,
        "latest_ingress_to_reply_ms": None,
        "ingress_to_reply_p95_ms": None,
    }
    if not rows:
        return result
    now_ms = observed_at.timestamp() * 1000
    deadline = time.monotonic() + 2
    try:
        connection = sqlite3.connect(
            Path(INGRESS_DB).resolve().as_uri() + "?mode=ro", uri=True, timeout=1,
        )
        try:
            connection.set_progress_handler(lambda: int(time.monotonic() > deadline), 1000)
            records = connection.execute(
                """
                SELECT event_id, received_at
                  FROM channel_ingress_events
                 WHERE channel_id = 'imessage' AND received_at BETWEEN ? AND ?
                 ORDER BY received_at DESC LIMIT 1001
                """,
                (int(now_ms - 4 * 3600 * 1000), int(now_ms)),
            ).fetchall()
        finally:
            connection.close()
    except (OSError, ValueError, sqlite3.Error):
        return result
    result.update(available=True, state="unverified", truncated=len(records) > 1000)
    received_by_guid = {}
    duplicates = set()
    for guid, received_at in records[:1000]:
        if guid in received_by_guid:
            duplicates.add(guid)
        received_by_guid[guid] = received_at
    for guid in duplicates:
        received_by_guid.pop(guid, None)
    matches = {}
    for row in rows:
        received_at = received_by_guid.get(row["guid"])
        if row["is_from_me"] or received_at is None:
            continue
        sent_at = (row["seconds"] + 978307200) * 1000
        if not isinstance(received_at, (int, float)) or not sent_at <= received_at <= now_ms:
            continue
        matches[row["guid"]] = (received_at, received_at - sent_at)
    if not matches:
        return result
    latest_received, latest_delay = max(matches.values())
    age = (now_ms - latest_received) / 1000
    state = "stale" if age > IMESSAGE_INGRESS_FRESH_SECONDS else (
        "delayed" if latest_delay > IMESSAGE_INGRESS_SLOW_MS else "recent"
    )
    result.update({
        "state": state,
        "sample_count": len(matches),
        "last_observed_at": datetime.fromtimestamp(latest_received / 1000, timezone.utc).isoformat(),
        "last_observed_age_seconds": round(age, 1),
        "latest_sent_to_ingress_ms": round(latest_delay, 1),
        "sent_to_ingress_p95_ms": round(_nearest_rank_percentile(
            [delay for received, delay in matches.values()], 0.95,
        ), 1),
    })
    replies = []
    for sample in samples:
        match = matches.get(sample["inbound_guid"])
        if match is not None:
            response_ms = (sample["response_seconds"] + 978307200) * 1000
            delay = response_ms - match[0]
            if 0 <= delay <= IMESSAGE_MAX_RESPONSE_MS:
                replies.append((response_ms, delay))
    if replies:
        result.update({
            "reply_sample_count": len(replies),
            "latest_ingress_to_reply_ms": round(max(replies)[1], 1),
            "ingress_to_reply_p95_ms": round(_nearest_rank_percentile(
                [delay for response, delay in replies], 0.95,
            ), 1),
        })
    return result


def _imessage_response_latency(window_hours=IMESSAGE_RESPONSE_WINDOW_HOURS, now=None):
    """Summarize privacy-safe direct-chat sender-timestamp-to-response latency.

    A response must be a successful outbound iMessage whose native reply link
    targets an inbound message in the same direct chat. This excludes unlinked
    proactive sends and counts only the first message of multipart responses;
    linked manual replies are indistinguishable from OpenClaw replies. Consecutive
    inbound messages form one turn, measured from the final inbound.
    """
    result = {
        "available": False,
        "window_hours": int(window_hours),
        "sample_count": 0,
        "latest_ms": None,
        "median_ms": None,
        "p95_ms": None,
        "over_120s_count": 0,
        "pending_turn_count": 0,
        "unmatched_turn_count": 0,
        "latest_received_at": None,
        "latest_response_at": None,
        "ingress": None,
    }
    if not MESSAGES_DB or not os.path.exists(MESSAGES_DB):
        return result

    observed_at = now or datetime.now(timezone.utc)
    if observed_at.tzinfo is None:
        observed_at = observed_at.replace(tzinfo=timezone.utc)
    else:
        observed_at = observed_at.astimezone(timezone.utc)
    apple_epoch = datetime(2001, 1, 1, tzinfo=timezone.utc)
    now_seconds = (observed_at - apple_epoch).total_seconds()
    cutoff_seconds = now_seconds - max(1, int(window_hours)) * 60 * 60
    max_response_seconds = IMESSAGE_MAX_RESPONSE_MS / 1000

    try:
        connection = sqlite3.connect(
            f"file:{MESSAGES_DB}?mode=ro", uri=True, timeout=1,
        )
        try:
            rows = connection.execute(
                """
                SELECT c.ROWID, m.ROWID, m.guid, m.reply_to_guid, m.date,
                       m.is_from_me, m.is_sent, m.error, m.is_finished
                  FROM message AS m
                  JOIN chat_message_join AS cmj ON cmj.message_id = m.ROWID
                  JOIN chat AS c ON c.ROWID = cmj.chat_id
                 WHERE c.style = ?
                   AND m.service = 'iMessage'
                   AND m.date > 0
                   AND COALESCE(m.item_type, 0) = 0
                   AND COALESCE(m.is_empty, 0) = 0
                   AND COALESCE(m.is_system_message, 0) = 0
                   AND (
                        COALESCE(m.associated_message_type, 0) = 0
                        OR (m.is_from_me = 1 AND m.associated_message_type = 100
                            AND NULLIF(m.reply_to_guid, '') IS NOT NULL)
                   )
                   AND COALESCE(m.is_finished, 0) = 1
                   AND (
                        m.date BETWEEN ? AND ?
                        OR m.date BETWEEN ? AND ?
                   )
                """,
                (
                    IMESSAGE_DIRECT_CHAT_STYLE,
                    int(cutoff_seconds), int(now_seconds),
                    int(cutoff_seconds * 1_000_000_000),
                    int(now_seconds * 1_000_000_000),
                ),
            ).fetchall()
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return result

    normalized = []
    for (
        chat_id, row_id, guid, reply_to_guid, raw_date,
        is_from_me, is_sent, error, is_finished,
    ) in rows:
        message_seconds = _apple_message_seconds(raw_date)
        if (
            message_seconds is None
            or message_seconds < cutoff_seconds
            or message_seconds > now_seconds
        ):
            continue
        normalized.append({
            "chat_id": chat_id,
            "row_id": row_id,
            "guid": guid,
            "reply_to_guid": reply_to_guid,
            "seconds": message_seconds,
            "is_from_me": bool(is_from_me),
            "is_sent": bool(is_sent),
            "error": int(error or 0),
            "is_finished": bool(is_finished),
        })
    normalized.sort(key=lambda row: (row["chat_id"], row["seconds"], row["row_id"]))

    samples = []
    pending_by_chat = {}
    unmatched = 0
    for row in normalized:
        chat_id = row["chat_id"]
        pending = pending_by_chat.get(chat_id, [])
        if not row["is_from_me"]:
            if pending and row["seconds"] - pending[-1]["seconds"] > max_response_seconds:
                unmatched += 1
                pending = []
            pending.append(row)
            pending_by_chat[chat_id] = pending
            continue

        if not pending or not row["is_sent"] or row["error"] or not row["is_finished"]:
            continue
        pending_guids = {item["guid"] for item in pending if item["guid"]}
        if not row["reply_to_guid"] or row["reply_to_guid"] not in pending_guids:
            unmatched += 1
            pending_by_chat[chat_id] = []
            continue

        inbound = pending[-1]
        latency_ms = (row["seconds"] - inbound["seconds"]) * 1000
        if 0 < latency_ms <= IMESSAGE_MAX_RESPONSE_MS:
            samples.append({
                "inbound_guid": inbound["guid"],
                "latency_ms": latency_ms,
                "received_seconds": inbound["seconds"],
                "response_seconds": row["seconds"],
                "response_row_id": row["row_id"],
            })
        else:
            unmatched += 1
        pending_by_chat[chat_id] = []

    pending_count = 0
    for pending in pending_by_chat.values():
        if not pending:
            continue
        if now_seconds - pending[-1]["seconds"] <= max_response_seconds:
            pending_count += 1
        else:
            unmatched += 1

    result["available"] = True
    result["pending_turn_count"] = pending_count
    result["unmatched_turn_count"] = unmatched
    result["ingress"] = _imessage_ingress_timing(normalized, samples, observed_at)
    if not samples:
        return result

    values = sorted(sample["latency_ms"] for sample in samples)
    middle = len(values) // 2
    median = (
        values[middle]
        if len(values) % 2
        else (values[middle - 1] + values[middle]) / 2
    )
    latest = max(samples, key=lambda sample: (
        sample["response_seconds"], sample["response_row_id"],
    ))
    result.update({
        "sample_count": len(values),
        "latest_ms": round(latest["latency_ms"], 1),
        "median_ms": round(median, 1),
        "p95_ms": round(_nearest_rank_percentile(values, 0.95), 1),
        "over_120s_count": sum(
            1 for value in values if value > IMESSAGE_SLOW_RESPONSE_MS
        ),
        "latest_received_at": _apple_message_time(latest["received_seconds"]),
        "latest_response_at": _apple_message_time(latest["response_seconds"]),
    })
    return result


def _latest_imessage_delivery():
    """Read the latest outbound iMessage result without message or recipient data."""
    delivery = {
        "available": False,
        "sent_at": None,
        "delivered_at": None,
        "delivered": None,
        "sent": None,
        "has_error": None,
        "latency_ms": None,
    }
    try:
        connection = sqlite3.connect(
            f"file:{MESSAGES_DB}?mode=ro", uri=True, timeout=1,
        )
        try:
            row = connection.execute(
                """
                SELECT date, date_delivered, is_delivered, is_sent, error
                FROM message
                WHERE is_from_me = 1
                  AND service = 'iMessage'
                  AND COALESCE(item_type, 0) = 0
                  AND COALESCE(is_empty, 0) = 0
                ORDER BY date DESC
                LIMIT 1
                """
            ).fetchone()
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return delivery

    delivery["available"] = True
    if not row:
        return delivery

    sent_raw, delivered_raw, is_delivered, is_sent, error = row
    delivery["sent_at"] = _apple_message_time(sent_raw)
    delivery["delivered_at"] = _apple_message_time(delivered_raw)
    delivery["delivered"] = bool(is_delivered)
    delivery["sent"] = bool(is_sent)
    delivery["has_error"] = bool(error)
    if (
        isinstance(sent_raw, (int, float))
        and isinstance(delivered_raw, (int, float))
        and delivered_raw > sent_raw > 0
    ):
        scale = 1_000_000_000 if abs(sent_raw) > 1_000_000_000_000 else 1
        delivery["latency_ms"] = round((delivered_raw - sent_raw) * 1000 / scale, 1)
    return delivery


def fetch_imessage_health():
    """Probe the live OpenClaw iMessage channel and native imsg bridge."""
    now = datetime.now(timezone.utc).timestamp()
    with _imessage_health_lock:
        cached = _imessage_health_cache["data"]
        if cached is not None and (now - _imessage_health_cache["ts"]) < IMESSAGE_HEALTH_CACHE_TTL:
            return cached

        imsg_status = _run_json_probe([IMSG_BIN, "status", "--json"], timeout=5)
        behavior = _imessage_runtime_behavior()
        delivery = _latest_imessage_delivery()
        response_latency = _imessage_response_latency()
        gateway_live = _gateway_is_live()
        gateway_pid = _gateway_launchd_pid()
        worker_count = _gateway_imsg_worker_count(gateway_pid)
        gateway = {
            "available": gateway_live or gateway_pid is not None,
            "enabled": gateway_pid is not None,
            "configured": gateway_pid is not None,
            "running": gateway_live,
            "probe_ok": worker_count > 0,
            "private_api": _health_bool(imsg_status.get("advanced_features")) if imsg_status else None,
            "v2_ready": _health_bool(imsg_status.get("v2_ready")) if imsg_status else None,
            "restart_pending": None,
            "reconnect_attempts": None,
            "has_error": not gateway_live or worker_count == 0,
            "worker_count": worker_count,
            "last_start_at": None,
            "last_probe_at": int(datetime.now(timezone.utc).timestamp() * 1000),
        }

        imsg = {
            "available": imsg_status is not None,
            "version": _health_text(imsg_status.get("version")) if imsg_status else None,
            "basic_features": _health_bool(imsg_status.get("basic_features")) if imsg_status else None,
            "advanced_features": _health_bool(imsg_status.get("advanced_features")) if imsg_status else None,
            "v2_ready": _health_bool(imsg_status.get("v2_ready")) if imsg_status else None,
            "bridge_version": _health_int(imsg_status.get("bridge_version")) if imsg_status else None,
            "sip": _health_text(imsg_status.get("sip"), 24) if imsg_status else None,
            "typing_indicators": _health_bool(imsg_status.get("typing_indicators")) if imsg_status else None,
            "read_receipts": _health_bool(imsg_status.get("read_receipts")) if imsg_status else None,
        }

        gateway_down = gateway["running"] is False or gateway["probe_ok"] is False
        gateway_healthy = (
            gateway["available"]
            and gateway["enabled"] is not False
            and gateway["configured"] is True
            and gateway["running"] is True
            and gateway["probe_ok"] is True
            and gateway["private_api"] is True
            and gateway["v2_ready"] is True
            and not gateway["has_error"]
            and gateway["restart_pending"] is not True
        )
        imsg_down = imsg["available"] and imsg["basic_features"] is False
        imsg_healthy = (
            imsg["available"]
            and imsg["basic_features"] is True
            and imsg["advanced_features"] is True
            and imsg["v2_ready"] is True
        )

        if gateway_down or imsg_down:
            status = "down"
        elif gateway_healthy and imsg_healthy:
            status = "healthy"
        elif gateway["available"] or imsg["available"]:
            status = "degraded"
        else:
            status = "unknown"

        component_status = status
        inbound_state = (response_latency.get("ingress") or {}).get("state")
        if status == "healthy" and inbound_state != "recent":
            status = "degraded" if inbound_state == "delayed" else "unknown"

        data = {
            "status": status,
            "component_status": component_status,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "gateway": gateway,
            "imsg": imsg,
            "behavior": behavior,
            "last_delivery": delivery,
            "response_latency": response_latency,
        }
        _imessage_health_cache["data"] = data
        _imessage_health_cache["ts"] = now
        return data


CRON_DB_PATH = os.path.expanduser("~/.openclaw/state/openclaw.sqlite")
CRON_STORE_KEY = os.path.expanduser("~/.openclaw/cron/jobs.json")

def get_cron_job_names():
    try:
        connection = connect_cron(CRON_DB_PATH, timeout=1)
        try:
            rows = connection.execute(
                "SELECT job_id, name FROM cron_jobs WHERE store_key = ?",
                (CRON_STORE_KEY,),
            ).fetchall()
            return {job_id: name.strip() for job_id, name in rows
                    if isinstance(name, str) and name.strip()}
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return {}

def get_triage_outcome(job_id, now=None):
    if job_id not in triage.OWNER_JOBS.values():
        return None
    now = now or datetime.now(triage.TIME_ZONE)
    now = now.astimezone(triage.TIME_ZONE)
    handoff, baseline = triage.load_triage_handoff(
        now, db_path=Path(CRON_DB_PATH), job_id=job_id, store_key=CRON_STORE_KEY,
    )
    status, label = "unavailable", "Handoff unavailable"
    if handoff.get("status") != "ok":
        reason = handoff.get("reason")
        if reason == "triage_run_in_progress":
            status, label = "pending", "Triage running"
        elif reason == "same_day_handoff_missing":
            expected_hour = 7 if job_id == triage.OWNER_JOBS["julia"] else 8
            if now.hour < expected_hour:
                status, label = "pending", "Awaiting today's handoff"
            else:
                label = "Today's handoff missing"
        elif reason == "invalid_handoff":
            label = "Handoff invalid"
        elif reason == "triage_run_failed":
            label = "Triage failed"
        elif reason == "database_unavailable":
            label = "Handoff store unavailable"
    elif (
        handoff.get("handoffStatus") != "ok"
        or handoff.get("cleanupVerified") is not True
        or baseline is None
        or handoff.get("errorCount", 0)
        or handoff.get("outcomes", {}).get("status") != "ok"
    ):
        status, label = "partial", "Triage partial / review needed"
    else:
        status, label = "verified", "Triage handoff verified"
    return {"status": status, "label": label, "date": now.date().isoformat()}


def get_upcoming_cron_jobs():
    """Read the live SQLite cron store and return upcoming scheduled runs."""
    try:
        connection = connect_cron(CRON_DB_PATH, timeout=1)
        try:
            rows = connection.execute(
                """
                SELECT job_id, name, schedule_kind, schedule_expr, at, every_ms,
                       next_run_at_ms, last_run_status, consecutive_errors,
                       delete_after_run
                  FROM cron_jobs
                 WHERE store_key = ? AND enabled = 1
                 ORDER BY next_run_at_ms IS NULL, next_run_at_ms, sort_order, job_id
                """,
                (CRON_STORE_KEY,),
            ).fetchall()
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return []

    jobs = []
    for (
        job_id, name, schedule_kind, schedule_expr, at, every_ms,
        next_run_ms, last_status, consecutive_errors, delete_after_run,
    ) in rows:
        schedule_value = schedule_expr or at or (
            f"every {every_ms}ms" if every_ms is not None else ""
        )
        jobs.append({
            "id": job_id or "",
            "name": name or "",
            "schedule_kind": schedule_kind or "",
            "schedule_expr": schedule_value,
            "next_run_ms": next_run_ms,
            "last_status": last_status,
            "consecutive_errors": consecutive_errors or 0,
            "delete_after_run": bool(delete_after_run),
            "triage_outcome": get_triage_outcome(job_id),
        })
    return jobs


class DashboardHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        sys.stderr.write(f"{self.address_string()} {args[0]}\n")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = parse_qs(parsed.query)

        if path == "/":
            self._serve_html()
        elif path == "/api/data":
            hours = 24
            try:
                hours = int(qs.get("hours", ["24"])[0])
            except (ValueError, IndexError):
                pass
            self._serve_data(hours)
        elif path == "/api/current":
            self._serve_current()
        elif path == "/api/services":
            self._respond(200, {"services": cached_services(), "finance": finance_health()})
        elif path == "/api/cron":
            self._respond(200, {"jobs": get_upcoming_cron_jobs()})
        elif path == "/api/imessage-health":
            self._respond(200, fetch_imessage_health())
        elif path == "/api/gateway-usage":
            data = fetch_gateway_usage()
            if data:
                self._respond(200, data)
            else:
                self._respond(503, {"error": "gateway usage unavailable"})
        else:
            self._respond(404, {"error": "not found"})

    def _respond(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _serve_data(self, hours):
        records, clamped_hours = load_snapshots(hours)
        ccusage = load_ccusage()
        self._respond(200, {
            "meta": {
                "hours": clamped_hours,
                "count": len(records),
                "downsampled": clamped_hours > DOWNSAMPLE_THRESHOLD_HOURS,
            },
            "snapshots": records,
            "ccusage": ccusage,
            "cron_names": get_cron_job_names(),
        })

    def _serve_current(self):
        records, _ = load_snapshots(24)
        if records:
            self._respond(200, records[-1])
        else:
            self._respond(200, {"error": "no data", "timestamp": None})

    def _serve_html(self):
        body = DASHBOARD_HTML.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True


def run():
    server = ThreadedHTTPServer(("0.0.0.0", PORT), DashboardHandler)
    print(f"Usage Dashboard running on http://0.0.0.0:{PORT}", flush=True)
    print(f"  Data dir: {HISTORY_DIR}", flush=True)
    print(f"  Access via Tailscale IP or localhost", flush=True)

    def shutdown(signum, frame):
        print(f"\nShutting down (signal {signum})...", flush=True)
        # Run shutdown in a thread to avoid deadlock with serve_forever's lock
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        print("Server stopped.", flush=True)
        sys.exit(0)


# ---------------------------------------------------------------------------
# Embedded HTML Dashboard
# ---------------------------------------------------------------------------

DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OpenClaw Usage Dashboard</title>
<link rel="icon" href="data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'><text y='.9em' font-size='90'>📊</text></svg>">
<script src="https://cdn.jsdelivr.net/npm/chart.js@4"></script>
<script src="https://cdn.jsdelivr.net/npm/luxon@3"></script>
<script src="https://cdn.jsdelivr.net/npm/chartjs-adapter-luxon@1"></script>
<noscript><p style="color:#f87171;text-align:center;margin:2rem">JavaScript required.</p></noscript>
<style>
:root{--bg:#0f1117;--surface:#1a1d27;--border:#2a2d3a;--text:#e4e4e7;--muted:#9ca3af;--green:#22c55e;--amber:#f59e0b;--red:#ef4444;--blue:#3b82f6;--purple:#8b5cf6;--cyan:#06b6d4}
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;background:var(--bg);color:var(--text);padding:1rem;max-width:1400px;margin:0 auto}

/* Header */
.header{display:flex;align-items:center;justify-content:space-between;margin-bottom:1rem;flex-wrap:wrap;gap:0.5rem}
.header h1{font-size:1.15rem;font-weight:600}
.header-right{display:flex;align-items:center;gap:1rem}
.stale-warn{font-size:0.75rem;color:var(--red);font-weight:500;display:none}
.last-update{font-size:0.7rem;color:var(--muted)}

/* Controls */
.controls{display:flex;gap:0.5rem;margin-bottom:1rem;flex-wrap:wrap}
.controls button{background:var(--surface);border:1px solid var(--border);color:var(--text);padding:0.35rem 0.9rem;border-radius:6px;cursor:pointer;font-size:0.78rem;transition:all 0.15s}
.controls button:hover{border-color:var(--blue)}
.controls button.active{background:var(--blue);border-color:var(--blue);color:#fff}

/* Gauge row */
.gauges{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:0.75rem;margin-bottom:1rem}
.gauge{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:1rem;text-align:center}
.gauge-ring{position:relative;width:100px;height:100px;margin:0 auto 0.5rem}
.gauge-ring svg{transform:rotate(-90deg)}
.gauge-ring .track{fill:none;stroke:var(--border);stroke-width:8}
.gauge-ring .fill{fill:none;stroke-width:8;stroke-linecap:round;transition:stroke-dashoffset 0.6s ease}
.gauge-pct{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);font-size:1.4rem;font-weight:700}
.gauge-label{font-size:0.7rem;text-transform:uppercase;letter-spacing:0.05em;color:var(--muted);margin-bottom:0.15rem}
.gauge-sub{font-size:0.75rem;color:var(--muted)}
.gauge-pace{font-size:0.7rem;margin-top:0.35rem;font-weight:500}

/* Stat cards */
.stats{display:grid;grid-template-columns:repeat(auto-fit,minmax(140px,1fr));gap:0.75rem;margin-bottom:1rem}
.stat{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:0.85rem}
.stat-label{font-size:0.65rem;text-transform:uppercase;letter-spacing:0.05em;color:var(--muted);margin-bottom:0.2rem}
.stat-value{font-size:1.5rem;font-weight:700}
.stat-sub{font-size:0.75rem;color:var(--muted);margin-top:0.15rem}

/* Native iMessage health */
.health-card{background:var(--surface);border:1px solid var(--border);border-radius:10px;padding:0.9rem 1rem;margin-bottom:1rem}
.health-head{display:flex;align-items:flex-start;justify-content:space-between;gap:1rem;margin-bottom:0.8rem}
.health-title{font-size:0.85rem;font-weight:600;margin-bottom:0.15rem}
.health-summary{font-size:0.75rem;color:var(--muted)}
.health-state{display:inline-flex;align-items:center;padding:0.2rem 0.55rem;border-radius:999px;font-size:0.7rem;font-weight:600;white-space:nowrap}
.health-state-healthy{background:rgba(34,197,94,0.15);color:var(--green)}
.health-state-degraded{background:rgba(245,158,11,0.15);color:var(--amber)}
.health-state-down{background:rgba(239,68,68,0.15);color:var(--red)}
.health-state-unknown{background:rgba(156,163,175,0.12);color:var(--muted)}
.health-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:0.65rem}
.health-metric{background:rgba(255,255,255,0.025);border:1px solid rgba(255,255,255,0.04);border-radius:7px;padding:0.65rem}
.health-label{display:block;font-size:0.62rem;text-transform:uppercase;letter-spacing:0.05em;color:var(--muted);margin-bottom:0.2rem}
.health-value{display:block;font-size:0.76rem;font-weight:500;line-height:1.35}
.health-value-good{color:var(--green)}
.health-value-warn{color:var(--amber)}
.health-value-bad{color:var(--red)}
.health-foot{font-size:0.68rem;color:var(--muted);margin-top:0.6rem}
@media(max-width:800px){.health-grid{grid-template-columns:1fr 1fr}}
@media(max-width:480px){.health-grid{grid-template-columns:1fr}.health-head{align-items:center}}

/* Charts */
.charts-grid{display:grid;grid-template-columns:1fr 1fr;gap:0.75rem;margin-bottom:1rem}
@media(max-width:800px){.charts-grid{grid-template-columns:1fr}}
.chart-box{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:0.85rem}
.chart-box.full{grid-column:1/-1}
.chart-box h2{font-size:0.8rem;font-weight:600;margin-bottom:0.5rem;color:var(--muted)}
.chart-wrap{position:relative;width:100%;height:220px}

/* Cron table */
.cron-section{background:var(--surface);border:1px solid var(--border);border-radius:8px;padding:0.85rem;margin-bottom:1rem}
.cron-section h2{font-size:0.8rem;font-weight:600;margin-bottom:0.5rem;color:var(--muted)}
.cron-table{width:100%;border-collapse:collapse;font-size:0.78rem}
.cron-table th{text-align:left;padding:0.4rem 0.6rem;border-bottom:1px solid var(--border);color:var(--muted);font-weight:500;font-size:0.7rem;text-transform:uppercase;letter-spacing:0.04em}
.cron-table td{padding:0.4rem 0.6rem;border-bottom:1px solid rgba(255,255,255,0.03)}
.cron-table tr:last-child td{border-bottom:none}
.badge{display:inline-block;padding:0.1rem 0.45rem;border-radius:4px;font-size:0.7rem;font-weight:500}
.badge-ok{background:rgba(34,197,94,0.15);color:var(--green)}
.badge-err{background:rgba(239,68,68,0.15);color:var(--red)}
.badge-prior{background:rgba(148,163,184,0.12);color:var(--muted)}

.loading{text-align:center;color:var(--muted);padding:2rem}
.error-banner{background:rgba(239,68,68,0.1);border:1px solid rgba(239,68,68,0.3);border-radius:8px;padding:0.75rem;color:var(--red);font-size:0.8rem;margin-bottom:1rem;display:none}
</style>
</head>
<body>

<div class="header">
  <h1>OpenClaw Usage</h1>
  <div class="header-right">
    <span class="stale-warn" id="staleWarn">Data stale</span>
    <span class="last-update" id="lastUpdate"></span>
  </div>
</div>

<div class="error-banner" id="errorBanner"></div>

<div class="controls" id="timeControls">
  <button data-hours="6">6h</button>
  <button data-hours="24">24h</button>
  <button data-hours="168">7d</button>
  <button data-hours="720" class="active">30d</button>
</div>

<div class="last-update" id="financeHealth" role="status"></div>
<div class="last-update" id="utilizationHealth" role="status"></div>
<!-- Utilization gauges -->
<div class="gauges" id="gauges"><div class="loading">Loading...</div></div>

<!-- Stat cards -->
<div class="stats" id="stats"></div>

<!-- Native iMessage health -->
<section class="health-card" id="imessageHealthCard" aria-labelledby="imessageHealthTitle">
  <div class="health-head">
    <div>
      <h2 class="health-title" id="imessageHealthTitle">Native iMessage Health</h2>
      <div class="health-summary" id="imessageHealthSummary">Checking the delivery path...</div>
    </div>
    <span class="health-state health-state-unknown" id="imessageHealthState" role="status" aria-live="polite">Checking</span>
  </div>
  <div class="health-grid">
    <div class="health-metric"><span class="health-label">OpenClaw channel</span><span class="health-value" id="imessageChannel">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Message behavior</span><span class="health-value" id="imessageFeatures">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Last outbound</span><span class="health-value" id="imessageDelivery">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Last observed inbound</span><span class="health-value" id="imessageInbound">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Sent → OpenClaw ingress</span><span class="health-value" id="imessageIngressTiming">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Ingress → linked reply</span><span class="health-value" id="imessageReplyTiming">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Latest sent → linked reply</span><span class="health-value" id="imessageResponseLatest">Checking...</span></div>
    <div class="health-metric"><span class="health-label">7-day direct response</span><span class="health-value" id="imessageResponseWindow">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Slow / unresolved</span><span class="health-value" id="imessageResponseTail">Checking...</span></div>
    <div class="health-metric"><span class="health-label">Runtime</span><span class="health-value" id="imessageRuntime">Checking...</span></div>
  </div>
  <div class="health-foot" id="imessageHealthFoot">Waiting for the first probe</div>
</section>

<!-- Charts -->
<div class="charts-grid">
  <div class="chart-box full" id="utilBox"><h2>Utilization Over Time</h2><div class="chart-wrap"><canvas id="utilChart"></canvas></div></div>
  <div class="chart-box" id="tokenJobBox"><h2>Tokens by Job</h2><div class="chart-wrap"><canvas id="tokenJobChart"></canvas></div></div>
  <div class="chart-box" id="tokenTimeBox"><h2>Token Usage Over Time</h2><div class="chart-wrap"><canvas id="tokenTimeChart"></canvas></div></div>
  <div class="chart-box full" id="activityBox"><h2>Activity</h2><div class="chart-wrap"><canvas id="activityChart"></canvas></div></div>
  <div class="chart-box" id="costBox" style="display:none"><h2>Cost Over Time</h2><div class="chart-wrap"><canvas id="costChart"></canvas></div></div>
  <div class="chart-box" id="modelBox" style="display:none"><h2>Model Split</h2><div class="chart-wrap"><canvas id="modelChart"></canvas></div></div>
  <div class="chart-box" id="toolBox" style="display:none"><h2>Tool Usage</h2><div class="chart-wrap"><canvas id="toolChart"></canvas></div></div>
</div>

<!-- LaunchAgent services -->
<div class="cron-section">
  <h2>LaunchAgent Services</h2>
  <table class="cron-table" id="servicesTable">
    <thead><tr><th>Service</th><th>Status</th><th>Log Activity (not last run)</th><th>Schedule / Next Slot</th><th>Last Exit</th></tr></thead>
    <tbody id="servicesBody"><tr><td colspan="5" class="loading">Loading...</td></tr></tbody>
  </table>
</div>

<!-- Cron job table -->
<div class="cron-section">
  <h2>Recent Cron Runs</h2>
  <table class="cron-table" id="cronTable">
    <thead><tr><th>Job</th><th>Status</th><th>Delivered</th><th>Model</th><th>Duration</th><th>Trend</th><th>Tokens</th><th>Time</th></tr></thead>
    <tbody id="cronBody"><tr><td colspan="8" class="loading">Loading...</td></tr></tbody>
  </table>
</div>

<!-- Upcoming cron jobs -->
<div class="cron-section">
  <h2>Upcoming Cron Jobs</h2>
  <table class="cron-table" id="upcomingTable">
    <thead><tr><th>Job</th><th>Next Run</th><th>Last</th><th>Type</th></tr></thead>
    <tbody id="upcomingBody"><tr><td colspan="4" class="loading">Loading...</td></tr></tbody>
  </table>
</div>

<script>
const C = { green:'#22c55e', amber:'#f59e0b', red:'#ef4444', blue:'#3b82f6', purple:'#8b5cf6', cyan:'#06b6d4', orange:'#f97316', pink:'#ec4899', muted:'#9ca3af', grid:'rgba(255,255,255,0.05)' };
let charts = {};
let currentHours = 720;

// ── Helpers ──

function utilColor(pct) {
  if (pct == null) return C.muted;
  return pct < 50 ? C.green : pct < 80 ? C.amber : C.red;
}

function paceLabel(pct, resetsAt) {
  if (pct == null || !resetsAt) return '';
  const hoursLeft = Math.max(0, (new Date(resetsAt) - Date.now()) / 3600000);
  if (hoursLeft <= 0) return 'resetting...';
  // Simple pace: if you'd hit 100% before reset at current rate
  const rate = pct / Math.max(1, (5 - hoursLeft)); // rough estimate for 5h window
  if (pct < 30) return '<span style="color:' + C.green + '">chill</span>';
  if (pct < 70) return '<span style="color:' + C.amber + '">on track</span>';
  return '<span style="color:' + C.red + '">hot</span>';
}

function countdown(resetsAt) {
  if (!resetsAt) return '';
  const diff = new Date(resetsAt) - Date.now();
  if (diff <= 0) return 'resetting...';
  const h = Math.floor(diff / 3600000);
  const m = Math.floor((diff % 3600000) / 60000);
  return h > 0 ? h + 'h ' + m + 'm' : m + 'm';
}

function fmtTokens(n) {
  if (n == null || n === 0) return '0';
  if (n >= 1e6) return (n/1e6).toFixed(1) + 'M';
  if (n >= 1e3) return (n/1e3).toFixed(1) + 'K';
  return String(n);
}

function fmtDuration(ms) {
  if (!ms) return '-';
  if (ms < 1000) return ms + 'ms';
  const s = ms / 1000;
  if (s < 60) return s.toFixed(1) + 's';
  return Math.floor(s/60) + 'm ' + Math.round(s%60) + 's';
}

function fmtTime(ts) {
  if (!ts) return '-';
  const d = typeof ts === 'number' ? new Date(ts) : new Date(ts);
  return d.toLocaleTimeString([], { hour:'2-digit', minute:'2-digit' });
}

function shortJobId(id) {
  if (!id) return '?';
  // Trim UUID-style prefixes, keep readable part
  return id.replace(/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/, id.slice(0,8))
            .replace(/-0001$/, '');
}

let cronNameMap = {};

function jobTitle(job) {
  const identifier = job.id || job.job_id || '';
  const name = job.name || cronNameMap[identifier];
  return typeof name === 'string' && name.trim() ? name.trim() : shortJobId(identifier);
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, character => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[character]));
}

function setImessageMetric(id, text, tone) {
  const el = document.getElementById(id);
  el.textContent = text;
  el.className = 'health-value' + (tone ? ' health-value-' + tone : '');
}

function responseLatencyTone(ms) {
  if (ms == null) return '';
  if (ms <= 60000) return 'good';
  if (ms <= 120000) return 'warn';
  return 'bad';
}

async function refreshImessageHealth() {
  const stateEl = document.getElementById('imessageHealthState');
  const summaryEl = document.getElementById('imessageHealthSummary');
  const footEl = document.getElementById('imessageHealthFoot');
  try {
    const r = await fetch('/api/imessage-health');
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    const allowedStates = ['healthy', 'degraded', 'down', 'unknown'];
    const state = allowedStates.includes(d.status) ? d.status : 'unknown';
    const stateMeta = {
      healthy: ['Recent ingress', 'Components ready; a recent inbound message reached OpenClaw. Not a continuous APNs guarantee.'],
      degraded: ['Degraded', 'The native path is available, but one capability is unverified.'],
      down: ['Down', 'The OpenClaw channel or native iMessage bridge is not ready.'],
      unknown: ['Unknown', 'Native iMessage health could not be fully verified.'],
    }[state];
    stateEl.textContent = stateMeta[0];
    stateEl.className = 'health-state health-state-' + state;
    summaryEl.textContent = stateMeta[1];
    if (d.component_status === 'healthy' && state !== 'healthy') {
      summaryEl.textContent = state === 'degraded'
        ? 'Components ready; the latest observed inbound took over 30 seconds to reach OpenClaw.'
        : 'Components ready; recent inbound delivery is unverified. Quiet chat is not an outage.';
    }

    const g = d.gateway || {};
    if (!g.available) {
      setImessageMetric('imessageChannel', 'Unavailable', 'warn');
    } else if (g.running === false || g.enabled === false || g.configured === false) {
      setImessageMetric('imessageChannel', 'Stopped or disabled', 'bad');
    } else if (g.probe_ok === true) {
      const needsAttention = g.has_error || g.restart_pending === true;
      setImessageMetric('imessageChannel', 'Running · RPC worker attached', needsAttention ? 'warn' : 'good');
    } else {
      setImessageMetric('imessageChannel', 'Running · probe unverified', 'warn');
    }

    const behavior = d.behavior || {};
    if (!behavior.available) {
      setImessageMetric('imessageFeatures', 'Configuration unavailable', 'warn');
    } else {
      const typing = behavior.typing_mode ? 'Typing ' + behavior.typing_mode : 'Typing default';
      const receipts = behavior.send_read_receipts === true ? 'receipts on' : behavior.send_read_receipts === false ? 'receipts off' : 'receipts unknown';
      const featureTone = behavior.send_read_receipts != null ? 'good' : 'warn';
      setImessageMetric('imessageFeatures', typing + ' · ' + receipts, featureTone);
    }

    const i = d.imsg || {};

    const delivery = d.last_delivery || {};
    if (!delivery.available) {
      setImessageMetric('imessageDelivery', 'History unavailable', '');
    } else if (delivery.delivered === true) {
      const latency = delivery.latency_ms != null ? ' · ' + fmtDuration(delivery.latency_ms) : '';
      setImessageMetric('imessageDelivery', 'Delivered ' + fmtAgo(delivery.delivered_at || delivery.sent_at) + latency, 'good');
    } else if (delivery.has_error === true) {
      setImessageMetric('imessageDelivery', 'Failed ' + fmtAgo(delivery.sent_at), 'bad');
    } else if (delivery.sent === true) {
      setImessageMetric('imessageDelivery', 'Sent ' + fmtAgo(delivery.sent_at) + ' · awaiting receipt', 'warn');
    } else if (delivery.sent_at) {
      setImessageMetric('imessageDelivery', 'Queued ' + fmtAgo(delivery.sent_at), 'warn');
    } else {
      setImessageMetric('imessageDelivery', 'No outbound history', '');
    }

    const response = d.response_latency || {};
    const ingress = response.ingress || {};
    const inboundTone = ingress.state === 'recent' ? 'good' : 'warn';
    setImessageMetric('imessageInbound', ingress.last_observed_at
      ? fmtAgo(ingress.last_observed_at) + ' · ' + ingress.state
      : 'Unverified · no retained matching evidence', inboundTone);
    setImessageMetric('imessageIngressTiming', ingress.sample_count
      ? 'Latest ' + fmtDuration(ingress.latest_sent_to_ingress_ms) + ' · p95 ' + fmtDuration(ingress.sent_to_ingress_p95_ms) + ' · n=' + ingress.sample_count
      : 'No matched samples', ingress.sent_to_ingress_p95_ms > 30000 ? 'warn' : inboundTone);
    setImessageMetric('imessageReplyTiming', ingress.reply_sample_count
      ? 'Latest ' + fmtDuration(ingress.latest_ingress_to_reply_ms) + ' · p95 ' + fmtDuration(ingress.ingress_to_reply_p95_ms) + ' · n=' + ingress.reply_sample_count
      : 'No matched linked replies', '');
    if (!response.available) {
      setImessageMetric('imessageResponseLatest', 'History unavailable', '');
      setImessageMetric('imessageResponseWindow', 'History unavailable', '');
      setImessageMetric('imessageResponseTail', 'History unavailable', '');
    } else if (!response.sample_count) {
      setImessageMetric('imessageResponseLatest', 'No completed direct turns', '');
      setImessageMetric('imessageResponseWindow', 'No samples in window', '');
      const pending = response.pending_turn_count || 0;
      const unmatched = response.unmatched_turn_count || 0;
      setImessageMetric(
        'imessageResponseTail',
        pending + ' pending · ' + unmatched + ' unmatched',
        pending > 0 ? 'warn' : ''
      );
    } else {
      const latestAge = response.latest_response_at ? ' · ' + fmtAgo(response.latest_response_at) : '';
      setImessageMetric(
        'imessageResponseLatest',
        fmtDuration(response.latest_ms) + latestAge,
        responseLatencyTone(response.latest_ms)
      );
      setImessageMetric(
        'imessageResponseWindow',
        'Median ' + fmtDuration(response.median_ms) + ' · p95 ' + fmtDuration(response.p95_ms) + ' · n=' + response.sample_count,
        responseLatencyTone(response.p95_ms)
      );
      const slow = response.over_120s_count || 0;
      const pending = response.pending_turn_count || 0;
      const unmatched = response.unmatched_turn_count || 0;
      setImessageMetric(
        'imessageResponseTail',
        slow + ' over 2m · ' + pending + ' pending · ' + unmatched + ' unmatched',
        slow > 0 || pending > 0 ? 'warn' : 'good'
      );
    }

    if (i.available) {
      const version = i.version || 'unknown';
      const sip = i.sip || 'unknown';
      setImessageMetric('imessageRuntime', 'imsg ' + version + ' · SIP ' + sip, 'good');
    } else {
      setImessageMetric('imessageRuntime', 'imsg unavailable', 'warn');
    }

    let timing = 'Checked ' + fmtAgo(d.checked_at);
    if (g.last_probe_at) timing += ' · channel probe ' + fmtAgo(g.last_probe_at);
    if (response.available) timing += ' · direct reply links, 7-day window';
    timing += ' · ingress: retained 4h metadata, not Apple arrival time or model-only duration; linked manual replies may be included';
    if (ingress.truncated) timing += ' · ingress sample capped at 1,000';
    footEl.textContent = timing;
  } catch (e) {
    stateEl.textContent = 'Unknown';
    stateEl.className = 'health-state health-state-unknown';
    summaryEl.textContent = 'The native iMessage health endpoint is unavailable.';
    ['imessageChannel', 'imessageFeatures', 'imessageDelivery',
     'imessageInbound', 'imessageIngressTiming', 'imessageReplyTiming',
     'imessageResponseLatest', 'imessageResponseWindow', 'imessageResponseTail',
     'imessageRuntime']
      .forEach(id => setImessageMetric(id, 'Unavailable', ''));
    footEl.textContent = 'Probe request failed';
  }
}

async function fetchData(hours) {
  try {
    const r = await fetch('/api/data?hours=' + hours);
    if (!r.ok) throw new Error('HTTP ' + r.status);
    const d = await r.json();
    document.getElementById('errorBanner').style.display = 'none';
    return d;
  } catch (e) {
    document.getElementById('errorBanner').textContent = 'Failed to load data: ' + e.message;
    document.getElementById('errorBanner').style.display = 'block';
    return { snapshots: [], meta: {} };
  }
}

// ── SVG Gauge ──

function gaugeHTML(label, pct, resetsAt, sub) {
  const color = utilColor(pct);
  const circ = 2 * Math.PI * 42; // r=42
  const offset = circ - (circ * Math.min(pct || 0, 100) / 100);
  const pctText = pct != null ? pct.toFixed(1) + '%' : '?';
  const pace = paceLabel(pct, resetsAt);
  return `<div class="gauge">
    <div class="gauge-label">${label}</div>
    <div class="gauge-ring">
      <svg viewBox="0 0 100 100" width="100" height="100">
        <circle class="track" cx="50" cy="50" r="42"/>
        <circle class="fill" cx="50" cy="50" r="42"
          stroke="${color}" stroke-dasharray="${circ}" stroke-dashoffset="${offset}"/>
      </svg>
      <div class="gauge-pct" style="color:${color}">${pctText}</div>
    </div>
    <div class="gauge-sub">Resets in ${countdown(resetsAt)}</div>
    ${sub ? '<div class="gauge-sub">' + sub + '</div>' : ''}
    ${pace ? '<div class="gauge-pace">' + pace + '</div>' : ''}
  </div>`;
}

function usageGaugeHTML(label, pct, tokenCount, color) {
  const circ = 2 * Math.PI * 42;
  const offset = circ - (circ * Math.min(pct, 100) / 100);
  return `<div class="gauge">
    <div class="gauge-label">${label}</div>
    <div class="gauge-ring">
      <svg viewBox="0 0 100 100" width="100" height="100">
        <circle class="track" cx="50" cy="50" r="42"/>
        <circle class="fill" cx="50" cy="50" r="42"
          stroke="${color}" stroke-dasharray="${circ}" stroke-dashoffset="${offset}"/>
      </svg>
      <div class="gauge-pct" style="color:${color}">${pct.toFixed(0)}%</div>
    </div>
    <div class="gauge-sub">${tokenCount} tokens</div>
  </div>`;
}

// ── Render ──

function aggregate(snaps) {
  const r = { tokens:{input:0,output:0,total:0}, activity:{agent_runs:0,messages_sent:0,messages_received:0,cron_runs:0,errors:0,gateway_restarts:0}, cronJobs:[] };
  for (const s of snaps) {
    const t = s.tokens || {};
    const out = t.output || 0;
    const inp = (t.input && t.input >= out) ? t.input : Math.max(0, (t.total||0) - out);
    r.tokens.input += inp;
    r.tokens.output += out;
    r.tokens.total += t.total || 0;
    const a = s.activity || {};
    r.activity.agent_runs += a.agent_runs || 0;
    r.activity.messages_sent += a.messages_sent || 0;
    r.activity.messages_received += a.messages_received || 0;
    r.activity.cron_runs += a.cron_runs || 0;
    r.activity.errors += a.errors || 0;
    r.activity.gateway_restarts += a.gateway_restarts || 0;
    if (s.cron_jobs) r.cronJobs.push(...s.cron_jobs.map(j => ({...j, _snap_ts: s.timestamp})));
  }
  if (snaps.length > 0) {
    r.utilization = snaps[snaps.length - 1].utilization;
    r.utilizationStatus = snaps[snaps.length - 1].utilization_status;
    r.utilizationSuccess = snaps[snaps.length - 1].utilization_last_success;
    r.timestamp = snaps[snaps.length - 1].timestamp;
  }
  return r;
}

function renderGauges(util, agg, ccusage, gwData) {
  const el = document.getElementById('gauges');
  const last = agg.utilizationSuccess ? ' · Last success ' + fmtAgo(agg.utilizationSuccess) : '';
  const available = util && [util.five_hour, util.seven_day, util.seven_day_opus, util.seven_day_sonnet]
    .some(v => Number.isFinite(v?.utilization));
  document.getElementById('utilizationHealth').textContent = !util
    ? 'Anthropic utilization unavailable · ' + (agg.utilizationStatus || 'no collection result') + last
    : available ? '' : 'Anthropic responded without quota windows';
  util = util || {};
  el.style.display = '';
  let h = '';
  const fh = util.five_hour;
  if (Number.isFinite(fh?.utilization)) h += gaugeHTML('5-Hour', fh.utilization, fh.resets_at);
  const sd = util.seven_day;
  const op = util.seven_day_opus;
  const sn = util.seven_day_sonnet;
  // Show 7-day gauge: prefer seven_day_opus if available, otherwise use seven_day
  if (Number.isFinite(op?.utilization)) { h += gaugeHTML('7-Day', op.utilization, op.resets_at); }
  else if (Number.isFinite(sd?.utilization)) { h += gaugeHTML('7-Day', sd.utilization, sd.resets_at); }
  // Only show Sonnet gauge if there's meaningful Sonnet-specific usage
  if (sn && sn.utilization > 0 && op) h += gaugeHTML('Sonnet 7d', sn.utilization, sn.resets_at);
  // OpenClaw + Codex CLI usage gauges (share of combined total)
  if (agg && ccusage && ccusage.length > 0) {
    const cutoff = new Date(Date.now() - currentHours * 3600000).toISOString().slice(0, 10);
    const ccTotal = ccusage.filter(d => d.date >= cutoff).reduce((s, d) => s + (d.totalTokens || 0), 0);
    const gatewayDaily = gwData ? ((gwData.aggregates || {}).daily || []) : [];
    const ocTotal = gatewayDaily.length > 0
      ? gatewayDaily.filter(d => d.date >= cutoff).reduce((s, d) => s + (d.totalTokens || 0), 0)
      : (agg.tokens.total || 0);
    const combined = ocTotal + ccTotal;
    if (combined > 0) {
      const ocPct = ocTotal / combined * 100;
      const ccPct = ccTotal / combined * 100;
      h += usageGaugeHTML('OpenClaw', ocPct, fmtTokens(ocTotal), '#F97316');
      h += usageGaugeHTML('Codex CLI', ccPct, fmtTokens(ccTotal), '#3B82F6');
    }
  }
  if (!h) { el.innerHTML = ''; el.style.display = 'none'; return; }
  el.innerHTML = h;
}

function renderStats(agg, gwData) {
  const el = document.getElementById('stats');
  const a = agg.activity;
  // Filter gateway data by current time range
  const cutoff = new Date(Date.now() - currentHours * 3600000).toISOString().slice(0, 10);
  const gwDaily = gwData ? (gwData.aggregates || {}).daily || [] : [];
  const filteredDaily = gwDaily.filter(d => d.date >= cutoff);
  // Sum filtered daily for totals
  const gw = filteredDaily.length > 0 ? filteredDaily.reduce((acc, d) => {
    acc.input += d.input || 0; acc.output += d.output || 0;
    acc.cacheRead += d.cacheRead || 0; acc.cacheWrite += d.cacheWrite || 0;
    acc.totalTokens += d.totalTokens || 0; acc.totalCost += d.totalCost || 0;
    acc.hasBreakdown = acc.hasBreakdown || ['input','output','cacheRead','cacheWrite'].some(k => Number.isFinite(d[k]));
    return acc;
  }, { input:0, output:0, cacheRead:0, cacheWrite:0, totalTokens:0, totalCost:0, hasBreakdown:false }) : null;
  const totalTok = gw ? gw.totalTokens : agg.tokens.total;
  const inTok = gw ? (gw.input + gw.cacheRead) : agg.tokens.input;
  const outTok = gw ? (gw.output + gw.cacheWrite) : agg.tokens.output;
  // Filter sessions and compute latency/tools for the time range
  const filteredSessions = gwData ? (gwData.sessions || []).filter(s => {
    const dates = s.usage && s.usage.activityDates;
    if (dates && dates.length > 0) return dates.some(d => d >= cutoff);
    return false;
  }) : [];
  const filteredDailyLat = gwData ? ((gwData.aggregates || {}).dailyLatency || []).filter(d => d.date >= cutoff) : [];
  let errCount = a.errors;
  let totalToolCalls = 0;
  for (const s of filteredSessions) {
    if (s.usage && s.usage.messageCounts) errCount = Math.max(errCount, 0); // keep snapshot errors as floor
    totalToolCalls += ((s.usage || {}).toolUsage || {}).totalCalls || 0;
  }
  const sessions = filteredSessions.length;
  const cost = gw ? gw.totalCost : null;
  // Compute weighted average latency from filtered daily entries
  let lat = null;
  if (filteredDailyLat.length > 0) {
    const totalCount = filteredDailyLat.reduce((s, d) => s + d.count, 0);
    const weightedAvg = totalCount > 0 ? filteredDailyLat.reduce((s, d) => s + d.avgMs * d.count, 0) / totalCount : 0;
    const maxP95 = Math.max(...filteredDailyLat.map(d => d.p95Ms));
    lat = { avgMs: weightedAvg, p95Ms: maxP95 };
  }

  let h = '';
  if (cost != null && cost > 0) h += `<div class="stat"><div class="stat-label">Total Cost</div><div class="stat-value">$${cost.toFixed(2)}</div><div class="stat-sub">${gw && gw.hasBreakdown ? fmtTokens(gw.cacheRead) + ' cache hits' : 'All OpenClaw sessions'}</div></div>`;
  if (totalTok > 0) h += `<div class="stat"><div class="stat-label">Total Tokens</div><div class="stat-value">${fmtTokens(totalTok)}</div><div class="stat-sub">${gw ? (gw.hasBreakdown ? 'In: ' + fmtTokens(inTok) + ' / Out: ' + fmtTokens(outTok) : 'All OpenClaw sessions') : 'Cron runs'}</div></div>`;
  if (a.cron_runs > 0) h += `<div class="stat"><div class="stat-label">Cron Runs</div><div class="stat-value">${a.cron_runs}</div><div class="stat-sub">${agg.cronJobs.filter(j=>j.status==='error').length} failed</div></div>`;
  if (a.messages_sent + a.messages_received > 0) h += `<div class="stat"><div class="stat-label">Messages</div><div class="stat-value">${a.messages_sent + a.messages_received}</div><div class="stat-sub">Sent: ${a.messages_sent} / Recv: ${a.messages_received}</div></div>`;
  if (sessions > 0) h += `<div class="stat"><div class="stat-label">Sessions</div><div class="stat-value">${sessions}</div><div class="stat-sub">${totalToolCalls} tool calls</div></div>`;
  if (errCount > 0) h += `<div class="stat"><div class="stat-label">Errors</div><div class="stat-value" style="color:${C.red}">${errCount}</div></div>`;
  if (a.gateway_restarts > 0) h += `<div class="stat"><div class="stat-label">Gateway Restarts</div><div class="stat-value">${a.gateway_restarts}</div></div>`;
  if (!h) h = '<div class="stat"><div class="stat-label">No Activity</div><div class="stat-value" style="color:' + C.muted + '">-</div></div>';
  el.innerHTML = h;
}

function durationTrend(job, allJobs) {
  // Compare this run's duration to the average of previous runs of the same job
  const id = job.job_id;
  const dur = job.duration_ms;
  if (!dur || dur < 2000) return { text: '-', color: C.muted };
  const prev = allJobs.filter(j => j.job_id === id && j.duration_ms > 2000 && j !== job);
  if (prev.length < 1) return { text: '-', color: C.muted };
  const avg = prev.reduce((s, j) => s + j.duration_ms, 0) / prev.length;
  if (avg === 0) return { text: '-', color: C.muted };
  const pct = Math.round(((dur - avg) / avg) * 100);
  if (Math.abs(pct) < 5) return { text: '~', color: C.muted };
  if (pct > 0) return { text: '+' + pct + '%', color: pct > 30 ? C.red : C.amber };
  return { text: pct + '%', color: C.green };
}

function renderCronTable(jobs) {
  const el = document.getElementById('cronBody');
  if (!jobs.length) { el.innerHTML = '<tr><td colspan="8" style="color:' + C.muted + ';text-align:center;padding:1rem">No cron runs in period</td></tr>'; return; }
  // Most recent first
  const sorted = [...jobs].reverse().slice(0, 10);
  el.innerHTML = sorted.map(j => {
    const delIcon = j.delivered === true ? '✓' : j.delivered === false ? '✗' : '-';
    const delColor = j.delivered === true ? C.green : j.delivered === false ? C.red : C.muted;
    const trend = durationTrend(j, jobs);
    return `<tr>
    <td style="font-weight:500">${escapeHtml(jobTitle(j))}</td>
    <td><span class="badge ${j.status === 'ok' ? 'badge-ok' : 'badge-err'}">${j.status}</span></td>
    <td style="color:${delColor};text-align:center">${delIcon}</td>
    <td style="color:${C.muted}">${j.model || '-'}</td>
    <td>${fmtDuration(j.duration_ms)}</td>
    <td style="color:${trend.color};text-align:center;font-weight:500">${trend.text}</td>
    <td>${fmtTokens(j.total_tokens)}</td>
    <td style="color:${C.muted}">${j.run_at ? fmtTime(j.run_at) : '-'}</td>
  </tr>`;
  }).join('');
}

function renderStaleness(ts) {
  const el = document.getElementById('lastUpdate');
  const warn = document.getElementById('staleWarn');
  if (!ts) { el.textContent = ''; warn.style.display = 'none'; return; }
  const d = new Date(ts);
  const ago = (Date.now() - d.getTime()) / 60000;
  el.textContent = 'Updated ' + d.toLocaleTimeString();
  if (ago > 30) {
    warn.textContent = Math.round(ago) + 'm stale';
    warn.style.display = 'inline';
  } else {
    warn.style.display = 'none';
  }
}

// ── Charts (all use resolved hex colors, not CSS vars) ──

const baseOpts = {
  responsive: true, maintainAspectRatio: false,
  animation: { duration: 300 },
  plugins: { legend: { labels: { color: C.muted, boxWidth: 10, padding: 8, font: { size: 10 } } } },
  scales: {
    x: { type:'time', grid:{ color: C.grid }, ticks:{ color: C.muted, font:{ size: 9 }, maxRotation: 0, autoSkipPadding: 20 } },
    y: { grid:{ color: C.grid }, ticks:{ color: C.muted, font:{ size: 9 } } },
  },
};

const thresholdPlugin = {
  id: 'threshold100',
  afterDraw(chart) {
    if (chart.canvas.id !== 'utilChart') return;
    const yScale = chart.scales.y;
    if (!yScale) return;
    const y = yScale.getPixelForValue(100);
    if (y < chart.chartArea.top || y > chart.chartArea.bottom) return;
    const ctx = chart.ctx;
    ctx.save(); ctx.beginPath(); ctx.setLineDash([6,4]);
    ctx.strokeStyle = 'rgba(239,68,68,0.4)'; ctx.lineWidth = 1;
    ctx.moveTo(chart.chartArea.left, y); ctx.lineTo(chart.chartArea.right, y);
    ctx.stroke(); ctx.restore();
  }
};

function updateOrCreate(id, type, datasets, yTitle, extra) {
  const ctx = document.getElementById(id);
  if (charts[id]) {
    charts[id].data.datasets = datasets;
    charts[id].update('none');
    return;
  }
  const opts = JSON.parse(JSON.stringify(baseOpts));
  if (yTitle) opts.scales.y.title = { display:true, text:yTitle, color:C.muted, font:{size:10} };
  if (extra) Object.assign(opts, extra);
  if (type === 'bar') { opts.scales.x.stacked = true; opts.scales.y.stacked = true; }
  const plugins = id === 'utilChart' ? [thresholdPlugin] : [];
  charts[id] = new Chart(ctx, { type, data:{ datasets }, options: opts, plugins });
}

function buildCharts(snaps, agg, ccusage, gwData) {
  // Filter out backfill entries for short time ranges (they compress a full day into one point)
  const chartSnaps = currentHours <= 24 ? snaps.filter(s => !s._backfill) : snaps;

  // Utilization over time
  const fiveH = [], sevenD = [];
  for (const s of chartSnaps) {
    const u = s.utilization; if (!u) continue;
    if (u.five_hour) fiveH.push({ x: s.timestamp, y: u.five_hour.utilization });
    if (u.seven_day) sevenD.push({ x: s.timestamp, y: u.seven_day.utilization });
  }
  const utilBox = document.getElementById('utilBox');
  if (fiveH.length > 0 || sevenD.length > 0) {
    utilBox.style.display = '';
    updateOrCreate('utilChart', 'line', [
      { label:'5-Hour', data:fiveH, borderColor:C.blue, backgroundColor:'rgba(59,130,246,0.08)', fill:true, tension:0.3, borderWidth:2, pointRadius:0, pointHitRadius:6 },
      { label:'7-Day', data:sevenD, borderColor:C.purple, backgroundColor:'rgba(139,92,246,0.08)', fill:true, tension:0.3, borderWidth:2, pointRadius:0, pointHitRadius:6 },
    ], 'Utilization %');
  } else {
    utilBox.style.display = 'none';
    if (charts['utilChart']) { charts['utilChart'].destroy(); delete charts['utilChart']; }
  }

  // Tokens by job (doughnut) — hide entirely when no data
  const jobTokens = Object.create(null);
  for (const j of agg.cronJobs) {
    const name = jobTitle(j);
    jobTokens[name] = (jobTokens[name] || 0) + (j.total_tokens || 0);
  }
  const jobNames = Object.keys(jobTokens).sort((a,b) => jobTokens[b] - jobTokens[a]);
  const jobColors = [C.blue, C.purple, C.cyan, C.amber, C.green, C.red, '#ec4899', '#f97316'];
  if (charts['tokenJobChart']) { charts['tokenJobChart'].destroy(); delete charts['tokenJobChart']; }
  const tokenJobBox = document.getElementById('tokenJobBox');
  const tokenTimeBox = document.getElementById('tokenTimeBox');
  if (jobNames.length > 0 && Object.values(jobTokens).some(v => v > 0)) {
    tokenJobBox.style.display = '';
    tokenTimeBox.classList.remove('full');
    charts['tokenJobChart'] = new Chart(document.getElementById('tokenJobChart'), {
      type: 'doughnut',
      data: {
        labels: jobNames,
        datasets: [{ data: jobNames.map(n => jobTokens[n]), backgroundColor: jobNames.map((_,i) => jobColors[i % jobColors.length]), borderWidth: 0 }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { position:'right', labels:{
          color:C.muted, boxWidth:10, padding:4, font:{size:10},
          generateLabels: chart => Chart.overrides.doughnut.plugins.legend.labels.generateLabels(chart).map(label => ({
            ...label, text: label.text.length > 34 ? label.text.slice(0, 33) + '…' : label.text
          }))
        } } },
        cutout: '60%',
      },
    });
  } else {
    tokenJobBox.style.display = 'none';
    tokenTimeBox.classList.add('full');
  }

  // Token usage over time: OpenClaw vs Codex CLI (stacked bar, adaptive buckets)
  function tokenBucketKey(ts) {
    const d = new Date(ts);
    if (currentHours <= 24) {
      return d.toISOString().slice(0,13) + ':00:00Z'; // hourly
    } else if (currentHours <= 168) {
      const h = d.getUTCHours() < 12 ? '00' : '12';
      return d.toISOString().slice(0,10) + 'T' + h + ':00:00Z'; // 12h
    } else {
      return d.toISOString().slice(0,10) + 'T12:00:00Z'; // daily
    }
  }
  const cutoffDate = new Date(Date.now() - currentHours * 3600000).toISOString().slice(0, 10);
  const ocBk = {}, ccBk = {};
  const gatewayDaily = gwData ? ((gwData.aggregates || {}).daily || []) : [];
  if (gatewayDaily.length > 0) {
    for (const d of gatewayDaily) {
      if (d.date < cutoffDate) continue;
      const key = d.date + 'T12:00:00Z';
      ocBk[key] = (ocBk[key]||0) + (d.totalTokens || 0);
    }
  } else {
    // Legacy fallback is cron-only; the gateway daily aggregate is authoritative.
    for (const s of chartSnaps) {
      const key = tokenBucketKey(s.timestamp);
      const t = s.tokens || {};
      ocBk[key] = (ocBk[key]||0) + (t.total || 0);
    }
  }
  // Codex CLI is also daily-granularity, so do not invent sub-day buckets.
  if (ccusage && currentHours > 24) {
    for (const d of ccusage) {
      if (d.date < cutoffDate) continue;
      const key = d.date + 'T12:00:00Z';
      ccBk[key] = (ccBk[key]||0) + (d.totalTokens || 0);
    }
  }
  const allKeys = [...new Set([...Object.keys(ocBk), ...Object.keys(ccBk)])].sort();
  const hasTokenData = allKeys.length > 0 && (Object.values(ocBk).some(v => v > 0) || Object.values(ccBk).some(v => v > 0));
  if (hasTokenData) {
    tokenTimeBox.style.display = '';
    const tokenDatasets = [
      { label:'OpenClaw', data:allKeys.map(k=>({x:k,y:ocBk[k]||0})), backgroundColor:'rgba(249,115,22,0.7)', borderColor:'#F97316', borderWidth:1 },
    ];
    if (currentHours > 24) {
      tokenDatasets.push({ label:'Codex CLI', data:allKeys.map(k=>({x:k,y:ccBk[k]||0})), backgroundColor:'rgba(59,130,246,0.7)', borderColor:C.blue, borderWidth:1 });
    }
    updateOrCreate('tokenTimeChart', 'bar', tokenDatasets, 'Tokens');
  } else {
    tokenTimeBox.style.display = 'none';
    if (charts['tokenTimeChart']) { charts['tokenTimeChart'].destroy(); delete charts['tokenTimeChart']; }
  }

  // Activity (adaptive buckets: hourly for ≤24h, 12h for 7d, daily for 30d+)
  function activityBucketKey(ts) {
    const d = new Date(ts);
    if (currentHours <= 24) {
      return d.toISOString().slice(0,13) + ':00:00Z'; // hourly
    } else if (currentHours <= 168) {
      const h = d.getUTCHours() < 12 ? '00' : '12';
      return d.toISOString().slice(0,10) + 'T' + h + ':00:00Z'; // 12h
    } else {
      return d.toISOString().slice(0,10) + 'T12:00:00Z'; // daily (noon for centering)
    }
  }
  const sentBk = {}, recvBk = {}, cronBk = {};
  for (const s of chartSnaps) {
    const key = activityBucketKey(s.timestamp);
    const a = s.activity || {};
    sentBk[key] = (sentBk[key]||0) + (a.messages_sent||0);
    recvBk[key] = (recvBk[key]||0) + (a.messages_received||0);
    cronBk[key] = (cronBk[key]||0) + (a.cron_runs||0);
  }
  const akeys = [...new Set([...Object.keys(sentBk), ...Object.keys(recvBk), ...Object.keys(cronBk)])].sort();
  const activityBox = document.getElementById('activityBox');
  const hasActivity = akeys.length > 0 && [...Object.values(sentBk), ...Object.values(recvBk), ...Object.values(cronBk)].some(v => v > 0);
  if (hasActivity) {
    activityBox.style.display = '';
    updateOrCreate('activityChart', 'bar', [
      { label:'Sent', data:akeys.map(k=>({x:k,y:sentBk[k]||0})), backgroundColor:'rgba(59,130,246,0.7)', borderColor:C.blue, borderWidth:1 },
      { label:'Received', data:akeys.map(k=>({x:k,y:recvBk[k]||0})), backgroundColor:'rgba(34,197,94,0.7)', borderColor:C.green, borderWidth:1 },
      { label:'Cron', data:akeys.map(k=>({x:k,y:cronBk[k]||0})), backgroundColor:'rgba(245,158,11,0.7)', borderColor:C.amber, borderWidth:1 },
    ], 'Count');
  } else {
    activityBox.style.display = 'none';
    if (charts['activityChart']) { charts['activityChart'].destroy(); delete charts['activityChart']; }
  }
}

// ── Services panel ──

function fmtAgo(isoTs) {
  if (!isoTs) return '-';
  const ms = Date.now() - new Date(isoTs).getTime();
  if (ms < 0) return 'just now';
  const mins = Math.floor(ms / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return mins + 'm ago';
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return hrs + 'h ' + (mins % 60) + 'm ago';
  const days = Math.floor(hrs / 24);
  return days + 'd ' + (hrs % 24) + 'h ago';
}

async function refreshServices() {
  const health = document.getElementById('financeHealth');
  try {
    const r = await fetch('/api/services');
    if (!r.ok) throw Error();
    const d = await r.json();
    const f = d.finance || {};
    health.textContent = 'Plaid ' + (f.plaid || 'unknown') + ' · Crypto ' + (f.crypto || 'unknown')
      + ' · Ledger capture ' + (f.ledger || 'unknown');
    health.style.color = [f.plaid, f.crypto, f.ledger].every(v => v === 'ok') ? '' : '#fbbf24';
    const svcs = d.services || [];
    const el = document.getElementById('servicesBody');
    if (!svcs.length) {
      el.innerHTML = '<tr><td colspan="5" style="color:' + C.muted + ';text-align:center;padding:1rem">No services found</td></tr>';
      return;
    }
    el.innerHTML = svcs.map(s => {
      const isRunning = s.status === 'running';
      const dot = isRunning ? '●' : '○';
      const dotColor = isRunning ? C.green : C.muted;
      const label = s.label.replace(/^(ai|com)\.openclaw\./, '');
      const exitCode = s.last_exit;
      const exitRelevant = s.exit_relevant !== false;
      const exitBadge = !exitRelevant && isRunning ?
        (exitCode != null && exitCode !== 0 ?
          '<span class="badge badge-prior">prior exit (' + exitCode + ')</span>' :
          '<span class="badge badge-ok">current</span>') :
        exitCode == null ? '<span style="color:' + C.muted + '">-</span>' :
          exitCode === 0 ? '<span class="badge badge-ok">ok</span>' :
          '<span class="badge badge-err">last exit (' + exitCode + ')</span>';
      let nextCell;
      if (s.next_run) {
        const nextMs = new Date(s.next_run).getTime();
        nextCell = `${fmtDate(nextMs)} <span style="color:${C.muted}">(${fmtRelativeTime(nextMs)})</span>`;
      } else if (s.schedule === 'keepalive') {
        nextCell = '<span style="color:' + C.muted + '">always-on</span>';
      } else if (s.schedule === 'watch') {
        nextCell = '<span style="color:' + C.muted + '">on event' + (s.interval_seconds ? ' / every ' + fmtDuration(s.interval_seconds * 1000) : '') + '</span>';
      } else if (s.schedule === 'interval') {
        nextCell = '<span style="color:' + C.muted + '">every ' + fmtDuration(s.interval_seconds * 1000) + '; next unknown</span>';
      } else if (s.schedule === 'runonce') {
        nextCell = '<span style="color:' + C.muted + '">run-once</span>';
      } else {
        nextCell = '<span style="color:' + C.muted + '">-</span>';
      }
      return `<tr>
        <td><span style="color:${dotColor};margin-right:0.4rem">${dot}</span>${label}</td>
        <td><span class="badge ${isRunning ? 'badge-ok' : ''}" style="${isRunning ? '' : 'color:' + C.muted}">${isRunning ? 'running' : 'idle'}</span></td>
        <td style="color:${C.muted}" title="Log writes do not prove a job ran or succeeded">${s.log_activity_at ? fmtAgo(s.log_activity_at) : 'unknown'}</td>
        <td>${nextCell}</td>
        <td>${exitBadge}</td>
      </tr>`;
    }).join('');
  } catch(e) { health.textContent = 'Service and finance status unavailable'; }
}

// ── Upcoming cron jobs ──

function fmtRelativeTime(ms) {
  if (!ms) return '-';
  const diff = ms - Date.now();
  if (diff < 0) return 'overdue';
  const mins = Math.floor(diff / 60000);
  if (mins < 60) return mins + 'm';
  const hrs = Math.floor(mins / 60);
  if (hrs < 24) return hrs + 'h ' + (mins % 60) + 'm';
  const days = Math.floor(hrs / 24);
  return days + 'd ' + (hrs % 24) + 'h';
}

function fmtDate(ms) {
  if (!ms) return '-';
  const d = new Date(ms);
  const now = new Date();
  const tomorrow = new Date(now); tomorrow.setDate(tomorrow.getDate() + 1);
  const dayStr = d.toDateString() === now.toDateString() ? 'Today' :
                 d.toDateString() === tomorrow.toDateString() ? 'Tomorrow' :
                 d.toLocaleDateString([], { month:'short', day:'numeric' });
  return dayStr + ' ' + d.toLocaleTimeString([], { hour:'2-digit', minute:'2-digit' });
}

function triageOutcomeBadge(outcome) {
  if (!outcome) return '';
  const color = outcome.status === 'verified' ? C.green :
    outcome.status === 'unavailable' ? C.red : C.amber;
  return '<br><span style="color:' + color + ';font-size:0.75rem">' +
    escapeHtml(outcome.label) + ' (' + escapeHtml(outcome.date) + ')</span>';
}

async function refreshUpcoming() {
  try {
    const r = await fetch('/api/cron');
    if (!r.ok) return;
    const d = await r.json();
    const jobs = d.jobs || [];
    const el = document.getElementById('upcomingBody');
    if (!jobs.length) {
      el.innerHTML = '<tr><td colspan="4" style="color:' + C.muted + ';text-align:center;padding:1rem">No cron jobs</td></tr>';
      return;
    }
    el.innerHTML = jobs.map(j => {
      const lastBadge = !j.last_status ? '<span style="color:' + C.muted + '">-</span>' :
        j.last_status === 'ok' ? '<span class="badge badge-ok">ok</span>' :
        '<span class="badge badge-err">' + escapeHtml(j.last_status) + (j.consecutive_errors > 1 ? ' (' + j.consecutive_errors + 'x)' : '') + '</span>';
      const typeLabel = j.delete_after_run ? '<span style="color:' + C.amber + '">one-shot</span>' : '<span style="color:' + C.muted + '">recurring</span>';
      const countdown = j.next_run_ms ? 'in ' + fmtRelativeTime(j.next_run_ms) : '-';
      const isOverdue = j.next_run_ms && j.next_run_ms < Date.now();
      return `<tr>
        <td style="font-weight:500">${escapeHtml(jobTitle(j))}</td>
        <td style="color:${isOverdue ? C.red : C.muted}">${countdown}<br><span style="font-size:0.7rem">${fmtDate(j.next_run_ms)}</span></td>
        <td>${lastBadge}${triageOutcomeBadge(j.triage_outcome)}</td>
        <td>${typeLabel}</td>
      </tr>`;
    }).join('');
  } catch(e) {}
}

// ── Gateway usage ──

let gwUsageData = null;

async function fetchGatewayUsage() {
  try {
    const r = await fetch('/api/gateway-usage');
    if (!r.ok) return null;
    return await r.json();
  } catch(e) { return null; }
}

function fmtCost(n) {
  if (n == null) return '-';
  return '$' + n.toFixed(2);
}

function gwCutoffDate() {
  return new Date(Date.now() - currentHours * 3600000).toISOString().slice(0, 10);
}

function filterGwSessions(sessions) {
  const cutoff = gwCutoffDate();
  return sessions.filter(s => {
    // Include if any activity date is >= cutoff
    const dates = s.usage && s.usage.activityDates;
    if (dates && dates.length > 0) return dates.some(d => d >= cutoff);
    // Fallback: check lastActivity timestamp
    if (s.usage && s.usage.lastActivity) return new Date(s.usage.lastActivity).toISOString().slice(0,10) >= cutoff;
    return false;
  });
}

function buildGatewayCharts(gwData) {
  if (!gwData) return;
  const agg = gwData.aggregates || {};
  const cutoff = gwCutoffDate();

  // Filter daily arrays by cutoff
  const daily = (agg.daily || []).filter(d => d.date >= cutoff);

  // Filter sessions for model split and tool usage
  const filteredSessions = filterGwSessions(gwData.sessions || []);

  // Cost Over Time
  const costBox = document.getElementById('costBox');
  if (daily.length > 0 && daily.some(d => d.totalCost > 0)) {
    costBox.style.display = '';
    const hasCostBreakdown = daily.some(d => ['cacheWriteCost','cacheReadCost','outputCost','inputCost'].some(k => Number.isFinite(d[k])));
    if (hasCostBreakdown) {
      const cacheWriteData = daily.map(d => ({ x: d.date + 'T12:00:00Z', y: d.cacheWriteCost || 0 }));
      const cacheReadData = daily.map(d => ({ x: d.date + 'T12:00:00Z', y: d.cacheReadCost || 0 }));
      const outputData = daily.map(d => ({ x: d.date + 'T12:00:00Z', y: d.outputCost || 0 }));
      const inputData = daily.map(d => ({ x: d.date + 'T12:00:00Z', y: d.inputCost || 0 }));
      updateOrCreate('costChart', 'bar', [
        { label:'Cache Write', data:cacheWriteData, backgroundColor:'rgba(139,92,246,0.7)', borderColor:C.purple, borderWidth:1 },
        { label:'Cache Read', data:cacheReadData, backgroundColor:'rgba(6,182,212,0.7)', borderColor:C.cyan, borderWidth:1 },
        { label:'Output', data:outputData, backgroundColor:'rgba(249,115,22,0.7)', borderColor:C.orange, borderWidth:1 },
        { label:'Input', data:inputData, backgroundColor:'rgba(34,197,94,0.7)', borderColor:C.green, borderWidth:1 },
      ], 'USD');
    } else {
      const totalCostData = daily.map(d => ({ x: d.date + 'T12:00:00Z', y: d.totalCost || 0 }));
      updateOrCreate('costChart', 'bar', [
        { label:'Total', data:totalCostData, backgroundColor:'rgba(139,92,246,0.7)', borderColor:C.purple, borderWidth:1 },
      ], 'USD');
    }
  } else {
    costBox.style.display = 'none';
    if (charts['costChart']) { charts['costChart'].destroy(); delete charts['costChart']; }
  }

  // Model Split (doughnut) — date-scoped modelDaily is authoritative.
  const modelTotals = {};
  const modelDaily = (agg.modelDaily || []).filter(d => d.date >= cutoff);
  if (modelDaily.length > 0) {
    for (const m of modelDaily) {
      const key = m.model;
      if (!modelTotals[key]) modelTotals[key] = 0;
      modelTotals[key] += m.tokens || 0;
    }
  } else {
    // Compatibility fallback for gateways that predate modelDaily.
    for (const s of filteredSessions) {
      for (const m of (s.usage && s.usage.modelUsage) || []) {
        const key = m.model;
        if (!modelTotals[key]) modelTotals[key] = 0;
        modelTotals[key] += m.totals.totalTokens || 0;
      }
    }
  }
  const modelBox = document.getElementById('modelBox');
  if (charts['modelChart']) { charts['modelChart'].destroy(); delete charts['modelChart']; }
  const modelNames = Object.keys(modelTotals).filter(k => modelTotals[k] > 0).sort((a,b) => modelTotals[b] - modelTotals[a]);
  if (modelNames.length > 0) {
    modelBox.style.display = '';
    const modelColors = [C.purple, C.blue, C.cyan, C.orange, C.green, C.pink, C.amber, C.red];
    charts['modelChart'] = new Chart(document.getElementById('modelChart'), {
      type: 'doughnut',
      data: {
        labels: modelNames,
        datasets: [{ data: modelNames.map(n => modelTotals[n]), backgroundColor: modelNames.map((_,i) => modelColors[i % modelColors.length]), borderWidth: 0 }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        plugins: { legend: { position:'right', labels:{ color:C.muted, boxWidth:10, padding:6, font:{size:10} } } },
        cutout: '60%',
      },
    });
  } else {
    modelBox.style.display = 'none';
  }

  // Tool Usage (horizontal bar) — aggregate from filtered sessions' toolUsage
  const toolCounts = {};
  for (const s of filteredSessions) {
    for (const t of ((s.usage && s.usage.toolUsage) || {}).tools || []) {
      toolCounts[t.name] = (toolCounts[t.name] || 0) + t.count;
    }
  }
  const toolBox = document.getElementById('toolBox');
  if (charts['toolChart']) { charts['toolChart'].destroy(); delete charts['toolChart']; }
  const toolNames = Object.keys(toolCounts).filter(k => toolCounts[k] > 0).sort((a,b) => toolCounts[b] - toolCounts[a]);
  if (toolNames.length > 0) {
    toolBox.style.display = '';
    const toolColors = [C.blue, C.purple, C.cyan, C.orange, C.green, C.pink, C.amber, C.red];
    charts['toolChart'] = new Chart(document.getElementById('toolChart'), {
      type: 'bar',
      data: {
        labels: toolNames,
        datasets: [{ data: toolNames.map(n => toolCounts[n]), backgroundColor: toolNames.map((_,i) => toolColors[i % toolColors.length] + 'b3'), borderWidth: 0 }],
      },
      options: {
        responsive: true, maintainAspectRatio: false,
        indexAxis: 'y',
        plugins: { legend: { display: false } },
        scales: {
          x: { grid:{ color: C.grid }, ticks:{ color: C.muted, font:{ size: 9 } } },
          y: { grid:{ display: false }, ticks:{ color: C.muted, font:{ size: 10 } } },
        },
      },
    });
  } else {
    toolBox.style.display = 'none';
  }
}

// ── Refresh ──

async function refresh() {
  const [data, gwData] = await Promise.all([fetchData(currentHours), fetchGatewayUsage()]);
  gwUsageData = gwData;
  const snaps = data.snapshots || [];
  const ccusage = data.ccusage || [];
  cronNameMap = data.cron_names || {};

  if (snaps.length === 0 && !gwData) {
    document.getElementById('gauges').innerHTML = '<div class="loading">No data available</div>';
    document.getElementById('stats').innerHTML = '';
    document.getElementById('cronBody').innerHTML = '<tr><td colspan="7" class="loading">No data</td></tr>';
    return;
  }

  const agg = aggregate(snaps);
  renderGauges(agg.utilization, agg, ccusage, gwData);
  renderStats(agg, gwData);
  renderCronTable(agg.cronJobs);
  renderStaleness(agg.timestamp);

  if (typeof Chart !== 'undefined') {
    buildCharts(snaps, agg, ccusage, gwData);
    buildGatewayCharts(gwData);
  }
}

// ── Events ──

document.getElementById('timeControls').addEventListener('click', e => {
  if (e.target.tagName !== 'BUTTON') return;
  document.querySelectorAll('#timeControls button').forEach(b => b.classList.remove('active'));
  e.target.classList.add('active');
  currentHours = parseInt(e.target.dataset.hours);
  // Destroy all charts on time range change to rebuild cleanly
  Object.values(charts).forEach(c => { try { c.destroy(); } catch(e) {} });
  charts = {};
  refresh();
});

refresh();
refreshImessageHealth();
refreshServices();
refreshUpcoming();
const visibleRefresh = callback => () => { if (!document.hidden) callback(); };
setInterval(visibleRefresh(refresh), 5 * 60 * 1000);
setInterval(visibleRefresh(refreshImessageHealth), 60 * 1000);
setInterval(visibleRefresh(refreshServices), 60 * 1000);
setInterval(visibleRefresh(refreshUpcoming), 5 * 60 * 1000);
document.addEventListener('visibilitychange', visibleRefresh(() => {
  refresh(); refreshImessageHealth(); refreshServices(); refreshUpcoming();
}));
</script>
</body>
</html>
"""

if __name__ == "__main__":
    run()
