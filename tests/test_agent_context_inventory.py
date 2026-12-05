"""Protect audit coverage and prevent automatic triage from becoming evidence."""

import importlib.util
import hashlib
from pathlib import Path
import unittest
from unittest.mock import patch


SPEC = importlib.util.spec_from_file_location(
    "agent_context_inventory", Path(__file__).resolve().parents[1] / "scripts/agent_context_inventory.py"
)
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)


class InventoryTests(unittest.TestCase):
    def test_hidden_rules_and_skills_are_in_scope(self):
        for path in [".claude/skills/example/SKILL.md", ".cursor/rules/example.mdc",
                     ".codex/rules/default.rules", ".cursorrules", "openclaw/plans/archive/old.md"]:
            with self.subTest(path=path):
                self.assertIsNotNone(inventory.inventory_kind(path))
        self.assertEqual(inventory.inventory_kind(".claude/skills/example/run.py"), "skill_resource")
        self.assertIsNone(inventory.inventory_kind("audit/agent-context/REPORT.md"))

    def test_sensitive_memory_has_metadata_coverage_only(self):
        for path in ["openclaw/workspace/MEMORY.md", "openclaw/workspace/USER.md",
                     ".claude/projects/example/memory/2026-01-01.md"]:
            self.assertTrue(inventory.is_sensitive(path))
        self.assertFalse(inventory.is_sensitive("openclaw/tests/test_memory.py"))

    def test_embedded_prompt_inventory_reports_fields_without_values(self):
        fields = inventory.embedded_fields("openclaw/cron/jobs.json",
            '{"jobs":[{"payload":{"kind":"agentTurn","message":"private instruction"},'
            '"status":{"message":"not an agent prompt"}}]}')
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0]["field"], "$.jobs[0].payload.message")
        self.assertEqual(fields[0]["utf8_bytes"], len("private instruction".encode()))
        self.assertNotIn("private instruction", str(fields))
        self.assertEqual(inventory.inventory_kind("openclaw/cron/jobs.json"), "agent_configuration")

    def test_executable_rules_are_not_mislabeled_as_agent_instructions(self):
        fields = inventory.embedded_fields(".codex/rules/default.rules",
            'prefix_rule(pattern=["git", "diff"], decision="allow", justification="reason")\n')
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0]["kind"], "executable_policy_explanation")

    def test_instruction_emitting_hooks_have_hashed_prompt_inventory(self):
        fields = inventory.embedded_fields(".claude/hooks/activator.sh",
            "#!/bin/bash\ncat << 'EOF'\nRead a skill.\nEOF\n")
        self.assertEqual(len(fields), 1)
        self.assertEqual(fields[0]["kind"], "embedded_prompt")
        self.assertEqual(fields[0]["utf8_bytes"], len("Read a skill.\n".encode()))
        self.assertNotIn("Read a skill.", str(fields))
        self.assertEqual(inventory.inventory_kind(".claude/hooks/activator.sh"), "agent_hook")

    def test_agent_yaml_default_prompts_are_not_lost_among_executable_assets(self):
        path = ".claude/skills/example/agents/openai.yaml"
        fields = inventory.embedded_fields(path,
            'interface:\n  display_name: "Example"\n  short_description: "Summary"\n'
            '  default_prompt: "Use $example to handle this task."\n')
        self.assertEqual(inventory.inventory_kind(path), "agent_configuration")
        self.assertEqual([field["kind"] for field in fields],
                         ["skill_catalog_metadata", "skill_catalog_metadata", "embedded_prompt"])
        self.assertEqual(fields[-1]["field"], "$.interface.default_prompt")
        self.assertNotIn("Use $example", str(fields))
        with self.assertRaisesRegex(ValueError, "unsupported multiline"):
            inventory.embedded_fields(path, "interface:\n  default_prompt: |-\n    Instruction\n")

    def test_executable_examples_and_metadata_are_not_claims(self):
        content = "---\nname: sample\n---\n# Heading\n\nNever leak data.\n\n```sh\necho yes\n```\n"
        spans = list(inventory.segments(content))
        claims = [span for span in spans if span[2] == "claim_candidate"]
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0][:2], (6, 6))
        self.assertEqual(claims[0][3].strip(), "Never leak data.")
        self.assertEqual([span[2] for span in spans],
                         ["frontmatter", "heading_or_separator", "claim_candidate", "code_or_example"])

    def test_multiline_sentence_and_bullets_keep_source_spans(self):
        content = "- One fact spans\n  two lines. Second sentence.\n- Third claim.\n"
        spans = list(inventory.segments(content))
        self.assertEqual(len(spans), 3)
        self.assertEqual(spans[0][:2], (1, 2))
        self.assertEqual(spans[-1][:2], (3, 3))

    def test_bare_ordered_list_marker_is_metadata_not_a_claim(self):
        spans = list(inventory.segments("1.\nCheck an outcome.\n"))
        self.assertEqual([span[2] for span in spans], ["list_marker", "claim_candidate"])

    def test_lexical_match_never_claims_to_verify_code(self):
        for text in ["Never exceed 20 seconds.", "Prefer readable code.", "Use foo() from app.py."]:
            category, reason = inventory.candidate_classification(text)
            self.assertNotEqual(category, "restates_code_or_types")
            self.assertTrue("review" in reason)

    def test_reviewed_file_count_does_not_include_unreviewed_files(self):
        records = [{"path": path, "kind": "document", "bytes": 12,
                    "sensitive_metadata_only": False, "mode": "100644", "git_blob": "abc"}
                   for path in ["one.md", "two.md"]]
        review = {"id": "one", "path": "one.md", "source_excerpt": "Keep it small.",
                  "category": "irreducible_judgment"}
        with patch.object(inventory, "tree", return_value=records), \
             patch.object(inventory, "read_blobs", return_value={"one.md": b"Keep it small.", "two.md": b"Another claim."}), \
             patch.object(inventory.subprocess, "check_output", return_value="test\n"):
            _, candidates, result = inventory.collect("HEAD", [review])
        self.assertEqual(result["summary"]["reviewed_files"], 1)
        self.assertEqual(result["summary"]["reviewed_claims"], 1)
        self.assertTrue(all(c["review_status"] == "unreviewed" for c in candidates))

    def test_ambiguous_review_excerpt_is_rejected(self):
        review = {"id": "one", "path": "one.md", "source_excerpt": "Same.",
                  "category": "irreducible_judgment"}
        with patch.object(inventory, "tree", return_value=[]), \
             patch.object(inventory, "read_blobs", return_value={"one.md": b"Same. Same."}):
            with self.assertRaisesRegex(ValueError, "must match once"):
                inventory.collect("HEAD", [review])

    def test_hashed_range_disambiguates_repeated_text_and_does_not_count_deferred_as_classified(self):
        content = b"Same. Same."
        records = [{"path": "one.md", "kind": "document", "bytes": len(content),
                    "sensitive_metadata_only": False, "mode": "100644", "git_blob": "abc"}]
        review = {"id": "one", "path": "one.md", "source_range": [6, 11],
                  "source_sha256": hashlib.sha256(b"Same.").hexdigest(),
                  "category": None, "review_status": "deferred_external_fact"}
        coverage = {"one.md": {"source_sha256": hashlib.sha256(content).hexdigest(),
                               "status": "full_prose_triage_not_complete_semantic_verification"}}
        with patch.object(inventory, "tree", return_value=records), \
             patch.object(inventory, "read_blobs", return_value={"one.md": content}), \
             patch.object(inventory.subprocess, "check_output", return_value="test\n"):
            output, _, result = inventory.collect("HEAD", [review], coverage)
        self.assertEqual(result["summary"]["review_records"], 1)
        self.assertEqual(result["summary"]["reviewed_claims"], 0)
        self.assertEqual(result["summary"]["deferred_claims"], 1)
        self.assertEqual(result["summary"]["full_prose_triage_files"], 1)
        self.assertEqual(output[0]["reviewed_claims"], 0)
        self.assertEqual(output[0]["deferred_records"], 1)
        self.assertEqual(result["reviews"][0]["source_range"], [6, 11])

    def test_review_ranges_and_file_coverage_cannot_silently_follow_changed_source(self):
        review = {"id": "one", "path": "one.md", "source_range": [0, 5],
                  "source_sha256": hashlib.sha256(b"Wrong").hexdigest(),
                  "category": None, "review_status": "deferred_external_fact"}
        with patch.object(inventory, "tree", return_value=[]), \
             patch.object(inventory, "read_blobs", return_value={"one.md": b"Claim"}):
            with self.assertRaisesRegex(ValueError, "source range hash mismatch"):
                inventory.collect("HEAD", [review])
        records = [{"path": "one.md", "kind": "document", "bytes": 5,
                    "sensitive_metadata_only": False, "mode": "100644", "git_blob": "abc"}]
        with patch.object(inventory, "tree", return_value=records), \
             patch.object(inventory, "read_blobs", return_value={"one.md": b"Claim"}):
            with self.assertRaisesRegex(ValueError, "file coverage hash mismatch"):
                inventory.collect("HEAD", [], {"one.md": {"source_sha256": "stale"}})

    def test_unclassified_claim_requires_an_explicit_deferred_status(self):
        review = {"id": "one", "path": "one.md", "source_excerpt": "Claim",
                  "category": None}
        with patch.object(inventory, "tree", return_value=[]), \
             patch.object(inventory, "read_blobs", return_value={"one.md": b"Claim"}):
            with self.assertRaisesRegex(ValueError, "unsupported category"):
                inventory.collect("HEAD", [review])

    def test_compacted_review_details_require_a_defined_stable_id(self):
        review = {"id": "one", "detail_id": "deferred_v1"}
        with self.assertRaisesRegex(ValueError, "unknown review detail"):
            inventory.validate_review_details([review], {})
        inventory.validate_review_details([review], {
            "deferred_v1": {"claim": "Retained pending verification", "unit": "candidate"}
        })

    def test_additional_prompt_surfaces_do_not_change_frozen_file_universe(self):
        for path in inventory.ADDITIONAL_SURFACES:
            self.assertIsNone(inventory.inventory_kind(path))
        content = '''function formatDynamicContext() {
  return "Historical context only.";
}
function staticPolicy() {
  return ["Private routing value.", "reachy"].join("\\n");
}
const systemPrompt: ["Return safe JSON."].join(" ");
const tool = {description: "Use the exact identifier."};
'''
        fields = inventory.known_typescript_prompt_fields("fixture.ts", content)
        self.assertEqual(len(fields), 4)
        self.assertNotIn("Private routing value", str(fields))
        for field in fields:
            raw = content[field["source_start"]:field["source_end"]]
            self.assertEqual(field["source_sha256"], hashlib.sha256(raw.encode()).hexdigest())
        with self.assertRaisesRegex(ValueError, "declared prompt surface missing"):
            inventory.known_typescript_prompt_fields("fixture.ts", "")


if __name__ == "__main__":
    unittest.main()
