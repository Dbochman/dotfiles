# Home events

The Mini journals normalized household events. Only the separate delivery
worker can send a policy-approved Dylan alert after the arrival grace period.
Camera evidence adds context. It cannot authorize a send or a device action.

| Component | Authority |
|---|---|
| [Presence](PRESENCE.md) | The Mini evaluates the two site scans and publishes transitions. Local network events only add context. |
| Correlator and delivery | Group incidents and reserve one eligible message. The sender rechecks vacancy before sending. |
| Event-bus camera worker | Capture the bound Ring and Nest views under the camera policy. Report a structured result and coverage. |
| Cabin entry verifier | Independently require ordered driveway and front door events within five minutes before its Kitchen checks. |
| Action worker | The tracked policy assigns vacancy lighting and separately gated feeder schedules at both homes to this worker. |
| [Vacancy runner](VACANCY-AUTOMATION.md) | Request lighting and cleaning, operate locks and climate controls, and reconcile Eight Sleep. |
| Roomba controller | Serialize automatic starts and docks per home for walks, vacancy transitions and daily cleaning. |

The Nest reviewer, Ring doorbell and dog-walk paths remain independent.
The installed modes and protected policies determine actual runtime behavior.

## Operator checks

```bash
presence health
home-events status --json
home-events incidents --state expired_unresolved --since 30d --json
home-events explain 'inc_<opaque-id>' --json
```

The ingester refreshes idle cached status about every 30 seconds. Material
changes can publish sooner. The CLI always computes live status.
`attention.pending_incidents` lists up to 20 retained expiry summaries.
Pruning preserves pending summaries until review. Older missing details cannot
be reconstructed from counters. In `explain`, read `decisions` for policy
history and `delivery` for actual outbox outcomes. The `camera` list includes
the individual checks available for each linked evaluation.

## Rollout history

The initial production flags enabled canonical presence, the Nest
bridge, the Ring tee, the read-only August observer, and Cabin plus Crosstown
local-presence enrichment. Both vacancy-journal site adapters are also enabled
after their silent future-only baseline, and the exact-target action worker is
loaded. Ring and August were promoted together into shadow
observation on July 23 after an explicit operator decision to accelerate their
otherwise independent gates. August's exact protected binding passed a
read-only status check and its first poll created a silent baseline with no
event. Ring uses exact bindings for both front doors and the Cabin driveway
camera; its legacy paths remain authoritative while the remaining attended
parity checks are pending. The local adapter baselined both enabled sites with
zero events and treated each repeated scan as a no-op. The tracked plist
defaults remain disabled so a fresh install cannot silently activate any
producer.

The vacancy-action journal installed on `2026-08-15` now feeds a separately
gated `vacancy` source. Existing journal history was silently baselined; only
future completed runs publish bounded intent and outcome events. SQLite schema
6 adds exact action reservations and outcomes. The first action policy assigns
only Crosstown `all_lights` to the bus while Cabin lighting and every HVAC,
Cielo, Eight Sleep, August, and Roomba action remain under the legacy runner.
The worker revalidates fresh exact canonical vacancy immediately before at
most one Hue command, then requires Hue group readback. It never retries an
interrupted or ambiguous attempt. Schema 6 and both silently baselined vacancy
site adapters were activated on `2026-08-22`; the attended Crosstown canary
turned a live on-state off with exactly one command and a confirmed readback.
The recurring worker then started idle with no pending or unknown action.

Schema 7 was deployed on `2026-08-26` to add one privacy-bounded Whisker event
source and exact paired-home feeder transfer actions. On `2026-08-27`, both
installed Whisker site flags completed a silent future-only baseline and a
zero-publish duplicate scan. Exact Petlibro readback confirmed both schedules
enabled with two enabled saved meals each, after which the operator explicitly
activated both `feeding_schedule` directions instead of the documented
Cabin-first canary. An active transfer still requires uninterrupted fresh
coverage at both homes, canonical origin vacancy, a sticky resident at the
occupied destination, no origin litter activity, and a settled destination
litter event. The worker verifies the destination schedule first,
automatically restores it only when OpenClaw owns the prior pause, and then
suspends the origin. It never adopts or resumes a manual pause. Activation
itself changed no feeder state; the first organic transfer is the live
suspend/maintain/resume canary.

Schema 8 was deployed on `2026-08-29` after that first organic transfer exposed
a safe but terminal precondition gap. Event-triggered reservations now retain
every prior outcome while permitting a newer settled destination litter event
to create another reservation in the same vacancy cycle only when every prior
attempt stopped before a command with
`destination_schedule_manually_disabled` or
`destination_schedule_unavailable`. The same litter event, a pending claim, a
confirmed action, any command attempt, and every uncertain outcome remain
terminal for the cycle. This lets a corrected destination schedule requalify
the vacant home's feeder without weakening duplicate-command protection.

Feeder suspension state schema 2 treats a split household as a valid steady
state. When the previously vacant feeder home becomes occupied while a sticky
resident and the cats remain at the other home, the worker keeps its owned
pause, clears the obsolete `site_not_confirmed_vacant` warning, and exposes
`split_household` through safe status. It does not infer a cat return from a
person's arrival or issue a feeder command. Normal paired litter evidence and
the other home's later vacancy are still required before automatic restore.

An existing, verified automation-owned pause also survives a later independently
validated vacancy cycle. Reconciliation keeps the original ownership cycle,
requires the origin still paused and the destination online with active meals,
and clears only the obsolete mismatch warning. It issues no feeder command.
A newer reservation recognizes this as `already_satisfied`, not a manual pause.
An enabled origin under an old ownership cycle still fails closed; manual
pauses and uncertain attempts are never adopted or replayed. The selected
policy's normal return evidence remains required before resuming an owned pause.

December 14 wrapper optimization batches ownership/mode metadata reads for
private directories and files, uses Bash's effective-user ownership check for
the log directory, and only runs `chmod` when the log mode needs correction.
Type, symlink, owner, and exact `0700`/`0600` checks still precede the worker or
cache load. The service, camera, and delivery wrappers retain the same bounded
logs, sanitized environments, five-second schedules, durable locks, and worker
entry points. That rollout left the original status refresh schedule in place.
See the [measured rollout](plans/health-alerts-and-load-2026-12-14.md).

Safe status projection schema 10 separates overall health from core ingestion
health. `bus_health` retains the durable ingestion status; `health` is degraded
when that status, any observed source, camera evaluation, or delivery is
currently degraded. `degraded_components` names the affected components.
Historical reviewed delivery outcomes and old camera errors do not by
themselves make the overall status unhealthy. SQLite remains schema v8.

`sources.presence.freshness` reads the protected canonical evaluation and both
site scan files without writing presence or invoking a scanner. It reports
only bounded health codes, observation timestamps, and ages. Missing, unsafe,
invalid, more-than-five-minutes-future, or 30-minutes-old inputs fail closed;
the canonical per-site `fresh` flags must also be true. Ages are recomputed at
`checked_at`, so fresh event ingestion or an evaluation rewritten by the other
site cannot hide an old scan. An unchanged occupancy emits no transition and
does not make presence stale. Freshness does not prove occupancy or physical
whereabouts, and it does not override existing automation gates.

The camera projection separates current camera degradation from
historical error evidence. `camera.degradation.active` and its bounded active
error fields reflect only a presently degraded camera worker;
`camera.degradation.recovered_at` identifies a later successful evaluation.
The flat `last_error_at` and `last_error_code` fields remain immutable
historical diagnostics and must not be presented as an active warning when the
camera health is `ok`.

The Dylan-only canary is now on SQLite schema v8. Its separate camera policy
was activated at `2026-08-05T16:34:03Z` after exact `Kitchen` and
`Living Room Wired` probes, a protected schema backup, full tests, and a
shadow-first migration. Schema v5 was activated at `2026-08-07T22:40:59Z`
after another protected backup and shadow-first migration. The first active
projection was healthy with no queue,
reservation, camera evaluation, delivery outcome, dead letter, or retained
image.

Policy schema 3 added exact Ring evidence at `2026-08-08T02:27:42Z`. Cabin
allows Ring `driveway`/`front_door` plus Nest `Kitchen`; Crosstown allows Ring
`front_door` plus Nest `Living Room Wired`. A non-viewing Cabin front-door
probe succeeded and was deleted. Dormant Cabin driveway and Crosstown
front-door probes failed safely and remain organic-event validation items;
Nest fallback and partial-provider health remain active.

Cabin production schema v2 has exact controller and Kitchen-mesh bindings for
both residents. After two clean scheduled ticks, 12/12 live observations, and
the full test suite, the operator explicitly waived the remaining two canary
ticks and approved the exact installed scanner hash. Presence consumers,
physical actions, and the camera reviewer are restored.

## Data flow

```text
Ring FCM callback -> bounded worker -----------\
Canonical presence evaluation -> source outbox +--> protected source spools
August `observe` over the existing MBP wrapper /               |
Nest listener SQLite -> metadata bridge -------/               |
Sanitized site scans -> local presence adapter -/               |
Protected vacancy runs -> future-only adapter --/               |
Paired Litter-Robot history -> Whisker adapter --/               |
                                                               v
                                                    single SQLite ingester
                                                               |
                                         +---------------------+------------------+
                                         |                                        |
                                  mode-aware correlator               ordered Cabin verifier
                                      /      \                           driveway -> front door
                         read-only CLI   durable owner delivery               |
                         and `home-events`   Dylan-only fixed sender          |
```

Producers accept at-least-once delivery. A spool record becomes durable only
after its mode-`0600` file and parent directory are fsynced. Ingestion uses a
single process lock, WAL, `BEGIN IMMEDIATE`, foreign keys, a 15-second busy
timeout, and `synchronous=FULL`. A crash after commit but before spool cleanup
is harmless because the replayed event hits an HMAC-derived unique key.

Only safe aliases, sites, normalized event types, times, and bounded
allowlisted attributes are retained. Provider payloads and IDs, account or
network identifiers, coordinates, credentials, recipient identifiers, message
text, camera resources, and media paths are forbidden from the spool,
database, status projection, and logs. The database may retain only the fixed
safe `dylan` policy-route alias; the protected `chat_id` never enters it.

## Tracked components

- `bin/home_event_bus.py` owns validation, the spool, SQLite schema,
  single-writer ingestion, retention, safe status, and read queries.
- `bin/home-eventctl` is the operator-only wrapper. It can initialize, enqueue,
  ingest, inspect, and prune.
- `bin/home-events` is the fixed-root, read-only agent wrapper.
- `bin/home-event-correlator.py` claims durable consumer rows, groups them into
  persistent site incidents, and records shadow decisions or policy-scoped
  reservations. It never performs an external send or camera action.
- `bin/home-event-delivery.py` is the separate fixed-template Dylan-only
  sender. It rechecks fresh canonical vacancy immediately before a single
  attempt, accepts a structurally valid OpenClaw receipt even when the child
  emits a non-fatal warning, and reconciles an ambiguous result against one
  exact outbound record in the protected local Messages history. It records
  sent, burned, unknown, or dead-letter outcomes without retaining message
  text, the protected chat ID, or a receipt identifier.
- `bin/home-event-delivery-wrapper.sh` resolves only the protected owner route
  and gateway authentication into a sanitized one-shot process with a bounded
  owner-only log.
- `bin/home-event-camera.py` uses the separate camera lock for both slots
  and inference. The sender can continue during analysis. Mode changes
  acquire both locks in camera-then-delivery order to serialize rollback.
- `bin/home-event-camera-wrapper.sh` supplies protected gateway authentication
  to the one-shot worker in a sanitized environment.
- `bin/cabin-entry-verifier.py` is a separate future-only consumer. It requires
  Cabin `driveway` activity followed by `front_door` activity within five
  minutes, gates the sequence on confirmed vacancy, captures exact Kitchen
  stills at +30/+60 seconds from the front-door event, retains only strict
  person-visible decisions, and deletes the frames. Its one-shot attended
  canary may bypass vacancy for the next complete sequence only.
- `bin/cabin-entry-verifier-wrapper.sh` supplies a sanitized cache-only
  LaunchAgent boundary and one bounded owner-only log. It loads only Dylan's
  validated chat target from the protected cache and never invokes `op`.
- `bin/home-event-service-wrapper.sh` is the sanitized LaunchAgent boundary for
  ingestion, correlation, August and Whisker polling, Nest bridging, and local
  network enrichment, with one bounded safe log.
- `bin/august-event-adapter.py` polls one protected August binding and publishes
  transitions without exposing the mutation commands.
- `bin/nest-home-event-bridge.py` tails committed Nest listener outbox rows and
  publishes only normalized camera aliases, sites, times, and classifications.
  Its first enabled run baselines the existing outbox instead of replaying
  historical camera activity.
- `bin/presence-local-event-adapter.py` reads only sanitized exact-binding
  booleans and canonical resident assignments to derive named local
  arrivals/departures and household excursion intervals.
- `bin/vacancy-action-journal.py` is a local observation-only source journal
  for the legacy vacancy runner. It validates exact protected presence
  causality and records only allowlisted site/target/action outcomes. When an
  already marked vacancy is re-confirmed after a temporary uncertain interval,
  its marker-gated reconciliation advances only the evidence cycle and never
  creates a run or replays a physical action.
- `bin/vacancy-event-adapter.py` publishes only future terminal runs from
  explicitly enabled sites after a silent baseline. It exposes no command,
  provider identifier, or device interface.
- `bin/whisker-event-adapter.py` silently baselines the two exact Litter-Robot
  histories, requires continuous paired coverage, and publishes only future
  normalized cat-presence classifications. It exposes no serial, weight, pet
  identity, raw activity, or mutation interface. The correlator acknowledges
  these records as journal-only transfer evidence; they do not open household
  activity incidents or create messages by themselves.
- `bin/home_event_action.py` owns exact action reservations and Hue/Petlibro
  actions.
  The tracked policy delegates both homes' [vacancy lighting](VACANCY-AUTOMATION.md#lighting-handoff)
  to the worker. Standing Hue routines remain retired. Feeder targets use
  the explicitly selected household-relocation
  policy below, restore an OpenClaw-owned destination pause before origin
  suspension, and never automatically adopt a manual pause. The explicit
  operator recovery below is the only manual-pause ownership handoff. The worker holds an exclusive
  lock across crash recovery, revalidation, command, and readback, and restores
  only state recorded as enabled before the matching vacancy cycle. Its safe
  status includes at most eight confirmed recent feeder transfers as origin,
  destination, completion time, and whether a schedule command was needed. It
  also projects a bounded per-site cat-transfer readiness state and allowlisted
  waiting or blocked reason; the Cat Care dashboard uses those safe fields for
  plain-English waiting, safety-check, and move activity.
### Household-relocation feeder policy

On October 8, Dylan confirmed that all cats reliably travel whenever both
residents relocate. Action-policy schema 4 selects `household_relocation` for
both exact feeder targets. This is an explicit household assumption, not a
claim that phone presence proves animal location. Older schema-3
`cat_transfer` policies retain their litter-evidence behavior for compatibility.

The existing correlator and action worker require fresh, hash-matched canonical
presence, a current protected vacancy cycle, one confirmed-vacant home, and
both Dylan and Julia assigned to the occupied destination. Brief Wi-Fi absences,
`possibly_vacant`, stale scans, or split occupancy do not move feeding.
Verify the destination is online with scheduled meals enabled before disabling
the origin; restore an existing automation-owned destination pause first.
Manual pauses still require attended adoption. Unknown outcomes are never
automatically retried. Reservations are cycle-bound, not litter-event-bound;
any prior attempt in that cycle blocks another automatic attempt, including
historical attempts from the previous policy. A blocked/failed cycle needs
operator review, not a fabricated event or deleted reservation.

Schedule-state reads retry transient network/HTTP/unavailable failures at most
three times, with 2- and 4-second delays. Only reads are retried; schedule writes
and terminal reservations are never replayed. Known provider failure categories
are retained without raw responses, and a failed current-cycle transfer appears
as blocked in status and Cat Care until attended recovery. An audited owned pause
supersedes that historical failure for current readiness without erasing it.
The restricted worker loads only `PETLIBRO_APPSN` from the existing owner-only
secret cache when absent from its environment, so token expiry does not depend
on a different dashboard refreshing authentication. The cache is parsed as data,
never sourced or printed; no 1Password access is added.

Whisker remains useful care telemetry. Its absence, history gaps, and 30-minute
settling no longer gate feeding. A recorded litter event at the vacant home
produces an advisory to check the travel assumption, not a new control path.
Cat Care labels the inferred state as `Feeding at …` rather than claiming
direct evidence of all cats' location.

For an exceptional trip where cats stay behind, hold both feeder directions
before relocating, then verify the cats' home's schedule remains on:

```bash
~/.openclaw/bin/home-event-action set-feeder-mode --mode disabled
~/.openclaw/bin/home-event-action status
```

This serialized, feeder-only policy change leaves both physical schedules,
lighting policy, ownership records, and presence untouched. After explicitly
confirming normal travel again, `set-feeder-mode --mode active` restores the
two policy modes; it does not erase an earlier terminal attempt or replay it.
Do not broadly redeploy the event bus to toggle this override.

### Audited feeder return to automation

Use this only after an explicit operator request to return an existing manual
pause to automatic control. It adopts an already-paused exact feeder; it does
not turn a schedule on/off, dispense food, change meals, or manufacture a
historical automatic suspension. It has no scheduler or dashboard mutation route.

```bash
~/.openclaw/bin/home-event-action return-feeder-to-automation --site cabin --dry-run
~/.openclaw/bin/home-event-action return-feeder-to-automation --site cabin \
  --expected-cycle-id <cycle_id-from-preview> --confirm-manual-pause
~/.openclaw/bin/home-event-action status
petlibro --json schedule-state cabin-feeder
petlibro --json schedule-state crosstown-feeder
```

Both feeder policies must be active. The selected policy's fresh
canonical/producer presence and exact vacancy-cycle checks still apply.
Legacy `cat_transfer` additionally requires paired coverage, origin-quiet,
and settled destination litter evidence; `household_relocation` does not.
Both devices must be online, the
origin already paused, and the destination enabled with an active meal and no
owned pause. Pending, claimed, or uncertain **feeder** reservations block
recovery; an unrelated lighting outcome does not. A missing/new destination
litter event returns `cat_transfer_not_settled`: wait for an organic visit and
its configured settle period. Never reset a cycle or fabricate an event.

The command holds the action-worker lock, serializes its final checks against
reservation writers, pins the preview's cycle, and rechecks policy/presence
before ownership changes. Owner-only, atomically created, non-overwriting
receipts are stored as
`state/feeder-recovery-<site>-<cycle_id>.intent.json` and `.applied.json` under
the protected event-bus root. Intent records explicit operator authorization,
safe device readbacks, evidence, prior suspension state, and the intended
ownership record **before** the state write. Completion references the intent
hash after ownership readback. Existing reservations, outcomes, vacancy markers,
and unrelated suspension records are preserved. Successful repeat requests are
idempotent while the same verified ownership/cycle remains current.

An incomplete or invalid receipt fails closed; do not delete it or blindly
retry. A crash after ownership was written can leave an owned pause with only
an intent receipt: inspect both records before any attended repair. The
receipt records adoption, not proof that OpenClaw originally disabled feeding.
Normal future return evidence is still required before the worker can resume
the owned schedule. The dashboard uses its existing managed-pause presentation.

### Remaining components

- `skills/home-events/SKILL.md` constrains OpenClaw to the read-only wrapper and
  delegates only an explicit current-image request to `nest-camera`.
- `ai.openclaw.ring-event-listener` remains the only Ring FCM connection and
  tees normalized events to a dedicated publisher worker. It sends only a
  site-scoped `person_motion` hint to the compatibility socket. The walk
  service ignores it. Walk starts require an explicit resident request.
- The Mini's [presence publisher](PRESENCE.md#scanner-and-evaluator) commits
  canonical state and stages transitions for the protected source outbox.
- Ten attended-install LaunchAgents schedule ingestion, correlation, bounded
  delivery, bounded camera evidence, the disabled-by-default August observer
  and Nest bridge, the independently site-gated local-presence and vacancy
  adapters, the independently site-gated Whisker observer, and the exact-target
  action worker.
- The verifier has its own attended-install KeepAlive LaunchAgent. Merely
  deploying its files does not activate it: initialization, future-only
  consumer registration, and bootstrap are separate operator steps.

## Limited-delivery boundary

Schema v5 supports `shadow` and `limited_delivery`, but a mode change alone is
insufficient. `limited_delivery` requires a valid mode-`0600` protected policy
whose `active` field is true. Policy replacement is accepted only while the
runtime is in `shadow` mode. The tracked
`home-event-delivery-policy.json` is the exact active Stage 4 policy and is
installed explicitly with:

```bash
home-eventctl install-delivery-policy \
  < ~/dotfiles/openclaw/home-event-delivery-policy.json
```

The correlator reserves an eligible slot only after fresh canonical vacancy
survives the fixed fifteen-minute arrival grace. The separate sender records its
single attempt before calling OpenClaw's supervised iMessage channel, rechecks
fresh vacancy, and holds the dedicated rollback lock across the send and
receipt transition without blocking event ingestion. A structurally valid JSON
receipt is authoritative even if OpenClaw also writes a non-fatal diagnostic to
stderr. The receipt parser accepts one complete compact or pretty-printed JSON
document, capped at 64 KiB of UTF-8 output. It rejects mixed log/JSON output and
multiple documents while preserving recipient, channel, delivery-status, and
message-identity checks. After a timeout, nonzero child exit, or malformed
receipt, the worker does not resend. Instead it performs a read-only, exact
comparison against `~/Library/Messages/chat.db`, scoped to the protected
destination chat, the fully rendered fixed template, and a five-minute attempt
window. Exactly one
outbound `iMessage` row with sent, delivered, and zero-error flags resolves the
reservation as sent; one exact finished failure becomes a dead letter. A
missing match remains provisional while fresh unknowns are rechecked for
fifteen minutes, allowing a delayed local Messages commit to self-heal without
replaying the send. If the exact record is still absent after that recovery
window, the attempt becomes a known dead letter. A pending, duplicate,
inaccessible, or otherwise ambiguous history result remains unknown for manual
review. Historical auto-reconciliation is bounded to seven days; older unknown
records are never reclassified from absent history. Only a still-unknown
outcome keeps the operator-attention projection active until an explicit
operator review records `received`, `not_received`, or `uncertain`; review
never retries or rewrites the outcome. The supervised send gets a bounded
45-second outer timeout, providing margin beyond the observed 20–23-second
native Messages commit latency.

The reconciliation query returns only a bounded classification to the worker.
The event database, status projection, and logs retain no Messages text, local
chat row, participant, message GUID, or read receipt. The fixed template
components and attempt timestamp already present in the outbox are the only
durable correlation inputs. If the local Messages database is unavailable or
fails its owner, regular-file, non-writable-by-others checks, reconciliation
fails closed to the existing unknown/manual-review path.

The schema-v3 protected policy binds Cabin Ring `driveway` and `front_door`
plus Nest `Kitchen`, and Crosstown Ring `front_door` plus Nest
`Living Room Wired`. With camera evidence enabled, a fresh front doorbell
press, person detection, unlock or door opening at a confirmed vacant home
can schedule checks 30 and 60 seconds after the event. Nearby triggers
at that home share a pending evaluation. A press alone can start these
checks but cannot qualify for the delayed person or access alert, even
if a camera sees someone. See [Ring](#ring) for the immediate alert.
An attached Ring trigger selects its exact safe alias; an access- or Nest-only
trigger uses that site's Ring front door. The Nest interior camera is always
the secondary view. Old/backfilled events, generic motion, occupied or
uncertain presence, source health, and local-presence inference never schedule
camera work. A later resident arrival or uncertain/stale canonical state
cancels any already-scheduled evaluation before its next snapshot. Canonical
vacancy is checked again after the worker claims a due slot and immediately
before every provider capture, closing the claim-to-capture arrival race;
cancellation is counted as a healthy fail-closed outcome and retains no image.
Each capture must start within 30 seconds of its scheduled offset. The
worker claims both pending slots, captures the bound views before inference
and rechecks vacancy between captures, before analysis and before recording.
It skips missed windows. Only this invocation holds private frames. Each is
deleted after its analysis, with cleanup on cancellation or error and orphan
recovery on restart. The worker requests `codex/gpt-6.3-astra` and checks
the provider and model on both the response and its image description.
After changing the model, verify a synthetic test image through the installed
CLI before relying on the next scheduled check. A synthetic result leaves
production camera health unchanged. The model has 100 seconds per frame with a
120-second process deadline. The worker skips new analyses from minute 13
onward to stay inside the 15-minute grace period. No automatic capture or
inference retry occurs.

A medium or high confidence person sighting wins. Only complete clear
coverage yields `no_person_visible`. Partial negatives stay `uncertain`.
Messages identify usable views and flag partial coverage. Partial or
unavailable evidence includes the trigger time in Eastern time for checking
camera history, when available. The optional
v8 `camera_checks` table records a fixed alias, offset, result and bounded
error per target. It is created with the first recorded slot. Pruning an evaluation also removes
its checks. Historical evaluations have no
per-target breakdown. No image, path, model prose or raw diagnostic is stored.

Inspect `camera.last_30_days.outcomes` for evaluations. Separate
`cancelled` (presence changed) from `unavailable` (no usable evidence).
`evaluation_errors` includes legacy codes. `checks` counts individual frames
by provider, result and reason. A capture failure points to the camera path.
An analysis timeout, rate limit, authentication error or invalid envelope
points to the shared inference path. A generic failure leaves the cause open.
Verify a future scheduled result before declaring service recovery.

Rollback is always the first operator action:

```bash
home-eventctl set-mode shadow
```

That change leaves ingestion and correlation running, burns unattempted
reservations, marks an already-claimed reservation `unknown`, and cancels
pending camera evaluations rather than risking replay. Julia routing remains
outside this rollout.

## Protected runtime

```text
~/.openclaw/home-events/                 0700
├── config/                              0700
│   ├── dedupe.key                       0600
│   ├── delivery-policy.json             0600
│   └── action-policy.json               0600 exact target ownership
├── spool/                               0700
│   ├── ring/                            0700
│   ├── presence/                        0700
│   ├── august/                          0700
│   ├── nest/                            0700
│   ├── vacancy/                         0700
│   └── whisker/                         0700
└── state/                               0700
    ├── events.sqlite3                   0600
    ├── delivery.lock                    0600
    ├── action.lock                      0600
    ├── hue-automation-suspensions.json 0600 durable exact restore set
    ├── feeder-schedule-suspensions.json 0600 exact OpenClaw-owned restore set
    ├── camera-images/                   0700 normally empty; frames are 0600
    ├── events.sqlite3-wal/-shm          0600 while SQLite is open
    ├── ingest.lock                      0600
    ├── ring-producer.json               0600 durable safe worker health
    ├── status.json                      0600 best-effort projection
    ├── august-adapter.json              0600 observation + durable poll continuity
    ├── august-adapter.pending.json      0600 only during retry/recovery
    ├── august-adapter.lock              0600
    ├── nest-bridge.json                 0600 outbox cursor + DB identity
    ├── nest-bridge.lock                 0600
    ├── presence-local-adapter.json      0600 safe per-site debounce state
    ├── presence-local-adapter.pending.json
    │                                      0600 only during retry/recovery
    ├── presence-local-adapter.lock      0600
    ├── vacancy-adapter.json             0600 per-site journal cursor
    ├── vacancy-adapter.lock             0600
    ├── whisker-adapter.json             0600 paired history continuity
    └── whisker-adapter.lock             0600

~/.openclaw/cabin-entry-verifier/        0700
├── state.sqlite3                        0600 structured schedule/results
├── service.lock                         0600
└── images/                              0700 normally empty; frames are 0600

~/.openclaw/presence/home-events-outbox/ 0700
├── producer-state.json                  0600 normalization checkpoint
├── <hash>.pending.json                  0600 before canonical commit
└── <hash>.ready.json                    0600 awaiting bus acknowledgement
~/.openclaw/logs/home-events.log         0600 bounded safe operations
```

SQLite is authoritative. `status.json` is a privacy-safe operational
projection and must not be used as an acknowledgement boundary. Accepted
metadata is retained for 30 days and dead-letter metadata for 90 days; pending
or leased work is never pruned. Retained camera evaluations and action
reservations also retain their triggering/context events and producer
receipts. Action evidence is not discarded to satisfy event retention; completed
camera work follows its existing retention before unreferenced events can expire.
The five-second ingester checks WAL mode, the schema version and a durable
maintenance marker. It validates the table layout before processing spool
files. The full SQLite `quick_check` runs before daily retention and during
explicit operator checks. A missing, invalid or future marker makes maintenance
due immediately. A failed check leaves it due.

An empty queue no longer requires a SQLite write lock. The five-second jobs
retain their separate timers for missed file notifications, lease recovery,
incident deadlines, delayed camera captures, delivery reconciliation and
the Nest cursor. The 30-second action worker still reconciles owned suspensions
on empty ticks. Timed feeder decisions can mature without a new event.
Process restarts do not reset the gate. An explicit
`home-eventctl prune` remains a forced maintenance operation and checkpoints
the WAL. The internal maintenance marker is not exposed through safe status.
Status includes bus-observed per-source health, independent per-site presence
freshness, safe failure state, consumer
depth and oldest unfinished time, retention, database size, camera-evaluation
health/counts with explicit active-versus-recovered degradation, unresolved
delivery-outcome attention, and a separate
access-attention projection. An access incident that expires without a
matching lock/close remains durable historical evidence and increments
attention without redefining current bus health. The operator-only
`review-access-attention` command records that every currently pending access
expiry was reviewed; it never deletes or rewrites the incident. A source with
no evidence remains `unknown`; this does not claim that its process is running.

The event-bus camera evaluator and Cabin verifier store no provider identifiers,
model prose, image path,
recipient, message body, or receipt. The driveway candidate, front-door match,
two capture outcomes, two strict vision decisions, final result, counters, and
sanitized error codes are the complete durable contract.

## Commands

Operator commands use the production root unless an attended test supplies an
absolute `--root` before the subcommand:

```bash
home-eventctl init
home-eventctl check-config
home-eventctl status
home-eventctl review-access-attention
home-eventctl review-delivery-attention --outcome not_received
home-eventctl ingest-once --limit 100
home-eventctl prune
printf '%s\n' '<strict normalized JSON>' | \
  home-eventctl enqueue --source ring
/opt/homebrew/bin/python3 -I \
  "$HOME/.openclaw/bin/home-event-correlator.py" --limit 20
```

`enqueue` is a producer interface, not an interactive event-injection tool.
Do not fabricate household events in the production root for testing.

The agent-facing commands are read-only and always return structured JSON:

```bash
home-events status --json
home-events recent --site cabin --since 2h --limit 20 --json
home-events recent --site crosstown --type door.opened --since 24h --json
home-events incidents --state open --json
home-events incidents --site crosstown --state all --since 24h --json
home-events explain 'inc_<32-lowercase-hex>' --json
```

The agent wrapper has no root override and cannot invoke initialization,
enqueue, ingestion, retention, queue acknowledgement, policy, or adapter
control. The journal stores no historical images. The event-bus camera worker
is not an image-retrieval interface and never sends a frame. An explicit
trusted-owner request for a current frame uses `nest-camera` under that skill's exact-camera,
authorization, delivery-route, and cleanup rules; general activity questions
must never trigger capture.

## Shadow correlation

The correlator re-reads the protected canonical presence file on every run.
Only a fresh, internally fresh `confirmed_vacant` site is treated as vacant;
occupied, stale, malformed, future-dated, insecure, or ambiguous state fails
to uncertain shadow mode.

Ring activity, Nest person detection, and August unlock/open evidence join one
site-scoped activity incident. Nest motion metadata remains visible in recent
events but is deliberately non-actionable: it neither opens nor extends an
incident and produces no notification decision. A fresh arrival resolves an
activity incident silently. Lock/close evidence resolves it only after every
observed open-door and unlocked-lock condition is cleared; a close event
cannot hide an unlocked lock, and vice versa. Routine activity closes after 20
quiet minutes, while an unresolved access incident becomes
`expired_unresolved` after 24 hours and enters the separate operator-attention
projection. Current bus health remains reserved for active operational
failures. If a site becomes
confirmed vacant while an access incident still records an unlocked lock or
open door, the correlator closes the occupied decision boundary and opens a
fresh vacancy-scoped access incident. A matching lock/close during the new
fifteen-minute grace resolves it silently; otherwise it becomes independently
eligible. August source health and battery transitions use separate incident
categories. All incidents and consumer acknowledgements survive restarts.

After a 15-minute arrival grace period, confirmed-vacant activity records a
`shadowed` notification decision, capped at one such decision per site per
hour. Suppressed, rate-limited, and shadowed reasons are retained separately
from the incident's latest resolution summary and returned by the
`home-events explain` command. The first recorded decision is terminal for
that incident: a later presence change or rate-limit expiry cannot
retroactively create a second classification or outbox row. This is
operational evidence only: the correlator contains no delivery, model, camera,
presence mutation, or lock mutation path.

## Source behavior

### Ring

For each distinct live press the Ring listener makes one immediate send
attempt through OpenClaw's supervised iMessage channel. An invalid protected
chat target stops the send. The exact front-door binding supplies Crosstown
or the Cabin. An unbound press uses a generic unknown location. The listener
accepts a single valid JSON receipt even with a diagnostic on stderr.
If the command times out after 45 seconds, exits unsuccessfully or returns
an invalid receipt, the listener checks the protected destination chat
for one exact outgoing message. A pending or missing record gets one more
read five seconds later.
Overlapping sends and ambiguous or unavailable evidence remain unconfirmed.
The listener never resends. Its log records the site and outcome. The
incident's `delivery` list covers only the separate delayed alert.

`HOME_EVENTS_RING_ENABLED=1` enables independent bus publication through
a nonblocking 256-record memory queue. Publication defaults off.
A daemon worker maps each exact known device to a safe site and alias, then
calls `home-eventctl enqueue --source ring`, retrying one failed idempotent
spool commit before recording terminal publication failure. Exact bindings
cover the Crosstown and Cabin `front_door` devices plus the Cabin `driveway` camera;
`driveway` is bus-only and does not become a legacy departure trigger. Unknown
devices are quarantined rather than assigned a site. Queue overflow or
publication failure increments safe counters without blocking Ring or dog-walk
processing. Delivery, binding, and live-FCM ingress health remain separate in
process; startup reconciles the full current Ring video inventory, including
stickup cameras,
without persisting its identifiers. The protected status remains exact schema
v1 for rollback compatibility, projecting aggregate health and cumulative
counters. Resolved binding defects recover without erasing quarantine history.
Recovering a recent provider-history record marks ingress degraded and restarts
the receiver; only a subsequent true live FCM callback restores ingress health.
History-origin records remain inert backfill even when recovered less than a
minute after occurrence; the bus accepts that explicit provenance instead of
misclassifying or rejecting the event as live.
The watchdog checks the receiver tasks rather than trusting the SDK's outer
`started` flag, and the receiver uses its bounded sequential-error abort so
launchd recovery replaces a dead connection instead of allowing an error loop
to grow indefinitely.
The Ring runtime also selects and pads the first encoded Web Push key and salt
header parameters before the strict `firebase-messaging` decoder runs. This
keeps the upstream cryptographic path intact while preventing parameter tails
or missing padding from killing live ingress.
The callback still performs no disk I/O; the dedicated worker owns the bounded
atomic status write.

Durability begins at the worker's spool commit, so there is an accepted small
callback-to-worker crash window. Provider IDs exist only in memory and are
keyed and discarded by the bus.

### Presence

The shared `bin/presence_state.py` reader verifies both original scans
at decision time. Install it alongside the consumers before updating them.
A first positive establishes a baseline. The evaluator validates event
batches before staging and skips only legacy unknown-origin relocations on
recovery. See [presence operations](PRESENCE.md).

Only the Mini publishes normalized presence. Crosstown continues to send its
validated scan through the existing Taildrop receiver. Presence remains the
canonical hard gate in `~/.openclaw/presence/state.json`; the bus never writes
it. A bus failure retains ready work for retry while the successfully committed
canonical evaluation remains authoritative.

With `HOME_EVENTS_PRESENCE_ENABLED=1`, a transition batch carries its prior and
target state hashes. The canonical state file is the commit marker. Before a
new evaluation, recovery either completes a target-matching batch, discards a
prior-matching uncommitted batch for reevaluation, or leaves an unexpected
third-state batch untouched and fails health closed. The first enabled
evaluation baselines silently, and repeated identical evaluations publish
nothing.

The tracked strict scanner reads identities only from each host's protected,
site-scoped `~/.openclaw/presence-devices.json`. Cabin schema v1 remains a
controller-only compatibility format. Cabin schema v2 is required when mesh is
monitored: it contains exactly one controller plus one or more exact
`target_id` mesh sources, and each source has its own exact
`captiveClientId` binding for Dylan and Julia. A resident's result is the union
of those source-specific positives, but only after every configured source has
returned and validated successfully.

Controller rows use the strict DHCP/lease/idle predicate:
`dhcpLeaseFound` and `dhcpLeaseActive` must be booleans and both true,
`secondsUntilDhcpLeaseExpires` must be finite and positive, and `noDataIdleS`
must be a non-negative integer no greater than 300. Mesh rows use the exact
node-local binding and require `role: "CLIENT"`, finite non-negative
`associatedTimeS`, finite `signalStrength`, and valid RX and TX statistics.
Starlink's `active` field is diagnostic-only and may be false or absent for a
connected mesh client. A failed source request, missing clients array, or
duplicate selected row invalidates the whole observation. Incomplete liveness
on one successful source is per-person unknown: a strict positive for that
resident on another source wins the union, but without any positive the unknown
fails closed rather than becoming absence.

Crosstown uses exact site-private MACs with fresh inbound ARP reachability.
Crosstown schema v1 binds one `{"kind":"mac","value":"..."}` per resident;
schema v2 uses `{"kind":"mac","values":["...","..."]}` for one to eight
owner-verified per-network addresses per resident. Either fresh address makes
that resident present, without counting the resident twice. Addresses are
case-normalized and must be globally unique; v2 also rejects zero and multicast
addresses. Additional SSIDs expand the binding rather than replacing previously
verified addresses. Neither config nor scanner changes grant deployment approval.
The legacy comparison canary parses both schemas but requires exact address-set
equality with its single-address environment baseline. A singleton v2 migration
can pass; a multi-address expansion reports `binding_parity_failed`, not a schema
error or a false parity pass. Expanded coverage needs separately approved,
attended per-network evidence; the legacy canary cannot certify it.
Names, hostnames, generic iPhone matches, and IP addresses are not
strict-scanner fallbacks; missing, insecure, or malformed bindings fail the
scan closed. Sanitized observations and downstream state expose only resident
booleans and safe aggregate evidence, never client or mesh target IDs, names,
addresses, or raw provider rows.

Current Cabin production has protected schema-v2 exact bindings for the
controller and Kitchen mesh node. Enrollment staging has been cleaned, the
exact v1 backup and identifier-free report are retained, and routine deployment
accepts only the explicitly approved scanner hash. Crosstown's strict JSON
binding and exact scanner hash passed the separate
[exact-source shadow canary](plans/crosstown-strict-presence-canary.md); the
strict runtime is active and its exact legacy predecessor remains in a
protected rollback bundle. Each host accepts only the exact scanner hash that
passed its own canary. Any scanner byte change requires a new per-host
approval; Cabin and Crosstown approvals remain independent.

`presence-local-event-adapter.py` is a separate read-only consumer of those
sanitized scans. It does not modify the scanner or canonical state. A first
observation establishes a silent site-local baseline. A departure is inferred
only after a recent exact positive followed by three distinct successful
negative scans spanning at least 30 minutes; duplicate, stale, failed,
malformed, or incomplete scans do not advance the candidate, and a gap longer
than 25 minutes breaks consecutiveness. The first later exact positive records
a network-observed arrival. Each event carries the resident alias, site, and
bounded observation interval rather than an invented exact transition time.

When every resident canonically assigned to one residence is independently
locally away, the adapter starts one household excursion. The first same-site
return ends it; a canonical move to the other residence closes it with the
distinct `residence_relocated` outcome and never invents an arrival. These
records are journal-only: the correlator acknowledges them without opening,
attaching, resolving, or extending an incident, and they cannot establish
vacancy or trigger camera, lock, delivery, or messaging work.

Cabin and Crosstown have independent disabled-by-default tracked flags. Their
installed flags are both enabled after separate scanner approvals. Crosstown's
July 26 baseline and duplicate pass each produced zero events, left canonical
presence unchanged, and created no incident or delivery side effect.

### August

`august observe` is a distinct, sanitized read-only command. The protected MBP
file `~/.openclaw/august/config.json` must remain mode `0600` and include
exactly one `observeLockId` and the v1 alias `observeAlias: "front_door"`;
the lock ID does not belong in this repository or in logs. Its containing
directory must remain an owner-only, non-symlink `0700` directory. The command
binds that exact lock and returns only the alias, observation time,
independently validated `locked|unlocked|unknown` and
`open|closed|unknown` states, and optional validated battery percentage.
Ambiguous or provider-unsupported DoorSense data is represented as `unknown`;
it is never guessed.

The attended binding must preserve the provider's lock-map key byte-for-byte:
lock IDs are case-sensitive. Never case-normalize the key or select a nested
house, MAC, or account field. Validate the exact candidate with a read-only
status call before atomically replacing the protected config, without printing
the identifier.

`august-event-adapter.py` has no mutation entry point. It is disabled unless
`HOME_EVENTS_AUGUST_ENABLED=1`, baselines the first good observation silently,
and then publishes only lock, door, battery-threshold, unavailable, and
recovery transitions. Normal polling is five minutes with up to 30 seconds of
jitter in either direction. Failures back off through
1, 2, 5, 10, and 15 minutes. Relay transport failures remain visible in the
adapter log but produce an unavailable transition only after at least three
failures spanning 30 minutes. This absorbs the observed routine 14- to
23-minute Crosstown transport gaps. Remote-command, missing, oversized,
malformed, and contract-invalid failures retain the stricter threshold of
three consecutive failures or ten minutes. The existing manual lock and
one-use unlock approval paths are unchanged and still require known,
unambiguous physical state. An `unknown` observation is checkpointed silently;
a lock or door transition is emitted only when the immediately previous and
current values are both known and different.

The protected adapter state uses schema v2 to retain cumulative successful and
failed poll counts plus the latest and maximum gap between successful
observations. A v1 state migrates in memory without inventing historical poll
counts; the next atomic checkpoint writes v2. This makes a quiet period
auditable without publishing heartbeat events or retaining provider data.

The observe boundary discards remote stderr, caps stdout before validation,
and reports only allowlisted stages for relay transport, remote-command,
missing, oversized, malformed, or contract-invalid output. The adapter and bus
independently enforce that closed set; provider messages and arbitrary reason
codes cannot enter status or normalized events. The bus additionally accepts
the small legacy stage set during reader-first deployment or rollback, while
the current adapter rewrites those codes to the new taxonomy.

### Nest

`nest-home-event-bridge.py` is a separate downstream reader of the Nest
listener's committed SQLite outbox. It is disabled unless
`HOME_EVENTS_NEST_ENABLED=1`, so a home-event outage can never delay Google
Pub/Sub acknowledgement or the Cabin reviewer. On first enable it stores the
current maximum outbox row and publishes nothing; only later committed rows
are eligible. The cursor advances only after `home-eventctl enqueue --source
nest` has durably accepted each normalized event.

Known exact camera bindings map to the safe aliases `kitchen`, `living_room`,
and `living_room_wired`. Person and motion rows become
`camera.person_detected` and `camera.motion_detected` with the source
classification and source/observation times. The bridge never opens the
camera, invokes vision, or copies an image, model summary, message, raw SDM
identifier, or resource name. Database replacement or rewind fails closed
instead of silently rebasing an existing cursor. Cursor version 2 uses the
database inode plus its APFS creation time as the persistent identity; the
mount-specific device number is refreshed rather than treated as stable across
a reboot. A legacy cursor is upgraded without advancing it only when the inode
matches, the database predates the cursor, and the schema and outbox watermark
remain continuous.

### Ordered Cabin entry verification

`cabin-entry-verifier.py` registers the dedicated
`cabin_entry_verifier` consumer only during attended activation. Registration
does not backfill existing events, so old Ring history cannot schedule a
capture. Every future bus event is acknowledged after filtering; only fresh
source-time Cabin Ring person/motion records from the exact `driveway` and
`front_door` aliases participate.

A driveway record opens a five-minute candidate window but performs no camera
work. A later front-door record must be newer than that driveway record and
inside the window. Front-door-only, driveway-only, reversed, stale, backfilled,
cross-site, and unknown-alias records are inert. A complete sequence is
coalesced for two minutes and schedules exact `Kitchen / Cabin` live stills
30 and 60 seconds after the front-door source timestamp.

Normal sequences require the strict canonical presence gate to say the Cabin
was confirmed vacant when the front-door record completed the sequence. There
is deliberately no later presence veto: the arriving resident may join the
Cabin network before the stills, which is the condition the verifier is trying
to confirm. `arm-canary` grants only the next complete sequence a short-lived
vacancy bypass for an attended test; either Ring event alone cannot consume
the bypass.

The verifier saves each still with mode `0600` and sends it with a fixed
prompt to `codex/gpt-6.3-astra` through OpenClaw. It checks the provider and
model on both the response and the image description. It deletes local
stills even when capture, analysis, or delivery fails. Vision returns only
`person_visible` plus `low|medium|high` confidence. Either medium/high positive
produces `person_visible`; two medium/high negatives produce
`no_person_visible`; every partial, failed, or low-confidence pair is
`uncertain`. Only `person_visible` reserves and attempts one fixed text
notification. A crash after that reservation becomes `unknown` and is never
retried, preventing a duplicate.

## Attended rollout

The bus core, correlator, skill, adapters, bridge, and LaunchAgents are
installed at schema v8. The Dylan-only Stage 4 canary entered
`limited_delivery` at `2026-08-05T15:42:14Z`; the tracked delivery policy is
active for both residences with exact Ring-plus-Nest camera evidence enabled.
Cabin uses Ring `driveway`/`front_door` plus Nest `Kitchen`; Crosstown uses
Ring `front_door` plus Nest `Living Room Wired`. Canonical presence, Nest
metadata, Ring, August, and
Cabin plus Crosstown local-presence enrichment are enabled in the installed
runtime; the tracked producer defaults remain off. Both sites completed silent
baselines, duplicate-scan no-ops, and organic departure/return evidence.
The Nest listener schema-v3 migration and bridge baseline are complete. The
bridge retains exact schema-v2 compatibility because schema v3 did not change
its outbox contract. A
fresh or rebuilt installation must first:

1. Confirm the target is the Mac Mini user `dbochman` with
   `HOME=/Users/dbochman`.
2. Deploy the bus scripts, source adapters and bridge, skill, and any tracked
   LaunchAgents through the normal dotfiles flow.
3. Back up the protected home-event database, run `home-eventctl init` to apply the
   attended current-schema migration, then verify every runtime directory is `0700`
   and every runtime regular file is `0600`.
4. Install the exact protected delivery policy while mode remains `shadow`.
   Its tracked rollout scope is Dylan only, both sites, three high-confidence
   activity classes, fifteen-minute arrival grace, one-hour cooldown, five-minute
   reservation TTL, 30-minute unresolved-access threshold, and exact Cabin
   Ring `driveway`/`front_door` plus Nest `Kitchen` and Crosstown Ring
   `front_door` plus Nest `Living Room Wired` evidence.
5. Run `home-eventctl check-config`, compilation/tests, and `plutil -lint` for
   each installed plist.

Rollout status and remaining work:

5. Cabin [attended enrollment](plans/cabin-starlink-presence-enrollment.md)
   completed July 23. Schema v2 uses exact controller and mesh bindings; the
   operator accepted two clean scheduled ticks plus 12/12 live observations
   and the full test suite, explicitly waived the remaining two ticks, and
   approved the exact installed scanner hash. Protected jobs are restored.
6. Ring and August were promoted concurrently on July 23 under explicit
   operator approval. The August binding and sanitized observe contract were
   verified without printing the provider identifier, its first poll
   baselined with zero events, its next unattended poll completed cleanly, and
   Ring restarted with its legacy listener healthy. Bus backlog, dead letters,
   and outbound attempt count remained zero.
7. Verify one true post-enrollment presence transition is normalized once,
   then correlate a later organic or attended Nest person event against the
   corrected canonical state without changing listener or reviewer behavior.
8. Stage 2 closed August 5. Crosstown attended ding, transport, and restart
   evidence passed; the operator explicitly waived the remaining Cabin press
   because it would block progress for several days.
9. The attended manual August lock/unlock cycle completed across distinct poll
   boundaries on July 26–27. DoorSense remains `unknown`; attempt door
   open/close evidence only if it begins returning a known state, and never
   invent an event from `unknown`. No automated unlock is authorized.
10. Ring and August completed the concurrent Stage 2 soak and remain
    independently reversible.
11. The Stage 3 delivery foundation and LaunchAgent are installed. Stage 4 was
    explicitly activated at `2026-08-05T15:42:14Z` with the protected policy
    active, runtime mode `limited_delivery`, Dylan as the only route, and
    cameras initially disabled. Exact Nest `Kitchen` and `Living Room Wired`
    evidence was activated separately at `2026-08-05T16:34:03Z`; schema-v3
    policy later added the exact Ring `driveway` and `front_door` views. Follow
    the separate
    [event bus promotion plan](plans/event-bus-promotion-plan.md) for canary
    evidence and stop conditions.
12. The local-presence adapter is enabled for Cabin and Crosstown. Both silent
    baselines, duplicate-scan no-ops, and organic departure/return intervals
    are verified; local shadow enrichment is established at both sites.
13. Throughout every gate, verify `home-eventctl status`, source spool depth,
    SQLite health, shadow decisions, and zero outbound delivery attempts.
14. Schema 7 and policy schema 3 were installed on `2026-08-26`. On
    `2026-08-27`, both Whisker observers completed their future-only baseline
    and both exact feeder targets were activated by explicit operator choice.
    This bypassed the planned single-site canary; treat the first organic
    transfer as the live suspend/maintain/resume proof and follow the stop
    conditions in
    [the cat feeder plan](plans/cat-feeder-vacancy-automation.md).
15. Schema 8 was installed on `2026-08-29` after the first Crosstown-vacant
    transfer stopped before mutation because the Cabin destination schedule
    was manually disabled. The migration preserved that outcome and permits
    only a newer settled Cabin litter event to retry after the destination is
    corrected; command-attempted and uncertain outcomes remain non-retryable.

Routine pulls preserve the installed `HOME_EVENTS_NEST_ENABLED` and
`HOME_EVENTS_AUGUST_ENABLED` values and both installed local-presence site
flags, vacancy site flags, and Whisker site flags rather than reverting them to
source defaults.
Presence LaunchAgent refreshes also preserve each installed
`HOME_EVENTS_PRESENCE_ENABLED` value, including disabled and unloaded jobs.
The source default remains disabled for new installations.

November 17, 2026 attended repair: both installed presence publisher flags were
restored to `1`; fresh canonical and producer timestamps/hashes matched after
the affected jobs refreshed. The owner-requested Cabin schedule pause was
verified against an enabled Crosstown schedule, then adopted through the audited
return-to-automation command after the normal vacancy-cycle reconciliation.
The original November 11 failed attempt remains unchanged. Cat Care and the
scheduled worker subsequently reported Cabin managed/paused, Crosstown enabled,
and no feeder attention. Future physical relocation remains an organic check.

Routine dotfiles pulls may update a service only after its plist is already
installed. They must not create runtime secrets, initialize the database,
bootstrap a new LaunchAgent, enable a producer, or leave shadow mode.
They also compare each protected production schema with the tracked source:
on a mismatch, the prior compatible Nest listener/home-event binaries and
loaded jobs are preserved until the attended migration has completed.

This subsystem is local automation and does **not** require an OpenClaw gateway
restart. Restart or kickstart only the affected producer/ingester job during an
attended rollout.

## October 20 camera and arrival-latency review

An explicitly approved, non-publishing Crosstown diagnostic captured Ring
`front_door` in 6.7 seconds and Nest `Living Room Wired` in 9.9 seconds.
The production analysis path passed in 20.9 and 19.8 seconds respectively;
both ephemeral images were deleted immediately. A synthetic-image check also
passed. This confirmed availability during that diagnostic. The cause of the October 19 failures remained unknown.
No historical camera result or health field was rewritten; scheduled recovery
remains to be observed. Mixed-error diagnostics now preserve provider/stage.

Presence schedules changed from 15 minutes to 2 minutes at Crosstown and
5 minutes at Cabin. The existing 60-second receiver fallback remains intact.
The climate UI polls cached presence every minute without rebuilding charts.
The approved scanner hashes, protected identities, installed publication flag,
sticky assignments, and vacancy/action policies were preserved.

The historical review found an uncertain September 16 Crosstown
`daily_automations` attempt (`automation_binding_missing`). That target is no
longer in the active action policy; no pending action or owned Hue suspension
remains. Its outcome must remain unknown, not be replayed or reclassified from
present-day state. The initial access-attention check found three unreviewed cumulative
expiries; only two detailed expired incidents remain in retained history
(October 4 and October 15). Later lock events do not prove what happened in the
older gaps. At Dylan's subsequent explicit request, the three pending access
expiries were marked reviewed on October 20; all incidents and outcomes were
preserved, no lock command was issued, and attention became zero.

A separate feeder warning surfaced during review: the Cabin managed
pause reported `vacancy_cycle_mismatch`, while a newer reservation reported
`already_satisfied_manual`. A regression reproduced loss of correct ownership
classification after a new vacancy cycle. The reconciliation fix preserves the
original owned pause and validates both current feeder states; it neither adopts
a manual pause nor rewrites the original cycle or historical reservation.
Readback before deployment confirmed Cabin paused and Crosstown enabled with two
active meals. Future-return, manual-pause, re-enabled-origin, unavailable-
destination, and uncertain-attempt cases remain covered by tests.
The scheduled worker reconciled successfully at `2026-10-20T14:40:12Z` with
zero device changes and no deferred work. Readback confirmed both schedules
unchanged, the original ownership cycle preserved, and feeder attention cleared.
The previous reservation remains historical, including its original
`already_satisfied_manual` outcome. All 208 event-bus tests and 19 climate
dashboard tests passed.

Acceptance checks:

```bash
python3 -W ignore::ResourceWarning -m unittest discover -s openclaw/tests -p 'test_home_event_*.py'
python3 -m unittest discover -s openclaw/tests -p 'test_nest_dashboard.py'
python3 -m py_compile openclaw/bin/home-event-camera.py openclaw/bin/home_event_action.py openclaw/bin/nest-dashboard.py
plutil -lint openclaw/launchagents/com.openclaw.presence-cabin.plist openclaw/launchagents/com.openclaw.presence-crosstown.plist
```

Runtime verification included installed/source hash agreement, both loaded scan
intervals, subsequent scheduled scan receipt and canonical evaluation, the served
dashboard refresh code, zero consumer backlog, and the feeder worker's normal
readback-only reconciliation. An actual future arrival and a policy-eligible
scheduled camera evaluation remain organic follow-ups; no event or relocation
was fabricated to force either check.

Scoped source/plist rollback on the Mini:
`~/Backups/home-events-arrival-20261020.iZaa66/`.
Crosstown plist rollback on the MacBook Pro:
`~/.openclaw/presence-cadence-rollback-20261020.TjHlnU/`.

## Rollback and recovery

Disable consumers first, then stop August, Nest, Ring publishing, and presence
publishing independently. Preserve the database, spools, pending source
batches, and checkpoints for diagnosis. Do not delete runtime state or rotate
the dedupe key during rollback.

Stopping the bus does not stop Ring ingress or walk monitoring, canonical presence,
vacancy actions, the Nest listener or Cabin reviewer, camera on-demand access,
or the existing August CLI. If `check-config` reports insecure permissions, an
unknown schema, integrity failure, or unexpected presence recovery state,
leave the affected producer disabled and repair it in an attended session
rather than recreating or guessing state.

After repairing a deterministic consumer fault, an operator may requeue only
the reviewed exact delivery with `home-eventctl retry-consumer-dead-letter
--consumer <name> --delivery-id <id>`. The original attempt count remains in
the journal; successful processing clears a matching sticky correlation fault
only when no durable dead letter remains. The command never bulk-replays work.
