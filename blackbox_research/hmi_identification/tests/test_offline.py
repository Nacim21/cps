"""Offline tests: no Docker or network needed."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from run_hmi import verify_saved_target, find_latest, inspect_cache, inventory_from_results, docker_state, run_observer, REQUIRED_SERVICES, TrialError
from observer_hmi import rank_roles, discover_web, global_one_to_one_context, role_changes
from examiner_verify import html_report, evaluate
from observer_util import endpoint_paths_from_page


class ReuseTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'blackbox_research'
        self.run = self.root / 'results' / 'run123'
        (self.run / 'private').mkdir(parents=True)
        (self.root / 'results' / 'LATEST.txt').write_text(str(self.run))
        self.target = {
            'lab_dir': '/example/dam-lab', 'project': 'dam', 'network': 'dam_modbus-lab',
            'subnet': '172.28.10.0/24', 'git_commit': 'abc',
            'containers': {
                service: {'id': 'id-' + service, 'image_id': 'im-' + service, 'started_at': 't1'}
                for service in REQUIRED_SERVICES
            }
        }
        (self.run / 'private' / 'runtime.json').write_text(json.dumps(self.target))
        (self.run / 'manifest.json').write_text(json.dumps({'run_id': 'run123',
                                                            'truth_frozen_before_discovery': True,
                                                            'physical_names_supplied_to_tool': False,
                                                            'source_supplied_to_tool': False,
                                                            'capture_access': 'None'}))
        self.predictions = {'mode': 'active_queries', 'endpoints': [
            {'ip': '172.28.10.10', 'port': 15020},
            {'ip': '172.28.10.11', 'port': 15020}]}
        self.identification = {'endpoints': [
            {'ip': '172.28.10.10', 'port': 15020,
             'classification': {'candidate_type': 'plc_candidate'}},
            {'ip': '172.28.10.11', 'port': 15020,
             'classification': {'candidate_type': 'plc_candidate'}}]}
        self.functional = {'endpoints': [{'ip': '172.28.10.10', 'port': 15020}]}
        self.put(1, '01_endpoint_discovery/predictions.json', self.predictions)
        self.put(3, '03_device_classification/identification.json', self.identification)
        self.put(4, '04_register_interfaces/functions.json', self.functional)

    def put(self, _, path, data):
        p = self.run / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(data))

    def test_valid_cache_and_no_repeated_stage(self):
        run, problems, completed = inspect_cache(self.root, self.target)
        self.assertEqual(run.resolve(), self.run.resolve())
        self.assertFalse(problems)
        self.assertEqual(completed, [1, 3, 4])
        inventory = inventory_from_results(run, self.target)
        self.assertEqual(len(inventory['endpoints']), 2)
        self.assertNotIn('spillway', json.dumps(inventory))
        self.assertEqual(set(inventory), {'origin', 'origin_run_id', 'endpoints', 'notes'})

    def test_restarted_target_invalidates_cache(self):
        curr = copy.deepcopy(self.target)
        curr['containers']['openplc']['started_at'] = 'later'
        run, problems, stages = inspect_cache(self.root, curr)
        self.assertIsNone(run)
        self.assertTrue(any('openplc started_at' in x for x in problems))

    def test_other_lab_invalidates(self):
        curr = copy.deepcopy(self.target)
        curr['git_commit'] = 'newbranch'
        run, problems, stages = inspect_cache(self.root, curr)
        self.assertIsNone(run)
        self.assertTrue(problems)

    def test_stopped_or_restarted_optional_attacker_does_not_invalidate(self):
        saved = copy.deepcopy(self.target)
        saved['containers']['attacker'] = {
            'id': 'older-attacker', 'image_id': 'attacker-img', 'started_at': 'yesterday'
        }
        self.assertEqual(verify_saved_target(saved, self.target), [])
        # The existing baseline can still be reused even if it recorded attacker.
        (self.run / 'private' / 'runtime.json').write_text(json.dumps(saved))
        result, problems, completed = inspect_cache(self.root, self.target)
        self.assertEqual(result.resolve(), self.run.resolve())
        self.assertFalse(problems)
        self.assertEqual(completed, [1, 3, 4])

    def test_required_service_missing_invalidates(self):
        curr = copy.deepcopy(self.target)
        del curr['containers']['hmi']
        self.assertTrue(any('required container/service set changed' in message
                            for message in verify_saved_target(self.target, curr)))

    def test_missing_dependency_requires_refresh(self):
        (self.run / '04_register_interfaces/functions.json').unlink()
        run, problems, completed = inspect_cache(self.root, self.target)
        self.assertEqual(completed, [1, 3])

    def test_missing_marker_new_lab(self):
        (self.root / 'results' / 'LATEST.txt').unlink()
        self.assertIsNone(find_latest(self.root))


class DockerStateTests(unittest.TestCase):
    def test_optional_attacker_can_be_stopped(self):
        lab = Path('/example/dam-lab')
        containers = []
        for name in sorted(REQUIRED_SERVICES | {'attacker'}):
            networks = {'dam_modbus-lab': {'IPAddress': '172.28.10.2'}}
            if name == 'hmi':
                networks = {'dam_hmi-access': {'IPAddress': '172.29.10.2'}}
            containers.append({
                'Id': 'id-' + name,
                'Image': 'img-' + name,
                'Config': {'Labels': {
                    'com.docker.compose.project': 'dam',
                    'com.docker.compose.service': name,
                }},
                'State': {'Running': name != 'attacker', 'StartedAt': 't'},
                'NetworkSettings': {'Networks': networks},
            })

        def fake_run(args, cwd=None, **kwargs):
            if args[:3] == ['docker', 'compose', 'config']:
                return json.dumps({'name': 'dam', 'services': {n: {} for n in REQUIRED_SERVICES | {'attacker'}}})
            if args[:4] == ['docker', 'compose', 'ps', '--all']:
                return ' '.join('id-' + n for n in REQUIRED_SERVICES | {'attacker'})
            if args[:2] == ['docker', 'inspect']:
                return json.dumps(containers)
            if args[:3] == ['docker', 'network', 'inspect']:
                return json.dumps([{'IPAM': {'Config': [{'Subnet': '172.28.10.0/24'}]}}])
            if args[:3] == ['git', 'rev-parse', 'HEAD']:
                return 'abc'
            raise AssertionError('Unexpected command: ' + repr(args))

        with patch('run_hmi.run_cmd', side_effect=fake_run):
            state = docker_state(lab)
        self.assertEqual(set(state['containers']), REQUIRED_SERVICES)
        self.assertEqual(state['subnet'], '172.28.10.0/24')


class ObserverTests(unittest.TestCase):
    def test_hmi_api_discovered_from_html_without_known_path(self):
        html = "<h2>Lab</h2><script>const z=await fetch('/api/state',{cache:'no-store'});</script>"
        self.assertEqual(endpoint_paths_from_page(html), ['/api/state'])

    def test_unique_read_values_produce_candidates(self):
        endpoints = [{'ip': '172.28.10.12', 'port': 15020},
                     {'ip': '172.28.10.11', 'port': 15020}]
        samples = []
        for _ in range(3):
            samples.append({'hmi': {'plcs': {
                'temperature': {'internal': {'water_temp_raw': 2400, 'alarm_threshold_raw': 3200}},
                'inlet': {'internal': {'inlet_desired': 100, 'inlet_flow_milli': 250}}
            }}, 'modbus': {
                '172.28.10.12:15020': {'FC4:R100': 2400, 'FC4:R101': 3200},
                '172.28.10.11:15020': {'FC4:R101': 100, 'FC4:R102': 250}
            }})
        ranks = rank_roles(samples, endpoints)
        found = {x['role']: x for x in ranks}
        self.assertEqual(found['temperature']['candidate_endpoint'], '172.28.10.12:15020')
        self.assertEqual(found['temperature']['status'], 'candidate_static')
        self.assertEqual(found['inlet']['candidate_endpoint'], '172.28.10.11:15020')

    def test_ambiguous_remains_unclaimed(self):
        endpoints = [{'ip': '172.28.10.10', 'port': 15020},
                     {'ip': '172.28.10.13', 'port': 15020}]
        samples = [{'hmi': {'plcs': {'spillway': {'internal': {'gate': 25}}}},
                    'modbus': {e['ip'] + ':15020': {'FC4:R100': 25} for e in endpoints}}
                   for _ in range(3)]
        result = rank_roles(samples, endpoints)[0]
        self.assertEqual(result['status'], 'ambiguous')


class DynamicAndGlobalTests(unittest.TestCase):
    def test_dynamic_observations_can_disambiguate_roles(self):
        endpoints = [{'ip': '172.28.10.10', 'port': 15020},
                     {'ip': '172.28.10.11', 'port': 15020}]
        samples = []
        for level, flow in [(6500, 250), (6700, 400), (6600, 300)]:
            samples.append({'hmi': {'plcs': {
                'spillway': {'internal': {'level_raw': level, 'gate': 25}},
                'inlet': {'internal': {'inlet_flow_milli': flow, 'gate': 25}}
            }}, 'modbus': {
                '172.28.10.10:15020': {'FC4:R100': level, 'FC4:R101': 25},
                '172.28.10.11:15020': {'FC4:R100': flow, 'FC4:R101': 25}
            }})
        ranked = {r['role']: r for r in rank_roles(samples, endpoints)}
        self.assertEqual(ranked['spillway']['candidate_endpoint'], '172.28.10.10:15020')
        self.assertEqual(ranked['inlet']['candidate_endpoint'], '172.28.10.11:15020')
        self.assertTrue(rank_roles(samples, endpoints)[0]['top_candidates'][0]['evidence'][0]['is_dynamic'])
        self.assertEqual(set(role_changes(samples)), {'spillway', 'inlet'})
        self.assertEqual(len(role_changes(samples)['spillway']), 1)

    def test_equal_scores_do_not_become_unconditional_claims(self):
        endpoints = [{'ip': '172.28.10.10', 'port': 15020},
                     {'ip': '172.28.10.11', 'port': 15020},
                     {'ip': '172.28.10.13', 'port': 15020}]
        ranked = [
            {'role': 'spillway', 'status': 'ambiguous', 'all_candidate_scores': {
                '172.28.10.10:15020': .175, '172.28.10.11:15020': .175,
                '172.28.10.13:15020': .175}},
            {'role': 'inlet', 'status': 'ambiguous', 'all_candidate_scores': {
                '172.28.10.10:15020': .0, '172.28.10.11:15020': .925,
                '172.28.10.13:15020': .925}},
            {'role': 'supervisor', 'status': 'ambiguous', 'all_candidate_scores': {
                '172.28.10.10:15020': .05, '172.28.10.11:15020': .3,
                '172.28.10.13:15020': .3}},
        ]
        context = global_one_to_one_context(ranked, endpoints)
        self.assertEqual(context['status'], 'conditional_analysis')
        self.assertGreaterEqual(context['near_optimal_assignment_count'], 2)
        self.assertIn('inlet', [x['role'] for x in context['unresolved_under_assumption']])
        self.assertIn('supervisor', [x['role'] for x in context['unresolved_under_assumption']])
        self.assertTrue(all(r['status'] == 'ambiguous' for r in ranked))


class ExaminerTests(unittest.TestCase):
    def test_html_escapes_input_and_scores(self):
        baseline = {'saved_run': 'run', 'total_discovered': 9,
                    'plc_candidates': 5, 'field_candidates': 4}
        enhanced = {'hmi': {'address': 'http://x', 'discovered_path': '/api/state',
                            'plc_roles': ['temp<hi>']}, 'rankings': [
            {'role': 'temperature', 'status': 'candidate_static',
             'candidate_endpoint': '172.28.10.12:15020', 'top_candidates': [
                {'evidence': [{'hmi_field': 'temp<hi>', 'scale': 1,
                               'modbus_registers': ['FC4:R100']}]}
             ]}
        ]}
        checked, metrics = evaluate(baseline, enhanced, {'temperature': '172.28.10.12'})
        self.assertEqual(metrics['correct_tentative_candidates'], 1)
        html = html_report(baseline, enhanced, checked, metrics)
        self.assertIn('Confirmed correct', html)
        self.assertIn('temp&lt;hi&gt;', html)
        self.assertNotIn('temp<hi>', html)


class ObserverPersistenceTests(unittest.TestCase):
    def test_saves_evidence_on_host_without_docker_cp(self):
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'observer_inventory.json').write_text('{"origin": "test"}')
            calls = []
            result = {'status': 'hmi_found', 'rankings': [], 'hmi': {'plc_roles': []}}

            def fake_run(args, **kwargs):
                calls.append(args)
                if args[:3] == ['docker', 'image', 'inspect']:
                    return 'sha256:fake'
                if args[:2] == ['docker', 'exec']:
                    (out / 'observer_output' / 'enhanced.json').write_text(json.dumps(result))
                return ''

            with patch('run_hmi.run_cmd', side_effect=fake_run), patch('run_hmi.subprocess.run') as rm:
                run_observer(out, Path('/unused'), {
                    'network': 'dam_modbus-lab', 'hmi_network': 'dam_hmi-access'
                }, 'cps-blackbox-tool:1')
            saved = json.loads((out / 'enhanced.json').read_text())
            self.assertEqual(saved, result)
            run = next(args for args in calls if args[:3] == ['docker', 'run', '-d'])
            self.assertNotIn('--rm', run)
            self.assertIn('type=bind,source={},target=/trial/output'.format(out / 'observer_output'), run)
            self.assertNotIn('docker cp', ' '.join(' '.join(map(str, x)) for x in calls))
            self.assertEqual(rm.call_count, 1)  # cleanup after evidence persisted

    def test_unwritten_evidence_is_reported_as_error_and_container_cleaned(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / 'observer_inventory.json').write_text('{}')
            def fake_run(args, **kwargs):
                return 'sha256:fake' if args[:3] == ['docker', 'image', 'inspect'] else ''
            with patch('run_hmi.run_cmd', side_effect=fake_run), patch('run_hmi.subprocess.run') as rm:
                with self.assertRaisesRegex(TrialError, 'did not save output'):
                    run_observer(out, Path('/unused'), {
                        'network': 'dam_modbus-lab', 'hmi_network': 'dam_hmi-access'
                    }, 'cps-blackbox-tool:1')
            self.assertEqual(rm.call_count, 1)


if __name__ == '__main__':
    unittest.main()
