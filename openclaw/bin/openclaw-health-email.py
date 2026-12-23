#!/usr/bin/env python3
"""Bounded, gateway-independent email alert for OpenClaw component health."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

ROOT = Path(os.environ.get("OPENCLAW_HOME", str(Path.home() / ".openclaw")))
STATE = ROOT / "run/imsg-bridge-ensure/health-email.json"
DIAGNOSTICS = ROOT / "run/imsg-bridge-ensure/health-probe.json"
RECIPIENT = ROOT / "run/imsg-bridge-ensure/health-email-recipient"
NODE = os.environ.get("OPENCLAW_NODE", str(Path.home() / ".local/share/openclaw/runtimes/node-v24.24.0-darwin-arm64/bin/node"))
CHANNEL_PROBE = Path(__file__).with_name("openclaw-channel-probe.mjs")
GWS = os.environ.get("GWS_BIN", "/opt/homebrew/bin/gws")
READY_URL = os.environ.get("OPENCLAW_READY_URL", "http://127.0.0.1:18789/ready")
SUBJECT = "OpenClaw health alert"
BODY = "OpenClaw gateway or iMessage channel is unavailable. Check the Mac mini and OpenClaw health dashboard."
TIMEOUT_SUBJECT = "OpenClaw health check timed out"
TIMEOUT_BODY = ("The OpenClaw health check timed out on consecutive checks. "
                "Gateway or iMessage availability could not be verified; this does not confirm an outage. "
                "Check the Mac mini and health-probe diagnostics for timing and resource load.")
UNVERIFIED_SUBJECT = "OpenClaw health check could not verify status"
UNVERIFIED_BODY = ("The OpenClaw health check could not verify gateway or iMessage status on consecutive checks. "
                   "This does not confirm an outage. Check the Mac mini and health-probe diagnostics.")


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
        raise subprocess.CalledProcessError(proc.returncode, args, output=out)
    return json.loads(out)


def probe_health():
    started = time.monotonic()
    stage_started = started
    stage = "readiness"
    result = {"checked_at": datetime.now(timezone.utc).isoformat(), "healthy": False,
              "stage_ms": {}, "limits_ms": {"readiness": 3000, "channel_transport": 15000,
                                            "channel_process": 20000}}

    def finish(reason):
        result["reason"] = reason
        result["stage"] = stage
        result["stage_ms"][stage] = round((time.monotonic() - stage_started) * 1000)
        result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        result["load_average"] = list(os.getloadavg())
        result["cpu_count"] = os.cpu_count()
        return result

    try:
        with urllib.request.urlopen(READY_URL, timeout=3) as response:
            data = json.load(response)
        if not isinstance(data, dict) or not isinstance(data.get("suppressed", []), list):
            return finish("invalid_response")
        result["ready"] = data.get("ready") is True
        result["imessage_suppressed"] = "imessage" in data.get("suppressed", [])
        if not result["ready"]:
            return finish("gateway_not_ready")
        if result["imessage_suppressed"]:
            return finish("imessage_suppressed")
        result["stage_ms"][stage] = round((time.monotonic() - stage_started) * 1000)
        stage = "channel_status"
        stage_started = time.monotonic()
        data = command([NODE, str(CHANNEL_PROBE)], 20)
        transport = data.get("_probe", {})
        if not isinstance(transport, dict) or not transport:
            return finish("invalid_response")
        if transport:
            reason = transport.get("reason")
            if reason not in {"healthy", "status_timeout", "gateway_credentials_required",
                              "gateway_unavailable", "connection_closed", "invalid_response",
                              "gateway_auth_failed", "rpc_failed"}:
                return finish("invalid_response")
            rpc_stage = transport.get("stage")
            if rpc_stage not in {"socket_connect", "handshake", "channel_rpc"}:
                return finish("invalid_response")
            result["rpc_stage"] = rpc_stage
            timings = transport.get("timings_ms", {})
            if not isinstance(timings, dict):
                return finish("invalid_response")
            result["rpc_timings_ms"] = {k: v for k, v in timings.items()
                                        if k in {"socket_connect", "handshake", "channel_rpc"}
                                        and type(v) is int and v >= 0}
            if transport.get("ok") is not True:
                return finish(reason if reason != "healthy" else "invalid_response")
        accounts = data.get("channelAccounts", {}).get("imessage", [])
        if not isinstance(accounts, list):
            return finish("invalid_response")
        account = next((a for a in accounts if isinstance(a, dict)
                        and a.get("accountId") == "default"), None)
        if account is None:
            return finish("default_account_missing")
        probe = account.get("probe", {})
        if not isinstance(probe, dict):
            return finish("invalid_response")
        result.update(running=account.get("running") is True,
                      connected=account.get("connected") is True,
                      probe_ok=probe.get("ok") is True,
                      has_channel_error=bool(account.get("lastError")))
        for key, reason in (("running", "channel_not_running"),
                            ("connected", "channel_not_connected"),
                            ("probe_ok", "channel_probe_failed")):
            if not result[key]:
                return finish(reason)
        result["healthy"] = True
        return finish("healthy")
    except subprocess.TimeoutExpired:
        return finish("process_timeout")
    except subprocess.CalledProcessError as exc:
        result["exit_code"] = exc.returncode
        try:
            error_type = json.loads(exc.output).get("error", {}).get("type")
            if error_type in {"gateway_credentials_required", "gateway_timeout",
                              "gateway_unavailable", "gateway_auth_failed"}:
                result["cli_error_type"] = error_type
        except (ValueError, TypeError, AttributeError):
            pass
        return finish("command_failed")
    except urllib.error.HTTPError as exc:
        result["http_status"] = exc.code
        return finish("http_error")
    except TimeoutError:
        return finish("request_timeout")
    except urllib.error.URLError as exc:
        return finish("request_timeout" if isinstance(exc.reason, TimeoutError) else "io_error")
    except OSError:
        return finish("io_error")
    except (ValueError, TypeError, AttributeError):
        return finish("invalid_response")
    except RuntimeError:
        return finish("command_failed")


def health():
    return probe_health()["healthy"]


def save(state):
    write_json(STATE, state)


def write_json(path, state):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
        os.fchmod(f.fileno(), 0o600)
        json.dump(state, f)
        f.flush()
        os.fsync(f.fileno())
        name = f.name
    os.replace(name, path)


def record_probe(probe):
    # Fixed-size history survives recovery without retaining raw provider output.
    try:
        previous = json.loads(DIAGNOSTICS.read_text()) if DIAGNOSTICS.exists() else {}
        if not isinstance(previous, dict):
            previous = {}
    except (OSError, ValueError):
        previous = {}
    history = previous.get("recent", [])
    if not isinstance(history, list):
        history = []
    write_json(DIAGNOSTICS, {"schema": 1, "latest": probe,
                            "last_failure": probe if not probe["healthy"] else previous.get("last_failure"),
                            "recent": (history + [probe])[-24:]})


def tick(healthy, state, send, can_send=lambda: True, failure_kind="unavailable"):
    if healthy:
        save({"failures": 0, "attempted": False})
        return "healthy"
    failures = min(2, int(state.get("failures", 0)) + 1)
    attempted = state.get("attempted") is True
    if failures < 2 or attempted:
        save({"failures": failures, "attempted": attempted, "failure_kind": failure_kind})
        return "waiting" if not attempted else "already attempted"
    if not can_send():
        save({"failures": failures, "attempted": False, "failure_kind": failure_kind})
        return "email not configured or Gmail account unavailable"
    # Persist before sending: ambiguous failures must never cause duplicate mail.
    save({"failures": failures, "attempted": True, "failure_kind": failure_kind})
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
        status = command([NODE, GWS, "auth", "list"], 15)
        return any(entry.get("email") == account for entry in status.get("accounts", [])
                   if isinstance(entry, dict))
    except (OSError, ValueError, TypeError, AttributeError, RuntimeError, subprocess.SubprocessError):
        return False


def failure_kind(probe):
    if probe.get("reason") in {"process_timeout", "request_timeout", "status_timeout"}:
        return "timeout"
    if probe.get("reason") in {"gateway_not_ready", "imessage_suppressed", "channel_not_running",
                               "channel_not_connected", "channel_probe_failed"}:
        return "unavailable"
    return "unverified"


def alert_text(kind):
    if kind == "timeout":
        return TIMEOUT_SUBJECT, TIMEOUT_BODY
    if kind == "unavailable":
        return SUBJECT, BODY
    return UNVERIFIED_SUBJECT, UNVERIFIED_BODY


def send(kind="unavailable"):
    recipient = configure_account()
    subject, body = alert_text(kind)
    result = command([NODE, GWS, "gmail", "+send", "--to", recipient,
                      "--subject", subject, "--body", body], 35)
    if not isinstance(result, dict) or not result.get("id"):
        raise RuntimeError("send receipt unavailable")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help="read-only diagnostic; no state changes or email")
    args = parser.parse_args()
    probe = probe_health()
    print("health-probe:", json.dumps(probe, sort_keys=True), flush=True)
    if args.probe:
        return 0 if probe["healthy"] else 1
    try:
        record_probe(probe)
    except (OSError, ValueError):
        print("health-email: diagnostic snapshot write failed", flush=True)
    try:
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        if not isinstance(state, dict):
            raise ValueError("invalid state")
        kind = failure_kind(probe)
        # Mixed timeout/definite-failure pairs cannot establish consecutive outages.
        alert_kind = kind
        if state.get("failures") and state.get("failure_kind") != kind:
            alert_kind = "unverified"
        print("health-email:", tick(probe["healthy"], state, lambda: send(alert_kind), can_send, kind))
    except (OSError, ValueError, TypeError, RuntimeError, subprocess.SubprocessError):
        print("health-email: check or delivery failed; inspect local state")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
