"""Offline evidence, scope, and limitations tests: no Docker required."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tool'))
from functional import (validated_inputs, summarize_surface, sample_channels,
                        observations_summary, render_html, collect)


class FunctionalTest(unittest.TestCase):
    def test_broad_service_uses_only_accessible_functions(self):
        data = [{'function': fc, 'address': 0, 'status': 'success', 'value': 0} for fc in (1, 2, 3, 4)]
        assert summarize_surface(data)['observable_interface'] == 'broad_multi_class_interface'

    def test_input_only_is_not_labeled_a_sensor(self):
        data = [{'function': 4, 'address': 0, 'status': 'success', 'value': 2400},
                {'function': 3, 'address': 0, 'status': 'exception'}]
        found = summarize_surface(data)
        self.assertEqual(found['observable_interface'], 'input_register_only_interface')
        self.assertEqual(found['physical_purpose'], 'unknown')

    def test_holding_plus_input_not_assumed_writable(self):
        data = [{'function': 3, 'address': 0, 'status': 'success', 'value': 25},
                {'function': 4, 'address': 0, 'status': 'success', 'value': 6525}]
        found = summarize_surface(data)
        self.assertIn('cannot assume writes', found['possible_functional_clue'])

    def test_channel_selection_from_own_read_only_results(self):
        inp = [{'function': 4, 'address': 0, 'status': 'success'},
               {'function': 3, 'address': 0, 'status': 'success'},
               {'function': 3, 'address': 1, 'status': 'exception'}]
        self.assertEqual(sample_channels(inp), [(4, 0), (3, 0)])

    def test_snapshot_changes_are_observations_not_predictions(self):
        readings = [{'channels': [{'function': 4, 'address': 0, 'status': 'success', 'value': value}]}
                    for value in (5, 5, 6)]
        result = observations_summary(readings)
        self.assertEqual(result[0]['distinct_values'], 2)
        self.assertTrue(result[0]['changed_in_observation'])

    def inputs(self, tmp, bad=False):
        inventory = {'mode': 'active_queries', 'schema_version': 1,
                     'priors': {'subnet': '172.28.10.0/24', 'candidate_ports': [5020], 'unit': 1},
                     'endpoints': [{'ip': '172.28.10.20', 'port': 5020, 'unit': 1}]}
        identified = {'kind': 'external_read_surface_classification',
                      'observation_mode': 'active_queries_only',
                      'prior_knowledge': inventory['priors'],
                      'endpoints': [{'ip': '172.28.10.90' if bad else '172.28.10.20',
                                     'port': 5020, 'unit': 1,
                                     'read_probes': [{'function': 4, 'address': 0, 'status': 'success', 'value': 2400}]}]}
        a, b = Path(tmp) / 'active.json', Path(tmp) / 'identification.json'
        a.write_text(json.dumps(inventory))
        b.write_text(json.dumps(identified))
        return a, b

    def test_reject_out_of_scope_endpoint(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = self.inputs(d, bad=True)
            with self.assertRaises(ValueError):
                validated_inputs(a, b)

    def test_only_own_reads_and_no_peer_edges(self):
        with tempfile.TemporaryDirectory() as d:
            a, b = self.inputs(d)
            with patch('functional.read_value', return_value={'status': 'success', 'value': 2400}):
                results = collect(a, b, rounds=2, gap=0, rate=12)
            self.assertEqual(results['peer_links'], [])
            self.assertEqual(results['actual_physical_roles_status'], 'not_identified')
            self.assertEqual(results['endpoints'][0]['functional_interface']['physical_purpose'], 'unknown')
            self.assertIn('External-only', render_html(results))


if __name__ == '__main__':
    unittest.main()
