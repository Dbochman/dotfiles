#!/usr/bin/env python3
"""Review every audit payload without printing matching private values."""

import ast
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import tarfile

try:
    from scripts.agent_context_artifacts import read_bytes, read_json, write_json
except ModuleNotFoundError as error:
    if error.name != 'scripts':
        raise
    from agent_context_artifacts import read_bytes, read_json, write_json


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'audit/agent-context'
PATTERNS = {
    'private_key': r'-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----',
    'credential_shape': r'\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,}|sk-(?:ant-[A-Za-z0-9-]{12,}|[A-Za-z0-9]{24,})|AKIA[A-Z0-9]{16})\b',
    'jwt': r'\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\b',
    'privileged_instruction_marker': r'You are an AI assistant accessed via an API|You are Codex, an agent based|<skills_instructions>|# Valid channels:|<multi_agent_role>',
    'email': r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b',
    'ipv4_or_version': r'\b(?:[0-9]{1,3}\.){3}[0-9]{1,3}\b',
    'mac_address': r'\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b',
    'phone': r'(?<!\w)(?:\+1[- .]?)?[2-9][0-9]{2}[- .][0-9]{3}[- .][0-9]{4}(?!\w)',
}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def scan(name, raw):
    text = raw.decode('utf-8')
    matches = []
    for kind, pattern in PATTERNS.items():
        for match in re.finditer(pattern, text):
            value = match.group()
            # This is a public Git SSH transport address, not a personal email.
            disposition = ('public_git_transport_address' if kind == 'email' and value == 'git@github.com'
                           else 'requires_review')
            matches.append({'kind': kind, 'value_sha256': digest(value.encode()),
                            'character_offset': match.start(), 'disposition': disposition})
    suffix = PurePosixPath(name).suffix
    structural = 'utf8_text'
    if suffix == '.json':
        json.loads(text)
        structural = 'parsed_json'
    elif suffix == '.csv':
        rows = list(csv.reader(io.StringIO(text)))
        if rows and any(len(row) != len(rows[0]) for row in rows):
            raise ValueError('Inconsistent CSV columns: ' + name)
        structural = 'parsed_csv'
    elif suffix == '.py':
        ast.parse(text)
        structural = 'parsed_python_without_execution'
    elif suffix == '.sh':
        subprocess.run(['/bin/bash', '-n'], input=raw, capture_output=True, check=True)
        structural = 'parsed_shell_without_execution'
    elif suffix == '.patch':
        if text and not text.startswith('diff --git '):
            raise ValueError('Unexpected patch envelope: ' + name)
        structural = 'diff_envelope'
    return {'path': name, 'bytes': len(raw), 'sha256': digest(raw),
            'structure': structural, 'matches': matches}


def source_constants(path, names):
    module = ast.parse(path.read_text())
    result = {}
    for node in ast.walk(module):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in names and isinstance(node.value, (ast.Constant, ast.Set)):
                    result[target.id] = ast.literal_eval(node.value)
    if set(result) != set(names):
        raise ValueError('Prompt construction constants changed')
    return result


def expected_worker_inputs(registration):
    constants = source_constants(ROOT / 'scripts/agent_context_eval.py', {'MINIMAL', 'DOMAIN', 'COMMON'})
    baseline = registration['baseline']
    names = subprocess.check_output(['git', 'ls-tree', '-rz', baseline], cwd=ROOT)
    skills = []
    for record in names.split(b'\0'):
        if not record:
            continue
        metadata, path = record.split(b'\t', 1)
        path = path.decode()
        if path.endswith('/SKILL.md') and not metadata.startswith(b'120000'):
            skills.append(path)

    def blob(path):
        return subprocess.check_output(['git', 'show', baseline + ':' + path], cwd=ROOT).decode()

    skill_text = {path: blob(path) for path in skills}
    result = {}
    task = read_json(DATA / 'task.json')['prompt']
    for trial in registration['trials']:
        condition = trial['condition']
        injected = '\n\n'.join(
            '<instructions source="' + path + '">\n' +
            (constants['MINIMAL'] if path == 'AGENTS.md' and condition != 'A' else blob(path)) +
            '\n</instructions>' for path in trial['injected_paths'])
        catalog = []
        # prepare() sorts Path objects by components, not whole path strings.
        for path in sorted(skills, key=PurePosixPath):
            if condition == 'C' or condition == 'B' and path not in constants['DOMAIN']:
                continue
            content = skill_text[path]
            front = content.split('---', 2)[1] if content.startswith('---') and len(content.split('---', 2)) == 3 else ''
            description = re.search(r'^description:\s*(.*(?:\n[ \t]+[^\n]+)*)', front, re.M)
            catalog.append(path + ': ' + (description.group(1).strip() if description else ''))
        prompt = constants['COMMON'] + '\n' + injected
        if catalog:
            prompt += '\nAvailable repository skills:\n' + '\n'.join(catalog)
        raw = (prompt + '\nTASK:\n' + task).encode()
        if digest(raw) != trial['prompt_sha256']:
            raise ValueError('Cannot reproduce registered input: ' + trial['id'])
        result[trial['id'] + '/input.txt'] = raw
    return result


def review_archive(path, registration):
    expected = expected_worker_inputs(registration)
    expected['judge/input.txt'] = source_constants(ROOT / 'scripts/agent_context_judge.py', {'prompt'})['prompt'].encode()
    records, transcripts = [], []
    with tarfile.open(path) as archive:
        members = archive.getmembers()
        if len({member.name for member in members}) != len(members):
            raise ValueError('Duplicate archive member')
        for member in members:
            name = PurePosixPath(member.name)
            if not member.isfile() or name.is_absolute() or '..' in name.parts:
                raise ValueError('Unsafe archive member shape')
        if not set(expected).issubset({member.name for member in members}):
            raise ValueError('Archive omits an expected worker or judge input')
        index = json.load(archive.extractfile('index.json'))
        if set(index) != {m.name for m in members if m.name != 'index.json'}:
            raise ValueError('Archive index does not cover every payload')
        for member in members:
            raw = archive.extractfile(member).read()
            if member.name != 'index.json':
                if index[member.name] != {'bytes': len(raw), 'sha256': digest(raw)}:
                    raise ValueError('Archive member integrity mismatch: ' + member.name)
            record = scan(path.name + '::' + member.name, raw)
            if member.name in expected:
                if raw != expected[member.name]:
                    raise ValueError('Input is not the declared repository/task prompt')
                record['input_provenance'] = 'exact_reconstruction_from_tracked_baseline_and_declared_task'
            if member.name.endswith('tool-transcript.json'):
                rows = json.loads(raw)
                counts, calls, outputs = Counter(), set(), set()
                for row in rows:
                    if set(row) != {'ordinal', 'payload'} or not isinstance(row['ordinal'], int):
                        raise ValueError('Unexpected transcript envelope')
                    payload = row['payload']
                    kind = payload['type']
                    counts[kind] += 1
                    keys = {'type', 'id', 'call_id', 'internal_chat_message_metadata_passthrough'}
                    keys |= {'name', 'input', 'status'} if kind == 'custom_tool_call' else {'output'}
                    if kind not in {'custom_tool_call', 'custom_tool_call_output'} or set(payload) != keys:
                        raise ValueError('Transcript contains non-tool or undeclared fields')
                    if set(payload['internal_chat_message_metadata_passthrough']) != {'turn_id', 'create_time'}:
                        raise ValueError('Unexpected internal metadata fields')
                    (calls if kind == 'custom_tool_call' else outputs).add(payload['call_id'])
                if calls != outputs:
                    raise ValueError('Unpaired tool-call/output evidence')
                transcripts.append({'path': member.name, 'records': len(rows), 'types': dict(counts),
                                    'message_role_records': 0, 'internal_metadata_fields': ['turn_id', 'create_time']})
            records.append(record)
    if len(transcripts) != 10:
        raise ValueError('Expected all nine worker transcripts and the judge transcript')
    return records, transcripts


def main():
    registration = read_json(DATA / 'registration.json')
    for name, expected in registration['frozen_files'].items():
        if digest((DATA / name).read_bytes()) != expected:
            raise ValueError('Registered artifact changed')
    records, transcripts = [], []
    for path in sorted(DATA.iterdir()):
        if not path.is_file() or path.name in {'artifact-review.json', 'artifact-hashes.json'}:
            continue
        if path.name == 'ablation-evidence.tar.gz':
            metadata = read_json(DATA / 'evidence-archive.json')
            if path.stat().st_size != metadata['bytes'] or digest(path.read_bytes()) != metadata['sha256']:
                raise ValueError('Archive does not match the original evidence digest')
            archive_records, transcripts = review_archive(path, registration)
            records.extend(archive_records)
        else:
            logical = path.name[:-3] if path.suffix == '.gz' else path.name
            records.append(scan(logical, read_bytes(path)))
    unresolved = sum(hit['disposition'] == 'requires_review' for record in records for hit in record['matches'])
    result = {
        'schema_version': 1, 'purpose': 'Public-release artifact review; no publication performed.',
        'coverage': {'logical_payloads': len(records), 'archive_members': sum('::' in r['path'] for r in records),
                     'bytes_examined': sum(r['bytes'] for r in records), 'transcripts': transcripts,
                     'worker_inputs_reconstructed': 9, 'judge_input_reconstructed': True,
                     'excluded_self_referential_manifests': ['artifact-review.json', 'artifact-hashes.json']},
        'findings': {'unresolved_pattern_matches': unresolved,
                     'privileged_message_bodies_in_transcript_envelopes': 0,
                     'known_false_positive': 'Two email-shaped matches are the public git@github.com transport address in baseline README tool output.'},
        'manual_review': [
            'Reviewed both email-shaped matches in surrounding tool output; neither is a personal contact.',
            'Worker inputs are exactly tracked baseline instruction/catalog bodies plus the registered task; they do not include platform/developer message bodies.',
            'Every archive member is a regular indexed UTF-8 payload; every transcript is paired tool-call/output evidence with only turn-id/time passthrough metadata.',
            'Registry text consists of claim summaries, provenance, ranges/hashes and review dispositions; private MEMORY/USER/IDENTITY bodies are absent from the inventory workflow.',
        ],
        'limitations': [
            'Pattern screening cannot prove absence of arbitrary secrets or sensitive natural-language facts; it supplements structural/provenance review.',
            'Existing public repository paths, experiment identifiers/timestamps, and intentionally injected tracked repository guidance remain in the reproducible evidence.',
            'No private runtime stores, unrelated session logs, credentials or external services were accessed for this review.',
            'This artifact review does not attest every file in the repository or any future changed artifact. It does not authorize publication.',
        ],
        'payloads': records,
    }
    write_json(DATA / 'artifact-review.json', result)
    print(json.dumps({'logical_payloads': len(records), 'unresolved_matches': unresolved,
                      'archive_members': result['coverage']['archive_members']}))
    if unresolved:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
