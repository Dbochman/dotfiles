#!/usr/bin/env python3
"""Deliver one fixed-template Stage 3 home-event reservation at most once."""

from __future__ import annotations

import argparse
from contextlib import closing
from datetime import datetime, timedelta, timezone
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
from zoneinfo import ZoneInfo
from typing import Any, Callable, Mapping


sys.path.insert(0, str(Path(__file__).resolve().parent))
from presence_state import read_presence  # noqa: E402
from home_event_bus import (  # noqa: E402
    EventStore,
    HomeEventError,
    RuntimePaths,
    camera_checks,
    load_delivery_policy,
    utc_now,
    validate_runtime,
)


OPENCLAW_BIN = "/opt/homebrew/bin/openclaw"
DEFAULT_MESSAGES_DB = Path.home() / "Library" / "Messages" / "chat.db"
TARGET_RE = re.compile(r"^chat_id:[1-9][0-9]{0,17}$")
SAFE_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
RESERVATION_RE = re.compile(r"^res_[0-9a-f]{32}$")
SEND_TIMEOUT_SECONDS = 45
MAX_RECEIPT_BYTES = 64 * 1024
APPLE_EPOCH_OFFSET_SECONDS = 978_307_200
RECONCILIATION_CLOCK_SKEW = timedelta(seconds=5)
RECONCILIATION_SEND_WINDOW = timedelta(minutes=5)
RECONCILIATION_LOOKBACK = timedelta(minutes=15)
RECONCILIATION_HISTORY_HORIZON = timedelta(days=7)
MAX_RECONCILIATION_CANDIDATES = 2
MANUAL_RECONCILIATION_CODES = {
    "ambiguous": "message_local_delivery_ambiguous",
    "pending": "message_local_delivery_pending",
    "unavailable": "message_history_unavailable",
}

TEMPLATES = {
    "person_activity": (
        "{site} is marked vacant. Person activity was detected, and no resident "
        "arrival was detected during the following 15 minutes. Do you recognize "
        "this activity?"
    ),
    "access_activity": (
        "{site} is marked vacant. The front entry is recorded as unlocked or open, "
        "and no resident presence was confirmed during the following 15 minutes. "
        "Do you recognize this state?"
    ),
    "person_and_access": (
        "{site} is marked vacant. Person activity and an unlock or door opening "
        "were detected, and no resident arrival was detected during the following "
        "15 minutes. Do you recognize this activity?"
    ),
}

CAMERA_CLAUSES = {
    "person_visible": "A person was visible in at least one camera check.",
    "no_person_visible": "No person was visible in the scheduled camera checks.",
    "uncertain": "The camera checks were inconclusive.",
    "unavailable": "Camera evidence was unavailable.",
}


def with_camera_checks(connection: sqlite3.Connection, row: sqlite3.Row) -> dict:
    value = dict(row)
    evaluation_id = row["camera_evaluation_id"]
    if evaluation_id is None:
        return value
    try:
        evaluation = connection.execute(
            "SELECT trigger_at FROM camera_evaluations WHERE id=? AND site=?",
            (evaluation_id, row["site"]),
        ).fetchone()
        if evaluation is not None:
            local = parse_time(evaluation["trigger_at"]).astimezone(ZoneInfo("America/New_York"))
            value["camera_time"] = local.strftime("%I:%M %p %Z").lstrip("0")
            value["checks"] = camera_checks(connection, evaluation_id)
    except (sqlite3.Error, DeliveryError, KeyError, ValueError, OverflowError):
        # Optional evidence must never prevent a reserved text alert.
        pass
    return value


def camera_clause(result: str, checks: list[dict]) -> str:
    # Render only fixed labels. The identical formatter is used for local
    # receipt reconciliation. Never interpolate model text or device names.
    if not checks:
        return CAMERA_CLAUSES[result]
    if result == "unavailable":
        if all("analysis" in (c["error_code"] or "") for c in checks):
            return "Camera analysis was unavailable."
        return CAMERA_CLAUSES[result]
    sources = {
        ("ring", "driveway"): "Ring driveway",
        ("ring", "front_door"): "Ring front door",
        ("nest", "interior"): "Nest interior",
    }
    def views(outcome):
        return [label for key, label in sources.items()
                if any((c["provider"], c["camera"]) == key and c["result"] == outcome
                       for c in checks)]

    partial = any(c["result"] in ("failed", "uncertain") for c in checks)
    if result == "person_visible" and views("person"):
        return " and ".join(views("person")) + " showed a person." + (
            " Camera coverage was partial." if partial else "")
    if result == "uncertain" and partial and views("clear"):
        return ("No person was visible in the usable " + " and ".join(views("clear"))
                + " frames. Camera coverage was partial.")
    return CAMERA_CLAUSES[result]


class DeliveryError(Exception):
    def __init__(self, code: str, *, uncertain: bool = False):
        super().__init__(code)
        self.code = code
        self.uncertain = uncertain


def parse_time(value: Any) -> datetime:
    if not isinstance(value, str) or len(value) > 64:
        raise DeliveryError("invalid_timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise DeliveryError("invalid_timestamp") from exc
    if parsed.tzinfo is None:
        raise DeliveryError("invalid_timestamp")
    return parsed.astimezone(timezone.utc)


def format_time(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def render_message(row: Mapping[str, Any]) -> str:
    template_code = row.get("template_code")
    site = row.get("site")
    if template_code not in TEMPLATES or site not in {"cabin", "crosstown"}:
        raise DeliveryError("reservation_invalid")
    message = TEMPLATES[template_code].format(
        site="Cabin" if site == "cabin" else "Crosstown"
    )
    camera_result = row.get("camera_result")
    if camera_result is not None:
        if camera_result not in CAMERA_CLAUSES:
            raise DeliveryError("reservation_invalid")
        checks = row.get("checks", [])
        message += " " + camera_clause(camera_result, checks)
        if row.get("camera_time") and (
            camera_result in ("unavailable", "uncertain")
            or any(c["result"] in ("failed", "uncertain") for c in checks)
        ):
            message += f" Check camera history around {row['camera_time']}."
    return message


def reconcile_local_imessage(
    messages_db: Path,
    target: str,
    message: str,
    attempted_at: datetime,
) -> str:
    """Classify one exact local Messages record without returning private data."""

    if not messages_db.is_absolute() or TARGET_RE.fullmatch(target) is None:
        return "unavailable"
    try:
        metadata = messages_db.lstat()
    except OSError:
        return "unavailable"
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISREG(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) & 0o022
        or metadata.st_size <= 0
    ):
        return "unavailable"

    start = attempted_at - RECONCILIATION_CLOCK_SKEW
    end = attempted_at + RECONCILIATION_SEND_WINDOW
    start_apple = int(start.timestamp()) - APPLE_EPOCH_OFFSET_SECONDS
    end_apple = int(end.timestamp()) - APPLE_EPOCH_OFFSET_SECONDS
    chat_id = int(target.removeprefix("chat_id:"))
    try:
        connection = sqlite3.connect(
            "file:" + str(messages_db) + "?mode=ro", uri=True, timeout=1
        )
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA query_only = ON")
            rows = connection.execute(
                """
                SELECT m.is_sent, m.is_delivered, m.is_finished, m.error
                FROM message AS m
                JOIN chat_message_join AS cmj ON cmj.message_id = m.ROWID
                WHERE cmj.chat_id = ?
                  AND m.is_from_me = 1
                  AND m.service = 'iMessage'
                  AND COALESCE(m.item_type, 0) = 0
                  AND COALESCE(m.is_empty, 0) = 0
                  AND m.text = ? COLLATE BINARY
                  AND (
                    m.date BETWEEN ? AND ?
                    OR m.date BETWEEN ? AND ?
                  )
                ORDER BY m.date, m.ROWID
                LIMIT ?
                """,
                (
                    chat_id,
                    message,
                    start_apple,
                    end_apple,
                    start_apple * 1_000_000_000,
                    end_apple * 1_000_000_000,
                    MAX_RECONCILIATION_CANDIDATES,
                ),
            ).fetchall()
        finally:
            connection.close()
    except (OSError, sqlite3.Error, ValueError):
        return "unavailable"

    if not rows:
        return "not_found"
    if len(rows) != 1:
        return "ambiguous"
    row = rows[0]
    if int(row["error"] or 0) != 0 or (
        int(row["is_finished"] or 0) == 1 and int(row["is_sent"] or 0) != 1
    ):
        return "failed"
    if (
        int(row["is_sent"] or 0) == 1
        and int(row["is_delivered"] or 0) == 1
        and int(row["error"] or 0) == 0
    ):
        return "delivered"
    return "pending"


def validate_receipt(stdout: str, target: str) -> None:
    if not stdout or len(stdout.encode("utf-8")) > MAX_RECEIPT_BYTES:
        raise DeliveryError("message_receipt_invalid", uncertain=True)
    try:
        payload = json.loads(stdout)
    except (json.JSONDecodeError, ValueError) as exc:
        raise DeliveryError("message_receipt_invalid", uncertain=True) from exc
    expected = {"action", "channel", "dryRun", "handledBy", "payload"}
    channel_payload = payload.get("payload") if isinstance(payload, dict) else None
    result = (
        channel_payload.get("result") if isinstance(channel_payload, dict) else None
    )
    top_id = payload.get("messageId") if isinstance(payload, dict) else None
    nested_id = result.get("messageId") if isinstance(result, dict) else None
    message_id = top_id or nested_id
    via = channel_payload.get("via") if isinstance(channel_payload, dict) else None
    delivery_status = (
        channel_payload.get("deliveryStatus")
        if isinstance(channel_payload, dict)
        else None
    )
    transport_valid = via == "gateway" or (
        via == "direct" and delivery_status == "sent"
    )
    if (
        not isinstance(payload, dict)
        or not expected.issubset(payload)
        or set(payload) - (expected | {"messageId"})
        or payload.get("action") != "send"
        or payload.get("channel") != "imessage"
        or payload.get("dryRun") is not False
        or payload.get("handledBy") != "core"
        or not isinstance(channel_payload, dict)
        or channel_payload.get("channel") != "imessage"
        or channel_payload.get("to") != target
        or not transport_valid
        or not isinstance(result, dict)
        or not isinstance(message_id, str)
        or not 1 <= len(message_id) <= 128
        or any(ord(character) < 0x20 for character in message_id)
        or message_id == "unknown"
        or (top_id is not None and nested_id is not None and top_id != nested_id)
    ):
        raise DeliveryError("message_receipt_invalid", uncertain=True)


def send_message(target: str, message: str) -> None:
    child_env = {
        "HOME": str(Path.home()),
        "PATH": "/Users/dbochman/.local/share/openclaw/runtimes/node-v24.22.1-darwin-arm64/bin:/opt/homebrew/bin:/usr/bin:/bin",
        "LANG": "en_US.UTF-8",
        "SSL_CERT_FILE": "/opt/homebrew/etc/ca-certificates/cert.pem",
        "CURL_CA_BUNDLE": "/opt/homebrew/etc/ca-certificates/cert.pem",
        "NODE_OPTIONS": "--use-openssl-ca",
    }
    for key in ("OPENCLAW_GATEWAY_TOKEN", "OPENCLAW_GATEWAY_PASSWORD"):
        value = os.environ.get(key, "")
        if value:
            child_env[key] = value
    try:
        result = subprocess.run(
            [
                OPENCLAW_BIN,
                "message",
                "send",
                "--channel",
                "imessage",
                "--target",
                target,
                "--message",
                message,
                "--json",
            ],
            capture_output=True,
            text=True,
            timeout=SEND_TIMEOUT_SECONDS,
            env=child_env,
        )
    except subprocess.TimeoutExpired as exc:
        raise DeliveryError("message_send_timeout", uncertain=True) from exc
    except OSError as exc:
        raise DeliveryError("message_command_unavailable") from exc
    if result.returncode != 0:
        raise DeliveryError("message_send_failed", uncertain=True)
    validate_receipt(result.stdout, target)


class DeliveryWorker:
    def __init__(
        self,
        root: Path,
        presence_state: Path,
        target: str,
        *,
        messages_db: Path = DEFAULT_MESSAGES_DB,
        clock: Callable[[], str] = utc_now,
    ) -> None:
        self.paths = validate_runtime(root)
        self.store = EventStore(self.paths, clock=clock)
        self.presence_state = presence_state
        self.target = target
        self.messages_db = messages_db
        self.clock = clock

    def now(self) -> datetime:
        return parse_time(self.clock())

    @staticmethod
    def _runtime_update(
        connection: sqlite3.Connection,
        *,
        now: str,
        health: str,
        attempt: bool = False,
        success: bool = False,
        error_code: str | None = None,
    ) -> None:
        connection.execute(
            """
            UPDATE delivery_runtime SET
                health = ?, updated_at = ?,
                last_attempt_at = CASE WHEN ? THEN ? ELSE last_attempt_at END,
                last_success_at = CASE WHEN ? THEN ? ELSE last_success_at END,
                last_error_at = CASE WHEN ? IS NOT NULL THEN ? ELSE last_error_at END,
                last_error_code = CASE
                    WHEN ? IS NOT NULL THEN ? ELSE last_error_code END
            WHERE singleton = 1
            """,
            (
                health,
                now,
                int(attempt),
                now,
                int(success),
                now,
                error_code,
                now,
                error_code,
                error_code,
            ),
        )

    def _claim(self) -> Mapping[str, Any] | None:
        now = format_time(self.now())
        with closing(self.store.connect()) as connection:
            # Mode changes take this worker's lock. A new item arriving
            # after an empty read remains durable until the next dispatch.
            mode, health = connection.execute(
                "SELECT r.mode, w.health FROM runtime_status r JOIN delivery_runtime w "
                "ON w.singleton = r.singleton WHERE r.singleton = 1"
            ).fetchone()
            if mode != "limited_delivery":
                if health != "disabled":
                    self._runtime_update(connection, now=now, health="disabled")
                    connection.commit()
                return None
            try:
                policy = load_delivery_policy(self.paths)
            except HomeEventError as exc:
                self._runtime_update(
                    connection,
                    now=now,
                    health="degraded",
                    error_code="delivery_policy_unavailable",
                )
                connection.commit()
                raise DeliveryError("delivery_policy_unavailable") from exc
            if policy["active"] is not True:
                self._runtime_update(
                    connection,
                    now=now,
                    health="degraded",
                    error_code="delivery_policy_inactive",
                )
                connection.commit()
                raise DeliveryError("delivery_policy_inactive")
            if not connection.execute(
                "SELECT 1 FROM notification_outbox WHERE status = 'reserved' LIMIT 1"
            ).fetchone():
                if health != "ok":
                    self._runtime_update(connection, now=now, health="ok")
                    connection.commit()
                return None
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE notification_outbox
                SET status = 'unknown', error_code = 'prior_attempt_uncertain',
                    reviewed_at = NULL, review_outcome = NULL, updated_at = ?
                WHERE status = 'reserved' AND attempt_count > 0
                """,
                (now,),
            )
            connection.execute(
                """
                UPDATE notification_outbox
                SET status = 'burned', error_code = 'reservation_expired',
                    updated_at = ?
                WHERE status = 'reserved' AND attempt_count = 0
                  AND reserved_until < ?
                """,
                (now, now),
            )
            row = connection.execute(
                """
                SELECT * FROM notification_outbox
                WHERE status = 'reserved' AND attempt_count = 0
                  AND reserved_until >= ?
                ORDER BY id LIMIT 1
                """,
                (now,),
            ).fetchone()
            if row is None:
                self._runtime_update(connection, now=now, health="ok")
                connection.commit()
                return None
            if (
                row["recipient_route"] != "dylan"
                or row["template_code"] not in TEMPLATES
                or row["site"] not in policy["sites"]
                or row["template_code"] not in policy["incident_classes"]
                or row["recipient_route"] not in policy["recipient_routes"]
                or not isinstance(row["reservation_token"], str)
                or RESERVATION_RE.fullmatch(row["reservation_token"]) is None
                or (
                    row["camera_result"] is not None
                    and (
                        policy["camera_enabled"] is not True
                        or row["camera_result"] not in CAMERA_CLAUSES
                        or type(row["camera_evaluation_id"]) is not int
                    )
                )
                or (
                    row["camera_result"] is None
                    and row["camera_evaluation_id"] is not None
                )
            ):
                connection.execute(
                    """
                    UPDATE notification_outbox
                    SET status = 'dead_letter', error_code = 'reservation_invalid',
                        updated_at = ? WHERE id = ?
                    """,
                    (now, row["id"]),
                )
                self._runtime_update(
                    connection,
                    now=now,
                    health="degraded",
                    error_code="reservation_invalid",
                )
                connection.commit()
                raise DeliveryError("reservation_invalid")
            connection.execute(
                """
                UPDATE notification_outbox
                SET attempt_count = 1, last_attempt_at = ?, updated_at = ?
                WHERE id = ? AND status = 'reserved' AND attempt_count = 0
                """,
                (now, now, row["id"]),
            )
            self._runtime_update(
                connection, now=now, health="ok", attempt=True
            )
            connection.commit()
            return with_camera_checks(connection, row)

    def _configuration_error(self, code: str) -> None:
        now = format_time(self.now())
        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            self._runtime_update(
                connection, now=now, health="degraded", error_code=code
            )
            connection.commit()
        self.store.write_status_best_effort()

    @staticmethod
    def _increment(connection: sqlite3.Connection, name: str) -> None:
        connection.execute(
            """
            INSERT INTO service_counters(name, value) VALUES (?, 1)
            ON CONFLICT(name) DO UPDATE SET value = value + 1
            """,
            (name,),
        )

    def _record_local_resolution(
        self,
        row_id: int,
        *,
        expected_status: str,
        evidence: str,
        attempted_at: datetime,
    ) -> str | None:
        if evidence not in {"delivered", "failed", "absent"}:
            return None
        now = format_time(self.now())
        if evidence == "delivered":
            status_value = "sent"
            error_code = None
            counter = "delivery_reconciled_sent"
        else:
            status_value = "dead_letter"
            error_code = (
                "message_local_record_absent"
                if evidence == "absent"
                else "message_local_delivery_failed"
            )
            counter = "delivery_reconciled_failed"
        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE notification_outbox
                SET status = ?, sent_at = CASE WHEN ? = 'sent' THEN ? ELSE NULL END,
                    error_code = ?, reviewed_at = NULL, review_outcome = NULL,
                    updated_at = ?
                WHERE id = ? AND status = ? AND attempt_count = 1
                  AND reviewed_at IS NULL
                """,
                (
                    status_value,
                    status_value,
                    format_time(attempted_at),
                    error_code,
                    now,
                    row_id,
                    expected_status,
                ),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                return None
            self._increment(connection, counter)
            if evidence == "delivered":
                self._runtime_update(
                    connection, now=now, health="ok", success=True
                )
            else:
                self._runtime_update(
                    connection,
                    now=now,
                    health="degraded",
                    error_code=error_code,
                )
            connection.commit()
        return status_value

    def _mark_manual_reconciliation(self, row_id: int, evidence: str) -> bool:
        error_code = MANUAL_RECONCILIATION_CODES.get(evidence)
        if error_code is None:
            return False
        now = format_time(self.now())
        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE notification_outbox
                SET error_code = ?, updated_at = ?
                WHERE id = ? AND status = 'unknown' AND attempt_count = 1
                  AND reviewed_at IS NULL
                """,
                (error_code, now, row_id),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                return False
            self._increment(connection, "delivery_reconciliation_manual")
            self._runtime_update(
                connection,
                now=now,
                health="degraded",
                error_code=error_code,
            )
            connection.commit()
        return True

    def _reconcile_recent_unknowns(self) -> Mapping[str, int]:
        now = self.now()
        horizon = format_time(now - RECONCILIATION_HISTORY_HORIZON)
        terminal_codes = tuple(sorted(MANUAL_RECONCILIATION_CODES.values()))
        with closing(self.store.connect(read_only=True)) as connection:
            rows = [
                with_camera_checks(connection, row)
                for row in connection.execute(
                    """
                    SELECT * FROM notification_outbox
                    WHERE status = 'unknown' AND reviewed_at IS NULL
                      AND attempt_count = 1 AND last_attempt_at >= ?
                      AND recipient_route = 'dylan'
                      AND (
                        error_code IS NULL
                        OR error_code NOT IN (?, ?, ?)
                      )
                    ORDER BY id
                    """,
                    (horizon, *terminal_codes),
                ).fetchall()
            ]
        resolved = {"sent": 0, "failed": 0}
        for row in rows:
            try:
                attempted_at = parse_time(row["last_attempt_at"])
                message = render_message(row)
            except DeliveryError:
                continue
            evidence = reconcile_local_imessage(
                self.messages_db,
                self.target,
                message,
                attempted_at,
            )
            expired = now - attempted_at >= RECONCILIATION_LOOKBACK
            if evidence == "not_found" and expired:
                evidence = "absent"
            outcome = self._record_local_resolution(
                int(row["id"]),
                expected_status="unknown",
                evidence=evidence,
                attempted_at=attempted_at,
            )
            if outcome == "sent":
                resolved["sent"] += 1
            elif outcome == "dead_letter":
                resolved["failed"] += 1
            elif expired:
                self._mark_manual_reconciliation(int(row["id"]), evidence)
        return resolved

    def _finish_without_send(self, row_id: int, code: str) -> None:
        now = format_time(self.now())
        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE notification_outbox
                SET status = 'burned', error_code = ?, updated_at = ?
                WHERE id = ? AND status = 'reserved' AND attempt_count = 1
                """,
                (code, now, row_id),
            )
            self._runtime_update(connection, now=now, health="ok")
            connection.commit()

    def _send_claimed(self, row: Mapping[str, Any]) -> str:
        now_dt = self.now()
        presence = read_presence(self.presence_state, now_dt)
        if presence.get(row["site"]) != "vacant":
            self._finish_without_send(int(row["id"]), "presence_not_vacant")
            return "burned"
        if not TARGET_RE.fullmatch(self.target):
            raise DeliveryError("delivery_target_unavailable")
        message = render_message(row)
        now = format_time(now_dt)
        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            current = connection.execute(
                "SELECT * FROM notification_outbox WHERE id = ?",
                (row["id"],),
            ).fetchone()
            mode = connection.execute(
                "SELECT mode FROM runtime_status WHERE singleton = 1"
            ).fetchone()["mode"]
            if (
                current is None
                or current["status"] != "reserved"
                or current["attempt_count"] != 1
                or current["reservation_token"] != row["reservation_token"]
                or mode != "limited_delivery"
            ):
                if current is not None and current["status"] == "reserved":
                    connection.execute(
                        """
                        UPDATE notification_outbox
                        SET status = 'burned', error_code = 'mode_rollback',
                            updated_at = ? WHERE id = ?
                        """,
                        (now, row["id"]),
                    )
                connection.commit()
                return "burned"
            connection.commit()
        try:
            send_message(self.target, message)
        except DeliveryError as exc:
            if exc.uncertain:
                evidence = reconcile_local_imessage(
                    self.messages_db,
                    self.target,
                    message,
                    now_dt,
                )
                resolved = self._record_local_resolution(
                    int(row["id"]),
                    expected_status="reserved",
                    evidence=evidence,
                    attempted_at=now_dt,
                )
                if resolved is not None:
                    return resolved
            status_value = "unknown" if exc.uncertain else "dead_letter"
            with closing(self.store.connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    UPDATE notification_outbox
                    SET status = ?, error_code = ?,
                        reviewed_at = CASE WHEN ? = 'unknown' THEN NULL ELSE reviewed_at END,
                        review_outcome = CASE WHEN ? = 'unknown' THEN NULL ELSE review_outcome END,
                        updated_at = ?
                    WHERE id = ? AND status = 'reserved' AND attempt_count = 1
                    """,
                    (
                        status_value,
                        exc.code,
                        status_value,
                        status_value,
                        now,
                        row["id"],
                    ),
                )
                self._runtime_update(
                    connection,
                    now=now,
                    health="degraded",
                    error_code=exc.code,
                )
                connection.commit()
            return status_value
        with closing(self.store.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE notification_outbox
                SET status = 'sent', sent_at = ?, error_code = NULL, updated_at = ?
                WHERE id = ? AND status = 'reserved' AND attempt_count = 1
                """,
                (now, now, row["id"]),
            )
            self._runtime_update(
                connection, now=now, health="ok", success=True
            )
            connection.commit()
            return "sent"

    def run_once(self) -> Mapping[str, Any]:
        descriptor = os.open(
            self.paths.delivery_lock,
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
        )
        try:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return {"ok": True, "outcome": "busy"}
            if self.store.runtime_mode() == "limited_delivery":
                if TARGET_RE.fullmatch(self.target) is None:
                    self._configuration_error("delivery_target_unavailable")
                    raise DeliveryError("delivery_target_unavailable")
                reconciled = self._reconcile_recent_unknowns()
                if not any(
                    os.environ.get(key)
                    for key in (
                        "OPENCLAW_GATEWAY_TOKEN",
                        "OPENCLAW_GATEWAY_PASSWORD",
                    )
                ):
                    self._configuration_error("delivery_auth_unavailable")
                    raise DeliveryError("delivery_auth_unavailable")
            else:
                reconciled = {"sent": 0, "failed": 0}
            row = self._claim()
            outcome = "idle" if row is None else self._send_claimed(row)
            if row is not None or any(reconciled.values()):
                self.store.write_status_best_effort()
            result: dict[str, Any] = {"ok": True, "outcome": outcome}
            if any(reconciled.values()):
                result["reconciled"] = reconciled
            return result
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)


def parser() -> argparse.ArgumentParser:
    value = argparse.ArgumentParser(description=__doc__)
    value.add_argument(
        "--root",
        type=Path,
        default=Path(
            os.environ.get("HOME_EVENTS_ROOT", "~/.openclaw/home-events")
        ).expanduser(),
    )
    value.add_argument(
        "--presence-state",
        type=Path,
        default=Path(
            os.environ.get(
                "HOME_EVENTS_PRESENCE_STATE", "~/.openclaw/presence/state.json"
            )
        ).expanduser(),
    )
    value.add_argument(
        "--target", default=os.environ.get("OPENCLAW_DYLAN_IMESSAGE_TARGET", "")
    )
    value.add_argument(
        "--messages-db",
        type=Path,
        default=DEFAULT_MESSAGES_DB,
    )
    return value


def main(argv: list[str] | None = None) -> int:
    os.umask(0o077)
    args = parser().parse_args(argv)
    try:
        result = DeliveryWorker(
            args.root,
            args.presence_state,
            args.target,
            messages_db=args.messages_db,
        ).run_once()
    except (DeliveryError, HomeEventError, OSError, sqlite3.Error) as exc:
        candidate = getattr(exc, "code", "delivery_failed")
        code = candidate if SAFE_CODE_RE.fullmatch(candidate) else "delivery_failed"
        print(json.dumps({"ok": False, "error_code": code}, separators=(",", ":")))
        return 1
    print(json.dumps(result, sort_keys=True, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    sys.exit(main())
