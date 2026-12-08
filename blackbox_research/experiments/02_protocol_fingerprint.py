#!/usr/bin/env python3
"""Run optional read-only fingerprinting against the LAST external-only discovery.

Host examiner is used solely to establish Docker connectivity; neither the
examiner's private reference nor the lab files are copied/mounted into the tool.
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


def run(lab, image):
    root = latest_run()
    active = previous_file(root, 1, 'predictions.json')
    if not active.is_file():
        raise LabError('Latest run has no active-only inventory; run with --mode active')
    inventory = json.loads(active.read_text())
    if inventory.get('mode') != 'active_queries':
        raise LabError('Only external-only active scan inventory is accepted')
    setup = inspect_lab(lab)
    require_image(image)
    output = stage_folder(root, 2)
    output.mkdir(exist_ok=True)
    run_id = 'fp-' + uuid.uuid4().hex[:10]
    try:
        mounts = [bind_mount(active, '/inventory.json', readonly=True),
                  bind_mount(output, '/out')]
        args = base_run('cpsbb-' + run_id, run_id, image, setup['network'], mounts)
        args += ['fingerprint.py', '--inventory', '/inventory.json',
                 '--out', '/out/fingerprints.json', '--html', '/out/fingerprints.html']
        # No source, truth, captures, Docker socket, or examiner reports mounted.
        command(args, timeout=240, live=True)
    finally:
        cleanup(run_id)
    print('Open:', output / 'fingerprints.html', flush=True)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    parser.add_argument('--image', default='cps-blackbox-tool:1')
    args = parser.parse_args()
    try:
        run(args.lab, args.image)
        refresh_report()
    except LabError as exc:
        parser.exit(1, 'Stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
