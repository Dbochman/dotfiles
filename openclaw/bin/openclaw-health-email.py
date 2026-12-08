#!/usr/bin/env python3
"""Bounded, gateway-independent email alert for OpenClaw component health."""

import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import urllib.error
import urllib.request

ROOT = Path(os.environ.get("OPENCLAW_HOME", str(Path.home() / ".openclaw")))
STATE = ROOT / "run/imsg-bridge-ensure/health-email.json"
RECIPIENT = ROOT / "run/imsg-bridge-ensure/health-email-recipient"
NODE = os.environ.get("OPENCLAW_NODE", str(Path.home() / ".local/share/openclaw/runtimes/node-v24.22.1-darwin-arm64/bin/node"))
CLI = os.environ.get("OPENCLAW_BIN", "/opt/homebrew/bin/openclaw")
GWS = os.environ.get("GWS_BIN", "/opt/homebrew/bin/gws")
READY_URL = os.environ.get("OPENCLAW_READY_URL", "http://127.0.0.1:18789/ready")
SUBJECT = "OpenClaw health alert"
BODY = "OpenClaw gateway or iMessage channel is unavailable. Check the Mac mini and OpenClaw health dashboard."


def command(args, timeout):
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            start_new_session=True, env=os.environ.copy())
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise
    if proc.returncode:
        raise RuntimeError("command failed")
    return json.loads(out)


def health():
    try:
        with urllib.request.urlopen(READY_URL, timeout=3) as response:
            data = json.load(response)
        if data.get("ready") is not True or "imessage" in data.get("suppressed", []):
            return False
        data = command([NODE, CLI, "gateway", "call", "channels.status", "--params",
                        '{"probe":true}', "--json", "--timeout", "15000"], 20)
        accounts = data.get("channelAccounts", {}).get("imessage", [])
        return any(a.get("accountId") == "default" and a.get("running") is True
                   and a.get("connected") is True and a.get("probe", {}).get("ok") is True
                   for a in accounts)
    except (OSError, ValueError, TypeError, AttributeError, subprocess.TimeoutExpired, RuntimeError):
        return False


def save(state):
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE.parent, delete=False) as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
        name = f.name
    os.replace(name, STATE)


def tick(healthy, state, send, can_send=lambda: True):
    if healthy:
        save({"failures": 0, "attempted": False})
        return "healthy"
    failures = min(2, int(state.get("failures", 0)) + 1)
    attempted = state.get("attempted") is True
    if failures < 2 or attempted:
        save({"failures": failures, "attempted": attempted})
        return "waiting" if not attempted else "already attempted"
    if not can_send():
        save({"failures": failures, "attempted": False})
        return "email not configured or Gmail send permission unavailable"
    # Persist before sending: ambiguous failures must never cause duplicate mail.
    save({"failures": failures, "attempted": True})
    send()
    return "alert sent"


def configure_account():
    recipient = RECIPIENT.read_text().strip()
    account = os.environ.get("DYLAN_EMAIL", "")
    if not recipient or recipient != account:
        raise RuntimeError("alert recipient or account unavailable")
    os.environ["GOOGLE_WORKSPACE_CLI_ACCOUNT"] = account
    os.environ["PATH"] = f"{Path(NODE).parent}:/opt/homebrew/bin:/usr/bin:/bin"
    return recipient


def can_send():
    try:
        account = configure_account()
        status = command([NODE, GWS, "auth", "status", "--account", account], 15)
        scopes = status.get("scopes", [])
        return any(scope in ("https://www.googleapis.com/auth/gmail.send",
                             "https://www.googleapis.com/auth/gmail.modify",
                             "https://mail.google.com/") for scope in scopes)
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError, subprocess.TimeoutExpired):
        return False


def send():
    recipient = configure_account()
    result = command([NODE, GWS, "gmail", "+send", "--to", recipient,
                      "--subject", SUBJECT, "--body", BODY], 35)
    if not isinstance(result, dict) or not result.get("id"):
        raise RuntimeError("send receipt unavailable")


def main():
    try:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        if not isinstance(state, dict):
            raise ValueError("invalid state")
        print("health-email:", tick(health(), state, send, can_send))
    except (OSError, ValueError, TypeError, RuntimeError, subprocess.TimeoutExpired):
        print("health-email: check or delivery failed; inspect local state")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
