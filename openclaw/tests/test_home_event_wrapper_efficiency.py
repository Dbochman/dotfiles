"""Exercise wrapper preflight with isolated, inert workers and no live cache."""

from pathlib import Path
import stat
import subprocess
import tempfile
import unittest


BIN = Path(__file__).resolve().parents[1] / "bin"
CASES = (("home-event-service-wrapper.sh", "ingest"),
         ("home-event-service-wrapper.sh", "correlate"),
         ("home-event-service-wrapper.sh", "nest"),
         ("home-event-camera-wrapper.sh",),
         ("home-event-delivery-wrapper.sh",))


class WrapperFixture:
    def __init__(self, home):
        self.home = Path(home)
        self.root = self.home / ".openclaw/home-events"
        self.logs = self.home / ".openclaw/logs"
        self.marker = self.home / "worker-ran"
        for path in [self.root, self.root / "config", self.root / "spool",
                     self.root / "state", self.root / "state/camera-images",
                     self.logs, self.home / ".openclaw/bin"]:
            path.mkdir(parents=True, exist_ok=True)
            path.chmod(0o700)
        for path in [self.root / "state/events.sqlite3", self.root / "state/delivery.lock",
                     self.home / ".openclaw/.secrets-cache"]:
            path.write_text("")
            path.chmod(0o600)
        # Every product entry point is replaced by an inert fixture. No live DB,
        # credential, message transport, or camera command can be reached.
        worker = ('#!/opt/homebrew/bin/python3\nimport json,os\nfrom pathlib import Path\n'
                  'Path(os.environ["HOME"], "worker-ran").touch()\n'
                  'print(json.dumps({"ok":True,"outcome":"idle"}))\n')
        for name in ["home-eventctl", "home-event-correlator.py", "nest-home-event-bridge.py",
                     "home-event-camera.py", "home-event-delivery.py"]:
            path = self.home / ".openclaw/bin" / name
            path.write_text(worker)
            path.chmod(0o700)

    def run(self, case, bin_dir=BIN, trace=False):
        return subprocess.run(["/bin/bash", *(["-x"] if trace else []),
                               str(bin_dir / case[0]), *case[1:]],
                              env={"HOME": str(self.home), "PATH": "/opt/homebrew/bin:/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=15)


class WrapperPreflightTests(unittest.TestCase):
    def test_all_five_components_still_run_and_create_private_logs(self):
        for case in CASES:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                fixture = WrapperFixture(tmp)
                result = fixture.run(case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(fixture.marker.exists())
                logs = list(fixture.logs.glob("*.log"))
                self.assertEqual(len(logs), 1)
                self.assertEqual(stat.S_IMODE(logs[0].stat().st_mode), 0o600)
                self.assertIn("status=0", logs[0].read_text())

    def test_bad_permissions_in_any_directory_stop_before_worker(self):
        for case in CASES:
            for relative in ["config", "spool", "state"]:
                with self.subTest(case=case, path=relative), tempfile.TemporaryDirectory() as tmp:
                    fixture = WrapperFixture(tmp)
                    (fixture.root / relative).chmod(0o755)
                    self.assertNotEqual(fixture.run(case).returncode, 0)
                    self.assertFalse(fixture.marker.exists())

    def test_directory_symlinks_remain_rejected(self):
        for case in CASES:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                fixture = WrapperFixture(tmp)
                source = fixture.root / "config"
                target = fixture.home / "other"
                source.rename(target)
                source.symlink_to(target, target_is_directory=True)
                self.assertNotEqual(fixture.run(case).returncode, 0)
                self.assertFalse(fixture.marker.exists())

    def test_camera_and_delivery_reject_bad_cache_mode_before_sourcing(self):
        for case in CASES[-2:]:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                fixture = WrapperFixture(tmp)
                cache = fixture.home / ".openclaw/.secrets-cache"
                cache.write_text('touch "$HOME/cache-was-sourced"\n')
                cache.chmod(0o644)
                self.assertNotEqual(fixture.run(case).returncode, 0)
                self.assertFalse((fixture.home / "cache-was-sourced").exists())
                self.assertFalse(fixture.marker.exists())

    def test_camera_and_delivery_reject_symlinked_private_files(self):
        for case in CASES[-2:]:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                fixture = WrapperFixture(tmp)
                source = fixture.root / "state/delivery.lock"
                target = fixture.home / "other-lock"
                source.rename(target)
                source.symlink_to(target)
                self.assertNotEqual(fixture.run(case).returncode, 0)
                self.assertFalse(fixture.marker.exists())

    def test_log_modes_and_rotation_are_preserved(self):
        for case in CASES:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as tmp:
                fixture = WrapperFixture(tmp)
                name = ("home-events.log" if "service" in case[0]
                        else case[0].replace("-wrapper.sh", ".log"))
                log = fixture.logs / name
                log.write_text("x" * 300000)
                log.chmod(0o644)
                self.assertEqual(fixture.run(case).returncode, 0)
                self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
                self.assertLess(log.stat().st_size, 140000)
                self.assertIn("status=0", log.read_text())


if __name__ == "__main__":
    unittest.main()
