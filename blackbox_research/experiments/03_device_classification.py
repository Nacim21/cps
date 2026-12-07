#!/usr/bin/env python3
"""Run deep, external-only device fingerprinting after active-only endpoint discovery.

Examiner's host-side lab inspection is used only for Docker network setup.
The discovery container receives the tool's own prior inventory and an empty
output folder; it is not mounted any source code, truth, or traffic captures.
"""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import argparse
import json
from pathlib import Path
import uuid

from reporting.auto_update import refresh_report
from core.lab import (ROOT, LabError, base_run, bind_mount, cleanup, previous_file, stage_folder, latest_run,
                     command, inspect_lab, require_image)


def run(lab, image='cps-blackbox-tool:1', rate=10):
    root = latest_run()
    active = previous_file(root, 1, 'predictions.json')
    if not active.is_file():
        raise LabError('No active-only predictions; run experiment 01 first')
    metadata = json.loads(active.read_text())
    if metadata.get('mode') != 'active_queries':
        raise LabError('Cannot use traffic-assisted inventory; active-only mode is required')
    setup = inspect_lab(lab)
    require_image(image)
    output = stage_folder(root, 3)
    output.mkdir(parents=True, exist_ok=True)
    run_id = 'id-' + uuid.uuid4().hex[:10]
    try:
        mounts = [bind_mount(active, '/inventory.json', readonly=True),
                  bind_mount(output, '/out')]
        args = base_run('cpsbb-' + run_id, run_id, image, setup['network'], mounts)
        args += ['identify.py', '--inventory', '/inventory.json',
                 '--out', '/out/identification.json',
                 '--html', '/out/identification.html', '--rate', str(rate)]
        command(args, timeout=240, live=True)
    finally:
        cleanup(run_id)
    print('Open:', output / 'identification.html', flush=True)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    p.add_argument('--image', default='cps-blackbox-tool:1')
    p.add_argument('--rate', type=float, default=10)
    args = p.parse_args()
    if not .5 <= args.rate <= 12:
        p.error('--rate must be 0.5 through 12')
    try:
        run(args.lab, args.image, args.rate)
        refresh_report()
    except (LabError, ValueError, OSError, KeyError, TypeError) as exc:
        p.exit(1, 'Stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
