# Household Tasks dashboard

**Port 8556** · **Service `ai.openclaw.tasks-dashboard`**

- LAN: `http://dylans-mac-mini:8556`
- Tailscale: `http://dylans-mac-mini.tail3e55f9.ts.net:8556`

Julia and Dylan share the same persisted task lists across browsers and devices.
The default **Follow occupancy** view shows homes with fresh canonical occupied
status. When both homes are occupied it shows both lists with home labels; when
occupancy is unconfirmed it shows both with an uncertainty message. Explicit Cabin
and Crosstown tabs are browsing overrides, saved per browser; switching tabs has
no effect on presence, task cycles, or the other person's view.

## Task types

| Type | Completion behavior |
|---|---|
| Before leaving | Checked for this visit; resets only after the home becomes canonically `confirmed_vacant` |
| Recurring chore | Leaves the active list until its next due date; interval is counted in calendar months after completion |
| Project | Keeps progress between visits; finished projects stay in the collapsed finished list until explicitly reopened |

Add or edit task titles, home, notes/instructions (up to 2,000 characters), task
type, custom recurrence intervals (1–120 calendar months), and the next due date
for recurring chores. Scheduled chores and finished projects can also be edited.
Changing type starts the task unchecked; moving a close-out task starts it
unchecked at the destination home. Moving other tasks preserves progress.
Explicit due dates override the calculated date; future completions resume the
configured interval. Undo a completion, reopen a project, or remove a task. Removal archives the row
in the task database. It does not delete source magazine records. Tasks are
manual checklists: checking "Lock the back door" does not operate a lock.

**Clean the fridge** starts due at the Cabin with a three-month interval.
Completing it December 5 schedules March 5. End-of-month intervals clamp to the
last day of the destination month (November 30 + three months = February 28,
or February 29 in a leap year). Due dates use America/New_York. The task remains
available under "Scheduled for later" for undo, but does not reappear in the
active list early, including after vacancy resets.

## Rooms and ordering

Each task can have an optional room (up to 40 characters), set in the editor.
The room field suggests rooms already in use, then common defaults. A typed room
that matches an existing one case-insensitively reuses that spelling. A **Rooms**
chip row above the list filters every section to one or more rooms, so each
person can pick what to tackle. The chip selection is saved per browser
(`localStorage`), not shared, and filtering never changes tasks.

Drag the ⋮⋮ handle to reorder tasks within a section. This works with mouse or
touch, and with Up/Down arrow keys on a focused handle. Order is shared. A
reorder only swaps the listed tasks among the slots they already hold, so
reordering a room-filtered or single-home view leaves hidden tasks where they
were. Reordering does not bump task revisions, so it never causes a 409 for the
other person's open checklist. New tasks go to the end. Existing databases gain
`room` and `position` columns in place; position starts at the row's previous
order.

## Presence and close-out resets

The dashboard reads `~/.openclaw/presence/state.json` and its
`home-events-outbox/producer-state.json` integrity receipt every ten seconds.
Reads require protected, bounded regular files; state hash and evaluation
timestamp must match. The shared reader also checks both original site scans
for freshness and agreement with the evaluation. The dashboard never invokes
a scanner, triggers presence evaluation,
writes presence state, changes bindings, or invokes vacancy actions.

Display follows **home occupancy**, without selecting a preferred resident.
Reset follows household vacancy: if Julia arrives at Crosstown while Dylan
remains at the Cabin, both occupied homes appear and Cabin checkmarks remain.
A fresh canonical `confirmed_vacant` transition clears only that home's close-out
tasks, once per transition. Source scan age continues to age after evaluation.
Old, mismatched, missing, or uncertain state preserves tasks and shows a status
banner. Nothing is reset on initial installation/baselining.

This inherits the presence skill's sticky arrival model: vacancy is confirmed
when both residents are established at the other home, not immediately when
they leave the driveway. Sleeping phones and stale scans do not count as moves.

The service also reads the evaluator's bounded `events.json` projection to
recover confirmed vacancy transitions missed while the task service was
stopped. It ignores pre-installation and future events and records handled
vacancies durably. Only events still retained in that rolling 100-event window
can be recovered; a whole trip absent from both current state and retained
history cannot be reconstructed. It does not reset speculatively in that case.

Resets run in the service even with no browser open. Each home has a persisted
visit cycle, and tasks have revisions. Moving a task checks both source and
destination visit cycles. Existing databases add the notes column in place,
preserving task IDs, checkmarks, dates, and revisions. A stale browser action after a reset or
another person's edit returns HTTP 409 with a refresh prompt, rather than
silently checking off a new visit's task or overwriting the other person's edit.

## Magazine project seeds

Four unfinished catalog ideas were read from Julia's Cabin Magazine repository
on December 5, 2026 and seeded once into the Cabin project list:

- Furnish and set up the solarium (`solarium-setup`, look-ahead).
- Clean up the wood pile behind the shed (`clean-up-wood-pile-behind-shed`, look-ahead).
- Plan the birch grove (`plan-birch-grove`, idea).
- Julia's Fair Isle sweater (`knit-julia-fair-isle-sweater`, look-ahead).

Each links to its magazine record on 8555. These are independent task entries,
not a bidirectional completion integration. Completing one here does not mark a
magazine project done, submit journal evidence, or publish anything. Existing
done work (for example November's kitchen cabinet hardware pass) was not seeded
as unfinished. Subsequent restarts do not recreate removed seeds or overwrite
edits. Source editorial details remain in the magazine.

## Files and API

| Path | Purpose |
|---|---|
| `openclaw/bin/tasks-dashboard.py` | Standard-library server, task store, presence reader, and responsive UI |
| `~/.openclaw/bin/tasks-dashboard.py` | Installed source copy |
| `~/.openclaw/tasks-dashboard/tasks.sqlite` | Shared task records, visit cycles, baseline, and vacancy deduplication; mode 0600 in a 0700 directory |
| `openclaw/launchagents/ai.openclaw.tasks-dashboard.plist` | Mini-only KeepAlive service |
| `~/.openclaw/logs/tasks-dashboard.{log,err.log}` | Operational startup/errors; task titles and presence are not access-logged |

`GET /api/state` exposes tasks and a minimal presence view, not raw scans,
device identifiers, or credentials. `GET /api/health` reports service readiness
and presence status separately. An HTTP 200 health response with stale presence
does not prove a fresh location.

`POST /api/tasks` accepts exact add/complete/reopen/edit/archive actions. Writes
require the page's process-local bearer token, a permitted Host, same-origin
browser requests, bounded JSON, and matching task revision/home cycle. There is
no wildcard CORS. This follows the private LAN/tailnet dashboard model; it is
not an Internet-facing identity/auth service. Do not port-forward or publish
the household location/task API. A service restart requires old pages to reload
their mutation token.

## Deploy and verify

The installer manages only the server copy and new LaunchAgent; task data is
runtime-owned and never overwritten. Install on the Mini, not another Mac.
For an attended update, copy the server and reload **only**
`ai.openclaw.tasks-dashboard`; no presence or gateway restart is needed.

```bash
python3 -m unittest discover -s openclaw/tests -p test_tasks_dashboard.py -v
python3 -m py_compile openclaw/bin/tasks-dashboard.py
plutil -lint openclaw/launchagents/ai.openclaw.tasks-dashboard.plist
curl -fsS http://127.0.0.1:8556/api/health
launchctl print gui/$(id -u)/ai.openclaw.tasks-dashboard
```

Browser and HTTP mutation testing must use a separate temporary state directory
and a free preview port. Never check off real household tasks or rewrite the
production presence files to simulate a trip. Tests cover partial moves,
confirmed vacancies, duplicate/replayed events, restarts, conflicts, recurrence,
calendar boundaries, input integrity, and same-origin/token enforcement.

### Rooms/reorder update — December 13, 2026

- Added per-task rooms, a per-browser room filter, and shared drag/arrow-key
  ordering. Seven new task tests pass. Two pre-existing recurrence tests fail
  on both this and the prior tree, because seeds use the real clock while the
  tests pin December 5. Deployment contract tests pass.
- Browser checks used separate preview state on loopback port 18557. They
  covered drag, keyboard reorder, focus retention across the 10-second refresh,
  room add/edit and case reuse, filter persistence, filtered reorder, and a
  390-pixel layout.
- Preflight confirmed the installed server matched the tracked baseline. The
  server and a consistent SQLite backup were saved under
  `~/.openclaw/backups/household-rooms-reorder-20261213T215214Z`. The
  migration was first dry-run on a copy of the live database. Only
  `ai.openclaw.tasks-dashboard` was reloaded. Live health is current, and all 20
  tasks keep every existing field and their order. Rooms start blank, and the
  database is still mode 0600.

### Occupancy/editor update — December 5, 2026

- Default automatic view now uses fresh canonical home occupancy, with both
  lists shown for split occupancy or unconfirmed presence; manual tabs remain.
- Editor adds notes, home/type changes, custom 1–120 month intervals, and next
  due dates. Future scheduled chores and finished projects remain editable.
- All 24 task tests pass on Homebrew and system Python; all 31 deployment
  contract tests pass. Browser checks used separate preview state, including
  a cross-home move, notes, custom recurrence, future scheduling, and reload.
  A 390-pixel editor layout was inspected.
- Exact installed server/skill files and a consistent SQLite backup were saved
  under `~/.openclaw/backups/household-editor-20261205T194606096935Z` before
  replacement. Installed copies matched their tracked baseline. Only the task
  service was reloaded. Live health is current; existing task fields, revisions,
  dates, and completion state match the backup after migration.

### Initial verification — December 5, 2026

- All 19 task tests pass on both Homebrew Python and the service's system
  Python 3.9.6. All 31 deployment-contract tests pass; installer dry-run, sync
  validation, plist lint, embedded JavaScript syntax, and whitespace checks pass.
- PinchTab checks used temporary task/presence state on loopback port 18556.
  Desktop and 390-pixel phone layouts were inspected; adding a six-month chore,
  completing the fridge chore, reload persistence, and manual location views
  worked. A background fixture relocation preserved the occupied home's checks;
  subsequent household vacancy reset close-out checks only.
- The installed LaunchAgent is running. Loopback, LAN, and Tailscale health
  checks report current presence. Initial production lists contain eight Cabin
  tasks and three Crosstown tasks, with both home cycles baselined at one. No
  synthetic completions or presence records were written to production.
- During skill deployment, an orchestration check detected a pre-existing
  installed presence-skill difference, but the following shell command continued
  and replaced that copy. Only an older November 21 backup was found; the exact
  prior local variant was not recovered. The installed skill now matches the
  updated tracked source. Scanner code, identity bindings, canonical state, and
  existing presence/vacancy service configuration were not modified.

## Presence-skill deployment incident and recovery guidance

The overwritten file was `~/.openclaw/skills/presence/SKILL.md`: instructions
read by the agent, **not** the scanner, phone identity bindings, canonical
presence state, or the vacancy/arrival automation implementation. A failed
comparison should have stopped the deployment. Instead, a subsequent separate
shell command still ran the installer skill-copy helper and replaced the
directory. This was an orchestration mistake, not a presence-detection failure.

**Current disposition:** leave the active skill in place. It is byte-identical
to the updated tracked source, including the dashboard guidance and existing
presence safety instructions. The dashboard's live health check and canonical
presence integrity check passed after deployment. There is no indication from
these checks that scanner or automation repair is needed, and no such repair
was performed. They cannot prove that the lost local instructions were identical.

The historical file remains available at
`~/.openclaw/backups/cabin-arrival-comfort-20261121T224349Z/skills/presence/SKILL.md`.
Compared with the tracked skill immediately before the dashboard change, that
backup differs only by lacking the final Cabin arrival-heating note (70°F
Living Room, 68°F Bedroom, once per stay). **This comparison does not establish
what the overwritten live variant contained.** The exact pre-deployment copy
was not recovered, so any other local-only guidance remains unknown.

No owner action is currently required. Do not restore the whole OpenClaw
backup, reset presence, re-enroll phones, or restart services to address this
documentation incident. If a specific missing local instruction is later
identified, reconcile that instruction into the tracked skill and deploy only
the reviewed skill change; preserve runtime state and bindings.

For future attended skill updates, capture the existing destination first in an
owner-only backup, compare it with the prior tracked source, and resolve any
local changes before replacing it. Keep preflight and mutation in the same
fail-closed execution (`check || exit 1` before the copy), rather than allowing
another shell block to run after a failed check. Never assume a successful
final command means an earlier preflight passed.
