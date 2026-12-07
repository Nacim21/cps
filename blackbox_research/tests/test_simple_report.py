"""Checks for the short, readable report produced for a fresh or full run."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reporting.human_report import generate


class SimpleReportTests(unittest.TestCase):
    def test_short_first_page_and_collapsed_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'test-run'
            (root / '01_endpoint_discovery').mkdir(parents=True)
            (root / '03_device_classification').mkdir()
            (root / '05_functional_relationships' / 'rr-test').mkdir(parents=True)
            (root / 'private').mkdir()
            (root / 'private' / 'ground_truth.json').write_text('HIDDEN_ANSWER_KEY')
            (root / '01_endpoint_discovery' / 'predictions.json').write_text(json.dumps({
                'endpoints': [{'ip': '172.28.10.10', 'port': 15020, 'unit': 1}],
            }))
            (root / '03_device_classification' / 'identification.json').write_text(json.dumps({
                'endpoints': [{'ip': '172.28.10.10', 'port': 15020,
                               'classification': {'candidate_type': 'plc_candidate'}}],
            }))
            (root / '05_functional_relationships' / 'rr-test' / 'repeat_relationships.json').write_text(json.dumps({
                'rounds': 24, 'candidates': [],
            }))
            html_file, md_file = generate(root)
            html = html_file.read_text()
            markdown = md_file.read_text()
            self.assertIn('What did the black-box tool find?', html)
            self.assertIn('3/5 completed', html)
            self.assertIn('Show supporting details', html)
            self.assertIn('<details', html)
            self.assertIn('Not run yet', html)
            self.assertIn('Reachable Modbus endpoints', html)
            self.assertIn('Exact PLC jobs', html)
            self.assertIn('Direct connections', html)
            self.assertIn('No cross-endpoint candidate pairs', markdown)
            self.assertNotIn('HIDDEN_ANSWER_KEY', html + markdown)

    def test_escape_network_responses(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '01_endpoint_discovery').mkdir()
            (root / '01_endpoint_discovery' / 'predictions.json').write_text(json.dumps({
                'endpoints': [{'ip': '<img src=x onerror=alert(1)>', 'port': 5020}],
            }))
            html_file, _ = generate(root)
            html = html_file.read_text()
            self.assertNotIn('<img src=x onerror=alert(1)>', html)
            self.assertIn('&lt;img', html)

    def test_no_false_completed_stages_with_one_result(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '01_endpoint_discovery').mkdir()
            (root / '01_endpoint_discovery' / 'predictions.json').write_text('{"endpoints": []}')
            html_file, _ = generate(root)
            html = html_file.read_text()
            self.assertIn('1/5 completed', html)
            self.assertEqual(html.count('Not run yet</span>'), 4)
            self.assertIn('0 responding network services', html)
            self.assertIn('<strong>-</strong><span>PLC-like candidates', html)


if __name__ == '__main__':
    unittest.main()
