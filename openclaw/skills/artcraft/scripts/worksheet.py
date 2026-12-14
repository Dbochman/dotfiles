#!/usr/bin/env python3
"""Create a blank, fillable Cabin worksheet from a local JSON brief on stdin."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from proof import CLI


def worksheet(brief):
    labels = brief["fields"]
    if not isinstance(labels, list) or not 3 <= len(labels) <= 6:
        raise ValueError("Choose three to six worksheet fields.")
    copy = [brief[key] for key in ("section", "title", "intro", "note")]
    if not all(isinstance(s, str) and s.strip() for s in copy + labels):
        raise ValueError("Headings, notes and field labels need nonempty text.")
    if len({s.strip().casefold() for s in labels}) != len(labels):
        raise ValueError("Give each field a distinct label.")

    steps = []

    def add(command, **params):
        steps.append({"command": command, "params": params})
        return f"${len(steps) - 1}"

    def frame(x, y, width, height, color=None):
        ref = add("frame.create", rect=[x, y, x + width, y + height], content="unassigned")
        ids = [ref + ".id"]
        add("object.stroke", ids=ids, swatch="[None]", weight=0)
        if color:
            add("object.fill", ids=ids, swatch=color)
            add("object.lock", ids=ids)
        return ids

    def text(style, x, y, width, height, value):
        # Script references use dollars and UTF-8 byte offsets in the decoded text.
        ref = add("frame.create", rect=[x, y, x + width, y + height],
                  content="text", text=value.replace("$", "$$"))
        add("text.select", story=ref + ".story", anchor=0, focus=len(value.encode()))
        add("style.paragraph.apply", name=style, clearOverrides=True)

    add("file.new", width=612, height=792, facingPages=False, margins=44)
    for name, color in {"Pine": "#243c30", "Rose": "#994c4d", "Ink": "#30352e",
                        "Rule": "#c9c2b5", "Paper": "#f5f1e8"}.items():
        add("swatch.create", name=name, color=color)
    for name, size, leading, face, ink in [
        ("Masthead", 20, 24, "Bold", "Pine"), ("Section", 9, 12, "Bold", "Rose"),
        ("Title", 35, 40, "Regular", "Pine"), ("Intro", 14, 19, "Regular", "Ink"),
        ("Number", 14, 17, "Italic", "Rose"), ("Prompt", 14, 18, "Bold", "Pine"),
        ("Note", 11, 15, "Italic", "Ink"),
    ]:
        add("style.paragraph.create", name=name, para={"hyphenate": False},
            chars={"fontFamily": "Helvetica Neue" if name == "Section" else "Georgia",
                   "fontStyle": face, "size": size, "fill": ink,
                   "tracking": 130 if name == "Section" else 0,
                   "leading": {"kind": "points", "value": leading}})

    frame(0, 0, 612, 8, "Pine")
    text("Masthead", 44, 36, 150, 30, "The Cabin")
    text("Section", 224, 43, 344, 20, brief["section"].upper())
    frame(44, 72, 524, 0.8, "Rule")
    text("Title", 43, 95, 525, 46, brief["title"])
    text("Intro", 44, 154, 515, 63, brief["intro"])
    stride = 488 // len(labels)
    for index, label in enumerate(labels):
        y = 229 + index * stride
        text("Number", 44, y, 31, 22, f"{index + 1:02}")
        text("Prompt", 80, y, 488, 22, label)
        ids = frame(80, y + 25, 488, stride - 44)
        add("form.set", ids=ids, name=f"Answer {index+1}", kind="textField",
            fontSize=12, multiline=True)
        frame(80, y + stride - 18, 488, 0.8, "Rule")
    frame(44, 722, 524, 47, "Paper")
    text("Note", 55, 731, 501, 34, brief["note"])
    return steps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory", type=Path)
    args = parser.parse_args()
    steps = worksheet(json.load(sys.stdin))
    os.umask(0o077)
    out = args.new_directory.absolute()
    out.mkdir(mode=0o700)
    master = out / "Worksheet.designcraft"
    subprocess.run([CLI, "script", "-", "--save", master], input=json.dumps(steps),
                   text=True, check=True, stdout=subprocess.DEVNULL)
    subprocess.run([sys.executable, Path(__file__).with_name("proof.py"), master, out / "Proof"],
                   check=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, subprocess.CalledProcessError, ValueError, KeyError, TypeError) as exc:
        sys.exit(f"Worksheet failed: {exc}")
