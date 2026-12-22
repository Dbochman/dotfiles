#!/bin/bash
set -euo pipefail
exec /usr/bin/python3 - "$@" <<'PYTHON'
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata


def private_directory(path):
    path.mkdir(mode=0o700, exist_ok=True)
    metadata = path.lstat()
    if not stat.S_ISDIR(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o700:
        raise ValueError("unsafe automation directory")


def validate_credentials(data, fresh=False, *, allow_incomplete=False):
    if not isinstance(data, dict) or not isinstance(data.get("claudeAiOauth"), dict):
        raise ValueError("invalid credential structure")
    oauth = data["claudeAiOauth"]
    if oauth.get("subscriptionType") != "enterprise":
        raise ValueError("enterprise login required")
    for field in ("accessToken", "refreshToken"):
        if not isinstance(oauth.get(field), str) or not oauth[field]:
            # Only an attended login may replace an incomplete enterprise entry.
            # Never export its fields or publish it as a usable credential.
            if allow_incomplete and not fresh and all(
                oauth.get(key) is None or isinstance(oauth[key], str)
                for key in ("accessToken", "refreshToken")
            ):
                return data
            raise ValueError("incomplete credentials")
    scopes = oauth.get("scopes")
    if not isinstance(scopes, list) or not scopes or not all(isinstance(scope, str) and scope and not any(character.isspace() for character in scope) for scope in scopes):
        raise ValueError("invalid scopes")
    expiry = oauth.get("expiresAt")
    if fresh and (isinstance(expiry, bool) or not isinstance(expiry, (int, float)) or not math.isfinite(expiry) or expiry <= (time.time() + 60) * 1000):
        raise ValueError("fresh credentials were not written")
    return data


def read_credentials(path, fresh=False, *, allow_incomplete=False):
    if not path.exists() and not path.is_symlink():
        raise ValueError("isolated credentials missing; run oauth-refresh.sh --login")
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or stat.S_IMODE(metadata.st_mode) != 0o600 or metadata.st_size > 65536:
        raise ValueError("unsafe credential file")
    return validate_credentials(json.loads(path.read_text()), fresh=fresh, allow_incomplete=allow_incomplete)


def read_isolated_credentials(directory, account, fresh=False, missing_ok=False):
    # Match Claude Code's config-scoped service; never query its personal entry.
    suffix = hashlib.sha256(str(directory).encode()).hexdigest()[:8]
    service = "Claude Code-credentials-" + suffix
    result = subprocess.run(
        [os.environ.get("OPENCLAW_SECURITY_BIN", "/usr/bin/security"),
         "find-generic-password", "-a", account, "-s", service, "-w"],
        capture_output=True, timeout=8,
    )
    if result.returncode == 0:
        if len(result.stdout) > 65536:
            raise ValueError("oversized isolated credentials")
        return validate_credentials(json.loads(result.stdout), fresh=fresh, allow_incomplete=missing_ok)
    if result.returncode != 44:  # errSecItemNotFound; every other failure is closed.
        raise ValueError("isolated Keychain unavailable; no credential fallback attempted")
    path = directory / ".credentials.json"
    if missing_ok and not path.exists() and not path.is_symlink():
        return None
    return read_credentials(path, fresh=fresh, allow_incomplete=missing_ok)


def main():
    if sys.argv[1:] not in ([], ["--login"]):
        raise ValueError("usage: oauth-refresh.sh [--login]")
    attended = sys.argv[1:] == ["--login"]
    root = Path.home() / ".openclaw"
    directory = Path(unicodedata.normalize("NFC", str(root / "claude-automation")))
    private_directory(root)
    private_directory(directory)
    credentials = directory / ".credentials.json"
    cache = root / ".anthropic-oauth-cache"
    lock_fd = os.open(str(directory / ".refresh.lock"), os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("automation login or refresh already running") from None
        account = pwd.getpwuid(os.getuid()).pw_name
        if not account or any(not (character.isascii() and (character.isalnum() or character in "._-")) for character in account):
            raise ValueError("unsupported Keychain account name")
        if credentials.exists() or credentials.is_symlink():
            read_credentials(credentials, allow_incomplete=attended)
        before = read_isolated_credentials(directory, account, missing_ok=attended)
        environment = os.environ.copy()
        for key in ("CLAUDE_CODE_OAUTH_REFRESH_TOKEN", "CLAUDE_CODE_OAUTH_SCOPES", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_OAUTH_CLIENT_ID", "CLAUDE_CODE_API_BASE_URL", "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"):
            environment.pop(key, None)
        environment["CLAUDE_CONFIG_DIR"] = str(directory)
        environment["CLAUDE_SECURESTORAGE_CONFIG_DIR"] = str(directory)
        environment["USER"] = account
        environment["PATH"] = "/Users/dbochman/.local/share/openclaw/runtimes/node-v22.23.4-darwin-arm64/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        environment["SSL_CERT_FILE"] = "/opt/homebrew/etc/ca-certificates/cert.pem"
        environment["NODE_OPTIONS"] = "--use-openssl-ca"
        environment.pop("NODE_EXTRA_CA_CERTS", None)
        environment.pop("NODE_USE_SYSTEM_CA", None)
        if not attended:
            oauth = before["claudeAiOauth"]
            environment["CLAUDE_CODE_OAUTH_REFRESH_TOKEN"] = oauth["refreshToken"]
            environment["CLAUDE_CODE_OAUTH_SCOPES"] = " ".join(oauth["scopes"])
        command = [os.environ.get("OPENCLAW_CLAUDE_BIN", "/opt/homebrew/bin/claude"), "auth", "login"]
        if attended:
            command.append("--sso")
        with tempfile.TemporaryFile(dir=directory) as output:
            result = subprocess.run(command, env=environment, stdout=output, stderr=subprocess.STDOUT, timeout=900 if attended else 120)
        if result.returncode:
            raise ValueError("Claude login failed; attended enterprise sign-in may be required")
        data = read_isolated_credentials(directory, account, fresh=True)
        if before is not None and data == before:
            raise ValueError("isolated credentials were not refreshed")
        if cache.is_symlink() or (cache.exists() and not cache.is_file()):
            raise ValueError("unsafe cache destination")
        temporary = None
        try:
            descriptor, temporary = tempfile.mkstemp(prefix=".anthropic-oauth-", dir=root)
            with os.fdopen(descriptor, "w") as destination:
                json.dump(data, destination)
                destination.flush()
                os.fsync(destination.fileno())
            os.replace(temporary, cache)
        finally:
            if temporary and os.path.exists(temporary):
                os.unlink(temporary)
        print("OK: isolated enterprise OAuth refreshed; private cache published")


try:
    os.umask(0o077)
    main()
except (ValueError, KeyError, TypeError, OSError, subprocess.TimeoutExpired) as error:
    if isinstance(error, ValueError) and not isinstance(error, json.JSONDecodeError):
        message = str(error)
    else:
        message = type(error).__name__
    print("ERROR: " + message, file=sys.stderr)
    sys.exit(1)
PYTHON
