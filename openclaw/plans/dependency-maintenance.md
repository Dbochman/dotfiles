# Dependency maintenance plan (Mini + Crosstown MBP)

**Status:** Active reference. Last general audit 2026-04-29; targeted TLS incident response 2026-10-20.
**Owner:** Dylan
**Hosts in scope:** `dylans-mac-mini` (gateway, all cron jobs, briefings),
`dylans-macbook-pro` (Crosstown presence scanner).

This doc is a living maintenance checklist for the two macOS hosts that
run our home automation. Use it when:

- Doing a regular dependency audit (suggested cadence: monthly)
- Investigating a regression that might be a stale dependency
- Onboarding a third host into the fleet (extend the matrix below)

The goal is to keep dependencies fresh enough that security CVEs and
bug fixes flow through, while protecting load-bearing integrations
from breaking changes that need careful migration.

## Mini gateway and Node update — December 23, 2026

The [December migration record](openclaw-upgrade-2026-12-23.md) contains the
active Mini pins, binary hashes, live verification command and rollback
boundary. OpenClaw core, Codex and iMessage moved to `2026.12.18`. The gateway
and its CLI consumers moved from Node `24.22.1` to `24.24.0`. Retain the older
installation for the standalone Codex CLI and helpers with explicit paths.
The dated host inventories below describe earlier audits.

## OpenJDK Base64 advisory applicability — November 22, 2026

Read-only review of [AWS bulletin 2026-189-AWS](https://aws.amazon.com/security/security-bulletins/2026-189-aws/),
updated November 20, covering CVE-2026-114938. The vulnerable OpenJDK Base64
decoder intrinsic requires x86-64 with AVX-512 VBMI; native ARM Java is outside
that processor condition. AWS identifies OpenJDK 17.0.6 and later, subject to
the vendor's patched build, and reports no evidence of exploitation as of the
advisory update. Installed Java alone does not establish remote exploitability:
an affected runtime must decode attacker-controlled input through that path.

| Asset | November 22 evidence | Applicability |
| --- | --- | --- |
| Mac mini | `uname -m` = arm64; CPU Apple M1. `java_home -V` finds no registered runtime; no Java-related Homebrew package or Java process observed. `/usr/bin/java` is the macOS launcher, not evidence of an installed JDK. | No applicable native processor path |
| Crosstown MacBook | Live SSH: arm64, Apple M2 Max. PyCharm's bundled release metadata reports Java 25.0.4, JBR-25.0.4+1-508.27-nomod, OS_ARCH aarch64; `file` confirms its Java executable is Mach-O arm64. No separately registered JVM. | Historical Java inventory match verified; this native JVM is not affected by this processor-specific issue |
| dylans-mac | Live SSH: arm64, Apple M4 Pro; no registered JVM. | No applicable native processor path |
| Windows main / RTX 5090 desktop and Windows Cabin | Both offline in Tailscale. Main desktop's WSL reverse-SSH listener on port 22022 refused connection. The prior Windows inventory did not establish CPU model or complete Java coverage. | Unverified; check CPU flags and installed/bundled Java when online |
| Reachy | October 22 inventory reports aarch64; November 22 SSH through Crosstown timed out. | Historical ARM evidence only; no fresh attestation |

No Java upgrades, JVM flags, service restarts, browser changes, inventory
timestamp refreshes, or advisory-monitor changes were made. Work-managed hosts
remain excluded. This review does not attest cloud instances, AWS accounts,
container images, or emulated workloads. The briefing's historical Java hint
came from PyCharm on Crosstown, not a confirmed affected server.

**Windows assessment from saved context:** `DESKTOP-R9JS0OK` is the RTX 5090
(32 GB VRAM) Windows 11 Home desktop with Ubuntu 26.04 WSL and documented
Python/Node/CUDA/media/reconstruction workloads. Those records do not establish
an affected Java workload. The October 22 Windows survey explicitly covered
active Node paths, selected application metadata and two browsers; it was not
a Java inventory and did not record the CPU model. An RTX GPU cannot identify
the host CPU or its AVX-512 VBMI support. CurseForge was retired during the
October TLS work, but game installations and mods were preserved, so bundled
game Java remains a possible inventory gap, not a confirmed installation.
`DESKTOP-4G2S6KQ` is the Cabin Windows PC and was already offline during that
audit; saved records do not establish its CPU or Java version either. These
facts justify targeted checks when reachable, not a confirmed-exposure claim
or a blanket Java upgrade. Processor applicability is the first decisive
check, followed by actual JVM builds and their untrusted-input paths.

For an online x86-64 machine, collect the processor model and AVX-512 VBMI
availability, each actual JVM vendor/version/architecture (including bundled
and WSL/container runtimes), and whether any running application decodes
untrusted input. Only then select the vendor's fixed build. AWS lists patched
Corretto builds and `-XX:-UseBASE64Intrinsics` as an interim alternative when
an affected workload cannot be patched immediately; neither is needed for the
verified native ARM JVM above. Keep offline and cloud scope explicitly open.

## Security advisory monitoring repair — November 1, 2026

The daily collector failed October 24–November 1 because the incident index
grew beyond its 1 MB response limit. On November 1 the valid index was about
1.28 MB with 854 incidents. Recovery also exposed an unavailable
`openai/gpt-5.6-sol` model pin. The briefing's urgent-findings-only policy had
hidden collection failures and the stale October 22 cache.

- Raised only the exact incident index ceiling to 4 MB / 2,500 incidents;
  detail pages, publisher sources and redirects retain their 1 MB limit and
  existing destination validation.
- Moved this collector to `openai/gpt-6.1-sol`, retaining high reasoning and
  local tool-free inference. A live request through existing account access
  succeeded. Global model configuration and authentication were unchanged.
- Added a deterministic `monitoringWarning` for unavailable/stale cache, failed
  collection or device observations older than seven days. The deployed Dylan
  briefing prompt always includes this warning independently of advisory urgency.
  Verified the live prompt and preserved its schedule, model, delivery and
  unrelated instructions; no briefing was sent during validation.
- Deployed the collector and cache-only briefing helper with private rollback
  copies. The 120 targeted collector, briefing and cron-contract tests passed,
  along with Python syntax checks. A controlled attended collection finished at
  14:29 UTC with `status=ok`: all 854 advisories screened, two source-backed
  reviews validated, zero verification errors and 227 reviews still pending.
  The 24-minute soft limit stopped new reviews as designed; a fresh cache was
  published. The cache-only morning helper no longer reports stale results or
  collection failure. The daily continuation ledger was preserved, including
  the original failed attempt; the next scheduled window receives its normal
  allowance without a manual reset.
- Device observations remain dated October 22 and require a separate attended
  resurvey. Do not refresh their timestamps merely because collection succeeds.

The owner subsequently requested immediate processing of all 227 pending reviews.
The attended catch-up completed at 16:08 UTC on November 1. Every original queue
entry has a newly validated, published assessment matching its checkpoint, and
both the collector and cache-only morning helper report zero verification backlog.
Outcomes for those 227: 1 affected, 19 possibly affected, 11 not applicable and
196 unknown, all qualified by the dated inventory and available primary evidence.
Unknown does not mean unaffected; this is not a current fleet clearance.

The catch-up exposed two collector issues, now fixed and deployed:

- Invalid evidence citations now get one corrective attempt within the existing
  two-attempt model budget, shared with timeout retries. Exact source matching
  and the 25-word ceiling remain mandatory; repeated invalid output preserves
  the previous finding and stays pending. Both repeatedly rejected reviews
  recovered with validated citations.
- A source URL containing a raw space raised `InvalidURL` outside the intended
  per-source error handling and stopped one batch. Reject raw spaces/control
  characters before parsing or DNS, then continue checking other approved
  sources. The interrupted batch's two completed reviews resumed from checkpoint.

All 82 collector tests, Python syntax checks and diff checks passed. Both deployed
collector copies match tracked source. The daily continuation ledger and schedule
were preserved; no fleet changes, remediation, briefing delivery, commit or push
was performed. The helper still warns about the October 22 device observations;
existing resolution-receipt review and historical continuation diagnostics remain.

## Browser and Tailscale update rollout — November 1, 2026

Owner authorized browser and Tailscale updates after the live triage below.
Work performed around 18:15–18:30 UTC; this is a partial rollout, not fleet-wide
clearance or a replacement for the dated fleet inventory.

| Host | Applied and verified | Remaining |
| --- | --- | --- |
| Mini | Chrome 156.0.8078.80 installed through Google Updater; both default and finance PinchTab processes map the new framework. Firefox 159.0 already installed; running executable and XUL inode match the installed files. App Store Tailscale updated to 1.104.4; running backend reports that version, Running/online, with Tailscale SSH still disabled. | Authenticated remote gateway UI not tested. |
| Crosstown | Chrome 156.0.8078.80 installed through Google Updater. Signed/notarized standalone Tailscale 1.104.4 package installed its app payload. | Chrome relaunch and Firefox 158.0.1 → 159 remain pending. Tailscale package postinstall failed opening the GUI (`procNotFound`, -600); the old 1.98.8 extension was still active immediately afterward. A detached user-session quit/open attempt was followed by loss of tailnet reachability. New extension activation is **not verified**. Owner asked to open Tailscale locally and report connection/prompt/error state. |
| dylans-mac | On owner-confirmed reconnection, Chrome 156.0.8078.80 passed renewed strict deep signature, Google Team ID and Gatekeeper checks, then replaced 156.0.8078.76 with the prior app retained for rollback. Verified the running process maps 156.0.8078.80. Tailscale backend remains 1.104.4, Running/online, with Tailscale SSH disabled. | No remaining update in this host's checked Chrome/Tailscale scope. |
| Windows | No change. | Managed `desktop-compute status --scope windows` still reports unavailable. |

Mini browser restart was scoped to the two idle PinchTab instances, with their
existing profiles and ports retained; the shared orchestrator was not restarted.
Automation tabs were recycled, not preserved as open tabs. Both deployed
`pinchtab-headless-instance acquire ... --trust-timeout 120` checks subsequently
passed the complete certificate gate. Relaunch exposed the resolver's assumption
that every profile directory uses a `prof_...` ID. The default profile instead
uses `profiles/default`. The tracked/deployed resolver now permits this legacy
layout only with a matching deterministic profile ID, a contained path, matching
state directory and bridge port. Certificate checks and unknown-state rejection
remain intact. All 28 browser preparation/trust Python tests passed, including
new mismatched-identity, stale-port/state and symlink-escape cases; Python compile,
deployment hash comparison and `git diff --check` passed.

The Mini Tailscale restart dropped its foreground Serve session. Runtime gateway
configuration still specifies loopback port 18789 with Tailscale Serve enabled.
Restored that existing gateway target with background HTTPS on port 443, retaining
the pre-restoration Serve configuration privately. Serve now reports its HTTPS
listener. The local gateway, finance 8585 and forecast 8586 each return HTTP 200.
The tailnet HTTPS check returned HTTP 403 with a proxy-related response; no
authenticated or remote-client UI success is claimed. No Funnel, ACL, account,
credential, trust-policy or gateway-process change was made.

Rollback/staging artifacts are private machine-local temporary directories:

- Mini update staging, previous resolver and Serve snapshot:
  `/var/folders/g4/yf4myw6x7g7c0yr5tnf9h9200000gn/T/browser-tailscale-update-mzmh4nt2`.
  Chrome pre-update application clone: sibling `chrome-update-w6mz48b4`.
  Verified Mozilla Firefox 159.0 image is staged here for Crosstown; it passed
  strict deep signature verification, Mozilla Team ID and Gatekeeper assessment.
- Crosstown Tailscale package, pre-update app clone, safe state hashes and installer
  logs: `/var/folders/py/yqsbrfvn067fm01h0wb0dkl40000gn/T/tailscale-security-update-9h246qze`.
  Chrome pre-update clone: sibling `chrome-update-nji_peeo`.
- dylans-mac verified Chrome staging:
  `/var/folders/35/2bxtys815rgc0xhltnkbsnw80000gp/T/chrome-security-update-zb34jfbf`.

App clones are named `.saved-app` to avoid registering duplicate applications;
they are emergency rollback artifacts, not safe versions to relaunch routinely.
On the subsequent dylans-mac reconnection, Chrome's native restart request closed
the old browser but did not immediately reopen it. Opening the installed app
with `--restore-last-session` started the verified new runtime; browser content
was not inspected. Its staging directory now contains the old `Chrome.saved-app`
and safe installation/verification receipts. The vendor disk image was unmounted
after verification. Crosstown's SSH transport remained unreachable on this follow-up.
No security finding was marked resolved, no inventory date was refreshed, and
no changes were committed or pushed during this rollout.

## Live triage of the 20 flagged reviews — November 1, 2026

Read-only follow-up to the completed 227-review catch-up. Checked the Mini,
Crosstown MacBook, dylans-mac and Reachy at approximately 17:59–18:10 UTC.
Windows' managed helper remained unavailable on two checks; the documented
maintenance transport check found its Mini loopback SSH tunnel refused the
connection. No Windows version claim was refreshed. No app installation,
restart, robot action, trust-store change, finding suppression or cache rewrite
was performed. The October 22 fleet inventory is still dated evidence; these
notes do not silently refresh it or constitute a new compromise assessment.

### Fresh observations

| Component | Mini | Crosstown MacBook | dylans-mac |
| --- | --- | --- | --- |
| Chrome installed | 156.0.8078.74 | 156.0.8078.76 | 156.0.8078.76 |
| Chrome mapped into observed processes | 155.0.8059.80 | 156.0.8078.76 | 156.0.8078.76 |
| Firefox installed | 159.0 | 158.0.1 | Not present in checked application location |
| Tailscale app/CLI | 1.104.1 | 1.98.8 | 1.104.4 |
| Tailscale SSH (`RunSSH`) | Disabled | Disabled | Disabled |
| Tailscale Serve | Configured | Not configured | Not configured |

Chrome's mapped framework observation establishes a pending relaunch on the
Mini in addition to the newer update requirement. Firefox's installed version
does not establish the version already loaded by a long-running process.
Mini Serve has two host endpoints with one observed mount each and no Unix
socket backend; capability-policy applicability was not established. Do not
declare all Serve issues absent solely from these counts.

Reachy still runs `6.18.50+rpt-rpi-v8`, package `1:6.18.50-1+rpt1`.
Both its cached package policy and a fresh HTTPS read of Raspberry Pi's official
Trixie arm64 package index offer that same version. POSIX timers and MPTCP are
compiled in, MPTCP is enabled, and IPv4 listeners require reachability review.
No qemu/Firecracker/libvirtd/dockerd process or loaded tun/vhost/kvm module was
observed. These checks establish neither external Internet reachability nor
vendor backport absence. The installed changelog had no mentions of the three
kernel CVEs below; missing changelog mentions are not proof of missing patches.

Reachy's app environment contains Brotli 1.2.0 and Pillow 11.3.0; a running
Python process maps both native libraries. No `olefile` distribution or module
was found in that environment. This narrows the reported FPX path, not every
possible Python import path or image-decoding vulnerability. On dylans-mac,
Homebrew's active links now select Brotli 1.2.1 and FreeType 2.15.0; the older
Brotli keg remains installed. Crosstown's recorded FreeType is 2.14.3.

### All 20 findings and disposition

| Finding | Attended disposition / next action |
| --- | --- |
| [Chrome October 2026 update](https://chromereleases.googleblog.com/2026/10/stable-channel-update-for-desktop_02107719452.html) | Current update task on all three Macs: installed and observed running versions are below Google's October 29 Windows/Mac 156.0.8078.79/.80 release. Coordinate the Mini's automation/browser relaunch. Windows requires reconnection and a fresh check. |
| [Chromium CVE-2026-11645](https://cveawg.mitre.org/api/cve/CVE-2026-11645) | Narrow the old Chromium 148 matches using the previously verified Electron 42.4.0 backport, reconfirmed in [upstream PR #51934](https://github.com/electron/electron/pull/51934). Cursor 42.11.16, Discord 42.11.15 and 1Password 42.11.1 exceed that Electron fix release. OpenVPN's Chromium 138 remains a vendor-backport gap. |
| [Chromium CVE-2026-2441](https://cveawg.mitre.org/api/cve/CVE-2026-2441) | OpenVPN Connect 3.8.2 on dylans-mac still embeds Electron 37.3.1 / Chromium 138.0.7204.235, below the Chrome 145.0.7632.75 boundary. No OpenVPN UI process observed; vendor patch evidence still needed. |
| [Chromium CVE-2026-5281](https://cveawg.mitre.org/api/cve/CVE-2026-5281) | Same OpenVPN bundle; the CNA also requires an already-compromised renderer. Do not treat installed metadata as a demonstrated exploit. |
| [Chromium CVE-2026-85046](https://cveawg.mitre.org/api/cve/CVE-2026-85046) | OpenVPN, Spotify's Chromium 151 and dylans-mac's Claude Electron 44.2.0 / Chromium 152.0.7977.76 remain candidates against the 152.0.7977.82 floor. Newer Granola/Linear/Notion and Crosstown Claude builds exceed that floor; older Electron branches require backport evidence. |
| [Chromium CVE-2026-87491](https://cveawg.mitre.org/api/cve/CVE-2026-87491) | The 153.0.8010.36 Chrome boundary still leaves vendor-bundled Chromium 138/148/151/152 candidates. Group by owning application; do not patch embedded frameworks manually or assume upstream Chrome ranges prove downstream exposure. |
| [Chromium CVE-2026-3909 / 3910](https://cveawg.mitre.org/api/cve/CVE-2026-3909) | OpenVPN's Chromium 138 is the concrete older bundle below Chrome 146.0.7680.75. Other checked current Chrome installations exceed that floor. |
| [Chromium CVE-2025-14174](https://cveawg.mitre.org/api/cve/CVE-2025-14174) | OpenVPN's Chromium 138 is the concrete older Mac bundle below Chrome 143.0.7499.110; actual ANGLE use and vendor coverage remain unverified. |
| [Chromium CVE-2025-10585](https://cveawg.mitre.org/api/cve/CVE-2025-10585) | Same OpenVPN bundle below Chrome 140.0.7339.185. Broad service-owner asset lists are evidence gaps, not confirmed deployed vulnerable V8 instances. |
| [Chromium CVE-2025-13223](https://cveawg.mitre.org/api/cve/CVE-2025-13223) | Same OpenVPN bundle below Chrome 142.0.7444.175. Review the owning application once for this group of alerts. |
| [Firefox October 2026 update](https://www.mozilla.org/en-US/security/advisories/mfsa2026-118/) | Mini has Firefox 159 installed; Crosstown still has 158.0.1 and needs the vendor update/relaunch. Do not close the entire multi-host finding from the Mini's update alone. |
| [eMudhra / Go CVE-2026-111943](https://cveawg.mitre.org/api/cve/CVE-2026-111943) | Both Macs' inspected `gh` binaries now embed Go 1.27.3; dylans-mac `op` embeds fixed Go 1.26.10. Older Go builds remain in other clients. Prior actual TLS rejection tests are stronger than build-number inference, but were not repeated here; custom stores and untested client paths remain gaps. Electron-specific distrust coverage is also vendor-dependent. |
| [FreeType CVE-2025-27363](https://cveawg.mitre.org/api/cve/CVE-2025-27363) | The known 2.14.3 / 2.15.0 installations are outside the <=2.13.0 affected range. Unknown bundled copies do not constitute an identified affected installation. Retain an inventory gap rather than an urgent patch claim. |
| [Reachy Infinity Core / CVE-2026-98260](https://cveawg.mitre.org/api/cve/CVE-2026-98260) | Current kernel precedes upstream 6.18.54 and has POSIX timers enabled. Local-execution and vendor-backport questions remain; obtain a vendor-confirmed patched kernel. No exploit executed. |
| [Reachy TCP CVE-2026-98432](https://cveawg.mitre.org/api/cve/CVE-2026-98432) | Current kernel precedes upstream 6.18.56; TCP listeners and enabled MPTCP make this a priority patch-provenance/network-scope review. No WAN reachability or exploitability demonstrated. |
| [Reachy PwnEscape CVE-2026-99999](https://cveawg.mitre.org/api/cve/CVE-2026-99999) | Current kernel precedes upstream 6.18.57, but no observed VM/guest-host networking role establishes the reported attack path. Track with the kernel update, not as a demonstrated Internet-facing VM escape. |
| [Node/Brotli CVE-2026-111497](https://cveawg.mitre.org/api/cve/CVE-2026-111497) | Concrete next step: Reachy's loaded Brotli 1.2.0 needs a compatible 1.2.1-or-newer fix and a coordinated consumer restart. dylans-mac's active Homebrew link is already 1.2.1. Preserve separate Node/Electron/vendor runtime gaps; compiler or standalone Node updates do not patch bundled copies. |
| [Nx Console CVE-2026-48027](https://github.com/nrwl/nx-console/security/advisories/GHSA-c9j4-9m59-847w) | No Nx extension manifests or named kitty script/LaunchAgent/update-state/temp-path indicators were found in dylans-mac's inspected standard locations. This supports lowering current-installation concern, not historical compromise clearance. Cursor's mere presence is insufficient evidence of exposure. |
| [Pillow CVE-2026-112398](https://github.com/python-pillow/Pillow/security/advisories/GHSA-5x8w-8jj5-q52h) | Installed/loaded 11.3.0 is below the publisher's 13.0.0 fix, but `olefile` is absent from the checked app environment. The reported FPX attack prerequisite is not established; review compatibility and actual input paths before upgrading or claiming exploitation. |
| [Tailscale Tailworm](https://tailscale.com/security-bulletins) | dylans-mac 1.104.4 meets the vendor fix. Mini 1.104.1 and Crosstown 1.98.8 remain update candidates. All three have Tailscale SSH disabled, narrowing TS-2026-014/015; Mini's active Serve warrants additional attention. Coordinate updates because they affect remote access. |

Embedded Chromium/Node version mappings were checked against [Electron's release metadata](https://releases.electronjs.org/releases.json).
OpenVPN's [current release notes](https://openvpn.net/connect-docs/macos-release-notes/)
publish 3.9.1 and signed-package checksums, but do not establish its embedded
Chromium version; inspect a verified package before calling that update a fix
for these browser CVEs. No package was installed or downloaded for execution.

## Bundled browsers and consolidation — October 22, 2026

Attended inventory distinguished embedded Chromium from application version
numbers and checked vendor backports for **CVE-2026-11645 only**. Chrome's
upstream fixed release is 149.0.7827.103 on macOS. Electron 42.4.0 backported
the fix into Chromium 148 (upstream V8 commit `c6bfbe7c4e84`, issue 506689381);
Electron 41.8.0 also carries it. A major-version comparison alone would wrongly
flag newer Electron 42 applications.

- Installed Chrome on Mini/Crosstown/dylans-mac: 155.0.8059.86,
  155.0.8059.86, and 156.0.8078.47. Prisma's actual embedded Chrome on
  dylans-mac is 155.0.8059.85. These exceed this CVE's version floor.
- 1Password on all three Macs uses Electron 42.11.1, covered by the backport.
  Crosstown Notion uses Electron 44.9.1. On dylans-mac, Claude/Slack/Granola/
  Orca use Electron 44.2.0/44.4.5/44.0.0/43.1.0, respectively.
- Older inactive candidates still require vendor updates or retirement:
  Crosstown Claude, Discord, Linear, Slack, and Spotify; dylans-mac Cursor,
  Notion, Linear, OpenVPN Connect, and Spotify. Custom-vendor backports remain
  unverified; these observations are not exploitability tests.
- Main Windows Codex package 26.1016.8622.0 now embeds Chromium 155.0.8059.80;
  active Discord embeds Electron 42.11.15 / Chromium 148.0.7778.280 (backport
  covered). Edge/WebView2 155.0.4283.62 exceed their fixed release. This does
  **not** close the separately accepted Windows Node-helper gap.
- With explicit owner approval, retired Crosstown 1Clipboard 0.1.8
  (Electron 0.35.6 / Chromium 45.0.2454.85). App is recoverable at
  `~/.Trash/retired-1Clipboard-20261022.D1P7br/1Clipboard.app`; its main binary
  execute bits were removed, and LaunchServices registration was removed.
  Application data/settings were preserved. No process or LaunchAgent matched;
  the narrow login-item lookup timed out, so no blanket login-item claim.

### Consolidation rollout and blocking evidence

- Owner approved PinchTab consolidation, installed Chrome for website tooling,
  and retirement of obsolete downloads after verifying consumers. The Mini
  website work is pushed as `6ca87327` on `fix/system-chrome-browser-tooling`,
  based on the existing held Node-security branch, not merged or deployed to
  the website. Narrow laptop commits are preserved on separate rollout branches:
  `83825db` (`rollout/system-chrome-crosstown-20261022`) and `9fb896b`
  (`rollout/system-chrome-dylans-mac-20261022`). Unrelated laptop work is untouched.
- Local and CI E2E/prerender now explicitly use `channel: 'chrome'` with isolated
  profiles. Prerender owns a loopback Vite preview server on an allocated port;
  removed its broad `pkill` cleanup. Playwright client update is scoped to
  1.64.1 and its two companion packages, with browser download disabled.
- Laptop website edits are narrow local branch patches on their older checkouts,
  not a pull/reset. Crosstown's sitemap change and dylans-mac's session notes,
  untracked AGENTS file and agent directory remain intact. Their older prerender
  cleanup is not run during the isolated browser verification.
- Amazon skill migration is **staged, not deployed**. Skill-creator guidance
  preserved purchase/credential approval boundaries and replaced historical
  shared-browser kills with explicit PinchTab instance/tab ownership and a
  fail-closed acquisition step. A future attended login uses a dedicated profile;
  no cookies were copied or accounts accessed.
- Migration audit used a new agent session. Instance creation returned HTTP 403;
  owner explicitly approved the existing operator connection **for that dedicated
  test instance only**. The existing acquisition gate then failed all three
  bounded attempts: two ordinary controls passed, six incident chains were
  rejected, six were accepted. It stopped the new instance; no matching running
  instance remained. This is fresh trust evidence, not permission to bypass
  the check or a blanket assessment of existing profiles.
- Financial automation is unchanged: BoA already uses narrow raw CDP to
  PinchTab; other providers still need their Playwright authentication/storage/
  network-response contracts migrated and tested. Keep Mini Chromium revision
  1223 while that consumer remains. No scheduled scrape, re-authentication,
  credential access, shared browser restart, or cache/assessment clearing occurred.
- Retired full/headless Chromium revision 1208 on Mini and dylans-mac, and
  revision 1200 on Crosstown. Verified no cache-owned browser processes, traced
  package registration links, changed both laptop website launch sites, and
  tested installed Chrome in isolated credential-free fixtures. Repeat checks
  after moving the downloads also passed. Mini 1208's registered owner was an
  old one-off npm executor; finance owns 1223, and OpenClaw's newer client pins
  1243. No package registration, profile, cookie, or finance state was removed.
  The six downloads remain recoverable (about 1.5 GiB, not freed disk space):
  Mini `~/.Trash/retired-playwright-20261022.8awnxV`, Crosstown
  `~/.Trash/retired-playwright-20261022.YrqcUD`, dylans-mac
  `~/.Trash/retired-playwright-20261022.lFRI6x`. Do not restore these as secure
  browsers. Laptop pre-edit source copies are in each host's
  `/tmp/browser-consolidation-20261022/`; their original source remains in Git.
- Mini validation: 301 unit tests, 32 browser smoke tests, lint, typechecks,
  route verification, and hard bundle budgets pass. The pre-existing soft chunk
  budget remains exceeded. Playwright 1.58.2 completed smoke assertions but hung
  on shutdown; 1.64.1 rerun completed normally in 24.3 seconds. Laptop proof is
  limited to browser launch, local fixture interaction and clean shutdown; their
  stale checkouts were not broadly upgraded or run against private services.
- Next: investigate the fresh-profile certificate rejection failure, then prove
  an isolated provider adapter before changing financial production defaults.
  Runtime consolidation does not remediate Chromium embedded in desktop apps.

### Isolated PinchTab diagnosis — October 22, 20:26–20:30 ET

The preceding migration and outstanding-only briefing work is committed/pushed
in dotfiles `1bca174` and `aa312f7`. Revalidation passed 109 targeted Python
tests and four Node browser-gate tests. Repository-owned website Actions remain
disabled under the existing runner hold; no merge or production publish occurred.

Reused only the explicitly authorized, credential-free
`browser-consolidation-audit-20261022` profile through the local operator
connection. No session permission, shared profile, financial state, browser
launch flags, or global security setting was changed.

1. Chrome 155.0.8059.86 again accepted all six direct incident chains and
   rejected all six cross-signed chains, with both ordinary controls passing.
2. Its own `chrome://components` page reported **CRLSet 0.0.0.0**. The audit
   profile had no downloaded CRLSet. This is missing revocation data despite
   an updated Chrome executable, not an authentication failure.
3. Left this account-free audit instance running outside normal acquisition
   solely for diagnosis. Chrome automatically installed **CRLSet 10853**;
   its component file timestamp is 20:27:23 ET (instance start 20:26:13).
   The later manual CRLSet-only update request found 10853 already installed
   and returned up-to-date; the manual click did not cause the initial install.
4. The unchanged verifier then rejected **all 12 chains**, with both controls
   passing, on its first attempt. No error was reclassified or ignored.
5. Stopped only that audit instance and restarted the same profile through the
   normal acquisition wrapper. Its first probe still showed 6 accepted / 6
   rejected while data loaded; a bounded retry passed and acquisition returned
   successfully. Released that task-owned instance; no matching instance remains.

**Diagnosis:** revocation-data initialization is slower than the current fresh-
profile acquisition window. The wrapper correctly fails closed, but stopping
a new browser after that short window can prevent it from completing initial
component download. A warmed profile survives restart and passes the existing
gate after its short loading delay. The CRLSet observation and before/after
checks support this explanation; they do not establish every component's timing
or clear other browser profiles, applications, or CVEs.

**Fix (implemented below):** separate bounded, credential-free profile
preparation from normal acquisition. Let an explicitly owned new profile obtain
Chrome's signed component updates, keep account navigation unavailable, require
the same 12 rejections plus two controls, and stop on a firm deadline or error.
Retain the per-acquisition test even for prepared profiles. Do not make arbitrary
sleep, CRLSet version alone, a cached pass, manual certificate copying, or relaxed
TLS verification sufficient for clearance. Financial migration remains paused
pending provider-contract tests and an explicitly approved account-profile cutover.

### Bounded profile preparation — October 22, 20:41 ET

Implemented `pinchtab-headless-instance prepare NEW_PROFILE` with its paired
`pinchtab-browser-prepare.py`, deployment ordering, and lifecycle tests. This is
an attended, explicitly authorized operator workflow, not a permission fallback
for restricted agent sessions. It rejects existing profiles, requires the shared
daemon already healthy, and starts only its own new credential-free profile.
It uses Chrome's normal component updater with a 600-second maximum preparation
budget and up to 30 additional seconds for verified cleanup. Known canary
acceptances retry; after provider-rollout tests exposed transient whole-probe
timeouts, one such timeout may retry within that same budget. A second probe
timeout, other errors/inconclusive probes, failed controls, or the overall
deadline abort without clearance. Success requires the unchanged 12-canary/two-control
gate and stopping the owned instance. Ordinary acquisition still checks again;
there is no persisted clearance or automatic account navigation.

Live verification used two fresh dedicated audit profiles:

- `browser-preparation-audit-20261022-v1`: two not-ready reports, then a probe
  error. Preparation failed closed and stopped its instance. Downloaded CRLSet
  data was present afterward, but that alone does **not** clear this profile.
- `browser-preparation-audit-20261022-v2`: two not-ready reports, then all 12
  rejections and both controls passed at 83 seconds. Preparation returned only
  after stopping the instance. Confirmed no active instances for either profile.
- Restarted v2 through the deployed Homebrew-symlinked acquisition wrapper:
  its first probe saw six accepted chains while revocation data loaded, then
  the unchanged bounded retry passed. Released the owned instance and verified
  no audit instances remained. The installed preparation entrypoint also rejected
  reuse of this existing profile without starting anything.

The Mini's helper and wrapper were narrowly deployed; paired existing gate
dependencies matched source. No shared service restart, global security-setting
change, financial login, or financial browser-cache retirement was performed.
The first live test also exposed the valid empty/default PinchTab server-port
configuration; the helper now handles it with regression coverage.

Verification: 53 targeted Python tests, four Node gate tests, Python compilation,
shell syntax, whitespace checks, and `sync.sh validate` passed. Installer dry run
selected the new helper and wrapper but exited 2 on the pre-existing staged
Amazon-skill conflict, which was left untouched; no broad installer was run.

### First financial-provider migration — October 22

Committed/pushed the original preparation fix as `5d7077c`. Provider rollout
exposed intermittent whole-probe timeouts: preparation now permits one bounded
retry for that specific failure, still requiring a fresh complete pass; a second
timeout or other inconclusive result aborts. New BWSC profiles failed closed
without receiving credentials. Subsequent normal acquisition of
`finance-bwsc-v3` passed the unchanged gate. Added explicit headed-mode port
resolution for attended validation; ordinary acquisition remains headless-only.

The installed Playwright 1.60 client works with PinchTab Chrome when using
`connect_over_cdp(no_defaults=True)` and a separate ephemeral context. A
credential-free fixture passed input, network response, and storage-export
contracts. New financial `financial_browser.py` enforces provider profile
binding, a provider lock, trust-before-state injection, sanitized child
environment, no default-context access, and owned-instance cleanup.

BWSC's old saved state was expired in both HTTP and PinchTab. With owner approval,
an isolated headed browser passed the gate, then the owner signed in over VNC.
The resulting protected state passed HTTP and PinchTab validation with exact
payload parity. Promoted BWSC's headless recovery/renewal backend and refreshed
canonical session state with a protected backup (see FINANCIAL-DASHBOARD.md).
No passwords were submitted by the agent, no financial data was imported, and
no full weekly scrape was run. Other provider migrations and headed/manual
compatibility paths remain; Chromium revision 1223 is still required.

Verification: 344 financial tests plus 15 subtests, 56 dotfiles tests, Python
compilation, and whitespace checks passed. The new retry and headed resolver
were narrowly deployed with backups under
`/tmp/pinchtab-preparation-retry.piHJWT/`; no shared daemon was restarted.

### Financial migration completion and Chromium retirement — October 22

Completed the remaining finance consumers: Eversource, National Grid gas and
electric, and PennyMac now default to dedicated trust-gated PinchTab profiles.
BWSC remains migrated and BoA's existing exact-profile raw-CDP path is unchanged.
All five migrated scrape paths passed read-only HTTP/browser checks with exact
payload parity. The owner renewed expired Eversource/National Grid sessions over
VNC; canonical state was promoted after validation with private backups and
temporary login files removed. No agent submitted passwords or imported data.

National Grid exposed a repeatable cold-start readiness gap: a prepared profile
could accept six canaries before revocation data took effect. Added opt-in
`acquire PROFILE --trust-timeout 120`, used by finance only. It keeps the browser
credential-free while repeating the unchanged gate, permits one whole-probe
timeout retry, and requires a complete fresh pass. Other inconclusive results
and exhausted budgets abort; no cached clearance or certificate exceptions.
The verification-only mode never creates/stops profiles; acquisition retains
ownership. Ordinary acquisition keeps its existing 20-second gate. Deployed
the paired helpers with backup `/tmp/finance-trust-wait-deploy.yndbnH/`.

All direct/manual scraper launches now explicitly select installed Google
Chrome, with an AST regression test against reintroducing implicit downloaded
Chromium. The finance Playwright package was the only registered consumer of
revision 1223, and neither binary was running. Moved exactly `chromium-1223`
and `chromium_headless_shell-1223` (about 531 MB) out of the Mini's active cache
to `~/.Trash/retired-finance-chromium-20261022-kegchji4/`; recovery remains possible.
No other cache entries, financial data, credentials, browser profiles, or
installed Chrome were removed. This is not clearance for Chromium embedded
inside unrelated desktop applications.

Verification after retirement: BWSC's real HTTP/PinchTab parity check passed,
the credential-free PinchTab input/response/storage fixture passed, and installed
Chrome 155.0.8059.86 launched successfully with both download paths absent.
All owned migration instances were stopped. Weekly contract-v2 preflight passed;
the existing financial LaunchAgent remained running and its API returned 200.
679 financial tests plus 84 subtests, 30 helper tests plus 25 subtests, four Node
gate tests, compilation/shell syntax, whitespace, and `sync.sh validate` passed.
No full weekly scrape, artifact/database import, schedule change, or shared
service restart was performed. Future unattended re-authentication remains
unproven; the attended runs establish session reuse and browser/data compatibility.

### Briefing evidence reconciliation — October 22 evening

Rechecked absence of the Mini's full/headless 1208 and 1223 downloads, Crosstown's
1200 downloads and 1Clipboard application, and dylans-mac's 1208 downloads.
Updated only seven existing inventory component observations (retired 1Clipboard
and embedded metadata, finance's retained Playwright protocol client, and the
three website source-lockfile packages), plus eight explicit retired-download
records. Website versions remain source-only evidence, not deployment clearance.
Unrelated host/component dates and the fleet's oldest observation are unchanged.
The scheduled collector retains its existing inventory path; retired records
remain auditable but no longer enter active-runtime matching.

Recorded five snapshot-bound **partial** reconciliation receipts for the cached
browser findings. Their briefing prose now requests only remaining desktop-app
and vendor-browser checks. Status, asset sets, primary evidence and original
assessment/change dates are preserved: all 30 outstanding assessments remain
unknown and the 171-advisory backlog is unchanged. No whole finding was closed,
model assessment overwritten, checkpoint/cap reset, or briefing sent. Tomorrow's
08:00 cache-only preview was verified; the next collection uses corrected inputs.

Private before-images and attended evidence are in
`~/.local/state/security-inventory/2026-10-22-fleet-followup/browser-reconciliation-0j9rw9h3/`.
The collector was narrowly redeployed with backup
`/tmp/security-reconciliation-deploy.CFgDW1/`; no LaunchAgent/gateway restart,
schedule, credential, or mailbox changes. 99 targeted tests plus 27 subtests,
compilation and whitespace checks passed. Receipt schema v2 makes legacy readers
fail open to displaying findings rather than mistake partial work for clearance.

Chrome documents [CRLSets as its emergency revocation mechanism](https://www.chromium.org/Home/chromium-security/crlsets/)
and [component updates as asynchronous startup work](https://github.com/chromium/chromium/blob/main/components/component_updater/README.md).
Local diagnostic source is retained at
`/tmp/browser-consolidation.wrt2Pz/inspect-components.cjs`; it targets only the
audit loopback endpoint, reads public component metadata, and closes its own tab.

Primary references: [Google fixed release](https://chromereleases.googleblog.com/2026/06/stable-channel-update-for-desktop_0153744567.html),
[Electron 42.4.0](https://github.com/electron/electron/releases/tag/v42.4.0),
[backport PR](https://github.com/electron/electron/pull/51934),
[upstream fix](https://chromium.googlesource.com/v8/v8/+/c6bfbe7c4e84),
[Playwright branded browser support](https://playwright.dev/docs/browsers#google-chrome--microsoft-edge).

### Desktop-runtime follow-up — October 22 evening

Read-only checks reached Mini, Crosstown, dylans-mac and the main Windows
desktop. Mac evidence combines app/framework plists, embedded version strings,
and process executable names without arguments. Windows checks read the files
of the running Discord and Codex GUI executables. These are installed-file
observations, **not process-memory probes or exploitability tests**. No app was
launched, quit, replaced or retired during this pass; profiles and data were
not read. No whole advisory finding is cleared by this pass.

| Host | Inactive update candidates | Observed embedded runtime |
| --- | --- | --- |
| Crosstown | Claude 1.1.2685; Discord 0.0.371; Slack 4.47.72 | Electron 39.5.0 / Chromium 142.0.7444.265; 37.6.0 / 138.0.7204.251; 39.2.7 / 142.0.7444.235 |
| Crosstown | Linear 1.32.4; Spotify 1.2.82.428 | Electron 41.3.0 / Chromium 146.0.7680.188; CEF / Chromium 143.0.7499.147 |
| dylans-mac | Cursor 3.2.16; Notion 7.25.0; Linear 1.32.4 | Electron 39.8.1 / Chromium 142.0.7444.265; 42.3.3 / 148.0.7778.218; 41.3.0 / 146.0.7680.188 |
| dylans-mac | OpenVPN Connect 3.7.1; Spotify 1.2.90.451 | Electron 28.2.10 / Chromium 120.0.6099.291; CEF / Chromium 146.0.7680.179 |
| dylans-mac | Granola 7.568.0; Orca 1.4.182 | Electron 44.0.0 / Chromium 152.0.7977.54; 43.1.0 / 150.0.7871.47 |

Prioritize supported vendor updates or owner-approved retirement, preserving
data. Being inactive reduces immediate exposure, but does not remove an app.
The table is an update queue, not a claim that every app has every listed CVE.
For example, Linear's Chromium 146.0.7680.188 exceeds the February/March
upstream fixed versions, but its Electron 41.3.0 predates the June 11645
backport. Vendor-specific changes still need verification after updating.

Important advisory-specific evidence:

- **85046:** running Claude on dylans-mac is Electron 44.2.0. Although its
  embedded Chromium is 152.0.7977.76, [Electron's release](https://releases.electronjs.org/release/v44.2.0)
  includes [PR 53479](https://github.com/electron/electron/pull/53479), which
  explicitly backports V8 fix `e0562d87ad9c` for Chromium issue 542403045.
  Do not flag it solely for being below Chrome's 152.0.7977.82 cutoff.
- dylans-mac Slack is Chromium 152.0.7977.130 and Crosstown Notion is
  152.0.7977.167. Both exceed that cutoff. Granola's Electron 44.0.0 predates
  the verified backport and remains an update candidate; Orca also requires
  vendor-fix verification. Mini's running Spotify contains Chromium
  151.0.7922.138 and remains a CEF/vendor-backport question, not clearance.
- All three Macs' 1Password bundles contain Electron 42.11.1 / Chromium
  148.0.7778.280. Crosstown already has stable 8.12.42; Mini and dylans-mac
  have 8.12.40. [The vendor's latest stable release](https://releases.1password.com/mac/stable/)
  is 8.12.42, so updating the other two does not by itself establish a new
  embedded engine. [Upstream V8 14.8.178.38 compiler source](https://github.com/v8/v8/blob/14.8.178.38/src/compiler/js-call-reducer.cc)
  and its Maglev source lack the sort-inlining functions changed by
  [the 85046 fix](https://github.com/v8/v8/commit/e0562d87ad9c17042b581582c99237d798572e67).
  This is evidence against a blanket older-version finding, not proof about
  vendor custom code. No password-manager interruption or security downgrade.
- Windows running Discord's file still reports Electron 42.11.15 / Chromium
  148.0.7778.280; Codex GUI file version is 155.0.8059.80. Its separately
  accepted Node-helper risk remains unchanged. Neither app was restarted.
- **Separate actionable vendor advisory:** installed OpenVPN Connect 3.7.1
  predates [3.8.2's privileged-helper fix for CVE-2026-9560](https://openvpn.net/connect-docs/macos-release-notes/).
  Vendor notes now also list 3.9.0 with a native Network Extension migration.
  Updating may require administrator approval and network-extension consent;
  do not replace only the UI bundle or disturb VPN configuration. Ask whether
  this client is still needed before an attended upgrade or full retirement.
- Slack's [October 20 release 4.52.182](https://slack.com/release-notes/mac)
  recommends updating for security improvements. Both laptop copies are older;
  dylans-mac's copy is running, so arrange a graceful restart rather than
  force-quit it. Current app releases for other candidates were located, but
  installer signatures and replacement runtime versions still need validation.

The five cached findings remain partial/unknown until their remaining scope is
resolved. Their snapshot-bound partial receipts now describe these specific
remaining actions rather than asking to rediscover embedded versions. The
cache-only briefing output was checked after import: 30 unresolved assessments,
171 backlog, and no new resolution warnings. Cache, checkpoint, health and
continuation files were byte-identical before/after receipt import. No collector
assessment, finding count, continuation cap or schedule was changed; no briefing
was sent. App update/retirement selection is awaiting the owner.

Protected metadata, receipt input and previous receipts are retained under
`~/.local/state/security-inventory/2026-10-22-fleet-followup/desktop-runtime-review.SQeyqP/`.

### Approved desktop updates and Orca retirement — October 22 late evening

Owner approved updating inactive candidates, then specifically retiring Orca
while preserving its data. **Slack is explicitly deferred** on both laptops;
its App Store channel was not replaced with a direct-download build. Running
apps on the Mini, dylans-mac and Windows were not force-quit or replaced.

| Host | Installed updates | Verified embedded runtime |
| --- | --- | --- |
| Crosstown | Claude 3.6556.2 | Electron 44.9.3 / Chromium 152.0.7977.167 |
| Crosstown | Discord 0.0.419 | Electron 42.11.15 / Chromium 148.0.7778.280 |
| Both laptops | Linear 1.32.7 | Electron 44.9.1 / Chromium 152.0.7977.167 |
| Both laptops | Spotify 1.3.6.1921 | Chromium 151.0.7922.138 |
| dylans-mac | Cursor 3.27.6 | Electron 42.11.16 / Chromium 148.0.7778.280 |
| dylans-mac | Notion 7.40.1 | Electron 44.9.1 / Chromium 152.0.7977.167 |
| dylans-mac | Granola 7.668.2 | Electron 44.4.2 / Chromium 152.0.7977.130 |

All nine app replacements passed strict deep code-signature verification,
expected vendor Team ID and bundle-ID checks, and Gatekeeper assessment before
and after installation. Versions were reread from their active paths. Each old
bundle was ZIP-archived and integrity-tested before replacement; the unarchived
superseded bundle was removed only after replacement verification. Recovery
archives contain old code: retain for recovery, not routine execution. App data
and profiles were not read, reset or migrated by our updater. Apps were not
launched for GUI testing. Crosstown's original Spotify failed signature
verification at `Contents/MacOS/Spotify.sig`; it was archived, not executed, and
replaced with a fully verified vendor copy. No incoming signature check was
relaxed, fuse changed, or app re-signed.

Orca 1.4.182 on dylans-mac is absent from `/Applications` and deregistered from
LaunchServices. Its validated recovery ZIP is
`~/.Trash/retired-Orca-91iv0uyc/Orca.app.zip`; application data is untouched.
No running app process or matching LaunchAgent/daemon was found. The background
items query returned exit 1, so login/background-item coverage is not claimed.

Owner completed the signed **OpenVPN Connect 3.8.2 (6009)** installer on
dylans-mac. App, helper-framework and helper-launch receipts agree on 3.8.2-6009.
The installed privileged helper's SHA-256 matches the signed installer payload;
its signature verifies and helper/agent processes were restarted during the
installation. This addresses the vendor's CVE-2026-9560 helper fix, **not the
browser gap**: the new app still embeds Electron 37.3.1 / Chromium 138.0.7204.235.
The vendor's notes list 3.9.0 and a Network Extension migration, but a candidate
3.9.0 DMG URL returned HTML, not an installer; it was neither trusted nor
installed. Obtain a verified vendor 3.9.0 package before that follow-up.

Remaining browser work is the held Slack update, OpenVPN's older embedded
engine, and vendor applicability/backport evidence (notably Spotify, whose
newest inspected release still uses Chromium 151). Granola's new Chromium
exceeds the 85046 cutoff. No blanket Node/TLS/browser clearance follows from
these updates. No passwords, VPN configuration, or account data were inspected.

Protected recovery archives and per-app verification records are on each host:
`~/.local/state/desktop-runtime-update.mNv1CM/` (Crosstown) and
`~/.local/state/desktop-runtime-update.bv4CIf/` (dylans-mac). Central rollout
evidence and before-images are under
`~/.local/state/security-inventory/2026-10-22-fleet-followup/desktop-runtime-rollout.OZuKRU/`.
Scoped inventory reconciliation updates only these changed bundles, adds their
observed embedded Chromium versions, and excludes retired Orca from active
matching. Five partial briefing receipts now omit completed work; no whole
finding is closed and assessment cache/checkpoint/cap/schedules stay unchanged.

## Node security rollout — 2026-10-21 (deployed, with explicit gaps)

### October 22 attended remediation — 20:19 UTC

- Maintenance commit `51fa19c` is pushed; 96 security/briefing tests pass.
- Owner confirmed Crosstown's macOS update was finished and explicitly approved
  Reachy's installation/reboot. Live Crosstown evidence is macOS 27.0.1, build
  26A434, beyond Apple's CVE-2026-65400 fixed release 27. This supersedes its
  old-version observation, not a blanket network/service clearance.
- Installed the staged signed Raspberry Pi kernel/header/support packages at
  `1:6.18.50-1+rpt1` using the reviewed no-removal/no-download plan. Preserved
  boot files under root-only `/var/backups/reachy-kernel-20261022/firmware` and
  retained the old kernel for recovery. No broad upgrade or autoremove.
- Reboot verified: running `6.18.50+rpt-rpi-v8`, above the Linux CNA's 6.18.22
  floor for CVE-2026-31431 and 6.18.38 floor for CVE-2026-53362. Package audit
  is clean; SSH, Bluetooth and the robot daemon are active. No exploit probe.
  Daemon API reported running version 1.9.0 with no error but a false backend-ready
  flag, also observed before reboot. The later attended readiness repair below
  supersedes that status observation; MQTT is still not cleared.
  No robot motion/audio command was sent during kernel remediation. Old recovery kernels are not approved
  secure rollback targets.
- Fresh read-only host observations and the attended receipt are protected at
  `~/.local/state/security-inventory/2026-10-22-post-remediation.WysmH5/`.
  The canonical fleet-followup inventory now references new, timestamped host
  snapshots while retaining its originals. Regenerated its report atomically;
  subsequent automatic passes will read the repaired versions. The current pass
  started before these repairs; its old-snapshot findings require reconciliation,
  not manual cache erasure. Changed inventory intentionally invalidates matching
  checkpoint inputs, so reassessment may extend beyond today's capped passes.
- The first maintained pass published at 20:27 UTC: 719 screened, 180 potential
  matches, ten review attempts, nine published assessments, one failed review
  retained in backlog, and 171 pending. Attended review of the new results found
  zero confirmed affected assessments, two possibly affected old-snapshot
  findings (Crosstown macOS and Reachy's Copy Fail kernel), six unknowns, and
  one not applicable. The other Reachy kernel finding retained its prior result.
  Known version findings are addressed above; no speculative patch/retirement
  was made for source-only/provider/derivative-browser unknowns. Windows Codex's
  accepted keep-running gap is unchanged. Automatic continuation remains capped;
  the full assessment/backlog is not complete and no fleet clearance is claimed.

Primary version evidence: [Apple CNA record](https://cveawg.mitre.org/api/cve/CVE-2026-65400),
[Copy Fail CNA record](https://cveawg.mitre.org/api/cve/CVE-2026-31431),
[IPv6 CNA record](https://cveawg.mitre.org/api/cve/CVE-2026-53362).

### October 22 attended Reachy readiness follow-up

- Identified a reporting defect in installed daemon 1.9.0: its internal readiness
  event and heartbeat were live, but the API status retained initialization values.
  Applied a narrow two-line patch with an original-file backup; six hardware-free
  checks pass (two reproduced the defect before patching).
- One attended daemon restart loaded the fix. Live API readiness is true, heartbeat
  age is below 0.1 seconds, motor loop approximately 49.6 Hz, and reported errors zero.
- Preserved wake-to-start policy. ClawBody was absent before wake; the owner then
  triggered the antenna gesture and confirmed the robot awake. Its control socket
  became ready with direct-voice ownership and microphone unmuted at volume 100.
  Process-running status preceded socket readiness during initialization.
- See [Reachy runbook](../REACHY.md#backend-readiness-and-wake-to-start-october-22-2026)
  for tracked patch, verification, backup, and update caveats. This repairs daemon
  telemetry and verifies the attended app-start path, not end-to-end voice, MQTT,
  or blanket robot security. A vendor update may replace the local package patch.

### October 22 attended advisory review — after Reachy readiness repair

Reachy fix/tests/runbook committed and pushed as `b6488af`; all six checks passed
again without starting apps or moving the robot. Reachy was left muted.

Reviewed the 41 published assessments: 34 unknown, four not applicable, and
three potentially affected entries based on pre-remediation observations. These
are **published-cache counts**, not new live exposure findings. The current
inventory contains the repaired Mac/Reachy versions and the Windows survey.
The collector rescreened changed inputs, then reached its daily three-pass cap
at 21:20 UTC: discovery paused at 501/720 with its checkpoint preserved. Its
published backlog remains 171; the next scheduled window can resume. This
attended review does not overwrite its cache/checkpoints, reset the
three-pass allowance, or claim the remaining automated assessment complete.

#### Evidence reconciled

| Finding | Attended disposition and limit |
| --- | --- |
| Reachy CVE-2026-31431 and CVE-2026-53362 | Running 6.18.50 exceeds the Linux CNA's 6.18.22 / 6.18.38 fixed floors. Today's kernel installation/reboot addresses both old-version alerts; no further robot restart required. |
| Mac Screen Sharing CVE-2026-65400 | All three October 22 Mac observations now show 27.0.1, beyond Apple's fixed 27 release. No Screen Sharing configuration or firewall change needed for this version finding. |
| Apple CVE-2025-43510 / CVE-2025-43520 / CVE-2025-31277 | Retrieved the missing Apple CNA records. macOS fixes are 26.1 for the first two and 15.6 for the third; all three current Mac OS observations are beyond those floors. This closes the missing macOS-version evidence, not every application WebKit copy. |
| Apple CoreGraphics CVE-2026-86950 | Apple CNA supplies macOS fixed versions 15.8.1 / 26.7.1; observed 27.0.1 is outside those stated affected ranges. No additional OS update indicated by this record. |
| Reachy Linux CVE-2025-39964 | Linux CNA marks 6.17 and later unaffected; current 6.18.50 is beyond that boundary. EchoNest's later distro-specific verification is recorded below. |
| Main Windows Defender CVE-2026-33825 / CVE-2026-41091 / CVE-2026-45498 | Recorded platform 4.18.26090.9 and engine 1.1.26090.9 exceed the respective Microsoft fixed floors 4.18.26030.3011, 1.1.26040.8, and 4.18.26040.7. This adds the previously missing third-CVE evidence. Cabin Windows remains offline/unverified. |
| Main Windows Shell CVE-2026-96951 | Recorded 26H2 build 10.0.26300.9711 equals Microsoft's exact fixed boundary for that release. The advisory's separate Outlook.com product is not an attestation about this desktop. Cabin remains unknown. |
| Other Windows IKE/AFD/Shell/Update Stack/task-host entries | Fetched Microsoft CNA records for CVE-2026-33824, CVE-2026-68820, CVE-2026-32202, CVE-2026-81963, and CVE-2025-60710. Their listed 24H2/25H2 ranges do not establish a 26H2-specific patch mapping; do not mechanically compare different Windows release branches to clear them. Prior successful update scan is useful but not a substitute for the missing mapping. |
| PAN-OS CVE-2026-0322 on dylans-mac | Vendor scope is PA/VM firewalls and Panorama, not the inventoried GlobalProtect client or Prisma browser. No Mac client patch justified by this match. The prior PAN-OS 0257/0300 and GitLab not-applicable findings remain narrowly scoped, not network-wide clearance. |

Primary records for the version comparisons:
[Linux 31431](https://cveawg.mitre.org/api/cve/CVE-2026-31431),
[Linux 53362](https://cveawg.mitre.org/api/cve/CVE-2026-53362),
[Linux 39964](https://cveawg.mitre.org/api/cve/CVE-2025-39964),
[Apple Screen Sharing](https://cveawg.mitre.org/api/cve/CVE-2026-65400),
[Apple 43510](https://cveawg.mitre.org/api/cve/CVE-2025-43510),
[Apple 43520](https://cveawg.mitre.org/api/cve/CVE-2025-43520),
[Apple 31277](https://cveawg.mitre.org/api/cve/CVE-2025-31277),
[Apple CoreGraphics](https://cveawg.mitre.org/api/cve/CVE-2026-86950),
[Defender 33825](https://cveawg.mitre.org/api/cve/CVE-2026-33825),
[Defender 41091](https://cveawg.mitre.org/api/cve/CVE-2026-41091),
[Defender 45498](https://cveawg.mitre.org/api/cve/CVE-2026-45498),
[Windows Shell](https://cveawg.mitre.org/api/cve/CVE-2026-96951),
[PAN-OS vendor scope](https://security.paloaltonetworks.com/CVE-2026-0322).

#### Source-only, historical, and provider gaps retained

- **Website supply chain:** current locks contain `@tanstack/query-core` 5.90.20
  and `@tanstack/react-query` 5.90.21, not packages in the vendor's affected
  Router/Start list. `keyv` is 4.5.4, not the malicious 6.0.0. No current source
  match to those exact payloads; this does not prove historical install safety
  or clear all packages in the broader campaigns. Sources:
  [TanStack advisory](https://github.com/TanStack/router/security/advisories/GHSA-g7cv-rxg3-hmpx),
  [keyv malware record](https://github.com/advisories/GHSA-3p9h-f68w-m6fx).
- **Trivy/Checkmarx and GhostAction:** no Trivy/Checkmarx references found in
  current website workflows or local all-ref workflow history. Direct actions
  are hash-pinned in the inspected security branch. This is not account-wide,
  transitive-action, historical execution, or credential-theft clearance.
  [Trivy vendor advisory](https://github.com/aquasecurity/trivy/security/advisories/GHSA-69fq-xp46-6x23)
  confirms the actual compromised release/action scope. No workflow was enabled,
  dispatched, or changed; runner containment and PR #339 remain in force.
- **Next.js / React Server Components:** current website and kanban locks have
  no `next` or `react-server-dom-*` package. Worker `sharp` 0.33.5 / 0.34.5 entries
  are development dependencies, not evidence of a deployed Next.js SVG endpoint.
  They are below the Next.js advisory's sharp workaround floor, so this is not
  blanket sharp clearance. Legacy Vercel's last recorded deployment uses Next.js
  14.1.0; its current runtime and vulnerable endpoints remain unverified. The
  owner approved retirement once account access and the exact target are verified.
  [Next.js publisher guidance](https://nextjs.org/blog/nextjs-security-update-october-14-2026).
- **Nx Console:** vendor identifies malicious extension 18.95.0, not Cursor
  itself. Once dylans-mac was reachable, readable Cursor extension manifests
  contained no Nx Console/nrwl matches; the VS Code extension directory was
  absent. Narrow checks found none of the vendor's kitty script, LaunchAgent,
  update-state file, or temporary kitty-path indicators. This is current-state
  evidence, not historical compromise clearance; no credentials or conversations
  were inspected.
  [Nx vendor advisory](https://github.com/nrwl/nx-console/security/advisories/GHSA-c9j4-9m59-847w).
- **Chrome family:** fetched missing Chrome CNA ranges, including 87491
  (153.0.8010.36), 85046 (152.0.7977.82), and 11645 (149.0.7827.103). Observed
  Chrome app metadata 155/156 and Canary bundle 158 exceed those and the earlier
  CSS/Skia/Dawn/V8 floors. On-host reconciliation confirms installed Canary
  158.0.8117.0, not running; the Homebrew 151 receipt is stale and should not
  drive a downgrade. Do not extrapolate
  Chrome version fixes to Electron, Edge, Prisma, or Playwright without their
  own embedded-build/backport evidence. No browser launch/profile access occurred.
- **Node and eMudhra:** preserve the documented standalone-runtime repairs and
  application-specific trust tests/retirements, but not blanket provider or
  bundled-runtime clearance. Owner's keep-running decision for Windows Codex is
  unchanged. No signed application content or running session was modified.
- **Linux ZDI / PwnEscape / HTTP/3 QPACK:** retain unknown where a primary patch
  mapping, relevant loaded component, or host/microVM configuration is missing.
  EchoNest's fresh host and Caddy evidence is recorded below; it closes specific
  version gaps, not every Linux/HTTP/3 advisory. Reachy's kernel version alone
  does not clear unrelated unknown advisories.
- **Bank-agent policy story:** not a verified software vulnerability or authority
  to inspect accounts, change banking automation, or bypass bank controls. Keep
  separate from confirmed CVE remediation pending relevant first-party guidance.
- **Unobserved assets:** cabin Windows, legacy hosting, provider-managed runtime
  details, and IoT firmware gaps remain. No new confirmed actionable exposure
  was established in this attended review; this is not a compromise assessment.

#### New discovery lead: GoDaddy certificate revocations

The active checkpoint surfaced the October GoDaddy/Starfield subscriber-certificate
incident. [GoDaddy's incident report](https://bugzilla.mozilla.org/show_bug.cgi?id=2082703)
describes certificate-profile nonconformance and revocation, not the eMudhra
private-key incident. Do not remove GoDaddy roots merely because a CA package
matched discovery. At 20:47 UTC, verified TLS connections showed:

- `dylanbochman.com` and `www.dylanbochman.com`: Google Trust Services WE1.
- `dbochman.github.io`: Let's Encrypt YR1.
- `echone.st`: Let's Encrypt YE1.

None of these observed leaf issuers is GoDaddy/Starfield; no certificate
replacement indicated for these four endpoints. Hostname/chain validation was
enabled. This was not an OCSP/CRL audit, origin-certificate inspection behind
proxies, all-region check, or account-wide domain inventory.

#### October 22 verified hosting access and vendor candidates

- **EchoNest access restored:** owner approved the Tailscale SSH check. Read-only
  inspection through dylans-mac succeeded with strict host-key checking; no
  host-key bypass, credential copying, or persistent SSH configuration change.
  The public SSH route still timed out from the Mini.
- **EchoNest kernel before reboot:** Ubuntu 22.04.5, running `5.15.0-187-generic`, package
  `5.15.0-187.197`. Ubuntu's Jammy fixes for
  [CVE-2026-31431](https://ubuntu.com/security/CVE-2026-31431) and
  [CVE-2025-39964](https://ubuntu.com/security/CVE-2025-39964) are
  `5.15.0-179.189` and `5.15.0-164.174`; the running package exceeds both.
  Ubuntu marks Jammy's generic linux package not affected by
  [CVE-2026-53362](https://ubuntu.com/security/CVE-2026-53362).
  These distro backport mappings supersede missing-kernel evidence for these
  three findings only. No exploit test or blanket host clearance.
- **Approved reboot completed — 23:20 UTC:** owner approved the coordinated
  EchoNest reboot. Preflight verified clean package audit, sufficient disk space,
  enabled Caddy/Docker/Tailscale services, and GRUB's default selection of the
  installed `5.15.0-198.208` kernel and initrd. Created a fresh Redis snapshot and
  copied it to root-only `/var/backups/echonest-pre-reboot-20261022.6rfDso/dump.rdb`
  (9,182,561 bytes, mode 0600); no data contents or credentials were printed.
  After reboot, the boot ID changed and the running kernel is
  `5.15.0-198-generic`. By 23:21:47 UTC all three services were active, no systemd
  units were failed, and the reboot-required marker was absent. All three
  containers recovered automatically with zero restart-loop counts; app/Redis
  were healthy and the player stayed running. Authenticated Redis ping passed,
  loading was complete, and its last snapshot status was `ok`. Origin and public
  `/health` returned `status: ok`; public login and main JavaScript returned 200.
  Brief connection refusal/502 responses were observed during boot. No package
  installation, image rebuild, or application configuration change was made.
  OAuth login, music playback, and desktop-client reconnection were not tested.
- **Observed origin runtimes:** Caddy 2.11.4, built with Go 1.26.3 and embedded
  quic-go 0.59.1 / qpack 0.6.0; Docker CE 29.7.2; Redis server 7.4.7; app Python
  3.11.14. Selected app package metadata: requests 2.34.2, urllib3 2.8.0,
  redis client 8.1.0, pip 24.0, setuptools 79.0.1. Runtime inspection did not
  expose environment values or application data. Embedded quic-go meets the publisher's fixed
  versions for [header expansion](https://github.com/quic-go/quic-go/security/advisories/GHSA-g754-hx8w-x2g6)
  (0.57.0) and [trailer expansion](https://github.com/quic-go/quic-go/security/advisories/GHSA-vvgj-x9jq-8cj9)
  (0.59.1). After the approved reboot, the running Caddy executable's SHA-256
  matched `/usr/bin/caddy`, closing the on-disk-versus-running binary gap. This
  does not clear newer QPACK reports or all vulnerabilities in the Go runtime.
- **Legacy Vercel retirement approved, not executed:** the public
  `nextjs-boilerplate-mu-two-37.vercel.app` alias returns HTTP 200. GitHub's last
  recorded production deployment for `Dbochman/nextjs-boilerplate` is February
  20, 2024, commit `8ac70026a03bcc89f28b9ca9171dd83b8d45397d`; that lock records
  Next.js 14.1.0 / React 18.2.0. Historical source is not proof of today's live
  runtime. Preserve the GitHub repository and unrelated website projects.
  A dedicated PinchTab session was created, but creating its isolated browser
  was denied by session policy. No bypass or shared-profile reuse; Vercel login
  and dashboard confirmation of the exact project/aliases remain required.
- **Vendor candidates inspected, not installed:** official downloads yielded
  Cursor 3.24.18 / Electron 42.10.0 and Slack 4.52.182 / Electron 44.9.1. Both
  signed bundles passed strict deep signature verification from read-only disk
  images; neither app was launched. Electron's release metadata maps these to
  Node 24.18.1 and 24.22.0, respectively, below the recorded 24.22.1 floor.
  No vendor backport proof was established, so these updates alone are not a
  confirmed Node remediation. Slack's release notes recommend its security
  update, but any installation/restart still needs coordination. Downloads
  remain under `/tmp/vendor-runtime-review.szeEF7/`; both audit-owned volumes
  were ejected. Sources: [Cursor downloads](https://cursor.com/download),
  [Slack release notes](https://slack.com/release-notes/mac),
  [Electron release metadata](https://releases.electronjs.org/releases.json).

These additional observations are recorded here, not manually promoted into the
collector's published assessment cache. Its daily cap and preserved checkpoint
remain unchanged. Reachy remains muted; accepted Windows runtime risk and the
offline cabin desktop remain separate outstanding items.

#### October 22 outstanding-only briefing correction — deployed

Owner requested that Dylan's briefing raise outstanding issues, not completed
maintenance. The cache-only summary now excludes all `not_applicable` findings
and exact finding/asset snapshots covered by attended-resolution evidence. The
collector itself never writes these receipts. New assessment content, inputs,
assets or check timestamps invalidate the receipt; seven-day expiry prevents
permanent suppression. Missing/invalid evidence retains outstanding findings,
with a warning for invalid evidence. No completed-work recap is supplied.

Imported seven private, evidence-backed resolutions from the attended review:
Crosstown Screen Sharing version finding; Reachy's two repaired kernel findings;
the three Macs' CoreGraphics and grouped Apple OS findings; the PAN-OS mismatch
on dylans-mac; and CVE-2025-39964 for both Reachy and EchoNest. These resolve the
specific cached snapshots only. Partial multi-host observations, source-only
supply-chain checks, accepted Windows runtime risk, and unknown browser/provider
coverage were not treated as resolution.

Deployed the helper with no scheduler/gateway restart or briefing delivery.
The October 23 08:00 cache-only preview excludes the three stale repair alerts
and shows 30 outstanding/unverified assessments (previously 37), with five
unknown changes and 25 additional changes. The verification backlog remains
171 and collection/continuation warnings remain visible. The cache, checkpoint,
health and continuation ledger are unchanged; the underlying assessment pass
is still incomplete. Receipt import and read-only preview do not claim delivery.
Recovery helper and the private import receipt are under
`/tmp/security-briefing-fix.etBMMj/`; the durable owner-only ledger is
`~/.local/state/security-advisories/resolutions.json`.

### October 22 fleet follow-up (historical progress; superseded above where noted)

- The Mini retirement receipt confirms both old conversation processes exited
  and four standalone runtime observations met the patched floors. This
  supersedes the earlier pending Mini session retirement below, not the
  application-bundled/provider gaps.
- Windows main is reachable through the trusted WSL maintenance bridge. A
  Windows-native survey observed Windows 11 Home 26H2, build 26300.9711,
  Defender platform 4.18.26090.9 / engine 1.1.26090.9, enabled antivirus and
  real-time protection, and no CBS reboot-pending flag. An attended Windows
  Update scan succeeded with no pending software updates. Defender versions
  exceed the respective CNA thresholds for CVE-2026-33825 and CVE-2026-41091;
  this is not clearance for all Windows findings or the offline cabin desktop.
- Windows OpenAI.Codex 26.1016.8120.0 still has four active managed Node helpers
  reporting file versions 24.19.0 / 24.21.0. The Store offered no newer package.
  **Owner explicitly chose to keep it running and document the gap.** No app
  restart, session termination, signed-content replacement, or security-policy
  change was performed. OpenAI's supported update channel, not a replacement
  of its cached runtime binaries, remains the repair path. This is an accepted
  unresolved gap, not a mitigation or security clearance. Recheck vendor updates
  and verify the actual helper versions against the patched Node 24.22.1 floor
  after an owner-coordinated update; an app restart alone does not close it.
- Retired the remaining inactive CurseForge 1.321.1-39714 installation on
  dylans-mac under the existing retirement decision. No launch-definition
  references were found. Unregistered its exact installed path and moved its
  approximately 604 MB signed app bundle to owner-only recoverable Trash at
  `~/.Trash/retired-CurseForge-20261022.Dwf1xl/CurseForge.app`. Strict deep
  signatures passed before and after; mods, settings and user data untouched.
  Retained binaries are not safe to relaunch; no disk reclamation is claimed.
- Reachy is reachable through Crosstown MBP, not the Mini's direct subnet path.
  Its running kernel is 6.12.62+rpt-rpi-v8. Refreshed signed APT metadata offers
  Raspberry Pi 6.18.50-1+rpt1. A no-removal dry run selected 5 upgrades and 12
  new kernel/header/support packages, leaving 313 unrelated upgrades alone.
  Downloaded 80.5 MB; installation would add about 137 MB. **Downloaded only:**
  install/reboot and post-boot robot checks await confirmation that the owner's
  Crosstown macOS update has finished. No robot motion/audio command was sent.
- The current advisory inventory is
  `~/.local/state/security-inventory/2026-10-22-fleet-followup/`, retaining older
  snapshots and observation times. Windows metadata and refreshed dylans-mac
  evidence are included; the Windows snapshot does not inventory WSL. Original
  surveys remain intact. This inventory does not override the owner's accepted
  Windows runtime gap or automatically close any advisory.
- The additional advisory run starting at 16:12 UTC screened 585 advisories
  and completed 10 verification reviews before the overall collection deadline.
  It failed without publishing those partial results; the previous completed
  cache remains available with its 29-item verification backlog and a latest-run
  failure warning. That run used the earlier inventory, not the expanded Windows
  survey. The resumability repair now checkpoints validated batches and successful
  reviews separately from the published cache, invalidates changed/expired work,
  and stops starting new work at 24 minutes within the unchanged 30-minute hard
  limit. Deployed the repair and passed 81 security/briefing tests. A controlled
  live interruption after the first 50 advisories left the published cache
  byte-for-byte unchanged and a 0600 checkpoint intact. The LaunchAgent restart
  at 17:25 UTC reused all 50 decisions against the now-717-advisory feed, and is
  continuing the remaining discovery. The exercise also exposed slow model-pipe
  cleanup; that cleanup now has bounded waits and retains the original deadline
  exception. The 07:15 schedule and no-KeepAlive contract are unchanged. Full-feed
  completion remains a live verification item rather than a claimed result.
- Subsequent discovery reached 639/719 before a model-call timeout. Owner then
  authorized collector maintenance and capped unattended continuation. Discovery
  batches are now 20 instead of 50, with a two-attempt maximum for model timeouts
  (shared with discovery schema correction). The daily job uses a persisted
  three-pass allowance per local 07:15 window and 60-second backoff; it stops on
  no progress, non-timeout failures, operator stop, or cap. Each pass retains the
  30-minute deadline and twelve-review maximum. Deployed only this collector and
  its LaunchAgent; retained the 639-decision checkpoint and prior published cache.
  All 96 security/briefing tests pass. The live continuation supervisor started
  at 20:02 UTC with allowance 1/3 and reused 617 still-valid discovery decisions;
  the refreshed feed contains 719 advisories, leaving 102 to screen at startup.
  Remaining discovery and primary-source verification are not yet claimed complete.
- GitHub runner source metadata identifies a patched release candidate. A fresh
  attended run `39840596528` on PR #339's latest head at 19:29 UTC observed hosted
  runner 2.338.0 with action Node 24.21.0; the guard blocked checkout. PR Checks
  was disabled again, other workflow holds were preserved, and no merge occurred.
  Published release-source metadata does not establish hosted rollout completion.

Sources: [Microsoft Defender platform CNA record](https://cveawg.mitre.org/api/cve/CVE-2026-33825),
[engine CNA record](https://cveawg.mitre.org/api/cve/CVE-2026-41091),
[Raspberry Pi maintainer's Copy Fail fix confirmation](https://github.com/raspberrypi/linux/issues/7346),
[IPv6 issue](https://security-tracker.debian.org/tracker/CVE-2026-53362),
[OpenAI Windows deployment/update channels](https://learn.chatgpt.com/docs/enterprise/windows-deployment).

### October 22 advisory follow-up: standalone runtimes

The inventory-backed advisory review found leftovers outside the already-patched
automation services. The attended follow-up:

- Removed Homebrew Node 22.23.1 from the Mini, 25.9.0 from Crosstown MBP, and
  26.7.0 from dylans-mac. Homebrew reported no installed dependents and also
  autoremoved dependencies it classified as unused. Global npm application
  installs and user/project data were not deleted. Reinstallation is possible
  through Homebrew, but do not restore an affected release.
- Retained but disabled execution of the Mini's root-owned `/usr/local/bin/node`
  18.16.0 (owner ran the sudo chmod) and the standalone 24.21.0 rollback binary.
  Both are mode 0644, not runnable rollback options. Recovery archives remain
  untouched; disabling/removing disk files does not repair an existing process.
- Added the shared tracked `node-runtime.zsh` selector. New interactive, login,
  and noninteractive shells select 24.22.1 on Mini/MBP and 26.12.1 on dylans-mac.
  Mini `.zprofile`/`.zshenv` source the checkout; remote startup files source its
  scoped deployed copy at `~/.local/libexec/node-runtime.zsh`. Original Python,
  NVM and Homebrew setup is preserved. When provisioning/rebuilding a host, put
  this source line **after** its existing PATH setup in `.zprofile` and `.zshenv`;
  `zshrc` sources the same selector after Homebrew. No full dotfiles install or
  remote checkout fast-forward was performed.
- Stopped the detached Crosstown Codex app-server (no active TCP clients or
  child work) and dylans-mac's Codex terminal after verifying its latest task
  completed October 18 and its session transcript was saved. The Mini's remaining
  old launcher belongs to this very remediation conversation: checkpoint first,
  then retire it with an identity-checked one-shot helper and resurvey the Mini.
  Until that receipt confirms process exit, this is **pending**, not clearance.
- Gateway health and magazine API health pass. Home dashboard/finance respond
  200; Forecast redirects to its existing UI. Both Crosstown bridge listeners
  still respond with their expected authentication requirement, and their PIDs
  remain mapped to patched 24.22.1. Robot MQTT connectivity is not retested or
  declared repaired. New Codex version smoke checks pass on both remote Macs.

Private refreshed evidence is under
`~/.local/state/security-inventory/2026-10-22-node-remediation/`; the advisory
LaunchAgent points there. Original survey evidence is retained. A removed but
still-mapped Node binary remains a running/unknown inventory observation, while
a disabled, unmapped binary is explicitly non-executable. The final one-shot
receipt lives under `~/.local/state/node-security-20261022/`; it must be checked
after resuming. The notification-only collector prioritizes rechecking changed
actionable findings before its discovery backlog and never closes an advisory
just because a repair command exited zero. Application-bundled, offline Windows
and provider-owned runtimes still require their separate evidence.

### Attended activation result (October 21 evening)

- Published runtime commits `cdf0b26`, `d64e458`, `a5470c4` to main and
  narrowly deployed the Mini's affected helpers/LaunchAgents. Preserved local
  `CCUSAGE_LOCAL_DIR` and `HOME_EVENTS_RING_ENABLED` overrides; no broad installer,
  cron sync, credential rotation, household-policy change or state rewind.
- Gateway drained with zero active work. The stopped recovery archive restored
  with 68,470 manifest entries matching and 18 databases passing integrity checks;
  all stopped-work counters were zero. Protected recovery set:
  `~/Backups/openclaw/node-security-20261022T0025Z`, about 2.2 GB archive plus restore.
  Scope is core state/agents, service definitions/helpers and unchanged gateway
  package/runtime—not a full-machine backup. Existing archives retained.
- Gateway PID 6434 maps to official 24.22.1; OpenClaw stays 2026.10.1. The generated
  live plist hash is unchanged. Health and authenticated required-skill checks
  pass, activation receipt recorded, deployer hold released. The first launch
  occurred in the wrapper-write second and failed the strict age check; a native
  graceful restart preserving the definition established fresh process evidence.
- Magazine PID 6285 maps to 22.23.4 and `/api/health` returns `ok:true`. Usage/home
  dashboard HTTP endpoints respond 200; usage service API passes. Restarted the
  affected persistent dashboard/reviewer owners. Ring/dog-walk owners reloaded
  only after verifying no active walk or return monitoring; local settings kept.
  Bounded camera/delivery helpers consume their new files on the next interval.
- Patched 24.22.1 with maintained CA settings rejects all 12 eMudhra chains and
  accepts both controls through both `https` and `fetch` (28 checks). No TLS
  verification bypass or exploit payload used.
- Crosstown bridges map to 24.22.1; authenticated `/api/info/version` confirms it
  for both services. Remote Roomba and August CLIs now explicitly choose that
  runtime. New Mini shells select 24.22.1; the MBP's existing user-local bin PATH
  selects a new `~/.local/bin/node` symlink to the verified runtime. Homebrew
  binaries remain untouched; the MBP's much older source checkout was not broadly
  fast-forwarded. Existing Codex-owned Node 22/25 processes still need session
  restart; changing a shell does not replace an already-running executable.
- **Robot connectivity is not cleared:** mission-status requests still time out.
  A temporary observer on an existing bridge's TLS sockets reported
  `EHOSTUNREACH` without logging credentials or changing TLS policy. It was removed
  and the tracked wrapper restored. Subsequent TCP reachability varied by robot;
  do not call listener/auth-version success proof of robot MQTT health. No robot
  mission/control command was sent and no TLS policy weakened to reconnect.
- **Third Mac:** patched 26.12.1 staged, then `dylans-mac` became unreachable.
  Existing 26.7.0 process/default selection has not been replaced. Wake/finish
  request sent to the owner.
- **Website:** [PR #339](https://github.com/Dbochman/personal-website/pull/339)
  is pushed, not merged. Hosted CI proved the runner-owned action Node is 24.21.0;
  the first guard correctly blocked it before checkout. All 13 repository-owned
  Actions workflows are temporarily `disabled_manually` to also contain main's
  unguarded scheduled jobs. Prior states are recorded in the protected recovery
  directory's `website-workflow-hold.json`. Static production remains online;
  analytics/review/build/deploy freshness is paused. Re-enable only after the
  guarded workflow and patched runner are verified. GitHub-managed Dependabot
  and external Cloudflare/Netlify/Vercel execution are outside that workflow hold.
- **Vendor gap:** Windows Codex managed Node 24.19/24.21, 1Password's bundled
  runtime and other provider-managed execution still require vendor evidence
  and launched-process verification. No signed/vendor-managed binary was patched
  in place. Offline devices remain unverified.

The preparation inventory below records the pre-activation state, not the current
running Mini/MBP service versions.

The [October security release](https://nodejs.org/en/blog/vulnerability/october-2026-security-releases)
fixes CVE-2026-111497 (Brotli decoder out-of-bounds write / RCE), TLS hostname
validation flaws and other issues. Supported patched targets: 22.23.4, 24.22.1,
26.12.1. Node 25 is EOL. Trust-store fixes alone do not repair the decoder.
No exploit was run and this work does not establish compromise.

Official macOS ARM64 archives downloaded over verified TLS and compared against
Node's release SHASUMS256.txt:

| Target | Archive SHA-256 |
| --- | --- |
| 22.23.4 | `c9e1dbc748b33ed2d14f42445191ecaf14c56259c7a9a26d0042c49ec2b66428` |
| 24.22.1 | `89c682593d76cd44233fa53b1563264e7de9cbb189cad169135c5b4fadfbc0a7` |
| 26.12.1 | `1901d539912c02afa10d1cc126943a8855a7eedebe830119463470db5e6c59e8` |

These are HTTPS checksum checks, not independent release-signature verification.
Node 24's extracted executable SHA-256 is
`6f32069480ec14d52b6d7b1f3c7124cfbbc46203abf5ddf5c65b127435f3f329`.

- **Mini:** 22.23.4 and 24.22.1 staged side by side in
  `~/.local/share/openclaw/runtimes/`. Gateway remains running 24.21.0,
  OpenClaw 2026.10.1; the existing live activation verifier passes. Source pins,
  checksums, helper PATHs and LaunchAgents are prepared in the isolated
  `fix/node-october-security` worktree. No live wrapper change or restart yet.
  Preserve the maintained CA bundle and OpenSSL-CA settings.
- **Crosstown MBP:** 24.22.1 staged and Express/dorita980 module loading passes.
  Both bridges still run Homebrew 25.9.0. Prepared wrappers require the exact
  patched runtime/hash and cannot fall back to EOL Node. Deploy only after the
  runtime exists; verify each replacement PID and read-only `/ping` response.
- **dylans-mac:** active standalone Node is 26.7.0; Homebrew reports 26.12.0,
  which is insufficient. Official 26.12.1 is staged and its version verified
  under `~/.local/share/openclaw/runtimes/`; staging is separate from switching
  consumers. No claim that existing processes have been patched.
- **Windows:** installed OpenAI.Codex 26.1016.6573.0 still has active managed
  Node 24.19.0 and 24.21.0 binaries. Use vendor update channels; do not overwrite
  content-addressed runtimes or signed package contents. Runtime verification
  after a vendor update remains open. The offline cabin desktop is unverified.
- **Vendor applications:** 1Password's October 20 stable release notes do not
  establish a fix for the new Node advisory. Do not equate latest application
  version, Electron version, or unchanged Brotli version text with a backport.
- **Website:** separate feature branch pins builds/.nvmrc/Netlify to24.22.1 and
  adds an offline pre-checkout check of the actual Runner.Worker-owned action
  Node24. A lagging GitHub runner fails closed; no runner executable replacement.
  Hosted CI and provider-managed Vercel/Netlify execution remain unverified.

Local checks: 46 gateway, 30 deployment, 13 OAuth, 16 camera, 21 delivery,
38 usage, 37 Nest reviewer, 3 browser-trust, 61 Reolink, 31 Ring/home-event and
18 cron SQLite Python tests passed; synthetic cron-sync shell tests also pass.
Magazine:
51/52 pass on22.23.4; the catalog-tag fixture failure also occurs on old22.23.1.
Its existing issue/content changes are outside this rollout and preserved.
Website: 301 unit tests, typecheck, lint, preview build, hard bundle budgets,
11 bootstrap tests and generated-workflow drift check pass; blog style score100.
The existing soft content-chunk budget remains exceeded.

Activation procedure used: publish the reviewed source, hold the narrow
deployer, cooperatively drain the gateway, preserve the original generated
shell-prefixed launch chain and recovery artifacts, activate without changing
the OpenClaw package or rewinding state, then run the live activation/health/skill
checks before releasing the hold. Restart long-running helper owners only after
their work is idle; no test messages, robot missions, or production cron reruns.
Old runtime directories remain rollback-only until ownership is audited.

## eMudhra TLS incident response — 2026-10-20

This is client trust remediation, not evidence that a host was breached. Browser
revocation updates do not repair every independent Python/Node/curl CA bundle.
Sources: [researcher canaries](https://emudhra.we-have-a-problem.com/),
[certifi 2026.10.19](https://github.com/certifi/python-certifi/releases/tag/2026.10.19),
[Node's merged fix](https://github.com/nodejs/node/pull/66871), and
[Cloudflare's response](https://blog.cloudflare.com/emudhra-certificate-compromise/).
A merged Node patch is not proof that our installed runtime contains it.

### Applied and verified

- **Mini:** Homebrew `ca-certificates` 2026-10-20, `certifi` 2026.10.19,
  `uv` 0.13.4, and Go 1.27.3. No broad Python/OpenSSL/Node upgrades. Updated
  certifi only in Apple Python's user site and the finance, crypto, Nest events,
  Ring, Mysa, Roomba, and litter-robot environments. Finance now declares
  `certifi>=2026.10.19`. The existing uv package-age cutoff was retained; only
  certifi received an explicit `--exclude-newer-package` exception.
- The Mini's Homebrew CA post-install failed under brew and initially left the
  effective bundle stale. Running the installed upstream `libexec/post-install`
  helper directly with its packaged source and effective destination succeeded.
  Do not infer protection from a successful package upgrade alone.
- The operator replaced the Mini's root-owned `/private/etc/ssl/cert.pem` with
  the verified Homebrew bundle using `install -o root -g wheel -m 0644`.
  The files match. No Keychain trust settings were modified.
- Gateway remains on pinned official Node 24.21.0 / OpenClaw 2026.10.1.
  Its FDA wrapper requires `/opt/homebrew/etc/ca-certificates/cert.pem`, sets
  `SSL_CERT_FILE`, `CURL_CA_BUNDLE`, and `NODE_OPTIONS=--use-openssl-ca`, and
  unsets `NODE_EXTRA_CA_CERTS` **and** `NODE_USE_SYSTEM_CA` after cache loading.
  The generated service environment sets both; leaving the latter enabled
  caused conflicting Node flags during the first restart. Both are now cleared
  in the tracked wrapper, without editing the generated environment file.
- Clean-environment camera, delivery, and reviewer subprocesses explicitly keep
  the same TLS settings. Usage/OAuth helpers clear inherited alternate CA flags.
  Both tracked Nest CLI copies set the maintained curl/OpenSSL bundle. Both
  Nest listener wrapper branches set `GRPC_DEFAULT_SSL_ROOTS_FILE_PATH` as well
  as `SSL_CERT_FILE`; gRPC's independent roots must not be overlooked.
- Gateway was drained, restarted, and accepted by `gateway_activation.py` with
  live health, runtime, listener, required-skill, and wrapper checks. Activation
  receipt was recorded; the daily dotfiles deployer was restored. Nest, Ring,
  reviewers, and usage services were restarted to discard cached TLS contexts.
  Finance restart exposed a signal-handler deadlock; its separate repository
  now requests `HTTPServer.shutdown()` from another thread, with a data-free
  regression test. Its loopback baseline endpoint recovered with HTTP 200.
- **Crosstown MBP:** refreshed stale Homebrew metadata (including Homebrew's
  managed portable Ruby), then upgraded only `ca-certificates` from 2026-03-19
  to 2026-10-20. Backed up and replaced its root-owned Apple PEM bundle using
  available noninteractive sudo. Apple Python 3.9.6 and Homebrew Node 25.9.0
  now reject all 12 canaries and accept both normal controls. Presence remained
  healthy; scanner configuration and schedules were not changed.
- **dylans-mac:** owner accepted the Xcode license; Homebrew then upgraded only
  `ca-certificates` from 2026-08-13 to 2026-10-20. Apple Python 3.9.6,
  Homebrew Python 3.14.7, and Homebrew Node 26.7.0 reject all 12 canaries and
  accept both controls. Its existing Apple PEM bundle already passed; no sudo
  replacement was needed. Homebrew Python had no importable certifi package.

Owner-only rollback material (old bundles/packages/wrappers; not an instruction
to restore vulnerable trust):

- Mini: `/Users/dbochman/Backups/emudhra-mini-20261020.RNcs0y`
- Crosstown: `/Users/dbochman/Backups/emudhra-20261020.6b1Q4V`
- dylans-mac: `/Users/dylanbochman/Backups/emudhra-20261020.0ljTuR`

### Repeatable verification and remaining scope

Run the new credential-free probe with the application's actual interpreter:

```bash
/usr/bin/python3 ~/dotfiles/openclaw/bin/tls-revocation-probe.py
~/repos/financial-dashboard/venv/bin/python3 ~/dotfiles/openclaw/bin/tls-revocation-probe.py --certifi
```

It checks all 12 DV/OV/EV, G3B/G3C, direct/cross-signed canaries and two normal
controls. Exit 0 means expected trust rejection plus successful controls;
1 means a compromised issuer was accepted; 2 means inconclusive. Timeouts,
expiry, hostname failures, and a changed successful canary are not protection.
It sends no HTTP requests, credentials, events, or messages. Mini Apple Python
and finance certifi passed the full probe; maintained CA and mitigated Node 24
`https`/`fetch` also passed all 12. Other updated Mini Python environments passed
both chain-route samples plus a normal control. Ordinary API TLS handshakes
passed without authenticating or running financial jobs.

- Recheck after macOS updates: they may overwrite `/private/etc/ssl/cert.pem`.
  Keep the maintained Homebrew and environment-specific certifi stores current.
- A fresh process passing does not prove an already-running app discarded its
  cached roots. Relaunch interactive apps when convenient. Homebrew Node passed
  with its default trust on these hosts; standalone official Node 24 remains
  exposed without the wrapper settings. Do not remove the mitigation merely
  because a Node version command or browser test succeeds.
- Go toolchain updates do **not** rebuild existing Go binaries. The installed
  PinchTab binary was built with Go 1.26.2. The follow-up below tests its actual
  macOS client separately from Chrome; a compiler update is still not a binary
  rebuild. Electron/native/Rust applications,
  additional project venvs, employer-managed Macs, phones, and IoT firmware were
  not comprehensively audited.
- Home event bus core remained healthy. Overall health still lists the existing
  camera degradation and a Ring publisher warning after restart. Ring started
  and heartbeated without recent TLS errors; historical failed/quarantined
  counters remain preserved. Await a real post-restart publication before
  claiming complete Ring recovery; do not fabricate events or reset counters.
- Website ingress checks passed: main/www/API and Cloudflare preview use Google
  Trust Services; Netlify editor uses DigiCert. No affected leaf issuer was seen.
  Cloudflare reports provider-side mitigation, but this does not independently
  verify our Worker outbound connections. Website CI still uses official Node
  24 and JavaScript actions with independent trust. A separate, reviewed CI
  hardening change must protect outbound requests **before credential-bearing
  checkout/actions**, not merely set an extra CA file after setup-node. Machine
  fixes are being committed separately from the website CI/post PR; no website
  deployment or workflow dispatch was performed during this host remediation.

### Application follow-up — evening of 2026-10-20

- **Website:** PR #338 merged as `effaa165` after the owner approved two narrow
  dependency patches (Vite 7.3.7, follow-redirects 1.16.1). Hosted audit, TLS
  canaries, lint, typechecks, all 301 tests, full build, browser checks, and review
  passed. Production serves the retitled incident post. This supersedes the
  earlier paragraph's pending-CI status; no audit gate was bypassed.
- **Existing Go clients on the Mini:** fresh invocations of the installed
  PinchTab 0.11.0 (Go 1.26.2) and GitHub CLI (Go 1.26.1) reject all 12 canaries
  with explicit macOS certificate-revoked errors. Both receive HTTP responses
  from normal controls. Tests used isolated empty configuration and deliberately
  non-secret placeholder auth strings, never real application credentials.
  This establishes observed default-client behavior on this host, not a Go
  rebuild, an audit of every custom-root path, or retirement of a daemon's
  cached state. The shared PinchTab daemon was not restarted or upgraded.
- **Isolated Chrome:** a fresh, unauthenticated PinchTab profile initially
  displayed a successful connection to a compromised-chain canary. Later the
  same browser rejected all 12 through trusted browser-protocol errors
  (`ERR_CERT_REVOKED` / `ERR_CERT_AUTHORITY_INVALID`) and loaded both controls.
  Its public CertificateRevocation and PKIMetadata components appeared after
  startup. This is consistent with a component-update readiness gap; it is not
  proof that every persistent automation profile is protected. Next: reproduce
  the cold-start case and add a fail-closed, browser-level trust check before
  credential-bearing work. Do not use web page text or a successful navigation
  command alone as evidence of rejection. No shared profile, TLS setting, or
  daemon permission was changed; only the audit-owned instance was stopped.
- **EchoNest Sync:** the installed 0.2.1 application's private certifi bundle
  accepted six direct-chain canaries (the six cross-signed paths already failed).
  Owner approved upgrading to 0.7.0. Rebuilt in an isolated environment with
  Homebrew Python 3.14.3 and certifi 2026.10.19, then installed the signed app.
  Both staged and installed executables pass `--tls-self-test`: all 12 canaries
  rejected and both controls accepted, with `frozen=true`. Strict deep signature
  verification and the 0.7.0 bundle-version check pass. User configuration was
  not touched. GUI/playback and Keychain access were not exercised; the app was
  not running before maintenance and was left stopped.
- EchoNest source branch `fix/sync-packaged-tls-trust` adds a certifi floor,
  offline packaging preflight (including the copied macOS CA file), accurate
  bundle version metadata, isolated build-output options, and a credential-free
  packaged self-test that runs before app/config/keyring imports. All 85 client
  tests pass (plus 12 subtests). Committed and pushed as `a52b23c` on
  `fix/sync-packaged-tls-trust`; the working tree is clean. No PR, release tag,
  or server deployment was created. Local installed-app signature and TLS
  self-tests were rerun successfully after the push; hosted CI was not verified.
  The unaffected ECC C3 root was restored upstream in certifi 2026.10.19; the
  packaging guard deliberately follows certifi's exclusions rather than
  blindly copying Homebrew's broader temporary policy.
- **NiceNode retired with owner approval:** its Electron 27.1.3 / Node 18.17.1
  TLS client accepted all 12 canaries, but the app, node clients, and dedicated
  VM were inactive. Removed `nicenode-machine` using Podman's machine removal
  command (including its image, configuration, dedicated SSH keys, and connection
  registrations). Permanently deleted approximately 949 GiB of Nethermind and
  Lodestar chain databases. Moved the app and remaining application state,
  caches, preferences, and saved state to
  `~/.Trash/NiceNode-retired-20261020.AvZi0o` (446 MiB, including retained keystore
  files whose contents were not inspected). Those trashed files remain
  recoverable until Trash is emptied; do not launch the retired app. Verified no
  registered Podman machines/connections or matching processes remain. Podman
  itself was preserved; filesystem available space increased by about 956 GiB.
- Still open: browser startup gating, application-specific native/Rust trust
  (including vendor-managed networking), the bundled-client findings below,
  and any needed rebuilt Go binaries. Fresh-client success is not blanket
  certification of a whole app or host.

EchoNest rollback artifact (vulnerable old app; preserve, do not launch):
`/Users/dbochman/Backups/echonest-tls-20261020.jFKtuo/EchoNest Sync.app`.

### Bundled-runtime sweep — 2026-10-20

All three Macs were reached. Tests used fresh credential-free processes and
public TLS handshakes, not account requests or the applications' normal entry
points. No vendor app, VPN, managed security control, or shared service was
updated, re-signed, restarted, or reconfigured during this sweep.

The baseline table below predates the approved vendor-update pass documented
later in this file. It counts **accepted compromised-chain canaries**, out of twelve. Both
normal controls passed for every conclusive row. A CA-file test proves the
bundle's trust behavior under the test interpreter, not the entire application.
Electron Node tests do not cover Chromium, custom TLS clients, or cached state.

| Host | App / tested component | Accepted | Evidence |
| --- | --- | --- | --- |
| Mini | Reolink 8.21.12, Electron 20.3.0 / Node 16.15.0 | 12 | Actual standalone bundled Node TLS client |
| Mini | Reolink's `Resources/app/cacert.pem` | 12 | Explicit public CA-file test |
| Mini | ChatGPT 26.721.30844, `cua_node` Node 24.14.0 | 6 | Actual helper; cross-signed six rejected |
| Crosstown MacBook | CurseForge 1.257.1-0, Electron 28.3.2 / Node 18.18.2 | 12 | Actual bundled Node TLS client |
| Crosstown MacBook | Cursor 2.4.23, Electron 39.2.7 / Node 22.21.1 | 6 | Actual bundled Node TLS client |
| Crosstown MacBook | Cursor's separate helper Node 22.21.1 | 6 | Actual helper, independent of Electron |
| Crosstown MacBook | GitHub Desktop 3.4.2, Electron 30.0.8 / Node 20.11.1 | 12 | Actual bundled Node TLS client |
| Crosstown MacBook | Kap 3.6.0, Electron 13.6.9 / Node 14.16.0 | 12 | Actual bundled Node TLS client |
| Crosstown MacBook | Linear 1.22.1, Electron 26.2.4 / Node 18.16.1 | 12 | Actual bundled Node TLS client |
| Crosstown MacBook | Notion 3.1.0, Electron 28.0.0 / Node 18.18.2 | 12 | Actual bundled Node TLS client |
| Crosstown MacBook | PyCharm 2024.1.4, JetBrains Java 17.0.11 | 12 | Actual bundled Java SSLSocket client, HTTPS hostname checks enabled |
| Crosstown MacBook | Inkscape 1.2.2, both certifi and pip-vendored CA files | 12 each | Explicit public CA-file tests |
| dylans-mac | EchoNest Sync 0.2.1 CA file | 6 | Public CA file copied to Mini and tested there |
| dylans-mac | Reolink 8.21.12 CA file | 12 | Public CA file copied to Mini and tested there |
| dylans-mac | ChatGPT 26.908.70816, Node 24.20.0 exported built-in roots | 6 | Exported public roots tested on Mini; not an actual-runtime result |

Important qualifications and follow-ups:

- **Network interception on dylans-mac:** direct probes of its newer
  CurseForge, Cursor, Orca, Reolink, ChatGPT helper, Apple Python, and old
  EchoNest CA file rejected all twelve endpoints, but this does **not** certify
  those runtimes. Inspection of the public leaf certificate for the direct DV
  G3B canary showed `NetAlerts Services`, not the expected eMudhra issuer;
  github.com retained a normal public issuer. Treat direct incident tests on
  this network as inconclusive until the expected chain can be established.
  No proxy/VPN/security control was bypassed or changed. Public CA-file exports
  above independently establish remaining trust paths without moving account
  data or app configuration. Even the old Reolink runtime appeared to pass
  remotely while that same version on the Mini accepted every chain.
- **Controlled mitigation experiment only:** on the Mini, the ChatGPT helper
  and Reolink Node client rejected all twelve and accepted both controls when
  launched solely for the test with `NODE_OPTIONS=--use-openssl-ca` and
  `SSL_CERT_FILE=/opt/homebrew/etc/ca-certificates/cert.pem`. No persistent
  setting was applied. This does not repair GUI launches, explicitly selected
  private CA files, or other networking paths. Do not label these apps fixed.
- **Vendor update is not automatically a fix:** Reolink's official download
  page still lists the installed macOS version 8.21.12 (July 23, 2026). Prefer
  keeping it closed pending an owner decision to retire it or a verified vendor
  repair; do not replace files inside its signed bundle.
  Source: https://reolink.com/software-and-manual/
- **Testability limits:** inspected Electron fuse metadata before invoking
  Node mode. 1Password, Claude, Slack, Discord, Figma, Granola, and some newer
  apps disable `RunAsNode`; they remain unverified, not passed. Did not flip
  fuses or use their normal account-bearing launch paths. Old 1Clipboard has
  no recognized fuse wire and was skipped. The Cluely standalone probe timed
  out; only its identified audit-owned process was terminated. Native/Rust
  clients and normal browser paths still need app-specific evidence.
  Method: https://www.electronjs.org/docs/latest/tutorial/fuses
- **Priority next actions:** deploy the already-tested EchoNest 0.7.0 repair
  to dylans-mac after confirming the owner wants its second installation
  upgraded; select update-versus-retirement for the old MacBook apps; then
  retest actual vendor builds. Separately resolve Reolink and the ChatGPT Node
  helper trust paths. Preserve configurations and obtain approval before
  quitting active apps, removing anything, or changing managed software.
- No evidence of exploitation was sought or established by these TLS checks.
  They establish reachable trust weaknesses, not a compromise investigation.

### Approved vendor-update pass — 2026-10-20

- Owner approved upgrading the second EchoNest installation and updating then
  retesting the affected MacBook apps, with settings preserved and removals
  excluded. None of the target apps were running at the initial process check.
- **EchoNest on dylans-mac is now 0.7.0.** Transferred the exact signed Mini build
  (archive SHA-256 `f5554706c2746203810af528ccddbda5464481c1b73649fca2ecf6b43784fa48`),
  verified the staged signature/version, preserved 0.2.1 at
  `/Users/dylanbochman/Backups/echonest-tls-20261020.4pYwF9/EchoNest Sync.app`,
  and swapped the app without touching configuration or Keychain. Installed
  signature and version checks pass. Its embedded CA file matches the tested
  Mini build byte-for-byte (SHA-256
  `50f79f98dac192b20dbf73f35c56f0b0c557ab267ff5199d1117cc1180b70785`).
  The frozen self-test rejects twelve endpoints and accepts both controls, but
  the remote network interception caveat still applies: independent evidence
  comes from the identical Mini build and bundle. GUI/playback were not tested;
  the app was left stopped. The retained rollback app is vulnerable; do not run.
- **Kap:** vendor releases and Homebrew still list 3.6.0, the installed version.
  No newer vendor artifact was found; it remains unchanged and unresolved.
  Source: https://github.com/wulkano/Kap/releases

Seven MacBook apps were updated from official vendor artifacts referenced by
Homebrew metadata, without adopting the existing installations into Homebrew
or changing CLI links. Each archive matched its SHA-256; the app identifier and
Developer ID team matched the previous installation; deep strict code-signature
verification and Gatekeeper assessment passed before replacement. Signatures
were checked again after installation. No vendor bundle was modified or re-signed.

| MacBook app | Installed update | Retest after update |
| --- | --- | --- |
| Cursor | 2.4.23 → 3.26.13 | Electron 42.10.0 / Node 24.18.1 and separate Node helper each still accept six direct chains |
| GitHub Desktop | 3.4.2 → 3.6.7 | Electron 42.0.1 / Node 24.15.0 still accepts six direct chains |
| Notion | 3.1.0 → 7.40.0 | Electron 44.9.1 disables RunAsNode; trust remains unverified, not cleared |
| Linear | 1.22.1 → 1.32.4 | Electron 41.3.0 disables RunAsNode; trust remains unverified, not cleared |
| CurseForge | 1.257.1-0 → 1.324.0-41180 | Electron 42.11.4 / Node 24.19.0 still accepts six direct chains |
| PyCharm | 2024.1.4 → 2026.2.3 | Actual bundled JetBrains Java 25.0.4 SSLSocket client still accepts all twelve chains |
| Inkscape | 1.2.2 → 1.4.4 | Main certifi bundle still accepts six direct chains; pip-vendored bundle still accepts all twelve |

Both normal controls passed in every completed retest. Unchanged Kap's
credential-free Node diagnostic still accepted all twelve with the expected
eMudhra issuers, providing a contemporaneous network baseline on the MacBook.
No normal GUI app was launched; existing settings, sessions, plugins, accounts,
and Keychain entries were left untouched. GUI behavior, project compatibility,
and any first-launch migration remain untested. All audit-owned disk images
were detached, and the target GUI apps remain stopped.

Rollback app bundles are retained under these MacBook directories (do not run
the old vulnerable versions):

- `/Users/dbochman/Backups/vendor-tls-20261020.mdiw9fyd/` — Cursor, Notion,
  Linear, CurseForge, PyCharm.
- `/Users/dbochman/Backups/vendor-tls-20261020.f1o5li5p/` — GitHub Desktop,
  Inkscape.

**Status after vendor-update pass: incident remediation not complete.** Do not
equate the new version numbers, valid signatures, or disabled test mode with
trust remediation. Next work requires application-scoped trust configuration
where supported and/or verified vendor fixes. No global launch environment,
Java trust store, browser settings, managed security controls, or signed vendor
bundle was changed to force a pass. Reolink and the separate ChatGPT helper
findings from the previous sweep remain open and were outside this approved
MacBook vendor-update batch. No apps or user data were removed.

### Approved application retirement — 2026-10-20

Owner subsequently approved retiring Kap on the Crosstown MacBook and the
Reolink desktop apps on the Mini and dylans-mac, preserving settings. This
supersedes the open retirement decisions for those three installations above;
it does not clear the other bundled-runtime findings.

- Verified exact bundle identifiers and versions before moving: Kap 3.6.0
  (`com.wulkano.kap`) and Reolink 8.21.12 (`com.reolink.app`). None were running;
  no matching loaded launch services or references in the checked user/system
  LaunchAgent and LaunchDaemon files were found.
- Unregistered the three installed paths with LaunchServices and moved only
  the app bundles into unique owner-only Trash directories. Verified installed
  paths are absent, retired bundles are present, and no matching app processes
  remain. Strict deep code-signature verification passed for all three retired
  bundles. No vendor bundle contents were edited or re-signed.
- Recoverable locations (vulnerable binaries; do not restore or launch):
  - Mini: `/Users/dbochman/.Trash/vendor-tls-retired-20261020.dsVlmA/Reolink.app`
    (419 MiB).
  - Crosstown MacBook:
    `/Users/dbochman/.Trash/vendor-tls-retired-20261020.HyCGEF/Kap.app`
    (324 MiB).
  - dylans-mac:
    `/Users/dylanbochman/.Trash/vendor-tls-retired-20261020.rM2cPM/Reolink.app`
    (419 MiB).
- Application settings, accounts, Keychain entries, recordings, and other user
  data were left untouched. No permanent deletion or disk-space reclamation
  is claimed; the bundles remain recoverable until their Trash copies are
  permanently removed.
- Reolink camera automation remains separate: the tracked helper connects to
  the local Home Hub using pinned TLS, not the desktop application. Its code,
  configuration, and services were not changed or restarted. No live camera
  request or capture was performed for this retirement.
- GitHub Desktop, CurseForge, Cursor, PyCharm, Inkscape, ChatGPT helpers, and
  unverified applications remain separate follow-ups. No global trust setting,
  outbound firewall, managed security control, or application-specific trust
  override was deployed in this retirement step.

### PyCharm mitigation, further retirement, and launch-path verification — 2026-10-20

Owner approved deploying the PyCharm mitigation, retiring GitHub Desktop and
CurseForge on the Crosstown MacBook, and then investigating Cursor/ChatGPT's
actual application launch paths. This section supersedes their pending actions
above; it is not a blanket clearance of every application.

**PyCharm default JVM trust mitigated on the Crosstown MacBook:**

- Installed `/Applications/PyCharm.app.vmoptions` beside the signed bundle.
  The native launcher selects this supported adjacent options file without
  environment overrides. It preserves the existing 4 GiB heap preference and
  sets the three JSSE trust-store properties. No `.app` contents were changed.
- Installed a PKCS12 public trust store at
  `/Users/dbochman/.local/share/app-trust/pycharm/public-ca.p12`, built from the
  repaired Homebrew PEM bundle (188 CA certificates). Its fixed password is
  public integrity metadata, not a credential. Source PEM SHA-256:
  `f356a97fb33148de963979b5b164c0b8de13c5bfe0ffe913ef68208d6364a419`.
- Added tracked `bin/refresh-pycharm-trust` and `lib/pycharm-trust/`, and deployed
  the refresh command/sources under `~/.local/lib/app-trust/` on the MacBook.
  The command builds and tests a candidate before atomic replacement, retaining
  prior public stores. Refresh after CA updates and restart PyCharm; no scheduled
  job was installed. See `lib/pycharm-trust/README.md` for scope and maintenance.
- Standalone bundled Java and a **native-launch JVM diagnostic** both rejected
  all twelve incident canaries and accepted github.com/pypi.org. The latter
  used a temporary external premain probe, confirmed the native launcher loaded
  the deployed options/store, then exited before IDE account/project/plugin
  initialization. The first native run had one DNS failure and correctly exited
  inconclusive; a fresh complete rerun passed. No diagnostic agent is configured
  in the permanent options file. Strict deep vendor-signature verification passes.
- The old `PyCharm2024.1` configuration is unchanged; no new `PyCharm2026.2`
  configuration was pre-created, so first-launch migration remains available.
  No legacy custom `ssl/cacerts` store or explicit automatic-certificate-accept
  setting was found in the checked legacy settings. Keep automatic acceptance
  disabled and recheck after migration. This validates default JVM trust, not
  JCEF, plugin-defined TLS, subprocesses or manually accepted certificates.

**GitHub Desktop and CurseForge retired on the Crosstown MacBook:**

- GitHub Desktop 3.6.7 (`com.github.GitHubClient`) moved to
  `/Users/dbochman/.Trash/vendor-tls-retired-20261020.Wxpzkl/GitHub Desktop.app`
  (approximately 1.0 GiB).
- CurseForge 1.324.0-41180 (`com.overwolf.curseforge`) moved to
  `/Users/dbochman/.Trash/vendor-tls-retired-20261020.a19Gcz/CurseForge.app`
  (604 MiB).
- Both were stopped and had no matching loaded launch services or references
  in the checked LaunchAgent/LaunchDaemon files. Unregistered their installed
  paths with LaunchServices. Verified installed paths absent, no matching app
  processes, and strict deep signatures intact at the retired locations.
- Settings, credentials, repositories, game/mod data and prior rollback copies
  were not touched. Trash bundles remain recoverable and vulnerable; do not
  restore or launch them. No disk-space reclamation is claimed.

**Cursor and ChatGPT: helper-only override is not a GUI mitigation.**

Launched the actual signed application executables with an isolated profile
argument, `NODE_OPTIONS=--use-openssl-ca`, and the repaired `SSL_CERT_FILE`.
Used an ephemeral loopback inspector to pause at the initial script breakpoint;
never sent `Debugger.resume`. Inspected only runtime versions, these two
environment variables and public default CA certificates, then terminated each
audit-owned process before vendor application JavaScript proceeded. No account,
project, user extension or normal application workflow was exercised.

| Application / host | GUI Node runtime | Effective default roots | Launch result |
| --- | --- | --- | --- |
| Cursor 3.26.13 / Crosstown MacBook | 24.18.1, Electron 42.10.0 | 120, matching bundled count | `NODE_OPTIONS` emptied; repaired `SSL_CERT_FILE` present but not selected |
| ChatGPT 26.721.30844 / Mini | 24.14.0, packaged runtime reports 150.0.7871.128 | 144, matching bundled count | Same |
| ChatGPT 26.908.70816 / dylans-mac | 24.19.0, packaged runtime reports 152.0.7977.83 | 120, matching bundled count | Same |

Exported only those public root sets and tested each on the Mini: **six direct
compromised chains accepted, six cross-signed chains rejected, both normal
controls passed**. Testing the public export on the Mini avoids mistaking
dylans-mac's intercepted canary responses for client distrust. This proves
continued trust in the GUI Node defaults, not that every application request
uses those defaults. The separate Node helper runtimes can differ from GUI
Node (notably ChatGPT on dylans-mac).

No ineffective global environment change or helper-only launcher was deployed.
No fuses, signed bundles, VPN or managed security controls were changed. At the
end of this verification phase, Cursor and both ChatGPT desktop installations
needed a verified vendor repair or an owner decision on retirement versus
enforced outbound containment; the approved retirement is recorded below. Inkscape's
mitigation remains unvalidated. Apps whose runtime tests are disabled remain
**unverified**, not newly confirmed vulnerable. Whole-app trust clearance is
not claimed for any of these unresolved cases.

### Approved Cursor and ChatGPT retirement — 2026-10-20

Owner approved retirement after the GUI launch-path findings above. Scope was
Cursor on the Crosstown MacBook and ChatGPT on the Mini and dylans-mac; no
other application installation or separate Codex CLI/app was removed.

| Host | Retired app | Recoverable Trash location |
| --- | --- | --- |
| Crosstown MacBook | Cursor 3.26.13 (approximately 1.0 GiB) | `/Users/dbochman/.Trash/vendor-tls-retired-20261020.LtyZMC/Cursor.app` |
| Mini | ChatGPT 26.721.30844 (approximately 1.3 GiB) | `/Users/dbochman/.Trash/vendor-tls-retired-20261020.U00qxz/ChatGPT.app` |
| dylans-mac | ChatGPT 26.908.70816 (approximately 1.3 GiB) | `/Users/dylanbochman/.Trash/vendor-tls-retired-20261020.mWvf2l/ChatGPT.app` |

- Confirmed versions, paths and bundle identifiers before moving. The ChatGPT
  bundles identify as `com.openai.codex`; targets were resolved by their exact
  `/Applications/ChatGPT.app` paths, not by an identifier-wide removal.
- All three were stopped. No relevant launch-service registrations or matching
  app-path references were found in the checked LaunchAgent/LaunchDaemon files;
  the Mini's tracked `bin`, OpenClaw wrappers and LaunchAgents also had no exact
  target-path references. Apple's unrelated CursorUIViewService was untouched.
- Unregistered each installed path with LaunchServices and moved only its
  signed app bundle to the listed owner-only Trash directory. Verified the
  original installed paths are absent, Trash bundles present, no matching app
  processes remain, and strict deep signature verification passes for all three.
- Settings, account state, credentials, extensions, projects and other user data
  were not removed or inspected. Existing rollback backups were preserved.
  Retained app binaries remain vulnerable: do not restore or launch them.
  Nothing was permanently deleted and disk-space reclamation is not claimed.
- **Non-security cleanup remaining:** the MacBook's root-owned
  `/usr/local/bin/cursor` symlink still points to
  `/Applications/Cursor.app/Contents/Resources/app/bin/code`. Its parent is not
  writable without administrator access. Left the now-dangling shortcut in
  place; it cannot launch the retired app. No sudo access or permission change
  was attempted.
- This closes the retirement decisions for these three specific installations.
  PyCharm's deployed default-JVM mitigation is unchanged. Inkscape remains
  unvalidated, and previously untestable apps remain unverified; this is not a
  whole-host trust clearance.

### Remaining-gap action and browser gate — late 2026-10-20

This supersedes the earlier pending Inkscape decision and narrows, rather than
erases, the native-networking and existing-Go caveats.

**Three more MacBook apps retired with explicit owner approval:**

| Crosstown MacBook app | Evidence and disposition | Recoverable Trash location |
| --- | --- | --- |
| Inkscape 1.4.4 | Public CA bundles had accepted affected chains. Standalone Python was killed by an AMFI launch-constraint violation under SSH, despite valid signatures. Two isolated native extension attempts crashed before producing a trust result; no runtime mitigation was validated. Retired, not patched or cleared. | `/Users/dbochman/.Trash/vendor-tls-retired-20261020.gj6jwQ/Inkscape.app` |
| Figma 116.14.9 / Electron 25.8.1 / Node 18.15.0 | Paused native startup exported 140 bundled roots; those roots accepted all 12 canaries and both controls on the Mini. Old Node lacks the default-root introspection API, so this is bundled-root evidence, not proof every app request uses that store. | `/Users/dbochman/.Trash/vendor-tls-retired-20261020.9s8avE/Figma.app` |
| Granola 7.41.2 / Electron 39.2.7 / Node 22.21.1 | Paused native startup stripped `NODE_OPTIONS`; its 146 default roots accepted six direct chains, rejected six cross-signed chains, and accepted both controls when tested on the Mini. The CA environment override was ineffective for GUI defaults. | `/Users/dbochman/.Trash/vendor-tls-retired-20261020.SO7sE7/Granola.app` |

All three were stopped, unregistered by exact installed path, and moved without
changing signed contents. Original paths are absent; strict deep signatures
still pass in Trash and no matching installed-app processes remain. Settings,
documents, account state and credentials were preserved. Approximately 1.35 GiB
was moved, not permanently deleted. Do not launch the retained binaries. Only
the Crosstown installations were approved for these retirements; Granola on
dylans-mac was not removed. Audit-created Inkscape processes were terminated
after their failed probes; no unrelated app or security service was stopped.

**Native Apple trust:** an ephemeral URLSession/SecTrust diagnostic, with no
shared cookies, credentials or cache and cancellation before HTTP requests,
rejected all 12 affected chains with `errSecCertificateRevoked` (`-67820`) on
both the Mini and Crosstown MacBook. Both normal controls passed on each host,
and the expected affected intermediate identities were present. On dylans-mac,
controls passed but canaries returned `-25318` with no evaluable issuer chain:
**inconclusive**, consistent with the earlier network-interception limitation.
Managed network/security controls were not changed. This verifies the tested
Apple trust path, not apps using custom anchors, Rust/Node stores, or custom
certificate callbacks.

**Installed Go clients:** fresh credential-free invocations on the Mini of
GitHub CLI (built Go 1.26.1), PinchTab 0.11.0 (Go 1.26.2), and goplaces (Go
1.26.4) each rejected all 12 with explicit x509 certificate-revoked errors and
received HTTP responses from github.com/pypi.org. Only isolated empty config
and non-secret placeholder auth strings were used. No rebuild was needed to
obtain those results; [Go's macOS verifier uses system APIs](https://pkg.go.dev/crypto/x509#Certificate.Verify).
No compiler update is counted as a binary repair. Mini `op` (Go 1.25.7), `spogo`
(Go 1.24.0), the Tailscale app/daemon, other-host clients and custom-root paths
remain unverified by these probes. They were not driven through real account
sessions or retired merely because their build metadata is older. Shared
PinchTab and Tailscale daemons were not restarted.

**Browser startup gap reproduced and acquisition gate implemented:** an
audit-owned warmed Chrome 155.0.8059.85 rejected all 12 and passed both controls
through browser-protocol diagnostics. A newly started audit profile accepted
six direct chains while rejecting six cross-signed chains; both controls
passed. The new headless acquisition gate refused to return that instance and
stopped it. Three bounded public-test readiness attempts also remained blocked.
The earlier readiness hypothesis is now supported by a reproduced cold/warm
difference, but its exact component-update cause is not asserted.

`pinchtab-headless-instance acquire` now requires all 12 rejections plus two
controls in a disposable context before returning an instance ID. It disables
page scripts/cache in its diagnostic tabs, uses no account state, has no pass
cache, and never treats page text, DNS/timeout/expiry errors, missing evidence or
missing tooling as success. Failed acquisition stops only a newly created
instance, never an existing shared instance. Paired helpers, deployment ordering,
and fail-closed regression tests are tracked; see
[the operational contract](../bin/README.md#headless-browser-trust-gate).

The paired helpers and acquisition wrapper were deployed on the Mini without
restarting the shared daemon or running an authenticated workflow. Source and
deployed copies match. The installed Homebrew-symlink entry point passed on the
audit profile; a restarted warm profile initially rejected acquisition's first
test batch, then passed after the bounded readiness retry. The earlier cold
profile remained blocked through all three attempts. All audit-owned instances
were stopped afterward. The prior wrapper is retained at
`/Users/dbochman/Backups/browser-trust-gate-20261020.DmVnoQ/pinchtab-headless-instance`;
restoring it would remove the gate and is not a routine workaround.

Verification: four Node gate tests, eight PinchTab Python tests, 27 deployment
contract tests and 103 weekly-finance tests passed, alongside Python compilation,
shell syntax checks, diff whitespace checks and `sync.sh validate`.
`install.sh --dry-run` exited 2 because of pre-existing protected conflicts at
the gateway plist and deployed dog-walk/presence skills. Those were not
overwritten; no broad installer or shared-service restart was performed.

The PinchTab skill required a dedicated session; restricted sessions could not
access the needed instance endpoints. The owner explicitly approved using the
existing local operator connection for audit-owned instances only. No session
policy or daemon permissions were changed, and no shared profile was tested.

**Still not cleared:** applications disabling both RunAsNode and Node inspection
(including the checked 1Password, Claude, Slack, Discord, Linear and Notion
builds) remain unverified, not confirmed vulnerable. The browser gate covers
caller work through the managed helper, not startup background traffic, Cielo's
separate lifecycle, direct browser launches, or vendor app networking. Future
work must use supported vendor diagnostics/updates or a specifically approved
retirement/containment decision; no global environment trick, fuse change,
ad-hoc re-signing, or managed VPN bypass was deployed.

### Windows desktop follow-up — late 2026-10-20

The owner authorized remediation of the Windows desktops, then explicitly
approved a process-only PowerShell execution-policy override and retirement
of CurseForge while preserving mods/data. No persistent execution policy,
antivirus setting, firewall rule, shared service or browser profile was changed.

`DESKTOP-R9JS0OK` is the reachable RTX 5090 Windows 11 Home desktop (build
26300), administered through the existing `desktop-compute` WSL bridge.
`DESKTOP-4G2S6KQ` is offline at the cabin; the owner cannot wake it currently.
The cabin desktop remains pending, not cleared.

| Tested path on the reachable desktop | Before | After / disposition |
| --- | --- | --- |
| Ubuntu 26.04 Python default trust | Six direct chains accepted; six cross-signs rejected; two controls passed | All 12 rejected and two controls passed after the CA package upgrade |
| WSL curl and distro certifi | Separate trust consumers checked after repair | All 12 rejected and two controls passed for each |
| Windows curl / Schannel | All 12 explicitly revoked, two controls passed | No native-store repair needed for this tested path |
| Native .NET SslStream | All 12 explicitly distrusted/revoked, two controls passed, with online revocation both off and on | Observed affected issuer identities; no HTTP/account requests |
| Fresh Chrome 155.0.8059.86 | Six direct accepted, six cross-signs rejected, two controls passed through repeated checks | All 12 rejected and two controls passed on first attempt and repeat after explicit local distrust |
| Fresh Edge 155.0.4283.62 | All 12 accepted, two controls passed through repeated checks | All 12 rejected and two controls passed on first attempt and repeat after explicit local distrust |
| CurseForge 1.324.0-41180 bundled Node | Electron 42.11.4 / Node 24.19.0 accepted six direct chains; rejected six cross-signs; two controls passed | Retired with explicit owner approval; no claim that the GUI was repaired |

**WSL repair:** upgraded only Ubuntu `ca-certificates`
`20260601~26.04.1 -> 20260816ubuntu0.26.04.1` using the configured signed APT
repository and documented trusted WSL maintenance path. The dry run selected
one package; 69 other upgrades were left untouched. No distro restart or
service restart was performed. Distro certifi reports version 2026.01.04 but
uses `/etc/ssl/certs/ca-certificates.crt`; its actual bundle passed. No separate
certifi package upgrade was needed for that tested interpreter.

**Browser mitigation:** added all 16 published compromised intermediate
certificates to `CurrentUser/Disallowed` for Owner, including the four
code-signing certificates. This does not remove broader root CAs. All DER
SHA-256 hashes were matched against Mozilla's incident description/comment 2
before mutation. The tracked helper is
`openclaw/desktop-compute/block-emudhra-intermediates.ps1`; it validates the
entire set before writing, defaults to read-only, preserves existing entries,
requires a new receipt and verifies read-back. Reapplication reported all 16
already present. Seven Windows-native validation/guard checks passed.
Code-signing entries were read back; no malicious executable was run as a test.

Chrome and Edge were vendor-signature checked and started headlessly with
fresh audit-only user-data directories. The existing
`pinchtab-browser-trust.cjs` inspected TLS results through local CDP, with
page scripts disabled and no verification bypass. A dedicated PinchTab session
was created, but the Windows/WSL boundary required running the diagnostic on
Windows rather than attaching the Mini's browser daemon. The signed CurseForge
binary's enabled RunAsNode fuse supplied the temporary diagnostic host without
loading app/account code; it was retired afterward. The first wrapper attempt
returned before its Windows GUI-subsystem helper finished; it was inconclusive.
Explicit process waiting fixed the harness before the reported before/after
measurements. All audit browser processes were stopped; user browsers were not.

Deployed helper, public inventory, native diagnostic, tests and trust receipts:
`C:\Users\Owner\AppData\Local\OpenClaw\Security\emudhra-20261020`.
Audit-only browser diagnostics and profiles:
`C:\Users\Owner\AppData\Local\Temp\emudhra-audit.kb2Wmp`.
The persistent execution-policy scopes remained Undefined after diagnostics.

**CurseForge retirement:** stopped only processes from its exact installation,
removed its startup value, two shortcuts, URL protocol and uninstall entry
after backing up their registrations, and moved the application into
`C:\Users\Owner\AppData\Local\OpenClaw\Security\emudhra-20261020\retired-CurseForge-20261021T033814Z`.
Five executables were hash-verified and renamed with `.disabled` extensions.
Signed bytes were preserved; these are unrepaired recovery copies and must not
be re-enabled without a verified repair. A transient file lock interrupted the
first move; the remaining installation files were moved without overwriting
recovery files and verified before the empty source directories were removed.
Mods, game installations, settings and account data outside the application
installation were untouched. No space reclamation or permanent application
deletion is claimed.

**Remaining limits:** local distrust is scoped to Owner, not every Windows
account/service. Independent application trust stores remain separate. Discord
1.0.9264 disables RunAsNode and Node inspection; no fuse was changed and no GUI
account session was instrumented. Firefox 158.0, Edge WebView2, Steam/Epic and
the installed Codex package are not independently cleared by the native or
fresh-Chrome/Edge checks. Existing user browser connections/profiles were not
inspected or restarted; fresh processes were verified. The offline cabin
desktop needs the same host-specific audit when available. These findings do
not establish prior interception or a whole-machine security clearance.

## Audit commands

Run these on each host. The output of each should be diffed against
the "Pinned / hold" section before any upgrade.

### Brew formulae + casks

```bash
HOMEBREW_NO_AUTO_UPDATE=1 brew outdated --verbose
HOMEBREW_NO_AUTO_UPDATE=1 brew outdated --cask --greedy
```

### npm globals

```bash
PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH npm outdated -g
```

### pipx

```bash
pipx list --short
# Then for each package, check upstream version manually
```

### macOS

```bash
sw_vers
softwareupdate --list
uptime
df -h /
```

### From a laptop, scan the Mini and MBP via SSH:

```bash
# Mini
ssh dylans-mac-mini '<command>'

# MBP (via Mini, since 1Password agent on laptop hangs SSH)
ssh dylans-mac-mini "ssh -i ~/.ssh/id_mini_to_mbp -o IdentityAgent=none dylans-macbook-pro '<command>'"
```

## Pinned / hold list

These are deliberately pinned. **Do not bump without consulting the
linked plan or skill.**

| Package | Pin | Reason | Plan/Skill |
|---|---|---|---|
| `@googleworkspace/cli` | 0.4.4 | Drops `--account` flag in 0.22.x; breaks every gws skill | `openclaw/plans/gws-0.22-migration.md` |
| `openclaw` | manual review | Auto-upgrade removed 2026-03-12. May overwrite LaunchAgent plist. | `openclaw-upgrade-plist-overwrite` skill |

The pin on `@googleworkspace/cli` is informational only — npm has no
global pinning mechanism. Future-Claude should read MEMORY.md /
TOOLS.md before any `npm install -g @googleworkspace/cli@latest`.

## Risk tiers

Categorize every outdated dep before deciding to bump.

### Tier 1 — Safe remote (do anytime)

- Brew formulae routine bumps (libraries, CLIs without persistent daemons)
- Brew casks where the app isn't in active use during the upgrade
- npm globals that are pure CLIs with no daemon/auth dependency

Recovery if broken: roll back via `brew install <name>@<old-version>`
or `npm install -g <pkg>@<old-version>`. SSH-recoverable.

### Tier 2 — Reversible but auth-sensitive

Touches an auth chain that takes meaningful effort to repair if it
breaks (browser OAuth re-auth, scp dance, etc).

Examples:
- `@openai/codex` — this is not only an interactive CLI on the Mini.
  OpenClaw runs the configured global binary as a shared Codex app-server, so
  an app-server that was already running can keep the old executable after npm
  replaces it. After an actual Codex version change, restart
  `ai.openclaw.gateway`, wait for gateway health, and run the live no-delivery
  OpenAI smoke check documented in `LAUNCHAGENTS.md`. `codex --version` and a
  model-list check only validate the replacement binary on disk; they do not
  prove that the gateway retired its previous child process.
- `@anthropic-ai/claude-code` — powers the `claude` CLI used by
  `ai.openclaw.oauth-refresh` LaunchAgent. If the refresh agent
  stops working, OAuth tokens age out and `openclaw` agent calls
  fail. Recovery: re-auth on laptop, scp to Mini.
- `1password-cli` — used only by attended exact-field cache refreshes. No
  LaunchAgent, cron job, or gateway child may read `.env-token` or invoke it;
  version skew can still break attended biometric refresh.
- Tailscale — the logged-in macOS app/network extension is the authoritative
  backend. `/opt/homebrew/bin/tailscale` is a source-controlled wrapper that
  executes the app-bundled CLI with `TAILSCALE_BE_CLI=1`, keeping the CLI and
  daemon on the exact same build. Keep `/usr/sbin` on the gateway PATH so
  backend discovery can use `lsof`; an app update or backend-selection
  regression can disable private Control UI/node access. The Homebrew formula
  is retained unlinked only as a recovery artifact; do not relink its CLI.
  See `tailscale-macos-localapi-stale-port` skill.

Recovery: SSH-recoverable but with a re-auth detour.

### Tier 3 — Requires babysitting / physical access

- `openclaw` — service reinstall can replace the gateway plist. Back up the
  live plist and service-environment files, then verify the generated
  service-env → FDA app-wrapper chain after upgrade. Regenerate with
  `openclaw gateway install --force --wrapper ...` when invalid; do not blindly
  restore an older plist. Use `bootout` + `bootstrap` only when the loaded plist
  changes. See `openclaw-upgrade-plist-overwrite` and
  `openclaw-post-upgrade-scope-fix` skills.
- `pinchtab` — browser-automation library. Major version bumps may
  break grocery-reorder, presence-receive flows. Test against the
  highest-impact skill before committing.
- macOS major / minor updates — restart-required, ~30 min downtime
  for all cron jobs and the gateway. Schedule.

Recovery: SSH still works after most failures, but the cost of a
stuck state is high (e.g. gateway crash-loops require reading err
logs and editing plists). Do during a window where you can babysit.

### Tier 4 — Skip / pinned

See "Pinned / hold list" above.

## 2026-04-29 audit results

**Hosts:** Mini (uptime 26 days), MBP (uptime 5 min — fresh boot for
macOS 26.4.1 install).

### Done remotely (Tier 1)

| Host | What | Versions |
|---|---|---|
| MBP | `brew upgrade` | ~57 formulae, all routine |
| MBP | macOS Tahoe | 26.3 → 26.4.1 (user-driven, required reboot) |
| MBP | Tailscale (in-app self-update before audit) | 1.94.x → 1.96.5 |
| Mini | `brew upgrade` | ~30 formulae + 1password-cli cask |
| Mini | npm: `@openai/codex` | 0.114.0 → 0.125.0 |
| Mini | npm: `@steipete/summarize` | 0.11.1 → 0.14.1 |
| Mini | npm: `@tobilu/qmd` | 2.0.1 → 2.1.0 |

Verification after each: gateway log activity, presence push freshness,
gws auth still works.

### Held during this audit

| Host | What | Current → Latest | Why held |
|---|---|---|---|
| Mini | `@anthropic-ai/claude-code` | 2.1.76 → 2.1.123 | Tier 2 — OAuth refresh chain. Bump in a window where you can verify the next refresh fires cleanly. |
| Mini | `openclaw` | 2026.4.2 → 2026.4.27 | Tier 3 — see procedure below. ~25 versions of drift. **Done 2026-05-10** — bumped past 2026.4.27 to v2026.5.7. Doctor auto-rewrote `openclaw.json` (added `anthropic.enabled: true`, version-stamp bump only); see `~/repos/openclaw-operator/audit-log.md` 2026-05-10 entry. |
| Mini | `pinchtab` | 0.7.6 → 0.10.0 | Tier 3 — major bump, breaks browser automation downstream if incompatible. Test against grocery-reorder before. **Done 2026-05-10** — bumped to v0.11.0. Required: (1) manual `node scripts/postinstall.js` after `npm install -g` because npm postinstall didn't fire (downloads platform-specific Mach-O binary to `~/.pinchtab/bin/<version>/`), (2) `pinchtab config set security.allowEvaluate true` because `/evaluate` is now 403 by default — grocery-reorder hits this endpoint directly. New profile path is `~/.pinchtab/profiles/default/` (was `~/.pinchtab/chrome-profile/`); session cookies migrated cleanly. Backup at `~/.pinchtab.pre-0.11.0/` on Mini. |
| Mini | macOS 26.4 → 26.4.1 | system | Tier 3 — full downtime ~30 min. Schedule. |
| MBP | `pinchtab` | check at next audit | unknown if installed |
| Both | `@googleworkspace/cli` | 0.4.4 | **Tier 4 / pinned** — see migration plan |

## Deferred procedures

### Codex CLI on Mini (Tier 2)

The gateway must recycle its shared Codex app-server after a real CLI version
change. On 2026-07-09, npm installed Codex `0.144.0` while the running gateway
continued using a shared `0.142.5` app-server; later `gpt-5.6-sol` turns failed
with a newer-Codex requirement and fell back to Anthropic. The stale child
eventually retired, but the upgrade procedure must not depend on that cleanup.

```bash
# 1. Snapshot the installed version
export PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH
before=$(codex --version)

# 2. Upgrade
npm install -g @openai/codex@latest

# 3. Restart only when the installed version actually changed
after=$(codex --version)
if [[ "$before" != "$after" ]]; then
  launchctl kickstart -k gui/$(id -u)/ai.openclaw.gateway
fi

# 4. Require the local health endpoint to recover
for _ in {1..30}; do
  curl -fsS http://127.0.0.1:18789/health >/dev/null && break
  sleep 1
done
curl -fsS http://127.0.0.1:18789/health >/dev/null
```

Then run the **OpenAI verification** no-delivery smoke request in
`LAUNCHAGENTS.md`. Require `agentMeta.provider=openai`,
`agentMeta.model=gpt-5.6-sol`, and `executionTrace.fallbackUsed=false`. A
successful fallback response is not a passing smoke test.

### Claude Code on Mini (Tier 2)

```bash
# 1. Snapshot current
ssh dylans-mac-mini 'PATH=/opt/homebrew/opt/node@22/bin:$PATH; \
  claude --version > /tmp/claude-version-pre.txt'

# 2. Upgrade
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH; \
  npm install -g @anthropic-ai/claude-code@latest'

# 3. Verify CLI works
ssh dylans-mac-mini 'PATH=/opt/homebrew/opt/node@22/bin:$PATH; \
  claude --version'

# 4. Verify next OAuth refresh fires cleanly. The refresh runs every
#    6 hours via ai.openclaw.oauth-refresh. Watch:
ssh dylans-mac-mini 'tail -f ~/.openclaw/logs/oauth-refresh.log'
#    Or trigger manually:
ssh dylans-mac-mini 'launchctl kickstart -k gui/$(id -u)/ai.openclaw.oauth-refresh'

# 5. If refresh fails, roll back:
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH; \
  npm install -g @anthropic-ai/claude-code@2.1.76'
```

### OpenClaw on Mini (Tier 3)

Start with the [December 23 runtime and recovery checks](openclaw-upgrade-2026-12-23.md).
The December migration advanced both SQLite schemas. Preserve the matching
stopped-state checkpoint before considering any rollback.

The [October 11 plan](node24-openclaw-stable-upgrade.md) introduced the
checksum-pinned official Node `24.21.0` runtime and OpenClaw `2026.10.1`
with matching Codex and iMessage plugins. The [Phase A record](node24-phase-a-cutover.md) and
[Phase B record](node24-phase-b-cutover.md) document fresh restored checkpoints,
runtime/SDK tests, migrations, live no-delivery canaries and restored services.
Homebrew dependencies and unrelated Node22 consumers remain unchanged. Recovery
sets remain protected under the approved64GiB budget for at least30 days after
acceptance. Use the reviewed recovery gates, not a package-only downgrade: old
OpenClaw must not open the migrated production databases.

**Historical 2026-10-09 maintenance:** the target was pinned `2026.8.35` extended-stable,
compatible with the installed Node `22.23.1`. Do not substitute the `latest`
tag: September stable requires a newer Node runtime. Keep the unfinished
Crosstown additive phone-binding changes out of this deployment.

The July-to-August transition requires these additional checks:

- Create and verify a full-state backup, preserve the installed package, and
  separately preserve the generated launch plist, service environment, and FDA
  wrapper. An older package alone cannot undo database migrations.
- Inspect and obtain explicit consent for changed official plugin capabilities;
  pin Codex and iMessage to the core version. Do not blanket-approve other plugins.
- If startup rejects an unowned legacy Tailscale root handler, verify its exact
  upstream is this gateway before replacing only that handler. Preserve the
  independent port-10000 wake-hook route and Funnel settings.
- Update the read-only custom cron readers for compact `cron_jobs` and terminal
  `task_runs` history; see `CRON-JOBS.md`. Preserve newly visible system-owned
  jobs without adding them to the user-managed canonical definitions.
- Compare original job payloads, schedules, delivery routes, and tool allowlists;
  verify channel status and a no-delivery model turn. A working Anthropic fallback
  does not prove that the configured Astra/Codex authentication is healthy.

Recovery checkpoint (2026-10-09): core and the two explicitly approved official
plugins are installed at `2026.8.35`; migrations passed. The verified full-state
backup, exact old package, and protected diagnostic receipts are under
`~/Backups/openclaw-2026.8.35-yidy52u_/`. The original gateway launch contract was
restored byte-for-byte after temporary stderr capture. Gateway health and
iMessage running status pass. Cabin enrollment, scanner approval, and unfinished
Crosstown source changes remain unchanged.

The five custom cron readers/helpers are deployed with hash verification.
Receipt-backed active run IDs are checked exactly; 87 focused Python tests,
the cron-sync shell regression, and repository validation pass. Two broader
prompt-contract tests still expect the superseded `--validate-handoff` wording;
those tests and the canonical job definitions are unchanged. No triage cleanup
rerun or message test was performed. Attended device sign-in completed and the
OpenAI runtime auth route now reports usable. A fresh no-delivery gateway turn
returned `AUTH_OK` from `openai/gpt-6-astra`, with one successful attempt and
`fallbackUsed: false`. Defaults and fallback ordering are unchanged; all 13
original cron definitions still match, alongside three system-owned jobs.

The successful turn reports the `openclaw` harness, not native `codex`. The
existing Astra `compat.supportsUsageInStreaming` setting is an authored request
override under the new runtime selector, which permits exact-request OpenClaw
execution rather than discarding that setting. It was left unchanged; this
check proves Astra authentication and inference, not native Codex execution.
An older unused OAuth profile still reports expired; it was not deleted or
substituted. Keep the verified Astra default and existing fallback ordering;
evaluate native-runtime compatibility separately rather than changing models
as part of this recovery. Private authentication and backup artifacts remain
outside the repository.

#### Native Codex compatibility investigation (2026-10-09)

The installed `2026.8.35` route classifier treats
`compat.supportsUsageInStreaming: true` as authored request behavior. The Codex
harness explicitly declines that route and declares the OpenClaw runtime as
its exact-request fallback, even with `agentRuntime.id: "codex"`. Both the
Astra and Sol provider entries contain this flag; GPT-5.5 does not. Removing
only Astra's flag in memory changes its actual installed harness support check
from unsupported/OpenClaw fallback to supported/Codex, without changing model
defaults. This proves the selection cause, not end-to-end native execution.

A bounded `agent exec` canary used a private config copy, separate state and
empty workspace, denied all tools, selected only Astra, and requested the
freshly authenticated profile. The first attempt stopped at an unresolved
memory-search SecretRef; memory search was disabled only in the canary copy.
The second reached native Codex preflight but failed before inference because
the selected generic profile lacked a ChatGPT account ID.

Source inspection explains why that result is not a valid test of the fresh
login: `withAuthProfileStoreAgentDir` filters the shared store to
`portable-static-credential` entries, excluding OAuth profiles. With the
requested profile absent, auth ordering can select remaining stored profiles.
Do not treat a canary `auth.order` entry as a hard account lock, infer that the
attended login is broken, copy refresh tokens to bypass this boundary, or
request another sign-in based on this result. Live auth still reports usable,
with no unusable profiles. The live config hash is unchanged and gateway
health passes. No tool calls, messages, service restart, or live routing change
was performed by this investigation.

Protected evidence is in `~/Backups/openclaw-native-codex-9tnmYh9m/`, including
offline classifier/harness checks and failed canary receipts. Next, with an
approved live maintenance window, remove only Astra's streaming-usage override
through the supported config path and make one fresh no-delivery gateway turn
using the verified profile. Accept only the actual `codex` harness, Astra,
the expected profile, successful completion, and no model fallback; otherwise
restore the prior config. Preserve all model defaults, fallback ordering,
tool/cron restrictions, and other model entries. Do not roll out Sol's analogous
change without its own verification, or regard a text-only smoke test as proof
that cron/tool workflows remain compatible.

Approved live canary result: **passed**. A fresh gateway session pinned to the
attended-login profile returned `NATIVE_OK` with provider `openai`, requested and
effective model `gpt-6-astra`, actual harness `codex`, one successful attempt,
and `fallbackUsed: false`. The session's native thread binding independently
matched the attended profile. Its terminal receipt lists no successful tools.
The session used read-only permission mode with web search disabled; delivery
was false and the message tool was disabled explicitly. A preliminary attempt
to apply inherited tool-deny policy was rejected because that policy is scoped
to subagent/ACP sessions; no inference or live routing change occurred before
that rejection. No restrictions on existing sessions or cron jobs were changed.

The test removed only Astra's `supportsUsageInStreaming` flag using
`openclaw config unset`, then restored it with `config set` while reviewing the
receipts. The original config is semantically restored (only last-touched
metadata may differ); no model-default or fallback changes remain active.
Gateway health passes. Evidence and the protected config backup are under
`~/Backups/openclaw-native-live-rYa9nv6d/`. Native authentication/inference are
now proven; permanent removal should update the tracked Astra entry and live
config together, followed by separately bounded tool/cron compatibility checks.
Sol remains untested. This canary does not itself deploy a permanent routing
change or authorize rerunning household/email automation.

Approved permanent promotion (2026-10-09): removed only Astra's
`compat.supportsUsageInStreaming` from the tracked `openclaw/openclaw.json`
and the live config. A semantic comparison verifies that no other live setting
changed, apart from last-touched metadata. Astra stays primary, existing
fallbacks stay in order, and Sol's entry stays unchanged. Regression coverage
in `tests/test_native_codex_config.py` protects Astra's explicit native runtime
and compatible model metadata.

Separate bounded verification passed:

- A fresh read-only session used native Codex shell execution to read a
  generated non-sensitive fixture and return its unpredictable value. The
  receipt identifies `codex`, `gpt-6-astra`, and no model fallback.
- A temporary disabled cron job, scheduled in the future and manually run once,
  used an isolated/light-context agent turn with a 120-second deadline,
  `toolsAllow: ["read", "exec"]`, and `delivery.mode: "none"`. Its native
  Code Mode tool discovered and invoked `openclaw__read` for the fixture.
  Scheduler status and completion status succeeded, the returned value matched,
  and delivery was `not-requested`. Native rollout context independently
  confirms Astra; both test rollouts match the previously verified account.
- The temporary job was removed after terminal completion, with no running
  receipt remaining. All 16 pre-existing job definitions and IDs are unchanged.
  Gateway health and iMessage running status pass; no restart, message delivery,
  or household/email job rerun was needed.
- 89 focused Python tests, the cron-sync shell regression, compilation, and
  repository validation passed. This verifies basic native execution and the
  scheduled tool bridge, not every application workflow, mutation, approval,
  long-running continuation, or next morning's organic briefing handoff.

Protected rollout evidence is under
`~/Backups/openclaw-native-rollout-VsXZnvc9/`. The routing fix is live; tracked
configuration and regression coverage preserve the same Astra-only change.

**Historical outline — superseded for the next upgrade.** Preserve this as
history, not an executable runbook: its raw pairing-state output, temporary
backup locations, floating package target and live-job smoke example are not
the approved procedure. Follow the linked Node 24/stable plan and the current
`openclaw-upgrade-plist-overwrite` launch-contract guidance instead.

Historical outline:

```bash
# 1. Backup all OpenClaw plists
ssh dylans-mac-mini 'cp -a ~/Library/LaunchAgents/ai.openclaw.*.plist /tmp/openclaw-plists-backup/ \
  && cp -a ~/Library/LaunchAgents/com.openclaw.*.plist /tmp/openclaw-plists-backup/'

# 2. Backup gateway plist specifically
ssh dylans-mac-mini 'cp ~/Library/LaunchAgents/<the-gateway-plist>.plist /tmp/gateway-plist.bak'

# 3. Snapshot SQLite runtime state; canonical definitions already live in git
ssh dylans-mac-mini 'sqlite3 ~/.openclaw/state/openclaw.sqlite ".backup /tmp/openclaw.sqlite.pre-upgrade"'

# 4. Upgrade
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH; \
  npm install -g openclaw@latest'

# 5. Inspect the post-upgrade launch contract. A generated regular plist is
#    healthy when service-env wrapper -> env file -> FDA app wrapper remains.
ssh dylans-mac-mini 'plutil -p ~/Library/LaunchAgents/ai.openclaw.gateway.plist'

# 6. If that chain is broken, follow openclaw-upgrade-plist-overwrite and
#    regenerate with: openclaw gateway install --force --wrapper <FDA-wrapper>

# 7. Check for new required scopes
ssh dylans-mac-mini 'cat ~/.openclaw/devices/paired.json'
# If "pairing required" / scope-upgrade in audit log, see openclaw-post-upgrade-scope-fix skill

# 8. Watch the current generated-service log
ssh dylans-mac-mini 'tail -f ~/Library/Logs/openclaw/gateway.log'

# 9. Smoke test: trigger a low-stakes cron job
ssh dylans-mac-mini 'openclaw cron run <test-job-id> --timeout 300000 --expect-final'
```

Strong signal to do this in the AM after Julia's 7AM briefing has
finished, so a botched upgrade only loses Dylan's 8AM briefing or
later jobs — not Julia's.

### pinchtab on Mini (Tier 3)

The risk is grocery-reorder breaking silently. Test before committing:

```bash
# 1. Save current
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH; \
  pinchtab --version'  # or wherever the version flag is

# 2. Check the major-version changelog at npm/github for breaking changes
#    https://www.npmjs.com/package/pinchtab

# 3. If clean, upgrade
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH; \
  npm install -g pinchtab@latest'

# 4. Test the highest-impact skill manually:
ssh dylans-mac-mini '<grocery-reorder dry-run command>'

# 5. If broken: roll back
ssh dylans-mac-mini 'PATH=/opt/homebrew/bin:/opt/homebrew/opt/node@22/bin:$PATH; \
  npm install -g pinchtab@0.7.6'
```

### Historical macOS 26.4.1 Mini upgrade (completed)

The commands below record the completed 26.4.1 maintenance window; do not rerun
that version-specific installer. The Mini is on macOS 26.5.1 as of 2026-06-27.

```bash
ssh dylans-mac-mini 'softwareupdate --install --restart --agree-to-license \
  "macOS Tahoe 26.4.1-25E253"'
```

For future macOS upgrades, retain the post-reboot verification:

- Gateway came back: `tail -20 ~/Library/Logs/openclaw/gateway.log`
- LaunchAgents loaded: `launchctl list | grep openclaw | head`
- Presence push: `stat -f '%Sm %N' ~/.openclaw/presence/crosstown-scan.json`
- Tailscale CLI works: `tailscale status` (this is where the LocalAPI
  stale-port issue could re-trigger; see skill)
- `~/.openclaw/.secrets-refresh.env` and `.secrets-cache` survived; the legacy
  `.env-token` is not part of the LaunchAgent/cron credential contract

## Audit cadence

Suggested rhythm:

- **Monthly**: run audit commands, file results in this doc's audit
  history section, do Tier 1 bumps remotely
- **Quarterly**: do one Tier 2 bump if the diff is substantial
- **Opportunistically**: when at Crosstown, do queued Tier 3 work
- **As needed**: macOS minor versions, security CVE responses

A `/schedule` recurring agent could remind us monthly. Not
implemented yet — flag if missed audits become a pattern.

## See also

- `openclaw/plans/gws-0.22-migration.md` — gws migration when we're
  ready to bump it
- `openclaw/plans/archive/system-hardening-2026-04.md` — completed broader hardening sprint
  context
- Skills: `openclaw-upgrade-plist-overwrite`,
  `openclaw-post-upgrade-scope-fix`,
  `tailscale-macos-localapi-stale-port`,
  `1password-cli-launchd-hang`
- `dotfiles/openclaw/workspace/TOOLS.md` — runtime tool reference
  (notes the gws pin)
