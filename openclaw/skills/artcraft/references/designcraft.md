# DesignCraft 0.22.0

Use the [released command guide](https://github.com/storytold/designcraft/blob/v0.22.0/docs/agents.md)
and [CLI source](https://github.com/storytold/designcraft/blob/v0.22.0/apps/designcraft-cli/src/main.rs).
The installed CLI can silently ignore unknown parameters. Check names with
`describe` and inspect the result.

```sh
dc="$HOME/.local/share/artcraft/designcraft/0.22.0/designcraft-cli"
"$dc" commands frame
"$dc" describe frame.create
"$dc" script --help
```

## Start a spread

In a fresh job folder, this example makes two facing Letter pages. All
measurements are in points. A left page starts on an even folio. Inspect
page bounds before placing frames on another spread.

```sh
"$dc" script - --save layout.designcraft <<'DCS'
file.new {"pages":2,"startPage":2,"width":612,"height":792,"facingPages":true}
swatch.create {"name":"Moss","color":"#384a34"}
style.paragraph.create {"name":"Title","chars":{"fontFamily":"Georgia","size":44,"fill":"Moss"},"para":{"hyphenate":false}}
frame.create {"spread":0,"rect":[46,80,566,160],"content":"text","text":"December cooking"}
text.select {"story":"$3.story","anchor":0,"focus":16}
style.paragraph.apply {"name":"Title","clearOverrides":true}
frame.create {"spread":0,"rect":[658,80,1178,180],"content":"text","text":"Method"}
DCS
```

Script steps count from zero. Use a quoted heredoc for literal references.
When generating JSON, escape literal dollar signs as `$$` in content. Text
offsets count UTF-8 bytes. For a revision, read the full story with
`story.get`, then use `story.replaceRange` on a copy. Check `completed` and
`results` for each script and inspect `failedIndex` or `error` on failure.

Set `file.place` with `embed: true` for portable artwork. A base64 payload
with a short `name` avoids storing a local source path. Feed large payloads
through stdin. Use `links.list` to verify storage and effective resolution.
New unassigned frames can carry black outlines. Set `object.stroke` to
`{"swatch":"[None]","weight":0}` on a selected background or rule.

## Check the saved document

```sh
"$dc" run --in layout.designcraft --cmd document.inspect
"$dc" run --in layout.designcraft --cmd preflight.run --cmd font.list --cmd links.list
python3 "$HOME/.openclaw/skills/artcraft/scripts/proof.py" layout.designcraft proof-01
```

Inspect story previews privately. If text is overset, the CLI can still
return success and export a truncated PDF. Expand or thread the frame and
check again. Compare renders at the same scale. Script PNG exports use 2×
while `run` defaults to 1×. For a requested PDF/X-4 proof the command
`validate-pdf FILE.pdf --standard x4` checks a subset of the standard.

## Blank worksheets

For a fresh one-page US Letter sheet, write three to six short, distinct
prompts. Keep personal answers out of the brief. In the private job folder,
choose a new directory for each proof. This example makes a sock fit sheet.

```sh
python3 -B "$HOME/.openclaw/skills/artcraft/scripts/worksheet.py" socks-01 <<'BRIEF'
{
  "section": "Knitting    /    Socks",
  "title": "A pair that fits",
  "intro": "Start with a pair you reach for often. Where does it fit just right, and what would you change?",
  "fields": ["Who is this pair for?", "Foot length and circumference, with units", "Yarn, needles and gauge", "What to change after the first fitting"],
  "note": "Save a separate copy for each pair. Keep the second sock’s notes with the first."
}
BRIEF
```

The helper builds `Worksheet.designcraft` and preflights the saved master
before exporting `Proof/Worksheet.pdf` and page PNGs. Shorten overset
prompts or adjust the layout on a copy and proof again. Keep the blank
master. On a disposable PDF copy, fill each box, save and reopen it.
Check field order, legibility and that the original is still blank.

## One page from an existing master

Check the source proof and page order first. In a fresh directory, this
exports the Winter Sampler fit sheet with its original seven fields.

```sh
master="$HOME/ArtCraft/The Cabin/December 2026/Winter Sampler/Editable/The-Cabin.designcraft"
"$dc" run --in "$master" --cmd 'file.exportPdf={"pages":[9],"path":"Fit-Notes.pdf","compressImages":true,"view":"fitPage","title":"The Cabin | Fit notes"}'
```

The sampler starts on page 1. Page 3 is the workshop sheet. For the cookie
spread, select `"pages":[6,7]` with `"spreads":true` and change the output
name and title. Verify the PDF page count and inspect the actual pages.

## Optional MCP

The Mini uses one-shot commands. For a future stdio client, check the
[versioned MCP documentation](https://github.com/storytold/designcraft/blob/v0.22.0/docs/mcp.md).
In this release, `mcp` runs headlessly without the newer `--headless`
option. Use existing job folders with `--automation-read-root` and
`--automation-write-root`. These controls cover MCP path access only.
GUI `--connect` conflicts with the root flags. Ordinary CLI jobs need
reviewed inputs and explicit output paths.
