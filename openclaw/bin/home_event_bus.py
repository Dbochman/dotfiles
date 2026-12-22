#!/usr/bin/env python3
"""Durable, privacy-safe local home-event journal and query interface.

The operator CLI accepts a single normalized event on stdin, replaces its raw
source identifier with keyed opaque identifiers, and durably commits a
protected spool file.  A separate single-writer ingest command drains those
files into SQLite.  The agent CLI is deliberately read-only.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import fcntl
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys
import time
from typing import Any, Callable, Dict, Iterable, Mapping, Optional, Sequence, Tuple


sys.path.insert(0, str(Path(__file__).resolve().parent))
from presence_state import Presence  # noqa: E402


SCHEMA_VERSION = 8
STATUS_SCHEMA_VERSION = 10
EVENT_SCHEMA_VERSION = 1
DELIVERY_POLICY_SCHEMA_VERSION = 3
SERVICE_NAME = "home-events"
DEFAULT_ROOT = Path("~/.openclaw/home-events").expanduser()
SOURCES = ("ring", "presence", "august", "nest", "vacancy", "whisker")
SITES = ("cabin", "crosstown")
MAX_STDIN_BYTES = 64 * 1024
MAX_SPOOL_BYTES = 32 * 1024
MAX_ATTRIBUTES_BYTES = 2 * 1024
MAX_DELIVERY_POLICY_BYTES = 16 * 1024
MAX_QUERY_LIMIT = 100
ACCEPTED_RETENTION_DAYS = 30
DEAD_LETTER_RETENTION_DAYS = 90
AUTO_PRUNE_INTERVAL_SECONDS = 24 * 60 * 60
MAINTENANCE_LAST_PRUNE_EPOCH = "maintenance_last_prune_epoch"
ACCESS_INCIDENTS_EXPIRED = "access_incidents_expired"
ACCESS_ATTENTION_REVIEWED = "access_attention_reviewed"
ACCESS_ATTENTION_LAST_REVIEWED_EPOCH = "access_attention_last_reviewed_epoch"
RING_LIVE_MAX_AGE = dt.timedelta(seconds=60)
RING_BACKFILL_MAX_AGE = dt.timedelta(minutes=15)
WHISKER_MAX_AGE = dt.timedelta(days=30)
AUGUST_OBSERVE_STAGE_CODES = frozenset(
    {
        "observe_transport_unavailable",
        "observe_remote_failed",
        "observe_output_missing",
        "observe_output_oversize",
        "observe_output_malformed",
        "observe_output_contract_invalid",
    }
)
AUGUST_LEGACY_OBSERVE_STAGE_CODES = frozenset(
    {
        "observe_timeout",
        "observe_unavailable",
        "observe_failed",
        "invalid_observation",
        "invalid_observation_time",
        "observation_unavailable",
    }
)
AUGUST_UNAVAILABLE_REASON_CODES = (
    AUGUST_OBSERVE_STAGE_CODES | AUGUST_LEGACY_OBSERVE_STAGE_CODES
)

SAFE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
EVENT_UID_RE = re.compile(r"^evt_[0-9a-f]{32}$")
INCIDENT_UID_RE = re.compile(r"^inc_[0-9a-f]{32}$")
DEDUPE_KEY_RE = re.compile(r"^ded_[0-9a-f]{64}$")
RECORD_MAC_RE = re.compile(r"^mac_[0-9a-f]{64}$")
READY_NAME_RE = re.compile(r"^evt_[0-9a-f]{32}\.[0-9a-f]{32}\.ready$")
EXCURSION_ID_RE = re.compile(r"^exc_[0-9a-f]{32}$")
VACANCY_ID_RE = re.compile(r"^(?:cycle|run)_[0-9a-f]{32}$")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
REASON_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DURATION_RE = re.compile(r"^([1-9][0-9]{0,5})([mhd])$")
RESERVATION_TOKEN_RE = re.compile(r"^res_[0-9a-f]{32}$")
RUNTIME_MODES = frozenset({"shadow", "limited_delivery"})
DELIVERY_INCIDENT_CLASSES = frozenset(
    {"person_activity", "access_activity", "person_and_access"}
)
DELIVERY_ROUTES = frozenset({"dylan"})
NEST_CAMERA_BINDINGS = {"cabin": "Kitchen", "crosstown": "Living Room Wired"}
RING_CAMERA_BINDINGS = {
    "cabin": ("driveway", "front_door"),
    "crosstown": ("front_door",),
}
CAMERA_SNAPSHOT_OFFSETS_SECONDS = (30, 60)
CAMERA_RESULTS = frozenset(
    {"person_visible", "no_person_visible", "uncertain", "unavailable"}
)

LOCAL_PRESENCE_EVENT_TYPES = frozenset(
    {
        "presence.local_departure_inferred",
        "presence.local_arrival_observed",
        "presence.household_excursion_started",
        "presence.household_excursion_ended",
    }
)

EVENT_RULES: Mapping[str, Mapping[str, Tuple[str, ...]]] = {
    "ring": {
        "entry.doorbell_rang": ("backfill",),
        "entry.person_detected": ("classification", "backfill"),
        "entry.motion_detected": ("classification", "backfill"),
    },
    "presence": {
        "presence.occupancy_changed": (
            "previous",
            "current",
            "confidence",
            "evidence_at",
            "state_hash",
        ),
        "presence.person_relocated": (
            "person_alias",
            "from_site",
            "to_site",
            "confidence",
            "evidence_at",
            "state_hash",
        ),
        "presence.local_departure_inferred": (
            "person_alias",
            "confidence",
            "evidence_at",
            "not_before",
            "not_after",
            "distinct_observations",
            "observation_span_seconds",
            "state_hash",
        ),
        "presence.local_arrival_observed": (
            "person_alias",
            "confidence",
            "evidence_at",
            "not_before",
            "not_after",
            "distinct_observations",
            "observation_span_seconds",
            "state_hash",
        ),
        "presence.household_excursion_started": (
            "confidence",
            "evidence_at",
            "not_before",
            "not_after",
            "people_count",
            "excursion_id",
            "state_hash",
        ),
        "presence.household_excursion_ended": (
            "confidence",
            "evidence_at",
            "not_before",
            "not_after",
            "people_count",
            "excursion_id",
            "state_hash",
            "outcome",
        ),
    },
    "august": {
        "lock.locked": ("previous", "current", "not_before", "not_after"),
        "lock.unlocked": ("previous", "current", "not_before", "not_after"),
        "door.opened": ("previous", "current", "not_before", "not_after"),
        "door.closed": ("previous", "current", "not_before", "not_after"),
        "device.battery_low": (
            "battery_percent",
            "threshold",
            "not_before",
            "not_after",
        ),
        "device.battery_recovered": (
            "battery_percent",
            "threshold",
            "not_before",
            "not_after",
        ),
        "source.unavailable": ("failure_count", "reason_code"),
        "source.recovered": ("outage_seconds",),
    },
    "nest": {
        "camera.person_detected": ("classification",),
        "camera.motion_detected": ("classification",),
    },
    "vacancy": {
        "automation.vacancy_run_started": (
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "triggered_at",
        ),
        "automation.action_state_confirmed": (
            "workflow",
            "action",
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "verification",
            "reason_code",
            "not_before",
            "not_after",
        ),
        "automation.action_command_accepted": (
            "workflow",
            "action",
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "verification",
            "reason_code",
            "not_before",
            "not_after",
        ),
        "automation.action_failed": (
            "workflow",
            "action",
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "verification",
            "reason_code",
            "not_before",
            "not_after",
        ),
        "automation.action_skipped": (
            "workflow",
            "action",
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "verification",
            "reason_code",
            "not_before",
            "not_after",
        ),
        "automation.action_outcome_unknown": (
            "workflow",
            "action",
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "verification",
            "reason_code",
            "not_before",
            "not_after",
        ),
        "automation.vacancy_run_completed": (
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "confirmed_count",
            "accepted_count",
            "failed_count",
            "skipped_count",
            "unknown_count",
        ),
        "automation.vacancy_run_interrupted": (
            "cycle_id",
            "run_id",
            "trigger_state_hash",
            "confirmed_count",
            "accepted_count",
            "failed_count",
            "skipped_count",
            "unknown_count",
        ),
    },
    "whisker": {
        "pet.litter_box_activity": ("classification",),
    },
}

EVENT_REQUIRED_ATTRIBUTES: Mapping[str, Mapping[str, frozenset[str]]] = {
    "ring": {
        "entry.doorbell_rang": frozenset(),
        "entry.person_detected": frozenset({"classification"}),
        "entry.motion_detected": frozenset({"classification"}),
    },
    "presence": {
        event_type: frozenset(attributes)
        for event_type, attributes in EVENT_RULES["presence"].items()
    },
    "august": {
        event_type: frozenset(attributes)
        for event_type, attributes in EVENT_RULES["august"].items()
    },
    "nest": {
        event_type: frozenset(attributes)
        for event_type, attributes in EVENT_RULES["nest"].items()
    },
    "vacancy": {
        event_type: frozenset(attributes)
        for event_type, attributes in EVENT_RULES["vacancy"].items()
    },
    "whisker": {
        event_type: frozenset(attributes)
        for event_type, attributes in EVENT_RULES["whisker"].items()
    },
}

EVENT_ENTITY_KIND: Mapping[str, Mapping[str, str]] = {
    "ring": {
        "entry.doorbell_rang": "doorbell",
        "entry.person_detected": "doorbell",
        "entry.motion_detected": "doorbell",
    },
    "presence": {
        "presence.occupancy_changed": "site",
        "presence.person_relocated": "person",
        "presence.local_departure_inferred": "person",
        "presence.local_arrival_observed": "person",
        "presence.household_excursion_started": "site",
        "presence.household_excursion_ended": "site",
    },
    "august": {
        "lock.locked": "lock",
        "lock.unlocked": "lock",
        "door.opened": "door",
        "door.closed": "door",
        "device.battery_low": "battery",
        "device.battery_recovered": "battery",
        "source.unavailable": "adapter",
        "source.recovered": "adapter",
    },
    "nest": {
        "camera.person_detected": "camera",
        "camera.motion_detected": "camera",
    },
    "vacancy": {
        "automation.vacancy_run_started": "workflow",
        "automation.action_state_confirmed": "automation_target",
        "automation.action_command_accepted": "automation_target",
        "automation.action_failed": "automation_target",
        "automation.action_skipped": "automation_target",
        "automation.action_outcome_unknown": "automation_target",
        "automation.vacancy_run_completed": "workflow",
        "automation.vacancy_run_interrupted": "workflow",
    },
    "whisker": {
        "pet.litter_box_activity": "litter_box",
    },
}

SAFE_DEVICE_ALIASES: Mapping[str, frozenset[str]] = {
    "ring": frozenset({"front_door", "driveway"}),
    "august": frozenset({"front_door"}),
    "nest": frozenset({"kitchen", "living_room", "living_room_wired"}),
    "vacancy": frozenset(
        {
            "vacancy",
            "all_lights",
            "central_hvac",
            "cielo_bedroom",
            "cielo_office",
            "cielo_living_room",
            "front_door_lock",
            "crosstown_roombas",
            "floomba",
            "philly",
        }
    ),
    "whisker": frozenset(
        {"cabin_litter_robot", "crosstown_litter_robot"}
    ),
}
SAFE_RING_BINDINGS = frozenset(
    {
        ("cabin", "driveway"),
        ("cabin", "front_door"),
        ("crosstown", "front_door"),
    }
)
SAFE_PERSON_ALIASES = frozenset({"dylan", "julia"})
SAFE_WHISKER_BINDINGS = frozenset(
    {
        ("cabin", "cabin_litter_robot"),
        ("crosstown", "crosstown_litter_robot"),
    }
)

ENTITY_KINDS: Mapping[str, Tuple[str, ...]] = {
    "ring": ("doorbell",),
    "presence": ("site", "person"),
    "august": ("lock", "door", "battery", "adapter"),
    "nest": ("camera",),
    "vacancy": ("workflow", "automation_target"),
    "whisker": ("litter_box",),
}

TIME_PRECISIONS: Mapping[str, Tuple[str, ...]] = {
    "ring": ("source", "backfill"),
    "presence": ("evaluation", "observed_interval"),
    "august": ("observed_interval",),
    "nest": ("source",),
    "vacancy": ("journal",),
    "whisker": ("source",),
}

INPUT_REQUIRED_FIELDS = frozenset(
    {
        "source_event_id",
        "event_type",
        "site",
        "entity_kind",
        "entity_alias",
        "occurred_at",
        "observed_at",
        "time_precision",
        "attributes",
    }
)
INPUT_ALLOWED_FIELDS = INPUT_REQUIRED_FIELDS | {"schema_version"}

SPOOL_FIELDS = frozenset(
    {
        "schema_version",
        "event_uid",
        "dedupe_key",
        "record_mac",
        "source",
        "event_type",
        "site",
        "entity_kind",
        "entity_alias",
        "occurred_at",
        "observed_at",
        "time_precision",
        "attributes",
    }
)


class HomeEventError(Exception):
    """Expected fail-closed error with a safe public code."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


class ConfigError(HomeEventError):
    pass


class PayloadError(HomeEventError):
    pass


class StateError(HomeEventError):
    pass


@dataclasses.dataclass(frozen=True)
class RuntimePaths:
    root: Path

    @property
    def config(self) -> Path:
        return self.root / "config"

    @property
    def secret(self) -> Path:
        return self.config / "dedupe.key"

    @property
    def delivery_policy(self) -> Path:
        return self.config / "delivery-policy.json"

    @property
    def spool(self) -> Path:
        return self.root / "spool"

    def source_spool(self, source: str) -> Path:
        return self.spool / source

    @property
    def state(self) -> Path:
        return self.root / "state"

    @property
    def database(self) -> Path:
        return self.state / "events.sqlite3"

    @property
    def status(self) -> Path:
        return self.state / "status.json"

    @property
    def ingest_lock(self) -> Path:
        return self.state / "ingest.lock"

    @property
    def delivery_lock(self) -> Path:
        return self.state / "delivery.lock"

    @property
    def camera_lock(self) -> Path:
        return self.state / "camera.lock"

    @property
    def action_lock(self) -> Path:
        return self.state / "action.lock"

    @property
    def camera_images(self) -> Path:
        return self.state / "camera-images"

    @property
    def ring_producer_status(self) -> Path:
        return self.state / "ring-producer.json"

    @property
    def whisker_adapter_status(self) -> Path:
        return self.state / "whisker-adapter.json"


@dataclasses.dataclass(frozen=True)
class NormalizedEvent:
    event_uid: str
    dedupe_key: str
    source: str
    event_type: str
    site: str
    entity_kind: str
    entity_alias: str
    occurred_at: str
    observed_at: str
    time_precision: str
    attributes: Mapping[str, Any]

    def as_spool_record(self) -> Dict[str, Any]:
        return {
            "schema_version": EVENT_SCHEMA_VERSION,
            "event_uid": self.event_uid,
            "dedupe_key": self.dedupe_key,
            "source": self.source,
            "event_type": self.event_type,
            "site": self.site,
            "entity_kind": self.entity_kind,
            "entity_alias": self.entity_alias,
            "occurred_at": self.occurred_at,
            "observed_at": self.observed_at,
            "time_precision": self.time_precision,
            "attributes": dict(self.attributes),
        }


@dataclasses.dataclass(frozen=True)
class IngestResult:
    scanned: int = 0
    accepted: int = 0
    duplicate: int = 0
    dead_letter: int = 0
    cleanup_pending: int = 0

    def incremented(self, outcome: str, cleanup_pending: bool = False) -> "IngestResult":
        values = dataclasses.asdict(self)
        values["scanned"] += 1
        values[outcome] += 1
        if cleanup_pending:
            values["cleanup_pending"] += 1
        return IngestResult(**values)


def utc_now() -> str:
    return _format_timestamp(dt.datetime.now(dt.timezone.utc))


def _format_timestamp(value: dt.datetime) -> str:
    normalized = value.astimezone(dt.timezone.utc)
    if normalized.microsecond:
        return normalized.isoformat(timespec="microseconds").replace("+00:00", "Z")
    return normalized.isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse_timestamp(value: Any, code: str) -> Tuple[str, dt.datetime]:
    if not isinstance(value, str) or not value or len(value) > 40 or CONTROL_RE.search(value):
        raise PayloadError(code)
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PayloadError(code) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise PayloadError(code)
    normalized = parsed.astimezone(dt.timezone.utc)
    return _format_timestamp(normalized), normalized


def _parse_now(value: str) -> dt.datetime:
    try:
        parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise StateError("invalid_clock") from exc
    if parsed.tzinfo is None:
        raise StateError("invalid_clock")
    return parsed.astimezone(dt.timezone.utc)


def _cutoff(now: str, days: int) -> str:
    return _format_timestamp(_parse_now(now) - dt.timedelta(days=days))


def _strict_object(pairs: Iterable[Tuple[str, Any]]) -> Dict[str, Any]:
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise PayloadError("duplicate_json_key")
        result[key] = value
    return result


def _reject_constant(_value: str) -> None:
    raise PayloadError("invalid_json_number")


def _decode_json(data: bytes, *, max_bytes: int, code: str) -> Any:
    if not data or len(data) > max_bytes:
        raise PayloadError(code)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise PayloadError("invalid_json_encoding") from exc
    try:
        return json.loads(
            text,
            object_pairs_hook=_strict_object,
            parse_constant=_reject_constant,
        )
    except PayloadError:
        raise
    except (json.JSONDecodeError, TypeError, ValueError) as exc:
        raise PayloadError("invalid_json") from exc


def _require_exact_fields(value: Any, fields: frozenset, code: str) -> Mapping[str, Any]:
    if not isinstance(value, dict) or frozenset(value) != fields:
        raise PayloadError(code)
    return value


def _validate_safe_name(value: Any, code: str) -> str:
    if not isinstance(value, str) or not SAFE_NAME_RE.fullmatch(value):
        raise PayloadError(code)
    return value


def _validate_attributes(source: str, event_type: str, value: Any) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise PayloadError("invalid_attributes")
    allowed = frozenset(EVENT_RULES[source][event_type])
    if not frozenset(value).issubset(allowed):
        raise PayloadError("unknown_attribute")
    if not EVENT_REQUIRED_ATTRIBUTES[source][event_type].issubset(value):
        raise PayloadError("missing_attribute")
    result: Dict[str, Any] = {}
    for key, item in value.items():
        if isinstance(item, bool) or item is None:
            result[key] = item
        elif isinstance(item, int) and not isinstance(item, bool):
            if item < 0 or item > 10_000_000:
                raise PayloadError("invalid_attribute_value")
            result[key] = item
        elif isinstance(item, str):
            if len(item) > 128 or CONTROL_RE.search(item):
                raise PayloadError("invalid_attribute_value")
            result[key] = item
        else:
            raise PayloadError("invalid_attribute_value")

    if "classification" in result:
        classifications = (
            {"cat_detected", "cat_sensor_interrupted"}
            if source == "whisker"
            else {"person", "motion"}
        )
        if result["classification"] not in classifications:
            raise PayloadError("invalid_classification")
    if "backfill" in result and not isinstance(result["backfill"], bool):
        raise PayloadError("invalid_backfill")
    if "battery_percent" in result and (
        not isinstance(result["battery_percent"], int)
        or isinstance(result["battery_percent"], bool)
        or not 0 <= result["battery_percent"] <= 100
    ):
        raise PayloadError("invalid_battery_percent")
    if "threshold" in result and (
        not isinstance(result["threshold"], int)
        or isinstance(result["threshold"], bool)
        or not 0 <= result["threshold"] <= 100
    ):
        raise PayloadError("invalid_threshold")
    if "failure_count" in result and (
        not isinstance(result["failure_count"], int)
        or isinstance(result["failure_count"], bool)
        or result["failure_count"] < 1
    ):
        raise PayloadError("invalid_failure_count")
    if "outage_seconds" in result and (
        not isinstance(result["outage_seconds"], int)
        or isinstance(result["outage_seconds"], bool)
    ):
        raise PayloadError("invalid_outage_seconds")
    if "reason_code" in result:
        if not isinstance(result["reason_code"], str) or not REASON_CODE_RE.fullmatch(
            result["reason_code"]
        ):
            raise PayloadError("invalid_reason_code")
    if "person_alias" in result and (
        not isinstance(result["person_alias"], str)
        or not SAFE_NAME_RE.fullmatch(result["person_alias"])
    ):
        raise PayloadError("invalid_person_alias")
    if "state_hash" in result and (
        not isinstance(result["state_hash"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", result["state_hash"])
    ):
        raise PayloadError("invalid_state_hash")
    if "confidence" in result and result["confidence"] not in (
        "canonical",
        "positive_detection",
        "network_inference",
    ):
        raise PayloadError("invalid_confidence")
    if "excursion_id" in result and (
        not isinstance(result["excursion_id"], str)
        or not EXCURSION_ID_RE.fullmatch(result["excursion_id"])
    ):
        raise PayloadError("invalid_excursion_id")
    if "outcome" in result and result["outcome"] not in (
        "resident_returned",
        "residence_relocated",
    ):
        raise PayloadError("invalid_excursion_outcome")
    if "people_count" in result and (
        not isinstance(result["people_count"], int)
        or isinstance(result["people_count"], bool)
        or not 1 <= result["people_count"] <= 2
    ):
        raise PayloadError("invalid_people_count")
    if "distinct_observations" in result and (
        not isinstance(result["distinct_observations"], int)
        or isinstance(result["distinct_observations"], bool)
        or result["distinct_observations"] < 1
    ):
        raise PayloadError("invalid_distinct_observations")
    if "observation_span_seconds" in result and (
        not isinstance(result["observation_span_seconds"], int)
        or isinstance(result["observation_span_seconds"], bool)
        or result["observation_span_seconds"] < 0
    ):
        raise PayloadError("invalid_observation_span")
    for key, prefix in (("cycle_id", "cycle_"), ("run_id", "run_")):
        if key in result and (
            not isinstance(result[key], str)
            or not result[key].startswith(prefix)
            or VACANCY_ID_RE.fullmatch(result[key]) is None
        ):
            raise PayloadError("invalid_vacancy_id")
    if "trigger_state_hash" in result and (
        not isinstance(result["trigger_state_hash"], str)
        or re.fullmatch(r"[0-9a-f]{64}", result["trigger_state_hash"]) is None
    ):
        raise PayloadError("invalid_state_hash")
    if "workflow" in result and result["workflow"] != "vacancy":
        raise PayloadError("invalid_workflow")
    if "action" in result and result["action"] not in {
        "turn_off",
        "enable_eco",
        "lock",
        "start_cleaning",
    }:
        raise PayloadError("invalid_action")
    if "verification" in result and result["verification"] not in {
        "command_exit",
        "state_confirmed",
        "policy_decision",
        "none",
    }:
        raise PayloadError("invalid_verification")
    for key in (
        "confirmed_count",
        "accepted_count",
        "failed_count",
        "skipped_count",
        "unknown_count",
    ):
        if key in result and (
            not isinstance(result[key], int)
            or isinstance(result[key], bool)
            or not 0 <= result[key] <= 32
        ):
            raise PayloadError("invalid_action_count")
    for key in ("from_site", "to_site"):
        if key in result and result[key] is not None and result[key] not in SITES:
            raise PayloadError("invalid_attribute_site")
    for key in ("evidence_at", "not_before", "not_after", "triggered_at"):
        if key in result and result[key] is not None:
            normalized, _ = _parse_timestamp(result[key], "invalid_attribute_time")
            result[key] = normalized
    if source == "presence" and event_type == "presence.occupancy_changed":
        occupancy_states = {
            "occupied",
            "confirmed_vacant",
            "possibly_vacant",
            "unknown",
        }
        if "previous" in result and result["previous"] not in occupancy_states:
            raise PayloadError("invalid_presence_state")
        if "current" in result and result["current"] not in occupancy_states:
            raise PayloadError("invalid_presence_state")
    if source == "august" and event_type.startswith("lock."):
        if "previous" in result and result["previous"] not in ("locked", "unlocked"):
            raise PayloadError("invalid_lock_state")
        if "current" in result and result["current"] not in ("locked", "unlocked"):
            raise PayloadError("invalid_lock_state")
    if source == "august" and event_type.startswith("door."):
        if "previous" in result and result["previous"] not in ("open", "closed"):
            raise PayloadError("invalid_door_state")
        if "current" in result and result["current"] not in ("open", "closed"):
            raise PayloadError("invalid_door_state")
    encoded = json.dumps(result, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_ATTRIBUTES_BYTES:
        raise PayloadError("attributes_too_large")
    return result


def _validate_event_contract(
    source: str,
    event_type: str,
    site: str,
    entity_kind: str,
    entity_alias: str,
    occurred_at: str,
    occurred: dt.datetime,
    observed_at: str,
    observed: dt.datetime,
    time_precision: str,
    attributes: Mapping[str, Any],
) -> None:
    if entity_kind != EVENT_ENTITY_KIND[source][event_type]:
        raise PayloadError("event_entity_mismatch")

    if source in SAFE_DEVICE_ALIASES and entity_alias not in SAFE_DEVICE_ALIASES[source]:
        raise PayloadError("unbound_entity_alias")
    if source == "august" and site != "crosstown":
        raise PayloadError("unbound_entity_site")

    if source == "ring":
        if (site, entity_alias) not in SAFE_RING_BINDINGS:
            raise PayloadError("unbound_entity_site")
        expected_classification = {
            "entry.person_detected": "person",
            "entry.motion_detected": "motion",
        }.get(event_type)
        if expected_classification is not None and attributes.get("classification") != expected_classification:
            raise PayloadError("classification_mismatch")
        backfill = attributes.get("backfill", False)
        expected_precision = "backfill" if backfill else "source"
        if time_precision != expected_precision:
            raise PayloadError("backfill_precision_mismatch")
        age = observed - occurred
        if backfill:
            if age < -dt.timedelta(seconds=5) or age > RING_BACKFILL_MAX_AGE:
                raise PayloadError("invalid_ring_backfill_age")
        elif age > RING_LIVE_MAX_AGE:
            raise PayloadError("unmarked_ring_backfill")

    if source == "whisker":
        if (site, entity_alias) not in SAFE_WHISKER_BINDINGS:
            raise PayloadError("unbound_entity_site")
        if time_precision != "source":
            raise PayloadError("invalid_time_precision")
        if not -dt.timedelta(minutes=5) <= observed - occurred <= WHISKER_MAX_AGE:
            raise PayloadError("invalid_whisker_event_age")

    if source == "presence":
        evidence_at = attributes.get("evidence_at")
        if not isinstance(evidence_at, str):
            raise PayloadError("invalid_attribute_time")
        _, evidence = _parse_timestamp(evidence_at, "invalid_attribute_time")
        if evidence > observed + dt.timedelta(minutes=5):
            raise PayloadError("evidence_in_future")
        if event_type == "presence.occupancy_changed":
            if time_precision != "evaluation":
                raise PayloadError("invalid_time_precision")
            if entity_alias != site:
                raise PayloadError("unbound_entity_alias")
            if attributes.get("confidence") != "canonical":
                raise PayloadError("confidence_mismatch")
            if attributes.get("previous") == attributes.get("current"):
                raise PayloadError("invalid_presence_transition")
        elif event_type == "presence.person_relocated":
            if time_precision != "evaluation":
                raise PayloadError("invalid_time_precision")
            if entity_alias not in SAFE_PERSON_ALIASES:
                raise PayloadError("unbound_entity_alias")
            if attributes.get("person_alias") != entity_alias:
                raise PayloadError("person_alias_mismatch")
            if attributes.get("to_site") != site:
                raise PayloadError("relocation_site_mismatch")
            if attributes.get("confidence") != "positive_detection":
                raise PayloadError("confidence_mismatch")
            if attributes.get("from_site") == attributes.get("to_site"):
                raise PayloadError("invalid_relocation")
        else:
            if event_type not in LOCAL_PRESENCE_EVENT_TYPES:
                raise PayloadError("invalid_event_type")
            if time_precision != "observed_interval":
                raise PayloadError("invalid_time_precision")
            not_before = attributes.get("not_before")
            not_after = attributes.get("not_after")
            if not isinstance(not_before, str) or not isinstance(not_after, str):
                raise PayloadError("invalid_observed_interval")
            _, before = _parse_timestamp(not_before, "invalid_attribute_time")
            _, after = _parse_timestamp(not_after, "invalid_attribute_time")
            if (
                before > after
                or attributes.get("evidence_at") != not_after
                or not_after != occurred_at
                or observed < occurred
                or observed - occurred > dt.timedelta(minutes=30)
            ):
                raise PayloadError("invalid_observed_interval")

            if event_type in {
                "presence.local_departure_inferred",
                "presence.local_arrival_observed",
            }:
                if entity_alias not in SAFE_PERSON_ALIASES:
                    raise PayloadError("unbound_entity_alias")
                if attributes.get("person_alias") != entity_alias:
                    raise PayloadError("person_alias_mismatch")
                span = attributes.get("observation_span_seconds")
                if dt.timedelta(seconds=span) > after - before:
                    raise PayloadError("invalid_observation_span")
                if event_type == "presence.local_departure_inferred":
                    if attributes.get("confidence") != "network_inference":
                        raise PayloadError("confidence_mismatch")
                    if attributes.get("distinct_observations", 0) < 3:
                        raise PayloadError("invalid_distinct_observations")
                    if span < 1800:
                        raise PayloadError("invalid_observation_span")
                else:
                    if attributes.get("confidence") != "positive_detection":
                        raise PayloadError("confidence_mismatch")
                    if attributes.get("distinct_observations") != 1:
                        raise PayloadError("invalid_distinct_observations")
                    if span != 0:
                        raise PayloadError("invalid_observation_span")
            else:
                if entity_alias != site:
                    raise PayloadError("unbound_entity_alias")
                if event_type == "presence.household_excursion_started":
                    if attributes.get("confidence") != "network_inference":
                        raise PayloadError("confidence_mismatch")
                else:
                    expected_confidence = {
                        "resident_returned": "positive_detection",
                        "residence_relocated": "canonical",
                    }.get(attributes.get("outcome"))
                    if expected_confidence is None:
                        raise PayloadError("invalid_excursion_outcome")
                    if attributes.get("confidence") != expected_confidence:
                        raise PayloadError("confidence_mismatch")

    if source == "august":
        if occurred_at != observed_at or occurred != observed:
            raise PayloadError("invalid_observed_interval")
        if (
            event_type == "source.unavailable"
            and attributes.get("reason_code") not in AUGUST_UNAVAILABLE_REASON_CODES
        ):
            raise PayloadError("invalid_august_reason_code")
        if event_type.startswith(("lock.", "door.", "device.")):
            not_before = attributes.get("not_before")
            not_after = attributes.get("not_after")
            if not isinstance(not_before, str) or not isinstance(not_after, str):
                raise PayloadError("invalid_observed_interval")
            normalized_before, before = _parse_timestamp(
                not_before, "invalid_attribute_time"
            )
            normalized_after, after = _parse_timestamp(
                not_after, "invalid_attribute_time"
            )
            if before > after or normalized_after != observed_at:
                raise PayloadError("invalid_observed_interval")
        expected_transition = {
            "lock.locked": ("unlocked", "locked"),
            "lock.unlocked": ("locked", "unlocked"),
            "door.opened": ("closed", "open"),
            "door.closed": ("open", "closed"),
        }.get(event_type)
        if expected_transition is not None and (
            attributes.get("previous"), attributes.get("current")
        ) != expected_transition:
            raise PayloadError("transition_direction_mismatch")
        if event_type == "device.battery_low" and (
            attributes.get("threshold") != 20
            or not isinstance(attributes.get("battery_percent"), int)
            or attributes["battery_percent"] > 20
        ):
            raise PayloadError("battery_transition_mismatch")
        if event_type == "device.battery_recovered" and (
            attributes.get("threshold") != 25
            or not isinstance(attributes.get("battery_percent"), int)
            or attributes["battery_percent"] < 25
        ):
            raise PayloadError("battery_transition_mismatch")

    if source == "nest":
        expected_classification = {
            "camera.person_detected": "person",
            "camera.motion_detected": "motion",
        }[event_type]
        if attributes.get("classification") != expected_classification:
            raise PayloadError("classification_mismatch")
        expected_site = {
            "kitchen": "cabin",
            "living_room": "crosstown",
            "living_room_wired": "crosstown",
        }[entity_alias]
        if site != expected_site:
            raise PayloadError("unbound_entity_site")

    if source == "vacancy":
        if event_type.startswith("automation.action_") and occurred_at != attributes.get(
            "not_after"
        ):
            raise PayloadError("invalid_vacancy_event_time")
        if time_precision != "journal":
            raise PayloadError("invalid_time_precision")
        if event_type.startswith("automation.vacancy_run_"):
            if entity_alias != "vacancy":
                raise PayloadError("unbound_entity_alias")
            if event_type == "automation.vacancy_run_started":
                triggered_at = attributes.get("triggered_at")
                if not isinstance(triggered_at, str):
                    raise PayloadError("invalid_vacancy_event_time")
                _, triggered = _parse_timestamp(
                    triggered_at, "invalid_attribute_time"
                )
                if triggered > occurred + dt.timedelta(minutes=5):
                    raise PayloadError("invalid_vacancy_event_time")
        else:
            target_actions = {
                "crosstown": {
                    "all_lights": "turn_off",
                    "central_hvac": "enable_eco",
                    "cielo_bedroom": "turn_off",
                    "cielo_office": "turn_off",
                    "cielo_living_room": "turn_off",
                    "front_door_lock": "lock",
                    "crosstown_roombas": "start_cleaning",
                },
                "cabin": {
                    "all_lights": "turn_off",
                    "central_hvac": "enable_eco",
                    "floomba": "start_cleaning",
                    "philly": "start_cleaning",
                },
            }
            if target_actions[site].get(entity_alias) != attributes.get("action"):
                raise PayloadError("unbound_entity_site")
            not_before = attributes.get("not_before")
            not_after = attributes.get("not_after")
            if not isinstance(not_before, str) or not isinstance(not_after, str):
                raise PayloadError("invalid_observed_interval")
            _, before = _parse_timestamp(not_before, "invalid_attribute_time")
            _, after = _parse_timestamp(not_after, "invalid_attribute_time")
            if before > after:
                raise PayloadError("invalid_observed_interval")


def _opaque_hmac(secret: bytes, namespace: str, value: str) -> str:
    material = (namespace + "\0" + value).encode("utf-8")
    return hmac.new(secret, material, hashlib.sha256).hexdigest()


def _record_mac(secret: bytes, value: Mapping[str, Any]) -> str:
    canonical = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return "mac_" + _opaque_hmac(secret, "spool-record", canonical)


def normalize_input(
    source: str,
    value: Any,
    secret: bytes,
    *,
    clock: Callable[[], str] = utc_now,
) -> NormalizedEvent:
    if source not in SOURCES:
        raise PayloadError("invalid_source")
    if (
        not isinstance(value, dict)
        or not INPUT_REQUIRED_FIELDS.issubset(value)
        or not frozenset(value).issubset(INPUT_ALLOWED_FIELDS)
    ):
        raise PayloadError("invalid_event_fields")
    payload = value
    if payload.get("schema_version", EVENT_SCHEMA_VERSION) != EVENT_SCHEMA_VERSION:
        raise PayloadError("invalid_event_schema")

    source_event_id = payload["source_event_id"]
    if (
        not isinstance(source_event_id, str)
        or not source_event_id
        or len(source_event_id) > 1024
        or CONTROL_RE.search(source_event_id)
    ):
        raise PayloadError("invalid_source_event_id")

    event_type = payload["event_type"]
    if not isinstance(event_type, str) or event_type not in EVENT_RULES[source]:
        raise PayloadError("invalid_event_type")
    site = payload["site"]
    if site not in SITES:
        raise PayloadError("invalid_site")
    entity_kind = payload["entity_kind"]
    if entity_kind not in ENTITY_KINDS[source]:
        raise PayloadError("invalid_entity_kind")
    entity_alias = _validate_safe_name(payload["entity_alias"], "invalid_entity_alias")
    time_precision = payload["time_precision"]
    if time_precision not in TIME_PRECISIONS[source]:
        raise PayloadError("invalid_time_precision")

    occurred_at, occurred = _parse_timestamp(payload["occurred_at"], "invalid_occurred_at")
    observed_at, observed = _parse_timestamp(payload["observed_at"], "invalid_observed_at")
    _, now = _parse_timestamp(clock(), "invalid_clock")
    if occurred > observed + dt.timedelta(minutes=5):
        raise PayloadError("occurred_after_observed")
    if occurred < observed - dt.timedelta(days=7):
        raise PayloadError("occurred_too_old")
    if observed > now + dt.timedelta(minutes=5):
        raise PayloadError("observed_in_future")
    if observed < now - dt.timedelta(days=7):
        raise PayloadError("observed_too_old")

    attributes = _validate_attributes(source, event_type, payload["attributes"])
    _validate_event_contract(
        source,
        event_type,
        site,
        entity_kind,
        entity_alias,
        occurred_at,
        occurred,
        observed_at,
        observed,
        time_precision,
        attributes,
    )
    identity = "\0".join((source, site, entity_alias, event_type, source_event_id))
    dedupe_key = "ded_" + _opaque_hmac(secret, "source-event", identity)
    event_uid = "evt_" + _opaque_hmac(secret, "event-uid", dedupe_key)[:32]
    return NormalizedEvent(
        event_uid=event_uid,
        dedupe_key=dedupe_key,
        source=source,
        event_type=event_type,
        site=site,
        entity_kind=entity_kind,
        entity_alias=entity_alias,
        occurred_at=occurred_at,
        observed_at=observed_at,
        time_precision=time_precision,
        attributes=attributes,
    )


def validate_spool_record(value: Any, secret: bytes) -> NormalizedEvent:
    payload = _require_exact_fields(value, SPOOL_FIELDS, "invalid_spool_fields")
    if payload["schema_version"] != EVENT_SCHEMA_VERSION:
        raise PayloadError("invalid_spool_schema")
    source = payload["source"]
    if source not in SOURCES:
        raise PayloadError("invalid_source")
    event_uid = payload["event_uid"]
    dedupe_key = payload["dedupe_key"]
    if not isinstance(event_uid, str) or not EVENT_UID_RE.fullmatch(event_uid):
        raise PayloadError("invalid_event_uid")
    if not isinstance(dedupe_key, str) or not DEDUPE_KEY_RE.fullmatch(dedupe_key):
        raise PayloadError("invalid_dedupe_key")
    record_mac = payload["record_mac"]
    if not isinstance(record_mac, str) or not RECORD_MAC_RE.fullmatch(record_mac):
        raise PayloadError("invalid_record_mac")
    authenticated = dict(payload)
    del authenticated["record_mac"]
    if not hmac.compare_digest(record_mac, _record_mac(secret, authenticated)):
        raise PayloadError("spool_integrity")
    expected_uid = "evt_" + _opaque_hmac(secret, "event-uid", dedupe_key)[:32]
    if not hmac.compare_digest(event_uid, expected_uid):
        raise PayloadError("spool_integrity")

    event_type = payload["event_type"]
    if event_type not in EVENT_RULES[source]:
        raise PayloadError("invalid_event_type")
    site = payload["site"]
    if site not in SITES:
        raise PayloadError("invalid_site")
    entity_kind = payload["entity_kind"]
    if entity_kind not in ENTITY_KINDS[source]:
        raise PayloadError("invalid_entity_kind")
    entity_alias = _validate_safe_name(payload["entity_alias"], "invalid_entity_alias")
    time_precision = payload["time_precision"]
    if time_precision not in TIME_PRECISIONS[source]:
        raise PayloadError("invalid_time_precision")
    occurred_at, occurred = _parse_timestamp(
        payload["occurred_at"], "invalid_occurred_at"
    )
    observed_at, observed = _parse_timestamp(
        payload["observed_at"], "invalid_observed_at"
    )
    if occurred > observed + dt.timedelta(minutes=5):
        raise PayloadError("occurred_after_observed")
    if occurred < observed - dt.timedelta(days=7):
        raise PayloadError("occurred_too_old")
    attributes = _validate_attributes(source, event_type, payload["attributes"])
    _validate_event_contract(
        source,
        event_type,
        site,
        entity_kind,
        entity_alias,
        occurred_at,
        occurred,
        observed_at,
        observed,
        time_precision,
        attributes,
    )
    return NormalizedEvent(
        event_uid,
        dedupe_key,
        source,
        event_type,
        site,
        entity_kind,
        entity_alias,
        occurred_at,
        observed_at,
        time_precision,
        attributes,
    )


def _assert_absolute_root(root: Path) -> None:
    if not root.is_absolute():
        raise ConfigError("root_not_absolute")


def _assert_private_directory(path: Path, *, create: bool = False) -> None:
    if create:
        try:
            # The caller must provision the parent (normally ~/.openclaw).
            # Avoid creating an unchecked ancestor with the process umask.
            path.mkdir(mode=0o700, parents=False, exist_ok=True)
        except OSError as exc:
            raise ConfigError("directory_unavailable") from exc
    try:
        metadata = path.lstat()
    except OSError as exc:
        raise ConfigError("directory_unavailable") from exc
    if (
        stat.S_ISLNK(metadata.st_mode)
        or not stat.S_ISDIR(metadata.st_mode)
        or metadata.st_uid != os.geteuid()
        or stat.S_IMODE(metadata.st_mode) != 0o700
    ):
        raise ConfigError("directory_permissions")


def _open_private_regular(path: Path, flags: int, mode: int = 0o600) -> int:
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags, mode)
    except OSError as exc:
        raise ConfigError("private_file_unavailable") from exc
    try:
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != os.geteuid()
            or stat.S_IMODE(metadata.st_mode) & 0o077
        ):
            raise ConfigError("private_file_permissions")
        if stat.S_IMODE(metadata.st_mode) != 0o600:
            os.fchmod(descriptor, 0o600)
    except Exception:
        os.close(descriptor)
        raise
    return descriptor


def _read_private_bytes(path: Path, maximum: int) -> bytes:
    descriptor = _open_private_regular(path, os.O_RDONLY)
    try:
        metadata = os.fstat(descriptor)
        if metadata.st_size <= 0 or metadata.st_size > maximum:
            raise ConfigError("private_file_size")
        data = b""
        while len(data) <= maximum:
            chunk = os.read(descriptor, min(8192, maximum + 1 - len(data)))
            if not chunk:
                break
            data += chunk
        if len(data) > maximum:
            raise ConfigError("private_file_size")
        return data
    finally:
        os.close(descriptor)


DELIVERY_POLICY_V1_FIELDS = frozenset(
    {
        "schema_version",
        "active",
        "sites",
        "incident_classes",
        "recipient_routes",
        "arrival_grace_seconds",
        "cooldown_seconds",
        "reservation_ttl_seconds",
        "unresolved_access_escalation_seconds",
        "camera_enabled",
    }
)
DELIVERY_POLICY_V2_FIELDS = DELIVERY_POLICY_V1_FIELDS | {
    "camera_bindings",
    "camera_snapshot_offsets_seconds",
    "camera_result_mode",
}


def validate_delivery_policy(value: Any) -> Mapping[str, Any]:
    """Validate the deliberately narrow Stage 3 owner-only delivery policy."""

    if not isinstance(value, dict):
        raise ConfigError("delivery_policy_fields")
    schema_version = value.get("schema_version")
    expected_fields = (
        DELIVERY_POLICY_V1_FIELDS
        if schema_version == 1
        else DELIVERY_POLICY_V2_FIELDS
        if schema_version in {2, DELIVERY_POLICY_SCHEMA_VERSION}
        else None
    )
    if expected_fields is None:
        raise ConfigError("delivery_policy_schema")
    if frozenset(value) != expected_fields:
        raise ConfigError("delivery_policy_fields")
    if not isinstance(value["active"], bool):
        raise ConfigError("delivery_policy_active")
    if not isinstance(value["camera_enabled"], bool):
        raise ConfigError("delivery_policy_camera")
    if schema_version == 1 and value["camera_enabled"]:
        raise ConfigError("delivery_policy_camera")

    normalized: Dict[str, Any] = dict(value)
    allowed_lists = {
        "sites": frozenset(SITES),
        "incident_classes": DELIVERY_INCIDENT_CLASSES,
        "recipient_routes": DELIVERY_ROUTES,
    }
    for key, allowed in allowed_lists.items():
        items = value[key]
        if (
            not isinstance(items, list)
            or not items
            or any(not isinstance(item, str) or item not in allowed for item in items)
            or len(items) != len(set(items))
        ):
            raise ConfigError("delivery_policy_" + key)
        normalized[key] = tuple(items)
    if normalized["recipient_routes"] != ("dylan",):
        raise ConfigError("delivery_policy_recipient_routes")

    bounds = {
        "arrival_grace_seconds": (60, 3600),
        "cooldown_seconds": (60, 24 * 60 * 60),
        "reservation_ttl_seconds": (30, 15 * 60),
        "unresolved_access_escalation_seconds": (5 * 60, 24 * 60 * 60),
    }
    for key, (minimum, maximum) in bounds.items():
        item = value[key]
        if (
            not isinstance(item, int)
            or isinstance(item, bool)
            or not minimum <= item <= maximum
        ):
            raise ConfigError("delivery_policy_" + key)
    if normalized["arrival_grace_seconds"] != 900:
        raise ConfigError("delivery_policy_arrival_grace_seconds")
    if schema_version == 1:
        normalized["camera_bindings"] = {
            "nest": dict(NEST_CAMERA_BINDINGS),
            "ring": {},
        }
        normalized["camera_snapshot_offsets_seconds"] = (
            CAMERA_SNAPSHOT_OFFSETS_SECONDS
        )
        normalized["camera_result_mode"] = "structured_text"
    else:
        bindings = value["camera_bindings"]
        if schema_version == 2:
            if (
                not isinstance(bindings, dict)
                or bindings != NEST_CAMERA_BINDINGS
                or any(not isinstance(item, str) for item in bindings.values())
            ):
                raise ConfigError("delivery_policy_camera_bindings")
            normalized["camera_bindings"] = {
                "nest": dict(NEST_CAMERA_BINDINGS),
                "ring": {},
            }
        else:
            expected_bindings = {
                "nest": dict(NEST_CAMERA_BINDINGS),
                "ring": {
                    site: list(aliases)
                    for site, aliases in RING_CAMERA_BINDINGS.items()
                },
            }
            if bindings != expected_bindings:
                raise ConfigError("delivery_policy_camera_bindings")
            normalized["camera_bindings"] = {
                "nest": dict(NEST_CAMERA_BINDINGS),
                "ring": dict(RING_CAMERA_BINDINGS),
            }
        offsets = value["camera_snapshot_offsets_seconds"]
        if offsets != list(CAMERA_SNAPSHOT_OFFSETS_SECONDS):
            raise ConfigError("delivery_policy_camera_offsets")
        if value["camera_result_mode"] != "structured_text":
            raise ConfigError("delivery_policy_camera_result_mode")
        normalized["camera_snapshot_offsets_seconds"] = tuple(offsets)
    return normalized


def load_delivery_policy(paths: RuntimePaths) -> Mapping[str, Any]:
    try:
        payload = _decode_json(
            _read_private_bytes(paths.delivery_policy, MAX_DELIVERY_POLICY_BYTES),
            max_bytes=MAX_DELIVERY_POLICY_BYTES,
            code="delivery_policy_too_large",
        )
    except PayloadError as exc:
        raise ConfigError("delivery_policy_invalid") from exc
    return validate_delivery_policy(payload)


def install_delivery_policy(paths: RuntimePaths, data: bytes) -> Mapping[str, Any]:
    try:
        payload = _decode_json(
            data,
            max_bytes=MAX_DELIVERY_POLICY_BYTES,
            code="delivery_policy_too_large",
        )
    except PayloadError as exc:
        raise ConfigError("delivery_policy_invalid") from exc
    normalized = validate_delivery_policy(payload)
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":")
    ).encode("utf-8") + b"\n"
    _atomic_write(paths.delivery_policy, encoded)
    return normalized


def delivery_policy_projection(paths: RuntimePaths) -> Mapping[str, Any]:
    try:
        policy = load_delivery_policy(paths)
        return {
            "configured": True,
            "active": policy["active"],
            "sites": list(policy["sites"]),
            "incident_classes": list(policy["incident_classes"]),
            "recipient_scope": "owner_only",
            "arrival_grace_seconds": policy["arrival_grace_seconds"],
            "camera_enabled": policy["camera_enabled"],
            "camera_bindings": (
                {
                    "nest": dict(policy["camera_bindings"]["nest"]),
                    "ring": {
                        site: list(aliases)
                        for site, aliases in policy["camera_bindings"]["ring"].items()
                    },
                }
                if policy["camera_enabled"]
                else {}
            ),
            "camera_result_mode": policy["camera_result_mode"],
        }
    except (HomeEventError, OSError):
        return {
            "configured": False,
            "active": False,
            "sites": [],
            "incident_classes": [],
            "recipient_scope": "unconfigured",
            "arrival_grace_seconds": None,
            "camera_enabled": False,
            "camera_bindings": {},
            "camera_result_mode": "unconfigured",
        }


def _load_secret(paths: RuntimePaths) -> bytes:
    secret = _read_private_bytes(paths.secret, 64)
    if len(secret) != 32:
        raise ConfigError("dedupe_key_invalid")
    return secret


def _ring_producer_status(paths: RuntimePaths) -> Mapping[str, Any]:
    empty = {
        "health": "unknown",
        "updated_at": None,
        "error_code": None,
        "counters": {
            "accepted": 0,
            "published": 0,
            "failed": 0,
            "dropped": 0,
            "quarantined": 0,
        },
    }
    path = paths.ring_producer_status
    if not path.exists() and not path.is_symlink():
        return empty
    try:
        payload = _decode_json(
            _read_private_bytes(path, 16 * 1024),
            max_bytes=16 * 1024,
            code="ring_status_too_large",
        )
        if not isinstance(payload, dict) or set(payload) != {
            "schema_version",
            "updated_at",
            "health",
            "counters",
        }:
            raise PayloadError("invalid_ring_status")
        if payload["schema_version"] != 1 or payload["health"] not in {
            "ok",
            "degraded",
        }:
            raise PayloadError("invalid_ring_status")
        updated_at, _ = _parse_timestamp(
            payload["updated_at"], "invalid_ring_status_time"
        )
        counters = payload["counters"]
        if not isinstance(counters, dict) or set(counters) != set(empty["counters"]):
            raise PayloadError("invalid_ring_status")
        if any(
            not isinstance(value, int)
            or isinstance(value, bool)
            or value < 0
            or value > 10**12
            for value in counters.values()
        ):
            raise PayloadError("invalid_ring_status")
        return {
            "health": payload["health"],
            "updated_at": updated_at,
            "error_code": None,
            "counters": dict(counters),
        }
    except (HomeEventError, OSError, UnicodeError, ValueError):
        return {
            **empty,
            "health": "degraded",
            "error_code": "producer_status_invalid",
        }


def _whisker_adapter_status(paths: RuntimePaths, now: str) -> Mapping[str, Any]:
    empty_sites = {
        site: {
            "enabled": False,
            "baselined": False,
            "health": "disabled",
            "poll_age_seconds": None,
            "coverage_age_seconds": None,
            "error_code": None,
        }
        for site in SITES
    }
    path = paths.whisker_adapter_status
    if not path.exists() and not path.is_symlink():
        return {"health": "disabled", "sites": empty_sites}
    try:
        payload = _decode_json(
            _read_private_bytes(path, 512 * 1024),
            max_bytes=512 * 1024,
            code="whisker_status_too_large",
        )
        if (
            not isinstance(payload, dict)
            or set(payload) != {"schema_version", "sites"}
            or payload["schema_version"] != 1
            or not isinstance(payload["sites"], dict)
            or set(payload["sites"]) != set(SITES)
        ):
            raise PayloadError("invalid_whisker_status")
        now_value = _parse_now(now)
        sites: Dict[str, Any] = {}
        degraded = False
        enabled_count = 0
        for site in SITES:
            record = payload["sites"][site]
            required = {
                "enabled",
                "baselined",
                "health",
                "coverage_start",
                "last_successful_poll",
                "anchor",
                "fingerprints",
                "last_error",
            }
            if (
                not isinstance(record, dict)
                or set(record) != required
                or not isinstance(record["enabled"], bool)
                or not isinstance(record["baselined"], bool)
                or record["health"]
                not in {
                    "disabled",
                    "baseline_required",
                    "ok",
                    "provider_unavailable",
                    "history_gap",
                }
            ):
                raise PayloadError("invalid_whisker_status")
            enabled_count += int(record["enabled"])
            poll_age = None
            coverage_age = None
            if record["last_successful_poll"] is not None:
                _, poll = _parse_timestamp(
                    record["last_successful_poll"], "invalid_whisker_status"
                )
                poll_age = max(0, int((now_value - poll).total_seconds()))
            if record["coverage_start"] is not None:
                _, coverage = _parse_timestamp(
                    record["coverage_start"], "invalid_whisker_status"
                )
                coverage_age = max(0, int((now_value - coverage).total_seconds()))
            error = record["last_error"]
            if error is not None and (
                not isinstance(error, str) or REASON_CODE_RE.fullmatch(error) is None
            ):
                raise PayloadError("invalid_whisker_status")
            sites[site] = {
                "enabled": record["enabled"],
                "baselined": record["baselined"],
                "health": record["health"],
                "poll_age_seconds": poll_age,
                "coverage_age_seconds": coverage_age,
                "error_code": error,
            }
            degraded = degraded or (
                record["enabled"] and record["health"] != "ok"
            )
        return {
            "health": "degraded" if degraded else "ok" if enabled_count else "disabled",
            "sites": sites,
        }
    except (HomeEventError, OSError, UnicodeError, ValueError, TypeError):
        return {"health": "degraded", "sites": empty_sites}


def _presence_freshness(paths: RuntimePaths, now: str) -> Mapping[str, Any]:
    return Presence(paths.root.parent / "presence/state.json", _parse_now(now)).freshness


def _fsync_directory(path: Path) -> None:
    descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _atomic_write(path: Path, data: bytes) -> None:
    _assert_private_directory(path.parent)
    if path.exists() and path.is_symlink():
        raise StateError("target_symlink")
    temporary = path.parent / ("." + path.name + "." + secrets.token_hex(16))
    descriptor = -1
    try:
        descriptor = _open_private_regular(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
        )
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = -1
        os.replace(temporary, path)
        _fsync_directory(path.parent)
    except OSError as exc:
        raise StateError("atomic_write_failed") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _durable_unlink(path: Path) -> None:
    try:
        path.unlink()
        _fsync_directory(path.parent)
    except FileNotFoundError:
        return
    except OSError as exc:
        raise StateError("spool_cleanup_failed") from exc


def _create_private_file(path: Path, data: bytes) -> None:
    descriptor = _open_private_regular(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
    try:
        view = memoryview(data)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    _fsync_directory(path.parent)


def initialize_runtime(root: Path, *, clock: Callable[[], str] = utc_now) -> "EventStore":
    _assert_absolute_root(root)
    paths = RuntimePaths(root)
    _assert_private_directory(paths.root, create=True)
    for directory in (paths.config, paths.spool, paths.state, paths.camera_images):
        _assert_private_directory(directory, create=True)
    for source in SOURCES:
        _assert_private_directory(paths.source_spool(source), create=True)
    if not paths.secret.exists():
        _create_private_file(paths.secret, secrets.token_bytes(32))
    _load_secret(paths)
    if not paths.ingest_lock.exists():
        _create_private_file(paths.ingest_lock, b"home-events-ingest\n")
    if not paths.delivery_lock.exists():
        _create_private_file(paths.delivery_lock, b"home-events-delivery\n")
    if not paths.action_lock.exists():
        _create_private_file(paths.action_lock, b"home-events-action\n")
    store = EventStore(paths, clock=clock)
    store.initialize()
    store.write_status_best_effort()
    return store


def validate_runtime(root: Path, *, require_status: bool = False) -> RuntimePaths:
    _assert_absolute_root(root)
    paths = RuntimePaths(root)
    for directory in (
        paths.root,
        paths.config,
        paths.spool,
        paths.state,
        paths.camera_images,
    ):
        _assert_private_directory(directory)
    for source in SOURCES:
        _assert_private_directory(paths.source_spool(source))
    _load_secret(paths)
    descriptor = _open_private_regular(paths.database, os.O_RDONLY)
    os.close(descriptor)
    for suffix in ("-wal", "-shm"):
        auxiliary = Path(str(paths.database) + suffix)
        if auxiliary.exists() or auxiliary.is_symlink():
            descriptor = _open_private_regular(auxiliary, os.O_RDONLY)
            os.close(descriptor)
    descriptor = _open_private_regular(paths.ingest_lock, os.O_RDONLY)
    os.close(descriptor)
    descriptor = _open_private_regular(paths.delivery_lock, os.O_RDONLY)
    os.close(descriptor)
    descriptor = _open_private_regular(paths.action_lock, os.O_RDONLY)
    os.close(descriptor)
    if require_status:
        descriptor = _open_private_regular(paths.status, os.O_RDONLY)
        os.close(descriptor)
    return paths


def enqueue_event(
    root: Path,
    source: str,
    data: bytes,
    *,
    clock: Callable[[], str] = utc_now,
) -> NormalizedEvent:
    paths = validate_runtime(root)
    secret = _load_secret(paths)
    parsed = _decode_json(data, max_bytes=MAX_STDIN_BYTES, code="event_too_large")
    event = normalize_input(source, parsed, secret, clock=clock)
    destination = paths.source_spool(source) / (
        event.event_uid + "." + secrets.token_hex(16) + ".ready"
    )
    record = event.as_spool_record()
    record["record_mac"] = _record_mac(secret, record)
    encoded = json.dumps(
        record,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8") + b"\n"
    if len(encoded) > MAX_SPOOL_BYTES:
        raise PayloadError("normalized_event_too_large")
    _atomic_write(destination, encoded)
    return event


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS producer_inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_uid TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL CHECK(source IN ('ring', 'presence', 'august', 'nest', 'vacancy', 'whisker')),
    event_uid TEXT,
    received_at TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('accepted', 'duplicate', 'dead_letter')),
    error_code TEXT
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    producer_inbox_id INTEGER NOT NULL REFERENCES producer_inbox(id),
    event_uid TEXT NOT NULL UNIQUE,
    dedupe_key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL CHECK(source IN ('ring', 'presence', 'august', 'nest', 'vacancy', 'whisker')),
    event_type TEXT NOT NULL,
    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
    entity_kind TEXT NOT NULL,
    entity_alias TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    time_precision TEXT NOT NULL,
    attributes_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS producer_state (
    source TEXT PRIMARY KEY CHECK(source IN ('ring', 'presence', 'august', 'nest', 'vacancy', 'whisker')),
    last_event_id INTEGER REFERENCES events(id) ON DELETE SET NULL,
    last_observed_at TEXT,
    last_ingested_at TEXT,
    accepted_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    health TEXT NOT NULL DEFAULT 'unknown'
        CHECK(health IN ('unknown', 'ok', 'degraded')),
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_error_code TEXT
);
CREATE TABLE IF NOT EXISTS consumers (
    name TEXT PRIMARY KEY,
    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consumer_deliveries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    consumer_name TEXT NOT NULL REFERENCES consumers(name),
    event_id INTEGER NOT NULL REFERENCES events(id),
    status TEXT NOT NULL CHECK(status IN ('pending', 'leased', 'acknowledged', 'dead_letter')),
    lease_token TEXT,
    lease_until TEXT,
    attempts INTEGER NOT NULL DEFAULT 0,
    error_code TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(consumer_name, event_id)
);
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_uid TEXT NOT NULL UNIQUE,
    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
    state TEXT NOT NULL CHECK(state IN ('open', 'resolved', 'expired_unresolved')),
    category TEXT NOT NULL,
    subject_key TEXT NOT NULL DEFAULT 'site_activity',
    summary_code TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS incident_events (
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    event_id INTEGER NOT NULL REFERENCES events(id),
    relation TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY(incident_id, event_id)
);
CREATE TABLE IF NOT EXISTS incident_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    status TEXT NOT NULL CHECK(status IN ('shadowed', 'suppressed', 'rate_limited', 'reserved')),
    reason_code TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(incident_id, status, reason_code)
);
CREATE TABLE IF NOT EXISTS notification_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id INTEGER NOT NULL REFERENCES incidents(id),
    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
    status TEXT NOT NULL CHECK(status IN ('shadowed', 'reserved', 'sent', 'failed', 'unknown', 'burned', 'dead_letter')),
    reservation_token TEXT,
    reserved_until TEXT,
    recipient_route TEXT,
    template_code TEXT,
    attempt_count INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT,
    sent_at TEXT,
    error_code TEXT,
    camera_evaluation_id INTEGER REFERENCES camera_evaluations(id),
    camera_result TEXT CHECK(camera_result IS NULL OR camera_result IN ('person_visible', 'no_person_visible', 'uncertain', 'unavailable')),
    reviewed_at TEXT,
    review_outcome TEXT CHECK(review_outcome IS NULL OR review_outcome IN ('received', 'not_received', 'uncertain')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS service_counters (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS runtime_status (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    mode TEXT NOT NULL CHECK(mode IN ('shadow', 'limited_delivery')),
    health TEXT NOT NULL CHECK(health IN ('starting', 'ok', 'degraded')),
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    last_ingest_at TEXT,
    last_accepted_at TEXT,
    last_error_at TEXT,
    last_error_code TEXT
);
CREATE TABLE IF NOT EXISTS delivery_runtime (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    health TEXT NOT NULL CHECK(health IN ('disabled', 'ok', 'degraded')),
    updated_at TEXT NOT NULL,
    last_attempt_at TEXT,
    last_success_at TEXT,
    last_error_at TEXT,
    last_error_code TEXT
);
CREATE TABLE IF NOT EXISTS camera_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_uid TEXT NOT NULL UNIQUE,
    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
    camera_alias TEXT NOT NULL CHECK(camera_alias IN ('Kitchen', 'Living Room Wired')),
    state TEXT NOT NULL CHECK(state IN ('pending', 'complete', 'failed')),
    trigger_at TEXT NOT NULL,
    due_30_at TEXT NOT NULL,
    due_60_at TEXT NOT NULL,
    snapshot_30_result TEXT NOT NULL CHECK(snapshot_30_result IN ('pending', 'capturing', 'person', 'clear', 'uncertain', 'failed')),
    snapshot_60_result TEXT NOT NULL CHECK(snapshot_60_result IN ('pending', 'capturing', 'person', 'clear', 'uncertain', 'failed')),
    result TEXT CHECK(result IS NULL OR result IN ('person_visible', 'no_person_visible', 'uncertain', 'unavailable')),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    completed_at TEXT,
    error_code TEXT
);
CREATE TABLE IF NOT EXISTS camera_evaluation_events (
    evaluation_id INTEGER NOT NULL REFERENCES camera_evaluations(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES events(id),
    relation TEXT NOT NULL CHECK(relation IN ('trigger', 'context')),
    created_at TEXT NOT NULL,
    PRIMARY KEY(evaluation_id, event_id)
);
CREATE TABLE IF NOT EXISTS camera_runtime (
    singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
    health TEXT NOT NULL CHECK(health IN ('disabled', 'ok', 'degraded')),
    updated_at TEXT NOT NULL,
    last_attempt_at TEXT,
    last_success_at TEXT,
    last_error_at TEXT,
    last_error_code TEXT
);
CREATE TABLE IF NOT EXISTS producer_component_health (
    source TEXT NOT NULL CHECK(source IN ('ring', 'presence', 'august', 'nest', 'vacancy', 'whisker')),
    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
    component_alias TEXT NOT NULL,
    health TEXT NOT NULL CHECK(health IN ('unknown', 'ok', 'degraded')),
    consecutive_failures INTEGER NOT NULL DEFAULT 0,
    last_observed_at TEXT,
    last_error_code TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(source, site, component_alias)
);
CREATE TABLE IF NOT EXISTS action_reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reservation_uid TEXT NOT NULL UNIQUE,
    trigger_event_id INTEGER REFERENCES events(id),
    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
    target_alias TEXT NOT NULL,
    action TEXT NOT NULL,
    vacancy_cycle_id TEXT NOT NULL,
    trigger_state_hash TEXT NOT NULL,
    reserved_state_hash TEXT NOT NULL,
    policy_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending', 'claimed', 'complete', 'cancelled', 'outcome_unknown')),
    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count IN (0, 1)),
    reserved_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    claimed_at TEXT,
    completed_at TEXT,
    reason_code TEXT
);
CREATE TABLE IF NOT EXISTS action_outcomes (
    reservation_id INTEGER PRIMARY KEY REFERENCES action_reservations(id),
    outcome TEXT NOT NULL CHECK(outcome IN ('state_confirmed', 'failed', 'cancelled', 'outcome_unknown')),
    verification TEXT NOT NULL CHECK(verification IN ('state_confirmed', 'command_exit', 'none')),
    reason_code TEXT NOT NULL,
    command_attempted INTEGER NOT NULL CHECK(command_attempted IN (0, 1)),
    observed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS producer_inbox_received_idx ON producer_inbox(received_at);
CREATE INDEX IF NOT EXISTS events_created_idx ON events(created_at);
CREATE INDEX IF NOT EXISTS events_site_occurred_idx ON events(site, occurred_at DESC);
CREATE INDEX IF NOT EXISTS events_type_occurred_idx ON events(event_type, occurred_at DESC);
CREATE INDEX IF NOT EXISTS deliveries_status_idx ON consumer_deliveries(status, id);
CREATE INDEX IF NOT EXISTS incidents_site_updated_idx ON incidents(site, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS incidents_open_subject_idx
    ON incidents(site, category, subject_key) WHERE state = 'open';
CREATE INDEX IF NOT EXISTS incident_decisions_incident_idx ON incident_decisions(incident_id, id);
CREATE INDEX IF NOT EXISTS notification_status_idx ON notification_outbox(status, id);
CREATE INDEX IF NOT EXISTS camera_evaluations_state_idx ON camera_evaluations(state, due_30_at, due_60_at, id);
CREATE INDEX IF NOT EXISTS camera_evaluation_events_event_idx ON camera_evaluation_events(event_id, evaluation_id);
CREATE INDEX IF NOT EXISTS action_reservations_status_idx
    ON action_reservations(status, expires_at, id);
CREATE UNIQUE INDEX IF NOT EXISTS action_reservations_cycle_no_event_idx
    ON action_reservations(site, target_alias, vacancy_cycle_id)
    WHERE trigger_event_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS action_reservations_cycle_event_idx
    ON action_reservations(site, target_alias, vacancy_cycle_id, trigger_event_id)
    WHERE trigger_event_id IS NOT NULL;
"""

EXPECTED_TABLES = frozenset(
    {
        "schema_migrations",
        "producer_inbox",
        "events",
        "producer_state",
        "consumers",
        "consumer_deliveries",
        "incidents",
        "incident_events",
        "incident_decisions",
        "notification_outbox",
        "service_counters",
        "runtime_status",
        "delivery_runtime",
        "camera_evaluations",
        "camera_evaluation_events",
        "camera_runtime",
        "producer_component_health",
        "action_reservations",
        "action_outcomes",
    }
)

EXPECTED_COLUMNS: Mapping[str, frozenset] = {
    "schema_migrations": frozenset({"version", "applied_at"}),
    "producer_inbox": frozenset(
        {"id", "receipt_uid", "source", "event_uid", "received_at", "outcome", "error_code"}
    ),
    "events": frozenset(
        {
            "id",
            "producer_inbox_id",
            "event_uid",
            "dedupe_key",
            "source",
            "event_type",
            "site",
            "entity_kind",
            "entity_alias",
            "occurred_at",
            "observed_at",
            "time_precision",
            "attributes_json",
            "created_at",
        }
    ),
    "producer_state": frozenset(
        {
            "source",
            "last_event_id",
            "last_observed_at",
            "last_ingested_at",
            "accepted_count",
            "duplicate_count",
            "error_count",
            "health",
            "consecutive_failures",
            "last_error_code",
        }
    ),
    "consumers": frozenset({"name", "enabled", "created_at", "updated_at"}),
    "consumer_deliveries": frozenset(
        {
            "id",
            "consumer_name",
            "event_id",
            "status",
            "lease_token",
            "lease_until",
            "attempts",
            "error_code",
            "created_at",
            "updated_at",
        }
    ),
    "incidents": frozenset(
        {
            "id",
            "incident_uid",
            "site",
            "state",
            "category",
            "subject_key",
            "summary_code",
            "opened_at",
            "updated_at",
            "resolved_at",
        }
    ),
    "incident_events": frozenset(
        {"incident_id", "event_id", "relation", "created_at"}
    ),
    "incident_decisions": frozenset(
        {"id", "incident_id", "status", "reason_code", "created_at"}
    ),
    "notification_outbox": frozenset(
        {
            "id",
            "incident_id",
            "site",
            "status",
            "reservation_token",
            "reserved_until",
            "recipient_route",
            "template_code",
            "attempt_count",
            "last_attempt_at",
            "sent_at",
            "error_code",
            "camera_evaluation_id",
            "camera_result",
            "reviewed_at",
            "review_outcome",
            "created_at",
            "updated_at",
        }
    ),
    "service_counters": frozenset({"name", "value"}),
    "runtime_status": frozenset(
        {
            "singleton",
            "mode",
            "health",
            "started_at",
            "updated_at",
            "last_ingest_at",
            "last_accepted_at",
            "last_error_at",
            "last_error_code",
        }
    ),
    "delivery_runtime": frozenset(
        {
            "singleton",
            "health",
            "updated_at",
            "last_attempt_at",
            "last_success_at",
            "last_error_at",
            "last_error_code",
        }
    ),
    "camera_evaluations": frozenset(
        {
            "id",
            "evaluation_uid",
            "site",
            "camera_alias",
            "state",
            "trigger_at",
            "due_30_at",
            "due_60_at",
            "snapshot_30_result",
            "snapshot_60_result",
            "result",
            "created_at",
            "updated_at",
            "completed_at",
            "error_code",
        }
    ),
    "camera_evaluation_events": frozenset(
        {"evaluation_id", "event_id", "relation", "created_at"}
    ),
    "camera_runtime": frozenset(
        {
            "singleton",
            "health",
            "updated_at",
            "last_attempt_at",
            "last_success_at",
            "last_error_at",
            "last_error_code",
        }
    ),
    "producer_component_health": frozenset(
        {
            "source",
            "site",
            "component_alias",
            "health",
            "consecutive_failures",
            "last_observed_at",
            "last_error_code",
            "updated_at",
        }
    ),
    "action_reservations": frozenset(
        {
            "id",
            "reservation_uid",
            "trigger_event_id",
            "site",
            "target_alias",
            "action",
            "vacancy_cycle_id",
            "trigger_state_hash",
            "reserved_state_hash",
            "policy_hash",
            "status",
            "attempt_count",
            "reserved_at",
            "expires_at",
            "claimed_at",
            "completed_at",
            "reason_code",
        }
    ),
    "action_outcomes": frozenset(
        {
            "reservation_id",
            "outcome",
            "verification",
            "reason_code",
            "command_attempted",
            "observed_at",
        }
    ),
}


MIGRATION_V2_TABLE_SQL = (
    """
    CREATE TABLE producer_inbox_v2 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        receipt_uid TEXT NOT NULL UNIQUE,
        source TEXT NOT NULL CHECK(source IN ('ring', 'presence', 'august', 'nest')),
        event_uid TEXT,
        received_at TEXT NOT NULL,
        outcome TEXT NOT NULL CHECK(outcome IN ('accepted', 'duplicate', 'dead_letter')),
        error_code TEXT
    )
    """,
    """
    CREATE TABLE events_v2 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        producer_inbox_id INTEGER NOT NULL REFERENCES producer_inbox_v2(id),
        event_uid TEXT NOT NULL UNIQUE,
        dedupe_key TEXT NOT NULL UNIQUE,
        source TEXT NOT NULL CHECK(source IN ('ring', 'presence', 'august', 'nest')),
        event_type TEXT NOT NULL,
        site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
        entity_kind TEXT NOT NULL,
        entity_alias TEXT NOT NULL,
        occurred_at TEXT NOT NULL,
        observed_at TEXT NOT NULL,
        time_precision TEXT NOT NULL,
        attributes_json TEXT NOT NULL,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE producer_state_v2 (
        source TEXT PRIMARY KEY CHECK(source IN ('ring', 'presence', 'august', 'nest')),
        last_event_id INTEGER REFERENCES events_v2(id) ON DELETE SET NULL,
        last_observed_at TEXT,
        last_ingested_at TEXT,
        accepted_count INTEGER NOT NULL DEFAULT 0,
        duplicate_count INTEGER NOT NULL DEFAULT 0,
        error_count INTEGER NOT NULL DEFAULT 0,
        health TEXT NOT NULL DEFAULT 'unknown'
            CHECK(health IN ('unknown', 'ok', 'degraded')),
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        last_error_code TEXT
    )
    """,
)

MIGRATION_V2_COPY_SQL = (
    "INSERT INTO producer_inbox_v2 SELECT * FROM producer_inbox",
    "INSERT INTO events_v2 SELECT * FROM events",
    "INSERT INTO producer_state_v2 SELECT * FROM producer_state",
)

MIGRATION_V2_INDEX_SQL = (
    "CREATE INDEX producer_inbox_received_idx ON producer_inbox(received_at)",
    "CREATE INDEX events_created_idx ON events(created_at)",
    "CREATE INDEX events_site_occurred_idx ON events(site, occurred_at DESC)",
    "CREATE INDEX events_type_occurred_idx ON events(event_type, occurred_at DESC)",
)

MIGRATION_V3_TABLE_SQL = (
    """
    CREATE TABLE incident_decisions_v3 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        incident_id INTEGER NOT NULL REFERENCES incidents(id),
        status TEXT NOT NULL CHECK(status IN ('shadowed', 'suppressed', 'rate_limited', 'reserved')),
        reason_code TEXT NOT NULL,
        created_at TEXT NOT NULL,
        UNIQUE(incident_id, status, reason_code)
    )
    """,
    """
    CREATE TABLE notification_outbox_v3 (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        incident_id INTEGER NOT NULL REFERENCES incidents(id),
        site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
        status TEXT NOT NULL CHECK(status IN ('shadowed', 'reserved', 'sent', 'failed', 'unknown', 'burned', 'dead_letter')),
        reservation_token TEXT,
        reserved_until TEXT,
        recipient_route TEXT,
        template_code TEXT,
        attempt_count INTEGER NOT NULL DEFAULT 0,
        last_attempt_at TEXT,
        sent_at TEXT,
        error_code TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE runtime_status_v3 (
        singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
        mode TEXT NOT NULL CHECK(mode IN ('shadow', 'limited_delivery')),
        health TEXT NOT NULL CHECK(health IN ('starting', 'ok', 'degraded')),
        started_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        last_ingest_at TEXT,
        last_accepted_at TEXT,
        last_error_at TEXT,
        last_error_code TEXT
    )
    """,
)

MIGRATION_V3_COPY_SQL = (
    "INSERT INTO incident_decisions_v3 SELECT * FROM incident_decisions",
    """
    INSERT INTO notification_outbox_v3(
        id, incident_id, site, status, reservation_token, reserved_until,
        attempt_count, created_at, updated_at
    )
    SELECT id, incident_id, site, status, reservation_token, reserved_until,
           attempt_count, created_at, updated_at
    FROM notification_outbox
    """,
    "INSERT INTO runtime_status_v3 SELECT * FROM runtime_status",
)


class EventStore:
    """SQLite store with one explicit writer boundary and safe read queries."""

    def __init__(self, paths: RuntimePaths, *, clock: Callable[[], str] = utc_now):
        self.paths = paths
        self.clock = clock

    def _now(self) -> str:
        value = self.clock()
        _parse_now(value)
        return _format_timestamp(_parse_now(value))

    def _prepare_database(self) -> None:
        descriptor = _open_private_regular(
            self.paths.database,
            os.O_RDWR | os.O_CREAT,
        )
        os.close(descriptor)

    def connect(self, *, read_only: bool = False) -> sqlite3.Connection:
        if read_only:
            descriptor = _open_private_regular(self.paths.database, os.O_RDONLY)
            os.close(descriptor)
            uri = "file:" + str(self.paths.database) + "?mode=ro"
            connection = sqlite3.connect(uri, uri=True, timeout=15)
            connection.execute("PRAGMA query_only = ON")
        else:
            self._prepare_database()
            connection = sqlite3.connect(self.paths.database, timeout=15)
            mode = connection.execute("PRAGMA journal_mode = WAL").fetchone()[0]
            if str(mode).lower() != "wal":
                connection.close()
                raise StateError("database_wal_unavailable")
            connection.execute("PRAGMA synchronous = FULL")
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def initialize(self) -> None:
        now = self._now()
        with contextlib.closing(self.connect()) as connection:
            migration_table = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            if migration_table is None:
                connection.executescript(SCHEMA_SQL)
                connection.execute(
                    "INSERT INTO schema_migrations(version, applied_at) VALUES (?, ?)",
                    (SCHEMA_VERSION, now),
                )
                versions = [{"version": SCHEMA_VERSION}]
            else:
                versions = connection.execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                ).fetchall()
            if [row["version"] for row in versions] == [1]:
                self._migrate_v1_to_v2(connection, now)
                self._migrate_v2_to_v3(connection, now)
                self._migrate_v3_to_v4(connection, now)
                self._migrate_v4_to_v5(connection, now)
                self._migrate_v5_to_v6(connection, now)
                self._migrate_v6_to_v7(connection, now)
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] == [2]:
                self._migrate_v2_to_v3(connection, now)
                self._migrate_v3_to_v4(connection, now)
                self._migrate_v4_to_v5(connection, now)
                self._migrate_v5_to_v6(connection, now)
                self._migrate_v6_to_v7(connection, now)
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] == [3]:
                self._migrate_v3_to_v4(connection, now)
                self._migrate_v4_to_v5(connection, now)
                self._migrate_v5_to_v6(connection, now)
                self._migrate_v6_to_v7(connection, now)
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] == [4]:
                self._migrate_v4_to_v5(connection, now)
                self._migrate_v5_to_v6(connection, now)
                self._migrate_v6_to_v7(connection, now)
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] == [5]:
                self._migrate_v5_to_v6(connection, now)
                self._migrate_v6_to_v7(connection, now)
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] == [6]:
                self._migrate_v6_to_v7(connection, now)
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] == [7]:
                self._migrate_v7_to_v8(connection, now)
            elif [row["version"] for row in versions] != [SCHEMA_VERSION]:
                raise ConfigError("database_schema")
            for source in SOURCES:
                connection.execute(
                    "INSERT OR IGNORE INTO producer_state(source) VALUES (?)",
                    (source,),
                )
            connection.execute(
                """
                INSERT INTO consumers(name, enabled, created_at, updated_at)
                VALUES ('correlator', 1, ?, ?)
                ON CONFLICT(name) DO NOTHING
                """,
                (now, now),
            )
            connection.execute(
                """
                INSERT INTO runtime_status(singleton, mode, health, started_at, updated_at)
                VALUES (1, 'shadow', 'ok', ?, ?)
                ON CONFLICT(singleton) DO UPDATE SET updated_at = excluded.updated_at
                """,
                (now, now),
            )
            connection.execute(
                """
                INSERT INTO delivery_runtime(singleton, health, updated_at)
                VALUES (1, 'disabled', ?)
                ON CONFLICT(singleton) DO NOTHING
                """,
                (now,),
            )
            connection.execute(
                """
                INSERT INTO camera_runtime(singleton, health, updated_at)
                VALUES (1, 'disabled', ?)
                ON CONFLICT(singleton) DO NOTHING
                """,
                (now,),
            )
            connection.commit()
        self.check_schema()

    @staticmethod
    def _migrate_v1_to_v2(connection: sqlite3.Connection, now: str) -> None:
        """Expand the source allowlist without changing durable event identity.

        SQLite cannot alter a CHECK constraint in place.  Rebuild only the
        three source-constrained tables, preserve their integer primary keys,
        then verify every existing foreign key before committing.
        """

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN IMMEDIATE")
            for statement in MIGRATION_V2_TABLE_SQL:
                connection.execute(statement)
            for statement in MIGRATION_V2_COPY_SQL:
                connection.execute(statement)
            connection.execute("DROP TABLE producer_state")
            connection.execute("DROP TABLE events")
            connection.execute("DROP TABLE producer_inbox")
            connection.execute(
                "ALTER TABLE producer_inbox_v2 RENAME TO producer_inbox"
            )
            connection.execute("ALTER TABLE events_v2 RENAME TO events")
            connection.execute(
                "ALTER TABLE producer_state_v2 RENAME TO producer_state"
            )
            for statement in MIGRATION_V2_INDEX_SQL:
                connection.execute(statement)
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 1",
                (2, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise ConfigError("database_foreign_keys")

    @staticmethod
    def _migrate_v2_to_v3(connection: sqlite3.Connection, now: str) -> None:
        """Add explicit limited-delivery state without changing journal data."""

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN IMMEDIATE")
            for statement in MIGRATION_V3_TABLE_SQL:
                connection.execute(statement)
            for statement in MIGRATION_V3_COPY_SQL:
                connection.execute(statement)
            connection.execute("DROP TABLE incident_decisions")
            connection.execute("DROP TABLE notification_outbox")
            connection.execute("DROP TABLE runtime_status")
            connection.execute(
                "ALTER TABLE incident_decisions_v3 RENAME TO incident_decisions"
            )
            connection.execute(
                "ALTER TABLE notification_outbox_v3 RENAME TO notification_outbox"
            )
            connection.execute("ALTER TABLE runtime_status_v3 RENAME TO runtime_status")
            connection.execute(
                "CREATE INDEX incident_decisions_incident_idx ON incident_decisions(incident_id, id)"
            )
            connection.execute(
                "CREATE INDEX notification_status_idx ON notification_outbox(status, id)"
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 2",
                (3, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise ConfigError("database_foreign_keys")

    @staticmethod
    def _migrate_v3_to_v4(connection: sqlite3.Connection, now: str) -> None:
        """Add bounded camera evaluation evidence without changing eligibility."""

        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                ALTER TABLE notification_outbox
                ADD COLUMN camera_evaluation_id INTEGER
                    REFERENCES camera_evaluations(id)
                """
            )
            connection.execute(
                """
                ALTER TABLE notification_outbox
                ADD COLUMN camera_result TEXT
                    CHECK(camera_result IS NULL OR camera_result IN (
                        'person_visible', 'no_person_visible',
                        'uncertain', 'unavailable'
                    ))
                """
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 3",
                (4, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    @staticmethod
    def _migrate_v4_to_v5(connection: sqlite3.Connection, now: str) -> None:
        """Add explicit review evidence for uncertain delivery outcomes."""

        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "ALTER TABLE notification_outbox ADD COLUMN reviewed_at TEXT"
            )
            connection.execute(
                """
                ALTER TABLE notification_outbox
                ADD COLUMN review_outcome TEXT
                    CHECK(review_outcome IS NULL OR review_outcome IN (
                        'received', 'not_received', 'uncertain'
                    ))
                """
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 4",
                (5, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise

    @staticmethod
    def _migrate_v5_to_v6(connection: sqlite3.Connection, now: str) -> None:
        """Add vacancy observation, subject isolation, and exact action state."""

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE producer_inbox_v6 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_uid TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy'
                    )),
                    event_uid TEXT,
                    received_at TEXT NOT NULL,
                    outcome TEXT NOT NULL CHECK(outcome IN (
                        'accepted', 'duplicate', 'dead_letter'
                    )),
                    error_code TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE events_v6 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    producer_inbox_id INTEGER NOT NULL REFERENCES producer_inbox_v6(id),
                    event_uid TEXT NOT NULL UNIQUE,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy'
                    )),
                    event_type TEXT NOT NULL,
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    entity_kind TEXT NOT NULL,
                    entity_alias TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    time_precision TEXT NOT NULL,
                    attributes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE producer_state_v6 (
                    source TEXT PRIMARY KEY CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy'
                    )),
                    last_event_id INTEGER REFERENCES events_v6(id) ON DELETE SET NULL,
                    last_observed_at TEXT,
                    last_ingested_at TEXT,
                    accepted_count INTEGER NOT NULL DEFAULT 0,
                    duplicate_count INTEGER NOT NULL DEFAULT 0,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    health TEXT NOT NULL DEFAULT 'unknown'
                        CHECK(health IN ('unknown', 'ok', 'degraded')),
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_error_code TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE incidents_v6 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    incident_uid TEXT NOT NULL UNIQUE,
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    state TEXT NOT NULL CHECK(state IN (
                        'open', 'resolved', 'expired_unresolved'
                    )),
                    category TEXT NOT NULL,
                    subject_key TEXT NOT NULL DEFAULT 'site_activity',
                    summary_code TEXT NOT NULL,
                    opened_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    resolved_at TEXT
                )
                """
            )
            connection.execute("INSERT INTO producer_inbox_v6 SELECT * FROM producer_inbox")
            connection.execute("INSERT INTO events_v6 SELECT * FROM events")
            connection.execute("INSERT INTO producer_state_v6 SELECT * FROM producer_state")

            for incident in connection.execute(
                "SELECT * FROM incidents ORDER BY id"
            ).fetchall():
                category = str(incident["category"])
                subject_key = "site_activity"
                if category in {"source_health", "battery"}:
                    event_types = (
                        ("source.unavailable", "source.recovered")
                        if category == "source_health"
                        else ("device.battery_low", "device.battery_recovered")
                    )
                    subjects = {
                        f"{row['source']}:{row['entity_alias']}"
                        for row in connection.execute(
                            """
                            SELECT e.source, e.entity_alias
                            FROM incident_events ie
                            JOIN events e ON e.id = ie.event_id
                            WHERE ie.incident_id = ? AND e.event_type IN (?, ?)
                            """,
                            (incident["id"], *event_types),
                        )
                    }
                    if len(subjects) != 1:
                        raise ConfigError("database_migration_subject")
                    subject_key = subjects.pop()
                connection.execute(
                    """
                    INSERT INTO incidents_v6(
                        id, incident_uid, site, state, category, subject_key,
                        summary_code, opened_at, updated_at, resolved_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        incident["id"],
                        incident["incident_uid"],
                        incident["site"],
                        incident["state"],
                        category,
                        subject_key,
                        incident["summary_code"],
                        incident["opened_at"],
                        incident["updated_at"],
                        incident["resolved_at"],
                    ),
                )

            connection.execute("DROP TABLE producer_state")
            connection.execute("DROP TABLE events")
            connection.execute("DROP TABLE producer_inbox")
            connection.execute("DROP TABLE incidents")
            connection.execute("ALTER TABLE producer_inbox_v6 RENAME TO producer_inbox")
            connection.execute("ALTER TABLE events_v6 RENAME TO events")
            connection.execute("ALTER TABLE producer_state_v6 RENAME TO producer_state")
            connection.execute("ALTER TABLE incidents_v6 RENAME TO incidents")
            connection.execute(
                "CREATE INDEX producer_inbox_received_idx ON producer_inbox(received_at)"
            )
            connection.execute("CREATE INDEX events_created_idx ON events(created_at)")
            connection.execute(
                "CREATE INDEX events_site_occurred_idx ON events(site, occurred_at DESC)"
            )
            connection.execute(
                "CREATE INDEX events_type_occurred_idx ON events(event_type, occurred_at DESC)"
            )
            connection.execute(
                "CREATE INDEX incidents_site_updated_idx ON incidents(site, updated_at DESC)"
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX incidents_open_subject_idx
                ON incidents(site, category, subject_key) WHERE state = 'open'
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS producer_component_health (
                    source TEXT NOT NULL CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy'
                    )),
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    component_alias TEXT NOT NULL,
                    health TEXT NOT NULL CHECK(health IN ('unknown', 'ok', 'degraded')),
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_observed_at TEXT,
                    last_error_code TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(source, site, component_alias)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS action_reservations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reservation_uid TEXT NOT NULL UNIQUE,
                    trigger_event_id INTEGER REFERENCES events(id),
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    target_alias TEXT NOT NULL,
                    action TEXT NOT NULL,
                    vacancy_cycle_id TEXT NOT NULL,
                    trigger_state_hash TEXT NOT NULL,
                    reserved_state_hash TEXT NOT NULL,
                    policy_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'pending', 'claimed', 'complete', 'cancelled', 'outcome_unknown'
                    )),
                    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count IN (0, 1)),
                    reserved_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    claimed_at TEXT,
                    completed_at TEXT,
                    reason_code TEXT,
                    UNIQUE(site, target_alias, vacancy_cycle_id)
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS action_outcomes (
                    reservation_id INTEGER PRIMARY KEY REFERENCES action_reservations(id),
                    outcome TEXT NOT NULL CHECK(outcome IN (
                        'state_confirmed', 'failed', 'cancelled', 'outcome_unknown'
                    )),
                    verification TEXT NOT NULL CHECK(verification IN (
                        'state_confirmed', 'command_exit', 'none'
                    )),
                    reason_code TEXT NOT NULL,
                    command_attempted INTEGER NOT NULL CHECK(command_attempted IN (0, 1)),
                    observed_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS action_reservations_status_idx
                ON action_reservations(status, expires_at, id)
                """
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 5",
                (6, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise ConfigError("database_foreign_keys")

    @staticmethod
    def _migrate_v6_to_v7(connection: sqlite3.Connection, now: str) -> None:
        """Add the privacy-bounded Whisker source without changing row identity."""

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE producer_inbox_v7 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    receipt_uid TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy', 'whisker'
                    )),
                    event_uid TEXT,
                    received_at TEXT NOT NULL,
                    outcome TEXT NOT NULL CHECK(outcome IN (
                        'accepted', 'duplicate', 'dead_letter'
                    )),
                    error_code TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE events_v7 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    producer_inbox_id INTEGER NOT NULL REFERENCES producer_inbox_v7(id),
                    event_uid TEXT NOT NULL UNIQUE,
                    dedupe_key TEXT NOT NULL UNIQUE,
                    source TEXT NOT NULL CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy', 'whisker'
                    )),
                    event_type TEXT NOT NULL,
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    entity_kind TEXT NOT NULL,
                    entity_alias TEXT NOT NULL,
                    occurred_at TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    time_precision TEXT NOT NULL,
                    attributes_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE producer_state_v7 (
                    source TEXT PRIMARY KEY CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy', 'whisker'
                    )),
                    last_event_id INTEGER REFERENCES events_v7(id) ON DELETE SET NULL,
                    last_observed_at TEXT,
                    last_ingested_at TEXT,
                    accepted_count INTEGER NOT NULL DEFAULT 0,
                    duplicate_count INTEGER NOT NULL DEFAULT 0,
                    error_count INTEGER NOT NULL DEFAULT 0,
                    health TEXT NOT NULL DEFAULT 'unknown'
                        CHECK(health IN ('unknown', 'ok', 'degraded')),
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_error_code TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE producer_component_health_v7 (
                    source TEXT NOT NULL CHECK(source IN (
                        'ring', 'presence', 'august', 'nest', 'vacancy', 'whisker'
                    )),
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    component_alias TEXT NOT NULL,
                    health TEXT NOT NULL CHECK(health IN ('unknown', 'ok', 'degraded')),
                    consecutive_failures INTEGER NOT NULL DEFAULT 0,
                    last_observed_at TEXT,
                    last_error_code TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(source, site, component_alias)
                )
                """
            )
            connection.execute("INSERT INTO producer_inbox_v7 SELECT * FROM producer_inbox")
            connection.execute("INSERT INTO events_v7 SELECT * FROM events")
            connection.execute("INSERT INTO producer_state_v7 SELECT * FROM producer_state")
            connection.execute(
                "INSERT INTO producer_component_health_v7 SELECT * FROM producer_component_health"
            )
            connection.execute("DROP TABLE producer_component_health")
            connection.execute("DROP TABLE producer_state")
            connection.execute("DROP TABLE events")
            connection.execute("DROP TABLE producer_inbox")
            connection.execute("ALTER TABLE producer_inbox_v7 RENAME TO producer_inbox")
            connection.execute("ALTER TABLE events_v7 RENAME TO events")
            connection.execute("ALTER TABLE producer_state_v7 RENAME TO producer_state")
            connection.execute(
                "ALTER TABLE producer_component_health_v7 RENAME TO producer_component_health"
            )
            connection.execute(
                "CREATE INDEX producer_inbox_received_idx ON producer_inbox(received_at)"
            )
            connection.execute("CREATE INDEX events_created_idx ON events(created_at)")
            connection.execute(
                "CREATE INDEX events_site_occurred_idx ON events(site, occurred_at DESC)"
            )
            connection.execute(
                "CREATE INDEX events_type_occurred_idx ON events(event_type, occurred_at DESC)"
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 6",
                (7, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise ConfigError("database_foreign_keys")

    @staticmethod
    def _migrate_v7_to_v8(connection: sqlite3.Connection, now: str) -> None:
        """Permit event-bounded retries while preserving every action outcome."""

        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                CREATE TABLE action_reservations_v8 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    reservation_uid TEXT NOT NULL UNIQUE,
                    trigger_event_id INTEGER REFERENCES events(id),
                    site TEXT NOT NULL CHECK(site IN ('cabin', 'crosstown')),
                    target_alias TEXT NOT NULL,
                    action TEXT NOT NULL,
                    vacancy_cycle_id TEXT NOT NULL,
                    trigger_state_hash TEXT NOT NULL,
                    reserved_state_hash TEXT NOT NULL,
                    policy_hash TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'pending', 'claimed', 'complete', 'cancelled', 'outcome_unknown'
                    )),
                    attempt_count INTEGER NOT NULL DEFAULT 0 CHECK(attempt_count IN (0, 1)),
                    reserved_at TEXT NOT NULL,
                    expires_at TEXT NOT NULL,
                    claimed_at TEXT,
                    completed_at TEXT,
                    reason_code TEXT
                )
                """
            )
            connection.execute(
                """
                CREATE TABLE action_outcomes_v8 (
                    reservation_id INTEGER PRIMARY KEY REFERENCES action_reservations_v8(id),
                    outcome TEXT NOT NULL CHECK(outcome IN (
                        'state_confirmed', 'failed', 'cancelled', 'outcome_unknown'
                    )),
                    verification TEXT NOT NULL CHECK(verification IN (
                        'state_confirmed', 'command_exit', 'none'
                    )),
                    reason_code TEXT NOT NULL,
                    command_attempted INTEGER NOT NULL CHECK(command_attempted IN (0, 1)),
                    observed_at TEXT NOT NULL
                )
                """
            )
            connection.execute(
                "INSERT INTO action_reservations_v8 SELECT * FROM action_reservations"
            )
            connection.execute(
                "INSERT INTO action_outcomes_v8 SELECT * FROM action_outcomes"
            )
            connection.execute("DROP TABLE action_outcomes")
            connection.execute("DROP TABLE action_reservations")
            connection.execute(
                "ALTER TABLE action_reservations_v8 RENAME TO action_reservations"
            )
            connection.execute(
                "ALTER TABLE action_outcomes_v8 RENAME TO action_outcomes"
            )
            connection.execute(
                """
                CREATE INDEX action_reservations_status_idx
                ON action_reservations(status, expires_at, id)
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX action_reservations_cycle_no_event_idx
                ON action_reservations(site, target_alias, vacancy_cycle_id)
                WHERE trigger_event_id IS NULL
                """
            )
            connection.execute(
                """
                CREATE UNIQUE INDEX action_reservations_cycle_event_idx
                ON action_reservations(
                    site, target_alias, vacancy_cycle_id, trigger_event_id
                ) WHERE trigger_event_id IS NOT NULL
                """
            )
            connection.execute(
                "UPDATE schema_migrations SET version = ?, applied_at = ? WHERE version = 7",
                (8, now),
            )
            if connection.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise ConfigError("database_migration_integrity")
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.execute("PRAGMA foreign_keys = ON")
        if connection.execute("PRAGMA foreign_keys").fetchone()[0] != 1:
            raise ConfigError("database_foreign_keys")

    def check_schema(self, *, integrity: bool = True, version_only: bool = False) -> None:
        with contextlib.closing(self.connect(read_only=True)) as connection:
            journal_mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
            if str(journal_mode).lower() != "wal":
                raise ConfigError("database_journal_mode")
            versions = connection.execute(
                "SELECT version FROM schema_migrations ORDER BY version"
            ).fetchall()
            if [row["version"] for row in versions] != [SCHEMA_VERSION]:
                raise ConfigError("database_schema")
            if version_only:
                return
            tables = {
                row["name"]
                for row in connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                )
            }
            if not EXPECTED_TABLES.issubset(tables):
                raise ConfigError("database_schema")
            for table, expected in EXPECTED_COLUMNS.items():
                actual = {
                    row["name"]
                    for row in connection.execute(
                        "PRAGMA table_info(" + table + ")"
                    )
                }
                if actual != expected:
                    raise ConfigError("database_schema")
            if integrity and connection.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise ConfigError("database_integrity")

    @staticmethod
    def _increment(connection: sqlite3.Connection, name: str, amount: int = 1) -> None:
        connection.execute(
            """
            INSERT INTO service_counters(name, value) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET value = value + excluded.value
            """,
            (name, amount),
        )

    @staticmethod
    def _set_counter(connection: sqlite3.Connection, name: str, value: int) -> None:
        connection.execute(
            """
            INSERT INTO service_counters(name, value) VALUES (?, ?)
            ON CONFLICT(name) DO UPDATE SET value = excluded.value
            """,
            (name, value),
        )

    def runtime_mode(self) -> str:
        with contextlib.closing(self.connect(read_only=True)) as connection:
            row = connection.execute(
                "SELECT mode FROM runtime_status WHERE singleton = 1"
            ).fetchone()
        if row is None or row["mode"] not in RUNTIME_MODES:
            raise ConfigError("runtime_status_missing")
        return str(row["mode"])

    def set_runtime_mode(self, mode: str) -> Mapping[str, Any]:
        # Serialize rollback with both workers without serializing them with
        # each other. Acquire camera first so slow inference never stalls sends.
        with contextlib.ExitStack() as stack:
            for path, flags in ((self.paths.camera_lock, os.O_RDWR | os.O_CREAT),
                                (self.paths.delivery_lock, os.O_RDONLY)):
                descriptor = _open_private_regular(path, flags)
                stack.callback(os.close, descriptor)
                fcntl.flock(descriptor, fcntl.LOCK_EX)
            return self._set_runtime_mode_locked(mode)

    def _set_runtime_mode_locked(self, mode: str) -> Mapping[str, Any]:
        if mode not in RUNTIME_MODES:
            raise ConfigError("runtime_mode_invalid")
        if mode == "limited_delivery":
            policy = load_delivery_policy(self.paths)
            if policy["active"] is not True:
                raise ConfigError("delivery_policy_inactive")
        now = self._now()
        burned = 0
        unknown = 0
        camera_cancelled = 0
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if mode == "shadow":
                cursor = connection.execute(
                    """
                    UPDATE notification_outbox
                    SET status = 'burned', error_code = 'mode_rollback', updated_at = ?
                    WHERE status = 'reserved' AND attempt_count = 0
                    """,
                    (now,),
                )
                burned = cursor.rowcount
                cursor = connection.execute(
                    """
                    UPDATE notification_outbox
                    SET status = 'unknown',
                        error_code = 'mode_rollback_after_claim',
                        reviewed_at = NULL, review_outcome = NULL, updated_at = ?
                    WHERE status = 'reserved' AND attempt_count > 0
                    """,
                    (now,),
                )
                unknown = cursor.rowcount
                cursor = connection.execute(
                    """
                    UPDATE camera_evaluations
                    SET state = 'failed', result = 'unavailable',
                        error_code = 'mode_rollback', completed_at = ?, updated_at = ?
                    WHERE state = 'pending'
                    """,
                    (now, now),
                )
                camera_cancelled = cursor.rowcount
            connection.execute(
                "UPDATE runtime_status SET mode = ?, updated_at = ? WHERE singleton = 1",
                (mode, now),
            )
            connection.execute(
                """
                UPDATE delivery_runtime
                SET health = ?, updated_at = ?,
                    last_error_at = CASE WHEN ? = 'shadow' THEN NULL ELSE last_error_at END,
                    last_error_code = CASE WHEN ? = 'shadow' THEN NULL ELSE last_error_code END
                WHERE singleton = 1
                """,
                ("disabled" if mode == "shadow" else "ok", now, mode, mode),
            )
            camera_health = "disabled"
            if mode == "limited_delivery":
                assert policy is not None
                camera_health = "ok" if policy["camera_enabled"] else "disabled"
            connection.execute(
                """
                UPDATE camera_runtime
                SET health = ?, updated_at = ?,
                    last_error_at = CASE WHEN ? = 'disabled' THEN NULL ELSE last_error_at END,
                    last_error_code = CASE WHEN ? = 'disabled' THEN NULL ELSE last_error_code END
                WHERE singleton = 1
                """,
                (camera_health, now, camera_health, camera_health),
            )
            connection.commit()
        self.write_status_best_effort()
        return {
            "mode": mode,
            "burned": burned,
            "unknown": unknown,
            "camera_cancelled": camera_cancelled,
        }

    @staticmethod
    def _automatic_prune_state(
        connection: sqlite3.Connection, now_epoch: int
    ) -> Tuple[bool, Any]:
        row = connection.execute(
            "SELECT value FROM service_counters WHERE name = ?",
            (MAINTENANCE_LAST_PRUNE_EPOCH,),
        ).fetchone()
        if row is None:
            return True, None
        last_epoch = row["value"]
        if type(last_epoch) is not int or last_epoch < 0 or last_epoch > now_epoch:
            return True, last_epoch
        return now_epoch - last_epoch >= AUTO_PRUNE_INTERVAL_SECONDS, last_epoch

    @staticmethod
    def _touch_status(
        connection: sqlite3.Connection,
        now: str,
        *,
        health: str = "ok",
        accepted: bool = False,
        error_code: Optional[str] = None,
    ) -> None:
        connection.execute(
            """
            UPDATE runtime_status SET
                health = CASE WHEN health = 'degraded' OR ? = 'degraded'
                    THEN 'degraded' ELSE ? END,
                updated_at = ?,
                last_ingest_at = ?,
                last_accepted_at = CASE WHEN ? THEN ? ELSE last_accepted_at END,
                last_error_at = CASE WHEN ? IS NOT NULL THEN ? ELSE last_error_at END,
                last_error_code = CASE WHEN ? IS NOT NULL THEN ? ELSE last_error_code END
            WHERE singleton = 1
            """,
            (
                health,
                health,
                now,
                now,
                1 if accepted else 0,
                now,
                error_code,
                now,
                error_code,
                error_code,
            ),
        )

    def _record_dead_letter(
        self,
        receipt_uid: str,
        source: str,
        error_code: str,
        now: str,
    ) -> str:
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                "SELECT outcome FROM producer_inbox WHERE receipt_uid = ?",
                (receipt_uid,),
            ).fetchone()
            if existing is None:
                connection.execute(
                    """
                    INSERT INTO producer_inbox(
                        receipt_uid, source, received_at, outcome, error_code
                    ) VALUES (?, ?, ?, 'dead_letter', ?)
                    """,
                    (receipt_uid, source, now, error_code),
                )
                connection.execute(
                    """
                    UPDATE producer_state SET
                        error_count = error_count + 1,
                        last_ingested_at = ?, health = 'degraded',
                        last_error_code = ?
                    WHERE source = ?
                    """,
                    (now, error_code, source),
                )
                self._increment(connection, "dead_letters")
                self._touch_status(
                    connection,
                    now,
                    health="degraded",
                    error_code=error_code,
                )
            connection.commit()
        return "dead_letter"

    def ingest_event(
        self,
        receipt_uid: str,
        source_directory: str,
        event: NormalizedEvent,
    ) -> str:
        now = self._now()
        if event.source != source_directory:
            return self._record_dead_letter(
                receipt_uid,
                source_directory,
                "source_directory_mismatch",
                now,
            )
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing_receipt = connection.execute(
                "SELECT outcome FROM producer_inbox WHERE receipt_uid = ?",
                (receipt_uid,),
            ).fetchone()
            if existing_receipt is not None:
                connection.commit()
                if existing_receipt["outcome"] == "dead_letter":
                    return "dead_letter"
                return "duplicate"

            existing_event = connection.execute(
                "SELECT id FROM events WHERE dedupe_key = ?",
                (event.dedupe_key,),
            ).fetchone()
            outcome = "duplicate" if existing_event is not None else "accepted"
            cursor = connection.execute(
                """
                INSERT INTO producer_inbox(
                    receipt_uid, source, event_uid, received_at, outcome
                ) VALUES (?, ?, ?, ?, ?)
                """,
                (receipt_uid, event.source, event.event_uid, now, outcome),
            )
            inbox_id = int(cursor.lastrowid)
            if existing_event is not None:
                connection.execute(
                    """
                    UPDATE producer_state SET
                        duplicate_count = duplicate_count + 1,
                        last_ingested_at = ?
                    WHERE source = ?
                    """,
                    (now, event.source),
                )
                self._increment(connection, "duplicate_events")
                self._touch_status(connection, now)
            else:
                event_cursor = connection.execute(
                    """
                    INSERT INTO events(
                        producer_inbox_id, event_uid, dedupe_key, source, event_type,
                        site, entity_kind, entity_alias, occurred_at, observed_at,
                        time_precision, attributes_json, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        inbox_id,
                        event.event_uid,
                        event.dedupe_key,
                        event.source,
                        event.event_type,
                        event.site,
                        event.entity_kind,
                        event.entity_alias,
                        event.occurred_at,
                        event.observed_at,
                        event.time_precision,
                        json.dumps(event.attributes, sort_keys=True, separators=(",", ":")),
                        now,
                    ),
                )
                event_id = int(event_cursor.lastrowid)
                connection.execute(
                    """
                    UPDATE producer_state SET
                        last_event_id = ?,
                        last_observed_at = CASE
                            WHEN last_observed_at IS NULL OR last_observed_at < ?
                            THEN ? ELSE last_observed_at END,
                        last_ingested_at = ?,
                        accepted_count = accepted_count + 1
                    WHERE source = ?
                    """,
                    (
                        event_id,
                        event.observed_at,
                        event.observed_at,
                        now,
                        event.source,
                    ),
                )
                if event.event_type == "source.unavailable":
                    connection.execute(
                        """
                        UPDATE producer_state SET
                            health = 'degraded',
                            consecutive_failures = ?,
                            last_error_code = ?
                        WHERE source = ?
                        """,
                        (
                            int(event.attributes["failure_count"]),
                            str(event.attributes["reason_code"]),
                            event.source,
                        ),
                    )
                elif event.event_type == "source.recovered":
                    connection.execute(
                        """
                        UPDATE producer_state SET
                            health = 'ok', consecutive_failures = 0,
                            last_error_code = NULL
                        WHERE source = ?
                        """,
                        (event.source,),
                    )
                else:
                    connection.execute(
                        """
                        UPDATE producer_state SET
                            health = CASE WHEN health = 'unknown' THEN 'ok' ELSE health END
                        WHERE source = ?
                        """,
                        (event.source,),
                    )
                connection.execute(
                    """
                    INSERT INTO consumer_deliveries(
                        consumer_name, event_id, status, created_at, updated_at
                    )
                    SELECT name, ?, 'pending', ?, ? FROM consumers WHERE enabled = 1
                    """,
                    (event_id, now, now),
                )
                self._increment(connection, "accepted_events")
                self._touch_status(connection, now, accepted=True)
            connection.commit()
        return outcome

    def claim_deliveries(
        self,
        consumer: str,
        *,
        limit: int = 20,
        lease_seconds: int = 120,
    ) -> Mapping[str, Any]:
        """Atomically claim pending or expired work for one known consumer."""

        if not SAFE_NAME_RE.fullmatch(consumer):
            raise PayloadError("invalid_consumer")
        if limit < 1 or limit > 100:
            raise PayloadError("invalid_limit")
        if lease_seconds < 15 or lease_seconds > 3600:
            raise PayloadError("invalid_lease")
        now = self._now()
        lease_until = _format_timestamp(
            _parse_now(now) + dt.timedelta(seconds=lease_seconds)
        )
        lease_token = "lease_" + secrets.token_hex(16)
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            known = connection.execute(
                "SELECT enabled FROM consumers WHERE name = ?",
                (consumer,),
            ).fetchone()
            if known is None or not known["enabled"]:
                connection.rollback()
                raise StateError("consumer_unavailable")
            active_lease = connection.execute(
                """
                SELECT 1 FROM consumer_deliveries
                WHERE consumer_name = ? AND status = 'leased'
                  AND lease_until >= ?
                LIMIT 1
                """,
                (consumer, now),
            ).fetchone()
            rows = [] if active_lease is not None else connection.execute(
                """
                SELECT d.id FROM consumer_deliveries d
                JOIN events e ON e.id = d.event_id
                WHERE d.consumer_name = ?
                  AND (
                    d.status = 'pending'
                    OR (d.status = 'leased' AND d.lease_until < ?)
                  )
                ORDER BY e.observed_at, e.id, d.id
                LIMIT ?
                """,
                (consumer, now, limit),
            ).fetchall()
            ids = [int(row["id"]) for row in rows]
            if ids:
                placeholders = ",".join("?" for _ in ids)
                connection.execute(
                    """
                    UPDATE consumer_deliveries SET
                        status = 'leased', lease_token = ?, lease_until = ?,
                        attempts = attempts + 1, updated_at = ?
                    WHERE id IN ({ids})
                    """.format(ids=placeholders),
                    [lease_token, lease_until, now, *ids],
                )
                claimed = connection.execute(
                    """
                    SELECT d.id AS delivery_id, d.attempts,
                           e.id AS event_id, e.event_uid, e.source, e.event_type,
                           e.site, e.entity_kind, e.entity_alias, e.occurred_at,
                           e.observed_at, e.time_precision, e.attributes_json
                    FROM consumer_deliveries d
                    JOIN events e ON e.id = d.event_id
                    WHERE d.id IN ({ids})
                    ORDER BY e.observed_at, e.id, d.id
                    """.format(ids=placeholders),
                    ids,
                ).fetchall()
            else:
                claimed = []
            connection.commit()
        deliveries = []
        for row in claimed:
            item = dict(row)
            item["attributes"] = json.loads(item.pop("attributes_json"))
            deliveries.append(item)
        return {
            "lease_token": lease_token,
            "lease_until": lease_until,
            "deliveries": deliveries,
        }

    def acknowledge_delivery(
        self,
        consumer: str,
        delivery_id: int,
        lease_token: str,
    ) -> None:
        self._finish_delivery(
            consumer,
            delivery_id,
            lease_token,
            status="acknowledged",
            error_code=None,
        )

    def dead_letter_delivery(
        self,
        consumer: str,
        delivery_id: int,
        lease_token: str,
        error_code: str,
    ) -> None:
        if not REASON_CODE_RE.fullmatch(error_code):
            raise PayloadError("invalid_error_code")
        self._finish_delivery(
            consumer,
            delivery_id,
            lease_token,
            status="dead_letter",
            error_code=error_code,
        )

    def retry_consumer_dead_letter(
        self, consumer: str, delivery_id: int
    ) -> Mapping[str, Any]:
        """Requeue one exact operator-reviewed consumer dead letter."""

        if not SAFE_NAME_RE.fullmatch(consumer):
            raise PayloadError("invalid_consumer")
        if (
            not isinstance(delivery_id, int)
            or isinstance(delivery_id, bool)
            or delivery_id < 1
        ):
            raise PayloadError("invalid_delivery_id")
        now = self._now()
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT attempts, error_code FROM consumer_deliveries
                WHERE id = ? AND consumer_name = ? AND status = 'dead_letter'
                """,
                (delivery_id, consumer),
            ).fetchone()
            if row is None:
                connection.rollback()
                raise StateError("consumer_dead_letter_not_found")
            connection.execute(
                """
                UPDATE consumer_deliveries SET
                    status = 'pending', lease_token = NULL, lease_until = NULL,
                    error_code = NULL, updated_at = ?
                WHERE id = ? AND consumer_name = ? AND status = 'dead_letter'
                """,
                (now, delivery_id, consumer),
            )
            self._increment(connection, "consumer_dead_letters_requeued")
            connection.commit()
        self.write_status_best_effort()
        return {
            "consumer": consumer,
            "delivery_id": delivery_id,
            "prior_attempts": int(row["attempts"]),
            "prior_error_code": row["error_code"],
            "status": "pending",
        }

    def _finish_delivery(
        self,
        consumer: str,
        delivery_id: int,
        lease_token: str,
        *,
        status: str,
        error_code: Optional[str],
    ) -> None:
        if not SAFE_NAME_RE.fullmatch(consumer):
            raise PayloadError("invalid_consumer")
        if (
            not isinstance(delivery_id, int)
            or isinstance(delivery_id, bool)
            or delivery_id < 1
        ):
            raise PayloadError("invalid_delivery_id")
        if not isinstance(lease_token, str) or not re.fullmatch(
            r"lease_[0-9a-f]{32}", lease_token
        ):
            raise PayloadError("invalid_lease_token")
        now = self._now()
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE consumer_deliveries SET
                    status = ?, lease_token = NULL, lease_until = NULL,
                    error_code = ?, updated_at = ?
                WHERE id = ? AND consumer_name = ?
                  AND status = 'leased' AND lease_token = ?
                """,
                (status, error_code, now, delivery_id, consumer, lease_token),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                raise StateError("delivery_lease_mismatch")
            if status == "dead_letter":
                self._increment(connection, "consumer_dead_letters")
                self._touch_status(
                    connection,
                    now,
                    health="degraded",
                    error_code=error_code,
                )
            connection.commit()

    def _prune(
        self,
        *,
        now: str,
        checkpoint: bool,
        only_if_due: bool,
        write_status: bool,
        expected_prune_marker: Any = None,
    ) -> Optional[Mapping[str, int]]:
        now_epoch = int(_parse_now(now).timestamp())
        accepted_cutoff = _cutoff(now, ACCEPTED_RETENTION_DAYS)
        dead_cutoff = _cutoff(now, DEAD_LETTER_RETENTION_DAYS)
        deleted: Dict[str, int] = {}
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            if only_if_due:
                prune_due, current_marker = self._automatic_prune_state(
                    connection,
                    now_epoch,
                )
                marker_unchanged = (
                    type(current_marker) is type(expected_prune_marker)
                    and current_marker == expected_prune_marker
                )
                if not marker_unchanged or not prune_due:
                    connection.rollback()
                    return None
            cursor = connection.execute(
                """
                DELETE FROM notification_outbox
                WHERE status != 'reserved'
                  AND (
                    (status IN ('dead_letter', 'unknown') AND updated_at < ?)
                    OR (status NOT IN ('dead_letter', 'unknown') AND updated_at < ?)
                  )
                """,
                (dead_cutoff, accepted_cutoff),
            )
            deleted["notification_outbox"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM camera_evaluation_events
                WHERE evaluation_id IN (
                    SELECT ce.id FROM camera_evaluations ce
                    WHERE ce.state != 'pending' AND ce.updated_at < ?
                      AND NOT EXISTS (
                        SELECT 1 FROM notification_outbox n
                        WHERE n.camera_evaluation_id = ce.id
                      )
                )
                """,
                (accepted_cutoff,),
            )
            deleted["camera_evaluation_events"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM camera_evaluations
                WHERE state != 'pending' AND updated_at < ?
                  AND NOT EXISTS (
                    SELECT 1 FROM notification_outbox n
                    WHERE n.camera_evaluation_id = camera_evaluations.id
                  )
                """,
                (accepted_cutoff,),
            )
            deleted["camera_evaluations"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM consumer_deliveries
                WHERE (status = 'acknowledged' AND updated_at < ?)
                   OR (status = 'dead_letter' AND updated_at < ?)
                """,
                (accepted_cutoff, dead_cutoff),
            )
            deleted["consumer_deliveries"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM incident_events
                WHERE incident_id IN (
                    SELECT id FROM incidents
                    WHERE state != 'open' AND updated_at < ?
                      AND NOT EXISTS (
                        SELECT 1 FROM notification_outbox n
                        WHERE n.incident_id = incidents.id
                      )
                )
                """,
                (accepted_cutoff,),
            )
            deleted["incident_events"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM incident_decisions
                WHERE incident_id IN (
                    SELECT id FROM incidents
                    WHERE state != 'open' AND updated_at < ?
                      AND NOT EXISTS (
                        SELECT 1 FROM notification_outbox n
                        WHERE n.incident_id = incidents.id
                      )
                )
                """,
                (accepted_cutoff,),
            )
            deleted["incident_decisions"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM incidents
                WHERE state != 'open' AND updated_at < ?
                  AND id NOT IN (
                    SELECT id FROM incidents WHERE state = 'expired_unresolved'
                      AND summary_code = 'access_expired_unresolved'
                    ORDER BY updated_at DESC, id DESC
                    LIMIT MAX(0, COALESCE((SELECT value FROM service_counters WHERE name=?),0)
                               - COALESCE((SELECT value FROM service_counters WHERE name=?),0))
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM notification_outbox n
                    WHERE n.incident_id = incidents.id
                  )
                """,
                (accepted_cutoff, ACCESS_INCIDENTS_EXPIRED, ACCESS_ATTENTION_REVIEWED),
            )
            deleted["incidents"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM events
                WHERE created_at < ?
                  AND NOT EXISTS (
                    SELECT 1 FROM consumer_deliveries d
                    WHERE d.event_id = events.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM incident_events ie
                    WHERE ie.event_id = events.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM camera_evaluation_events ce
                    WHERE ce.event_id = events.id
                  )
                  AND NOT EXISTS (
                    SELECT 1 FROM action_reservations ar
                    WHERE ar.trigger_event_id = events.id
                  )
                """,
                (accepted_cutoff,),
            )
            deleted["events"] = cursor.rowcount
            cursor = connection.execute(
                """
                DELETE FROM producer_inbox
                WHERE (
                    outcome = 'dead_letter' AND received_at < ?
                ) OR (
                    outcome != 'dead_letter' AND received_at < ?
                    AND NOT EXISTS (
                        SELECT 1 FROM events e
                        WHERE e.producer_inbox_id = producer_inbox.id
                    )
                )
                """,
                (dead_cutoff, accepted_cutoff),
            )
            deleted["producer_inbox"] = cursor.rowcount
            self._set_counter(
                connection,
                MAINTENANCE_LAST_PRUNE_EPOCH,
                now_epoch,
            )
            self._increment(connection, "prune_runs")
            connection.commit()
        if checkpoint:
            self._checkpoint_wal()
        if write_status:
            self.write_status_best_effort()
        return deleted

    def _checkpoint_wal(self) -> None:
        with contextlib.closing(self.connect()) as connection:
            connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    def prune(self, *, checkpoint: bool = True) -> Mapping[str, int]:
        result = self._prune(
            now=self._now(),
            checkpoint=checkpoint,
            only_if_due=False,
            write_status=True,
        )
        if result is None:
            raise StateError("prune_state_invalid")
        return result

    def review_access_attention(self) -> Mapping[str, Any]:
        """Acknowledge historical access expiries without erasing evidence."""

        now = self._now()
        now_epoch = int(_parse_now(now).timestamp())
        with contextlib.closing(self.connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            counter_rows = {
                row["name"]: int(row["value"])
                for row in connection.execute(
                    """
                    SELECT name, value FROM service_counters
                    WHERE name IN (?, ?)
                    """,
                    (ACCESS_INCIDENTS_EXPIRED, ACCESS_ATTENTION_REVIEWED),
                )
            }
            expired = max(0, counter_rows.get(ACCESS_INCIDENTS_EXPIRED, 0))
            reviewed = max(0, counter_rows.get(ACCESS_ATTENTION_REVIEWED, 0))
            pending = max(0, expired - reviewed)
            if pending:
                self._set_counter(connection, ACCESS_ATTENTION_REVIEWED, expired)
                self._set_counter(
                    connection,
                    ACCESS_ATTENTION_LAST_REVIEWED_EPOCH,
                    now_epoch,
                )

            durable_failures = connection.execute(
                """
                SELECT
                    EXISTS(
                        SELECT 1 FROM producer_inbox WHERE outcome = 'dead_letter'
                    ) OR EXISTS(
                        SELECT 1 FROM consumer_deliveries WHERE status = 'dead_letter'
                    ) AS present
                """
            ).fetchone()["present"]
            runtime = connection.execute(
                "SELECT health, last_error_code FROM runtime_status WHERE singleton = 1"
            ).fetchone()
            if runtime is None:
                raise ConfigError("runtime_status_missing")
            cleared = bool(
                not durable_failures
                and runtime["health"] == "degraded"
                and runtime["last_error_code"] == "access_expired_unresolved"
            )
            if cleared:
                connection.execute(
                    """
                    UPDATE runtime_status SET
                        health = 'ok', updated_at = ?,
                        last_error_at = NULL, last_error_code = NULL
                    WHERE singleton = 1
                    """,
                    (now,),
                )
            connection.commit()
        self.write_status_best_effort()
        return {
            "reviewed": pending,
            "total_reviewed": expired if pending else reviewed,
            "runtime_health_cleared": cleared,
        }

    def review_delivery_attention(self, outcome: str) -> Mapping[str, Any]:
        """Record operator review of unknown sends without retrying or erasing them."""

        if outcome not in {"received", "not_received", "uncertain"}:
            raise ConfigError("delivery_review_outcome_invalid")
        descriptor = _open_private_regular(self.paths.delivery_lock, os.O_RDONLY)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            now = self._now()
            with contextlib.closing(self.connect()) as connection:
                connection.execute("BEGIN IMMEDIATE")
                reviewed_error_codes = {
                    row["error_code"]
                    for row in connection.execute(
                        """
                        SELECT DISTINCT error_code FROM notification_outbox
                        WHERE status = 'unknown' AND reviewed_at IS NULL
                          AND error_code IS NOT NULL
                        """
                    )
                }
                cursor = connection.execute(
                    """
                    UPDATE notification_outbox
                    SET reviewed_at = ?, review_outcome = ?, updated_at = ?
                    WHERE status = 'unknown' AND reviewed_at IS NULL
                    """,
                    (now, outcome, now),
                )
                reviewed = cursor.rowcount
                pending = connection.execute(
                    """
                    SELECT COUNT(*) FROM notification_outbox
                    WHERE status = 'unknown' AND reviewed_at IS NULL
                    """
                ).fetchone()[0]
                if pending == 0:
                    mode = connection.execute(
                        "SELECT mode FROM runtime_status WHERE singleton = 1"
                    ).fetchone()["mode"]
                    if mode == "shadow":
                        connection.execute(
                            """
                            UPDATE delivery_runtime
                            SET health = 'disabled', updated_at = ?
                            WHERE singleton = 1
                            """,
                            (now,),
                        )
                    elif reviewed_error_codes:
                        placeholders = ",".join("?" for _ in reviewed_error_codes)
                        connection.execute(
                            """
                            UPDATE delivery_runtime SET health = 'ok', updated_at = ?
                            WHERE singleton = 1 AND last_error_code IN ("""
                            + placeholders
                            + ")",
                            (now, *sorted(reviewed_error_codes)),
                        )
                connection.commit()
        finally:
            try:
                fcntl.flock(descriptor, fcntl.LOCK_UN)
            finally:
                os.close(descriptor)
        self.write_status_best_effort()
        return {"reviewed": reviewed, "pending": pending, "outcome": outcome}

    def prune_if_due(self, *, checkpoint: bool = False) -> bool:
        now = self._now()
        now_epoch = int(_parse_now(now).timestamp())
        # Keep the five-second fast path read-only. The write transaction
        # compares this exact marker again so an overlapping worker wins once.
        with contextlib.closing(self.connect(read_only=True)) as connection:
            prune_due, observed_marker = self._automatic_prune_state(
                connection,
                now_epoch,
            )
            if not prune_due:
                return False
        # Run the database-wide check before the daily retention transaction.
        # A failed check leaves the maintenance marker due for the next tick.
        self.check_schema()
        return (
            self._prune(
                now=now,
                checkpoint=checkpoint,
                only_if_due=True,
                write_status=False,
                expected_prune_marker=observed_marker,
            )
            is not None
        )

    def status_snapshot(self) -> Mapping[str, Any]:
        checked_at = self._now()
        with contextlib.closing(self.connect(read_only=True)) as connection:
            runtime = connection.execute(
                "SELECT * FROM runtime_status WHERE singleton = 1"
            ).fetchone()
            if runtime is None:
                raise ConfigError("runtime_status_missing")
            event_count = connection.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            open_count = connection.execute(
                "SELECT COUNT(*) FROM incidents WHERE state = 'open'"
            ).fetchone()[0]
            pending_count = connection.execute(
                "SELECT COUNT(*) FROM consumer_deliveries WHERE status = 'pending'"
            ).fetchone()[0]
            leased_count = connection.execute(
                "SELECT COUNT(*) FROM consumer_deliveries WHERE status = 'leased'"
            ).fetchone()[0]
            dead_count = connection.execute(
                """
                SELECT
                    (SELECT COUNT(*) FROM producer_inbox WHERE outcome = 'dead_letter') +
                    (SELECT COUNT(*) FROM consumer_deliveries WHERE status = 'dead_letter') +
                    (SELECT COUNT(*) FROM notification_outbox WHERE status = 'dead_letter')
                """
            ).fetchone()[0]
            delivery_runtime = connection.execute(
                "SELECT * FROM delivery_runtime WHERE singleton = 1"
            ).fetchone()
            if delivery_runtime is None:
                raise ConfigError("delivery_runtime_missing")
            camera_runtime = connection.execute(
                "SELECT * FROM camera_runtime WHERE singleton = 1"
            ).fetchone()
            if camera_runtime is None:
                raise ConfigError("camera_runtime_missing")
            outbox_counts = {
                status: count
                for status, count in connection.execute(
                    "SELECT status, COUNT(*) FROM notification_outbox GROUP BY status"
                ).fetchall()
            }
            delivery_attention = connection.execute(
                """
                SELECT COUNT(*) AS pending, MAX(updated_at) AS latest_at
                FROM notification_outbox
                WHERE status = 'unknown' AND reviewed_at IS NULL
                """
            ).fetchone()
            latest_delivery_review = connection.execute(
                """
                SELECT reviewed_at, review_outcome
                FROM notification_outbox
                WHERE status = 'unknown' AND reviewed_at IS NOT NULL
                ORDER BY reviewed_at DESC, id DESC LIMIT 1
                """
            ).fetchone()
            camera_counts = {
                state: count
                for state, count in connection.execute(
                    "SELECT state, COUNT(*) FROM camera_evaluations GROUP BY state"
                ).fetchall()
            }
            action_counts = {
                status: count
                for status, count in connection.execute(
                    "SELECT status, COUNT(*) FROM action_reservations GROUP BY status"
                ).fetchall()
            }
            feeding_schedule_counts = {
                status: count
                for status, count in connection.execute(
                    """
                    SELECT status, COUNT(*) FROM action_reservations
                    WHERE target_alias = 'feeding_schedule'
                    GROUP BY status
                    """
                ).fetchall()
            }
            action_outcomes = {
                outcome: count
                for outcome, count in connection.execute(
                    "SELECT outcome, COUNT(*) FROM action_outcomes GROUP BY outcome"
                ).fetchall()
            }
            latest_action = connection.execute(
                """
                SELECT site, target_alias, action, status, completed_at, reason_code
                FROM action_reservations
                ORDER BY id DESC LIMIT 1
                """
            ).fetchone()
            consumer_rows = connection.execute(
                """
                SELECT c.name,
                       SUM(CASE WHEN d.status = 'pending' THEN 1 ELSE 0 END) AS pending,
                       SUM(CASE WHEN d.status = 'leased' THEN 1 ELSE 0 END) AS leased,
                       SUM(CASE WHEN d.status = 'dead_letter' THEN 1 ELSE 0 END) AS dead_letter,
                       MIN(CASE WHEN d.status IN ('pending', 'leased') THEN d.created_at END)
                           AS oldest_unfinished_at
                FROM consumers c
                LEFT JOIN consumer_deliveries d ON d.consumer_name = c.name
                WHERE c.enabled = 1
                GROUP BY c.name
                ORDER BY c.name
                """
            ).fetchall()
            sources: Dict[str, Any] = {}
            for row in connection.execute(
                """
                SELECT source, last_observed_at, last_ingested_at,
                       accepted_count, duplicate_count, error_count,
                       health, consecutive_failures, last_error_code
                FROM producer_state ORDER BY source
                """
            ):
                queued = sum(
                    1
                    for path in self.paths.source_spool(row["source"]).glob("*.ready")
                    if READY_NAME_RE.fullmatch(path.name)
                )
                sources[row["source"]] = {
                    "last_observed_at": row["last_observed_at"],
                    "last_ingested_at": row["last_ingested_at"],
                    "accepted": row["accepted_count"],
                    "duplicates": row["duplicate_count"],
                    "errors": row["error_count"],
                    "health": row["health"],
                    "consecutive_failures": row["consecutive_failures"],
                    "last_error_code": row["last_error_code"],
                    "queued": queued,
                }
            counters = {
                row["name"]: row["value"]
                for row in connection.execute(
                    """
                    SELECT name, value FROM service_counters
                    WHERE name != ? ORDER BY name
                    """,
                    (MAINTENANCE_LAST_PRUNE_EPOCH,),
                )
            }
            reviewed_epoch = counters.pop(
                ACCESS_ATTENTION_LAST_REVIEWED_EPOCH, None
            )
            expired_attention = max(0, counters.get(ACCESS_INCIDENTS_EXPIRED, 0))
            reviewed_attention = max(
                0, counters.get(ACCESS_ATTENTION_REVIEWED, 0)
            )
            pending_attention = max(0, expired_attention - reviewed_attention)
            attention_details = [dict(row) for row in connection.execute(
                """SELECT incident_uid, site, updated_at FROM incidents
                   WHERE state = 'expired_unresolved' AND summary_code = 'access_expired_unresolved'
                   ORDER BY updated_at DESC, id DESC LIMIT ?""", (min(20, pending_attention),)
            )]
            latest_attention = connection.execute(
                """
                SELECT MAX(updated_at) AS updated_at FROM incidents
                WHERE state = 'expired_unresolved'
                  AND summary_code = 'access_expired_unresolved'
                """
            ).fetchone()["updated_at"]
            last_reviewed_at = None
            if isinstance(reviewed_epoch, int) and reviewed_epoch >= 0:
                last_reviewed_at = _format_timestamp(
                    dt.datetime.fromtimestamp(reviewed_epoch, tz=dt.timezone.utc)
                )
            ring_publisher = _ring_producer_status(self.paths)
            sources["ring"]["publisher"] = ring_publisher
            if ring_publisher["health"] == "degraded":
                sources["ring"]["health"] = "degraded"
            whisker_observer = _whisker_adapter_status(self.paths, checked_at)
            sources["whisker"]["observer"] = whisker_observer
            if whisker_observer["health"] == "degraded":
                sources["whisker"]["health"] = "degraded"
            presence_freshness = _presence_freshness(self.paths, checked_at)
            sources["presence"]["freshness"] = presence_freshness
            if presence_freshness["health"] == "degraded":
                sources["presence"]["health"] = "degraded"
            delivery_health = (
                "degraded"
                if delivery_attention["pending"] > 0
                else delivery_runtime["health"]
            )
            component_health = {
                "bus": runtime["health"],
                "camera": camera_runtime["health"],
                "delivery": delivery_health,
                **{
                    f"source_{source}": detail["health"]
                    for source, detail in sources.items()
                },
            }
            degraded_components = [
                component
                for component, health in component_health.items()
                if health == "degraded"
            ]
            camera_degradation_active = camera_runtime["health"] == "degraded"
            camera_recovered_at = None
            if (
                isinstance(camera_runtime["last_error_at"], str)
                and isinstance(camera_runtime["last_success_at"], str)
                and camera_runtime["last_success_at"]
                > camera_runtime["last_error_at"]
            ):
                camera_recovered_at = camera_runtime["last_success_at"]
            return {
                "schema_version": STATUS_SCHEMA_VERSION,
                "mode": runtime["mode"],
                "health": "degraded" if degraded_components else runtime["health"],
                "bus_health": runtime["health"],
                "checked_at": checked_at,
                "degraded_components": degraded_components,
                "started_at": runtime["started_at"],
                "updated_at": runtime["updated_at"],
                "last_ingest_at": runtime["last_ingest_at"],
                "last_accepted_at": runtime["last_accepted_at"],
                "last_error_at": runtime["last_error_at"],
                "last_error_code": runtime["last_error_code"],
                "delivery": {
                    "health": delivery_health,
                    "policy": delivery_policy_projection(self.paths),
                    "counts": {
                        status: outbox_counts.get(status, 0)
                        for status in (
                            "reserved",
                            "sent",
                            "burned",
                            "unknown",
                            "dead_letter",
                        )
                    },
                    "last_attempt_at": delivery_runtime["last_attempt_at"],
                    "last_success_at": delivery_runtime["last_success_at"],
                    "last_error_at": delivery_runtime["last_error_at"],
                    "last_error_code": delivery_runtime["last_error_code"],
                    "attention": {
                        "required": delivery_attention["pending"] > 0,
                        "unknown_unreviewed": delivery_attention["pending"],
                        "latest_at": delivery_attention["latest_at"],
                        "last_reviewed_at": (
                            latest_delivery_review["reviewed_at"]
                            if latest_delivery_review is not None
                            else None
                        ),
                        "last_review_outcome": (
                            latest_delivery_review["review_outcome"]
                            if latest_delivery_review is not None
                            else None
                        ),
                    },
                },
                "camera": {
                    "last_30_days": _camera_history(connection, checked_at),
                    "health": camera_runtime["health"],
                    "degradation": {
                        "active": camera_degradation_active,
                        "error_at": (
                            camera_runtime["last_error_at"]
                            if camera_degradation_active
                            else None
                        ),
                        "error_code": (
                            camera_runtime["last_error_code"]
                            if camera_degradation_active
                            else None
                        ),
                        "recovered_at": camera_recovered_at,
                    },
                    "counts": {
                        state: camera_counts.get(state, 0)
                        for state in ("pending", "complete", "failed")
                    },
                    "last_attempt_at": camera_runtime["last_attempt_at"],
                    "last_success_at": camera_runtime["last_success_at"],
                    "last_error_at": camera_runtime["last_error_at"],
                    "last_error_code": camera_runtime["last_error_code"],
                },
                "actions": {
                    "counts": {
                        state: action_counts.get(state, 0)
                        for state in (
                            "pending",
                            "claimed",
                            "complete",
                            "cancelled",
                            "outcome_unknown",
                        )
                    },
                    "feeding_schedule_counts": {
                        state: feeding_schedule_counts.get(state, 0)
                        for state in (
                            "pending",
                            "claimed",
                            "complete",
                            "cancelled",
                            "outcome_unknown",
                        )
                    },
                    "outcomes": {
                        outcome: action_outcomes.get(outcome, 0)
                        for outcome in (
                            "state_confirmed",
                            "failed",
                            "cancelled",
                            "outcome_unknown",
                        )
                    },
                    "latest": dict(latest_action) if latest_action is not None else None,
                },
                "attention": {
                    "required": (
                        pending_attention > 0 or delivery_attention["pending"] > 0
                    ),
                    "expired_unresolved": expired_attention,
                    "pending_incidents": attention_details,
                    "pending_without_displayed_detail": pending_attention - len(attention_details),
                    "reviewed": min(reviewed_attention, expired_attention),
                    "pending": pending_attention,
                    "latest_at": latest_attention,
                    "last_reviewed_at": last_reviewed_at,
                    "delivery_unknown_unreviewed": delivery_attention["pending"],
                },
                "counts": {
                    "events": event_count,
                    "open_incidents": open_count,
                    "pending_deliveries": pending_count,
                    "leased_deliveries": leased_count,
                    "dead_letters": dead_count,
                    "spool_ready": sum(
                        source["queued"] for source in sources.values()
                    ),
                },
                "sources": sources,
                "consumers": {
                    row["name"]: {
                        "pending": row["pending"],
                        "leased": row["leased"],
                        "dead_letter": row["dead_letter"],
                        "oldest_unfinished_at": row["oldest_unfinished_at"],
                    }
                    for row in consumer_rows
                },
                "retention_days": {
                    "accepted": ACCEPTED_RETENTION_DAYS,
                    "dead_letter": DEAD_LETTER_RETENTION_DAYS,
                },
                "database_bytes": self.paths.database.stat().st_size,
                "counters": counters,
            }

    def write_status_best_effort(self) -> bool:
        try:
            value = self.status_snapshot()
            encoded = (
                json.dumps(value, sort_keys=True, separators=(",", ":")).encode(
                    "utf-8"
                )
                + b"\n"
            )
            _atomic_write(self.paths.status, encoded)
            return True
        except (HomeEventError, OSError, sqlite3.Error):
            return False

    def recent(
        self,
        *,
        since: str,
        limit: int,
        site: Optional[str] = None,
        event_type: Optional[str] = None,
    ) -> Mapping[str, Any]:
        clauses = ["occurred_at >= ?"]
        parameters: list[Any] = [since]
        if site is not None:
            clauses.append("site = ?")
            parameters.append(site)
        if event_type is not None:
            clauses.append("event_type = ?")
            parameters.append(event_type)
        parameters.append(limit)
        query = """
            SELECT event_uid, source, event_type, site, entity_kind, entity_alias,
                   occurred_at, observed_at, time_precision, attributes_json
            FROM events
            WHERE {where}
            ORDER BY occurred_at DESC, id DESC
            LIMIT ?
        """.format(where=" AND ".join(clauses))
        with contextlib.closing(self.connect(read_only=True)) as connection:
            rows = connection.execute(query, parameters).fetchall()
        events = []
        for row in rows:
            events.append(
                {
                    "event_uid": row["event_uid"],
                    "source": row["source"],
                    "event_type": row["event_type"],
                    "site": row["site"],
                    "entity_kind": row["entity_kind"],
                    "entity_alias": row["entity_alias"],
                    "occurred_at": row["occurred_at"],
                    "observed_at": row["observed_at"],
                    "time_precision": row["time_precision"],
                    "attributes": json.loads(row["attributes_json"]),
                }
            )
        return {"schema_version": 1, "events": events}

    def incidents(
        self,
        *,
        since: str,
        state: str,
        site: Optional[str] = None,
    ) -> Mapping[str, Any]:
        clauses = ["i.updated_at >= ?"]
        parameters: list[Any] = [since]
        if state != "all":
            clauses.append("i.state = ?")
            parameters.append(state)
        if site is not None:
            clauses.append("i.site = ?")
            parameters.append(site)
        with contextlib.closing(self.connect(read_only=True)) as connection:
            rows = connection.execute(
                """
                SELECT i.incident_uid, i.site, i.state, i.category,
                       i.summary_code, i.opened_at, i.updated_at, i.resolved_at,
                       COUNT(ie.event_id) AS event_count
                FROM incidents i
                LEFT JOIN incident_events ie ON ie.incident_id = i.id
                WHERE {where}
                GROUP BY i.id
                ORDER BY i.updated_at DESC, i.id DESC
                LIMIT {limit}
                """.format(where=" AND ".join(clauses), limit=MAX_QUERY_LIMIT),
                parameters,
            ).fetchall()
        return {
            "schema_version": 1,
            "incidents": [dict(row) for row in rows],
        }

    def explain(self, incident_uid: str) -> Mapping[str, Any]:
        if not INCIDENT_UID_RE.fullmatch(incident_uid):
            raise PayloadError("invalid_incident_uid")
        with contextlib.closing(self.connect(read_only=True)) as connection:
            incident = connection.execute(
                """
                SELECT incident_uid, site, state, category, summary_code,
                       opened_at, updated_at, resolved_at
                FROM incidents WHERE incident_uid = ?
                """,
                (incident_uid,),
            ).fetchone()
            if incident is None:
                raise StateError("incident_not_found")
            rows = connection.execute(
                """
                SELECT e.event_uid, e.source, e.event_type, e.site,
                       e.entity_kind, e.entity_alias, e.occurred_at,
                       e.observed_at, e.time_precision, e.attributes_json,
                       ie.relation
                FROM incident_events ie
                JOIN events e ON e.id = ie.event_id
                JOIN incidents i ON i.id = ie.incident_id
                WHERE i.incident_uid = ?
                ORDER BY e.occurred_at, e.id
                """,
                (incident_uid,),
            ).fetchall()
            decision_rows = connection.execute(
                """
                SELECT status, reason_code, created_at
                FROM incident_decisions d
                JOIN incidents i ON i.id = d.incident_id
                WHERE i.incident_uid = ?
                ORDER BY d.created_at, d.id
                """,
                (incident_uid,),
            ).fetchall()
            delivery = [dict(row) for row in connection.execute(
                """SELECT n.status, n.attempt_count, n.last_attempt_at, n.sent_at,
                          n.error_code, n.camera_result, n.reviewed_at, n.review_outcome
                   FROM notification_outbox n JOIN incidents i ON i.id = n.incident_id
                   WHERE i.incident_uid = ? ORDER BY n.id DESC LIMIT 20""", (incident_uid,)
            )]
            camera = []
            for row in connection.execute(
                """SELECT DISTINCT ce.id, ce.state, ce.trigger_at, ce.completed_at,
                          ce.snapshot_30_result, ce.snapshot_60_result, ce.result, ce.error_code
                   FROM camera_evaluations ce
                   JOIN camera_evaluation_events link ON link.evaluation_id = ce.id
                   JOIN incident_events ie ON ie.event_id = link.event_id
                   JOIN incidents i ON i.id = ie.incident_id
                   WHERE i.incident_uid = ? ORDER BY ce.id DESC LIMIT 20""", (incident_uid,)
            ):
                evaluation = dict(row)
                evaluation["checks"] = camera_checks(connection, evaluation.pop("id"))
                camera.append(evaluation)
        events = []
        for row in rows:
            item = dict(row)
            item["attributes"] = json.loads(item.pop("attributes_json"))
            events.append(item)
        return {
            "schema_version": 1,
            "incident": dict(incident),
            "delivery": delivery,
            "camera": camera,
            "events": events,
            "decisions": [dict(row) for row in decision_rows],
        }


def camera_checks(connection: sqlite3.Connection, evaluation_id: int) -> list[dict]:
    # Optional, backwards-compatible diagnostics. Old v8 evaluations have no
    # per-target records. Reading status or explaining them never creates data.
    if not connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='camera_checks'"
    ).fetchone():
        return []
    return [dict(row) for row in connection.execute(
        """SELECT offset_seconds, provider, camera, result, error_code
           FROM camera_checks WHERE evaluation_id = ?
           ORDER BY offset_seconds, provider, camera LIMIT 12""", (evaluation_id,)
    )]


def _camera_history(connection: sqlite3.Connection, now: str) -> dict:
    cutoff = _format_timestamp(_parse_now(now) - dt.timedelta(days=30))
    counts = dict(connection.execute(
        """SELECT CASE WHEN error_code = 'presence_not_vacant' THEN 'cancelled'
                       WHEN error_code = 'mode_rollback' THEN 'rolled_back'
                       ELSE result END AS outcome, COUNT(*)
           FROM camera_evaluations WHERE completed_at >= ? AND result IS NOT NULL
           GROUP BY outcome""", (cutoff,)
    ))
    history = {
        "outcomes": counts,
        "last_conclusive_at": connection.execute(
            """SELECT MAX(completed_at) FROM camera_evaluations
               WHERE result IN ('person_visible','no_person_visible')"""
        ).fetchone()[0],
        "evaluation_errors": dict(connection.execute(
            """SELECT error_code, COUNT(*) FROM camera_evaluations
               WHERE completed_at >= ? AND error_code IS NOT NULL
                 AND error_code NOT IN ('presence_not_vacant', 'mode_rollback')
               GROUP BY error_code ORDER BY COUNT(*) DESC, error_code LIMIT 20""", (cutoff,)
        )),
        "checks": [],
    }
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='camera_checks'"
    ).fetchone():
        history["checks"] = [dict(row) for row in connection.execute(
            """SELECT c.provider, c.result, c.error_code, COUNT(*) AS count
               FROM camera_checks c JOIN camera_evaluations e ON e.id = c.evaluation_id
               WHERE e.completed_at >= ?
               GROUP BY c.provider, c.result, c.error_code ORDER BY 1, 2, 3""", (cutoff,)
        )]
    return history


def _receipt_uid(secret: bytes, source: str, filename: str) -> str:
    return "rcp_" + _opaque_hmac(secret, "spool-receipt", source + "\0" + filename)[:32]


def _read_spool(path: Path) -> bytes:
    try:
        return _read_private_bytes(path, MAX_SPOOL_BYTES)
    except ConfigError as exc:
        raise PayloadError("invalid_spool_file") from exc


def ingest_once(
    root: Path,
    *,
    limit: int = 100,
    clock: Callable[[], str] = utc_now,
) -> IngestResult:
    if limit < 1 or limit > 1000:
        raise PayloadError("invalid_ingest_limit")
    paths = validate_runtime(root)
    store = EventStore(paths, clock=clock)
    lock_descriptor = _open_private_regular(paths.ingest_lock, os.O_RDWR)
    try:
        try:
            fcntl.flock(lock_descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise StateError("ingester_busy") from exc
        candidates = []
        for source in SOURCES:
            for path in paths.source_spool(source).glob("*.ready"):
                try:
                    queued_at = path.lstat().st_mtime_ns
                except OSError:
                    continue
                candidates.append((queued_at, source, path))
        candidates.sort(key=lambda item: (item[0], item[2].name, item[1]))
        store.check_schema(integrity=False, version_only=not candidates)
        if candidates:
            secret = _load_secret(paths)
        result = IngestResult()
        for _queued_at, source, path in candidates[:limit]:
            receipt = _receipt_uid(secret, source, path.name)
            try:
                if not READY_NAME_RE.fullmatch(path.name):
                    raise PayloadError("invalid_spool_name")
                parsed = _decode_json(
                    _read_spool(path),
                    max_bytes=MAX_SPOOL_BYTES,
                    code="spool_too_large",
                )
                event = validate_spool_record(parsed, secret)
                outcome = store.ingest_event(receipt, source, event)
            except PayloadError as exc:
                outcome = store._record_dead_letter(
                    receipt,
                    source,
                    exc.code,
                    store._now(),
                )
            cleanup_pending = False
            try:
                _durable_unlink(path)
            except StateError:
                cleanup_pending = True
            result = result.incremented(outcome, cleanup_pending)
        store.prune_if_due(checkpoint=False)
        # The ingester owns the idle heartbeat. Interactive status is always live.
        try:
            age = time.time() - paths.status.lstat().st_mtime
        except OSError:
            age = 30
        if candidates or not 0 <= age < 30:
            store.write_status_best_effort()
        return result
    finally:
        try:
            fcntl.flock(lock_descriptor, fcntl.LOCK_UN)
        finally:
            os.close(lock_descriptor)


def _parse_duration(value: str, *, clock: Callable[[], str] = utc_now) -> str:
    match = DURATION_RE.fullmatch(value)
    if match is None:
        raise PayloadError("invalid_since")
    amount = int(match.group(1))
    unit = match.group(2)
    if unit == "m":
        delta = dt.timedelta(minutes=amount)
    elif unit == "h":
        delta = dt.timedelta(hours=amount)
    else:
        delta = dt.timedelta(days=amount)
    if delta > dt.timedelta(days=90):
        raise PayloadError("invalid_since")
    return _format_timestamp(_parse_now(clock()) - delta)


def _json_output(value: Mapping[str, Any], *, stream: Any = sys.stdout) -> None:
    stream.write(json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="interface", required=True)

    operator = modes.add_parser("operator", help="operator-only commands")
    operator.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    operator_commands = operator.add_subparsers(dest="command", required=True)
    operator_commands.add_parser("init")
    operator_commands.add_parser("check-config")
    enqueue = operator_commands.add_parser("enqueue")
    enqueue.add_argument("--source", required=True, choices=SOURCES)
    ingest = operator_commands.add_parser("ingest-once")
    ingest.add_argument("--limit", type=int, default=100)
    operator_commands.add_parser("status")
    operator_commands.add_parser("prune")
    operator_commands.add_parser("review-access-attention")
    review_delivery = operator_commands.add_parser("review-delivery-attention")
    review_delivery.add_argument(
        "--outcome",
        required=True,
        choices=("received", "not_received", "uncertain"),
    )
    retry_dead_letter = operator_commands.add_parser("retry-consumer-dead-letter")
    retry_dead_letter.add_argument("--consumer", required=True)
    retry_dead_letter.add_argument("--delivery-id", required=True, type=int)
    operator_commands.add_parser("install-delivery-policy")
    set_mode = operator_commands.add_parser("set-mode")
    set_mode.add_argument("mode", choices=sorted(RUNTIME_MODES))

    agent = modes.add_parser("agent", help="read-only agent commands")
    agent_commands = agent.add_subparsers(dest="command", required=True)
    status = agent_commands.add_parser("status")
    status.add_argument("--json", action="store_true")
    recent = agent_commands.add_parser("recent")
    recent.add_argument("--site", choices=SITES)
    recent.add_argument("--since", default="24h")
    recent.add_argument("--limit", type=int, default=20)
    recent.add_argument("--type", dest="event_type")
    recent.add_argument("--json", action="store_true")
    incidents = agent_commands.add_parser("incidents")
    incidents.add_argument("--site", choices=SITES)
    incidents.add_argument("--state", choices=("open", "resolved", "expired_unresolved", "all"), default="open")
    incidents.add_argument("--since", default="24h")
    incidents.add_argument("--json", action="store_true")
    explain = agent_commands.add_parser("explain")
    explain.add_argument("incident_uid")
    explain.add_argument("--json", action="store_true")
    return parser


def run_operator(args: argparse.Namespace) -> Mapping[str, Any]:
    root = args.root.expanduser()
    _assert_absolute_root(root)
    if args.command == "init":
        store = initialize_runtime(root)
        return {"ok": True, "status": store.status_snapshot()}
    if args.command == "check-config":
        paths = validate_runtime(root, require_status=True)
        store = EventStore(paths)
        store.check_schema()
        return {
            "ok": True,
            "schema_version": SCHEMA_VERSION,
            "mode": store.runtime_mode(),
            "delivery_policy": delivery_policy_projection(paths),
        }
    if args.command == "ingest-once":
        result = ingest_once(root, limit=args.limit)
        return {"ok": True, **dataclasses.asdict(result)}
    if args.command == "enqueue":
        data = sys.stdin.buffer.read(MAX_STDIN_BYTES + 1)
        event = enqueue_event(root, args.source, data)
        return {"ok": True, "status": "enqueued", "event_uid": event.event_uid}
    paths = validate_runtime(root)
    store = EventStore(paths)
    store.check_schema()
    if args.command == "install-delivery-policy":
        if store.runtime_mode() != "shadow":
            raise ConfigError("delivery_policy_mode_locked")
        data = sys.stdin.buffer.read(MAX_DELIVERY_POLICY_BYTES + 1)
        policy = install_delivery_policy(paths, data)
        return {
            "ok": True,
            "configured": True,
            "active": policy["active"],
            "recipient_scope": "owner_only",
        }
    if args.command == "set-mode":
        return {"ok": True, **store.set_runtime_mode(args.mode)}
    if args.command == "status":
        return store.status_snapshot()
    if args.command == "prune":
        return {"ok": True, "deleted": store.prune()}
    if args.command == "review-access-attention":
        return {"ok": True, **store.review_access_attention()}
    if args.command == "review-delivery-attention":
        return {"ok": True, **store.review_delivery_attention(args.outcome)}
    if args.command == "retry-consumer-dead-letter":
        return {
            "ok": True,
            **store.retry_consumer_dead_letter(args.consumer, args.delivery_id),
        }
    raise StateError("unknown_command")


def run_agent(args: argparse.Namespace) -> Mapping[str, Any]:
    # The agent interface intentionally has no root override.  It can read only
    # the fixed production database and cannot inspect an arbitrary SQLite file.
    paths = validate_runtime(DEFAULT_ROOT)
    store = EventStore(paths)
    store.check_schema()
    if args.command == "status":
        return store.status_snapshot()
    if args.command == "recent":
        if args.limit < 1 or args.limit > MAX_QUERY_LIMIT:
            raise PayloadError("invalid_limit")
        if args.event_type is not None and args.event_type not in {
            event_type
            for rules in EVENT_RULES.values()
            for event_type in rules
        }:
            raise PayloadError("invalid_event_type")
        return store.recent(
            since=_parse_duration(args.since),
            limit=args.limit,
            site=args.site,
            event_type=args.event_type,
        )
    if args.command == "incidents":
        return store.incidents(
            since=_parse_duration(args.since),
            state=args.state,
            site=args.site,
        )
    if args.command == "explain":
        return store.explain(args.incident_uid)
    raise StateError("unknown_command")


def main(argv: Optional[Sequence[str]] = None) -> int:
    os.umask(0o077)
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
        value = run_operator(args) if args.interface == "operator" else run_agent(args)
        _json_output(value)
        return 0
    except HomeEventError as exc:
        _json_output({"ok": False, "error": exc.code}, stream=sys.stderr)
        return 2
    except (OSError, sqlite3.Error):
        _json_output({"ok": False, "error": "internal_error"}, stream=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
