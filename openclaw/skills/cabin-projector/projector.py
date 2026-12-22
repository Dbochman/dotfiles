"""Control the cabin Epson. Power is a toggle. Only use shutdown from a confirmed on state."""
import argparse
import fcntl
import ipaddress
import json
from pathlib import Path
import re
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


def run(action: str) -> dict:
    if action not in ("status", "shutdown", *KEYS):
        raise SystemExit("Unknown Epson command. No IR sent.")
    # Both direct and Terminal calls take this lock in the process that
    # owns the bridge. Never queue a second toggle behind an active command.
    with open(__file__, "rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit(BUSY) from None
        try:
            device = find_bridge()
        except (Exception, KeyboardInterrupt) as exc:
            raise SystemExit(NO_BRIDGE) from exc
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


def desktop(action: str) -> dict:
    """Use the Mini's logged-in Terminal when direct LAN discovery fails."""
    if action not in ("status", "power", "shutdown"):
        raise SystemExit("Desktop mode supports only status, power and shutdown.")
    with tempfile.TemporaryDirectory(prefix="epson-") as directory:
        root = Path(directory)
        command = root / "epson.command"
        # Consume the file before sending. Reopening the Terminal window
        # cannot replay a power toggle, even if the acknowledgement is lost.
        command.write_text(
            '#!/bin/bash\ncd "$(dirname "$0")" || exit 1\n'
            'mv epson.command started || exit 1\n'
            f'/opt/homebrew/bin/cabin-projector {action} >result 2>&1\n'
            'mv result done\n'
        )
        command.chmod(0o700)
        subprocess.run(["/usr/bin/open", "-gj", "-a", "Terminal", str(command)], check=True, timeout=5)
        done = root / "done"
        for _ in range(200 if action == "shutdown" else 120):
            if done.exists():
                output = done.read_text().strip()
                if output in (BUSY, NO_BRIDGE, FIRST_UNCERTAIN, SECOND_UNCERTAIN, PAIR_ABORTED):
                    raise SystemExit(output)
                try:
                    result = json.loads(output)
                except ValueError:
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
    if action in ("power", "shutdown"):
        raise SystemExit("Power delivery uncertain. Check the screen. Do not retry.")
    raise SystemExit("Desktop bridge check failed. No IR sent.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="cabin-projector", allow_abbrev=False,
        description=__doc__,
        epilog=("power sends one press. shutdown sends two Power presses 2.7 seconds apart. "
                "If the shutdown prompt is already visible, confirm with power once. "
                "Other commands: youtube, inspect-frame (offline), camera-status "
                "(one authorized Kitchen still). Append --help for details."),
    )
    parser.add_argument("action", choices=["status", "shutdown", *KEYS])
    parser.add_argument("--desktop", action="store_true", help="Run status, power or shutdown via Terminal")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(desktop(args.action) if args.desktop else run(args.action)))
    except (Exception, KeyboardInterrupt) as exc:
        if args.action == "status":
            raise SystemExit("Bridge status unavailable. No IR sent.") from exc
        raise SystemExit("IR delivery uncertain. Check the screen. Do not retry.") from exc


if __name__ == "__main__":
    main()
