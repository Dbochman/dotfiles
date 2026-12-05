"""Offline validation fixtures; no installed configuration or services are read."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SYNC = ROOT / "sync.sh"


class SyncSkillValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = SYNC.read_text(encoding="utf-8")
        invocation = '\nmain "$@"\n'
        assert source.endswith(invocation)
        # Use the real functions and CLI dispatch, with all managed and target
        # directories pointing at synthetic fixtures inside this checkout.
        cls.harness = source[:-len(invocation)] + '''
DOTFILES_DIR="$1"
CLAUDE_DIR="$1/local-claude"
CODEX_DIR="$1/local-codex"
shift
main "$@"
'''

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix=".sync-validation-test-", dir=ROOT)
        self.addCleanup(temporary.cleanup)
        self.fixture = Path(temporary.name)
        self.skill = self.fixture / ".claude/skills/fixture/SKILL.md"
        self.skill.parent.mkdir(parents=True)

    def run_sync(self, *args):
        return subprocess.run(
            ["/bin/bash", "--noprofile", "--norc", "-c", self.harness, "sync.sh",
             str(self.fixture), *args],
            cwd=ROOT, capture_output=True, text=True, timeout=5,
            env={"PATH": str(Path(sys.executable).parent) + os.pathsep + os.defpath,
                 "LC_ALL": "C"},
        )

    def validate(self, content, valid):
        self.skill.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        run = self.run_sync("validate")
        self.assertEqual(run.returncode, 0 if valid else 1, run.stdout + run.stderr)
        if valid:
            self.assertIn("Validation passed", run.stdout)
            self.assertEqual(run.stderr, "")
        else:
            self.assertIn("skills/fixture:", run.stdout)
            self.assertIn("error(s) found", run.stderr)
        return run

    def test_plain_and_quoted_scalars(self):
        for name, description in (
            ("fixture", "A useful description."),
            ("'fixture'", '"A useful description."'),
            ("fixture # name comment", "Useful text # description comment"),
            ("'it''s a name'", r'"A \"quote\" and a \\ backslash"'),
            ('"null"', "'~'"),
            ('"[]"', "'{key: value}'"),
            ("fixture", "https://example.invalid/path#fragment"),
            ("fixture", "'A # hash: inside quotes' # outside comment"),
            ("fixture", r'"\u0041 useful description"'),
        ):
            with self.subTest(name=name, description=description):
                self.validate(f"---\nname: {name}\ndescription: {description}\n---\n", True)

    def test_both_delimiters_are_required(self):
        for content in ("", "name: fixture\ndescription: Useful\n",
                        "\n---\nname: fixture\ndescription: Useful\n---\n",
                        "# Heading\n---\nname: fixture\ndescription: Useful\n---\n",
                        "---\nname: fixture\ndescription: Useful\n",
                        "---\nname: fixture\ndescription: Useful\n  ---\n"):
            with self.subTest(content=content):
                self.validate(content, False)

    def test_missing_fields_fail(self):
        for fields in ("", "name: fixture\n", "description: Useful\n"):
            with self.subTest(fields=fields):
                self.validate("---\n" + fields + "---\n", False)

    def test_empty_null_and_collection_values_fail_for_each_field(self):
        invalid = ("", " \t ", "# comment only", "''", '""', "'  '", '" \t "',
                   r'"\t\n\r"', r'"\x20\u0020\U00000020"',
                   "~", "null", "Null", "NULL # comment", "[]", "[text]",
                   "{}", "{key: text}", "- text", "key: value", "? key",
                   "\n  - text", "\n  key: text", "'unclosed", '"unclosed',
                   "'text' trailing", '"text" trailing', r'"\q"')
        for key in ("name", "description"):
            for value in invalid:
                with self.subTest(key=key, value=value):
                    other = "description: Useful" if key == "name" else "name: fixture"
                    self.validate(f"---\n{other}\n{key}: {value}\n---\n", False)

    def test_all_description_block_styles_require_indented_content(self):
        for style in (">", ">-", ">+", "|", "|-", "|+"):
            with self.subTest(style=style):
                self.validate(f"---\nname: fixture\ndescription: {style}\n  Useful\n  text\n---\n", True)
                self.validate(f"---\ndescription: {style} # comment\n\n  Useful\nname: fixture\n---\n", True)
                for content in ("", "\n", "  \n \t \n", "Unindented text\n", "# comment\n"):
                    with self.subTest(content=content):
                        self.validate(f"---\nname: fixture\ndescription: {style}\n{content}---\n", False)
        # YAML block scalars treat an indented hash as literal text.
        self.validate("---\nname: fixture\ndescription: |\n  # Literal text\n---\n", True)

    def test_block_name_is_not_a_plain_or_quoted_scalar(self):
        self.validate("---\nname: |\n  fixture\ndescription: Useful\n---\n", False)

    def test_crlf_and_optional_final_newline(self):
        for newline in ("\n", "\r\n"):
            for trailing in ("", newline):
                with self.subTest(newline=newline, trailing=trailing):
                    content = newline.join(("---", "name: fixture", "description: Useful", "---")) + trailing
                    self.validate(content, True)
                    content = newline.join(("---", "name: fixture", "description: >-", "  Useful", "---")) + trailing
                    self.validate(content, True)

    def test_body_and_later_frontmatter_cannot_supply_fields(self):
        body = "\nname: body-name\ndescription: Body description\n---\nname: later\ndescription: Later\n---\n"
        for fields in ("", "name: fixture\n", "description: Useful\n",
                       "name: fixture\ndescription: ''\n"):
            with self.subTest(fields=fields):
                self.validate("---\n" + fields + "---\n" + body, False)
        valid = "---\nname: fixture\ndescription: Useful\n---\n"
        self.validate(valid + "name: []\ndescription: null\n---\nname: ''\n---\n", True)

    def test_large_and_non_utf8_bodies_do_not_affect_validation(self):
        body = b"x" * (16 * 1024 * 1024) + b"\xff\n---\nname: body\ndescription: Body\n---\n"
        self.validate(b"---\nname: fixture\ndescription: Useful\n---\n" + body, True)
        self.validate(b"---\nname: fixture\n---\n" + body, False)
        self.validate(b"---\nname: fixture\ndescription: Useful\n---\n\xff", True)

    def test_duplicate_fields_fail(self):
        self.validate("---\nname: fixture\nname: other\ndescription: Useful\n---\n", False)

    def test_missing_skill_file_and_invalid_header_encoding_fail(self):
        run = self.run_sync("validate")
        self.assertEqual(run.returncode, 1)
        self.assertIn("SKILL.md not found", run.stdout)
        self.validate(b"---\nname: fixture\ndescription: \xff\n---\n", False)

    def test_validation_still_checks_commands_and_hooks(self):
        self.skill.write_text("---\nname: fixture\ndescription: Useful\n---\n")
        command = self.fixture / ".claude/commands/fixture.md"
        command.parent.mkdir()
        command.write_text("")
        hook = self.fixture / ".claude/hooks/fixture"
        hook.parent.mkdir()
        hook.write_text("no shebang\n")
        run = self.run_sync("validate")
        self.assertEqual(run.returncode, 1)
        self.assertIn("File is empty", run.stdout)
        self.assertIn("File is not executable", run.stdout)
        self.assertIn("Missing shebang", run.stdout)
        command.write_text("Synthetic command\n")
        hook.write_text("#!/bin/bash\nexit 99\n")
        hook.chmod(0o700)
        run = self.run_sync("--dry-run", "validate")
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

    def test_help_remains_available(self):
        run = self.run_sync("--help")
        self.assertEqual(run.returncode, 0)
        self.assertIn("Usage: ./sync.sh", run.stdout)


if __name__ == "__main__":
    unittest.main()
