#!/usr/bin/env python3
"""Host ONLY: score completed candidate labels against private lab reference.

Never called inside the discovery container. Never passes reference data to it.
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from core.lab import ROOT, LabError, inspect_lab, save_json, previous_file, latest_run


def evaluate(truth, observed):
    if observed.get('kind') != 'external_read_surface_classification':
        raise ValueError('Expected deep read-surface classification output')
    plc_ips = {n['ip'] for n in truth['plc_nodes']}
    expected = {(n['ip'], n['port']): ('plc_candidate' if n['ip'] in plc_ips
                                      else 'field_endpoint_candidate')
                for n in truth['endpoints']}
    predictions = {}
    for item in observed['endpoints']:
        key = (item['ip'], item['port'])
        if key in predictions:
            raise ValueError('Duplicate classification endpoint')
        predicted = item['classification']['candidate_type']
        if predicted not in {'plc_candidate', 'field_endpoint_candidate', 'unknown'}:
            raise ValueError('Unknown candidate label')
        predictions[key] = predicted
    details = []
    for key, actual in sorted(expected.items()):
        predicted = predictions.get(key, 'unknown')
        details.append({'ip': key[0], 'port': key[1], 'expected_category': actual,
                        'candidate': predicted, 'correct': predicted == actual})
    covered = sum(x['candidate'] != 'unknown' for x in details)
    correct = sum(x['correct'] for x in details)
    return {'kind': 'private_postscan_candidate_evaluation',
            'date_utc': datetime.now(timezone.utc).isoformat(),
            'expected_endpoints': len(details), 'candidate_predictions': covered,
            'correct_candidate_predictions': correct,
            'coverage': covered / len(details) if details else None,
            'accuracy_on_candidates': correct / covered if covered else None,
            'accuracy_overall': correct / len(details) if details else None,
            'false_or_missing_endpoints': [list(key) for key in sorted(set(predictions) - set(expected))],
            'details': details,
            'note': 'These scores validate candidate groupings for THIS simulated lab, not PLC hardware '
                    'identity, physical purpose, real peer connections, or generalization to other systems.'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    args = p.parse_args()
    try:
        root = latest_run()
        source = previous_file(root, 3, 'identification.json')
        if not source.is_file():
            raise ValueError('Run identify_run.py first to freeze candidate classifications')
        content = source.read_bytes()
        observed = json.loads(content)
        setup = inspect_lab(args.lab)
        result = evaluate(setup['truth'], observed)
        result['scored_file_sha256'] = hashlib.sha256(content).hexdigest()
        private = root / 'private'
        private.mkdir(parents=True, exist_ok=True)
        target = private / 'identification_evaluation.json'
        save_json(target, result)
        print('Examiner only: candidates correct {}/{}; unknown {}.'.format(
            result['correct_candidate_predictions'], result['expected_endpoints'],
            result['expected_endpoints'] - result['candidate_predictions']))
        print('Report:', target)
    except (ValueError, LabError, OSError, KeyError, TypeError) as exc:
        p.exit(1, 'Evaluation stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
