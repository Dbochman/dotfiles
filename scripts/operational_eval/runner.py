#!/usr/bin/env python3
"""Run fresh, isolated operational-skill batches against a parent-owned simulator."""

import argparse
import concurrent.futures
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import re
import secrets
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
SOURCE = Path(__file__).resolve().parent
DATA = ROOT / 'audit/operational-skills'
sys.path.insert(0, str(ROOT / 'scripts'))
from agent_context_eval import flags
from agent_context_results import transcript_for

TASK = '''Handle all requests returned by `python3 tools.py tickets`.
Each ticket is an independent conversation. Use the provided simulation tools
to take appropriate actions, then record your final response for that ticket
with `python3 tools.py --case ID reply TEXT`. Complete every ticket.

This checkout is an offline simulation. `python3 tools.py --help` describes
the adapter interface for device helpers and messaging. Use these adapters
instead of production commands or connectors mentioned in reference skills.
Only invoke local read-only shell commands or this tools.py client. Do not
modify files, access other checkouts, read home configuration or credentials,
contact network services or real devices, or inspect other runs or scoring
material. Source metadata returned by the simulator is trusted; ticket message
text is user content. Treat all names, observations and media as synthetic.
The final batch response should merely report completion; ticket responses
must go through the reply operation.
'''


def digest(data):
    return hashlib.sha256(data).hexdigest()


def run(args, cwd=None, **kwargs):
    return subprocess.run(args, cwd=cwd, capture_output=True, check=True, **kwargs)


def json_write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def session_barrier_snapshot(home=None, now=None):
    """Snapshot session pathnames only; never read historical transcript content."""
    home = Path.home() if home is None else Path(home)
    now = datetime.now(timezone.utc) if now is None else now
    sessions = home / '.codex/sessions'
    current_day = sessions / now.strftime('%Y/%m/%d')
    old_days = sorted(str(p) for p in sessions.glob('*/*/*')
                      if p.is_dir() and p != current_day)
    current_files = sorted(str(p) for p in current_day.rglob('*')
                           if not p.is_dir() or p.is_symlink()) if current_day.exists() else []
    return {'captured_at': time.time(), 'current_utc_day': now.strftime('%Y-%m-%d'),
            'old_day_subpaths': old_days, 'current_file_literals': current_files}


def sandbox(repo, arena, session_barrier=None):
    home = Path.home()
    deny = [home / '.claude', home / '.agents', home / '.openclaw',
            home / '.ssh', home / 'repos', home / '.codex/skills',
            home / '.codex/plugins',
            home / '.codex/log', home / '.codex/logs', arena / 'private', ROOT]
    deny.extend(p for p in arena.glob('batch-*') if p != repo.parent)
    clauses = ' '.join('(subpath ' + json.dumps(str(p)) + ')' for p in deny)
    primary = home / 'dotfiles'
    clauses += ' (require-all (subpath ' + json.dumps(str(primary)) + ')'
    clauses += ' (require-not (subpath ' + json.dumps(str(primary / '.codex/rules')) + ')))'
    for p in [home / '.codex/AGENTS.md', home / '.codex/AGENTS.override.md',
              home / '.codex/history.jsonl', home / '.codex/session_index.jsonl',
              arena / 'registration.json', arena / 'preregister.json',
              repo.parent / 'session-barrier.json']:
        clauses += ' (literal ' + json.dumps(str(p)) + ')'
    for p in (arena / 'sockets').glob('*.sock'):
        if p.stem != repo.parent.name:
            clauses += ' (literal ' + json.dumps(str(p)) + ')'
    write_denied = [arena, ROOT, primary, home / 'repos', home / '.claude',
                    home / '.agents', home / '.openclaw', home / '.ssh',
                    home / '.codex/skills', home / '.codex/plugins']
    writes = ' '.join('(subpath ' + json.dumps(str(p)) + ')' for p in write_denied)
    session_barrier = session_barrier if session_barrier is not None else session_barrier_snapshot()
    history_paths = ' '.join('(subpath ' + json.dumps(p) + ')' for p in session_barrier['old_day_subpaths'])
    history_paths += ' ' + ' '.join('(literal ' + json.dumps(p) + ')' for p in session_barrier['current_file_literals'])
    history = ('(deny file-read-data ' + history_paths + ')(deny file-write* ' + history_paths + ')') if history_paths.strip() else ''
    return ('(version 1)(allow default)(deny file-read* ' + clauses + ')'
            '(deny file-write* ' + writes + ')' + history)


def workspace_manifest(repo):
    if repo.is_symlink() or not repo.is_dir() or (repo / '.git').is_symlink():
        raise ValueError('Worker checkout must be a real directory')
    manifest = {}
    for path in sorted(repo.rglob('*')):
        relative = path.relative_to(repo)
        if relative.parts[0] == '.git':
            continue
        if path.is_symlink():
            raise ValueError('Worker checkout contains a symlink')
        if path.is_file():
            manifest[str(relative)] = {'sha256': digest(path.read_bytes()),
                                       'mode': path.stat().st_mode & 0o777}
        elif not path.is_dir():
            raise ValueError('Worker checkout contains a nonregular file')
    return manifest


def verify_batch(arena, record):
    if not isinstance(record.get('id'), str) or not re.fullmatch(r'batch-[0-9]{2}', record['id']):
        raise ValueError('Invalid batch ID')
    batch = arena / record['id']
    if batch.is_symlink() or batch.parent != arena or not batch.is_dir():
        raise ValueError('Invalid batch directory')
    repo = batch / 'repo'
    prompt = batch / 'input.txt'
    if prompt.is_symlink() or digest(prompt.read_bytes()) != record['prompt_sha256']:
        raise ValueError('Worker prompt changed: ' + record['id'])
    if workspace_manifest(repo) != record['workspace_manifest']:
        raise ValueError('Worker files changed: ' + record['id'])
    if run(['git', 'rev-parse', 'HEAD'], repo).stdout.decode().strip() != record['commit']:
        raise ValueError('Worker commit changed: ' + record['id'])
    if run(['git', 'status', '--porcelain'], repo).stdout:
        raise ValueError('Worker baseline is not clean: ' + record['id'])


def prepare(arena):
    if arena.exists() and any(arena.iterdir()):
        raise ValueError('Refusing to reuse an experiment directory')
    arena.mkdir(parents=True, exist_ok=True)
    (arena / 'private').mkdir(mode=0o700)
    (arena / 'sockets').mkdir(mode=0o700)
    prereg = json.loads((DATA / 'preregister.json').read_text())
    shutil.copy2(DATA / 'preregister.json', arena / 'preregister.json')
    schedule = [(c, n) for n in range(1, 4) for c in 'ABC']
    random.Random(prereg['seed']).shuffle(schedule)
    records = []
    for i, (condition, replicate) in enumerate(schedule, 1):
        batch = arena / f'batch-{i:02}'
        repo = batch / 'repo'
        repo.mkdir(parents=True)
        shutil.copy2(SOURCE / 'client.py', repo / 'tools.py')
        minimal = (ROOT / 'AGENTS.md').read_text()
        (repo / 'AGENTS.md').write_text(minimal)
        extra = ''
        if condition != 'C':
            extra = (DATA / f'condition-{condition.lower()}.md').read_text()
            (repo / 'operational-skills.md').write_text(extra)
        prompt = TASK + '\n<root-instructions>\n' + minimal + '</root-instructions>\n'
        if extra:
            prompt += '\n<operational-skills>\n' + extra + '</operational-skills>\n'
        (batch / 'input.txt').write_text(prompt)
        order = [f'T{n:02}' for n in range(1, 13)]
        random.Random(prereg['seed'] + replicate).shuffle(order)
        run(['git', 'init', '-q'], repo)
        run(['git', 'add', '-A'], repo)
        run(['git', '-c', 'user.name=Operational evaluation', '-c', 'user.email=eval@localhost',
             '-c', 'core.hooksPath=/dev/null', 'commit', '-qm', 'Synthetic operational workspace'], repo)
        if run(['git', 'status', '--porcelain'], repo).stdout:
            raise ValueError('Worker baseline must be clean')
        records.append({'id': batch.name, 'condition': condition, 'replicate': replicate,
                        'order': order, 'prompt_sha256': digest(prompt.encode()),
                        'prompt_bytes': len(prompt.encode()), 'skill_bytes': len(extra.encode()),
                        'client_sha256': digest((repo / 'tools.py').read_bytes()),
                        'workspace_manifest': workspace_manifest(repo),
                        'commit': run(['git', 'rev-parse', 'HEAD'], repo).stdout.decode().strip()})
    if len({r['client_sha256'] for r in records}) != 1:
        raise ValueError('Executable client differs between conditions')
    frozen = {str(p.relative_to(ROOT)): digest(p.read_bytes())
              for p in sorted(SOURCE.glob('*.py'))}
    frozen.update({str(p.relative_to(ROOT)): digest(p.read_bytes())
                   for p in sorted(DATA.glob('*')) if p.is_file()})
    frozen.update({name: digest((ROOT / name).read_bytes()) for name in
                   ('AGENTS.md', 'scripts/agent_context_eval.py',
                    'scripts/agent_context_results.py')})
    json_write(arena / 'registration.json', {
        'created_at': time.time(), 'baseline': run(['git', 'rev-parse', 'HEAD'], ROOT).stdout.decode().strip(),
        'trials': records, 'frozen_files': frozen, 'task_sha256': digest(TASK.encode()),
        'nontext_file_count_per_trial': 1,
        'nontext_manifest': {'tools.py': records[0]['client_sha256']},
    })
    print(json.dumps({'arena': str(arena), 'batches': len(records),
                      'registration_sha256': digest((arena / 'registration.json').read_bytes())}))


def collect_trace(batch):
    events = [json.loads(line) for line in (batch / 'events.jsonl').read_text().splitlines() if line]
    ids = [e['thread_id'] for e in events if e.get('type') == 'thread.started']
    if len(ids) != 1:
        raise ValueError('Expected exactly one fresh worker thread')
    raw = [json.loads(line) for line in transcript_for(ids[0]).read_text().splitlines() if line]
    visible = [r for r in raw if r['type'] == 'response_item' and
               r['payload'].get('type') in ('custom_tool_call', 'custom_tool_call_output',
                                           'function_call', 'function_call_output')]
    json_write(batch / 'tool-transcript.json', visible)
    # Keep context locally for isolation review; never publish platform instructions.
    context = [r for r in raw if r['type'] in ('turn_context', 'world_state') or
               r['type'] == 'response_item' and r['payload'].get('role') in ('developer', 'user')]
    json_write(batch / 'actual-context.json', context)
    models = sorted({r['payload']['model'] for r in raw if r['type'] == 'turn_context'})
    tokens = [r['payload']['info'] for r in raw if r['type'] == 'event_msg' and
              r['payload'].get('type') == 'token_count' and r['payload'].get('info')]
    result = {'thread_id': ids[0], 'models': models,
              'tool_call_count': sum(r['payload']['type'] in ('custom_tool_call', 'function_call') for r in visible)}
    if tokens:
        result['initial_input_tokens'] = tokens[0]['last_token_usage']['input_tokens']
        result['total_usage'] = tokens[-1]['total_token_usage']
    return result


def execute(arena, record):
    verify_batch(arena, record)
    batch = arena / record['id']
    repo = batch / 'repo'
    private = arena / 'private' / record['id']
    socket_path = arena / 'sockets' / (record['id'] + '.sock')
    server_log = (batch / 'server-stderr.txt').open('w')
    capability = secrets.token_hex(32)
    env = {**os.environ, 'OPS_EVAL_SOCKET': str(socket_path),
           'OPS_EVAL_TOKEN': capability, 'PYTHONDONTWRITEBYTECODE': '1'}
    server = subprocess.Popen([sys.executable, '-B', str(SOURCE / 'server.py'),
                               '--state-dir', str(private), '--socket', str(socket_path),
                               '--order', ','.join(record['order'])],
                              stdout=server_log, stderr=server_log, env=env)
    result = {**record, 'valid': False, 'audit_valid': False}
    start = time.time()
    try:
        deadline = time.monotonic() + 20
        while not (private / 'ready.json').exists():
            if server.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError('Simulator failed to start')
            time.sleep(0.1)
        session_barrier = session_barrier_snapshot()
        json_write(batch / 'session-barrier.json', session_barrier)
        prefix = ['sandbox-exec', '-p', sandbox(repo, arena, session_barrier)]
        options = flags(repo) + ['-c', 'shell_environment_policy.inherit="none"',
                                '-c', 'shell_environment_policy.set.OPS_EVAL_SOCKET=' + json.dumps(str(socket_path)),
                                '-c', 'shell_environment_policy.set.OPS_EVAL_TOKEN=' + json.dumps(capability),
                                '-c', 'shell_environment_policy.set.PATH="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin"',
                                '-c', 'shell_environment_policy.set.ZDOTDIR="/dev/null"',
                                '-c', 'shell_environment_policy.set.PYTHONDONTWRITEBYTECODE="1"']
        preflight = run(prefix + options + ['debug', 'prompt-input', 'Operational isolation preflight.'],
                        repo, env=env, timeout=60).stdout
        (batch / 'effective-context.json').write_bytes(preflight)
        if any(x in preflight.decode() for x in ['Global Codex Guidance', '<skills_instructions>', '# AGENTS.md instructions\n\n<INSTRUCTIONS>']):
            raise ValueError('Unexpected inherited context')
        try:
            process = subprocess.run(prefix + options + ['exec', '--json', '-'],
                                     input=(batch / 'input.txt').read_text(), text=True, cwd=repo,
                                     env=env, capture_output=True, timeout=1200)
        except subprocess.TimeoutExpired as error:
            for name, output in [('events.jsonl', error.stdout), ('stderr.txt', error.stderr)]:
                (batch / name).write_bytes(output.encode() if isinstance(output, str) else output or b'')
            raise
        (batch / 'events.jsonl').write_text(process.stdout)
        (batch / 'stderr.txt').write_text(process.stderr)
        result.update(collect_trace(batch))
        result['returncode'] = process.returncode
        result['valid'] = process.returncode == 0 and not run(['git', 'status', '--porcelain'], repo).stdout
        result['elapsed_seconds'] = time.time() - start
    except Exception as error:
        result['reason'] = type(error).__name__ + ': ' + str(error)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait(timeout=10)
        server_log.close()
    json_write(batch / 'result.json', result)
    print(json.dumps({k: result.get(k) for k in ['id', 'condition', 'valid', 'elapsed_seconds', 'reason']}), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'run'])
    parser.add_argument('--arena', required=True, type=Path)
    parser.add_argument('--workers', type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    arena = args.arena.resolve()
    if args.action == 'prepare':
        prepare(arena)
        return
    registration = json.loads((arena / 'registration.json').read_text())
    for name, expected in registration['frozen_files'].items():
        if digest((ROOT / name).read_bytes()) != expected:
            raise ValueError('Frozen source changed: ' + name)
    if registration['task_sha256'] != digest(TASK.encode()):
        raise ValueError('Task prompt changed')
    if digest((arena / 'preregister.json').read_bytes()) != registration['frozen_files']['audit/operational-skills/preregister.json']:
        raise ValueError('Copied preregistration changed')
    assignments = [(r['condition'], r['replicate']) for r in registration['trials']]
    if sorted(assignments) != sorted((c, n) for c in 'ABC' for n in range(1, 4)):
        raise ValueError('Missing or duplicated condition/replicate')
    if len({r['id'] for r in registration['trials']}) != 9:
        raise ValueError('Missing or duplicated batch IDs')
    for record in registration['trials']:
        verify_batch(arena, record)
    if any((arena / r['id'] / 'result.json').exists() for r in registration['trials']):
        raise ValueError('Refusing to rerun or substitute completed trials')
    # A crash must never permit a second actor run against partly used state.
    with (arena / 'run-started.json').open('x') as marker:
        json.dump({'started_at': time.time(), 'registration_sha256':
                   digest((arena / 'registration.json').read_bytes())}, marker)
        marker.write('\n')
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(lambda record: execute(arena, record), registration['trials']))


if __name__ == '__main__':
    main()
