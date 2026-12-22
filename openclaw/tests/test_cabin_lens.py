"""Offline checks using saved scalar readings, without cameras or IR."""
from contextlib import redirect_stderr, redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "lens", Path(__file__).resolve().parents[1] / "skills/cabin-projector/lens.py"
)
lens = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lens)

# The two native readings are the only calibration data. Other numeric
# inputs below exercise rejection and error handling, not detection accuracy.
ON = dict(frame=[640, 360], format="public.jpeg", lens_sample_pixels=30,
          lens_peak_luma=208, lens_surround_luma=26, lens_bright_pixels=1,
          surround_bright_pixels=0)
OFF = dict(ON, lens_peak_luma=43, lens_surround_luma=27, lens_bright_pixels=0)


class LensTests(unittest.TestCase):
    def test_native_samples(self):
        self.assertEqual(lens.assess(ON), {"lens_contrast": 182, "sample_match": "projecting"})
        self.assertEqual(lens.assess(OFF), {"lens_contrast": 16, "sample_match": "standby"})

    def test_unfamiliar_or_conflicting_evidence_is_inconclusive(self):
        for report in (
            dict(ON, frame=[1280, 720]), dict(ON, format="public.png"),
            dict(ON, lens_sample_pixels=29), dict(ON, surround_bright_pixels=1),
            dict(ON, lens_peak_luma=255), dict(ON, lens_bright_pixels=2),
            dict(ON, lens_bright_pixels=0), dict(OFF, lens_bright_pixels=1),
            dict(OFF, lens_peak_luma=0, lens_surround_luma=0),
            dict(OFF, lens_peak_luma=116, lens_surround_luma=100),
            dict(OFF, lens_peak_luma=27), dict(OFF, lens_peak_luma=28),
        ):
            with self.subTest(report=report):
                self.assertEqual(lens.assess(report)["sample_match"], "inconclusive")

    def test_match_bands_at_the_two_observed_background_levels(self):
        for report, name, lower, upper in [(ON, "projecting", 141, 223), (OFF, "standby", 8, 24)]:
            for peak in range(256):
                delta = peak - report["lens_surround_luma"]
                expected = name if lower <= delta <= upper else "inconclusive"
                self.assertEqual(lens.assess(dict(report, lens_peak_luma=peak))["sample_match"],
                                 expected, (name, peak))

    def test_sample_replay_never_calls_a_device_or_reader(self):
        with patch.object(lens.subprocess, "run") as run, patch.object(lens, "kitchen_frame") as capture, \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(lens.main(["inspect-frame", "--samples"]), 0)
        capture.assert_not_called()
        run.assert_not_called()
        result = json.loads(out.getvalue())
        self.assertEqual(result["projector_power"], "unknown")
        self.assertIsNone(result["sent"])
        self.assertEqual([(r["label"], r["lens_contrast"], r["sample_match"])
                          for r in result["samples"]],
                         [("projecting", 182, "projecting"), ("standby", 16, "standby")])

    def test_only_the_offline_reader_is_called(self):
        with patch.object(lens.subprocess, "run") as run, patch.object(lens.sys, "stdin", io.StringIO()), \
                patch.object(lens, "kitchen_frame") as capture, \
                redirect_stdout(io.StringIO()) as out:
            run.return_value.stdout = json.dumps(ON)
            self.assertEqual(lens.main(["inspect-frame"]), 0)
        capture.assert_not_called()
        run.assert_called_once()
        reader = Path(lens.__file__).with_name("inspect-frame.swift")
        self.assertEqual(run.call_args.args[0], ["/usr/bin/swift", str(reader)])
        result = json.loads(out.getvalue())
        self.assertEqual(result["sample_match"], "projecting")
        self.assertEqual(result["projector_power"], "unknown")
        self.assertIsNone(result["sent"])

    def test_unreadable_measurements_never_reveal_reader_output(self):
        for failure in (subprocess.TimeoutExpired("private", 10), None):
            with patch.object(lens.subprocess, "run", side_effect=failure) as run, \
                    patch.object(lens.sys, "stdin", io.StringIO()), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                run.return_value.stdout = json.dumps(dict(ON, lens_peak_luma="private"))
                self.assertEqual(lens.main(["inspect-frame"]), 1)
                run.assert_called_once()
            self.assertNotIn("private", out.getvalue() + err.getvalue())
            self.assertEqual(json.loads(out.getvalue())["sample_match"], "inconclusive")

    def test_live_check_only_uses_private_handoff_and_fixed_reader(self):
        for report, match in [(ON, "projecting"), (OFF, "standby"),
                              (dict(ON, lens_bright_pixels=2), "inconclusive")]:
            with self.subTest(match=match), patch.object(lens.runpy, "run_path") as load, \
                    patch.object(lens.subprocess, "run") as run, redirect_stdout(io.StringIO()) as out:
                handoff = unittest.mock.Mock(return_value=b"private JPEG")
                load.return_value = {"capture_projector_frame": handoff}
                run.return_value.stdout = json.dumps(dict(report, private="private", sent="power"))
                self.assertEqual(lens.main(["camera-status"]), 0)
            load.assert_called_once_with(str(Path(lens.__file__).resolve().parents[2] / "bin/nest-camera-image"))
            handoff.assert_called_once_with()
            reader = Path(lens.__file__).with_name("inspect-frame.swift")
            run.assert_called_once_with(["/usr/bin/swift", str(reader)], input=b"private JPEG",
                                        capture_output=True, check=True, timeout=10)
            result = json.loads(out.getvalue())
            self.assertEqual(result, dict(source="Kitchen", frame_retired=True, sent=None,
                                          projector_power="unknown", sample_match=match,
                                          lens_contrast=report["lens_peak_luma"] - report["lens_surround_luma"]))

    def test_no_camera_on_help_extra_arguments_or_other_commands(self):
        for args in [[], ["camera-status", "--help"], ["camera-status", "Kitchen"],
                     ["camera-status", "--samples"], ["camera-status", "power"],
                     ["inspect-frame", "--live"], ["status"], ["power"]]:
            with self.subTest(args=args), patch.object(lens, "kitchen_frame") as capture, \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                lens.main(args)
            capture.assert_not_called()

    def test_capture_or_cleanup_failure_prevents_analysis_and_retry(self):
        for failure in (RuntimeError("private"), BlockingIOError(), KeyboardInterrupt()):
            with patch.object(lens, "kitchen_frame", side_effect=failure) as capture, \
                    patch.object(lens, "measure") as measure, redirect_stdout(io.StringIO()) as out, \
                    redirect_stderr(io.StringIO()) as err:
                self.assertEqual(lens.main(["camera-status"]), 1)
            capture.assert_called_once_with()
            measure.assert_not_called()
            self.assertEqual(err.getvalue(), "")
            self.assertEqual(json.loads(out.getvalue()), dict(sample_match="inconclusive",
                             reason="capture_or_cleanup_unavailable", sent=None, projector_power="unknown"))

    def test_reader_timeout_does_not_capture_again_or_leak_frame(self):
        with patch.object(lens, "kitchen_frame", return_value=b"private") as capture, \
                patch.object(lens.subprocess, "run", side_effect=subprocess.TimeoutExpired("private", 10)), \
                redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(lens.main(["camera-status"]), 1)
        capture.assert_called_once_with()
        self.assertNotIn("private", out.getvalue() + err.getvalue())
        self.assertEqual(json.loads(out.getvalue()), dict(source="Kitchen", frame_retired=True,
                         sample_match="inconclusive", reason="measurement_unavailable",
                         projector_power="unknown", sent=None))

    def test_overlap_refused_before_loading_helper(self):
        with open(lens.__file__, "rb") as lock, patch.object(lens.runpy, "run_path") as load:
            lens.fcntl.flock(lock, lens.fcntl.LOCK_EX | lens.fcntl.LOCK_NB)
            with self.assertRaises(BlockingIOError):
                lens.kitchen_frame()
        load.assert_not_called()
