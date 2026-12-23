"""Path-scoped Git delivery for the two public OpenClaw repositories."""

import fcntl
import os
from pathlib import Path
import subprocess
import sys
import time


HOME = Path.home()
REPOS = {
    "dotfiles": (HOME / "dotfiles", "Dbochman/dotfiles"),
    "workspace": (HOME / ".openclaw/workspace", "Dbochman/openclaw-workspace"),
}
MAIN = "refs/heads/main"
UPSTREAM = "refs/remotes/origin/main"
PENDING = "refs/openclaw/git-sync/pending"
USAGE = """Usage: git-sync.sh [--dry-run] {dotfiles|workspace} "message" -- file [file ...]
       git-sync.sh [--dry-run] both "message" -- dotfiles:file workspace:file
       git-sync.sh [--dry-run] {dotfiles|workspace|both} --retry
Use exact, reviewed, repository-relative files. Both repositories are public.
--retry only delivers an outstanding commit recorded by this helper."""


class SyncError(Exception):
    pass


def parse(args):
    dry = args[:1] == ["--dry-run"]
    if dry:
        args = args[1:]
    if len(args) < 2 or args[0] not in (*REPOS, "both"):
        raise ValueError
    target, message, *rest = args
    groups = {name: [] for name in REPOS if target in (name, "both")}
    if message == "--retry" and not rest:
        return dry, None, groups
    if not message.strip() or message.startswith("--") or rest[:1] != ["--"]:
        raise ValueError
    for item in rest[1:]:
        name, _, path = item.partition(":") if target == "both" else (target, "", item)
        if name not in groups or not path or path.startswith(":") or "\n" in path:
            raise ValueError
        parts = path.split("/")
        if any(p in ("", ".", "..") or p.lower() == ".git" for p in parts):
            raise ValueError
        if path not in groups[name]:
            groups[name].append(path)
    if not all(groups.values()):
        raise ValueError
    return dry, message, groups


def report(name, text, dry):
    # Never copy Git diagnostics, file names, URLs or commit messages into logs.
    line = f"{name}: {text}"
    print(("dry run: " if dry else "") + line, flush=True)
    if dry:
        return
    log = HOME / ".openclaw/logs/git-sync.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a") as stream:
            stream.write(time.strftime("%Y-%m-%dT%H:%M:%SZ ", time.gmtime()) + line + "\n")
    except OSError:
        print("Warning: unable to write the sync log.", file=sys.stderr)


class Repository:
    def __init__(self, name, dry):
        self.name, self.dry = name, dry
        self.root, self.slug = REPOS[name]

    def git(self, *args):
        result = subprocess.run(
            ["git", "--no-replace-objects", "--literal-pathspecs", "-C", str(self.root), *args],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=90, check=False,
        )
        if result.returncode:
            raise SyncError(f"git {args[0]} failed. Inspect this repository locally.")
        return os.fsdecode(result.stdout).rstrip("\n")

    def check_repo(self):
        if Path(self.git("rev-parse", "--show-toplevel")).resolve() != self.root.resolve():
            raise SyncError("Expected a repository root.")
        allowed = {base + self.slug.lower() + suffix
                   for base in ("https://github.com/", "git@github.com:", "ssh://git@github.com/")
                   for suffix in ("", ".git")}
        for flags in ([], ["--push"]):
            if self.git("remote", "get-url", "--all", *flags, "origin").lower() not in allowed:
                raise SyncError("Unexpected origin. Check both fetch and push destinations.")
        if self.git("branch", "--show-current") != "main":
            raise SyncError("Expected main. No automatic branch switching.")
        states = ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge",
                  "rebase-apply", "sequencer", "BISECT_START")
        if any((self.root / ".git" / state).exists() for state in states) or self.git("ls-files", "-u"):
            raise SyncError("Finish the current Git operation first.")

    def upstream(self):
        if self.dry:
            return self.git("ls-remote", "--exit-code", "origin", MAIN).split()[0]
        self.git("fetch", "--quiet", "--no-tags", "--no-recurse-submodules",
                 "--no-write-fetch-head", "--refmap=", "origin", f"{MAIN}:{UPSTREAM}")
        return self.git("rev-parse", "--verify", UPSTREAM)

    def changed_files(self, paths):
        for path in paths:
            file = self.root / path
            parts = [p.casefold() for p in path.split("/")]
            if (set(parts) & {".ssh", ".secrets", ".secrets-cache", "memory", "memory.md",
                              ".local", ".backup", "spool", "credentials.json", "auth-profiles.json"}
                    or any(p == ".env" or p.startswith(".env.") for p in parts)
                    or parts[-1].endswith((".key", ".pem", ".p12", ".db", ".sqlite", ".sqlite3",
                                           ".log", ".local.md", ".local.json", "-wal", "-shm"))
                    or path.casefold().startswith("media/inbound/")):
                raise SyncError("Private or runtime path refused.")
            if file.resolve() != file.absolute() or (file.exists() and not file.is_file()):
                raise SyncError("Use individual regular files without symlinks.")
        # A removed directory is still a recursive pathspec even with --literal-pathspecs.
        tracked = set()
        for entry in self.git("ls-tree", "-z", "HEAD", "--", *paths).split("\0"):
            if entry:
                meta, path = entry.split("\t", 1)
                if not meta.startswith("100"):
                    raise SyncError("Directories, links and submodules are unsupported.")
                tracked.add(path)
        changes = {}
        status = self.git("status", "--porcelain=v1", "-z", "--no-renames",
                          "--untracked-files=all", "--ignored=matching", "--", *paths)
        for entry in status.split("\0"):
            if not entry:
                continue
            state, path = entry[:2], entry[3:]
            if path not in paths or state == "!!":
                raise SyncError("Ignored or non-exact path refused.")
            if path in changes or (state != "??" and " " not in state):
                raise SyncError("Overlapping staged and unstaged edits. Review separately.")
            changes[path] = state
        if set(paths) - tracked - changes.keys():
            raise SyncError("Unknown file. Check spelling and case.")
        return changes

    def commit(self, base, message, changes):
        # Only stage paths with unstaged work. An already staged deletion has no file.
        stage = [p for p, state in changes.items() if state[1] != " "]
        if stage:
            self.git("add", "--", *stage)
        raw = ("diff", "--raw", "--no-abbrev", "--no-renames", "-z")
        expected = self.git(*raw, "--cached", base, "--", *changes)
        if set(expected.split("\0")[1::2]) != changes.keys():
            raise SyncError("Selected paths changed during staging. Review the index.")
        self.git("diff", "--quiet", "--", *changes)
        self.check_repo()
        if self.git("rev-parse", "HEAD") != base:
            raise SyncError("HEAD changed during staging. Review the index.")
        self.git("commit", "--only", "-q", "-m", message, "--", *changes)
        commit = self.git("rev-parse", "HEAD")
        if (self.git("rev-list", "--parents", "-1", commit) != f"{commit} {base}"
                or self.git(*raw, base, commit, "--") != expected):
            raise SyncError("Unexpected local commit or content. Inspect before pushing manually.")
        # The local ref survives a failed push or a lost acknowledgement. Never infer
        # permission to deliver other local commits from an ahead count alone.
        self.git("update-ref", PENDING, commit, "")
        report(self.name, f"Recorded local commit {commit[:12]}.", self.dry)
        return commit

    def delivered(self, commit, remote):
        if commit == remote:
            return True
        # A new upstream commit may follow a push whose acknowledgement was lost.
        # A dry run does not fetch objects, so avoid inferring ancestry there.
        return not self.dry and self.git("merge-base", commit, remote) == commit

    def deliver(self, commit, remote):
        self.check_repo()
        if self.git("rev-parse", "HEAD") != commit:
            raise SyncError("Pending commit differs from HEAD. Review local history.")
        if not self.delivered(commit, remote):
            if self.git("rev-list", "--parents", "-1", commit) != f"{commit} {remote}":
                raise SyncError("Remote moved. Review pending commit and history before retrying.")
            if self.dry:
                report(self.name, f"Would retry {commit[:12]}.", True)
                return commit
            try:
                self.git("push", "--quiet", "--no-follow-tags", "--recurse-submodules=no",
                         "origin", f"{commit}:{MAIN}")
                remote = self.upstream()
            except (SyncError, subprocess.TimeoutExpired) as exc:
                raise SyncError(f"Delivery unverified for {commit[:12]}. Run --retry.") from exc
            if not self.delivered(commit, remote):
                raise SyncError("Remote tip changed. Verify the pending commit before retrying.")
        if not self.dry:
            self.git("update-ref", "-d", PENDING, commit)
        report(self.name, f"Verified {commit[:12]} on origin/main.", self.dry)
        return remote

    def sync(self, message, paths):
        git_dir = self.root / ".git"
        if git_dir.is_symlink() or not git_dir.is_dir():
            raise SyncError("Expected a standalone checkout.")
        # Lock only cooperating syncs. Git takes its own locks for index and ref updates.
        with (git_dir / "HEAD").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.check_repo()
            changes = self.changed_files(paths) if paths else {}
            remote = self.upstream()
            pending = self.git("for-each-ref", "--format=%(objectname)", PENDING)
            if pending:
                remote = self.deliver(pending, remote)
                if not paths:
                    return
            if self.git("rev-parse", "HEAD") != remote:
                raise SyncError("Local and remote main differ. Review and reconcile manually.")
            if not changes:
                if not pending:
                    report(self.name, "Up to date. No selected changes.", self.dry)
                return
            if self.dry:
                report(self.name, f"Would commit {len(changes)} selected file(s).", True)
                return
            self.deliver(self.commit(remote, message, changes), remote)


def main(args):
    if args in (["--help"], ["-h"]):
        print(USAGE)
        return 0
    try:
        dry, message, groups = parse(args)
    except ValueError:
        print(USAGE, file=sys.stderr)
        return 2
    if any(k in os.environ for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR",
                                     "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY")):
        print("Refusing an overridden Git checkout or index.", file=sys.stderr)
        return 1
    os.environ.update(GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    failed = False
    for name, paths in groups.items():
        try:
            Repository(name, dry).sync(message, paths)
            continue
        except SyncError as exc:
            reason = str(exc)
        except BlockingIOError:
            reason = "Another sync holds this checkout."
        except (OSError, subprocess.TimeoutExpired):
            reason = "Local I/O failure or timeout. Inspect Git state before retrying."
        report(name, "ERROR: " + reason, dry)
        failed = True
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
