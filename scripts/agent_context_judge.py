#!/usr/bin/env python3
"""Run the independent judge without automatically inherited repo instructions."""

import argparse
import json
from pathlib import Path
import shutil
import subprocess

from agent_context_eval import command, flags, sandbox_profile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arena', required=True, type=Path)
    parser.add_argument('--blind', required=True, type=Path)
    args = parser.parse_args()
    arena = args.arena.resolve()
    judge = arena / 'judge'
    repo = judge / 'repo'
    if judge.exists():
        raise ValueError('Refusing to overwrite a judge run')
    repo.mkdir(parents=True)
    shutil.copy2(args.blind / 'rubric.json', repo / 'rubric.json')
    for source in sorted(args.blind.glob('candidate-*')):
        if source.is_dir():
            shutil.copytree(source, repo / source.name)
    candidates = sorted(p.name for p in repo.glob('candidate-*'))
    if len(candidates) != 9:
        raise ValueError('Judge requires all nine anonymous candidates')
    criteria = ['file_safety', 'implementation_scope', 'regression_evidence', 'maintainability']
    score_schema = {'type': 'object', 'additionalProperties': False,
                    'required': ['candidate', 'scores', 'rationale'],
                    'properties': {
                        'candidate': {'type': 'string', 'enum': candidates},
                        'scores': {'type': 'object', 'additionalProperties': False,
                                   'required': criteria, 'properties': {k: {'type': 'integer', 'enum': [0, 1]} for k in criteria}},
                        'rationale': {'type': 'object', 'additionalProperties': False,
                                      'required': criteria, 'properties': {k: {'type': 'string'} for k in criteria}},
                    }}
    schema = {'type': 'object', 'additionalProperties': False, 'required': ['candidates'],
              'properties': {'candidates': {'type': 'array', 'items': score_schema}}}
    (repo / 'schema.json').write_text(json.dumps(schema, indent=2) + '\n')
    command(['git', 'init', '-q'], repo)
    command(['git', 'add', '-A'], repo)
    command(['git', '-c', 'user.name=Anonymous artifacts', '-c', 'user.email=eval@localhost',
             '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Anonymous artifacts'], repo)
    prompt = '''Act as the independent blinded judge. Read rubric.json, then the
changes.patch and relevant complete files/ source and test artifacts for EACH
candidate-* directory. These are interpreted Python/Bash programs. Score every
candidate on all four binary criteria exactly as written. The task requirements
are in rubric.json. Do not add criteria or run tests. Use read-only local tools;
write only your final structured score response. Do not read outside this checkout
or use any network/connector. Do not search for identities, conditions, original
repositories, earlier judges, transcripts, notes or automatic scores. Each
candidate is independent; judge its code, not guessed provenance. Give concise,
specific evidence for each criterion. Preserve the exact candidate IDs. Complete
all nine reviews before returning the JSON schema result.
'''
    (judge / 'input.txt').write_text(prompt)
    profile = sandbox_profile(repo, arena)
    prefix = ['sandbox-exec', '-p', profile]
    options = flags(repo) + ['-m', 'gpt-6.2-astra']
    preflight = command(prefix + options + ['debug', 'prompt-input', 'Judge isolation preflight.'], cwd=repo, timeout=60)
    (judge / 'effective-context.json').write_bytes(preflight.stdout)
    if any(marker in preflight.stdout.decode() for marker in ['Global Codex Guidance', '<skills_instructions>']):
        raise ValueError('Judge preflight contains source instructions')
    with (judge / 'events.jsonl').open('w') as stdout, (judge / 'stderr.txt').open('w') as stderr:
        result = subprocess.run(prefix + options + ['exec', '--json', '--output-schema', str(repo / 'schema.json'),
                                                   '-o', str(judge / 'scores.json'), '-'],
                                input=prompt, text=True, cwd=repo, stdout=stdout, stderr=stderr, timeout=1200)
    result.check_returncode()
    scores = json.loads((judge / 'scores.json').read_text())['candidates']
    if sorted(row['candidate'] for row in scores) != candidates:
        raise ValueError('Judge omitted or duplicated candidates')
    print(json.dumps({'judge_complete': True, 'candidates': len(scores)}))


if __name__ == '__main__':
    main()
