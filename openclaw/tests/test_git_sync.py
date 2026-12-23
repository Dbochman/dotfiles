"""End-to-end tests of the public sync entry point using file-only Git transport."""

import fcntl
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SYNC = Path(__file__).resolve().parents[1] / "git-sync.sh"
PENDING = "refs/openclaw/git-sync/pending"


class GitSyncTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.dot = self.home / "dotfiles"
        self.workspace = self.home / ".openclaw/workspace"
        self.remote = self.home / "remotes/Dbochman/dotfiles.git"
        self.log = self.home / ".openclaw/logs/git-sync.log"
        self.env = {
            "HOME": str(self.home), "PATH": os.environ["PATH"],
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_ALLOW_PROTOCOL": "file",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid",
            "REAL_GIT": shutil.which("git"),
        }
        # Preserve production URL checks. Rewrite only transport operations to
        # disposable local bare repos. GIT_ALLOW_PROTOCOL forbids network access.
        wrapper = self.home / ".local/bin/git"
        wrapper.parent.mkdir(parents=True)
        wrapper.write_text("""#!/bin/sh
for arg do
    case "$arg" in
        fetch|push|ls-remote)
            exec "$REAL_GIT" -c "url.$HOME/remotes/.insteadOf=https://github.com/" "$@" ;;
    esac
done
exec "$REAL_GIT" "$@"
""")
        wrapper.chmod(0o700)
        self.git(self.home, "init", "-q", "-b", "main", str(self.dot))
        for name in ("one.md", "two.md", "sub/three.md"):
            self.write(name)
        self.git(self.dot, "add", "--", "one.md", "two.md", "sub/three.md")
        self.git(self.dot, "commit", "-qm", "base")
        self.base = self.head(self.dot)
        self.setup_remote(self.dot, self.remote)

    def setup_remote(self, root, remote):
        self.git(self.home, "clone", "--bare", "-q", str(root), str(remote))
        self.git(root, "remote", "add", "origin", "https://github.com/Dbochman/" + remote.name)

    def git(self, root, *args):
        return subprocess.check_output(
            [self.env["REAL_GIT"], "-C", str(root), *args], env=self.env, text=True,
            stderr=subprocess.PIPE,
        ).strip()

    def write(self, name, data="base\n"):
        path = self.dot / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(data)
        return path

    def head(self, root):
        return self.git(root, "rev-parse", "HEAD")

    def sync(self, *args, code=0):
        run = subprocess.run([str(SYNC), *args], cwd=self.home, env=self.env,
                             text=True, capture_output=True, timeout=20)
        self.assertEqual(run.returncode, code, run.stdout + run.stderr)
        return run.stdout + run.stderr

    def reject_push(self):
        hook = self.remote / "hooks/pre-receive"
        hook.write_text("#!/bin/sh\necho confidential-diagnostic >&2\nexit 1\n")
        hook.chmod(0o700)
        return hook

    def test_only_named_paths_including_new_and_deleted(self):
        self.write("one.md", "staged elsewhere\n")
        self.git(self.dot, "add", "--", "one.md")
        self.write("one.md", "unstaged elsewhere\n")
        self.write("two.md", "selected\n")
        (self.dot / "sub/three.md").unlink()
        self.write("new file.md", "new\n")
        self.write("unrelated.md")
        before = self.git(self.dot, "diff", "--cached")
        self.sync("dotfiles", "approved", "--", "two.md", "sub/three.md", "new file.md")
        self.assertEqual(self.head(self.dot), self.head(self.remote))
        self.assertEqual(self.git(self.remote, "diff", "--name-only", self.base, "HEAD"),
                         "new file.md\nsub/three.md\ntwo.md")
        self.assertEqual(before, self.git(self.dot, "diff", "--cached"))
        self.assertEqual(self.git(self.dot, "status", "--porcelain"),
                         "MM one.md\n?? unrelated.md")
        self.assertEqual((self.dot / "one.md").read_text(), "unstaged elsewhere\n")

    def test_unsafe_or_missing_paths_never_stage_or_commit(self):
        self.write("one.md", "edits\n")
        (self.dot / "link").symlink_to("one.md")
        (self.dot / "sub/three.md").unlink()
        (self.dot / "sub").rmdir()
        self.write(".gitignore", "ignored\n")
        self.write("ignored")
        self.write(".env")
        self.write("memory/private.md")
        self.write("logs/test.sqlite-wal")
        self.sync("dotfiles", "old blanket call", code=2)
        self.sync("both", "bad", "--", "one.md", code=2)
        self.sync("both", "bad", "--", "workspace:one.md", code=2)
        for name, code in [(".", 2), ("../one.md", 2), ("/tmp/a", 2), (":(glob)*", 2),
                           ("link", 1), ("sub", 1), ("unknown", 1), ("*.md", 1),
                           ("ignored", 1), (".env", 1), ("memory/private.md", 1),
                           ("logs/test.sqlite-wal", 1), ("memory", 1)]:
            with self.subTest(name=name):
                self.sync("dotfiles", "bad", "--", "one.md", name, code=code)
        self.assertEqual(self.head(self.dot), self.base)
        self.assertEqual(self.git(self.dot, "diff", "--cached"), "")

    def test_overlapping_staging_is_preserved(self):
        self.write("one.md", "staged\n")
        self.git(self.dot, "add", "--", "one.md")
        self.write("one.md", "unstaged\n")
        self.sync("dotfiles", "change", "--", "one.md", code=1)
        self.assertEqual(self.git(self.dot, "show", ":one.md"), "staged")
        self.assertEqual((self.dot / "one.md").read_text(), "unstaged\n")
        self.assertEqual(self.head(self.dot), self.base)

    def test_rejected_push_can_retry_when_clean_and_logs_are_sanitized(self):
        hook = self.reject_push()
        self.write("sensitive-title.md", "private-edit\n")
        out = self.sync("dotfiles", "private-message", "--", "sensitive-title.md", code=1)
        commit = self.head(self.dot)
        self.assertNotEqual(commit, self.base)
        self.assertEqual(self.git(self.dot, "rev-parse", PENDING), commit)
        self.assertEqual(self.git(self.dot, "status", "--porcelain"), "")
        self.assertEqual(self.head(self.remote), self.base)
        self.assertIn("--retry", out)
        for secret in ("private-message", "private-edit", "sensitive-title", "confidential-diagnostic"):
            self.assertNotIn(secret, out + self.log.read_text())
        hook.unlink()
        self.sync("dotfiles", "--retry")
        self.sync("dotfiles", "--retry")
        self.assertEqual(self.head(self.dot), commit)
        self.assertEqual(self.head(self.remote), commit)
        self.assertEqual(self.git(self.dot, "for-each-ref", PENDING), "")

    def test_normal_run_retries_first_without_replaying_work(self):
        hook = self.reject_push()
        self.write("one.md", "edit\n")
        self.sync("dotfiles", "first", "--", "one.md", code=1)
        first = self.head(self.dot)
        self.write("two.md", "later\n")
        self.sync("dotfiles", "second", "--", "two.md", code=1)
        self.assertEqual(self.head(self.dot), first)
        self.assertEqual(self.git(self.dot, "diff", "--cached"), "")
        hook.unlink()
        self.sync("dotfiles", "second", "--", "two.md")
        self.assertEqual(self.git(self.remote, "rev-parse", "HEAD^"), first)
        self.assertEqual(self.head(self.dot), self.head(self.remote))

    def test_no_delivery_of_unrecorded_local_commits(self):
        self.git(self.dot, "commit", "--allow-empty", "-qm", "someone else")
        self.write("two.md", "uncommitted\n")
        self.sync("dotfiles", "--retry", code=1)
        self.sync("dotfiles", "new", "--", "two.md", code=1)
        self.assertEqual(self.head(self.remote), self.base)
        self.assertEqual(self.git(self.dot, "diff", "--cached"), "")

    def test_no_push_after_pending_head_changes(self):
        hook = self.reject_push()
        self.write("one.md", "edit\n")
        self.sync("dotfiles", "first", "--", "one.md", code=1)
        hook.unlink()
        self.git(self.dot, "commit", "--allow-empty", "-qm", "another change")
        self.sync("dotfiles", "--retry", code=1)
        self.assertEqual(self.head(self.remote), self.base)

    def test_lost_acknowledgement_is_idempotent(self):
        hook = self.reject_push()
        self.write("one.md", "edit\n")
        self.sync("dotfiles", "first", "--", "one.md", code=1)
        hook.unlink()
        self.git(self.dot, "push", str(self.remote), "HEAD:main")
        self.sync("dotfiles", "--retry")
        self.assertEqual(self.git(self.dot, "for-each-ref", PENDING), "")
        self.assertEqual(self.head(self.dot), self.head(self.remote))

    def test_retry_recognizes_commit_already_in_remote_history(self):
        hook = self.reject_push()
        self.write("one.md", "edit\n")
        self.sync("dotfiles", "first", "--", "one.md", code=1)
        hook.unlink()
        self.git(self.dot, "push", str(self.remote), "HEAD:main")
        self.git(self.home, "clone", "-q", str(self.remote), "other")
        other = self.home / "other"
        self.git(other, "commit", "--allow-empty", "-qm", "new upstream")
        self.git(other, "push", "-q", "origin", "main")
        self.sync("dotfiles", "--retry")
        self.assertEqual(self.git(self.dot, "for-each-ref", PENDING), "")
        self.assertEqual(self.head(self.remote), self.head(other))
        self.assertEqual(self.git(other, "rev-parse", "HEAD^"), self.head(self.dot))

    def test_divergent_retry_keeps_commit_for_manual_review(self):
        hook = self.reject_push()
        self.write("one.md", "edit\n")
        self.sync("dotfiles", "first", "--", "one.md", code=1)
        hook.unlink()
        self.git(self.home, "clone", "-q", str(self.remote), "other")
        other = self.home / "other"
        self.git(other, "commit", "--allow-empty", "-qm", "different history")
        self.git(other, "push", "-q", "origin", "main")
        self.sync("dotfiles", "--retry", code=1)
        self.assertEqual(self.head(self.remote), self.head(other))
        self.assertEqual(self.git(self.dot, "rev-parse", PENDING), self.head(self.dot))

    def test_hook_mutation_never_reaches_remote(self):
        self.write("one.md", "edit\n")
        hook = self.dot / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\necho unexpected >> one.md\ngit add -- one.md\n")
        hook.chmod(0o700)
        self.sync("dotfiles", "change", "--", "one.md", code=1)
        self.assertNotEqual(self.head(self.dot), self.base)
        self.assertEqual(self.head(self.remote), self.base)
        self.assertEqual(self.git(self.dot, "for-each-ref", PENDING), "")

    def test_noop_and_previously_staged_deletion(self):
        self.write("unrelated.md", "not requested\n")
        self.sync("dotfiles", "unchanged", "--", "one.md")
        self.assertEqual(self.head(self.dot), self.base)
        self.git(self.dot, "rm", "-q", "--", "one.md")
        self.sync("dotfiles", "remove", "--", "one.md")
        self.assertEqual(self.git(self.remote, "diff", "--name-status", self.base, "HEAD"),
                         "D\tone.md")

    def test_remote_advance_or_unavailable_never_creates_local_commit(self):
        self.write("one.md", "local edit\n")
        self.git(self.home, "clone", "-q", str(self.remote), "other")
        other = self.home / "other"
        self.git(other, "commit", "--allow-empty", "-qm", "new upstream")
        self.git(other, "push", "-q", "origin", "main")
        self.sync("dotfiles", "new", "--", "one.md", code=1)
        self.remote.rename(self.home / "offline.git")
        self.sync("dotfiles", "new", "--", "one.md", code=1)
        self.assertEqual(self.head(self.dot), self.base)
        self.assertEqual(self.git(self.dot, "diff", "--cached"), "")
        self.assertEqual((self.dot / "one.md").read_text(), "local edit\n")

    def test_branch_operation_lock_and_push_url_checks(self):
        self.write("one.md", "edit\n")
        self.git(self.dot, "switch", "-qc", "topic")
        self.sync("dotfiles", "change", "--", "one.md", code=1)
        self.git(self.dot, "switch", "-q", "main")
        marker = self.dot / ".git/MERGE_HEAD"
        marker.write_text(self.base + "\n")
        self.sync("dotfiles", "change", "--", "one.md", code=1)
        marker.unlink()
        with (self.dot / ".git/HEAD").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.sync("dotfiles", "change", "--", "one.md", code=1)
        self.git(self.dot, "remote", "set-url", "--push", "origin", "https://github.com/other/repo")
        self.sync("dotfiles", "change", "--", "one.md", code=1)
        self.assertEqual(self.head(self.dot), self.base)

    def test_both_scopes_paths_and_reports_partial_failure(self):
        self.workspace.parent.mkdir()
        self.git(self.home, "clone", "-q", str(self.dot), str(self.workspace))
        self.git(self.workspace, "remote", "remove", "origin")
        work_remote = self.remote.with_name("openclaw-workspace.git")
        self.setup_remote(self.workspace, work_remote)
        self.write("one.md", "dot edit\n")
        (self.workspace / "two.md").write_text("workspace edit\n")
        (self.workspace / "one.md").write_text("unrelated\n")
        args = ("both", "two repos", "--", "dotfiles:one.md", "workspace:two.md")
        self.sync("--dry-run", *args)
        self.assertEqual(self.head(self.workspace), self.base)
        self.assertEqual(self.head(self.dot), self.base)
        self.assertFalse(self.log.exists())
        hook = self.reject_push()
        self.sync(*args, code=1)
        self.assertEqual(self.head(self.remote), self.base)
        self.assertNotEqual(self.head(work_remote), self.base)
        self.assertEqual(self.git(work_remote, "show", "HEAD:one.md"), "base")
        hook.unlink()
        self.sync("both", "--retry")
        self.assertEqual(self.head(self.dot), self.head(self.remote))


if __name__ == "__main__":
    unittest.main()
