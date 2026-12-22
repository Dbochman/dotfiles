# Vacancy Automation

Automated energy-saving actions triggered when a house becomes vacant, reversed when someone returns.

## How It Works

```
Presence Detection (Crosstown every 2 min; Cabin every 5 min)
        ↓
  state.json updated
        ↓ (WatchPaths)
  com.openclaw.vacancy-actions
        ↓
  vacancy-actions.sh evaluates occupancy
        ↓
  confirmed_vacant → run vacancy actions
  occupied + sticky arrival → clear vacancy marker
  ambiguous occupied → keep vacancy marker

Daily at 6:00 AM local
        ↓
  fresh Crosstown confirmed_vacant
        ↓
  cat activity / snooze / robot readiness gates
        ↓
  start each idle Crosstown Roomba once for that local day
```

The vacancy system piggybacks on the [presence detection](skills/presence/SKILL.md) system. When `state.json` changes, `launchd` triggers `vacancy-actions.sh`, which checks canonical occupancy and both original scan timestamps. Stale,
invalid or mismatched evidence leaves device actions and markers unchanged.

The runner writes a protected journal around its site-wide vacancy actions.
The future-only vacancy adapter silently baselines existing history and then
publishes completed runs into the event bus. The tables below describe the
tracked policy. Each site's installed policy determines [who executes lighting](#lighting-handoff).
The runner sends cleaning requests to the same controller as Dog Walk.

## Trigger Conditions

| Occupancy | Meaning | Action |
|-----------|---------|--------|
| `confirmed_vacant` | All tracked people absent AND confirmed present at the other location with a fresh scan | Run vacancy actions |
| `occupied` (after vacancy) | At least one person has an unambiguous sticky assignment here, or fresh ambiguous evidence vetoes vacancy | Clear the marker only for a sticky arrival; ambiguity alone keeps it |
| `possibly_vacant` | Nobody detected but can't confirm elsewhere | No action (too uncertain) |

Ambiguity means both fresh location snapshots directly report the same person
present. It vetoes `confirmed_vacant` for safety, but does not prove a return.

## Actions by Location

### Crosstown (West Roxbury)

**On vacancy:**

| System | CLI | Action |
|--------|-----|--------|
| Hue lights | Event-bus reservation and guarded Hue worker | All lights off after fresh vacancy revalidation and exact readback |
| Nest thermostat | `nest eco-site crosstown on` | Preflight the exact site inventory and require confirmed Eco mode on 19Crosstown Living Room |
| Cielo minisplits | `cielo off -d <unit>` | Bedroom, Office, Living Room off |
| Eight Sleep Pods | `8sleep --location cabin home <side>` | For each person confirmed at Cabin, make Cabin current; their Crosstown side becomes away |
| August lock | `august status` / `august lock` | Check status first and stay silent when already locked; notify only after a lock attempt or failure |
| Roombas | `crosstown-vacant-roomba.py --source vacancy_transition` | Route the departure run through the shared daily safety and deduplication controller |

**On return to occupied:**

| System | CLI | Action |
|--------|-----|--------|
| Eight Sleep Pods | Presence-driven `home` reconciliation | Dylan follows his detected location; Julia follows only after strict Cabin enrollment is active |

Lights, thermostat, and Cielos are NOT automatically restored — welcome-home routines handle those contextually.

While Crosstown remains vacant, `ai.openclaw.crosstown-vacant-roomba` makes a
new cleaning decision at 6:00 AM local each day. The controller requires the
canonical and protected producer presence states to have an exact hash match,
be no more than 30 minutes old, and report fresh `confirmed_vacant` occupancy.
It then:

1. honors the Crosstown Roomba Dashboard snooze;
2. suppresses cleaning after a Crosstown `Cat Detected` or `Cat Sensor
   Interrupted` event within the preceding 12 hours;
3. reads both Roombas before issuing any command and fails closed on an
   unavailable, low-battery, full-bin, errored, or non-idle robot;
4. leaves a robot already in `run` alone, starts only safely idle robots, and
   requires the guarded CLI to verify each new start reaches `run`.

Whisker history failure is a safety failure, not evidence that the cats are
absent. The controller therefore sends no Roomba command when litter-box
history cannot be validated.

### Cabin (Philly)

**On vacancy:**

| System | CLI | Action |
|--------|-----|--------|
| Hue lights | Event-bus reservation and guarded Hue worker | All lights off after fresh vacancy revalidation and exact readback |
| Nest thermostats | `nest eco-site cabin on` | Preflight the exact site inventory and require confirmed Eco mode on Philly Solarium, Living Room, and Bedroom |
| Eight Sleep Pods | `8sleep --location crosstown home <side>` | For each person confirmed at Crosstown, make Crosstown current; their Cabin side becomes away |
| Roombas | `roomba_automation.py --cabin-vacancy` | Recheck the vacancy cycle for each target. Record command acceptance only. |

**On return to occupied:**

| System | CLI | Action |
|--------|-----|--------|
| Eight Sleep Pods | Presence-driven `home` reconciliation | Each returning person's detected location becomes current independently |
| Nest comfort heating | `cabin-arrival-comfort.py` via `nest-agent` | After confirmed vacancy and a fresh unambiguous arrival, disable Eco in all three Cabin rooms. Select HEAT at 70°F in Philly Living Room and 68°F in Philly Bedroom. Leave the Solarium mode and target to Nest. |

The general Cabin vacancy marker is also cleared. The heating controller leaves
lights and other devices alone.

### Cabin arrival comfort

The vacancy runner evaluates `cabin-arrival-comfort.py` on each presence update.
It requires owner-only canonical state matching the protected producer hash and
timestamp, a fresh Cabin scan, and an evaluation no older than 30 minutes.
Confirmed Cabin vacancy arms the next arrival. An occupied Cabin must have a
resident directly detected there with a sticky Cabin assignment; ambiguous
positives at both homes never trigger heating. Initial installation while
occupied only baselines the stay. A possibly-vacant interval does not rearm it.

Arrival targets are **Philly Living Room (70°F)** and **Philly Bedroom (68°F)**.
For **Philly Solarium**, the only command is **Eco Off**. Nest controls its mode and target.
The helper uses the dedicated `nest-agent` context, validates the exact Cabin
inventory with a read-only `eco-site cabin off --dry-run`, then disables Eco,
selects HEAT and sets the temperature in the Living Room and Bedroom, then turns off Solarium Eco.
Every mutation uses the CLI's independent readback and presence is revalidated
before each command. Missing agent credentials never fall back to conventional
credentials.

Commands are spaced by 20 seconds, including after preflight, so the seven
steps take at least 140 seconds. Each CLI resolves inventory separately.
Google's Sandbox allows only five `devices.list` and `structures.list` calls per
minute. See [Nest rate limits](https://developers.google.com/nest/device-access/project/limits).
Presence is checked after each delay and before the command.

A locked, atomic, owner-only receipt at
`~/.openclaw/presence/cabin-arrival-comfort/state.json` consumes the arrival
before the first write. Later scans preserve manual app/thermostat adjustments.
Read-only preflight failures can be retried on the next update. A failed or
interrupted mutation is terminal for that stay and produces a warning in
`vacancy-actions.log`; partial settings are not rolled back or blindly retried.
The receipt distinguishes `complete`, `failed`, and `outcome_unknown`, with a
count of confirmed steps. It is separate from the vacancy-only event journal.

For an explicitly requested current-stay restoration or recovery, inspect
presence, `nest-agent status`, and that receipt, then run only:

```bash
/usr/bin/python3 ~/.openclaw/bin/cabin-arrival-comfort.py --restore-current
nest-agent status
```

This still requires fresh unambiguous Cabin occupancy. Never delete vacancy
markers or replay the full vacancy routine to restore heating. Deploy the
helper before the updated runner; both are regular files under `~/.openclaw`.
No LaunchAgent restart is needed. Roll back by restoring the previous runner,
leaving the receipt intact; that stops future arrival writes without changing
current thermostat settings. The November 21 rollout explicitly restores the
already-occupied Cabin stay after verification.

## Thermostat targeting and recovery

`eco-site` selects thermostats by exact structure and room names, never by a
first substring match. Cameras are excluded. A missing, duplicated, renamed,
or additional site thermostat blocks the whole group before any write, as
does an unreadable or invalid preflight state on any target. Each mutation
requires bounded Eco-mode readback; already-satisfied targets need no POST.
A failed POST is not blindly retried: only a matching readback can establish
success. Success is journaled as `state_confirmed`, not merely command exit.

After preflight, a failure on one thermostat does not roll back confirmed
changes on others. The command tries the remaining known targets and returns
nonzero if any target cannot be verified. An operator-approved rerun skips
targets already in the requested state. This is not an atomic device transaction
and does not establish heating activity or change numeric temperature setpoints.

On October 4, 2026, the Cabin HVAC vacancy step failed because the old command
used `cabin` as a room substring, but the API names the structure `Philly`.
The resolver also swallowed the failure and attempted an invalid device path.
This was a targeting failure, not evidence that the HVAC equipment was broken.
The corrected resolver propagates failures and rejects ambiguous room queries.

A site marker means the vacancy routine was attempted, not that every device
succeeded. **Do not delete it or replay the full routine to repair HVAC**:
that can repeat light, vacuum, and other device actions. First inspect current
presence, the protected action journal, and thermostat status; preview only:

```bash
nest status
nest eco-site cabin on --dry-run
```

After confirming the intended site/settings and receiving recovery approval,
run only `nest eco-site cabin on`, then `nest status`. Keep the existing vacancy
marker and historical failure intact. A dry run validates current inventory
and readable traits; it cannot prove the provider will accept a future write.

The October phone-replacement repair is recorded in the
[Cabin enrollment record](plans/cabin-starlink-presence-enrollment.md#october-4-phone-replacement-repair)
and [Crosstown canary record](plans/crosstown-strict-presence-canary.md#october-4-phone-replacement-repair).
Use the [phone replacement procedure](PRESENCE.md#phone-replacement-or-transfer)
before changing protected bindings; enrollment traffic can otherwise activate
this routine and Eight Sleep routing.

## Deduplication

Marker files at `~/.openclaw/presence/vacancy-dispatched/` prevent duplicate triggers:

- `vacancy-dispatched/crosstown` — created after Crosstown vacancy actions run
- `vacancy-dispatched/cabin` — created after Cabin vacancy actions run
- `vacancy-dispatched/8sleep-dylan-home` — last verified location and side coverage for Dylan
- `vacancy-dispatched/8sleep-julia-home` — last verified location and side coverage for Julia

Actions only fire when `confirmed_vacant` AND no corresponding marker exists.
General vacancy markers are cleared only after at least one tracked person's
sticky location resolves to that house through an unambiguous fresh arrival.
An ambiguity-only `occupied` state preserves the marker so it cannot re-arm
physical actions when the location returns to `confirmed_vacant`.
Roomba starts also honor the per-location Roomba Dashboard snooze at
`~/.openclaw/dog-walk/snooze.json`. A snooze skips only the automatic Roomba
start; the remaining vacancy actions and general marker still proceed. An
invalid snooze policy fails closed for Roomba starts.

The shared controller takes one lock per site for automatic commands. It
writes a private `last-<robot>.json` receipt under
`~/.openclaw/vacant-roomba/<site>/` immediately before each start attempt.
A second trigger skips that robot for two hours, even after a restart or an
uncertain command. Docking ignores start cooldowns and snoozes. Dog Walk
still requires a fresh direct observation with both residents absent.
Crosstown checks connectivity, battery, bin and mission state for both
automatic paths. Cabin's CLI only confirms command acceptance. Manual CLI
and dashboard controls remain independent.

For rollout, choose a time with no active walk or cleaning run. Install the
shared module before updating the callers and reload Dog Walk while idle so
the long-running process uses it. Old in-memory cooldowns are unavailable
after reload. Allow two hours after the last start before switching.

Crosstown vacancy decisions additionally use one protected record per local day
under `~/.openclaw/vacant-roomba/crosstown/runs/`. The vacancy-transition run
and the 6:00 AM run share this ledger, so whichever evaluates first consumes
that day's decision and the other cannot duplicate it. Intent is written
before Whisker, Roomba status, or start calls; an interrupted or uncertain run
is therefore not retried automatically that day. An occupied 6:00 AM check
does not create a record, allowing a later vacancy transition that day to run.
Every evaluation also publishes an owner-only `latest-status.json` projection
for the Roomba Dashboard. Failure to update that observational projection does
not change the durable daily decision or turn a completed physical action into
a retryable failure.

Eight Sleep is reconciled from each person's sticky `people.<name>.location`
when either location or required side coverage changes. When Dylan and Julia
are positively assigned to different houses, each sole occupant receives both
sides of their local Pod. When they reunite, the system restores Dylan-left and
Julia-right even for the resident whose location did not change. The per-person
marker records `<location>:<own|both>` only after Eight Sleep confirms the
target household set, exact side ownership, `away-mode = false`, and the other
resident's preserved route. A returning resident may reclaim their normal side
from a same-Pod duplicate only when the other known resident is still verified
Home on their own side; unknown or ambiguous assignments fail closed. A failed
or partial cloud update leaves the old marker in place so the ordinary
reconciliation path can retry. While both location and coverage are unchanged,
manual Eight Sleep app overrides are preserved. Invalid or unknown locations
perform no device action for that person.

The deployed Cabin scanner now validates the protected exact schema-v2
binding, so Julia's temporary Crosstown pin is released and her Eight Sleep
side follows canonical presence. If that protected binding or scanner later
fails validation, the guard conservatively pins her back to Crosstown rather
than trusting an unvalidated Cabin relocation. Dylan's reconciliation is
unchanged.

## Observation Journal

Before journaling a vacancy run, `vacancy-action-journal.py` requires an exact
timestamp and recomputed SHA-256 match between canonical `state.json` and the
protected presence producer state, plus fresh `confirmed_vacant` state for the
site. It then records opaque vacancy-cycle, run, and per-target attempt IDs in
owner-only local files.

Outcomes distinguish independently confirmed state, an accepted command,
failure, policy skip, and an unknown result. A zero command exit is only
`command_accepted` unless an existing independent readback confirms state.
Stale unfinished attempts become `outcome_unknown` and are never retried by
the journal. A run becomes complete only after the legacy vacancy marker is
present.

Journal errors are deliberately fail-open for legacy vacancy behavior. One
sanitized warning is written, the existing commands continue, and a partial
journal is left for honest stale recovery rather than being marked complete.
The journal helper has no device, presence-mutation, camera, model, or
messaging interface. The separately site-gated adapter is the only publisher.
It ignores all pre-enable history and advances its protected cursor only after
each event reaches the source spool.

A temporary loss of cross-site freshness may move an already marked site from
`confirmed_vacant` to `possibly_vacant` and back without representing a human
return. When the marker remains committed, `vacancy-actions.sh` invokes the
journal's `reconcile-cycle` operation. The helper revalidates the hash-matched,
fresh canonical state and the existing safe marker, then advances only the
protected vacancy evidence cycle. It creates no vacancy run and cannot replay
lights, locks, HVAC, Roombas, or other device actions. Cat transfer eligibility
therefore resumes from the re-confirmation time and still requires a newer
destination litter-box event plus its full settle window.

## Lighting handoff

`~/.openclaw/home-events/config/action-policy.json` is the exact ownership
boundary. The tracked policy assigns `all_lights` to the bus at both homes.
An older installed policy can still assign Cabin to the runner. The runner
requests `accept-light` for the exact vacancy transition and records
`delegated_to_event_bus` only after a reservation or its duplicate is confirmed.
A pending marker permits retry for up to ten minutes on subsequent evaluations
of that same vacancy. The general marker prevents replay of other actions.
An arrival clears the lighting marker. The journal adapter can independently
reach the same reservation, deduplicated by cycle and target. Missing or
inactive policy keeps legacy ownership. An invalid policy blocks that target.

The bus reserves one `all_lights` action for the exact vacancy cycle. Before
execution it requires the canonical presence file and protected producer state
to match by hash, be fresh, and still report `confirmed_vacant` for that site. It
reads Hue group 0 first, revalidates the vacancy, sends at most one `all-off` command only when needed,
and requires an all-off readback. A prior claimed attempt is terminal
`outcome_unknown` after restart and is never replayed.

### Attended lighting change

1. Deploy the matching worker and runner first. Check the worker is healthy
   and the vacancy adapter is current. Wait until the runner and worker are
   idle with no pending handoff, old journal backlog or pending or claimed
   actions. The policy hash covers all targets.
2. Save a protected copy of the installed policy. Compare it to the tracked
   policy, preserve the installed feeder modes and change only the Cabin
   lighting owner using `home-event-action install-policy` with the reviewed
   policy on stdin. Routine pulls leave the installed policy alone.
3. Run `home-event-action ownership --site cabin --target all_lights` and
   repeat for Crosstown. Expect `bus` for each. At the next natural vacancy
   verify one reservation and group readback. Keep existing vacancy markers.
   To roll back, use the same idle checks and restore the saved policy.

### Retired routines

Crosstown's separate `daily_automations` policy was retired on 2026-09-17
after the owner intentionally deleted its three managed Hue routines. The
retirement removes only that target; both homes' light ownership and feeder
policies remain unchanged. It neither recreates routines nor replays the
historical failed action. Before retiring a routine target, verify under the
action-worker lock that there is no active owned routine suspension to restore.

The worker retains support for explicitly configured exact routine policies.
Missing routine bindings or inventory failures before a change command are
known failures with `command_attempted=false`, not unknown device outcomes.
Once a change command is invoked, a failure or unverifiable readback remains
`outcome_unknown`. The existing one-attempt reservation boundary remains intact;
neither classification permits replay of the same routine reservation.

The owner-only suspension record is
`~/.openclaw/home-events/state/hue-automation-suspensions.json`. It contains
only exact routine names, lifecycle state, counts, and timestamps; Hue resource
IDs and credentials are never persisted there.

## Files

| Path | Purpose |
|------|---------|
| `~/.openclaw/workspace/scripts/vacancy-actions.sh` | Main script |
| `~/.openclaw/bin/cabin-arrival-comfort.py` | Guarded once-per-arrival Cabin heating restoration |
| `~/.openclaw/presence/cabin-arrival-comfort/state.json` | Private arrival arming, command intent, and verified-step receipt |
| `~/.openclaw/bin/vacancy-action-journal.py` | Observation-only protected action journal helper |
| `~/.openclaw/bin/vacancy-event-adapter.py` | Future-only journal-to-bus adapter |
| `~/.openclaw/bin/home-event-action` | Exact ownership, reservation, status, and canary interface |
| `~/.openclaw/home-events/config/action-policy.json` | Protected per-site target ownership policy |
| `~/.openclaw/bin/roomba_automation.py` | Shared automatic start and dock controller |
| `~/.openclaw/bin/crosstown-vacant-roomba.py` | Vacancy and daily Crosstown cleaning policy |
| `~/.openclaw/vacancy-actions/journal/` | Owner-only bounded run and vacancy-cycle records |
| `~/.openclaw/vacant-roomba/crosstown/runs/` | Owner-only per-local-day cleaning decisions |
| `~/.openclaw/vacant-roomba/crosstown/latest-status.json` | Owner-only latest evaluation projection for the Roomba Dashboard |
| `~/.openclaw/presence/state.json` | Input: occupancy state (from presence detection) |
| `~/.openclaw/presence/vacancy-dispatched/` | Marker files for dedup |
| `~/.openclaw/logs/vacancy-actions.log` | Execution log |
| `~/.openclaw/logs/crosstown-vacant-roomba.log` | Bounded daily-controller log |

## LaunchAgent

| Label | Trigger | Host |
|-------|---------|------|
| `com.openclaw.vacancy-actions` | WatchPaths on `state.json` | Mac Mini |
| `ai.openclaw.crosstown-vacant-roomba` | Daily at 6:00 AM local | Mac Mini |
| `ai.openclaw.vacancy-event-adapter` | Every 60 seconds | Mac Mini |
| `ai.openclaw.home-event-action` | Every 30 seconds | Mac Mini |

## Debugging

Check the log:
```bash
tail -50 ~/.openclaw/logs/vacancy-actions.log
tail -50 ~/.openclaw/logs/crosstown-vacant-roomba.log
```

Check current occupancy:
```bash
presence status
```

Check marker state:
```bash
ls -la ~/.openclaw/presence/vacancy-dispatched/
```

Check safe aggregate journal status:
```bash
~/.openclaw/bin/vacancy-action-journal.py status
~/.openclaw/bin/home-event-action status
```

Do not delete vacancy markers, touch `state.json`, or run a live presence scan
as a test. Clearing a marker re-arms every physical action for that location on
the next `confirmed_vacant` evaluation. Use the isolated tests instead:
`bash openclaw/tests/test-presence-detect.sh`,
`bash openclaw/tests/test-presence-receive.sh`, and
`bash openclaw/tests/test-vacancy-actions.sh`. The daily controller has separate
fake-only coverage in
`python3 -m unittest openclaw.tests.test_crosstown_vacant_roomba`.
