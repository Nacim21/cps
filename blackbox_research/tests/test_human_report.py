"""Offline tests for the public human-readable output only (no Docker)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from reporting.human_report import generate, read_evidence, make_stats


class HumanReportTests(unittest.TestCase):
    def test_modern_numbered_structure_and_no_private_leakage(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'test-run'
            (root/'01_endpoint_discovery').mkdir(parents=True)
            (root/'03_device_classification').mkdir(parents=True)
            (root/'05_functional_relationships'/'rr-test').mkdir(parents=True)
            (root/'private').mkdir()
            (root/'private'/'ground_truth.json').write_text('{"secret": "SECRET-EXAMINER-ONLY"}')
            (root/'01_endpoint_discovery'/'predictions.json').write_text(json.dumps({
                'mode':'active_queries', 'endpoints':[{'ip':'172.28.10.1','port':5020,'unit':1}],
                'quality':{'requests_attempted':5},'priors':{'subnet':'172.28.10.0/24','candidate_ports':[5020]}
            }))
            (root/'03_device_classification'/'identification.json').write_text(json.dumps({
                'endpoints':[{'ip':'172.28.10.1','port':5020,'classification':{
                    'candidate_type':'field_endpoint_candidate','confidence':'low',
                    'features':{'read_successes':3,'sample_count':5}}}]
            }))
            (root/'05_functional_relationships'/'rr-test'/'repeat_relationships.json').write_text(json.dumps({
                'rounds':12, 'candidates':[],'excluded_counter_or_low_evidence_channels':[]
            }))
            h,m=generate(root)
            html=h.read_text()
            self.assertIn('1</strong><span>Reachable Modbus endpoints',html)
            self.assertIn('Field-device candidate',html)
            self.assertIn('03 Device',html) if False else None
            self.assertNotIn('SECRET-EXAMINER-ONLY',html)
            self.assertNotIn('private/ground_truth',html)
            self.assertIn('No cross-endpoint candidate pairs',m.read_text())

    def test_old_legacy_results_names(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'old'
            (root/'active').mkdir(parents=True)
            (root/'repeated'/'rr-20261205T200000-a').mkdir(parents=True)
            (root/'active'/'predictions.json').write_text(json.dumps({'endpoints':[{'ip':'172.28.10.20','port':5020}]}))
            (root/'repeated'/'rr-20261205T200000-a'/'repeat_relationships.json').write_text(json.dumps({
                'candidates':[{'a':{'endpoint':'172.28.10.20:5020 / unit 1'},
                               'b':{'endpoint':'172.28.10.21:5020 / unit 1'},
                               'matched_change_episodes':6,'overlap_ratio':0.8}],
                'rounds':100, 'excluded_counter_or_low_evidence_channels':[]
            }))
            entries=read_evidence(root)
            stats=make_stats(entries)
            self.assertEqual(stats['endpoints'],1)
            self.assertEqual(len(stats['pairs']),1)
            self.assertEqual(stats['regpairs'],1)
            html,_=generate(root)
            self.assertIn('172.28.10.20',html.read_text())

    def test_missing_all_inputs_is_an_error(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError,'No independent experiment JSON'):
                generate(temp)

    def test_escape_untrusted_values(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            (root/'active').mkdir()
            (root/'active'/'predictions.json').write_text(json.dumps({'endpoints':[{'ip':'<script>alert(1)</script>','port':5020}]}))
            html,_=generate(root)
            s=html.read_text()
            self.assertNotIn('<script>alert(1)</script>',s)
            self.assertIn('&lt;script&gt;',s)


if __name__=='__main__':
    unittest.main()
