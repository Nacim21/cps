#!/usr/bin/env python3
"""Create an easy-to-read HTML and Markdown summary of the five experiments.

Usage, from blackbox_research/: python3 report.py
No Docker is needed. Original evidence and examiner files are unchanged.
"""
import argparse
from pathlib import Path
from reporting.human_report import generate

ROOT=Path(__file__).resolve().parent


def latest_run():
    results=ROOT/'results'
    marker=results/'LATEST.txt'
    if not marker.is_file():
        raise FileNotFoundError('results/LATEST.txt missing. Run Experiment 01 first.')
    stored=Path(marker.read_text(encoding='utf-8').strip())
    if stored.is_dir() and stored.resolve().is_relative_to(results.resolve()):
        return stored.resolve()
    # Support a moved ZIP or copied project with a historical absolute path.
    relocated=results/stored.name
    if relocated.is_dir():
        return relocated.resolve()
    raise FileNotFoundError('No run folder for {}'.format(stored.name))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, help='Optional results/<run> folder (defaults to results/LATEST.txt)')
    args=parser.parse_args()
    try:
        root=args.run.resolve() if args.run else latest_run()
        if not root.is_relative_to((ROOT/'results').resolve()):
            parser.error('--run must be inside this project\'s results directory')
        html,md=generate(root)
    except (ValueError, FileNotFoundError, PermissionError, OSError, KeyError) as err:
        parser.exit(1,'Cannot create report: {}\n'.format(err))
    print('Readable HTML report: {}'.format(html))
    print('Plain-English Markdown: {}'.format(md))
    print('On Mac, open with: open "{}"'.format(html))
    print('Original JSON evidence kept unchanged.')

if __name__=='__main__':
    main()
