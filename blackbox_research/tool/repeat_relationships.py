#!/usr/bin/env python3
"""Independent, read-only repeated co-change experiment.

The discovery container sees only previously collected read-only discovery files
and its OWN Modbus replies. No private examiner schedule or lab configuration.
Reported pairs are hypotheses about shared changes, NOT direct network edges.
"""
import argparse
import html
import json
from pathlib import Path

from common import save_json
from read_collector import collect, channel_series


def filtered_events(seq):
    """Return substantive change rounds, excluding a regularly ticking series.

    A timer-like signal changes on almost every comparable read. The threshold
    is a generic data-driven filter: no IP, register, or role is hardcoded.
    """
    ordered = sorted(seq.items())
    comparisons = [(round_id, curr - prev)
                   for (prior_round, prev), (round_id, curr) in zip(ordered, ordered[1:])
                   if isinstance(prev, int) and isinstance(curr, int)
                   and round_id == prior_round + 1]
    if len(comparisons) < 3:
        return [], 'insufficient_consecutive_samples', 0.0
    changes = [(rid, delta) for rid, delta in comparisons if delta != 0]
    frequency = len(changes) / len(comparisons)
    if len(changes) >= 6 and frequency >= .65:
        return [], 'frequent_changing_counter_or_noise_candidate', round(frequency, 3)
    # Treat rapid consecutive changes as one episode, preventing a noisy rise
    # from counting as several independent interventions.
    distinct = []
    for rid, delta in changes:
        if not distinct or rid - distinct[-1][0] > 2:
            distinct.append((rid, delta))
    return distinct, None, round(frequency, 3)


def matches(events_a, events_b, tolerance=2):
    """Match unique, near-synchronous transition episodes, in read-round units."""
    used = set()
    pairs = []
    for ra, da in events_a:
        choices = [(abs(ra-rb), j, rb, db) for j, (rb, db) in enumerate(events_b)
                   if j not in used and abs(ra-rb) <= tolerance]
        if not choices:
            continue
        _, j, rb, db = min(choices)
        used.add(j)
        pairs.append({'round_a': ra, 'round_b': rb,
                      'direction': 'same' if da * db > 0 else 'opposite'})
    return pairs


def analyze(rounds):
    series = channel_series(rounds)
    observed = {}
    excluded = []
    for key, seq in sorted(series.items()):
        events, reason, frequency = filtered_events(seq)
        item = {'endpoint': key[0], 'function': key[1], 'address': key[2],
                'comparably_sampled': len(seq), 'change_frequency': frequency,
                'distinct_change_episodes': len(events)}
        if reason:
            item['reason'] = reason
            excluded.append(item)
        else:
            observed[key] = events
    keys = sorted(observed)
    candidates = []
    for i, a in enumerate(keys):
        for b in keys[i+1:]:
            if a[0] == b[0]:
                continue  # Same endpoint isn't evidence of an inter-device relation.
            ea, eb = observed[a], observed[b]
            if len(ea) < 3 or len(eb) < 3:
                continue
            aligned = matches(ea, eb)
            overlap = len(aligned)/max(len(ea), len(eb))
            if len(aligned) < 3 or overlap < .5:
                continue
            candidates.append({'a': {'endpoint': a[0], 'function': a[1], 'address': a[2]},
                               'b': {'endpoint': b[0], 'function': b[1], 'address': b[2]},
                               'matched_change_episodes': len(aligned),
                               'overlap_ratio': round(overlap, 3),
                               'same_direction': sum(m['direction'] == 'same' for m in aligned),
                               'opposite_direction': sum(m['direction'] == 'opposite' for m in aligned),
                               'matches': aligned,
                               'claim': 'Tentative synchronous response; not a confirmed peer link'})
    candidates.sort(key=lambda x: (-x['matched_change_episodes'], -x['overlap_ratio']))
    return {'kind': 'independent_repeated_cochange', 'rounds': len(rounds),
            'candidates': candidates[:40], 'excluded_counter_or_low_evidence_channels': excluded,
            'eligible_channels': len(observed), 'confirmed_network_links': [],
            'limitations': [
                'Only own Modbus read replies and prior scanner evidence were used.',
                'Neither intervention names/times nor private examiner truth were visible to the tool.',
                'Broad read-only interfaces do not identify exact physical PLC functions.',
                'Repeated co-change may result from a shared process, restart, or third-party influence.',
                'Candidates are NOT verified causal effects or direct device communications.',
                'Frequent-change exclusion is a heuristic and can also omit genuinely useful signals.',
                'A low or empty candidate set is an informative external-visibility limit.'
            ]}


def render(data):
    rows = []
    for item in data['candidates']:
        a, b = item['a'], item['b']
        rows.append('<tr><td>{} FC{}:{}</td><td>{} FC{}:{}</td><td>{}</td><td>{}</td></tr>'.format(
            html.escape(a['endpoint']), a['function'], a['address'],
            html.escape(b['endpoint']), b['function'], b['address'],
            item['matched_change_episodes'], item['overlap_ratio']))
    if not rows:
        rows.append('<tr><td colspan="4">No repeated inter-endpoint co-change passed the threshold.</td></tr>')
    return ('''<!doctype html><html lang="en"><meta charset="utf-8">
<title>Blind repeated relationship experiment</title>
<style>body{{font:16px/1.55 system-ui;max-width:980px;margin:32px auto;padding:0 18px}}table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #ccc;padding:8px;text-align:left}}tr:nth-child(even){{background:#f6f7f8}}</style>
<h1>Repeated, external-only relationship evidence</h1>
<p>Only Modbus read replies. No private schedules, internal packet taps, configuration files, or writes were available to the observer.</p>
<p><strong>{} read rounds</strong>; <strong>{} tentative cross-endpoint pairs</strong>; <strong>{} excluded noisy/undersampled channels</strong>.</p>
<table><tr><th>Channel A</th><th>Channel B</th><th>Matched episodes</th><th>Overlap</th></tr>{}</table>
<p><strong>Confirmed direct PLC/device network connections: none.</strong> A repeated common response is not a network communication link.</p>
<p>Detailed evidence in <code>repeat_relationships.json</code>; original reads in <code>snapshots.jsonl</code>.</p></html>'''.format(data['rounds'], len(data['candidates']),
                           len(data['excluded_counter_or_low_evidence_channels']), ''.join(rows)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--inventory', required=True)
    p.add_argument('--functional', required=True)
    p.add_argument('--out-dir', required=True)
    p.add_argument('--seconds', type=int, default=600)
    p.add_argument('--rate', type=float, default=10.0)
    args = p.parse_args()
    if not 180 <= args.seconds <= 600 or not .5 <= args.rate <= 12:
        p.error('Use seconds 180..600, rate 0.5..12 requests/second')
    out = Path(args.out_dir)
    # collect() uses only its own reads and writes its own snapshots.jsonl
    result = collect(args.inventory, args.functional, args.seconds, args.rate, out_dir=out)
    rounds = [json.loads(line) for line in (out / 'snapshots.jsonl').read_text().splitlines() if line.strip()]
    analysis = analyze(rounds)
    analysis['endpoints_examined'] = result['endpoints_examined']
    analysis['observation_mode'] = result['observation_mode']
    save_json(out / 'repeat_relationships.json', analysis)
    (out / 'repeat_relationships.html').write_text(render(analysis))
    print('Read-only repeated relationship report complete: /out/repeat_relationships.html', flush=True)


if __name__ == '__main__':
    main()
