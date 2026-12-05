#!/usr/bin/env python3
"""Lossless, deterministic storage for large agent-context audit artifacts."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import tempfile


ROOT = Path(__file__).resolve().parents[1]
COMPRESSED_ARTIFACTS = (
    'claims-file-coverage.json', 'claims-review-source.json', 'claims-reviewed.json',
    'document-claims.json', 'file-exposure.csv',
    'inventory-supporting-document-claims.json', 'openclaw-archived-plan-claims.json',
    'openclaw-imported-skill-creator-claims.json', 'openclaw-skill-claims.json',
    'openclaw-skill-reference-claims.json', 'supplemental-claims.json',
    'supplemental-samsung-claims.json',
)
PRESERVED_ARTIFACTS = (
    'preregister.json', 'registration.json', 'task.json', 'probes.py',
    'scorecard.json', 'scorecard.csv', 'trial-results.json', 'judge-scores.json',
    'judge-audit.json', 'transcript-audit.json', 'baseline-probes.json',
    'ablation-evidence.tar.gz', 'evidence-archive.json',
)


def sha256(payload):
    return hashlib.sha256(payload).hexdigest()


def artifact_path(path):
    """Resolve a logical filename without silently choosing a stale duplicate."""
    path = Path(path)
    if path.suffix == '.gz':
        return path
    compressed = path.with_name(path.name + '.gz')
    if path.exists() and compressed.exists():
        raise ValueError('Ambiguous plain/compressed artifact: ' + path.name)
    return compressed if compressed.exists() else path


def exists(path):
    return artifact_path(path).is_file()


def read_bytes(path):
    selected = artifact_path(path)
    payload = selected.read_bytes()
    return gzip.decompress(payload) if selected.suffix == '.gz' else payload


def read_text(path):
    return read_bytes(path).decode('utf-8')


def read_json(path):
    return json.loads(read_text(path))


def gzip_bytes(payload):
    result = io.BytesIO()
    with gzip.GzipFile(filename='', mode='wb', fileobj=result, mtime=0, compresslevel=9) as stream:
        stream.write(payload)
    return result.getvalue()


def atomic_write(path, payload):
    path = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name + '.', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path, value):
    selected = artifact_path(path)
    payload = (json.dumps(value, indent=2) + '\n').encode()
    atomic_write(selected, gzip_bytes(payload) if selected.suffix == '.gz' else payload)


def compress(path):
    path = Path(path)
    if path.suffix == '.gz':
        raise ValueError('Pass the logical uncompressed filename')
    selected = artifact_path(path)
    payload = read_bytes(selected)
    compressed = gzip_bytes(payload)
    destination = path.with_name(path.name + '.gz')
    if selected == path:
        atomic_write(destination, compressed)
        # Verify the on-disk round trip before removing the original bytes.
        try:
            if gzip.decompress(destination.read_bytes()) != payload:
                raise ValueError('Compression round trip failed: ' + path.name)
        except Exception:
            destination.unlink()
            raise
        path.unlink()
    elif selected.read_bytes() != compressed:
        raise ValueError('Existing compression is not deterministic: ' + path.name)
    return {'logical_name': path.name, 'storage_name': destination.name,
            'uncompressed_bytes': len(payload), 'uncompressed_sha256': sha256(payload),
            'compressed_bytes': len(compressed), 'compressed_sha256': sha256(compressed)}


def compact(directory):
    directory = Path(directory)
    manifest_path = directory / 'artifact-compaction.json'
    if manifest_path.exists():
        manifest = read_json(manifest_path)
    else:
        originals = [p for p in directory.iterdir() if p.is_file()]
        manifest = {
            'schema_version': 1,
            'method': 'gzip level 9, mtime 0, empty filename; exact original UTF-8 bytes retained',
            'before_files': len(originals),
            'before_bytes': sum(p.stat().st_size for p in originals),
            'preserved_sha256': {name: sha256((directory / name).read_bytes()) for name in PRESERVED_ARTIFACTS},
        }
    for name, expected in manifest['preserved_sha256'].items():
        if sha256((directory / name).read_bytes()) != expected:
            raise ValueError('Preserved experiment artifact changed: ' + name)
    manifest['artifacts'] = [compress(directory / name) for name in COMPRESSED_ARTIFACTS]
    manifest['compressed_artifacts_before_bytes'] = sum(r['uncompressed_bytes'] for r in manifest['artifacts'])
    manifest['compressed_artifacts_after_bytes'] = sum(r['compressed_bytes'] for r in manifest['artifacts'])
    write_json(manifest_path, manifest)
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory', type=Path, default=ROOT / 'audit/agent-context')
    args = parser.parse_args()
    result = compact(args.directory)
    print(json.dumps({k: result[k] for k in ['before_files', 'before_bytes',
                                            'compressed_artifacts_before_bytes',
                                            'compressed_artifacts_after_bytes']}))
