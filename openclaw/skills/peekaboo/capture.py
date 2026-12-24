#!/usr/bin/env python3
"""Take one local screenshot via the Mini's authorized Terminal session."""
import argparse
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import tempfile
import time


WINDOW = Path(__file__).resolve().with_name("window.js")
OUTPUT = Path.home() / ".openclaw/workspace/tmp"
TTL = 300


def foreground():
    return subprocess.check_output(
        ["/usr/bin/osascript", "-l", "JavaScript", str(WINDOW)],
        text=True, timeout=4, stderr=subprocess.DEVNULL,
    ).strip()


def command_text(pid, mode):
    # Keep the cleanup program outside the request directory so a timed-out
    # caller cannot remove it while Terminal is still exiting.
    return f"""#!/bin/bash
umask 077
window={shlex.quote(str(WINDOW))}
title="${{0##*/}}"
cd "$(dirname "$0")" || exit 1
finish() {{
    echo "$?" > status
    /usr/bin/nohup /usr/bin/osascript -l JavaScript "$window" "$title" \
        </dev/null >cleanup 2>/dev/null &
}}
trap finish EXIT
/bin/mv "$title" started || exit 1
[[ "$(/usr/bin/osascript -l JavaScript "$window")" == "{pid}" ]] || exit 71
/usr/bin/python3 -I -B - <<'PY' >/dev/null 2>&1
import subprocess
result = subprocess.run([
    "/opt/homebrew/bin/peekaboo", "image", "--no-remote", "--mode", "{mode}",
    "--format", "png", "--path", "capture.png", "--json",
], timeout=12)
raise SystemExit(0 if result.returncode == 0 else 1)
PY
"""


def launch(root, pid, mode):
    command = root / (root.name + ".command")
    command.write_text(command_text(pid, mode))
    command.chmod(0o700)
    subprocess.run(["/usr/bin/open", "-gj", "-a", "Terminal", str(command)],
                   timeout=5, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 25
    cleanup = root / "cleanup"
    while time.monotonic() < deadline:
        if cleanup.exists() and cleanup.stat().st_size:
            return (root / "status").read_text().strip(), cleanup.read_text().strip()
        time.sleep(0.1)
    return "timeout", "unconfirmed"


def valid_png(image):
    if not image.exists() or not stat.S_ISREG(image.lstat().st_mode) or image.stat().st_size < 45:
        return False
    with image.open("rb") as stream:
        if stream.read(16) != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
            return False
        stream.seek(-12, os.SEEK_END)
        return stream.read() == b"\x00\x00\x00\x00IEND\xaeB`\x82"


def publish(image):
    # Link a finished private file without overwriting an existing path.
    target = OUTPUT / (image.parent.name + ".png")
    image.chmod(0o600)
    info = image.stat()
    os.link(image, target)
    try:
        subprocess.Popen(
            ["/bin/sh", "-c", '/bin/sleep "$1" && '
             '[ "$(/usr/bin/stat -f "%d:%i" "$2")" = "$3" ] && /bin/rm -f -- "$2"',
             "peekaboo-expiry", str(TTL), str(target), f"{info.st_dev}:{info.st_ino}"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True, cwd="/", env={},
        )
    except OSError:
        target.unlink(missing_ok=True)
        raise
    return str(target)


def capture(check=False, frontmost=False):
    report = {"success": False, "capture_ok": False, "focus_preserved": None,
              "cleanup_confirmed": None}
    try:
        pid = foreground()
        if not pid.isdecimal() or int(pid) <= 1:
            return dict(report, error="terminal_visible" if pid == "terminal_visible" else "no_desktop")
        OUTPUT.mkdir(mode=0o700, exist_ok=True)
        if OUTPUT.is_symlink() or OUTPUT.stat().st_uid != os.getuid() or OUTPUT.stat().st_mode & 0o022:
            return dict(report, error="unsafe_output_directory")
        with tempfile.TemporaryDirectory(prefix="peekaboo-", dir=OUTPUT) as directory:
            root = Path(directory)
            status, cleanup = launch(root, pid, "frontmost" if frontmost else "screen")
            image = root / "capture.png"
            report["cleanup_confirmed"] = cleanup == "gone"
            report["capture_ok"] = status == "0" and valid_png(image)
            report["focus_preserved"] = foreground() == pid and status != "71"
            if status == "timeout":
                return dict(report, error="timeout")
            if not report["cleanup_confirmed"]:
                return dict(report, error="cleanup_unconfirmed")
            if not report["focus_preserved"]:
                return dict(report, error="focus_changed")
            if not report["capture_ok"]:
                return dict(report, error="capture_failed")
            if not check:
                report.update(capture=publish(image), delete_after_seconds=TTL)
        return dict(report, success=True)
    except (OSError, subprocess.SubprocessError):
        return dict(report, error="helper_failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify and discard the capture")
    parser.add_argument("--frontmost", action="store_true", help="capture only the frontmost window")
    result = capture(**vars(parser.parse_args()))
    print(json.dumps(result))
    raise SystemExit(0 if result["success"] else 1)
