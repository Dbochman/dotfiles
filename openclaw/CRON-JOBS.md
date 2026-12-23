# OpenClaw Cron Jobs

Reference for the canonical cron definitions in this repository and the live
SQLite-backed scheduler on the Mac Mini.

Julia's sleep input comes from the existing 06:50 LaunchAgent, not another
cron/model call. It reads `~/.openclaw/8sleep-snapshots/julia.json`, validates
private permissions, owner, wake-up date, and capture time, and reports missing
data or collector failure explicitly. The collector uses the user-scoped
Eight Sleep endpoint regardless of which Pod was used; no location routing
or thermal controls change. Legacy `/tmp` snapshots are no longer produced.

**Flower Watch hold (October 12):** `plant-watch-julia-blooms-2026` remains
disabled in source and live state. The original `plant-bloom-watch` skill and
`scripts/bloom_state.py` were recovered from the manifest-verified October 11
Phase B backup into tracked `skills/plant-bloom-watch/`. Its helper now resolves
under `~/.openclaw/skills/`, not the removed workspace copy. Existing protected
state already has both flower groups alerted: this watch is complete. Preserve
those flags; restoration is not permission to reset them or restart alerts.
A new season/watch requires an approved policy and reviewed activation.

Both morning triage jobs classify already-captured Gmail `batchModify` output
with `bin/gmail-batch-modify-result.py`. Exit zero with an empty response or
`{}` is accepted, but success counters and dependent cleanup still require
exact-ID label readback. Unexpected output, failed exit, and timeout remain
unconfirmed; never replay a mutation to recover its response. This exception
does not apply to reads or draft creation. October 12 repair does not replay
that morning's skipped cleanup or replace its failed publication history.

December 14 diagnostics repair: the classifier emits only fixed failure reasons
and validated HTTP status codes. Both triage prompts retain those fields in
handoff errors, distinguishing `insufficient_scopes` from expired authentication
and unknown command failures without exposing API text. Dylan's December 10
write returned HTTP 403 insufficient scopes; December 14's empty-target probe
reproduced that result even with a fresh account token cache. Read access still
worked. Restoring the missing `gmail.modify` grant requires attended, explicitly
account-scoped Google consent; scheduled jobs must never change authentication.
The old partial handoffs remain immutable and are not repaired retroactively.
Attended reauthorization subsequently restored Dylan's `gmail.modify` grant.
Consent ran in the browser on `dylans-mac` through a temporary SSH callback
tunnel, with credentials retained on the Mini. A live batchModify reapplied an
already-present label; the response was accepted and exact-message readback
confirmed unchanged labels. The callback tunnel and login process were closed.

## Editing & reading jobs

### State lives in SQLite now

OpenClaw 2026.6 migrated executable cron state and run history to SQLite:

| Layer | Location | Updated by |
|-------|----------|------------|
| **1. Repo (canonical intent)** | `~/dotfiles/openclaw/cron/jobs.json` | git commits |
| **2. Live definitions and runtime** | `~/.openclaw/state/openclaw.sqlite`, table `cron_jobs` | Gateway cron API, including changes requested by the deployer |
| **3. Gateway scheduler** | in-memory timers loaded from `cron_jobs` | gateway process |
| **4. Run history / one-shot tombstones** | Terminal `task_runs` records with `detail_json.kind = "cron-run"` on the Mini. The compatibility reader exposes `cron_run_logs` for older queries. | Gateway after each run |

OpenClaw `2026.8.35` removes the denormalized scheduling columns from
`cron_jobs`; read their values from `state_json` and `job_json`. The shared
`bin/openclaw_cron_sqlite.py` reader supplies connection-local temporary views
for our existing read queries on either schema. It opens durable state
read-only, retains exact store/job scoping, and never creates persistent
compatibility tables. Triage publication still requires a matching active task;
only terminal, explicitly classified cron history can verify a finished handoff.
Deploy this helper alongside the triage, usage, and weekly-report readers.

Files named `~/.openclaw/cron/jobs.json.migrated`, `jobs.json.bak*`, and
`runs/*.jsonl.migrated` are historical migration artifacts. They are not
executable scheduler state and must not be copied back into place as a recovery
shortcut.

The repository remains the durable definition record, but SQLite changes how
deployment works. `sync-cron-jobs.sh deploy` filters completed
`deleteAfterRun` jobs using the version-aware history reader and reconciles
changed existing definitions through the live gateway. SQLite-backed deployments
neither stage a legacy JSON bridge nor run `openclaw doctor`; maintenance needs
exclusive state ownership and is reserved for attended migrations. Only legacy
installations without SQLite write the JSON store. Ordinary extra jobs still
fail exact parity. On SQLite, register new jobs through `openclaw cron add`
or the Gateway `cron.add` API. Record the returned ID in the canonical
definition and any handoff consumers. For a staged rollout, create disabled,
validate the paired code/definition, then enable through the Gateway. Do not
invent a new ID and depend on the legacy JSON migration to activate it.
Deployment rejects unregistered IDs before staging or updating any definition.
Only drifted fields are patched, so payload
or delivery edits preserve runtime state and retry backoff while schedule or
enabled edits recalculate `nextRunAtMs`. The daily deployment runs at 6 AM; a
manual `dotfiles-pull.command` deploys immediately. Deployment returns nonzero
when protected identities are unavailable or gateway reconciliation fails; a
caller must never report those cases as a successful rollout. It also reads
SQLite and the active Gateway back after reconciliation and requires both live
ID sets to match the deployable canonical set plus preserved system-owned jobs exactly, then verifies every
canonical field. Missing, extra, or field-drifted jobs therefore fail the
deployment instead of letting a successful-but-no-op RPC mask stale work. The
script reports extra IDs but does not silently remove them; inspect an unknown
job before removing it through the cron API and the canonical file.

OpenClaw 2026.12.18 retires the system skill-collection review and converts
the main heartbeat into the editable `heartbeat-main` job. Keep its existing ID,
12-hour interval, idle-only execution, main session, and owner delivery in
`cron/jobs.json`. The automation scratch checklist lives in SQLite. Doctor
imports the old `HEARTBEAT.md` once, so the deployer no longer copies it.
The tracked file remains a migration reference. Empty scratch skips the run.

After the [December 23 reconciliation](plans/openclaw-upgrade-2026-12-23.md#migration-and-scheduler-changes),
the Mini had 14 tracked definitions and one system-owned memory promotion job.
Thirteen were enabled. The reader still recognizes legacy heartbeat and skill
review declarations on older stores. Verify the ownership contract before
classifying a job as system-owned. Investigate unexpected IDs before removal.

As of the October 9 native-runtime rollout, Astra's provider entry intentionally
omits `compat.supportsUsageInStreaming`: on `2026.8.35` that authored transport
override routes turns through OpenClaw rather than native Codex. A temporary,
no-delivery cron canary verified native Astra's tool bridge with a bounded
`read,exec` allowlist and a generated local fixture; the job was removed after
completion. Existing job definitions and restrictions were not changed. This
does not replace verification of the next organic triage/briefing handoff.

The pull wrapper records cron-sync output and the actual failure exit code
before stopping. A successful Git pull is not proof that jobs were deployed.

### CLI commands

> - **Edit:** `openclaw cron edit <id> ...` — updates gateway memory and SQLite immediately; mirror the change in repo `jobs.json`.
> - **Read:** `openclaw cron list --all --json` — authoritative for the current scheduler cycle.
> - **Add / disable / enable / remove:** `openclaw cron add|disable|enable|rm` — also make the corresponding repo change.
> - **Deploy canonical definitions:** `~/dotfiles/openclaw/sync-cron-jobs.sh deploy` — jobs only; it does not deploy restaurant scopes.
> - **Snapshot live definitions:** `~/dotfiles/openclaw/sync-cron-jobs.sh save` — copies the current executable definition set with runtime state stripped and protected identities redacted, so already-consumed one-shots are normally absent. Always review the resulting diff; live drift is not automatically canonical intent.

### Every change still has two durable planes

The old pre-2026.6 ~60-second JSON persistence gap no longer applies: cron API
mutations synchronously persist to SQLite. A CLI-only change is nevertheless
incomplete because the repository would still describe different intent and
could restore it during later recovery or re-creation.

Make every cron-job change in both places:

```bash
# 1. Apply through the gateway so validation, SQLite, and the live timer agree.
openclaw cron edit <job-id> --message "..."

# 2. Mirror the same change into the canonical repo and push.
$EDITOR ~/dotfiles/openclaw/cron/jobs.json
cd ~/dotfiles && git add openclaw/cron/jobs.json && git commit && git push
```

For schedule edits, always pass the schedule through `openclaw cron edit` even
when the repo already contains the desired value. This forces the gateway to
recompute `nextRunAtMs`; `sync-cron-jobs.sh deploy` now performs the same repair
when it detects schedule-identity or one-shot timestamp drift.

Verify all three views before considering a change complete:

```bash
# Gateway / in-memory view
openclaw cron list --all --json | jq '.jobs[] | select(.id == "<job-id>")'

# Persisted SQLite view (read-only)
sqlite3 -readonly ~/.openclaw/state/openclaw.sqlite \
  "SELECT job_json, state_json, json_extract(state_json, '$.nextRunAtMs') FROM cron_jobs WHERE job_id = '<job-id>';"

# Canonical repo view
grep -A2 '<job-id>' ~/dotfiles/openclaw/cron/jobs.json | head
```

### Removing jobs (ghost-job pitfalls)

A job can keep firing even after you think you've deleted it. The
canonical removal procedure:

```bash
# 1. Remove from gateway state
openclaw cron rm <job-id>

# 2. Remove from repo jobs.json so a later deployment cannot restore it
$EDITOR ~/dotfiles/openclaw/cron/jobs.json   # delete the entry
cd ~/dotfiles && git add openclaw/cron/jobs.json && git commit && git push

# 3. Deploy now, or wait for the daily 6 AM deployment.
~/dotfiles/openclaw/sync-cron-jobs.sh deploy

# 4. Verify absent from all executable layers
openclaw cron list --all --json | grep <job-id>       # → empty
sqlite3 -readonly ~/.openclaw/state/openclaw.sqlite \
  "SELECT job_id FROM cron_jobs WHERE job_id = '<job-id>';"  # → empty
grep <job-id> ~/dotfiles/openclaw/cron/jobs.json      # → empty

# Keep cron_run_logs rows as audit history and completed-run tombstones.
```

Run history is not executable state; do not delete it to remove a job. If a job
is absent from `cron_jobs` but still appears armed in the current process,
restart the gateway so it reloads SQLite, then verify again:

```bash
launchctl kickstart -k gui/$(id -u)/ai.openclaw.gateway
openclaw cron list --all --json | grep <job-id>        # → empty
```

Do not edit `openclaw.sqlite` directly. Diagnose any persistence anomaly with
read-only queries, preserve the database and logs, and use the supported cron
API for repair.

## Avoiding double delivery

Pick **one** delivery path per job, not both:

- Cron-managed: set `delivery: { mode: "announce", channel: ..., to: ... }` and **do not** instruct the agent to send the message itself. The cron subsystem sends the agent's summary and applies a stale-delivery guard so very-late retries are dropped.
- Agent-managed: set `delivery.mode: "none"` (cron does not deliver) and instruct the agent to send via the `message` tool. Good when the agent should compose a custom-formatted message; the prompt still needs an idempotency check because an agent retry can send or act again.

If both fire, the recipient gets two messages per run, and a delivery-channel
failure during the agent's send can produce `status:error` even if the cron
announce succeeds. That can retry the whole task, including side effects. See
the historical 2026-05-01 `datenight-may-mediterranean` incident below.

## Safe one-shots with side effects

Any one-shot (`deleteAfterRun: true`) whose agent makes external bookings,
purchases, or other irreversible side effects MUST follow all four of these
or it can run multiple times and create duplicates:

The canonical date-night, double-date, and quarterly-dinner jobs are a
deliberate exception to exact-venue confirmation: their enabled definitions
and tracked restaurant-booking scopes are standing user authorization to
choose and book one surprise restaurant within the cuisine, location, date,
time, party-size, and fee-policy constraints. The uncertainty is part of the
experience. No durable exact-restaurant or exact-platform approval is
required. Do not disable these jobs or convert them to proposal-only work
merely because the venue is unknown. This does not waive dual-provider
idempotency, cache-only credentials, the one-total-mutation limit,
no-unattended-cancellation, `delivery.mode: none`, `deleteAfterRun`, or
successful-run tombstone requirements below.

1. **`delivery.mode: "none"`** (set via `--no-deliver`). With `announce`,
   a delivery-channel failure (service stall, network blip) flips the run to
   `status:error` even when the agent's task succeeded — the cron subsystem
   then retries, and each retry spawns a fresh agent session that re-does
   the side effect. Use `none` and have the agent self-deliver via the
   `message` tool inside the prompt; cron will record the run as `ok`
   based on agent return alone, and `deleteAfterRun` consumes the job.

2. **Idempotency check at the top of the prompt.** Even with delivery
   disabled, a worker crash, gateway restart, or manual re-run could
   re-fire the agent. Canonical restaurant one-shots must use the
   deployed `restaurant-book` scope as the sole reservation-account check,
   search, ranking, and booking path. The coordinator reads both Resy and
   OpenTable before search and again at the mutation boundary; the prompt
   must not reproduce provider-specific commands. Calendar-bearing jobs do
   their calendar precheck first, then invoke the coordinator only when clear.
   Clear means the Calendar read succeeded, covered the complete interval,
   and every returned record was parseable. An unavailable, incomplete,
   malformed, or otherwise inconclusive Calendar read stops the run before
   the coordinator:

   ```
   IDEMPOTENCY CHECK FIRST: The deployed scope treats any active booking
   in the scope's idempotency window on either Resy or OpenTable as already
   booked. Do not pivot around it.

   Run `~/.openclaw/bin/restaurant-book run --job-id <canonical-job-id>`
   exactly once. Across both providers, at most one total reservation
   mutation is allowed. After an attempted or possibly attempted mutation,
   or any ambiguous/unknown outcome, do not retry or fall back to another
   provider, restaurant, date, or time.
   ```

   **Critical scope rule**: date nights use any active reservation in the
   target month, regardless of date, time, restaurant, or party size. Double
   dates and quarterly group dinners use their tracked party-of-four windows.
   The idempotency window must contain every candidate date. A stopped,
   blocked, `already_reserved`, `manual_review_required`, or ambiguous result
   is final for that run; the agent reports it and performs no alternate
   reservation action.

3. **`deleteAfterRun: true`** (set via `--delete-after-run`). After the
   first successful return, OpenClaw removes the live definition and keeps
   append-only run history.

4. **Keep the successful run record as a deployment tombstone, then clean
   the repo definition up.** `sync-cron-jobs.sh deploy` checks the run history
   for an `ok` record at or after the one-shot's scheduled time. When found,
   it refuses to copy that completed repo definition back into the live file.
   This makes repeated daily or manual deployments safe. After verifying the
   side effect, remove the stale definition from the repo for clarity. For a
   canonical restaurant job, remove the same ID from the paired scope registry
   in the same commit so the completed standing authorization is no longer
   callable:

   ```bash
   # Live state (normally already absent after deleteAfterRun)
   openclaw cron rm <job-id>

   # Repo source of truth
   $EDITOR ~/dotfiles/openclaw/cron/jobs.json   # delete the entry
   # Restaurant jobs only: delete the same ID from this file too
   $EDITOR ~/dotfiles/openclaw/cron/restaurant-booking-scopes.json
   cd ~/dotfiles && git add openclaw/cron/jobs.json openclaw/cron/restaurant-booking-scopes.json
   git commit -m "..." && git push

   # Restaurant job/scope changes require the full deployment, not cron-only sync
   ~/dotfiles/openclaw/bin/dotfiles-pull.command
   ```

   Do not delete the successful `cron_run_logs` row while the definition still
   exists in the repo. Removing that tombstone makes the next deployment
   eligible to restore the one-shot. Keep protected booking-attempt and receipt
   state as investigation/idempotency evidence; removing the job and scope does
   not authorize deleting that state.

## Historical incident record (legacy JSON / BlueBubbles era)

The incidents below describe the storage and delivery stack that existed when
they happened. References to `jobs.json`, run JSONL files, the old sync gap, and
BlueBubbles are intentionally retained as history; they are not current
operating instructions.

### 2026-05-02 datenight-may La Morra ghost-booking
After the morning ghost re-fire (below) was cleaned up via `cron rm` +
runs file delete at 07:57 ET, two more runs fired the same day at
08:46 and 09:10 ET because the canonical removal had skipped the
**repo** step — the repo's `~/dotfiles/openclaw/cron/jobs.json` still
contained the May job, and `dotfiles-pull` ran at 08:25 ET via
launchd, calling `sync-cron-jobs`, which re-deployed the repo's
config back over the live file. The gateway re-loaded the May job
with its old schedule (`at: 2026-05-01T12:00:00Z`) which the cron
loop reads as "fire ASAP".

The 08:46 ET run found an existing May 8 booking (Thistle & Leek),
got a 412 from Resy, and reported `BOOKING FAILED — Existing
reservation conflict` (no booking created — Resy's own collision
guard saved us). The 09:10 ET run reasoned around the conflict
instead: "Dylan already has Thistle & Leek on May 8 and Olivia's
Bistro on May 16. Let me try Friday May 15 for La Morra." The
"try around May 8-16" wording in the original (un-migrated) prompt
gave the agent license to pick *any* Friday, and the prompt had no
idempotency stop because May was supposed to be deleted before the
Jun-Dec migration. So La Morra got booked on May 15.

Two compounding root causes:

1. **Removal didn't propagate to the repo.** The CRON-JOBS.md "canonical
   removal" recipe at the time only listed `cron rm` + runs file delete.
   It missed the repo. Updated above to include the repo edit + commit
   as step 3 of the 4-layer removal procedure.

2. **Idempotency check was missing AND would have been too narrow even
   if present.** The May job was never migrated (it was being deleted),
   so the original prompt — "try around May 8-16" with no stop condition —
   ran instead. Even the migrated form ("Friday 7 PM in May") would have
   been too narrow if combined with a multi-day search window: it would
   match May 8's Thistle & Leek but not prevent booking another Friday.
   Updated the idempotency template above to require "any booking in
   <month>", matching the agent's own search window.

### 2026-05-02 datenight-may ghost re-fire
The `datenight-may-mediterranean` job was consumed (`enabled: false`,
`deleteAfterRun: true`) after the 2026-05-01 incident — but the job
entry stayed in `jobs.json` and the runs/ jsonl file was never deleted.
At 2026-05-02 06:00 ET the gateway re-fired the "consumed" job from
the persisted `nextRunAtMs`. The agent's idempotency check correctly
identified the existing Thistle & Leek booking and did NOT double-book,
but it self-delivered another "May Date Night booked!" message to the
group chat, and the cron-layer announce delivery failed (`status:error`
recorded in runs/). Fixed by `cron rm` + deleting the runs/ file, plus
re-applying the `--no-deliver` migration to Jun-Dec (which a prior
gateway restart had wiped per the sync-gap pitfall above). Lesson: the
"Safe one-shots" pattern needs an explicit cleanup step (4) after the
run lands — `deleteAfterRun` only disables.

### 2026-05-01 datenight-may incident
The `datenight-may-mediterranean` job ran 8 times that morning between
08:04 and 12:21 UTC. Each delivery failed (BB watchdog had been silently
broken since the last `node@22` upgrade — `/opt/homebrew/bin/node`
hardcode), the cron retried, and each retry's fresh agent session booked
a different restaurant. Resy ended up holding 2 actual reservations
(May 8 and May 16) plus 3 attempted bookings that hit 412 conflicts
against the earlier ones. Fixed by switching all 7 remaining datenight
jobs (Jun-Dec) to `delivery.mode: "none"` + idempotency-check prompts.

### 2026-06-21 quarterly-dinner repo resurrection

`qd-booking-2026-07-june15` completed on June 15, but remained enabled in
the repo after `deleteAfterRun` removed it from the live file. Each daily or
manual `dotfiles-pull` copied it back, producing nine total executions and two
real July reservations. The duplicate Iru reservation and calendar event were
cancelled on June 21; Washington Square Tavern on July 10 remains.

The durable fix is in `sync-cron-jobs.sh deploy`: a successful run at or after
an `at` job's scheduled timestamp is a tombstone, so completed one-shots are
not redeployed. All remaining booking one-shots also use `delivery.mode: none`
and perform reservation plus calendar idempotency checks before acting.

## Non-Cron Scheduled Downloads

Deterministic download jobs that need no model turn remain calendar
LaunchAgents rather than SQLite-backed OpenClaw cron jobs. Their canonical
definitions and installation guidance live in [LAUNCHAGENTS.md](LAUNCHAGENTS.md).

| Label | Schedule | Program | Description |
|-------|----------|---------|-------------|
| `ai.openclaw.icloud-shared-album-ingest` | Daily 9:15 AM local | `icloud-shared-album-ingest.py` | Polls configured public iCloud Shared Albums, downloads only unseen assets to local inboxes, records per-inbox GUID state, and exits without events or notifications. See [ICLOUD-SHARED-ALBUM-INGEST.md](ICLOUD-SHARED-ALBUM-INGEST.md). |

## Model-assisted local catalog jobs

These remain LaunchAgents rather than OpenClaw cron turns because a bounded
local wrapper owns reconciliation, strict output validation, retries, and
private state. Only the image-description substep invokes a configured model.

| Label | Schedule | Program | Description |
|-------|----------|---------|-------------|
| `ai.openclaw.cabin-photo-catalog` | Daily 10:15 AM local | `cabin-photo-catalog.py` | Reconciles the Cabin Shared Album after download, inherits decisive human-curated matches, quarantines ambiguity, tags up to 50 new post-cutoff derivatives, and records content-free delta, duration, health, and backlog status for the private magazine producer catalog. See [CABIN-PHOTO-CATALOG.md](CABIN-PHOTO-CATALOG.md). |

## Recurring Jobs

| ID | Schedule | Payload | Delivery | Description |
|----|----------|---------|----------|-------------|
| `gws-julia-morning-triage-0001` | Daily 6:45 AM ET | `agentTurn` | `none` | Silent, fully paginated Gmail triage: labels, thread-aware reply drafts, read-state cleanup, archiving, and conservative spam trashing |
| `gws-julia-morning-briefing-0001` | Daily 7 AM ET | `agentTurn` | announce to Julia via iMessage | Read-only, high-signal briefing from the deterministic `julia-morning-briefing-data.py` collector |
| `b7119197-b8e5-4f7d-9af2-edd268637cc8` | Daily 7:40 AM ET | `agentTurn` | `none` | Dylan Morning Gmail Triage: automatic cleanup, verified handoff, and bounded read-only Action/Urgent review |
| `gws-dylan-morning-briefing-0001` | Daily 8 AM ET | `agentTurn` | announce to Dylan via iMessage | Read-only seven-day Calendar, confirmed triage attention, action reminders, post-triage arrivals, and bounded recent-inbox summary |
| `weekly-report-0001` | Sundays 3 PM ET | `agentTurn` | announce to Dylan via iMessage | Runs `openclaw-weekly-report.py`, then announces its deterministic activity and live-health report |
| `financial-scrape-0001` | Sundays 4:05 AM ET | exact-argv `command` | `none`; nonzero/timeout/output-bound failures trigger the six-hour-cooldown job failure alert, while detailed nonhealthy results attempt a durable alert-outbox handoff | Invokes only the deterministic cache-only `openclaw/bin/weekly-financial-scrape.py` helper without a model turn. It requires the repo's exact contract-v2 version and seven-source manifest before credentials/browser/data, pins every merge to `--wrapper-contract 2`, permits bounded browser recovery, validates one allowlisted status marker per successful scraper, and uses one run ID for every scraper/import. BoA retains exact-profile raw CDP and one guarded re-auth only after explicit `not_authenticated`. Production Plaid sync is a separate daily cache-only LaunchAgent. |
| `financial-scrape-alert-delivery-0001` | Every 15 minutes | exact-argv `command` | `none`; nonzero/timeout/output-bound failures trigger a six-hour-cooldown job failure alert | Invokes only `financial-scrape-alert-notifier.py` without a model turn. It drains due protected alerts, retains failed delivery with bounded exponential backoff, and cannot run a scraper, import, browser, or source sync. |

`financial-scrape-0001` owns Redfin refresh through guarded mortgage import commands; no separate property-value command is needed in its prompt. Before any source, profile, or data work, the helper reads the verified, bounded canonical owner-only repository `.env` through one file descriptor and retains only its exact `TESLA_EMAIL` assignment. It then requires both the repository child's sole `financial_scraper_contract.py --version` line `FINANCE_SCRAPER_CONTRACT 2` and its exact compact `--manifest`, validates the optional provider-mode file, and validates the dedicated credential cache. Every normal merge receives `--wrapper-contract 2`; a missing or wrong value is rejected by the scraper before source access. It reads the five finance pairs only from its dedicated owner-only `scraper-credentials.json` cache (never the gateway-exported general cache), builds every child environment from a closed runtime allowlist, disables dotenv loading in Python children, passes `TESLA_EMAIL` only to the Tesla scraper, and injects one selected pair only into a guarded re-authentication child. It never reads `.env-token`, invokes `op`, or receives a service-account token.

Every normal scraper receives one whole-run UUID and every import requires it. A successful scraper must emit exactly one compact `FINANCE_SCRAPER_STATUS` object whose keys are exactly `contract`, `source`, and `path`. Missing, duplicate, malformed, wrong-source, wrong-version, and unknown-path markers skip import and fail the source. Tesla accepts only healthy `direct_api`; Eversource, both National Grid sources, BWSC, and PennyMac accept healthy `direct_http` plus degraded browser paths; BoA accepts healthy `direct_http` plus its degraded browser paths. A validated browser fallback may import, but the helper records `degraded` and exits nonzero. It atomically persists the same safe final contract/run/time/results metadata mode `0600` at `~/.openclaw/financial-dashboard/weekly-scrape-status.json`; no child output, credential, account data, or financial value is included.

Finance browser acquisition, including BoA, uses a bounded 120-second trust wait (180-second parent ceiling). Credential-free probes can use up to 90 seconds within the remaining budget; all certificate/control checks remain mandatory. See [browser trust timing](FINANCIAL-DASHBOARD.md).

The helper includes BoA only on the first Sunday of each month at 04:05 America/New_York; the other six sources remain weekly. Off-week BoA results record `scrape: not_due`, `import: skipped`, and `path: not_observed` without a BoA browser, authentication attempt, import, alert, or freshness claim. Manual `--recover-source boa` bypasses the calendar. When BoA is due, the helper acquires the existing `finance` PinchTab profile with a sanitized environment and leaves it running, always drains the complete child process group before returning from a child attempt, and captures aggregate child stdout/stderr only in memory under a 64 KiB ceiling. Invalid UTF-8 or oversized output is discarded and fails closed before auth recovery or import. The profile preflight never navigates and does not relax the exact `not_authenticated` credential gate; a failed preflight is independently unhealthy even when cookie replay succeeds. After an attended BoA login repair, `weekly-financial-scrape.py --recover-source boa` reruns only BoA and reconciles its result into the protected weekly status. Guarded mortgage imports preserve older months omitted by a partial response and reject malformed/non-finite payment records before SQLite access. It must not become the production Plaid or crypto sync path. `ai.openclaw.finance-refresh` owns the daily 06:15 local source refresh, runs the cache-only Plaid component before crypto, and never invokes `op`. The cron's historical conditional fallback is removed; do not add Plaid or crypto credentials to its environment.

Failed, degraded, interrupted, preflight, internal, and final-status-write outcomes each attempt to create one idempotent alert keyed by the whole-run UUID. Successful handoffs place a pending file under `~/.openclaw/financial-dashboard/weekly-scrape-alerts/`; the directory is owner-only mode `0700` and each strict, bounded, atomic JSON record is mode `0600`. Records contain only status, affected source names, allowlisted phase/path states, bounded retry/delivery state, and safe reasons—never child output, financial values, credentials, cookies, URLs, or message targets. The weekly status records `alert_handoff` as `not_required`, `pending`, `persisted`, or `failed`, so a crash or enqueue failure cannot disappear behind a previously successful status write. A healthy run never attempts an alert handoff.

Both finance jobs are deterministic exact-argv `payload.kind: command` jobs with explicit overall timeout, no-output timeout, and output byte limits. A helper nonzero exit is therefore a real cron error rather than text a model can normalize to `NO_REPLY`; each job has an `after: 1` failure alert with a six-hour cooldown. `delivery.mode: none` keeps ordinary safe JSON out of chat. A nonhealthy weekly run can intentionally produce one generic scheduler failure alert plus one later detailed durable alert; this bounded dual path is the reliability fallback when the outbox handoff itself is damaged.

The separate notifier is the detailed alert delivery path for completed wrapper runs. It resolves only Dylan's validated numeric chat ID from the tightly scoped `OPENCLAW_FINANCE_ALERT_CHAT_ID` environment value or by reading one exact `DYLAN_CHAT_ID=<digits>` assignment from a single verified owner-only secrets-cache file descriptor; it never sources that cache. Fixed `/opt/homebrew/bin/imsg` runs in a new process group with bounded stdout/stderr and timeout cleanup. Alerts transition atomically through `pending`, `inflight`, and `sent`; a sent record is cleanup-only, so an unlink/fsync failure cannot resend it every 15 minutes. Invalid and orphan entries are moved to the owner-only sibling quarantine without blocking valid UUID records, and safe run health is written to `weekly-scrape-alert-notifier-status.json`. Failed sends retain 15-minute-to-six-hour bounded backoff. A crash or ambiguous transport result after external send but before the durable `sent` transition can still produce one later duplicate because `imsg` exposes no idempotency key; the notifier deliberately prefers rare at-least-once delivery to silent loss. `--canary` exercises only target resolution and delivery with a fixed message and cannot invoke financial work. Do not run the canary without an attended notification test.

To check one saved session between runs, use the
[direct provider diagnostics](FINANCIAL-DASHBOARD.md). The manual check
does not run the scheduled job, reset its error count or change its receipt.

### Weekly report data and health contract

`openclaw-weekly-report.py` reads the main agent's canonical
`~/.openclaw/agents/main/agent/openclaw-agent.sqlite` in a read-only transaction.
It counts assistant model responses and tool-call blocks from plain/compressed
`transcript_events` and retained reset/deletion archives, deduplicating event IDs
within each session. Delivery mirrors and synthetic transcript deliveries are
excluded. The installed Homebrew Python 3.14 supplies standard-library Zstandard;
no new package is required. Missing codecs, unsupported cold archives, malformed
records or failed database reads produce **unavailable**, never plausible zeros
or a fallback to stale migrated JSONL copies. Legacy JSONL is used only without
the canonical database, excludes migration/backup/trajectory copies and requires
timestamps establishing coverage for the requested week.

Activity covers the main agent including automation. “Active sessions” counts
transcript session IDs, not people or human conversations. Windows are week to
date through the displayed Eastern time; the preceding comparison uses the same
local weekday/time across DST changes. Cron errors and skipped runs are separate
historical counts; a successful manual recovery does not rewrite failed-run history.

Health checks cover the Mini. A protected, fresh OpenTable success receipt newer
than launchd's old failure suppresses the stale repair warning and displays the
verification time. Newer failures, missing jobs and stale/invalid verification
remain visible. An unavailable CrisisMode scan is not a clean scan; the report
does not infer that all critical services are healthy from these limited probes. CrisisMode
0.10.0 uses the explicit Mini config (DNS/disk plus the gateway/launchd plugins).
The report has no finding-ID exclusions: DNS answer differences remain unverified,
and nonhealthy signals, missing checks, blocked coverage and triage failures stay
visible. Plugin best-effort labels are retained; the raw score is not adjusted.
The scan runs from the config directory with its external AI summary disabled.

November 1 repair: the old JSONL reader missed SQLite activity, yielding zero
model turns/sessions/tools. Live corrected snapshot found 1,509 model turns,
35 sessions and 1,420 tool calls. Two skipped cron runs had been classified as
failures; the one real weekly error was the financial scrape, whose protected
latest status separately showed all seven sources recovered. OpenTable's
07:21 EST successful refresh superseded the October 28 launchd failure.
The report helper was updated in place; schedule, delivery configuration and
gateway were unchanged, and no replacement iMessage was sent.

### Julia morning triage account routing

`gws-julia-morning-triage-0001` uses raw Gmail API resource commands. With
pinned GWS 0.4.4, each shell invocation must export
`GOOGLE_WORKSPACE_CLI_ACCOUNT` for Julia before running those commands; the
raw resource path must not rely on the CLI account flag. During the preflight
auth check, retry once only for the exact transient `Failed to get token`
cache race. Treat a preflight `No credentials provided` response as
non-retryable and return an `auth_error` handoff before any mailbox mutation;
it does not prove that credentials were revoked. GWS 0.4.4's
[raw-command authentication path](https://github.com/googleworkspace/cli/blob/v0.4.4/src/main.rs#L219-L223)
discards the original token-loading error and proceeds unauthenticated, so
the eventual error cannot distinguish bad routing from a transient token
failure. Its token cache also uses a
[shared temporary filename during writes](https://github.com/googleworkspace/cli/blob/v0.4.4/src/fs_util.rs#L44-L55).

Run this job's Gmail CLI calls sequentially, never with a thread pool or
parallel shell/tool calls. The September 24 investigation found successful
account preflight and message reads alongside an authentication failure in an
eight-worker fetch batch; sequential checks, including the failed message,
then passed without reauthentication. A cache race is consistent with this
evidence, but the swallowed underlying error prevents a definitive diagnosis.
Do not upgrade GWS or reset credentials to address this incident.

An authentication failure after successful preflight stops further Gmail
calls and returns `partial`, retaining completed-work counters and attention
rather than falsely reporting zero changes. If the final unread refresh is
unavailable, retain the last verified snapshot adjusted only for confirmed
mutations and record the failed refresh. Never automatically retry mailbox
mutations or ambiguous writes. Other per-message failures retain the existing
leave-unread-and-record-error behavior.

### Julia inbox outcome review (pending scheduled deployment)

The smaller first release preserves the existing unread-mail cleanup and
routine-labeled archival policy. After cleanup verification and the final
unread snapshot, an optional **read-only** review examines Action/Urgent inbox
threads regardless of read state. `bin/julia-inbox-review.py --scope actions`
is the daily path and default scope. It uses sequential GWS read methods only,
explicit Julia account routing, no retries, a 150-second deadline, at most
1000 message IDs and metadata for 20 distinct threads. No bodies or attachments
are fetched. Unknown or truncated inventory counts are null, never zero.
A complete inventory does not imply every thread's content was reviewed.
The job only starts this optional review with 210 seconds remaining, allowing
180 seconds for execution/polling and 30 seconds for handoff validation.

Backlog review is **on demand only**, using `julia-inbox-review.py --scope backlog`
with the existing explicit `JULIA_EMAIL` environment routing. This separate
read-only invocation samples read inbox messages without an OpenClaw primary
label. It is not called by either daily job, does not advance a persistent
cursor, and does not change the mailbox. Keep its output private and out of
Git. A cleanup policy and approval are required before applying recommendations.

Action review proposes concrete next steps, waiting states, possible resolution,
or a request for more context. Read status, age, and a later reply never prove
resolution. It authorizes no new labeling, stars, read-state changes, archiving,
draft creation/deletion, trashing, or sending. Confirmed attention from the
full-message triage retains every sender, subject, reason, deadline, and draft
status; overlapping weaker preview entries are removed instead. Safe reminder
grouping is attached to the retained attention, and changed confirmed details
remain prominent even when the preview metadata did not change.

The schema-version-2 handoff separates primary cleanup `status`/`errors`,
`cleanupVerified`, `unreadSnapshotVerified`, and optional `review.status`/`errors`.
The primary result is finalized before optional review. Review timeout, auth
failure, or insufficient time cannot retroactively invalidate verified cleanup
or a verified unread snapshot. Missing readback evidence still makes cleanup
partial; an unverified snapshot never establishes a new-arrival baseline.
Successful writes alone do not prove cleanup; readbacks must verify the effects.
Review records inbox/unread and Action/Urgent message counts, inventory
completeness and bounded recommendations, not daily backlog fields. Counts
describe sequential snapshots, not an atomic mailbox transaction.
The agent writes a private mode-0600 JSON file in a mode-0700 temporary directory,
runs `julia-morning-briefing-data.py --publish-handoff <file>`, and returns only
the compact publication receipt. This validator checks representation, bounds, and consistency;
it does not independently prove semantic classifications or Gmail effects.

Both owners share `bin/morning-triage.py` for schema validation, latest-run
selection, safe attention precedence, and reminder grouping. Every history read
requires the owner's explicit job ID and cron store key; Julia's handoff or
reminder history must never substitute for Dylan's, or vice versa.

The briefing still emits schema version 1 externally and accepts legacy triage
schema version 1. It rejects a malformed/failed latest same-day run rather than
falling back to an earlier success. New version-2 review fields omit internal
IDs and activity hashes from briefing input. Unchanged action threads are
consolidated only against a valid successful handoff from the previous day;
missing history keeps them visible as new. Urgent/due items remain prominent,
and Monday reminders ask for a disposition on unchanged items at least seven
days old. A proposed resolution is never reported as an applied closure.

Evaluate outcomes over several days before approving broader cleanup: verified
routine removals, unresolved Action/Urgent coverage, reminder usefulness,
incomplete samples, and primary versus optional-review errors. Track backlog
size only in separately requested reviews, not in the daily briefing.
Scheduler success, unread count, and inbox size alone do not establish quality.
No new job, schedule, skill, service restart, or delivery is required.

Pushing to main and the next automatic deployment are approved. Until that
deployment, development stays in the isolated worktree because live helpers
run directly from the production checkout. Deploy the paired prompts and
helpers together; do not rerun mutating triage or resend a briefing as a smoke
test. This rollout also includes Dylan's separate, explicitly approved cleanup
job and briefing integration below.

### Durable triage handoffs and health checks

OpenClaw cron summaries are diagnostic text capped at 2,000 characters plus an
ellipsis, not lossless JSON transport. The October 8 investigation confirmed
truncated handoffs for Julia since September 26 and Dylan since October 2.
Scheduler `ok` did not establish a usable result. Never parse partial JSON,
discard obligations to shrink a result, or substitute an older success.

Each owner's `--publish-handoff <private-file>` validates the complete version-2
payload, binds it to that exact owner's active registered cron job/store/run
and Eastern date, and atomically writes and reads back an immutable file:

`~/.openclaw/morning-triage/<julia|dylan>/<run_at_ms>.json`

Run identity comes from the single active cron task-ledger entry's actual
`started_at`, with its execution ID checked against the job and timestamp.
The persisted job `running_at_ms` is only a reservation guard: it can precede
the actual start and must not be used as the receipt's run timestamp. On
`2026.8.35`, publication also requires the task's exact store binding and one
live `cron_run_receipts` row matching the job and execution start. The task run
ID must match that receipt ID and its optional public request ID; a matching
prefix alone is insufficient. Legacy stores retain their exact legacy ID check.
Missing or ambiguous active ledger entries fail publication closed.

Directories must be owner-only `0700`; files must be regular, single-link,
owner-owned `0600`. Symlinks at these boundaries are rejected. Missing,
disabled, stale, future, completed, or changed active runs cannot publish.
Identical publication during the same active run is idempotent; different data
cannot replace it. These files contain sensitive mailbox metadata: keep them
out of Git, general logs, and dashboard output. This mode makes no mailbox or
other external-source calls.

The Mini's receipt-backed scheduler records active execution in
`cron_run_receipts` and the job's `state_json.runningReceiptId`. It writes
terminal `task_runs` history on completion.
The publisher therefore requires the exact job/store's unique running receipt,
matching receipt ID and start time in the enabled job's running state, no queued
marker, a fresh same-day start, and no completed history for that or a newer run.
It rechecks authority before publication. Any existing active task row must
still match; older schemas without receipt-backed running state retain their
required task-row checks. A receipt that is only queued, stale, mismatched, or
finished cannot authorize publication.

The October12 first overnight cycle exposed this lifecycle mismatch: both
triage agents produced publication failures while scheduler status was `ok`.
The upgrade canary had exercised cron execution, not this handoff publication
path. Receipt-backed regression fixtures now cover both owners without Gmail
calls. The fix does not republish completed runs, change their history, rerun
cleanup, or resend briefings; the next organic handoffs still require validation.

Only the small receipt is returned as the agent's final response:
`handoffReceiptVersion`, `owner`, `jobId`, `storeKey`, `runAtMs`, `date`, and
`sha256`. The reader first selects the latest run, requires scheduler success,
then verifies the receipt bindings, protected file, full-envelope hash, and
payload schema. Prior-day reminders independently resolve their exact receipt.
A newer failed, malformed, missing-file, or still-running run never falls back
to an earlier same-day success. Complete legacy inline JSON remains supported;
truncated history remains unavailable and is not rewritten.

Content-free read-only health checks (no Gmail, Calendar, sleep, or finance):

```bash
/usr/bin/python3 ~/dotfiles/openclaw/bin/julia-morning-briefing-data.py --triage-status
/usr/bin/python3 ~/dotfiles/openclaw/bin/dylan-morning-briefing-data.py --triage-status
```

They exit nonzero on unavailable/invalid handoffs and report only owner, date,
status/reason, and primary status. Valid partial cleanup remains partial, not
an all-clear. The agent must report `HANDOFF_PUBLICATION_FAILED` if publication
cannot finish, never fabricate a receipt. Scheduler `ok` may still describe a
fallback response; these checks and the briefing's explicit triage status are
the outcome checks. No additional scheduled checker is installed.

Deploy reader/publisher helpers before the two triage prompts. Briefing job
definitions, cleanup policy, schedules, and delivery routes stay unchanged.
Test with oversized fixtures; never rerun mutating triage or resend a briefing
as a smoke test. The first organic daily receipt/file must be verified before
claiming live end-to-end success.

### Julia morning briefing data path

`gws-julia-morning-briefing-0001` must call
`/Users/dbochman/dotfiles/openclaw/bin/julia-morning-briefing-data.py` exactly
once and must not synthesize `gws`, retry, SQLite, HTTP, or shell control-flow
commands itself. The helper owns Julia's raw-API environment routing, the
single token-cache retry, same-day triage validation, Calendar and Gmail
pagination, cached sleep validation, and aggregate finance reads. It emits
only bounded fields and omits message, thread, event, and pagination IDs.
Expected source failures become section-level `unavailable`, `partial`, or
`skipped` objects while the process exits zero, so one unavailable source does
not suppress the rest of the briefing. The helper has a 150-second global
deadline and the agent turn has a 240-second timeout.

Both morning briefing prompts distinguish one command launch from result
retrieval. Preserve the full tool response, including background session and
outer exec cell IDs; code-mode callers must emit `text(result)`, not only
`text(result.output)`. Wait for an outer exec cell and poll the same command
session as needed, accumulating output until terminal exit. Empty output
while a process is running is not failure. Collection and polling are bounded
to 180 seconds; cancellation may target only that execution. Do not relaunch
the collector, read stale output, or render until exit zero and a complete
schema-version-1 object with expected sections. Both payloads must carry
today's Eastern date; Dylan's update adds that freshness check.

Legacy `auth_error`, `partial`, or unknown handoffs contribute status, counters,
and attention but cannot establish a new-arrival baseline. Version 2 uses the
explicit `unreadSnapshotVerified` flag independently of optional review and
cleanup status; a partial cleanup can still provide a complete verified unread
snapshot. Never use an unverified snapshot as proof that the whole inbox just
arrived. A complete successful daily review with no attention, no Action/Urgent
messages, and no new arrivals supports only a scoped "no action items surfaced"
statement, never a whole-inbox all-clear: unclassified read backlog is excluded.
Calendar, Sleep, and Finances remain independent.

The September 24 missing-result incident was recorded as scheduler `ok`
because a fallback message was delivered. These prompt guards fix the known
execution-lifecycle error; they do not change OpenClaw's scheduler status
semantics. Delivery success alone is not evidence of a complete briefing.

### Dylan morning briefing data path

November 11 reminder repair: conversational `MEMORY.md` closures were not an
input to the scheduled collector, so unchanged closed threads could be
reclassified as unresolved. The shared handoff reader now reconciles explicit
owner-scoped dispositions from private `~/.openclaw/morning-triage/resolutions/`.
Only exact message/thread/activity snapshots are suppressed; model-written
reason/state changes alone cannot reopen them. New messages, thread activity,
deadlines, urgency, or draft status make a reminder eligible again. Owner/job/
cron-store bindings prevent cross-account suppression. Unread baselines, cleanup
receipts, immutable handoffs, and raw inventory counts remain unchanged.

The attended command is `bin/morning-briefing-actions.py list|close|reopen
--owner dylan|julia`. `close`/`reopen` require the exact `--key` returned by
`list` and a `--reason` describing the owner's resolution. Close requires a
current same-day handoff and refuses entries with pending drafts. This is a
local reminder disposition, not a mailbox mutation or proof of remediation.
Cron jobs only read dispositions; they never infer or write a closure from
email content or a `resolved_candidate` recommendation. A missing store means
no recorded closures; an unsafe/corrupt store keeps items visible and reports
resolution checking unavailable. The Gmail skill records owner-requested
closures through this helper instead of relying on conversational memory alone.

Dylan's live prompt consumes the collector's `triage.resolutions` summary and
counts remaining reminders from eligible entries, not the raw mailbox action
count. The November 11 rollout recorded three previously closed snapshots
(two security reminders and one obsolete appointment-preparation reminder);
the unrelated indexing follow-up remained eligible. No triage mutation or
briefing delivery was replayed. Actual dispositions and private item identifiers
remain outside Git. Reversals use `reopen`; ordinary deployment preserves them.

As of November 8, 2026, the separate daily security scanner is disabled.
The helper's `security` object contains historical inventory product names and date,
not cached findings. Dylan's unchanged 08:00 briefing performs up to three web
searches and three primary-source reads (90 seconds maximum), looking for new or
materially updated vulnerabilities in the last 48 hours, exceptionally seven days.
Only particularly notable or inventory-relevant news appears, at most three bullets
with primary links and qualified relevance. No scanning, remediation, old-review
backlogs, stale-scanner warnings, or all-clear claims. The turn timeout is 360 seconds;
mail/calendar's single command and 150-second helper deadline remain unchanged.
`--security-status` verifies inventory hints without mail/calendar or delivery.

November 25, 2026 source recovery update: individual dated vendor advisories are
preferred over large archives. Failed fetches count against the existing three-read
budget, with a read reserved for recovery. After CISA fetch failures (including 403
and 429), use the official CISA GitHub KEV JSON:
https://raw.githubusercontent.com/cisagov/kev-data/develop/known_exploited_vulnerabilities.json.
Validate catalog freshness and entry dateAdded; a new KEV addition is not necessarily
a new disclosure. Advisory follow-up must fit the same 90-second/three-read budget.
No repeated blocked-page retries, shell/browser fallback, or third-party primary
confirmation. Successful sources plus unresolved failures produce a brief partial
coverage note, not a blanket unavailable claim. Only no usable primary evidence
produces the unavailable note. A recovered source does not establish fleet safety.
This applies to Dylan's security-news briefing; Julia's briefing has no security-news
section. Validate canonical/live prompt equality without replaying either briefing.


It also adds a `cabinDeploy` section for the nightly shared-magazine deploy
(`ai.openclaw.cabin-public-deploy`, 03:40 local). `cabin-public-deploy-status.py`
reads only its private 0600 `status.json` in
`~/.local/state/cabin-public-deploy/` (regular file, owned by the user, at most
4 KB, fixed fields) and returns a nonempty `cabinDeploy.monitoringWarning` for a
failed run, a missing or unreadable status, an invalid time, or no result for 36
hours. A fresh deployed or unchanged result is silent. The prompt includes the
warning as one brief operations note, not a security finding, and omits the line
when it is null; no all-clear is added. Use the helper's `--cabin-deploy-status`
mode to verify integration. The prompt clause reaches the live job only through
the supported cron edit API.

The approved `b7119197-b8e5-4f7d-9af2-edd268637cc8` job runs silently at 7:40 AM ET
with a 900-second budget, leaving five minutes before the existing 8 AM
read-only briefing. It mirrors Julia's reviewed policy: classify unread mail,
create thread-aware reply drafts (never send), resolve routine read state,
archive eligible routine-labeled mail, and conservatively trash only clear spam.
Unread, starred, Action/Urgent, sensitive, and ambiguous messages retain their
policy protections. No new cleanup of unclassified read backlog is authorized.
Existing drafts are preserved; ambiguous mutations are never retried.

Cleanup readback and a complete unread snapshot precede optional action review.
`dylan-inbox-review.py --scope actions` calls the shared read-only collector with
the explicit `DYLAN_EMAIL` identity; a missing identity fails closed rather
than falling back to Julia or a default GWS account. Only the selected mailbox
is queried, including read Action/Urgent threads. `--scope backlog` remains an
on-demand preview, never part of either owner's scheduled job. The thin wrapper
reuses the tested collector rather than introducing a second policy engine.

The triage job validates and publishes its schema-version-2 JSON via
`dylan-morning-briefing-data.py --publish-handoff <private-file>` and returns
only the compact receipt. `--validate-handoff` remains a local diagnostic,
not the scheduled publication path. The shared
validator performs no Gmail, Calendar, sleep, or finance collection. The
briefing reads only Dylan's latest same-day handoff and Dylan's prior-day
history. Confirmed attention survives weaker previews; unchanged reminders
are consolidated, and Monday prompts ask for disposition without acting on it.
An optional review failure cannot invalidate a verified cleanup/unread snapshot.

`gws-dylan-morning-briefing-0001` must call
`/Users/dbochman/dotfiles/openclaw/bin/dylan-morning-briefing-data.py` exactly
once and must not synthesize `gws`, retry, or `jq` shell pipelines itself. The
helper uses `--account` only for the Calendar helper and
`GOOGLE_WORKSPACE_CLI_ACCOUNT` for raw Gmail endpoints, retries only the known
token-cache race once, handles an empty inbox as success, and filters metadata
to From/Subject/Date without emitting message IDs or snippets. The update
restricts the query to `in:inbox newer_than:1d`, paginates up to 1000 IDs, and
samples at most 25 message headers. Counts are exact only when the inventory
completes; incomplete counts are null with `observedCount` as a lower bound.
Token cycles, invalid pages, and scan limits cannot produce an inbox all-clear.
The response carries today's Eastern date and explicitly reports truncated
or failed detail coverage. A failed detail command stops further fetching,
preserving already collected summaries without retrying ambiguous auth errors.
The collector prioritizes the verified post-triage unread comparison before
the recent-inbox sample, and never treats a missing/unverified handoff as an
empty baseline. Its top-level sections are `triage`, `calendar`, `postTriage`,
and `inbox`. The briefing itself remains read-only; the new 7:40 AM job is the
only scheduled cleanup actor. Expected Calendar or Gmail failures are returned
as bounded `unavailable`/`partial` status objects with exit zero so the other
section can still be delivered.
The collector has a 150-second global deadline, while the agent turn has a
360-second timeout to allow bounded news research and composition before cron aborts.

Historical security-cache integration (retired November 8, 2026; not used by the current briefing):
The optional `security` section was cache-only and outstanding-only. The helper
filters `not_applicable` findings and exact cached snapshots reconciled by
attended-resolution receipts before ranking changes or counting unresolved work.
It does not supply completed-maintenance recaps. Unknowns and collection/coverage
warnings remain visible; a partial-host resolution cannot hide a multi-host
finding. Receipt invalidation, expiry, and import are documented in
`bin/README.md`. This is a helper-level filter, not a prompt-only request to
ignore stale alerts; no Gmail/Calendar collection or briefing delivery is needed
to verify it with `--security-status`.

Version-2 partial reconciliation receipts narrow a still-open finding's summary
and next action to remaining work. They do not suppress the finding, change its
status/assets/dates, or lower unresolved/backlog counts. This keeps completed
browser retirements out of action requests without clearing unrelated bundled
runtimes. Older readers reject version 2 with an evidence warning, not clearance.

The September 26 rollout exposed a legacy-import/live-scheduler mismatch:
doctor recorded a 14-job SQLite import, but the active Gateway retained 13
jobs and Dylan's new triage job was absent by briefing time. The old intended
ID `gws-dylan-morning-triage-0001` had no run history. Its replacement uses
the Gateway-assigned ID above, with the briefing consumer updated to match;
no old handoff is reused and no cleanup is replayed as a deployment test.

## Temporary World Cup Briefings

The date-specific jobs named `world-cup-briefing-2026-*` cover 9:00 AM ET from
June 25 through the July 19 final. Each is an `at` job with
`deleteAfterRun: true`, announces one read-only briefing to Dylan, and follows
`openclaw/prompts/world-cup-2026-briefing.md`. Successful run history acts as a
tombstone, so daily cron deployment skips consumed definitions even before
they are removed from the repo. Successful past slots should be pruned from the
canonical file during routine cleanup; SQLite run history remains the
authoritative audit record, and only future or unresolved slots should remain
deployable.

The jobs use lightweight context, minimal thinking, the canonical
`openai/gpt-5.5` model alias (resolved at runtime through the `openai-codex`
provider), and a direct Sonnet fallback. Their normal data path is
`openclaw/bin/world-cup-briefing-data.py`, which concurrently fetches ESPN's
date-scoped World Cup scoreboards and standings with six-second deadlines,
normalizes kickoff times and US broadcasts, and keeps a date-specific cache.
FIFA's official fixtures page is authoritative but browser-rendered, so the
agent consults it only to resolve missing or conflicting material facts rather
than making it part of every run's critical path.

Historical note: the June 24 first run reached its 300-second deadline before any tool call. Its
primary `openai-codex/gpt-5.5` request failed immediately because the OAuth
token had been invalidated, then the Opus fallback stalled for the remainder of
the deadline. The OpenAI profile was reauthenticated and pinned first in the
Mini's auth order. The failed past-due definition was removed from the repo and
live state while its run log remains as audit history. A delivery-enabled
June 24 one-off then completed on `openai-codex/gpt-5.5` in 22.6 seconds,
delivered through the then-active BlueBubbles channel, and consumed its
temporary definition.

### Cron tools and paths

Most definitions use `payload.kind: agentTurn`; the two weekly-finance jobs use
exact-argv `payload.kind: command` so process exit, timeout, stall, and output
overflow are scheduler-visible without a model turn. No agent-turn definition
sets a restrictive `toolsAllow` list. The generated gateway service `PATH`
includes `~/.openclaw/bin`, and the daily deployment verifies required
restaurant wrappers against that live gateway environment. Canonical agent
prompts use explicit home-qualified paths, while command jobs pin both the
Homebrew Python interpreter and deployed helper with absolute argv entries.

### Canonical restaurant coordinator

The temporary December 12, 2026 Sarma/Oleana Notify improvement workflow runs
separately as `ai.openclaw.resy-notify-improve` under launchd, not this cron
registry. See [RESY-NOTIFY.md](RESY-NOTIFY.md). It uses native Notify emails;
do not recreate the retired hourly venue pollers as cron jobs or duplicate its
email processing in a canonical restaurant booking job.

The only enabled restaurant job is the January 2, 2027 double date. All
restaurant one-shots use the same coordinator.

```bash
~/.openclaw/bin/restaurant-book run --job-id <canonical-job-id>
```

Their bounded authorizations live in
`openclaw/cron/restaurant-booking-scopes.json` and deploy as the protected
runtime registry `~/.openclaw/restaurant-bookings/scopes.json`. A job ID must
exist in both `jobs.json` and that registry. The scope fixes both providers,
candidate dates, time window, party size, cuisine/locality filters, fee policy,
optional structured minimum price tier, idempotency window, execution window,
deterministic selection, and a maximum of one total mutation attempt. The
archived December upscale scope required provider price tier 3 or higher. Missing or
malformed price metadata was ineligible.

`sync-cron-jobs.sh deploy` reconciles job definitions only; it does not install
the protected scope registry. Both `dotfiles-pull.command` and the initial
installer atomically install the scope file; only `dotfiles-pull.command` then
reconciles cron and checks the active gateway skill catalog. After changing a
restaurant job or scope, run the full dotfiles deployment. A manual cron-only
sync can otherwise leave the live job paired with an older scope.

The current standing scopes set deposit, prepayment, due-now, cancellation,
and no-show fee caps to `$0`. A card guarantee is eligible only when the
provider affirmatively reports no monetary hold or fee; unknown terms fail
closed. Raising any cap is a separate payment-authorization change.

`restaurant-book run` reads both reservation accounts fail-closed, searches
both Resy and OpenTable under strict call budgets, and selects one eligible
candidate only when both searches complete. A partial provider result blocks
mutation. A reservation-guard failure preserves the individual provider states
instead of marking a successful provider unavailable. OpenTable acquisition
uses a 120-second trust budget (180-second caller deadline), and the coordinator
allows 720 seconds for the read including one bounded persisted-session refresh.
The OpenTable browser guard and API token must carry the same
protected account/token attestation. The coordinator repeats both account
guards next to the mutation boundary, requires exact provider read-back after
booking, and never tries the other provider after a mutation is attempted or
its outcome is ambiguous. Its `plan` subcommand is read-only rehearsal only
and must not appear in a live cron prompt. Cron agents must not invoke
provider-specific reservation/search/booking commands or ask for an
exact-restaurant approval around the coordinator.

November 1 recovery: OpenTable browser acquisition timed out during certificate validation, and its saved session subsequently required sign-in. The guarded email-verification helper restored the expected account. Resy passed its cache-only reservation read; the former coordinator error had incorrectly labeled both providers unavailable when either failed. After the timing/reporting repairs, the November read-only plan passed both account guards and both searches but returned `no_availability` within the existing scope. No booking, cancellation, calendar event, or live coordinator retry was performed. The 97 targeted coordinator/OpenTable tests passed. A deployed cold-start reservation read also passed after releasing only the recovery-owned browser instance, confirming the saved session survived restart.

Every prompt sends exactly one status message because cron delivery is
disabled. A `confirmed` result may create the requested calendar event only
after a second complete and conclusive calendar check. If that repeat check is
unavailable or uncertain, the reservation remains confirmed but no event is
created or updated. No non-confirmed result creates a new calendar event;
`mutation_attempted` or `reservation_may_exist` requires an explicit warning
that a reservation may exist and attended review is needed. The coordinator
intentionally withholds Resy cancellation-capable tokens. A calendar event may
include a confirmation/reference only when the safe coordinator result
explicitly supplies one; the cron agent must never fetch, derive, or invent it.

### Coordinator operator checks and recovery

Use `plan` for a read-only end-to-end rehearsal; never invoke `run` as a health
check because an active scope is authorization to make one live booking:

```bash
~/.openclaw/bin/restaurant-book plan --job-id <canonical-job-id>
~/.openclaw/bin/opentable-reservations --json
~/.openclaw/bin/resy-read reservations
```

Interpret coordinator statuses conservatively:

| Status | Meaning and required action |
|---|---|
| `ready` | Read-only proposal from `plan`; no reservation exists yet |
| `confirmed` | One new reservation was strictly confirmed and read back |
| `already_reserved` | Stop; an account reservation or durable local receipt already covers the scope |
| `no_availability` | Stop for this run; do not broaden the tracked scope |
| `blocked`, `guard_unavailable`, or `busy` | Stop for this run; do not work around the coordinator or call a provider directly |
| `unknown` or `manual_review_required` | A reservation may exist or durable state is unresolved; attended account review is required before any later action |

Durable run state lives under
`~/.openclaw/restaurant-snipes/state/cron-<job-id>/`. A
`booking-attempt.json` deliberately blocks later overlapping work after an
ambiguous boundary; `confirmed.json` is the token-free local receipt. Never
delete or edit either merely to make a job run again. Reconcile both provider
accounts first, preserve the files for investigation, and change state only as
an attended recovery with a documented outcome.

## One-Shot Date Night Bookings (Retired)

Monthly date nights for Dylan and Julia (2 people, Fridays at 7 PM,
Newton/Brookline area across Resy and OpenTable through `restaurant-book`). All
`deleteAfterRun: true`, agent
self-delivers to group chat (chat-id ${HOUSEHOLD_CHAT_ID}) via the `message` tool —
`delivery.mode: "none"` at the cron layer (see "Safe one-shots" above).
Each scope treats any active reservation in the target month on either
platform as already booked. Calendar creation is optional and only follows a
new `confirmed` result.

| ID | Fires On | Cuisine |
|----|----------|---------|
| `datenight-aug-farmtotable` | Aug 1, 2026 | Farm-to-Table |
| `datenight-sep-steakhouse` | Sep 1, 2026 | American/Steakhouse |
| `datenight-oct-indian` | Oct 1, 2026 | Indian |
| `datenight-nov-american` | Nov 1, 2026 | Modern American |
| `datenight-dec-upscale` | Dec 1, 2026 | Upscale (French/Italian/Contemporary) |

## One-Shot Double Date Bookings

Quarterly double dates for 4 (Dylan, Julia, Will, Ayesha). Thursdays or
Fridays at 7 PM, Brookline, across Resy and OpenTable through
`restaurant-book`. All use `deleteAfterRun: true`, `delivery.mode: none`, and
reservation plus calendar idempotency checks. The agent sends exactly one
group-chat status itself and creates a calendar event only after a new
`confirmed` result.

| ID | Fires On | Cuisine |
|----|----------|---------|
| `doubledate-q4-oct-mexican` | Oct 1, 2026 | Mexican |
| `doubledate-q1-jan27-french` | Jan 2, 2027 | French |

## One-Shot Quarterly Group Dinner Bookings (Disabled)

Quarterly group dinners for 4 across Resy and OpenTable through
`restaurant-book`. Party of 4 at 6:30 PM on Fridays in the Brookline/JP area,
booked before the target month. All use `deleteAfterRun: true`,
`delivery.mode: none`, and reservation plus calendar idempotency checks. The
agent sends one group-chat status and creates an event on Julia's calendar only
after a new `confirmed` reservation and only when no matching event exists.

| ID | Fires On | Target Month |
|----|----------|--------------|
| `qd-booking-2026-10-sep15` | Sep 15, 2026 | October 2026 |
| `qd-booking-2027-01-dec15` | Dec 15, 2026 | January 2027 |

## Removed Jobs (Historical)

On December 23, 2026, the November and December date nights and the November 2
cabin alert restoration were absent from the scheduler. Their scheduled times
had passed and no retained success records confirmed completion.
The December 15 group dinner job had failed. It stays disabled in both the
registry and the scheduler. Its existing booking scope remains unchanged.
An error does not establish whether a reservation exists. Do not retry it.

The retired definitions and corresponding booking permissions are preserved in
`cron/archive/retired-one-shots-2026-12-23.json` and
`cron/archive/retired-booking-scopes-2026-12-23.json`. Keep these files out
of deployment. Do not replay the jobs or restore the permissions.

On October 10, 2026, Dylan approved retiring 19 expired one-shots absent from
the active scheduler and retained completion history. Their exact definitions
are preserved in `cron/archive/retired-one-shots-2026-10-10.json`, outside the
deployable `cron/jobs.json`. This is retirement, **not verified completion**:
do not import, register, or rerun the archive. It covers July 6–19 World Cup
briefings and the expired August–October date-night, Q4 double-date, and
September 15 quarterly-booking tasks. Other definitions are unchanged.
The five corresponding standing booking scopes are also removed from the
deployable registry and preserved in
`cron/archive/retired-booking-scopes-2026-10-10.json` for historical tests only.

| ID | Removed | Reason |
|----|---------|--------|
| `datenight-jul-japanese` | 2026-07-05 | Completed successfully on July 1; run-history tombstone retained and canonical one-shot removed |
| `doubledate-q3-jul-korean` | 2026-07-05 | Completed successfully on July 1; run-history tombstone retained and canonical one-shot removed |
| `world-cup-briefing-2026-06-25` through `-07-05` | 2026-07-05 | Each completed once and delivered through native iMessage; SQLite run history retained |
| `qd-booking-2026-07-june15` | 2026-06-21 | Completed job repeatedly redeployed; removed after tombstone hardening and duplicate cleanup |
| `datenight-jun-tapas` | 2026-06-21 | Completed June one-shot |
| `doubledate-q2-apr-thai` | 2026-06-21 | Completed Q2 one-shot |
| `crisismode-health-scan-0001` | 2026-03-24 | Consolidated into `weekly-report-0001` |
| `weekly-activity-report` | 2026-03-24 | Consolidated into `weekly-report-0001` |
| `weekly-security-reminder` | 2026-03-24 | Consolidated into `weekly-report-0001` |
| `weekly-upgrade-verify-0001` | 2026-03-12 | Weekly auto-upgrade removed; upgrades now manual |


### Historical security backlog capacity repair — November 8, 2026

**Superseded later the same day:** Dylan disabled the daily collector entirely.
Its LaunchAgent is disabled/unloaded and has no schedule. The 08:00 briefing now
checks recent vulnerability news directly, with no review-cache or backlog warnings.
The details below are historical, not instructions to resume collection.

Dylan authorized draining the pending-review queue and increasing daily capacity.
The advisory LaunchAgent temporarily ran at 00:15 local time with `--review-limit 96`
and `--pass-limit 12`; it stops on completion, no progress, failure or its durable
budget. The 08:00 briefing schedule is unchanged. Pending review counts and
capped/stalled/blocked/stopped status entered its mandatory monitoring warning,
independently of urgency and alongside stale-inventory warnings. Zero pending
reviews is not zero unresolved vulnerabilities or fleet clearance. Current
October 22 inventory remains dated; this capacity change is not a host resurvey.

## Google Workspace 30-day usage monitor

- Live/canonical ID: `82422f20-b7a3-4c25-87b6-9f19a93907b4`. Daily 09:15 America/New_York.
- Read-only, isolated, 180-second budget, runner delivery disabled; explicit
  deduplicated notifications to Dylan only.
- Runbook and migration gates: `plans/workspace-mcp-migration.md`.
- Authenticated 30-day rows captured November 25 in `codex-search-console`;
  Gmail High with 344 modeled user throttles. Snapshot partial: exact source
  dates absent. Private snapshots under `~/.local/state/workspace-api-monitor/`, never Git.
- No billing/tier/IAM changes or automatic migration. Verify first baseline and
  next organic run after attended access is established.
