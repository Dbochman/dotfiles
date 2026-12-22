#!/usr/bin/env python3
"""Run Crosstown Roombas once per local day while the house is vacant."""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import sys
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from presence_state import Presence  # noqa: E402
from roomba_automation import (  # noqa: E402
    MAX_FILE_BYTES, ROBOTS, AutomationError, RoombaController,
    canonical_json, isoformat, parse_time,
)


SCHEMA_VERSION = 1
SITE = "crosstown"
LOCAL_TIMEZONE = ZoneInfo("America/New_York")
MAX_PRESENCE_AGE = timedelta(minutes=30)
MAX_FUTURE_SKEW = timedelta(minutes=1)
RECENT_CAT_ACTIVITY = timedelta(hours=12)
HISTORY_LIMIT = 100
CAT_ACTIVITY_ACTIONS = frozenset({"cat detected", "cat sensor interrupted"})
SOURCES = frozenset({"scheduled", "vacancy_transition"})
HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def state_hash(value: object) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


class CrosstownVacantRoomba(RoombaController):
    def __init__(self, **kwargs: Any) -> None:
        super().__init__(site=SITE, **kwargs)
        self.producer_file = (
            self.presence_dir / "home-events-outbox/producer-state.json"
        )
        self.latest_file = self.root / "latest-status.json"
        self.log_file = self.home / ".openclaw/logs/crosstown-vacant-roomba.log"

    def _log(self, message: str) -> None:
        self._ensure_directory(self.log_file.parent)
        if self.log_file.exists() and self.log_file.stat().st_size > MAX_FILE_BYTES:
            rotated = self.log_file.with_suffix(".log.1")
            os.replace(self.log_file, rotated)
            os.chmod(rotated, 0o600)
        descriptor = os.open(
            self.log_file,
            os.O_WRONLY
            | os.O_APPEND
            | os.O_CREAT
            | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            os.write(
                descriptor,
                f"{isoformat(self.clock())} {message}\n".encode("utf-8"),
            )
        finally:
            os.close(descriptor)

    def _validated_presence(self, now: datetime) -> Mapping[str, Any]:
        canonical = self._read_json(self.state_file, exact_mode=0o600)
        producer = self._read_json(self.producer_file, exact_mode=0o600)
        if not isinstance(canonical, dict) or not isinstance(producer, dict):
            raise AutomationError("presence_state_invalid")
        if frozenset(producer) != frozenset(
            {
                "schema_version",
                "sequence",
                "observation_id",
                "state_hash",
                "evaluated_at",
            }
        ):
            raise AutomationError("producer_state_invalid")
        if (
            producer.get("schema_version") != 1
            or not isinstance(producer.get("sequence"), int)
            or isinstance(producer.get("sequence"), bool)
            or producer["sequence"] < 1
            or not isinstance(producer.get("observation_id"), str)
            or HASH_RE.fullmatch(producer["observation_id"]) is None
            or not isinstance(producer.get("state_hash"), str)
            or HASH_RE.fullmatch(producer["state_hash"]) is None
        ):
            raise AutomationError("producer_state_invalid")
        evaluated_at = parse_time(producer.get("evaluated_at"))
        age = now.astimezone(timezone.utc) - evaluated_at
        if age < -MAX_FUTURE_SKEW or age > MAX_PRESENCE_AGE:
            raise AutomationError("presence_state_stale")
        if (
            canonical.get("timestamp") != producer["evaluated_at"]
            or state_hash(canonical) != producer["state_hash"]
        ):
            raise AutomationError("presence_state_mismatch")
        site_state = canonical.get(SITE)
        if not isinstance(site_state, dict):
            raise AutomationError("presence_state_invalid")
        if (
            site_state.get("occupancy") != "confirmed_vacant"
            or site_state.get("fresh") is not True
        ):
            raise AutomationError("site_not_confirmed_vacant")
        snapshot = Presence(self.state_file, now)
        if snapshot.state != canonical or snapshot.modes[SITE] != "vacant":
            raise AutomationError("presence_state_stale")
        parse_time(site_state.get("stateChangedAt"))
        return site_state

    def _recent_cat_activity(self, now: datetime) -> bool:
        history = self._command_json(
            [
                "litter-robot",
                "--json",
                "history",
                "crosstown-litter-robot",
                str(HISTORY_LIMIT),
            ],
            "litter_history_unavailable",
        )
        if (
            history.get("ok") is not True
            or history.get("alias") != "crosstown-litter-robot"
            or history.get("site") != SITE
            or not isinstance(history.get("history"), list)
        ):
            raise AutomationError("litter_history_invalid")
        cutoff = now.astimezone(timezone.utc) - RECENT_CAT_ACTIVITY
        for item in history["history"]:
            if not isinstance(item, dict):
                raise AutomationError("litter_history_invalid")
            action = item.get("action")
            timestamp = parse_time(item.get("timestamp"))
            if timestamp > now.astimezone(timezone.utc) + MAX_FUTURE_SKEW:
                raise AutomationError("litter_history_invalid")
            if (
                isinstance(action, str)
                and action.strip().lower() in CAT_ACTIVITY_ACTIONS
                and timestamp >= cutoff
            ):
                return True
        return False

    def _finish(
        self,
        record_path: Path,
        record: dict[str, Any],
        *,
        outcome: str,
        ok: bool,
        started_robots: Sequence[str] = (),
        reason: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        record.update(
            {
                "completed_at": isoformat(self.clock()),
                "outcome": outcome,
                "started_robots": list(started_robots),
                "reason": reason,
            }
        )
        self._atomic_write(record_path, record)
        try:
            self._publish_latest(record)
        except (AutomationError, OSError):
            # The durable daily record remains authoritative. Dashboard
            # telemetry must not turn a completed decision into a command
            # failure or invite an unsafe retry.
            pass
        try:
            self._log(f"source={record['source']} outcome={outcome}")
        except (AutomationError, OSError):
            pass
        response: dict[str, Any] = {
            "ok": ok,
            "outcome": outcome,
            "site": SITE,
            "local_date": record["local_date"],
        }
        if started_robots:
            response["started_robots"] = list(started_robots)
        if reason:
            response["reason"] = reason
        return (0 if ok else 1), response

    def _publish_latest(
        self,
        record: Mapping[str, Any],
        *,
        outcome: str | None = None,
        reason: str | None = None,
        decision_outcome: str | None = None,
    ) -> None:
        value = {
            "schema_version": SCHEMA_VERSION,
            "site": SITE,
            "evaluated_at": isoformat(self.clock()),
            "local_date": record.get("local_date"),
            "source": record.get("source"),
            "outcome": outcome or record.get("outcome"),
            "reason": reason if reason is not None else record.get("reason"),
            "decision_outcome": decision_outcome,
            "vacancy_state_changed_at": record.get("vacancy_state_changed_at"),
            "started_robots": list(record.get("started_robots") or []),
            "checks": dict(record.get("checks") or {}),
        }
        self._atomic_write(self.latest_file, value)

    def run(self, source: str) -> tuple[int, dict[str, Any]]:
        if source not in SOURCES:
            return 2, {"ok": False, "outcome": "invalid_source"}
        try:
            with self.locked():
                now = self.clock().astimezone(timezone.utc)
                local_date = now.astimezone(LOCAL_TIMEZONE).date().isoformat()
                return self._run_locked(source, now, local_date)
        except (AutomationError, OSError) as exc:
            local_date = self.clock().astimezone(LOCAL_TIMEZONE).date().isoformat()
            reason = exc.code if isinstance(exc, AutomationError) else "runtime_io_error"
            try:
                self._publish_latest(
                    {
                        "local_date": local_date,
                        "source": source,
                        "checks": {},
                    },
                    outcome="failed",
                    reason=reason,
                )
            except (AutomationError, OSError):
                pass
            try:
                self._log(f"source={source} outcome=failed reason={reason}")
            except (AutomationError, OSError):
                pass
            return 1, {
                "ok": False,
                "outcome": "failed",
                "site": SITE,
                "local_date": local_date,
                "reason": reason,
            }

    def _run_locked(
        self, source: str, now: datetime, local_date: str
    ) -> tuple[int, dict[str, Any]]:
        record_path = self.runs_dir / f"{local_date}.json"
        if record_path.exists():
            existing = self._read_json(record_path, exact_mode=0o600)
            if not isinstance(existing, dict):
                raise AutomationError("daily_record_invalid")
            self._publish_latest(
                {
                    **existing,
                    "source": source,
                },
                outcome="already_handled",
                reason="daily_already_handled",
                decision_outcome=existing.get("outcome"),
            )
            self._log(f"source={source} outcome=already_handled")
            return 0, {
                "ok": True,
                "outcome": "already_handled",
                "site": SITE,
                "local_date": local_date,
            }

        try:
            site_state = self._validated_presence(now)
        except AutomationError as exc:
            if exc.code == "site_not_confirmed_vacant":
                self._publish_latest(
                    {
                        "local_date": local_date,
                        "source": source,
                        "checks": {"presence": "not_confirmed_vacant"},
                    },
                    outcome="not_vacant",
                )
                self._log(f"source={source} outcome=not_vacant")
                return 0, {
                    "ok": True,
                    "outcome": "not_vacant",
                    "site": SITE,
                    "local_date": local_date,
                }
            raise

        record: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "site": SITE,
            "local_date": local_date,
            "source": source,
            "vacancy_state_changed_at": site_state["stateChangedAt"],
            "started_at": isoformat(now),
            "completed_at": None,
            "outcome": "in_progress",
            "started_robots": [],
            "reason": None,
            "checks": {"presence": "confirmed_vacant"},
        }
        # Commit intent before any external read or command. An interruption
        # therefore cannot cause an uncertain physical start to be retried.
        self._atomic_write(record_path, record)

        started: list[str] = []
        try:
            if self._snoozed(now):
                record["checks"]["snooze"] = "active"
                return self._finish(
                    record_path,
                    record,
                    outcome="snoozed",
                    ok=True,
                    reason="snoozed",
                )
            record["checks"]["snooze"] = "clear"
            if self._recent_cat_activity(now):
                record["checks"]["recent_cat_activity"] = True
                return self._finish(
                    record_path,
                    record,
                    outcome="recent_cat_activity",
                    ok=True,
                    reason="recent_cat_activity",
                )
            record["checks"]["recent_cat_activity"] = False

            def guard() -> None:
                current = self._validated_presence(self.clock())
                if current["stateChangedAt"] != record["vacancy_state_changed_at"]:
                    raise AutomationError("presence_state_mismatch")

            outcome = self._start_locked(
                ROBOTS[SITE], started, guard=guard, checks=record["checks"],
            )
            if outcome == "snoozed":
                record["checks"]["snooze"] = "active"
            return self._finish(
                record_path,
                record,
                outcome="robot_not_ready" if outcome == "cooldown" else outcome,
                ok=True,
                started_robots=started,
                reason={"already_cleaning": "already_satisfied", "started": None}.get(
                    outcome, outcome
                ),
            )
        except AutomationError as exc:
            return self._finish(
                record_path, record, outcome="failed", ok=False,
                started_robots=started, reason=exc.code,
            )


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=sorted(SOURCES), required=True)
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    code, response = CrosstownVacantRoomba().run(args.source)
    print(canonical_json(response).decode("utf-8"))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
