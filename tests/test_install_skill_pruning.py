"""Synthetic installer fixtures; never touch installed agent configuration."""

from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / 'install.sh'


class ManagedSkillPruningTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='skill-pruning-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.source = self.root / 'repository/skills'
        self.target = self.root / 'installed/skills'
        self.source.mkdir(parents=True)
        self.target.mkdir(parents=True)

    def prune(self, *, dry_run=False, target=None, fail_unlink=False):
        script = '\n'.join((
            'source "$1"',
            'DRY_RUN="$4"',
            'rm() { return 23; }' if fail_unlink else ':',
            'prune_stale_managed_symlinks "$2" "$3"',
            'result=$?',
            'printf "prune_status=%s;installer_status=%s\\n" "$result" "$EXIT_CODE"',
            'exit "$result"',
        ))
        return subprocess.run(
            ['/bin/bash', '--noprofile', '--norc', '-c', script, 'pruning-test',
             str(INSTALLER), str(target or self.target), str(self.source),
             'true' if dry_run else 'false'],
            capture_output=True, text=True, timeout=5,
            env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'},
        )

    def test_only_exact_deleted_same_name_link_is_removed_idempotently(self):
        link = self.target / 'retired'
        link.symlink_to(self.source / 'retired')
        for _ in range(2):
            result = self.prune()
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(link.is_symlink())

    def test_dry_run_previews_without_unlinking(self):
        link = self.target / 'retired'
        link.symlink_to(self.source / 'retired')
        before = link.lstat()
        result = self.prune(dry_run=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Would remove stale managed symlink:', result.stdout)
        self.assertEqual(link.lstat().st_ino, before.st_ino)
        self.assertEqual(link.readlink(), self.source / 'retired')

    def test_live_managed_links_and_local_copies_are_preserved(self):
        (self.source / 'live').mkdir()
        (self.target / 'live').symlink_to(self.source / 'live')
        for name in ('local-copy', 'custom-file'):
            if name == 'local-copy':
                (self.target / name).mkdir()
                (self.target / name / 'SKILL.md').write_text('custom skill\n')
            else:
                (self.target / name).write_text('custom file\n')
        result = self.prune()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.target / 'live').is_symlink())
        self.assertEqual((self.target / 'local-copy/SKILL.md').read_text(), 'custom skill\n')
        self.assertEqual((self.target / 'custom-file').read_text(), 'custom file\n')

    def test_unknown_aliases_nested_targets_and_path_escapes_are_preserved(self):
        links = {
            'external': str(self.root / 'elsewhere/missing'),
            'prefix-collision': str(self.source) + '-other/missing',
            'alias': str(self.source / 'different-name'),
            'nested': str(self.source / 'nested/child'),
            'traversal': str(self.source) + '/../elsewhere/missing',
            'relative': '../../repository/skills/relative',
        }
        for name, target in links.items():
            (self.target / name).symlink_to(target)
        result = self.prune()
        self.assertEqual(result.returncode, 0, result.stderr)
        for name, target in links.items():
            self.assertTrue((self.target / name).is_symlink(), name)
            self.assertEqual(str((self.target / name).readlink()), target, name)

    def test_broken_source_link_is_not_assumed_deleted(self):
        (self.source / 'external-skill').symlink_to(self.root / 'unavailable-source')
        link = self.target / 'external-skill'
        link.symlink_to(self.source / 'external-skill')
        result = self.prune()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(link.is_symlink())

    def test_symlinked_installation_directory_is_not_traversed(self):
        alias = self.root / 'custom-install-root'
        alias.symlink_to(self.target)
        link = self.target / 'retired'
        link.symlink_to(self.source / 'retired')
        result = self.prune(target=alias)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(link.is_symlink())
        self.assertTrue(alias.is_symlink())

    def test_unlink_failure_is_not_reported_as_success(self):
        link = self.target / 'retired'
        link.symlink_to(self.source / 'retired')
        result = self.prune(fail_unlink=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('installer_status=1', result.stdout)
        self.assertNotIn('Removed stale managed symlink:', result.stdout)
        self.assertTrue(link.is_symlink())


if __name__ == '__main__':
    unittest.main()
