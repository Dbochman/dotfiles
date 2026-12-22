"""Control the cabin Epson. Power is a toggle. Only use shutdown from a confirmed on state."""
import argparse
from contextlib import ExitStack
import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import runpy
import stat
import subprocess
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
FIRST_UNCERTAIN = "First Power press uncertain. Second press skipped. Check the screen before any further action."
SECOND_UNCERTAIN = "First Power press acknowledged. Second press uncertain. Check the screen. Do not retry."
PAIR_ABORTED = "First Power press acknowledged. Timing interrupted. Second press skipped. Check the screen."
BUSY = "Another Epson command is active. No IR sent by this request."
NO_BRIDGE = "Bridge unavailable. No IR sent."

# Local safety margins for the attended, two-signal start. Never turn a slow
# capture or a second request during lamp warm-up into another Power press.
START_WINDOW = 30
START_HOLDOFF = 60
WIFI_BINDING = Path.home() / ".openclaw" / "cabin-projector-wifi.sha256"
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


def private_file(file) -> bool:
    info = os.fstat(file.fileno())
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600)


def wifi_status() -> str:
    """Match only the exact enrolled SSID. No identifiers in arguments or output."""
    try:
        fd = os.open(WIFI_BINDING, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as binding:
            if not private_file(binding):
                return "unavailable"
            value = binding.read(66)
        if not re.fullmatch(rb"[0-9a-f]{64}\n?", value):
            return "unavailable"
        result = subprocess.run(
            ["/usr/bin/swift", str(Path(__file__).with_name("wifi.swift"))],
            input=bytes.fromhex(value.decode("ascii")), capture_output=True, check=True, timeout=15,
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


def reserve_start() -> bool:
    """While holding the IR lock, record an attempt before sending, even if its ACK is lost."""
    try:
        flags = os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW
        try:
            fd = os.open(LAST_START, flags | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            fd = os.open(LAST_START, flags)
            with os.fdopen(fd, "wb") as marker:
                if not private_file(marker):
                    return False
                if time.time() - os.fstat(fd).st_mtime < START_HOLDOFF:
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


def shutdown(device) -> dict:
    """Send one attended Power/confirm pair on the same authenticated bridge."""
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
        wall_elapsed = time.time_ns() - wall_start
        elapsed = time.monotonic_ns() - start
        if not (SHUTDOWN_GAP_NS <= elapsed <= SHUTDOWN_LIMIT_NS
                and 0 <= wall_elapsed <= SHUTDOWN_LIMIT_NS):
            raise SystemExit(PAIR_ABORTED)
    except (Exception, KeyboardInterrupt) as exc:
        raise SystemExit(PAIR_ABORTED) from exc
    send_once(device, frame, SECOND_UNCERTAIN)
    return {"acknowledged_presses": 2, "interval_ms": round(elapsed / 1_000_000)}


def startup_result(wifi: str, camera: str, *, sent=False) -> dict:
    """Only a successful bridge acknowledgement can produce power_sent."""
    outcome = "skip_power" if wifi == "present" or camera == "projecting" else "confirm"
    result = dict(wifi=wifi, camera=camera, outcome=outcome, projector_power="unknown", sent=None)
    if sent:
        result.update(outcome="power_sent", bridge="online", sent="power")
    return result


def caller_active() -> bool:
    """Terminal can outlive the caller. Only proceed while its request lock is held."""
    if os.environ.get("CABIN_PROJECTOR_DESKTOP_START") != "1":
        return True
    try:
        with open("started", "rb") as request:
            try:
                fcntl.flock(request, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
    except OSError:
        pass
    return False


def startup(allow_camera: bool) -> dict:
    """Called with the bridge lock held for the entire observation and press."""
    wall = time.time()
    start = time.monotonic()

    def fresh():
        return (caller_active() and 0 <= time.time() - wall <= START_WINDOW
                and 0 <= time.monotonic() - start <= START_WINDOW)

    if not caller_active():
        raise SystemExit("Startup request ended. No IR sent.")
    wifi = wifi_status()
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


def run(action: str, *, allow_camera=False) -> dict:
    if action == "wifi-status":
        return dict(wifi=wifi_status(), projector_power="unknown", sent=None)
    if action not in ("status", "startup", "shutdown", *KEYS):
        raise SystemExit("Unknown Epson command. No IR sent.")
    # Both direct and Terminal calls take this lock in the process that
    # owns the bridge. Never queue a second toggle behind an active command.
    with open(__file__, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(BUSY) from None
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
    if wifi not in ("present", "absent", "unavailable"):
        return False
    if camera not in ("skipped", "projecting", "standby", "inconclusive", "unavailable"):
        return False
    if (not allow_camera or wifi == "present") and camera != "skipped":
        return False
    sent = result.get("sent") == "power"
    if sent and (wifi != "absent" or camera != "standby"):
        return False
    return result == startup_result(wifi, camera, sent=sent)


def desktop(action: str, *, allow_camera=False) -> dict:
    """Use the Mini's logged-in Terminal when direct LAN discovery fails."""
    if action not in ("status", "power", "startup", "shutdown"):
        raise SystemExit("Desktop mode supports only status, power, startup and shutdown.")
    option = " --allow-camera" if action == "startup" and allow_camera else ""
    with tempfile.TemporaryDirectory(prefix="epson-") as directory, ExitStack() as caller:
        root = Path(directory)
        command = root / "epson.command"
        environment = "export CABIN_PROJECTOR_DESKTOP_START=1\n" if action == "startup" else ""
        # Consume the file before sending. Reopening the Terminal window
        # cannot replay a power toggle, even if the acknowledgement is lost.
        command.write_text(
            '#!/bin/bash\ncd "$(dirname "$0")" || exit 1\n'
            'mv epson.command started || exit 1\n'
            f'{environment}'
            f'/opt/homebrew/bin/cabin-projector {action}{option} >result 2>&1\n'
            'mv result done\n'
        )
        command.chmod(0o700)
        if action == "startup":
            # The command file keeps its lock across the one-shot rename. The
            # OS releases it on cancellation, timeout or even a caller crash.
            request = caller.enter_context(command.open("rb"))
            fcntl.flock(request, fcntl.LOCK_EX | fcntl.LOCK_NB)
        subprocess.run(["/usr/bin/open", "-gj", "-a", "Terminal", str(command)], check=True, timeout=5)
        done = root / "done"
        for _ in range({"startup": 400, "shutdown": 200}.get(action, 120)):
            if done.exists():
                output = done.read_text().strip()
                if output in (BUSY, NO_BRIDGE, FIRST_UNCERTAIN, SECOND_UNCERTAIN, PAIR_ABORTED):
                    raise SystemExit(output)
                try:
                    result = json.loads(output)
                except ValueError:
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
    if action == "startup" and not allow_camera:
        raise SystemExit("Desktop startup check unavailable. No IR sent.")
    if action in ("power", "shutdown", "startup"):
        raise SystemExit("Power delivery uncertain. Check the screen. Do not retry.")
    raise SystemExit("Desktop bridge check failed. No IR sent.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cabin-projector", allow_abbrev=False,
        description=__doc__,
        epilog=("wifi-status checks one fresh scan. startup skips Power if already on. "
                "Only startup --allow-camera can press Power on a valid Wi-Fi miss plus "
                "one fresh standby match. power sends one press. shutdown sends two Power "
                "presses 2.7 seconds apart. "
                "If the shutdown prompt is already visible, confirm with power once. "
                "Other commands: youtube, inspect-frame (offline), camera-status "
                "(one authorized Kitchen still). Append --help for details."),
    )
    parser.add_argument("action", choices=["status", "wifi-status", "startup", "shutdown", *KEYS])
    parser.add_argument("--desktop", action="store_true", help="Run status, power, startup or shutdown via Terminal")
    parser.add_argument("--allow-camera", action="store_true",
                        help="Only for an authorized startup. Permit one Kitchen still if needed.")
    args = parser.parse_args(argv)
    if args.allow_camera and args.action != "startup":
        parser.error("--allow-camera is only valid for startup.")
    try:
        handler = desktop if args.desktop else run
        print(json.dumps(handler(args.action, allow_camera=args.allow_camera)))
    except (Exception, KeyboardInterrupt) as exc:
        if args.action == "wifi-status" or (args.action == "startup" and not args.allow_camera):
            raise SystemExit("Projector check unavailable. No IR sent.") from exc
        if args.action == "status":
            raise SystemExit("Bridge status unavailable. No IR sent.") from exc
        raise SystemExit("IR delivery uncertain. Check the screen. Do not retry.") from exc


if __name__ == "__main__":
    main()
