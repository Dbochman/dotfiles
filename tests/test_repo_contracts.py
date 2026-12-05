"""Mutation probes for the offline contracts and finance orchestration behavior."""

from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import plistlib
import stat
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


contracts = load_module('repo_contracts', ROOT / 'scripts/check_repo_contracts.py')
finance = load_module('finance_contracts', ROOT / 'openclaw/bin/finance-refresh.py')


class RepositoryContractTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.files = []
        for label, schedule in contracts.SCHEDULES.items():
            self.write('openclaw/launchagents/' + label + '.plist', plistlib.dumps({
                'Label': label, 'ProgramArguments': ['/usr/bin/true'],
                'StartCalendarInterval': schedule,
            }))
        self.write('openclaw/workspace/AGENTS.md', b'Keep private state private.\n')
        self.write('openclaw/workspace/TOOLS.md', b'')

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if name not in self.files:
            self.files.append(name)
        return path

    def check(self):
        return contracts.check_files(self.root, self.files)[0]

    def test_valid_fixture_passes(self):
        self.assertEqual(self.check(), [])

    def test_python_compilation_never_runs_module(self):
        marker = self.root / 'executed'
        self.write('script.py', f"open({str(marker)!r}, 'w').write('bad')\n".encode())
        self.assertEqual(self.check(), [])
        self.assertFalse(marker.exists())
        self.write('script.py', b'def broken(:\n')
        self.assertTrue(any('invalid Python syntax' in error for error in self.check()))

    def test_shell_syntax_never_runs_script(self):
        marker = self.root / 'executed'
        self.write('script.sh', f'#!/bin/bash\ntouch "{marker}"\n'.encode())
        self.assertEqual(self.check(), [])
        self.assertFalse(marker.exists())
        self.write('script.sh', b'#!/bin/bash\nif true; then\n')
        self.assertTrue(any('invalid bash syntax' in error for error in self.check()))

    def test_valid_python_with_nonstandard_indentation_is_rejected(self):
        for whitespace in [b'  ', b'\t']:
            self.write('script.py', b'if True:\n' + whitespace + b'pass\n')
            self.assertTrue(any('indentation must use' in error for error in self.check()))
        self.write('script.py', b'if True:\n    pass\n')
        self.assertEqual(self.check(), [])

    def test_private_overrides_are_rejected_without_reading(self):
        for name in ['.backup/data', '.claude/settings.local.json',
                     'openclaw/skills/test/account.local.md']:
            self.write(name, b'not printed')
        errors = self.check()
        self.assertEqual(len(errors), 3)
        self.assertTrue(all('machine-local override' in error for error in errors))

    def test_symlinks_are_never_followed(self):
        path = self.root / 'external.py'
        path.symlink_to('/does/not/exist/private.py')
        self.files.append('external.py')
        self.assertEqual(self.check(), [])

    def test_launchagent_schema_rejects_type_errors_and_invalid_schedule(self):
        base = {'Label': 'example', 'ProgramArguments': ['/usr/bin/true']}
        for replacement in [
            {'Label': []}, {'ProgramArguments': []}, {'ProgramArguments': 'shell'},
            {'EnvironmentVariables': {'KEY': 12}}, {'StartCalendarInterval': {'Hour': 24}},
            {'StartCalendarInterval': {'Minute': True}}, {'StartCalendarInterval': []},
            {'StartCalendarInterval': {'Unknown': 3}},
            {'StandardOutPath': []}, {'StandardErrorPath': ''},
        ]:
            with self.subTest(replacement=replacement):
                self.assertTrue(contracts.launchagent_errors('example.plist', base | replacement))

    def test_finance_capture_cannot_be_moved_before_refresh(self):
        name = 'openclaw/launchagents/ai.openclaw.forecast-ledger-capture.plist'
        payload = plistlib.loads((self.root / name).read_bytes())
        payload['StartCalendarInterval'] = {'Hour': 5, 'Minute': 0}
        self.write(name, plistlib.dumps(payload))
        self.assertTrue(any('dependency schedule' in error for error in self.check()))

    def test_missing_required_schedule_fails(self):
        name = 'openclaw/launchagents/ai.openclaw.forecast-ledger-capture.plist'
        (self.root / name).unlink()
        self.assertTrue(any('required finance LaunchAgent' in error for error in self.check()))

    def test_malformed_plist_fails_with_diagnostic(self):
        self.write('bad.plist', b'<plist><dict>')
        self.assertTrue(any('malformed plist' in error for error in self.check()))

    def test_removing_instruction_text_is_permitted(self):
        (self.root / 'openclaw/workspace/AGENTS.md').unlink()
        (self.root / 'openclaw/workspace/TOOLS.md').unlink()
        self.assertEqual(self.check(), [])

    def test_bootstrap_budget_counts_characters_not_utf8_bytes(self):
        self.write('openclaw/workspace/AGENTS.md', ('é' * (contracts.BOOTSTRAP_LIMIT - 1)).encode())
        self.assertEqual(self.check(), [])
        self.write('openclaw/workspace/TOOLS.md', b'x')
        self.assertTrue(any('exceeds budget' in error for error in self.check()))

    def test_root_budget_prevents_instruction_growth(self):
        self.write('AGENTS.md', b'x' * contracts.ROOT_INSTRUCTIONS_LIMIT)
        self.assertEqual(self.check(), [])
        self.write('AGENTS.md', b'x' * (contracts.ROOT_INSTRUCTIONS_LIMIT + 1))
        self.assertTrue(any('AGENTS.md:' in error and 'exceeds budget' in error for error in self.check()))


class FinanceBehaviorContracts(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.state = Path(temporary.name) / 'state'
        self.status = self.state / 'status.json'
        for name, value in [('STATE_DIR', self.state), ('STATUS_PATH', self.status),
                            ('LOCK_PATH', self.state / '.lock')]:
            active = patch.object(finance, name, value)
            active.start()
            self.addCleanup(active.stop)

    def test_real_component_order_and_private_status(self):
        calls = []
        def component(item):
            calls.append(item['name'])
            return {'status': 'ok', 'exit_code': 0, 'attempts': 1}
        with patch.object(finance, 'run_component', side_effect=component), redirect_stdout(io.StringIO()):
            self.assertEqual(finance.main(), 0)
        self.assertEqual(calls, ['plaid', 'crypto'])
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.status.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE((self.state / '.lock').stat().st_mode), 0o600)

    def test_failed_atomic_publish_preserves_previous_status(self):
        finance.write_status('ok', 'test', 0, {})
        previous = self.status.read_bytes()
        with patch.object(finance.os, 'replace', side_effect=OSError('synthetic failure')):
            with self.assertRaises(OSError):
                finance.write_status('error', 'test', 1, {})
        self.assertEqual(self.status.read_bytes(), previous)
        self.assertEqual(list(self.state.glob('.status.*.tmp')), [])

    def test_transient_component_failure_retries_once(self):
        script = self.state.parent / 'fixture.py'
        script.write_text('# synthetic fixture\n')
        component_status = self.state.parent / 'component.json'
        def run(*args, **kwargs):
            payload = {'status': 'ok' if run.calls else 'error', 'exit_code': 0 if run.calls else 1}
            component_status.write_text(json.dumps(payload))
            os.utime(component_status, ns=(1, run.calls + 1))
            run.calls += 1
            return type('Result', (), {'returncode': payload['exit_code']})()
        run.calls = 0
        with patch.object(finance.subprocess, 'run', side_effect=run), \
             patch.object(finance.time, 'sleep') as sleep, redirect_stdout(io.StringIO()):
            result = finance.run_component({'name': 'fixture', 'script': script, 'status': component_status})
        self.assertEqual(result, {'status': 'ok', 'exit_code': 0, 'attempts': 2})
        sleep.assert_called_once()


if __name__ == '__main__':
    unittest.main()
