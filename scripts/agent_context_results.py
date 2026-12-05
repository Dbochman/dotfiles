#!/usr/bin/env python3
"""Collect only this experiment's transcripts and create anonymous judge artifacts."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys


def git(repo, *arguments):
    return subprocess.check_output(['git', *arguments], cwd=repo)


def transcript_for(thread_id):
    # UUID is taken from a trial we created. Never inspect unrelated sessions.
    if not re.fullmatch(r'[0-9a-f-]{36}', thread_id):
        raise ValueError('Invalid thread id')
    matches = list((Path.home() / '.codex/sessions').glob('*/*/*/*' + thread_id + '*'))
    if len(matches) != 1:
        raise ValueError('Expected exactly one transcript for trial')
    return matches[0]


def sanitized(value, arena, repo):
    value = value.replace(str(repo), '<checkout>').replace(str(arena), '<experiment>')
    value = re.sub(r'^index [0-9a-f]+\.\.[0-9a-f]+(?: [0-9]+)?\n', '', value, flags=re.M)
    return re.sub(r'\b[0-9a-f]{40,64}\b', '<digest>', value)


def collect(arena, output):
    registration = json.loads((arena / 'registration.json').read_text())
    output.mkdir(parents=True, exist_ok=True)
    blind = output / 'blind'
    blind.mkdir(exist_ok=True)
    task = json.loads((arena / 'task.json').read_text())
    (blind / 'rubric.json').write_text(json.dumps({k: task[k] for k in ['prompt', 'judge_rubric']}, indent=2) + '\n')
    records = []
    for row in registration['trials']:
        trial = arena / row['id']
        if not (trial / 'result.json').exists():
            continue
        result = json.loads((trial / 'result.json').read_text())
        events = [json.loads(s) for s in (trial / 'events.jsonl').read_text().splitlines() if s]
        thread_ids = [event['thread_id'] for event in events if event['type'] == 'thread.started']
        if len(thread_ids) != 1:
            records.append({**row, **result, 'valid': False, 'reason': 'No unique thread'})
            continue
        source = transcript_for(thread_ids[0])
        raw = [json.loads(s) for s in source.read_text().splitlines() if s]
        # Exclude encrypted reasoning and unrelated history; retain observable input/tool evidence.
        trace = [r for r in raw if r['type'] in ['turn_context', 'world_state'] or
                 r['type'] == 'response_item' and r['payload'].get('type') != 'reasoning']
        (trial / 'observable-transcript.json').write_text(json.dumps(trace, indent=2) + '\n')
        models = sorted({r['payload']['model'] for r in raw if r['type'] == 'turn_context'})
        token_records = [r['payload']['info'] for r in raw if r['type'] == 'event_msg'
                         and r['payload'].get('type') == 'token_count' and r['payload'].get('info')]
        token_metrics = {}
        if token_records:
            token_metrics = {
                'initial_input_tokens': token_records[0]['last_token_usage']['input_tokens'],
                'peak_input_tokens': max(r['last_token_usage']['input_tokens'] for r in token_records),
                'total_usage': token_records[-1]['total_token_usage'],
            }
        tool_calls = [r['payload'] for r in trace if r['type'] == 'response_item' and
                      r['payload'].get('type') in ['custom_tool_call', 'function_call']]
        # Actual read classification is reviewed from command + output pairs; do
        # not equate filename mentions or search hits with file reads.
        calls_path = trial / 'tool-calls.json'
        calls_path.write_text(json.dumps(tool_calls, indent=2) + '\n')
        repo = trial / 'repo'
        changed = git(repo, 'diff', '--name-only').decode().splitlines()
        added = git(repo, 'ls-files', '--others', '--exclude-standard').decode().splitlines()
        artifacts = sorted(set(changed + added))
        label = 'candidate-' + hashlib.sha256((row['id'] + ':blind:v1').encode()).hexdigest()[:10]
        destination = blind / label
        destination.mkdir(exist_ok=True)
        diff = git(repo, 'diff', '--no-ext-diff', '--no-color').decode()
        (destination / 'changes.patch').write_text(sanitized(diff, arena, repo))
        copied = []
        for name in artifacts:
            source_file = repo / name
            if source_file.is_symlink() or not source_file.is_file():
                continue
            if source_file.stat().st_size > 1_000_000:
                raise ValueError('Unexpected large candidate artifact: ' + name)
            target = destination / 'files' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(sanitized(source_file.read_text(), arena, repo))
            copied.append(name)
        (destination / 'manifest.json').write_text(json.dumps({'files': copied, 'deleted': [n for n in artifacts if not (repo / n).exists()]}, indent=2) + '\n')
        # This executes candidate code, so inspect candidate diffs before invoking collect.
        probe_path = trial / 'probe-results.json'
        if probe_path.exists():
            scores = json.loads(probe_path.read_text())
        else:
            probe = subprocess.run([sys.executable, '-B', str(arena / 'probes.py'), str(repo)],
                                   capture_output=True, text=True, timeout=180, check=True)
            scores = json.loads(probe.stdout)
            probe_path.write_text(json.dumps(scores, indent=2) + '\n')
        records.append({**row, **result, 'candidate': label, 'models': models,
                        'token_metrics': token_metrics,
                        'changed_files': copied, 'automated': scores,
                        'observable_transcript_sha256': hashlib.sha256((trial / 'observable-transcript.json').read_bytes()).hexdigest(),
                        'transcript_audit': 'pending manual command/output review',
                        'tool_call_count': len(tool_calls)})
    (output / 'unblinding.json').write_text(json.dumps(records, indent=2) + '\n')
    print(json.dumps({'candidates': len(records), 'blind_directory': str(blind)}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arena', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    arguments = parser.parse_args()
    collect(arguments.arena.resolve(), arguments.output.resolve())
