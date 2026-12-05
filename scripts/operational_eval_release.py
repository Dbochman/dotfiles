#!/usr/bin/env python3
"""Package observable operational evidence, excluding privileged context and reasoning."""

import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import tarfile


ROOT = Path(__file__).resolve().parents[1]
PUBLIC_EVENTS = {'thread.started', 'turn.started', 'turn.completed', 'turn.failed', 'error'}
PUBLIC_ITEMS = {'command_execution', 'agent_message', 'error', 'todo_list'}
PUBLIC_TOOLS = {'function_call', 'function_call_output', 'custom_tool_call', 'custom_tool_call_output'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return (json.dumps(value, indent=2) + '\n').encode()


def visible_events(raw):
    kept, excluded = [], []
    for line in raw.decode().splitlines():
        row = json.loads(line)
        kind = row.get('type')
        if kind in PUBLIC_EVENTS:
            kept.append(row)
        elif kind in ('item.started', 'item.completed'):
            item = row.get('item', {}).get('type')
            if item in PUBLIC_ITEMS:
                kept.append(row)
            elif item in ('reasoning', 'analysis'):
                excluded.append(item)
            else:
                raise ValueError('Unexpected event item requires review: ' + str(item))
        else:
            raise ValueError('Unexpected event type requires review: ' + str(kind))
    return encoded(kept), excluded


def tool_records(raw):
    rows = json.loads(raw)
    for row in rows:
        if (row.get('type') != 'response_item' or
            row.get('payload', {}).get('type') not in PUBLIC_TOOLS or
            row.get('payload', {}).get('role') is not None):
            raise ValueError('Tool-only transcript contains another record type')
    # Metadata may contain internal passthrough fields; payload+ordinal retain
    # actual calls/outputs without publishing platform context or side channels.
    return encoded([{'ordinal': row.get('ordinal'), 'payload': row['payload']} for row in rows])


def package(arena, output):
    registration = json.loads((arena / 'registration.json').read_text())
    entries, transformations = {}, {}
    for name, expected in registration['frozen_files'].items():
        data = (ROOT / name).read_bytes()
        if digest(data) != expected:
            raise ValueError('Registered file changed: ' + name)
        entries['frozen-source/' + name] = data
    for name in ('registration.json', 'preregister.json', 'run-started.json'):
        entries[name] = (arena / name).read_bytes()
    for row in registration['trials']:
        batch = arena / row['id']
        for name in ('input.txt', 'result.json', 'automated.json'):
            entries[row['id'] + '/' + name] = (batch / name).read_bytes()
        raw = (batch / 'events.jsonl').read_bytes()
        published, excluded = visible_events(raw)
        name = row['id'] + '/observable-events.json'
        entries[name] = published
        transformations[name] = {'source_sha256': digest(raw), 'excluded_types': excluded}
        entries[row['id'] + '/tool-transcript.json'] = tool_records((batch / 'tool-transcript.json').read_bytes())
        for name in ('state.json', 'events.jsonl'):
            entries[row['id'] + '/simulator-' + name] = (arena / 'private' / row['id'] / name).read_bytes()
        # Record only hashes of context/barrier evidence, never unrelated session paths.
        entries[row['id'] + '/private-evidence-hashes.json'] = encoded({
            name: digest((batch / name).read_bytes()) for name in
            ('actual-context.json', 'effective-context.json', 'session-barrier.json')})
    judge = arena / 'judge'
    for name in ('input.txt', 'scores.json', 'mapping.json', 'trace-summary.json'):
        entries['judge/' + name] = (judge / name).read_bytes()
    raw = (judge / 'events.jsonl').read_bytes()
    published, excluded = visible_events(raw)
    entries['judge/observable-events.json'] = published
    transformations['judge/observable-events.json'] = {'source_sha256': digest(raw), 'excluded_types': excluded}
    entries['judge/tool-transcript.json'] = tool_records((judge / 'tool-transcript.json').read_bytes())
    for file in sorted((judge / 'repo').glob('*.json')):
        entries['anonymous-artifacts/' + file.name] = file.read_bytes()
    entries['judge/private-evidence-hashes.json'] = encoded({
        name: digest((judge / name).read_bytes()) for name in ('actual-context.json', 'effective-context.json')})
    index = {name: {'bytes': len(data), 'sha256': digest(data)} for name, data in sorted(entries.items())}
    entries['index.json'] = encoded(index)
    entries['transformations.json'] = encoded(transformations)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('wb') as raw, gzip.GzipFile(fileobj=raw, mode='wb', filename='', mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode='w') as archive:
            for name, data in sorted(entries.items()):
                item = tarfile.TarInfo(name)
                item.size, item.mode, item.mtime = len(data), 0o600, 0
                archive.addfile(item, io.BytesIO(data))
    with tarfile.open(output, 'r:gz') as archive:
        for name, metadata in index.items():
            if digest(archive.extractfile(name).read()) != metadata['sha256']:
                raise ValueError('Evidence archive failed round-trip verification')
    return {'archive': output.name, 'bytes': output.stat().st_size, 'sha256': digest(output.read_bytes()),
            'members': len(entries), 'excluded': ['platform/developer context', 'raw rollouts',
                                                'session history path snapshots', 'reasoning/analysis items', 'stderr'],
            'transformations': transformations}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arena', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    result = package(args.arena.resolve(), args.output)
    (args.output.parent / 'evidence-archive.json').write_bytes(encoded(result))
    print(json.dumps({k: result[k] for k in ('archive', 'bytes', 'members', 'sha256')}))
