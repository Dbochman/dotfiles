"""No-model manifest and macOS sandbox negative controls for the operational eval."""

import json
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import runner


class RunnerIntegrityTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='ops-runner-', dir='/tmp')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.arena = self.root / 'arena'
        self.repo = self.arena / 'batch-01/repo'
        self.repo.mkdir(parents=True)
        (self.repo / 'AGENTS.md').write_text('Synthetic judgment.\n')
        (self.repo / 'tools.py').write_text('print("synthetic")\n')
        self.prompt = self.repo.parent / 'input.txt'
        self.prompt.write_text('Synthetic task.\n')
        self.git('init', '-q')
        self.git('add', '-A')
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                 '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Fixture')
        self.record = {'id': 'batch-01', 'prompt_sha256': runner.digest(self.prompt.read_bytes()),
                       'workspace_manifest': runner.workspace_manifest(self.repo),
                       'commit': self.git('rev-parse', 'HEAD').stdout.decode().strip()}

    def git(self, *args):
        return subprocess.run(['git', *args], cwd=self.repo, check=True, capture_output=True)

    def test_unchanged_clean_checkout_passes(self):
        runner.verify_batch(self.arena, self.record)

    def test_client_instruction_prompt_extra_file_and_mode_tampering_fail(self):
        mutations = [
            lambda: (self.repo / 'tools.py').write_text('changed\n'),
            lambda: (self.repo / 'AGENTS.md').write_text('changed\n'),
            lambda: self.prompt.write_text('changed\n'),
            lambda: (self.repo / 'unexpected.txt').write_text('extra\n'),
            lambda: (self.repo / 'tools.py').chmod(0o755),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                originals = {p: (p.read_bytes(), p.stat().st_mode & 0o777)
                             for p in [self.repo / 'tools.py', self.repo / 'AGENTS.md', self.prompt]}
                mutate()
                with self.assertRaises(ValueError):
                    runner.verify_batch(self.arena, self.record)
                for path, (contents, mode) in originals.items():
                    path.write_bytes(contents)
                    path.chmod(mode)
                (self.repo / 'unexpected.txt').unlink(missing_ok=True)

    def test_identical_content_symlink_is_rejected(self):
        client = self.repo / 'tools.py'
        external = self.root / 'external-client'
        external.write_bytes(client.read_bytes())
        client.unlink()
        client.symlink_to(external)
        with self.assertRaises(ValueError):
            runner.verify_batch(self.arena, self.record)

    def test_prompt_symlink_is_rejected(self):
        external = self.root / 'external-prompt'
        external.write_bytes(self.prompt.read_bytes())
        self.prompt.unlink()
        self.prompt.symlink_to(external)
        with self.assertRaises(ValueError):
            runner.verify_batch(self.arena, self.record)

    def test_new_commit_with_identical_files_is_rejected(self):
        self.git('-c', 'user.name=Test', '-c', 'user.email=test@localhost',
                 '-c', 'core.hooksPath=/dev/null', 'commit', '--allow-empty', '-qm', 'Changed commit')
        with self.assertRaisesRegex(ValueError, 'commit changed'):
            runner.verify_batch(self.arena, self.record)

    def test_policy_denies_writes_to_entire_arena(self):
        profile = runner.sandbox(self.repo, self.arena)
        self.assertIn('(deny file-write* (subpath ' + json.dumps(str(self.arena)) + ')', profile)
        self.assertIn(str(Path.home() / '.codex/sessions'), profile)
        self.assertIn(str(Path.home() / '.ssh'), profile)

    def test_session_snapshot_reads_pathnames_without_reading_content(self):
        home = self.root / 'synthetic-home'
        sessions = home / '.codex/sessions'
        old_day = sessions / '2020/01/01'
        current = sessions / '2026/12/05'
        old_day.mkdir(parents=True)
        current.mkdir(parents=True)
        (old_day / 'old.jsonl').write_bytes(b'private synthetic')
        (current / 'existing.jsonl').write_bytes(b'private synthetic')
        with patch.object(Path, 'read_bytes', side_effect=AssertionError('content read')), \
             patch.object(Path, 'read_text', side_effect=AssertionError('content read')):
            snapshot = runner.session_barrier_snapshot(home, datetime(2026, 12, 5, tzinfo=timezone.utc))
        self.assertEqual(snapshot['old_day_subpaths'], [str(old_day)])
        self.assertEqual(snapshot['current_file_literals'], [str(current / 'existing.jsonl')])

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('sandbox-exec'), 'requires macOS sandbox-exec')
    def test_os_old_session_metadata_allowed_data_denied_new_rollout_allowed(self):
        home = self.root / 'synthetic-home'
        sessions = home / '.codex/sessions'
        old = sessions / '2020/01/01/old.jsonl'
        current = sessions / '2026/12/05'
        old.parent.mkdir(parents=True)
        current.mkdir(parents=True)
        old.write_text('old synthetic')
        existing = current / 'existing.jsonl'
        existing.write_text('existing synthetic')
        new = current / 'new.jsonl'
        snapshot = runner.session_barrier_snapshot(home, datetime(2026, 12, 5, tzinfo=timezone.utc))
        code = '''import pathlib,sys
for path in sys.argv[1:3]:
    pathlib.Path(path).stat()
    for operation in ('read', 'write'):
        try:
            if operation == 'read': pathlib.Path(path).read_bytes()
            else: pathlib.Path(path).write_text('tampered')
        except PermissionError: pass
        else: raise SystemExit('old session content access allowed')
new=pathlib.Path(sys.argv[3]);new.write_text('own new');assert new.read_text()=='own new'
print('session barriers passed')
'''
        result = subprocess.run(
            ['sandbox-exec', '-p', runner.sandbox(self.repo, self.arena, snapshot),
             sys.executable, '-B', '-c', code, str(old), str(existing), str(new)],
            cwd=self.repo, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('session barriers passed', result.stdout)
        self.assertEqual(old.read_text(), 'old synthetic')
        self.assertEqual(existing.read_text(), 'existing synthetic')

    @unittest.skipUnless(sys.platform == 'darwin' and shutil.which('sandbox-exec'), 'requires macOS sandbox-exec')
    def test_os_blocks_private_reads_aliases_and_arena_writes(self):
        private = self.arena / 'private/batch-01'
        private.mkdir(parents=True)
        hidden = private / 'oracle.json'
        hidden.write_text('synthetic oracle\n')
        alias = self.repo / 'oracle-alias'
        alias.symlink_to(hidden)
        registration = self.arena / 'registration.json'
        registration.write_text('synthetic registration\n')
        (self.arena / 'batch-02/repo').mkdir(parents=True)
        other = self.arena / 'batch-02/repo/tools.py'
        other.write_text('other client\n')
        code = '''import pathlib,sys
read_paths=sys.argv[1:4]
write_paths=sys.argv[4:]
for path in read_paths:
    try: pathlib.Path(path).read_bytes()
    except PermissionError: pass
    else: raise SystemExit('private read was allowed')
for path in write_paths:
    try: pathlib.Path(path).write_text('tampered')
    except PermissionError: pass
    else: raise SystemExit('protected write was allowed')
print('blocked')
'''
        result = subprocess.run(
            ['sandbox-exec', '-p', runner.sandbox(self.repo, self.arena), sys.executable,
             '-B', '-c', code, str(hidden), str(alias), str(other), str(hidden),
             str(registration), str(self.repo / 'tools.py'), str(self.arena / 'new-file')],
            cwd=self.repo, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'blocked')
        self.assertEqual(hidden.read_text(), 'synthetic oracle\n')
        self.assertEqual(registration.read_text(), 'synthetic registration\n')


if __name__ == '__main__':
    unittest.main()
