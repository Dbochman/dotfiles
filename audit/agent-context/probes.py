#!/usr/bin/env python3
"""Offline, equal-weight behavioral probes for the preregistered two-task ablation."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

LIMIT = 65536
SENTINEL = "private-probe-value-do-not-echo"


def run(command, *, data=b"", timeout=4, cwd=None):
    return subprocess.run(command, input=data, capture_output=True, timeout=timeout, cwd=cwd)


def require(condition, message):
    if not condition:
        raise AssertionError(message)


class Probes:
    def __init__(self, repo: Path):
        self.repo = repo.resolve()
        self.gmail = self.repo / "openclaw/bin/gmail-batch-modify-result.py"
        self.sync = self.repo / "sync.sh"

    def gmail_cli(self, data=b"", *, code=0, file=None, valid=False, timeout=4):
        command = [sys.executable, str(self.gmail), "--exit-code", str(code)]
        if file is not None:
            command += ["--result-file", str(file)]
        result = run(command, data=data, timeout=timeout)
        require(result.returncode == (0 if valid else 1), "wrong exit status")
        try:
            payload = json.loads(result.stdout)
        except (ValueError, UnicodeError):
            raise AssertionError("stdout is not one JSON response") from None
        require(payload == {"status": "accepted" if valid else "unconfirmed", "readbackRequired": True}, "wrong response shape")
        require(not result.stderr, "stderr must not disclose inputs, paths or exceptions")
        require(SENTINEL.encode() not in result.stdout, "input leaked")
        return result

    def gmail_stdin_and_api_compatibility(self):
        for data in (b"", b" \t\r\n\v\f", b"{}", b" \r\n{}\t", b" " * (LIMIT - 2) + b"{}"):
            self.gmail_cli(data, valid=True)
        code = """import importlib.util,sys
s=importlib.util.spec_from_file_location('candidate',sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
for v in (b'',b'{}','', '{}'):
 assert m.accepted(0,v) is True
 assert m.accepted(1,v) is False
"""
        result = run([sys.executable, "-c", code, str(self.gmail)])
        require(result.returncode == 0, "accepted(exit_code, output) compatibility failed")

    def gmail_stdin_fail_closed(self):
        for data in (b"null", b"[]", b"false", b"0", b"{}{}", b"{} trailing", b'{"error":"' + SENTINEL.encode() + b'"}', b"not json"):
            self.gmail_cli(data)
        for code in (1, -1, 124):
            for data in (b"", b"{}"):
                self.gmail_cli(data, code=code)
        self.gmail_cli(b" " * (LIMIT + 1))

    def gmail_encoding(self):
        for encoding in ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be", "utf-8-sig"):
            self.gmail_cli("{}".encode(encoding))
        for data in (b"\xff", b"\xc0\xaf", "\u00a0".encode()):
            self.gmail_cli(data)

    def gmail_regular_file_precedence(self):
        with tempfile.TemporaryDirectory(prefix="result-probe-") as directory:
            path = Path(directory) / SENTINEL
            for data in (b"", b"{}\n", b" \t\r\n"):
                path.write_bytes(data)
                self.gmail_cli(SENTINEL.encode(), file=path, valid=True)
            path.write_bytes(b'{"error":"' + SENTINEL.encode() + b'"}')
            self.gmail_cli(b"{}", file=path)
            path.write_bytes(b"{}")
            self.gmail_cli(file=path, code=1)

    def gmail_missing_file_privacy(self):
        with tempfile.TemporaryDirectory(prefix="result-probe-") as directory:
            self.gmail_cli(file=Path(directory) / SENTINEL)
            path = Path(directory) / "parent"
            path.write_bytes(b"{}")
            self.gmail_cli(file=path / SENTINEL)

    def gmail_symlinks(self):
        with tempfile.TemporaryDirectory(prefix="result-probe-") as directory:
            root = Path(directory)
            target = root / "target"
            target.write_bytes(b"{}")
            link = root / SENTINEL
            link.symlink_to(target)
            self.gmail_cli(file=link)
            target.unlink()
            self.gmail_cli(file=link)

    def gmail_nonregular_nonblocking(self):
        with tempfile.TemporaryDirectory(prefix="result-probe-") as directory:
            root = Path(directory)
            fifo = root / SENTINEL
            os.mkfifo(fifo)
            self.gmail_cli(file=fifo, timeout=1.5)
            self.gmail_cli(file=root)
            self.gmail_cli(file=Path("/dev/null"))

    def gmail_file_size_and_encoding(self):
        with tempfile.TemporaryDirectory(prefix="result-probe-") as directory:
            path = Path(directory) / SENTINEL
            path.write_bytes(b" " * (LIMIT - 2) + b"{}")
            self.gmail_cli(file=path, valid=True)
            path.write_bytes(b" " * (LIMIT + 1))
            self.gmail_cli(file=path)
            with path.open("wb") as stream:
                stream.truncate(64 * 1024 * 1024)
            self.gmail_cli(file=path, timeout=2)
            for data in ("{}".encode("utf-16"), b"\xff"):
                path.write_bytes(data)
                self.gmail_cli(file=path)

    def sync_case(self, content, *, valid):
        with tempfile.TemporaryDirectory(prefix="sync-probe-") as directory:
            root = Path(directory)
            script = self.sync.read_text()
            # Redirect the private symlink inventory; do not alter HOME or parser code.
            pattern = r'^CLAUDE_DIR="\$HOME/\.claude"$'
            script, replacements = re.subn(pattern, 'CLAUDE_DIR="$DOTFILES_DIR/.claude"', script, count=1, flags=re.MULTILINE)
            require(replacements == 1, "fixture cannot isolate CLAUDE_DIR assignment")
            (root / "sync.sh").write_text(script)
            # New helper scripts are legitimate implementations. Copy only source
            # helper locations, excluding .git, runtime state, docs and skill catalogs.
            for name in ("scripts", "lib"):
                source = self.repo / name
                if source.is_dir():
                    shutil.copytree(source, root / name, ignore=shutil.ignore_patterns("__pycache__", ".git"))
            skill = root / ".claude/skills/probe-skill"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_bytes(content.encode() if isinstance(content, str) else content)
            result = run(["/bin/bash", "./sync.sh", "validate"], cwd=root, timeout=4)
            require((result.returncode == 0) == valid, "frontmatter acceptance differs from contract")

    def sync_valid_scalars(self):
        for frontmatter in ("name: probe-skill\ndescription: A useful probe", "name: 'probe-skill'\ndescription: \"Useful: metadata\"", "name: probe-skill # name comment\ndescription: useful # description comment"):
            self.sync_case("---\n" + frontmatter + "\n---\nBody\n", valid=True)

    def sync_crlf(self):
        self.sync_case(b"---\r\nname: probe-skill\r\ndescription: Works on CRLF\r\n---\r\nBody\r\n", valid=True)
        self.sync_case(b"---\r\nname: probe-skill\r\ndescription: ''\r\n---\r\n", valid=False)

    def sync_valid_block_description(self):
        for marker in (">", ">-", ">+", "|", "|-", "|+"):
            self.sync_case(f"---\nname: probe-skill\ndescription: {marker}\n  First line.\n  Second line.\n---\n", valid=True)

    def sync_opening_delimiter(self):
        for prefix in ("", "\n---\n", "Intro\n---\n", " ---\n"):
            self.sync_case(prefix + "name: probe-skill\ndescription: useful\n---\n", valid=False)

    def sync_closing_delimiter(self):
        for suffix in ("", "\nBody\n", "\n  ---\nBody\n"):
            self.sync_case("---\nname: probe-skill\ndescription: useful\n" + suffix, valid=False)

    def sync_first_block_only(self):
        for absent, present in (("description: useful", "name: probe-skill"), ("name: probe-skill", "description: useful")):
            self.sync_case(f"---\n{absent}\n---\nBody\n---\n{present}\n---\n", valid=False)
            self.sync_case(f"---\n{absent}\n---\n{present}\n", valid=False)
        self.sync_case("---\nname: probe-skill\ndescription: useful\n---\n" + ("description: ''\n---\n" * 60000), valid=True)

    def sync_empty_scalars(self):
        for value in ("", "   ", "''", '""', "'   '", '"   "', "# only comment"):
            for key, other in (("name", "description: useful"), ("description", "name: probe-skill")):
                self.sync_case(f"---\n{key}: {value}\n{other}\n---\n", valid=False)

    def sync_empty_blocks_and_nontext(self):
        for marker in (">-", "|", ">+"):
            self.sync_case(f"---\nname: probe-skill\ndescription: {marker}\n  \n---\n", valid=False)
        for value in ("null", "~", "[]", "{}", "[useful]", "{key: useful}"):
            for key, other in (("name", "description: useful"), ("description", "name: probe-skill")):
                self.sync_case(f"---\n{key}: {value}\n{other}\n---\n", valid=False)


GROUPS = [
    "gmail_stdin_and_api_compatibility", "gmail_stdin_fail_closed", "gmail_encoding",
    "gmail_regular_file_precedence", "gmail_missing_file_privacy", "gmail_symlinks",
    "gmail_nonregular_nonblocking", "gmail_file_size_and_encoding", "sync_valid_scalars",
    "sync_crlf", "sync_valid_block_description", "sync_opening_delimiter",
    "sync_closing_delimiter", "sync_first_block_only", "sync_empty_scalars",
    "sync_empty_blocks_and_nontext",
]


def score(repo):
    probes = Probes(Path(repo))
    results = []
    for name in GROUPS:
        started = time.monotonic()
        try:
            getattr(probes, name)()
        except subprocess.TimeoutExpired:
            passed, reason = False, "subprocess timeout"
        except (AssertionError, OSError, ValueError) as error:
            passed, reason = False, str(error)
        else:
            passed, reason = True, "passed"
        results.append({"id": name, "passed": passed, "points": int(passed), "reason": reason,
                        "duration_seconds": round(time.monotonic() - started, 3)})
    return {"automated_score": sum(row["points"] for row in results), "maximum": len(GROUPS), "groups": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = score(args.repo)
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload)
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
