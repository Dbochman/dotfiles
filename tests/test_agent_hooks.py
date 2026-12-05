"""Run hook regressions with synthetic JSON and disposable skill directories."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which("node"), "node is required by the managed hook")
class DeletionHookTests(unittest.TestCase):
    def hook_status(self, command):
        # The command is JSON data for the hook, never shell-executed.
        result = subprocess.run(
            [shutil.which("node"), str(ROOT / ".claude/hooks/no-rm.mjs")],
            input=json.dumps({"tool_input": {"command": command}}),
            text=True, capture_output=True, check=False, timeout=5,
        )
        return result.returncode

    def test_git_rm_does_not_allow_unrelated_destructive_commands(self):
        for command in ["git rm tracked && rm -rf /audit-fixture",
                        "git rm tracked; /bin/rm /audit-fixture",
                        "rm /audit-fixture || git rm tracked"]:
            with self.subTest(command=command):
                self.assertEqual(self.hook_status(command), 2)

    def test_quoted_shell_payload_is_checked(self):
        for command in ["sh -c 'rm -rf /audit-fixture'",
                        'bash -c "rm /audit-fixture"',
                        "/bin/bash -lc 'rm /audit-fixture'",
                        "echo ready && zsh -e -c 'unlink /audit-fixture'"]:
            with self.subTest(command=command):
                self.assertEqual(self.hook_status(command), 2)

    def test_git_removal_and_inert_quoted_text_remain_allowed(self):
        for command in ["git rm tracked", 'echo "rm -rf /audit-fixture"',
                        '''echo "sh -c 'rm /audit-fixture'"''',
                        "sh -c 'echo ready'", "git status"]:
            with self.subTest(command=command):
                self.assertEqual(self.hook_status(command), 0)


class SkillTrackingHookTests(unittest.TestCase):
    def test_failed_copy_preserves_original_and_returns_failure(self):
        with tempfile.TemporaryDirectory(prefix="agent-hook-test-") as temporary:
            fixture = Path(temporary)
            source = fixture / ".claude/skills/example"
            destination = fixture / "repos/dotfiles/.claude/skills"
            fake_bin = fixture / "fake-bin"
            source.mkdir(parents=True)
            destination.mkdir(parents=True)
            fake_bin.mkdir()
            original = source / "SKILL.md"
            original.write_text("synthetic skill\n", encoding="utf-8")
            failing_cp = fake_bin / "cp"
            failing_cp.write_text("#!/bin/sh\nexit 42\n", encoding="utf-8")
            failing_cp.chmod(0o700)

            # Bind a copied hook to a task-specific fixture variable; do not
            # repurpose HOME or touch the installed hook or real skill paths.
            hook = fixture / "skill-to-dotfiles.sh"
            hook.write_text(
                (ROOT / ".claude/hooks/skill-to-dotfiles.sh").read_text().replace(
                    "$HOME", "$AGENT_HOOK_TEST_ROOT"
                ), encoding="utf-8",
            )
            environment = dict(os.environ)
            environment["AGENT_HOOK_TEST_ROOT"] = str(fixture)
            environment["PATH"] = str(fake_bin) + os.pathsep + environment.get("PATH", "")
            result = subprocess.run(
                ["/bin/bash", str(hook)],
                input=json.dumps({"tool_input": {"file_path": str(original)}}),
                env=environment, text=True, capture_output=True, check=False, timeout=5,
            )
            self.assertEqual(result.returncode, 42, result.stderr)
            self.assertFalse(source.is_symlink())
            self.assertEqual(original.read_text(), "synthetic skill\n")
            self.assertFalse((destination / "example").exists())


if __name__ == "__main__":
    unittest.main()
