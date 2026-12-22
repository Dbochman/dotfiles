"""Read or set power on the enrolled Epson. No arbitrary ESC/VP.net commands."""
import errno
import hashlib
import ipaddress
import math
from pathlib import Path
import re
import runpy
import socket
import subprocess
import time


CONNECT = b"ESC/VP.net\x10\x03\x00\x00"
STATES = {b"00": "standby", b"01": "on", b"02": "warming", b"03": "cooling",
          b"04": "standby"}  # Network standby in Epson's ESC/VP21 table.
CHANGES = {"power-on": ("standby", b"PWR ON\r"), "power-off": ("on", b"PWR OFF\r")}
# Local margins for corroborating a lens reading. Even a quiet, active
# lease can survive a shutdown. Neither observation alone indicates power.
QUIET_SECONDS = 30
RECENT_SECONDS = 5


def client_id(row):
    # Starlink masks the last three octets of macAddress. A vendor prefix
    # or device name cannot identify this unit.
    ident = row.get("captiveClientId")
    return ident if isinstance(ident, str) and re.fullmatch(r"[0-9a-f]{64}", ident) else None


def matches_device(row, digest):
    ident = client_id(row)
    return ident is not None and hashlib.sha256(ident.encode("ascii")).digest() == digest


def active_lease(row):
    return all(row.get(key) is True for key in ("dhcpLeaseActive", "rxStatsValid", "txStatsValid"))


def verified_address(reports, digest, cabin):
    """Both nodes must agree on one device and one unambiguous main-LAN lease."""
    addresses = set()
    live_lease = False
    for rows in reports:
        matches = [row for row in rows if matches_device(row, digest)]
        if len(matches) != 1 or matches[0].get("domain") != "lan":
            return None
        row = matches[0]
        address = ipaddress.IPv4Address(row.get("ipAddress", ""))
        if (address not in cabin or address in (cabin.network_address, cabin.network_address + 1,
                                                cabin.broadcast_address)
                or sum(r.get("ipAddress") == str(address) for r in rows) != 1):
            return None
        addresses.add(str(address))
        if active_lease(row):
            live_lease = True
    if len(reports) == 2 and len(addresses) == 1 and live_lease:
        return addresses.pop()
    return None


def radio_evidence(reports, digest, address):
    """Distinguish an aged-out lease from failed, redacted or conflicting lookups."""
    if len(reports) != 2:
        return "unknown"
    witnesses = []
    idle = []
    for rows in reports:
        matches = [r for r in rows if matches_device(r, digest)]
        if address is None:
            clients = [r for r in rows if r.get("role") == "CLIENT"]
            if matches or not clients or not all(client_id(r) for r in clients):
                return "unknown"
            witnesses.append({client_id(r) for r in clients if r.get("domain") == "lan" and active_lease(r)})
            continue
        if len(matches) != 1 or matches[0].get("role") != "CLIENT" or not active_lease(matches[0]):
            return "unknown"
        seconds = matches[0].get("noDataIdleS")
        if type(seconds) not in (int, float) or not math.isfinite(seconds) or seconds < 0:
            return "unknown"
        idle.append(seconds)
    if witnesses:
        return "absent" if witnesses[0] & witnesses[1] else "unknown"
    if min(idle) >= QUIET_SECONDS:
        return "quiet"
    if max(idle) <= RECENT_SECONDS:
        return "recent"
    return "unknown"


def resolve_projector(digest, cabin):
    # Reuse only the bounded, read-only Starlink client queries. No presence
    # configuration, enrollment records or state are loaded.
    helper = Path(__file__).resolve().parents[2] / "bin/presence-cabin-mesh-enroll"
    router = runpy.run_path(str(helper))
    settings = router["Settings"](Path.home(), timeout_seconds=2)
    primary = router["_query_starlink"](settings, None)
    node, _ = router["_discover_repeater"](primary)
    mesh = router["_query_starlink"](settings, node)
    reports = [router["_clients"](p) for p in (primary, mesh)]
    address = verified_address(reports, digest, cabin)
    evidence = radio_evidence(reports, digest, address)
    if not address:
        return None, evidence
    route = subprocess.run(["/sbin/route", "-n", "get", address], capture_output=True,
                           timeout=1, check=True, text=True).stdout
    interface = re.search(r"interface: (en[0-9]+)\s", route)
    if not interface or "GATEWAY" in route:
        return None, "unknown"
    local = subprocess.run(["/usr/sbin/ipconfig", "getifaddr", interface[1]], capture_output=True,
                           timeout=1, check=True, text=True).stdout.strip()
    if local == address or ipaddress.IPv4Address(local) not in cabin:
        return None, "unknown"
    return address, evidence


def query_power(address):
    """A status request has no write callback or target."""
    return power_exchange(address)[0]


def power_exchange(address, action=None, permit=None):
    """Query and optionally send one discrete command on the same TCP connection."""
    if action is not None and (action not in CHANGES or permit is None):
        raise ValueError("Invalid power request")
    deadline = time.monotonic() + 3
    try:
        connection = socket.create_connection((address, 3629), timeout=2)
    except OSError as exc:
        # Only a failure to reach the host BEFORE a connection is useful for
        # corroboration. A bad handshake, refused port or partial read isn't.
        if isinstance(exc, TimeoutError) or exc.errno in (errno.EHOSTDOWN, errno.EHOSTUNREACH):
            return "unknown", "unreachable"
        raise
    with connection as device:
        def receive(size):
            data = b""
            while len(data) < size:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                device.settimeout(remaining)
                chunk = device.recv(size - len(data))
                if not chunk:
                    raise ConnectionError
                data += chunk
            return data

        device.sendall(CONNECT + b"\x00\x00")
        reply = receive(16)
        if reply[:15] != CONNECT + b"\x20" or reply[15] > 8:
            return "unknown", "unavailable"
        receive(18 * reply[15])
        device.sendall(b"PWR?\r")
        line = b""
        while len(line) < 32:
            char = receive(1)
            if char == b"\r" and line.strip(b":\n\r "):
                break
            line += char
        else:
            return "unknown", "unavailable"
        match = re.fullmatch(rb"[:\n\r ]*PWR=([0-9]{2})", line)
        state = STATES.get(match[1], "unknown") if match else "unknown"
        if action is None or state == "unknown":
            return state, "unavailable" if state == "unknown" else "read"
        if state in ("warming", "cooling"):
            return state, "transition"
        required, command = CHANGES[action]
        if state != required:
            return state, "already_on" if state == "on" else "already_off"
        # Consume the query's ready prompt before sending. It must never be
        # counted as acknowledgement of the subsequent power command.
        try:
            ready = receive(1)
            if ready == b"\n":
                ready = receive(1)
        except OSError:
            # The state line was complete but no command was sent. A fallback
            # still needs an independent, matching read before using IR.
            return state, "not_ready"
        if ready != b":" or time.monotonic() >= deadline:
            return state, "blocked"
        if not permit():
            return state, "blocked"
        try:
            deadline = time.monotonic() + 5
            device.settimeout(5)
            device.sendall(command)
            reply = b""
            while len(reply) < 24:
                reply += receive(1)
                if reply.endswith(b":"):
                    break
            if reply in (b":", b"\r:", b"\r\n:"):
                return state, "acknowledged"
            if reply.startswith(b"ERR\r"):
                return state, "rejected"
        except (OSError, KeyboardInterrupt):
            pass
        # Powering down can take the radio offline before it acknowledges.
        return state, "uncertain"
