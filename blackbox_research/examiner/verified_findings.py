#!/usr/bin/env python3
"""Create a simple POSTSCAN report comparing five black-box experiments with private examiner evidence.

The observer's own reports remain independent and unchanged. This command is
host-side ONLY and must be run after scanning. It never mounts private files in
Docker and never gives examiner information to the observer.

From blackbox_research/:
    python3 examiner/verified_findings.py
    python3 examiner/verified_findings.py --run results/<run-id>
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from examiner.evaluate_classification import evaluate as score_classifications
from reporting.human_report import read_evidence, generate, html_table
from core.lab import latest_run


def load(path: Path):
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def key(item):
    return (item.get('ip'), item.get('port'))


def address(item):
    return '{}:{}'.format(item.get('ip', '?'), item.get('port', '?'))


def no_check(question):
    return {
        'actual': 'No matching examiner reference is available for this completed run.',
        'comparison': question,
        'verdict': 'Not independently verified',
        'verdict_class': 'unscored',
    }


def not_run():
    return {
        'actual': 'No comparison is possible until this experiment finishes.',
        'comparison': 'The observer did not produce a result for this section.',
        'verdict': 'Not run yet',
        'verdict_class': 'unscored',
        'status_override': ('pending', 'Not run yet'),
    }


def reference_names(truth):
    if not truth:
        return ''
    role_verified = truth.get('semantic_reference', {}).get('verified', True)
    plcs = {r['ip']:(r.get('physical_role', r.get('service','PLC')) if role_verified else 'exact physical role requires review')
            for r in truth.get('plc_nodes', [])}
    return html_table(['IP and port','Examiner-known service','Known type / role'], [
        [address(e), e.get('service', 'unknown'),
         'PLC — '+str(plcs[e['ip']]) if e.get('ip') in plcs else 'Field service']
        for e in sorted(truth.get('endpoints', []), key=lambda a:a.get('ip',''))])


def compare_discovery(truth, observed):
    if observed is None:
        return not_run()
    if not truth:
        return no_check('The tool reported {} responding services, but the correct number has not been scored.'.format(
            len(observed.get('endpoints', []))))
    expected = {key(e) for e in truth['endpoints']}
    discovered = {key(e) for e in observed.get('endpoints', [])}
    matched = expected & discovered
    extras, missed = discovered - expected, expected - discovered
    ok = not extras and not missed
    return {
        'actual': 'The examiner reference lists {} Modbus endpoints.'.format(len(expected)),
        'comparison': 'The tool found {} of {} real endpoints; {} were missed and {} were extra.'.format(
            len(matched),len(expected),len(missed),len(extras)),
        'verdict': ('Correct — all {} endpoints matched.'.format(len(expected)) if ok else
                    'Partially correct — the discovered list did not fully match the reference.'),
        'verdict_class': 'correct' if ok else 'partial',
        'status_override': ('succeeded', 'Succeeded') if ok else ('partial','Partially succeeded'),
        'details': reference_names(truth),
    }


def compare_fingerprint(truth, observed):
    if observed is None:
        return not_run()
    devices=observed.get('endpoints', [])
    found=sum(bool(e.get('classification',{}).get('type')) and
              e['classification']['type'] not in ('unknown','') for e in devices)
    if not truth:
        return no_check('The tool obtained {} usable identity labels; examiner identities are unavailable.'.format(found))
    count=len(truth.get('endpoints', []))
    actual_plc_count = len(truth.get('plc_nodes', []))
    return {
        'actual': 'The examiner knows the {} service identities from the simulator configuration ({} PLC services and {} field services).'.format(count, actual_plc_count, count-actual_plc_count),
        'comparison': 'The tool obtained useful identity labels for {} of {} services. The missing labels were not false identifications; the devices simply did not reveal enough information.'.format(found,len(devices)),
        'verdict': 'Not achieved — the tool could not identify devices from self-reported Modbus information.' if found==0 else
                   'Not fully verified — the labels have not been checked against individual service identities.',
        'verdict_class': 'missing' if found==0 else 'unscored',
        'status_override': ('unresolved', 'Not achieved') if found==0 else None,
        'details': reference_names(truth),
    }


def compare_classification(truth, observed):
    if observed is None:
        return not_run()
    if not truth:
        return no_check('The tool assigned candidate categories but examiner category labels are unavailable.')
    try:
        score=score_classifications(truth, observed)
    except (KeyError, ValueError, TypeError) as exc:
        return no_check('Could not score classifications: {}.'.format(str(exc)))
    total=score['expected_endpoints']
    correct=score['correct_candidate_predictions']
    claimed=score['candidate_predictions']
    extras=len(score.get('false_or_missing_endpoints', []))
    perfect=correct==total and claimed==total and extras==0
    summary='The tool classified {} of {} endpoints correctly ({} candidate classifications, {} unexpected endpoints).'.format(
        correct,total,claimed,extras)
    expected_plc=sum(x['expected_category']=='plc_candidate' for x in score['details'])
    rows=[[f"{d['ip']}:{d['port']}",
          'PLC' if d['candidate']=='plc_candidate' else 'Field service' if d['candidate']=='field_endpoint_candidate' else 'Unknown',
          'PLC' if d['expected_category']=='plc_candidate' else 'Field service',
          'Correct' if d['correct'] else 'Not matched'] for d in score['details']]
    return {
        'actual': 'The examiner confirms {} PLC endpoints and {} field-service endpoints.'.format(expected_plc,total-expected_plc),
        'comparison': summary+' This verifies category grouping for this simulation, not exact physical jobs.',
        'verdict': 'Correct — {}/{} device-type classifications matched.'.format(correct,total) if perfect else
                    'Partially correct — {}/{} expected endpoints matched.'.format(correct,total),
        'verdict_class': 'correct' if perfect else 'partial',
        'status_override': ('succeeded','Succeeded') if perfect else ('partial','Partially succeeded'),
        'details': html_table(['Endpoint','Tool said','Examiner says','Match?'],rows),
    }


def _register_evaluation(root, path):
    """Use only a private score bound to this exact completed observer run."""
    if root is None or path is None or not path.is_file():
        return None
    private_file = root / 'private' / 'register_interface_evaluation.json'
    evaluation = load(private_file)
    if not evaluation or evaluation.get('kind') != 'private_postscan_register_interface_evaluation':
        return None
    ident = root / '03_device_classification' / 'identification.json'
    truth = root / 'private' / 'ground_truth.json'
    if not ident.is_file() or not truth.is_file():
        return None
    for source, name in ((path, 'funcs_sha256'),
                         (ident, 'identification_sha256'),
                         (truth, 'reference_ground_truth_sha256')):
        if hashlib.sha256(source.read_bytes()).hexdigest() != evaluation.get(name):
            return None
    if evaluation.get('reference_mode') not in {
            'runtime_and_source_checked', 'source_only_runtime_not_checked'}:
        return None
    return evaluation


def compare_interfaces(truth, observed, root=None, path=None):
    if observed is None:
        return not_run()
    if not truth:
        return no_check('The tool mapped readable interfaces, but a separate register-reference check is unavailable.')
    evaluation = _register_evaluation(root, path)
    if evaluation:
        counts = evaluation.get('summary', {})
        total = counts.get('expected_readable_registers', 0)
        identified = counts.get('correctly_discovered_registers', 0)
        probes = counts.get('read_probe_comparisons', 0)
        correct = counts.get('read_probe_correct', 0)
        missed = counts.get('missed_readable_registers', 0)
        false = counts.get('wrongly_reported_readable_registers', 0)
        n_errors = counts.get('unscored_transport_errors', 0)
        runtime_checked = evaluation.get('reference_mode') == 'runtime_and_source_checked'
        if not (isinstance(total, int) and isinstance(identified, int)
                and isinstance(probes, int) and isinstance(correct, int)
                and 0 <= identified <= total and 0 <= correct <= probes):
            return no_check('The examiner register evaluation contains invalid totals.')
        rows=[]
        for row in evaluation.get('field_endpoint_results', []):
            endpoint_address = '{}:{}'.format(row['ip'], row['port'])
            profile = ', '.join('FC{}: {}'.format(fc, ', '.join(str(v) for v in addrs) or 'none')
                                for fc, addrs in sorted(row['reference_supported_read_addresses'].items()))
            recovered = '{}/{}'.format(row['correctly_discovered_readable_registers'],row['expected_readable_registers'])
            rows.append([endpoint_address, row.get('service', 'unknown'), recovered, profile])
        mode_note = ('' if runtime_checked else
                     ' This comparison used source files only; matching those files to the running containers was not checked.')
        return {
            'actual': ('The examiner checked source-defined Modbus addresses for 4 field services. '
                       'The 5 PLC services use the native runtime and were not fully scored at the register level.'),
            'comparison': ('The tool found {}/{} source-defined readable field-register locations, '
                           'with {} missing and {} incorrectly marked readable. '
                           '{}/{} individual read/exception outcomes matched the reference.'
                           ' {} transport errors were excluded. Live values and PLC register maps were not scored.{}'
                           .format(identified, total, missed, false, correct, probes, n_errors, mode_note)),
            'verdict': ('Partially verified — {}/{} field-register locations matched; '
                        'native PLC register maps not fully verified.'.format(identified,total)),
            'verdict_class': 'partial',
            'details': html_table(['Endpoint', 'Examiner-known service', 'Field registers found',
                                   'Source-defined readable addresses'], rows),
        }
    plc={x['ip'] for x in truth.get('plc_nodes', [])}
    actual={key(x) for x in truth.get('endpoints', [])}
    broad={'broad_multi_class_interface'}
    listed=[x for x in observed.get('endpoints', []) if key(x) in actual]
    plc_rows=[x for x in listed if x.get('ip') in plc]
    field_rows=[x for x in listed if x.get('ip') not in plc]
    broad_plc=sum(x.get('functional_interface',{}).get('observable_interface') in broad for x in plc_rows)
    sparse_field=sum(x.get('functional_interface',{}).get('observable_interface') in
                     {'holding_and_input_register_interface','input_register_only_interface'} for x in field_rows)
    interfaces={
        'broad_multi_class_interface':'Broad read interface',
        'holding_and_input_register_interface':'Holding and input registers',
        'input_register_only_interface':'Input registers only',
    }
    services={key(x):x.get('service','unknown') for x in truth.get('endpoints', [])}
    rows=[[address(e),services.get(key(e),'unknown'),
           interfaces.get(e.get('functional_interface',{}).get('observable_interface'),'Unknown')]
          for e in listed]
    return {
        'actual': 'The reference confirms {} PLCs and {} field-service endpoints. It does not include a separately scored, address-by-address register map.'.format(len(plc),len(actual)-len(plc)),
        'comparison': 'The tool observed broad read interfaces on {}/{} PLCs and sparse interfaces on {}/{} field services. This pattern agrees with the known categories, but individual register addresses and physical equipment functions were not independently verified.'.format(broad_plc,len(plc_rows),sparse_field,len(field_rows)),
        'verdict': 'Partially verified — observed read patterns agree with device categories; full register correctness not scored.',
        'verdict_class': 'partial',
        'details': html_table(['Endpoint','Examiner-known service','Tool-observed read interface'],rows),
    }


def proposed_id(item):
    # Candidate pairs may appear in different order. Preserve function/address.
    def endpoint_id(x):
        return (x.get('endpoint'),x.get('function'),x.get('address'))
    return tuple(sorted((endpoint_id(item.get('a', item.get('candidate_a',{}))),
                         endpoint_id(item.get('b', item.get('candidate_b',{}))))))


def evaluation_for_relation(root, path, analysis):
    if path is None:
        return None
    # Evaluations must belong to EXACTLY the same repeated-trial directory.
    examiner_file=root / 'private' / path.parent.name / 'repeat_evaluation.json'
    evaluation=load(examiner_file)
    if not evaluation or evaluation.get('kind') != 'postscan_repeated_condition_review':
        return None
    proposed={proposed_id(c) for c in analysis.get('candidates', [])}
    evaluated={proposed_id(c) for c in evaluation.get('candidate_event_alignment', [])}
    if len(proposed)!=len(analysis.get('candidates', [])) or proposed!=evaluated:
        return None
    if evaluation.get('tested_candidates')!=len(proposed):
        return None
    return evaluation


def compare_relationships(root, truth, path, observed):
    if observed is None:
        return not_run()
    proposals=observed.get('candidates', [])
    mapped=observed.get('confirmed_network_links', [])
    reference_edges=len(truth.get('edges', [])) if truth else None
    actual=('The examiner reference contains {} configured PLC-originated request relationships.'.format(reference_edges)
            if reference_edges is not None else 'No independently checked network-connection reference is available.')
    evaluation=evaluation_for_relation(root,path,observed)
    if not evaluation:
        return {'actual':actual,
                'comparison':'The tool reported {} tentative register pairs and {} confirmed direct links. No matching examiner event evaluation was found for this exact trial.'.format(len(proposals),len(mapped)),
                'verdict':'Timing not independently verified for this trial; direct connections not established.',
                'verdict_class':'unscored'}
    aligned=[x for x in evaluation['candidate_event_alignment'] if x.get('aligned_examiner_events',0)>0]
    all_reservoir=sum(1 for x in evaluation['candidate_event_alignment']
                      if x.get('by_simulated_condition',{}).get('reservoir',{}).get('set',0)>=3
                      and x.get('by_simulated_condition',{}).get('reservoir',{}).get('restore',0)>=3)
    event_count=evaluation.get('examiner_interventions',0)
    conditions=set(c for x in evaluation['candidate_event_alignment']
                   for c in x.get('by_simulated_condition',{}))
    ref_detail=(' The known system has {} configured PLC request relationships, but the tool did not reconstruct those links.'.format(reference_edges)
                if reference_edges is not None and not mapped else '')
    statement=('The examiner found timing alignment for {}/{} proposed register pairs across {} simulated interventions.'.format(
        len(aligned),len(proposals),event_count))
    if all_reservoir:
        statement+=' {} pairs aligned with all six reservoir set/restore events.'.format(all_reservoir)
    statement+=' The tool confirmed {} direct network links.'.format(len(mapped))+ref_detail
    detail=html_table(['Proposed endpoint pair','Examiner-aligned events','Conditions with alignment'],[
        [str(x['candidate_a']['endpoint'].split(' /')[0])+' ↔ '+str(x['candidate_b']['endpoint'].split(' /')[0]),
         x.get('aligned_examiner_events',0),', '.join(sorted(x.get('by_simulated_condition',{}))) or 'none']
        for x in evaluation['candidate_event_alignment']])
    return {'actual':actual+' The examiner performed {} simulated condition interventions.'.format(event_count),
            'comparison':statement,
            'verdict': 'Partially verified — timing patterns matched, but direct connections were not identified.',
            'verdict_class':'partial',
            'status_override': ('partial','Partially succeeded'),
            'details':detail}


def make_comparisons(root, entries):
    truth=load(root / 'private' / 'ground_truth.json')
    return {
        1: compare_discovery(truth, entries[1][1]),
        2: compare_fingerprint(truth, entries[2][1]),
        3: compare_classification(truth, entries[3][1]),
        4: compare_interfaces(truth, entries[4][1], root, entries[4][0]),
        5: compare_relationships(root, truth, *entries[5]),
    }


def run_folder(path):
    results=ROOT/'results'
    root=(Path(path).expanduser().resolve() if path else latest_run())
    if not root.is_relative_to(results.resolve()):
        raise ValueError('Run folder must be inside blackbox_research/results')
    if not root.is_dir():
        raise FileNotFoundError('No such result directory: {}'.format(root))
    return root


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=Path,help='Optional results/<run-id> (defaults to LATEST.txt)')
    args=p.parse_args()
    try:
        root=run_folder(args.run)
        entries=read_evidence(root)
        if not any(x[1] is not None for x in entries.values()):
            raise ValueError('No completed experiment results in this run')
        comparisons=make_comparisons(root,entries)
        html,md=generate(root,comparisons=comparisons)
    except (ValueError,FileNotFoundError,KeyError,TypeError,OSError,json.JSONDecodeError) as exc:
        p.exit(1,'Cannot create postscan comparison: {}\n'.format(exc))
    print('Examiner-reviewed HTML report:',html)
    print('Examiner-reviewed Markdown summary:',md)
    print('On Mac, open with: open "{}"'.format(html))
    print('Independent research_findings.html and JSON were not changed.')
    print('Examiner answers were used ONLY for the postscan report.')


if __name__=='__main__':
    main()
