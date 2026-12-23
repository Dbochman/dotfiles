#!/usr/bin/env bash
# Resolve the protected owner route and run one bounded delivery pass.

set -euo pipefail
umask 077

readonly SERVICE="home-event-delivery"
readonly ROOT="$HOME/.openclaw/home-events"
readonly STATE="$ROOT/state"
readonly DELIVERY="$HOME/.openclaw/bin/home-event-delivery.py"
readonly PYTHON="/opt/homebrew/bin/python3"
readonly SECRETS_CACHE="$HOME/.openclaw/.secrets-cache"
readonly LOG_DIR="$HOME/.openclaw/logs"
readonly LOG="$LOG_DIR/home-event-delivery.log"
readonly LOG_LIMIT=262144
readonly LOG_KEEP=131072

fail() {
  printf '%s: protected runtime is unavailable\n' "$SERVICE" >&2
  exit 1
}

require_private_dirs() {
  local path metadata line
  for path in "$@"; do
    [ -d "$path" ] && [ ! -L "$path" ] || fail "protected runtime is unavailable"
  done
  metadata=$(/usr/bin/stat -f '%u %Lp' "$@" 2>/dev/null) \
    || fail "protected runtime is unavailable"
  while IFS= read -r line; do
    [ "$line" = "$EUID 700" ] || fail "protected runtime is unavailable"
  done <<< "$metadata"
}

require_private_files() {
  local path metadata line
  for path in "$@"; do
    [ -f "$path" ] && [ ! -L "$path" ] || fail
  done
  metadata=$(/usr/bin/stat -f '%u %Lp' "$@" 2>/dev/null) || fail
  while IFS= read -r line; do
    [ "$line" = "$EUID 600" ] || fail
  done <<< "$metadata"
}

prepare_log() {
  [ -d "$LOG_DIR" ] && [ ! -L "$LOG_DIR" ] || fail
  [ -O "$LOG_DIR" ] || fail
  [ ! -L "$LOG" ] || fail
  if [ ! -e "$LOG" ]; then
    (set -o noclobber; : > "$LOG") 2>/dev/null || fail
  fi
  [ -f "$LOG" ] || fail
  local metadata log_mode log_size
  metadata=$(/usr/bin/stat -f '%Lp %z' "$LOG") || fail
  read -r log_mode log_size <<< "$metadata"
  if [ "$log_mode" != 600 ]; then /bin/chmod 600 "$LOG"; fi
  if [ "$log_size" -gt "$LOG_LIMIT" ]; then
    local temporary
    temporary=$(/usr/bin/mktemp "$LOG_DIR/.home-event-delivery.XXXXXX") || fail
    /usr/bin/tail -c "$LOG_KEEP" "$LOG" > "$temporary" \
      && /bin/chmod 600 "$temporary" \
      && /bin/mv -f "$temporary" "$LOG" || fail
  fi
}

run_delivery() (
  local target=""
  local -a child_env
  set +a
  set +x
  unset OPENCLAW_DYLAN_IMESSAGE_TARGET DYLAN_CHAT_ID
  unset OPENCLAW_GATEWAY_TOKEN OPENCLAW_GATEWAY_PASSWORD
  # shellcheck disable=SC1090
  . "$SECRETS_CACHE" >/dev/null 2>&1 || exit 1
  set +x
  target="${OPENCLAW_DYLAN_IMESSAGE_TARGET:-}"
  if [ -z "$target" ] && [[ "${DYLAN_CHAT_ID:-}" =~ ^[1-9][0-9]{0,17}$ ]]; then
    target="chat_id:${DYLAN_CHAT_ID}"
  fi
  if [ -n "$target" ] && [[ ! "$target" =~ ^chat_id:[1-9][0-9]{0,17}$ ]]; then
    exit 1
  fi
  child_env=(
    "HOME=$HOME"
    "PATH=/Users/dbochman/.local/share/openclaw/runtimes/node-v24.24.0-darwin-arm64/bin:/opt/homebrew/bin:/usr/bin:/bin"
    "HOME_EVENTS_ROOT=$ROOT"
    "HOME_EVENTS_PRESENCE_STATE=$HOME/.openclaw/presence/state.json"
    "OPENCLAW_DYLAN_IMESSAGE_TARGET=$target"
    "PYTHONDONTWRITEBYTECODE=1"
  )
  if [ -n "${OPENCLAW_GATEWAY_TOKEN:-}" ]; then
    child_env+=("OPENCLAW_GATEWAY_TOKEN=$OPENCLAW_GATEWAY_TOKEN")
  fi
  if [ -n "${OPENCLAW_GATEWAY_PASSWORD:-}" ]; then
    child_env+=("OPENCLAW_GATEWAY_PASSWORD=$OPENCLAW_GATEWAY_PASSWORD")
  fi
  /usr/bin/env -i "${child_env[@]}" "$PYTHON" -I "$DELIVERY"
)

require_private_dirs "$ROOT" "$ROOT/config" "$ROOT/spool" "$STATE"
require_private_files "$ROOT/state/events.sqlite3" "$ROOT/state/delivery.lock" \
  "$SECRETS_CACHE"
[ -f "$DELIVERY" ] && [ ! -L "$DELIVERY" ] || fail
[ -x "$PYTHON" ] || fail
prepare_log

set +e
output=$(run_delivery 2>&1)
status=$?
set -e
output=${output//$'\n'/ }
output=${output:0:4096}
printf '%s status=%d %s\n' \
  "$(/bin/date -u '+%Y-%m-%dT%H:%M:%SZ')" "$status" "$output" >> "$LOG"
exit "$status"
