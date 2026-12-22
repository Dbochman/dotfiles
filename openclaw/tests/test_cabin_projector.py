import importlib.util
import unittest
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
        for action in ("status", "power"):
            def pretend_terminal(argv, **kwargs):
                self.assertEqual(argv[:-1], ["/usr/bin/open", "-gj", "-a", "Terminal"])
                command = Path(argv[-1])
                body = command.read_text()
                self.assertEqual(body.count("/opt/homebrew/bin/cabin-projector "), 1)
                self.assertIn(f"/opt/homebrew/bin/cabin-projector {action} >", body)
                self.assertNotIn("--desktop", body)
                self.assertLess(body.index("mv epson.command started"), body.index("/opt/homebrew"))
                command.with_name("done").write_text('{"bridge":"online"}')

            with patch.object(projector.subprocess, "run", side_effect=pretend_terminal) as launch:
                self.assertEqual(projector.desktop(action)["bridge"], "online")
                launch.assert_called_once()
                self.assertFalse(Path(launch.call_args.args[0][-1]).exists())

    def test_timeout_never_retries_or_sends_directly(self):
        with patch.object(projector.subprocess, "run") as launch, patch.object(projector.time, "sleep"), \
                patch.object(projector, "run") as direct:
            with self.assertRaisesRegex(SystemExit, "uncertain"):
                projector.desktop("power")
            launch.assert_called_once()
            direct.assert_not_called()

    def test_desktop_does_not_accept_arbitrary_commands(self):
        with patch.object(projector.subprocess, "run") as launch:
            with self.assertRaises(SystemExit):
                projector.desktop("power; echo")
            launch.assert_not_called()
