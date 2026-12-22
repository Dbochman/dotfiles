"""Compare the cabin Epson lens with the two labeled Kitchen samples."""
import argparse
import fcntl
import json
from pathlib import Path
import runpy
import subprocess
import sys
from typing import NamedTuple


class Reading(NamedTuple):
    peak: int
    surround: int
    bright_pixels: int

    @property
    def contrast(self):
        return self.peak - self.surround


# Native 640 x 360 JPEG measurements, 2026-12-21. The images were retired.
REFERENCES = {
    "projecting": Reading(208, 26, 1),
    "standby": Reading(43, 27, 0),
}
# Leave the middle half of the observed gap inconclusive. This is a
# similarity rule for two observations, not a confidence score.
MARGIN = (REFERENCES["projecting"].contrast - REFERENCES["standby"].contrast) // 4


def compare(reading, nearby_bright):
    if nearby_bright or reading.contrast <= 0 or reading.peak == 255:
        return "inconclusive"
    for label, sample in REFERENCES.items():
        # Don't extrapolate a match to an obscured lens or a very different
        # exposure. Keep weak signals within half their original contrast.
        if (reading.bright_pixels == sample.bright_pixels
                and abs(reading.surround - sample.surround) <= sample.surround // 2
                and abs(reading.contrast - sample.contrast) <= min(MARGIN, sample.contrast // 2)):
            return label
    return "inconclusive"


def assess(report):
    # Framing must be checked separately. Only compare the native geometry.
    if (report.get("format") != "public.jpeg" or report.get("frame") != [640, 360]
            or report.get("lens_sample_pixels") != 30):
        return {"sample_match": "inconclusive", "reason": "unmatched_geometry_or_format"}
    reading = Reading(report["lens_peak_luma"], report["lens_surround_luma"],
                      report["lens_bright_pixels"])
    nearby = report["surround_bright_pixels"]
    if (any(type(n) is not int or not 0 <= n <= 255 for n in (*reading, nearby))
            or reading.bright_pixels > 30 or nearby > 70):
        raise ValueError("Invalid lens measurement")
    return {
        "lens_contrast": reading.contrast,
        "sample_match": compare(reading, nearby),
    }


def kitchen_frame():
    # Load only our sibling helper. It checks the protected agent route, validates
    # the JPEG and retires the file before yielding its bytes. No media CLI output.
    helper = Path(__file__).resolve().parents[2] / "bin" / "nest-camera-image"
    with open(__file__, "rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        frame = runpy.run_path(str(helper))["capture_projector_frame"]()
    if not isinstance(frame, bytes) or not frame:
        raise ValueError("Missing frame")
    return frame


def measure(frame=None):
    reader = Path(__file__).with_name("inspect-frame.swift")
    proc = subprocess.run(["/usr/bin/swift", str(reader)], input=frame, capture_output=True,
                          check=True, timeout=10)
    report = json.loads(proc.stdout)
    if not isinstance(report, dict):
        raise ValueError("Invalid measurement report")
    return report, assess(report)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cabin-projector", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    offline = commands.add_parser("inspect-frame", allow_abbrev=False,
                                  description="Read an existing image from stdin. No camera or IR.")
    offline.add_argument("--samples", action="store_true",
                         help="Replay the two recorded measurements without reading an image")
    commands.add_parser("camera-status", allow_abbrev=False, description=(
        "Check the Epson lens with one authorized Kitchen still. "
        "Delete the JPEG before local analysis. Never send IR."))
    args = parser.parse_args(argv)
    status = 0
    result = {"projector_power": "unknown", "sent": None}
    if args.command == "inspect-frame" and args.samples:
        result["samples"] = [
            {"label": name, "lens_peak_luma": reading.peak, "lens_surround_luma": reading.surround,
             "lens_contrast": reading.contrast, "sample_match": compare(reading, 0)}
            for name, reading in REFERENCES.items()
        ]
    else:
        live = args.command == "camera-status"
        frame = None
        reason = "measurement_unavailable"
        try:
            if live:
                reason = "capture_or_cleanup_unavailable"
                frame = kitchen_frame()
                result.update(source="Kitchen", frame_retired=True)
                reason = "measurement_unavailable"
            elif sys.stdin.isatty():
                offline.error("Redirect one existing image into stdin, or use --samples.")
            report, comparison = measure(frame)
            if not live:
                result.update(report)
            # Live output is restricted to the comparison, never the reader's
            # full report, camera metadata, cleanup token, or error details.
            result.update(comparison)
        except (Exception, KeyboardInterrupt):
            result.update(sample_match="inconclusive", reason=reason)
            status = 1
    print(json.dumps(result, sort_keys=True))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
