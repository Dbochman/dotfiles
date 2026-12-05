# OpenClaw Logs

`resy-notify-improve.log` contains timestamped safe status objects for the
temporary [Resy Notify improvement worker](../RESY-NOTIFY.md). It must never
contain email bodies, credentials, booking/cancellation tokens, account routing,
or raw provider responses. `manual_review_required` requires account
reconciliation; do not reset the worker's state to force another attempt.

Most service logs live at `~/.openclaw/logs/` on the Mac Mini (and MacBook Pro for Crosstown presence). The current generated gateway service is the exception: it writes to `~/Library/Logs/openclaw/gateway.log`. Both locations survive reboots; older `/tmp/` logs did not.

## Logging Model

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

Generate the tracked LaunchAgent log destinations from the repository root:

```bash
python3 scripts/launchagent_catalog.py
```

The generated gateway service can differ from the tracked recovery plist; its
current destination requires live service inspection.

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
