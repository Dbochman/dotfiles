# OpenClaw Logs

`resy-notify-improve.log` contains timestamped safe status objects for the
temporary [Resy Notify improvement worker](../RESY-NOTIFY.md). It must never
contain email bodies, credentials, booking/cancellation tokens, account routing,
or raw provider responses. `manual_review_required` requires account
reconciliation; do not reset the worker's state to force another attempt.

Most service logs live at `~/.openclaw/logs/` on the Mac Mini (and MacBook Pro for Crosstown presence). The current generated gateway service is the exception: it writes to `~/Library/Logs/openclaw/gateway.log`. Both locations survive reboots; older `/tmp/` logs did not.

## Logging Model

The Cabin Mini's `work-mbp-monitor.py` keeps one atomic, owner-only
`~/.openclaw/run/work-mbp-monitor/status.json` snapshot. It contains
`checked_at` and `failed_since` as Unix seconds, a fixed reason and the
alert state. A healthy result clears `failed_since`. The monitor does not
retain ping output, message text, routing details or a growing log.

The home-event service, camera, and delivery wrappers now batch preflight
metadata reads and correct log permissions only when needed. Each invocation
still validates path types, symlinks, ownership and private modes; normal pass
records and 256 KiB/128 KiB rotation thresholds are unchanged. Idle passes are
still recorded, and status publication is not throttled. See the
[December 14 measurements](../plans/health-alerts-and-load-2026-12-14.md).

`imsg-bridge-ensure.log` includes timestamped `health-probe` JSON diagnostics
from the independent email monitor. The watchdog's existing rotation bounds
this log. The atomic mode-`0600` snapshot at
`~/.openclaw/run/imsg-bridge-ensure/health-probe.json` retains 24 recent probes
and the last failure after recovery. Records contain fixed reasons, stage
durations and limits, host load, safe channel flags, and optional numeric status
or allowlisted CLI error types. They exclude raw stdout/stderr, exception text,
account identities, credentials, and message content.
The direct Node WebSocket helper records `rpc_stage` and `rpc_timings_ms` for
socket-connect, handshake, and channel-RPC phases. A timeout is an inconclusive
check and has distinct email wording; it does not establish an iMessage outage.

Financial scrape operational receipts live outside the logs directory under
`~/.openclaw/financial-dashboard/`: `weekly-scrape-status.json` records the
weekly run, while `boa-recovery-status.json` records only the latest manual BoA
attempt with its own run ID and a link to the original weekly run. Both are
owner-only mode `0600`. The shared `weekly-scrape-alerts/` outbox carries weekly
and recovery alerts; recovery records have `recovery_source: "boa"`. Alert text
separates failed sources from successful fallback imports. Do not treat an older
weekly failure as a new attempt or copy private scraper output into logs.

BoA runs on the first Sunday of each month at 04:05 America/New_York. Other
weekly runs retain a BoA `scrape: not_due`, `import: skipped`,
`path: not_observed` result. This calendar skip does not generate an alert or
mean that mortgage data was refreshed. Manual BoA recovery bypasses the calendar.

`home-event-action.log` and action outcomes retain fixed Petlibro failure
categories (for example `feeder_network_error` or `feeder_environment_missing`)
without provider messages, raw responses, or secrets. Transient read failures
receive at most three read attempts within a worker invocation; final failures
remain in the audit history and current-trip readiness shows a review warning.
No uncertain schedule mutation is automatically retried.

Each service uses one of two patterns:

| Pattern | How it works | Plist `StandardOutPath` |
|---------|-------------|------------------------|
| **Script-owned** | Script has a `log()` function that appends to `$HOME/.openclaw/logs/<name>.log` | `/dev/null` |
| **Plist-owned** | Script writes to stdout, launchd captures it | `~/.openclaw/logs/<name>.log` |
| **Generated gateway service** | OpenClaw's service environment wrapper launches the FDA app wrapper | `~/Library/Logs/openclaw/gateway.log` |

## Active Logs

### Script-Owned (log() appends directly)

| Log file | Service | Description |
|----------|---------|-------------|
| `presence-detect.log` | `com.openclaw.presence-cabin` / `presence-crosstown` / `presence-receive` | Presence scan, receive, and evaluation summaries; Cabin scans every 5 minutes, Crosstown every 2 minutes, receiver WatchPaths plus 60-second fallback |
| `vacancy-actions.log` | `com.openclaw.vacancy-actions` | Vacancy trigger actions (lights, thermostat, 8sleep, Roombas) |
| `opentable.log` | OpenTable CLI | Safe request-path, status, and failure diagnostics; never provider tokens or raw responses |
| `resy.log` | Resy CLI | Safe request-path, status, and failure diagnostics; never provider tokens or raw responses |

### Plist-Owned (stdout capture)

The Cabin job additionally writes startup diagnostics to `presence-cabin.log`
through `presence-checked-run.py`. JSON diagnostics contain only job, mode,
site and a fixed reason: `node_missing`, `node_not_executable`,
`node_start_failed`, `config_missing`, `config_permissions`,
`config_unreadable`, `config_invalid`, `scanner_missing`,
`scanner_start_failed`, or `scanner_failed`. A runtime error must not be
interpreted as a bad phone binding. Deployment validation writes these same
categories to `dotfiles-pull.log`; refresh outcomes there distinguish unchanged,
refreshed, deferred-active, preserved-unloaded and failed/rolled-back jobs.

| Log file | Service | Description |
|----------|---------|-------------|
| `dog-walk-automation.log` | `ai.openclaw.dog-walk-automation` | Fi/network dog-walk policy, route tracking, collar mode, and Roomba lifecycle |
| `ring-event-listener.log` | `ai.openclaw.ring-event-listener` | Sole Ring FCM ingress, normalized publication, direct dings, and local signal health |
| `ola-webhook-bridge.log` / `.err.log` | Retired October 25, 2026 | Historical operational metadata retained; no active writer. See [retirement record](../OLA.md). |
| `cielo-refresh.log` | `com.openclaw.cielo-refresh` | Safe Cielo API-refresh outcomes and bounded PinchTab fallback state; never tokens or raw responses |
| `cielo-passive-grab.log` / `cielo-reauth-capture.log` | Cielo bounded recovery helpers | Token-free CDP capture progress for automated and attended recovery; files remain owner-only |
| `opentable-refresh.log` | `ai.openclaw.opentable-refresh` | Weekly managed OpenTable token refresh plus one conditional retry; stdout and stderr share this file. Credential-free outcome metadata is stored owner-only at `~/.openclaw/run/opentable-refresh-status.json` for retry control and weekly health reporting. |
| `~/Library/Logs/openclaw/gateway.log` | `ai.openclaw.gateway` | Current generated-service gateway output; the tracked recovery plist instead uses `~/.openclaw/logs/gateway.{log,err.log}` |
| `nest-cron.log` | `ai.openclaw.nest-snapshot` | Merged climate and Airthings air-quality snapshot cron; BLE failures use safe categories only |
| `airvalent-snapshot.err.log` | `ai.openclaw.airvalent-snapshot` | Runtime errors only; categorized health, failure stage/type, actual network-attempt time, and retry schedule are private `~/.openclaw/airvalent/status.json`. Raw BLE logs, addresses, passkeys, and API keys are never logged. |
| `airthings-snapshot.err.log` | `ai.openclaw.airthings-snapshot` | Safe failures from the five-minute local BLE sampler; protected current health is stored at `~/.openclaw/airthings/snapshot-status.json`. Fresh reads use the separately authorized `Airthings Reader.app`; verify its Bluetooth grant when background reads fail. |
| `nest-dashboard.log` / `.err.log` | `ai.openclaw.nest-dashboard` | Nest dashboard HTTP server |
| `usage-dashboard.log` / `.err.log` | `ai.openclaw.usage-dashboard` | Usage dashboard HTTP server |
| `usage-snapshot.log` / `.err.log` | `ai.openclaw.usage-snapshot` | Usage metrics snapshot |
| `cabin-magazine.log` / `.err.log` | `ai.openclaw.cabin-magazine` | Cabin Magazine HTTP server and state API |
| `financial-dashboard.log` / `.err.log` | `ai.openclaw.financial-dashboard` | Financial dashboard HTTP server |
| `finance-refresh.log` / `.err.log` | `ai.openclaw.finance-refresh` | Daily cache-only Plaid → crypto source refresh; combined and component status metadata is stored outside the log directory. Plaid child output is suppressed and only bounded operational reasons are logged |
| `forecast-dashboard.log` / `.err.log` | `ai.openclaw.forecast-dashboard` | Forecast dashboard HTTP server and current-snapshot source integration |
| `forecast-ledger-capture.log` / `.err.log` | `ai.openclaw.forecast-ledger-capture` | Daily aggregate Forecast observation capture; status metadata is stored beside the local ledger |
| `dotfiles-pull.log` | `ai.openclaw.dotfiles-pull` | Daily dotfiles sync |
| `home-state-snapshot.log` | `ai.openclaw.home-state-snapshot` | Daily home state snapshot (cat weights, sleep, doorbell) |
| `icloud-shared-album-ingest.log` / `.err.log` | `ai.openclaw.icloud-shared-album-ingest` | Daily public iCloud Shared Album polling, GUID deduplication, and local inbox downloads; signed URLs and response bodies are never logged |
| `cabin-photo-catalog.log` / `.err.log` | `ai.openclaw.cabin-photo-catalog` | Daily post-ingest visual reconciliation and bounded tagging; contains only hashed asset IDs, safe failure categories, confidence labels, aggregate counts, duration, and content-free health/backlog events |

Sampler health includes `notifications.mode` and `notifications.reason`
when the bounded notification evaluator runs, plus the allowlisted
`notifications.kind` (`elevated`/`recovery`) for qualifying samples. Collection may succeed while
notification evaluation is unavailable; do not interpret collection `ok` as a
message receipt. Private episode/decision state is under
`~/.openclaw/airthings/notifications/`; no message targets or credentials are
written to these logs. See `plans/cabin-air-quality-notifications.md`.

The restaurant coordinator imports both provider modules in one Python
process. Because the first root logging configuration wins, coordinator
diagnostics can share one provider log; check both `resy.log` and
`opentable.log` rather than assuming either file is provider-exclusive.

## Log Rotation

| Log | Strategy | Trigger |
|-----|----------|---------|
| Current and recovery gateway logs | Truncate to last 1000 lines when >5MB | Gateway wrapper on startup/restart |
| `nest-cron.log` | Truncate to last 50 lines when >100KB | Nest snapshot plist inline bash |
| `presence-detect.log` | Rotate at 100MiB, keep 3 prior files | Presence script startup, with a directory lock shared by scan and receive paths |
| `dog-walk-automation.log` / `ring-event-listener.log` | Rotate each at 100MB, keep 3 prior files; stderr duplicate/rate guard forces restart on sustained spam | Respective service wrapper |
| All others | No automatic rotation | Low-volume scheduled output; monitor size periodically |

`presence-receive` is a script-owned, one-shot WatchPaths job. Its plist sends
raw stdout/stderr to `/dev/null`, while invalid Taildrop files and evaluation
failures are summarized in `presence-detect.log`. The historical
`presence-receive.log` is retained in place but is no longer written.

The strategy is intentionally selective: bound high-volume persistent logs,
deduplicate repeated errors at the producer, and avoid per-service rotation
machinery for small daily logs. Rotation is a backstop; a rapidly growing log
still indicates a retry-loop or verbosity bug that should be fixed at source.

To check log sizes: `ls -lhS ~/.openclaw/logs/*.log`

## Debugging Commands

```bash
# Live tail a service log
tail -f ~/.openclaw/logs/dog-walk-automation.log
tail -f ~/.openclaw/logs/ring-event-listener.log

# Live tail the generated gateway service
tail -f ~/Library/Logs/openclaw/gateway.log

# Check recent vacancy actions
tail -50 ~/.openclaw/logs/vacancy-actions.log

# Search for errors across all logs
grep -i error ~/.openclaw/logs/*.log | tail -20

# Check log sizes
ls -lhS ~/.openclaw/logs/*.log
```

## MacBook Pro

The MacBook Pro at Crosstown also writes to `~/.openclaw/logs/`:
- `presence-detect.log` — Crosstown LAN presence scan results

## Historical / Stale

These may exist from previous configurations and can be safely removed:
- `*.log.old` — pre-migration logs moved from `/tmp/`
- `weekly-upgrade.*` — weekly auto-upgrade was removed 2026-03-12
- `op-test-*` — 1Password testing artifacts
- `group-sync*` and `sync-imessage-groups*` — legacy group sync retired with BlueBubbles; native group routing uses `channels.imessage.groups`
- `gateway-wrapper.log` — old gateway wrapper output

Eversource's weekly `reauth` field now preserves allowlisted failure categories
(including `login_timeout`, `login_form_unavailable`, `login_rejected`,
`mfa_or_challenge`, `browser_unavailable`, `state_invalid`, and `auth_unknown`)
or `ok_after_retry`. Raw child output remains memory-only; attempt markers,
page contents, credentials, and browser exceptions are not copied into logs.
Only pre-submission page/form failures allow one delayed retry in a fresh
context. See [the renewal contract](../FINANCIAL-DASHBOARD.md).
