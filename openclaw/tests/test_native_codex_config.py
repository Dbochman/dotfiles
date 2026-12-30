"""Protect the Astra native-runtime route from authored transport overrides."""

import json
import unittest
from pathlib import Path


class NativeCodexConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((Path(__file__).parents[1] / "openclaw.json").read_text())
        self.defaults = self.config["agents"]["defaults"]
        self.models = {model["id"]: model for model in self.config["models"]["providers"]["openai"]["models"]}

    def test_primary_is_astra_6_3(self):
        self.assertEqual(self.defaults["model"]["primary"], "openai/gpt-6.3-astra")
        self.assertEqual(self.defaults["thinkingDefault"], "medium")

    def test_astra_retains_explicit_native_runtime(self):
        for model_id in ("gpt-6-astra", "gpt-6.3-astra"):
            with self.subTest(model=model_id):
                binding = self.defaults["models"][f"openai/{model_id}"]
                self.assertEqual(binding["agentRuntime"]["id"], "codex")
                self.assertEqual(self.models[model_id]["agentRuntime"]["id"], "codex")

    def test_astra_has_no_authored_transport_compatibility_override(self):
        for model_id in ("gpt-6-astra", "gpt-6.3-astra"):
            with self.subTest(model=model_id):
                model = self.models[model_id]
                self.assertEqual(model["compat"], {"supportsReasoningEffort": True})
                self.assertFalse(model.get("headers"))
                self.assertFalse(model.get("params"))


if __name__ == "__main__":
    unittest.main()
