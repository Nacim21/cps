#!/usr/bin/env python3
"""Shared read-only register snapshot collector for experiment 05.

No private schedules or internal packet captures. Does not infer network links.
"""
from datetime import datetime, timezone
from pathlib import Path
import json
import time
from collections import defaultdict

from common import save_json
from fingerprint import read_inventory, read_value


def validate_inputs(inventory_path, functional_path):
    endpoints, priors = read_inventory(inventory_path)
    raw = json.loads(Path(functional_path).read_text())
    if raw.get('kind') != 'independent_external_functional_surface':
        raise ValueError('Expected functional discovery generated from own read replies')
    if raw.get('prior_knowledge') != priors:
        raise ValueError('Functional prior does not match active scanner inventory')
    details = raw.get('endpoints')
    if not isinstance(details, list) or len(details) != len(endpoints):
        raise ValueError('Functional observations do not match inventory size')
    lookup = {}
    for item in details:
        key = item.get('ip'), item.get('port'), item.get('unit')
        if key in lookup:
            raise ValueError('Duplicated functional endpoint')
        evidence = item.get('functional_interface', {}).get('successful_addresses_by_read_function', {})
        selected = item.get('selected_observation_channels')
        if not isinstance(selected, list) or len(selected) > 8:
            raise ValueError('Invalid earlier observation channels')
        channels = []
        for channel in selected:
            fc, address = channel.get('function'), channel.get('address')
            if fc not in (3, 4) or type(address) is not int or address not in evidence.get(str(fc), []):
                raise ValueError('Channel is not supported by prior independent read evidence')
            if (fc, address) not in channels:
                channels.append((fc, address))
        lookup[key] = channels
    actual = {(e['ip'], e['port'], e['unit']) for e in endpoints}
    if set(lookup) != actual:
        raise ValueError('Functional endpoint addresses differ from independent scanner')
    return [{**e, 'channels': lookup[(e['ip'], e['port'], e['unit'])]} for e in endpoints], priors


def channel_series(rounds):
    observed = defaultdict(dict)
    for row in rounds:
        n = row['round']
        for ep in row['endpoints']:
            endpoint = '{}:{} / unit {}'.format(ep['ip'], ep['port'], ep['unit'])
            for ch in ep['channels']:
                name = (endpoint, ch['function'], ch['address'])
                observed[name][n] = ch['value'] if ch['status'] == 'success' else None
    return observed


def collect(inventory_path, functional_path, seconds=240, rate=10, timeout=.6, out_dir=None):
    if not 30 <= seconds <= 600 or not .5 <= rate <= 12 or not .1 <= timeout <= 2:
        raise ValueError('Use seconds 30..600, rate 0.5..12, timeout 0.1..2')
    endpoints, priors = validate_inputs(inventory_path, functional_path)
    output = Path(out_dir) if out_dir else None
    if output:
        output.mkdir(parents=True, exist_ok=True)
        save_json(output / 'started.json', {'utc': datetime.now(timezone.utc).isoformat(),
                    'mode': 'external_read_only', 'duration_seconds': seconds})
    rounds = []
    transaction = 17000
    next_read = time.monotonic()
    start = time.monotonic()
    end = start + seconds
    while time.monotonic() < end:
        row = {'round': len(rounds) + 1, 'timestamp_utc': datetime.now(timezone.utc).isoformat(),
               'endpoints': []}
        for ep in endpoints:
            samples = []
            for fc, address in ep['channels']:
                now = time.monotonic()
                if now >= end:
                    break
                if now < next_read:
                    time.sleep(next_read-now)
                next_read = max(next_read, time.monotonic()) + (1.0 / rate)
                transaction = (transaction + 1) % 65000
                reply = read_value(ep['ip'], ep['port'], ep['unit'], fc, address, timeout, transaction)
                samples.append({'function': fc, 'address': address, **reply})
            row['endpoints'].append({'ip': ep['ip'], 'port': ep['port'], 'unit': ep['unit'],
                                     'channels': samples})
        rounds.append(row)
        if output:
            with (output / 'snapshots.jsonl').open('a') as f:
                f.write(json.dumps(row, sort_keys=True)+'\n')
        if len(rounds) % 5 == 0:
            print('External-only read round {} completed'.format(len(rounds)), flush=True)
        if not any(ep['channels'] for ep in endpoints):
            break
    return {'schema_version': 1,
            'kind': 'independent_external_relationship_observation',
            'observation_mode': 'own_modbus_read_replies_only',
            'created_utc': datetime.now(timezone.utc).isoformat(),
            'prior_knowledge': priors, 'rounds': len(rounds),
            'requested_seconds': seconds,
            'endpoints_examined': len(endpoints),
            'raw_snapshots': 'snapshots.jsonl'}
