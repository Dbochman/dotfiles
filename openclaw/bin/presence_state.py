"""Common read-only view of the Mini's canonical evaluation and its two inputs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import stat

SITES = ("cabin", "crosstown")
PEOPLE = ("Dylan", "Julia")
MAX_AGE = 1800
MAX_BYTES = 1024 * 1024
OCCUPANCIES = ("occupied", "confirmed_vacant", "possibly_vacant")


def timestamp(value):
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError("invalid_time")
    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("invalid_time")
    return instant.astimezone(timezone.utc)


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate_key")
    return result


def _reject_constant(_):
    raise ValueError("nonfinite_number")


def read_private(path):
    parent = path.parent.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
            or stat.S_IMODE(parent.st_mode) != 0o700):
        raise ValueError("unsafe_directory")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(fd)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) & 0o077
                or not 0 < info.st_size <= MAX_BYTES):
            raise ValueError("unsafe_file")
        data = stream.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("oversized")
        return json.loads(data.decode("utf-8"), object_pairs_hook=_object,
                          parse_constant=_reject_constant)


def scan_people(payload, site):
    if payload.get("location") != site or payload.get("error") is not None:
        raise ValueError("wrong_site")
    people = payload.get("presence")
    if not isinstance(people, dict) or any(
        not isinstance(people.get(name), dict)
        or type(people[name].get("present")) is not bool for name in PEOPLE
    ):
        raise ValueError("invalid_scan")
    return {name: people[name]["present"] for name in PEOPLE}


def _snapshot(path, now):
    detail = dict(health="degraded", observed_at=None, age_seconds=None,
                  error_code="presence_unavailable")
    try:
        value = read_private(path)
        if not isinstance(value, dict):
            raise ValueError("invalid_snapshot")
        observed = timestamp(value.get("timestamp"))
    except (OSError, ValueError, OverflowError, RecursionError):
        return {}, detail
    age = (now - observed).total_seconds()
    detail.update(observed_at=observed.isoformat().replace("+00:00", "Z"),
                  age_seconds=max(0, int(age)))
    if age < -300:
        detail["error_code"] = "presence_future"
    elif age >= MAX_AGE:
        detail["error_code"] = "presence_stale"
    else:
        detail.update(health="ok", error_code=None)
    return value, detail


class Presence:
    """Keep resident observations private. Only freshness is safe for bus status."""

    def __init__(self, path: Path, now: datetime):
        self.state, evaluation = _snapshot(path, now)
        self.observations = {}
        sites = {}
        self.modes = dict.fromkeys(SITES, "uncertain")
        for site in SITES:
            scan, detail = _snapshot(path.with_name(site + "-scan.json"), now)
            sites[site] = detail
            if detail["health"] != "ok":
                continue
            try:
                people = scan_people(scan, site)
                row = self.state.get(site)
                if (not isinstance(row, dict) or type(row.get("fresh")) is not bool
                        or row.get("occupancy") not in OCCUPANCIES):
                    raise ValueError("invalid_site")
                observed = timestamp(scan["timestamp"])
                # Old evaluators have only a rounded scanAge. Never allow a newer
                # observation to refresh an old vacancy before reevaluation.
                if not row["fresh"]:
                    detail.update(health="degraded", error_code="presence_not_fresh")
                elif (("observedAt" in row and timestamp(row["observedAt"]) != observed)
                      or ("observedAt" not in row and observed > timestamp(self.state["timestamp"]))):
                    detail.update(health="degraded", error_code="presence_updating")
                elif row["occupancy"] == "confirmed_vacant" and any(people.values()):
                    detail.update(health="degraded", error_code="presence_conflict")
                else:
                    self.observations[site] = people
            except (ValueError, OverflowError, KeyError):
                detail.update(health="degraded", error_code="presence_invalid")

        self.current = evaluation["health"] == "ok" and len(self.observations) == len(SITES)
        self.freshness = dict(health="ok" if self.current else "degraded",
                              max_age_seconds=MAX_AGE, evaluation=evaluation, sites=sites)
        if evaluation["health"] != "ok":
            return
        for site, other in (SITES, SITES[::-1]):
            if site not in self.observations:
                continue
            occupancy = self.state[site]["occupancy"]
            if occupancy == "occupied":
                self.modes[site] = "occupied"
            elif (self.current and occupancy == "confirmed_vacant"
                  and self.state[other]["occupancy"] == "occupied"):
                self.modes[site] = "vacant"

    def location(self, person):
        people = self.state.get("people")
        row = people.get(person) if isinstance(people, dict) else None
        if isinstance(row, dict) and row.get("location") in SITES:
            return row["location"]
        return "unknown"


def read_presence(path, now):
    return Presence(path, now).modes
