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
    rows = []
    changes = enhanced.get('hmi_fields_changed_by_role', {})
    changed_roles = sorted(role for role, fields in changes.items() if fields)
    change_description = (', '.join(esc(x) for x in changed_roles)
                          if changed_roles else 'None detected')
    conditional = enhanced.get('conditional_one_to_one') or {}
    forced = conditional.get('forced_if_assumption_holds') or {}
    conditional_text = (
        'Only a conditional ranking; no unique PLC functions were established by this assumption.'
        if not forced else ', '.join('{} to {}'.format(esc(role), esc(ip))
                                  for role, ip in sorted(forced.items()))
    )
    for item in checked:
        details = []
        for x in item.get('evidence', [])[:3]:
            details.append('{} ×{} → {}'.format(esc(x.get('hmi_field')), esc(x.get('scale')),
                                                    esc(x.get('modbus_registers'))))
        rows.append('<tr>' + ''.join('<td>{}</td>'.format(esc(v)) for v in (
            item['hmi_role'], item['observer_status'], item['observer_candidate'],
            item['actual_ip'], item['evaluation']
        )) + '<td>' + '; '.join(details) + '</td></tr>')
    hmi = enhanced.get('hmi') or {}
    expl = 'HMI was not discovered from the connected networks.' if not hmi else (
        'HTTP discovery found {} and extracted API route {} without being told either address.'
        .format(esc(hmi.get('address')), esc(hmi.get('discovered_path'))))
    return '''<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>HMI Assisted Identification — Verified Feasibility</title>
<style>body{{font:16px/1.55 -apple-system,BlinkMacSystemFont,system-ui,Arial,sans-serif;
max-width:1160px;margin:34px auto;padding:0 22px;color:#20313c;background:#f7f9fa}}
h1{{font-size:32px}}h2{{font-size:22px;margin-top:36px}}table{{width:100%;border-collapse:collapse;background:white}}
tr:nth-child(even){{background:#f2f6f8}}th,td{{padding:12px;border:1px solid #d5dfe5;text-align:left;vertical-align:top}}
pre{{white-space:pre-wrap}}code{{background:#eaf0f3;padding:2px 4px}}.note{{border-left:4px solid #527a8d;
padding:12px 16px;background:#edf3f6}}p{{margin:13px 0}}</style></head><body>
<h1>HMI-assisted PLC identification: Independent discovery and examiner check</h1>
<p class="note"><strong>Separate experiment.</strong> The original five Modbus-only reports and JSON results were not modified. The observer received the original saved endpoint/classification inventory, but never any examiner PLC role-to-IP mapping, Docker configuration, or hardcoded HMI address/API path.</p>
<h2>Modbus-only baseline (saved, target-validated)</h2>
<p>Original saved run: <code>{run}</code>; Modbus endpoints: <strong>{endpoints}</strong>;
PLC-like candidates: <strong>{plcs}</strong>; field candidates: <strong>{fields}</strong>.
The original Modbus-only tool did <strong>not</strong> assign PLC physical functions.</p>
<h2>New HMI evidence</h2>
<p>{discover}</p><p>HMI self-reported PLC roles: <strong>{roles}</strong>.</p>
<p>HMI roles listed are not exact IP mappings; numeric matching against PLC registers is an additional inference.</p>
<h2>Role-to-IP matching and examiner verification</h2>
<table><thead><tr><th>HMI function</th><th>Tool assessment</th><th>Tool's top candidate</th>
<th>Actual IP (examiner only)</th><th>Examiner verdict</th><th>Automatic matching signals (examples)</th></tr></thead>
<tbody>{rows}</tbody></table>
<p><strong>Results:</strong> Correct tentative candidates: {correct}; Incorrect tentative candidates: {wrong};
Ambiguous or unclaimed: {ambiguous}.</p>
<h2>Time-varying evidence</h2>
<p>Observation rounds: <strong>{rounds}</strong>; named HMI roles with changed non-counter measurements: <strong>{changed_count}</strong>. Roles with changed measurements: {changed_roles}.</p>
<p>If no process measurements changed, additional snapshots alone do not resolve role-to-IP ambiguities. Dynamic counters/heartbeat fields do not by themselves prove PLC identity.</p>
<h2>Conditional one-to-one analysis (not a verified claim)</h2>
<p>The test also asks whether unique role-to-IP assignments could follow if every HMI role corresponds to a distinct discovered PLC endpoint. It retains near-equal solutions rather than guessing.</p>
<p>Near-optimal possible assignments: <strong>{possible_count}</strong>. Forced matches under that assumption: {conditional_text}.</p>
<p><strong>These conditional matches are NOT counted in the correct-candidate metric.</strong></p>
<h2>What these results mean</h2>
<p><strong>Candidate_static</strong> means the program found distinctive matching fixed values. These can coincide by chance and do not independently prove controller roles.
<strong>Candidate_dynamic</strong> means at least one matching value changed during the observations, but still requires validation across controlled conditions.
<strong>Ambiguous</strong> means the tool abstained from assigning an exact PLC IP.</p>
<p>Examiner verification occurred <strong>after</strong> the observer stopped. The correct IPs were never mounted in the observer.</p>
<p class="note">This HMI test only sends HTTP GET requests and Modbus FC03/FC04 reads. It scans attached private networks using a limited generic list of web ports. It does not run experiments 1–5 again if the matching saved data are valid.</p>
</body></html>'''.format(
        run=esc(baseline.get('saved_run')), endpoints=baseline.get('total_discovered', 0),
        plcs=baseline.get('plc_candidates', 0), fields=baseline.get('field_candidates', 0),
        discover=expl, roles=esc(', '.join(hmi.get('plc_roles', [])) if hmi else 'None'),
        rows=''.join(rows) if rows else '<tr><td colspan="6">No role matching evidence available.</td></tr>',
        correct=metrics['correct_tentative_candidates'], wrong=metrics['incorrect_tentative_candidates'],
        ambiguous=metrics['ambiguous_roles'],
        rounds=enhanced.get('samples', 0),
        changed_count=len(changed_roles), changed_roles=change_description,
        possible_count=conditional.get('near_optimal_assignment_count', 0),
        conditional_text=conditional_text)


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
