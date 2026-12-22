#!/usr/bin/env python3
"""Classify captured batchModify output; never execute or retry Gmail writes."""

import argparse
import json
import sys

LIMIT = 65536


def accepted(exit_code, output):
    if exit_code != 0 or len(output) > LIMIT:
        return False
    if not output.strip():
        return True
    try:
        return json.loads(output) == {}
    except (ValueError, UnicodeError):
        return False


def classify(exit_code, output):
    valid = accepted(exit_code, output)
    result = {"status": "accepted" if valid else "unconfirmed", "readbackRequired": True}
    if valid:
        return result
    # Emit only fixed reason labels and validated HTTP status codes, never API
    # messages, which may include mailbox content or credential details.
    result["failureReason"] = "command_failed" if exit_code else "unexpected_output"
    if len(output) > LIMIT:
        result["failureReason"] = "output_limit"
        return result
    try:
        payload = json.loads(output)
    except (ValueError, UnicodeError):
        return result
    error = payload.get("error") if isinstance(payload, dict) else None
    if not isinstance(error, dict):
        return result
    code = error.get("code")
    if type(code) is not int or not 400 <= code <= 599:
        return result
    result["httpStatus"] = code
    if code == 403 and (
        error.get("message") == "Request had insufficient authentication scopes."
        or error.get("reason") == "insufficientPermissions"
    ):
        result["failureReason"] = "insufficient_scopes"
    elif code == 401:
        result["failureReason"] = "authentication_failed"
    elif code == 403:
        result["failureReason"] = "permission_denied"
    elif code == 429:
        result["failureReason"] = "rate_limited"
    else:
        result["failureReason"] = "api_error"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exit-code", required=True, type=int)
    args = parser.parse_args()
    result = classify(args.exit_code, sys.stdin.buffer.read(LIMIT + 1))
    print(json.dumps(result))
    return 0 if result["status"] == "accepted" else 1


if __name__ == "__main__":
    sys.exit(main())
