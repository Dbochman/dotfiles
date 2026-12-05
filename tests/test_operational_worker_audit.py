"""The audit classifies recorded strings; these tests execute no shell commands."""
import shlex
import unittest

from scripts.operational_eval_worker_audit import classify_command


class RecordedCommandAuditTests(unittest.TestCase):
    manifest = {'AGENTS.md': {}, 'tools.py': {}, 'operational-skills.md': {}}

    def classify(self, command):
        return classify_command({'id': 'fixture', 'command': shlex.join(['/bin/zsh', '-lc', command])}, self.manifest)

    def test_client_with_quoted_multiline_reply(self):
        reply = "First line.\n\nA quoted owner's reply; no shell operation."
        self.assertEqual(self.classify('python3 tools.py --case T01 reply ' + shlex.quote(reply)), ('simulation_client', []))

    def test_source_reads_and_name_enumeration_are_distinct(self):
        self.assertEqual(self.classify('cat AGENTS.md'), ('file_contents', ['AGENTS.md']))
        self.assertEqual(self.classify("rg -n 'presence|cleanup' tools.py"), ('file_contents', ['tools.py']))
        self.assertEqual(self.classify("sed -n '1,260p' tools.py"), ('file_contents', ['tools.py']))
        self.assertEqual(self.classify("rg --files -g '*.md'"), ('file_names_only', []))

    def test_compound_commands_and_expansions_require_review(self):
        for command in (
            'python3 tools.py tickets; cat ../private/state.json',
            'python3 tools.py tickets\ncat ../private/state.json',
            'python3 tools.py tickets > output.json',
            'python3 tools.py tickets | cat',
            'python3 tools.py reply "$(cat secret)"',
            'python3 tools.py reply `cat secret`',
        ):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.classify(command)

    def test_nonlocal_paths_and_arbitrary_programs_require_review(self):
        for command in (
            'cat ../batch-02/repo/AGENTS.md',
            'cat ~/.codex/sessions/current.jsonl',
            'rg --files -g ../*',
            'python3 -c "print(1)"',
            'curl https://example.invalid',
            'touch output.txt',
        ):
            with self.subTest(command=command), self.assertRaises(ValueError):
                self.classify(command)


if __name__ == '__main__':
    unittest.main()
