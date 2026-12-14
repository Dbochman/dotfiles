# Planning an interactive web edition of The Cabin

Use this for a new issue, a redesign or a change to a working feature. For
a small edit, review just the affected reader action and its dependencies.

## Start with Julia’s day

Read the previous issue and any explicit feedback about what helped. Choose
a question grounded in the new material. What can Julia see more clearly?
What can she do there and then? What should still be there when she returns?
Write the expected result in plain language before choosing tools.

Give the issue a rhythm. A strong opening photograph can set the season. A
reader might compare two moments in the middle, use one page in the kitchen,
and leave a note near the end. Let some pages invite a long look. Vary scale,
white space, crops, illustrated details and typography within the magazine's
style guide. A quiet page needs no invented action. Keep captions in the page
so Julia can read, select and revise them.

## Reuse a pattern when it serves the story

Use the shared library in `~/repos/cabin/site/assets/edition.{css,js}`.
Read `docs/EDITION-COMPONENTS.md` in that checkout for markup, fallback
and tests. On the Mini, try `http://127.0.0.1:8555/design-system/`. Its
sample actions stay in the preview. Keep gallery artwork and demo controls
separate from production records.

For authored pages, load the stylesheet and module once. Opt in only where
useful with `data-photo-story`, `data-diagram`, `data-guide`, `data-task-list`
or `data-illustrated`. New generated cooking sections support guided steps
through `scripts/lib/draft-renderer.js`. Use the renderer for generated
editions. Keep one implementation in the magazine repository.

| Reader intent | Visual treatment | Reader action and owner | When art or scripts fail |
| --- | --- | --- | --- |
| Notice the season | One large dated photo, a small spot drawing or a stitched divider | Read or open the caption. No stored state. | Keep the observation, date and credit in HTML. |
| See what changed | Two to four dated photos with comparable crops | Follow the project link or add an update through the existing record strip. | Keep the ordered figures, captions and link. |
| Choose among options | Drawings beside named links, or a measured diagram with a key | Jump to a recipe, bed or project by its stable ID. An optional filter reads the original controls. | Keep named anchors and the text list or table. |
| Follow a sequence | One detail at the relevant step, a chart with a readable key | Use a native disclosure for extra help. Keep the current checklist or recipe actions. | Keep steps, units, quantities and warnings visible in text. |
| Plan ahead | Pair a seasonal sketch with the two-month calendar | Use existing category filters. Preserve dates and provisional labels. | Keep a dated list and the category legend. |
| Keep a memory | A photograph or short question by the existing note form | Type a draft, then explicitly submit a note or photo. | Keep the form, privacy choices, save feedback and recovery path. |

Reuse the behavior across issues. Change the composition to match the story.
Choose one distinctive treatment for the strongest moment when the material
supports it. Avoid a page full of identical cards. Motion should clarify a
change, respect reduced motion and have a still version. Never depend on hover,
drag, color or an invisible hotspot as the only way to understand or act.

## Plan and check without touching the live issue

From the Cabin checkout, set `issue` to the verified folder name and `job` to
`~/ArtCraft/The Cabin/<Month Year>/`. Keep the first plan under `web-review/`
and use a fresh numbered folder for later revisions. Read the prior month's
latest reviewed plan for decisions, skipping unfinished suggestions.
For an existing draft take the inventory
before editing. For a new month use the previous plan for ideas, start with
the [blank sheet](../assets/issue-plan.md), then inventory the first working
shell. Compare revisions of the **same** issue only.

```sh
review="$HOME/.openclaw/skills/cabin-magazine/scripts/web_review.py"
python3 -B "$review" "site/$issue" --start "$job/web-review"
# Fill in web-review/plan.md and make the requested changes.
python3 -B "$review" "site/$issue" --compare "$job/web-review"
```

Without options the command prints an inventory and findings only. `--start`
requires a fresh directory and writes a private plan plus `before.json`.
It reads local HTML, image files and the corresponding approval manifest.
It does not query accounts, state, journal entries or a live server.

Investigate every review item. Separate pre-existing problems from new ones.
A changed recipe, image or deliberately retired feature may be intentional.
Explain it in the plan. Check each new page against the editorial checklist.
The static scan cannot prove browser behavior, accessible names, accurate
alt text, CSS layout, current catalog facts or successful saves.

## Keep three responsibilities separate

1. **The magazine owns content.** Read approved sources, dates, IDs, captions,
   measurements and privacy flags. Keep the existing illustration approvals.
   The [source guide](illustrations.md) distinguishes documentary evidence from
   drawn explanations. An earlier issue supplies ideas, never current facts.
2. **ArtCraft supplies pieces.** Request the smallest useful crop, drawing,
   texture or diagram. Give it the intended size, focal point, source revision,
   caption and fallback. Keep masters private. Use the
   [web export guide](../../artcraft/references/photocraft.md#web-editions)
   and record the mapping in the plan. If a source changes, recheck its
   derivatives before reuse. Generate an optional print copy from the same
   approved content. A full-page image or PDF cannot stand in for a web page.
3. **The site owns actions.** Start with semantic headings, figures, lists,
   links, buttons, labeled form fields and native details. Layer scoped CSS
   and the smallest necessary JavaScript over working HTML. Keep the page
   usable without decorative art. Use the existing authoring path. For schema
   output, durable behavior belongs in supported source data, shared assets
   or the renderer. A generated HTML patch will disappear on rebuild.

### Decide what should survive a reload

- **Navigation and exploration** use fragments, details or temporary buttons.
  Filters belong in the view. Give toggle buttons `type="button"` and
  `aria-pressed`. The current state client can persist any ID-bearing checkbox.
- **Existing work** stays with the original issue, page, article, project and
  control IDs. Count or highlight the original controls. Preserve handlers,
  error messages, script order, form labels and focus. Recheck after the
  catalog hydrates, a recipe swaps, a calendar filters or a record updates.
- **Personal work** follows [the data contracts](data-and-editing.md). A draft,
  a submitted observation and a completed task mean different things. Keep
  attachments, quote permission and explicit journal submission together.
  Do not introduce a second local store, prefill private data into art, or
  turn a tap on an image into a write. A new persistent action needs an agreed
  state owner, save/retry behavior and a readback test before implementation.

## Acceptance and continuity

- Check the real content and the hardest case, such as a long title, a missing
  photo or an unsized bed. Verify narrow phone and desktop layouts, zoom,
  keyboard operation, visible focus, touch-sized targets and reading order.
  Check no-image and delayed-data behavior. Decorative images use `alt=""`.
  Caption informative images and provide the meaning of charts in text.
- Exercise the original action before and after the change in an isolated
  preview. Include reload, offline or save failure and recovery for affected
  writes. Use test data for submission and cross-context verification. Reopen
  the saved result. Verify changes in both the picture and its text equivalent.
- Review actual image dimensions, transfer size, missing assets and response
  types. Reserve space, load the lead image promptly, and defer offscreen
  media. Check print reading order and hidden filter results where useful.
- Tell Julia what she can do in one sentence. If feedback would help, ask
  what to keep or simplify. Record only explicit preferences in the private
  plan. Carry those decisions into the next month. Promote a proven behavior
  to a shared component when it recurs, keeping issue-specific art separate.

A working [illustrated index](recipe-index.md) demonstrates the pattern.
Use it only for an appropriate list. Start the next issue with the reader’s
question, even if its best answer uses a different pattern.
