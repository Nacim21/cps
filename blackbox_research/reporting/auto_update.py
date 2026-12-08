"""Update the readable findings after a completed numbered experiment.

Runs on the HOST after the observer exits, never in the observer container.
Uses only public observer evidence from the current run; does not open
private examiner files, Docker Compose configs, or device ground truth.
"""
import sys


def refresh_report():
    """Best-effort HTML/Markdown refresh; never invalidate a successful scan.

    Returns (html_path, markdown_path), or None if report generation failed.
    """
    try:
        from core.lab import latest_run
        from reporting.human_report import generate

        root = latest_run()
        html, markdown = generate(root)
    except Exception as exc:
        print(
            'Report update warning: the experiment finished, but the readable '
            'summary could not be refreshed: {}\n'
            'You can retry with: python3 report.py'.format(exc),
            file=sys.stderr, flush=True,
        )
        return None
    print('Readable report updated: {}'.format(html), flush=True)
    print('Plain-English summary: {}'.format(markdown), flush=True)
    print('To view on Mac: open "{}"'.format(html), flush=True)
    return html, markdown
