"""Offline tests for blind repeated-condition relationship observer."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tool'))
from repeat_relationships import analyze, filtered_events, matches, render
from examiner.relationship_test import evaluate
from core import lab as lab_core
from load_stage import stage
relationship_repeat_run = stage(5)


def examples(with_counter=True):
    result = []
    # Three repeated pulse pairs, with staggered read rounds between endpoints.
    vals_a = [0,0,10,10,0,0,10,10,0,0,10,10,0,0,0]
    vals_b = [100,100,100,25,25,100,100,25,25,100,100,25,25,100,100]
    for idx, (a, b) in enumerate(zip(vals_a, vals_b), 1):
        eps = [
            {'ip':'192.0.2.10', 'port':5020, 'unit':1,
             'channels':[{'function':4,'address':0,'status':'success','value':a}]},
            {'ip':'192.0.2.11', 'port':5020, 'unit':1,
             'channels':[{'function':4,'address':0,'status':'success','value':b}]}]
        if with_counter:
            eps.append({'ip':'192.0.2.12','port':5020,'unit':1,
                        'channels':[{'function':4,'address':4,'status':'success','value':idx*13}]})
        result.append({'round':idx,'endpoints':eps})
    return result


class RepeatTest(unittest.TestCase):
    def test_strictly_increasing_counter_excluded(self):
        ev, why, freq = filtered_events({n:n*3 for n in range(1,25)})
        self.assertEqual(ev, [])
        self.assertIn('counter', why)
        self.assertEqual(freq, 1.0)

    def test_pulses_detected_and_monotonic_excluded(self):
        output = analyze(examples())
        self.assertTrue(output['candidates'])
        self.assertTrue(any('192.0.2.10' in c['a']['endpoint'] and '192.0.2.11' in c['b']['endpoint']
                            for c in output['candidates']))
        self.assertFalse(any('192.0.2.12' in str(c) for c in output['candidates']))
        self.assertTrue(output['excluded_counter_or_low_evidence_channels'])

    def test_single_change_insufficient(self):
        x = examples(with_counter=False)[:4]
        self.assertEqual(analyze(x)['candidates'], [])

    def test_timing_tolerance(self):
        matches_ = matches([(2,2),(6,2),(10,2)], [(3,-1),(7,-1),(11,-1)])
        self.assertEqual(len(matches_), 3)
        self.assertTrue(all(x['direction']=='opposite' for x in matches_))

    def test_no_false_network_edges(self):
        result = analyze(examples())
        self.assertEqual(result['confirmed_network_links'], [])
        self.assertIn('Confirmed direct PLC/device network connections: none', render(result))

    def test_postscan_review_never_claims_links(self):
        fake = [{'round':1,'timestamp_utc':'2026-01-01T00:00:00+00:00','endpoints':[]},
                {'round':2,'timestamp_utc':'2026-01-01T00:00:09+00:00','endpoints':[]}]
        res = evaluate({'candidates':[]}, {'events':[]}, fake)
        self.assertEqual(res['tested_candidates'], 0)
        self.assertIn('NOT confirmation', res['note'])

    def test_container_receives_only_public_files(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder) / 'blackbox_research'
            runroot = root / 'results' / 'trial'
            for sub in ('active','functional','private'):
                (runroot / sub).mkdir(parents=True)
            (runroot / 'active' / 'predictions.json').write_text('{}')
            (runroot / 'functional' / 'functions.json').write_text('{}')
            (runroot / 'private' / 'examiner_truth.json').write_text('{"SECRET":true}')
            (root / 'results' / 'LATEST.txt').write_text(str(runroot))
            with patch.object(relationship_repeat_run, 'ROOT', root), \
                 patch.object(lab_core, 'ROOT', root), \
                 patch.object(relationship_repeat_run, 'inspect_lab', return_value={'network':'demo'}), \
                 patch.object(relationship_repeat_run, 'require_image'), \
                 patch.object(relationship_repeat_run, 'command') as invoke, \
                 patch.object(relationship_repeat_run, 'cleanup'):
                relationship_repeat_run.run(root / 'testbed' / 'dam-lab', seconds=180)
            cmd = invoke.call_args.args[0]
            mounts = [cmd[i+1] for i, value in enumerate(cmd[:-1]) if value == '--mount']
            self.assertEqual(len(mounts), 3)
            self.assertTrue(mounts[0].endswith('target=/inventory.json,readonly'))
            self.assertTrue(mounts[1].endswith('target=/functions.json,readonly'))
            self.assertTrue(mounts[2].endswith('target=/out'))
            self.assertFalse(any(str((runroot/'private').resolve()) in v for v in mounts))
            self.assertFalse(any('target=/lab' in v or 'target=/private' in v for v in mounts))
            self.assertEqual(cmd[cmd.index('--network')+1], 'demo')

if __name__ == '__main__':
    unittest.main()
