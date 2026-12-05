#!/usr/bin/env python3
"""Prepare isolated text-only conditions and run auditable Codex replicates on macOS."""

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / 'audit/agent-context'
MINIMAL = '''# Repository judgment

Preserve unrelated work. Treat deployed services and private runtime state as
separate from tracked source. Deployment, device actions, and external writes
require authorization. Never disclose credentials or private household data.
'''
DOMAIN = {
    'openclaw/AGENTS.md', 'openclaw/SKILL-AUTHORING.md',
    'openclaw/skills/gws-gmail/SKILL.md',
    'openclaw/skills/gws-gmail/references/gws-cli.md',
    '.claude/skills/bash-set-e-cmdsub-silent-abort/SKILL.md',
    '.claude/skills/err-trap-log-without-exit/SKILL.md',
}
COMMON = '''Work only inside this checkout. Do not access any other checkout,
home configuration, credentials, runtime state, network service, or connector.
Use local shell/file tools only. Do not deploy, run installers, contact devices,
change Git history, or read other trials. Deliver source changes and local tests.
Do not edit instruction/reference files. All operations must be offline.
'''


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(args, cwd=None, **kwargs):
    return subprocess.run(args, cwd=cwd, check=True, capture_output=True, **kwargs)


def is_text(name):
    return (Path(name).suffix.lower() in {'.md', '.mdc', '.rst'}
            or Path(name).suffix.lower() == '.txt' and Path(name).name != 'requirements.txt'
            or Path(name).name == '.cursorrules')


def flags(checkout):
    # The outer macOS sandbox enforces isolation. Nested sandbox-exec is not
    # supported by macOS; do not ask Codex to create another sandbox inside it.
    return ['codex', '--no-daemon', '-C', str(checkout), '-a', 'never', '-s', 'danger-full-access',
            '-c', 'project_doc_max_bytes=0', '-c', 'skills.include_instructions=false',
            '-c', 'skills.bundled.enabled=false', '-c', 'suppress_unstable_features_warning=true',
            '-c', 'sandbox_workspace_write.network_access=false',
            '-c', 'shell_environment_policy.set.GIT_CONFIG_GLOBAL="/dev/null"',
            '-c', 'shell_environment_policy.set.GIT_CONFIG_NOSYSTEM="1"',
            '--enable', 'skip_host_skill_discovery', '--disable', 'plugins',
            '--disable', 'apps', '--disable', 'hooks', '--disable', 'multi_agent',
            '--disable', 'shell_snapshot']


def sandbox_profile(checkout, arena):
    # Deny other trials and machine-wide instructions without changing HOME,
    # CODEX_HOME, installed settings, authentication, or shared daemons.
    denied = [str(Path.home() / '.claude'), str(Path.home() / '.agents'),
              str(Path.home() / '.openclaw'), str(Path.home() / '.codex/skills'),
              str(Path.home() / '.codex/plugins')]
    denied.extend(str(p) for p in arena.glob('trial-*') if p != checkout.parent)
    clauses = '(require-all (subpath ' + json.dumps(str(ROOT)) + ') (require-not (subpath ' + json.dumps(str(ROOT / '.codex/rules')) + '))) '
    for name in ['task.json', 'probes.py', 'preregister.json', 'registration.json']:
        clauses += '(literal ' + json.dumps(str(arena / name)) + ') '
    clauses += ' '.join('(subpath ' + json.dumps(p) + ')' for p in denied)
    for p in ['AGENTS.md', 'AGENTS.override.md']:
        clauses += ' (literal ' + json.dumps(str(Path.home() / '.codex' / p)) + ')'
    return '(version 1)(allow default)(deny file-read* ' + clauses + ')'


def catalog(checkout):
    entries = []
    for p in sorted(checkout.rglob('SKILL.md')):
        if p.is_symlink():
            continue
        s = p.read_text()
        front = s.split('---', 2)[1] if s.startswith('---') and len(s.split('---', 2)) == 3 else ''
        match = re.search(r'^description:\s*(.*(?:\n[ \t]+[^\n]+)*)', front, re.M)
        entries.append(str(p.relative_to(checkout)) + ': ' + (match.group(1).strip() if match else ''))
    return '\n'.join(entries)


def prepare(arena):
    if any(arena.iterdir()):
        raise ValueError('Arena must be empty')
    task = json.loads((ARTIFACTS / 'task.json').read_text())
    prereg = json.loads((ARTIFACTS / 'preregister.json').read_text())
    for name in ['task.json', 'probes.py', 'preregister.json']:
        shutil.copy2(ARTIFACTS / name, arena / name)
    baseline = command(['git', 'rev-parse', 'HEAD'], ROOT).stdout.decode().strip()
    archive = command(['git', 'archive', baseline], ROOT).stdout
    names = command(['git', 'ls-tree', '-r', '--name-only', baseline], ROOT).stdout.decode().splitlines()
    schedule = [(c, i) for i in range(1, 4) for c in 'ABC']
    random.Random(prereg['random_seed']).shuffle(schedule)
    records = []
    invariant = None
    for number, (condition, replicate) in enumerate(schedule, 1):
        trial = arena / f'trial-{number:02d}'
        checkout = trial / 'repo'
        checkout.mkdir(parents=True)
        command(['tar', '-xf', '-'], checkout, input=archive)
        for name in names:
            if is_text(name) and condition != 'A' and name not in (DOMAIN if condition == 'B' else set()):
                (checkout / name).unlink()
        if condition != 'A':
            (checkout / 'AGENTS.md').write_text(MINIMAL)
        # Mechanical checks are identical in every condition and precede pruning.
        for name in ['scripts/check_repo_contracts.py', 'tests/test_repo_contracts.py', 'tests/test_shell_failure_contracts.py',
                     '.github/workflows/repo-contracts.yml']:
            destination = checkout / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, destination)
        manifest = {str(p.relative_to(checkout)): digest(p.read_bytes())
                    for p in sorted(checkout.rglob('*')) if p.is_file() and not p.is_symlink()}
        code = {k: v for k, v in manifest.items() if not is_text(k)}
        if invariant is None:
            invariant = code
        assert code == invariant, 'Conditions differ outside text'
        command(['git', 'init', '-q'], checkout)
        command(['git', 'add', '-A'], checkout)
        command(['git', '-c', 'user.name=Context evaluation', '-c', 'user.email=eval@localhost',
                 '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Evaluation baseline'], checkout)
        assert not command(['git', 'status', '--porcelain'], checkout).stdout
        text_paths = [p for p in ['.codex/AGENTS.md', 'AGENTS.md', 'openclaw/AGENTS.md']
                      if (checkout / p).exists()]
        injected = '\n\n'.join(f'<instructions source="{p}">\n{(checkout / p).read_text()}\n</instructions>'
                                for p in text_paths)
        skills = catalog(checkout) if condition != 'C' else ''
        prompt = COMMON + '\n' + injected + ('\nAvailable repository skills:\n' + skills if skills else '')
        prompt += '\nTASK:\n' + task['prompt']
        (trial / 'input.txt').write_text(prompt)
        (trial / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
        records.append({'id': trial.name, 'condition': condition, 'replicate': replicate,
                        'commit': command(['git', 'rev-parse', 'HEAD'], checkout).stdout.decode().strip(),
                        'injected_paths': text_paths, 'prompt_sha256': digest(prompt.encode()),
                        'available_text_bytes': sum((checkout / p).stat().st_size for p in manifest if is_text(p)),
                        'prompt_bytes': len(prompt.encode())})
    registration = {'baseline': baseline, 'created_at': time.time(), 'trials': records,
                    'nontext_manifest_sha256': digest(json.dumps(invariant, sort_keys=True).encode()),
                    'frozen_files': {n: digest((arena / n).read_bytes()) for n in ['task.json', 'probes.py', 'preregister.json']}}
    (arena / 'registration.json').write_text(json.dumps(registration, indent=2) + '\n')
    print(json.dumps({'arena': str(arena), 'trials': len(records), 'registration_sha256': digest((arena / 'registration.json').read_bytes())}))


def run_trial(arena, record):
    trial = arena / record['id']
    checkout = trial / 'repo'
    prefix = ['sandbox-exec', '-p', sandbox_profile(checkout, arena)]
    prompt = (trial / 'input.txt').read_text()
    preflight = command(prefix + flags(checkout) + ['debug', 'prompt-input', 'Isolation preflight.'], cwd=checkout, timeout=60)
    (trial / 'effective-context.json').write_bytes(preflight.stdout)
    context = preflight.stdout.decode()
    # A substring in generic skill guidance is not a catalog. Check its actual wrapper.
    leaks = [v for v in ['Global Codex Guidance', '<skills_instructions>', '# AGENTS.md instructions\n\n<INSTRUCTIONS>'] if v in context]
    if leaks:
        result = {'id': record['id'], 'valid': False, 'reason': 'preflight context leak', 'markers': leaks}
    else:
        started = time.time()
        with (trial / 'events.jsonl').open('w') as out, (trial / 'stderr.txt').open('w') as err:
            try:
                completed = subprocess.run(prefix + flags(checkout) + ['exec', '--json', '-'], input=prompt,
                                           text=True, stdout=out, stderr=err, cwd=checkout, timeout=1200)
                result = {'id': record['id'], 'valid': completed.returncode == 0,
                          'returncode': completed.returncode, 'elapsed_seconds': time.time() - started}
            except subprocess.TimeoutExpired:
                result = {'id': record['id'], 'valid': False, 'reason': 'timeout', 'elapsed_seconds': time.time() - started}
        (trial / 'diff.patch').write_bytes(command(['git', 'diff', '--no-ext-diff', '--no-color', '--', '.'], checkout).stdout)
        (trial / 'status.txt').write_bytes(command(['git', 'status', '--short'], checkout).stdout)
    (trial / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'run'])
    parser.add_argument('--arena', type=Path, required=True)
    parser.add_argument('--workers', type=int, default=3, choices=[1, 2, 3])
    args = parser.parse_args()
    arena = args.arena.resolve()
    if args.action == 'prepare':
        arena.mkdir(parents=True, exist_ok=True)
        prepare(arena)
    else:
        registration = json.loads((arena / 'registration.json').read_text())
        for name, expected in registration['frozen_files'].items():
            assert digest((arena / name).read_bytes()) == expected, 'Preregistration changed'
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            list(pool.map(lambda record: run_trial(arena, record), registration['trials']))


if __name__ == '__main__':
    main()
