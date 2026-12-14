#!/usr/bin/env python3
"""Check a saved DesignCraft layout and export a private reading proof."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

CLI = Path.home() / ".local/share/artcraft/designcraft/0.22.0/designcraft-cli"


def check_layout(master):
    checks = ["document.inspect", "preflight.run", "font.list", "links.list"]
    script = [{"command": name, "params": {}} for name in checks]
    result = subprocess.run(
        [CLI, "script", "-", "--in", master],
        input=json.dumps(script), capture_output=True, text=True, check=True,
    )
    doc, report, fonts, links = json.loads(result.stdout)["results"]
    overset = [story["id"] for story in doc["stories"] if story["overset"]]
    if overset:
        raise SystemExit(f"Text does not fit in stories {overset}. Reflow before export.")
    if report["issues"]:
        kinds = sorted({issue["kind"] for issue in report["issues"]})
        print("Preflight issues:", ", ".join(kinds), file=sys.stderr)
    if report["errors"]:
        raise SystemExit("Resolve preflight errors before export.")
    if any(font["matchStatus"] != "exact" for font in fonts):
        raise SystemExit("Check missing or substituted faces with font.list.")
    if any(link["status"] not in ("embedded", "ok") for link in links):
        raise SystemExit("Check changed, missing or unresolved assets with links.list.")
    return doc["pageCount"], len(doc["spreads"])


def check_pdf(path):
    with path.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise SystemExit(f"Invalid PDF header in {path.name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("new_directory", type=Path)
    parser.add_argument("--spreads", action="store_true",
                        help="Also export each native spread as one PDF page")
    args = parser.parse_args()
    master = args.master.resolve(strict=True)
    if master.suffix.lower() != ".designcraft" or not master.is_file():
        parser.error("Expected a saved .designcraft file")
    os.umask(0o077)
    pages, spreads = check_layout(master)
    if args.spreads and spreads == pages:
        parser.error("No facing spreads in this master. Export single pages or lay out facing pages first.")
    out = args.new_directory.absolute()
    out.mkdir(mode=0o700)
    pdf = out / (master.stem + ".pdf")
    subprocess.run(
        [CLI, "run", "--in", master, "--export", pdf,
         "--scale", "2", "--all-pages", out / "pages"], check=True,
    )
    check_pdf(pdf)
    renders = list((out / "pages").glob("*.png"))
    if len(renders) != pages or any(p.stat().st_size == 0 for p in renders):
        raise SystemExit("Incomplete page renders")
    if args.spreads:
        wide = out / (master.stem + "-spreads.pdf")
        options = {"path": str(wide), "spreads": True, "view": "fitPage", "compressImages": True}
        result = subprocess.run(
            [CLI, "run", "--in", master, "--cmd", "file.exportPdf=" + json.dumps(options)],
            stdout=subprocess.PIPE, text=True, check=True,
        )
        receipt = json.loads(result.stdout)
        check_pdf(wide)
        if receipt["pages"] != spreads:
            raise SystemExit("Unexpected number of spreads. Check the master and export.")
        if receipt.get("warnings"):
            print("DesignCraft reported spread export warnings. Review file.exportPdf locally.", file=sys.stderr)
        print(f"{wide} ({spreads} spreads)")
    print(f"{pdf} ({pages} pages). Inspect the PDFs and page renders before handoff.")


if __name__ == "__main__":
    try:
        main()
    except FileExistsError:
        sys.exit("Choose an unused output directory.")
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError) as exc:
        sys.exit(f"Proof failed: {exc}")
