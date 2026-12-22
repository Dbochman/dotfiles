#!/bin/bash
# vacancy-actions.sh — Automated actions when a house becomes vacant
# Triggered by WatchPaths on ~/.openclaw/presence/state.json
#
# When confirmed_vacant:
#   - Turn off all lights
#   - Set thermostat to eco
#   - Turn off Cielo minisplits (Crosstown)
#   - Align each person's current Eight Sleep Pod to their detected location
#   - Start Roombas
#
# When occupied again:
#   - Clear markers (reset for next vacancy)
#   - Restore Cabin living room/bedroom heat once after a verified arrival

set -euo pipefail

PRESENCE_DIR="$HOME/.openclaw/presence"
STATE_FILE="$PRESENCE_DIR/state.json"
MARKER_DIR="$PRESENCE_DIR/vacancy-dispatched"
LOG_FILE="$HOME/.openclaw/logs/vacancy-actions.log"
ROOMBA_CONTROLLER="$(dirname "$0")/../../bin/roomba_automation.py"
VACANCY_ACTION_JOURNAL="${VACANCY_ACTION_JOURNAL:-$HOME/.openclaw/bin/vacancy-action-journal.py}"
VACANCY_JOURNAL_PYTHON="${VACANCY_JOURNAL_PYTHON:-/opt/homebrew/bin/python3}"
CROSSTOWN_VACANT_ROOMBA="${CROSSTOWN_VACANT_ROOMBA:-$HOME/.openclaw/bin/crosstown-vacant-roomba.py}"
HOME_EVENT_ACTION="${HOME_EVENT_ACTION:-$HOME/.openclaw/bin/home-event-action}"
HOME_EVENT_ACTION_POLICY="${HOME_EVENT_ACTION_POLICY:-$HOME/.openclaw/home-events/config/action-policy.json}"
CABIN_ARRIVAL_COMFORT="${CABIN_ARRIVAL_COMFORT:-$HOME/.openclaw/bin/cabin-arrival-comfort.py}"
JOURNAL_RUN_ID=""
JOURNAL_ATTEMPT_ID=""
JOURNAL_WARNING_EMITTED=0
JOURNAL_TELEMETRY_FAILED=0

# All CLIs resolved via PATH (~/.openclaw/bin + /opt/homebrew/bin)

log() {
  echo "$(date '+%Y-%m-%d %H:%M:%S') $*" >> "$LOG_FILE"
}

# Observation-only telemetry around the existing action runner. Every helper
# failure is intentionally fail-open: it may add one sanitized warning but can
# never change a device command, its ordering, or the vacancy marker.
journal_warn() {
  JOURNAL_TELEMETRY_FAILED=1
  if [[ "$JOURNAL_WARNING_EMITTED" -eq 0 ]]; then
    log "  WARN: Vacancy action telemetry unavailable; legacy actions continue"
    JOURNAL_WARNING_EMITTED=1
  fi
}

journal_recover() {
  [[ "$JOURNAL_TELEMETRY_FAILED" -eq 0 ]] || return 0
  if [[ ! -x "$VACANCY_ACTION_JOURNAL" ]]; then
    journal_warn
    return 0
  fi
  if ! "$VACANCY_ACTION_JOURNAL" recover >/dev/null 2>&1; then
    journal_warn
  fi
  return 0
}

journal_begin_run() {
  local site="$1" output
  JOURNAL_RUN_ID=""
  [[ "$JOURNAL_TELEMETRY_FAILED" -eq 0 ]] || return 0
  if [[ ! -x "$VACANCY_ACTION_JOURNAL" ]] || \
      ! output=$("$VACANCY_ACTION_JOURNAL" begin-run --site "$site" 2>/dev/null); then
    journal_warn
    return 0
  fi
  JOURNAL_RUN_ID=$(printf '%s' "$output" | "$VACANCY_JOURNAL_PYTHON" -c \
    'import json,sys; value=json.load(sys.stdin); print(value.get("run_id", ""))' \
    2>/dev/null || true)
  if [[ ! "$JOURNAL_RUN_ID" =~ ^run_[0-9a-f]{32}$ ]]; then
    JOURNAL_RUN_ID=""
    journal_warn
  fi
  return 0
}

journal_begin_action() {
  local target="$1" action="$2" output
  JOURNAL_ATTEMPT_ID=""
  [[ "$JOURNAL_TELEMETRY_FAILED" -eq 0 ]] || return 0
  [[ -n "$JOURNAL_RUN_ID" ]] || return 0
  if ! output=$("$VACANCY_ACTION_JOURNAL" begin-action \
      --run-id "$JOURNAL_RUN_ID" --target "$target" --action "$action" 2>/dev/null); then
    journal_warn
    return 0
  fi
  JOURNAL_ATTEMPT_ID=$(printf '%s' "$output" | "$VACANCY_JOURNAL_PYTHON" -c \
    'import json,sys; value=json.load(sys.stdin); print(value.get("attempt_id", ""))' \
    2>/dev/null || true)
  if [[ ! "$JOURNAL_ATTEMPT_ID" =~ ^attempt_[0-9a-f]{32}$ ]]; then
    JOURNAL_ATTEMPT_ID=""
    journal_warn
  fi
  return 0
}

journal_finish_action() {
  local outcome="$1" verification="$2" reason_code="$3"
  [[ "$JOURNAL_TELEMETRY_FAILED" -eq 0 ]] || return 0
  [[ -n "$JOURNAL_RUN_ID" && -n "$JOURNAL_ATTEMPT_ID" ]] || return 0
  if ! "$VACANCY_ACTION_JOURNAL" finish-action \
      --run-id "$JOURNAL_RUN_ID" \
      --attempt-id "$JOURNAL_ATTEMPT_ID" \
      --outcome "$outcome" \
      --verification "$verification" \
      --reason-code "$reason_code" >/dev/null 2>&1; then
    journal_warn
  fi
  JOURNAL_ATTEMPT_ID=""
  return 0
}

journal_complete_run() {
  [[ "$JOURNAL_TELEMETRY_FAILED" -eq 0 ]] || return 0
  [[ -n "$JOURNAL_RUN_ID" ]] || return 0
  if ! "$VACANCY_ACTION_JOURNAL" complete-run \
      --run-id "$JOURNAL_RUN_ID" >/dev/null 2>&1; then
    journal_warn
  fi
  JOURNAL_RUN_ID=""
  JOURNAL_ATTEMPT_ID=""
  return 0
}

# A transient loss of cross-site freshness can move canonical occupancy from
# confirmed_vacant to possibly_vacant and back while the legacy vacancy marker
# correctly remains committed. Advance only the protected evidence cycle in
# that case; never replay the physical vacancy actions guarded by the marker.
journal_reconcile_cycle() {
  local site="$1" site_name output status
  case "$site" in
    cabin) site_name="Cabin" ;;
    crosstown) site_name="Crosstown" ;;
    *) journal_warn; return 0 ;;
  esac
  [[ "$JOURNAL_TELEMETRY_FAILED" -eq 0 ]] || return 0
  if [[ ! -x "$VACANCY_ACTION_JOURNAL" ]] || \
      ! output=$("$VACANCY_ACTION_JOURNAL" reconcile-cycle --site "$site" 2>/dev/null); then
    journal_warn
    return 0
  fi
  status=$(printf '%s' "$output" | "$VACANCY_JOURNAL_PYTHON" -c \
    'import json,sys; value=json.load(sys.stdin); print(value.get("status", ""))' \
    2>/dev/null || true)
  case "$status" in
    current) ;;
    advanced)
      log "  $site_name vacancy evidence cycle reconciled without replaying actions"
      ;;
    *) journal_warn ;;
  esac
  return 0
}

# Return the exact action owner. Once the protected policy exists, an invalid
# policy or unavailable helper fails closed for that target rather than
# risking overlap between the legacy runner and the bus worker.
action_owner() {
  local site="$1" target="$2" output owner
  if [[ ! -e "$HOME_EVENT_ACTION_POLICY" && ! -L "$HOME_EVENT_ACTION_POLICY" ]]; then
    printf '%s\n' legacy
    return 0
  fi
  if [[ ! -f "$HOME_EVENT_ACTION_POLICY" || -L "$HOME_EVENT_ACTION_POLICY" || ! -x "$HOME_EVENT_ACTION" ]]; then
    printf '%s\n' unsafe
    return 0
  fi
  if ! output=$("$HOME_EVENT_ACTION" ownership --site "$site" --target "$target" 2>/dev/null); then
    printf '%s\n' unsafe
    return 0
  fi
  owner=$(printf '%s' "$output" | "$VACANCY_JOURNAL_PYTHON" -c \
    'import json,sys; value=json.load(sys.stdin); print(value.get("owner", "unsafe") if value.get("ok") is True else "unsafe")' \
    2>/dev/null || echo unsafe)
  case "$owner" in
    legacy|bus) printf '%s\n' "$owner" ;;
    *) printf '%s\n' unsafe ;;
  esac
}

# Only an accepted reservation or an existing reservation for this exact
# cycle counts as delegated. The bus worker owns command execution and readback.
accept_light() {
  local site="$1" changed="$2" output
  output=$("$HOME_EVENT_ACTION" accept-light --site "$site" --changed-at "$changed" 2>/dev/null) || return 1
  printf '%s' "$output" | "$VACANCY_JOURNAL_PYTHON" -c '
import json, sys
value = json.load(sys.stdin)
sys.exit(0 if value.get("ok") is True and value.get("status") in ("reserved", "duplicate") else 1)
' 2>/dev/null || return 1
  rm -f "$MARKER_DIR/$site-lights-pending"
}

retry_light() {
  local site="$1" changed="$2" pending="$MARKER_DIR/$1-lights-pending"
  [[ -f "$pending" && ! -L "$pending" ]] || return 0
  local cycle started now
  now=$(date +%s)
  if ! read -r cycle started < "$pending" || [[ "$cycle" != "$changed" ]] || \
      [[ ! "$started" =~ ^[0-9]{10}$ ]] || (( now < started || now - started >= 600 )); then
    rm -f "$pending"
    log "  $site lighting handoff expired or superseded"
  elif [[ "$(action_owner "$site" all_lights)" == bus ]] && accept_light "$site" "$changed"; then
    log "  $site lighting handoff accepted on retry"
  fi
}

vacancy_lights() {
  local site="$1" changed="$2" pending="$MARKER_DIR/$1-lights-pending"
  journal_begin_action all_lights turn_off
  case "$(action_owner "$site" all_lights)" in
    bus)
      if ! (umask 077; printf '%s %s\n' "$changed" "$(date +%s)" > "$pending.$$" && mv "$pending.$$" "$pending"); then
        log "  WARN: $site lighting retry marker unavailable"
      fi
      if accept_light "$site" "$changed"; then
        journal_finish_action skipped policy_decision delegated_to_event_bus
        log "  $site lighting handoff accepted"
      else
        journal_finish_action failed none command_failed
        log "  WARN: $site lighting handoff unconfirmed"
      fi
      ;;
    legacy)
      if hue "--$site" all-off >> "$LOG_FILE" 2>&1; then
        journal_finish_action command_accepted command_exit completed
        log "  $site lights: OFF"
      else
        journal_finish_action failed command_exit command_failed
        log "  ERROR: Failed to turn off $site lights"
      fi
      ;;
    *)
      journal_finish_action skipped policy_decision policy_invalid_fail_closed
      log "  WARN: $site lights skipped because ownership is unsafe"
      ;;
  esac
}

# Load cached credentials used by the device helper CLIs — no live op reads.
SECRETS_FILE="$HOME/.openclaw/.secrets-cache"
if [[ -f "$SECRETS_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$SECRETS_FILE"
  set +a
fi

IMSG_BIN="${IMSG_BIN:-/opt/homebrew/bin/imsg}"
DYLAN_CHAT_ID="${DYLAN_CHAT_ID:-171}"

_send_imessage() {
  local msg="$1"
  if [[ ! -x "$IMSG_BIN" ]]; then
    log "  WARN: imsg not executable at $IMSG_BIN, skipping iMessage"
    return 0
  fi

  if "$IMSG_BIN" send \
    --chat-id "$DYLAN_CHAT_ID" \
    --service imessage \
    --text "$msg" \
    --json >> "$LOG_FILE" 2>&1; then
    log "  iMessage notification: SENT via native imsg"
  else
    log "  WARN: native imsg notification failed"
  fi
}

mkdir -p "$MARKER_DIR"

if [[ ! -f "$STATE_FILE" ]]; then
  log "ERROR: state.json not found"
  exit 1
fi

journal_recover

# A cached fresh flag cannot extend the lifetime of the observations.
if ! state_values=$(python3 -I - "$STATE_FILE" "$(dirname "$0")/../../bin" <<'PY' 2>/dev/null
from datetime import datetime, timezone
from pathlib import Path
import sys

sys.path.insert(0, str(Path(sys.argv[2]).resolve()))
from presence_state import Presence, timestamp
snapshot = Presence(Path(sys.argv[1]), datetime.now(timezone.utc))
if not snapshot.current:
    sys.exit(1)
sites = ("crosstown", "cabin")
changed = []
for site in sites:
    row = snapshot.state[site]
    if row["occupancy"] == "confirmed_vacant" and snapshot.modes[site] != "vacant":
        sys.exit(1)
    value = row.get("stateChangedAt")
    if timestamp(value) > timestamp(snapshot.state["timestamp"]) or not value.isprintable():
        sys.exit(1)
    changed.append(value)
print(*(snapshot.state[site]["occupancy"] for site in sites),
      snapshot.location("Dylan"), snapshot.location("Julia"), *changed, sep="\t")
PY
); then
  log "Presence evidence unavailable or out of date. Leaving actions and markers unchanged."
  exit 0
fi
IFS=$'\t' read -r crosstown_occupancy cabin_occupancy dylan_location julia_location \
  crosstown_changed cabin_changed <<< "$state_values"

log "Check: crosstown=$crosstown_occupancy cabin=$cabin_occupancy dylan=$dylan_location julia=$julia_location"

# Separate durable arrival state: never clear/replay vacancy markers to restore
# heat. The helper validates fresh producer-matched presence and deduplicates
# the entire occupied stay, preserving later app/thermostat adjustments.
if [[ -f "$CABIN_ARRIVAL_COMFORT" ]]; then
  if ! /usr/bin/python3 "$CABIN_ARRIVAL_COMFORT" >> "$LOG_FILE" 2>&1; then
    log "  WARN: Cabin arrival comfort not verified; inspect protected comfort state"
  fi
else
  log "  WARN: Cabin arrival comfort helper unavailable"
fi

if [[ "$crosstown_occupancy" == "confirmed_vacant" ]] && \
    [[ -f "$MARKER_DIR/crosstown" ]]; then
  journal_reconcile_cycle crosstown
  retry_light crosstown "$crosstown_changed"
fi
if [[ "$cabin_occupancy" == "confirmed_vacant" ]] && \
    [[ -f "$MARKER_DIR/cabin" ]]; then
  journal_reconcile_cycle cabin
  retry_light cabin "$cabin_changed"
fi

# --- Crosstown vacancy ---
if [[ "$crosstown_occupancy" == "confirmed_vacant" ]] && [[ ! -f "$MARKER_DIR/crosstown" ]]; then
  log "Crosstown confirmed vacant — running vacancy actions"
  journal_begin_run crosstown

  vacancy_lights crosstown "$crosstown_changed"

  # Thermostat eco
  journal_begin_action central_hvac enable_eco
  if nest eco-site crosstown on >> "$LOG_FILE" 2>&1; then
    journal_finish_action state_confirmed state_confirmed completed
    log "  Crosstown thermostat: ECO"
  else
    journal_finish_action failed command_exit command_failed
    log "  ERROR: Failed to set Crosstown eco mode"
  fi

  # Cielo minisplits off
  for unit in bedroom office "living room"; do
    case "$unit" in
      bedroom) journal_target="cielo_bedroom" ;;
      office) journal_target="cielo_office" ;;
      "living room") journal_target="cielo_living_room" ;;
    esac
    journal_begin_action "$journal_target" turn_off
    if cielo off -d "$unit" >> "$LOG_FILE" 2>&1; then
      journal_finish_action command_accepted command_exit completed
      log "  Cielo $unit: OFF"
    else
      journal_finish_action failed command_exit command_failed
      log "  ERROR: Failed to turn off Cielo $unit"
    fi
  done

  # Lock front door
  journal_begin_action front_door_lock lock
  lock_output=$(august status 2>&1) || true
  lock_state=$(echo "$lock_output" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('state',{}).get('locked','unknown'))" 2>/dev/null || echo "unknown")
  if [[ "$lock_state" == "True" ]]; then
    journal_finish_action state_confirmed state_confirmed already_satisfied
    log "  Front door: ALREADY LOCKED"
  else
    if lock_result=$(august lock 2>&1); then
      locked=$(echo "$lock_result" | python3 -c "import sys,json; d=json.loads(sys.stdin.read()); print(d.get('state',{}).get('locked',False))" 2>/dev/null || echo "False")
      if [[ "$locked" == "True" ]]; then
        journal_finish_action state_confirmed state_confirmed completed
        log "  Front door: LOCKED"
        _send_imessage "🔒 Crosstown vacant — front door locked automatically"
      else
        journal_finish_action outcome_unknown state_confirmed verification_failed
        log "  ERROR: Lock command succeeded but door not confirmed locked"
        _send_imessage "⚠️ Crosstown vacant — lock command sent but could not confirm door is locked"
      fi
    else
      journal_finish_action failed command_exit command_failed
      log "  ERROR: Failed to lock front door"
      _send_imessage "🚨 Crosstown vacant — FAILED to lock front door! Please check manually"
    fi
  fi

  # The shared daily controller owns cat-activity suppression, the dashboard
  # snooze, current-phase checks, per-robot verification, and one run decision
  # per local day. This vacancy transition counts as today's scheduled run.
  journal_begin_action crosstown_roombas start_cleaning
  roomba_output=""
  if roomba_output=$("$CROSSTOWN_VACANT_ROOMBA" --source vacancy_transition 2>> "$LOG_FILE"); then
    roomba_status=0
  else
    roomba_status=$?
  fi
  [[ -z "$roomba_output" ]] || printf '%s\n' "$roomba_output" >> "$LOG_FILE"
  roomba_outcome=$(printf '%s' "$roomba_output" | "$VACANCY_JOURNAL_PYTHON" -c \
    'import json,sys; value=json.load(sys.stdin); print(value.get("outcome", "invalid") if value.get("ok") is True else "invalid")' \
    2>/dev/null || echo invalid)
  case "$roomba_outcome" in
    started)
      journal_finish_action state_confirmed state_confirmed completed
      log "  Crosstown Roombas: STARTED and VERIFIED"
      ;;
    already_cleaning)
      journal_finish_action state_confirmed state_confirmed already_satisfied
      log "  Crosstown Roombas: ALREADY CLEANING"
      ;;
    snoozed)
      journal_finish_action skipped policy_decision snoozed
      log "  Crosstown Roombas: SKIPPED (snoozed)"
      ;;
    recent_cat_activity)
      journal_finish_action skipped policy_decision recent_cat_activity
      log "  Crosstown Roombas: SKIPPED (recent litter-box activity)"
      ;;
    already_handled)
      journal_finish_action skipped policy_decision daily_already_handled
      log "  Crosstown Roombas: SKIPPED (daily decision already recorded)"
      ;;
    robot_not_ready)
      journal_finish_action skipped policy_decision robot_not_ready
      log "  Crosstown Roombas: SKIPPED (robot not safely ready)"
      ;;
    *)
      journal_finish_action failed command_exit command_failed
      log "  ERROR: Crosstown daily Roomba controller failed (status $roomba_status)"
      ;;
  esac

  date > "$MARKER_DIR/crosstown"
  journal_complete_run
  log "Crosstown vacancy actions complete"

elif [[ "$crosstown_occupancy" == "occupied" ]] && \
    [[ "$dylan_location" == "crosstown" || "$julia_location" == "crosstown" ]] && \
    [[ -f "$MARKER_DIR/crosstown" ]]; then
  log "Crosstown occupied again — clearing vacancy marker"
  rm -f "$MARKER_DIR/crosstown" "$MARKER_DIR/crosstown-lights-pending"
fi

# --- Cabin vacancy ---
if [[ "$cabin_occupancy" == "confirmed_vacant" ]] && [[ ! -f "$MARKER_DIR/cabin" ]]; then
  log "Cabin confirmed vacant — running vacancy actions"
  journal_begin_run cabin

  vacancy_lights cabin "$cabin_changed"

  # Thermostat eco
  journal_begin_action central_hvac enable_eco
  if nest eco-site cabin on >> "$LOG_FILE" 2>&1; then
    journal_finish_action state_confirmed state_confirmed completed
    log "  Cabin thermostat: ECO"
  else
    journal_finish_action failed command_exit command_failed
    log "  ERROR: Failed to set Cabin eco mode"
  fi

  # Journal each attempt. Only the controller can issue an automatic start.
  started=0
  for robot in floomba philly; do
    journal_begin_action "$robot" start_cleaning
    result=$(python3 -I "$ROOMBA_CONTROLLER" --cabin-vacancy "$robot" \
      --changed-at "$cabin_changed" 2>/dev/null) || result=${result:-failed}
    case "$result" in
      started)
        journal_finish_action command_accepted command_exit completed
        started=$((started + 1))
        ;;
      snoozed)
        journal_finish_action skipped policy_decision snoozed
        log "  cabin Roomba automation: SKIPPED (snoozed)"
        ;;
      cooldown)
        journal_finish_action skipped policy_decision robot_not_ready
        log "  Cabin $robot: SKIPPED (cooldown)"
        ;;
      snooze_policy_invalid)
        journal_finish_action skipped policy_decision policy_invalid_fail_closed
        log "  WARN: Invalid Roomba snooze policy; skipping cabin start"
        ;;
      presence_state_mismatch)
        journal_finish_action skipped policy_decision policy_invalid_fail_closed
        log "  Cabin $robot: SKIPPED (vacancy changed)"
        ;;
      *)
        journal_finish_action failed command_exit command_failed
        log "  ERROR: Failed to start $robot"
        ;;
    esac
  done
  if [[ "$started" -gt 0 ]]; then
    log "  Cabin Roombas: STARTED ($started/2)"
  fi

  date > "$MARKER_DIR/cabin"
  journal_complete_run
  log "Cabin vacancy actions complete"

elif [[ "$cabin_occupancy" == "occupied" ]] && \
    [[ "$dylan_location" == "cabin" || "$julia_location" == "cabin" ]] && \
    [[ -f "$MARKER_DIR/cabin" ]]; then
  log "Cabin occupied again — clearing vacancy marker"
  rm -f "$MARKER_DIR/cabin" "$MARKER_DIR/cabin-lights-pending"
fi

# Eight Sleep's user-scoped API models exactly one current Pod per person; the
# other Pod becomes away. Reconcile each sticky presence location independently.
# When the residents are split between houses, each sole occupant owns both Pod
# sides at their location. Reuniting restores Dylan-left and Julia-right.
reconcile_eightsleep_home() {
  local person="$1" side="$2" location="$3" coverage="$4"
  local marker="$MARKER_DIR/8sleep-$side-home"
  local stage_file="$marker.$$"
  local previous="unknown"
  local desired="$location:$coverage"
  local previous_location
  local -a home_args

  case "$location" in
    crosstown|cabin) ;;
    *)
      log "  WARN: Skipping Eight Sleep $side reconciliation; $person location is $location"
      return 0
      ;;
  esac

  [[ -f "$marker" ]] && previous=$(cat "$marker" 2>/dev/null || echo "unknown")
  [[ "$previous" == "$desired" ]] && return 0
  previous_location="${previous%%:*}"

  home_args=(--location "$location" home "$side")
  if [[ "$coverage" == "both" ]]; then
    home_args+=(both)
  fi

  if 8sleep "${home_args[@]}" >> "$LOG_FILE" 2>&1; then
    printf '%s\n' "$desired" > "$stage_file"
    mv -f "$stage_file" "$marker"
    rm -f \
      "$MARKER_DIR/crosstown-8sleep-$side" \
      "$MARKER_DIR/cabin-8sleep-$side"
    if [[ "$previous_location" == "$location" ]]; then
      log "  Eight Sleep $side: $location $coverage-side coverage verified"
    else
      log "  Eight Sleep $side: home moved ${previous_location}->${location}; $coverage-side coverage verified"
    fi
  else
    rm -f "$stage_file"
    log "  ERROR: Failed to reconcile Eight Sleep $side home to $location"
  fi
}

# Canonical sticky presence owns routing for both residents. A separate
# enrollment check must never relocate a resident to the opposite house.
dylan_eightsleep_coverage="own"
julia_eightsleep_coverage="own"
if [[ "$dylan_location" =~ ^(crosstown|cabin)$ ]] && \
    [[ "$julia_location" =~ ^(crosstown|cabin)$ ]] && \
    [[ "$dylan_location" != "$julia_location" ]]; then
  dylan_eightsleep_coverage="both"
  julia_eightsleep_coverage="both"
fi

reconcile_eightsleep_home \
  "Dylan" dylan "$dylan_location" "$dylan_eightsleep_coverage"
reconcile_eightsleep_home \
  "Julia" julia "$julia_location" "$julia_eightsleep_coverage"

# A split transition can be observed before the resident who moved has been
# routed to the other Pod. One bounded second pass lets the stationary
# resident's both-side claim succeed after the mover establishes that proof.
if [[ "$dylan_eightsleep_coverage" == "both" ]]; then
  reconcile_eightsleep_home \
    "Dylan" dylan "$dylan_location" "$dylan_eightsleep_coverage"
  reconcile_eightsleep_home \
    "Julia" julia "$julia_location" "$julia_eightsleep_coverage"
fi
