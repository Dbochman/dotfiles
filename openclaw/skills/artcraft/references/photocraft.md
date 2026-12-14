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
