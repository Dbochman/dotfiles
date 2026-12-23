# OpenClaw and Node upgrade on the Mac Mini, December 23, 2026

The Mini runs [OpenClaw 2026.12.18](https://github.com/openclaw/openclaw/releases/tag/v2026.12.18)
on the official Apple silicon build of [Node 24.24.0 LTS](https://nodejs.org/en/blog/release/v24.24.0).
The gateway, CLI and scheduler passed verification. The first overnight deployment
and morning handoffs were still pending at the afternoon review.

| Component | Before | After |
| --- | --- | --- |
| OpenClaw core, Codex plugin and iMessage plugin | `2026.10.1` | `2026.12.18` |
| Gateway Node runtime | `24.22.1` | `24.24.0` |
| Shared SQLite schema | 20 | 42 |
| Main agent SQLite schema | 24 | 48 |
| Scheduler definitions | 17 | 16 after migration, 15 after reconciliation |

## Runtime and service ownership

The [gateway app](../OpenClawGateway.app/Contents/MacOS/OpenClawGateway)
executes `~/.local/share/openclaw/runtimes/node-v24.24.0-darwin-arm64/bin/node`
with `/opt/homebrew/lib/node_modules/openclaw/dist/index.js`. The
[daily deployer](../bin/dotfiles-pull.command) checks the binary digest
before pulling and verifies the live gateway against the expected versions.
Update those pins together. The app links into the checkout, so pulling a
wrapper change can affect the next service start. The camera, delivery,
reviewer and dashboard helpers that invoke the CLI also moved to Node 24.24.0.

The generated LaunchAgent calls the private `service-env` wrapper and then
the gateway app that holds Full Disk Access. Preserve that chain, the app's
cache-only credential loading and its maintained CA bundle. The
[tracked plist](../launchagents/ai.openclaw.gateway.plist) is a recovery
reference. See [LaunchAgent operations](../LAUNCHAGENTS.md) before changing
the installed service.

[Shell selection](../../node-runtime.zsh) puts Node 24.24.0 first when
installed. Keep the 24.22.1 directory on disk. It still supplies the separate
`codex` CLI and several helpers reference its Node binary directly, including
PinchTab browser preparation. The Codex **plugin** follows the OpenClaw release.
This change left Homebrew Node, other hosts and unrelated runtime pins alone.

## Read-only verification

Run from the Mini's operator account. These values describe this release.
Use the matching deployment pins after any later upgrade.

```sh
cd ~/dotfiles && /usr/bin/python3 -B openclaw/bin/gateway_activation.py \
  --expected-wrapper-sha256 d4c6c7b5cab64301d8b8609c6b876bcadf8e719c160bc817852f208a96681387 \
  --expected-node-version 24.24.0 \
  --expected-node-sha256 83f766c7d54f39f0f8f99bf6ae4364c1db505399c2fb270155d3d975d2789c37 \
  --expected-package-version 2026.12.18
```

Expect `ok: true` and `receiptRecorded: false`. The verifier checks the running
process, listener ownership on loopback port 18789, service files, health and
required skills. Only a verified replacement during a cutover should write
the activation receipt. To check the shell and readiness separately, run

```sh
cd ~/dotfiles && zsh -f -c 'source ./node-runtime.zsh && node --version && openclaw --version && command -v codex'
curl --noproxy '*' -fsS --max-time 5 http://127.0.0.1:18789/ready
```

Expect Node `v24.24.0`, OpenClaw `2026.12.18` and `ready: true`.
For a live embedding check, use the authenticated `doctor.memory.status`
gateway method with `{"probe":true}` and inspect only `embedding.ok`.
The default response can skip the probe. The standalone deep memory CLI
requires offline ownership. Keep raw gateway responses private.

## Migration and scheduler changes

- `d39ef11` updated the Node and package pins. `d021540` updated the
  [configuration](../openclaw.json), deployer and heartbeat contract.
  The migration removed the explicit `compaction.mode` setting and
  `agents.defaults.heartbeat`. Reachy's existing hook permission moved from
  `allowPromptInjection` to `allowPromptModification`. Routing and fallback
  order were preserved.
- The system skill-collection review retired. The main heartbeat kept its ID,
  main session and 12-hour interval. It is now the idle-only `heartbeat-main`
  job with owner delivery. Its checklist lives in SQLite automation scratch.
  Empty scratch skips the run. Keep the tracked `HEARTBEAT.md` as migration
  history and leave it out of workspace deployment.
- `0e13688` reconciled pre-existing drift. Three absent one-shots and two
  expired booking scopes moved to the [archive](../cron/archive/). One
  completed, disabled watcher was backed up privately and removed through the
  gateway. The failed December 15 job stayed disabled. The January 2 job and
  both remaining permissions were preserved.
- The [cron deployment](../CRON-JOBS.md) verified 14 tracked jobs plus one
  system memory promotion job, 13 enabled. Both sync passes planned zero
  updates. The protected runtime scope file matched the two tracked booking
  permissions. These counts describe December 23. Future deployments compare
  IDs and definitions across the repository, SQLite and gateway.

## Evidence and remaining checks

The isolated rehearsal and stopped-state checkpoint preceded the production
update. All 26 updater steps passed with automatic restart suppressed. Both
databases passed integrity checks and the session, conversation and transcript
event counts matched before startup. The deployer and both reviewers returned
to their prior registrations.

The native iMessage probe, memory embedding probe and Reachy registration
check passed. A temporary Astra job produced the expected result with delivery
disabled and was removed. No real message or production job was replayed.
The usage dashboard returned HTTP 503 intermittently before and after cutover.
The direct usage RPC and subsequent dashboard checks passed.

Follow-ups through `06ff4d4` aligned the briefing tests with the 240- and
360-second turns, added bounded SQLite contention handling to the cabin
verifier and added direct financial diagnostics. These changes left scheduled
definitions unchanged. The 332 targeted tests passed.

| Next check | What to verify |
| --- | --- |
| First evening heartbeat | Confirm idle and scratch handling at the scheduled opportunity. Silence alone cannot establish failure. |
| Next 06:00 Eastern pull and morning jobs | Check the full deployment result, then the 06:45 and 07:40 triage handoffs to the 07:00 and 08:00 briefings. The cutover exercised the scope and cron steps separately. |
| Next attended service window | Review the legacy environment-file validation, the 20-second launchd stop timeout against the 330-second drain budget, and stderr routing to `/dev/null`. Recheck app identity and iMessage access after any service change. |

Avoid a blanket repair to clear service warnings. A forced install can replace
the launcher and managed environment. See the
[upstream service audit guidance](https://docs.openclaw.ai/gateway/doctor/gateway-and-services).

## Recovery boundary

The private checkpoint is under
`~/Backups/openclaw/upgrade-20261223T1645Z/`. Its `STATUS.md` describes the
cutover. `live/checkpoint.json` records the digest and verification of
`live/pre-upgrade.tar`. The test extraction matched 117,577 manifest entries
and passed 23 SQLite checks. Keep the archive, extracted state and provider
data private.

**Never start the previous package against the migrated databases.** For
rollback, drain and stop the affected writers, preserve post-cutover state
and reconcile later work against the checkpoint. Restore the matching
package, plugins, service files, runtime pins and databases together.
The pre-upgrade repository baseline was `b3eb4d2`. Account for subsequent
cron retirements, booking permissions, deliveries and credentials before
resuming automation. Verify live ownership, health, skills and scheduler
parity before releasing holds. The [October recovery plan](node24-openclaw-stable-upgrade.md)
provides background on the restore procedure and its earlier version pins.
