#!/usr/bin/env python3
"""Launch external-only functional-interface probing using independently found endpoints.

Host can check the isolated lab network, but discovery container gets ONLY the
user's earlier active scan + identification evidence. No examiner reference.
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import argparse
from pathlib import Path
import uuid

from reporting.auto_update import refresh_report
from core.lab import ROOT, LabError, base_run, bind_mount, cleanup, command, inspect_lab, require_image, previous_file, stage_folder, latest_run


def run(lab, image='cps-blackbox-tool:1', rounds=4, gap=4, rate=10):
    root = latest_run()
    active = previous_file(root, 1, 'predictions.json')
    identified = previous_file(root, 3, 'identification.json')
    if not active.is_file():
        raise LabError('Missing external-only scan results: ' + str(active))
    if not identified.is_file():
        raise LabError('Run experiment 03 first: ' + str(identified))
    setup = inspect_lab(lab)
    require_image(image)
    output = stage_folder(root, 4)
    output.mkdir(parents=True, exist_ok=True)
    run_id = 'fn-' + uuid.uuid4().hex[:10]
    try:
        mounts = [bind_mount(active, '/inventory.json', readonly=True),
                  bind_mount(identified, '/identification.json', readonly=True),
                  bind_mount(output, '/out')]
        args = base_run('cpsbb-' + run_id, run_id, image, setup['network'], mounts)
        args += ['functional.py', '--inventory', '/inventory.json',
                 '--identification', '/identification.json',
                 '--out', '/out/functions.json', '--html', '/out/functions.html',
                 '--rounds', str(rounds), '--gap', str(gap), '--rate', str(rate)]
        command(args, timeout=480, live=True)
    finally:
        cleanup(run_id)
    print('Open:', output / 'functions.html', flush=True)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    p.add_argument('--image', default='cps-blackbox-tool:1')
    p.add_argument('--rounds', type=int, default=4)
    p.add_argument('--gap', type=float, default=4)
    p.add_argument('--rate', type=float, default=10)
    args = p.parse_args()
    if not 2 <= args.rounds <= 12 or not 0 <= args.gap <= 20 or not .5 <= args.rate <= 12:
        p.error('Use rounds 2..12, gap 0..20, rate 0.5..12')
    try:
        run(args.lab, args.image, args.rounds, args.gap, args.rate)
        refresh_report()
    except (LabError, ValueError, OSError, KeyError, TypeError) as exc:
        p.exit(1, 'Stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
