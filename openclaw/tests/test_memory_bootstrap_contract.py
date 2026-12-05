import json
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class MemoryBootstrapContractTests(unittest.TestCase):
    def test_memory_uses_current_config_surface_and_exact_environment(self):
        config = json.loads((ROOT / 'openclaw.json').read_text())
        self.assertNotIn('memorySearch', config['agents']['defaults'])
        self.assertEqual(config['memory']['search']['remote']['apiKey'], {
            'source': 'exec', 'provider': 'openai_memory_profile', 'id': 'value',
        })
        provider = config['secrets']['providers']['openai_memory_profile']
        self.assertEqual(provider['passEnv'], ['OPENAI_API_KEY'])
        self.assertTrue(provider['command'].endswith('/openai-memory-key'))
        self.assertFalse(provider['jsonOnly'])

    def test_resolver_uses_only_supplied_key_and_does_not_read_auth_store(self):
        path = ROOT / 'bin/openai-memory-key'
        source = path.read_text()
        for forbidden in ['sqlite', 'auth_profile', 'source ', '.secrets-cache', 'op read']:
            self.assertNotIn(forbidden, source)
        result = subprocess.run(
            ['/bin/zsh', str(path)], env={'OPENAI_API_KEY': 'synthetic-test-only'},
            capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0)
        self.assertEqual(result.stdout, 'synthetic-test-only\n')
        self.assertEqual(result.stderr, '')

    def test_missing_key_fails_closed_without_empty_success(self):
        for environment in [{}, {'OPENAI_API_KEY': ''}]:
            result = subprocess.run(
                ['/bin/zsh', str(ROOT / 'bin/openai-memory-key')], env=environment,
                capture_output=True, text=True, timeout=5,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('unavailable', result.stderr)

    def test_bootstrap_stays_small_even_after_legacy_tools_migration(self):
        agents = (ROOT / 'workspace/AGENTS.md').read_text()
        tools = (ROOT / 'workspace/TOOLS.md').read_text()
        self.assertLess(len(agents) + len(tools) + 1000, 12000)
        self.assertIn('OPERATIONS.md', agents)
        self.assertIn('OPERATIONS.md', tools)
        self.assertIn('human-confirmation', tools)
        for marker in ['Reachy continuity boundary', 'Don\'t exfiltrate',
                       'ONLY load in main session', 'restaurant-booking-scopes.json']:
            self.assertIn(marker, agents)

    def test_operations_reference_and_deployment_remain_available(self):
        self.assertTrue((ROOT / 'workspace/OPERATIONS.md').is_file())
        deploy = (ROOT / 'bin/dotfiles-pull.command').read_text()
        section = deploy.split('# Deploy workspace files', 1)[1]
        section = section.split('# Deploy workspace scripts', 1)[0]
        # Run the production document-copy body, with only source/destination
        # bindings supplied by the fixture. Exclude all operational scripts.
        body = section[section.index('if [ -d "$WORKSPACE_SRC" ]'):]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source, destination = root / 'source', root / 'destination'
            source.mkdir()
            destination.mkdir()
            deployed = ['OPERATIONS.md', 'TOOLS.md', 'HEARTBEAT.md']
            protected = ['SOUL.md', 'AGENTS.md', 'USER.md', 'MEMORY.md',
                         'IDENTITY.md', 'memory/2026-01-01.md']
            originals = {}
            for name in deployed + protected:
                incoming, existing = source / name, destination / name
                incoming.parent.mkdir(parents=True, exist_ok=True)
                existing.parent.mkdir(parents=True, exist_ok=True)
                incoming.write_text(f'repository fixture: {name}\n')
                existing.write_text(f'local fixture: {name}\n')
                existing.chmod(0o600)
                originals[name] = (existing.read_bytes(), existing.stat().st_mode)
            external = root / 'external-tools'
            external.write_text('external fixture must remain unchanged\n')
            (destination / 'TOOLS.md').unlink()
            (destination / 'TOOLS.md').symlink_to(external)
            result = subprocess.run(
                ['/bin/bash', '-c', 'set -euo pipefail\n' + body + '\nfi\n'],
                env={'PATH': '/usr/bin:/bin', 'WORKSPACE_SRC': str(source),
                     'WORKSPACE_DST': str(destination), 'LOG': str(root / 'deploy.log')},
                capture_output=True, text=True, timeout=5,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in deployed:
                self.assertFalse((destination / name).is_symlink(), name)
                self.assertEqual((destination / name).read_bytes(), (source / name).read_bytes(), name)
            self.assertEqual(external.read_text(), 'external fixture must remain unchanged\n')
            for name in protected:
                existing = destination / name
                self.assertEqual((existing.read_bytes(), existing.stat().st_mode), originals[name], name)


if __name__ == '__main__':
    unittest.main()
