#!/usr/bin/env python3
"""Create the complete examiner-reviewed report in ONE postscan command.

This code runs ONLY on the trusted host after the black-box experiments finish.
It does not rerun discovery or use the examiner's truth inside the Docker
observer. It scores source-defined readable registers of four field services,
then compares all five experiments against the available examiner evidence.

From blackbox_research/:
  python3 examiner/build_verified_report.py --lab ../testbed/dam-lab

Optional:
  --run results/<run-id>  Select an older completed experiment run.
  --source-only          Score simulator source only, without a Docker runtime
                         check (lower confidence; explicitly marked in report).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from examiner.evaluate_register_interfaces import evaluate as score_registers
from examiner.verified_findings import make_comparisons, run_folder
from reporting.human_report import generate, read_evidence


def build(lab: Path, *, run: Path | None = None, source_only: bool = False):
    """Return report paths and examiner score without changing observer evidence."""
    root = run_folder(run)
    evaluated = score_registers(root, lab, check_runtime=not source_only)
    output = root / 'private' / 'register_interface_evaluation.json'
    output.parent.mkdir(parents=True, exist_ok=True)
    # Write a complete score atomically. No incomplete private files on failure.
    tmp = output.with_name(output.name + '.tmp')
    try:
        tmp.write_text(json.dumps(evaluated, indent=2, sort_keys=True) + '\n', encoding='utf-8')
        tmp.replace(output)
    finally:
        if tmp.exists():
            tmp.unlink()

    entries = read_evidence(root)
    if not any(value is not None for _, value in entries.values()):
        raise ValueError('No completed black-box experiments found in {}'.format(root))
    comparisons = make_comparisons(root, entries)
    html, md = generate(root, comparisons=comparisons)
    return output, html, md, evaluated, comparisons


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lab', type=Path, default=ROOT.parent / 'testbed' / 'dam-lab',
                        help='Current simulated dam checkout (default: ../testbed/dam-lab)')
    parser.add_argument('--run', type=Path, help='Completed results/<run-id> (default: results/LATEST.txt)')
    parser.add_argument('--source-only', action='store_true',
                        help='Skip Docker runtime verification; use only local simulator source definitions')
    args = parser.parse_args()
    try:
        score_path, html, md, result, comparisons = build(
            args.lab.expanduser(), run=args.run, source_only=args.source_only)
    except (ValueError, FileNotFoundError, KeyError, TypeError, OSError,
            json.JSONDecodeError, RuntimeError) as exc:
        parser.exit(1, 'Could not build examiner-reviewed report: {}\n'
                    'Check that Experiments 1-4 have completed, that the correct '
                    'testbed is running, and that LATEST.txt points to that run.\n'.format(exc))

    summary = result['summary']
    print('Examiner review completed.\n')
    print('Experiment 4, source-defined field registers: {}/{}'.format(
        summary['correctly_discovered_registers'], summary['expected_readable_registers']))
    print('Experiment 4, matching read outcomes: {}/{}'.format(
        summary['read_probe_correct'], summary['read_probe_comparisons']))
    print('Experiment 4, missed registers: {}; incorrectly reported readable: {}'.format(
        summary['missed_readable_registers'], summary['wrongly_reported_readable_registers']))
    print('Five native PLC register maps and changing register values were NOT fully scored.')
    print('Reference method: {}'.format(result['reference_mode']))
    print('\nComparison results:')
    for stage in range(1, 6):
        print('  Experiment {}: {}'.format(stage, comparisons[stage]['verdict']))
    print('\nReadable examiner-reviewed report: {}'.format(html))
    print('Markdown version: {}'.format(md))
    print('Private comparison details: {}'.format(score_path))
    print('On Mac, open with: open "{}"'.format(html))
    print('\nThe independent report and original Modbus JSON files were NOT changed.')
    print('Do not give examiner files or the reviewed report to the observer container.')


if __name__ == '__main__':
    main()
