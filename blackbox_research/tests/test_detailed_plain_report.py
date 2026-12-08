"""Verify the expanded, plain-language report stays honest and readable."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reporting.human_report import generate


class DetailedPlainReportTests(unittest.TestCase):
    def test_complete_report_has_five_stories_and_no_removed_disclaimers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'results' / 'run-1'
            for part in ('01_endpoint_discovery', '02_protocol_fingerprint',
                         '03_device_classification', '04_register_interfaces',
                         '05_functional_relationships/rr-one', 'private'):
                (root / part).mkdir(parents=True)
            (root / 'private' / 'ground_truth.json').write_text('HIDDEN_VALIDATION_SECRET')
            (root / '01_endpoint_discovery' / 'predictions.json').write_text(json.dumps({
                'endpoints': [{'ip': '172.28.10.10', 'port': 15020},
                              {'ip': '172.28.10.20', 'port': 5020}],
                'quality': {'requests_attempted': 38},
            }))
            (root / '02_protocol_fingerprint' / 'fingerprints.json').write_text(json.dumps({
                'endpoints': [
                    {'classification': {'type': 'unknown'}, 'device_identification': {'status': 'exception'}},
                    {'classification': {'type': 'unknown'}, 'device_identification': {'status': 'success'}}],
            }))
            (root / '03_device_classification' / 'identification.json').write_text(json.dumps({
                'endpoints': [
                    {'classification': {'candidate_type': 'plc_candidate', 'confidence': 'low'}},
                    {'classification': {'candidate_type': 'field_endpoint_candidate', 'confidence': 'low'}}],
            }))
            (root / '04_register_interfaces' / 'functions.json').write_text(json.dumps({
                'observation_rounds': 3,
                'endpoints': [
                    {'functional_interface': {'observable_interface': 'broad_multi_class_interface'},
                     'observed_register_changes': [{'changed_in_observation': False}]},
                    {'functional_interface': {'observable_interface': 'input_register_only_interface'},
                     'observed_register_changes': [{'changed_in_observation': True}]}],
            }))
            (root / '05_functional_relationships/rr-one' / 'repeat_relationships.json').write_text(json.dumps({
                'rounds': 20,
                'candidates': [{'a': {'endpoint': '172.28.10.10:15020 / unit 1'},
                                'b': {'endpoint': '172.28.10.20:5020 / unit 1'}}],
                'excluded_counter_or_low_evidence_channels': [{'address': 4}],
            }))
            html_file, md_file = generate(root)
            html = html_file.read_text()
            markdown = md_file.read_text()
            self.assertEqual(html.count('What we checked:'), 5)
            self.assertEqual(html.count('What we found:'), 5)
            self.assertEqual(html.count('What it means:'), 5)
            self.assertIn('5/5 completed', html)
            self.assertIn('1 sampled value changed', html)
            self.assertIn('1 possible service pair found', html)
            self.assertIn('Show supporting details', html)
            self.assertNotIn('This report explains the tool', html)
            self.assertNotIn('The private examiner directory is never read.', html)
            self.assertNotIn('HIDDEN_VALIDATION_SECRET', html + markdown)
            self.assertIn('What we checked:', markdown)
            self.assertNotIn('Private examiner answers are never read', markdown)

    def test_partial_report_is_truthful_and_original_json_is_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'run-2'
            folder = root / '01_endpoint_discovery'
            folder.mkdir(parents=True)
            original = '{"endpoints": []}'
            (folder / 'predictions.json').write_text(original)
            html_file, md_file = generate(root)
            html = html_file.read_text()
            self.assertIn('1/5 completed', html)
            self.assertEqual(html.count('Not run yet</span>'), 4)
            self.assertEqual(html.count('What we checked:'), 1)
            self.assertEqual((folder / 'predictions.json').read_text(), original)


if __name__ == '__main__':
    unittest.main()
