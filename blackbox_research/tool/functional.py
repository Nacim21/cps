#!/usr/bin/env python3
"""External-only, READ-ONLY Modbus functional interface inventory.

The tool is deliberately incapable of recovering undisclosed physical roles or
unobserved peer-to-peer edges from its own client/server reads. It does not use
lab configuration or IP/port-role heuristics.
"""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import time

from common import save_json
from fingerprint import read_inventory, read_value

# Generic Modbus register addresses, independent of this laboratory's map.
EXTRA_ADDRESSES = tuple(range(16, 31)) + (32, 48, 64, 96, 128)
REG_FUNCTIONS = (3, 4)
SAMPLE_LIMIT_PER_ENDPOINT = 8


def validated_inputs(inventory_file, identification_file):
    endpoints, priors = read_inventory(inventory_file)
    permitted = {(e['ip'], e['port'], e['unit']) for e in endpoints}
    data = json.loads(Path(identification_file).read_text())
    if data.get('kind') != 'external_read_surface_classification' or data.get('observation_mode') != 'active_queries_only':
        raise ValueError('Use identification.json from active-only identify_run.py')
    if data.get('prior_knowledge') != priors:
        raise ValueError('Identification prior does not match the own active-scan inventory')
    rows = data.get('endpoints')
    if not isinstance(rows, list) or len(rows) != len(permitted):
        raise ValueError('Identification file endpoint count mismatch')
    observed = set()
    clean = []
    for row in rows:
        key = row.get('ip'), row.get('port'), row.get('unit')
        if key not in permitted or key in observed:
            raise ValueError('Identification endpoint is missing, repeated, or outside scope')
        observed.add(key)
        old = row.get('read_probes')
        if not isinstance(old, list) or len(old) > 1024:
            raise ValueError('Missing or oversized independent read-probe evidence')
        for p in old:
            if p.get('function') not in (1, 2, 3, 4) or not isinstance(p.get('address'), int) or not 0 <= p['address'] <= 65535:
                raise ValueError('Invalid old read-probe evidence')
            if p.get('status') not in ('success', 'exception', 'error'):
                raise ValueError('Invalid old read-probe result')
        clean.append({'ip': key[0], 'port': key[1], 'unit': key[2], 'previous_read_probes': old})
    return clean, priors


def summarize_surface(probes):
    ok = [p for p in probes if p['status'] == 'success']
    per_function = {str(fc): sorted({p['address'] for p in ok if p['function'] == fc}) for fc in (1, 2, 3, 4)}
    supported = {fc for fc, addresses in per_function.items() if addresses}
    if {'1', '2', '3', '4'} <= supported:
        kind = 'broad_multi_class_interface'
        hint = 'Controller-like multi-class memory surface; physical role unverified'
    elif {'3', '4'} <= supported:
        kind = 'holding_and_input_register_interface'
        hint = 'Combined holding/input register interface; cannot assume writes are accepted'
    elif '4' in supported and '3' not in supported:
        kind = 'input_register_only_interface'
        hint = 'Telemetry-oriented register interface; does not prove a sensor'
    elif '3' in supported and '4' not in supported:
        kind = 'holding_register_only_interface'
        hint = 'Holding-register interface; does not prove an actuator'
    elif supported:
        kind = 'other_read_interface'
        hint = 'Readable Modbus data; no reliable functional assignment'
    else:
        kind = 'unknown'
        hint = 'No supported sampled data was recovered'
    return {'observable_interface': kind, 'possible_functional_clue': hint,
            'confidence_in_physical_purpose': 'unknown', 'physical_purpose': 'unknown',
            'successful_addresses_by_read_function': per_function,
            'sampled_read_success_count': len(ok), 'sampled_read_total': len(probes)}


def sample_channels(probes, maximum=SAMPLE_LIMIT_PER_ENDPOINT):
    """Choose channels from prior own read results, not the known testbed map."""
    available = {(p['function'], p['address']) for p in probes
                 if p.get('status') == 'success' and p.get('function') in REG_FUNCTIONS}
    # Balanced selection so FC3 does not crowd out FC4.
    ordered = []
    for address in sorted({addr for _, addr in available}):
        for fc in (4, 3):
            if (fc, address) in available:
                ordered.append((fc, address))
    return ordered[:maximum]


def observations_summary(readings):
    values = defaultdict(list)
    for sample in readings:
        for item in sample['channels']:
            if item.get('status') == 'success':
                values[(item['function'], item['address'])].append(item['value'])
    return [{'function': fc, 'address': address, 'samples': len(seq),
             'distinct_values': len(set(seq)), 'first': seq[0], 'last': seq[-1],
             'changed_in_observation': len(set(seq)) > 1}
            for (fc, address), seq in sorted(values.items())]


def collect(inventory_file, identification_file, rounds=4, gap=4, rate=10, timeout=.6):
    if not 2 <= rounds <= 12 or not 0 <= gap <= 20 or not 0.5 <= rate <= 12 or not 0.1 <= timeout <= 2:
        raise ValueError('Use rounds 2..12, gap 0..20, rate 0.5..12, timeout 0.1..2')
    endpoints, priors = validated_inputs(inventory_file, identification_file)
    pace_at = time.monotonic()
    transaction = 21000

    def paced_read(ep, fc, address):
        nonlocal pace_at, transaction
        now = time.monotonic()
        if now < pace_at:
            time.sleep(pace_at - now)
        pace_at = max(time.monotonic(), pace_at) + (1.0 / rate)
        transaction = (transaction + 1) % 65000
        return read_value(ep['ip'], ep['port'], ep['unit'], fc, address, timeout, transaction)

    records = []
    for ep in endpoints:
        original = ep['previous_read_probes']
        new = []
        for fc in REG_FUNCTIONS:
            for address in EXTRA_ADDRESSES:
                value = paced_read(ep, fc, address)
                new.append({'function': fc, 'address': address, **value})
        merged = original + new
        profile = summarize_surface(merged)
        record = {'ip': ep['ip'], 'port': ep['port'], 'unit': ep['unit'],
                  'functional_interface': profile,
                  'extra_read_probes': new,
                  'selected_observation_channels': [{'function': fc, 'address': address}
                                                    for fc, address in sample_channels(merged)],
                  'observations': []}
        records.append(record)
        print('{}:{}  surface={}  reads={}/{}'.format(
            ep['ip'], ep['port'], profile['observable_interface'],
            profile['sampled_read_success_count'], profile['sampled_read_total']), flush=True)

    for round_no in range(rounds):
        if round_no:
            time.sleep(gap)
        for ep in records:
            readings = []
            for channel in ep['selected_observation_channels']:
                response = paced_read(ep, channel['function'], channel['address'])
                readings.append({**channel, **response})
            ep['observations'].append({'round': round_no + 1,
                                       'timestamp_utc': datetime.now(timezone.utc).isoformat(),
                                       'channels': readings})
        print('Read-only snapshot {}/{} completed'.format(round_no + 1, rounds), flush=True)
    for ep in records:
        ep['observed_register_changes'] = observations_summary(ep['observations'])
    counts = defaultdict(int)
    for ep in records:
        counts[ep['functional_interface']['observable_interface']] += 1
    return {'schema_version': 1, 'kind': 'independent_external_functional_surface',
            'created_utc': datetime.now(timezone.utc).isoformat(),
            'prior_knowledge': priors,
            'inputs': 'own active-only inventory and own prior read-only identification results',
            'additional_functions': list(REG_FUNCTIONS),
            'additional_addresses': list(EXTRA_ADDRESSES),
            'observation_rounds': rounds, 'endpoints': records,
            'summary': {'endpoints_examined': len(records), 'observable_interface_counts': dict(counts)},
            'peer_links': [],
            'peer_links_status': 'not_directly_observable_from_own_client_server_replies',
            'actual_physical_roles_status': 'not_identified',
            'limitations': [
                'No source, configuration, examiner truth, peer traffic captures, or role-by-IP labels were provided to the tool.',
                'No Modbus writes or process interventions were sent by the tool.',
                'Successful holding-register reads (FC3) do not establish write access.',
                'A broad Modbus service is not definitive PLC proof; a narrow service is not definitive field-device proof.',
                'Raw values and register variations cannot identify temperature, water level, gates, valves, or physical units without independent semantic evidence.',
                'Normal PLC-to-device communication edges cannot be established from an independent client\'s Modbus replies.',
                'Only the declared subnet, candidate ports, and unit were explored; unseen devices may exist.',
                'These samples alone cannot prove any direct peer-to-peer connection.'
            ]}


def render_html(data):
    rows = []
    for ep in data['endpoints']:
        profile = ep['functional_interface']
        fcs = profile['successful_addresses_by_read_function']
        changes = [item for item in ep['observed_register_changes'] if item['changed_in_observation']]
        change_text = ', '.join('FC{}:{}'.format(i['function'], i['address']) for i in changes[:12]) or 'None observed'
        rows.append('<tr><td>{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
            html.escape('{}:{}'.format(ep['ip'], ep['port'])),
            html.escape(profile['observable_interface']),
            html.escape(profile['possible_functional_clue']),
            html.escape('FC1 {}, FC2 {}, FC3 {}, FC4 {}'.format(*(len(fcs[str(x)]) for x in (1, 2, 3, 4)))),
            html.escape(change_text)))
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>External-only functional interface evidence</title>'
            '<style>body{{font:16px/1.55 system-ui;max-width:1150px;margin:35px auto;padding:0 16px}}'
            'table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ccc;padding:9px;vertical-align:top;text-align:left}}'
            'tr:nth-child(even){{background:#f6f8fa}}small{{color:#444}}</style>'
            '<h1>External-only functional interface evidence</h1>'
            '<p>Evidence comes ONLY from the tool\'s own Modbus read replies and prior active-only discoveries.</p>'
            '<p><strong>Endpoints examined: {}</strong>. No register writes or supplied internal traffic.</p>'
            '<table><thead><tr><th>Endpoint</th><th>Observed interface</th><th>Possible clue, not role proof</th>'
            '<th>Accessible addresses by read function</th><th>Registers changing during snapshots</th>'
            '</tr></thead><tbody>{}</tbody></table>'
            '<p><strong>Still unknown:</strong> exact physical roles (e.g., spillway, inlet, temperature), actual peer-to-peer communication '
            'edges, and unexposed endpoints. A holding register is not necessarily writable. Numeric values are not named physical quantities.</p>'
            '<p>Details, individual responses, and limitations: <code>functions.json</code>.</p></html>').format(
                data['summary']['endpoints_examined'], ''.join(rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', required=True)
    parser.add_argument('--identification', required=True)
    parser.add_argument('--out', required=True)
    parser.add_argument('--html', required=True)
    parser.add_argument('--rounds', type=int, default=4)
    parser.add_argument('--gap', type=float, default=4)
    parser.add_argument('--rate', type=float, default=10)
    parser.add_argument('--timeout', type=float, default=.6)
    args = parser.parse_args()
    try:
        data = collect(args.inventory, args.identification, args.rounds, args.gap, args.rate, args.timeout)
    except (ValueError, TypeError, KeyError, OSError, json.JSONDecodeError) as exc:
        parser.exit(1, 'Stopped: {}\n'.format(exc))
    save_json(args.out, data)
    Path(args.html).write_text(render_html(data))
    print('Finished: read-only functional surface report. Exact physical meanings and peer links remain unconfirmed.', flush=True)


if __name__ == '__main__':
    main()
