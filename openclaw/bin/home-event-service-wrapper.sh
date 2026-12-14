#!/usr/bin/env bash
# Run one protected home-events maintenance component with bounded safe logs.

set -euo pipefail
umask 077

readonly COMPONENT="${1:-}"
readonly ROOT="$HOME/.openclaw/home-events"
readonly BIN="$HOME/.openclaw/bin"
readonly PYTHON="/opt/homebrew/bin/python3"
readonly LOG_DIR="$HOME/.openclaw/logs"
readonly LOG="$LOG_DIR/home-events.log"
readonly MAX_LOG_BYTES=262144
readonly KEEP_LOG_BYTES=131072

fail() {
  printf 'home-events: %s\n' "$1" >&2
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

prepare_log() {
  [ -d "$LOG_DIR" ] || /bin/mkdir -p "$LOG_DIR"
  [ -d "$LOG_DIR" ] && [ ! -L "$LOG_DIR" ] || fail "log directory is unsafe"
  [ -O "$LOG_DIR" ] || fail "log directory is unsafe"
  [ ! -L "$LOG" ] || fail "log file is unsafe"
  if [ ! -e "$LOG" ]; then
    (set -o noclobber; : > "$LOG") 2>/dev/null || fail "log file is unavailable"
  fi
  [ -f "$LOG" ] || fail "log file is unsafe"
  local metadata log_mode log_size
  metadata=$(/usr/bin/stat -f '%Lp %z' "$LOG") || fail "log metadata is unavailable"
  read -r log_mode log_size <<< "$metadata"
  if [ "$log_mode" != 600 ]; then /bin/chmod 600 "$LOG"; fi
  if [ "$log_size" -gt "$MAX_LOG_BYTES" ]; then
    local temporary
    temporary=$(/usr/bin/mktemp "$LOG_DIR/.home-events.XXXXXX") \
      || fail "log compaction failed"
    /usr/bin/tail -c "$KEEP_LOG_BYTES" "$LOG" > "$temporary" \
      && /bin/chmod 600 "$temporary" \
      && /bin/mv -f "$temporary" "$LOG" \
      || fail "log compaction failed"
  fi
}

run_component() {
  case "$COMPONENT" in
    ingest)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        PYTHONDONTWRITEBYTECODE=1 "$BIN/home-eventctl" ingest-once
      ;;
    correlate)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        HOME_EVENTS_ROOT="$ROOT" \
        HOME_EVENTS_PRESENCE_STATE="$HOME/.openclaw/presence/state.json" \
        PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -I \
        "$BIN/home-event-correlator.py"
      ;;
    august)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        HOME_EVENTS_ROOT="$ROOT" \
        HOME_EVENTS_AUGUST_ENABLED="${HOME_EVENTS_AUGUST_ENABLED:-0}" \
        AUGUST_BIN="$BIN/august" HOME_EVENTCTL="$BIN/home-eventctl" \
        PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -I \
        "$BIN/august-event-adapter.py"
      ;;
    nest)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        HOME_EVENTS_ROOT="$ROOT" \
        HOME_EVENTS_NEST_ENABLED="${HOME_EVENTS_NEST_ENABLED:-0}" \
        NEST_EVENT_DATABASE="$HOME/.openclaw/nest-events/state/events.sqlite3" \
        HOME_EVENTCTL="$BIN/home-eventctl" \
        PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -I \
        "$BIN/nest-home-event-bridge.py"
      ;;
    presence-local)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        HOME_EVENTS_ROOT="$ROOT" \
        HOME_EVENTS_LOCAL_PRESENCE_CABIN_ENABLED="${HOME_EVENTS_LOCAL_PRESENCE_CABIN_ENABLED:-0}" \
        HOME_EVENTS_LOCAL_PRESENCE_CROSSTOWN_ENABLED="${HOME_EVENTS_LOCAL_PRESENCE_CROSSTOWN_ENABLED:-0}" \
        HOME_EVENTS_CABIN_SCAN="$HOME/.openclaw/presence/cabin-scan.json" \
        HOME_EVENTS_CROSSTOWN_SCAN="$HOME/.openclaw/presence/crosstown-scan.json" \
        HOME_EVENTS_PRESENCE_STATE="$HOME/.openclaw/presence/state.json" \
        HOME_EVENTCTL="$BIN/home-eventctl" \
        PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -I \
        "$BIN/presence-local-event-adapter.py"
      ;;
    vacancy)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        HOME_EVENTS_ROOT="$ROOT" \
        HOME_EVENTS_VACANCY_CABIN_ENABLED="${HOME_EVENTS_VACANCY_CABIN_ENABLED:-0}" \
        HOME_EVENTS_VACANCY_CROSSTOWN_ENABLED="${HOME_EVENTS_VACANCY_CROSSTOWN_ENABLED:-0}" \
        VACANCY_JOURNAL_ROOT="$HOME/.openclaw/vacancy-actions/journal" \
        HOME_EVENTCTL="$BIN/home-eventctl" \
        PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -I \
        "$BIN/vacancy-event-adapter.py"
      ;;
    whisker)
      /usr/bin/env -i HOME="$HOME" PATH="/opt/homebrew/bin:/usr/bin:/bin" \
        HOME_EVENTS_ROOT="$ROOT" \
        HOME_EVENTS_WHISKER_CABIN_ENABLED="${HOME_EVENTS_WHISKER_CABIN_ENABLED:-0}" \
        HOME_EVENTS_WHISKER_CROSSTOWN_ENABLED="${HOME_EVENTS_WHISKER_CROSSTOWN_ENABLED:-0}" \
        LITTER_ROBOT_BIN="$BIN/litter-robot" \
        HOME_EVENTCTL="$BIN/home-eventctl" \
        PYTHONDONTWRITEBYTECODE=1 "$PYTHON" -I \
        "$BIN/whisker-event-adapter.py"
      ;;
    *) fail "unsupported component" ;;
  esac
}

require_private_dirs "$ROOT" "$ROOT/config" "$ROOT/spool" "$ROOT/state"
prepare_log

set +e
output=$(run_component 2>&1)
status=$?
set -e
output=${output//$'\n'/ }
output=${output:0:4096}
printf '%s component=%s status=%d %s\n' \
  "$(/bin/date -u '+%Y-%m-%dT%H:%M:%SZ')" "$COMPONENT" "$status" "$output" \
  >> "$LOG"
exit "$status"
