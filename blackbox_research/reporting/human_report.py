"""Produce a short, self-contained research report from read-only observer evidence.

This is a reporting layer, not a network test. It never accesses private
examiner files, Docker configuration, or the simulation's source code.
The original JSON results remain unchanged.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from html import escape
import json
from pathlib import Path

STAGES = (
    (1, 'Find reachable devices', '01_endpoint_discovery', 'active', 'predictions.json'),
    (2, 'Ask devices to identify themselves', '02_protocol_fingerprint', 'fingerprint', 'fingerprints.json'),
    (3, 'Sort devices into likely types', '03_device_classification', 'identification', 'identification.json'),
    (4, 'Check what information can be read', '04_register_interfaces', 'functional', 'functions.json'),
)

CSS = """
:root{font-family:system-ui,-apple-system,BlinkMacSystemFont,"Segoe UI",Arial,sans-serif;
color:#182c38;background:#f7f9fa;line-height:1.55}*{box-sizing:border-box}
body{margin:0}main{max-width:880px;margin:0 auto;padding:32px 22px 72px}
h1{font-size:clamp(28px,4.5vw,38px);line-height:1.18;margin:8px 0 14px}
h2{font-size:21px;margin:30px 0 12px}h3{font-size:16px;margin:0 0 6px}
p{margin:7px 0 12px}small,.muted{color:#526573;font-size:13px}
.eyebrow{font-weight:750;text-transform:uppercase;font-size:12px;letter-spacing:.08em;color:#3e6e7b}
.intro{font-size:16px;color:#405767;margin:0 0 20px}
.numbers{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:20px 0 18px}
.number{background:#fff;border:1px solid #d6e0e6;border-radius:10px;padding:16px 13px}
.number strong{display:block;font-size:29px;line-height:1.2;color:#1d4858}
.number span{display:block;margin-top:5px;font-size:12px;color:#475967}
.summary{font-size:17px;font-weight:600;border-top:1px solid #cedce2;border-bottom:1px solid #cedce2;padding:17px 0;margin:16px 0 22px}
.experiment{background:#fff;border:1px solid #dae2e7;border-radius:11px;padding:18px 20px;margin:10px 0}
.experiment-top{display:flex;justify-content:space-between;gap:12px;align-items:start}
.experiment-head{display:flex;gap:11px;align-items:start}
.step{font-weight:750;display:inline-flex;align-items:center;justify-content:center;min-width:27px;height:27px;
background:#ebf2f3;border-radius:7px;color:#295d69;font-size:14px}
.status{display:inline-block;font-size:12px;font-weight:750;white-space:nowrap;padding:5px 10px;
border-radius:999px;border:1px solid transparent;letter-spacing:.005em}
.status.succeeded{color:#216344;background:#e8f5ed;border-color:#b8e0c9}
.status.partial{color:#8b5908;background:#fff4dc;border-color:#ead6a6}
.status.unresolved{color:#943b4b;background:#fff0f1;border-color:#efc3c9}
.status.pending{color:#5e6871;background:#eef1f3;border-color:#d5dde2}
.experiment.succeeded{border-left:4px solid #3b9871}
.experiment.partial{border-left:4px solid #d1a244}
.experiment.unresolved{border-left:4px solid #cf7180}
.experiment.pending{border-left:4px solid #a7b2bb}
.outcome-key{font-size:13px;color:#4b6170;margin:-3px 0 14px}
/* Keep the important explanation in plain sight, and the raw evidence collapsed. */
.story{margin:10px 0 1px 38px;display:grid;gap:9px}
.story p{margin:0;color:#2d4350;font-size:15px;line-height:1.55}
.story strong{color:#182d38}
.story .key-result{border-left:3px solid #44778c;padding:6px 10px;background:#f4f8fa;border-radius:0 5px 5px 0}
.result{margin:9px 0 2px 38px;color:#2d4350}
.evidence{margin:8px 0 0 38px;font-size:13px}.evidence summary{cursor:pointer;color:#34647d;font-weight:600}
.evidence table{margin:9px 0 0;border-collapse:collapse;font-size:12px;width:100%}
.evidence th,.evidence td{text-align:left;border-bottom:1px solid #e7ecef;padding:6px 7px}
.evidence th{font-weight:700}a{color:#17617f}code{background:#eef3f5;padding:2px 4px;border-radius:3px;overflow-wrap:anywhere}
.note{border-top:1px solid #dce4e8;margin-top:26px;padding-top:12px}
.note p{margin:7px 0}.foot{margin-top:25px;font-size:12px;color:#5a6770}
/* A postscan examiner comparison appears only in the explicitly reviewed report. */
.review-intro{font-size:14px;color:#375362;border-top:1px solid #cddce2;border-bottom:1px solid #cddce2;
 padding:12px 0;margin:14px 0 18px}
.examiner-comparison{margin:13px 0 0 38px;padding:12px 0 1px;border-top:1px dashed #bacbd4}
.examiner-comparison h4{font-size:14px;margin:0 0 7px;color:#244354}
.examiner-comparison p{font-size:14px;line-height:1.5;margin:5px 0 8px;color:#2a4350}
.examiner-comparison strong{color:#183442}
.review-verdict{font-weight:750;font-size:13px;display:inline-block;margin:4px 0 5px}
.review-verdict.correct{color:#246548}
.review-verdict.partial{color:#926119}
.review-verdict.missing{color:#914759}
.review-verdict.unscored{color:#506577}
.review-evidence{font-size:12px;max-width:100%;margin-top:7px}
@media(max-width:620px){main{padding:22px 14px 45px}.numbers{grid-template-columns:repeat(2,1fr)}.experiment{padding:16px 13px}
.experiment-top{flex-wrap:wrap}.status{margin-left:38px}.result,.evidence,.story,.examiner-comparison{margin-left:0}}
@media print{body{background:#fff}main{max-width:none;padding:0}.numbers,.experiment{break-inside:avoid}
.evidence{display:none}.experiment{border-color:#cbd5da}a{color:inherit}}
"""


def esc(value):
    return escape(str(value), quote=True)


def load_json(path):
    if path is None or not path.is_file():
        return None
    return json.loads(path.read_text(encoding='utf-8'))


def source_path(root, stage):
    for dirname in (stage[2], stage[3]):
        candidate = root / dirname / stage[4]
        if candidate.is_file():
            return candidate
    return None


def find_relation(root):
    # Only observer output inside this run. Never follow private examiner paths.
    choices = []
    for dirname in ('05_functional_relationships', 'repeated'):
        directory = root / dirname
        if directory.is_dir():
            choices.extend(directory.glob('rr-*/repeat_relationships.json'))
            candidate = directory / 'repeat_relationships.json'
            if candidate.is_file():
                choices.append(candidate)
    return max(choices, key=lambda p: (p.parent.name, p.as_posix())) if choices else None


def read_evidence(root):
    entries = {}
    for stage in STAGES:
        path = source_path(root, stage)
        entries[stage[0]] = (path, load_json(path))
    relationship_path = find_relation(root)
    entries[5] = (relationship_path, load_json(relationship_path))
    return entries


def make_stats(entries):
    discovery = entries[1][1] or {}
    classification = entries[3][1] or {}
    relationship = entries[5][1] or {}
    labels = Counter(e.get('classification', {}).get('candidate_type', 'unknown')
                     for e in classification.get('endpoints', []))
    pairs = defaultdict(list)
    for item in relationship.get('candidates', []):
        a = item.get('a', {}).get('endpoint', '').split(':', 1)[0]
        b = item.get('b', {}).get('endpoint', '').split(':', 1)[0]
        if a and b and a != b:
            pairs[tuple(sorted((a, b)))].append(item)
    return {
        'endpoints': len(discovery.get('endpoints', [])),
        'plc': labels['plc_candidate'],
        'field': labels['field_endpoint_candidate'],
        'pairs': pairs,
        'regpairs': len(relationship.get('candidates', [])),
        'stages': sum(data is not None for _, data in entries.values()),
    }


def endpoint_key(endpoint):
    return '{}:{}'.format(endpoint.get('ip', '?'), endpoint.get('port', '?'))


def link_to_raw(root, path):
    if path is None:
        return ''
    return '<p><a href="{}">Original JSON evidence</a></p>'.format(esc(path.relative_to(root).as_posix()))


def html_table(headers, rows):
    if not rows:
        return ''
    headings = ''.join('<th>{}</th>'.format(esc(x)) for x in headers)
    body = ''.join('<tr>{}</tr>'.format(''.join('<td>{}</td>'.format(esc(x)) for x in row)) for row in rows)
    return '<table><thead><tr>{}</tr></thead><tbody>{}</tbody></table>'.format(headings, body)


def research_outcome(number, entries, stats):
    """Status of the research question, not a process exit code.

    Only independently observed output is consulted. An analysis file's
    existence means the experiment produced evidence; it does not mean
    that it answered the entire research question.
    """
    data = entries[number][1]
    if data is None:
        return 'pending', 'Not run yet'

    if number == 1:
        return ('succeeded', 'Succeeded') if data.get('endpoints') else ('unresolved', 'Not achieved')

    if number == 2:
        devices = data.get('endpoints', [])
        if not devices:
            return 'unresolved', 'Not achieved'
        named = sum(
            bool(e.get('classification', {}).get('type'))
            and e.get('classification', {}).get('type') != 'unknown'
            for e in devices
        )
        if not named:
            return 'unresolved', 'Not achieved'
        if named < len(devices):
            return 'partial', 'Partially succeeded'
        return 'succeeded', 'Succeeded'

    if number == 3:
        devices = data.get('endpoints', [])
        candidates = [e.get('classification', {}) for e in devices]
        labeled = [e for e in candidates if e.get('candidate_type') in (
            'plc_candidate', 'field_endpoint_candidate')]
        if not labeled:
            return 'unresolved', 'Not achieved'
        # Low-confidence hypotheses are useful, but do not prove the roles.
        if len(labeled) < len(devices) or any(
            e.get('confidence') in (None, 'unknown', 'low') for e in labeled
        ):
            return 'partial', 'Partially succeeded'
        return 'succeeded', 'Succeeded'

    if number == 4:
        devices = data.get('endpoints', [])
        interfaces = [e.get('functional_interface', {}).get('observable_interface')
                      for e in devices]
        mapped = sum(bool(k) and k != 'unknown' for k in interfaces)
        if not mapped:
            return 'unresolved', 'Not achieved'
        if mapped < len(devices):
            return 'partial', 'Partially succeeded'
        return 'succeeded', 'Succeeded'

    if stats['pairs']:
        # Functional associations are clues, not confirmed physical links.
        return 'partial', 'Partially succeeded'
    return 'unresolved', 'Not achieved'


def stage_contents(number, entries, stats):
    data = entries[number][1]
    if data is None:
        return ('Not run yet. Complete this experiment to add its findings.', '')
    if number == 1:
        endpoints = data.get('endpoints', [])
        count = len(endpoints)
        summary = '{} responding network service{} found in the approved test area.'.format(
            count, '' if count == 1 else 's')
        detail = '<p>A service is an IP address and port that answered a read-only request. It may not be a separate physical device.</p>'
        detail += html_table(['Address', 'Unit'], [[endpoint_key(e), e.get('unit', '?')] for e in endpoints])
    elif number == 2:
        endpoints = data.get('endpoints', [])
        unknown = sum(e.get('classification', {}).get('type') == 'unknown' for e in endpoints)
        summary = '{} of {} services did not reveal a useful device identity.'.format(unknown, len(endpoints))
        outcomes = Counter(e.get('device_identification', {}).get('status', 'unknown') for e in endpoints)
        detail = '<p>{} identification errors; {} successful responses (not necessarily useful names).</p>'.format(
            outcomes['exception'], outcomes['success'])
    elif number == 3:
        summary = '{} PLC-like controller candidates and {} field-device candidates found.'.format(
            stats['plc'], stats['field'])
        detail = '<p>These are tentative labels based on read-response patterns, not verified device identities.</p>'
        labels = {'plc_candidate': 'PLC-like candidate', 'field_endpoint_candidate': 'Field-device candidate'}
        detail += html_table(['Address', 'Tentative category'], [
            [endpoint_key(e), labels.get(e.get('classification', {}).get('candidate_type'), 'Unknown')]
            for e in data.get('endpoints', [])])
    elif number == 4:
        endpoints = data.get('endpoints', [])
        summary = 'The tool mapped which kinds of information can be read from {} services.'.format(len(endpoints))
        labels = {'broad_multi_class_interface': 'Many kinds of reads accepted',
                  'holding_and_input_register_interface': 'Holding and input registers readable',
                  'input_register_only_interface': 'Input registers readable'}
        detail = '<p>Readable values do not reveal what a device physically controls.</p>'
        detail += html_table(['Address', 'Read interface'], [
            [endpoint_key(e), labels.get(e.get('functional_interface', {}).get('observable_interface'), 'Unknown')]
            for e in endpoints])
    else:
        count = len(stats['pairs'])
        summary = '{} possible pair{} of services changed around the same times.'.format(
            count, '' if count == 1 else 's')
        detail = '<p>{} register-level comparisons; {} read rounds. Similar timing is not proof of communication.</p>'.format(
            stats['regpairs'], data.get('rounds', '?'))
        detail += html_table(['Possible pair', 'Matched register pairs'], [
            ['{} and {}'.format(*pair), len(found)] for pair, found in sorted(stats['pairs'].items())])
    return summary, detail



def simple_story(number, entries, stats):
    """Three reader-friendly statements grounded in independent observer JSON."""
    data = entries[number][1]
    if data is None:
        return None

    if number == 1:
        endpoints = data.get('endpoints', [])
        count = len(endpoints)
        quality = data.get('quality', {})
        requests = quality.get('requests_attempted')
        tested = 'We asked addresses in the selected network a basic, read-only question to see who answered.'
        finding = '{} responding network service{} found.'.format(count, '' if count == 1 else 's')
        if isinstance(requests, int):
            finding += ' The tool tried {} requests.'.format(requests)
        meaning = ('A response tells us a service is reachable. It does not prove that each address '
                   'is a separate physical device, or tell us what it does.')
        return tested, finding, meaning

    if number == 2:
        endpoints = data.get('endpoints', [])
        outcomes = Counter(e.get('device_identification', {}).get('status', 'unknown') for e in endpoints)
        unknown = sum(e.get('classification', {}).get('type') == 'unknown' for e in endpoints)
        tested = 'We asked the discovered services whether they would tell us their names or device types.'
        finding = '{} of {} services did not provide a useful identity.'.format(unknown, len(endpoints))
        if outcomes['exception'] or outcomes['success']:
            finding += ' {} rejected the identity request; {} answered it.'.format(
                outcomes['exception'], outcomes['success'])
        meaning = ('Some services can answer a request without revealing a useful name or model. '
                   'That is why this test alone could not tell us which equipment we found.')
        return tested, finding, meaning

    if number == 3:
        endpoints = data.get('endpoints', [])
        low = sum(e.get('classification', {}).get('confidence') == 'low' for e in endpoints)
        tested = ('We compared which kinds of Modbus read requests each service accepted '
                  'and how many memory locations answered.')
        finding = '{} look like PLC controllers; {} look like field devices.'.format(
            stats['plc'], stats['field'])
        if len(endpoints) and low == len(endpoints):
            finding += ' All labels have low confidence.'
        meaning = ('A PLC is a small industrial computer that controls equipment. These are '
                   'best guesses from read patterns—not confirmed device identities or jobs.')
        return tested, finding, meaning

    if number == 4:
        endpoints = data.get('endpoints', [])
        groups = Counter(e.get('functional_interface', {}).get('observable_interface', 'unknown')
                         for e in endpoints)
        changed = sum(1 for e in endpoints for c in e.get('observed_register_changes', [])
                      if c.get('changed_in_observation'))
        rounds = data.get('observation_rounds')
        tested = ('We read more register locations and took snapshots to see what information '
                  'each service makes available.')
        finding = ('{} allowed several kinds of reads; {} allowed holding and input registers; '
                   '{} allowed input registers only.'.format(
                       groups['broad_multi_class_interface'],
                       groups['holding_and_input_register_interface'],
                       groups['input_register_only_interface']))
        if isinstance(rounds, int):
            finding += ' Across {} snapshots, {} sampled value{} changed.'.format(
                rounds, changed, '' if changed == 1 else 's')
        meaning = ('A register is a small place that stores a number. We can see which numbers '
                   'are accessible, but the numbers do not tell us what each PLC physically controls.')
        return tested, finding, meaning

    pairs = stats['pairs']
    regpairs = stats['regpairs']
    rounds = data.get('rounds')
    excluded = len(data.get('excluded_counter_or_low_evidence_channels', []))
    tested = ('We read the services again and again and checked whether values on different '
              'services changed at nearly the same times.')
    finding = '{} possible service pair{} found using {} register-level comparison{}.'.format(
        len(pairs), '' if len(pairs) == 1 else 's', regpairs, '' if regpairs == 1 else 's')
    if isinstance(rounds, int):
        finding += ' The tool collected {} rounds of readings.'.format(rounds)
    if excluded:
        finding += ' {} constantly changing or weak channel{} left out.'.format(
            excluded, ' was' if excluded == 1 else 's were')
    meaning = ('When readings change together, the services may be involved in the same process. '
               'This is only a clue; it does not prove the services communicate with each other directly.')
    return tested, finding, meaning


def story_html(story):
    if story is None:
        return ''
    tested, finding, meaning = story
    return ('<div class="story">'
            '<p><strong>What we checked:</strong> {}</p>'
            '<p class="key-result"><strong>What we found:</strong> {}</p>'
            '<p><strong>What it means:</strong> {}</p>'
            '</div>').format(esc(tested), esc(finding), esc(meaning))


def metric(value, label):
    # The simple markup also supports the project's earlier report tests.
    return '<div class="number"><strong>{}</strong><span>{}</span></div>'.format(esc(value), esc(label))


def comparison_block(item):
    if not item:
        return ''
    details = item.get('details', '')
    extra = ('<details class="evidence review-evidence"><summary>Show examiner reference details</summary>'
             + details + '</details>') if details else ''
    return ('<div class="examiner-comparison">'
            '<h4>Examiner comparison (after the experiment)</h4>'
            '<p><strong>Actual system:</strong> {}</p>'
            '<p><strong>Compared with the tool:</strong> {}</p>'
            '<span class="review-verdict {}">{}</span>{}'
            '</div>').format(esc(item['actual']), esc(item['comparison']),
                             esc(item.get('verdict_class', 'unscored')),
                             esc(item['verdict']), extra)


def build_html(root, entries, comparisons=None):
    stats = make_stats(entries)
    comparisons = comparisons or {}
    stages = (
        'Find the devices',
        'Check device identity',
        'Group likely device types',
        'Explore readable information',
        'Find possible relationships',
    )
    section_parts = []
    for number, label in enumerate(stages, 1):
        path, data = entries[number]
        result, detail = stage_contents(number, entries, stats)
        more = ''
        if data is not None:
            more = '<details class="evidence"><summary>Show supporting details</summary>{}{}</details>'.format(
                detail, link_to_raw(root, path))
        visible = story_html(simple_story(number, entries, stats))
        if data is None:
            visible = '<p class="result">{}</p>'.format(esc(result))
        outcome_class, outcome_label = research_outcome(number, entries, stats)
        comparison = comparisons.get(number)
        comparison_html = comparison_block(comparison) if comparison else ''
        if comparison and comparison.get('status_override'):
            outcome_class, outcome_label = comparison['status_override']
        section_parts.append(
            '<section class="experiment {}"><div class="experiment-top">'
            '<div class="experiment-head"><span class="step">{}</span><h3>{}</h3></div>'
            '<span class="status {}" aria-label="Research outcome: {}">{}</span>'
            '</div>{}{}{}</section>'.format(
                outcome_class, number, esc(label), outcome_class, esc(outcome_label),
                esc(outcome_label), visible, comparison_html, more))

    metrics = (
        metric(stats['endpoints'] if entries[1][1] is not None else '-', 'Reachable Modbus endpoints'),
        metric(stats['plc'] if entries[3][1] is not None else '-', 'PLC-like candidates'),
        metric(stats['field'] if entries[3][1] is not None else '-', 'Field-device candidates'),
        metric(len(stats['pairs']) if entries[5][1] is not None else '-', 'Possible related pairs'),
    )
    if entries[5][1] is not None:
        summary = ('The tool detected possible relationships between some services. '
                   'This does not prove they communicate directly.')
    elif entries[3][1] is not None:
        summary = ('The tool found different kinds of services using their read responses. '
                   'Their exact jobs and connections are still unknown.')
    elif entries[1][1] is not None:
        summary = ('The tool found services it could reach. More experiments are needed to learn what they might do.')
    else:
        summary = 'Results will appear as the experiments finish.'

    html = ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Simple black-box findings</title><style>{}</style></head><body><main>'.format(CSS)
            + '<p class="eyebrow">' + ('Postscan examiner comparison' if comparisons else 'Independent read-only research') + '</p>'
            + '<h1>What did the black-box tool find?</h1>'
            + ('<p class="review-intro">Tool results are shown first. Examiner comparisons were added <strong>after</strong> the scans finished. The tool did not receive the real answers.</p>' if comparisons else '')
            + '<div class="numbers">{}</div>'.format(''.join(metrics))
            + '<p class="summary">{}</p>'.format(esc(summary))
            + '<h2>The five experiments ({}/5 completed)</h2>'.format(stats['stages'])
            + '<p class="outcome-key">These labels show how much each research question was answered, not whether the program ran successfully.</p>'
            + ''.join(section_parts)
            + '<section class="note"><h2>What is still unknown?</h2>'
              '<p><strong>Exact PLC jobs:</strong> The tool has not identified what each PLC physically controls.</p>'
              '<p><strong>Direct connections:</strong> The tool has not proven which devices communicate directly.</p>'
              '<p class="muted">PLC means programmable logic controller. A network service is an address and port that responds; '
              'it is not necessarily a separate physical machine.</p></section>'
            + '<footer class="foot">Results for this experiment run. '
              'Select "Show supporting details" to view the original measurements.</footer>'
            + '</main></body></html>')
    return html


def final_markdown(root, entries, stats, comparisons=None):
    comparisons = comparisons or {}
    stages = ('Find the devices', 'Check device identity', 'Group likely device types',
              'Explore readable information', 'Find possible relationships')
    lines = ['# Black-box research: simple findings', '',
             'Results from independent, read-only Modbus observations.', '',
             '## Key numbers', '',
             '- Responding services: {}'.format(stats['endpoints']) if entries[1][1] is not None else '- Responding services: not tested',
             '- PLC-like candidates: {}'.format(stats['plc']) if entries[3][1] is not None else '- PLC-like candidates: not tested',
             '- Field-device candidates: {}'.format(stats['field']) if entries[3][1] is not None else '- Field-device candidates: not tested',
             '- Possible related service pairs: {}'.format(len(stats['pairs'])) if entries[5][1] is not None else '- Possible related service pairs: not tested',
             '', '## What each experiment found', '']
    for number, label in enumerate(stages, 1):
        summary, _ = stage_contents(number, entries, stats)
        story = simple_story(number, entries, stats)
        lines.append('### {}. {}'.format(number, label))
        lines.append('')
        override = comparisons.get(number, {}).get('status_override')
        outcome_name = override[1] if override else research_outcome(number, entries, stats)[1]
        lines.append('**Research outcome:** {}'.format(outcome_name))
        if story:
            tested, finding, meaning = story
            lines += ['', '**What we checked:** ' + tested,
                      '', '**What we found:** ' + finding,
                      '', '**What it means:** ' + meaning, '']
        else:
            lines += ['', summary, '']
        comparison = comparisons.get(number)
        if comparison:
            lines += ['', '**Examiner comparison (postscan only)**',
                      '', '**Actual system:** ' + comparison['actual'],
                      '', '**Compared with tool:** ' + comparison['comparison'],
                      '', '**Verdict:** ' + comparison['verdict'], '']
    if entries[5][1] is not None and not stats['pairs']:
        lines += ['', 'No cross-endpoint candidate pairs were reported.']
    lines += ['', '## What we cannot conclude', '',
              '- Which physical process each PLC controls is not established.',
              '- Which devices communicate directly is not established.',
              '- Devices that change together may simply share a process.',
              '', '## Original evidence', '']
    for number, (path, data) in entries.items():
        if data is not None and path is not None:
            lines.append('- Experiment {}: `{}`'.format(number, path.relative_to(root).as_posix()))
    lines += ['']
    return '\n'.join(lines)


def generate(run_root, comparisons=None):
    root = Path(run_root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError('Run directory does not exist: {}'.format(root))
    entries = read_evidence(root)
    if not any(data is not None for _, data in entries.values()):
        raise ValueError('No independent experiment JSON found in {}'.format(root))
    compared = comparisons is not None
    suffix = '_verified' if compared else ''
    html_path = root / ('research_findings' + suffix + '.html')
    md_path = root / ('research_findings' + suffix + '.md')
    html_path.write_text(build_html(root, entries, comparisons), encoding='utf-8')
    md_path.write_text(final_markdown(root, entries, make_stats(entries), comparisons), encoding='utf-8')
    return html_path, md_path
