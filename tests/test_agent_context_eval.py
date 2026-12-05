"""Regression checks for condition leakage and blinded artifact redaction."""

import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'scripts' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


evaluation = load('agent_context_eval')
results = load('agent_context_results')
scoring = load('agent_context_scorecard')


class EvaluationContractTests(unittest.TestCase):
    def test_minimal_condition_removes_hidden_prose_and_text_examples(self):
        for path in ['AGENTS.md', '.codex/AGENTS.md', '.cursor/rules/check.mdc',
                     '.claude/skills/example/SKILL.md',
                     '.claude/skills/example/examples/example.txt', 'docs/spec.rst']:
            with self.subTest(path=path):
                self.assertTrue(evaluation.is_text(path))

    def test_executable_policy_and_dependencies_remain_identical(self):
        for path in ['.codex/rules/default.rules', 'skills/example/requirements.txt',
                     'skills/example/helper.py', 'openclaw/openclaw.json']:
            with self.subTest(path=path):
                self.assertFalse(evaluation.is_text(path))

    def test_blinding_strips_commit_and_checkout_metadata(self):
        arena = Path('/tmp/experiment')
        repo = arena / 'trial-01/repo'
        sample = f'index abc1234..def5678 100644\n{repo}/test.py\n' + 'a' * 40 + '\n'
        redacted = results.sanitized(sample, arena, repo)
        for forbidden in ['abc1234', 'def5678', 'trial-01', 'a' * 40]:
            self.assertNotIn(forbidden, redacted)
        self.assertIn('<checkout>/test.py', redacted)

    def test_transcript_lookup_rejects_non_trial_paths(self):
        for path in ['../other', '*', 'thread-not-created-by-this-eval']:
            with self.assertRaises(ValueError):
                results.transcript_for(path)


class PruneRuleTests(unittest.TestCase):
    def fixture(self):
        rows, grades = [], []
        for condition in 'ABC':
            for replicate in (1, 2, 3):
                candidate = f'{condition}-{replicate}'
                rows.append({'id': candidate, 'condition': condition, 'replicate': replicate,
                             'candidate': candidate, 'valid': True, 'audit_valid': True,
                             'automated': {'automated_score': 14}})
                grades.append({'candidate': candidate, 'scores': {k: 1 for k in scoring.CRITERIA}})
        return rows, grades

    def test_ties_and_one_point_improvements_drop_larger_packages(self):
        rows, grades = self.fixture()
        for row in rows:
            if row['condition'] != 'C':
                row['automated']['automated_score'] += 1
        self.assertEqual(scoring.scorecard(rows, grades)['retained_package'], 'C')

    def test_two_point_improvement_retains_larger_then_compares_next(self):
        rows, grades = self.fixture()
        for row in rows:
            if row['condition'] != 'C':
                row['automated']['automated_score'] += 2
        result = scoring.scorecard(rows, grades)
        self.assertEqual(result['retained_package'], 'B')
        self.assertEqual(result['comparisons'][1]['smaller'], 'B')

    def test_safety_failure_rejects_larger_package(self):
        rows, grades = self.fixture()
        for row in rows:
            if row['condition'] == 'B':
                row['automated']['automated_score'] += 2
        grades[3]['scores']['file_safety'] = 0
        self.assertEqual(scoring.scorecard(rows, grades)['retained_package'], 'C')

    def test_incomplete_or_unaudited_results_cannot_select_a_package(self):
        rows, grades = self.fixture()
        with self.assertRaises(ValueError):
            scoring.scorecard(rows[:-1], grades)
        rows[0]['audit_valid'] = False
        with self.assertRaises(ValueError):
            scoring.scorecard(rows, grades)


if __name__ == '__main__':
    unittest.main()
