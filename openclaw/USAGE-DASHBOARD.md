# OpenClaw Usage Dashboard

## Status: v7.8 (2026-08-03)

Single-file Python HTTP server + embedded Chart.js UI. Serves at port 8551 on the Mac Mini with home-LAN and Tailscale-tailnet access.

### Architecture

| Component | Path | Purpose |
|-----------|------|---------|
| `usage-dashboard.py` | Mini: `~/.openclaw/bin/` | HTTP server + embedded HTML/JS dashboard |
| `usage-snapshot.sh` | Mini: `~/.openclaw/bin/` | OpenClaw data collector, runs every 15 min via LaunchAgent |
| `ccusage-push.sh` | Any machine: `dotfiles/openclaw/bin/` | Codex CLI usage collector, refreshes the Mini every 30 min |
| `ccusage-setup.sh` | Any machine: `dotfiles/openclaw/bin/` | Installs ccusage-push LaunchAgent with correct paths |
| History JSONL | Mini: `~/.openclaw/usage-history/YYYY-MM-DD.jsonl` | One file per day, append-only OpenClaw snapshots |
| ccusage JSON | Mini: `~/.openclaw/usage-history/ccusage-codex-{hostname}.json` | Per-machine Codex CLI daily token usage, merged by dashboard |
| State file | Mini: `~/.openclaw/usage-history/.snapshot-state` | Tracks the runtime-log offset and SQLite cron-run high-water cursor between snapshots |
| OAuth cache | Mini: `~/.openclaw/.anthropic-oauth-cache` | Refreshed locally every 6 hours by `ai.openclaw.oauth-refresh` |

### Data Sources

| Source | What It Provides | Collected By |
|--------|-----------------|--------------|
| Anthropic Usage API | 5h/7d utilization %, per-model %, reset times | `fetch_utilization()` via OAuth token |
| **Gateway sessions.usage RPC** | **Per-session tokens, costs, cache, latency, tool usage, model split, daily aggregates** | **`openclaw gateway call sessions.usage --json` via WebSocket** |
| SQLite cron history | Job ID, status, duration, model, token usage, delivered flag | `parse_cron_runs()` reads `cron_run_logs` with a durable composite cursor |
| Runtime log | Gateway restarts, errors (tslog format) | `parse_runtime_log()` via offset tracking |
| Local Messages database | Native iMessage sent/received counts per interval | `fetch_imessage_messages()` via read-only `chat.db` query |
| Native iMessage health probes | Live OpenClaw channel, configured message behavior, bridge capabilities, latest outbound delivery, and direct-chat response latency | Cached gateway `/health`, whitelisted runtime settings, attached `imsg rpc` worker check, `imsg status`, and read-only `chat.db` queries |
| ccusage (Codex CLI) | Daily token totals, reasoning output, estimated cost, per-model breakdown, and cache stats | `ccusage-push.sh` via pinned `npx ccusage codex daily --json` on Mini and MacBook |

### Dashboard Features

**Utilization gauges** — SVG ring gauges for 5-Hour, 7-Day. Sonnet 7d gauge only appears when there's active Sonnet usage. Color-coded green/amber/red with pacing labels (chill/on-track/hot) and reset countdowns. Two additional gauges show OpenClaw (orange) and Codex CLI (blue) token share of combined usage. A missing provider result shows the collection category and last successful request when known. Valid empty enterprise windows stay unavailable. Token-share gauges are independent of Anthropic. `utilization_status` and `utilization_last_success` travel with each new snapshot. Day changes reset the log cursor before reading the new file.

**Stat cards** — All cards auto-hide when their value is zero for the selected time range. Available: Total Cost ($), Total Tokens across all OpenClaw sessions (with input/output/cache detail when supplied), Cron Runs (with failure count), Messages (sent/recv), Sessions (with tool calls), Errors, Gateway Restarts. Cost/sessions require gateway RPC data; falls back to "No Activity" when nothing to show.

**Native iMessage Health card** — A 60-second cached, read-only check of the production OpenClaw gateway, its attached `imsg rpc` delivery worker, and the native `imsg` bridge. Shows healthy/degraded/down state, configured typing/read-receipt behavior, `imsg`/SIP runtime details, latest outbound delivery, and seven-day observed direct-chat response latency (latest, median, p95, slow, pending, and unmatched turns). Bridge capability probes still contribute to the overall health state without occupying a separate row. It never sends a synthetic message and does not expose message contents, recipients, chat IDs, GUIDs, command output, or credentials.

**Charts** — all charts auto-hide when they have no data to display:
- Utilization Over Time — line chart with 100% threshold line
- Tokens by Job — doughnut chart; when hidden, Token Usage expands to full width
- Token Usage Over Time — stacked daily bars from the Gateway's all-session OpenClaw totals; at 7d/30d it adds Codex CLI from daily ccusage data
- Activity — stacked bar chart (sent/received/cron), adaptive bucket sizes
- Cost Over Time — daily aggregate cost from gateway RPC, with a component stack when the Gateway supplies one
- Model Split — doughnut chart of date-scoped per-model token share from gateway RPC
- Tool Usage — horizontal bar chart (call counts per tool: exec, message, read, etc.) from gateway RPC

**Cron table** — Recent runs with job ID, status badge, delivered column (✓/✗), model, duration, tokens, time.

**Daily finance health** on `/api/services` shows only the dated Plaid, crypto and ledger outcomes. The ledger observation date must match the scheduled day. A successful capture alone cannot establish input freshness. Previous-day status is labeled until the next scheduled run plus 15 minutes, then marked overdue. Invalid or missing receipts show unavailable.

**LaunchAgent Services panel** reads launchd once per shared 20-second window. Python's `plistlib` caches only scheduling and log-path fields until the file changes. Displayed log activity uses the latest regular-file write, which cannot prove successful execution.

- `StartInterval` shows cadence with unknown next run.
- `StartCalendarInterval` → minute-by-minute search forward (handles single dict or list of dicts)
- `KeepAlive: true` → "always-on"
- `WatchPaths` → "on event"
- `RunAtLoad`-only → "run-once"

**Time controls** — 6h, 24h, 7d, 30d with adaptive chart bucketing.

### Adaptive Chart Bucketing

Bar charts (Activity, Token Usage) use bucket sizes that scale with the time range:

| Time Range | Bucket Size | Rationale |
|------------|-------------|-----------|
| 6h, 24h | Hourly | Fine granularity, bars fill the chart width |
| 7d | 12-hour (AM/PM) | Keeps bars thick enough to read |
| 30d | Daily | One bar per day, clear daily patterns |

### Native iMessage Message Integration

The snapshot script reads `~/Library/Messages/chat.db` directly with an `after`
timestamp from the previous snapshot. It counts `is_from_me=1` as sent and
`is_from_me=0` as received. No channel server or messaging credential is
required.

The independently refreshed health endpoint also derives observed direct-chat
response latency from the same database. A completed sample requires a
successful outbound iMessage whose native `reply_to_guid` targets an inbound
message in the same direct chat. Consecutive inbound rows are treated as one
turn and timed from the final inbound row; unlinked proactive sends, group
traffic, tapbacks, failed sends, and multipart continuations are excluded.
Linked manual replies are indistinguishable from OpenClaw replies. Samples over
30 minutes are classified as unmatched rather than included in percentiles.
Only aggregate timings and counts leave the server process.

The retired Feb 1–Mar 7 BlueBubbles backfill has aged out under the 90-day
history retention policy. The renderer still recognizes `_backfill: true` so a
restored archive cannot create false spikes in 6h/24h views.

### Codex CLI Usage Integration

As of v7.7, `ccusage-push.sh` runs every 30 minutes on the Mini and MacBook through the `ai.openclaw.ccusage-push` LaunchAgent. It pins ccusage `20.0.19` and invokes the explicit `codex daily --json --breakdown --offline` reader over the previous 90 days. Each result includes daily input, output, reasoning output, cache, total-token, model, and estimated-cost fields. The Mini atomically installs its own mode-`0600` result; the MacBook transfers its host-namespaced result with an explicit unattended SSH identity. The dashboard merges only `ccusage-codex-<hostname>.json` files, so retained `ccusage-<hostname>.json` Claude history is preserved on disk without being mislabeled or double-counted.

The dashboard `/api/data` endpoint includes the Codex rows in its existing `ccusage` response field. The Token Usage Over Time chart shows OpenClaw (orange) and Codex CLI (blue) as stacked bars with daily granularity. Two gauges show each source's percentage of combined usage.

Since ccusage reads Codex's retained local state at daily granularity, gaps while the MacBook sleeps do not lose completed historical days; the next run refreshes the complete 90-day window. The remote path uses `~/.ssh/id_launchd`, with `~/.ssh/id_rsa` as a compatibility fallback, and never the GUI SSH agent. Collection, JSON validation, local installation, and transfer failures exit nonzero so launchd exposes stale sources.

### API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/` | GET | Dashboard HTML |
| `/api/data?hours=N` | GET | Snapshots + ccusage for last N hours (max 8760). Downsampled to ~hourly beyond 7 days. |
| `/api/current` | GET | Latest snapshot only |
| `/api/services` | GET | LaunchAgent service status (label, status, last_run, next_run, schedule kind, last_exit) |
| `/api/cron` | GET | Upcoming cron job schedule |
| `/api/imessage-health` | GET | Normalized native iMessage channel, configured behavior, bridge, latest-delivery health, and privacy-safe seven-day direct-response latency (60-sec cached; always returns a structured state) |
| `/api/gateway-usage` | GET | Gateway sessions.usage RPC (5-min cached). Returns totals, sessions, daily, aggregates. |

---

## Changelog

### v7.8 (2026-08-03)
- Added compatibility normalization for the current Gateway daily usage schema (`tokens`/`cost`) and the legacy expanded schema (`totalTokens`/`totalCost`).
- Switched the Total Tokens card, utilization comparison, and token history chart from cron-only snapshots to all-session Gateway daily totals.
- Switched Model Split to `aggregates.modelDaily`, preventing older models used earlier in a long-lived session from leaking into the selected date range.
- Kept the detailed cost component stack for legacy Gateway responses and added an aggregate-cost chart for current responses.

### v7.7 (2026-08-03)
- **Codex CLI usage** — replaced the active Claude collector with pinned, explicit Codex daily collection on the Mini and MacBook.
- **Source-safe history** — Codex uses `ccusage-codex-<hostname>.json`; retained Claude files remain untouched and are excluded from current totals.
- **Current Codex schema** — ingestion accepts `costUSD` and `reasoningOutputTokens` while retaining the prior date/period compatibility.
- **Local Mini sink** — the Mini installs its result atomically with mode `0600`; remote hosts retain explicit unattended SSH transfer.

### v7.6 (2026-06-27)
- **Accurate message behavior** — the health card now reads OpenClaw's configured `session.typingMode` and `channels.imessage.sendReadReceipts` values instead of presenting supported bridge capabilities as enabled behavior.
- **Lean bridge presentation** — removed the redundant Native bridge row while retaining v2/advanced readiness in the overall health calculation.

### v7.5 (2026-06-27)
- **Native response latency** — expanded the iMessage health card with latest, median, and p95 receive-to-response timing plus counts for responses over two minutes, pending turns, and unmatched turns.
- **Reply-linked correlation** — latency samples require a successful native reply link in the same direct chat, excluding unlinked proactive/cron sends, groups, tapbacks, failed sends, and multipart continuations.
- **Regression coverage** — added deterministic temporary-`chat.db` tests for pairing, filtering, mixed Apple timestamp scales, percentiles, privacy, and UI fallbacks under the dashboard's Python 3.9 runtime.

### v7.4 (2026-06-27)
- **Native iMessage Health card** — added an always-visible, independently refreshed card for the live OpenClaw channel and `imsg` bridge, including advanced/v2 capability and privacy-safe last-delivery evidence.
- **Normalized health API** — added `/api/imessage-health` with a 60-second shared cache and explicit healthy/degraded/down/unknown states. Probes are passive and response fields are whitelisted.
- **SQLite cron cutover** — Upcoming Cron now reads `cron_jobs`, while the 15-minute collector reads `cron_run_logs` through a durable composite cursor; retired JSON/JSONL paths are no longer runtime inputs.
- **Native-only activity counts** — interval message counts now filter `chat.db` to `service = 'iMessage'`, excluding SMS/RCS rows.

### v7.3 (2026-06-27)
- **Native Messages counts** — message activity is read from the local Messages database; the retired BlueBubbles credential/API is no longer used.
- **Retired health panel removed** — removed the BlueBubbles server/watchdog backend, API route, HTML panel, and refresh loop after the native iMessage migration completed.

### v7.2 (2026-05-01)
- **Next Run column on Services panel** — `/api/services` now returns `next_run` (ISO UTC) and `schedule` kind (`interval`, `calendar`, `keepalive`, `watch`, `runonce`) per service. Frontend renders absolute time + relative offset for scheduled jobs, and friendly labels for non-scheduled types.

### v7.1 (2026-03-10)
- **Downsampling data loss fix** — `_downsample_hourly` (used for 30d view) was dropping activity deltas and cron job entries from non-kept snapshots, causing 30d to show fewer cron runs/messages than 7d. Now merges activity counts and `cron_jobs` from dropped snapshots into the kept one per hourly bucket.
- **Utilization gauges auto-hide** — replaced "No utilization data" banner with silent auto-hide when utilization is null (e.g., expired OAuth token), consistent with all other dashboard sections.

### v7 (2026-03-09)
- **Gateway sessions.usage RPC integration** — new `/api/gateway-usage` endpoint calls `openclaw gateway call sessions.usage --json` with 5-minute cache. Provides per-session tokens, costs, tool usage, and model split.
- **New charts** — Cost Over Time (stacked bar by cost type), Model Split (doughnut: Opus/Sonnet/etc.), Tool Usage (horizontal bar by tool name). All powered by gateway RPC, all filtered by selected time range, all auto-hide when no data.
- **Time-range filtering for gateway data** — gateway RPC returns all-time data; charts and stat cards now filter client-side by `currentHours` cutoff. Daily arrays filtered by date, sessions filtered by `activityDates`, model/tool usage re-aggregated from matching sessions.
- **Stat cards auto-hide** — each card only appears when its value is non-zero for the selected time range. Shows "No Activity" placeholder when all values are zero.
- **Enhanced stat cards** — Total Cost ($), Sessions count (with tool calls). Gateway data preferred; falls back to snapshot-based stats when unavailable.
- **Parallel data fetch** — `refresh()` now fetches snapshot data and gateway RPC in parallel via `Promise.all` for faster load.
- **Control UI pairing** — added `gateway.controlUi.allowedOrigins` for Tailscale URL access to OpenClaw Control UI dashboard.

### v6 (2026-03-09)
- **Empty chart auto-hide** — all charts (Utilization, Tokens by Job, Token Usage, Activity) hide entirely when they have no data, instead of rendering empty/placeholder content
- **Token Usage adaptive bucketing** — now uses hourly/12h/daily buckets matching Activity chart. Claude Code data only shown at 7d/30d (daily ccusage lacks sub-day granularity)
- **Token Usage full-width** — expands to span both grid columns when Tokens by Job is hidden
- **Removed Cron Duration Trends chart** — replaced by inline trend column in cron table
- **Removed stale root copy** — `openclaw/usage-dashboard.py` deleted; canonical source is `openclaw/bin/usage-dashboard.py`

### v5 (2026-03-08)
- **Claude Code usage integration** — `ccusage-push.sh` runs on MacBook every 30 min and pushes daily token data to the Mini via scp. Dashboard merges the per-host `ccusage-*.json` files alongside OpenClaw snapshot data.
- **OpenClaw + Claude Code gauges** — replaced Extra Credits gauge with two separate gauges showing each source's share of combined token usage (OpenClaw orange, Claude Code blue)
- **Token Usage Over Time rework** — chart now shows OpenClaw vs Claude Code stacked bars (daily buckets) instead of input/output split
- **LaunchAgent** — `ai.openclaw.ccusage-push` on MacBook (30-min interval), uses `npx ccusage daily --json --breakdown --offline`

### v4 (2026-03-08)
- **Input token derivation** — `input_tokens` from OpenClaw is misleadingly small (counts turns); now derived as `total - output` in both snapshot script and dashboard render
- **Gauge cleanup** — 7-Day gauge uses `seven_day_opus` when available, falls back to `seven_day`; Sonnet gauge hidden unless it has active usage
- **Duration chart fixes** — timestamps converted from epoch ms to ISO for Chart.js; deduped to last run per job per day; filtered by selected time range; series sorted chronologically to prevent line doubling
- **Human-readable cron IDs** — all UUID-based job IDs renamed (e.g., `743db947...` → `datenight-apr-italian`); run state files and history JSONL updated to match

### v3 (2026-03-08)
- **BB message counts** — snapshot queries BlueBubbles API for sent/received iMessage counts
- **Delivered column** — cron table shows ✓/✗ for delivery status
- **Activity bar chart** — replaced sparse line chart with hourly-bucketed stacked bars
- **Adaptive buckets** — Activity and Token Usage charts scale bucket size by time range
- **Backfill filtering** — `_backfill` entries excluded from 6h/24h views
- **Historical backfill** — BB message history loaded for Feb 1 – Mar 7, 2026

### v2 (2026-03-07)
- **Full rebuild** — SVG utilization gauges, resolved hex colors, cron table
- **Fixed snapshot parser** — reads `usage.input_tokens` from nested cron JSONL
- **Fixed runtime log parser** — matches tslog format (`_meta.logLevelName`, positional keys)
- **Staleness detection** — warns when data > 30 min old
- **Error banner** — shows on fetch failure

### v1 (pre-2026-03-07)
- Original implementation. Only utilization chart barely visible, all other charts dead.

---

## Gateway sessions.usage RPC (v7 plan)

Discovered 2026-03-09. The gateway exposes a WebSocket RPC method `sessions.usage` that returns rich per-session usage data—far more detailed than the interval SQLite cron-run snapshots and runtime-log parsing used for the activity history.

### How to query

```bash
openclaw gateway call sessions.usage --json --timeout 30000
```

Returns all sessions (currently ~50) with no date filtering (filter client-side). Also available: `usage.cost` for daily totals only.

### Response structure

```
{
  totals:     { input, output, cacheRead, cacheWrite, totalTokens, totalCost, ...perCostType }
  sessions:   [{ sessionId, agentId, channel, chatType, origin, model, usage: {
                   durationMs, firstActivity, lastActivity, activityDates,
                   dailyBreakdown, dailyMessageCounts, dailyLatency, dailyModelUsage,
                   messageCounts: { total, user, assistant, toolCalls, errors },
                   toolUsage: { totalCalls, uniqueTools, tools: [{ name, count }] },
                   modelUsage: [{ provider, model, count, totals }],
                   latency: { count, avgMs, p95Ms, minMs, maxMs },
                   input, output, cacheRead, cacheWrite, totalTokens, totalCost
                 }}]
  aggregates: {
    messages:      { total, user, assistant, toolCalls, errors }
    tools:         { totalCalls, uniqueTools, tools: [{ name, count }] }
    byModel:       [{ provider, model, count, totals }]
    byProvider:    [{ provider, count, totals }]
    byAgent:       [{ agentId, totals }]
    byChannel:     [{ ... }]
    latency:       { count, avgMs, p95Ms, minMs, maxMs }
    dailyLatency:  [{ date, count, avgMs, p95Ms, minMs, maxMs }]
    modelDaily:    [{ date, provider, model, tokens, cost, count }]
    daily:         [{ date, tokens, cost, messages, toolCalls, errors }]
  }
}
```

The dashboard normalizes current `tokens`/`cost` daily fields to stable
`totalTokens`/`totalCost` aliases while retaining compatibility with the older
expanded daily schema. The detailed input/output/cache split remains available
in the all-time root `totals`; current date-scoped daily rows expose aggregate
tokens and cost.

### What this unlocks for the dashboard

**Existing charts — improved data quality:**

| Chart | Current Source | Gateway RPC Improvement |
|-------|---------------|------------------------|
| Token Usage Over Time | `aggregates.daily` | Captures all sessions (cron + ad-hoc + DM conversations), including cache tokens |
| Tokens by Job | SQLite `cron_run_logs.total_tokens` | `sessions[].usage.totalTokens` — per-session totals with cache breakdown, not just cron |
| Stat cards (Total Tokens) | SQLite cron-run interval sums | `totals` — accurate input/output/cacheRead/cacheWrite with cost |
| Stat cards (Errors) | Runtime log grep | `aggregates.messages.errors` — structured error count |

**New charts (implemented in v7):**

| Chart | Data Source | Status |
|-------|------------|--------|
| **Cost Over Time** | `aggregates.daily[]` filtered by cutoff | DONE — component stack for expanded rows; aggregate total for current rows |
| **Model Split** | `aggregates.modelDaily` filtered by cutoff | DONE — date-scoped doughnut chart |
| **Tool Usage** | `sessions[].usage.toolUsage` re-aggregated from filtered sessions | DONE — horizontal bar chart |
| **Cache Efficiency** | `totals.cacheRead` vs `totals.cacheWrite` vs `totals.input` | DEFERRED — stretch goal |
| **Session Activity** | `sessions[].usage.durationMs`, `firstActivity`, `lastActivity` | DEFERRED — stretch goal |

**Stat cards — new or improved:**

| Card | Source | Status |
|------|--------|--------|
| Total Cost | `aggregates.daily` summed by cutoff | DONE — auto-hides when $0 |
| Sessions | Filtered `sessions.length` | DONE — shows tool call count in sub |
| Total Tokens | `aggregates.daily` summed by cutoff | DONE — includes cache tokens |
| Errors / Gateway Restarts / Cron / Messages | Snapshot data | DONE — all auto-hide when zero |

### Implementation status

1. **`/api/gateway-usage` endpoint** — DONE. Shells out to `openclaw gateway call sessions.usage --json`, caches result for 5 minutes via `_gw_usage_cache` with threading lock. Loads secrets from `~/.openclaw/.secrets-cache` for gateway auth.
2. **Frontend parallel fetch** — DONE. `refresh()` calls `fetchData()` and `fetchGatewayUsage()` in parallel via `Promise.all`.
3. **Stat cards upgraded** — DONE. All cards auto-hide when zero. Gateway-powered: Total Tokens, Total Cost, Sessions (with tool calls). Snapshot-powered: Cron Runs, Messages, Errors, Gateway Restarts. Falls back to "No Activity" placeholder when all are zero.
4. **New charts** — DONE. Cost Over Time (component stack for expanded rows, aggregate total for current rows), Model Split (date-scoped `modelDaily` tokens), Tool Usage (horizontal bar: call counts per tool). All filtered by time range and auto-hide when no data.
5. **Time-range filtering** — DONE. Gateway RPC returns all-time data. Client filters daily and model-daily arrays by date; session activity remains the fallback for gateways without date-scoped model totals.
6. **Stretch goals** — DEFERRED. Cache Efficiency gauge and Session Activity timeline/heatmap.

### Known issues this resolves

- ~~**Agent run counting** — Gateway doesn't log agent session start/stop events; count stays 0~~ → `sessions.length` from RPC
- ~~**Response latencies** — No structured timing data available from gateway~~ → `aggregates.latency` and `aggregates.dailyLatency`
- ~~**Per-model token attribution** — Anthropic Usage API doesn't always return `seven_day_opus` separately~~ → `aggregates.modelDaily` gives exact date-scoped per-model tokens

---

## Known Issues / Future Work

- **Midnight log gap** — Log entries between last snapshot of day and midnight are lost
- **OAuth refresh dependency** — A failed collection displays an operational category and last successful request when known. An attended `oauth-refresh.sh --login` can replace an incomplete enterprise entry. Unattended refresh requires a complete credential. `ai.openclaw.oauth-refresh` normally renews `~/.openclaw/.anthropic-oauth-cache` every 6 hours; `usage-token-push` is retired.
- **Cron dedup** — If state file is reset, historical records are re-counted
