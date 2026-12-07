#!/usr/bin/env python3
"""Build the read-only observer image or check the isolated local Docker lab."""
import argparse
from pathlib import Path
from core.lab import ROOT, DEFAULT_IMAGE, LabError, build_image, inspect_lab


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['build','doctor'])
    p.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    p.add_argument('--image', default=DEFAULT_IMAGE)
    a = p.parse_args()
    try:
        if a.command == 'build':
            build_image(a.image)
        else:
            setup=inspect_lab(a.lab)
            print('Lab configured and isolated. Prior subnet: {}; candidate ports: {}.'.format(setup['subnet'],setup['ports']))
            print('Examiner setup only: truth is NEVER mounted into the observer.')
    except (LabError, OSError, ValueError, KeyError) as exc:
        p.exit(1, 'Stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
