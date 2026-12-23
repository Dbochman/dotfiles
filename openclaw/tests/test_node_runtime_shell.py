"""Shell runtime routing tests against this rollout's installed runtime."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).parents[2]


class NodeRuntimeShellTests(unittest.TestCase):
    def test_selector_syntax(self):
        subprocess.run(["/bin/zsh", "-n", str(ROOT / "node-runtime.zsh")], check=True)

    def test_selector_is_idempotent(self):
        script = 'source "$1"; first="$PATH"; source "$1"; [[ "$first" == "$PATH" ]]'
        subprocess.run(["/bin/zsh", "-f", "-c", script, "test", str(ROOT / "node-runtime.zsh")], check=True)

    def test_patched_node_keeps_existing_codex_available(self):
        with tempfile.TemporaryDirectory() as home:
            runtimes = Path(home) / ".local/share/openclaw/runtimes"
            old = runtimes / "node-v24.22.1-darwin-arm64/bin"
            new = runtimes / "node-v24.24.0-darwin-arm64/bin"
            for executable in (old / "node", old / "codex", new / "node"):
                executable.parent.mkdir(parents=True, exist_ok=True)
                executable.touch(mode=0o700)
            result = subprocess.run(
                ["/bin/zsh", "-f", "-c",
                 'source "$1"; source "$1"; command -v node; command -v codex',
                 "test", str(ROOT / "node-runtime.zsh")],
                env={"HOME": home, "PATH": "/usr/bin:/bin"},
                capture_output=True, text=True, check=True,
            )
            self.assertEqual(result.stdout.splitlines(), [str(new / "node"), str(old / "codex")])

    def test_interactive_config_uses_shared_selector(self):
        text = (ROOT / "zshrc").read_text()
        self.assertIn('source "$_node_runtime_selector"', text)
        self.assertIn('${${(%):-%N}:A:h}/node-runtime.zsh', text)
        self.assertNotIn('export PATH="/opt/homebrew/opt/node@22/bin:$PATH"', text)


if __name__ == "__main__":
    unittest.main()
