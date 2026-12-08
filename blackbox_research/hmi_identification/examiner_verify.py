#!/usr/bin/env python3
"""Examiner-only post-run verifier. Never mount this file into the observer."""
import html
import json
from pathlib import Path
import subprocess
import sys

# Truth known exclusively to examiner after discovery has completed.
ROLE_SERVICES = {
    'spillway': 'openplc',
    'inlet': 'openplc-inlet',
    'temperature': 'openplc-temp',
    'supervisor': 'openplc-supervisor',
    'downstream': 'openplc-downstream'
}


def cli(args, cwd=None):
    out = subprocess.run(args, cwd=cwd, check=True, capture_output=True, text=True)
    return out.stdout.strip()


def ground_truth(lab):
    result = {}
    for role, service in ROLE_SERVICES.items():
        cid = cli(['docker', 'compose', 'ps', '-q', service], cwd=lab)
        if not cid:
            raise RuntimeError('Missing controller ' + service)
        obj = json.loads(cli(['docker', 'inspect', cid]))[0]
        attached = obj['NetworkSettings']['Networks']
        ips = [v['IPAddress'] for name, v in attached.items()
               if name.endswith('modbus-lab') and v.get('IPAddress')]
        if len(ips) != 1:
            raise RuntimeError('Could not determine unique Modbus IP of ' + service)
        result[role] = ips[0]
    return result


def esc(value):
    return html.escape(str(value), quote=True)


def evaluate(baseline, enhanced, actual):
    checked = []
    for item in enhanced.get('rankings', []):
        role = item['role']
        proposed_endpoint = item.get('candidate_endpoint')
        proposed_ip = proposed_endpoint.rsplit(':', 1)[0] if proposed_endpoint else None
        expected = actual.get(role)
        claimed = item.get('status', '').startswith('candidate_')
        if expected is None:
            verdict = 'Not scored: HMI label not in examiner reference'
        elif claimed and proposed_ip == expected:
            verdict = 'Correct tentative candidate'
        elif claimed:
            verdict = 'Incorrect tentative candidate'
        else:
            verdict = 'Ambiguous: no definitive candidate claimed'
        checked.append({
            'hmi_role': role, 'observer_status': item.get('status'),
            'observer_candidate': proposed_endpoint, 'actual_ip': expected,
            'top_candidate_happens_to_match': proposed_ip == expected,
            'evaluation': verdict, 'evidence': (item.get('top_candidates') or [{}])[0].get('evidence', [])
        })
    metrics = {
        'saved_modbus_endpoints': baseline.get('total_discovered', 0),
        'saved_plc_candidates': baseline.get('plc_candidates', 0),
        'hmi_discovered': bool(enhanced.get('hmi')),
        'hmi_roles_seen': len((enhanced.get('hmi') or {}).get('plc_roles', [])),
        'correct_tentative_candidates': sum(x['evaluation'] == 'Correct tentative candidate' for x in checked),
        'incorrect_tentative_candidates': sum(x['evaluation'] == 'Incorrect tentative candidate' for x in checked),
        'ambiguous_roles': sum(x['evaluation'].startswith('Ambiguous') for x in checked)
    }
    return checked, metrics


def html_report(baseline, enhanced, checked, metrics):
    from simple_hmi_report import render_html
    return render_html(baseline, enhanced, checked, metrics)


def main():
    if len(sys.argv) != 3:
        raise SystemExit('Usage: python3 examiner_verify.py OUTPUT_DIRECTORY DAM_LAB_DIRECTORY')
    out = Path(sys.argv[1]).expanduser().resolve()
    lab = Path(sys.argv[2]).expanduser().resolve()
    baseline = json.loads((out / 'baseline_summary.json').read_text())
    enhanced = json.loads((out / 'enhanced.json').read_text())
    truth = ground_truth(lab)
    checked, metrics = evaluate(baseline, enhanced, truth)
    (out / 'examiner_only.json').write_text(json.dumps({
        'ground_truth_role_to_ip': truth,
        'observer_evaluations': checked,
        'metrics': metrics
    }, indent=2) + '\n')
    report = out / 'hmi_feasibility_verified.html'
    report.write_text(html_report(baseline, enhanced, checked, metrics))
    print('Original saved Modbus endpoints:', baseline.get('total_discovered', 0))
    print('New HMI discovered:', metrics['hmi_discovered'], '| roles:', metrics['hmi_roles_seen'])
    for item in checked:
        print('{hmi_role}: {observer_candidate} [{observer_status}] -> {evaluation}'.format(**item))
    print('Correct candidate(s):', metrics['correct_tentative_candidates'],
          '| incorrect:', metrics['incorrect_tentative_candidates'],
          '| ambiguous:', metrics['ambiguous_roles'])
    print('Verified HMI report:', report)


if __name__ == '__main__':
    main()
