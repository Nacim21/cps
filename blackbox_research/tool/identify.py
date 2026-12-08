#!/usr/bin/env python3
"""External-only, bounded read-only Modbus surface classification.

The executable receives ONLY an independently produced active-scan inventory.
No testbed configuration, examiner truth, PCAPs, or known device-role labels.
This identifies *candidate* service families, not verified PLC hardware/roles.
"""
import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import time

from common import save_json
from fingerprint import read_inventory, read_value, device_id

# Predeclared, lab-agnostic sample positions. Not derived from the dam register map.
ADDRESSES = tuple(range(16)) + (31, 63, 127, 255)
FUNCTIONS = (1, 2, 3, 4)  # All Modbus read functions; no writes.


def categorize(probes, identity):
    """Uncalibrated heuristic based only on protocol-level accessibility.

    Never uses IP, port, device count, simulator identity, or examiner ground truth.
    Broad != necessarily PLC, and sparse != necessarily a sensor/actuator.
    """
    total = len(probes)
    successes = [p for p in probes if p['status'] == 'success']
    per_function = {str(fc): sum(p['status'] == 'success' and p['function'] == fc
                                 for p in probes) for fc in FUNCTIONS}
    ratio = len(successes) / total if total else 0
    supported = sum(v > 0 for v in per_function.values())
    explicit = ' '.join(str(v) for v in identity.get('objects', {}).values()).lower()
    if identity.get('status') == 'success' and ('programmable logic controller' in explicit or 'plc' in explicit.split()):
        candidate, basis = 'plc_candidate', 'Self-reported PLC string (unverified)'
    elif total >= 12 and ratio >= .75 and supported >= 3:
        candidate, basis = 'plc_candidate', 'Broad Modbus read surface across multiple function classes'
    elif total >= 12 and len(successes) > 0 and ratio <= .20:
        candidate, basis = 'field_endpoint_candidate', 'Sparse Modbus read surface with address exceptions'
    else:
        candidate, basis = 'unknown', 'Read-surface evidence is insufficient for even a candidate grouping'
    return {
        'candidate_type': candidate,
        'confidence': 'low' if candidate != 'unknown' else 'unknown',
        'basis': basis,
        'physical_purpose': 'unknown',
        'peer_connections': 'not_observable_from_own_queries',
        'features': {
            'sample_count': total,
            'read_successes': len(successes),
            'success_fraction': round(ratio, 4),
            'supported_read_function_classes': supported,
            'success_by_function': per_function,
            'distinct_successful_addresses': len({p['address'] for p in successes})
        },
        'caution': 'A Modbus register-access pattern does not prove PLC hardware or a physical role.'
    }


def collect(inventory_path, rate=10, timeout=.6):
    endpoints, priors = read_inventory(inventory_path)
    if not .5 <= rate <= 12 or not .1 <= timeout <= 2:
        raise ValueError('Use --rate 0.5..12 and --timeout 0.1..2')
    interval = 1 / rate
    deadline = time.monotonic()

    def pace():
        nonlocal deadline
        now = time.monotonic()
        if now < deadline:
            time.sleep(deadline - now)
        deadline = max(time.monotonic(), deadline) + interval

    records = []
    for ep in endpoints:
        ip, port, unit = ep['ip'], ep['port'], ep['unit']
        pace()
        identity = device_id(ip, port, unit, timeout)
        probes = []
        for fc in FUNCTIONS:
            for address in ADDRESSES:
                pace()
                value = read_value(ip, port, unit, fc, address, timeout,
                                   2000 + fc * 300 + address)
                probes.append({'function': fc, 'address': address, **value})
        classification = categorize(probes, identity)
        records.append({**ep, 'device_identification': identity,
                        'read_probes': probes, 'classification': classification})
        print('{}:{}  class={}  samples={}/{}  confidence={}'.format(
            ip, port, classification['candidate_type'],
            classification['features']['read_successes'], len(probes),
            classification['confidence']), flush=True)

    tallies = {key: sum(row['classification']['candidate_type'] == key for row in records)
               for key in ('plc_candidate', 'field_endpoint_candidate', 'unknown')}
    return {
        'schema_version': 1,
        'kind': 'external_read_surface_classification',
        'created_utc': datetime.now(timezone.utc).isoformat(),
        'observation_mode': 'active_queries_only',
        'prior_knowledge': priors,
        'probe_functions': list(FUNCTIONS),
        'probe_addresses': list(ADDRESSES),
        'heuristics_predeclared': {
            'plc_candidate': 'at least 75% reads succeeded across >=3 read functions, or unverified self-identification',
            'field_endpoint_candidate': '0 < successes <=20% of all sampled reads',
            'unknown': 'other results'
        },
        'endpoints': records,
        'summary': {'endpoints_examined': len(records), **tallies},
        'peer_links': [],
        'peer_link_status': 'not_observable_from_own_queries',
        'physical_role_status': 'not_identified',
        'limitations': [
            'No examiner reference, Compose configuration, PLC source, logs, or passive captures were supplied.',
            'Classification ignores IP addresses, port conventions, and the number of PLCs in the lab.',
            'Candidate types are low-confidence heuristics. A PLC may expose a sparse map; a non-PLC may expose a broad one.',
            'No physical purpose or peer-to-peer connections can be established from these results.',
            'A reachable endpoint is not necessarily a distinct physical device.',
            'Only sampled register addresses were tested; unread addresses are unknown.',
            'All probes are read-only Modbus operations; no writes were sent.'
        ]
    }


def render_html(data):
    rows = []
    for item in data['endpoints']:
        c = item['classification']
        f = c['features']
        rows.append('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}/{}</td><td>{}</td><td>{}</td></tr>'.format(
            html.escape(item['ip'] + ':' + str(item['port'])),
            html.escape(c['candidate_type']), html.escape(c['confidence']),
            f['read_successes'], f['sample_count'],
            html.escape(str(f['success_by_function'])), html.escape(c['basis'])))
    counts = data['summary']
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<title>External-only device classification candidates</title>'
            '<style>body{{font:16px/1.55 system-ui;max-width:1080px;margin:35px auto;padding:0 15px}}'
            'table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ddd;padding:9px;vertical-align:top;text-align:left}}'
            'tr:nth-child(even){{background:#f6f7f9}}small{{color:#444}}</style>'
            '<h1>External-only device classification candidates</h1>'
            '<p>Read requests only. No answer key, source/config files, packet taps, or writes.</p>'
            '<p><strong>Examined:</strong> {} endpoints; <strong>PLC candidates:</strong> {}; '
            '<strong>field-endpoint candidates:</strong> {}; <strong>unknown:</strong> {}.</p>'
            '<table><tr><th>Endpoint</th><th>Candidate</th><th>Confidence</th>'
            '<th>Successful reads</th><th>By read function</th><th>Reason</th></tr>{}</table>'
            '<p><strong>Warning:</strong> These are low-confidence fingerprints of Modbus services, '
            'not proof of PLC hardware, physical roles, or real process connections. '
            'The tool cannot see normal peer-to-peer communications through its own read replies.</p>'
            '<p>See <code>identification.json</code> for the exact probe evidence and limitations.</p></body></html>').format(
                counts['endpoints_examined'], counts['plc_candidate'],
                counts['field_endpoint_candidate'], counts['unknown'], ''.join(rows))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--inventory', required=True)
    p.add_argument('--out', required=True)
    p.add_argument('--html', required=True)
    p.add_argument('--rate', type=float, default=10)
    p.add_argument('--timeout', type=float, default=.6)
    a = p.parse_args()
    try:
        result = collect(a.inventory, a.rate, a.timeout)
    except (ValueError, KeyError, TypeError) as exc:
        p.error(str(exc))
    save_json(a.out, result)
    Path(a.html).write_text(render_html(result))
    print('Finished: {} examined; 0 writes; no examiner data in tool.'.format(
        result['summary']['endpoints_examined']), flush=True)


if __name__ == '__main__':
    main()
