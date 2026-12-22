import fcntl
import importlib.util
import json
from pathlib import Path
import plistlib
import stat
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("work_mbp_monitor", ROOT / "bin/work-mbp-monitor.py")
monitor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(monitor)


class ProbeTests(unittest.TestCase):
    def test_relay_replies_are_healthy(self):
        result = subprocess.CompletedProcess([], 0, b"pong from work-mbp via DERP in 130ms")
        with mock.patch.object(subprocess, "run", return_value=result) as run:
            self.assertEqual(monitor.probe(), "reachable")
        self.assertEqual(run.call_args.args[0], [
            "/opt/homebrew/bin/tailscale", "ping", "--tsmp", "--c=1", "--timeout=4s", "100.73.15.5",
        ])
        self.assertLess(run.call_args.kwargs["timeout"], 60)

    def test_failures_are_distinguished(self):
        result = subprocess.CompletedProcess([], 1, b"")
        for output, expected in ((b'{"BackendState":"Running"}', "no_reply"),
                                 (b'{"BackendState":"Stopped"}', "mini_disconnected"),
                                 (b"invalid", "probe_error")):
            with mock.patch.object(subprocess, "run", return_value=result), \
                    mock.patch.object(subprocess, "check_output", return_value=output):
                self.assertEqual(monitor.probe(), expected)
        with mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("probe", 8)):
            self.assertEqual(monitor.probe(), "probe_error")

    def test_delivery_preflight_only_uses_owner_route_and_requires_bridge(self):
        route = mock.Mock(return_value="123")
        send = mock.Mock()
        transport = {"resolve_chat_id": route, "send_imessage": send, "IMSG_BIN": "imsg"}
        with mock.patch.object(monitor.runpy, "run_path", return_value=transport), \
                mock.patch.object(subprocess, "check_output", return_value=b"{}") as status:
            with self.assertRaises(RuntimeError):
                monitor.prepare_delivery()
            status.return_value = b'{"v2_ready":true,"bridge_version":2}'
            submit = monitor.prepare_delivery()
            route.assert_called_with(environment={})
            send.assert_not_called()
            submit("test")
            send.assert_called_once_with("123", "test")

    def test_launch_contract(self):
        agent = plistlib.loads((ROOT / "launchagents/ai.openclaw.work-mbp-monitor.plist").read_bytes())
        self.assertEqual(agent["StartInterval"], 60)
        self.assertTrue(agent["RunAtLoad"])
        self.assertEqual(agent["Umask"], 0o077)
        self.assertEqual(agent["ProgramArguments"], [
            "/opt/homebrew/bin/python3", "/Users/dbochman/.openclaw/bin/work-mbp-monitor.py", "--run",
        ])


class IncidentTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "monitor"
        self.path = self.root / "status.json"
        self.send = mock.Mock()
        patcher = mock.patch.object(monitor, "prepare_delivery", return_value=self.send)
        self.prepare = patcher.start()
        self.addCleanup(patcher.stop)

    def check(self, second, reason="no_reply"):
        with mock.patch.object(monitor, "probe", return_value=reason), \
                mock.patch.object(monitor.time, "time", return_value=10000 + second):
            monitor.run(self.root)
        return json.loads(self.path.read_bytes())

    def qualify(self, offset=0):
        for t in range(0, 600, 60):
            self.check(offset + t)

    def test_one_attempt_after_ten_minutes_then_rearm_on_success(self):
        self.qualify()
        self.check(599)
        self.prepare.assert_not_called()
        self.assertEqual(self.check(600)["delivery"], "submitted")
        self.check(660)
        self.check(2000)
        self.send.assert_called_once()
        self.assertIn("ssh work-mbp-recovery", self.send.call_args.args[0])
        self.assertIsNone(self.check(2060, "reachable")["failed_since"])
        self.qualify(2120)
        self.check(2720)
        self.assertEqual(self.send.call_count, 2)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(self.root.stat().st_mode), 0o700)

    def test_interruption_clock_jump_and_missed_samples_reset_timer(self):
        self.qualify()
        self.check(600, "reachable")
        self.assertEqual(self.check(660)["failed_since"], 10660)
        self.assertEqual(self.check(1260)["failed_since"], 11260)
        self.assertEqual(self.check(1200)["failed_since"], 11200)
        self.prepare.assert_not_called()

    def test_preflight_retries_only_while_unreachable(self):
        self.qualify()
        self.prepare.side_effect = [RuntimeError(), self.send]
        with self.assertRaises(RuntimeError):
            self.check(600)
        self.assertEqual(self.check(660, "mini_disconnected")["delivery"], "submitted")
        self.send.assert_called_once()
        self.assertIn("Check the Mini", self.send.call_args.args[0])

    def test_timeout_after_submission_does_not_duplicate(self):
        self.qualify()
        self.send.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.check(600)
        self.assertEqual(self.check(660)["delivery"], "unconfirmed")
        self.send.assert_called_once()

    def test_concurrent_run_and_unsafe_state_fail_closed(self):
        self.check(0)
        with (self.root / ".lock").open("r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertEqual(self.check(60)["checked_at"], 10000)
        self.path.chmod(0o644)
        with self.assertRaises(ValueError):
            self.check(120)
        self.path.unlink()
        self.path.symlink_to(self.root / "missing")
        with self.assertRaises(ValueError):
            self.check(180)
        self.prepare.assert_not_called()


if __name__ == "__main__":
    unittest.main()
