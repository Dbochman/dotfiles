"""Exercise the installer's one-time memory migration in a disposable checkout."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
MEMORY = Path(".claude/projects/-Users-dbochman/memory")


class ClaudeMemoryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.repo = self.home / "dotfiles"
        self.src = self.repo / MEMORY / "MEMORY.md"
        self.dst = self.home / MEMORY / "MEMORY.md"
        self.src.parent.mkdir(parents=True)
        self.dst.parent.mkdir(parents=True)
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1"}
        self.git("init", "-q")

    def git(self, *args):
        subprocess.run(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
            cwd=self.repo, env=self.env, check=True, capture_output=True,
        )

    def migrate(self, dry_run=False, success=True):
        result = subprocess.run(
            ["/bin/bash", "-c", 'source "$1"; DOTFILES_DIR="$2"; DRY_RUN="$3"; '
             'FORCE=true; migrate_claude_memory', "test", ROOT / "install.sh",
             self.repo, "true" if dry_run else "false"],
            cwd=self.repo, env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode == 0, success, result.stderr)

    def test_project_state_is_ignored_across_projects(self):
        (self.repo / ".gitignore").write_bytes((ROOT / ".gitignore").read_bytes())
        for path in (MEMORY / "MEMORY.md", ".claude/projects/other/memory/topic.md",
                     ".claude/projects/other/session.jsonl"):
            self.git("check-ignore", "-q", "--", path)

    def test_local_edits_survive_and_subsequent_runs_leave_memory_alone(self):
        self.src.write_text("local edit")
        self.dst.symlink_to(self.src)
        self.migrate(dry_run=True)
        self.assertTrue(self.dst.is_symlink())
        self.migrate()
        self.assertFalse(self.dst.is_symlink())
        self.assertEqual(self.dst.read_text(), "local edit")
        self.assertEqual(self.dst.stat().st_mode & 0o777, 0o600)
        self.dst.write_text("new note")
        self.migrate()
        self.assertEqual(self.dst.read_text(), "new note")
        self.assertEqual(self.src.read_text(), "local edit")

    def test_upgrade_recovers_only_a_previously_linked_file_after_pull(self):
        self.src.write_text("old note")
        self.dst.symlink_to(self.src)
        self.git("add", "--", MEMORY)
        self.git("commit", "-qm", "add note")
        self.src.unlink()
        self.git("commit", "-qam", "retire memory links")
        self.migrate()
        self.assertFalse(self.dst.is_symlink())
        self.assertEqual(self.dst.read_text(), "old note")
        self.assertEqual(self.dst.stat().st_mode & 0o777, 0o600)
        self.dst.unlink()
        self.migrate()
        self.assertFalse(self.dst.exists() or self.dst.is_symlink())

    def test_fresh_install_and_unrelated_links_are_untouched(self):
        self.src.write_text("unused")
        self.migrate()
        self.assertFalse(self.dst.exists() or self.dst.is_symlink())
        self.dst.symlink_to(self.home / "unrelated")
        self.migrate()
        self.assertEqual(self.dst.readlink(), self.home / "unrelated")

    def test_missing_history_keeps_the_original_link(self):
        self.dst.symlink_to(self.src)
        self.migrate(success=False)
        self.assertEqual(self.dst.readlink(), self.src)
