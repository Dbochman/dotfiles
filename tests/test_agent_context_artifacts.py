"""Compression must preserve evidence bytes and remain readable by audit tools."""

import gzip
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts import agent_context_artifacts as artifacts
from scripts import review_agent_context_artifacts as review


class ArtifactTests(unittest.TestCase):
    def test_exact_bytes_round_trip_and_deterministic_header(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'claims.json'
            original = b'{"unicode": "\xe2\x86\x92", "space":  1}\r\n'
            path.write_bytes(original)
            record = artifacts.compress(path)
            compressed = Path(directory, record['storage_name']).read_bytes()
            self.assertFalse(path.exists())
            self.assertEqual(artifacts.read_bytes(path), original)
            self.assertEqual(gzip.decompress(compressed), original)
            self.assertEqual(compressed, artifacts.gzip_bytes(original))
            self.assertEqual(compressed[4:8], b'\0' * 4)
            self.assertEqual(compressed[3] & 8, 0)  # No original pathname.
            self.assertEqual(record['uncompressed_sha256'], artifacts.sha256(original))
            self.assertEqual(artifacts.compress(path), record)

    def test_json_writer_preserves_compressed_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'claims.json'
            path.write_text('[{"id":"first"}]\n')
            artifacts.compress(path)
            rows = [{'id': 'first', 'range': [3, 9]}, {'id': 'second'}]
            artifacts.write_json(path, rows)
            self.assertEqual(artifacts.read_json(path), rows)
            self.assertFalse(path.exists())
            self.assertTrue(artifacts.exists(path))

    def test_plain_and_compressed_duplicates_require_explicit_resolution(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'claims.json'
            path.write_bytes(b'[]')
            path.with_name(path.name + '.gz').write_bytes(artifacts.gzip_bytes(b'[1]'))
            with self.assertRaisesRegex(ValueError, 'Ambiguous'):
                artifacts.read_json(path)

    def test_failed_verification_preserves_original_without_bad_duplicate(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'claims.json'
            path.write_bytes(b'[{"preserve":true}]')
            with patch.object(artifacts, 'gzip_bytes', return_value=b'corrupt'):
                with self.assertRaises(gzip.BadGzipFile):
                    artifacts.compress(path)
            self.assertEqual(path.read_bytes(), b'[{"preserve":true}]')
            self.assertFalse(path.with_name(path.name + '.gz').exists())

    def test_compaction_preserves_registered_evidence_and_rejects_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in artifacts.COMPRESSED_ARTIFACTS + artifacts.PRESERVED_ARTIFACTS:
                (root / name).write_bytes((name + '\n').encode())
            expected = {name: (root / name).read_bytes() for name in artifacts.PRESERVED_ARTIFACTS}
            first = artifacts.compact(root)
            self.assertEqual(artifacts.compact(root), first)
            self.assertEqual({name: (root / name).read_bytes() for name in expected}, expected)
            (root / 'task.json').write_bytes(b'changed task')
            with self.assertRaisesRegex(ValueError, 'Preserved experiment artifact changed'):
                artifacts.compact(root)

    def test_review_reports_finding_locations_without_reproducing_values(self):
        synthetic = 'ghp_' + 'X' * 35
        result = review.scan('fixture.json', json.dumps({'candidate': synthetic}).encode())
        self.assertEqual(result['matches'][0]['kind'], 'credential_shape')
        self.assertEqual(result['matches'][0]['disposition'], 'requires_review')
        self.assertNotIn(synthetic, json.dumps(result))
        marker = review.scan('fixture.txt', b'<multi_agent_role>')
        self.assertEqual(marker['matches'][0]['kind'], 'privileged_instruction_marker')

    def test_review_distinguishes_public_transport_and_structural_errors(self):
        result = review.scan('fixture.txt', b'git clone git@github.com:example/repo.git')
        self.assertEqual(result['matches'][0]['disposition'], 'public_git_transport_address')
        with self.assertRaisesRegex(ValueError, 'Inconsistent CSV'):
            review.scan('fixture.csv', b'one,two\nonly-one\n')


if __name__ == '__main__':
    unittest.main()
