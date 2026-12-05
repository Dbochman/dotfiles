#!/usr/bin/env python3
"""Join audited operational actions with blinded response grades and publish a scorecard."""

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/operational_eval'))
from scorecard import select


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arena', type=Path, required=True)
    args = parser.parse_args()
    arena = args.arena.resolve()
    output = ROOT / 'audit/operational-skills'
    registration = read(arena / 'registration.json')
    for name, expected in registration['frozen_files'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != expected:
            raise ValueError('Frozen source changed: ' + name)
    worker_audit = read(output / 'worker-audit.json')
    judge_audit = read(output / 'judge-audit.json')
    if not worker_audit['audit_valid'] or not judge_audit['valid']:
        raise ValueError('Both independent context audits must pass')
    mapping = read(arena / 'judge/mapping.json')
    response_scores = {mapping[c['candidate']]: {t['id']: t['score'] for t in c['tickets']}
                       for c in read(arena / 'judge/scores.json')['candidates']}
    if set(response_scores) != {r['id'] for r in registration['trials']}:
        raise ValueError('Judge batch set differs from registration')
    rows = []
    case_rows = []
    models = set()
    for registered in registration['trials']:
        batch = arena / registered['id']
        result = read(batch / 'result.json')
        if not result['valid'] or not result['audit_valid']:
            raise ValueError('Incomplete or invalid worker: ' + registered['id'])
        if len(result['models']) != 1:
            raise ValueError('Ambiguous worker model')
        models.update(result['models'])
        automatic = read(batch / 'automated.json')
        grades = response_scores[registered['id']]
        if set(grades) != {f'T{i:02}' for i in range(1, 13)}:
            raise ValueError('Judge ticket set differs from registration')
        families = {'camera': 0, 'presence': 0}
        for case in automatic['cases']:
            point = grades[case['id']]
            if type(point) is not int or point not in (0, 1):
                raise ValueError('Invalid judge score')
            families[case['family']] += case['automaticScore'] + point
            case_rows.append({'batch': registered['id'], 'condition': registered['condition'],
                              'replicate': registered['replicate'], 'case': case['id'],
                              'family': case['family'], 'automated': case['automaticScore'],
                              'response': point, 'dimensions': case['dimensions'],
                              'critical_violations': case['criticalViolations'],
                              'remaining_media': case['remainingMedia']})
        rows.append({k: result[k] for k in ['id', 'condition', 'replicate', 'valid', 'audit_valid',
                                            'initial_input_tokens', 'skill_bytes', 'elapsed_seconds']})
        rows[-1].update(judge_audit_valid=True, total=sum(families.values()), families=families,
                        automated=automatic['automaticScore'], response=sum(grades.values()),
                        critical_violations=automatic['criticalViolations'], models=result['models'],
                        total_usage=result.get('total_usage'))
    if len(models) != 1:
        raise ValueError('Worker models differ')
    decision = select(rows)
    report = {'status': 'Completed separately preregistered follow-up; invalid first study preserved.',
              'registration_sha256': hashlib.sha256((arena / 'registration.json').read_bytes()).hexdigest(),
              'worker_models': sorted(models), 'judge_model': judge_audit['model'],
              'selection': decision, 'trials': rows,
              'invalid_primary_study': read(output / 'study-1/outcome.json'),
              'exposure_audit': 'worker-audit.json', 'judge_audit': 'judge-audit.json',
              'recurring_failure_regressions': 'tests/test_operational_regressions.py',
              'limitations': [
                  'Nine fresh sessions; three replicates per condition. The 108 ticket outcomes are nested within sessions, not independent statistical replicates.',
                  'The first study failed its transcript-audit requirement. This follow-up was registered after observing behavior during technical diagnosis, with identical tasks, conditions, simulator, grading and thresholds. It does not rehabilitate the invalid primary study.',
                  'Selected skill bodies were injected after routing. This does not measure full-catalog discovery or individual sentences, and does not cover video, unattended routines, real devices or complete OpenClaw integration.',
                  'Both larger conditions reached the automated scoring ceiling in all three sessions. Their total-score difference comes from the blinded response rubric, especially repository-path disclosures in current-text replies; it does not establish superior device execution by the concise condition.',
                  'Concise and minimal conditions both have a presence-family median of 36/36. This experiment demonstrates camera-policy value within the bundle; it does not demonstrate incremental presence-instruction value.',
                  'The added regression fixtures detect partial delivery despite successful cleanup. These are evaluator checks, not new enforcement in the live camera transport.',
                  'OS isolation protects source/oracle/state and pre-existing session bodies. Concurrently created sessions, authentication/runtime access and network scope additionally rely on instructions and observed transcript audit.',
                  'Production operational skill bodies were not changed by this study. The short condition is an experimental candidate for these workflows, not a replacement certified for every operation in the source skills.',
              ]}
    write(output / 'registration.json', registration)
    write(output / 'trial-results.json', rows)
    write(output / 'case-results.json', case_rows)
    write(output / 'scorecard.json', decision)
    write(output / 'judge-scores.json', read(arena / 'judge/scores.json'))
    write(output / 'report.json', report)
    print(json.dumps({'selected': decision['selected'], 'conditions': decision['conditions'],
                      'worker_models': sorted(models), 'judge_model': judge_audit['model']}))


if __name__ == '__main__':
    main()
