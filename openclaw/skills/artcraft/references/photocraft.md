# PhotoCraft 0.24.6

Use the [released CLI](https://github.com/storytold/photocraft/releases/tag/v0.24.6)
on a staged copy. The December pilot exercised JPEG resizing and metadata
removal. Test other operations on a representative file before batching.

```sh
pc="$HOME/.local/share/artcraft/photocraft/0.24.6/photocraft-cli"
"$pc" info input.jpg
"$pc" commands image.imageSize
"$pc" run --help
```

For a 2400 × 1800 image, this example preserves aspect ratio. Adapt both
dimensions to the source after checking orientation. Choose an unused output
name and keep edits separate from the original.

```sh
"$pc" run input.jpg --cmd image.imageSize \
  --params '{"width":1200,"height":900,"resample":"lanczos"}' \
  --out small.jpg --quality 90 --metadata scrub
"$pc" info small.jpg
sips -g pixelWidth -g pixelHeight small.jpg
```

For flat exports, `scrub` drops EXIF, XMP and text metadata. `none` can
retain EXIF. A color profile may still be present. Verify metadata removal
before sharing. Check orientation, color and framing locally at the intended
size. Keep photo dates and credits separately when metadata is stripped.
Use full resolution copies for large print placements and check effective
ppi in DesignCraft. Do not replace an accepted illustration with a resized
file under the original hash.

## Web editions

Work from the approved source or an editable copy. Identify the subject
and the smallest useful display size. Compose for both a narrow and wide
page. Use separate crops when shrinking loses the detail. Preserve the
original and its rights, date and source record. Give the editor individual
pieces that can move with the text.

- **Photos** — Stage JPEG or WebP copies using the issue's existing paths
  and responsive conventions. Check color, orientation, real dimensions,
  privacy and stripped metadata. Keep the subject visible at both crops.
- **Drawings** — Keep vector masters private. The current Cabin server
  maps PNG, JPEG and WebP. It sends external SVG files as generic binary
  with `nosniff`. For a reviewed, self-contained local drawing, export a
  separate transparent PNG in a fresh folder. For example, use the command
  below with the CLI path from above. Flattening is expected for this copy.
- **Charts and maps** — Agree on the units, IDs and labels before export.
  Use HTML for the key and supporting table. Render changing quantities from
  the site's data. Avoid baking live status or tiny labels into a bitmap.

```sh
"$pc" run drawing.svg --out drawing.png --metadata scrub
sips -g pixelWidth -g pixelHeight -g hasAlpha drawing.png
```

Compare visually against the master. Check each file's size and the
response type in the intended preview. Provide intrinsic width and height,
the meaningful alt description or decorative intent, a caption if needed,
and a stable source ID. Never rename an unreviewed file into an approved
illustration slot or use the full page proof as site content.
