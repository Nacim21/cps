#!/usr/bin/env python3
"""EXPERIMENT 01: independently discover Modbus endpoints with read-only requests."""
import argparse
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reporting.auto_update import refresh_report
from core.lab import ROOT, LabError, DEFAULT_IMAGE, run_endpoint_discovery


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab')
    parser.add_argument('--image', default=DEFAULT_IMAGE)
    args = parser.parse_args()
    try:
        run_endpoint_discovery(args.lab, args.image)
        refresh_report()
    except (LabError, ValueError, OSError, KeyError) as exc:
        parser.exit(1, 'Stopped: {}\n'.format(exc))


if __name__ == '__main__':
    main()
