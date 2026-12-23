"""Projector audio and playback dispatch. Never open Firefox, change volume or send IR."""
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
        for options, mode in [([], "50"), (["--volume", "34"], "34"), (["--check"], "check")]:
            with patch.object(youtube, "verify_receiver") as verify, \
                    patch.object(youtube.subprocess, "run") as run:
                run.return_value.returncode = 0
                self.assertEqual(youtube.main(["youtube", URL, *options]), 0)
                verify.assert_called_once()
                run.assert_called_once()
                self.assertEqual(run.call_args.args[0][-3:], ["Living Room speaker", URL, mode])

    def test_any_player_can_prepare_or_check_audio_without_a_url_or_volume(self):
        for args, mode in [(["audio"], "prepare"), (["audio", "--check"], "check"),
                           (["youtube", URL, "--prepare-audio"], "prepare")]:
            with self.subTest(args=args), patch.object(youtube, "verify_receiver") as verify, \
                    patch.object(youtube.subprocess, "run") as run:
                run.return_value.returncode = 0
                self.assertEqual(youtube.main(args), 0)
                verify.assert_called_once()
                run.assert_called_once_with(
                    ["/usr/bin/swift", str(youtube.PLAYER), "Living Room speaker", mode], timeout=35)

    def test_audio_failure_is_reported_without_launching_a_player_or_retrying(self):
        with patch.object(youtube, "verify_receiver"), patch.object(youtube.subprocess, "run") as run:
            run.return_value.returncode = 1
            self.assertEqual(youtube.main(["audio", "--check"]), 1)
            run.assert_called_once()
            run.reset_mock()
            run.side_effect = subprocess.TimeoutExpired("swift", 35)
            with self.assertRaisesRegex(SystemExit, "AMBEO check timed out"):
                youtube.main(["audio"])
            run.assert_called_once()

    def test_wrong_receiver_or_invalid_options_block_gui(self):
        with patch.object(youtube, "verify_receiver", side_effect=SystemExit("wrong device")) as verify, \
                patch.object(youtube.subprocess, "run") as run, patch("sys.stderr"):
            for options in [["--volume", "101"], ["--volume", "0"], ["--check", "--volume", "50"],
                            ["--prepare-audio", "--volume", "50"], ["--prepare-audio", "--check"]]:
                with self.assertRaises(SystemExit):
                    youtube.main(["youtube", URL, *options])
            for args in [["audio", "--volume", "50"], ["audio", URL], ["audio", "--check", "--prepare-audio"],
                         ["youtube", "https://www.netflix.com/", "--prepare-audio"]]:
                with self.assertRaises(SystemExit):
                    youtube.main(args)
            verify.assert_not_called()
            for args in [["audio"], ["audio", "--check"], ["youtube", URL], ["youtube", URL, "--prepare-audio"]]:
                with self.assertRaisesRegex(SystemExit, "wrong device"):
                    youtube.main(args)
            run.assert_not_called()

    @unittest.skipUnless(sys.platform == "darwin" and Path("/usr/bin/swift").is_file(), "macOS Swift")
    def test_finish_recognizes_only_watch_pages_and_stops_on_focus_change(self):
        harness = """
        precondition(watchPage("https://www.netflix.com/watch/123456?track=1") == .netflix)
        precondition(watchPage("https://www.youtube.com/watch?v=abcdefghijk&t=5") == .youtube)
        for bad in ["https://www.netflix.com/title/123", "https://www.netflix.com/watch/",
                    "https://www.netflix.com.example.org/watch/123", "https://other@www.netflix.com/watch/123",
                    "http://www.youtube.com/watch?v=abcdefghijk", "https://www.youtube.com/watch?v=abc",
                    "https://www.youtube.com/watch?v=abcdefghijk&v=abcdefghijk", "about:blank"] {
            precondition(watchPage(bad) == nil)
        }
        func exercise(_ expected: String, _ actions: String, full: Bool = true, pauses: Int = 1,
                      play: Int = 0, keep: Bool = false, moved: Bool = false, focused: Bool = true,
                      quiet: Bool = true, closed: Bool = true) {
            var stable = focused, sent = ""
            let result = stopPlayer(fullScreen: full, pauseCount: pauses, playCount: play, keepOpen: keep,
                                    current: { stable }, pause: { sent += "p"; stable = !moved },
                                    paused: { quiet }, closeTab: { sent += "c"; return closed })
            precondition(sent == actions && result == expected)
        }
        exercise("closed", "pc")
        exercise("closed", "pc", full: false)
        exercise("closed", "c", pauses: 0, play: 1)
        exercise("paused", "p", keep: true)
        exercise("paused", "pc", closed: false)
        exercise("unverified", "pc", quiet: false, closed: false)
        exercise("unverified", "", focused: false)
        exercise("unverified", "p", moved: true)
        exercise("no_match", "", full: false, pauses: 0, play: 1)
        exercise("no_match", "", pauses: 2)
        exercise("no_match", "", play: 1)
        print("ok")
        """
        source = youtube.PLAYER.with_name("finish.swift").read_text()
        result = subprocess.run(["/usr/bin/swift", "-D", "OFFLINE_TEST", "-"],
                                input=source + "\n" + harness, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "ok\n")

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
