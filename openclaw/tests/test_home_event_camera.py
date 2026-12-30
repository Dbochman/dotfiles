#!/usr/bin/env python3
"""Crash safety and privacy tests for bounded event-bus camera evidence."""

from __future__ import annotations

import fcntl
import importlib.util
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_DIR = REPO_ROOT / "openclaw" / "bin"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bus = load_module("home_event_bus", BIN_DIR / "home_event_bus.py")
camera = load_module("home_event_camera", BIN_DIR / "home-event-camera.py")


class FakeCommands:
    def __init__(
        self,
        decisions: list[camera.VisionDecision] | None = None,
        failures: set[tuple[str, str, str]] | None = None,
    ):
        self.decisions = list(decisions or [])
        self.failures = set(failures or set())
        self.captures: list[tuple[str, str, str]] = []

    def capture(
        self,
        provider: str,
        site: str,
        alias: str,
        path: Path,
    ) -> None:
        self.captures.append((provider, site, alias))
        if (provider, site, alias) in self.failures:
            raise camera.CameraError(provider + "_capture_command_failed")
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            os.write(descriptor, b"\xff\xd8\xfffixture\xff\xd9")
        finally:
            os.close(descriptor)

    def analyze(self, _path: Path) -> camera.VisionDecision:
        return self.decisions.pop(0)


class HomeEventCameraTests(unittest.TestCase):
    def test_mixed_failures_preserve_provider_and_stage(self):
        self.assertEqual(
            camera.combine_target_errors([
                "ring_capture_command_failed",
                "nest_analysis_command_failed_timeout",
            ]),
            "ring_capture_failed__nest_analysis_timeout",
        )
        self.assertEqual(
            camera.combine_target_errors([
                "ring_analysis_command_failed_timeout",
                "nest_analysis_command_failed_timeout",
            ]),
            "ring_analysis_timeout__nest_analysis_timeout",
        )
        self.assertIsNone(camera.combine_target_errors([]))
        self.assertEqual(
            camera.combine_target_errors(["ring_capture_command_failed"] * 2),
            "ring_capture_command_failed",
        )

    def test_multi_camera_diagnostics_remain_bounded_and_sanitized(self):
        code = camera.combine_target_errors([
            "ring_capture_command_failed",
            "ring_analysis_command_failed_timeout",
            "nest_private_provider_detail",
        ])
        self.assertEqual(code, "ring_multiple_failures__nest_failed")
        self.assertRegex(code, camera.SAFE_CODE_RE)
        self.assertLessEqual(len(code), 64)

    def test_inference_environment_prefers_approved_node24(self):
        environment = camera.CameraCommands._environment()
        self.assertEqual(environment["NODE_OPTIONS"], "--use-openssl-ca")
        self.assertEqual(environment["SSL_CERT_FILE"], "/opt/homebrew/etc/ca-certificates/cert.pem")
        self.assertEqual(environment["CURL_CA_BUNDLE"], environment["SSL_CERT_FILE"])
        self.assertNotIn("NODE_EXTRA_CA_CERTS", environment)
        self.assertEqual(
            camera.CameraCommands._environment()["PATH"].split(":", 1)[0],
            "/Users/dbochman/.local/share/openclaw/runtimes/node-v24.24.0-darwin-arm64/bin",
        )

    NOW = "2026-07-12T15:00:00Z"

    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "home-events"
        self.presence = Path(self.temporary.name) / "presence-state.json"
        self.clock = lambda: self.NOW
        self.store = bus.initialize_runtime(self.root, clock=self.clock)
        self.paths = bus.RuntimePaths(self.root)
        policy = {
            "schema_version": 3,
            "active": True,
            "sites": ["cabin", "crosstown"],
            "incident_classes": [
                "person_activity",
                "access_activity",
                "person_and_access",
            ],
            "recipient_routes": ["dylan"],
            "arrival_grace_seconds": 900,
            "cooldown_seconds": 3600,
            "reservation_ttl_seconds": 300,
            "unresolved_access_escalation_seconds": 1800,
            "camera_enabled": True,
            "camera_bindings": {
                "nest": {
                    "cabin": "Kitchen",
                    "crosstown": "Living Room Wired",
                },
                "ring": {
                    "cabin": ["driveway", "front_door"],
                    "crosstown": ["front_door"],
                },
            },
            "camera_snapshot_offsets_seconds": [30, 60],
            "camera_result_mode": "structured_text",
        }
        bus.install_delivery_policy(
            self.paths, json.dumps(policy).encode("utf-8")
        )
        self.store.set_runtime_mode("limited_delivery")
        self.write_presence("confirmed_vacant", "occupied")

    def write_presence(
        self,
        cabin: str,
        crosstown: str,
        *,
        fresh: bool = True,
    ) -> None:
        self.presence.write_text(
            json.dumps(
                {
                    "timestamp": self.NOW,
                    "cabin": {"occupancy": cabin, "fresh": fresh},
                    "crosstown": {"occupancy": crosstown, "fresh": fresh},
                }
            ),
            encoding="utf-8",
        )
        self.presence.chmod(0o600)
        for site in ("cabin", "crosstown"):
            scan = self.presence.parent / f"{site}-scan.json"
            scan.write_text(json.dumps({
                "timestamp": self.NOW, "location": site,
                "presence": {name: {"present": False} for name in ("Dylan", "Julia")},
            }))
            scan.chmod(0o600)

    def worker(self, commands: FakeCommands) -> camera.CameraWorker:
        return camera.CameraWorker(
            self.root,
            presence_state=self.presence,
            clock=self.clock,
            commands=commands,
        )

    def insert_evaluation(
        self,
        *,
        first: str = "pending",
        second: str = "pending",
    ) -> int:
        with closing(self.store.connect()) as connection:
            row_id = connection.execute(
                """
                INSERT INTO camera_evaluations(
                    evaluation_uid, site, camera_alias, state, trigger_at,
                    due_30_at, due_60_at, snapshot_30_result,
                    snapshot_60_result, created_at, updated_at
                ) VALUES (?, 'cabin', 'Kitchen', 'pending', ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "cam_" + ("a" * 32),
                    "2026-07-12T14:59:00Z",
                    "2026-07-12T14:59:30Z",
                    "2026-07-12T15:00:00Z",
                    first,
                    second,
                    self.NOW,
                    self.NOW,
                ),
            ).lastrowid
            connection.commit()
        return int(row_id)

    def row(self, row_id: int) -> sqlite3.Row:
        with closing(self.store.connect(read_only=True)) as connection:
            return connection.execute(
                "SELECT * FROM camera_evaluations WHERE id = ?", (row_id,)
            ).fetchone()

    def attach_ring_event(self, evaluation_id: int, alias: str) -> None:
        payload = {
            "schema_version": 1,
            "source_event_id": "private-device:private-event-" + alias,
            "event_type": "entry.person_detected",
            "site": "cabin",
            "entity_kind": "doorbell",
            "entity_alias": alias,
            "occurred_at": self.NOW,
            "observed_at": self.NOW,
            "time_precision": "source",
            "attributes": {"classification": "person"},
        }
        bus.enqueue_event(
            self.root,
            "ring",
            json.dumps(payload).encode("utf-8"),
            clock=self.clock,
        )
        bus.ingest_once(self.root, clock=self.clock)
        with closing(self.store.connect()) as connection:
            event_id = connection.execute(
                "SELECT id FROM events ORDER BY id DESC LIMIT 1"
            ).fetchone()["id"]
            connection.execute(
                """
                INSERT INTO camera_evaluation_events(
                    evaluation_id, event_id, relation, created_at
                ) VALUES (?, ?, 'trigger', ?)
                """,
                (evaluation_id, event_id, self.NOW),
            )
            connection.commit()

    def test_two_slots_reduce_to_structured_result_and_delete_images(self) -> None:
        row_id = self.insert_evaluation()
        commands = FakeCommands(
            [
                camera.VisionDecision(False, "high"),
                camera.VisionDecision(False, "high"),
                camera.VisionDecision(True, "medium"),
                camera.VisionDecision(False, "high"),
            ]
        )
        worker = self.worker(commands)

        self.NOW = "2026-07-12T14:59:30Z"
        worker.sleep = lambda delay: setattr(self, "NOW", "2026-07-12T15:00:00Z")
        with mock.patch.object(commands, "analyze", wraps=commands.analyze) as analyze:
            def check_order(path):
                self.assertEqual(len(commands.captures), 4)
                return commands.decisions.pop(0)
            analyze.side_effect = check_order
            self.assertEqual(worker.run_once()["outcome"], "person_visible")
        row = self.row(row_id)
        self.assertEqual(row["state"], "complete")
        self.assertEqual(row["result"], "person_visible")
        self.assertEqual(
            commands.captures,
            [
                ("ring", "cabin", "front_door"),
                ("nest", "cabin", "Kitchen"),
                ("ring", "cabin", "front_door"),
                ("nest", "cabin", "Kitchen"),
            ],
        )
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])
        self.assertEqual(self.store.status_snapshot()["camera"]["health"], "ok")

    def test_ring_trigger_selects_its_exact_alias_plus_nest(self) -> None:
        row_id = self.insert_evaluation(first="clear")
        self.attach_ring_event(row_id, "driveway")
        commands = FakeCommands(
            [
                camera.VisionDecision(False, "high"),
                camera.VisionDecision(False, "high"),
            ]
        )

        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "no_person_visible")
        self.assertEqual(
            commands.captures,
            [
                ("ring", "cabin", "driveway"),
                ("nest", "cabin", "Kitchen"),
            ],
        )

    def test_ring_failure_keeps_nest_evidence_but_marks_slot_uncertain(self) -> None:
        row_id = self.insert_evaluation(first="clear")
        commands = FakeCommands(
            [camera.VisionDecision(False, "high")],
            failures={("ring", "cabin", "front_door")},
        )

        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "uncertain")
        row = self.row(row_id)
        self.assertEqual(row["snapshot_60_result"], "uncertain")
        self.assertEqual(row["error_code"], "ring_capture_command_failed")
        self.assertEqual(self.store.status_snapshot()["camera"]["health"], "degraded")
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])

    def test_nest_failure_is_preserved_as_provider_specific_diagnostic(self) -> None:
        row_id = self.insert_evaluation(first="clear")
        commands = FakeCommands(
            [camera.VisionDecision(False, "high")],
            failures={("nest", "cabin", "Kitchen")},
        )

        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "uncertain")
        self.assertEqual(
            self.row(row_id)["error_code"], "nest_capture_command_failed"
        )

    def test_both_provider_failures_survive_in_durable_evaluation(self) -> None:
        row_id = self.insert_evaluation(first="clear")
        commands = FakeCommands(failures={
            ("ring", "cabin", "front_door"), ("nest", "cabin", "Kitchen")
        })
        self.worker(commands).run_once()
        self.assertEqual(
            self.row(row_id)["error_code"],
            "ring_capture_failed__nest_capture_failed",
        )
        self.assertEqual(self.store.status_snapshot()["camera"]["health"], "degraded")
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])

    def test_real_commands_dispatch_ring_only_through_safe_binding(self) -> None:
        commands = camera.CameraCommands()
        path = Path("/private/tmp/event-camera-test.jpg")
        with mock.patch.object(commands, "_run") as run:
            commands.capture("ring", "cabin", "driveway", path)

        run.assert_called_once_with(
            [
                camera.RING_BIN,
                "_snapshot-bound",
                "cabin",
                "driveway",
                str(path),
            ],
            timeout=25,
            code="ring_capture_command_failed",
        )

    def test_uncertain_prior_capture_is_failed_without_retry(self) -> None:
        row_id = self.insert_evaluation(first="capturing", second="failed")
        commands = FakeCommands()
        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "idle")
        row = self.row(row_id)
        self.assertEqual(row["state"], "failed")
        self.assertEqual(row["result"], "unavailable")
        self.assertEqual(row["error_code"], "prior_capture_uncertain")
        self.assertEqual(commands.captures, [])

    def test_shadow_mode_never_calls_camera(self) -> None:
        self.insert_evaluation()
        self.store.set_runtime_mode("shadow")
        commands = FakeCommands()
        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "idle")
        self.assertEqual(commands.captures, [])
        self.assertEqual(self.store.status_snapshot()["camera"]["health"], "disabled")

    def test_resident_arrival_cancels_pending_evaluation_before_capture(self) -> None:
        row_id = self.insert_evaluation()
        self.write_presence("occupied", "confirmed_vacant")
        commands = FakeCommands()

        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "cancelled")
        row = self.row(row_id)
        self.assertEqual(row["state"], "complete")
        self.assertEqual(row["snapshot_30_result"], "failed")
        self.assertEqual(row["snapshot_60_result"], "failed")
        self.assertEqual(row["result"], "unavailable")
        self.assertEqual(row["error_code"], "presence_not_vacant")
        self.assertEqual(commands.captures, [])
        status = self.store.status_snapshot()
        self.assertEqual(status["camera"]["health"], "ok")
        self.assertEqual(status["counters"]["camera_evaluations_cancelled"], 1)

    def test_presence_is_rechecked_before_second_snapshot(self) -> None:
        row_id = self.insert_evaluation()
        commands = FakeCommands(
            [
                camera.VisionDecision(False, "high"),
                camera.VisionDecision(False, "high"),
            ]
        )
        worker = self.worker(commands)

        self.NOW = "2026-07-12T14:59:30Z"
        def arrival(delay):
            self.assertEqual(delay, 30)
            self.NOW = "2026-07-12T15:00:00Z"
            self.write_presence("occupied", "confirmed_vacant")
        worker.sleep = arrival
        self.assertEqual(worker.run_once()["outcome"], "cancelled")
        self.assertEqual(len(commands.decisions), 2)
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])
        self.assertEqual(
            commands.captures,
            [
                ("ring", "cabin", "front_door"),
                ("nest", "cabin", "Kitchen"),
            ],
        )
        row = self.row(row_id)
        self.assertEqual(row["snapshot_30_result"], "failed")
        self.assertEqual(row["snapshot_60_result"], "failed")
        self.assertEqual(row["result"], "unavailable")
        self.assertEqual(row["error_code"], "presence_not_vacant")

    def test_presence_change_after_claim_cancels_before_capture(self) -> None:
        row_id = self.insert_evaluation()
        commands = FakeCommands()
        worker = self.worker(commands)

        claim = worker._claim()
        assert claim is not None and "cancelled" not in claim
        self.write_presence("occupied", "confirmed_vacant")
        result = worker._process(claim)

        self.assertEqual(result, "cancelled")
        self.assertEqual(commands.captures, [])
        row = self.row(row_id)
        self.assertEqual(row["state"], "complete")
        self.assertEqual(row["snapshot_30_result"], "failed")
        self.assertEqual(row["snapshot_60_result"], "failed")
        self.assertEqual(row["result"], "unavailable")
        self.assertEqual(row["error_code"], "presence_not_vacant")
        status = self.store.status_snapshot()
        self.assertEqual(status["camera"]["health"], "ok")
        self.assertEqual(status["counters"]["camera_evaluations_cancelled"], 1)

    def test_presence_is_rechecked_between_provider_captures(self) -> None:
        row_id = self.insert_evaluation()
        test_case = self

        class PresenceFlippingCommands(FakeCommands):
            def capture(
                self,
                provider: str,
                site: str,
                alias: str,
                path: Path,
            ) -> None:
                super().capture(provider, site, alias, path)
                test_case.write_presence("occupied", "confirmed_vacant")

        self.NOW = "2026-07-12T14:59:30Z"
        commands = PresenceFlippingCommands(
            [camera.VisionDecision(False, "high")]
        )

        result = self.worker(commands).run_once()

        self.assertEqual(result["outcome"], "cancelled")
        self.assertEqual(
            commands.captures,
            [("ring", "cabin", "front_door")],
        )
        row = self.row(row_id)
        self.assertEqual(row["state"], "complete")
        self.assertEqual(row["result"], "unavailable")
        self.assertEqual(row["error_code"], "presence_not_vacant")
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])

    def test_safety_cancellation_does_not_clear_an_unresolved_analyzer_failure(self):
        self.insert_evaluation()
        with closing(self.store.connect()) as connection:
            connection.execute("UPDATE camera_runtime SET health='degraded', "
                               "last_error_code='analysis_command_failed_timeout'")
            connection.commit()
        self.write_presence("occupied", "confirmed_vacant")
        self.assertEqual(self.worker(FakeCommands()).run_once()["outcome"], "cancelled")
        status = self.store.status_snapshot()["camera"]
        self.assertEqual(status["health"], "degraded")
        self.assertEqual(status["last_30_days"]["outcomes"], {"cancelled": 1})
        self.assertEqual(status["last_30_days"]["checks"], [])

    def test_expired_slots_do_not_call_either_camera(self):
        row_id = self.insert_evaluation()
        self.NOW = "2026-07-12T16:00:00Z"
        self.write_presence("confirmed_vacant", "occupied")
        commands = FakeCommands()
        self.assertEqual(self.worker(commands).run_once()["outcome"], "unavailable")
        self.assertEqual(commands.captures, [])
        self.assertIn("window_expired", self.row(row_id)["error_code"])
        status = self.store.status_snapshot()["camera"]["last_30_days"]
        self.assertEqual(status["outcomes"], {"unavailable": 1})
        self.assertEqual(sum(c["count"] for c in status["checks"]), 4)

    def test_each_capture_start_has_a_deadline(self):
        self.insert_evaluation(first="failed")
        commands = FakeCommands([camera.VisionDecision(False, "high")])
        capture = commands.capture
        def slow(*args):
            capture(*args)
            self.NOW = "2026-07-12T15:00:30Z"
        commands.capture = slow
        self.assertEqual(self.worker(commands).run_once()["outcome"], "uncertain")
        self.assertEqual(len(commands.captures), 1)
        status = self.store.status_snapshot()["camera"]
        self.assertEqual(status["last_error_code"], "nest_capture_window_expired")

    def test_suspended_worker_skips_analysis_after_budget_and_cleans_frames(self):
        self.insert_evaluation(first="clear")
        commands = FakeCommands()
        def delayed(path):
            self.NOW = "2026-07-12T15:12:00Z"
            return camera.VisionDecision(False, "high")
        commands.analyze = mock.Mock(side_effect=delayed)
        self.assertEqual(self.worker(commands).run_once()["outcome"], "uncertain")
        commands.analyze.assert_called_once()
        self.assertEqual(self.store.status_snapshot()["camera"]["last_error_code"],
                         "nest_analysis_window_expired")
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])

    def test_rollback_serializes_with_camera_without_blocking_delivery(self):
        self.insert_evaluation()
        lock = fcntl.flock
        with self.paths.camera_lock.open("rb") as held:
            lock(held, fcntl.LOCK_EX)
            with mock.patch.object(fcntl, "flock", side_effect=lambda fd, flags: lock(fd, flags | fcntl.LOCK_NB)):
                with self.assertRaises(BlockingIOError):
                    self.store.set_runtime_mode("shadow")
            self.assertEqual(self.store.runtime_mode(), "limited_delivery")
            self.assertEqual(self.worker(FakeCommands()).run_once()["outcome"], "busy")
            with self.paths.delivery_lock.open("rb") as delivery:
                lock(delivery, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.store.set_runtime_mode("shadow")["camera_cancelled"], 1)

    def test_timeout_preserves_other_view_and_never_blocks_delivery(self):
        row_id = self.insert_evaluation(first="clear")
        commands = FakeCommands()
        def analyze(path):
            with self.paths.delivery_lock.open("rb") as handle:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if path.name.endswith("-1.jpg"):
                raise camera.CameraError("analysis_command_failed_timeout")
            return camera.VisionDecision(True, "high")
        commands.analyze = analyze
        self.assertEqual(self.worker(commands).run_once()["outcome"], "person_visible")
        with closing(self.store.connect()) as connection:
            checks = bus.camera_checks(connection, row_id)
            self.assertEqual([(r["provider"], r["result"]) for r in checks],
                             [("nest", "person"), ("ring", "failed")])
            self.assertEqual(checks[1]["error_code"], "ring_analysis_command_failed_timeout")
            self.assertNotIn("jpg", json.dumps(checks))
            connection.execute("DELETE FROM camera_evaluations WHERE id=?", (row_id,))
            self.assertEqual(bus.camera_checks(connection, row_id), [])
            connection.rollback()
        self.assertEqual(list(self.paths.camera_images.iterdir()), [])
        status = self.store.status_snapshot()["camera"]
        self.assertEqual(status["health"], "degraded")
        self.assertEqual(status["last_30_days"]["outcomes"], {"person_visible": 1})

    def test_analyzer_requires_the_requested_model_in_both_response_fields(self):
        path = self.root / "fixture.jpg"
        path.touch()
        identity = {"provider": "codex", "model": "gpt-6.3-astra"}
        output = dict(identity, kind="image.description", path=str(path),
                      text='{"person_visible":false,"confidence":"high"}')
        envelope = dict(identity, ok=True, capability="image.describe",
                        transport="local", outputs=[output])
        with mock.patch.object(camera.CameraCommands, "_run",
                               return_value=json.dumps(envelope).encode()) as command:
            self.assertEqual(camera.CameraCommands().analyze(path),
                             camera.VisionDecision(False, "high"))
        args = command.call_args.args[0]
        self.assertEqual(args[args.index("--model") + 1], "codex/gpt-6.3-astra")
        for item in (output, envelope):
            with mock.patch.dict(item, {"model": "other-model"}):
                with self.assertRaisesRegex(camera.CameraError, "analysis_envelope_invalid"):
                    camera.parse_analysis(json.dumps(envelope).encode(), path)

    def test_analyzer_diagnostics_never_expose_command_output(self):
        for message, code in ((b"rate limit", "analysis_rate_limited"),
                              (b"Unauthorized", "analysis_auth_failed"),
                              (b"unknown model", "analysis_model_unavailable"),
                              (b"model not found", "analysis_model_unavailable"),
                              (b"timed out", "analysis_command_failed_timeout"),
                              (b"other", "analysis_command_failed")):
            failure = mock.Mock(returncode=1, stderr=message + b" private", stdout=b"")
            with mock.patch.object(camera.subprocess, "run", return_value=failure):
                with self.assertRaises(camera.CameraError) as error:
                    camera.CameraCommands().analyze(Path("fixture"))
            self.assertEqual(error.exception.code, code)

    def test_invalid_envelope_and_invalid_decision_fail_closed(self):
        path = self.root / "fixture"
        path.touch()
        with self.assertRaisesRegex(camera.CameraError, "analysis_envelope_invalid"):
            camera.parse_analysis(b"{}", path)
        identity = {"provider": camera.MODEL_PROVIDER, "model": camera.MODEL_NAME}
        output = dict(identity, kind="image.description", path=str(path),
                      text='{"person_visible":true,"confidence":[]}')
        envelope = dict(identity, ok=True, capability="image.describe",
                        transport="local", outputs=[output])
        with self.assertRaisesRegex(camera.CameraError, "analysis_text_invalid"):
            camera.parse_analysis(json.dumps(envelope).encode(), path)
        output["text"] = '{"person_visible":false,"confidence":"medium"}'
        self.assertEqual(camera.parse_analysis(json.dumps(envelope).encode(), path),
                         camera.VisionDecision(False, "medium"))

    def test_invalid_active_policy_degrades_camera_health(self) -> None:
        self.paths.delivery_policy.write_text("{}\n", encoding="utf-8")
        self.paths.delivery_policy.chmod(0o600)
        with self.assertRaisesRegex(camera.CameraError, "camera_policy_unavailable"):
            self.worker(FakeCommands()).run_once()
        status = self.store.status_snapshot()["camera"]
        self.assertEqual(status["health"], "degraded")
        self.assertEqual(status["last_error_code"], "camera_policy_unavailable")


if __name__ == "__main__":
    unittest.main()
