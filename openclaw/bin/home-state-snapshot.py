#!/usr/bin/env python3
"""Home state snapshot — captures cat weights, sleep data, and doorbell battery.

Appends a JSON snapshot to ~/.openclaw/home-state/YYYY-MM-DD.jsonl
and writes the latest state to ~/.openclaw/home-state/current.json.

Designed to run once daily via LaunchAgent (e.g., 9 AM).
"""

import fcntl
import json
import math
import os
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HISTORY_DIR = Path.home() / ".openclaw/home-state"
CURRENT_FILE = HISTORY_DIR / "current.json"

# CLI paths
LITTER_ROBOT_CLI = Path.home() / ".openclaw/bin/litter-robot"
SLEEP_DIR = Path.home() / ".openclaw/8sleep-snapshots"
LOCAL = ZoneInfo("America/New_York")
RING_API = Path.home() / ".openclaw/skills/ring-doorbell/ring-api.py"
RING_VENV_PYTHON = Path.home() / ".openclaw/ring/venv/bin/python3"


def run_cmd(args, timeout=30):
    """Run a command and return stdout as string, or None on failure."""
    try:
        result = subprocess.run(args, capture_output=True, timeout=timeout, text=True)
        if result.returncode == 0:
            return result.stdout.strip()
    except (subprocess.TimeoutExpired, OSError, UnicodeError):
        pass
    return None


def run_json(args, timeout=30):
    """Run a command and parse stdout as JSON, or return None."""
    out = run_cmd(args, timeout)
    if out:
        try:
            data = json.loads(out)
            return data if isinstance(data, dict) and not data.get("error") else None
        except json.JSONDecodeError:
            print(f"  WARN: could not parse JSON from {args[0]}", file=sys.stderr)
    return None


def collect_cat_weights():
    """Get current cat weights from Litter-Robot."""
    data = run_json([str(LITTER_ROBOT_CLI), "--json", "pets"], timeout=30)
    if not data:
        return None

    cats = []
    for pet in data.get("pets", []):
        weight = pet.get("weight_lbs") if isinstance(pet, dict) else None
        if type(weight) not in (int, float) or not 0 < weight <= 30:
            continue
        entry = {
            "name": pet.get("name"),
            "weight_lbs": pet.get("weight_lbs"),
            "gender": pet.get("gender"),
        }
        # Include latest weight timestamp if available
        recent = pet.get("recent_weights", [])
        if isinstance(recent, list) and recent and isinstance(recent[0], dict):
            entry["last_weighed"] = recent[0].get("timestamp")
        cats.append(entry)
    return cats


def collect_sleep_data(now):
    """Use only today's protected per-owner observations, never a second Pod poll."""
    date = now.astimezone(LOCAL).date().isoformat()
    sides, missing = {}, False
    allowed = {"duration_sec", "duration_min", "score", "rem_pct", "deep_pct",
               "light_pct", "awake_pct", "snoring_min", "tosses_turns", "time_in_bed",
               "room_temp_c", "hrv_avg", "hr_avg", "rr_avg", "presence_start_epoch"}
    for owner in ("dylan", "julia"):
        try:
            descriptor = os.open(SLEEP_DIR / (owner + ".json"), os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(descriptor, "rb") as handle:
                info = os.fstat(descriptor)
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 16384):
                    raise ValueError
                record = json.load(handle)
            captured = datetime.fromisoformat(record["capturedAt"].replace("Z", "+00:00"))
            if (record.get("schemaVersion") != 1 or record.get("owner") != owner
                    or record.get("date") != date or captured.tzinfo is None or captured > now
                    or captured.astimezone(LOCAL).date().isoformat() != date):
                raise ValueError
            if record.get("status") == "no_data":
                continue
            metrics = record["metrics"]
            if (record.get("status") != "ok" or not isinstance(metrics, dict)
                    or type(metrics.get("duration_sec")) not in (int, float)
                    or not 0 < metrics["duration_sec"] <= 86400):
                raise ValueError
            sides[owner] = {"date": date, "observed_at": captured.isoformat(), **{
                k: v for k, v in metrics.items()
                if k in allowed and type(v) in (int, float) and math.isfinite(v)
            }}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            missing = True
    return sides, "unavailable" if missing else ("ok" if sides else "no_data")


def collect_doorbell_battery():
    """Get battery levels for all Ring doorbells."""
    # ring-api.py status outputs JSON directly (the bash wrapper formats it)
    data = run_json([str(RING_VENV_PYTHON), str(RING_API), "status"], timeout=30)
    if not data:
        return None

    doorbells_raw = data.get("doorbells", [])
    return [
        {
            "name": d.get("name"),
            "id": d.get("id"),
            "battery_pct": d.get("battery"),
            "location": "crosstown" if d.get("id") == 684794187 else "cabin",
        }
        for d in doorbells_raw
        if isinstance(d, dict) and type(d.get("battery")) in (int, float) and 0 <= d["battery"] <= 100
    ] or None


def write_private(path, payload):
    fd, name = tempfile.mkstemp(dir=HISTORY_DIR)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump(payload, handle, allow_nan=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def snapshot_once(now):
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    record = {"timestamp": stamp, "type": "daily_snapshot"}
    sleep, status = collect_sleep_data(now)
    sources = {"sleep": status}
    if sleep:
        record["sleep"] = sleep
    for name, collector in (("cats", collect_cat_weights), ("doorbell_battery", collect_doorbell_battery)):
        try:
            values = collector()
        except (TypeError, ValueError, AttributeError):
            values = None
        sources[name] = "ok" if values else "unavailable"
        if values:
            record[name] = values
    complete = "unavailable" not in sources.values()
    usable = any(source in record for source in sources)
    status = "ok" if complete else ("partial" if usable else "error")
    receipt = {"timestamp": stamp, "status": status, "sources": sources}
    if usable:
        record.update(receipt)
        path = HISTORY_DIR / (stamp[:10] + ".jsonl")
        fd = os.open(path, os.O_APPEND | os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as handle:
            os.fchmod(fd, 0o600)
            handle.write(json.dumps(record, allow_nan=False) + "\n")
        if complete:
            write_private(CURRENT_FILE, record)
    write_private(HISTORY_DIR / "status.json", receipt)
    print("Daily snapshot", status)
    return int(not complete)


def main():
    os.umask(0o077)
    try:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(HISTORY_DIR / ".lock", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return snapshot_once(datetime.now(timezone.utc))
    except (OSError, ValueError):
        print("Daily snapshot storage unavailable or busy", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
