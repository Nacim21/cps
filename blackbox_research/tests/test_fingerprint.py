"""Offline socket-level verification of read-only device fingerprinting."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tool'))
from fingerprint import classify, collect, device_id, read_inventory, render_html
from test_scan_live import modbus_fixture, response
from core import lab as lab_core
from load_stage import stage
fingerprint_run = stage(2)


class FingerprintTests(unittest.TestCase):
    def inventory(self, folder, port):
        path = Path(folder) / 'inventory.json'
        path.write_text(json.dumps({'schema_version': 1, 'mode': 'active_queries',
            'priors': {'subnet': '127.0.0.1/32', 'candidate_ports': [port], 'unit': 1},
            'endpoints': [{'ip': '127.0.0.1', 'port': port, 'unit': 1}]}))
        return path

    def test_explicit_id_and_read_only_calls(self):
        def reply(tid, unit, pdu):
            if pdu[0] == 43:
                self.assertEqual(pdu, bytes([43, 14, 1, 0]))
                product = b'Simulated PLC'
                payload = bytes([43, 14, 1, 1, 0, 0, 1, 1, len(product)]) + product
            elif pdu[0] in (1, 2):
                payload = bytes([pdu[0] | 0x80, 1])
            elif pdu[0] in (3, 4):
                self.assertEqual(pdu[-2:], b'\x00\x01')
                payload = bytes([pdu[0], 2, 0, 75])
            else:
                self.fail('Unexpected function ' + str(pdu[0]))
            return response(tid, unit, payload)
        with tempfile.TemporaryDirectory() as temp, modbus_fixture(reply) as (port, requests):
            result = collect(self.inventory(temp, port), rate=12, timeout=0.2)
        record = result['endpoints'][0]
        self.assertEqual(record['classification']['type'], 'self_reported_plc')
        self.assertEqual(record['classification']['physical_purpose'], 'unknown')
        self.assertEqual(record['readable_count'], 12)
        self.assertEqual(len(requests), 25)
        self.assertTrue(set(x['pdu'][0] for x in requests) <= {1, 2, 3, 4, 43})
        self.assertEqual(result['peer_links'], [])
        self.assertEqual(result['summary']['self_reported_plcs'], 1)

    def test_missing_id_is_not_guessed_from_port_or_read_values(self):
        ident = {'status': 'exception', 'exception_code': 1}
        self.assertEqual(classify(ident)['type'], 'unknown')
        ident = {'status': 'success', 'objects': {'0': 'Generic Vendor', '1': 'Box A'}}
        self.assertEqual(classify(ident)['type'], 'unknown')
        self.assertEqual(classify(ident)['physical_purpose'], 'unknown')

    def test_rejects_inventory_outside_declared_scope(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'scan.json'
            path.write_text(json.dumps({'schema_version': 1, 'mode': 'active_queries',
                'priors': {'subnet': '10.1.1.0/24', 'candidate_ports': [5020], 'unit': 1},
                'endpoints': [{'ip': '8.8.8.8', 'port': 5020, 'unit': 1}]}))
            with self.assertRaisesRegex(ValueError, 'outside'):
                read_inventory(path)

    def test_html_escapes_device_identification_strings(self):
        data = {'summary': {'endpoints_examined': 1, 'self_reported_plcs': 0, 'unknown_types': 1},
            'endpoints': [{'ip': '10.1.1.10', 'port': 5020, 'classification': {'type': 'unknown'},
                'device_identification': {'status': 'success', 'objects': {'0': '<script>alert(1)</script>'}},
                'readable_count': 0, 'readable_examples': []}]}
        page = render_html(data)
        self.assertNotIn('<script>', page)
        self.assertIn('&lt;script&gt;', page)

    def test_runner_mounts_only_scanner_inventory_and_output(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp) / 'blackbox_research'
            run_dir = root / 'results' / 'run001'
            active = run_dir / 'active'
            active.mkdir(parents=True)
            (root / 'results' / 'LATEST.txt').write_text(str(run_dir))
            (active / 'predictions.json').write_text('{"mode": "active_queries"}')
            (run_dir / 'private').mkdir()
            (run_dir / 'private' / 'ground_truth.json').write_text('{"SECRET": 1}')
            setup = {'network': 'my_lab_network'}
            with patch.object(fingerprint_run, 'ROOT', root), \
                 patch.object(lab_core, 'ROOT', root), \
                 patch.object(fingerprint_run, 'inspect_lab', return_value=setup), \
                 patch.object(fingerprint_run, 'require_image'), \
                 patch.object(fingerprint_run, 'command') as command, \
                 patch.object(fingerprint_run, 'cleanup'):
                fingerprint_run.run(root / 'lab', 'test-image')
            args = command.call_args.args[0]
            mounts = [args[i + 1] for i, arg in enumerate(args) if arg == '--mount']
            self.assertEqual(len(mounts), 2)
            self.assertTrue(any('target=/inventory.json,readonly' in mount for mount in mounts))
            self.assertTrue(any('target=/out' in mount for mount in mounts))
            self.assertEqual(set(mounts), {
                f'type=bind,source={(active / "predictions.json").resolve()},target=/inventory.json,readonly',
                f'type=bind,source={(run_dir / "02_protocol_fingerprint").resolve()},target=/out',
            })
            self.assertNotIn('--privileged', args)
            self.assertNotIn('--cap-add', args)
            self.assertNotIn('capture.py', args)
            self.assertEqual(args[args.index('--network') + 1], 'my_lab_network')


if __name__ == '__main__':
    unittest.main()
