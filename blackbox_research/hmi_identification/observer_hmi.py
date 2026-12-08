#!/usr/bin/env python3
"""Unprivileged read-only HMI experiment.

Knows only previously discovered Modbus endpoints (tool's own Stage 01+03 output).
Discovers HMI host/path on its attached interfaces using public HTTP GET.
Uses Modbus FC03/FC04 only. It cannot call Docker or read examiner truth.
"""
import argparse
from collections import Counter, defaultdict
import concurrent.futures
from datetime import datetime, timezone
import ipaddress
import itertools
import json
import socket
import sys
import time
from pathlib import Path
from urllib import parse

from observer_util import (WEB_PORTS, interface_scopes, inspect_web_service,
                           modbus_read, scan_one, http_get)

DEFAULT_ROUNDS = 3
DEFAULT_INTERVAL = 2.0
REGISTER_LIMIT = 120
IGNORE = ('cycle', 'epoch', 'timestamp', 'heartbeat', 'count',
          'stale', 'age_seconds', 'uptime', 'tick')


def discover_web(scopes):
    probes = set()
    for record in scopes:
        net = ipaddress.ip_network(record['network'])
        for host in net.hosts():
            ip = str(host)
            if ip == record['own_ip']:
                continue
            for port in WEB_PORTS:
                probes.add((ip, port))
    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=48) as pool:
        for p in pool.map(scan_one, sorted(probes)):
            if p:
                found.append(p)
    return found, len(probes)


def hmi_page_and_api(web):
    """Use only addresses and same-origin routes discovered from network responses."""
    for host, port in web:
        obj = inspect_web_service(host, port)
        if obj and obj.get('state') and obj.get('discovered_path'):
            return obj
    return None


def fetch_state(discovered):
    base = discovered['address']
    path = discovered['discovered_path']
    parsed = parse.urlsplit(base + path)
    if parsed.scheme != 'http' or not parsed.hostname or not path.startswith('/'):
        raise ValueError('Discovered HMI address or path invalid')
    text = http_get(base + path)
    if text is None:
        raise RuntimeError('Discovered HMI API not responding')
    obj = json.loads(text)
    if not isinstance(obj, dict) or not isinstance(obj.get('plcs'), dict):
        raise RuntimeError('Unexpected HMI JSON schema')
    return obj


def role_fields(state, role):
    """Get numeric telemetry from role key discovered on HMI, not a role lookup."""
    source = (state.get('plcs') or {}).get(role) or {}
    pools = [('plcs.internal', source.get('internal', {})),
             ('dashboard.' + role, state.get(role, {}))]
    result = {}
    for prefix, mapping in pools:
        if not isinstance(mapping, dict):
            continue
        for key, val in mapping.items():
            if any(block in key.lower() for block in IGNORE):
                continue
            if isinstance(val, bool) or not isinstance(val, (float, int)):
                continue
            if not 1 < float(val) <= 65535:
                continue
            result[prefix + '.' + key] = val
    return result


def get_modbus_values(endpoint, windows=None):
    """Read FC03/FC04 without writes, optionally limiting to observed windows.

    A full 0..119 sweep happens initially and periodically. Between sweeps,
    ten-register windows where earlier reads showed nonzero telemetry are
    sampled more frequently. No equipment role, IP, or address is hardcoded.
    """
    host = endpoint['ip']
    port = endpoint['port']
    readings = {}
    if windows is None:
        windows = [(fc, start) for fc in (3, 4)
                   for start in range(0, REGISTER_LIMIT, 10)]
    for fc, start in sorted(set(windows)):
        _protocol, chunk = modbus_read(host, port, fc, start, 10)
        if chunk is not None:
            for offset, val in enumerate(chunk):
                readings[f'FC{fc}:R{start+offset}'] = val
        else:
            # Sparse interfaces require probing individual addresses.
            for address in range(start, start + 10):
                _, values = modbus_read(host, port, fc, address, 1)
                if values is not None:
                    readings[f'FC{fc}:R{address}'] = values[0]
    return readings


def nonzero_windows(readings):
    """Choose read windows from observed raw numeric values, without labels."""
    windows = set()
    for key, value in readings.items():
        if not isinstance(value, int) or value == 0:
            continue
        try:
            raw_fc, raw_addr = key.split(':R', 1)
            fc, addr = int(raw_fc[2:]), int(raw_addr)
        except (ValueError, IndexError):
            continue
        if fc in (3, 4) and 0 <= addr < REGISTER_LIMIT:
            windows.add((fc, (addr // 10) * 10))
    return windows


def build_time_series(samples, endpoints):
    """Return role feature and register sequences across synchronized rounds."""
    roles = sorted(set.intersection(*(set(s['hmi']['plcs']) for s in samples))) if samples else []
    feature_sequences = {}
    for role in roles:
        keys = set.intersection(*(set(role_fields(s['hmi'], role)) for s in samples))
        feature_sequences[role] = {}
        for key in keys:
            values = tuple(role_fields(s['hmi'], role)[key] for s in samples)
            factors = (1, 10, 100) if any(type(v) is float for v in values) else (1,)
            for factor in factors:
                scaled = tuple(round(v * factor) for v in values)
                if any(abs(v * factor - n) >= 0.0001 or not 2 <= n <= 65535
                       for v, n in zip(values, scaled)):
                    continue
                feature_sequences[role][(key, factor)] = scaled
    register_sequences = {}
    for endpoint in endpoints:
        key = '{}:{}'.format(endpoint['ip'], endpoint['port'])
        registers = [s['modbus'].get(key, {}) for s in samples]
        names = set.intersection(*(set(m) for m in registers))
        register_sequences[key] = {name: tuple(m[name] for m in registers) for name in names}
    return feature_sequences, register_sequences


def rank_roles(samples, endpoints):
    fs, rs = build_time_series(samples, endpoints)
    role_freq = Counter()
    device_freq = Counter()
    # Deduplicate identical timeseries within each role and each device.
    for items in fs.values():
        role_freq.update(set(items.values()))
    for items in rs.values():
        device_freq.update(set(items.values()))
    ranked = []
    for role, features in sorted(fs.items()):
        unique = {}
        for (name, scale), seq in features.items():
            if seq not in unique or (unique[seq][1] != 1 and scale == 1):
                unique[seq] = (name, scale)
        candidates = []
        for endpoint, regs in sorted(rs.items()):
            matching = defaultdict(list)
            for regname, seq in regs.items():
                matching[seq].append(regname)
            signals = []
            total = 0.0
            for seq, (name, scale) in unique.items():
                if not any(x > 1 for x in seq):
                    continue
                regnames = matching.get(seq)
                if not regnames:
                    continue
                rarity = 1 / role_freq[seq] / device_freq[seq]
                dynamic = len(set(seq)) > 1
                strength = rarity * (3.0 if dynamic else 1.0)
                if scale != 1:
                    strength *= 0.75
                total += strength
                signals.append({'hmi_field': name, 'scale': scale,
                                'sequence': list(seq),
                                'modbus_registers': sorted(regnames)[:4],
                                'is_dynamic': dynamic,
                                'score_contribution': round(strength, 3)})
            signals.sort(key=lambda x: -x['score_contribution'])
            candidates.append({'endpoint': endpoint,
                               'score': round(total, 3),
                               'matching_signals': len(signals),
                               'evidence': signals[:8]})
        candidates.sort(key=lambda d: (-d['score'], d['endpoint']))
        first = candidates[0] if candidates else None
        second = candidates[1] if len(candidates) > 1 else None
        margin = (first['score'] - second['score']) if first and second else 0.0
        has_dynamic = bool(first and any(e['is_dynamic'] for e in first['evidence']))
        status = 'ambiguous'
        if (first and first['score'] >= 1.4 and margin >= 0.75
                and first['matching_signals'] >= 2):
            status = 'candidate_dynamic' if has_dynamic else 'candidate_static'
        ranked.append({'role': role, 'status': status,
                       'candidate_endpoint': first['endpoint'] if first else None,
                       'margin': round(margin, 3),
                       'top_candidates': candidates[:3],
                       'all_candidate_scores': {x['endpoint']: x['score'] for x in candidates}})
    return ranked



def global_one_to_one_context(rankings, endpoints, near_best_margin=0.15):
    """Evaluate an explicit *conditional* one-to-one hypothesis.

    This does not establish direct independent role-to-IP evidence and never
    changes the candidate/ambiguous claims made by the primary matcher.
    Multiple nearly equal assignments are retained rather than guessed away.
    """
    names = sorted(set(f"{e['ip']}:{e['port']}" for e in endpoints))
    roles = [r['role'] for r in rankings]
    if len(roles) < 2 or len(roles) > len(names) or len(names) > 8:
        return {'status': 'not_evaluated', 'reason': 'Unsupported number of roles/endpoints'}
    matrices = {r['role']: r.get('all_candidate_scores', {}) for r in rankings}
    scored = []
    for assignment in itertools.permutations(names, len(roles)):
        score = sum(matrices[role].get(endpoint, 0) for role, endpoint in zip(roles, assignment))
        scored.append((round(score, 6), assignment))
    if not scored:
        return {'status': 'not_evaluated', 'reason': 'No assignments'}
    best = max(x[0] for x in scored)
    near_best = [a for score, a in scored if score >= best - near_best_margin]
    forced = {}
    unresolved = []
    for idx, role in enumerate(roles):
        options = sorted(set(assignment[idx] for assignment in near_best))
        if len(options) == 1 and matrices[role].get(options[0], 0) > 0:
            forced[role] = options[0]
        else:
            unresolved.append({'role': role, 'plausible_endpoints': options})
    return {
        'status': 'conditional_analysis',
        'assumption': 'Each HMI role corresponds to exactly one distinct discovered PLC endpoint',
        'best_total_score': best,
        'near_optimal_assignment_count': len(near_best),
        'near_best_margin': near_best_margin,
        'forced_if_assumption_holds': forced,
        'unresolved_under_assumption': unresolved,
        'note': 'One-to-one constraints are not independent proof. Do not count these as confirmed role identifications.'
    }


def role_changes(samples):
    """Diagnostic only: did any useful named HMI measurement change?"""
    if not samples:
        return {}
    roles = sorted(set.intersection(*(set(x['hmi'].get('plcs', {})) for x in samples)))
    changes = {}
    for role in roles:
        present = [role_fields(x['hmi'], role) for x in samples]
        keys = set.intersection(*(set(p) for p in present))
        names = sorted(k for k in keys if len({p[k] for p in present}) > 1)
        changes[role] = names[:25]
    return changes


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--inventory', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--rounds', type=int, default=DEFAULT_ROUNDS)
    p.add_argument('--interval', type=float, default=DEFAULT_INTERVAL)
    args = p.parse_args()
    if not 3 <= args.rounds <= 60 or not 0.5 <= args.interval <= 10:
        p.error('Allowed: --rounds 3..60 and --interval 0.5..10 seconds')
    inventory = json.loads(args.inventory.read_text())
    if inventory.get('origin') != 'original_read_only_modbus_results':
        raise RuntimeError('Only independently discovered Modbus inventory is accepted')
    endpoints = [e for e in inventory.get('endpoints', [])
                 if e.get('candidate_type') == 'plc_candidate']
    if not endpoints:
        raise RuntimeError('No PLC-like endpoints in the independent inventory')
    scopes = interface_scopes()
    if not scopes:
        raise RuntimeError('No directly attached private networks')
    print('Discovering HTTP endpoints using attached network interfaces...', flush=True)
    discovered, probe_count = discover_web(scopes)
    print('HTTP connection probes:', probe_count, '| open candidate ports:', len(discovered), flush=True)
    hmi = hmi_page_and_api(discovered)
    if not hmi:
        result = {'status': 'no_hmi_discovered', 'interfaces': scopes,
                  'web_probe_count': probe_count,
                  'hmi': None, 'rankings': [],
                  'used_prior_modbus_inventory': inventory['origin_run_id']}
        args.output.write_text(json.dumps(result, indent=2) + '\n')
        print('No HMI with discoverable PLC state found. No mappings claimed.', flush=True)
        return
    print('Discovered HMI at:', hmi['address'],
          '| API discovered via HTTP:', hmi['discovered_path'], flush=True)
    print('HMI self-reported roles:', ', '.join(hmi['plc_roles']), flush=True)
    observations = []
    active_windows = {}
    full_scan_rounds = []
    # Retain a full breadth scan at the beginning and once every 12 rounds.
    # Adaptive interim reads permit longer observation at lower request load.
    for i in range(args.rounds):
        full_scan = (i % 12 == 0)
        if full_scan:
            full_scan_rounds.append(i + 1)
        state = fetch_state(hmi)
        values = {}
        for ep in endpoints:
            key = '{}:{}'.format(ep['ip'], ep['port'])
            selected = None if full_scan else active_windows.get(key)
            values[key] = get_modbus_values(ep, windows=selected)
            active_windows.setdefault(key, set()).update(nonzero_windows(values[key]))
        observations.append({'hmi': state, 'modbus': values,
                             'sampled_at_utc': state.get('timestamp') or datetime.now(timezone.utc).isoformat()})
        print('Round {}/{}: {} PLC-like endpoints read{}'.format(
            i+1, args.rounds, len(values), ' [full register sweep]' if full_scan else ' [adaptive reads]'),
            flush=True)
        if i + 1 < args.rounds:
            time.sleep(args.interval)
    rankings = rank_roles(observations, endpoints)
    global_context = global_one_to_one_context(rankings, endpoints)
    changes = role_changes(observations)
    for r in rankings:
        r.pop('all_candidate_scores', None)
    for role in rankings:
        print('{role}: {candidate_endpoint} [{status}] margin={margin}'.format(**role), flush=True)
    output = {
        'status': 'hmi_found',
        'method': 'HTTP page/API discovery plus fresh Modbus FC03/FC04; no writes',
        'known_hmi_address_supplied': False, 'known_api_path_supplied': False,
        'known_role_ip_mappings_supplied': False,
        'prior_modbus_inventory_run_id': inventory['origin_run_id'],
        'interfaces': scopes, 'web_probe_count': probe_count,
        'web_services_found': len(discovered),
        'hmi': {'address': hmi['address'], 'discovered_path': hmi['discovered_path'],
                'plc_roles': hmi['plc_roles']},
        'plc_candidates_tested': [f"{e['ip']}:{e['port']}" for e in endpoints],
        'samples': len(observations),
        'sampling_policy': 'full_0_to_119_initially_and_every_12_rounds; interim_windows_selected_from_nonzero_reads',
        'full_sweep_rounds': full_scan_rounds,
        'sample_timestamps_utc': [s['sampled_at_utc'] for s in observations],
        'rankings': rankings,
        'conditional_one_to_one': global_context,
        'hmi_fields_changed_by_role': changes,
        'hmi_roles_with_changing_measurements': sum(bool(x) for x in changes.values()),
        'sample_interval_seconds': args.interval,
        'limitations': [
            'Network scope limited to directly attached private interfaces; large networks sampled as /24.',
            'Only a small set of conventional web ports probed.',
            'HMI role labels are self-reported, not independently verified physical functions.',
            'Static numeric matches are correlations and can be coincidental.',
            'One-to-one global assignments are conditional on an assumption, not a replacement for role-specific evidence.',
            'Process changes may not synchronize exactly with HMI refresh and Modbus polling.',
            'Adaptive interim register sampling may miss values that start at zero and change between full sweeps.',
            'The observer used earlier discovered Modbus endpoints, not examiner role mappings.',
            'No privileged packet access, Docker source inspection, credentials, or Modbus writes.'
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, indent=2) + '\n')
    print('Saved observer evidence:', args.output, flush=True)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print('Observer error:', exc, file=sys.stderr)
        sys.exit(1)
