#!/bin/bash

set -euo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SCRIPT="$ROOT/bin/imsg-bridge-ensure"
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/home" "$TMP/bin"
EVENTS="$TMP/events"
READY="$TMP/bridge-ready"
SUPPRESSED="$TMP/suppressed"

printf '%s\n' \
  '#!/bin/bash' \
  'set -euo pipefail' \
  'case "${1:-}" in' \
  '  status)' \
  '    if [[ -f "$FAKE_READY" ]]; then' \
  '      printf '\''{"bridge_version":2,"v2_ready":true}\n'\''' \
  '    else' \
  '      printf '\''{"bridge_version":0,"v2_ready":false}\n'\''' \
  '    fi' \
  '    ;;' \
  '  launch)' \
  '    printf '\''imsg %s\n'\'' "$*" >> "$FAKE_EVENTS"' \
  '    if [[ " $* " != *" --kill-only "* ]]; then touch "$FAKE_READY"; fi' \
  '    printf '\''{"ok":true}\n'\''' \
  '    ;;' \
  '  *) exit 2 ;;' \
  'esac' > "$TMP/bin/imsg"

printf '%s\n' \
  '#!/bin/bash' \
  'set -euo pipefail' \
  'printf '\''launchctl %s\n'\'' "$*" >> "$FAKE_EVENTS"' \
  'exit 0' > "$TMP/bin/launchctl"

printf '%s\n' \
  '#!/bin/bash' \
  'if [[ "${FAKE_GATEWAY_UNAVAILABLE:-0}" == 1 ]]; then exit 1; elif [[ -f "$FAKE_SUPPRESSED" ]]; then printf '\''{"ready":true,"suppressed":["imessage"]}\n'\''; else printf '\''{"ready":true}\n'\''; fi' > "$TMP/bin/curl"

printf '%s\n' \
  '#!/bin/bash' \
  'printf '\''openclaw %s\n'\'' "$*" >> "$FAKE_EVENTS"' \
  'exit "${FAKE_CLI_EXIT:-0}"' > "$TMP/bin/openclaw"

printf '%s\n' '#!/bin/bash' 'exec "$@"' > "$TMP/bin/node"
chmod +x "$TMP/bin/imsg" "$TMP/bin/launchctl" "$TMP/bin/curl" "$TMP/bin/openclaw" "$TMP/bin/node"
mkdir -p "$TMP/home/.openclaw"
: > "$TMP/home/.openclaw/.secrets-cache"

run_watchdog() {
  env \
    HOME="$TMP/home" \
    OPENCLAW_HOME="$TMP/home/.openclaw" \
    IMSG_BIN="$TMP/bin/imsg" \
    LAUNCHCTL_BIN="$TMP/bin/launchctl" \
    CURL_BIN="$TMP/bin/curl" \
    OPENCLAW_BIN="$TMP/bin/openclaw" \
    OPENCLAW_NODE="$TMP/bin/node" \
    FAKE_EVENTS="$EVENTS" \
    FAKE_READY="$READY" \
    FAKE_SUPPRESSED="$SUPPRESSED" \
    IMSG_BRIDGE_STARTUP_DELAY_SECONDS=0 \
    IMSG_BRIDGE_MIN_REPAIR_INTERVAL_SECONDS=0 \
    IMSG_BRIDGE_POLL_ATTEMPTS=2 \
    IMSG_BRIDGE_POLL_INTERVAL_SECONDS=0 \
    IMSG_BRIDGE_GATEWAY_POLL_ATTEMPTS=1 \
    "$SCRIPT"
}

run_watchdog

grep -q 'imsg launch --kill-only --json' "$EVENTS"
grep -q 'imsg launch --json' "$EVENTS"
grep -q 'launchctl kickstart -k gui/' "$EVENTS"
grep -q 'bridge repaired and gateway restarted successfully' \
  "$TMP/home/.openclaw/logs/imsg-bridge-ensure.log"

: > "$EVENTS"
run_watchdog

if grep -qE 'imsg launch|launchctl kickstart' "$EVENTS"; then
  echo "healthy second run unexpectedly attempted a repair" >&2
  exit 1
fi

touch "$SUPPRESSED"
run_watchdog
run_watchdog
[[ $(grep -c '^openclaw gateway call channels.start' "$EVENTS") -eq 1 ]]
rm "$SUPPRESSED"
run_watchdog
touch "$SUPPRESSED"
run_watchdog
[[ $(grep -c '^openclaw gateway call channels.start' "$EVENTS") -eq 2 ]]
rm "$SUPPRESSED"
run_watchdog
touch "$SUPPRESSED"
FAKE_CLI_EXIT=1 run_watchdog
FAKE_CLI_EXIT=1 run_watchdog
[[ $(grep -c '^openclaw gateway call channels.start' "$EVENTS") -eq 3 ]]
grep -q 'manual review required' "$TMP/home/.openclaw/logs/imsg-bridge-ensure.log"
rm "$SUPPRESSED"
FAKE_GATEWAY_UNAVAILABLE=1 run_watchdog
touch "$SUPPRESSED"
run_watchdog
[[ $(grep -c '^openclaw gateway call channels.start' "$EVENTS") -eq 3 ]]

echo "imsg bridge watchdog tests passed"
