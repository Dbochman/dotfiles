import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "bin/openclaw-health-email.py"
spec = importlib.util.spec_from_file_location("health_email", SCRIPT)
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


class HealthEmailTests(unittest.TestCase):
    def test_one_alert_per_outage_even_when_send_fails(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(monitor, "STATE", Path(tmp) / "state.json"):
            calls = []
            def fail():
                calls.append(True)
                raise RuntimeError("ambiguous")
            self.assertEqual(monitor.tick(False, {}, fail), "waiting")
            import json
            state = json.loads(monitor.STATE.read_text())
            with self.assertRaises(RuntimeError):
                monitor.tick(False, state, fail)
            state = json.loads(monitor.STATE.read_text())
            self.assertEqual(monitor.tick(False, state, fail), "already attempted")
            self.assertEqual(len(calls), 1)
            monitor.tick(True, state, fail)
            self.assertFalse(json.loads(monitor.STATE.read_text())["attempted"])

    def test_channel_health_requires_running_connected_and_successful_probe(self):
        class Response:
            def __enter__(self):
                import io
                return io.BytesIO(b'{"ready":true}')
            def __exit__(self, *args):
                return False
        channel = {"channelAccounts": {"imessage": [{"accountId": "default", "running": True,
                    "connected": True, "probe": {"ok": True}}]}}
        with patch.object(monitor.urllib.request, "urlopen", return_value=Response()), \
             patch.object(monitor, "command", return_value=channel):
            self.assertTrue(monitor.health())
            channel["channelAccounts"]["imessage"][0]["running"] = False
            self.assertFalse(monitor.health())

    def test_missing_send_permission_does_not_consume_attempt(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(monitor, "STATE", Path(tmp) / "state.json"):
            import json
            self.assertIn("permission unavailable", monitor.tick(False, {"failures": 1},
                                                                 lambda: self.fail("sent"), lambda: False))
            self.assertFalse(json.loads(monitor.STATE.read_text())["attempted"])


if __name__ == "__main__":
    unittest.main()
