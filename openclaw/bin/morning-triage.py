#!/usr/bin/env python3
"""Validate owner-scoped morning triage handoffs and present safe reminders."""

from __future__ import annotations

import json
import hashlib
import fcntl
import os
import re
import sqlite3
import stat
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
from openclaw_cron_sqlite import connect as connect_cron


TIME_ZONE = ZoneInfo("America/New_York")
HANDOFF_LIMIT_BYTES = 128 * 1024
REVIEW_LIMIT = 20
HANDOFF_ROOT = Path.home() / ".openclaw/morning-triage"
OWNER_JOBS = {
    "julia": "gws-julia-morning-triage-0001",
    "dylan": "b7119197-b8e5-4f7d-9af2-edd268637cc8",
}
HANDOFF_COUNTERS = (
    "processed", "markedRead", "leftUnread", "draftsCreated", "draftsExisting",
    "archived", "trashed",
)


def clean_text(value: object, limit: int) -> str:
    normalized = " ".join(str(value).split())
    if len(normalized) <= limit:
        return normalized
    return f"{normalized[: limit - 1]}…"


def strip_json_fence(value: str) -> str:
    text = value.strip()
    match = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL)
    return match.group(1).strip() if match else text


def safe_nonnegative_int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def validate_handoff(payload: object, today: datetime) -> dict[str, object]:
    if not isinstance(payload, dict) or type(payload.get("schemaVersion")) is not int:
        raise ValueError("invalid_handoff")
    version = payload["schemaVersion"]
    if version not in (1, 2) or payload.get("date") != today.date().isoformat():
        raise ValueError("invalid_handoff")
    if not isinstance(payload.get("unreadAfter"), list) or not all(
        isinstance(item, str) and item for item in payload["unreadAfter"]
    ) or len(payload["unreadAfter"]) > 5000:
        raise ValueError("invalid_handoff")
    if not isinstance(payload.get("attention"), list) or not all(
        isinstance(item, dict) for item in payload["attention"]
    ):
        raise ValueError("invalid_handoff")
    if version == 1:
        return payload
    required = {
        "schemaVersion", "date", "status", "unreadAfter", "attention", "errors",
        "review", "actionReview", "cleanupVerified", "unreadSnapshotVerified", *HANDOFF_COUNTERS,
    }
    if set(payload) != required or payload.get("status") not in ("ok", "partial", "auth_error"):
        raise ValueError("invalid_handoff")
    if any(type(payload.get(key)) is not int or payload[key] < 0 for key in HANDOFF_COUNTERS):
        raise ValueError("invalid_handoff")
    if payload["leftUnread"] != len(set(payload["unreadAfter"])) or len(set(payload["unreadAfter"])) != len(payload["unreadAfter"]):
        raise ValueError("invalid_handoff")
    if payload["markedRead"] > payload["processed"]:
        raise ValueError("invalid_handoff")
    attention_keys = {"messageId", "threadId", "from", "subject", "reason", "deadline", "draftStatus"}
    if len(payload["attention"]) > 100:
        raise ValueError("invalid_handoff")
    for item in payload["attention"]:
        if set(item) != attention_keys or not all(isinstance(value, str) and len(value) <= 700 for value in item.values()):
            raise ValueError("invalid_handoff")
        if not item["messageId"] or not item["threadId"] or item["draftStatus"] not in ("none", "existing", "created"):
            raise ValueError("invalid_handoff")
    errors = payload.get("errors")
    if not isinstance(errors, list) or len(errors) > 100 or not all(isinstance(error, str) and len(error) <= 700 for error in errors):
        raise ValueError("invalid_handoff")
    if payload["status"] == "ok" and errors:
        raise ValueError("invalid_handoff")
    if payload["status"] != "ok" and not errors:
        raise ValueError("invalid_handoff")
    if payload["status"] == "auth_error" and (any(payload[key] for key in HANDOFF_COUNTERS) or payload["attention"]):
        raise ValueError("invalid_handoff")
    review = payload.get("review")
    review_keys = {"mode", "status", "inboxTotal", "inboxUnread", "actionMessageCount", "inventoryComplete", "errors"}
    if not isinstance(review, dict) or set(review) != review_keys or review.get("mode") != "preview":
        raise ValueError("invalid_handoff")
    if review.get("status") not in ("ok", "partial", "unavailable"):
        raise ValueError("invalid_handoff")
    for key in ("inboxTotal", "inboxUnread", "actionMessageCount"):
        if review[key] is not None and (type(review[key]) is not int or review[key] < 0):
            raise ValueError("invalid_handoff")
    if type(review["inventoryComplete"]) is not bool or type(payload["unreadSnapshotVerified"]) is not bool:
        raise ValueError("invalid_handoff")
    if payload["cleanupVerified"] is not None and type(payload["cleanupVerified"]) is not bool:
        raise ValueError("invalid_handoff")
    if review["status"] == "ok" and (not review["inventoryComplete"] or any(review[key] is None for key in ("inboxTotal", "inboxUnread", "actionMessageCount"))):
        raise ValueError("invalid_handoff")
    review_errors = review["errors"]
    if not isinstance(review_errors, list) or len(review_errors) > 20 or not all(
        isinstance(error, str) and 0 < len(error) <= 700 for error in review_errors
    ):
        raise ValueError("invalid_handoff")
    if (review["status"] == "ok") != (not review_errors):
        raise ValueError("invalid_handoff")
    if payload["status"] == "ok" and (payload["cleanupVerified"] is not True or not payload["unreadSnapshotVerified"]):
        raise ValueError("invalid_handoff")
    if payload["status"] == "auth_error" and (
        review["status"] != "unavailable" or review["inventoryComplete"]
        or payload["cleanupVerified"] is not None or payload["unreadSnapshotVerified"]
        or payload["actionReview"] or any(review[key] is not None for key in (
            "inboxTotal", "inboxUnread", "actionMessageCount",
        ))
    ):
        raise ValueError("invalid_handoff")
    entries = payload["actionReview"]
    if not isinstance(entries, list) or len(entries) > REVIEW_LIMIT:
        raise ValueError("invalid_handoff")
    if review["status"] == "unavailable" and (
        entries or review["inventoryComplete"]
        or any(review[key] is not None for key in ("inboxTotal", "inboxUnread", "actionMessageCount"))
    ):
        raise ValueError("invalid_handoff")
    if not review["inventoryComplete"] and review["actionMessageCount"] is not None:
        raise ValueError("invalid_handoff")
    if review["actionMessageCount"] is not None and len(entries) > review["actionMessageCount"]:
        raise ValueError("invalid_handoff")
    seen = set()
    for item in entries:
        if not isinstance(item, dict) or item.get("state") not in {"needs_you", "waiting", "resolved_candidate", "needs_context"}:
            raise ValueError("invalid_handoff")
        if set(item) != {"messageId", "threadId", "subject", "reason", "nextStep", "deadline", "activityKey", "state", "ageDays", "urgent", "protected", "draftStatus"}:
            raise ValueError("invalid_handoff")
        for key in ("messageId", "threadId", "subject", "reason", "nextStep", "deadline", "activityKey"):
            if not isinstance(item.get(key), str) or len(item[key]) > 700:
                raise ValueError("invalid_handoff")
        if not item["messageId"] or not item["threadId"] or not item["reason"] or not item["nextStep"]:
            raise ValueError("invalid_handoff")
        if item["threadId"] in seen or not re.fullmatch(r"[a-f0-9]{64}", item["activityKey"]):
            raise ValueError("invalid_handoff")
        seen.add(item["threadId"])
        if type(item.get("ageDays")) is not int or item["ageDays"] < 0:
            raise ValueError("invalid_handoff")
        if any(type(item.get(key)) is not bool for key in ("urgent", "protected")):
            raise ValueError("invalid_handoff")
        if item.get("draftStatus") not in ("none", "existing", "created"):
            raise ValueError("invalid_handoff")
        if item["deadline"]:
            try:
                parsed_date = datetime.strptime(item["deadline"], "%Y-%m-%d")
            except ValueError:
                raise ValueError("invalid_handoff") from None
            if parsed_date.strftime("%Y-%m-%d") != item["deadline"]:
                raise ValueError("invalid_handoff")
    return payload


def review_presentation(items, previous, today, *, attention=(), previous_attention=()):
    old_items = {item["threadId"]: item for item in previous}
    presented = []
    for item in items:
        old = old_items.get(item["threadId"])
        fields = ("activityKey", "state", "deadline", "draftStatus", "urgent")
        unchanged = old is not None and all(old.get(key) == item.get(key) for key in fields)
        confirmed = [entry for entry in attention if entry.get("threadId") == item["threadId"]]
        old_confirmed = [entry for entry in previous_attention if entry.get("threadId") == item["threadId"]]
        unchanged = unchanged and confirmed == old_confirmed
        due = bool(item["deadline"]) and item["deadline"] <= (today.date() + timedelta(days=1)).isoformat()
        for entry in confirmed:
            deadline = entry.get("deadline", "")
            if deadline:
                try:
                    confirmed_date = datetime.strptime(deadline, "%Y-%m-%d").date()
                    due = due or confirmed_date <= today.date() + timedelta(days=1)
                except ValueError:
                    due = True
        needs_disposition = unchanged and item["ageDays"] >= 7 and today.weekday() == 0
        group = "urgent_or_due" if item["urgent"] or due else "decision_needed" if needs_disposition else "unchanged" if unchanged else "new_or_changed"
        presented.append({
            **{key: item[key] for key in ("subject", "reason", "nextStep", "deadline", "draftStatus", "state", "ageDays")},
            "group": group,
        })
    return presented


def _private_directory(path: Path, *, create: bool = False) -> None:
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    metadata = path.lstat()
    if (
        not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise ValueError("unsafe_handoff_directory")


def _private_bytes(path: Path, limit: int) -> bytes:
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as source:
        metadata = os.fstat(source.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_nlink != 1
            or not 0 < metadata.st_size <= limit
        ):
            raise ValueError("invalid_handoff_file")
        content = source.read(limit + 1)
    if len(content) > limit:
        raise ValueError("invalid_handoff_file")
    return content


def _active_run(db_path: Path, store_key: str, job_id: str, today: datetime) -> int:
    connection = connect_cron(db_path)
    try:
        connection.execute("BEGIN")
        compact = "state_json" in {
            column[1] for column in connection.execute("PRAGMA main.table_info(cron_jobs)")
        }
        job_columns = "enabled, running_at_ms" + (", state_json" if compact else "")
        row = connection.execute(
            f"SELECT {job_columns} FROM cron_jobs WHERE store_key=? AND job_id=?",
            (store_key, job_id),
        ).fetchone()
        if row is None or row[0] != 1 or type(row[1]) is not int:
            raise ValueError("active_triage_run_missing")
        state = json.loads(row[2]) if compact else {}
        if not isinstance(state, dict):
            raise ValueError("active_triage_run_missing")
        receipt_backed = "runningReceiptId" in state
        if receipt_backed and (
            not isinstance(state["runningReceiptId"], str)
            or not state["runningReceiptId"].strip()
            or state.get("queuedAtMs") is not None
        ):
            raise ValueError("active_triage_run_missing")
        task_columns = "started_at, run_id, ended_at" + (", detail_json" if compact else "")
        tasks = connection.execute(
            f"SELECT {task_columns} FROM task_runs "
            "WHERE runtime='cron' AND source_id=? AND status='running' LIMIT 2",
            (job_id,),
        ).fetchall()
        if len(tasks) > 1 or (not receipt_backed and not tasks):
            raise ValueError("active_triage_run_missing")
        if tasks and (
            type(tasks[0][0]) is not int or tasks[0][0] < row[1]
            or tasks[0][2] is not None
            or (receipt_backed and tasks[0][0] != row[1])
        ):
            raise ValueError("active_triage_run_missing")
        run_at_ms = row[1] if receipt_backed else tasks[0][0]
        expected_run_id = f"cron:{job_id}:{run_at_ms}"
        if compact:
            if tasks:
                detail = json.loads(tasks[0][3] or "null")
                if not isinstance(detail, dict) or detail.get("storeKey") != store_key:
                    raise ValueError("active_triage_run_missing")
            receipts = connection.execute(
                "SELECT receipt_id, request_run_id, started_at_ms, finished_at_ms "
                "FROM cron_run_receipts WHERE store_key=? AND job_id=? "
                "AND status='running' LIMIT 2", (store_key, job_id),
            ).fetchall()
            if (
                len(receipts) != 1 or receipts[0][2] != run_at_ms
                or receipts[0][3] is not None
                or not isinstance(receipts[0][0], str) or not receipts[0][0].strip()
                or (receipts[0][1] is not None and not isinstance(receipts[0][1], str))
            ):
                raise ValueError("active_triage_run_missing")
            receipt_id = receipts[0][0].strip()
            if receipt_backed and state["runningReceiptId"] != receipt_id:
                raise ValueError("active_triage_run_missing")
            public_id = (receipts[0][1] or "").strip()
            expected_run_id += f":{receipt_id}"
            if public_id and public_id != receipt_id:
                expected_run_id += f":{public_id}"
        if tasks and tasks[0][1] != expected_run_id:
            raise ValueError("active_triage_run_missing")
        finished = connection.execute(
            "SELECT 1 FROM cron_run_logs WHERE store_key=? AND job_id=? AND run_at_ms>=? LIMIT 1",
            (store_key, job_id, run_at_ms),
        ).fetchone() is not None
    finally:
        connection.close()
    if finished:
        raise ValueError("active_triage_run_missing")
    for timestamp in (row[1], run_at_ms):
        started = datetime.fromtimestamp(timestamp / 1000, TIME_ZONE)
        if started.date() != today.date() or not 0 <= (today - started).total_seconds() <= 1200:
            raise ValueError("active_triage_run_invalid")
    return run_at_ms


def publish_handoff_file(
    path: Path, *, owner: str, db_path: Path, store_key: str,
    root: Path | None = None, now: datetime | None = None,
) -> dict[str, object]:
    if owner not in OWNER_JOBS:
        raise ValueError("handoff_owner_invalid")
    today = (now or datetime.now(TIME_ZONE)).astimezone(TIME_ZONE)
    payload = validate_handoff(json.loads(_private_bytes(path, HANDOFF_LIMIT_BYTES)), today)
    if payload["schemaVersion"] != 2:
        raise ValueError("invalid_handoff")
    job_id = OWNER_JOBS[owner]
    run_at_ms = _active_run(db_path, store_key, job_id, today)
    metadata = {
        "handoffReceiptVersion": 1, "owner": owner, "jobId": job_id,
        "storeKey": store_key, "runAtMs": run_at_ms, "date": payload["date"],
    }
    content = json.dumps(
        {**metadata, "payload": payload}, separators=(",", ":"),
        sort_keys=True, ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    if len(content) > HANDOFF_LIMIT_BYTES + 4096:
        raise ValueError("invalid_handoff_file")
    root = root or HANDOFF_ROOT
    _private_directory(root.parent)
    _private_directory(root, create=True)
    directory = root / owner
    _private_directory(directory, create=True)
    target = directory / f"{run_at_ms}.json"
    if target.exists() or target.is_symlink():
        if _private_bytes(target, HANDOFF_LIMIT_BYTES + 4096) != content:
            raise ValueError("handoff_already_published")
    else:
        descriptor, temporary_name = tempfile.mkstemp(prefix=".handoff-", dir=directory)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as destination:
                os.fchmod(destination.fileno(), 0o600)
                destination.write(content)
                destination.flush()
                os.fsync(destination.fileno())
            if _active_run(db_path, store_key, job_id, today) != run_at_ms:
                raise ValueError("active_triage_run_changed")
            os.link(temporary, target, follow_symlinks=False)
        except FileExistsError:
            if _private_bytes(target, HANDOFF_LIMIT_BYTES + 4096) != content:
                raise ValueError("handoff_already_published") from None
        finally:
            temporary.unlink(missing_ok=True)
    descriptor = os.open(directory, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    if _private_bytes(target, HANDOFF_LIMIT_BYTES + 4096) != content:
        raise ValueError("handoff_write_unverified")
    return {**metadata, "sha256": hashlib.sha256(content).hexdigest()}


def _run_payload(
    summary: str, today: datetime, *, run_at_ms: int, job_id: str,
    store_key: str, root: Path,
) -> dict[str, object]:
    if not isinstance(summary, str) or len(summary.encode("utf-8")) > HANDOFF_LIMIT_BYTES:
        raise ValueError("invalid_handoff")
    value = json.loads(strip_json_fence(summary))
    if not isinstance(value, dict) or "handoffReceiptVersion" not in value:
        return validate_handoff(value, today)
    owner = next((name for name, identifier in OWNER_JOBS.items() if identifier == job_id), None)
    expected = {
        "handoffReceiptVersion": 1, "owner": owner, "jobId": job_id,
        "storeKey": store_key, "runAtMs": run_at_ms, "date": today.date().isoformat(),
    }
    if (
        owner is None or set(value) != set(expected) | {"sha256"}
        or any(value.get(key) != content for key, content in expected.items())
        or type(value["handoffReceiptVersion"]) is not int
        or type(value["runAtMs"]) is not int
        or not isinstance(value["sha256"], str)
        or re.fullmatch(r"[a-f0-9]{64}", value["sha256"]) is None
    ):
        raise ValueError("invalid_handoff_receipt")
    _private_directory(root.parent)
    _private_directory(root)
    _private_directory(root / owner)
    content = _private_bytes(root / owner / f"{run_at_ms}.json", HANDOFF_LIMIT_BYTES + 4096)
    if hashlib.sha256(content).hexdigest() != value["sha256"]:
        raise ValueError("handoff_digest_mismatch")
    envelope = json.loads(content)
    if (
        not isinstance(envelope, dict) or set(envelope) != set(expected) | {"payload"}
        or any(envelope.get(key) != expected_value for key, expected_value in expected.items())
    ):
        raise ValueError("invalid_handoff_receipt")
    payload = validate_handoff(envelope["payload"], today)
    if payload["schemaVersion"] != 2:
        raise ValueError("invalid_handoff")
    return payload


def resolution_candidates(payload):
    """Source activity identity, independent of inferred prose/deadlines.

    A disappearing attention entry must not reopen an unchanged reviewed email.
    New messages/activity, drafts and urgency still invalidate a closure.
    """
    grouped = {}
    for kind in ("attention", "actionReview"):
        for item in payload.get(kind, []):
            if not item.get("threadId") or not item.get("messageId"):
                continue
            grouped.setdefault(item["threadId"], []).append((kind, item))
    result = {}
    for thread_id, entries in grouped.items():
        identity = {
            "threadId": thread_id,
            "messages": sorted({item["messageId"] for _, item in entries}),
            "activity": sorted({item["activityKey"] for kind, item in entries if kind == "actionReview"}),
            "drafts": sorted({item.get("draftStatus", "none") for _, item in entries}),
            "urgent": any(item.get("urgent", False) for _, item in entries),
        }
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        result[thread_id] = {"key": key, "subject": entries[0][1].get("subject", ""),
                             "hasDraft": any(value != "none" for value in identity["drafts"])}
    return result


def load_resolutions(root, owner, store_key):
    if owner not in OWNER_JOBS:
        raise ValueError("invalid_resolution_owner")
    empty = {"schemaVersion": 1, "owner": owner, "jobId": OWNER_JOBS[owner],
             "storeKey": store_key, "closed": []}
    directory = root / "resolutions"
    if not directory.exists() and not directory.is_symlink():
        return empty
    _private_directory(directory)
    try:
        value = json.loads(_private_bytes(directory / f"{owner}.json", HANDOFF_LIMIT_BYTES))
    except FileNotFoundError:
        return empty
    if (not isinstance(value, dict) or set(value) != set(empty)
            or any(value.get(k) != v for k, v in empty.items() if k != "closed")
            or not isinstance(value["closed"], list) or len(value["closed"]) > 500):
        raise ValueError("invalid_resolutions")
    for entry in value["closed"]:
        if (not isinstance(entry, dict) or set(entry) != {"key", "subject", "reason", "closedAt"}
                or not all(isinstance(v, str) and len(v) <= 700 for v in entry.values())
                or re.fullmatch(r"[a-f0-9]{64}", entry["key"]) is None
                or not entry["reason"] or not entry["closedAt"]):
            raise ValueError("invalid_resolutions")
    return value


def reconcile_resolutions(payload, *, root, owner, store_key):
    """Never modify mail, immutable handoffs, or original inventory counts."""
    if owner is None:
        return payload, {"status": "not_configured", "suppressedThreadCount": 0}
    try:
        closed = {row["key"] for row in load_resolutions(root, owner, store_key)["closed"]}
    except (OSError, ValueError, TypeError):
        return payload, {"status": "unavailable", "suppressedThreadCount": 0}
    suppressed = {thread for thread, item in resolution_candidates(payload).items()
                  if item["key"] in closed and not item["hasDraft"]}
    result = dict(payload)
    for field in ("attention", "actionReview"):
        if field in payload:
            result[field] = [item for item in payload[field] if item.get("threadId") not in suppressed]
    return result, {"status": "ok", "suppressedThreadCount": len(suppressed)}


def current_owner_payload(owner, *, db_path, store_key, root=None, now=None):
    """Operator selection uses the latest completed same-day handoff only."""
    if owner not in OWNER_JOBS:
        raise ValueError("invalid_resolution_owner")
    today = (now or datetime.now(TIME_ZONE)).astimezone(TIME_ZONE)
    connection = connect_cron(db_path)
    try:
        row = connection.execute(
            "SELECT run_at_ms,summary,status FROM cron_run_logs WHERE store_key=? AND job_id=? ORDER BY run_at_ms DESC LIMIT 1",
            (store_key, OWNER_JOBS[owner]),
        ).fetchone()
    finally:
        connection.close()
    if (not row or row[2] != "ok" or type(row[0]) is not int
            or datetime.fromtimestamp(row[0] / 1000, TIME_ZONE).date() != today.date()):
        raise ValueError("current_handoff_unavailable")
    return _run_payload(row[1], today, run_at_ms=row[0], job_id=OWNER_JOBS[owner],
                        store_key=store_key, root=root or HANDOFF_ROOT)


def record_resolution(owner, key, reason, *, db_path, store_key, root=None, now=None, reopen=False):
    """Only the attended operator command calls this; cron readers never write."""
    if owner not in OWNER_JOBS or not re.fullmatch(r"[a-f0-9]{64}", key):
        raise ValueError("invalid_resolution_selection")
    if not isinstance(reason, str) or not reason.strip() or len(reason) > 700:
        raise ValueError("resolution_reason_required")
    root = root or HANDOFF_ROOT
    _private_directory(root.parent)
    _private_directory(root, create=True)
    directory = root / "resolutions"
    _private_directory(directory, create=True)
    fd = os.open(directory / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        value = load_resolutions(root, owner, store_key)
        if not reopen:
            payload = current_owner_payload(owner, db_path=db_path, store_key=store_key, root=root, now=now)
            selection = [item for item in resolution_candidates(payload).values() if item["key"] == key]
            if len(selection) != 1 or selection[0]["hasDraft"]:
                raise ValueError("selection_changed_or_has_draft")
        remaining = [item for item in value["closed"] if item["key"] != key]
        if not reopen:
            remaining.append({"key": key, "subject": selection[0]["subject"], "reason": reason.strip(),
                              "closedAt": (now or datetime.now(TIME_ZONE)).isoformat(timespec="seconds")})
        value["closed"] = remaining
        content = json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
        if len(content) > HANDOFF_LIMIT_BYTES or len(remaining) > 500:
            raise ValueError("resolution_store_full")
        descriptor, temporary_name = tempfile.mkstemp(prefix=".resolution-", dir=directory)
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                os.fchmod(stream.fileno(), 0o600)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, directory / f"{owner}.json")
        finally:
            temporary.unlink(missing_ok=True)
        if load_resolutions(root, owner, store_key) != value:
            raise ValueError("resolution_write_unverified")
        return {"ok": True, "owner": owner, "outcome": "reopened" if reopen else "closed"}
    finally:
        os.close(fd)


def load_triage_handoff(
    today: datetime,
    *,
    db_path: Path,
    job_id: str,
    store_key: str,
    handoff_root: Path | None = None,
) -> tuple[dict[str, object], set[str] | None]:
    try:
        connection = connect_cron(db_path)
        try:
            rows = connection.execute(
                """SELECT run_at_ms, summary, status FROM cron_run_logs
                   WHERE store_key = ? AND job_id = ?
                   ORDER BY run_at_ms DESC LIMIT 50""",
                (store_key, job_id),
            ).fetchall()
            has_jobs = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='cron_jobs'"
            ).fetchone()
            active = connection.execute(
                "SELECT running_at_ms FROM cron_jobs WHERE store_key=? AND job_id=?",
                (store_key, job_id),
            ).fetchone() if has_jobs else None
        finally:
            connection.close()
    except (OSError, sqlite3.Error):
        return {"status": "unavailable", "reason": "database_unavailable"}, None

    today_date = today.date()
    if (
        active is not None and type(active[0]) is int
        and datetime.fromtimestamp(active[0] / 1000, TIME_ZONE).date() == today_date
        and (not rows or active[0] > rows[0][0])
    ):
        return {"status": "unavailable", "reason": "triage_run_in_progress"}, None
    for row_index, (run_at_ms, summary, run_status) in enumerate(rows):
        if not isinstance(run_at_ms, int):
            continue
        run_date = datetime.fromtimestamp(run_at_ms / 1000, TIME_ZONE).date()
        if run_date != today_date:
            if run_date < today_date:
                break
            continue
        if run_status != "ok":
            return {"status": "unavailable", "reason": "triage_run_failed"}, None
        if not isinstance(summary, str) or len(summary.encode("utf-8")) > HANDOFF_LIMIT_BYTES:
            return {"status": "unavailable", "reason": "invalid_handoff"}, None
        try:
            payload = _run_payload(
                summary, today, run_at_ms=run_at_ms, job_id=job_id,
                store_key=store_key, root=handoff_root or HANDOFF_ROOT,
            )
        except (OSError, ValueError, TypeError):
            return {"status": "unavailable", "reason": "invalid_handoff"}, None

        owner = next((name for name, identifier in OWNER_JOBS.items() if identifier == job_id), None)
        payload, resolutions = reconcile_resolutions(
            payload, root=handoff_root or HANDOFF_ROOT, owner=owner, store_key=store_key,
        )
        unread_raw = payload.get("unreadAfter")
        if not isinstance(unread_raw, list) or not all(
            isinstance(item, str) for item in unread_raw
        ):
            continue
        attention_raw = payload.get("attention")
        if not isinstance(attention_raw, list):
            continue

        attention: list[dict[str, str]] = []
        for item in attention_raw:
            if not isinstance(item, dict):
                continue
            attention.append(
                {
                    "from": clean_text(item.get("from", ""), 320),
                    "subject": clean_text(item.get("subject", ""), 500),
                    "reason": clean_text(item.get("reason", ""), 700),
                    "deadline": clean_text(item.get("deadline", ""), 160),
                    "draftStatus": clean_text(item.get("draftStatus", "none"), 16),
                }
            )

        errors = payload.get("errors")
        error_count = len(errors) if isinstance(errors, list) else 0
        handoff_status = clean_text(payload.get("status", "unknown"), 24)
        baseline_verified = handoff_status == "ok"
        review_fields = {}
        if payload["schemaVersion"] == 2:
            baseline_verified = payload["unreadSnapshotVerified"]
            previous = []
            previous_attention = []
            for previous_ms, previous_summary, previous_status in rows[row_index + 1:]:
                if not isinstance(previous_ms, int):
                    break
                previous_date = datetime.fromtimestamp(previous_ms / 1000, TIME_ZONE)
                if previous_date.date() >= today_date:
                    continue
                if previous_date.date() != today_date - timedelta(days=1):
                    break
                if previous_status != "ok" or not isinstance(previous_summary, str) or len(previous_summary.encode("utf-8")) > HANDOFF_LIMIT_BYTES:
                    break
                try:
                    older = _run_payload(
                        previous_summary, previous_date, run_at_ms=previous_ms,
                        job_id=job_id, store_key=store_key, root=handoff_root or HANDOFF_ROOT,
                    )
                except (OSError, ValueError, TypeError):
                    break
                if older.get("schemaVersion") == 2 and older.get("status") == "ok":
                    previous = older["actionReview"]
                    previous_attention = older["attention"]
                break
            presentations = review_presentation(
                payload["actionReview"], previous, today,
                attention=attention_raw, previous_attention=previous_attention,
            )
            groups = {
                item["threadId"]: presented["group"]
                for item, presented in zip(payload["actionReview"], presentations)
            }
            confirmed_threads = {item["threadId"] for item in attention_raw}
            attention = [
                {**cleaned, "group": groups.get(item["threadId"], "new_or_changed")}
                for item, cleaned in zip(attention_raw, attention)
            ]
            review_fields = {
                "cleanupVerified": payload["cleanupVerified"],
                "unreadSnapshotVerified": baseline_verified,
                "outcomes": {
                    **{key: value for key, value in payload["review"].items() if key != "errors"},
                    "errorCount": len(payload["review"]["errors"]),
                },
                "actionReview": [
                    presented for item, presented in zip(payload["actionReview"], presentations)
                    if item["threadId"] not in confirmed_threads
                ],
            }
        return (
            {
                "status": "ok",
                "handoffStatus": handoff_status,
                "processed": safe_nonnegative_int(payload.get("processed")),
                "markedRead": safe_nonnegative_int(payload.get("markedRead")),
                "leftUnread": safe_nonnegative_int(payload.get("leftUnread")),
                "draftsCreated": safe_nonnegative_int(payload.get("draftsCreated")),
                "draftsExisting": safe_nonnegative_int(payload.get("draftsExisting")),
                "archived": safe_nonnegative_int(payload.get("archived")),
                "trashed": safe_nonnegative_int(payload.get("trashed")),
                "errorCount": error_count,
                "attention": attention,
                "resolutions": resolutions,
                **review_fields,
            },
            set(unread_raw) if baseline_verified else None,
        )
    return {"status": "unavailable", "reason": "same_day_handoff_missing"}, None


def validate_handoff_file(path: Path) -> dict[str, object]:
    content = _private_bytes(path, HANDOFF_LIMIT_BYTES)
    payload = validate_handoff(json.loads(content), datetime.now(TIME_ZONE))
    if payload["schemaVersion"] != 2:
        raise ValueError("invalid_handoff")
    return payload
