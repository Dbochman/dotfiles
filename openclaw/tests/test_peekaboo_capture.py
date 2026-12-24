"""Offline checks. Never launch Terminal or take a real screenshot."""
import base64
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills/peekaboo"
spec = importlib.util.spec_from_file_location("capture", SKILL / "capture.py")
capture = importlib.util.module_from_spec(spec)
spec.loader.exec_module(capture)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8A"
    "AQUBAScY42YAAAAASUVORK5CYII="
)


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.output = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(capture, "OUTPUT", self.output))
        self.focus = self.enterContext(patch.object(capture, "foreground", return_value="123"))
        self.open = self.enterContext(patch.object(capture.subprocess, "run", side_effect=self.launch))
        self.expiry = self.enterContext(patch.object(capture.subprocess, "Popen"))
        self.receipt = ("0", "gone")
        self.image = PNG

    def launch(self, argv, **kwargs):
        self.assertEqual(argv[:-1], ["/usr/bin/open", "-gj", "-a", "Terminal"])
        command = Path(argv[-1])
        self.assertRegex(command.name, r"^peekaboo-[a-z0-9_]{8}\.command$")
        self.assertEqual(command.stat().st_mode & 0o777, 0o700)
        root = command.parent
        self.assertEqual(root.stat().st_mode & 0o777, 0o700)
        self.script = command.read_text()
        (root / "capture.png").write_bytes(self.image)
        (root / "status").write_text(self.receipt[0])
        (root / "cleanup").write_text(self.receipt[1])

    def test_check_discards_capture_and_only_uses_fixed_local_command(self):
        report = capture.capture(check=True)
        self.assertTrue(report["success"])
        self.assertNotIn("capture", report)
        self.assertIn('"image", "--no-remote", "--mode", "screen"', self.script)
        self.assertLess(self.script.index("trap finish EXIT"), self.script.index("/bin/mv"))
        self.assertLess(self.script.index("/bin/mv"), self.script.index("/opt/homebrew/bin/peekaboo"))
        self.assertIn('== "123"', self.script)
        self.assertNotIn("projector", self.script)
        self.assertEqual(list(self.output.iterdir()), [])
        self.expiry.assert_not_called()

    def test_only_verified_capture_is_published_with_scoped_expiry(self):
        first = capture.capture(frontmost=True)
        self.assertIn('"--mode", "frontmost"', self.script)
        second = capture.capture()
        self.assertNotEqual(first["capture"], second["capture"])
        for result, scheduled in zip([first, second], self.expiry.call_args_list, strict=True):
            image = Path(result["capture"])
            self.assertEqual(image.read_bytes(), PNG)
            self.assertEqual(image.stat().st_mode & 0o777, 0o600)
            self.assertEqual(scheduled.args[0][-3:], [
                "300", str(image), f"{image.stat().st_dev}:{image.stat().st_ino}"
            ])

    def test_discard_failed_unsafe_or_unverified_attempts(self):
        for status, cleanup, focus, image, error in [
            ("1", "gone", "123", PNG, "capture_failed"),
            ("0", "gone", "123", PNG[:-1], "capture_failed"),
            ("0", "unsafe", "123", PNG, "cleanup_unconfirmed"),
            ("71", "gone", "123", PNG, "focus_changed"),
            ("0", "gone", "456", PNG, "focus_changed"),
        ]:
            with self.subTest(error=error):
                self.receipt = status, cleanup
                self.image = image
                self.focus.side_effect = ["123", focus]
                result = capture.capture()
                self.assertEqual(result["error"], error)
                self.assertFalse(result["success"])
                self.assertNotIn("capture", result)
                self.assertEqual(list(self.output.iterdir()), [])
        self.expiry.assert_not_called()

    def test_refuse_visible_terminal_and_writable_output(self):
        self.focus.return_value = "terminal_visible"
        self.assertEqual(capture.capture()["error"], "terminal_visible")
        self.focus.return_value = "123"
        self.output.chmod(0o770)
        self.assertEqual(capture.capture()["error"], "unsafe_output_directory")
        self.open.assert_not_called()

    def test_no_file_retained_if_expiry_cannot_start(self):
        self.expiry.side_effect = OSError("unavailable")
        self.assertFalse(capture.capture()["success"])
        self.assertEqual(list(self.output.iterdir()), [])

    def test_timeout_never_relaunches(self):
        self.open.side_effect = subprocess.TimeoutExpired("open", 5)
        self.assertFalse(capture.capture()["success"])
        self.open.assert_called_once()
        self.assertEqual(list(self.output.iterdir()), [])


class DesktopContractTests(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "darwin", "macOS JXA")
    def test_only_one_exact_finished_window_can_close_and_must_disappear(self):
        source = (SKILL / "window.js").read_text().split("function run(")[0]
        script = source + """
        function run() {
            const title = "peekaboo-1ab_2345.command";
            function simulate(opts) {
                let closed = 0, waited = 0;
                const tab = {customTitle: () => opts.title || title, busy: () => waited < (opts.busy || 0),
                             processes: () => opts.processes || []};
                const win = {id: () => opts.changed && waited ? 2 : 1, tabs: () => opts.shared ? [tab,tab] : [tab],
                             exists: () => !closed || !!opts.linger, close: () => closed++};
                const terminal = {running: () => true, windows: {
                    whose: () => () => opts.duplicate ? [win,win] : win.exists() ? [win] : [],
                    byId: () => win}};
                const result = closeFinishedWindow(terminal, opts.request || title, () => waited++);
                return [result, closed];
            }
            return JSON.stringify([{}, {busy:2}, {busy:60}, {processes:["zsh"]}, {shared:true},
                {duplicate:true}, {title:"other"}, {request:"epson-1ab_2345.command"},
                {changed:true,busy:1}, {linger:true}].map(simulate));
        }
        """
        result = subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-"], input=script,
                                capture_output=True, text=True, timeout=5, check=True)
        results = json.loads(result.stdout)
        self.assertEqual(results[:2], [["gone", 1], ["gone", 1]])
        for outcome, count in results[2:-1]:
            self.assertNotEqual(outcome, "gone")
            self.assertEqual(count, 0)
        self.assertEqual(results[-1], ["unconfirmed", 1])

    def test_daily_sources_link_to_the_deployed_helper(self):
        tools = (ROOT / "workspace/TOOLS.md").read_text()
        operations = (ROOT / "workspace/OPERATIONS.md").read_text()
        self.assertIn("Mac Mini Desktop — Peekaboo", tools)
        self.assertIn("## Mac Mini Desktop — Peekaboo", operations)
        self.assertIn("skills/peekaboo/capture.py", operations)
        self.assertIn("skills/peekaboo/capture.py", (SKILL / "SKILL.md").read_text())


if __name__ == "__main__":
    unittest.main()
