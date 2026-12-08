"""Offline tests for the refactored active-only host runner and observer isolation."""
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch
from core import lab
from examiner import relationship_test


class SafePipelineTests(unittest.TestCase):
    def test_observer_mounts_no_privileged_capture_or_truth(self):
        args=lab.base_run('test', 'id', 'image', 'isolated-bridge', ['type=bind,source=/tmp/output,target=/out'])
        self.assertIn('--cap-drop',args)
        self.assertIn('ALL',args)
        self.assertIn('--read-only',args)
        self.assertIn('no-new-privileges:true', args)
        self.assertIn('isolated-bridge',args)
        self.assertNotIn('--privileged',args)
        self.assertNotIn('--cap-add',args)
        self.assertFalse(any('docker.sock' in str(x) for x in args))
        self.assertEqual(args.count('--mount'),1)

    def test_stage_one_run_does_not_mount_private_examiner_data(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'blackbox_research'
            root.mkdir()
            (root/'results').mkdir()
            setup={'truth':{'schema_version':1},'subnet':'172.28.10.0/24',
                   'ports':'5020,15020','metadata':{},'network':'isolated',}
            commands=[]
            def fake_command(args,**kwargs):
                commands.append(args)
                # Simulate Docker observer writing the standard inventory.
                if 'scan.py' in args:
                    outdir=next((root/'results').glob('*/01_endpoint_discovery'))
                    (outdir/'predictions.json').write_text(json.dumps({'mode':'active_queries','endpoints':[]}))
            with patch.object(lab,'ROOT',root), \
                 patch.object(lab,'inspect_lab',return_value=setup), \
                 patch.object(lab,'require_image'), \
                 patch.object(lab,'command',side_effect=fake_command), \
                 patch.object(lab,'cleanup'), \
                 patch.object(lab,'score',return_value={'endpoints':{'correct':0,'expected':9}}), \
                 patch.object(lab,'render_report',return_value='no data'):
                output=lab.run_endpoint_discovery(root/'lab','image')
            self.assertTrue((output/'01_endpoint_discovery'/'predictions.json').is_file())
            self.assertTrue((output/'private'/'ground_truth.json').is_file())
            mounts=[args[i+1] for args in commands for i,v in enumerate(args[:-1]) if v=='--mount']
            self.assertEqual(len(mounts),1)
            self.assertIn('target=/out',mounts[0])
            self.assertEqual(
                mounts[0],
                f'type=bind,source={(output / "01_endpoint_discovery").resolve()},target=/out'
            )
            self.assertFalse(any('truth' in arg for arg in mounts))

    def test_examiner_only_allows_simulated_services(self):
        with self.assertRaises(ValueError):
            relationship_test.recreate(Path('/tmp/lab'), 'openplc',{})
        with self.assertRaises(ValueError):
            relationship_test.recreate(Path('/tmp/lab'), 'device',{'INJECT_CODE':'x'})

    def test_relationship_evaluation_has_no_direct_link_claim(self):
        row=relationship_test.evaluate({'candidates':[]}, {'events':[]}, [])
        self.assertEqual(row['tested_candidates'],0)
        self.assertIn('NOT confirmation',row['note'])


if __name__=='__main__':
    unittest.main()
