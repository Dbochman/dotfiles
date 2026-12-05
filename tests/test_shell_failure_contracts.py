"""Offline failure-path probes; deployer coverage ends at its post-pull boundary."""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
DEPLOYER = ROOT / 'openclaw/bin/dotfiles-pull.command'


class BashFailureSemanticsTests(unittest.TestCase):
    def run_bash(self, source):
        return subprocess.run(
            ['/bin/bash', '-c', source], capture_output=True, text=True,
            env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'}, timeout=5,
        )

    def test_log_only_err_trap_preserves_errexit(self):
        result = self.run_bash('''set -e
trap 'echo logged >&2' ERR
/bin/bash -c 'exit 7'
echo downstream
''')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, 'logged\n')

    def test_set_plus_e_does_not_suppress_explicit_exit_from_trap(self):
        result = self.run_bash('''set +e
trap 'exit 23' ERR
false
echo downstream
''')
        self.assertEqual(result.returncode, 23)
        self.assertEqual(result.stdout, '')

    def test_empty_err_trap_does_not_cancel_errexit(self):
        result = self.run_bash('''set -e
trap '' ERR
/bin/bash -c 'exit 7'
echo downstream
''')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, '')

    def test_failed_command_substitution_assignment_reaches_caller_as_failure(self):
        result = self.run_bash('''set -euo pipefail
answer() { printf 'details'; return 7; }
INFO=$(answer)
echo downstream
''')
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout, '')
        self.assertEqual(result.stderr, '')

    def test_conditional_assignment_preserves_failure_status_and_output(self):
        result = self.run_bash('''set -euo pipefail
answer() { printf 'failure details'; return 7; }
if INFO=$(answer); then
  echo unexpected-success
else
  status=$?
  printf 'status=%s;output=%s\n' "$status" "$INFO"
fi
''')
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, 'status=7;output=failure details\n')


class DotfilesPullFailureBoundaryTests(unittest.TestCase):
    """Execute the actual preflight/pull/guard slice with downstream command spies.

    Node attestation and the deployment body are deliberately outside this fixture.
    The positive control proves that the injected downstream spies are reachable.
    """

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo = self.root / 'checkout'
        self.repo.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.log = self.root / 'deployer.log'
        self.calls = self.root / 'calls'
        source = DEPLOYER.read_text(encoding='utf-8')
        start = 'set -euo pipefail\n'
        end = '\nGATEWAY_APP_WRAPPER='
        self.assertIn(start, source)
        self.assertIn(end, source)
        self.prefix = source[source.index(start):source.index(end)]
        self.command('git', '''#!/bin/bash
printf 'git:%s\n' "$*" >> "$TEST_CALLS"
case "$1 $2" in
  'status --porcelain')
    case "$TEST_DIRTY" in
      clean) ;;
      dirty) printf ' M fixture\n' ;;
      conflicted) printf 'UU fixture\n' ;;
      *) exit 90 ;;
    esac
    ;;
  'stash list')
    if [ -f "$TEST_STASH_MARKER" ]; then printf 'stash@{0}: fixture\n'; fi
    ;;
  'stash push') /usr/bin/touch "$TEST_STASH_MARKER" ;;
  'stash pop') exit "$TEST_POP_STATUS" ;;
  'stash drop'|'checkout --theirs') ;;
  'pull --ff-only') printf 'synthetic pull result\n'; exit "$TEST_PULL_STATUS" ;;
  *) exit 91 ;;
esac
''')
        for command in ('cp', 'rsync', 'launchctl'):
            self.command(command, '#!/bin/bash\nprintf "downstream:' + command + '\\n" >> "$TEST_CALLS"\n')

    def command(self, name, source):
        path = self.bin / name
        path.write_text(source)
        path.chmod(0o700)

    def run_boundary(self, *, pull_status, dirty='clean', pop_status=0):
        result = subprocess.run(
            ['/bin/bash', '-c', self.prefix + '\ncp source destination\nrsync source destination\nlaunchctl bootstrap synthetic\n'],
            cwd=self.repo, capture_output=True, text=True, timeout=5,
            env={
                'PATH': str(self.bin) + ':/usr/bin:/bin', 'LC_ALL': 'C',
                'REPO': str(self.repo), 'LOG': str(self.log),
                'TEST_CALLS': str(self.calls),
                'TEST_STASH_MARKER': str(self.root / 'stash'),
                'TEST_PULL_STATUS': str(pull_status), 'TEST_DIRTY': dirty,
                'TEST_POP_STATUS': str(pop_status),
            },
        )
        calls = self.calls.read_text().splitlines() if self.calls.exists() else []
        log = self.log.read_text() if self.log.exists() else ''
        return result, calls, log

    def test_failed_clean_pull_blocks_every_downstream_spy(self):
        result, calls, log = self.run_boundary(pull_status=128)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('git:pull --ff-only origin main', calls)
        self.assertFalse(any(call.startswith('downstream:') for call in calls))
        self.assertIn('ABORT: git pull failed (exit=128)', log)

    def test_failed_dirty_pull_blocks_deployment_after_stash_restore(self):
        result, calls, log = self.run_boundary(pull_status=1, dirty='dirty')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('git:stash pop', calls)
        self.assertFalse(any(call.startswith('downstream:') for call in calls))
        self.assertIn('ABORT: git pull failed (exit=1)', log)

    def test_failed_pull_still_blocks_after_stash_pop_failure(self):
        result, calls, log = self.run_boundary(pull_status=128, dirty='dirty', pop_status=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('git:stash pop', calls)
        self.assertFalse(any(call.startswith('downstream:') for call in calls))
        self.assertIn('ABORT: git pull failed (exit=128)', log)

    def test_unresolved_merge_blocks_pull_and_deployment(self):
        result, calls, log = self.run_boundary(pull_status=0, dirty='conflicted')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(call.startswith('git:pull') or call.startswith('downstream:') for call in calls))
        self.assertIn('ABORT: unresolved merge state', log)

    def test_successful_pull_reaches_all_downstream_spies(self):
        result, calls, log = self.run_boundary(pull_status=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([call for call in calls if call.startswith('downstream:')],
                         ['downstream:cp', 'downstream:rsync', 'downstream:launchctl'])
        self.assertNotIn('ABORT', log)


if __name__ == '__main__':
    unittest.main()
