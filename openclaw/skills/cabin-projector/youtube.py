"""Prepare AMBEO for any cabin player or start one YouTube video. Never send projector keys."""
import argparse
import os
from pathlib import Path
import re
import select
import subprocess
import time
from urllib.parse import parse_qs, urlsplit

RECEIVER = "Living Room speaker"
PLAYER = Path(__file__).with_name("youtube.swift")


def video_url(value):
    url = urlsplit(value)
    query = parse_qs(url.query)
    video = ""
    if url.netloc in ("www.youtube.com", "m.youtube.com", "youtube.com") and url.path == "/watch":
        video = query.get("v", [""])[0]
    elif url.netloc == "youtu.be":
        video = url.path[1:]
    if url.scheme != "https" or not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video):
        raise argparse.ArgumentTypeError("Expected an HTTPS YouTube watch or youtu.be link.")
    # Keep explicit start times. Drop tracking, playlist and autoplay parameters.
    start = query.get("t", query.get("start", [""]))[0]
    if start and not re.fullmatch(r"(?:\d+h)?(?:\d+m)?(?:\d+s?)?", start):
        raise argparse.ArgumentTypeError("Invalid start time.")
    return f"https://www.youtube.com/watch?v={video}" + (f"&t={start}" if start else "")


def is_ambeo(record):
    fields = record.replace(b"\\ ", b" ").splitlines()
    return any(re.search(rb"\bmodel=AMBEO Soundbar Mini(?:\s|$)", line)
               and re.search(rb"\bmanufacturer=Sennheiser(?:\s|$)", line) for line in fields)


def verify_receiver():
    # The new display name is generic. Verify the exact Bonjour service before
    # touching any audio controls. Never log the receiver's TXT records.
    with subprocess.Popen(["/usr/bin/dns-sd", "-L", RECEIVER, "_airplay._tcp", "local."],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as lookup:
        try:
            deadline = time.monotonic() + 4
            record = b""
            while select.select([lookup.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                chunk = os.read(lookup.stdout.fileno(), 8192)
                if not chunk or time.monotonic() > deadline:
                    break
                record += chunk
                if is_ambeo(record):
                    return
        finally:
            lookup.terminate()
    raise SystemExit("Could not verify Living Room speaker as the Sennheiser AMBEO Mini.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="cabin-projector", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audio = commands.add_parser("audio", allow_abbrev=False, description=(
        "Verify or connect AMBEO AirPlay for projector playback without changing playback, mute or volume."))
    audio.add_argument("--check", action="store_true", help="Only inspect the existing Sound pane and output")
    youtube = commands.add_parser("youtube", allow_abbrev=False,
                                  description="Start one YouTube video on the cabin Mini.")
    youtube.add_argument("url", type=video_url)
    mode = youtube.add_mutually_exclusive_group()
    mode.add_argument("--volume", type=int, default=50, help="AMBEO startup volume from 1 to 100 (default 50)")
    mode.add_argument("--check", action="store_true", help="Inspect existing playback only, without changes")
    mode.add_argument("--prepare-audio", action="store_true",
                      help="Connect AMBEO during projector warm-up without starting playback or setting volume")
    args = parser.parse_args(argv)
    audio_only = args.command == "audio" or args.prepare_audio
    if audio_only:
        request = ["check" if args.check else "prepare"]
    else:
        if not 1 <= args.volume <= 100:
            youtube.error("Volume must be between 1 and 100.")
        request = [args.url, "check" if args.check else str(args.volume)]
    verify_receiver()
    try:
        result = subprocess.run(["/usr/bin/swift", str(PLAYER), RECEIVER, *request], timeout=35)
    except subprocess.TimeoutExpired:
        if audio_only:
            raise SystemExit("AMBEO check timed out. Check AirPlay on the Mini.")
        raise SystemExit("Playback check timed out. Check Firefox and AirPlay on the Mini.")
    return result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
