#!/usr/bin/env python3
"""Start a NEW isolated external-only repeated observation without exposing examiner truth."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import argparse
from datetime import datetime, timezone
from pathlib import Path
import uuid
from reporting.auto_update import refresh_report
from core.lab import ROOT, LabError, base_run, bind_mount, cleanup, command, inspect_lab, require_image, previous_file, latest_run


def run(lab, image='cps-blackbox-tool:1', seconds=600, rate=10):
    root = latest_run()
    inventory = previous_file(root, 1, 'predictions.json')
    functional = previous_file(root, 4, 'functions.json')
    if not inventory.is_file() or not functional.is_file():
        raise LabError('Active inventory or functional results missing; run those experiments first')
    setup = inspect_lab(lab)  # HOST examiner only; truth is not passed to container.
    require_image(image)
    run_id = 'rr-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:6]
    output = root / '05_functional_relationships' / run_id
    output.mkdir(parents=True, exist_ok=False)
    (ROOT / 'results' / 'REPEAT_LATEST.txt').write_text(str(output.resolve()) + '\n')
    try:
        mounts = [bind_mount(inventory, '/inventory.json', readonly=True),
                  bind_mount(functional, '/functions.json', readonly=True),
                  bind_mount(output, '/out')]
        argv = base_run('cpsbb-'+run_id, run_id, image, setup['network'], mounts)
        argv += ['repeat_relationships.py', '--inventory', '/inventory.json',
                 '--functional', '/functions.json', '--out-dir', '/out',
                 '--seconds', str(seconds), '--rate', str(rate)]
        command(argv, timeout=seconds+180, live=True)
    finally:
        cleanup(run_id)
    print('Independent report:', output / 'repeat_relationships.html', flush=True)
    return output


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    p.add_argument('--seconds', type=int, default=600)
    p.add_argument('--rate', type=float, default=10)
    p.add_argument('--image', default='cps-blackbox-tool:1')
    a = p.parse_args()
    if not 180 <= a.seconds <= 600 or not .5 <= a.rate <= 12:
        p.error('seconds 180..600; rate 0.5..12')
    try:
        run(a.lab, a.image, a.seconds, a.rate)
        refresh_report()
    except (LabError, OSError, ValueError) as e:
        p.exit(1, 'Stopped: {}\n'.format(e))


if __name__ == '__main__':
    main()
