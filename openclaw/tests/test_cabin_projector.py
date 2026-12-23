import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import chdir, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch
from types import ModuleType

# No network or BroadLink package required, even on machines with a live RM4.
spec = importlib.util.spec_from_file_location(
    "projector", Path(__file__).resolve().parents[1] / "skills/cabin-projector/projector.py"
)
projector = importlib.util.module_from_spec(spec)
remote = ModuleType("broadlink.remote")
remote.pulses_to_data = tuple
with patch.dict("sys.modules", {"broadlink": Mock(), "broadlink.remote": remote}):
    spec.loader.exec_module(projector)

spec = importlib.util.spec_from_file_location("lan", Path(projector.__file__).with_name("lan.py"))
lan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lan)


def setUpModule():
    # Never consult a real projector enrollment when testing the command dispatcher.
    root = Path(unittest.enterModuleContext(tempfile.TemporaryDirectory()))
    for name in ("LAN_BINDING", "WIFI_BINDING", "LAST_START"):
        unittest.enterModuleContext(patch.object(projector, name, root / name))


class LanTests(unittest.TestCase):
    def test_distinguishes_idle_lease_healthy_absence_and_bad_router_evidence(self):
        row = dict(captiveClientId="ab" * 32, ipAddress="192.168.1.9", role="CLIENT", domain="lan",
                   dhcpLeaseActive=True, txStatsValid=True, rxStatsValid=True, noDataIdleS=80)
        digest = hashlib.sha256(b"ab" * 32).digest()

        def evidence(a, b):
            reports = [a, b]
            address = lan.verified_address(reports, digest, projector.CABIN)
            return lan.radio_evidence(reports, digest, address)

        self.assertEqual(evidence([row], [row]), "quiet")
        active = dict(row, noDataIdleS=1)
        self.assertEqual(evidence([active], [active]), "recent")
        other = dict(active, captiveClientId="cd" * 32, ipAddress="192.168.1.11")
        self.assertEqual(evidence([other], [other]), "absent")
        for left, right in [([row], [active]), ([row], [other]), ([], [other]), ([], []),
                            ([row], [row, row]), ([row], [dict(row, txStatsValid=False)]),
                            ([other], [dict(other, captiveClientId="ea" * 32)]),
                            ([other], [other, dict(row, captiveClientId=None)])]:
            self.assertEqual(evidence(left, right), "unknown")
        for bad in (None, False, -1, 12, float("nan"), float("inf"), "60"):
            invalid = dict(row, noDataIdleS=bad)
            self.assertEqual(evidence([invalid], [invalid]), "unknown")

    def test_identity_requires_agreeing_leases_on_the_primary_subnet(self):
        row = dict(captiveClientId="ab" * 32, macAddress="02:00:00:xx:xx:xx", ipAddress="192.168.1.9", domain="lan",
                   dhcpLeaseActive=True, txStatsValid=True, rxStatsValid=True)
        digest = hashlib.sha256(b"ab" * 32).digest()

        def resolve(*reports):
            return lan.verified_address(reports, digest, projector.CABIN)

        self.assertEqual(resolve([row], [row]), row["ipAddress"])
        self.assertIsNone(resolve([row]))
        self.assertIsNone(resolve([row], []))
        self.assertIsNone(resolve([row], [dict(row, ipAddress="192.168.1.10")]))
        self.assertIsNone(resolve([row], [row, dict(row, captiveClientId="ac" * 32)]))
        for change in (dict(domain="lan1"), dict(ipAddress="192.168.2.9"), dict(ipAddress="192.168.1.1"),
                       dict(dhcpLeaseActive=False), dict(captiveClientId="ac" * 32), dict(captiveClientId=None)):
            other = dict(row, **change)
            self.assertIsNone(resolve([other], [other]))

    def test_connect_must_succeed_before_one_fixed_read_only_query(self):
        ok = lan.CONNECT + b"\x20\x00"
        for header, line, state in [(ok, b"PWR=01\r:", "on"), (ok, b"PWR=00\r", "standby"),
                                    (ok, b"PWR=02\r", "warming"), (ok, b"PWR=03\r", "cooling"),
                                    (ok, b"PWR=04\r", "standby"), (ok, b"PWR=05\r", "unknown"),
                                    (ok, b"noisePWR=01\r", "unknown"),
                                    (lan.CONNECT + b"\x41\x00", b"", "unknown")]:
            with self.subTest(state=state), patch.object(lan.socket, "create_connection") as connect:
                stream = connect.return_value.__enter__.return_value
                stream.recv.side_effect = io.BytesIO(header + line).read
                self.assertEqual(lan.query_power("192.168.1.9"), state)
                connect.assert_called_once_with(("192.168.1.9", 3629), timeout=2)
                expected = [call(lan.CONNECT + b"\x00\x00")]
                if header == ok:
                    expected.append(call(b"PWR?\r"))
                self.assertEqual(stream.sendall.call_args_list, expected)

    def test_untrusted_binding_failed_lookup_or_timeout_never_contact_ir_or_camera(self):
        with tempfile.TemporaryDirectory() as root, patch.object(projector, "camera_match") as camera, \
                patch.object(projector, "find_bridge") as bridge, patch.object(projector.runpy, "run_path") as load:
            path = Path(root) / "private"
            self.enterContext(patch.object(projector, "LAN_BINDING", path))
            expected = dict(projector_power="unknown", sent=None)
            path.write_bytes(b"ab" * 32)
            path.chmod(0o644)
            self.assertEqual(projector.run("power-status"), expected)
            self.assertEqual(projector.wifi_status(), "unavailable")
            load.assert_not_called()
            path.chmod(0o600)
            resolve = Mock(side_effect=[(None, "unknown"), ("192.168.1.9", "recent")])
            query = Mock(side_effect=TimeoutError("private"))
            load.return_value = dict(resolve_projector=resolve, query_power=query)
            self.assertEqual(projector.run("power-status"), expected)
            query.assert_not_called()
            self.assertEqual(projector.run("power-status"), expected)
            query.assert_called_once()
            bridge.assert_not_called()
            camera.assert_not_called()


class NetworkPowerTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(projector, "LAST_START", root / "attempt"))
        self.target = self.enterContext(patch.object(projector, "lan_target", return_value=(
            vars(lan), "192.168.1.9", "recent")))
        self.connect = self.enterContext(patch.object(lan.socket, "create_connection"))
        self.device = self.connect.return_value.__enter__.return_value
        self.camera = self.enterContext(patch.object(projector, "camera_match", return_value="standby"))
        bridge = self.enterContext(patch.object(projector, "find_bridge"))
        self.addCleanup(bridge.assert_not_called)

    def exchange(self, action, reply, expected=None, connections=1):
        self.connect.reset_mock()
        self.device.recv.side_effect = io.BytesIO(lan.CONNECT + b"\x20\x00" + reply).read
        result = projector.run(action)
        sent = [call(lan.CONNECT + b"\x00\x00"), call(b"PWR?\r")]
        if expected:
            sent.append(call(expected))
        self.assertEqual(self.device.sendall.call_args_list, sent + [sent[0]] * (connections - 1))
        self.assertEqual(self.connect.call_count, connections)
        self.assertTrue(projector.valid_power_result(result, action, False))
        self.assertEqual(result["attempted"], expected is not None)
        self.camera.assert_not_called()
        return result["outcome"]

    def test_single_command_on_same_connection_and_no_redundant_writes(self):
        self.assertEqual(self.exchange("power-off", b"PWR=01\r::", b"PWR OFF\r"), "acknowledged")
        self.assertEqual(self.exchange("power-off", b"PWR=04\r:"), "already_off")
        self.assertEqual(self.exchange("power-on", b"PWR=04\r\n::", b"PWR ON\r"), "acknowledged")
        self.assertEqual(self.exchange("power-on", b"PWR=00\r:"), "start_pending")
        self.assertEqual(self.exchange("power-on", b"PWR=01\r:"), "already_on")

    def test_incomplete_or_unstable_preflight_and_cancellation_prevent_writes(self):
        for action in ("power-on", "power-off"):
            for code in (b"02", b"03"):
                self.assertEqual(self.exchange(action, b"PWR=" + code + b"\r:"), "transition")
            self.assertEqual(self.exchange(action, b"PWR=05\r:"), "unavailable")
        self.assertEqual(self.exchange("power-off", b"PWR=01\r!"), "blocked")
        self.assertEqual(self.exchange("power-off", b"PWR=01\r", connections=2), "blocked")
        self.assertEqual(self.exchange("power-on", b"PWR=04\r\n", connections=2), "blocked")
        with patch.object(projector, "caller_active", side_effect=[True, True, False]):
            self.assertEqual(self.exchange("power-off", b"PWR=01\r:"), "blocked")
        with self.assertRaises(ValueError):
            lan.power_exchange("192.168.1.9", "mute", lambda: True)

    def test_late_terminal_launch_never_looks_up_a_target_or_captures(self):
        with chdir(projector.LAST_START.parent), patch.dict(os.environ, CABIN_PROJECTOR_DESKTOP_START="1"):
            with Path("started").open("wb") as owner:
                projector.fcntl.flock(owner, projector.fcntl.LOCK_EX | projector.fcntl.LOCK_NB)
                os.utime(owner.fileno(), (1, 1))
                for action in projector.LAN_ACTIONS:
                    result = projector.run(action, allow_camera=True)
                    self.assertEqual(result, projector.lan_result(action, "unknown", "blocked"))
        self.target.assert_not_called()
        self.connect.assert_not_called()
        self.camera.assert_not_called()

    def test_lost_reply_and_rejection_never_repeat_or_use_ir(self):
        self.assertEqual(self.exchange("power-off", b"PWR=01\r:", b"PWR OFF\r"), "uncertain")
        self.assertEqual(self.exchange("power-off", b"PWR=01\r:ERR\r:", b"PWR OFF\r"), "rejected")
        self.device.sendall.side_effect = [None, None, TimeoutError("private")]
        self.assertEqual(self.exchange("power-on", b"PWR=00\r:", b"PWR ON\r"), "uncertain")
        self.device.sendall.side_effect = None
        self.assertEqual(self.exchange("power-on", b"PWR=00\r:"), "start_pending")

    def test_wake_respects_a_live_state_and_never_follows_a_write_with_ir(self):
        for reply, expected in [(b"01\r:", "already_on"), (b"02\r:", "transition"),
                                (b"03\r:", "transition"), (b"00\r:", "uncertain")]:
            self.device.recv.side_effect = io.BytesIO(lan.CONNECT + b"\x20\x00PWR=" + reply).read
            result = projector.run("power-on", allow_camera=True)
            self.assertEqual(result["outcome"], expected)
            self.assertTrue(projector.valid_power_result(result, "power-on", True))
        self.assertEqual(self.device.sendall.call_args_list.count(call(b"PWR ON\r")), 1)
        self.camera.assert_not_called()

    def test_unreachable_device_only_allows_a_requested_startup_camera_check(self):
        self.target.return_value = (vars(lan), None, "unknown")
        for action in projector.LAN_ACTIONS:
            with redirect_stdout(io.StringIO()) as out, patch.object(projector, "verify_power") as verify:
                projector.main([action, "--verify"])
            self.assertEqual(json.loads(out.getvalue())["outcome"], "unavailable")
            verify.assert_not_called()
        self.camera.assert_not_called()
        self.camera.return_value = "projecting"
        result = projector.run("power-on", allow_camera=True)
        self.camera.assert_called_once_with()
        self.assertEqual(result, projector.lan_result("power-on", "unknown", "skip_power", "projecting"))
        self.assertTrue(projector.valid_power_result(result, "power-on", True))
        self.assertFalse(projector.valid_power_result(result, "power-on", False))
        self.connect.assert_not_called()

    def test_terminal_one_shot_validates_direction_and_keeps_verification_local(self):
        def launch(argv, **kwargs):
            cmd = Path(argv[-1])
            self.assertEqual(cmd.read_text().count("cabin-projector power-off "), 1)
            self.assertNotIn("--verify", cmd.read_text())
            self.assertEqual("--allow-camera" in cmd.read_text(), camera_allowed)
            cmd.rename(cmd.with_name("started"))
            with chdir(cmd.parent), patch.dict(os.environ, CABIN_PROJECTOR_DESKTOP_START="1"):
                self.assertTrue(projector.caller_active())
            cmd.with_name("done").write_text(json.dumps(receipt))

        receipt = projector.lan_result("power-off", "on", "acknowledged")
        camera_allowed = True
        with patch.object(projector.subprocess, "run", side_effect=launch), \
                patch.object(projector, "verify_power", return_value={}) as verify, \
                redirect_stdout(io.StringIO()):
            projector.main(["--desktop", "power-off", "--verify", "--allow-camera"])
            verify.assert_called_once_with(allow_camera=True, via_desktop=True, action="power-off", ir_wake=False)
            camera_allowed = False
            for change in (dict(action="power-on"), dict(before="standby"), dict(attempted=1), dict(extra="private")):
                receipt = dict(projector.lan_result("power-off", "on", "acknowledged"), **change)
                with self.assertRaisesRegex(SystemExit, "Do not retry"):
                    projector.desktop("power-off")
        self.target.assert_not_called()

    def test_terminal_wake_camera_permission_is_only_for_unavailable_preflight(self):
        def launch(argv, **kwargs):
            cmd = Path(argv[-1])
            self.assertEqual(cmd.read_text().count("cabin-projector power-on --allow-camera >"), 1)
            cmd.with_name("done").write_text(json.dumps(receipt))

        receipt = projector.lan_result("power-on", "standby", "acknowledged")
        with patch.object(projector.subprocess, "run", side_effect=launch) as process, \
                patch.object(projector, "verify_power", return_value={}) as verify, redirect_stdout(io.StringIO()):
            projector.main(["--desktop", "power-on", "--verify", "--allow-camera"])
            process.assert_called_once()
            verify.assert_called_once_with(allow_camera=False, via_desktop=True, action="power-on", ir_wake=False)
        self.assertFalse(projector.valid_power_result(dict(receipt, camera="projecting"), "power-on", True))
        self.camera.assert_not_called()

    def test_legacy_playback_flag_uses_same_desktop_wake_and_verification(self):
        def launch(argv, **kwargs):
            cmd = Path(argv[-1])
            self.assertEqual(cmd.read_text().count("cabin-projector power-on --allow-camera >"), 1)
            self.assertNotIn("--verify", cmd.read_text())
            cmd.with_name("done").write_text(json.dumps(receipt))

        receipt = projector.ir_result("power-on", "unknown", "inconclusive", "assumed_off")
        with patch.object(projector.subprocess, "run", side_effect=launch) as process, \
                patch.object(projector, "verify_power", return_value={"outcome": "on"}) as verify, \
                redirect_stdout(io.StringIO()) as out:
            projector.main(["--desktop", "power-on", "--for-playback", "--allow-camera", "--verify"])
        process.assert_called_once()
        verify.assert_called_once_with(allow_camera=False, via_desktop=True, action="power-on", ir_wake=True)
        self.assertEqual(json.loads(out.getvalue())["verification"]["outcome"], "on")
        self.assertTrue(projector.valid_power_result(receipt, "power-on", True))
        self.assertFalse(projector.valid_power_result(receipt, "power-on", False))
        self.assertFalse(projector.valid_power_result(receipt, "power-off", True))
        for change in (dict(camera="projecting"), dict(camera="skipped"), dict(before="on"),
                       dict(outcome="uncertain"), dict(acknowledged_presses=2)):
            self.assertFalse(projector.valid_power_result(dict(receipt, **change), "power-on", True))


class AutomaticFallbackTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(projector, "LAST_START", root / "attempt"))
        self.target = self.enterContext(patch.object(projector, "lan_target", return_value=(
            vars(lan), "192.168.1.9", "quiet")))
        self.connect = self.enterContext(patch.object(lan.socket, "create_connection", side_effect=TimeoutError))
        self.camera = self.enterContext(patch.object(projector, "camera_match", return_value="standby"))
        self.discover = self.enterContext(patch.object(projector, "find_bridge"))
        self.send = self.discover.return_value.send_data
        self.power = call(projector.packet(projector.KEYS["power"]))

    def test_standalone_desktop_wake_with_inconclusive_lens_verifies_once_without_retry(self):
        self.target.return_value = (vars(lan), None, "unknown")
        self.camera.return_value = "inconclusive"

        def launch(argv, **kwargs):
            cmd = Path(argv[-1])
            script = cmd.read_text()
            if "cabin-projector power-status >" in script:
                receipt = dict(projector_power="on", sent=None)
            else:
                self.assertIn("cabin-projector power-on --allow-camera >", script)
                cmd.rename(cmd.with_name("started"))
                with chdir(cmd.parent), patch.dict(os.environ, CABIN_PROJECTOR_DESKTOP_START="1"):
                    receipt = projector.run("power-on", allow_camera=True)
            cmd.with_name("done").write_text(json.dumps(receipt))

        with patch.object(projector.subprocess, "run", side_effect=launch) as process, \
                patch.object(projector.time, "sleep") as sleep, redirect_stdout(io.StringIO()) as out:
            projector.main(["--desktop", "power-on", "--allow-camera", "--verify"])
        receipt = json.loads(out.getvalue())
        self.assertTrue(receipt["attempted"])
        self.assertEqual(receipt.pop("verification")["outcome"], "on")
        self.assertEqual(receipt, projector.ir_result("power-on", "unknown", "inconclusive", "assumed_off"))
        self.assertEqual(process.call_count, 2)
        self.assertEqual(self.target.call_count, 2)
        sleep.assert_called_once()
        self.assertEqual(projector.run("power-on", allow_camera=True)["outcome"], "start_pending")
        self.camera.assert_called_once_with()
        self.assertEqual(self.send.call_args_list, [self.power])

    def test_playback_and_standalone_share_one_guard_across_requests(self):
        self.target.return_value = (vars(lan), None, "unknown")
        self.camera.return_value = "inconclusive"
        events = Mock()
        events.attach_mock(self.target, "network")
        events.attach_mock(self.camera, "lens")
        events.attach_mock(self.send, "press")
        with redirect_stdout(io.StringIO()) as out:
            projector.main(["power-on", "--allow-camera", "--for-playback"])
        result = json.loads(out.getvalue())
        self.assertEqual(result, projector.ir_result("power-on", "unknown", "inconclusive", "assumed_off"))
        self.assertEqual(events.mock_calls, [call.network(), call.lens(), call.network(),
                                             call.press(projector.packet(projector.KEYS["power"]))])
        self.assertEqual(projector.run("power-on", allow_camera=True)["outcome"], "start_pending")
        self.camera.assert_called_once()
        self.assertEqual(self.send.call_args_list, [self.power])

    def test_wake_skips_power_if_lens_is_lit_or_network_recovers_during_capture(self):
        self.camera.return_value = "projecting"
        self.assertEqual(projector.run("power-on", allow_camera=True)["outcome"], "skip_power")
        self.camera.return_value = "inconclusive"
        for state, expected in [("on", "already_on"), ("warming", "transition"), ("cooling", "transition")]:
            with patch.object(projector, "power_status", return_value=state) as recheck:
                result = projector.run("power-on", allow_camera=True)
            recheck.assert_called_once()
            self.assertEqual((result["before"], result["outcome"]), (state, expected))
            self.assertTrue(projector.valid_power_result(result, "power-on", True))
            self.assertFalse(projector.valid_power_result(result, "power-on", False))
        self.discover.assert_not_called()

    def test_standalone_lost_ir_reply_verifies_without_repeating_power_or_camera(self):
        self.camera.return_value = "unavailable"
        self.send.side_effect = TimeoutError("private")
        with patch.object(projector, "power_status", side_effect=["unknown", "warming", "on"]), \
                patch.object(projector.time, "sleep"), redirect_stdout(io.StringIO()) as out:
            projector.main(["power-on", "--allow-camera", "--verify"])
        receipt = json.loads(out.getvalue())
        self.assertEqual(receipt.pop("verification")["outcome"], "on")
        self.assertEqual(receipt["outcome"], "uncertain")
        self.assertEqual(receipt["acknowledged_presses"], 0)
        self.assertTrue(projector.valid_power_result(receipt, "power-on", True))
        self.assertFalse(projector.valid_power_result(receipt, "power-on", False))
        self.camera.assert_called_once()
        self.assertEqual(self.send.call_args_list, [self.power])

    def test_stale_lease_and_fresh_standby_wake_once_with_guard(self):
        self.assertFalse(projector.run("power-on")["attempted"])
        self.camera.assert_not_called()
        self.connect.reset_mock()
        result = projector.run("power-on", allow_camera=True)
        self.assertEqual(result, projector.ir_result("power-on", "unknown", "standby", "assumed_off"))
        self.assertTrue(projector.valid_power_result(result, "power-on", True))
        self.assertFalse(projector.valid_power_result(result, "power-on", False))
        for change in [dict(camera="projecting"), dict(evidence="recent"), dict(acknowledged_presses=True),
                       dict(extra="private"), dict(before="on")]:
            self.assertFalse(projector.valid_power_result(dict(result, **change), "power-on", True))
        self.assertEqual(self.connect.call_count, 2)
        self.assertEqual(projector.run("power-on", allow_camera=True)["outcome"], "start_pending")
        self.camera.assert_called_once_with()
        self.discover.assert_called_once_with()
        self.assertLess(self.discover.return_value.timeout, 1)
        self.assertEqual(self.send.call_args_list, [self.power])

    def test_expired_lease_and_lost_ir_ack_cannot_replay_a_wake(self):
        self.target.return_value = (vars(lan), None, "absent")
        self.send.side_effect = TimeoutError("private")
        result = projector.run("power-on", allow_camera=True)
        self.assertEqual(result, projector.ir_result("power-on", "unknown", "standby", "assumed_off",
                                                     outcome="uncertain", acknowledged_presses=0))
        self.assertEqual(projector.run("power-on", allow_camera=True)["outcome"], "start_pending")
        self.connect.assert_not_called()
        self.camera.assert_called_once()
        self.assertEqual(self.send.call_args_list, [self.power])

    def test_camera_opt_out_blocks_ambiguous_wake_even_on_lookup_errors(self):
        first = self.target.return_value
        for target in (first, (vars(lan), first[1], "recent"), (vars(lan), None, "unknown"),
                       (vars(lan), None, "absent"), OSError("private")):
            self.target.side_effect = [target]
            self.assertFalse(projector.run("power-on")["attempted"])
        self.target.side_effect = None
        for failure in (ConnectionRefusedError(), PermissionError(), OSError("private")):
            self.connect.side_effect = failure
            self.assertFalse(projector.run("power-on")["attempted"])
        self.camera.assert_not_called()
        self.discover.assert_not_called()

    def test_network_recovers_during_capture_only_reads_status(self):
        connection = self.connect.return_value
        self.connect.side_effect = [TimeoutError, connection]
        device = connection.__enter__.return_value
        device.recv.side_effect = io.BytesIO(lan.CONNECT + b"\x20\x00PWR=01\r:").read
        self.assertFalse(projector.run("power-on", allow_camera=True)["attempted"])
        self.assertEqual(device.sendall.call_args_list, [call(lan.CONNECT + b"\x00\x00"), call(b"PWR?\r")])
        self.discover.assert_not_called()

    def test_cancelled_request_or_stalled_bridge_cannot_send(self):
        active = self.enterContext(patch.object(projector, "caller_active", return_value=True))

        def cancel():
            active.return_value = False
            return "standby"

        self.camera.side_effect = cancel
        self.assertFalse(projector.run("power-on", allow_camera=True)["attempted"])
        self.discover.assert_not_called()
        self.camera.side_effect = None
        active.return_value = True
        with patch.object(projector.time, "monotonic", return_value=0) as clock:
            def stall():
                clock.return_value = 31
                return self.discover.return_value

            self.discover.side_effect = stall
            self.assertFalse(projector.run("power-on", allow_camera=True)["attempted"])
        self.discover.assert_called_once()
        self.send.assert_not_called()

    def test_confirmed_status_without_ready_prompt_can_fall_back_without_camera(self):
        self.connect.side_effect = None
        device = self.connect.return_value.__enter__.return_value
        data = lan.CONNECT + b"\x20\x00PWR=04\r"
        response = [data[:16], *(bytes([c]) for c in data[16:])]
        device.recv.side_effect = [*response, b"", *response]
        result = projector.run("power-on")
        self.assertEqual(result, projector.ir_result("power-on", "standby", "skipped", "reply"))
        self.assertTrue(projector.valid_power_result(result, "power-on", False))
        self.assertEqual(device.sendall.call_args_list, [call(lan.CONNECT + b"\x00\x00"), call(b"PWR?\r")] * 2)
        self.camera.assert_not_called()
        self.assertEqual(self.send.call_args_list, [self.power])

    def test_camera_after_shutdown_cannot_enable_ir_or_capture_before_a_write(self):
        self.target.return_value = (vars(lan), "192.168.1.9", "recent")
        self.camera.return_value = "projecting"
        with patch.object(projector, "verify_power") as verify, redirect_stdout(io.StringIO()) as out:
            projector.main(["power-off", "--verify", "--camera-after-shutdown"])
        self.assertEqual(json.loads(out.getvalue()), projector.lan_result("power-off", "unknown", "unavailable"))
        self.camera.assert_not_called()
        self.discover.assert_not_called()
        verify.assert_not_called()

    def test_shutdown_still_requires_matching_recent_traffic_after_capture(self):
        first = (vars(lan), "192.168.1.9", "recent")
        self.camera.return_value = "projecting"
        for change in ((vars(lan), first[1], "quiet"), (vars(lan), "192.168.1.10", "recent"),
                       (vars(lan), None, "unknown"), (vars(lan), None, "absent"), OSError("private")):
            self.target.side_effect = [first, change]
            self.assertFalse(projector.run("power-off", allow_camera=True)["attempted"])
        self.discover.assert_not_called()

    def test_ir_shutdown_requires_on_evidence_and_takes_no_second_still(self):
        self.target.return_value = (vars(lan), "192.168.1.9", "recent")
        self.assertFalse(projector.run("power-off")["attempted"])
        self.camera.assert_not_called()
        self.assertFalse(projector.run("power-off", allow_camera=True)["attempted"])
        self.discover.assert_not_called()
        self.camera.reset_mock()
        self.camera.return_value = "projecting"
        with patch.object(projector.time, "sleep") as sleep, \
                patch.object(projector.time, "monotonic_ns", side_effect=[0, 0, 2_700_000_000]), \
                patch.object(projector.time, "time_ns", side_effect=[0, 2_700_000_000]), \
                patch.object(projector, "verify_power", return_value={}) as verify, redirect_stdout(io.StringIO()) as out:
            projector.main(["power-off", "--verify", "--allow-camera"])
        verify.assert_called_once_with(allow_camera=False, via_desktop=False, action="power-off", ir_wake=False)
        self.camera.assert_called_once()
        self.assertEqual(self.send.call_args_list, [call(projector.packet(projector.KEYS["esc"])), self.power, self.power])
        self.assertEqual(sleep.call_args_list, [call(0.5), call(2.7)])
        receipt = json.loads(out.getvalue())
        receipt.pop("verification")
        self.assertTrue(projector.valid_power_result(receipt, "power-off", True))
        for change in [dict(esc_acknowledged=False), dict(acknowledged_presses=1), dict(interval_ms=3001)]:
            self.assertFalse(projector.valid_power_result(dict(receipt, **change), "power-off", True))

    def test_lost_escape_ack_or_cancelled_pair_prevents_further_presses(self):
        self.target.return_value = (vars(lan), "192.168.1.9", "recent")
        self.camera.return_value = "projecting"
        self.send.side_effect = TimeoutError
        with self.assertRaisesRegex(SystemExit, "No Power sent"):
            projector.run("power-off", allow_camera=True)
        self.send.assert_called_once_with(projector.packet(projector.KEYS["esc"]))
        self.send.reset_mock()
        active = self.enterContext(patch.object(projector, "caller_active", return_value=True))

        def cancel_after_first(frame):
            if frame == projector.packet(projector.KEYS["power"]):
                active.return_value = False

        self.send.side_effect = cancel_after_first
        with patch.object(projector.time, "sleep"), self.assertRaisesRegex(SystemExit, "Second press skipped"):
            projector.run("power-off", allow_camera=True)
        self.assertEqual(self.send.call_args_list, [call(projector.packet(projector.KEYS["esc"])), self.power])


class ViewingTests(unittest.TestCase):
    def setUp(self):
        self.desktop = self.enterContext(patch.object(projector, "desktop"))
        self.verify = self.enterContext(patch.object(projector, "verify_power", return_value={"outcome": "on"}))
        self.process = self.enterContext(patch.object(projector.subprocess, "run"))
        self.process.return_value.returncode = 0
        self.direct = self.enterContext(patch.object(projector, "run"))
        self.addCleanup(self.direct.assert_not_called)

    def invoke(self, *args):
        with redirect_stdout(io.StringIO()) as out:
            projector.main(list(args))
        return json.loads(out.getvalue())

    def test_on_prepares_only_ambeo_and_verifies_one_guarded_wake(self):
        self.desktop.return_value = projector.ir_result("power-on", "unknown", "inconclusive", "assumed_off")
        result = self.invoke("on", "--allow-camera")
        self.assertEqual(result["audio"], "ambeo_ready")
        self.assertEqual(result["verification"]["outcome"], "on")
        self.desktop.assert_called_once_with("power-on", allow_camera=True)
        self.verify.assert_called_once_with(allow_camera=False, via_desktop=True, action="power-on", ir_wake=True)
        self.process.assert_called_once()
        self.assertEqual(self.process.call_args.args[0], [
            sys.executable, "-I", "-B", str(Path(projector.__file__).with_name("youtube.py")), "audio"])

    def test_on_reuses_lit_display_and_reports_audio_failure_separately(self):
        self.process.side_effect = subprocess.TimeoutExpired("audio", 42)
        for state, outcome in [("on", "already_on"), ("warming", "transition"),
                               ("unknown", "skip_power"), ("unknown", "start_pending")]:
            self.desktop.return_value = projector.lan_result("power-on", state, outcome)
            result = self.invoke("on")
            self.assertEqual((result["outcome"], result["audio"]), (outcome, "unverified"))
        self.assertEqual(self.desktop.call_args_list, [call("power-on", allow_camera=False)] * 4)
        self.assertEqual(self.process.call_count, 4)
        self.verify.assert_not_called()

    def test_failed_start_and_cooldown_skip_routing(self):
        for state, outcome in [("cooling", "transition"), ("unknown", "blocked"),
                               ("unknown", "unavailable"), ("standby", "rejected")]:
            self.desktop.return_value = projector.lan_result("power-on", state, outcome)
            self.assertEqual(self.invoke("on")["audio"], "skipped")
        self.process.assert_not_called()

    def test_off_stops_source_before_terminal_and_keeps_lamp_check_separate(self):
        self.process.return_value.stdout = "closed\n"
        self.desktop.return_value = projector.lan_result("power-off", "on", "acknowledged")
        self.verify.return_value = {"outcome": "likely_off"}
        order = Mock()
        order.attach_mock(self.process, "media")
        order.attach_mock(self.desktop, "power")
        order.attach_mock(self.verify, "check")
        result = self.invoke("off", "--camera-after-shutdown")
        self.assertEqual(result["playback"], "closed")
        self.assertEqual(result["verification"]["outcome"], "likely_off")
        self.assertEqual(order.mock_calls, [
            call.media(["/usr/bin/swift", str(Path(projector.__file__).with_name("finish.swift")), "close"],
                       capture_output=True, text=True, timeout=12),
            call.power("power-off", allow_camera=False),
            call.check(allow_camera=True, via_desktop=True, action="power-off", ir_wake=False)])

    def test_off_handles_already_off_no_match_and_helper_errors_without_retry(self):
        self.process.side_effect = [subprocess.CompletedProcess([], 0, "no_match"),
                                    subprocess.TimeoutExpired("swift", 12),
                                    subprocess.CompletedProcess([], 0, "private detail")]
        for expected in ("no_match", "unverified", "unverified"):
            self.desktop.return_value = projector.lan_result("power-off", "standby", "already_off")
            result = self.invoke("off")
            self.assertEqual(result["playback"], expected)
            self.assertNotIn("private", str(result))
        self.assertEqual(self.desktop.call_args_list, [call("power-off", allow_camera=False)] * 3)
        self.assertEqual(self.process.call_count, 3)
        self.verify.assert_not_called()

    def test_keep_open_never_requests_close_or_accepts_a_close_receipt(self):
        self.process.return_value.stdout = "paused"
        self.desktop.return_value = projector.lan_result("power-off", "unknown", "unavailable")
        self.assertEqual(self.invoke("off", "--keep-open")["playback"], "paused")
        self.process.return_value.stdout = "closed"
        self.assertEqual(self.invoke("finish", "--keep-open"), {"playback": "unverified"})
        self.assertEqual([args.args[0][-1] for args in self.process.call_args_list], ["pause", "pause"])
        self.desktop.assert_called_once_with("power-off", allow_camera=False)

    def test_invalid_media_and_camera_combinations_are_inert(self):
        for argv in (["on", "--keep-open"], ["on", "--camera-after-shutdown"],
                     ["off", "--for-playback"], ["finish", "--allow-camera"], ["finish", "--verify"],
                     ["off", "--allow-camera", "--camera-after-shutdown"], ["power-status", "--keep-open"]):
            with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                self.invoke(*argv)
        self.desktop.assert_not_called()
        self.process.assert_not_called()

    def test_overlapping_session_cannot_close_another_tab_or_send_power(self):
        with Path(projector.__file__).with_name("finish.swift").open("rb") as other:
            projector.fcntl.flock(other, projector.fcntl.LOCK_EX | projector.fcntl.LOCK_NB)
            with self.assertRaisesRegex(SystemExit, "active"):
                self.invoke("off")
        self.process.assert_not_called()
        self.desktop.assert_not_called()


class WifiTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.binding = Path(directory.name) / "test.sha256"
        self.binding.write_bytes(b"ab" * 32 + b"\n")
        self.binding.chmod(0o600)
        self.enterContext(patch.object(projector, "WIFI_BINDING", self.binding))
        self.reader = self.enterContext(patch.object(projector.subprocess, "run"))

    def test_only_an_exact_reader_result_is_evidence(self):
        for output, expected in [(b"present\n", "present"), (b"absent\n", "absent"),
                                 (b"absent\nprivate", "unavailable"), (b"", "unavailable"),
                                 (b"unavailable\n", "unavailable")]:
            with self.subTest(output=output), patch.object(projector, "camera_match") as camera, \
                    patch.object(projector, "find_bridge") as bridge:
                self.reader.reset_mock()
                self.reader.return_value.stdout = output
                self.assertEqual(projector.run("wifi-status"),
                                 dict(wifi=expected, sent=None, projector_power="unknown"))
                self.reader.assert_called_once_with(
                    ["/usr/bin/swift", str(Path(projector.__file__).with_name("wifi.swift"))],
                    input=bytes.fromhex("ab" * 32), capture_output=True, check=True, timeout=15)
                camera.assert_not_called()
                bridge.assert_not_called()

    def test_unavailable_or_untrusted_binding_never_scans(self):
        self.binding.chmod(0o644)
        self.assertEqual(projector.wifi_status(), "unavailable")
        self.binding.chmod(0o600)
        for content in (b"", b"x" * 64, b"01" * 33, b"ab" * 32 + b"\n\n"):
            self.binding.write_bytes(content)
            self.assertEqual(projector.wifi_status(), "unavailable")
        target = self.binding.with_name("other")
        self.binding.rename(target)
        self.assertEqual(projector.wifi_status(), "unavailable")
        target.write_bytes(b"ab" * 32)
        self.binding.symlink_to(target)
        self.assertEqual(projector.wifi_status(), "unavailable")
        self.reader.assert_not_called()

    def test_scan_errors_are_private_and_never_count_as_absent(self):
        for failure in (subprocess.TimeoutExpired("private", 15), OSError("private"),
                        subprocess.CalledProcessError(1, "private", output=b"absent\n")):
            self.reader.side_effect = failure
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                projector.main(["wifi-status"])
            self.assertEqual(json.loads(out.getvalue())["wifi"], "unavailable")
            self.assertNotIn("private", out.getvalue() + err.getvalue())

    def test_parked_quick_enrollment_blocks_even_a_leftover_active_binding(self):
        self.binding.with_suffix(".quick.sha256").touch(mode=0o600)
        self.assertEqual(projector.wifi_status(), "unavailable")
        self.reader.assert_not_called()


@unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/swift").is_file(), "macOS Swift")
class WifiSwiftTests(unittest.TestCase):
    def test_swift_exact_match_and_unusable_scans_offline(self):
        reader = Path(projector.__file__).with_name("wifi.swift").read_text()
        self.assertNotIn("cachedScanResults", reader)
        harness = """
        let target = Data(SHA256.hash(data: Data("test-name".utf8)))
        func label(_ s: String) -> (String?, Data?) { (s, Data(s.utf8)) }
        let exact = label("test-name"), other = label("other"), hidden = label("<hidden>")
        let cases: [([(String?, Data?)], Double, String)] = [
            ([exact, other], 6.5, "present"),
            ([label("test-name-longer"), label("Test-name")], 6.5, "absent"),
            ([exact, exact], 6.5, "unavailable"),
            ([], 6.5, "unavailable"),
            ([(nil, nil), hidden, label(""), label("Hidden Network")], 6.5, "unavailable"),
            ([label("<redacted>"), other], 6.5, "unavailable"),
            ([("test-name", nil)], 6.5, "unavailable"),
            ([("test-name", nil), other], 6.5, "unavailable"),
            ([other], 0.65, "unavailable"),
            ([other], 6.5, "absent")
        ]
        for (labels, elapsed, expected) in cases {
            precondition(classify(labels, target: target, elapsed: elapsed) == expected)
        }
        print("ok")
        """
        # The production entry point is compiled out. No interface or camera is touched.
        result = subprocess.run(["/usr/bin/swift", "-D", "OFFLINE_TEST", "-"],
                                input=reader + "\n" + harness, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "ok\n")


class ProjectorTests(unittest.TestCase):
    def setUp(self):
        self.bridge = Mock(mac=bytes.fromhex(projector.BRIDGE_MAC), devtype=0x5213,
                           host=("192.168.1.56", 80), is_locked=False)
        self.bridge.auth.return_value = True
        self.config = patch.object(projector.subprocess, "check_output", return_value=(
            "inet 192.168.1.9 netmask 0xffffff00 broadcast 192.168.1.255"
        ))
        self.config.start()
        self.addCleanup(self.config.stop)
        projector.broadlink.discover.reset_mock()
        projector.broadlink.discover.return_value = [self.bridge]

    def test_status_never_sends_or_assumes_power(self):
        self.assertIsNone(projector.run("status")["sent"])
        self.assertEqual(projector.run("status")["projector_power"], "unknown")
        self.bridge.send_data.assert_not_called()

    def test_refuses_unknown_ambiguous_or_locked_bridge(self):
        for devices in ([], [self.bridge, self.bridge], [Mock(mac=bytes(6))]):
            projector.broadlink.discover.return_value = devices
            with self.assertRaises(SystemExit):
                projector.run("power")
        projector.broadlink.discover.return_value = [self.bridge]
        self.bridge.is_locked = True
        with self.assertRaises(SystemExit):
            projector.run("power")
        self.bridge.auth.assert_not_called()
        self.bridge.send_data.assert_not_called()

    def test_no_ir_after_failed_auth(self):
        self.bridge.auth.return_value = False
        with self.assertRaises(SystemExit):
            projector.run("menu")
        self.bridge.send_data.assert_not_called()

    def test_timeout_does_not_repeat(self):
        self.bridge.send_data.side_effect = TimeoutError()
        with self.assertRaisesRegex(SystemExit, "uncertain"):
            projector.run("power")
        self.assertLess(self.bridge.timeout, 1)
        self.bridge.send_data.assert_called_once()

    def test_shutdown_uses_one_bridge_and_counts_ack_time_toward_gap(self):
        clock = Mock()
        elapsed = 0
        sends = []

        def advance(seconds):
            nonlocal elapsed
            elapsed += round(seconds * 1_000_000_000)

        def acknowledge(frame):
            sends.append((elapsed, frame, self.bridge.timeout))
            advance(0.45)

        clock.monotonic_ns.side_effect = lambda: elapsed
        clock.time_ns.side_effect = lambda: 100_000_000_000 + elapsed
        clock.sleep.side_effect = advance
        self.bridge.send_data.side_effect = acknowledge
        with patch.object(projector, "time", clock), redirect_stdout(io.StringIO()) as out:
            projector.main(["shutdown"])
        projector.broadlink.discover.assert_called_once()
        self.bridge.auth.assert_called_once_with()
        power = projector.packet(0x90)
        self.assertEqual(sends, [(0, power, 0.7), (2_700_000_000, power, 0.7)])
        clock.sleep.assert_called_once_with(2.25)
        self.assertEqual(json.loads(out.getvalue()), dict(
            bridge="online", projector_power="unknown", sent="shutdown",
            acknowledged_presses=2, interval_ms=2700))

    def test_shutdown_rejects_failed_auth_before_sending(self):
        self.bridge.auth.return_value = False
        with self.assertRaisesRegex(SystemExit, "authentication failed"):
            projector.run("shutdown")
        self.bridge.send_data.assert_not_called()

    def test_lan_failure_is_distinct_from_uncertain_ir_delivery(self):
        with patch.object(projector.broadlink, "discover", side_effect=OSError("No route to host")):
            with self.assertRaisesRegex(SystemExit, "Bridge unavailable.*No IR sent"):
                projector.main(["shutdown"])
        self.bridge.send_data.assert_not_called()

    def test_first_press_failure_never_sends_confirmation(self):
        for failure in (TimeoutError(), OSError(), KeyboardInterrupt()):
            self.bridge.send_data.reset_mock()
            self.bridge.send_data.side_effect = failure
            with self.subTest(error=type(failure)), patch.object(projector, "time") as clock:
                with self.assertRaisesRegex(SystemExit, "First Power press uncertain.*skipped"):
                    projector.run("shutdown")
                clock.sleep.assert_not_called()
                self.bridge.send_data.assert_called_once_with(projector.packet(0x90))

    def test_uncertain_confirmation_never_sends_a_third_press(self):
        self.bridge.send_data.side_effect = [None, TimeoutError()]
        with patch.object(projector, "time") as clock:
            clock.monotonic_ns.side_effect = [0, 20_000_000, 2_705_000_000]
            clock.time_ns.side_effect = [0, 2_705_000_000]
            with self.assertRaisesRegex(SystemExit, "acknowledged.*Second press uncertain"):
                projector.run("shutdown")
        self.assertEqual(self.bridge.send_data.call_count, 2)
        self.bridge.auth.assert_called_once_with()

    def test_shutdown_aborts_if_the_confirmation_window_is_missed(self):
        for ack, elapsed, wall in [
            (20, 3001, 3001),  # stalled between presses
            (20, 2700, 15000),  # system sleep paused the monotonic clock
            (20, 2500, 2500),  # wait returned too early
            (4000, 4000, 4000),  # first acknowledgement already late
        ]:
            self.bridge.send_data.reset_mock()
            with self.subTest(ack=ack, elapsed=elapsed, wall=wall), patch.object(projector, "time") as clock:
                clock.monotonic_ns.side_effect = [0, ack * 1_000_000, elapsed * 1_000_000]
                clock.time_ns.side_effect = [0, wall * 1_000_000]
                with self.assertRaisesRegex(SystemExit, "acknowledged.*skipped"):
                    projector.run("shutdown")
                self.bridge.send_data.assert_called_once()
                if ack > 2700:
                    clock.sleep.assert_not_called()

    def test_interrupt_skips_confirmation_and_releases_lock(self):
        with patch.object(projector.time, "sleep", side_effect=KeyboardInterrupt):
            with self.assertRaisesRegex(SystemExit, "acknowledged.*skipped"):
                projector.run("shutdown")
        self.bridge.send_data.assert_called_once()
        self.assertIsNone(projector.run("status")["sent"])

    def test_overlapping_ir_is_rejected_instead_of_queued(self):
        def overlap(_seconds):
            for key in ("power", "menu", "shutdown", *projector.LAN_ACTIONS):
                with self.assertRaisesRegex(SystemExit, "Another Epson command"):
                    projector.run(key)

        with patch.object(projector, "time") as clock:
            clock.monotonic_ns.side_effect = [0, 100_000_000, 2_710_000_000]
            clock.time_ns.side_effect = [0, 2_710_000_000]
            clock.sleep.side_effect = overlap
            self.assertEqual(projector.run("shutdown")["interval_ms"], 2710)
        projector.broadlink.discover.assert_called_once()
        self.assertEqual(self.bridge.send_data.call_count, 2)

    def test_help_and_malformed_shutdown_requests_do_not_contact_bridge(self):
        for args in (["shutdown", "--help"], ["shut"], ["shutdown", "power"],
                     ["shutdown", "--allow-camera"], ["power", "--verify"],
                     ["--desktop", "startup", "--verify"], ["shutdown", "--ver"],
                     ["shutdown", "--interval", "0"], ["shutdown", "--desk"]):
            with self.subTest(args=args), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    projector.main(args)
        projector.broadlink.discover.assert_not_called()
        self.bridge.send_data.assert_not_called()

    def test_single_frame_matches_learned_buttons(self):
        learned = {
            "power": "8355906f",
            "menu": "83559a65",
            "home": "8355956a",
            "esc": "8355847b",
            "enter": "8355857a",
            "up": "8355b04f",
            "right": "8355b14e",
            "down": "8355b24d",
            "left": "8355b34c",
            "hdmi-video": "8355708f",
            "source-search": "83558c73",
            "av-mute": "8355936c",
            "freeze": "8355926d",
        }
        self.assertEqual(len(set(projector.KEYS.values())), len(projector.KEYS))
        for key, expected in learned.items():
            self.bridge.send_data.reset_mock()
            self.assertEqual(projector.run(key)["sent"], key)
            self.bridge.send_data.assert_called_once()
            frame = self.bridge.send_data.call_args.args[0]
            self.assertEqual(len(frame), 68)
            self.assertEqual(frame[:2], (9000, 4500))
            bits = frame[3:66:2]
            data = sum((v > 1200) << i for i, v in enumerate(bits))
            self.assertEqual(data.to_bytes(4, "little").hex(), expected)


class PowerVerificationTests(unittest.TestCase):
    def setUp(self):
        self.suspended = self.enterContext(patch.object(projector, "quick_suspended", return_value=False))
        self.clock = self.enterContext(patch.object(projector, "time"))
        self.now = 0
        self.clock.monotonic.side_effect = lambda: self.now
        self.clock.time.side_effect = lambda: 1000 + self.now
        self.clock.sleep.side_effect = self.advance
        self.wifi = self.enterContext(patch.object(projector, "wifi_status"))
        self.camera = self.enterContext(patch.object(projector, "camera_match"))
        self.bridge = self.enterContext(patch.object(projector, "find_bridge"))
        self.addCleanup(self.bridge.assert_not_called)

    def advance(self, seconds):
        self.now += seconds

    def test_ir_wake_waits_for_radio_rejoin_and_only_reads_status(self):
        receipt = projector.ir_result("power-on", "unknown", "standby", "assumed_off")
        responses = [receipt, dict(projector_power="unknown", sent=None), dict(projector_power="on", sent=None)]
        with patch.object(projector, "desktop", side_effect=responses) as desktop, redirect_stdout(io.StringIO()) as out:
            projector.main(["--desktop", "power-on", "--verify", "--allow-camera"])
        result = json.loads(out.getvalue())
        self.assertEqual(result["transport"], "ir")
        self.assertEqual(result["verification"]["outcome"], "on")
        self.assertEqual(self.clock.sleep.call_args_list, [call(30), call(35)])
        self.assertEqual(desktop.call_args_list, [call("power-on", allow_camera=True),
                                                  call("power-status"), call("power-status")])
        self.camera.assert_not_called()

    def test_playback_verification_distinguishes_failed_wake_from_silence_without_retry(self):
        for last, expected in [("standby", "still_off"), ("unknown", "inconclusive")]:
            self.now = 0
            responses = [projector.ir_result("power-on", "unknown", "inconclusive", "assumed_off"),
                         dict(projector_power="unknown", sent=None), dict(projector_power=last, sent=None)]
            with patch.object(projector, "desktop", side_effect=responses) as desktop, \
                    redirect_stdout(io.StringIO()) as out:
                projector.main(["--desktop", "power-on", "--allow-camera", "--for-playback", "--verify"])
            self.assertEqual(json.loads(out.getvalue())["verification"]["outcome"], expected)
            self.assertEqual(self.now, 65)
            self.assertEqual(desktop.call_args_list, [call("power-on", allow_camera=True),
                                                      call("power-status"), call("power-status")])
        self.camera.assert_not_called()

    def test_discrete_commands_verify_with_status_only_and_no_automatic_camera(self):
        for action, before, readings, outcome in [
                ("power-off", "on", ["standby"], "likely_off"),
                ("power-off", "on", ["unknown", "unknown"], "inconclusive"),
                ("power-on", "standby", ["warming", "on"], "on"),
                ("power-on", "standby", ["unknown", "standby"], "still_off")]:
            self.now = 0
            replies = [projector.lan_result(action, before, "uncertain"),
                       *(dict(projector_power=p, sent=None) for p in readings)]
            with patch.object(projector, "desktop", side_effect=replies) as desktop, \
                    redirect_stdout(io.StringIO()) as out:
                projector.main(["--desktop", action, "--verify"])
            result = json.loads(out.getvalue())
            self.assertEqual(result["outcome"], "uncertain")
            self.assertEqual(result["verification"]["outcome"], outcome)
            self.assertEqual(self.now, 15 * len(readings))
            self.assertEqual(desktop.call_args_list, [call(action, allow_camera=False)]
                             + [call("power-status")] * len(readings))
        self.camera.assert_not_called()
        self.wifi.assert_not_called()

    def test_shutdown_camera_follows_unresolved_status_checks_only(self):
        self.camera.return_value = "standby"
        for receipt, readings, expected in [
                ("acknowledged", ["unknown", "unknown"], "likely_off"),
                ("uncertain", ["unknown", "unknown"], "likely_off"),
                ("acknowledged", ["on", "unknown"], "inconclusive"),
                ("acknowledged", ["standby"], "likely_off"),
                ("acknowledged", ["unknown", "cooling"], "transition"),
                ("acknowledged", ["unknown", "on"], "still_on")]:
            with self.subTest(receipt=receipt, readings=readings):
                self.now = 0
                self.clock.sleep.reset_mock()
                self.camera.reset_mock()
                replies = [projector.lan_result("power-off", "on", receipt),
                           *(dict(projector_power=p, sent=None) for p in readings)]
                with patch.object(projector, "desktop", side_effect=replies) as desktop, \
                        redirect_stdout(io.StringIO()) as out:
                    projector.main(["--desktop", "power-off", "--verify", "--camera-after-shutdown"])
                result = json.loads(out.getvalue())
                self.assertEqual(result["outcome"], receipt)
                self.assertEqual(result["camera"], "skipped")
                self.assertEqual(result["verification"]["outcome"], expected)
                self.assertEqual(desktop.call_args_list, [call("power-off", allow_camera=False)]
                                 + [call("power-status")] * len(readings))
                if readings[-1] == "unknown":
                    self.camera.assert_called_once_with()
                    self.assertEqual(self.clock.sleep.call_args_list, [call(15), call(15), call(10)])
                    self.assertEqual(result["verification"]["camera"], "standby")
                else:
                    self.camera.assert_not_called()

    def test_camera_after_acknowledged_ir_pair_never_sends_another_key(self):
        pair = dict(bridge="online", projector_power="unknown", sent="shutdown",
                    acknowledged_presses=2, interval_ms=2707)
        self.camera.return_value = "projecting"
        self.wifi.side_effect = ["unavailable", "unavailable"]
        with patch.object(projector, "desktop", return_value=pair) as desktop, redirect_stdout(io.StringIO()) as out:
            projector.main(["--desktop", "shutdown", "--verify", "--camera-after-shutdown"])
        desktop.assert_called_once_with("shutdown", allow_camera=False)
        self.assertEqual(self.now, 40)
        self.camera.assert_called_once_with()
        self.assertEqual(json.loads(out.getvalue())["verification"]["outcome"], "still_projecting")

    def test_network_verification_only_calls_desktop_status_after_the_pair(self):
        pair = dict(bridge="online", projector_power="unknown", sent="shutdown",
                    acknowledged_presses=2, interval_ms=2707)
        for states, expected in [(["standby"], "likely_off"), (["on", "on"], "still_on"),
                                 (["on", "cooling"], "transition"), (["unknown", "unknown"], "inconclusive")]:
            self.now = 0
            replies = [pair.copy(), *(dict(projector_power=p, sent=None) for p in states)]
            with patch.object(projector, "binding_present", return_value=True), \
                    patch.object(projector, "desktop", side_effect=replies) as desktop, \
                    redirect_stdout(io.StringIO()) as out:
                projector.main(["--desktop", "shutdown", "--verify"])
            receipt = json.loads(out.getvalue())
            check = receipt.pop("verification")
            self.assertEqual(receipt, pair)
            self.assertEqual(check["power"], states)
            self.assertEqual(check["outcome"], expected)
            self.assertEqual(self.now, 15 * len(states))
            self.assertEqual(desktop.call_args_list, [call("shutdown", allow_camera=False)]
                             + [call("power-status")] * len(states))
        self.camera.assert_not_called()
        self.wifi.assert_not_called()

    def test_only_unresolved_lan_check_uses_authorized_visual_fallback(self):
        with patch.object(projector, "binding_present", return_value=True), \
                patch.object(projector, "power_status", side_effect=["on", "on", "on", "unknown"]):
            self.assertEqual(projector.verify_power(allow_camera=True)["outcome"], "still_on")
            self.camera.assert_not_called()
            self.camera.return_value = "standby"
            result = projector.verify_power(allow_camera=True)
            self.assertEqual(result["outcome"], "inconclusive")
            self.assertEqual(result["reason"], "conflicting_evidence")
            self.camera.assert_called_once_with()
            self.wifi.assert_not_called()

    def test_suspended_quick_mode_never_treats_loss_of_broadcast_as_standby(self):
        self.suspended.return_value = True
        result = projector.verify_power(allow_camera=False)
        self.assertEqual(result, dict(wifi=[], camera="skipped", outcome="inconclusive",
                                      reason="quick_mode_suspended"))
        self.assertEqual(self.now, 0)
        self.camera.assert_not_called()
        self.camera.return_value = "projecting"
        self.assertEqual(projector.verify_power(allow_camera=True)["outcome"], "still_projecting")
        self.assertEqual(self.now, 40)
        self.camera.assert_called_once_with()
        self.wifi.assert_not_called()

    def test_uses_offsets_from_pair_and_stops_at_first_valid_miss(self):
        for readings in (["absent"], ["present", "absent"], ["unavailable", "absent"]):
            self.now = 0
            observed = []

            def scan():
                observed.append(self.now)
                self.advance(6.5)
                return readings[len(observed) - 1]

            self.wifi.side_effect = scan
            result = projector.verify_power(allow_camera=True)
            self.assertEqual(observed, [15, 30][:len(readings)])
            self.assertEqual(result, dict(wifi=readings, camera="skipped", outcome="likely_off"))
            self.camera.assert_not_called()

    def test_only_one_authorized_fallback_after_two_unclear_scans(self):
        for scans, lens, expected in [
            (["present", "present"], "projecting", "still_projecting"),
            (["present", "present"], "standby", "inconclusive"),
            (["unavailable", "unavailable"], "standby", "likely_off"),
            (["unavailable", "present"], "unavailable", "still_visible"),
            (["present", "unavailable"], "inconclusive", "inconclusive"),
        ]:
            with self.subTest(scans=scans, lens=lens):
                self.now = 0
                self.wifi.side_effect = scans
                self.camera.reset_mock()
                self.camera.return_value = lens
                result = projector.verify_power(allow_camera=True)
                self.assertEqual(self.now, 40)
                self.assertEqual(result["outcome"], expected)
                self.camera.assert_called_once_with()

    def test_no_camera_by_default_and_no_late_capture_after_sleep(self):
        self.wifi.return_value = "present"
        self.assertEqual(projector.verify_power(allow_camera=False)["outcome"], "still_visible")
        self.clock.time.side_effect = [1000, 1015, 1022, 1030, 1037, 1120]
        self.assertEqual(projector.verify_power(allow_camera=True)["reason"], "expired")
        self.camera.assert_not_called()

    def test_verification_is_local_after_one_desktop_pair_and_preserves_acks(self):
        pair = dict(bridge="online", projector_power="unknown", sent="shutdown",
                    acknowledged_presses=2, interval_ms=2707)
        self.wifi.side_effect = KeyboardInterrupt
        with patch.object(projector, "desktop", return_value=pair.copy()) as desktop, \
                redirect_stdout(io.StringIO()) as out:
            projector.main(["--desktop", "shutdown", "--verify", "--allow-camera"])
        desktop.assert_called_once_with("shutdown", allow_camera=False)
        receipt = json.loads(out.getvalue())
        self.assertEqual(receipt.pop("verification")["outcome"], "inconclusive")
        self.assertEqual(receipt, pair)
        self.camera.assert_not_called()

    def test_no_verification_or_repeat_after_uncertain_ir(self):
        with patch.object(projector, "desktop", side_effect=SystemExit(projector.SECOND_UNCERTAIN)) as send, \
                self.assertRaisesRegex(SystemExit, "Do not retry"):
            projector.main(["--desktop", "shutdown", "--verify", "--allow-camera"])
        send.assert_called_once()
        self.wifi.assert_not_called()
        self.camera.assert_not_called()


class StartupTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.marker = Path(temp) / "last-start"
        self.enterContext(patch.object(projector, "LAST_START", self.marker))
        self.wifi = self.enterContext(patch.object(projector, "wifi_status", return_value="absent"))
        self.capture = Mock(return_value=b"private JPEG")
        self.measure = Mock(return_value=({}, {"sample_match": "standby", "private": "private"}))
        self.load = self.enterContext(patch.object(projector.runpy, "run_path", return_value={
            "kitchen_frame": self.capture, "measure": self.measure}))
        self.discover = self.enterContext(patch.object(projector, "find_bridge"))
        self.bridge = self.discover.return_value

    def test_lan_startup_always_checks_status_first_and_never_toggles(self):
        with patch.object(projector, "binding_present", return_value=True), \
                patch.object(projector, "power_status") as status:
            for state, outcome in (("on", "skip_power"), ("standby", "confirm"),
                                   ("warming", "transition"), ("cooling", "transition")):
                status.return_value = state
                result = projector.run("startup", allow_camera=True)
                self.assertTrue(projector.valid_startup_result(result, True))
                self.assertEqual(result["projector_power"], state)
                self.assertEqual(result["outcome"], outcome)
                self.assertIsNone(result["sent"])
                self.assertFalse(projector.valid_startup_result(dict(result, sent="power"), True))
            self.capture.assert_not_called()
            status.return_value = "unknown"
            self.assertEqual(projector.run("startup")["outcome"], "confirm")
            self.capture.assert_not_called()
            self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "confirm")
            self.measure.return_value = ({}, {"sample_match": "projecting"})
            self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "skip_power")
            self.assertEqual(self.capture.call_count, 2)
            self.assertEqual(status.call_count, 7)
        self.wifi.assert_not_called()
        self.discover.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_one_confirmed_standby_press_and_no_second_press_during_warmup(self):
        with redirect_stdout(io.StringIO()) as out:
            projector.main(["startup", "--allow-camera"])
        self.assertEqual(json.loads(out.getvalue()), dict(
            wifi="absent", camera="standby", outcome="power_sent", sent="power",
            bridge="online", projector_power="unknown"))
        self.wifi.assert_called_once_with()
        self.load.assert_called_once_with(str(Path(projector.__file__).with_name("lens.py")))
        self.capture.assert_called_once_with()
        self.measure.assert_called_once_with(b"private JPEG")
        self.discover.assert_called_once_with()
        self.assertLess(self.bridge.timeout, 1)
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.marker.read_bytes(), b"")
        self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "start_pending")
        self.capture.assert_called_once_with()
        self.discover.assert_called_once_with()
        self.bridge.send_data.assert_called_once_with(projector.packet(0x90))
        os.utime(self.marker, (0, 0))
        self.assertTrue(projector.reserve_start())
        self.assertFalse(projector.reserve_start())

    def test_guard_uses_request_time_even_if_scan_crosses_the_90_second_boundary(self):
        self.marker.touch(mode=0o600)
        os.utime(self.marker, (1000, 1000))
        with patch.object(projector.time, "time", side_effect=[1089, 1096]):
            result = projector.run("startup", allow_camera=True)
        self.assertEqual(result["outcome"], "start_pending")
        self.assertTrue(projector.valid_startup_result(result, True))
        self.assertFalse(projector.valid_startup_result(dict(result, sent="power"), True))
        self.load.assert_not_called()
        self.discover.assert_not_called()
        self.assertEqual(projector.check_start_guard(1064), "recent")
        self.assertEqual(projector.check_start_guard(1090), "ready")
        self.assertEqual(projector.check_start_guard(999), "unavailable")

    def test_wifi_hit_skips_camera_and_bridge_even_when_authorized(self):
        self.wifi.return_value = "present"
        result = projector.run("startup", allow_camera=True)
        self.assertEqual(result, dict(wifi="present", camera="skipped", outcome="skip_power",
                                      sent=None, projector_power="unknown"))
        self.load.assert_not_called()
        self.discover.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_no_explicit_camera_permission_never_captures_or_sends(self):
        for wifi in ("absent", "unavailable", "present"):
            self.wifi.return_value = wifi
            result = projector.run("startup")
            self.assertIsNone(result["sent"])
            self.assertEqual(result["camera"], "skipped")
            self.assertEqual(result["outcome"], "skip_power" if wifi == "present" else "confirm")
        self.load.assert_not_called()
        self.discover.assert_not_called()

    def test_only_two_matching_signals_can_authorize_one_press(self):
        for wifi in ("absent", "unavailable"):
            for match in ("projecting", "standby", "inconclusive", None, "private"):
                if (wifi, match) == ("absent", "standby"):
                    continue
                self.capture.reset_mock()
                self.wifi.return_value = wifi
                self.measure.return_value = ({}, dict(sample_match=match))
                with self.subTest(wifi=wifi, match=match):
                    result = projector.run("startup", allow_camera=True)
                    self.assertEqual(result["outcome"], "skip_power" if match == "projecting" else "confirm")
                    self.assertIsNone(result["sent"])
                    self.assertNotIn("private", json.dumps(result))
                    self.capture.assert_called_once_with()
        self.discover.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_cleanup_or_measurement_failure_has_no_retry_or_private_output(self):
        for failure in ("capture", "measurement"):
            self.capture.reset_mock()
            self.capture.side_effect = OSError("private") if failure == "capture" else None
            self.measure.side_effect = ValueError("private")
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                projector.main(["--allow-camera", "startup"])
            self.capture.assert_called_once_with()
            self.assertNotIn("private", out.getvalue() + err.getvalue())
            self.assertEqual(json.loads(out.getvalue())["outcome"], "confirm")
            if failure == "capture":
                self.measure.assert_not_called()
        self.discover.assert_not_called()

    def test_expired_measurement_and_stalled_bridge_prevent_ir(self):
        for clock_name, values in (("time", [100, 107, 131]), ("time", [100, 107, 99]),
                                   ("monotonic", [0, 7, 17, 32]), ("monotonic", [0, 7, 17, 20, 31])):
            with self.subTest(clock=clock_name, values=values), patch.object(
                    projector.time, clock_name, side_effect=values):
                self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "confirm")
        self.bridge.send_data.assert_not_called()

    def test_guard_unavailable_and_unknown_delivery_fail_closed(self):
        self.marker.symlink_to(self.marker.with_name("missing"))
        self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "confirm")
        self.capture.assert_not_called()
        self.bridge.send_data.assert_not_called()
        self.marker.unlink()
        self.bridge.send_data.side_effect = TimeoutError("private")
        with self.assertRaisesRegex(SystemExit, "uncertain.*Do not retry"):
            projector.run("startup", allow_camera=True)
        self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "start_pending")
        self.capture.assert_called_once_with()
        self.bridge.send_data.assert_called_once()

    def test_scan_and_measurement_share_ir_lock(self):
        def competing_requests():
            for action in ("power", "startup", "shutdown"):
                with self.assertRaisesRegex(SystemExit, "Another Epson command"):
                    projector.run(action, allow_camera=True)
            return "absent"

        self.wifi.side_effect = competing_requests
        def capture():
            competing_requests()
            return b"private JPEG"

        self.capture.side_effect = capture
        self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "power_sent")
        self.bridge.send_data.assert_called_once()

    def test_cancelled_desktop_request_cannot_send_after_capture(self):
        with chdir(self.marker.parent), patch.dict(os.environ, CABIN_PROJECTOR_DESKTOP_START="1"):
            with self.assertRaisesRegex(SystemExit, "request ended"):
                projector.run("startup", allow_camera=True)
            self.wifi.assert_not_called()
            with Path("started").open("wb") as owner:
                projector.fcntl.flock(owner, projector.fcntl.LOCK_EX | projector.fcntl.LOCK_NB)

                def cancel():
                    owner.close()
                    return b"private JPEG"

                self.capture.side_effect = cancel
                result = projector.run("startup", allow_camera=True)
                self.assertEqual(result["outcome"], "confirm")
                self.capture.assert_called_once_with()
                self.discover.assert_not_called()
                self.assertFalse(projector.caller_active())

    def test_invalid_invocations_are_inert(self):
        for argv in (["wifi-status", "--allow-camera"], ["power", "--allow-camera"],
                     ["power-off", "--camera-after-shutdown"], ["shutdown", "--camera-after-shutdown"],
                     ["power-on", "--verify", "--camera-after-shutdown"], ["power-status", "--camera-after-shutdown"],
                     ["power-off", "--verify", "--allow-camera", "--camera-after-shutdown"],
                     ["power-on", "--for-playback"], ["power-off", "--allow-camera", "--for-playback"],
                     ["startup", "--allow-camera", "--for-playback"], ["power-status", "--for-playback"],
                     ["power-status", "--verify"], ["power-status", "--allow-camera"],
                     ["power-off", "--allow"], ["power-on", "--allow"], ["power-on", "power-off"],
                     ["startup", "--allow"], ["--desktop", "startup", "--help"],
                     ["startup", "power"], ["startup", "--allow-camera", "Kitchen"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                projector.main(argv)
        self.wifi.assert_not_called()
        self.load.assert_not_called()
        self.discover.assert_not_called()


class DesktopTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "macOS JavaScript for Automation")
    def test_window_cleanup_requires_one_exact_completed_tab(self):
        source = Path(projector.__file__).with_name("close-window.js").read_text()
        # Use the decision function without the real Terminal entry point.
        script = source.split("function run(")[0] + """
        function run() {
            const title = "epson-1ab_2345.command";
            function check(options) {
                let closed = 0, waited = 0;
                const tab = {
                    customTitle: () => options.title || title,
                    busy: () => waited < (options.busy || 0),
                    processes: () => options.processes || []
                };
                const win = {id: () => 7, tabs: () => options.closed ? null : options.shared ? [tab, tab] : [tab],
                             close: () => closed++};
                const terminal = {running: () => true, windows: {
                    whose: () => () => options.duplicate ? [win, win] : [win],
                    byId: id => id === 7 ? win : null
                }};
                closeFinishedWindow(terminal, options.request || title, () => waited++);
                return closed;
            }
            return JSON.stringify([{}, {busy: 2}, {busy: 100}, {processes: ["zsh"]},
                {shared: true}, {closed: true}, {duplicate: true}, {title: "other"}, {request: "epson.command"}
            ].map(check));
        }
        """
        result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-"], input=script,
                                capture_output=True, text=True, timeout=5, check=True)
        self.assertEqual(json.loads(result.stdout), [1, 1, 0, 0, 0, 0, 0, 0, 0])

    def test_desktop_status_only_accepts_known_power_states_without_other_data(self):
        valid = dict(projector_power="on", sent=None)
        for response in (valid, dict(valid, sent="power"), dict(valid, extra="private"), {}):
            def respond(argv, **kwargs):
                command = Path(argv[-1])
                self.assertEqual(command.read_text().count("cabin-projector power-status >"), 1)
                command.with_name("done").write_text(json.dumps(response))

            with patch.object(projector.subprocess, "run", side_effect=respond) as launch:
                result = projector.desktop("power-status")
                self.assertEqual(result, valid if response == valid else dict(projector_power="unknown", sent=None))
                launch.assert_called_once()

    def test_desktop_startup_passes_only_the_explicit_authorization(self):
        for allowed, wifi, camera, sent in [(False, "absent", "skipped", False),
                                             (True, "present", "skipped", False),
                                             (True, "absent", "standby", True),
                                             (True, "unavailable", "standby", False)]:
            expected = projector.startup_result(wifi, camera, sent=sent)

            def respond(argv, **kwargs):
                command = Path(argv[-1])
                body = command.read_text()
                self.assertIn("cabin-projector startup" + (" --allow-camera" if allowed else "") + " >", body)
                self.assertEqual(body.count("cabin-projector "), 1)
                self.assertIn("export CABIN_PROJECTOR_DESKTOP_START=1", body)
                command.rename(command.with_name("started"))
                with chdir(command.parent), patch.dict(os.environ, CABIN_PROJECTOR_DESKTOP_START="1"):
                    self.assertTrue(projector.caller_active())
                command.with_name("done").write_text(json.dumps(expected))

            with patch.object(projector.subprocess, "run", side_effect=respond) as launch:
                self.assertEqual(projector.desktop("startup", allow_camera=allowed), expected)
                launch.assert_called_once()

    def test_desktop_startup_never_replays_or_accepts_inconsistent_evidence(self):
        sent = projector.startup_result("absent", "standby", sent=True)
        for allowed, data in [(False, sent), (True, dict(sent, camera="skipped")),
                              (True, dict(sent, wifi="unavailable")), (True, dict(sent, wifi="present")),
                              (True, dict(sent, extra="private")), (True, {}), (True, None)]:
            def respond(argv, **kwargs):
                Path(argv[-1]).with_name("done").write_text(json.dumps(data))

            message = "Do not retry" if allowed else "No IR sent"
            with patch.object(projector.subprocess, "run", side_effect=respond) as launch, \
                    patch.object(projector, "run") as direct, self.assertRaisesRegex(SystemExit, message):
                projector.desktop("startup", allow_camera=allowed)
            launch.assert_called_once()
            direct.assert_not_called()

    def test_desktop_dispatches_one_fixed_command_and_cleans_up(self):
        titles = set()
        for action in ("status", "power", "shutdown"):
            result = dict(bridge="online", projector_power="unknown",
                          sent=None if action == "status" else action)
            if action == "shutdown":
                result.update(acknowledged_presses=2, interval_ms=2700)

            def pretend_terminal(argv, **kwargs):
                self.assertEqual(argv[:-1], ["/usr/bin/open", "-gj", "-a", "Terminal"])
                command = Path(argv[-1])
                body = command.read_text()
                self.assertRegex(command.name, r"^epson-[a-z0-9_]{8}\.command$")
                self.assertNotIn(command.name, titles)
                titles.add(command.name)
                self.assertIn('close-window.js" "${0##*/}"', body)
                self.assertIn('trap close_projector_window EXIT', body)
                self.assertEqual(body.count("/opt/homebrew/bin/cabin-projector "), 1)
                self.assertIn(f"/opt/homebrew/bin/cabin-projector {action} >", body)
                self.assertNotIn("--desktop", body)
                self.assertLess(body.index('mv "${0##*/}" started'), body.index("/opt/homebrew"))
                command.with_name("done").write_text(json.dumps(result))

            with patch.object(projector.subprocess, "run", side_effect=pretend_terminal) as launch:
                self.assertEqual(projector.desktop(action), result)
                launch.assert_called_once()
                self.assertFalse(Path(launch.call_args.args[0][-1]).exists())

    def test_desktop_shutdown_rejects_uncertain_and_partial_results(self):
        for output, message in [
            (projector.FIRST_UNCERTAIN, "First Power press uncertain"),
            (projector.SECOND_UNCERTAIN, "Second press uncertain"),
            (projector.PAIR_ABORTED, "skipped"),
            (json.dumps(dict(bridge="online", projector_power="unknown", sent="shutdown",
                             acknowledged_presses=1, interval_ms=2700)), "uncertain"),
            (json.dumps(dict(bridge="online", projector_power="unknown", sent="shutdown",
                             acknowledged_presses=2, interval_ms=4000)), "uncertain"),
            (json.dumps(dict(bridge="online", projector_power="off", sent="shutdown",
                             acknowledged_presses=2, interval_ms=2700)), "uncertain"),
            (json.dumps(dict(bridge="online", projector_power="unknown", sent="shutdown",
                             acknowledged_presses=2)), "uncertain"),
            ("incomplete output", "uncertain"),
        ]:
            def partial(argv, **kwargs):
                Path(argv[-1]).with_name("done").write_text(output)

            with self.subTest(output=output), patch.object(projector.subprocess, "run", side_effect=partial) as launch, \
                    patch.object(projector, "run") as direct:
                with self.assertRaisesRegex(SystemExit, message):
                    projector.main(["--desktop", "shutdown"])
                launch.assert_called_once()
                direct.assert_not_called()

    def test_desktop_shutdown_launch_failure_never_claims_no_ir_or_retries(self):
        with patch.object(projector.subprocess, "run", side_effect=TimeoutError()) as launch, \
                patch.object(projector, "run") as direct:
            with self.assertRaisesRegex(SystemExit, "uncertain.*Do not retry"):
                projector.main(["--desktop", "shutdown"])
            launch.assert_called_once()
            direct.assert_not_called()

    def test_timeout_never_retries_or_sends_directly(self):
        with patch.object(projector.subprocess, "run") as launch, patch.object(projector.time, "sleep"), \
                patch.object(projector, "run") as direct:
            for action in ("power", "shutdown", *projector.LAN_ACTIONS):
                launch.reset_mock()
                with self.assertRaisesRegex(SystemExit, "uncertain"):
                    projector.desktop(action)
                launch.assert_called_once()
            direct.assert_not_called()

    def test_desktop_does_not_accept_arbitrary_commands(self):
        with patch.object(projector.subprocess, "run") as launch:
            with self.assertRaises(SystemExit):
                projector.desktop("power; echo")
            launch.assert_not_called()
