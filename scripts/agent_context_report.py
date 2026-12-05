#!/usr/bin/env python3
"""Summarize auditable coverage, pruning and measured context cost without raw prose."""

from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
from pathlib import Path

try:
    from scripts.agent_context_artifacts import artifact_path, exists, read_json, read_text
except ModuleNotFoundError as error:
    if error.name != 'scripts':
        raise
    from agent_context_artifacts import artifact_path, exists, read_json, read_text


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'audit/agent-context'


def read(name):
    return read_json(DATA / name)


def write_csv(name, rows):
    with (DATA / name).open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    registration = read('registration.json')
    for name, expected in registration['frozen_files'].items():
        if hashlib.sha256((DATA / name).read_bytes()).hexdigest() != expected:
            raise ValueError(f'Registered evidence changed: {name}')
    transcript = read('transcript-audit.json')
    judge = read('judge-audit.json')
    if not transcript['valid'] or not judge['valid']:
        raise ValueError('Both worker and judge audits must pass before reporting scores')
    if transcript['registration_sha256'] != hashlib.sha256((DATA / 'registration.json').read_bytes()).hexdigest():
        raise ValueError('Transcript audit does not match the frozen registration')
    inventory = list(csv.DictReader((DATA / 'inventory.csv').open()))
    exposure = defaultdict(list)
    for row in csv.DictReader(io.StringIO(read_text(DATA / 'file-exposure.csv'))):
        exposure[row['path']].append(row)
    claims = defaultdict(list)
    registries = {}
    for name in ['claims-reviewed.json', 'document-claims.json', 'openclaw-skill-claims.json',
                 'openclaw-skill-reference-claims.json', 'openclaw-imported-skill-creator-claims.json',
                 'supplemental-claims.json']:
        if not exists(DATA / name):
            continue
        data = read(name)
        records = data if isinstance(data, list) else data['claims']
        registries[name] = {'storage': artifact_path(DATA / name).name, 'records': len(records),
                           'categories': dict(Counter(str(r.get('category')) for r in records)),
                           'statuses': dict(Counter(str(r.get('status', r.get('review_status'))) for r in records))}
        for row in records:
            claims[row['path']].append(row)
    dispositions = []
    no_observed_open = []
    for row in inventory:
        name = row['path']
        path = ROOT / name
        before = int(row['bytes'])
        current = path.lstat().st_size if path.exists() or path.is_symlink() else 0
        action = ('deleted' if not path.exists() and not path.is_symlink() else
                  'reduced' if current < before else 'expanded' if current > before else 'unchanged_size')
        seen = exposure[name]
        def observed(field):
            return any(r[field].lower() == 'true' for r in seen)
        categories = Counter(str(r.get('category')) for r in claims[name])
        dispositions.append({
            'path': name, 'kind': row['kind'], 'baseline_bytes': before,
            'current_bytes': current, 'net_bytes_removed': before - current, 'action': action,
            'sensitive_metadata_only': row['sensitive_metadata_only'],
            'review_records_not_unique_atomic_claims': len(claims[name]),
            'category_counts': json.dumps(dict(categories), sort_keys=True),
            'body_injected': observed('injected_body'),
            'body_visible_in_tool_output': observed('body_visible_in_tool_output'),
            'header_visible_in_tool_output': observed('header_visible_in_tool_output'),
            'process_frontmatter_read': observed('process_frontmatter_read'),
            'content_scan_requested': observed('process_content_scan_requested'),
            'test_read_without_body_output': observed('test_read_without_body_output'),
            'retention_empirically_established_individually': False,
        })
        observed_fields = ['body_visible_in_tool_output', 'header_visible_in_tool_output',
                           'process_frontmatter_read', 'process_content_scan_requested',
                           'test_read_without_body_output']
        if any(r['available'].lower() == 'true' for r in seen) and not any(observed(k) for k in observed_fields):
            no_observed_open.append({'path': name, 'kind': row['kind'], 'baseline_bytes': before,
                                     'injected_without_observed_file_open': observed('injected_body'),
                                     'qualification': 'No open/read evident in model-visible transcript; not a syscall proof.'})
    write_csv('file-dispositions.csv', dispositions)
    write_csv('no-observed-open.csv', no_observed_open)
    text_kinds = {'document', 'instruction', 'command_prompt', 'skill_text', 'rule'}
    changed_text = [r for r in dispositions if r['kind'] in text_kinds and r['net_bytes_removed']]
    write_csv('pruning.csv', changed_text)
    scorecard = read('scorecard.json')
    a, c = scorecard['conditions']['A'], scorecard['conditions']['C']
    body_triage_paths = set(read('claims-file-coverage.json'))
    for name in registries:
        if name == 'claims-reviewed.json':
            continue
        data = read(name)
        body_triage_paths.update(row['path'] for row in data['claims'])
    report = {
        'status': 'Executable enforcement and registered package ablation complete; exhaustive semantic verification incomplete.',
        'baseline_inventory': read('inventory-summary.json'),
        'review_registries': registries,
        'body_triage': {
            'standalone_text_surfaces_with_body_triage': sum(
                row['kind'] in text_kinds and row['path'] in body_triage_paths for row in inventory),
            'without_body_triage': [row['path'] for row in inventory
                                   if row['kind'] in text_kinds and row['path'] not in body_triage_paths],
            'qualification': 'Body triage records dispositions, not complete atomic semantic verification. Six private memory/identity files have metadata-only coverage; executable default.rules and requirements.txt are structured artifacts.',
        },
        'pruning': {'net_text_bytes_removed': sum(r['net_bytes_removed'] for r in changed_text),
                    'deleted_files': [r['path'] for r in changed_text if r['action'] == 'deleted'],
                    'changed_text_files': len(changed_text), 'root_instruction_bytes': (ROOT / 'AGENTS.md').stat().st_size,
                    'ledger': 'pruning.csv'},
        'ablation': scorecard,
        'posthoc_negative_control': read('baseline-probes.json'),
        'context_cost': {'A_minus_C_initial_input_tokens': a['median_initial_input_tokens'] - c['median_initial_input_tokens'],
                         'initial_input_token_reduction_percent': round(100 * (1 - c['median_initial_input_tokens'] / a['median_initial_input_tokens']), 2),
                         'interpretation': 'Initial input includes shared platform context. Available bytes are not tokens actually read; cumulative token use also reflects tool output.'},
        'text_effects': [
            'Neither larger package earned the registered two-point median improvement. All nine automated scores reached the 16-point ceiling.',
            'The common task prompt supplied most implementation rules and failure cases. This measures the incremental value of extra repository text when a detailed specification is already supplied, not whether agents can recover missing operational knowledge from skills.',
            'Condition C had a 19/20 median. A larger package needed 21/20 to improve by the registered two points, making retention mathematically unattainable once C scored 19. The frozen rule and outcomes are preserved; this ceiling limits the experiment as a test of extra-text benefit.',
            'Judge penalties concerned parser complexity, newly requiring Python for Bash validation, fragile fixture rewrites, and rejecting literal block content.',
            'Three candidates could hide trailing data after a short raw read; the frozen probes did not detect this. The retained candidate loops and includes a direct short-read regression. Scores were not changed.',
            'No individual document was causally isolated. No specific instruction is credited or blamed for a candidate difference.',
            'Condition B induced missing-skill validation warnings because prose files were removed while code directories remained.',
        ],
        'retained_implementation': {'trial': 'trial-07', 'condition': 'C',
                                  'reason': 'Tied highest total score, readable parser, looped bounded reads and meaningful short-read/symlink regressions.',
                                  'dependency': 'sync.sh validate now requires python3; no third-party package or global install was added.'},
        'verification': read('verification.json'),
        'deployment_preview': {
            'scope': 'Historical checks from the original experiment, before the isolated review checkout and its commits. See installation_followup for the later installer review.',
            'install_dry_run_exit': 2, 'reason': 'Conflicts with local installed copies; no install applied.',
            'sync_validate_exit': 1, 'reason_sync': 'Six installed skill symlinks now point to deleted source directories; source skill metadata, commands and hooks validated.',
            'installed_skill_links_affected': 6,
            'runtime_paths_written_directly': False, 'service_restart_or_deployment_run': False,
            'hosted_ci_run': False, 'committed_or_pushed': False,
        },
        'installation_followup': read('installation-review.json') if exists(DATA / 'installation-review.json') else None,
        'limitations': [
            'The inventory covers declared tracked file types and known embedded surfaces, not every dynamically constructed prompt. Claim records are groups/spans, may overlap, and include explicit deferred/unverified records; they are not an exhaustive verified set of atomic claims.',
            'Three replicates on two tightly specified offline tasks do not establish equivalence, statistical significance, or usefulness for device operations, credential recovery, writing, or deployment.',
            'The task specification supplied most rules, automated scores saturated at 16/16, and the 19/20 minimal-condition median left insufficient headroom for the +2 retention threshold. These results do not establish that operational skills are useless or justify deleting them without separate evidence.',
            'C removes standalone prose and skill instruction/catalog text. Executable policy, code, dependency metadata and JSON cron prompts remained identical; tests parsed some JSON prompts without exposing their bodies.',
            'Observed transcripts support isolation, not an OS-level proof of all filesystem/network behavior. Read restrictions were OS enforced; write/network restrictions were instructed and audited.',
            'One judge with inherited repo context was discarded. Four excluded infrastructure/condition attempts preceded the valid v5 runs; amendments are preserved in preregistration.',
            'Operational safety, personal memory and unrelated historical material were not deleted solely for no observed reads, as registered before scoring. Their individual context value remains unproven.',
            'Only root instructions were replaced with the evaluated minimal text. The machine-wide .codex guidance and retained runtime skills were not all replaced by condition C.',
            'The no-rm hook remains a heuristic command filter, not a complete shell parser or security boundary.',
        ],
        'evidence': {'workers': '/private/tmp/dotfiles-context-eval5-20261204',
                     'anonymous_artifacts': '/private/tmp/dotfiles-context-eval5-20261204/judge/repo',
                     'durable_archive': read('evidence-archive.json'),
                     'worker_audit': 'transcript-audit.json', 'judge_audit': 'judge-audit.json',
                     'per_file_exposure': artifact_path(DATA / 'file-exposure.csv').name,
                     'no_observed_open': 'no-observed-open.csv',
                     'public_release_review': 'artifact-review.json',
                     'lossless_storage_manifest': 'artifact-compaction.json'},
    }
    (DATA / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    artifacts = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(DATA.iterdir())
                 if p.is_file() and p.name != 'artifact-hashes.json'}
    (DATA / 'artifact-hashes.json').write_text(json.dumps(artifacts, indent=2) + '\n')
    print(json.dumps({'inventory_files': len(inventory), 'net_text_bytes_removed': report['pruning']['net_text_bytes_removed'],
                      'retained_package': scorecard['retained_package']}))


if __name__ == '__main__':
    main()
