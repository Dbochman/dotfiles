"""Single-key Epson remote for the cabin Mac mini."""
import argparse
import ipaddress
import json
import re
import subprocess

import broadlink
from broadlink.remote import pulses_to_data


# Same physical bridge as bin/samsung-tv-dev, now at the cabin.
BRIDGE_MAC = "ec0bae8c38af"
CABIN = ipaddress.ip_network("192.168.1.0/24")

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


def run(action: str) -> dict:
    device = find_bridge()
    result = {"bridge": "online", "projector_power": "unknown", "sent": None}
    if action != "status":
        # broadlink 0.19.0 retries at 1 s. End this request before that
        # interval to avoid sending a second key on a lost acknowledgement.
        device.timeout = 0.7
        try:
            device.send_data(packet(KEYS[action]))
        except Exception as exc:
            raise SystemExit("IR delivery uncertain. Check the screen before another press.") from exc
        result["sent"] = action
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["status", *KEYS])
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.action)))
    except Exception as exc:
        raise SystemExit(f"Bridge unavailable ({type(exc).__name__}). No IR sent.") from exc
