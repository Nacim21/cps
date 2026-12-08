#!/usr/bin/env python3
"""Concise, source-separated HMI HTML report from existing observer/examiner JSON.

No simulator access is required to re-render a saved result. The HTML displays
observer findings separately from examiner-only verification; it never upgrades
ambiguous tool results into independently discovered PLC identities.
"""
import argparse
import html
import json
import os
from pathlib import Path
import shutil


def escape(value):
    return html.escape(str(value), quote=True)


def _classification(row):
    evaluation = str(row.get('evaluation') or '')
    if evaluation == 'Correct tentative candidate':
        return 'Confirmed correct', 'success', 'correct'
    if evaluation == 'Incorrect tentative candidate':
        return 'Incorrect match', 'failure', 'incorrect'
    if evaluation.startswith('Ambiguous'):
        return 'Not resolved', 'neutral', 'unresolved'
    return 'Not verified', 'neutral', 'unresolved'


def _sorted_rows(checked):
    order = {'correct': 0, 'incorrect': 1, 'unresolved': 2}
    return sorted(checked, key=lambda r: (order[_classification(r)[2]], str(r.get('hmi_role', '')).lower()))


def _short_evidence(row):
    fields = [str(i.get('hmi_field') or '').lower() for i in row.get('evidence', []) if isinstance(i, dict)]
    if not fields:
        return 'Matching HMI and Modbus readings'
    descriptions = []
    if any('temperature' in f for f in fields):
        descriptions.append('temperature')
    if any('flow' in f for f in fields):
        descriptions.append('flow')
    if any('threshold' in f for f in fields):
        descriptions.append('alarm or warning limits')
    if any('gate' in f for f in fields):
        descriptions.append('gate values')
    if any('inlet' in f or 'valve' in f for f in fields):
        descriptions.append('inlet values')
    if not descriptions:
        return 'Matching HMI and Modbus readings'
    return ', '.join(descriptions[:3]).capitalize()


def _int_or_none(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def render_html(baseline, enhanced, checked, metrics=None):
    """Return a short HTML summary for one saved experiment run."""
    checked = list(checked or [])
    metrics = metrics or {}
    hmi = enhanced.get('hmi') or {}
    roles = [str(role) for role in (hmi.get('plc_roles') or [])]
    address = hmi.get('address')
    api = hmi.get('discovered_path')
    address_was_supplied = bool(enhanced.get('known_hmi_address_supplied'))
    api_was_supplied = bool(enhanced.get('known_api_path_supplied'))

    original_endpoints = _int_or_none(baseline.get('total_discovered'))
    plc_candidates = _int_or_none(baseline.get('plc_candidates'))
    field_candidates = _int_or_none(baseline.get('field_candidates'))
    saved_run = baseline.get('saved_run')

    def value(v, suffix=''):
        return escape(v) + suffix if v is not None else 'Not available'

    previous_rows = [
        ('Reachable Modbus services', value(original_endpoints)),
        ('Possible PLC controllers', value(plc_candidates)),
        ('Possible field devices', value(field_candidates)),
        ('Individual PLC functions', 'Not identified'),
        ('Direct communication links', 'Not confirmed'),
    ]
    previous_html = ''.join(
        '<tr><th scope="row">{}</th><td>{}</td></tr>'.format(escape(title), val)
        for title, val in previous_rows
    )

    correct = sum(_classification(r)[2] == 'correct' for r in checked)
    incorrect = sum(_classification(r)[2] == 'incorrect' for r in checked)
    unresolved = sum(_classification(r)[2] == 'unresolved' for r in checked)

    def hmi_found_label(thing, was_supplied):
        if not thing:
            return 'Not found'
        return 'Found automatically' if not was_supplied else 'Accessible (address supplied)'

    new_rows = [
        ('HMI web interface', hmi_found_label(address, address_was_supplied)),
        ('HMI data interface', hmi_found_label(api, api_was_supplied)),
        ('PLC functions named by HMI', '{}'.format(len(roles))),
        ('PLC IP matches confirmed by examiner', '<span class="success">{}</span>'.format(correct)),
        ('PLC functions not matched reliably', '{}'.format(unresolved)),
        ('Incorrect matches claimed', '{}'.format(incorrect)),
    ]
    new_html = ''.join(
        '<tr><th scope="row">{}</th><td>{}</td></tr>'.format(escape(title), val)
        for title, val in new_rows
    )

    if address and api:
        hmi_detail = ('The tool found the HMI at <code>{}</code> and retrieved its data using '
                      '<code>{}</code>.').format(escape(address), escape(api))
    elif address:
        hmi_detail = 'The tool reached an HMI at <code>{}</code>.'.format(escape(address))
    else:
        hmi_detail = 'No usable HMI service was found.'
    if roles:
        role_detail = 'The HMI named these PLC functions: <strong>{}</strong>.'.format(
            escape(', '.join(roles))
        )
    else:
        role_detail = 'No PLC function names were available.'

    rounds = _int_or_none(enhanced.get('samples'))
    changed_roles = _int_or_none(enhanced.get('hmi_roles_with_changing_measurements'))
    extra = ''
    if rounds is not None and changed_roles == 0:
        extra = ('<p class="small-detail">The observer collected {} sets of readings. '
                 'The monitored process values did not change enough to separate the remaining PLCs.</p>').format(rounds)
    elif rounds is not None:
        extra = '<p class="small-detail">The observer collected {} sets of readings.</p>'.format(rounds)

    table_rows = []
    for row in _sorted_rows(checked):
        outcome, cls, category = _classification(row)
        role = str(row.get('hmi_role') or 'Unknown').capitalize()
        suggestion = row.get('observer_candidate') if category in ('correct', 'incorrect') else None
        suggestion_html = ('<code>{}</code>'.format(escape(suggestion)) if suggestion
                           else '<span class="muted">No reliable match</span>')
        actual_ip = row.get('actual_ip')
        actual_html = ('<code>{}</code>'.format(escape(actual_ip)) if actual_ip
                       else '<span class="muted">Not available</span>')
        table_rows.append('<tr><th scope="row">{}</th><td>{}</td><td>{}</td>'
                          '<td class="{}">{}</td></tr>'.format(
                              escape(role), suggestion_html, actual_html, cls, escape(outcome)))
    if not table_rows:
        table_rows.append('<tr><td colspan="4">No PLC address matches were evaluated.</td></tr>')

    confirmed_evidence = [
        str(r.get('hmi_role') or '').capitalize() + ': ' + _short_evidence(r).lower()
        for r in checked if _classification(r)[2] == 'correct'
    ]
    evidence_note = ''
    if confirmed_evidence:
        evidence_note = ('<p class="small-detail"><strong>Examples of matching measurements:</strong> '
                         '{}.</p>').format(escape('; '.join(confirmed_evidence)))

    overall = ('The HMI added equipment function names that were not available in the '
               'original Modbus-only results. The tool proposed {} address match(es) '
               'that the examiner confirmed; {} PLC function(s) remain unresolved.').format(
                   correct, unresolved)
    if incorrect:
        overall += ' The tool also made {} incorrect address match(es).'.format(incorrect)
    if not checked:
        overall = 'No automatic PLC-to-IP identification results were available for examiner comparison.'

    prior_id = '<span class="muted">Source: saved Modbus results{}</span>'.format(
        ' (' + escape(saved_run) + ')' if saved_run else '')

    return '''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PLC Identification – Research Results</title>
<style>
:root {{ color-scheme: light; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; background: #f7f9fb; color: #1e3240; font: 16px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif; }}
main {{ max-width: 1050px; padding: 0 24px; margin: 48px auto 72px; }}
.eyebrow {{ color: #3b7181; font-weight: 750; text-transform: uppercase; letter-spacing: .11em; font-size: 12px; }}
h1 {{ font-size: clamp(28px,4vw,39px); line-height: 1.18; letter-spacing: -.025em; margin: 8px 0 10px; }}
.subtitle {{ color: #567080; margin: 0 0 28px; }}
h2 {{ font-size: 22px; letter-spacing: -.015em; margin: 35px 0 13px; }}
.lead {{ color: #526b7b; margin: 0 0 14px; }}
.section {{ margin-bottom: 38px; }}
.table-wrap {{ background: #fff; border: 1px solid #d5e0e7; border-radius: 10px; overflow-x: auto; }}
table {{ border-collapse: collapse; width: 100%; min-width: 620px; }}
th,td {{ text-align: left; padding: 13px 16px; border-bottom: 1px solid #e1e8ec; vertical-align: top; }}
tr:last-child > th,tr:last-child > td {{ border-bottom: none; }}
tbody tr:nth-child(even) {{ background: #f6f9fb; }}
th {{ font-weight: 680; }}
.simple th {{ width: 59%; }}
thead th {{ background: #eef4f7; font-size: 14px; font-weight: 740; }}
.success {{ color: #12613c; font-weight: 750; }}
.failure {{ color: #9d3341; font-weight: 740; }}
.neutral {{ color: #536976; font-weight: 650; }}
.muted {{ color: #617888; }}
.small-detail {{ font-size: 14px; color: #496574; margin: 12px 0 0; }}
code {{ background: #eaf0f4; border-radius: 4px; padding: 2px 5px; overflow-wrap: anywhere; font-size: .92em; }}
.explanation {{ background: #fff; border-left: 3px solid #568397; padding: 13px 18px; margin-top: 17px; border-radius: 0 8px 8px 0; }}
.explanation p {{ margin: 0 0 9px; }}
.explanation p:last-child {{ margin: 0; }}
.conclusion {{ border-top: 1px solid #d4e1e7; padding-top: 21px; font-size: 17px; }}
@media(max-width:650px) {{ main {{ padding: 0 14px; margin: 28px auto; }} th,td {{ padding: 11px 12px; }} }}
@media print {{ body {{ background: #fff; }} main {{ margin: 15px auto; }} .table-wrap {{ overflow: visible; }} }}
</style>
</head>
<body><main>
<div class="eyebrow">Research results</div>
<h1>Modbus and HMI Discovery Results</h1>
<p class="subtitle">What the original tool found, and what the HMI added.</p>
<section class="section" aria-labelledby="previous-heading">
<h2 id="previous-heading">1. Previous findings — Modbus only</h2>
<p class="lead">The first five experiments discovered services and their readable data, but did not identify each PLC's job.</p>
<div class="table-wrap"><table class="simple"><tbody>{previous}</tbody></table></div>
<p class="small-detail">{prior_id}. Possible relationships were observed in the original research, but direct communication links were not proven.</p>
</section>
<section class="section" aria-labelledby="hmi-heading">
<h2 id="hmi-heading">2. New findings — HMI experiment</h2>
<p class="lead">The HMI supplied equipment names and live measurements that helped interpret some PLC data.</p>
<div class="table-wrap"><table class="simple"><tbody>{new}</tbody></table></div>
<div class="explanation"><p>{hmi_detail}</p><p>{role_detail}</p></div>{extra}
</section>
<section class="section" aria-labelledby="ip-heading">
<h2 id="ip-heading">3. PLC identification — examiner check</h2>
<p class="lead">The tool suggested addresses from HMI and Modbus readings. The examiner checked those suggestions after the test.</p>
<div class="table-wrap"><table>
<thead><tr><th scope="col">HMI PLC function</th><th scope="col">Tool's IP match</th>
<th scope="col">Actual IP (examiner)</th><th scope="col">Outcome</th></tr></thead>
<tbody>{verification}</tbody>
</table></div>{evidence_note}
<p class="small-detail">“Confirmed correct” means the examiner verified the tool's suggested address. “Not resolved” means the tool did not identify a unique address; the examiner's actual IP is shown only for comparison.</p>
</section>
<p class="conclusion"><strong>Conclusion:</strong> {overall}</p>
</main></body></html>
'''.format(previous=previous_html, prior_id=prior_id, new=new_html,
           hmi_detail=hmi_detail, role_detail=role_detail, extra=extra,
           verification=''.join(table_rows), evidence_note=evidence_note,
           overall=escape(overall))


def refresh_saved_report(run_directory):
    """Rewrite only the report HTML; preserve evidence and previous HTML backup."""
    run_dir = Path(run_directory).expanduser().resolve()
    filenames = ('baseline_summary.json', 'enhanced.json', 'examiner_only.json')
    paths = [run_dir / name for name in filenames]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError('Missing saved evidence: {}'.format(path))
    baseline, enhanced, examined = [json.loads(p.read_text(encoding='utf-8')) for p in paths]
    html_text = render_html(baseline, enhanced, examined.get('observer_evaluations', []), examined.get('metrics', {}))
    output = run_dir / 'hmi_feasibility_verified.html'
    backup = None
    if output.is_file():
        if output.read_text(encoding='utf-8') == html_text:
            return output, backup
        backups = run_dir.parent / '.report_backups'
        backups.mkdir(exist_ok=True)
        backup = backups / (run_dir.name + '-previous.html')
        if not backup.exists():
            shutil.copy2(output, backup)
    temp = output.with_suffix('.html.tmp')
    temp.write_text(html_text, encoding='utf-8')
    os.replace(temp, output)
    return output, backup


def main():
    parser = argparse.ArgumentParser(description='Regenerate clear HMI HTML report from saved evidence; no scanning.')
    parser.add_argument('--run', help='Directory with baseline_summary.json, enhanced.json, and examiner_only.json')
    args = parser.parse_args()
    if args.run:
        run_dir = Path(args.run)
    else:
        latest = Path(__file__).resolve().parent / 'results' / 'LATEST.txt'
        if not latest.is_file():
            parser.error('No results/LATEST.txt was found; use --run PATH')
        run_dir = Path(latest.read_text(encoding='utf-8').strip())
    output, backup = refresh_saved_report(run_dir)
    print('Simplified HMI report:', output)
    if backup:
        print('Previous HTML copy:', backup)
    print('All original JSON results are unchanged. No experiment was rerun.')


if __name__ == '__main__':
    main()
