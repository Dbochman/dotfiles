# Health alerts and Mac Mini load — December 14, 2026

## Health monitor rollout

The December 13–14 alerts exposed an expensive monitoring path: a fresh
OpenClaw CLI process for each authenticated channel-status check. After adding
safe telemetry, 21 of 78 checks since midnight timed out in that subprocess;
readiness succeeded during every failed check. Alerts completed around 00:26
and 05:02 EST. These observations identify monitor timeouts, but do not prove
uninterrupted end-to-end iMessage delivery or isolate the original scheduler,
CPU, or I/O bottleneck.

The deployed `bin/openclaw-channel-probe.mjs` now uses the pinned Node runtime's
built-in WebSocket and existing service credentials over fixed loopback. It
requests only `operator.read` and calls only `channels.status` with `probe=true`.
There are no added packages, device/pairing writes, synthetic messages, or new
services. The daily deploy installs this helper before the Python monitor.

Three paired live measurements took 266–431 ms for the direct probe versus
779–1,454 ms for the CLI. The installed probe subsequently passed at about
410 ms. These are current-condition measurements, not an overnight load test.
No gateway restart was required.

Two consecutive timeouts produce **OpenClaw health check timed out**, explicitly
stating that an outage is unconfirmed. Definite component-failure pairs retain
outage wording. Inconclusive and mixed pairs use verification-failure wording.
The two-check threshold, pre-send attempt latch, and healthy-reset behavior are
preserved. New diagnostics separate socket-connect, handshake, and channel-RPC
timings. The existing bounded log and private 24-check/last-failure snapshot
exclude raw responses, identities, credentials, and message content.

Validation completed: 12 Python tests, six native Node tests, existing bridge
watchdog tests, Python compilation, Node syntax check, deployer shell syntax,
installed/source comparisons, and healthy loopback dashboard/components.
Validation sent no test email and preserved incident state. Unrelated `.claude`
edits/worktrees are outside this change.

## Read-only load survey

Measured around 07:44 EST on the 16 GB, eight-logical-CPU Mini. Percentages below
use one CPU core as 100%; a process at 188% consumes about 1.88 cores.

| Workload | 45-second average CPU | Observation |
| --- | ---: | --- |
| `mediaanalysisd` | 188% | Largest measured consumer; open-file categories include the photo library and Photos support. No photo filenames or contents inspected. |
| `TGOnDeviceInferenceProviderService` | 21% | Apple inference work; feature-level attribution not established. |
| `hybridsearchd` | 14% | Search-related process; indexing enabled on the Data volume. |
| All sampled Codex processes | 8% | Includes current work and shared sessions; no sessions terminated. |
| All sampled Node processes | 7% | Gateway and other persistent Node consumers combined. |

Memory pressure reported 56% available and swap use was zero. Current load was
substantially below the overnight spikes. Short-lived children that start and
exit between samples are not fully represented by the CPU-delta method.

Five home-event jobs request five-second intervals: ingest, correlate, camera,
delivery, and Nest bridging. An independent 15.1-second launch-counter sample
observed 11 launches combined (about 44/minute). Camera's last 300 safe log
outcomes were 289 idle/11 busy; delivery's were 291 idle/9 busy. Both workers call
the shared status writer even after an idle claim. These findings justify
profiling startup, wrapper checks, and status publication before changing
latency or consolidating workers. No timers or household behavior were changed.

The active cron store has 17 jobs, 15 enabled; other stored declarations are
not evidence of duplicate live schedules. Since midnight, the active store had
35 successful receipts totaling about 341 seconds of wall duration when read.
That is not CPU time, but does not suggest a continuous overnight cron storm.
The 06:15 finance refresh and 07:35 forecast capture dependency is unchanged.

## Follow-up candidates

1. Apply the owner's exact developer/cache Spotlight exclusions, then observe
   search CPU and probe latency. Do not rebuild the entire Spotlight index.
2. Evaluate supported Photos/media-analysis controls separately: the media
   process is accessing the photo library, so developer exclusions alone may
   not resolve its load. Do not delete analysis databases or disable Apple
   services based solely on a CPU snapshot.
3. Profile home-event idle startup/status work. Preserve locks, durable queues,
   recovery behavior, and camera/delivery timing when proposing optimizations.
4. Leave shared browsers, inference settings, and interactive agent sessions
   running unless a specific reduction is selected. Memory is not currently
   the strongest reason to close them.

## Owner-requested exclusion list

Applies to Spotlight and general backups; absent application directories should
be recorded rather than created merely to attach exclusions:

```text
~/Library/Caches
~/Library/pnpm
~/Library/Application Support/Claude
~/Library/Application Support/Codex
~/Library/Application Support/Cursor
~/Library/Application Support/Antigravity
~/.claude
~/.codex
```

Time Machine had no configured destination at survey time. Sticky exclusions
were applied and verified for all five existing directories; the Claude,
Cursor, and Antigravity Application Support directories were absent. This does
not alter the separate off-machine Claude-session archival workflow on other
machines. The same five existing directories were added through Spotlight's
Search Privacy UI, committed, and verified by reopening its list. Scoped
`mdfind -count` queries for pnpm and Codex Application Support returned zero.
The three absent directories remain pending if their apps are installed later.
Do not infer that a Time Machine exclusion also disables indexing.

Rollback: remove the five entries in System Settings → Spotlight → Search
Privacy. `tmutil removeexclusion` on each exact existing directory removes the
sticky Time Machine marker; macOS may still exclude Caches by its default policy.
Neither action deletes the directories or existing backups. This list is
machine-local configuration, not a new periodic job or automatic installer step.

## Media-analysis follow-up

`mediaanalysisd` PID 578 had been running since login, with about 833 minutes of
accumulated CPU time, and was still consuming roughly two cores. Its open-file
categories included Photos support and the photo library even though Photos.app
was closed. A bounded 30-second log query found persistent analysis activity,
but no obvious error/timeout markers or clear requester attribution; raw log
messages and media paths were not reproduced. Open files establish association,
not the exact active analysis task or proof of a stuck loop.

The installed launchd job is Adaptive, supports pressured exit, and is not
configured to run at load. It was not unloaded, restarted, or edited. No photo
library, analysis database, or cache was removed. The public shared-album ingest
service deliberately does not use the signed-in Photos library, so its normal
09:15 fetch is not evidence of an overnight Photos-library dependency.

A reversible per-process background-priority trial used
`/usr/sbin/taskpolicy -b -p 578` after checking the PID, executable, and owner.
The effective priority reported by `ps` dropped from 58 to 4. `taskpolicy`
accepted both background and foreground operations on a disposable owned test
process. `getpriority(PRIO_DARWIN_PROCESS, pid)` did not distinguish these modes
on this macOS release, so that getter is not evidence of policy state.
This is scheduling preference, not a hard CPU cap, and is not made persistent.
The installed health probe passed at 394 ms during the trial.

To reverse the trial while that exact PID still names this user's
`mediaanalysisd`, run `/usr/sbin/taskpolicy -B -p 578`. Recheck process identity
before acting on a recorded PID. A newly launched process does not inherit this
one-off operator setting. Photo syncing, People/search, and Siri settings were
not changed; reducing those features requires selecting the desired tradeoff.
The subsequent 30-second sample still averaged 186.9% of one core. Lower
priority was verified, but reduced CPU consumption or improved end-to-end
latency was not established. The setting remains a temporary prioritization
trial, not a demonstrated capacity saving.

A subsequent three-second, 10 ms interval stack sample narrowed the active
work to `MADServiceTextProcessingTask` → `MADTextEmbeddingTask` →
`MADSharedTextEncoder` / `MADTextEncoderE5ML` → local Core ML inference.
That is stronger attribution than the open-file list: the sampled work was
text embedding, not evidence of active People/face scanning. The request's
origin and input remain unestablished. Spotlight's macOS 27 indexing pipeline
also submits text-processing/embedding work to this service, so investigate
semantic-indexing inputs and observe the effect of the new exclusions before
selecting Photos sync changes. A private temporary stack artifact was retained
outside the repository; only function symbols are reproduced here.

References:

- [Apple: Spotlight Search Privacy](https://support.apple.com/en-euro/guide/mac-help/mchl1bb43b84/27/mac/27)
- [Spotlight indexing in macOS 27.0.1](https://eclecticlight.co/2026/10/20/how-spotlight-indexes-in-golden-gate/): image-text indexing can also call `mediaanalysisd`; it is not exclusively a Photos process.
- [Live Text controls and remaining analysis](https://eclecticlight.co/2025/08/19/what-happens-to-images-when-you-disable-live-text/): disabling Live Text does not eliminate all image analysis.

## Follow-through: semantic inputs and worker preflight

A later bounded log-metadata trace found Spotlight knowledge updater cascade,
journal, keyphrase, and embedding-backlog pipelines, alongside Core Spotlight
vector-index activity. Some background-scheduler and feature/asset requests
failed; these are not sufficient to identify a retry loop or prove which input
caused the original load. No input text, indexed document contents, or personal
identifiers were emitted. Further broad feature changes were deferred when the
workload went idle: an independent 30-second CPU-delta sample measured
`mediaanalysisd` at 0.03% of one core, `hybridsearchd` and the importer at 0%,
and the knowledge updater at 2.36%. This is evidence that the burst ended, not
proof that exclusions or the priority change caused it, nor an overnight soak.

The three home-event wrappers were optimized and installed atomically without
reloading jobs or manually invoking a production camera/delivery pass:

- Batch directory metadata into one `stat` invocation, and private-file
  metadata into one more where required; still check every requested mode and
  owner, plus each type and symlink condition.
- Use Bash's effective user and log-directory ownership test instead of
  repeatedly launching `id` and `stat` just for ownership.
- Read log mode and size together. Run `chmod` only when correction is needed,
  and avoid `mkdir` when the service log directory already exists.

Sanitized environments, cache access ordering, bounded logging, lock ownership,
status publication, worker code, and all schedules remain unchanged. The shared
service wrapper also benefits the existing minute-scale adapters. There are no
new runtime dependencies, caches, or persistent processes.

Ten-pass benchmarks used temporary homes, inert stub workers, empty protected
fixture caches, and warmed log files. These isolate wrapper overhead and do not
estimate total production worker cost:

| Component | Metadata helper calls before → after | Median wall ms before → after | Child CPU ms/pass before → after |
| --- | ---: | ---: | ---: |
| Ingest | 13 → 2 | 62.4 → 38.6 | 49.3 → 32.6 |
| Correlate | 13 → 2 | 62.0 → 40.3 | 49.4 → 34.1 |
| Nest bridge | 13 → 2 | 70.0 → 42.2 | 55.1 → 35.4 |
| Camera | 20 → 3 | 89.1 → 46.7 | 68.0 → 38.3 |
| Delivery | 18 → 3 | 81.9 → 48.5 | 63.1 → 39.9 |

Six new isolated wrapper tests cover all five entry points, private log creation
and rotation, bad directory modes, directory/file symlinks, and rejecting an
unsafe cache before it can be sourced. These and 83 existing camera, delivery,
correlator, and Nest bridge tests passed. Shell syntax and whitespace checks
passed. The existing deployment suite retains two failed subtest assertions in
`test_presence_cadence_keeps_existing_scanner_and_receiver_contracts`: the test
expects older direct presence-scanner entry points instead of the currently
tracked checked/run wrappers. That test and both presence plists are unchanged
from HEAD; their repair is outside this optimization.

After installation, each of the five jobs completed three or four normal runs
over a 20-second observation with last exit 0. Bus and overall health remained
`ok`, status timestamps advanced, and the three logs retained mode `0600` and
their existing size limits. Source/runtime wrappers matched. Original installed
copies were retained in an owner-only temporary rollout directory for rollback;
restore those exact files atomically if needed, without changing the installed
plists or their site-enable flags.

The semantic workload recurred during final verification, with instantaneous
`mediaanalysisd` CPU around 191% of one core and effective priority still 4.
One concurrent `iostat` interval reported 58% machine CPU idle; the authenticated
health probe passed in 339 ms and gateway/iMessage dashboard components were
healthy. The source is narrowed to Spotlight semantic/embedding pipelines,
but the specific donating app/document input remains unproven. Thus worker
preflight savings are measured and deployed, while elimination of Apple's
embedding workload is not claimed. No broad app-search, Siri, or Photos setting
was disabled to chase an unverified input. Normal low-priority indexing bursts
remain possible; ongoing high load should be assessed against actual CPU idle,
probe latency, and queue health rather than load average alone.
