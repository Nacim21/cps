"""Safety and regression tests for the examiner-only Experiment 4 comparison."""
import json
from pathlib import Path
import tempfile
import unittest

from examiner.evaluate_register_interfaces import evaluate, extract_source_map
from examiner.verified_findings import compare_interfaces
from core.lab import ROOT

SERVICES = {
    'device': ('services/device/modbus_server.py', 'DeviceContext',
               'di=ModbusSequentialDataBlock(0,[False]), hr=ModbusSequentialDataBlock(0,[20]), ir=ModbusSequentialDataBlock(0,[6000,20])',
               'fc in (2,3,4,6,16)', None),
    'inlet': ('services/inlet/server.py', 'InletContext',
              'hr=ModbusSequentialDataBlock(0,[30]), ir=ModbusSequentialDataBlock(0,[30,20])',
              'fc in (3,4,6,16)', None),
    'temperature-sensor': ('services/temperature/server.py', 'TemperatureContext',
                           'ir=ModbusSequentialDataBlock(0,model.registers())', 'fc == 4',
                           'services/temperature/model.py'),
    'downstream-sensor': ('services/downstream/server.py', 'FlowContext',
                          'ir=ModbusSequentialDataBlock(0,model.registers())', 'fc == 4',
                          'services/downstream/model.py'),
}


class RegisterReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.lab = Path(self.tmp.name) / 'lab'
        for service, (rel, class_name, blocks, validate, model) in SERVICES.items():
            p = self.lab / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f'''class {class_name}(ModbusSlaveContext):
    def __init__(self, model=None):
        super().__init__({blocks}, zero_mode=True)
    def validate(self, fc, address, count=1):
        return {validate} and super().validate(fc,address,count)
''')
            if model:
                m = self.lab / model
                m.parent.mkdir(parents=True, exist_ok=True)
                vals = [11, 22] if service == 'temperature-sensor' else [11, 22, 33, 44, 55]
                m.write_text('class Model:\n    def registers(self):\n        return '+repr(vals)+'\n')
        (ROOT / 'results').mkdir(exist_ok=True)
        self.result_temp = tempfile.TemporaryDirectory(dir=ROOT / 'results')
        self.addCleanup(self.result_temp.cleanup)
        self.run = Path(self.result_temp.name)
        (self.run / 'private').mkdir()
        truth = {'endpoints': [], 'plc_nodes': []}
        ident = {'kind': 'external_read_surface_classification', 'prior_knowledge': {'unit': 1}, 'endpoints': []}
        funcs = {'kind': 'independent_external_functional_surface', 'prior_knowledge': {'unit': 1}, 'endpoints': []}
        self.truth, self.ident, self.funcs = truth, ident, funcs
        for i, service in enumerate(SERVICES):
            ip = '10.20.0.' + str(20+i)
            self.truth['endpoints'].append({'ip':ip, 'port':5020, 'service':service})
            ref,_ = extract_source_map(self.lab, service)
            probes = [{'function':fc,'address':addr,
                       'status':'success' if addr in ref[fc] else 'exception'}
                      for fc in (1,2,3,4) for addr in range(8)]
            self.ident['endpoints'].append({'ip':ip, 'port':5020, 'read_probes':probes})
            self.funcs['endpoints'].append({'ip':ip,'port':5020,'extra_read_probes':[],
                                            'functional_interface':{'observable_interface':'unknown'}})
        self.truth['endpoints'].append({'ip':'10.20.0.10','port':15020,'service':'openplc'})
        self.truth['plc_nodes'].append({'ip':'10.20.0.10','service':'openplc'})
        self.write_files()

    def write_files(self):
        for rel, data in [('private/ground_truth.json',self.truth),
                          ('03_device_classification/identification.json',self.ident),
                          ('04_register_interfaces/functions.json',self.funcs)]:
            p=self.run / rel
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(json.dumps(data))

    def test_source_reference_is_derived_from_context_definitions(self):
        expected={'device':{2:[0],3:[0],4:[0,1]},
                  'inlet':{3:[0],4:[0,1]},
                  'temperature-sensor':{4:[0,1]},
                  'downstream-sensor':{4:[0,1,2,3,4]}}
        for name, chosen in expected.items():
            surface, hashes = extract_source_map(self.lab,name)
            for fc, addrs in chosen.items():
                self.assertEqual(surface[fc],addrs)
            self.assertEqual(len(hashes), 2 if name in ('temperature-sensor','downstream-sensor') else 1)

    def test_correct_observations_score_all_four_field_devices_only(self):
        result=evaluate(self.run,self.lab,check_runtime=False)
        self.assertEqual(result['summary']['expected_readable_registers'],14)
        self.assertEqual(result['summary']['correctly_discovered_registers'],14)
        self.assertEqual(result['summary']['read_probe_comparisons'],4*32)
        self.assertEqual(result['summary']['read_probe_correct'],4*32)
        self.assertEqual(len(result['plc_endpoints_not_register_scored']),1)
        self.assertEqual(result['reference_mode'],'source_only_runtime_not_checked')

    def test_false_and_missed_probes_are_counted(self):
        p=self.ident['endpoints'][0]['read_probes']
        next(x for x in p if (x['function'],x['address'])==(2,0))['status']='exception'
        next(x for x in p if (x['function'],x['address'])==(1,0))['status']='success'
        self.write_files()
        result=evaluate(self.run,self.lab,check_runtime=False)
        c=result['summary']
        self.assertEqual(c['missed_readable_registers'],1)
        self.assertEqual(c['wrongly_reported_readable_registers'],1)
        self.assertEqual(c['read_probe_correct'],4*32-2)

    def test_transport_error_is_unscored_and_missing_not_wrong(self):
        p=self.ident['endpoints'][1]['read_probes']
        next(x for x in p if (x['function'],x['address'])==(4,1))['status']='error'
        self.write_files()
        counts=evaluate(self.run,self.lab,check_runtime=False)['summary']
        self.assertEqual(counts['unscored_transport_errors'],1)
        self.assertEqual(counts['read_probe_comparisons'],4*32-1)
        self.assertEqual(counts['missed_readable_registers'],1)

    def test_incorrect_or_changed_source_fails_closed(self):
        path = self.lab / SERVICES['device'][0]
        path.write_text(path.read_text().replace('zero_mode=True', 'zero_mode=False'))
        with self.assertRaises(ValueError):
            evaluate(self.run,self.lab,check_runtime=False)

    def test_verified_report_requires_frozen_file_hashes(self):
        from examiner.evaluate_register_interfaces import sha
        evaluation=evaluate(self.run,self.lab,check_runtime=False)
        (self.run/'private/register_interface_evaluation.json').write_text(json.dumps(evaluation))
        path=self.run/'04_register_interfaces/functions.json'
        result=compare_interfaces(self.truth,self.funcs,self.run,path)
        self.assertIn('14/14',result['comparison'])
        self.assertIn('not checked',result['comparison'])
        # A modified observer result must invalidate an older examiner score.
        self.funcs['endpoints'][0]['extra_read_probes'].append(
            {'function':4,'address':31,'status':'exception'})
        self.write_files()
        result=compare_interfaces(self.truth,self.funcs,self.run,path)
        self.assertIn('not independently verified',result['comparison'])

    def test_examiner_modules_are_not_in_observer_docker_image(self):
        dockerfile=(ROOT/'tool/Dockerfile').read_text()
        copies = [line for line in dockerfile.splitlines() if line.strip().upper().startswith('COPY ')]
        self.assertTrue(copies)
        self.assertTrue(all('examiner/' not in line and 'ground_truth.json' not in line for line in copies))


if __name__=='__main__':
    unittest.main()
