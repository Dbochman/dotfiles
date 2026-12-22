"""Playback dispatch tests. Never open Firefox, change volume or send IR."""
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "youtube", Path(__file__).resolve().parents[1] / "skills/cabin-projector/youtube.py"
)
youtube = importlib.util.module_from_spec(spec)
spec.loader.exec_module(youtube)

URL = "https://www.youtube.com/watch?v=abcdefghijk"


class PlaybackTests(unittest.TestCase):
    def test_only_the_requested_video_and_start_time_survive(self):
        self.assertEqual(youtube.video_url(URL + "&list=abc&si=1234"), URL)
        self.assertEqual(youtube.video_url("https://youtu.be/abcdefghijk?t=1m20s"), URL + "&t=1m20s")
        for bad in [URL.replace("youtube.com", "youtube.com.example.org"), URL + "/",
                    URL.replace("https", "http"), URL + "&t=bad", "file:///tmp/fake"]:
            with self.assertRaises(youtube.argparse.ArgumentTypeError):
                youtube.video_url(bad)

    def test_model_and_manufacturer_must_match_same_record(self):
        exact = rb"model=AMBEO\ Soundbar\ Mini manufacturer=Sennheiser"
        self.assertTrue(youtube.is_ambeo(exact))
        for bad in [exact.replace(b"Mini", b"Plus"), exact.replace(b"Sennheiser", b"Other"),
                    exact.replace(b" manufacturer", b"\nmanufacturer"), b"Living Room speaker"]:
            self.assertFalse(youtube.is_ambeo(bad))

    def test_start_volume_and_read_only_mode(self):
        for options, mode in [([], "50"), (["--volume", "34"], "34"), (["--check"], "check"),
                              (["--prepare-audio"], "prepare")]:
            with patch.object(youtube, "verify_receiver") as verify, \
                    patch.object(youtube.subprocess, "run") as run:
                run.return_value.returncode = 0
                self.assertEqual(youtube.main([URL, *options]), 0)
                verify.assert_called_once()
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][-3:], ["Living Room speaker", URL, mode])

    def test_wrong_receiver_or_invalid_options_block_gui(self):
        with patch.object(youtube, "verify_receiver", side_effect=SystemExit("wrong device")) as verify, \
                patch.object(youtube.subprocess, "run") as run, patch("sys.stderr"):
            for options in [["--volume", "101"], ["--volume", "0"], ["--check", "--volume", "50"],
                            ["--prepare-audio", "--volume", "50"], ["--prepare-audio", "--check"]]:
                with self.assertRaises(SystemExit):
                    youtube.main([URL, *options])
            verify.assert_not_called()
            with self.assertRaisesRegex(SystemExit, "wrong device"):
                youtube.main([URL])
            with self.assertRaisesRegex(SystemExit, "wrong device"):
                youtube.main([URL, "--prepare-audio"])
            run.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/swift").is_file(), "macOS Swift")
    def test_soundbar_reuse_and_single_selection_while_connecting(self):
        harness = """
        func step(_ selected: Bool?, _ airplay: Bool, check: Bool = false,
                  opened: Bool = false, requested: Bool = false) -> AudioStep {
            audioStep(rowSelected: selected, airplay: airplay, checkOnly: check,
                      opened: opened, requested: requested)
        }
        precondition(step(true, true) == .ready)
        precondition(step(true, true, check: true) == .ready)
        precondition(step(nil, true, check: true) == .unverified)
        precondition(step(false, true, check: true) == .unverified)
        precondition(step(true, false, check: true) == .unverified)
        precondition(step(nil, true) == .openSound)
        precondition(step(nil, false, opened: true) == .wait)
        precondition(step(false, false, opened: true) == .select)
        precondition(step(false, true) == .select)
        precondition(step(false, false, requested: true) == .wait)
        precondition(step(nil, false, requested: true) == .wait)
        precondition(step(true, false, requested: true) == .wait)
        precondition(step(true, true, requested: true) == .ready)
        print("ok")
        """
        result = subprocess.run(["/usr/bin/swift", "-D", "OFFLINE_TEST", "-"],
                                input=youtube.PLAYER.read_text() + "\n" + harness,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "ok\n")
