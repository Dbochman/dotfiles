---
name: cabin-magazine
description: Create, revise, and troubleshoot The Cabin magazine for Julia and Dylan, including interactive web editions, monthly issues, Winter Sampler pages, printables, project and recipe catalogs, journal persistence, documentary photos and instructional illustrations. Excludes cabin device routines.
metadata: {"openclaw":{"requires":{"bins":["node","npm","git"]}}}
---

# The Cabin magazine

The backend and editorial source live at `/Users/dbochman/repos/cabin` on the
Mac mini. Read its `AGENTS.md` before **any** edit, including recipe requests
and project updates. Read `README.md`, `docs/MAGAZINE_STYLE_GUIDE.md` and relevant
source before a generation or backend change. Keep this skill in
`~/dotfiles/openclaw/skills/cabin-magazine`; the installed copy belongs under
`~/.openclaw/skills/cabin-magazine`.

## Establish which issue and workflow

For an explicitly requested routine editorial edit, commit only that work and
push it to the verified private `origin/main` unless asked to keep it local.
Follow the [Git checks](references/data-and-editing.md#git-checks) before
writing, including before a tool that commits automatically. Advice, scheduled
checks and files found on disk do not authorize new edits or pushes.

Check the requested issue against the checkout before editing.
The live server is `ai.openclaw.cabin-magazine` on port 8555. Its root URL is
historical Volume One. Use the explicit issue URL, for example
`/vol-1-no-04-draft-v2/` for December 2026. Check `/archive/` before editing a
past issue. Do not choose an issue solely from a CLI default or the root page.

There are two distinct authoring paths:

- **Existing multi-page `-v2` issue:** Julia's authored pages live directly in
  `site/<issue>/`, with issue CSS, photos, and illustrations. Edit those pages
  for a requested revision. Preserve page/issue IDs, checkbox IDs,
  `data-observation` keys, capture forms, and shared scripts. Source catalog
  changes belong in `content/` too; compiling a catalog does not rewrite these
  authored pages. Preserve the layout and editorial choices already there.
- **New schema-driven issue:** `npm run issue -- new --issue=vol-1-no-NN-draft
  --date=YYYY-MM-DD` generates `content/issues/<issue>/` sections and a
  single-page `site/<issue>/index.html`. Substitute the requested date and an
  unused two-digit issue number. The CLI only accepts `vol-N-no-NN-draft`;
  it cannot generate or approve a `-v2` shell. `npm run build` is not a
  replacement for monthly generation. `--offline` is a deterministic fixture,
  not a finished editorial issue; never silently fall back to it after a model
  failure. `--force` replaces existing generated work—use only when the user
  requested regeneration and existing edits have been preserved.

Read [data and editing](references/data-and-editing.md) for backend state,
catalog APIs, persistence, and refresh boundaries. Read
[illustrations](references/illustrations.md) when adding or changing artwork.

## Plan the web edition

For new issues, redesigns and interactive features, follow the
[web edition guide](references/web-edition.md). Before layout, identify what
Julia can notice, compare, do and return to. Give the issue a mix of quiet
reading and useful actions. Check the previous month's private plan for
explicit feedback. Reuse proven patterns with fresh material.

Read `docs/EDITION-COMPONENTS.md` in the Cabin checkout. Try the local
`/design-system/` gallery. Use the site's shared `edition.css` and
`edition.js` for photo stories, diagrams, guided steps, checklist totals
and illustrated indexes. Preserve the ordinary HTML and its state owners.

For web revisions inventory the existing issue before editing with
`scripts/web_review.py`. Use its private plan for substantial changes.
For new issues, inventory the first working shell. Keep expressive art
separate from selectable text and the site's working controls. Every
interactive feature needs a useful fallback and a clear owner for any state.

Once the stories are selected, read [visuals and printables](references/visuals.md).
Choose one place where the reader can see a change, compare options or use a
page while doing the work. An existing dated photo strip or instructional
figure can do this job. Use this month's evidence. Skip a weak idea.

- For a new authored `-v2` issue, build the feature into the relevant page.
  Keep the copy accessible and the journal, recipe and project controls usable.
- For a schema draft, use supported content and illustration slots. When the
  request includes site development, build reusable behavior in the renderer
  or shared assets. Keep generated HTML reproducible.
- For local photo derivatives, “like the Winter Sampler”, a worksheet, labels,
  a spread or a reading copy, use the [ArtCraft skill](../artcraft/SKILL.md)
  with the visual guide. Make requested pieces directly. Keep other PDF
  extras optional.

Keep previews, refreshes and narrow edits focused on the request. This visual
review adds no model calls. Respect offline and illustration settings.

## Start a new month's multi-page issue

A new `-v2` issue continues the previous month's issue; it is not a fresh
design. Before calling it done, check it against "A new month's multi-page
issue" in `docs/MAGAZINE_STYLE_GUIDE.md`. Dylan asked for these on November 27,
2026, after December launched without them:

- **Unfinished tasks.** List the previous issue's checkboxes with their saved
  state (`GET /api/state?issue=<id>&page=<page>` on the live server) and carry
  every unticked task into the new month page under "Carried forward from
  <month>", with its `data-project-id`; put deadline tasks on the calendar. A
  task leaves only when done or dropped by Dylan or Julia.
- **Varied photos.** A different header photo on every page, mostly taken since
  the last issue. Never one photo repeated as every page's header.
- **Progress photos.** Where the record (`content/journal/photos/`) or the photo
  catalog has the same project on different dates, show a dated strip, oldest
  first (for example the brush behind the shed, October to November).
- **The calendar.** Look ahead keeps "Two months at a glance" for the issue month
  and the next one, with the category legend. Cabin work dates are provisional.
- **Drawings.** When enabled, one to five instructional watercolors placed in their steps.
  Write `site/<issue>/illustration-briefs.json`, then run
  `node scripts/generate-v2-illustrations.js --issue=<issue>`.
- **Record links.** Every project card carries `data-project-id`, and each such
  page loads `../assets/record.css` and `../assets/project-updates.js`.

## Produce a useful issue

Ground copy in current catalog records, dated journal evidence, and the
requested season. Follow the style guide: specific observations, finite useful
steps, and room for enjoyment; distinguish observed, confirmed, proposed, and
unknown. A checked box or photo alone does not mark an entire project complete.
Quote journal words only when explicitly marked quoteable.

Check Julia's latest recipe and project preferences in source records. For
example, lentil shepherd's pie is Julia's primary recipe; lamb shepherd's pie
is Dylan's companion, not its replacement. Honor recipe `pair` metadata and
editorial body notes. The generic weekly selector currently rotates by season
and sorted IDs; it does not enforce that pairing preference. Review its output
before presenting it as satisfying the request. Use the current vegetarian
peanut soup and matching illustration when editing November; do not restore
its superseded chicken-stock illustration.

Use actual documentary photographs from the curated catalog for places and
observations. Generated illustrations teach a specific step; they are not
photographic evidence. Review the illustration manifest and the rendered page,
not just a successful image-generation response.

## Verify and hand off

- Compare saved controls and assets against the starting inventory. Exercise
  the reader's action in a browser, including after dynamic content loads.
  Record what to keep or change next month and distinguish tests from proposals.
- Confirm the intended issue URL, selected content, image placement, image URLs,
  and absence of stale recipe artwork. Check all affected pages, not only the cover.
- For interactive changes, test typing, immediate reload/navigation, save failures,
  successful submission, and readback in another browser context. Use an isolated
  runtime for synthetic notes; do not insert them into the household journal.
- Run `npm test`, `npm run precompile` and builds in a disposable checkout with
  the intended edits. They rebuild tracked files. Compare failures with the base.
- Read-only live checks: `curl -fsS http://127.0.0.1:8555/api/health` and the exact
  issue page. Static assets are read from disk; backend module changes require a
  deliberate reload of the existing service after testing. Do not start a second
  production server or stop someone else's tmux agent.
- Verify the exact commit on private `origin/main`. Report the short ID or
  what remains local and why. Code, bulk imports, merges, issue approval,
  publication, deployment and changes in other repositories need separate
  direction. Never infer approval to publish from an editorial request.

Report what changed, the exact preview URL, saved-state/illustration verification,
and any remaining failures. For a new issue, point out the visual and what it
helps Julia do. If useful, give one sentence she can use to request a matching
extra. Link any local pieces already made. Keep private runtime databases,
spool files, photo catalog projections and credentials out of Git.
