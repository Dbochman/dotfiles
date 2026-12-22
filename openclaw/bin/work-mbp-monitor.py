#!/usr/bin/env python3
"""Observe the Cabin Mini → work-mbp Tailscale path. Never change either client."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile
import time


ROOT = Path.home() / ".openclaw/run/work-mbp-monitor"
TAILSCALE = "/opt/homebrew/bin/tailscale"
TARGET = "100.73.15.5"
THRESHOLD = 600
MAX_GAP = 150
REASONS = {"reachable", "no_reply", "mini_disconnected", "probe_error"}
DELIVERY = {"idle", "waiting", "unconfirmed", "submitted"}


def probe():
    """An authenticated data-plane reply counts, including over a relay."""
    try:
        result = subprocess.run(
            [TAILSCALE, "ping", "--tsmp", "--c=1", "--timeout=4s", TARGET],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8,
        )
        if result.returncode == 0 and b"pong from " in result.stdout:
            return "reachable"
        status = subprocess.check_output(
            [TAILSCALE, "status", "--json"], stderr=subprocess.DEVNULL, timeout=5,
        )
        backend = json.loads(status)["BackendState"]
        if backend != "Running":
            return "mini_disconnected"
        return "no_reply" if result.returncode else "probe_error"
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
        return "probe_error"


def prepare_delivery():
    # Reuse only the verified owner route and bounded bridge RPC. No queue,
    # finance jobs or account overrides are involved.
    transport = runpy.run_path(str(Path(__file__).with_name("financial-scrape-alert-notifier.py")))
    target = transport["resolve_chat_id"](environment={})
    status = json.loads(subprocess.check_output(
        [str(transport["IMSG_BIN"]), "status", "--json"],
        stderr=subprocess.DEVNULL, timeout=8,
    ))
    if status.get("v2_ready") is not True or int(status.get("bridge_version", 0)) < 2:
        raise RuntimeError("bridge unavailable")
    return lambda message: transport["send_imessage"](target, message)


def alert(reason):
    if reason == "mini_disconnected":
        return ("The Cabin Mini has been unable to reach work-mbp for at least 10 minutes. "
                "Tailscale is disconnected on the Mini. Check the Mini first.")
    if reason == "probe_error":
        return ("The Cabin Mini has been unable to verify work-mbp connectivity for at least "
                "10 minutes. Check the Tailscale monitor on the Mini.")
    return ("The Cabin Mini hasn't reached work-mbp over Tailscale for at least 10 minutes. "
            "From your personal Mac at the cabin, try ssh work-mbp-recovery.")


def advance(previous, reason, now):
    state = {"checked_at": now, "reason": reason, "failed_since": None, "delivery": "idle"}
    if reason == "reachable":
        return state
    # Don't count a monitor outage, sleep or backwards clock jump as observed downtime.
    # Once we have attempted a send, only a successful probe rearms the alert.
    continuous = 0 <= now - previous.get("checked_at", now) <= MAX_GAP
    attempted = previous.get("delivery") in ("submitted", "unconfirmed")
    if previous.get("failed_since") is not None and (continuous or attempted):
        state["failed_since"] = previous["failed_since"]
        state["delivery"] = previous["delivery"]
    else:
        state["failed_since"] = now
    if not attempted and now - state["failed_since"] >= THRESHOLD:
        state["delivery"] = "waiting"
    return state


def private_file(info):
    return (stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and info.st_nlink == 1 and stat.S_IMODE(info.st_mode) == 0o600)


def read_state(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return {}
    if not private_file(info) or info.st_size > 4096:
        raise ValueError("unsafe state")
    state = json.loads(path.read_bytes())
    if (set(state) != {"checked_at", "reason", "failed_since", "delivery"}
            or state["reason"] not in REASONS or state["delivery"] not in DELIVERY
            or type(state["checked_at"]) is not int
            or (state["failed_since"] is not None and type(state["failed_since"]) is not int)
            or (state["failed_since"] is None) != (state["reason"] == "reachable")):
        raise ValueError("invalid state")
    return state


def save(path, state):
    fd, temporary = tempfile.mkstemp(dir=path.parent, prefix=".state-")
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(state, handle, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def run(root=ROOT):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = root.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("unsafe directory")
    path = root / "status.json"
    flags = os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(root / ".lock", flags, 0o600), "r+") as lock:
        if not private_file(os.fstat(lock.fileno())):
            raise ValueError("unsafe lock")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        state = advance(read_state(path), probe(), int(time.time()))
        save(path, state)
        if state["delivery"] != "waiting":
            return
        # A failed preflight is safe to retry while the outage persists. Once
        # submitted, a timeout or crash could mean delivery, so never replay.
        send = prepare_delivery()
        state["delivery"] = "unconfirmed"
        save(path, state)
        send(alert(state["reason"]))
        state["delivery"] = "submitted"
        save(path, state)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--probe", action="store_true", help="check connectivity only")
    mode.add_argument("--check-delivery", action="store_true", help="check route and bridge without sending")
    mode.add_argument("--run", action="store_true", help="scheduled check with incident tracking and alerts")
    args = parser.parse_args()
    try:
        if args.probe:
            reason = probe()
            print(reason)
            return int(reason != "reachable")
        if args.check_delivery:
            prepare_delivery()
            print("owner route and bridge ready")
        else:
            run()
        return 0
    except Exception:
        # Never expose process output, routing data or error payloads to launchd.
        print("work-mbp monitor check failed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
