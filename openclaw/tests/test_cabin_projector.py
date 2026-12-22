import importlib.util
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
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


class DesktopTests(unittest.TestCase):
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
