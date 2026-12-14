import importlib.util
import io
import json
import contextlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "bin/openclaw-health-email.py"
spec = importlib.util.spec_from_file_location("health_email", SCRIPT)
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


class HealthEmailTests(unittest.TestCase):
    def probe(self, channel=None, error=None, ready=b'{"ready":true}'):
        if isinstance(channel, dict):
            channel = {**channel, "_probe": {"ok": True, "reason": "healthy",
                       "stage": "channel_rpc", "timings_ms": {"handshake": 2, "channel_rpc": 300}}}
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(ready)
        with patch.object(monitor.urllib.request, "urlopen", return_value=response), \
             patch.object(monitor, "command", return_value=channel, side_effect=error):
            return monitor.probe_health()

    def test_timeout_identifies_stage_and_does_not_expose_command(self):
        result = self.probe(error=monitor.subprocess.TimeoutExpired(["private-argument"], 20))
        self.assertEqual(result["reason"], "process_timeout")
        self.assertEqual(result["stage"], "channel_status")
        self.assertIn("readiness", result["stage_ms"])
        self.assertIn("channel_status", result["stage_ms"])
        self.assertNotIn("private-argument", json.dumps(result))

    def test_readiness_failures_do_not_probe_channel(self):
        for payload, reason in ((b'{"ready":false}', "gateway_not_ready"),
                                (b'{"ready":true,"suppressed":["imessage"]}', "imessage_suppressed"),
                                (b'[]', "invalid_response"),
                                (b'not json', "invalid_response")):
            with self.subTest(reason=reason):
                result = self.probe(error=AssertionError("unexpected RPC"), ready=payload)
                self.assertEqual(result["reason"], reason)
                self.assertEqual(result["stage"], "readiness")

    def test_channel_failures_and_private_errors(self):
        for updates, reason in (({"running": False}, "channel_not_running"),
                                ({"connected": False}, "channel_not_connected"),
                                ({"probe": {"ok": False, "error": "private-text"}}, "channel_probe_failed")):
            account = {"accountId": "default", "running": True, "connected": True,
                       "probe": {"ok": True}, "lastError": "private-text"}
            account.update(updates)
            result = self.probe({"channelAccounts": {"imessage": [account]}})
            self.assertEqual(result["reason"], reason)
            self.assertNotIn("private-text", json.dumps(result))
        self.assertEqual(self.probe({})["reason"], "default_account_missing")
        self.assertEqual(self.probe([])["reason"], "invalid_response")

    def test_command_failure_only_emits_allowlisted_error_type(self):
        for kind in ("gateway_credentials_required", "private-error-text"):
            error = monitor.subprocess.CalledProcessError(1, ["private-command"],
                       output=json.dumps({"error": {"type": kind, "message": "private-message"}}))
            result = self.probe(error=error)
            self.assertEqual(result["reason"], "command_failed")
            self.assertEqual(result["exit_code"], 1)
            self.assertNotIn("private", json.dumps(result))
            self.assertEqual(result.get("cli_error_type"), kind if kind.startswith("gateway_") else None)

    def test_history_is_bounded_private_and_retains_failure_after_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(monitor, "DIAGNOSTICS", Path(tmp) / "probe.json"):
            failure = {"healthy": False, "reason": "process_timeout"}
            monitor.record_probe(failure)
            for _ in range(30):
                monitor.record_probe({"healthy": True, "reason": "healthy"})
            data = json.loads(monitor.DIAGNOSTICS.read_text())
            self.assertEqual(len(data["recent"]), 24)
            self.assertEqual(data["last_failure"], failure)
            self.assertTrue(data["latest"]["healthy"])
            self.assertEqual(monitor.DIAGNOSTICS.stat().st_mode & 0o777, 0o600)

    def test_probe_mode_does_not_write_state_or_send(self):
        with patch("sys.argv", [str(SCRIPT), "--probe"]), \
             patch.object(monitor, "probe_health", return_value={"healthy": True}), \
             patch.object(monitor, "record_probe") as record, \
             patch.object(monitor, "tick") as tick, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(monitor.main(), 0)
            record.assert_not_called()
            tick.assert_not_called()

    def test_direct_probe_uses_small_helper_and_classifies_transport_timeout(self):
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = io.BytesIO(b'{"ready":true}')
        payload = {"_probe": {"ok": False, "reason": "status_timeout", "stage": "handshake",
                             "timings_ms": {"handshake": 15000}}}
        with patch.object(monitor.urllib.request, "urlopen", return_value=response), \
             patch.object(monitor, "command", return_value=payload) as command:
            result = monitor.probe_health()
        self.assertEqual(command.call_args.args, ([monitor.NODE, str(monitor.CHANNEL_PROBE)], 20))
        self.assertEqual(result["reason"], "status_timeout")
        self.assertEqual(result["rpc_stage"], "handshake")
        self.assertEqual(result["rpc_timings_ms"], {"handshake": 15000})
        self.assertEqual(monitor.failure_kind(result), "timeout")

    def test_alert_wording_and_classification(self):
        for reason in ("process_timeout", "request_timeout", "status_timeout"):
            self.assertEqual(monitor.failure_kind({"reason": reason}), "timeout")
        for reason in ("gateway_not_ready", "imessage_suppressed", "channel_probe_failed"):
            self.assertEqual(monitor.failure_kind({"reason": reason}), "unavailable")
        for reason in ("gateway_auth_failed", "invalid_response", "command_failed"):
            self.assertEqual(monitor.failure_kind({"reason": reason}), "unverified")
        self.assertIn("timed out", monitor.alert_text("timeout")[0])
        self.assertIn("does not confirm an outage", monitor.alert_text("timeout")[1])

    def test_main_keeps_dedupe_and_uses_cautious_wording_for_mixed_failures(self):
        for first, second, expected in (("status_timeout", "process_timeout", "timeout"),
                                        ("channel_not_running", "channel_probe_failed", "unavailable"),
                                        ("status_timeout", "channel_not_running", "unverified"),
                                        ("gateway_auth_failed", "invalid_response", "unverified")):
            with self.subTest(first=first, second=second), tempfile.TemporaryDirectory() as tmp, \
                 patch.object(monitor, "STATE", Path(tmp) / "state.json"), \
                 patch("sys.argv", [str(SCRIPT)]), patch.object(monitor, "record_probe"), \
                 patch.object(monitor, "can_send", return_value=True), \
                 patch.object(monitor, "send") as send, contextlib.redirect_stdout(io.StringIO()):
                for reason in (first, second, second):
                    with patch.object(monitor, "probe_health", return_value={"healthy": False, "reason": reason}):
                        self.assertEqual(monitor.main(), 0)
                send.assert_called_once_with(expected)
                self.assertTrue(json.loads(monitor.STATE.read_text())["attempted"])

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
        channel = {"_probe": {"ok": True, "reason": "healthy", "stage": "channel_rpc"},
                   "channelAccounts": {"imessage": [{"accountId": "default", "running": True,
                    "connected": True, "probe": {"ok": True}}]}}
        with patch.object(monitor.urllib.request, "urlopen", return_value=Response()), \
             patch.object(monitor, "command", return_value=channel):
            self.assertTrue(monitor.health())
            channel["channelAccounts"]["imessage"][0]["running"] = False
            self.assertFalse(monitor.health())

    def test_missing_account_does_not_consume_attempt(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(monitor, "STATE", Path(tmp) / "state.json"):
            import json
            self.assertIn("account unavailable", monitor.tick(False, {"failures": 1},
                                                                 lambda: self.fail("sent"), lambda: False))
            self.assertFalse(json.loads(monitor.STATE.read_text())["attempted"])


if __name__ == "__main__":
    unittest.main()
