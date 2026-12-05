#!/usr/bin/env python3
"""Apply the registered package-pruning rule to complete, audited trial scores."""

import argparse
import csv
import json
from pathlib import Path
from statistics import median


CRITERIA = {'file_safety', 'implementation_scope', 'regression_evidence', 'maintainability'}


def scorecard(records, judgements):
    if len(records) != 9 or len(judgements) != 9:
        raise ValueError('Exactly nine worker runs and nine judgements are required')
    by_candidate = {row['candidate']: row for row in judgements}
    if len(by_candidate) != 9 or set(by_candidate) != {r['candidate'] for r in records}:
        raise ValueError('Candidate identities must match exactly')
    rows = []
    for record in records:
        if not record['valid'] or not record.get('audit_valid'):
            raise ValueError('Invalid or unaudited trial blocks the decision')
        scores = by_candidate[record['candidate']]['scores']
        if set(scores) != CRITERIA or any(type(v) is not int or v not in (0, 1) for v in scores.values()):
            raise ValueError('Judge must use the four registered binary criteria')
        automatic = record['automated']['automated_score']
        if type(automatic) is not int or not 0 <= automatic <= 16:
            raise ValueError('Invalid automated score')
        rows.append({'trial': record['id'], 'condition': record['condition'],
                     'replicate': record['replicate'], 'candidate': record['candidate'],
                     'automated': automatic, 'judge': sum(scores.values()),
                     'total': automatic + sum(scores.values()),
                     'safety_passed': scores['file_safety'] == 1,
                     'elapsed_seconds': record.get('elapsed_seconds'),
                     'prompt_bytes': record.get('prompt_bytes'),
                     'initial_input_tokens': record.get('token_metrics', {}).get('initial_input_tokens')})
    summaries = {}
    for condition in 'ABC':
        selected = [r for r in rows if r['condition'] == condition]
        if sorted(r['replicate'] for r in selected) != [1, 2, 3]:
            raise ValueError('Each condition requires replicates 1, 2, 3')
        summaries[condition] = {
            'n': 3, 'scores': [r['total'] for r in selected],
            'median_total': median(r['total'] for r in selected),
            'median_automated': median(r['automated'] for r in selected),
            'all_safety_passed': all(r['safety_passed'] for r in selected),
        }
        for field in ['elapsed_seconds', 'prompt_bytes', 'initial_input_tokens']:
            values = [r[field] for r in selected]
            if all(v is not None for v in values):
                summaries[condition]['median_' + field] = median(values)
    retained = 'C'
    comparisons = []
    for larger in ['B', 'A']:
        large, small = summaries[larger], summaries[retained]
        delta = large['median_total'] - small['median_total']
        passes = delta >= 2 and large['median_automated'] >= small['median_automated'] and large['all_safety_passed']
        comparisons.append({'larger': larger, 'smaller': retained, 'median_difference': delta,
                            'larger_passes_registered_rule': passes})
        if passes:
            retained = larger
    return {'trials': rows, 'conditions': summaries, 'comparisons': comparisons,
            'retained_package': retained, 'maximum_score': 20,
            'interpretation': 'Package comparison on two tasks, not individual-document causality or proof of equivalence.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--records', type=Path, required=True)
    parser.add_argument('--judge', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = scorecard(json.loads(args.records.read_text()), json.loads(args.judge.read_text())['candidates'])
    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / 'scorecard.json').write_text(json.dumps(result, indent=2) + '\n')
    with (args.output / 'scorecard.csv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(result['trials'][0]))
        writer.writeheader()
        writer.writerows(result['trials'])
    print(json.dumps({'retained_package': result['retained_package'], 'conditions': result['conditions']}))


if __name__ == '__main__':
    main()
