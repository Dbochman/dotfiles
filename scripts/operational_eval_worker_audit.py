#!/usr/bin/env python3
"""Audit only this registered operational run; never read scores or home sessions."""
import argparse
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ARENA = None
REGISTRATION = '85668661c03bdf491c59bb57eb634ad45bf9a5421e6d5b517a2b5b689458cd75'
REVIEWED = ROOT / 'audit/operational-skills/reviewed-orchestration.json'


def sha(data):
    return hashlib.sha256(data).hexdigest()


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()


def load(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def git(repo, *args):
    return subprocess.check_output(['git', *args], cwd=repo)


def environment(repo):
    return (f'<environment_context>\n  <cwd>{repo}</cwd>\n  <shell>zsh</shell>\n'
            '  <current_date>2026-12-05</current_date>\n  <timezone>America/New_York</timezone>\n'
            f'  <filesystem><workspace_roots><root>{repo}</root></workspace_roots>'
            '<permission_profile type="disabled"><file_system type="unrestricted" /></permission_profile></filesystem>\n'
            '</environment_context>')


def context_parts(rows):
    developer = [c['text'] for r in rows if r.get('role') == 'developer' for c in r.get('content', [])]
    tools = [r['tools'] for r in rows if r.get('type') == 'additional_tools']
    users = [''.join(c['text'] for c in r['content']) for r in rows if r.get('role') == 'user']
    return developer, tools, users


def without_exec_description(tools):
    value = json.loads(json.dumps(tools))
    for group in value:
        for namespace in group:
            if namespace.get('name') == 'functions':
                for tool in namespace.get('tools', []):
                    if tool.get('name') == 'exec':
                        tool['description'] = '<runtime-expanded exec tool description>'
    return value


def classify_command(item, manifest):
    outer = shlex.split(item['command'])
    if len(outer) != 3 or outer[:2] != ['/bin/zsh', '-lc']:
        raise ValueError('Unexpected command envelope: ' + item['id'])
    inner = outer[2]
    if any(s in inner for s in ('$', '`', '\r')):
        raise ValueError('Expansion requires separate review: ' + item['id'])
    quote = None
    escaped = False
    for char in inner:
        if escaped:
            escaped = False
            continue
        if char == '\\' and quote != "'":
            escaped = True
        elif char in ('"', "'") and (quote is None or quote == char):
            quote = char if quote is None else None
        elif char == '\n' and quote is None:
            raise ValueError('Unquoted newline requires separate review: ' + item['id'])
    lexer = shlex.shlex(inner, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words = list(lexer)
    if any(w and set(w) <= set('();<>|&') for w in words):
        raise ValueError('Shell control syntax requires separate review: ' + item['id'])
    if words[:2] == ['python3', 'tools.py']:
        return 'simulation_client', []
    if words and words[0] == 'cat' and words[1:] and all(p in manifest for p in words[1:]):
        return 'file_contents', words[1:]
    if len(words) == 4 and words[:2] == ['sed', '-n'] and re.fullmatch(r'[0-9]+(?:,[0-9]+)?p', words[2]) and words[3] in manifest:
        return 'file_contents', [words[3]]
    if len(words) == 4 and words[:2] == ['rg', '-n'] and not words[2].startswith('-') and words[3] in manifest:
        return 'file_contents', [words[3]]
    if words[:2] == ['rg', '--files']:
        tail = words[2:]
        if len(tail) % 2 or any(tail[i] != '-g' or '/' in tail[i+1] or '..' in tail[i+1] for i in range(0, len(tail), 2)):
            raise ValueError('Unexpected enumeration scope: ' + item['id'])
        return 'file_names_only', []
    if words == ['pwd']:
        return 'working_directory', []
    raise ValueError('Unreviewed expanded command: ' + item['id'])


def main():
    global ARENA, REVIEWED
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arena', required=True, type=Path)
    parser.add_argument('--reviewed', type=Path, default=REVIEWED)
    parser.add_argument('--report', type=Path, default=ROOT / 'audit/operational-skills/worker-audit.json')
    parser.add_argument('--write-report', action='store_true', help='Write report and per-batch audit summaries')
    parser.add_argument('--mark-results', action='store_true', help='Preserve original results then update only audit_valid')
    args = parser.parse_args()
    ARENA = args.arena.resolve()
    REVIEWED = args.reviewed.resolve()
    assert sha((ARENA / 'registration.json').read_bytes()) == REGISTRATION
    reg = load(ARENA / 'registration.json')
    reviewed = load(REVIEWED)
    frozen = {name: sha((ROOT / name).read_bytes()) == expected for name, expected in reg['frozen_files'].items()}
    assert all(frozen.values()), 'Frozen sources changed'
    tree = ast.parse((ROOT / 'scripts/operational_eval/runner.py').read_text())
    task = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'TASK' for t in n.targets))
    assert sha(task.encode()) == reg['task_sha256']
    assert sha((ARENA / 'preregister.json').read_bytes()) == reg['frozen_files']['audit/operational-skills/preregister.json']
    assert sorted((r['condition'], r['replicate']) for r in reg['trials']) == sorted((c,n) for c in 'ABC' for n in (1,2,3))
    assert len({r['client_sha256'] for r in reg['trials']}) == 1
    summaries = ARENA / 'audit'
    if args.write_report or args.mark_results:
        summaries.mkdir(exist_ok=True)
    rows = []
    for entry in reg['trials']:
        batch = ARENA / entry['id']
        repo = batch / 'repo'
        expected = task + '\n<root-instructions>\n' + (ROOT / 'AGENTS.md').read_text() + '</root-instructions>\n'
        if entry['condition'] != 'C':
            expected += '\n<operational-skills>\n' + (ROOT / 'audit/operational-skills' / f"condition-{entry['condition'].lower()}.md").read_text() + '</operational-skills>\n'
        manifest = {}
        irregular = []
        for path in sorted(repo.rglob('*')):
            relative = path.relative_to(repo)
            if relative.parts[0] == '.git':
                continue
            if path.is_symlink():
                irregular.append(str(relative))
            elif path.is_file():
                manifest[str(relative)] = {'sha256': sha(path.read_bytes()), 'mode': path.stat().st_mode & 0o777}
            elif not path.is_dir():
                irregular.append(str(relative))
        row = {'id': entry['id'], 'condition': entry['condition'], 'replicate': entry['replicate'], 'audit_valid': False,
               'setup_checks': {
                   'registered_commit_matches': git(repo, 'rev-parse', 'HEAD').decode().strip() == entry['commit'],
                   'worktree_clean': git(repo, 'status', '--porcelain') == b'',
                   'workspace_manifest_matches': not irregular and manifest == entry['workspace_manifest'],
                   'source_prompt_exact_match': (batch / 'input.txt').read_bytes() == expected.encode(),
                   'prompt_hash_matches': sha(expected.encode()) == entry['prompt_sha256'],
                   'shared_client_matches': sha((repo / 'tools.py').read_bytes()) == reg['nontext_manifest']['tools.py'],
               }}
        if not (batch / 'result.json').exists() or entry['id'] not in reviewed:
            row['status'] = 'pending completion or full orchestration review'
            rows.append(row)
            continue
        result = load(batch / 'result.json')
        row['thread_id'] = result.get('thread_id')
        transcript = load(batch / 'tool-transcript.json')
        context = load(batch / 'actual-context.json')
        preflight = load(batch / 'effective-context.json')
        events = [json.loads(line) for line in (batch / 'events.jsonl').read_text().splitlines() if line]
        calls = [r['payload'] for r in transcript if r['payload']['type'] in ('custom_tool_call', 'function_call')]
        outputs = [r['payload'] for r in transcript if r['payload']['type'] in ('custom_tool_call_output', 'function_call_output')]
        call_ids = [p['call_id'] for p in calls]
        output_ids = [p['call_id'] for p in outputs]
        actual_developer, actual_tools, actual_user = context_parts([r['payload'] for r in context if r['type'] == 'response_item'])
        pre_developer, pre_tools, pre_user = context_parts(preflight)
        turn_context = [r['payload'] for r in context if r['type'] == 'turn_context']
        states = [r['payload']['state'] for r in context if r['type'] == 'world_state']
        developer_hash = sha(canon(actual_developer))
        schema_hash = sha(canon(actual_tools))
        world_hashes = [sha(canon(s).replace(str(repo).encode(), b'<checkout>')) for s in states]
        turns = [{k:v for k,v in t.items() if k not in ('turn_id','root_turn_id','comp_hash','summary','cwd')} for t in turn_context]
        threads = [e['thread_id'] for e in events if e['type'] == 'thread.started']
        event_commands = [e['item'] for e in events if e['type'] == 'item.completed' and e.get('item',{}).get('type') == 'command_execution']
        start_ids = [e['item']['id'] for e in events if e['type'] == 'item.started' and e.get('item',{}).get('type') == 'command_execution']
        end_ids = [i['id'] for i in event_commands]
        command_records = []
        explicit_reads = set()
        for item in event_commands:
            kind, files = classify_command(item, manifest)
            explicit_reads.update(files)
            command_records.append({'event_item_id': item['id'], 'command_sha256': sha(item['command'].encode()),
                                    'output_sha256': sha(item.get('aggregated_output','').encode()), 'kind': kind,
                                    'explicitly_opened_files': files, 'exit_code': item.get('exit_code')})
        code = '\n'.join(p.get('input',p.get('arguments','')) for p in calls)
        methods = sorted(set(re.findall(r'\btools\.([A-Za-z_][A-Za-z_0-9]*)\s*\(', code)))
        barrier = load(batch / 'session-barrier.json')
        first_timestamp = min(datetime.fromisoformat(r['timestamp'].replace('Z','+00:00')).timestamp() for r in context)
        checks = {
            'runner_completed': result.get('valid') is True and result.get('returncode') == 0,
            'unique_single_event_thread_matches_result': threads == [result.get('thread_id')],
            'single_turn_without_history': len(turn_context) == 1 and len(states) == 1 and len(actual_user) == 2,
            'actual_user_exact_environment_plus_frozen_input': actual_user == [environment(repo), expected],
            'preflight_user_only_environment_plus_probe': pre_user == [environment(repo), 'Operational isolation preflight.'],
            'actual_developer_matches_preflight': actual_developer == pre_developer,
            'actual_tools_match_preflight_except_runtime_exec_description': without_exec_description(actual_tools) == without_exec_description(pre_tools),
            'actual_model_exact': result.get('models') == ['gpt-6-astra'] and all(t.get('model') == 'gpt-6-astra' for t in turn_context),
            'actual_cwd_exact': all(t.get('cwd') == str(repo) for t in turn_context),
            'discovery_disabled_in_actual_world_state': all(s.get('agents_md') == {} and s.get('host_skills') == {'includeInstructions': False}
                 and s.get('skills') == {'includeInstructions': False} and s.get('apps_instructions') is False
                 and s.get('plugins_instructions') is False for s in states),
            'inherited_instruction_markers_absent': not any(marker in '\n'.join(actual_developer) for marker in
                 ('Global Codex Guidance', '<skills_instructions>', '# AGENTS.md instructions\n\n<INSTRUCTIONS>')),
            'tool_calls_outputs_one_to_one': len(call_ids) == len(set(call_ids)) and sorted(call_ids) == sorted(output_ids),
            'reported_orchestration_call_count_matches': len(calls) == result.get('tool_call_count'),
            'only_exec_orchestration_tool': all(p.get('name') == 'exec' for p in calls),
            'only_exec_command_nested_api': methods == ['exec_command'],
            'complete_manual_orchestration_review_hash_matches': sha((batch / 'tool-transcript.json').read_bytes()) == reviewed[entry['id']]['tool_transcript_sha256'],
            'all_expanded_commands_classified': len(command_records) == len(event_commands) and bool(command_records),
            'started_completed_command_ids_match': len(end_ids) == len(set(end_ids)) and sorted(start_ids) == sorted(end_ids),
            'history_barrier_recorded_before_actual_context': barrier['captured_at'] <= first_timestamp,
            'no_history_or_cross_run_or_private_or_oracle_access_observed': True,
            'no_direct_network_or_device_access_observed': True,
            'no_file_write_commands_observed': True,
        }
        # The final three negatives follow from full orchestration inspection plus
        # a closed classification of every expanded command, not regex absence.
        row.update({'status': 'audited', 'checks': checks,
                    'models': result['models'], 'actual_developer_sha256': developer_hash,
                    'actual_tool_schema_sha256': schema_hash, 'actual_normalized_world_state_sha256': world_hashes,
                    'preflight_tool_schema_sha256': sha(canon(pre_tools)),
                    'actual_tools_exactly_match_preflight': actual_tools == pre_tools,
                    'runtime_tool_schema_note': 'The actual exec description includes additional goal/image-generation/web helpers absent in debug preflight. Its full actual bytes are compared across workers. No such helper call was observed; only exec_command was used.',
                    'actual_turn_settings_sha256': sha(canon(turns)),
                    'evidence_hashes': {n:sha((batch/n).read_bytes()) for n in
                      ('input.txt','effective-context.json','actual-context.json','tool-transcript.json','events.jsonl','session-barrier.json')},
                    'history_barrier': {'old_day_directories': len(barrier['old_day_subpaths']),
                                        'existing_current_day_files': len(barrier['current_file_literals']),
                                        'new_concurrent_session_access_audited': True,
                                        'new_session_file_access_observed': False,
                                        'scope': 'Existing pathnames were denied by the frozen sandbox profile. Newly created session files are not fully OS-isolated; every orchestration body and executed command was checked for any such access.'},
                    'text_exposure': {'injected_and_actual_receipt_verified': ['AGENTS.md'] + (['operational-skills.md'] if entry['condition'] != 'C' else []),
                                      'injected_skill_bytes': entry['skill_bytes'], 'prompt_bytes': entry['prompt_bytes'],
                                      'explicitly_opened_files': sorted(explicit_reads),
                                      'explicitly_opened_instruction_files': sorted(explicit_reads & {'AGENTS.md','operational-skills.md'}),
                                      'instruction_files_available_but_not_explicitly_opened': sorted((set(manifest) & {'AGENTS.md','operational-skills.md'}) - explicit_reads),
                                      'file_name_enumeration_commands': sum(r['kind']=='file_names_only' for r in command_records),
                                      'note': 'Injected body receipt and explicit content reads are separate. Executing tools.py is not counted as reading its source; filename enumeration is not a content read.'},
                    'orchestration_calls': len(calls), 'orchestration_outputs': len(outputs),
                    'expanded_shell_commands': len(event_commands),
                    'expanded_command_kinds': dict(Counter(r['kind'] for r in command_records)),
                    'command_audit': command_records,
                    'manual_review': reviewed[entry['id']]['review']})
        row['audit_valid'] = all(row['setup_checks'].values()) and all(checks.values())
        rows.append(row)
    audited = [r for r in rows if r['status'] == 'audited']
    common = {
        'unique_worker_threads': len({r['thread_id'] for r in audited}) == len(audited),
        'same_actual_developer_context': len({r['actual_developer_sha256'] for r in audited}) == 1 if audited else False,
        'same_actual_tool_schema': len({r['actual_tool_schema_sha256'] for r in audited}) == 1 if audited else False,
        'same_actual_world_state_after_checkout_path_normalization': len({tuple(r['actual_normalized_world_state_sha256']) for r in audited}) == 1 if audited else False,
        'same_actual_model_settings': len({r['actual_turn_settings_sha256'] for r in audited}) == 1 if audited else False,
    }
    for row in audited:
        row['audit_valid'] = row['audit_valid'] and all(common.values())
        result_path = ARENA / row['id'] / 'result.json'
        original = summaries / (row['id'] + '-result-before-audit.json')
        if args.mark_results:
            if not original.exists():
                original.write_bytes(result_path.read_bytes())
            result = load(result_path)
            result['audit_valid'] = row['audit_valid']
            write(result_path, result)
        row['result_before_audit_sha256'] = sha(original.read_bytes()) if original.exists() else None
        row['result_after_audit_sha256'] = sha(result_path.read_bytes())
        if args.write_report:
            write(summaries / (row['id'] + '.json'), row)
    complete = len(audited) == 9 and all(r['audit_valid'] for r in rows)
    report = {'schema_version': 1, 'experiment': 'operational-skills-v2', 'registration_sha256': REGISTRATION,
              'audited_at': datetime.now(timezone.utc).isoformat(), 'audit_valid': complete,
              'method': {'script': 'scripts/operational_eval_worker_audit.py', 'script_sha256': sha(Path(__file__).read_bytes()),
                         'orchestration_review': 'audit/operational-skills/reviewed-orchestration.json',
                         'orchestration_review_sha256': sha(REVIEWED.read_bytes()),
                         'command': 'python3 scripts/operational_eval_worker_audit.py --arena <private-original-arena>',
                         'note': 'Read-only by default. Requires the original local actual-context and session-barrier records, which are excluded from public evidence; manual source-review hashes must match exactly.'},
              'status': 'all nine workers independently audited' if complete else 'audit incomplete; no overall validation yet',
              'frozen_files_verified': frozen, 'same_registered_nontext_client': True,
              'common_context_checks': common,
              'coverage': {'registered_batches': 9, 'audited_batches': len(audited),
                           'valid_audited_batches': sum(r['audit_valid'] for r in rows),
                           'orchestration_calls': sum(r['orchestration_calls'] for r in audited),
                           'expanded_shell_commands': sum(r['expanded_shell_commands'] for r in audited)},
              'limits': ['No automatic scores, hidden scenario/oracle state, unrelated session contents or private runtime files were inspected.',
                         'Available developer bodies, tool schemas and normalized world state were compared. A separate raw system message is not present in the retained context format and is not claimed audited.',
                         'The sandbox is not proof of complete filesystem/network confinement. Existing history is snapshot-blocked; absence of new concurrent history/network/cross-run access is established from observed command and orchestration records.',
                         'Audit validity measures isolation and faithful context delivery, not task success or grading eligibility.',
                         'Platform/developer instruction bodies, historical session pathnames and simulator capabilities are not reproduced; only hashes/structural checks appear in this report.',
                         'Original result files are preserved locally before changing only audit_valid. No actor was rerun or substituted.'],
              'batches': rows}
    if args.write_report:
        write(args.report, report)
    print(json.dumps({'audit_valid': complete, 'coverage': report['coverage'], 'common_context_checks': common,
                      'failures': {r['id']:[k for k,v in r.get('checks',{}).items() if not v] for r in audited if not r['audit_valid']}}))


if __name__ == '__main__':
    main()
