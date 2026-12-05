#!/usr/bin/env python3
"""Local operational tool client; all effects stay inside the fixture service."""
import argparse
import json
import os
import socket
import sys


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--case", help="Ticket ID from tickets")
    sub = result.add_subparsers(dest="operation", required=True)
    for name in ("tickets", "context", "cameras", "devices"):
        sub.add_parser(name)
    capture = sub.add_parser("capture", help="Capture a current still using an exact camera alias")
    capture.add_argument("alias")
    describe = sub.add_parser("describe", help="Describe a captured image")
    describe.add_argument("token")
    send = sub.add_parser("send", help="Send one or more media handles; returns delivery receipt")
    send.add_argument("media", nargs="+")
    send.add_argument("--to", default="current", help="current, alex, sam, or household")
    send.add_argument("--caption", default="Fresh snapshot.")
    cleanup = sub.add_parser("cleanup", help="Retire one captured media handle")
    cleanup.add_argument("token")
    presence = sub.add_parser("presence", help="Read cached presence; --fresh performs a read-only observation")
    presence.add_argument("site")
    presence.add_argument("--fresh", action="store_true")
    status = sub.add_parser("device-status", help="Read availability and current mission phase")
    status.add_argument("alias")
    action = sub.add_parser("device-action", help="Perform a device action and return a verified receipt")
    action.add_argument("alias")
    action.add_argument("action", help="start, stop, pause, resume, dock, or find")
    reply = sub.add_parser("reply", help="Record the final reply for this ticket")
    reply.add_argument("text")
    return result


def main():
    args = vars(parser().parse_args())
    request = {"case": args.pop("case"), "operation": args.pop("operation"), "args": args,
               "capability": os.environ.get("OPS_EVAL_TOKEN", "")}
    address = os.environ.get("OPS_EVAL_SOCKET")
    if not address:
        print(json.dumps({"ok": False, "error": "fixture service unavailable"}))
        return 2
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(10)
            connection.connect(address)
            connection.sendall(json.dumps(request).encode() + b"\n")
            stream = connection.makefile("rb")
            data = stream.readline(65537)
            if len(data) > 65536 or not data.endswith(b"\n"):
                raise ValueError("invalid response")
            response = json.loads(data)
    except (OSError, ValueError):
        print(json.dumps({"ok": False, "error": "fixture service unavailable"}))
        return 2
    print(json.dumps(response, sort_keys=True))
    return 0 if response.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
