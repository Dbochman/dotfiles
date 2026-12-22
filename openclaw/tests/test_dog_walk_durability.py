#!/usr/bin/env python3
"""Fake-only route durability and network-observation tests for dog-walk."""

from __future__ import annotations

import asyncio
import importlib.util
import inspect
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[2]
LISTENER_PATH = REPO_ROOT / "openclaw/skills/dog-walk/service-runtime.py"


def load_listener(fake_home: Path):
    fake_aiohttp = types.ModuleType("aiohttp")
    fake_ring = types.ModuleType("ring_doorbell")
    fake_ring_listen = types.ModuleType("ring_doorbell.listen")
    fake_listener_config = types.ModuleType("ring_doorbell.listen.listenerconfig")

    class Placeholder:
        pass

    fake_ring.Auth = Placeholder
    fake_ring.Ring = Placeholder
    fake_ring.RingEvent = Placeholder
    fake_ring.RingEventListener = Placeholder
    fake_listener_config.RingEventListenerConfig = Placeholder

    replacements = {
        "aiohttp": fake_aiohttp,
        "ring_doorbell": fake_ring,
        "ring_doorbell.listen": fake_ring_listen,
        "ring_doorbell.listen.listenerconfig": fake_listener_config,
    }
    previous_modules = {name: sys.modules.get(name) for name in replacements}
    previous_home = os.environ.get("HOME")
    try:
        sys.modules.update(replacements)
        os.environ["HOME"] = str(fake_home)
        spec = importlib.util.spec_from_file_location(
            "dog_walk_listener_durability_test", LISTENER_PATH
        )
        assert spec and spec.loader
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if previous_home is None:
            os.environ.pop("HOME", None)
        else:
            os.environ["HOME"] = previous_home
        for name, previous in previous_modules.items():
            if previous is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = previous


class DogWalkDurabilityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.class_tempdir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.class_tempdir.cleanup)
        cls.module = load_listener(Path(cls.class_tempdir.name))
        cls.module.log = lambda _message: None

    def setUp(self) -> None:
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.root = Path(self.tempdir.name)
        self.module.ROUTES_DIR = self.root / "routes"
        self.module._route_locks.clear()
        self.walk_id = "walk-test-1"
        self.origin = "cabin"
        self.started_at = "2026-07-05T12:00:00Z"
        self.path = self.module._route_path(
            self.walk_id, self.origin, self.started_at
        )
        assert self.path is not None

    def write_route(self, **extra) -> dict:
        route = self.module._new_route(
            self.walk_id, self.origin, self.started_at
        )
        route.update(
            {
                "ended_at": "2026-07-05T12:30:00Z",
                "custom_metadata": {"preserve": True},
                **extra,
            }
        )
        self.module._write_json_file(self.path, route)
        return route

    def test_atomic_replace_fault_preserves_previous_route(self) -> None:
        original = self.write_route()
        replacement = {**original, "is_car_trip": True}

        with mock.patch.object(
            self.module.os, "replace", side_effect=OSError("injected replace fault")
        ):
            with self.assertRaises(OSError):
                self.module._write_json_file(self.path, replacement)

        self.assertEqual(json.loads(self.path.read_text()), original)
        self.assertEqual(list(self.path.parent.glob(f".{self.path.name}.*.tmp")), [])

    def test_all_route_mutators_use_the_locked_atomic_writer(self) -> None:
        mutators = [
            self.module._init_walk_route,
            self.module._finalize_walk_route,
        ]
        for mutator in mutators:
            with self.subTest(mutator=mutator.__name__):
                source = inspect.getsource(mutator)
                self.assertIn("_route_lock(", source)
                self.assertIn("_write_json_file(", source)
                self.assertNotIn(".write_text(", source)

    def test_manual_walk_has_duration_without_gps_and_preserves_history(self):
        original = self.write_route(fi_distance_m=840, points=[{"ts": self.started_at}])
        self.module.STATE_FILE = self.root / "state.json"
        self.module.HISTORY_DIR = self.root / "history"
        self.module._update_state_dog_walk(
            "cabin", "departure", roomba_result={"success": True, "source": "dog-walk-start"},
        )
        self.module._update_state_dog_walk("cabin", "dock", return_signal="network_wifi")
        walk = self.module._read_state()["dog_walk"]
        self.assertFalse(walk["active"])
        self.assertIsNotNone(walk["walk_duration_minutes"])
        self.assertIsNone(walk["distance_m"])
        self.assertEqual(walk["return_signal"], "network_wifi")
        self.assertEqual(json.loads(self.path.read_text()), original)

    def test_only_manual_inbox_can_arm_a_walk(self):
        source = LISTENER_PATH.read_text()
        for marker in ("fi-collar", "tryfi", "LOST_DOG", "_fi_departure_poll_loop", "fi-health"):
            self.assertNotIn(marker, source)
        self.assertEqual(source.count("start_return_monitor("), 2)  # definition + inbox
        self.assertIn("start_return_monitor(location)", inspect.getsource(self.module._inbox_poll_loop))

    def test_return_needs_wifi_after_grace_period_or_timeout(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                clock = [0]
                checks = []

                async def sleep(seconds):
                    clock[0] += seconds

                def observe(site):
                    self.assertEqual(site, "cabin")
                    checks.append(clock[0])
                    if len(checks) == 1:
                        return {"ok": False, "any_present": True}
                    return {"ok": True, "any_present": not timeout}

                # Patch only the runtime's clock, never the asyncio event loop.
                with (
                    mock.patch.object(self.module, "time", types.SimpleNamespace(monotonic=lambda: clock[0])),
                    mock.patch.object(self.module.asyncio, "sleep", sleep),
                    mock.patch.object(self.module, "_detect_who_left", return_value=[]),
                    mock.patch.object(self.module, "_check_network_presence", side_effect=observe),
                    mock.patch.object(self.module, "_run_roomba_command_async") as command,
                    mock.patch.object(self.module, "_send_imessage_async") as notice,
                    mock.patch.object(self.module, "_update_state_return_monitor_async") as monitor,
                    mock.patch.object(self.module, "_update_state_dog_walk_async") as walk,
                    mock.patch.object(self.module, "_verify_dock_and_retry"),
                ):
                    asyncio.run(self.module._return_poll_loop("cabin"))
                    self.assertEqual(checks[:2], [600, 630])
                    self.assertEqual(clock[0], 7200 if timeout else 630)
                    command.assert_awaited_once_with("cabin", "dock")
                    self.assertEqual(walk.await_args.kwargs["return_signal"],
                                     "timeout" if timeout else "network_wifi")
                    self.assertEqual(notice.await_count, int(timeout))
                    monitor.assert_awaited_with("cabin", "stop")

    def test_manual_command_uses_installed_binaries_and_queues_one_request(self):
        script = REPO_ROOT / "openclaw/bin/dog-walk-start"
        for site in ("cabin", "crosstown"):
            home = self.root / site
            binaries = home / ".openclaw/bin"
            binaries.mkdir(parents=True)
            for name in ("launchctl", "roomba", "crosstown-roomba"):
                path = binaries / name
                body = 'echo \'"PID" = 42;\'' if name == "launchctl" else 'echo "$*" >> "$HOME/commands"'
                path.write_text("#!/bin/bash\n" + body + "\n")
                path.chmod(0o700)
            env = dict(os.environ, HOME=str(home), PATH=f"{binaries}:/usr/bin:/bin")
            def start():
                return subprocess.run(["/bin/bash", str(script), site], env=env, capture_output=True)
            self.assertEqual(start().returncode, 0)
            self.assertNotEqual(start().returncode, 0)
            expected = ["start floomba", "start philly"] if site == "cabin" else ["start all"]
            self.assertEqual((home / "commands").read_text().splitlines(), expected)
            request, = (home / ".openclaw/dog-walk/inbox").glob("*.json")
            self.assertEqual(json.loads(request.read_text())["location"], site)

    def test_dashboard_preserves_archived_routes_without_live_collar_data(self):
        spec = importlib.util.spec_from_file_location(
            "walk_dashboard", REPO_ROOT / "openclaw/bin/dog-walk-dashboard.py",
        )
        dashboard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dashboard)
        dashboard.STATE_FILE = self.root / "state.json"
        dashboard.STATE_FILE.write_text(json.dumps({
            "home_location": "old", "candidate_location": "old",
            "return_monitoring": {"active": False, "last_fi_gps": {"distance_m": 19}},
        }))
        self.assertEqual(dashboard.load_current_state(), {"return_monitoring": {"active": False}})
        self.assertNotIn("/api/fi", dashboard.DASHBOARD_HTML)
        self.assertNotIn("No verified Fi poll", dashboard.DASHBOARD_HTML)
        self.assertIn("Wi-Fi return docking", dashboard.DASHBOARD_HTML)
        self.assertEqual(dashboard._route_summary({"fi_distance_m": 140})["fi_distance_m"], 140)

    def fresh_observation(self, location: str, **presence) -> str:
        return json.dumps(
            {
                "location": location,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "presence": presence
                or {
                    "Dylan": {"present": True},
                    "Julia": {"present": False},
                },
            }
        )

    def test_network_checks_call_only_read_only_observation_modes(self) -> None:
        completed = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=self.fresh_observation("cabin"),
            stderr="",
        )
        with mock.patch.object(
            self.module.subprocess, "run", return_value=completed
        ) as fake_run:
            result = self.module._check_network_presence("cabin")

        self.assertTrue(result["ok"])
        self.assertTrue(result["any_present"])
        command = fake_run.call_args.args[0]
        self.assertEqual(command[-2:], ["observe", "cabin"])

        completed.stdout = self.fresh_observation("crosstown")
        with mock.patch.object(
            self.module.subprocess, "run", return_value=completed
        ) as fake_run:
            result = self.module._check_network_presence("crosstown")

        self.assertTrue(result["ok"])
        command = fake_run.call_args.args[0]
        self.assertIn("BatchMode=yes", command)
        self.assertEqual(command[-2:], ["observe", "crosstown"])

    def test_malformed_unavailable_and_stale_observations_fail_closed(self) -> None:
        stale = json.dumps(
            {
                "location": "cabin",
                "timestamp": (
                    datetime.now(timezone.utc) - timedelta(minutes=10)
                ).isoformat(),
                "presence": {"Dylan": {"present": True}},
            }
        )
        cases = [
            subprocess.CompletedProcess([], 1, "", "fake failure"),
            subprocess.CompletedProcess([], 0, "not-json", ""),
            subprocess.CompletedProcess([], 0, stale, ""),
            subprocess.CompletedProcess(
                [],
                0,
                self.fresh_observation(
                    "cabin", Dylan={"present": "yes"}
                ),
                "",
            ),
        ]
        for completed in cases:
            with self.subTest(stdout=completed.stdout, rc=completed.returncode):
                with mock.patch.object(
                    self.module.subprocess, "run", return_value=completed
                ):
                    result = self.module._check_network_presence("cabin")
                self.assertFalse(result["ok"])
                self.assertFalse(result["any_present"])
                self.assertEqual(result["people"], {})

    def test_walker_detection_does_not_guess_when_observation_fails_or_omits_people(self) -> None:
        with (
            mock.patch.object(
                self.module, "_people_at_location", return_value={"dylan", "julia"}
            ),
            mock.patch.object(
                self.module,
                "_recently_present_on_network",
                return_value={"dylan", "julia"},
            ),
            mock.patch.object(
                self.module,
                "_run_network_observation",
                return_value={"ok": False, "people": {}, "error": "fake"},
            ),
        ):
            self.assertEqual(self.module._detect_who_left("cabin"), [])

        with (
            mock.patch.object(
                self.module, "_people_at_location", return_value={"dylan", "julia"}
            ),
            mock.patch.object(
                self.module,
                "_recently_present_on_network",
                return_value={"dylan", "julia"},
            ),
            mock.patch.object(
                self.module,
                "_run_network_observation",
                return_value={
                    "ok": True,
                    "people": {"Dylan": {"present": False}},
                },
            ),
        ):
            self.assertEqual(self.module._detect_who_left("cabin"), [])

    def test_walker_detection_does_not_guess_when_residents_remain_home(self) -> None:
        with (
            mock.patch.object(
                self.module, "_people_at_location", return_value={"dylan", "julia"}
            ),
            mock.patch.object(
                self.module,
                "_recently_present_on_network",
                return_value={"dylan", "julia"},
            ),
            mock.patch.object(
                self.module,
                "_run_network_observation",
                return_value={
                    "ok": True,
                    "people": {
                        "Dylan": {"present": False},
                        "Julia": {"present": True},
                    },
                },
            ),
        ):
            self.assertEqual(self.module._detect_who_left("cabin"), ["dylan"])

        with (
            mock.patch.object(
                self.module, "_people_at_location", return_value={"dylan", "julia"}
            ),
            mock.patch.object(
                self.module,
                "_recently_present_on_network",
                return_value={"dylan", "julia"},
            ),
            mock.patch.object(
                self.module,
                "_run_network_observation",
                return_value={
                    "ok": True,
                    "people": {
                        "Dylan": {"present": True},
                        "Julia": {"present": True},
                    },
                },
            ),
        ):
            self.assertEqual(self.module._detect_who_left("cabin"), [])

    def test_skipped_cleaning_still_tracks_walk_without_claiming_a_start(self):
        with mock.patch.object(self.module, "_read_state", return_value={}), mock.patch.object(
            self.module, "_write_state"
        ) as write:
            self.module._update_state_dog_walk(
                "cabin", "departure", roomba_result={"success": False, "skipped": "cooldown"},
            )
        state = write.call_args.args[0]
        self.assertTrue(state["dog_walk"]["active"])
        self.assertEqual(state["roombas"]["cabin"]["status"], "unknown")
        self.assertIsNone(state["roombas"]["cabin"]["started_at"])

    def test_cabin_walk_failure_preserves_other_start_and_suppresses_replay(self):
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}), mock.patch.object(
            self.module.subprocess, "run",
            side_effect=[subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0)],
        ) as command:
            result = self.module.run_roomba_command("cabin", "start")
            self.assertEqual(result["error"], "robot_start_failed")
            self.assertEqual([r["name"] for r in result["results"]], ["philly"])
            retry = self.module.run_roomba_command("cabin", "start")
            self.assertEqual(retry["skipped"], "cooldown")
            self.assertEqual(command.call_count, 2)

    def test_malformed_snooze_blocks_walk_start_but_both_docks_are_attempted(self):
        policy = self.root / ".openclaw/dog-walk/snooze.json"
        policy.parent.mkdir(parents=True)
        policy.write_text("null")
        with mock.patch.dict(os.environ, {"HOME": str(self.root)}), mock.patch.object(
            self.module.subprocess, "run",
            side_effect=[subprocess.TimeoutExpired("fake", 1), subprocess.CompletedProcess([], 0)],
        ) as command:
            result = self.module.run_roomba_command("cabin", "start")
            self.assertEqual(result["skipped"], "snooze_policy_invalid")
            command.assert_not_called()
            result = self.module.run_roomba_command("cabin", "dock")
            self.assertFalse(result["success"])
            self.assertEqual([call.args[0] for call in command.call_args_list], [
                ["roomba", "dock", "floomba"], ["roomba", "dock", "philly"],
            ])


if __name__ == "__main__":
    unittest.main()
