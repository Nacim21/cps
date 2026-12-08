#!/usr/bin/env python3
"""HOST ONLY: simulated interventions and private postscan review for experiment 05.

The examiner can recreate selected SIMULATED lab services; the observer image
must NEVER include this file or examiner schedule. No Modbus writes are sent.
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
import random
import subprocess
import time
from core.lab import ROOT, LabError, inspect_lab, latest_run
BASELINE = {'INITIAL_WATER_TEMP_C': '24.0',
            'INITIAL_WATER_LEVEL': '65',
            'DOWNSTREAM_FLOW_BIAS_M3S': '0'}


def utc():
    return datetime.now(timezone.utc).isoformat()


def latest_run():
    return latest_run()


def recreate(lab, service, change):
    if service not in ('temperature-sensor', 'device', 'downstream-sensor'):
        raise ValueError('Cannot recreate that service')
    if set(change)-set(BASELINE):
        raise ValueError('Unexpected configuration key')
    env = os.environ.copy()
    env.update(BASELINE)
    env.update(change)
    args = ['docker', 'compose', '--project-directory', str(lab),
            'up', '-d', '--no-deps', '--force-recreate', service]
    p = subprocess.run(args, cwd=lab, env=env, text=True, capture_output=True)
    if p.returncode:
        raise LabError('Could not recreate {}: {}'.format(service, (p.stderr or p.stdout)[-2000:]))
    return utc()


def reset(lab):
    print('Examiner: restoring default simulated field conditions...', flush=True)
    for service in ('temperature-sensor', 'device', 'downstream-sensor'):
        recreate(lab, service, {})
    print('Restored default simulated field conditions. No Modbus writes sent.', flush=True)

def output_for_latest():
    marker = ROOT / 'results' / 'REPEAT_LATEST.txt'
    if not marker.is_file():
        raise LabError('Start relationship_repeat_run.py first')
    output = Path(marker.read_text().strip()).resolve()
    if not output.is_relative_to((ROOT / 'results').resolve()):
        run_id = output.name
        source_id = output.parents[1].name
        options = [ROOT / 'results' / source_id / 'repeated' / run_id,
                   ROOT / 'results' / source_id / '05_functional_relationships' / run_id]
        output = next((x for x in options if x.is_dir()), output)
    if not output.is_relative_to((ROOT / 'results').resolve()) or output.parent.name not in ('repeated', '05_functional_relationships'):
        raise LabError('Unexpected repeated-observation path')
    return output


def run(lab, cycles=3, start_delay=20, min_hold=16, max_hold=22, rng=None):
    output = output_for_latest()
    started = output / 'started.json'
    print('Examiner waiting for independent read-only observer...', flush=True)
    deadline = time.monotonic() + 75
    while not started.is_file() and time.monotonic() < deadline:
        time.sleep(.5)
    if not started.is_file() or abs(time.time() - started.stat().st_mtime) > 120:
        raise LabError('Observer not running; start relationship_repeat_run.py in Terminal 1')
    if (output / 'repeat_relationships.json').exists():
        raise LabError('Observation already completed: use a new observer run')
    secret = output.parents[1] / 'private' / output.name
    secret.mkdir(parents=True, exist_ok=False)
    schedule_file = secret / 'examiner_schedule.json'
    schedule = {'kind': 'private_repeated_simulation_interventions',
                'caution': 'DO NOT mount this private directory into the observer.',
                'cycles': cycles, 'events': [], 'started_utc': utc()}
    def save():
        schedule_file.write_text(json.dumps(schedule, indent=2, sort_keys=True) + '\n')
    save()
    rng = rng or random.SystemRandom()
    cases = [('temperature', 'temperature-sensor', {'INITIAL_WATER_TEMP_C': '29.0'}),
             ('reservoir', 'device', {'INITIAL_WATER_LEVEL': '85'}),
             ('downstream', 'downstream-sensor', {'DOWNSTREAM_FLOW_BIAS_M3S': '12'})]
    print('Examiner schedule private. Running {} cycles of simulated changes.'.format(cycles), flush=True)
    time.sleep(start_delay)
    try:
        for cycle in range(1, cycles+1):
            ordered = cases[:]
            rng.shuffle(ordered)
            for label, service, overrides in ordered:
                for action, env in [('set', overrides), ('restore', {})]:
                    hold = rng.randint(min_hold, max_hold)
                    timestamp = recreate(lab, service, env)
                    schedule['events'].append({'cycle': cycle, 'condition': label,
                         'action': action, 'service': service, 'timestamp_utc': timestamp,
                         'hold_seconds': hold})
                    save()
                    print('Examiner event (private): cycle {}, {} {}'.format(cycle, label, action), flush=True)
                    time.sleep(hold)
    finally:
        try:
            reset(lab)
            schedule['restored_utc'] = utc()
            save()
        except (OSError, LabError) as e:
            print('Could not restore defaults: {}. Run --reset.'.format(e), flush=True)
    print('Examiner finished, private record:', schedule_file, flush=True)
    return schedule_file

def stamp(s):
    return datetime.fromisoformat(s.replace('Z', '+00:00')).timestamp()


def events_from_snapshots(snapshots):
    channels = defaultdict(list)
    for row in snapshots:
        when = stamp(row['timestamp_utc'])
        for ep in row['endpoints']:
            name = '{}:{} / unit {}'.format(ep['ip'], ep['port'], ep['unit'])
            for ch in ep['channels']:
                if ch['status'] == 'success' and type(ch.get('value')) is int:
                    channels[(name, ch['function'], ch['address'])].append((when, ch['value']))
    events = {}
    for key, samples in channels.items():
        events[key] = [(at, value - old) for (_, old), (at, value) in zip(samples, samples[1:])
                       if value != old]
    return events


def evaluate(analysis, schedule, snapshots):
    changes = events_from_snapshots(snapshots)
    mapped = []
    for proposal in analysis['candidates']:
        a, b = proposal['a'], proposal['b']
        keya = a['endpoint'], a['function'], a['address']
        keyb = b['endpoint'], b['function'], b['address']
        by_condition = defaultdict(lambda: {'set': 0, 'restore': 0})
        matches = 0
        for ev in schedule['events']:
            tm = stamp(ev['timestamp_utc'])
            # Window ends before the next synthetic change. No future lookahead.
            window = min(14, max(6, ev['hold_seconds'] - 3))
            near_a = any(tm-3 <= when <= tm+window for when, _ in changes.get(keya, []))
            near_b = any(tm-3 <= when <= tm+window for when, _ in changes.get(keyb, []))
            if near_a and near_b:
                by_condition[ev['condition']][ev['action']] += 1
                matches += 1
        mapped.append({'candidate_a': a, 'candidate_b': b,
                       'aligned_examiner_events': matches,
                       'by_simulated_condition': dict(by_condition)})
    return {'kind': 'postscan_repeated_condition_review', 'status': 'private_postscan_only',
            'examiner_interventions': len(schedule['events']), 'tested_candidates': len(mapped),
            'candidate_event_alignment': mapped,
            'note': 'Event alignment is NOT confirmation of causal direction, physical purpose, or direct PLC communication.'}


def review_latest():
    output = output_for_latest()
    private = output.parents[1] / 'private' / output.name
    required = [output / 'repeat_relationships.json',
                output / 'snapshots.jsonl',
                private / 'examiner_schedule.json']
    missing = [p for p in required if not p.is_file()]
    if missing:
        raise LabError('Observer/examiner must finish first. Missing: '+', '.join(map(str, missing)))
    analysis = json.loads(required[0].read_text())
    snapshots = [json.loads(line) for line in required[1].read_text().splitlines() if line.strip()]
    schedule = json.loads(required[2].read_text())
    result = evaluate(analysis, schedule, snapshots)
    target = private / 'repeat_evaluation.json'
    target.write_text(json.dumps(result, indent=2, sort_keys=True)+'\n')
    print('Private postscan evaluation:', target, flush=True)
    print('Only timing alignment: NOT direct PLC-device communication proof.', flush=True)
    return target


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action', choices=['reset','run','evaluate'])
    p.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    p.add_argument('--cycles', type=int, default=3)
    p.add_argument('--start-delay', type=int, default=20)
    a=p.parse_args()
    if not 2 <= a.cycles <= 3 or not 5 <= a.start_delay <= 30:
        p.error('Use cycles 2..3, start-delay 5..30')
    try:
        if a.action == 'evaluate':
            review_latest()
        else:
            setup = inspect_lab(a.lab)
            if a.action == 'reset':
                reset(setup['lab'])
            else:
                run(setup['lab'], cycles=a.cycles, start_delay=a.start_delay)
    except (LabError, OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        p.exit(1, 'Examiner stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
