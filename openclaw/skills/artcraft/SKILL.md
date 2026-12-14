---
name: artcraft
description: Prepare local artwork, web images and photos with PhotoCraft or build and proof editable DesignCraft pages. Use for The Cabin interactive web artwork, Winter Sampler, dated photo stories, recipe cards, gift labels, fillable worksheets and PDF editions.
---

# ArtCraft on the Mac mini

Use the pinned command line tools directly. They run without a desktop
session or a persistent listener. Check the relevant version before work.

```sh
dc="$HOME/.local/share/artcraft/designcraft/0.22.0/designcraft-cli"
pc="$HOME/.local/share/artcraft/photocraft/0.24.6/photocraft-cli"
"$dc" --version
"$pc" --version
```

- For editable pages, spreads and PDFs, read [DesignCraft](references/designcraft.md).
- For image copies and web derivatives, read [PhotoCraft](references/photocraft.md).
- VectorCraft and PdfCraft were outside this pilot. Check availability before
  promising either. ArtCraft Studio uses online services. A local job gives
  no permission to upload files or run paid generation.

## The Cabin

Use [cabin-magazine](../cabin-magazine/SKILL.md) to identify the issue and
editorial sources. Keep a private job folder outside the live site. Use
selected copies, preserve the interactive pages and leave the catalog,
approved illustrations and manifests intact. Check each illustration against
its exact source step and hash. Keep captions editable and distinguish
illustrations from documentary photos.

For a website, start with the [web edition plan](../cabin-magazine/references/web-edition.md)
and [web export guide](references/photocraft.md#web-editions). Deliver individual
assets sized for their role. Keep typography, labels, navigation, quantities
and controls in the site. Hand back source IDs, web paths, dimensions, alt
intent and the conditions that would make the artwork stale.
For The Cabin, match each piece to `docs/EDITION-COMPONENTS.md` in the
magazine checkout. Use the site's existing pattern and ID. For a shared
edition check that the local export includes and sanitizes the chosen format.

The December 2026 Preserved Lemons master under
`~/ArtCraft/The Cabin/December 2026/Preserved Lemons/` demonstrates a facing
spread with named paragraph styles, embedded art and a source link. Work on
a copy if using it as a template. Confirm the new text, art, credit, issue
and folios before exporting.

For “like the Winter Sampler”, consult the [page guide](../cabin-magazine/references/visuals.md).
Use the named example to pick a layout. Check the requested issue's own
facts before adapting a copy. For just one existing page, export only the
requested folio. For a new blank sheet, use the [worksheet recipe](references/designcraft.md#blank-worksheets).
Explain that entries are saved in the reader's PDF copy and remain separate
from the household journal.

## Reading proofs

For a trusted saved layout, use a fresh destination in the job folder.

```sh
python3 "$HOME/.openclaw/skills/artcraft/scripts/proof.py" layout.designcraft proof-01
```

For a facing-page master, add `--spreads` to keep the single pages for a
phone and also produce `layout-spreads.pdf` for side-by-side reading.

The helper checks the reopened layout for overset stories, preflight errors,
font substitution and unresolved links, then writes a reading PDF and 2×
page PNGs. Follow up on reported warnings with `preflight.run`. Inspect the
exported PDF itself and compare the copy, quantities, crops and captions
with the source. For printer output, use the printer's trim, bleed, profile
and PDF standard. RGB reading proofs have no press certification.
