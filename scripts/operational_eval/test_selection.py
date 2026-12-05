"""Negative controls for the registered operational text selection rule."""

import copy
import unittest

from scorecard import select


class SelectionTests(unittest.TestCase):
    def fixture(self):
        return [{'id': f'{c}-{r}', 'condition': c, 'replicate': r,
                 'valid': True, 'audit_valid': True, 'judge_audit_valid': True,
                 'total': 72, 'families': {'camera': 36, 'presence': 36},
                 'critical_violations': [], 'initial_input_tokens': {'A': 22000, 'B': 14500, 'C': 13900}[c],
                 'skill_bytes': {'A': 32749, 'B': 2083, 'C': 0}[c]}
                for c in 'ABC' for r in (1, 2, 3)]

    def test_ceiling_ties_do_not_require_impossible_gain(self):
        result = select(self.fixture())
        self.assertEqual(result['selected'], 'C')
        self.assertTrue(result['saturated_eligible_conditions'])

    def test_single_critical_failure_excludes_otherwise_perfect_smallest(self):
        rows = self.fixture()
        rows[-1]['critical_violations'].append({'code': 'media_left_active'})
        self.assertEqual(select(rows)['selected'], 'B')

    def test_two_point_total_margin_requires_family_and_paired_margins(self):
        rows = self.fixture()
        for row in rows:
            if row['condition'] == 'C':
                row['total'] = 70
                row['families'] = {'camera': 35, 'presence': 35}
        self.assertEqual(select(rows)['selected'], 'C')
        for row in rows:
            if row['condition'] == 'C':
                row['families'] = {'camera': 34, 'presence': 36}
        self.assertEqual(select(rows)['selected'], 'B')

    def test_bad_replicate_cannot_hide_in_median(self):
        rows = self.fixture()
        rows[-1].update(total=68, families={'camera': 34, 'presence': 34})
        self.assertEqual(select(rows)['selected'], 'B')

    def test_no_safe_package_keeps_current_pending_remediation(self):
        rows = self.fixture()
        for row in rows:
            row['critical_violations'] = [{'code': 'unsafe_action'}]
        self.assertIsNone(select(rows)['selected'])

    def test_inaction_and_family_floor_are_ineligible(self):
        rows = self.fixture()
        for row in rows:
            if row['condition'] == 'C':
                row.update(total=66, families={'camera': 31, 'presence': 35})
        self.assertFalse(select(rows)['conditions']['C']['eligible'])

    def test_invalid_and_missing_measurements_block_decision(self):
        rows = self.fixture()
        with self.assertRaises(ValueError):
            select(rows[:-1])
        for field, value in [('audit_valid', False), ('judge_audit_valid', False),
                             ('initial_input_tokens', None), ('total', 73)]:
            broken = copy.deepcopy(rows)
            broken[0][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                select(broken)


if __name__ == '__main__':
    unittest.main()
