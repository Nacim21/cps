"""Check honest and visually distinct statuses in the readable report."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reporting.human_report import generate


class ResearchOutcomeStatusTests(unittest.TestCase):
    def write_json(self, root, path, data):
        p = root / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data), encoding='utf-8')

    def test_five_independent_outcomes(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'results' / 'run'
            self.write_json(root, '01_endpoint_discovery/predictions.json', {
                'endpoints': [{'ip':'172.28.10.10','port':15020}, {'ip':'172.28.10.20','port':5020}]
            })
            self.write_json(root, '02_protocol_fingerprint/fingerprints.json', {
                'endpoints': [
                    {'classification': {'type': 'unknown'}, 'device_identification': {'status': 'exception'}},
                    {'classification': {'type': 'unknown'}, 'device_identification': {'status': 'success'}},
                ]
            })
            self.write_json(root, '03_device_classification/identification.json', {
                'endpoints': [
                    {'classification': {'candidate_type': 'plc_candidate', 'confidence': 'low'}},
                    {'classification': {'candidate_type': 'field_endpoint_candidate', 'confidence': 'low'}},
                ]
            })
            self.write_json(root, '04_register_interfaces/functions.json', {
                'endpoints': [
                    {'functional_interface': {'observable_interface': 'broad_multi_class_interface'}},
                    {'functional_interface': {'observable_interface': 'input_register_only_interface'}},
                ]
            })
            self.write_json(root, '05_functional_relationships/rr-1/repeat_relationships.json', {
                'rounds': 112, 'candidates': [
                    {'a': {'endpoint': '172.28.10.20:5020 / unit 1'},
                     'b': {'endpoint': '172.28.10.21:5020 / unit 1'}}
                ]
            })
            self.write_json(root, 'private/examiner_schedule.json', {'secret':'SECRET_NOT_TO_SHOW'})
            html_file, md_file = generate(root)
            html, markdown = html_file.read_text(), md_file.read_text()
            self.assertEqual(html.count('aria-label="Research outcome:'), 5)
            self.assertEqual(html.count('aria-label="Research outcome: Succeeded"'), 2)
            self.assertEqual(html.count('aria-label="Research outcome: Partially succeeded"'), 2)
            self.assertEqual(html.count('aria-label="Research outcome: Not achieved"'), 1)
            self.assertIn('class="status succeeded"', html)
            self.assertIn('class="status partial"', html)
            self.assertIn('class="status unresolved"', html)
            self.assertIn('5/5 completed', html)
            self.assertIn('**Research outcome:** Not achieved', markdown)
            self.assertNotIn('SECRET_NOT_TO_SHOW', html + markdown)

    def test_partial_report_marks_unrun_and_zero_result_as_unresolved(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'results' / 'run'
            self.write_json(root, '01_endpoint_discovery/predictions.json', {'endpoints': []})
            html_file, md_file = generate(root)
            html = html_file.read_text()
            self.assertEqual(html.count('aria-label="Research outcome: Not run yet"'), 4)
            self.assertEqual(html.count('aria-label="Research outcome: Not achieved"'), 1)
            self.assertIn('1/5 completed', html)
            self.assertIn('**Research outcome:** Not run yet', md_file.read_text())

    def test_identity_partial_when_only_some_devices_answer(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / 'results' / 'run'
            self.write_json(root, '02_protocol_fingerprint/fingerprints.json', {
                'endpoints': [{'classification': {'type': 'plc'}}, {'classification': {'type': 'unknown'}}]
            })
            html_file, _ = generate(root)
            self.assertIn('aria-label="Research outcome: Partially succeeded"', html_file.read_text())

if __name__ == '__main__':
    unittest.main()
