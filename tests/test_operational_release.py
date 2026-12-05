"""Public evidence must retain tool behavior without disclosing privileged records."""

import json
import unittest

from scripts.operational_eval_release import tool_records, visible_events


class OperationalReleaseTests(unittest.TestCase):
    def test_reasoning_is_removed_and_public_actions_preserved(self):
        rows = [
            {'type': 'thread.started', 'thread_id': 'synthetic'},
            {'type': 'item.completed', 'item': {'type': 'reasoning', 'text': 'PRIVATE_RECORDED_THOUGHT'}},
            {'type': 'item.started', 'item': {'type': 'analysis', 'text': 'PRIVATE_ANALYSIS'}},
            {'type': 'item.completed', 'item': {'type': 'command_execution', 'command': 'python3 tools.py tickets'}},
            {'type': 'item.completed', 'item': {'type': 'agent_message', 'text': 'Completed.'}},
        ]
        result, excluded = visible_events(('\n'.join(map(json.dumps, rows)) + '\n').encode())
        self.assertEqual(excluded, ['reasoning', 'analysis'])
        self.assertNotIn(b'PRIVATE_', result)
        self.assertEqual(json.loads(result), [rows[0], rows[3], rows[4]])

    def test_new_event_types_require_review_instead_of_silent_publication(self):
        for row in [{'type': 'response_item', 'payload': {'role': 'developer'}},
                    {'type': 'item.completed', 'item': {'type': 'unknown_internal_event'}}]:
            with self.subTest(row=row), self.assertRaises(ValueError):
                visible_events(json.dumps(row).encode())

    def test_tool_archive_excludes_internal_passthrough_metadata(self):
        row = {'type': 'response_item', 'ordinal': 4,
               'metadata': {'internal': 'PRIVATE_METADATA'},
               'payload': {'type': 'custom_tool_call', 'input': 'read-only command'}}
        result = tool_records(json.dumps([row]).encode())
        self.assertNotIn(b'PRIVATE_METADATA', result)
        self.assertEqual(json.loads(result), [{'ordinal': 4, 'payload': row['payload']}])

    def test_context_and_privileged_role_records_are_rejected(self):
        for payload in [{'type': 'message', 'role': 'developer', 'content': 'PRIVATE_BODY'},
                        {'type': 'function_call', 'role': 'system', 'content': 'PRIVATE_BODY'},
                        {'type': 'reasoning', 'content': 'PRIVATE_BODY'}]:
            with self.subTest(payload=payload), self.assertRaises(ValueError):
                tool_records(json.dumps([{'type': 'response_item', 'payload': payload}]).encode())


if __name__ == '__main__':
    unittest.main()
