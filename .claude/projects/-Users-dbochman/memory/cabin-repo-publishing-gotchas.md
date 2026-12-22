---
name: cabin-repo-publishing-gotchas
description: "Cabin magazine repo — npm test rewrites tracked draft files, server runs from the live checkout, publish via PR to main"
metadata:
  node_type: memory
  type: project
  modified: 2026-12-16T02:42:26.639Z
---

In `~/repos/cabin` (GitHub JJJennings/cabin), `npm test` regenerates tracked files: the Vol. 1 No. 02 draft's kitchen week (`content/issues/vol-1-no-02-draft/*`, `site/vol-1-no-02-draft/*`) and `src/generated/content.json`. On 2026-12-15 a `git add -A` swept these into PR #34, and PR #35 had to revert them.

**Why:** the test suite runs the offline draft generator against the real repo.

**How to apply:**
- After running tests, stage explicit paths only, never `git add -A`. Restore anything the tests touched.
- The magazine server (`ai.openclaw.cabin-magazine`) runs from the live checkout `~/repos/cabin`, which usually has uncommitted work in progress. Do changes in a worktree, open a PR, and squash-merge it. Then update the live checkout with `git reset --keep origin/main` (first make sure the local edits don't overlap the merged files) and run `launchctl kickstart -k` on the server.
- The public site deploys from `origin/main` nightly at 03:40. To publish right away, run `launchctl kickstart gui/$(id -u)/ai.openclaw.cabin-public-deploy`.
- 9 tests already fail on main (as of 2026-12-21, commit 8d92e97; it was 6 on 2026-12-15). They are content-driven record tests (project-record, catalog-api, m1/m2 drafts). Compare against a baseline before blaming a change: `git archive HEAD` into a temp dir and run `npm test` there. `export-public.js --out` must be a folder inside the repo (dist-public is git-ignored).
- Issue pages under `site/vol-1-no-NN-draft-v2/` are single-line minified HTML, so any uncommitted live edit to a page a PR also touches makes `git reset --keep` refuse (and a 3-way merge would conflict on the one line). Instead: back up the local files, re-apply the PR's substitutions to the backups, `git checkout --` those files, `git reset --keep origin/main`, copy the backups back, and check that a word-diff against the new HEAD shows only the original local edits. Done this way for PR #36 on 2026-12-21.
- The repo's frontmatter (`scripts/lib/frontmatter.js`) reads and writes **whole numbers only**: `2.75` comes back as the string "2.75" and the writer throws on non-integer numbers. Store decimals as strings, or as integers in smaller units (grams, not fractional skeins). Write machine-managed records in the writer's own format (or patch them with `patchFrontmatter`) so an edit followed by undo restores the file byte for byte.
- The m2/m3 draft and refresh tests run `precompileContent` on fixtures with a **different project set**. Any build-time check that cross-references `content/projects` (for example a record naming a project id) breaks about 7 of those tests. Validate record shape in precompile, and check cross-references in a dedicated test against the real repo.
- The knitting Workbasket (`/knitting/`, `content/knitting/`) was merged in PR #37 and went live on 2026-12-21. Any change to the `/api/knitting` routes in serve.js needs `launchctl kickstart -k` on the magazine server.
