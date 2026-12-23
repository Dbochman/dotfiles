"""Use on and off for viewing, power-on and power-off for the Epson alone. The IR power key is a toggle."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
import sys
import tempfile
import time

import broadlink
from broadlink.remote import pulses_to_data


# Same physical bridge as bin/samsung-tv-dev, now at the cabin.
BRIDGE_MAC = "ec0bae8c38af"
CABIN = ipaddress.ip_network("192.168.1.0/24")

# The attended shutdown worked with 2.7 seconds between presses. The
# additional 300 ms is a scheduling guard, not a measured prompt lifetime.
SHUTDOWN_GAP_NS = 2_700_000_000
SHUTDOWN_LIMIT_NS = 3_000_000_000
POWER_CHECK_AT = (15, 30)
# The radio was still missing at +21 s and back by +64 s in the Quick test.
IR_WAKE_CHECK_AT = (30, 65)
SHUTDOWN_CAMERA_AT = 40
VERIFICATION_WINDOW = 60
FIRST_UNCERTAIN = "First Power press uncertain. Second press skipped. Check the screen before any further action."
SECOND_UNCERTAIN = "First Power press acknowledged. Second press uncertain. Check the screen. Do not retry."
PAIR_ABORTED = "First Power press acknowledged. Timing interrupted. Second press skipped. Check the screen."
BUSY = "Another Epson command is active. This request sent no command."
NO_BRIDGE = "Bridge unavailable. No IR sent."

# Local safety margins for the attended, two-signal start. Never turn a slow
# capture or a second request during lamp warm-up into another Power press.
START_WINDOW = 30
# Wi-Fi was still missing at +21 s and first observed back at +64 s.
START_HOLDOFF = 90
WIFI_BINDING = Path.home() / ".openclaw" / "cabin-projector-wifi.sha256"
LAN_BINDING = Path.home() / ".openclaw" / "cabin-projector-lan.sha256"
POWER_STATES = ("on", "standby", "warming", "cooling", "unknown")
LAN_ACTIONS = ("power-on", "power-off")
LAN_ATTEMPTS = ("acknowledged", "rejected", "uncertain")
WAKE_LENS_RESULTS = ("standby", "inconclusive", "unavailable")
LAN_WRITE_WINDOW = 12
LAST_START = Path.home() / ".openclaw" / "state" / "cabin-projector-start"

# Decoded from the physical Epson 217700200 remote at the cabin.
KEYS = {
    "power": 0x90,
    "menu": 0x9A,
    "home": 0x95,
    "esc": 0x84,
    "enter": 0x85,
    "up": 0xB0,
    "right": 0xB1,
    "down": 0xB2,
    "left": 0xB3,
    "hdmi-video": 0x70,
    "source-search": 0x8C,
    "av-mute": 0x93,
    "freeze": 0x92,
    # Unverified candidates from Flipper-IRDB, Projectors/Epson/Epson.ir.
    "hdmi1": 0x73, "hdmi2": 0x77, "volume-up": 0x98, "volume-down": 0x99,
}


def private_file(info) -> bool:
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600)


def binding_present(path: Path) -> bool:
    """Even an unreadable or malformed LAN binding must block the old Quick path."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        pass
    return True


def quick_suspended() -> bool:
    return binding_present(LAN_BINDING) or binding_present(WIFI_BINDING.with_suffix(".quick.sha256"))


def binding_digest(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as binding:
        if not private_file(os.fstat(binding.fileno())):
            raise ValueError
        value = binding.read(66)
    if not re.fullmatch(rb"[0-9a-f]{64}\n?", value):
        raise ValueError
    return bytes.fromhex(value.decode("ascii"))


def lan_target():
    digest = binding_digest(LAN_BINDING)
    lan = runpy.run_path(str(Path(__file__).with_name("lan.py")))
    address, radio = lan["resolve_projector"](digest, CABIN)
    return lan, address, radio


def power_status() -> str:
    """Network errors and failed identity checks say nothing about standby."""
    try:
        lan, address, _ = lan_target()
        if address:
            state = lan["query_power"](address)
            if state in POWER_STATES:
                return state
    except Exception:
        pass
    return "unknown"


def wifi_status() -> str:
    """Match only the exact enrolled SSID. No identifiers in arguments or output."""
    if quick_suspended():
        return "unavailable"
    try:
        result = subprocess.run(
            ["/usr/bin/swift", str(Path(__file__).with_name("wifi.swift"))],
            input=binding_digest(WIFI_BINDING), capture_output=True, check=True, timeout=15,
        )
        return {b"present\n": "present", b"absent\n": "absent"}.get(result.stdout, "unavailable")
    except (OSError, ValueError, subprocess.SubprocessError):
        return "unavailable"


def camera_match() -> str:
    """Use the same private, delete-before-analysis path as camera-status."""
    try:
        lens = runpy.run_path(str(Path(__file__).with_name("lens.py")))
        _, comparison = lens["measure"](lens["kitchen_frame"]())
        match = comparison["sample_match"]
        if match in ("projecting", "standby", "inconclusive"):
            return match
    except Exception:
        pass
    return "unavailable"


def start_guard(info, now: float) -> str:
    if not private_file(info) or info.st_size != 0 or info.st_mtime > now:
        return "unavailable"
    return "recent" if now - info.st_mtime < START_HOLDOFF else "ready"


def check_start_guard(now: float) -> str:
    """Check at request time so a slow scan cannot age a duplicate into a new start."""
    try:
        return start_guard(LAST_START.lstat(), now)
    except FileNotFoundError:
        return "ready"
    except OSError:
        return "unavailable"


def reserve_start() -> bool:
    """While holding the IR lock, record an attempt before sending, even if its ACK is lost."""
    try:
        flags = os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        try:
            fd = os.open(LAST_START, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            fd = os.open(LAST_START, flags)
            with os.fdopen(fd, "wb"):
                if start_guard(os.fstat(fd), time.time()) != "ready":
                    return False
                os.utime(fd)
        else:
            os.close(fd)
        return True
    except OSError:
        return False


def packet(key: int) -> bytes:
    """Encode one NEC extended frame, LSB first, with no auto-repeat."""
    pulses = [9000, 4500]
    for byte in (0x83, 0x55, key, key ^ 0xFF):
        for bit in range(8):
            pulses.extend((570, 1690 if byte & (1 << bit) else 570))
    pulses.extend((570, 43000))
    return pulses_to_data(pulses)


def find_bridge():
    # A DHCP lease can change. Bind discovery to the cabin LAN and check
    # identity before authenticating. Do not follow the bridge to Crosstown.
    config = subprocess.check_output(["/sbin/ifconfig", "-a"], text=True)
    addresses = re.findall(r"inet ([0-9.]+) netmask \S+ broadcast ([0-9.]+)", config)
    for local, broadcast in addresses:
        if ipaddress.ip_address(local) not in CABIN or broadcast != str(CABIN.broadcast_address):
            continue
        devices = broadlink.discover(timeout=2, local_ip_address=local,
                                     discover_ip_address=broadcast)
        matches = [d for d in devices if d.mac.hex() == BRIDGE_MAC]
        if not matches:
            continue
        if len(matches) != 1 or matches[0].devtype != 0x5213:
            raise SystemExit("Could not identify a unique cabin RM4 Pro.")
        device = matches[0]
        if ipaddress.ip_address(device.host[0]) not in CABIN or device.is_locked:
            raise SystemExit("RM4 Pro is off the cabin LAN or locked.")
        if not device.auth():
            raise SystemExit("RM4 Pro authentication failed.")
        return device
    raise SystemExit("Cabin RM4 Pro unavailable. No IR sent.")


def send_once(device, frame: bytes, failure: str) -> None:
    try:
        device.send_data(frame)
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(failure) from exc


def shutdown(device, *, can_confirm=None) -> dict:
    """Send one Power/confirm pair on the same authenticated bridge."""
    frame = packet(KEYS["power"])
    wall_start = time.time_ns()
    start = time.monotonic_ns()
    send_once(device, frame, FIRST_UNCERTAIN)
    try:
        # Count the first acknowledgement toward the press-to-press interval.
        remaining = start + SHUTDOWN_GAP_NS - time.monotonic_ns()
        if remaining > 0:
            time.sleep(remaining / 1_000_000_000)
        # The monotonic clock may pause during system sleep. Never send a
        # stale confirmation on wake, after a stall, or after an interruption.
        if can_confirm is not None and not can_confirm():
            raise SystemExit(PAIR_ABORTED)
        wall_elapsed = time.time_ns() - wall_start
        elapsed = time.monotonic_ns() - start
        if not (SHUTDOWN_GAP_NS <= elapsed <= SHUTDOWN_LIMIT_NS
                and 0 <= wall_elapsed <= SHUTDOWN_LIMIT_NS):
            raise SystemExit(PAIR_ABORTED)
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(PAIR_ABORTED) from exc
    send_once(device, frame, SECOND_UNCERTAIN)
    return {"acknowledged_presses": 2, "interval_ms": round(elapsed / 1_000_000)}


def startup_result(wifi: str, camera: str, *, power="unknown", sent=False, pending=False) -> dict:
    """Only a successful bridge acknowledgement can produce power_sent."""
    outcome = "skip_power" if power == "on" or wifi == "present" or camera == "projecting" else "confirm"
    if power in ("warming", "cooling"):
        outcome = "transition"
    result = dict(wifi=wifi, camera=camera, outcome=outcome, projector_power=power, sent=None)
    if sent:
        result.update(outcome="power_sent", bridge="online", sent="power")
    elif pending:
        result.update(outcome="start_pending")
    return result


def caller_active(max_age=None) -> bool:
    """Terminal can outlive the caller. Only proceed while its request lock is held."""
    if os.environ.get("CABIN_PROJECTOR_DESKTOP_START") != "1":
        return True
    try:
        with open("started", "rb") as request:
            # A suspended Mac can launch Terminal long after the request.
            if max_age is not None and not 0 <= time.time() - os.fstat(request.fileno()).st_mtime <= max_age:
                return False
            try:
                fcntl.flock(request, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    except OSError:
        pass
    return False


def lan_result(action, before, outcome, camera="skipped"):
    return dict(transport="lan", action=action, before=before, outcome=outcome,
                attempted=outcome in LAN_ATTEMPTS, camera=camera)


def ir_result(action, before, camera, evidence, **pair):
    result = dict(transport="ir", action=action, before=before, camera=camera, evidence=evidence,
                  attempted=True, outcome="acknowledged", bridge="online", acknowledged_presses=1)
    result.update(pair)
    return result


def ir_eligible(action, before, camera, evidence, allow_camera):
    waking = action == "power-on"
    if evidence == "reply":
        return camera == "skipped" and before == ("standby" if waking else "on")
    if not allow_camera or before != "unknown":
        return False
    if waking:
        return evidence == "assumed_off" and camera in WAKE_LENS_RESULTS
    return evidence == "recent" and camera == "projecting"


def corroborated(address, evidence, before):
    """Recheck a power reply in either direction or recent traffic for shutdown. Never write."""
    try:
        lan, current, radio = lan_target()
        if current is None or current != address:
            return False
        if evidence == "reply":
            return lan["query_power"](current) == before
        return radio == evidence == "recent" and lan["power_exchange"](current) == ("unknown", "unreachable")
    except Exception:
        return False


def fallback_ir(action, before, camera, evidence, fresh):
    """Only called under the shared command lock, before any network write."""
    device = connected_bridge()
    device.timeout = 0.7
    # Leave time for Esc, its acknowledgement and the full pair. Avoid
    # opening a prompt right before the worker's deadline.
    if not fresh(5 if action == "power-off" else 0):
        return None
    if action == "power-on":
        if not reserve_start() or not fresh():
            return None
        try:
            send_once(device, packet(KEYS["power"]), "IR wake uncertain. Do not retry.")
        except SystemExit:
            # A lost acknowledgement can still mean the lamp is warming.
            # Let the caller verify over Wi-Fi without sending another key.
            return ir_result(action, before, camera, evidence, outcome="uncertain", acknowledged_presses=0)
        return ir_result(action, before, camera, evidence)
    # The 1795F cancels its Power Off prompt on any other key. Dismiss a
    # possible old prompt so the first Power press opens a new prompt.
    send_once(device, packet(KEYS["esc"]), "Esc delivery uncertain. No Power sent. Do not retry.")
    time.sleep(0.5)
    if not fresh(3):
        raise SystemExit("Shutdown cancelled after Esc. No Power sent.")
    pair = shutdown(device, can_confirm=fresh)
    return ir_result(action, before, camera, evidence, esc_acknowledged=True, **pair)


def network_power(action, allow_camera):
    """Prefer a discrete LAN write. Never switch transports after an attempt."""
    wall, start = time.time(), time.monotonic()
    waking = action == "power-on"
    guard = check_start_guard(wall) if waking else "ready"
    attempted = False

    def fresh(limit=LAN_WRITE_WINDOW):
        return (caller_active(limit) and 0 <= time.time() - wall <= limit
                and 0 <= time.monotonic() - start <= limit)

    def permit():
        nonlocal attempted
        if attempted or guard != "ready" or not fresh():
            return False
        if waking and not reserve_start():
            return False
        attempted = fresh()
        return attempted

    if not caller_active(LAN_WRITE_WINDOW):
        return lan_result(action, "unknown", "blocked")
    address = None
    before, outcome, evidence = "unknown", "unavailable", None
    try:
        lan, address, radio = lan_target()
        if address and fresh():
            before, outcome = lan["power_exchange"](address, action, permit)
            if outcome == "unreachable":
                outcome, evidence = "unavailable", radio
            elif outcome == "not_ready":
                outcome, evidence = "blocked", "reply"
    except (Exception, KeyboardInterrupt) as exc:
        if attempted:
            return lan_result(action, "standby" if waking else "on", "uncertain")
        if isinstance(exc, KeyboardInterrupt):
            raise
    camera = "skipped"
    if waking and guard == "recent" and outcome in ("blocked", "unavailable"):
        return lan_result(action, before, "start_pending")
    if attempted or guard != "ready" or outcome not in ("blocked", "unavailable"):
        return lan_result(action, before, outcome)
    if (outcome == "blocked" and evidence != "reply") or not fresh():
        return lan_result(action, before, outcome)
    if not waking and check_start_guard(wall) != "ready":
        return lan_result(action, before, outcome)
    if allow_camera and outcome == "unavailable" and (waking or evidence == "recent"):
        camera = camera_match()
        if waking and camera == "projecting":
            outcome = "skip_power"
        elif waking and camera in WAKE_LENS_RESULTS:
            # Both explicit wake and playback recheck power after the authorized lens check.
            evidence = "assumed_off"

    def ir_fresh(reserve=0):
        return fresh(START_WINDOW - reserve)

    eligible = ir_eligible(action, before, camera, evidence, allow_camera)
    if not eligible or not ir_fresh():
        return lan_result(action, before, outcome, camera)
    if evidence == "assumed_off":
        state = power_status()
        if state == "on":
            return lan_result(action, state, "already_on", camera)
        if state in ("warming", "cooling"):
            return lan_result(action, state, "transition", camera)
    elif not corroborated(address, evidence, before):
        return lan_result(action, before, outcome, camera)
    if ir_fresh():
        receipt = fallback_ir(action, before, camera, evidence, ir_fresh)
        if receipt:
            return receipt
    return lan_result(action, before, outcome, camera)


def valid_power_result(result, action, allow_camera):
    if not isinstance(result, dict) or type(result.get("attempted")) is not bool:
        return False
    before, outcome, camera = (result.get(k) for k in ("before", "outcome", "camera"))
    waking = action == "power-on"
    if result.get("transport") == "ir":
        evidence = result.get("evidence")
        if not ir_eligible(action, before, camera, evidence, allow_camera):
            return False
        if type(result.get("acknowledged_presses")) is not int:
            return False
        if waking:
            if outcome == "uncertain":
                return result == ir_result(action, before, camera, evidence,
                                           outcome="uncertain", acknowledged_presses=0)
            return result == ir_result(action, before, camera, evidence)
        interval = result.get("interval_ms")
        return (type(interval) is int and SHUTDOWN_GAP_NS <= interval * 1_000_000 <= SHUTDOWN_LIMIT_NS
                and result.get("esc_acknowledged") is True
                and result == ir_result(action, before, camera, evidence, esc_acknowledged=True,
                                        acknowledged_presses=2, interval_ms=interval))
    if before not in POWER_STATES or result != lan_result(action, before, outcome, camera):
        return False
    if camera != "skipped":
        if not allow_camera:
            return False
        if waking and camera in WAKE_LENS_RESULTS and before != "unknown":
            return ((before == "on" and outcome == "already_on") or
                    (before in ("warming", "cooling") and outcome == "transition"))
        if before != "unknown":
            return False
        if waking and camera == "projecting":
            return outcome == "skip_power"
        return camera in ("standby", "projecting", "inconclusive", "unavailable") and outcome == "unavailable"
    if outcome in LAN_ATTEMPTS:
        return before == ("standby" if waking else "on")
    return ((outcome == "unavailable" and before == "unknown")
            or (outcome == "already_on" and waking and before == "on")
            or (outcome == "already_off" and not waking and before == "standby")
            or (outcome == "transition" and before in ("warming", "cooling"))
            or (outcome == "start_pending" and waking and before in ("unknown", "standby"))
            or (outcome == "blocked" and before in ("unknown", "standby" if waking else "on")))


def startup(allow_camera: bool) -> dict:
    """Called with the bridge lock held for the entire observation and press."""
    wall = time.time()
    start = time.monotonic()

    def fresh():
        return (caller_active() and 0 <= time.time() - wall <= START_WINDOW
                and 0 <= time.monotonic() - start <= START_WINDOW)

    if not caller_active():
        raise SystemExit("Startup request ended. No IR sent.")
    guard = check_start_guard(wall)
    if binding_present(LAN_BINDING):
        # This legacy entry point never falls through to Quick IR on a LAN binding.
        # Advanced automation uses power-on and its own radio checks.
        power = power_status()
        camera = "skipped"
        if power == "unknown" and guard == "ready" and allow_camera and fresh():
            camera = camera_match()
        return startup_result("skipped", camera, power=power,
                              pending=power == "unknown" and guard == "recent")
    wifi = wifi_status()
    if wifi != "present" and guard != "ready":
        return startup_result(wifi, "skipped", pending=guard == "recent")
    camera = "skipped"
    if allow_camera and wifi != "present" and fresh():
        camera = camera_match()
    result = startup_result(wifi, camera)
    if wifi != "absent" or camera != "standby" or not fresh():
        return result
    device = connected_bridge()
    device.timeout = 0.7
    frame = packet(KEYS["power"])
    if not fresh() or not reserve_start() or not fresh():
        return result
    send_once(device, frame, "Startup Power delivery uncertain. Check the screen. Do not retry.")
    return startup_result(wifi, camera, sent=True)


def connected_bridge():
    try:
        return find_bridge()
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(NO_BRIDGE) from exc


@contextmanager
def command_lock():
    # Direct and Terminal users share one non-blocking lock. Never queue a toggle.
    with open(__file__, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
        else:
            yield True


def verify_power(*, allow_camera: bool, via_desktop=False, action="shutdown", ir_wake=False) -> dict:
    """Read-only verification for the IR pair or an explicit network command."""
    started = time.monotonic()
    wall = time.time()
    window = START_HOLDOFF if ir_wake else VERIFICATION_WINDOW
    readings = []
    result = dict(wifi=readings, camera="skipped", outcome="inconclusive")

    def within_window():
        return (0 <= time.monotonic() - started <= window and 0 <= time.time() - wall <= window)

    def wait_until(offset):
        # Absolute offsets from the original attempt, including time spent checking.
        remaining = started + offset - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        if not within_window():
            raise TimeoutError

    try:
        with command_lock() as acquired:
            if not acquired:
                return dict(result, reason="busy")
            lan = action in LAN_ACTIONS or binding_present(LAN_BINDING)
            if lan:
                result["power"] = readings
                result["wifi"] = []
            offsets = POWER_CHECK_AT if lan or not quick_suspended() else ()
            if ir_wake:
                offsets = IR_WAKE_CHECK_AT
            if not offsets and not allow_camera:
                return dict(result, reason="quick_mode_suspended")
            for offset in offsets:
                wait_until(offset)
                if lan and via_desktop:
                    try:
                        state = desktop("power-status")["projector_power"]
                    except (SystemExit, OSError, subprocess.SubprocessError):
                        state = "unknown"
                else:
                    state = power_status() if lan else wifi_status()
                readings.append(state)
                if not within_window():
                    raise TimeoutError
                if action == "power-on":
                    if state == "on":
                        return dict(result, outcome="on")
                elif state in ("standby", "absent"):
                    return dict(result, outcome="likely_off")

            if action == "power-on" and readings[-1] == "standby":
                return dict(result, outcome="still_off")
            if lan and readings[-1] == "on":
                return dict(result, outcome="still_on")
            if lan and readings[-1] in ("warming", "cooling"):
                return dict(result, outcome="transition")
            if allow_camera and action != "power-on":
                wait_until(SHUTDOWN_CAMERA_AT)
                result["camera"] = camera_match()
                if not within_window():
                    raise TimeoutError
                if result["camera"] == "projecting":
                    return dict(result, outcome="still_projecting")
                if result["camera"] == "standby":
                    if "present" in readings or "on" in readings:
                        return dict(result, reason="conflicting_evidence")
                    return dict(result, outcome="likely_off")
            if readings and readings[-1] == "present":
                result["outcome"] = "still_visible"
            return result
    except TimeoutError:
        return dict(result, reason="expired")
    except (Exception, KeyboardInterrupt):
        # Keep the original command receipt if observation fails or is cancelled.
        return dict(result, reason="verification_interrupted")


def run(action: str, *, allow_camera=False) -> dict:
    if action == "power-status":
        return dict(projector_power=power_status(), sent=None)
    if action == "wifi-status":
        return dict(wifi=wifi_status(), projector_power="unknown", sent=None)
    if action not in ("status", "startup", "shutdown", *LAN_ACTIONS, *KEYS):
        raise SystemExit("Unknown Epson command. No IR sent.")
    with command_lock() as acquired:
        if not acquired:
            raise SystemExit(BUSY)
        if action in LAN_ACTIONS:
            return network_power(action, allow_camera)
        if action == "startup":
            return startup(allow_camera)
        device = connected_bridge()
        result = {"bridge": "online", "projector_power": "unknown", "sent": None}
        if action == "status":
            return result
        # broadlink 0.19.0 retries at 1 s. End this request before that
        # interval to avoid sending a second key on a lost acknowledgement.
        device.timeout = 0.7
        if action == "shutdown":
            result.update(shutdown(device))
        else:
            send_once(device, packet(KEYS[action]),
                      "IR delivery uncertain. Check the screen before another press.")
        result["sent"] = action
        return result


def valid_startup_result(result, allow_camera: bool) -> bool:
    if not isinstance(result, dict):
        return False
    wifi, camera = result.get("wifi"), result.get("camera")
    power = result.get("projector_power")
    if wifi not in ("present", "absent", "unavailable", "skipped") or power not in POWER_STATES:
        return False
    if power != "unknown" and (wifi != "skipped" or camera != "skipped"):
        return False
    if camera not in ("skipped", "projecting", "standby", "inconclusive", "unavailable"):
        return False
    if (not allow_camera or wifi == "present") and camera != "skipped":
        return False
    sent = result.get("sent") == "power"
    if sent and (wifi != "absent" or camera != "standby"):
        return False
    pending = result.get("outcome") == "start_pending"
    if pending and (sent or power != "unknown" or wifi == "present" or camera != "skipped"):
        return False
    return result == startup_result(wifi, camera, power=power, sent=sent, pending=pending)


def desktop(action: str, *, allow_camera=False) -> dict:
    """Use the Mini's logged-in Terminal when direct LAN discovery fails."""
    if action not in ("status", "power-status", "power", "startup", "shutdown", *LAN_ACTIONS):
        raise SystemExit("Desktop mode supports only status and power commands.")
    option = " --allow-camera" if action in ("startup", *LAN_ACTIONS) and allow_camera else ""
    needs_caller = action == "startup" or action in LAN_ACTIONS
    with tempfile.TemporaryDirectory(prefix="epson-") as directory, ExitStack() as caller:
        root = Path(directory)
        # Terminal uses the .command basename as the tab's custom title.
        # A TTY can be reused while an earlier finished window is still open.
        command = root / f"{root.name}.command"
        environment = "export CABIN_PROJECTOR_DESKTOP_START=1\n" if needs_caller else ""
        # Consume the file before sending. Reopening the Terminal window
        # cannot replay a power toggle, even if the acknowledgement is lost.
        command.write_text(
            '#!/bin/bash\n'
            'close_projector_window() {\n'
            '  cd / || return\n'
            '  /usr/bin/nohup /usr/bin/osascript -l JavaScript '
            '"$HOME/.openclaw/skills/cabin-projector/close-window.js" "${0##*/}" '
            '</dev/null >/dev/null 2>&1 &\n'
            '}\n'
            'trap close_projector_window EXIT\n'
            'cd "$(dirname "$0")" || exit 1\n'
            'mv "${0##*/}" started || exit 1\n'
            f'{environment}'
            f'/opt/homebrew/bin/cabin-projector {action}{option} >result 2>&1\n'
            'mv result done\n'
        )
        command.chmod(0o700)
        if needs_caller:
            # The command file keeps its lock across the one-shot rename. The
            # OS releases it on cancellation, timeout or even a caller crash.
            request = caller.enter_context(command.open("rb"))
            fcntl.flock(request, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.run(["/usr/bin/open", "-gj", "-a", "Terminal", str(command)], check=True, timeout=5)
        done = root / "done"
        for _ in range({"startup": 400, "shutdown": 200, "power-on": 400, "power-off": 400}.get(action, 120)):
            if done.exists():
                output = done.read_text().strip()
                if output in (BUSY, NO_BRIDGE, FIRST_UNCERTAIN, SECOND_UNCERTAIN, PAIR_ABORTED):
                    raise SystemExit(output)
                try:
                    result = json.loads(output)
                except ValueError:
                    break
                if action in LAN_ACTIONS:
                    if valid_power_result(result, action, allow_camera):
                        return result
                    break
                if action == "power-status":
                    if any(result == dict(projector_power=p, sent=None) for p in POWER_STATES):
                        return result
                    break
                if action == "startup":
                    if valid_startup_result(result, allow_camera):
                        return result
                    break
                if not isinstance(result, dict) or result.get("bridge") != "online":
                    break
                if (result.get("projector_power") != "unknown"
                        or result.get("sent") != (None if action == "status" else action)):
                    break
                if action == "shutdown":
                    interval = result.get("interval_ms")
                    if (result.get("acknowledged_presses") != 2 or type(interval) is not int
                            or not SHUTDOWN_GAP_NS <= interval * 1_000_000 <= SHUTDOWN_LIMIT_NS):
                        break
                return result
            time.sleep(0.1)
    if action == "power-status":
        return dict(projector_power="unknown", sent=None)
    if action == "startup" and not allow_camera:
        raise SystemExit("Desktop startup check unavailable. No IR sent.")
    if action in ("power", "shutdown", "startup", *LAN_ACTIONS):
        raise SystemExit("Power delivery uncertain. Check the screen. Do not retry.")
    raise SystemExit("Desktop bridge check failed. No IR sent.")


def prepare_soundbar():
    """Reuse the verified route-only helper without opening a player or setting volume."""
    try:
        proc = subprocess.run([sys.executable, "-I", "-B", str(Path(__file__).with_name("youtube.py")), "audio"],
                              capture_output=True, timeout=42)
        return "ambeo_ready" if proc.returncode == 0 else "unverified"
    except (OSError, subprocess.SubprocessError):
        return "unverified"


def finish_playback(keep_open):
    """Stop sound at its source. Only return fixed outcomes, never browser data."""
    mode = "pause" if keep_open else "close"
    try:
        proc = subprocess.run(["/usr/bin/swift", str(Path(__file__).with_name("finish.swift")), mode],
                              capture_output=True, text=True, timeout=12)
        outcome = proc.stdout.strip()
        if proc.returncode == 0 and outcome in ("paused", "no_match", "unverified"):
            return outcome
        if proc.returncode == 0 and not keep_open and outcome == "closed":
            return outcome
    except (OSError, UnicodeError, subprocess.SubprocessError):
        pass
    return "unverified"


def add_verification(result, action, *, via_desktop, allow_camera):
    if action == "shutdown" or result["outcome"] in ("acknowledged", "uncertain"):
        # Verification can never send another press or take a second still.
        camera = allow_camera and action != "power-on" and result.get("camera", "skipped") == "skipped"
        ir_wake = action == "power-on" and result.get("transport") == "ir"
        result["verification"] = verify_power(allow_camera=camera, via_desktop=via_desktop,
                                              action=action, ir_wake=ir_wake)


def viewing_command(args):
    # Serialize the media steps too. The Terminal child needs the separate power lock.
    with open(Path(__file__).with_name("finish.swift"), "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(BUSY)
        return handle_viewing(args)


def handle_viewing(args):
    """Complete the media work in the caller only. The Terminal worker handles power once."""
    if args.action == "finish":
        return {"playback": finish_playback(args.keep_open)}
    waking = args.action == "on"
    action = "power-on" if waking else "power-off"
    # Inspect the focused player before Terminal or a display change can move focus.
    playback = None if waking else finish_playback(args.keep_open)
    try:
        result = desktop(action, allow_camera=args.allow_camera)
    except (OSError, subprocess.SubprocessError, SystemExit) as exc:
        if playback is not None:
            print(json.dumps(dict(playback=playback, power="unverified")))
        if isinstance(exc, SystemExit):
            raise
        raise SystemExit("Power delivery uncertain. Do not retry.") from exc
    if not waking:
        result["playback"] = playback
        add_verification(result, action, via_desktop=True,
                         allow_camera=args.camera_after_shutdown or args.allow_camera)
    elif (result["outcome"] in ("already_on", "skip_power", "acknowledged", "uncertain", "start_pending")
          or result["before"] == "warming"):
        # Route during lamp warm-up. Never play a default title or change the volume.
        with ThreadPoolExecutor(max_workers=1) as worker:
            audio = worker.submit(prepare_soundbar)
            add_verification(result, action, via_desktop=True, allow_camera=False)
            result["audio"] = audio.result()
    else:
        result["audio"] = "skipped"
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cabin-projector", allow_abbrev=False,
        description=__doc__,
        epilog=("on prepares AMBEO and verifies power. off stops the projector video, closes its tab "
                "and verifies shutdown. finish handles the video alone. on and off include --desktop "
                "and --verify. power-status reads the enrolled Epson. power-on and power-off prefer Wi-Fi. "
                "Automatic IR requires no attempted LAN write. With power-on --allow-camera, "
                "an inconclusive lens check and Wi-Fi recheck permit one guarded IR wake. "
                "wifi-status only checks the old Quick broadcast. "
                "In Quick mode startup --allow-camera can press Power on a valid Wi-Fi miss plus "
                "one fresh standby match. power sends one press. shutdown sends two Power "
                "presses 2.7 seconds apart. "
                "If the shutdown prompt is already visible, confirm with power once. "
                "Other commands: audio (AMBEO for any player), youtube, inspect-frame (offline), camera-status "
                "(one authorized Kitchen still). Append --help for details."),
    )
    parser.add_argument("action", choices=["on", "off", "finish", "power-status", *LAN_ACTIONS, "status", "wifi-status",
                                           "startup", "shutdown", *KEYS])
    parser.add_argument("--keep-open", action="store_true", help="With off or finish, pause and keep the tab open.")
    parser.add_argument("--desktop", action="store_true", help="Run a status or power command via Terminal")
    parser.add_argument("--verify", action="store_true",
                        help="Check power at 15 and 30 seconds if needed, or 30 and 65 after IR wake.")
    cameras = parser.add_mutually_exclusive_group()
    cameras.add_argument("--allow-camera", action="store_true",
                         help="Permit one authorized Kitchen check, including before an automatic IR decision.")
    cameras.add_argument("--camera-after-shutdown", action="store_true",
                         help="With off, power-off --verify or shutdown --verify, permit one authorized Kitchen lamp check "
                              "only if the post-shutdown power checks are inconclusive.")
    parser.add_argument("--for-playback", action="store_true",
                        help="Accepted for compatibility with power-on --allow-camera. "
                             "Standalone and playback requests use the same wake procedure.")
    args = parser.parse_args(argv)
    if args.keep_open and args.action not in ("off", "finish"):
        parser.error("--keep-open requires off or finish.")
    if args.action in ("on", "off", "finish"):
        if (args.for_playback or (args.camera_after_shutdown and args.action != "off")
                or (args.action == "finish" and (args.allow_camera or args.desktop or args.verify))):
            parser.error("Invalid option for this viewing command.")
        print(json.dumps(viewing_command(args)))
        return
    if args.for_playback and (args.action != "power-on" or not args.allow_camera):
        parser.error("--for-playback requires power-on --allow-camera.")
    if args.verify and args.action not in ("shutdown", *LAN_ACTIONS):
        parser.error("--verify requires power-on, power-off or shutdown.")
    if args.camera_after_shutdown and (not args.verify or args.action not in ("power-off", "shutdown")):
        parser.error("--camera-after-shutdown requires power-off or shutdown with --verify.")
    # Never give the power handler (including its Terminal worker) verification-only permission.
    request_camera = args.allow_camera and args.action in ("startup", *LAN_ACTIONS)
    if args.allow_camera and not request_camera and not args.verify:
        parser.error("--allow-camera requires power-on, power-off, startup or shutdown --verify.")
    try:
        handler = desktop if args.desktop else run
        result = handler(args.action, allow_camera=request_camera)
        if args.verify:
            add_verification(result, args.action, via_desktop=args.desktop,
                             allow_camera=args.camera_after_shutdown or args.allow_camera)
        print(json.dumps(result))
    except (Exception, KeyboardInterrupt) as exc:
        if args.action in LAN_ACTIONS:
            raise SystemExit("Power delivery uncertain. Check the screen. Do not retry or send IR.") from exc
        if args.action in ("wifi-status", "power-status") or (args.action == "startup" and not args.allow_camera):
            raise SystemExit("Projector check unavailable. No IR sent.") from exc
        if args.action == "status":
            raise SystemExit("Bridge status unavailable. No IR sent.") from exc
        raise SystemExit("IR delivery uncertain. Check the screen. Do not retry.") from exc


if __name__ == "__main__":
    main()
