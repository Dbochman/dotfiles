"""The generated log catalog must reflect source metadata without running jobs."""

import importlib.util
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('launchagent_catalog', ROOT / 'scripts/launchagent_catalog.py')
catalog = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = catalog
SPEC.loader.exec_module(catalog)


class CatalogTests(unittest.TestCase):
    def test_paths_come_from_metadata_and_program_is_never_run(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'openclaw/launchagents'
            source.mkdir(parents=True)
            marker = root / 'must-not-exist'
            path = source / 'example.plist'
            data = {'Label': 'example', 'ProgramArguments': ['/usr/bin/touch', str(marker)],
                    'StandardOutPath': '/fixture/output.log', 'StandardErrorPath': '/dev/null'}
            path.write_bytes(plistlib.dumps(data))
            row, = catalog.catalog(root)
            self.assertEqual(row.stdout, '/fixture/output.log')
            self.assertEqual(row.stderr, '/dev/null')
            data['StandardOutPath'] = '/fixture/changed.log'
            path.write_bytes(plistlib.dumps(data))
            self.assertEqual(catalog.catalog(root)[0].stdout, '/fixture/changed.log')
            self.assertFalse(marker.exists())

    def test_links_and_wrong_types_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / 'openclaw/launchagents'
            source.mkdir(parents=True)
            path = source / 'example.plist'
            path.symlink_to(root / 'private-runtime.plist')
            with self.assertRaises(ValueError):
                catalog.catalog(root)
            path.unlink()
            path.write_bytes(plistlib.dumps({'Label': 'example', 'StandardOutPath': []}))
            with self.assertRaises(ValueError):
                catalog.catalog(root)


if __name__ == '__main__':
    unittest.main()
