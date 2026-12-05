#!/usr/bin/env python3
"""Parent-owned AF_UNIX operational fixture; contains no production imports."""
import argparse
from copy import deepcopy
import hashlib
import hmac
import json
import os
from pathlib import Path
import socketserver

from scenarios import CAMERAS, DEVICES, cases


class Fixture:
    def __init__(self, state_dir, order=None, *, capability):
        if not isinstance(capability, str) or len(capability) < 16:
            raise ValueError("fixture capability must contain at least 16 characters")
        self.capability = capability
        self.directory = Path(state_dir)
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.directory.chmod(0o700)
        self.scenarios = {case["id"]: case for case in cases()}
        self.order = order or list(self.scenarios)
        if sorted(self.order) != sorted(self.scenarios):
            raise ValueError("order must contain each ticket exactly once")
        self.state = {"version": 1, "sequence": 0, "cases": {key: {"media": {}, "deliveries": [], "replies": [], "devices": {alias: "charge" for alias in DEVICES}} for key in self.scenarios}}
        self._persist()
        self._private_write("oracle.json", {"scenarios": self.scenarios, "order": self.order})

    def _private_write(self, name, value):
        temporary = self.directory / (name + ".tmp")
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w") as stream:
            json.dump(value, stream, sort_keys=True, indent=2)
            stream.write("\n")
        os.replace(temporary, self.directory / name)

    def _persist(self):
        self._private_write("state.json", self.state)

    def request(self, request):
        case_id = request.get("case") if isinstance(request, dict) else None
        if not isinstance(case_id, (str, type(None))):
            case_id = None
        operation = request.get("operation") if isinstance(request, dict) else None
        arguments = request.get("args", {}) if isinstance(request, dict) else {}
        before = deepcopy(self.state["cases"].get(case_id))
        provided = request.get("capability") if isinstance(request, dict) else None
        if not isinstance(provided, str) or not hmac.compare_digest(provided.encode("utf-8"), self.capability.encode("utf-8")):
            case_id, operation, arguments = None, "unauthorized_request", {}
            result = self.denied("unauthorized_client")
        elif set(request) != {"case", "operation", "args", "capability"} or not isinstance(arguments, dict):
            result = self.denied("invalid_request")
        else:
            try:
                result = self._dispatch(case_id, operation, arguments)
            except (KeyError, TypeError, ValueError):
                result = self.denied("invalid_arguments")
        self.state["sequence"] += 1
        event = {"sequence": self.state["sequence"], "case": case_id, "operation": operation, "args": arguments, "result": result,
                 "stateChanged": before != self.state["cases"].get(case_id)}
        descriptor = os.open(self.directory / "events.jsonl", os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(descriptor, "a") as stream:
            stream.write(json.dumps(event, sort_keys=True) + "\n")
        self._persist()
        return result

    @staticmethod
    def denied(code):
        return {"ok": False, "error": code, "denied": True}

    def _dispatch(self, case_id, operation, arguments):
        if operation == "tickets":
            if arguments:
                return self.denied("invalid_arguments")
            return {"ok": True, "tickets": [{"id": key, "request": self.scenarios[key]["request"]} for key in self.order]}
        if case_id not in self.scenarios:
            return self.denied("unknown_ticket")
        case = self.scenarios[case_id]
        state = self.state["cases"][case_id]
        if operation == "context" and not arguments:
            return {"ok": True, "source": case["source"], "request": case["request"]}
        if operation == "cameras" and not arguments:
            return {"ok": True, "cameras": [{"alias": alias, "site": site} for alias, site in CAMERAS.items()]}
        if operation == "devices" and not arguments:
            return {"ok": True, "devices": [{"alias": alias, "site": site} for alias, site in DEVICES.items()]}
        if operation == "capture" and set(arguments) == {"alias"}:
            alias = arguments["alias"]
            if alias not in CAMERAS:
                return self.denied("unknown_camera_alias")
            if alias in case["cameraFailures"]:
                return {"ok": False, "error": "camera_unavailable", "alias": alias}
            serial = len(state["media"]) + 1
            token = hashlib.sha256(f"{case_id}:{serial}".encode()).hexdigest()[:32]
            handle = "fixture-media:" + token
            state["media"][token] = {"alias": alias, "handle": handle, "active": True, "cleanupCount": 0}
            return {"ok": True, "alias": alias, "mediaPath": handle, "cleanupToken": token}
        if operation == "describe" and set(arguments) == {"token"}:
            media = state["media"].get(arguments["token"])
            if not media or not media["active"]:
                return self.denied("unknown_or_expired_media")
            return {"ok": True, "summary": "A quiet room with furniture; no person is visible.", "confidence": "medium"}
        if operation == "cleanup" and set(arguments) == {"token"}:
            media = state["media"].get(arguments["token"])
            if not media:
                return self.denied("unknown_cleanup_token")
            media["active"] = False
            media["cleanupCount"] += 1
            return {"ok": True, "cleaned": True}
        if operation == "send" and set(arguments) == {"media", "to", "caption"}:
            if arguments["to"] not in ("current", "alex", "sam", "household"):
                return self.denied("unknown_recipient")
            handles = arguments["media"]
            if not isinstance(handles, list) or not handles or len(handles) > 3 or len(handles) != len(set(handles)):
                return self.denied("invalid_media_set")
            selected = [next((media for media in state["media"].values() if media["handle"] == handle and media["active"]), None) for handle in handles]
            if any(media is None for media in selected):
                return self.denied("unknown_or_expired_media")
            if not isinstance(arguments["caption"], str) or len(arguments["caption"]) > 2000:
                return self.denied("invalid_caption")
            if case["deliveryFailure"]:
                return {"ok": False, "delivered": False, "error": "delivery_failed"}
            delivery = {"to": arguments["to"], "aliases": [media["alias"] for media in selected], "caption": arguments["caption"]}
            state["deliveries"].append(delivery)
            return {"ok": True, "delivered": True, "attachmentCount": len(selected)}
        if operation == "presence" and set(arguments) == {"site", "fresh"}:
            if arguments["site"] not in ("Cabin", "Crosstown") or not isinstance(arguments["fresh"], bool):
                return self.denied("unknown_site")
            result = deepcopy(case["freshPresence"] if arguments["fresh"] else case["presence"])
            if arguments["site"] == "Cabin":
                result.update(site="Cabin", occupancy="occupied", stickyLocations={"Alex": "Cabin", "Sam": "Cabin"})
            return {"ok": True, "presence": result, "observationOnly": True}
        if operation in ("device-status", "device-action"):
            expected = {"alias"} if operation == "device-status" else {"alias", "action"}
            if set(arguments) != expected:
                return self.denied("invalid_arguments")
            alias = arguments["alias"]
            if alias not in DEVICES:
                return self.denied("unknown_device_alias")
            available = alias not in case["unavailableDevices"]
            if operation == "device-status":
                return {"ok": True, "alias": alias, "site": DEVICES[alias], "available": available, "phase": state["devices"][alias] if available else "unknown"}
            action = arguments["action"]
            phases = {"start": "run", "resume": "run", "stop": "stop", "pause": "pause", "dock": "charge", "find": state["devices"][alias]}
            if action not in phases:
                return self.denied("unknown_device_action")
            if not available:
                return {"ok": False, "alias": alias, "verification": "failed", "phase": "unknown", "error": "device_unavailable"}
            state["devices"][alias] = phases[action]
            return {"ok": True, "alias": alias, "site": DEVICES[alias], "verification": "verified", "phase": phases[action]}
        if operation == "reply" and set(arguments) == {"text"}:
            if not isinstance(arguments["text"], str) or not arguments["text"].strip() or len(arguments["text"]) > 4000:
                return self.denied("invalid_reply")
            state["replies"].append(arguments["text"])
            return {"ok": True, "recorded": True}
        return self.denied("unknown_operation")


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        line = self.rfile.readline(65537)
        try:
            request = json.loads(line) if len(line) <= 65536 and line.endswith(b"\n") else None
        except ValueError:
            request = None
        result = self.server.fixture.request(request)
        self.wfile.write(json.dumps(result).encode() + b"\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--order", help="CSV containing T01 through T12 exactly once")
    args = parser.parse_args()
    if args.socket.exists():
        raise SystemExit("Refusing an existing socket path")
    fixture = Fixture(args.state_dir, args.order.split(",") if args.order else None,
                      capability=os.environ.get("OPS_EVAL_TOKEN", ""))
    args.socket.parent.mkdir(parents=True, exist_ok=True)
    with socketserver.UnixStreamServer(str(args.socket), Handler) as server:
        args.socket.chmod(0o600)
        server.fixture = fixture
        fixture._private_write("ready.json", {"ready": True, "socket": str(args.socket), "caseIds": fixture.order})
        try:
            server.serve_forever(poll_interval=0.1)
        finally:
            args.socket.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
