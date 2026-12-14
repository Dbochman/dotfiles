# ArtCraft for The Cabin magazine

On December 13, 2026 the Mac mini pilot produced a two-page reading proof
of Preserved Lemons from the December cooking section. Use DesignCraft for
editable print layouts and PhotoCraft for separate JPEG copies. The live
interactive edition stays in the Cabin repository.

## Installation on the Mini

| Tool | User-local executable | Verified release ZIP SHA-256 |
| --- | --- | --- |
| [DesignCraft 0.22.0](https://github.com/storytold/designcraft/releases/tag/v0.22.0) | `~/.local/share/artcraft/designcraft/0.22.0/designcraft-cli` | `f960151bfabac87b6aa413a7ebe92722127db3c9ce2d02b2b6353627ef0e5680` |
| [PhotoCraft 0.24.6](https://github.com/storytold/photocraft/releases/tag/v0.24.6) | `~/.local/share/artcraft/photocraft/0.24.6/photocraft-cli` | `5550efeeae6c8998746de67816a5ad5d350a0ac9db20456f6da773810fbf530a` |

Both universal macOS archives matched GitHub's release digests. Both contain
arm64 binaries signed by Learning Machines LLC (`DJ6XS33FX8`). The executables
passed `codesign --verify --strict` and `spctl --assess --type install` as
notarized Developer ID releases. License and notice files sit beside the
binaries. The pilot used macOS 27.0.1 on Apple silicon.

OpenClaw uses one-shot CLI commands. The installer’s skill helpers staged
[artcraft](../skills/artcraft/SKILL.md) and [cabin-magazine](../skills/cabin-magazine/SKILL.md)
as real copies under `~/.openclaw/skills/`. Both matched the sources and
the running gateway returned `eligible: true` and `modelVisible: true`
for both in `skills.status`. The deployed helper produced the final proof.
This verifies discovery and local execution separately. An end-to-end model
turn was not run. No gateway restart, MCP registration, Launcher, desktop app,
Studio account, scheduler or service change was needed.

## Review the pilot

The private job folder is `~/ArtCraft/The Cabin/December 2026/`. It contains
the following artifacts outside the web server and Git checkouts.

- `Preserved Lemons/Preserved-Lemons.designcraft` is an editable facing spread
  with sample folios 02 and 03. The two US Letter pages use the site's
  cream, moss and rose colors, Georgia and Helvetica Neue, named paragraph
  styles, an editable caption, and an embedded 307 ppi illustration.
- `Preserved Lemons/Proof/Preserved-Lemons.pdf` is the reading copy.
  `Preserved Lemons/Proof/pages/` holds the two 2× PNG renders.
- `Rolls-1200.jpg` is a separate PhotoCraft trial. The 2400 × 1800 kitchen
  photo became a 1200 × 900 JPEG at quality 90 with EXIF and XMP absent.
  The aspect ratio and framing were preserved. The new file included an ICC
  profile. Recheck color on representative originals before a batch job.

The source was `site/vol-1-no-04-draft-v2/cooking.html#preserved-lemons`.
The accepted watercolor matched its manifest digest and exact first step.
The proof kept the ingredient list, method, storage notes and linked recipe
credit. The web controls and editorial adaptation log stay in the source.
Hashes of the original HTML, photo, illustration and manifest were unchanged.

## From the sampler to the next issue

The [magazine skill](../skills/cabin-magazine/SKILL.md) now looks for one
useful visual in each new OpenClaw draft. The [page guide](../skills/cabin-magazine/references/visuals.md)
maps Julia's requests to examples. The magazine CLI and scheduled refreshes
stay independent of ArtCraft. Extra PDF work is on request.

The `Winter Sampler/` folder in the December job contains the editable
magazine and cookie label masters. The deployed proof helper with
`--spreads` produced 12 individual pages and seven spreads from one master.
Both editions retained ten fields. Store future copies in their own month.

`~/ArtCraft/The Cabin/For Julia/` contains the one-page `Start-Here.pdf`
and four reusable blank sheets. The hat and workshop pages came from
the sampler. The garden and sock sheets use the
[worksheet helper](../skills/artcraft/scripts/worksheet.py). Test copies
preserved all 18 entries after saving and reopening in PDFKit. The originals
remain blank. The helpers reject duplicate prompts, overset text and occupied
output directories. Keep all personal PDFs and artwork outside this checkout.

## Verification and limits

The initial export exited successfully with 160 characters missing from the
storage notes. After reflow, all 33 stories reopened with their intended text
and no overflow. Five font faces matched exactly. An edit to a duplicate
changed only the title and all stories still fit. The deployed
[proof helper](../skills/artcraft/scripts/proof.py) checks saved documents
before export. Tests confirmed it rejects overflow and preserves an existing
output directory.

Both PDF pages were rendered with macOS PDFKit and visually reviewed. All
33 text blocks were found in the selectable PDF text after normalizing
whitespace and ligatures. The source link matched the HTML. Repeated exports
changed PDF dates and IDs while the reviewed page pixels matched exactly.
DesignCraft flagged RGB swatches. The proof is for reading. A commercial
print job still needs the printer's trim, bleed, output profile and PDF
standard. The pilot did not test a whole issue, GUI editing, layered photo
workflows, VectorCraft or PdfCraft.

## Maintenance

Keep the versioned CLI directories when updating. Inspect the new release,
verify its digest, signature and notarization, then stage it beside the old
version. Check the path in the skill, references and proof helper. Repeat a
saved-master round trip and an overset test before deploying changed skills.
See the [DesignCraft guide](../skills/artcraft/references/designcraft.md) and
[PhotoCraft guide](../skills/artcraft/references/photocraft.md).

To roll back this pilot, preserve the job folder. The prior magazine skill
was backed up under
`~/dotfiles/.backup/2026-12-13-184856/.openclaw/skills/cabin-magazine/`.
Before the follow-up, both skills were backed up in
`~/dotfiles/.backup/2026-12-13-190629/.openclaw/skills/`.
Compare any later edits first. Revert the ArtCraft routing in tracked
dotfiles and redeploy the intended magazine skill. Retire the matching
managed ArtCraft copy and version directories only if removal is wanted.
