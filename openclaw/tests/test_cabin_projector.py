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
from unittest.mock import Mock, patch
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
            for key in ("power", "menu", "shutdown"):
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
        self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "confirm")
        self.bridge.send_data.assert_called_once_with(projector.packet(0x90))
        os.utime(self.marker, (0, 0))
        self.assertTrue(projector.reserve_start())
        self.assertFalse(projector.reserve_start())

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
        self.bridge.send_data.assert_not_called()
        self.marker.unlink()
        self.bridge.send_data.side_effect = TimeoutError("private")
        with self.assertRaisesRegex(SystemExit, "uncertain.*Do not retry"):
            projector.run("startup", allow_camera=True)
        self.assertEqual(projector.run("startup", allow_camera=True)["outcome"], "confirm")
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
                     ["startup", "--allow"], ["--desktop", "startup", "--help"],
                     ["startup", "power"], ["startup", "--allow-camera", "Kitchen"]):
            with self.subTest(argv=argv), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                projector.main(argv)
        self.wifi.assert_not_called()
        self.load.assert_not_called()
        self.discover.assert_not_called()


class DesktopTests(unittest.TestCase):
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
        for action in ("status", "power", "shutdown"):
            result = dict(bridge="online", projector_power="unknown",
                          sent=None if action == "status" else action)
            if action == "shutdown":
                result.update(acknowledged_presses=2, interval_ms=2700)

            def pretend_terminal(argv, **kwargs):
                self.assertEqual(argv[:-1], ["/usr/bin/open", "-gj", "-a", "Terminal"])
                command = Path(argv[-1])
                body = command.read_text()
                self.assertEqual(body.count("/opt/homebrew/bin/cabin-projector "), 1)
                self.assertIn(f"/opt/homebrew/bin/cabin-projector {action} >", body)
                self.assertNotIn("--desktop", body)
                self.assertLess(body.index("mv epson.command started"), body.index("/opt/homebrew"))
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
            for action in ("power", "shutdown"):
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
