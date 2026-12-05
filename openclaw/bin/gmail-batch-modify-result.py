#!/usr/bin/env python3
"""Classify captured batchModify output; never execute or retry Gmail writes."""

import argparse
import json
import os
import re
import stat
import sys

LIMIT = 65536


def accepted(exit_code, output):
    if exit_code != 0 or len(output) > LIMIT:
        return False
    try:
        if isinstance(output, str):
            output = output.encode("utf-8")
        if len(output) > LIMIT:
            return False
        output = output.decode("utf-8")
    except UnicodeError:
        return False
    if not output.strip(" \t\r\n\v\f"):
        return True
    # Match only the empty JSON object, without JSON's encoding auto-detection
    # or parsing arbitrary (potentially deeply nested) captured output.
    return re.fullmatch(r"[ \t\r\n]*\{[ \t\r\n]*\}[ \t\r\n]*", output) is not None


def read_result_file(path):
    # Open first, then inspect the same descriptor: no check/open race and no
    # blocking on a FIFO. O_NOFOLLOW also refuses dangling symlinks.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("nonregular result file")
        chunks = []
        remaining = LIMIT + 1
        while remaining:
            chunk = os.read(fd, remaining)
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exit-code", required=True, type=int)
    parser.add_argument("--result-file", metavar="PATH")
    args = parser.parse_args()
    try:
        output = (read_result_file(args.result_file) if args.result_file is not None
                  else sys.stdin.buffer.read(LIMIT + 1))
        valid = accepted(args.exit_code, output)
    except (OSError, ValueError):
        valid = False
    print(json.dumps({"status": "accepted" if valid else "unconfirmed", "readbackRequired": True}))
    return 0 if valid else 1


if __name__ == "__main__":
    sys.exit(main())
