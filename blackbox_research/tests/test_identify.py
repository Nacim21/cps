"""Offline validation of external-only candidate grouping and examiner isolation."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tool'))

import identify
from core import lab as lab_core
from load_stage import stage
identify_run = stage(3)
from examiner import evaluate_classification as identify_evaluate


class IndependentIdentificationTests(unittest.TestCase):
    def probes(self, successful_functions=(1, 2, 3, 4), success_addresses=(0, 1)):
        return [{'function': fc, 'address': addr,
                 'status': 'success' if fc in successful_functions and addr in success_addresses else 'exception',
                 'value': 0}
                for fc in identify.FUNCTIONS for addr in identify.ADDRESSES]

    def test_candidate_does_not_depend_on_ip_port_or_expected_count(self):
        rows = self.probes(success_addresses=identify.ADDRESSES)
        label = identify.categorize(rows, {'status': 'exception', 'exception_code': 1})
        self.assertEqual(label['candidate_type'], 'plc_candidate')
        self.assertEqual(label['confidence'], 'low')
        self.assertEqual(label['physical_purpose'], 'unknown')

    def test_sparse_surface_is_only_field_candidate(self):
        rows = self.probes(successful_functions=(4,), success_addresses=(0, 1))
        classification = identify.categorize(rows, {'status': 'success', 'objects': {}})
        self.assertEqual(classification['candidate_type'], 'field_endpoint_candidate')
        self.assertEqual(classification['confidence'], 'low')
        self.assertEqual(classification['peer_connections'], 'not_observable_from_own_queries')

    def test_unclear_surface_remains_unknown(self):
        rows = self.probes(successful_functions=(4,), success_addresses=identify.ADDRESSES[:18])
        self.assertEqual(identify.categorize(rows, {'status': 'exception'})['candidate_type'], 'unknown')

    def test_no_network_writes_or_truth_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            inventory = Path(tmp) / 'inventory.json'
            inventory.write_text(json.dumps({
                'schema_version': 1, 'mode': 'active_queries',
                'priors': {'subnet': '127.0.0.1/32', 'candidate_ports': [5020], 'unit': 1},
                'endpoints': [{'ip': '127.0.0.1', 'port': 5020, 'unit': 1}]}))
            calls = []
            def fake_read(ip, port, unit, function, address, timeout, transaction):
                calls.append((function, address))
                return {'status': 'success', 'value': 0}
            with patch.object(identify, 'read_value', side_effect=fake_read), \
                 patch.object(identify, 'device_id', return_value={'status': 'exception', 'exception_code': 1}), \
                 patch.object(identify, 'ADDRESSES', (0, 1)), \
                 patch.object(identify, 'time') as clock:
                clock.monotonic.return_value = 0
                clock.sleep.return_value = None
                out = identify.collect(inventory, rate=10)
            self.assertEqual(set(fc for fc, addr in calls), {1, 2, 3, 4})
            self.assertEqual(len(calls), 8)
            self.assertEqual(out['peer_links'], [])
            self.assertEqual(out['peer_link_status'], 'not_observable_from_own_queries')
            self.assertNotIn('truth', out)

    def test_runner_mounts_only_active_inventory_and_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / 'blackbox_research'
            run = root / 'results' / 'run1'
            (run / 'active').mkdir(parents=True)
            (root / 'results' / 'LATEST.txt').write_text(str(run))
            (run / 'active' / 'predictions.json').write_text('{"mode":"active_queries"}')
            with patch.object(identify_run, 'ROOT', root), \
                 patch.object(lab_core, 'ROOT', root), \
                 patch.object(identify_run, 'inspect_lab', return_value={'network': 'testnet'}), \
                 patch.object(identify_run, 'require_image'), \
                 patch.object(identify_run, 'command') as command, \
                 patch.object(identify_run, 'cleanup'):
                identify_run.run(root / 'lab', 'example-image', 10)
            args = command.call_args.args[0]
            mounts = [args[i + 1] for i, a in enumerate(args) if a == '--mount']
            self.assertEqual(len(mounts), 2)
            self.assertTrue(any('target=/inventory.json,readonly' in m for m in mounts))
            self.assertTrue(any('target=/out' in m for m in mounts))
            self.assertFalse(any('target=/private' in m or 'target=/lab' in m for m in mounts))
            self.assertNotIn('--privileged', args)
            self.assertNotIn('--cap-add', args)
            self.assertNotIn('capture.py', args)
            self.assertEqual(args[args.index('--network') + 1], 'testnet')

    def test_private_evaluator_does_not_reclassify_tool_output(self):
        truth = {'plc_nodes': [{'ip': '10.0.0.1'}],
                 'endpoints': [{'ip': '10.0.0.1', 'port': 15020},
                               {'ip': '10.0.0.2', 'port': 5020}]}
        observed = {'kind': 'external_read_surface_classification',
                    'endpoints': [
                        {'ip': '10.0.0.1', 'port': 15020, 'classification': {'candidate_type': 'plc_candidate'}},
                        {'ip': '10.0.0.2', 'port': 5020, 'classification': {'candidate_type': 'unknown'}}]}
        scored = identify_evaluate.evaluate(truth, observed)
        self.assertEqual(scored['correct_candidate_predictions'], 1)
        self.assertEqual(scored['candidate_predictions'], 1)
        self.assertEqual(scored['expected_endpoints'], 2)
        self.assertEqual(scored['accuracy_on_candidates'], 1)
        self.assertEqual(scored['accuracy_overall'], .5)
        self.assertEqual(observed['endpoints'][1]['classification']['candidate_type'], 'unknown')

    def test_report_escapes_untrusted_strings(self):
        data = {'summary': {'endpoints_examined': 1, 'plc_candidate': 0,
                            'field_endpoint_candidate': 0, 'unknown': 1},
                'endpoints': [{'ip': '<script>', 'port': 5020,
                    'classification': {'candidate_type': 'unknown', 'confidence': 'unknown',
                        'basis': '<script>', 'features': {'read_successes': 0,
                            'sample_count': 1, 'success_by_function': {'1': 0}}}}]}
        page = identify.render_html(data)
        self.assertIn('&lt;script&gt;', page)
        self.assertNotIn('<script>', page)


if __name__ == '__main__':
    unittest.main()
