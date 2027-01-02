# LaunchAgents

The Mac Mini inventory was checked against installed plists and loaded jobs on
January 1, 2027. For other hosts, use the host-specific sections and verify
the live job on the target Mac before deployment.

Most tracked plists live in [openclaw/launchagents/](launchagents/) or
[launchagents/](../launchagents/). Some jobs have separate installers.
The [Codex task title watcher](#codex-task-title-cleanup) lives entirely
in the Mini user's Library. A dotfiles pull will not reinstall it.

### Retired Resy Notify improvements

The December 12 dinner window has closed. The Mini has
`ai.openclaw.resy-notify-improve` disabled and unloaded. Its tracked plist
remains for reference. Do not bootstrap it during routine sync. See
[RESY-NOTIFY.md](RESY-NOTIFY.md) for the original limits.

### Cabin shared-magazine nightly deploy (November 1, 2026)

`ai.openclaw.cabin-public-deploy` is Mini-only and attended-installed from the
cabin repo (`scripts/launchd/`), not from `launchagents/` here. It runs at 03:40
Mini local time with `ProcessType Background`. `~/.openclaw/bin/cabin-public-nightly`
resets a dedicated checkout (`~/.openclaw/cabin-public/repo`) to `origin/main`
and runs `scripts/deploy-public.sh --if-changed`, which rebuilds the issues in
`public-issues.json` and uploads to the Access-protected Cloudflare Pages site
only when the result changed. It uses no 1Password, never touches the live
magazine checkout, and fails closed, leaving the last good site up. Private state
is a 0600 `~/.local/state/cabin-public-deploy/status.json`; logs are
`~/.openclaw/logs/cabin-public-deploy.log` and `.err.log`.

Health: the morning briefing (`cabinDeploy`) and the weekly report read the status
file through `bin/cabin-public-deploy-status.py` and surface a failed, missing,
unreadable or 36-hour-stale result. The weekly report also flags an unloaded
agent. No gateway or other LaunchAgent reload is needed. See
[the helper contract](bin/README.md#gateway--maintenance).

### Retired daily security advisory cache (disabled November 8, 2026)

**Disabled by Dylan on November 8, 2026.** The security advisory LaunchAgent
is unloaded and launchctl-disabled on the Mini. Its canonical and installed plists
have `Disabled=true` and no `StartCalendarInterval`. Do not re-enable during sync.
Existing collector code/state is retained for explicitly requested manual use only.
Dylan's 08:00 briefing now performs bounded vulnerability-news research itself;
it neither invokes this collector nor reads its review cache.

Historical collector configuration (no longer scheduled):

`com.dylanbochman.security-advisories` is attended-installed on the Mini only.
It previously ran at 00:15 Mini local time (America/New_York), using Homebrew Python and
`~/.local/libexec/security-advisory-collector.py`. The dated inventory argument
must be updated after an attended resurvey; it does not silently refresh hosts.
State/logs are private under `~/.local/state/security-advisories/`. The process
is locked, bounded to 30 minutes per pass and has no direct notification/remediation path.
Private checkpoints retain validated discovery batches and successful reviews
across interruptions. At 24 minutes it stops starting new work; incomplete
discovery reports paused without replacing the published cache. With the deployed
`--continue-pending` flag, at most twelve passes run per local 00:15 window, with
60-second gaps, a persisted allowance, and stops on no progress or non-timeout
failure. There is no KeepAlive retry loop or added schedule. Each pass still has
a 96-review cap; discovery uses 20-item batches and retries a model timeout
once. Verification can correct an invalid evidence citation once within that
same two-attempt budget; the citation validator remains strict. Operator
termination stops continuation. The briefing reads only the
published cache, never checkpoints, and reports continuation caps/stalls.
Unknown reviews use 24/48/96/168-hour bounded backoff, with publisher evidence
probes on each collection and immediate eligibility for changed advisory, inventory,
or fetched source content. Evidence-gap and next-check metadata remain in the cache.
Dylan's existing 08:00 briefing reads its cached result. No gateway restart,
finance/forecast timing change, or other LaunchAgent reload is required. Only
this LaunchAgent needs reloading when its continuation arguments change.
The briefing now shows outstanding findings only, excluding `not_applicable`
and exact snapshots covered by private attended-resolution receipts. Receipt
validation never changes the collector's cache, backlog or daily pass allowance;
new assessments invalidate old receipts. See the collector contract below for
the explicit import and seven-day expiry. No completed-maintenance recap is sent.
See [the collector contract](bin/README.md#gateway--maintenance) for verification,
backlog, freshness and delivery limitations. Run `--status` for a cache-only check.

November 1 repair: the incident index now has a bounded 4 MB / 2,500-incident
allowance; other sources retain the 1 MB ceiling. The collector uses
`openai/gpt-6.1-sol` through existing local inference after the previous model
pin became unavailable. Dylan's briefing displays monitoring failures, stale
results and outdated observations independently of urgent advisory findings.
The schedule and continuation limits are unchanged.

### Temporary runner readiness watch (October 21, 2026)

`com.dylanbochman.github-runner-readiness` remains loaded on the Mini.
The seven-day watch for website PR #339 has ended. Hourly launches respect
the recorded terminal state in `~/.local/state/github-runner-readiness/`.
Preserve that state. See [the helper contract](bin/README.md#gateway--maintenance)
for the read-only status check, notification limits and retirement command.

October 12 usage-dashboard reporting repair requires only the
`ai.openclaw.usage-dashboard` reload after deploying its shared triage validator.
No gateway, Messages, or household service reload is needed.

## Mac Mini — Long-Running Services (KeepAlive)

The Mini gateway runs OpenClaw `2026.12.18` on official Node `24.24.0`.
Use the [December 23 verification command](plans/openclaw-upgrade-2026-12-23.md#read-only-verification)
to check the actual process, listener, launch chain and required skills.
Keep the side-by-side `24.22.1` installation for the standalone Codex CLI
and remaining helpers that select it directly. The magazine retains its
separate `22.23.4` runtime. See the [October activation record](plans/dependency-maintenance.md#node-security-rollout--2026-10-21-deployed-with-explicit-gaps)
for the earlier host inventory.

The December cutover preserved the generated service wrapper and app launch
chain. Schedule a separate window to review environment-file validation,
the 20-second stop timeout and stderr routing. The
[migration record](plans/openclaw-upgrade-2026-12-23.md#evidence-and-remaining-checks)
explains the 330-second drain budget and service checks.

TLS maintenance (2026-10-20): the gateway FDA wrapper now selects the maintained
Homebrew CA file and clears conflicting inherited Node trust flags; Nest's
clean environment also selects that file for gRPC. Long-running clients may
cache TLS contexts, so package updates alone are insufficient. Use the gateway's
cooperative drain and activation verifier for its restart, and verify the exact
dependent services afterward. Finance's SIGTERM handler now delegates shutdown
to another thread to avoid a serving-loop deadlock. See
[the incident record](plans/dependency-maintenance.md#emudhra-tls-incident-response--2026-10-20)
for deployed versions, backups, verification, and remaining limits. No schedules
or LaunchAgent plists changed during this remediation.

| Label | Program | Port | Description |
|-------|---------|------|-------------|
| `ai.openclaw.gateway` | `OpenClawGateway.app` wrapper | — | OpenClaw gateway (core agent runtime, SQLite cron scheduler, native `imsg` channel) |
| `ai.openclaw.nest-dashboard` | `nest-dashboard.py` | 8550 | Nest thermostat history dashboard |
| `ai.openclaw.usage-dashboard` | `usage-dashboard.py` | 8551 | AI usage, gateway, and native iMessage health dashboard |
| `ai.openclaw.dog-walk-dashboard` | `dog-walk-dashboard.py` | 8552 | Manual walks, archived maps and Wi-Fi return status |
| `ai.openclaw.roomba-dashboard` | `roomba-dashboard.py` | 8553 | Roomba state and command dashboard |
| `ai.openclaw.cat-dashboard` | `cat-dashboard.py` | 8554 | Cat Care status, schedule verification and activity history |
| `ai.openclaw.cabin-magazine` | `scripts/serve.js` | 8555 | Cabin Magazine server with shared SQLite checklist and observation state |
| `ai.openclaw.tasks-dashboard` | `tasks-dashboard.py` | 8556 | Julia-following shared tasks, calendar-month chores, and idempotent vacancy-driven close-out resets |
| `ai.openclaw.health-dashboard` | `~/.openclaw/health-dashboard/app/health-dashboard.py` | 8557 | Health dashboard with a separately installed plist |
| `ai.openclaw.home-dashboard` | `home-dashboard.py` | 8558 | Home Control Plane dashboard and provider status API |
| `ai.openclaw.financial-dashboard` | `serve_dashboard.py` | 8585 | Canonical financial dashboard and owner-aware forecast baseline source |
| `ai.openclaw.forecast-dashboard` | `serve_forecast_dashboard.py` | 8586 | Forecast dashboard and five-minute live projection snapshot |
| `com.dylanbochman.family-album` | `~/repos/family-album/server.py` | 38445 | Family album server with a separately installed plist |
| `ai.openclaw.ring-event-listener` | `ring-event-listener-wrapper.sh` | — | Sole Ring FCM ingress, bounded recent-history reconciliation, home-event publication, direct dings, and a narrow local dog-walk signal |
| `ai.openclaw.dog-walk-automation` | `dog-walk-automation-wrapper.sh` | — | Manual walk inbox, Wi-Fi returns, history and docking through the shared Roomba controller |
| `ai.openclaw.nest-event-listener` | `nest-event-listener-wrapper.sh` | — | Multi-camera Nest SDM Pub/Sub consumer and durable shadow outbox |
| `ai.openclaw.nest-activity-reviewer` | `nest-activity-reviewer-wrapper.sh` | — | Cabin-only image-grounded commentary over explicit iMessage RPC bridge transport, hard-limited to one send attempt/hour |
| `ai.openclaw.cabin-entry-verifier` | `cabin-entry-verifier-wrapper.sh` | — | Ordered Cabin Ring driveway → front-door consumer; exact Kitchen stills at +30/+60 seconds, ephemeral media, fixed positive confirmation |
| `ai.openclaw.reachy-gateway-tunnel` (disabled rollback) | `ssh -R` | Reachy loopback 18789 | Legacy direct Mac-mini tunnel, retained as `ai.openclaw.reachy-gateway-tunnel.plist.disabled` and never loaded beside the MBP relay |

### Cabin Magazine Login Persistence

`ai.openclaw.cabin-magazine` must have an installed copy at
`~/Library/LaunchAgents/ai.openclaw.cabin-magazine.plist` on the Mac Mini.
Loading the tracked plist directly from `openclaw/launchagents/` supervises the
current process but does not install it in the normal login startup directory.
`RunAtLoad` and `KeepAlive` start and supervise the service after `dbochman`
logs into the GUI session; this is not a system daemon running before login.

The October 16 persistence repair installs an identical copy of the existing
definition without bootout, bootstrap, kickstart, or a process restart. The
currently loaded job may still report the repository path until the next login.
The October 21 security activation subsequently changed the Node 22 path to the
verified official 22.23.4 runtime and reloaded the installed agent. The working
directory, port 8555, and runtime state remain unchanged. The `cabin-serve` tmux
preview on port 4173 is separate and is not
required for Julia's magazine. Future plist changes need an attended deployment;
updating the repository alone does not refresh this installed copy.

After the planned reboot and GUI login, check `launchctl print
gui/$(id -u)/ai.openclaw.cabin-magazine` for a running job loaded from the
installed path, and `curl -fsS http://127.0.0.1:8555/api/health` for healthy
service. Verify a magazine page without writing checklist or capture data.
See [Cabin Magazine](CABIN-MAGAZINE.md) for state and recovery paths.

### Nest Event Listener and Cabin Reviewer

The production [Nest OAuth split](NEST-OAUTH.md) leaves snapshot collection and
event ingestion on their conventional credentials. After the November 3 cutover,
the reviewer, entry verifier, and home-event camera worker select `nest-agent`
through protected `nest-agent/routing.json`. The managed pull installs routing
dependencies before callers and reloads affected workers when the routing
module changes. It never enrolls credentials or enables the switch.

`ai.openclaw.nest-event-listener` is a Mac Mini service with one pull
subscription covering the authorized Cabin and Crosstown cameras. It remains
shadow-only: motion/person deliveries are validated,
deduplicated in protected SQLite, and acknowledged after the durable commit;
the listener itself produces no image or notification. The wrapper reads a dedicated owner-only
service-account file, runs a frozen venv, sanitizes its environment, and never
invokes `op`, `gcloud`, or a package installer.

`ai.openclaw.nest-activity-reviewer` is an independent consumer of that shadow
outbox. Only exact Kitchen/Cabin events may trigger a fresh live frame and
stateless OpenClaw vision request. Empty or uncertain frames are silent;
meaningful observations may produce a text-only iMessage after a send slot is
durably reserved. The rolling cap is one send attempt per hour across restarts,
and send failures also consume the slot. Delivery uses a bounded `imsg rpc`
request with explicit bridge transport and requires a validated receipt; it
does not fall back to AppleScript. Privacy-safe analysis metadata and the last
delivery error code remain available for diagnosis without persisting the
description, message, target, receipt, or image. Capture is additionally
allowed only when canonical cached presence is fresh and says
`confirmed_vacant`, followed by a side-effect-free live Cabin network
observation; occupied, stale, ambiguous, or failed presence checks remain
shadow. Presence is rechecked before delivery. Crosstown never captures,
analyzes, or sends. Temporary frames are owner-only and deleted after analysis.

Initial config, credential materialization, venv creation, and LaunchAgent
bootstrap are attended deployment steps. Reviewer baseline initialization and
bootstrap are separately attended so old outbox rows cannot activate it. Daily
dotfiles pulls update and reload either job only after its installed plist
exists. See
[`NEST-EVENTS.md`](NEST-EVENTS.md) for the cloud IAM contract, protected
runtime layout, checks, and rollout gates.

### Ordered Cabin Entry Verifier

`ai.openclaw.cabin-entry-verifier` is independent of the Nest Pub/Sub event
path. Its future-only home-event consumer requires live Cabin Ring activity at
`driveway`, followed within five minutes by `front_door`; either event alone
is inert. The front-door timestamp schedules exact Kitchen stills at +30 and
+60 seconds. Normal sequences require canonical confirmed vacancy at the
front-door trigger. An operator may arm one short-lived attended canary for the
next complete sequence while the Cabin is occupied.

Frames remain mode `0600` and are deleted after both strict person-visible
checks. Durable state contains only timing, booleans/confidence, counters,
results, notification state, and sanitized errors. A positive pair reserves
one fixed text notification before using explicit `imsg rpc` bridge transport;
there is no image delivery or model-authored prose. The service is
attended-install only: routine pulls may refresh it only after its plist
already exists, and cannot initialize its state, register its consumer, arm a
canary, or bootstrap it.

The cabin verifier retries a busy or locked SQLite delivery claim or pending
job read once after 250 ms. The claim is transactional. The verifier never
retries a capture, analysis, message or whole cycle on a database error.
Persistent locks and other SQLite errors still exit for launchd recovery.
The log uses fixed error codes without statements or event data.

### Retired Ola bridge

Ola was fully retired on October 25, 2026. The public route and Funnel grant,
MCP connection, heartbeat routine, local hook, and cached credentials have
been removed or disabled. The bridge's installed files and tracked deployment
handling were removed; routine pulls must not recreate it. The gateway was
restarted and its former hook returned HTTP 404. The owner confirmed provider
revocation and termination. See [OLA.md](OLA.md) for verification and history.

### Reachy Mini Gateway Tunnel

See [`REACHY.md`](REACHY.md) for the canonical end-to-end architecture,
deployed voice and continuity behavior, verification, and rollback runbook.

The Wireless Reachy Mini at `192.168.165.129` runs ClawBody locally. Keep
`gateway.bind` set to `loopback`. The preferred always-on path uses two SSH
LaunchAgents on the Crosstown MBP: `ai.openclaw.reachy-gateway-upstream`
forwards MBP loopback port `28789` to the Mac mini gateway's loopback port
`18789`, and `ai.openclaw.reachy-gateway-relay` publishes that upstream only as
`127.0.0.1:18789` on Reachy. The legacy
`ai.openclaw.reachy-gateway-tunnel` is retained as a rollback configuration but
must stay under a `.plist.disabled` filename and not run at the same time
because both reverse tunnels claim the same Reachy loopback port. Keep
AC-powered system sleep disabled on the relay MBP
(`sudo pmset -c sleep 0`); display sleep and battery sleep may remain enabled.

The relay uses the dedicated `~/.ssh/openclaw-reachy` key on the Crosstown MBP;
its public key must be present in
`pollen@192.168.165.129:~/.ssh/authorized_keys`. ClawBody's owner-only `.env` on
the robot should use `OPENCLAW_GATEWAY_URL=ws://127.0.0.1:18789` and the same
`OPENCLAW_GATEWAY_TOKEN` held in the Mac mini's protected secrets cache. Verify
the path without printing credentials:

```bash
ssh dbochman@100.107.209.85 'launchctl print "gui/$(id -u)/ai.openclaw.reachy-gateway-upstream" | grep -E "state =|pid =|last exit code"'
ssh dbochman@100.107.209.85 'launchctl print "gui/$(id -u)/ai.openclaw.reachy-gateway-relay" | grep -E "state =|pid =|last exit code"'
ssh dbochman@100.107.209.85 'ssh -i ~/.ssh/openclaw-reachy -o BatchMode=yes -o IdentityAgent=none pollen@192.168.165.129 "curl -fsS http://127.0.0.1:18789/health"'
```

The `reachy-control` skill uses `reachyctl` on the Mac mini, where the
owner-only `~/.openclaw/reachy-control-relay` file contains the exact Crosstown
MBP SSH alias. The validated command is relayed to the MBP's installed
`reachyctl`, which invokes `/home/pollen/clawbody/bin/clawbody-control` over the
dedicated Reachy SSH identity. With no relay file, `reachyctl` connects directly
to Reachy, which is the MBP's configuration and the rollback behavior. The
robot-side client talks only to ClawBody's mode-`0600` Unix socket; no robot
control port is exposed on the LAN. Use `reachyctl status` as the read-only smoke
test after a ClawBody restart.

ClawBody's default `REACHY_VOICE_MODE=direct` keeps a persistent
`gpt-realtime-2.1-mini` Cedar session for ordinary conversation. The Realtime
model receives the live `SOUL.md` plus the expiring continuity capsule through
the plugin's `reachy.continuity.context` RPC. That RPC does not start an OpenClaw
agent or model turn. Native Realtime audio is held behind a 220 ms pre-roll buffer,
then streamed into Reachy's required `(frames, 2)` float32 stereo layout.

ClawBody supports a local openWakeWord `Hey Claude` gate. When enabled and the
gate is sleeping, microphone frames stay on Reachy and are not forwarded to the
Realtime session. Saying “Hey Claude” opens a 10-second window in which speech
must *start*; the utterance itself has no 10-second limit. Once a reply finishes,
Reachy remains open for a 20-second follow-up window before requiring the wake
phrase again. `reachyctl status` reports the current `wake_word_state`.

The pinned `hey_claude.onnx` model is bundled with ClawBody. On Reachy's Python
3.12 ARM runtime, install openWakeWord without dependencies because its unused
Linux `tflite-runtime` declaration has no compatible wheel; the existing ONNX
runtime is used instead:

```bash
/venvs/apps_venv/bin/pip install --no-deps openwakeword==0.6.0
```

The gate is currently disabled with `REACHY_WAKE_WORD_ENABLED=false`; Dylan uses
Reachy's microphone mute control as the conversation gate. To opt back in, set
the value to `true`. The configured threshold is `0.5`, with initial and follow-up
timeouts of 10 and 20 seconds respectively.

The direct voice `microphone` tool and owner-only `reachyctl mute|unmute`
commands set Reachy's daemon-managed input volume to zero or restore its last
nonzero value. Mute holds a bowed quiet pose with folded antennas and suspends
face tracking. After the pose settles, only the antenna motors relax; moving
both antennas by about 14 degrees for roughly 300 ms after they establish a
stable relaxed baseline unmutes Reachy physically. Natural relaxation drift is
ignored. Unmute returns to neutral and restores idle tracking. Reachy's UI and
a trusted remote OpenClaw channel remain recovery paths.

The direct voice model has local movement, camera, emotion, dance, and preset
tools. Requests needing OpenClaw skills, external/current data, messages, files,
browser work, home control, bookings, purchases, or durable memory call
`ask_openclaw`; only those delegated requests enter `agent:main:reachy`. Set
`REACHY_VOICE_MODE=openclaw` to restore the previous full-response OpenClaw/TTS
path as a compatibility fallback.

The control socket exposes `reachyctl speak` for proactive speech from cron or
other OpenClaw sessions. Every external camera, movement, dance, emotion, and
speech command acquires an exclusive control lease: direct Realtime output and
microphone forwarding pause, OpenClaw owns the physical robot until the command
finishes, and control then returns to direct voice.

While generated speech is playing, ClawBody suppresses microphone forwarding for
the PCM clip's measured duration plus a short tail. This prevents Reachy's speaker
from being transcribed as a new user utterance and creating an echo-response loop.

After speech stops, Reachy holds its visible thinking pose until the first native
Realtime audio reaches the queue. Delegated OpenClaw tool calls retain the pose
while skills run. Logs record transcription-ready, first-direct-audio, and first
speaker-push latency.

Daemon face tracking is speech-gated. It runs with a strong tracking weight only
between Realtime's `speech_started` and `speech_stopped` events, then returns to
weight `0.25` for subtle idle awareness while leaving OpenClaw's look, emotion,
and built-in dance moves in control of the head.
Manual tracking toggles are intentionally not part of the OpenClaw skill.

The control socket exposes the complete live Pollen Robotics preset catalogs through
`reachyctl presets`. Official emotion presets play their recorded motion and bundled
vocalization; `dance1`, `dance2`, and `dance3` are the vocalized dance presets. The
separate official dance library is motion-only, and the six dependency-free built-in
dances remain available as fallbacks.

Delegated requests use the exact OpenClaw session key `agent:main:reachy`, pinned
to `openai/gpt-5.4-mini`; the global default remains `openai/gpt-5.6-sol` for
messaging and every other session. The live `SOUL.md` treats only that authenticated
internal embodiment session as full trust, with Dylan-equivalent action permissions,
while retaining normal trusted-contact checks for messaging channels.

The `reachy-continuity` plugin bridges only `agent:main:reachy` and Dylan's exact
iMessage DM. Its trusted `before_prompt_build` hook injects an owner-only capsule
containing at most 12 four-hour semantic summaries plus explicit 24-hour handoffs.
OpenClaw turns are summarized asynchronously by the plugin. Non-delegated direct
voice turns are summarized asynchronously on Reachy and appended through the
plugin's `reachy.continuity.append` RPC, so neither path delays spoken replies.
The plugin also exposes SOUL/capsule snapshots only through authenticated gateway
RPC. It derives agent-turn source identity from the runtime session key, exposes
handoff tools only in the two configured sessions, consumes handoffs by exact ID,
and blocks Reachy durable-memory writes unless the current turn explicitly asks
to remember or save the information. New deployments start with an empty capsule;
raw transcripts are never persisted.

The `reachy-continuity` skill is policy and operating guidance; it is not a
Workshop-installed enforcement boundary. Its canonical source is
`openclaw/skills/reachy-continuity`, while the gateway-enforced plugin source is
`openclaw/plugins/reachy-continuity`. Verify the live hooks and gateway methods
with runtime inspection:

```bash
ssh dylans-mac-mini 'openclaw plugins inspect reachy-continuity --runtime --json'
```

The plugin is a full gateway plugin, so the CLI's `plugins validate` command for
simple `defineToolPlugin` entries does not apply. Run its bundled checks with
`npm run verify` from the deployed plugin directory.

### Financial Dashboard LaunchAgents

The financial dashboard services are Mac Mini services, not laptop services. Before installing, bootstrapping, stopping, or starting these plists, confirm the target host:

```bash
ssh dylans-mac-mini 'hostname -s; whoami; echo HOME=$HOME'
```

Expected target context is the Mac Mini user `dbochman` with `HOME=/Users/dbochman`. Do not bootstrap `ai.openclaw.financial-dashboard`, `ai.openclaw.finance-refresh`, `ai.openclaw.forecast-dashboard`, or `ai.openclaw.forecast-ledger-capture` on Dylan's laptop just because the dotfiles checkout is local there.

`ai.openclaw.financial-dashboard` depends on the Python environment at:

```bash
/Users/dbochman/repos/financial-dashboard/venv/bin/python3
```

The venv should be built from the currently installed Homebrew Python, not the Command Line Tools Python shim. The Mini baseline as of 2026-06-27 is Python 3.14.3 with OpenSSL 3.x and the dependencies from `~/repos/financial-dashboard/requirements.txt` installed. A Homebrew minor-version removal can leave `venv/bin/python3` as a broken symlink even while an already-running dashboard appears healthy; rebuild the venv before restarting the service when that happens. Verify it on the Mini with:

```bash
ssh dylans-mac-mini 'cd ~/repos/financial-dashboard && ./venv/bin/python3 -c "import sys, ssl, yaml, requests; from playwright.sync_api import sync_playwright; print(sys.version.split()[0]); print(ssl.OPENSSL_VERSION); print(yaml.__version__); print(requests.__version__)"'
```

The paired forecast dashboard service runs from `~/repos/Financial Advisor` with `/usr/bin/python3` and reads the financial dashboard through `http://127.0.0.1:8585` first, with `http://dylans-mac-mini:8585` as a fallback.

The data flow is intentionally one-way:

```text
daily 06:15 finance refresh -> Plaid sync + income-source scan -> finance.db -> 8585 /api/forecast-baseline
                           -> crypto holdings sync -> local non-secret cache -> 8586 public-price valuation
                           -> 8586 current snapshot (5 min cache) -> browser projection inputs

daily post-sync aggregate capture -> 8586 forecast ledger -> annual forecast/actual checkpoints
```

`8586` never reads `finance.db`, Plaid tokens, or the OpenClaw secrets cache directly. It promotes only the reconciled, owner-aware aggregate contract returned by `8585`.
Version 7 adds `implementation_holdings`: a safe, account-free instrument aggregate that exactly reconciles to the deployable depository and taxable-brokerage allocation and geography rows. Forecast can show it above implementation candidates only when it is `ok`; country-level instructions still use `equity_geography_by_location` and remain withheld when reconciliation or direct-position treatment is incomplete.

That contract includes the broad portfolio allocation and a separately gated
U.S./international equity-geography map. If geography is incomplete, Forecast
must expose a review state rather than infer a country split or issue an equity
trade instruction.

`ai.openclaw.finance-refresh` runs daily at 6:15 AM local time and invokes the existing cache-only source wrappers sequentially: Plaid first, then crypto. Each component gets one retry, retains its own lock and protected status file, and contributes only operational metadata to the combined mode-`0600` status at `~/.openclaw/finance-refresh/status.json`. The LaunchAgent never invokes `op`; a partial source failure does not prevent the other source from refreshing, but the combined job exits nonzero so monitoring sees the degradation.

The Usage dashboard reads the existing aggregate receipts and reports Plaid, crypto and ledger outcomes separately. Plaid child output is suppressed. Recognized operational codes such as `NO_ACCOUNTS` are carried in the failure reason. The scheduled retry and ledger order are unchanged.

The Plaid component uses the protected credential and Item-token caches directly, exits nonzero when any Item fails, and writes `~/.openclaw/financial-dashboard/plaid-sync-status.json`. Each successful run also refreshes local `INCOME_*` source candidates; candidates are not sync failures, but they keep the forecast baseline in `review` until resolved. The crypto component uses a dedicated Python 3.11+ venv and protected local Coinbase/Etherscan credentials to refresh `~/.openclaw/forecast-dashboard/crypto-holdings.json`; its status file and cache are mode `0600`. It preserves the last known-good cache when a source fails. A local `~/.openclaw/forecast-dashboard/crypto-sync-config.json` may set `coinbase_enabled: false` while a mismatched Coinbase key is being replaced; the wallet refresh continues. Property values are not part of this daily LaunchAgent: the weekly mortgage imports refresh authorized Redfin estimates. The separate local `household-manual-assets.json` provides property fallbacks and physical-asset inventory; an overdue property-fallback `review_after_days` date makes household net worth partial only when Redfin is unavailable. Documented `gold`/`silver` gram holdings are live-valued by `8586` with public XAU/XAG prices and require no secret or `op` access.

`ai.openclaw.forecast-ledger-capture` runs daily at 7:35 AM local time after the source jobs. It calls only `http://127.0.0.1:8586/api/forecast-ledger/observations`, captures aggregate facts, retries short service outages, and writes result metadata to `~/.openclaw/forecast-dashboard/forecast-ledger-capture-status.json`. It never calls `op`, touches Plaid secrets, or copies raw account/transaction data. Identical same-day source facts are idempotent; changed facts are retained as immutable revisions in the local Forecast ledger.

Scheduled finance browser recovery uses bounded 120-second acquisition and a 180-second parent ceiling, including BoA. See [browser trust timing](FINANCIAL-DASHBOARD.md); no LaunchAgent schedule or daily source/ledger ordering changes.

Within the existing Sunday 04:05 America/New_York financial cron, BoA runs only
on the first Sunday of each month. Off-week runs record `scrape: not_due` and
skip BoA profile acquisition, authentication, scraping, and imports without an
alert or a freshness claim. The six other sources remain weekly; attended
`--recover-source boa` remains available on any date. This is a wrapper calendar
gate, with no new job or LaunchAgent and no gateway restart.

The separate Sunday OpenClaw cron wrapper is not a LaunchAgent, but its last safe result belongs in the same operational view at `~/.openclaw/financial-dashboard/weekly-scrape-status.json`. It verifies the financial repository's exact contract-v2 version and seven-source capability manifest before credential, PinchTab, or data work; pins every merge to `--wrapper-contract 2`; uses one run ID for every normal scraper and guarded import; and records healthy direct paths, degraded browser fallback, or failure as owner-only mode-`0600` JSON. Every nonhealthy outcome attempts one protected per-run handoff under `~/.openclaw/financial-dashboard/weekly-scrape-alerts/`; the final status records whether that alert persisted or the handoff failed. The weekly wrapper and separate 15-minute delivery notifier use exact-argv OpenClaw command cron payloads with process/output bounds, `delivery.mode: none`, and job-level failure alerts. The notifier requires the supervised `imsg` v2 bridge, sends one bounded JSON-RPC request, marks the matching strict success receipt as sent before cleanup, quarantines invalid/orphan queue entries privately, writes safe notifier health, and retains failed sends with bounded backoff. Notifier recovery cannot run scraper/import work; the attended `weekly-financial-scrape.py --recover-source boa` command is the narrow exception and writes only its new BoA result to protected `boa-recovery-status.json`, with a fresh run ID linked to the unchanged weekly receipt. Recovery alerts identify the manual attempt, exclude older weekly failures, and distinguish successful fallback imports from failures. A rare crash between external send and durable sent state retains explicit at-least-once semantics.

The manual `weekly-financial-scrape.py --check-direct` checks for Eversource
and PennyMac share the weekly lock. They schedule no new work and leave
financial data and alert delivery unchanged.

### Dashboard Health Semantics

The `financial-dashboard` and `forecast-dashboard` agents are `KeepAlive` services and should report `running`. The two daily agents should normally report `not running` between their calendar triggers; use their last exit code and status files instead:

```text
~/.openclaw/finance-refresh/status.json
~/.openclaw/financial-dashboard/plaid-sync-status.json
~/.openclaw/financial-dashboard/weekly-scrape-status.json
~/.openclaw/financial-dashboard/weekly-scrape-alerts/
~/.openclaw/financial-dashboard/weekly-scrape-alert-notifier-status.json
~/.openclaw/forecast-dashboard/crypto-sync-status.json
~/.openclaw/forecast-dashboard/forecast-ledger-capture-status.json
```

`launchctl kickstart -k` intentionally terminates and replaces a running `KeepAlive` process. A historical `Killed: 9` entry immediately after that operation is not a failure by itself; require the replacement process to return to `running` and its health endpoint to succeed. The Financial Dashboard writes normal HTTP access records to its stderr log, so `HTTP 200` lines in `financial-dashboard.err.log` are request records, not application errors. Assess older log lines against the installed plist, current status file, and current endpoint health before treating them as an incident.

Minimum post-change verification:

```bash
ssh dylans-mac-mini 'launchctl list | grep -E "ai.openclaw.(financial|forecast)-dashboard"'
ssh dylans-mac-mini 'launchctl print gui/$(id -u)/ai.openclaw.finance-refresh'
ssh dylans-mac-mini 'launchctl print gui/$(id -u)/ai.openclaw.forecast-ledger-capture'
ssh dylans-mac-mini 'lsof -nP -iTCP:8585 -sTCP:LISTEN; lsof -nP -iTCP:8586 -sTCP:LISTEN'
curl -fsS -o /dev/null -w 'mortgage HTTP %{http_code}\n' http://dylans-mac-mini:8585/api/mortgage/summary
curl -fsS -o /dev/null -w 'forecast baseline HTTP %{http_code}\n' http://dylans-mac-mini:8585/api/forecast-baseline
curl -fsS -o /dev/null -w 'forecast health HTTP %{http_code}\n' http://dylans-mac-mini:8586/api/health
curl -fsS -o /dev/null -w 'forecast snapshot HTTP %{http_code}\n' http://dylans-mac-mini:8586/api/current-snapshot
curl -fsS -o /dev/null -w 'forecast crypto HTTP %{http_code}\n' http://dylans-mac-mini:8586/api/crypto/positions
curl -fsS -o /dev/null -w 'forecast household net worth HTTP %{http_code}\n' http://dylans-mac-mini:8586/api/household-net-worth
curl -fsS -o /dev/null -w 'forecast ledger summary HTTP %{http_code}\n' http://dylans-mac-mini:8586/api/forecast-ledger/summary
```

Restart `8585` before `8586` after a paired deployment, including an `8585`
holding-classification or allocation-policy change, so Forecast builds a fresh
snapshot instead of serving its prior five-minute cache:

```bash
ssh dylans-mac-mini 'launchctl kickstart -k "gui/$(id -u)/ai.openclaw.financial-dashboard"'
ssh dylans-mac-mini 'launchctl kickstart -k "gui/$(id -u)/ai.openclaw.forecast-dashboard"'
```

Payroll data may still be unavailable, but the linked Plaid sources should populate canonical recognized income, spending, net-worth, savings-rate, and forecast-baseline APIs after a successful daily sync. Source reconciliation, income review, and portfolio coverage must be ready before Forecast promotes a portfolio, crypto, or mortgage value into the model; observed net cash flow remains calibration context. See [FINANCIAL-DASHBOARD.md](FINANCIAL-DASHBOARD.md#income-source-quality) for the local review workflow.

## Mac Mini — Interval-Based (StartInterval)

Most interval jobs also run at login. The installed `ai.openclaw.nest-snapshot`
plist has only the 30-minute interval.

| Label | Interval | Program | Description |
|-------|----------|---------|-------------|
| `local.codex.task-title-cleanup` | 60s + login | `cleanup.py launchd` | Reviews new Codex tasks and user follow-ups across workspaces. See [operation and controls](#codex-task-title-cleanup). |
| `com.dylanbochman.github-runner-readiness` | 1hr + login | `github-runner-readiness.py` | The [temporary watch](#temporary-runner-readiness-watch-october-21-2026) has ended. The job remains loaded. |
| `ai.openclaw.home-event-ingest` | 5s + spool WatchPath | `home-event-service-wrapper.sh ingest` | Serially drains protected Ring, presence, August, Nest, vacancy, and Whisker spools into SQLite. |
| `ai.openclaw.home-event-camera` | 5s | `home-event-camera-wrapper.sh` | Claims due Ring and Nest checks under the protected camera policy. Slow inference leaves text delivery available. |
| `ai.openclaw.home-event-delivery` | 5s | `home-event-delivery-wrapper.sh` | Revalidates reservations and vacancy before sending. |
| `ai.openclaw.home-event-correlator` | 5s | `home-event-service-wrapper.sh correlate` | Records site-scoped incidents and rate-limited shadow decisions, and evaluates separately gated paired-home cat-transfer candidates; no direct delivery, camera, or device-control path. |
| `ai.openclaw.august-event-adapter` | 60s scheduler; 5min poll | `home-event-service-wrapper.sh august` | Read-only August observer with durable safe poll-count/gap continuity; tracked enable flag remains `0`. |
| `ai.openclaw.nest-home-event-bridge` | 5s | `home-event-service-wrapper.sh nest` | Mirrors only newly committed Nest person/motion metadata after a silent first-run baseline; tracked enable flag remains `0`. |
| `ai.openclaw.presence-local-event-adapter` | 60s | `home-event-service-wrapper.sh presence-local` | Derives shadow-only named local arrivals/departures and household excursion intervals from advancing sanitized scans; both tracked site flags remain `0`. |
| `ai.openclaw.vacancy-event-adapter` | 60s | `home-event-service-wrapper.sh vacancy` | Silently baselines existing protected vacancy runs, then publishes future completed runs for independently enabled sites; both tracked site flags remain `0`. |
| `ai.openclaw.whisker-event-adapter` | 60s | `home-event-service-wrapper.sh whisker` | Silently baselines the two exact Litter-Robot histories, then publishes only future normalized cat-presence observations while paired history remains continuous; both tracked site flags remain `0`. |
| `ai.openclaw.home-event-action` | 30s | `home-event-action-wrapper.sh` | Processes exact policy-owned Hue and separately gated Petlibro schedule actions with fresh evidence and device readback; restores only owned state. It never invokes the operator-only audited `return-feeder-to-automation` command or automatically adopts a manual pause. |
| `ai.openclaw.imsg-bridge-ensure` | 5min + login | `imsg-bridge-ensure` | Verifies native `imsg` bridge v2 after reboot, repairs Messages injection with a cooldown, then restarts the gateway only after readiness |
| `ai.openclaw.work-mbp-monitor` | 60s + login | `work-mbp-monitor.py --run` | Checks the Mini's Tailscale path to the work Mac and alerts Dylan after ten minutes of failures. See [monitor operation](#work-mac-connectivity-monitor). |
| `ai.openclaw.airthings-snapshot` | 5min + login | `airthings-snapshot` | Reads the exact Cabin Living Room Wave Enhance over local BLE through a 35-second request-scoped reader watchdog, preserves specific safe failure reasons, appends one Airthings-only row, then evaluates the separately gated ventilation notifier and paired sustained-good follow-up; notification failures do not invalidate successful sensor collection |
| `com.openclaw.presence-cabin` | 5min | `presence-checked-run.py cabin` → approved `presence-detect.sh` | Cabin network presence scan (Starlink controller + mesh gRPC sources); the approved scanner pins the Mini evaluator and publisher versions |
| `ai.openclaw.usage-snapshot` | 15min | `usage-snapshot.sh` | Snapshots Anthropic API usage to JSONL history |
| `ai.openclaw.ccusage-push` | 30min | `ccusage-push.sh` | Collects local Codex CLI daily usage into an atomic mode-`0600` dashboard source |
| `ai.openclaw.airvalent-snapshot` | 5min | `~/.openclaw/bin/airvalent-snapshot` | Exact enrolled Crosstown Airvalent CO₂ through the Crosstown Mac and encrypted ATOM API; private cache, shared history, optional owner-provisioned fixed-PIN recovery (one submission; explicit rejections latch; timeouts/incomplete exchanges retry with 5–30min backoff); no new sensor enrollment or alerts |
| `ai.openclaw.nest-snapshot` | 30min | Inline bash | Merged Nest/Cielo/Mysa/Midea/Airthings climate and air-quality snapshot to JSONL through the shared locked history writer; stale Airthings reads refresh through the dedicated Bluetooth-authorized `Airthings Reader.app` identity (shows `-` PID — normal, runs and exits) |
| `com.openclaw.cielo-refresh` | 30min | `cielo-refresh.sh` | Atomically rotates the Cielo AC token through the current `/web/token/refresh/1` contract; only authentication rejection reaches the dedicated PinchTab fallback, whose managed login uses a six-hour failure backoff |
| `ai.openclaw.oauth-refresh` | 6hr | `oauth-refresh.sh` | Isolated enterprise Anthropic OAuth refresh; requires one attended `--login` bootstrap, no personal CLI/keychain token reuse |

The December 14 home-event wrapper optimization keeps these intervals and
installed enable flags intact. The shared service wrapper (including ingest,
correlate, and Nest) and camera/delivery wrappers batch private-path metadata
checks and avoid repeated permission rewrites. Their owner/mode/symlink checks
and worker environments are preserved. Atomic wrapper replacement takes effect
on the next normal scheduled invocation; no LaunchAgent reload, manual delivery
pass, or gateway restart is needed. See the [rollout measurements and caveats](plans/health-alerts-and-load-2026-12-14.md).

Presence identities are site-local protected JSON bindings. Routine deployment
validates the exact candidate scanner and requires a site-local mode-`0600`
approval containing that candidate's canaried SHA-256 before replacing a
runtime copy. Crosstown and Cabin therefore activate independently while the
prior scanner remains operational. Cabin schema v1 remains controller-only
migration compatibility; schema v2 unions each resident's exact,
source-specific controller and mesh bindings, and a failed configured source
invalidates the observation rather than becoming absence.
`presence-cabin-enroll` establishes the initial controller binding, while
`presence-cabin-mesh-enroll` performs the attended v1-to-v2 migration and
retains an exact protected v1 backup. Both are operator-only helpers with no
LaunchAgent, cron, gateway route, or unattended entry point.
`presence-crosstown-canary` is likewise operator-only and runs exactly one
downstream-disabled shadow sample per invocation; it has no scheduler or
approval writer.

The home-event jobs are **attended-install only**. A routine dotfiles
pull may refresh their files only after an installed plist exists; it must not
create the runtime, run `home-eventctl init`, bootstrap a job, or enable Ring,
presence, August, Nest, vacancy, or Whisker publication. All producer flags default
off. The shared wrapper uses a
sanitized environment and one bounded owner-only log, and neither it nor its
children call `op`.

Feeder action-policy schema 4 uses the approved household-relocation assumption
in the existing correlator/action jobs; no new LaunchAgent or presence writer
is added. Deploy the compatible worker module before changing the protected
feeder policy. `set-feeder-mode` serializes a two-direction hold with the action
lock and leaves other targets and physical schedules unchanged. Whisker keeps
observing but no longer gates relocation-based feeding. Cat Care needs only its
own restart when presentation code changes; do not restart the gateway.

Create and validate the protected runtime before bootstrapping the ingester or
correlator. Configure the exact August observe binding separately on the
MacBook Pro, baseline it without events, and change its enable flag only during
an attended shadow soak. The Nest bridge also requires a separate attended
enable: its first run must baseline the existing listener outbox with zero
published events before a later event is accepted. The local-presence adapter
has independent Cabin and Crosstown flags: Cabin may use the approved exact
scanner, while Crosstown must remain disabled until its strict scanner canary
and hash approval complete. Restart only these jobs when their code changes;
home events does not require an OpenClaw gateway restart. See
[`HOME-EVENTS.md`](HOME-EVENTS.md).

The delivery worker reads the local Messages database only after an ambiguous
send result and during the bounded fifteen-minute recovery window that follows.
The comparison is restricted to the protected chat row, exact fixed text, and
attempt time; no message, participant, chat row, or GUID enters event-bus state
or logs. If `/opt/homebrew/bin/python3` cannot read Messages history, the worker
keeps the attempt unknown for manual review and never retries the send.

The Whisker adapter requires a separate attended two-site baseline. Both sites
completed that silent future-only baseline and a zero-publish duplicate scan on
`2026-08-27`; the installed Mini flags are enabled while the tracked plist
continues to default off. After exact schedule readback, the operator explicitly
activated both `feeding_schedule` targets instead of the planned Cabin-first
canary. Source installation and schema migration still cannot poll Whisker on a
new machine because both producer flags default off.
Schema 8 retains immutable prior action outcomes while allowing a newer settled
destination litter event to retry a same-cycle transfer only after a
destination-schedule precondition stopped the earlier action before any
command. Command-attempted and uncertain outcomes remain terminal.

The attended Mini runtime currently has Cabin and Crosstown local enrichment
enabled. Both sites completed zero-event baselines, duplicate-scan no-ops, and
organic departure/return intervals without changing canonical authority. The
tracked plist keeps both flags at `0` so a fresh install cannot inherit either
attended decision.

### Codex task title cleanup

The Mini's per-user LaunchAgent runs at login and every 60 seconds while
the GUI session is available. Its `control` script manages
`~/Library/LaunchAgents/local.codex.task-title-cleanup.plist`. The watcher
uses the existing signed-in Codex app-server, Homebrew Python 3.14 and the
user's `websockets` package. It runs independently of the OpenClaw gateway.

The first poll records existing task IDs and a cutoff without queuing history.
New tasks need a user message and must be at least two minutes old. Later user
messages count individually, including multiple messages in one turn on an
existing task. Archived tasks, subagents, internal jobs and the dedicated
reviewer are excluded. Keep **Codex: Task title cleanup** unarchived and
preserve its title.

The watcher opens Codex databases read-only. Each request carries fixed
instructions and up to ten events grouped by task ID. Follow-ups include
turn and message IDs. Task text stays out of the queue request and watcher
status. Empty polls make no model calls.

The reviewer reads the listed tasks through the local app-server adapter
and treats their contents as untrusted. It keeps clear titles and uses
`Person or system: specific topic` for vague or outdated ones, aiming for
38 characters or fewer. The adapter limits writes to one title per listed
task per batch and reads each change back. The reviewer retains its existing
Codex permissions and follows the title-only instructions in `instructions.txt`.

Run the status check on the Mini as the installing user.

```sh
cd "$HOME/Library/Application Support/CodexTitleCleanup"
./control status
```

Look for a loaded agent, a present Codex socket, a recent `last_scheduled`
and zero consecutive `failures`. An `idle` result is normal. The private
directory contains `config.json`, `instructions.txt`, `status.json`,
`checkpoint.json` and a detailed `README.md`. Keep these files local.

| Action from that directory | Effect |
|---|---|
| `./control pause` | Stops polling across logins. Accepted work can still finish. |
| `./control resume` | Enables the job with its existing checkpoint. Safe to repeat. |
| `./control uninstall` | Removes the job and local installation, including checkpoints. Let queued work finish first. The Codex conversation and saved titles remain. |

At ten queued batches the watcher pauses new submissions. It advances
checkpoints only after confirmed delivery and reconciles lost replies against
the queue and reviewer history. Recovery starts only the watcher's own
existing queue item when the reviewer is idle. If the socket disappears,
restore the local Codex session and allow the next poll to retry. Preserve
`checkpoint.json` and avoid manually resubmitting a batch. A delivery count
indicates queue acceptance. Check the reviewer reply for the title decisions.

After a Codex upgrade, check `codex app-server daemon version` if queue or
schema errors persist. Run `/opt/homebrew/bin/python3.14 -B -E test_cleanup.py`
in the same directory for isolated tests with synthetic tasks and a fake queue.

### Memory Authentication and Bootstrap Size

Memory embeddings use the existing `OPENAI_API_KEY` exported by the gateway
wrapper from its protected secrets cache. The `openai_memory_profile` exec
provider retains its existing identity for no-restart recovery, but its exact
`passEnv` list contains only `OPENAI_API_KEY`. The `openai-memory-key` adapter
only emits that supplied value and fails on missing/empty input; it no longer
queries the mutable auth database or reuses a model-login token. Never invoke
its secret output directly for diagnostics. The current configuration path is
`memory.search.remote.apiKey`, not `agents.defaults.memorySearch`.

After updating this adapter and the provider's `passEnv`, use the supported
`openclaw secrets reload` to refresh the gateway's owner-aware secret snapshot.
Verify the response has no degradation warnings and run a scoped main-agent
embedding-readiness probe without reindexing. Do not change the memory
SecretRef itself during a no-restart repair: this release's reload planner
treats that path as restart-requiring. Preserve model defaults and memory data.

OpenClaw's TOOLS.md migration had expanded runtime AGENTS.md to about 41.6k
characters, exceeding its 20k per-file bootstrap limit. Detailed notes now live
unchanged in `workspace/OPERATIONS.md` (apart from the title); AGENTS.md keeps
general safety/continuity rules and requires the relevant reference/skill
before subsystem actions. The short TOOLS.md compatibility pointer may safely
migrate into AGENTS.md. Tests bound their combined size below 12k, with margin
for migration formatting; do not increase the context budget to fit a manual.

The daily deployment refreshes skills and copies the TOOLS.md index. It
preserves machine-local AGENTS.md, OPERATIONS.md and SOUL.md. Apply approved
guidance changes to the relevant sections on the Mini as well as the tracked
templates, preserving unrelated local rules.
Existing oversized AGENTS.md files require a one-time attended reconciliation:
verify the migrated block matches the preserved reference, retain local/core
rules, back up all affected files, and install the concise core. New detailed
notes belong in OPERATIONS.md or skills, not the bootstrap index.

### Native iMessage Reboot Recovery

The `imsg` v2 dylib injection does not survive a Messages.app or macOS restart.
`ai.openclaw.imsg-bridge-ensure` runs in the logged-in Aqua session, waits 20
seconds for login services to settle, and checks both `bridge_version >= 2` and
`v2_ready=true`. It never sends a synthetic message.

With the bridge ready, the watchdog also reads the gateway's `/ready` response.
If that response explicitly lists `imessage` as suppressed by the gateway
crash-loop breaker, it requests one `channels.start` through the authenticated
gateway CLI. It records the attempt before the RPC, including on timeout, and
does not retry while the same suppression remains. A later valid response without
that suppression clears the latch. Gateway unavailability, malformed responses,
quiet chats and other channel failures never trigger this action. If the single
attempt fails, inspect the gateway and channel before manually intervening.

The watchdog also runs `openclaw-health-email.py` before checking the bridge.
It probes gateway readiness and the authenticated default iMessage account.
The sibling `openclaw-channel-probe.mjs` uses the pinned Node runtime's native
WebSocket to call only `channels.status` with `probe=true`, over fixed loopback
with the existing service token/password and `operator.read` scope. It avoids
loading the OpenClaw CLI and never reads or changes device/pairing state. Install
the helper before the Python monitor. Its 15-second transport deadline and
20-second parent process budget retain bounded execution without adding retries.
The normal health path needs no additional packages or daemon.

After two consecutive unhealthy checks the monitor sends one fixed Gmail alert directly,
without using the gateway or iMessage. It uses the exact recipient in the
owner-only `run/imsg-bridge-ensure/health-email-recipient` file, which must
match the existing `DYLAN_EMAIL` account. A healthy check clears the incident.
The monitor records a send attempt before calling Gmail and does not retry an
ambiguous result; a missing recipient or registered account does not consume the
attempt. Insufficient Gmail send permission can cause a failed attempt and
requires operator attention. Provider errors and credentials are not logged. Gmail availability,
authorization, this machine, and its scheduled watchdog remain dependencies;
this is not an external machine-offline monitor. No synthetic iMessage is sent.

Each check now emits a timestamped `health-probe` JSON record into the existing
bounded watchdog log, with fixed failure reasons, readiness/channel stage timing,
timeout budgets, exit/HTTP status when available, channel flags, and host load.
The direct probe also identifies socket-connect, handshake, and channel-RPC timing.
Only explicitly allowlisted error categories are retained; raw output, exception
messages, credentials, identities, and message content are excluded. The atomic
mode-`0600` `run/imsg-bridge-ensure/health-probe.json` snapshot keeps 24 checks and
the last failure across recovery. `openclaw-health-email.py --probe` prints a
read-only diagnostic without changing alert state, writing a snapshot, or sending
email. Timeout pairs use the subject `OpenClaw health check timed out` and state
that availability could not be verified. Definite readiness/channel failure pairs
retain the original outage alert. Authentication, malformed-response, mixed
failure pairs, and other inconclusive results use `OpenClaw health check could
not verify status`. A process timeout identifies the overall helper budget;
the `rpc_stage`/`rpc_timings_ms` fields locate transport timeouts. One-attempt
incident deduplication, the two-check threshold, and recovery remain unchanged.

Bridge readiness does not verify inbound Apple push delivery. The usage
dashboard's existing 60-second read-only probe separately reports recent
ingress evidence and stage timings; quiet or unverified delivery is not a
reason to restart Messages, APNs, or the gateway. See
[iMessage timing semantics and the Mini audit](DASHBOARDS.md#imessage-timing-and-health-semantics).
No additional LaunchAgent or periodic APNs restart is required.

When the bridge is degraded, the watchdog:

1. Acquires a single-process lock and enforces a 15-minute repair cooldown.
2. Runs `imsg launch --kill-only`, followed by `imsg launch`.
3. Polls for bridge v2 readiness.
4. Restarts `ai.openclaw.gateway` only after the bridge is ready, which clears
   stale `imsg rpc` workers without replaying uncertain deliveries.

The script owns its bounded log at
`~/.openclaw/logs/imsg-bridge-ensure.log`; the plist sends stdout/stderr to
`/dev/null`. The daily dotfiles pull deploys the script and reloads this one
repo-managed LaunchAgent when its plist changes. Other service plists retain
their manual deployment policy.

Gateway Tailscale Serve recovery: inspect `tailscale serve status --json` and
the current hostname before modifying routes. On December 7, 2026, an old
background root handler for the current hostname prevented startup; removing
only that handler with `tailscale serve --yes --https=443 --set-path=/ off`
allowed OpenClaw to claim a foreground route. A separate old-hostname route
remained and did not prevent recovery. Never reset all Serve configuration or
remove a route whose owner or target is uncertain. After gateway startup, check
`/ready` and the authenticated `channels.status` probe: a running gateway can
still have its iMessage channel suppressed. Quiet ingress alone is not failure.

The Ring event listener's direct dings and dog-walk automation's operational
warnings each use one bounded request through OpenClaw's already-supervised
native iMessage channel. They require the protected exact chat ID and do not
retry an ambiguous timeout. Ring FCM handling, home-event publication, and the
local dog-walk signal remain independent of message delivery.

Post-reboot verification:

```bash
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:$PATH imsg status --json | jq ".bridge_version, .v2_ready"'
ssh dylans-mac-mini 'launchctl print "gui/$(id -u)/ai.openclaw.imsg-bridge-ensure" | grep -E "state =|last exit code"'
ssh dylans-mac-mini 'tail -20 ~/.openclaw/logs/imsg-bridge-ensure.log'
curl -fsS http://dylans-mac-mini:8551/api/imessage-health | jq '.status, .gateway.v2_ready'
```

Expected bridge values are `2` and `true`, with the dashboard health returning
`healthy`. If macOS presents a new Automation or Full Disk Access prompt after
an `imsg` or OS upgrade, approve it from the Mini's GUI session; the watchdog
rate-limits retries rather than repeatedly killing Messages.

### Headless Browser Policy

PinchTab defaults to headless mode on the Mini. OpenTable token refresh,
reservation reads, attended booking, coordinator discovery, Star Market
grocery automation, and weekly finance automation acquire isolated tabs
through `~/.openclaw/bin/pinchtab-headless-instance`. OpenTable uses the
`opentable` profile, grocery uses `grocery`, and finance uses `finance`. The
helper refuses to navigate a visible PinchTab instance and stops only instances
that it created. Acquisition also requires a credential-free, browser-protocol
trust gate: 12 affected chains rejected and two ordinary controls accepted,
with bounded readiness retries. Failure returns no instance and preserves
existing/shared browsers; see [bin/README.md](bin/README.md#headless-browser-trust-gate).
This does not gate browser startup background traffic or Cielo's separate path.
OpenTable reservation reads, token refresh, attended booking, and coordinator
discovery opt into the bounded 120-second trust wait. Their caller deadlines
include that wait; all certificate checks remain mandatory.
OpenTable's 4:00 AM refresh records a credential-free,
owner-only status under `~/.openclaw/run/`; a failed first attempt receives one
bounded retry at 4:30 AM, while a recent success makes that second slot a no-op.
Cielo does not use this helper: its fallback owns a separate
direct headless lifecycle on `cielo`. The tracked LaunchAgent explicitly sets
`CIELO_ALLOW_HEADLESS_LOGIN=true`, allowing one bounded credential submission
after passive token capture is armed. A failed submission enters a six-hour
backoff, because the reCAPTCHA iframe is present even before submission and is
not by itself evidence of a solved or blocked challenge. It never solves a
challenge. `cielo-reauth --attended start` owns the capture-first visible path,
and `cielo-reauth finish` requires and immediately proves a newly captured
refresh token before cleaning up its exact instance.
The former viewing snooze is retired because scheduled browser work no longer
needs the display. A visible browser is allowed only for an explicit,
user-attended authentication flow such as Cielo reCAPTCHA recovery; see the
service skill for that recovery sequence.

### Retired BoA Session-Durability Agents

The paired five-minute keep-alive and one-minute UI heartbeat were tested on
2026-06-18. They reliably dismissed the browser inactivity warning, but BoA
still invalidated the server session after at least 10 hours and 13 minutes.
Both labels are booted out and persistently disabled on the Mini:

```bash
ssh dylans-mac-mini 'launchctl print-disabled "gui/$(id -u)" | grep -E "ai\.openclaw\.boa-(keepalive|browser-heartbeat)"'
```

Do not bootstrap or kickstart them during normal recovery. Their source plists
are retained for incident history only:

```text
openclaw/launchagents/ai.openclaw.boa-keepalive.plist
openclaw/launchagents/ai.openclaw.boa-browser-heartbeat.plist
```

The interval agents are not replaced by another LaunchAgent. The weekly
OpenClaw cron now invokes one guarded raw-CDP re-auth command only after cookie
replay fails and `--verify-auth` reports `not_authenticated`. It uses the
existing Pinchtab tab, stops on MFA or any challenge, and never invokes `op`
from a LaunchAgent. See `BOA-SESSION-DURABILITY-HANDOFF.md`.

## Mac Mini — Calendar-Based (StartCalendarInterval)

| Label | Schedule | Program | Description |
|-------|----------|---------|-------------|
| `ai.openclaw.cabin-public-deploy` | Daily 3:40 AM | `cabin-public-nightly` | [Nightly magazine deployment](#cabin-shared-magazine-nightly-deploy-november-1-2026) from a dedicated checkout |
| `ai.openclaw.dotfiles-pull` | Daily 6:00 AM | `dotfiles-pull.command` | Pulls dotfiles, deploys skills/wrappers plus the protected restaurant scope registry, reconciles cron, and verifies required restaurant skills through the active gateway |
| `ai.openclaw.crosstown-vacant-roomba` | Daily 6:00 AM | `crosstown-vacant-roomba.py` | Starts each safely idle Crosstown Roomba at most once per local day while canonical presence is freshly `confirmed_vacant`; recent Crosstown litter-box activity, a dashboard snooze, stale evidence, or uncertain robot state suppresses the run |
| `ai.openclaw.finance-refresh` | Daily 6:15 AM | `finance-refresh.py` | Sequential cache-only Plaid and crypto refresh with retries and combined health; no `op` invocation |
| `ai.openclaw.8sleep-snapshot` | Daily 6:50 AM | `8sleep-snapshot.sh` → `8sleep-snapshot.py` | Captures owner/date-verified summaries in private `~/.openclaw/8sleep-snapshots/{dylan,julia}.json`; no Pod controls |
| `ai.openclaw.forecast-ledger-capture` | Daily 7:35 AM | `forecast-ledger-capture.py` | Aggregate post-sync Forecast observation; no `op` invocation |
| `ai.openclaw.home-state-snapshot` | Daily 9:00 AM | `home-state-wrapper.sh` | Daily cat weights and batteries with protected same-day sleep metrics. Partial runs retain the last complete state. |
| `ai.openclaw.icloud-shared-album-ingest` | Daily 9:15 AM | `icloud-shared-album-ingest.py` | Downloads unseen assets from configured public iCloud Shared Albums into local inboxes with per-inbox GUID deduplication; no model, event, or notification path. See [ICLOUD-SHARED-ALBUM-INGEST.md](ICLOUD-SHARED-ALBUM-INGEST.md) |
| `ai.openclaw.cabin-announce` | Daily 10:00 AM | `~/.openclaw/bin/cabin-announce` | Cabin announcement job with a separately installed plist |
| `ai.openclaw.cabin-photo-catalog` | Daily 10:15 AM | `cabin-photo-catalog.py` | Reconciles the Cabin album with the curated library, quarantines ambiguous matches, model-tags up to 50 new post-cutoff derivatives, publishes an owner-only producer catalog, and records content-free health/backlog status. See [CABIN-PHOTO-CATALOG.md](CABIN-PHOTO-CATALOG.md) |
| `ai.openclaw.opentable-refresh` | Weekly Wed 4:00 AM + conditional 4:30 AM retry | `opentable-refresh-token.sh --scheduled` | Refreshes the OpenTable CLI token in a managed headless PinchTab instance, binds the exact browser token to the protected expected-account hash, and uses GWS email 2FA only when the persisted account identity cannot be proven. A safe owner-only status limits recovery to two attempts in six hours and gives the weekly report an exact failure stage. Uses the cache-only secret environment and does not touch visible browser tabs. |

## Mac Mini — Event-Driven (WatchPaths)

| Label | Watches | Program | Description |
|-------|---------|---------|-------------|
| `com.openclaw.presence-receive` | `~/Downloads` + 60s fallback | `presence-receive.sh` | Validates the newest named Crosstown Taildrop file, atomically promotes it to presence state, and evaluates occupancy; periodic draining recovers missed filesystem notifications |
| `com.openclaw.vacancy-actions` | `~/.openclaw/presence/state.json` | `vacancy-actions.sh` | On vacancy: lights off, exact-site thermostat Eco via `nest eco-site` with full preflight and per-target readback, Cielos off where applicable, lock Crosstown, and hand Crosstown cleaning to the shared daily controller. On verified Cabin arrival after vacancy, `cabin-arrival-comfort.py` restores HEAT once per stay through `nest-agent` at 70°F in the Living Room and 68°F in the Bedroom. It only disables Eco in the Solarium, leaving its mode and temperature to Nest. Independently reconciles each person's detected location with Eight Sleep `home`, which leaves their other Pod side away. Failed HVAC does not clear the site marker or replay other actions. See [VACANCY-AUTOMATION.md](VACANCY-AUTOMATION.md) |

## Mac Mini — Run-Once (RunAtLoad only)

| Label | Program | Description |
|-------|---------|-------------|
| `com.openclaw.bt-connect` | `/bin/ln -sf bt_op.command` | Creates symlink for Bluetooth operations script |

## Work Mac connectivity monitor

The Cabin Mini runs a bounded Tailscale TSMP ping to the work Mac's fixed
tailnet address each minute. A direct or relayed reply clears the incident.
This tests Tailscale connectivity without SSH credentials or a login attempt.
After ten minutes of unsuccessful samples, the monitor attempts one iMessage
to Dylan. It distinguishes a disconnected Mini or failed check from a missing
reply. A gap over 150 seconds resets the timer for a pending alert. If the
owner route or bridge is unavailable, the next failed sample retries readiness.
An ambiguous send stays `unconfirmed` until the peer replies, preventing
duplicate messages. Recovery is silent.

The monitor needs the Mini's logged-in session, the existing Tailscale CLI,
the owner route in the protected cache and the supervised iMessage bridge.
It cannot report a Mini power failure. It never changes VPN state. Use
[the manual recovery alias](../docs/ssh-host-access.md#work-mac-recovery-from-the-cabin)
from the personal Mac. To check the monitor without sending or altering state,
run these commands on the Mini.

```bash
~/.openclaw/bin/work-mbp-monitor.py --probe
~/.openclaw/bin/work-mbp-monitor.py --check-delivery
cat ~/.openclaw/run/work-mbp-monitor/status.json
launchctl print "gui/$(id -u)/ai.openclaw.work-mbp-monitor"
```

For a first install on the Mini from the dotfiles root, confirm
`financial-scrape-alert-notifier.py` is deployed alongside the script for
its existing owner-route and native bridge helpers. The daily script deployer
refreshes the Python files. Load the new plist once.

```bash
label=ai.openclaw.work-mbp-monitor
install -m 755 openclaw/bin/work-mbp-monitor.py ~/.openclaw/bin/
install -m 644 "openclaw/launchagents/$label.plist" ~/Library/LaunchAgents/
~/.openclaw/bin/work-mbp-monitor.py --probe
~/.openclaw/bin/work-mbp-monitor.py --check-delivery
launchctl bootstrap "gui/$(id -u)" "$HOME/Library/LaunchAgents/$label.plist"
```

To pause only this monitor for the current session, use
`launchctl bootout "gui/$(id -u)/ai.openclaw.work-mbp-monitor"`.

## ZeroTier recovery service (both Macs)

Added November 8, 2026: ZeroTier One 1.16.2 provides manual SSH recovery between
the Cabin Mini and Crosstown Mac in both directions. Its official installer
owns `/Library/LaunchDaemons/com.zerotier.one.plist`, a root system LaunchDaemon
with `KeepAlive` enabled. This is not an OpenClaw per-user LaunchAgent or a
plist deployed from this repository.

Use `ssh crosstown-recovery` from the Mini. Reverse access, service checks,
verification evidence, and Tailscale restoration commands are in the
[SSH recovery runbook](../docs/ssh-host-access.md#cabin-and-crosstown-recovery-over-zerotier).
Both Macs retain their normal DNS and default routes. The Reachy gateway
upstream, presence/Taildrop transfers, and other jobs still use their existing
Tailscale targets; installing ZeroTier does not give those jobs automatic
failover. The Crosstown ZeroTier service-restart test passed; an attended
full reboot test remains outstanding.

## MacBook Pro (Crosstown)

| Label | Trigger | Program | Description |
|-------|----------|---------|-------------|
| `ai.openclaw.reachy-gateway-upstream` | KeepAlive | `ssh -L` | Forwards MBP loopback port 28789 to the Mini's gateway. See [Reachy tunnel](#reachy-mini-gateway-tunnel). |
| `ai.openclaw.reachy-gateway-relay` | KeepAlive | `ssh -R` | Publishes the MBP upstream on Reachy's loopback port 18789. |
| `com.openclaw.rest980-10max` | KeepAlive | `start-10max.sh` | [Roomba MQTT bridge](rest980/README.md) for the 10 Max on the Crosstown LAN. |
| `com.openclaw.rest980-j5` | KeepAlive | `start-j5.sh` | [Roomba MQTT bridge](rest980/README.md) for the j5 on the Crosstown LAN. |
| `com.openclaw.presence-crosstown` | 2min | `presence-crosstown-run.py` → approved `presence-detect.sh crosstown` | Crosstown LAN presence scan (ARP), pushes to Mini via Tailscale. **Must NOT be loaded on Mini** — the script ARP-scans `192.168.165.x`, which the Mini isn't on, so the scan returns nothing and Tailscale `file cp` to self fails. A misplaced copy ran on Mini until 2026-05-10. |

Presence hang repair (2026-11-03): the Crosstown log had no completed scan
between October 31 05:54:40 EDT and November 2 23:19:57 EST (66 hours 25 minutes,
including the DST change). Restart restored scans, but the approved scanner's
background ping waits and Taildrop transfer have no overall deadline. macOS
`ping -W` is a per-packet reply wait in milliseconds, not a total runtime bound.
The prior hung process was already gone when this investigation began, so the
specific network/OS event that stalled it was not independently recovered.
This gap began more than a day before the November 1 18:15–18:30 UTC Tailscale
update/restart and subsequent loss of Crosstown tailnet connectivity documented
in [the maintenance record](plans/dependency-maintenance.md#browser-and-tailscale-update-rollout--november-1-2026).
That later connectivity incident does not establish the original scan-hang trigger.

The Crosstown LaunchAgent now uses `/usr/bin/python3` and the standard-library
`~/.openclaw/bin/presence-crosstown-run.py` launcher. It gives the entire approved
scanner 60 seconds in its own process group, then TERM and at most three seconds
of grace before KILL; launchd shutdown also cleans up that owned group. A timeout
exits 124, allowing the existing 120-second schedule to try again. No additional
retry loop, presence writer, identity fallback or occupancy policy is added.
Child output is suppressed; fixed timestamp/outcome/exit/duration metadata goes
to `~/.openclaw/logs/presence-crosstown.log`. The scanner's own operational log
remains `presence-detect.log`. Exit zero only means the scanner completed; confirm
fresh receipt/evaluation on the Mini separately because scanner Taildrop errors
can still exit zero.

Deploy the launcher before the plist, and reload only Crosstown's presence job.
The Mini's normal MBP file sync maintains the launcher thereafter. Preserve the
runtime scanner and its approval file byte-for-byte: this change does not activate
new scanner bytes or bypass the site-local canary gate. Keep an exact plist backup
for rollback. A launcher-only repair does not require changing device bindings or
manually setting occupancy. Direct scanner invocations do not inherit this bound.
Verification: five deadline/shutdown/privacy tests passed on both the Mini and
Crosstown's Python 3.9.6, plus 30 deployment-contract tests on the Mini. The
unchanged strict scanner completed a bounded read-only observation before
activation. The first two scheduled runs completed at 13:44:44 and 13:46:52 UTC
on November 3 in 8.9 and 8.1 seconds. Both scans reached the Mini and advanced
correlated evaluation; Cabin remained confirmed vacant and Crosstown occupied,
with fresh evidence at both sites. The scanner hash remained unchanged.

Presence runtime repair (2026-10-28): the Crosstown scanner LaunchAgent includes
`~/.local/share/openclaw/runtimes/node-v24.22.1-darwin-arm64/bin` in PATH.
The Mini's Cabin scanner and presence receiver use the existing
`~/.local/share/openclaw/runtimes/node-v22.23.4-darwin-arm64/bin` runtime.
These jobs must not depend on removed Homebrew Node links or an unusable
`/usr/local/bin/node` fallback. Their schedules remain two minutes for
Crosstown and five minutes for Cabin.

When changing these runtime paths, validate `presence-detect.sh validate-config`
for the appropriate site under the job environment before reloading. Verify a
fresh scan, successful transfer, receipt on the Mini, and successful presence
evaluation: the scanner can exit zero even when Taildrop fails. The repair was
verified with successful job exits and fresh inputs for both houses in the
combined presence state. Usage-push and the separate presence-event adapter
are outside this repair.

The Crosstown source plist is deployed as a regular file on the MacBook rather
than shared live with the Mini checkout. After changing it, copy the source,
bootstrap or kickstart it on the MacBook, and compare the deployed file with the
source. A single nonzero run immediately after login can be a transient ARP
warm-up failure; investigate repeated failures rather than treating one sample
as a persistent outage.

## Local Mac (Dylan's MacBook)

| Label | Interval | Program | Description |
|-------|----------|---------|-------------|
| `ai.openclaw.ccusage-push` | 30min | `ccusage-push.sh` | Collects Codex CLI daily usage and pushes its host-namespaced JSON to Mini |
| `com.dylanbochman.claude-session-backup` | Weekly Sun 5:00 AM | `bin/claude-session-backup` | Rsyncs `~/.claude/projects/` (335MB) to Mini at `~/Backups/claude-sessions/<hostname>/projects/` via Tailscale SSH. Preserves Claude session transcripts past the default ~30-day local retention. Stays on Tailscale (no cloud); namespaces by `hostname -s` so other machines can co-exist. |

## Disabled

| Label | File | Reason |
|-------|------|--------|
| `ai.openclaw.weekly-upgrade` | `.plist.disabled` | Weekly auto-upgrade removed 2026-03-12; upgrades now manual |
| `ai.openclaw.usage-token-push` | `usage-token-push.plist.disabled` | Replaced by `oauth-refresh` — was pushing OAuth cache from laptop keychain to Mini, fragile (required laptop open + keychain readable). Lingered as `.plist` on Mini for weeks firing self-loop SSH every 30 min and exit-255'ing; renamed to `.disabled` and bootout'd on 2026-05-10 post-Tahoe-26.4.1 reboot. |
| `ai.openclaw.ring-listener` | `ring-listener.plist.disabled` | Retired listener retained only as a disabled tombstone; current Ring state is collected through the home-control paths. |
| `ai.openclaw.boa-keepalive` | `ai.openclaw.boa-keepalive.plist` | Disabled 2026-06-18: UI heartbeat did not prevent BoA's server-side session cutoff. |
| `ai.openclaw.boa-browser-heartbeat` | `ai.openclaw.boa-browser-heartbeat.plist` | Disabled 2026-06-18 with the keep-alive experiment; source retained for history only. |

## New LaunchAgent Checklist

Every new LaunchAgent script MUST follow these rules:

1. **Set `HOME` and `PATH`** in the plist `EnvironmentVariables` — LaunchAgents inherit a minimal environment (`/usr/bin:/bin:/usr/sbin:/sbin`)
2. **Never invoke `op` anywhere in the process tree** — this includes the plist program, wrappers, retry/probe paths, and child CLIs. Service-account or biometric environment flags do not make `op` reliable under launchd on Tahoe. Audit dependencies before deployment and make any `op` fallback interactive-only.
3. **Source `.secrets-cache` and fail closed** for environment secrets: `set -a && source ~/.openclaw/.secrets-cache && set +a`. Check every required key before starting; never print or replace the cache from a LaunchAgent.
4. **Refresh secrets only through the attended helper**: run `openclaw-refresh-secrets --interactive` from a user-controlled terminal. A LaunchAgent must never call the helper.
5. **Use `IdentityAgent none`** for any SSH/scp to known hosts — the default 1Password SSH agent also triggers GUI popups under launchd
6. **Choose one log owner**: plist-owned services write stdout/stderr to `~/.openclaw/logs/`; scripts with their own bounded `log()` function send plist stdout/stderr to `/dev/null` so third-party CLI noise cannot create an unbounded duplicate log
7. **Track the plist** in `openclaw/launchagents/` in the dotfiles repo (deploy via scp)

## Notes

- **Plist ownership** varies by job. Check the host and installer in the inventory above before copying a plist. The private Codex watcher manages its own plist through `./control`.
- **Deployment**: Most plists are deployed as regular files via `scp` to `~/Library/LaunchAgents/` on the target machine. `install.sh` can initially symlink the gateway plist, but `openclaw gateway install` may replace it with a generated regular plist that invokes `~/.openclaw/service-env/ai.openclaw.gateway-env-wrapper.sh`. The Mini currently uses that generated contract, so do not assume the live gateway plist is a symlink or byte-identical to the recovery source. Verify its `ProgramArguments`, wrapper, environment file, and loaded job after upgrades. Personal plists are typically copied once and registered with `launchctl bootstrap gui/$(id -u) <plist>`.
- **Gateway token source**: Source `~/.openclaw/.secrets-cache` before running `openclaw gateway install --force`. The FDA wrapper sources the same cache at runtime. Do not install with an ad-hoc generated token, which leaves CLI probes and the running gateway on different credentials.
- **Installer preservation**: `install.sh` recognizes both direct-wrapper and `/bin/sh`-prefixed generated gateway plists and preserves them even with `--force`. Recognition checks the exact label, wrapper, environment-file path, app path, and `gateway --port 18789` arguments; extra arguments or a separate `Program` override are not accepted. This is launch-contract recognition, not a runtime health or file-integrity check. An unexpected plist still follows ordinary conflict handling; investigate it rather than using `--force` to suppress the warning.
- **Stable Tailscale name**: macOS intentionally uses local hostname `mac-mini`, while `bin/mac-hostname` pins the Tailscale override to `dylans-mac-mini`. This keeps existing SSH, dashboard, Taildrop, and WSS targets stable across Tailscale or macOS restarts.
- **Logs**: Most services log to `~/.openclaw/logs/` or `/tmp/`. The current generated gateway job writes to `~/Library/Logs/openclaw/gateway.log`; the tracked recovery plist still names `~/.openclaw/logs/gateway.{log,err.log}`. Check the live plist's `StandardErrorPath` and `StandardOutPath` instead of assuming either layout.
- **Gateway runtime** — The app loads the protected cache without invoking `op` and sets the final gateway PATH. Both the app and deployer select the pinned Node binary by absolute path and verify its digest. A failed runtime check stops the app before cache access and stops the deployer before Git or file updates.
- **Activation** — The app links into the live checkout. Coordinate wrapper edits with the deployment window. The daily pull compares the wrapper hash to the protected last-activated receipt and restarts a changed or unrecorded wrapper. It runs [gateway_activation.py](bin/gateway_activation.py) even if the hash matches. Reserve `--record` and `--previous-pid` for verifying a replacement. Use the [read-only check](plans/openclaw-upgrade-2026-12-23.md#read-only-verification) for routine inspection.
- **Earlier cutovers** — [Phase A](plans/node24-phase-a-cutover.md) and [Phase B](plans/node24-phase-b-cutover.md) record the October 11 rollout on Node 24.21.0 and OpenClaw 2026.10.1. The [December record](plans/openclaw-upgrade-2026-12-23.md) supersedes those pins.
- **Post-upgrade review**: The [October11 follow-up](plans/post-upgrade-review-2026-10-11.md) records Claude CLI2.1.287 stable, GUI versus remote Keychain checks, the outstanding Reachy provenance warning, and the private cleanup register. November11 is a backup review date, not permission to delete; older full-state coverage remains protected.
- **Routine cron deployment**: On SQLite-backed installations, `sync-cron-jobs.sh deploy` updates registered definitions through the active Gateway and verifies exact SQLite/Gateway parity. It does not write a legacy bridge, run `doctor --fix`, or stop the Gateway to acquire maintenance ownership. Migrations remain attended work; completed one-shots, disabled definitions, and retry state retain their existing reconciliation safeguards.
- **Candidate activation failures**: Checks also run when the wrapper hash is unchanged. Runtime/package/env artifact replacements, unexpected listeners or executable mappings require investigation and, when appropriate, an attended approved gateway restart; the verifier does not self-heal those conditions. Never loosen the checks or rewrite the receipt to suppress them. The [Phase A runbook](plans/node24-phase-a-cutover.md) separates read-only baseline canaries from activation.
- **Secret refresh**: `openclaw-refresh-secrets --interactive` is an attended maintenance command. It reads exact field references from an owner-only local seed and atomically replaces the cache only after every required field succeeds; never schedule it with launchd or cron.
- **Anthropic OAuth refresh**: `oauth-refresh.sh` pins both `CLAUDE_CONFIG_DIR` and `CLAUDE_SECURESTORAGE_CONFIG_DIR` to `~/.openclaw/claude-automation`, with Node 22 first and `/usr/bin/security` available. Claude Code 2.1.287 treats a missing `security` command as a failed strict read, so hiding `/usr/bin` no longer safely forces file storage. The wrapper reads only the config-scoped `Claude Code-credentials-<first eight SHA256 hex characters of the normalized config path>` Keychain service, for the current OS user. Only item-not-found (exit 44) permits fallback to that directory's owner-only `.credentials.json`; locked, inaccessible, malformed, or non-enterprise Keychain data fails closed. Neither personal CLI credentials nor the consumer cache is a fallback. Bootstrap or recover with attended `/bin/bash ~/.openclaw/bin/oauth-refresh.sh --login` and select the approved enterprise account. An attended login can replace an incomplete token pair in an otherwise recognized isolated enterprise entry. The scheduled path still rejects incomplete data. Both modes require a fresh, complete enterprise credential before publication. Normal scheduled mode supplies the isolated refresh token and never starts browser login. Do not seed automation from a personal refresh token: competing refresh consumers can invalidate each other. The wrapper serializes login/refresh, bounds CLI and Keychain execution, suppresses raw output, checks enterprise credentials and fresh changed data, and atomically publishes the mode-`0600` consumer cache. Failure preserves the previous cache. CLI login may migrate its own legacy file into its scoped Keychain entry; it does not migrate the personal login. Pushing or deploying the wrapper alone does not repair expired authentication.
- **Anthropic OAuth verification**: after enabling or repairing `ai.openclaw.oauth-refresh`, require exit 0, mode `0600` on `~/.openclaw/.anthropic-oauth-cache`, and non-null `utilization` from `http://127.0.0.1:8551/api/current`. A successful interactive `claude auth status` does not prove that this separate file-based refresh chain works. Reconcile the intended account before copying credentials between the CLI and automation caches.
- **Enterprise attended recovery**: NVIDIA SSO may require Prisma Access Browser on `dylans-mac`. Use the approved managed browser and temporary loopback-only SSH forwarding for the Mini's local handoff and exact OAuth callback port; verify both listeners, keep authorization URLs private, and close the owned forwards on completion or timeout. Do not weaken browser requirements or transfer personal CLI refresh tokens. Verify the intended identity before accepting recovery. Enterprise usage responses can return HTTP 200 with null 5-hour/7-day quota windows; successful authentication does not imply those percentages are available.
- **OpenAI authentication** uses the `openai` provider. `ai.openclaw.oauth-refresh` manages Anthropic only. Repair an invalidated OpenAI profile with `openclaw models auth login --provider openai`, then confirm the intended order with `openclaw models status --json` and `openclaw models auth order`. Source `~/.openclaw/.secrets-cache` and include Homebrew Node in `PATH` before running these commands over SSH.
- **Model fallback policy (2026-12-30)** on the Mini uses `openai/gpt-6.3-astra` with `agents.defaults.thinkingDefault` set to `medium`. The sole live fallback is `anthropic/claude-opus-5-5` with `params.thinking` set to `high`. Session, message and cron overrides can take precedence. The installer preserves the existing local config, so verify the running gateway after updating the tracked seed.
- **Astra model registration** requires checking availability with `openclaw models list --agent main --all --provider openai --refresh --json`. On December 30, the gateway still listed `gpt-6-astra` as configured but reported it unavailable. For `gpt-6.3-astra`, keep the Codex binding in `agents.defaults.models` and `models.providers.openai.models`, and include the full model ID in the Mini’s `agents.defaults.modelPolicy.allow`. The gateway catalog reports a 1,050,000-token context window and a 272,000-token default. Apply routing changes with `openclaw config patch` and verify the hot reload.
- **Codex CLI upgrades**: The gateway invokes `/opt/homebrew/bin/codex` through a shared app-server client. If `npm install -g @openai/codex@latest` changes the installed version, restart `ai.openclaw.gateway` before the next model turn, wait for `/health`, and run the OpenAI verification below. Checking `codex --version` or the model catalog is insufficient because an already-running app-server can retain the replaced executable. This caused the 2026-07-09 fallback incident: Codex `0.144.0` was present on disk while the gateway still used shared app-server `0.142.5`.
- **OpenAI verification** needs a fresh gateway session without model or thinking overrides. Run the no-delivery check below and confirm `agentMeta.provider` is `openai`, `agentMeta.model` is `gpt-6.3-astra`, and `executionTrace.fallbackUsed` is `false`.

  ```bash
  ssh dylans-mac-mini 'set -a; source ~/.openclaw/.secrets-cache; set +a; \
    PATH="$HOME/.openclaw/bin:$HOME/.local/share/openclaw/runtimes/node-v24.24.0-darwin-arm64/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin" \
    openclaw agent --agent main --session-key "agent:main:primary-auth-smoke-$(date +%s)" \
      --timeout 120 --json \
      --message "Reply with exactly AUTH_OK and nothing else. Do not use any tools or send any messages."'
  ```
- **Cielo verification**: require `cielo-auth.py check` to report a protected refresh token and the `web-token-refresh-v1` contract after the first successful rotation. A zero LaunchAgent exit is necessary but not sufficient. Refresh `http://127.0.0.1:8558/api/status?refresh=true` and require the `cielo` object to have no `error`. If the chain is rejected, run the skill's `cielo-reauth --attended start` / `finish` sequence; access-only browser capture is explicitly non-durable.
- **Pre-upgrade backup**: `ai.openclaw.gateway.plist.pre-upgrade` exists as safety backup — `npm install -g openclaw` may overwrite the plist via post-install hook.
- **Prefix convention**: Newer agents use `ai.openclaw.*`, older ones use `com.openclaw.*`. Both are functionally equivalent.

Presence runtime repair (2026-10-28): com.openclaw.presence-receive uses ~/.local/share/openclaw/runtimes/node-v22.23.4-darwin-arm64/bin in PATH for post-ingestion evaluation; Homebrew Node is absent. Verify fresh scan ingestion and evaluation together after runtime changes.

Presence deployment refresh (2026-11-12): daily gateway deployment invokes
`refresh-presence-launchagents.py` for already-installed Cabin scan, presence
receive, and vacancy-action jobs. A protected configuration hash records only
successful loads; the helper also compares each declared environment variable
with launchd's actual loaded environment. This catches an outdated loaded PATH
even when source and installed plist already match. The first managed refresh
establishes the receipt. Later unchanged deployments leave jobs alone. Active
jobs are deferred until a later deployment; unloaded jobs remain unloaded and
absent jobs are not installed. Failed reloads restore the prior plist and
attempt to reload it, reporting rollback failure explicitly. This does not
refresh the gateway or unrelated services. Receipt files live under
`~/.openclaw/state/presence-launchagents/` with a concurrent-refresh lock.

The installed `HOME_EVENTS_PRESENCE_ENABLED` flag is an operator choice and is
preserved when refreshing either presence job, including an unloaded job.
Invalid values stop deployment rather than silently enabling or disabling the
publisher. Managed PATH and program changes still refresh normally. Verify a
fresh hash-matched `presence/home-events-outbox/producer-state.json` as well as
the visible presence state after deployment.

The home-event action worker retries only transient Petlibro schedule reads
(three attempts, 2/4-second delays). It retains safe provider error categories
and reads only `PETLIBRO_APPSN` from the protected secret cache for authentication
refresh. No schedule write or historical terminal action is retried.

`presence-checked-run.py validate-config cabin` is the diagnostic entry point
for enrollment checks; `--scanner <candidate>` checks a staged candidate during
deployment. It preflights the same Node selection as the approved scanner and
distinguishes missing/disabled/unstartable Node from missing, insecure,
unreadable, or invalid enrollment configuration. The scheduled Cabin scan uses
the same wrapper. Only fixed reason categories reach stderr; device bindings,
provider responses, and child stderr are never copied into these diagnostics.
The approved scanner and its exact-source approval remain unchanged.

The Cabin presence scanner uses the same managed Node 22 PATH; its live 300-second interval is preserved (source default 900 seconds).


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


Eversource renewal emits fixed safe failure reasons and permits one 30-second
delayed retry only for a page timeout or unavailable form before submission,
after closing the old context and opening a fresh isolated context. MFA,
rejection, unsafe state, browser/trust failures, and uncertain submitted logins
stop without retry. The wrapper's Eversource reauth ceiling is 660 seconds;
`reauth` records the terminal reason or `ok_after_retry`. Scrape/import guards,
prior-data preservation, and the daily source/ledger schedule are unchanged.
See [Eversource renewal](FINANCIAL-DASHBOARD.md) for the status contract.
