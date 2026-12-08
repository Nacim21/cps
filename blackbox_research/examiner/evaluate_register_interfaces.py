#!/usr/bin/env python3
"""POSTSCAN ONLY: check Experiment 4 read probes against the simulator source.

No observer modules, Docker tool image, or discovery inputs are changed. The
reference is built from field-service Modbus contexts in the EXAMINER's lab
checkout. Five native OpenPLC runtime maps are deliberately NOT scored.

Usage (from blackbox_research/):
  python3 examiner/evaluate_register_interfaces.py --lab ../testbed/dam-lab
  python3 examiner/evaluate_register_interfaces.py --lab ../testbed/dam-lab --run results/<id>

Default checks that the running Compose lab matches the frozen run reference.
The --source-only flag is only for offline review when Docker is unavailable;
its report makes clear runtime/source parity was not checked.
"""
from __future__ import annotations

import argparse
import ast
from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core.lab import inspect_lab, latest_run

# Service names and source paths are examiner-only. Never give these to the observer.
# The code must still derive *register addresses and supported function codes*
# from the source rather than assuming they match these service names.
FIELD_CONTEXTS = {
    'device': ('services/device/modbus_server.py', 'DeviceContext', None),
    'inlet': ('services/inlet/server.py', 'InletContext', None),
    'temperature-sensor': ('services/temperature/server.py', 'TemperatureContext',
                           'services/temperature/model.py'),
    'downstream-sensor': ('services/downstream/server.py', 'FlowContext',
                          'services/downstream/model.py'),
}
FUNCTION_BLOCKS = {1: 'co', 2: 'di', 3: 'hr', 4: 'ir'}


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path: Path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def get_class(tree, name):
    matches = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == name]
    if len(matches) != 1:
        raise ValueError('Expected exactly one class ' + name)
    return matches[0]


def get_method(cls, name):
    matches = [n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == name]
    if len(matches) != 1:
        raise ValueError('Expected exactly one method ' + cls.name + '.' + name)
    return matches[0]


def allowed_read_functions(cls):
    method = get_method(cls, 'validate')
    returns = [n for n in method.body if isinstance(n, ast.Return)]
    if len(returns) != 1 or not isinstance(returns[0].value, ast.BoolOp) or not isinstance(returns[0].value.op, ast.And):
        raise ValueError('Cannot safely infer validation logic for ' + cls.name)
    parts = returns[0].value.values
    has_super = any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                    and n.func.attr == 'validate' and isinstance(n.func.value, ast.Call)
                    and isinstance(n.func.value.func, ast.Name) and n.func.value.func.id == 'super'
                    for n in ast.walk(returns[0].value))
    if not has_super:
        raise ValueError('Missing inherited validation check in ' + cls.name)
    fc_sets = []
    for p in parts:
        if not (isinstance(p, ast.Compare) and isinstance(p.left, ast.Name) and
                p.left.id == 'fc' and len(p.ops) == 1 and len(p.comparators) == 1):
            continue
        if isinstance(p.ops[0], ast.In):
            values = ast.literal_eval(p.comparators[0])
            fc_sets.append(set(values))
        elif isinstance(p.ops[0], ast.Eq):
            fc_sets.append({ast.literal_eval(p.comparators[0])})
    if len(fc_sets) != 1:
        raise ValueError('FC allowlist not statically recognizable for ' + cls.name)
    return set(fc_sets[0]) & set(FUNCTION_BLOCKS)


def register_count_from_model(path: Path):
    tree = ast.parse(path.read_text(encoding='utf-8'))
    methods = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == 'registers']
    if len(methods) != 1:
        raise ValueError('Unable to identify model.registers() in ' + str(path))
    returns = [n for n in methods[0].body if isinstance(n, ast.Return)]
    if len(returns) != 1 or not isinstance(returns[0].value, ast.List):
        raise ValueError('Model register count is not a static list in ' + str(path))
    return len(returns[0].value.elts)


def block_count(node, lab, model_path):
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
            and node.func.id == 'ModbusSequentialDataBlock'
            and len(node.args) == 2 and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == 0):
        raise ValueError('Unrecognized Modbus data block definition')
    values = node.args[1]
    if isinstance(values, (ast.List, ast.Tuple)):
        return len(values.elts)
    if (model_path and isinstance(values, ast.Call) and isinstance(values.func, ast.Attribute)
        and values.func.attr == 'registers' and not values.args and not values.keywords):
        return register_count_from_model(lab / model_path)
    raise ValueError('Block address range is not statically verifiable')


def extract_source_map(lab: Path, service: str):
    relative, class_name, model_path = FIELD_CONTEXTS[service]
    path = lab / relative
    cls = get_class(ast.parse(path.read_text(encoding='utf-8')), class_name)
    init = get_method(cls, '__init__')
    super_inits = [n for n in ast.walk(init) if isinstance(n, ast.Call)
                   and isinstance(n.func, ast.Attribute) and n.func.attr == '__init__'
                   and isinstance(n.func.value, ast.Call) and isinstance(n.func.value.func, ast.Name)
                   and n.func.value.func.id == 'super']
    if len(super_inits) != 1:
        raise ValueError('Cannot identify Modbus context constructor for ' + service)
    kwargs = {k.arg: k.value for k in super_inits[0].keywords}
    if 'zero_mode' not in kwargs or not isinstance(kwargs['zero_mode'], ast.Constant) or kwargs['zero_mode'].value is not True:
        raise ValueError('Expected zero-based register addressing in ' + service)
    allowed = allowed_read_functions(cls)
    fmap = {}
    for fc, block in FUNCTION_BLOCKS.items():
        count = block_count(kwargs[block], lab, model_path) if block in kwargs else 0
        fmap[fc] = list(range(count)) if fc in allowed else []
    hashes = {relative: sha(path)}
    if model_path:
        hashes[model_path] = sha(lab / model_path)
    return fmap, hashes


def field_reference(lab: Path, truth):
    if not isinstance(truth, dict) or not isinstance(truth.get('endpoints'), list):
        raise ValueError('Ground truth endpoint reference is unavailable')
    rows = {}
    hashes = {}
    for endpoint in truth['endpoints']:
        service = endpoint.get('service')
        if service not in FIELD_CONTEXTS:
            continue
        ip, port = endpoint.get('ip'), endpoint.get('port')
        if not (isinstance(ip, str) and isinstance(port, int)):
            raise ValueError('Invalid reference endpoint')
        k = (ip, port)
        if k in rows:
            raise ValueError('Duplicate endpoint in reference')
        surface, h = extract_source_map(lab, service)
        hashes.update(h)
        rows[k] = {'service': service, 'supported': surface}
    if len(rows) != len(FIELD_CONTEXTS) or {r['service'] for r in rows.values()} != set(FIELD_CONTEXTS):
        raise ValueError('Current reference does not describe all four expected field services')
    return rows, hashes


def all_probes(ep, prior):
    probes = []
    for entry in prior.get('read_probes', []) if prior else []:
        probes.append(entry)
    for entry in ep.get('extra_read_probes', []):
        probes.append(entry)
    return probes


def evaluate(run: Path, lab: Path, *, check_runtime=True):
    run, lab = Path(run).resolve(), Path(lab).resolve()
    if not run.is_relative_to((ROOT / 'results').resolve()):
        raise ValueError('Run directory must be under blackbox_research/results')
    truth_path = run / 'private' / 'ground_truth.json'
    func_path = run / '04_register_interfaces' / 'functions.json'
    ident_path = run / '03_device_classification' / 'identification.json'
    missing = [p for p in (truth_path, func_path, ident_path) if not p.is_file()]
    if missing:
        raise FileNotFoundError('Missing saved evidence: ' + ', '.join(str(p) for p in missing))
    truth, funcs, ident = (load_json(p) for p in (truth_path, func_path, ident_path))
    if funcs.get('kind') != 'independent_external_functional_surface' or ident.get('kind') != 'external_read_surface_classification':
        raise ValueError('Unexpected observer evidence format')
    if funcs.get('prior_knowledge') != ident.get('prior_knowledge'):
        raise ValueError('Experiment 3 and 4 are not from the same scan context')
    if check_runtime:
        runtime_truth = inspect_lab(lab)['truth']  # verifies live Docker and path
        if runtime_truth.get('compose_config_sha256') != truth.get('compose_config_sha256'):
            raise ValueError('Docker Compose profile differs from saved run reference')
        expected = {(e['ip'], e['port'], e['service']) for e in truth['endpoints']}
        actual = {(e['ip'], e['port'], e['service']) for e in runtime_truth['endpoints']}
        if expected != actual:
            raise ValueError('Running lab endpoint roles differ from this completed scan')
    reference, sources = field_reference(lab, truth)
    prior_by = {(e['ip'], e['port']): e for e in ident['endpoints']}
    observed = {(e['ip'], e['port']): e for e in funcs['endpoints']}
    if len(observed) != len(funcs['endpoints']) or len(prior_by) != len(ident['endpoints']):
        raise ValueError('Duplicate observed endpoints')
    if set(observed) != set(prior_by):
        raise ValueError('Experiment 3 and 4 endpoint inventories differ')
    if not set(reference).issubset(observed):
        raise ValueError('Saved Experiment 4 missed a reference field endpoint')

    total = Counter()
    service_results = []
    for key in sorted(reference):
        spec = reference[key]
        observed_ep = observed[key]
        probes = all_probes(observed_ep, prior_by[key])
        keys = set()
        found = set()
        unexpected = set()
        errors = []
        disagreements = []
        for entry in probes:
            fc, addr, status = entry.get('function'), entry.get('address'), entry.get('status')
            if type(fc) is not int or fc not in FUNCTION_BLOCKS or type(addr) is not int or not 0 <= addr <= 65535:
                raise ValueError('Invalid recorded function/address for ' + str(key))
            channel = (fc, addr)
            if channel in keys:
                raise ValueError('Repeated probe for one field endpoint: ' + str(key) + ' ' + str(channel))
            keys.add(channel)
            expected = addr in spec['supported'][fc]
            if status == 'error':
                errors.append(channel)
                total['unscored_transport_errors'] += 1
                continue
            if status not in ('success', 'exception'):
                raise ValueError('Invalid Modbus result status')
            matched = (status == 'success') == expected
            total['read_probe_comparisons'] += 1
            if matched:
                total['read_probe_correct'] += 1
            else:
                disagreements.append({'function': fc, 'address': addr,
                                      'observer_status': status,
                                      'reference_status': 'success' if expected else 'exception'})
            if status == 'success':
                found.add(channel)
                if not expected:
                    unexpected.add(channel)
        source_set = {(fc, a) for fc, addrs in spec['supported'].items() for a in addrs}
        missed = source_set - found
        total['expected_readable_registers'] += len(source_set)
        total['correctly_discovered_registers'] += len(source_set & found)
        total['wrongly_reported_readable_registers'] += len(unexpected)
        total['missed_readable_registers'] += len(missed)
        total['observed_field_endpoints'] += 1
        service_results.append({
            'ip': key[0], 'port': key[1], 'service': spec['service'],
            'reference_supported_read_addresses': {str(fc): addrs for fc, addrs in spec['supported'].items()},
            'expected_readable_registers': len(source_set),
            'correctly_discovered_readable_registers': len(source_set & found),
            'missed_readable_registers': [{'function': fc, 'address': a} for fc, a in sorted(missed)],
            'false_readable_registers': [{'function': fc, 'address': a} for fc, a in sorted(unexpected)],
            'scored_probe_comparisons': len(probes) - len(errors),
            'unscored_transport_errors': len(errors),
            'disagreed_probes': disagreements,
        })
    # Explicit zero counts and denominators make the private JSON easier to review.
    keys = ('read_probe_comparisons', 'read_probe_correct', 'unscored_transport_errors',
            'expected_readable_registers', 'correctly_discovered_registers',
            'wrongly_reported_readable_registers', 'missed_readable_registers',
            'observed_field_endpoints')
    counts = {k: total[k] for k in keys}
    claimed = counts['correctly_discovered_registers'] + counts['wrongly_reported_readable_registers']
    counts['sampled_read_outcome_accuracy'] = (counts['read_probe_correct'] / counts['read_probe_comparisons']
                                               if counts['read_probe_comparisons'] else None)
    counts['field_register_precision'] = (counts['correctly_discovered_registers'] / claimed if claimed else None)
    counts['field_register_recall'] = (counts['correctly_discovered_registers'] /
                                      counts['expected_readable_registers']
                                      if counts['expected_readable_registers'] else None)
    return {
        'kind': 'private_postscan_register_interface_evaluation',
        'schema_version': 1,
        'checked_utc': datetime.now(timezone.utc).isoformat(),
        'funcs_sha256': sha(func_path),
        'identification_sha256': sha(ident_path),
        'reference_ground_truth_sha256': sha(truth_path),
        'reference_source_file_sha256': sources,
        'reference_mode': 'runtime_and_source_checked' if check_runtime else 'source_only_runtime_not_checked',
        'summary': counts,
        'field_endpoint_results': service_results,
        'plc_endpoints_not_register_scored': sorted([{'ip': e['ip'], 'port': e['port']} for e in truth['endpoints']
                                              if e.get('service') not in FIELD_CONTEXTS], key=lambda x:x['ip']),
        'limitations': [
            'Only four field-service Modbus register definitions were scored from the local source.',
            'Native OpenPLC memory addresses were not authoritatively scored.',
            'Register values were not compared because live process values may change between observations.',
            'The tool did not attempt to identify register semantics or physical device jobs.',
            'Source definitions do not prove the running container image contains identical code.',
            'Precision and recall describe source-defined readable registers for these four field services, not the entire PLC system.',
            'This evaluation is private and postscan only; the observer received no examiner information.'
        ]
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, required=True, help='Current local simulator testbed/dam-lab checkout')
    parser.add_argument('--run', type=Path, help='Saved results/<run-id>; defaults to LATEST.txt')
    parser.add_argument('--source-only', action='store_true', help='Skip Docker runtime check; mark the result source-only')
    args = parser.parse_args()
    try:
        run = args.run.expanduser().resolve() if args.run else latest_run()
        result = evaluate(run, args.lab.expanduser(), check_runtime=not args.source_only)
        path = run / 'private' / 'register_interface_evaluation.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(result, indent=2, sort_keys=True) + '\n', encoding='utf-8')
    except (ValueError, FileNotFoundError, KeyError, TypeError, OSError, json.JSONDecodeError, RuntimeError) as exc:
        parser.exit(1, 'Cannot verify register interfaces: {}\n'.format(exc))
    count = result['summary']
    print('Private examiner evaluation:', path)
    print('Supported field-register locations recovered: {}/{}'.format(count['correctly_discovered_registers'], count['expected_readable_registers']))
    print('Sampled Modbus read/exception outcomes agreeing with reference: {}/{}'.format(count['read_probe_correct'], count['read_probe_comparisons']))
    print('Missing readable locations: {}; unexpected readable locations: {}; unscored transport errors: {}'.format(
        count['missed_readable_registers'], count['wrongly_reported_readable_registers'], count['unscored_transport_errors']))
    print('Five native PLC interfaces and live values are not register-scored.')
    print('Reference mode:', result['reference_mode'])
    print('Now run: python3 examiner/verified_findings.py')


if __name__ == '__main__':
    main()
