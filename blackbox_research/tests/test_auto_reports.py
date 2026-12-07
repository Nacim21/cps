"""Offline verification: each successful experiment refreshes readable findings."""
from contextlib import redirect_stderr
from io import StringIO
import json
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest
import sys
from load_stage import stage
from core import lab
from reporting.auto_update import refresh_report


class AutoReportTests(unittest.TestCase):
    def test_partial_report_after_first_scan(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'results'/'new-run'
            scan=root/'01_endpoint_discovery'
            scan.mkdir(parents=True)
            (scan/'predictions.json').write_text(json.dumps({
                'mode':'active_queries',
                'endpoints':[{'ip':'172.28.10.10','port':15020,'unit':1}],
                'quality':{'requests_attempted':15},
                'priors':{'subnet':'172.28.10.0/24','candidate_ports':[15020]}
            }))
            with patch.object(lab,'latest_run',return_value=root):
                result=refresh_report()
            self.assertIsNotNone(result)
            html,_=result
            page=html.read_text()
            self.assertIn('1/5',page)
            self.assertIn('Not run yet',page)
            self.assertIn('172.28.10.10',page)

    def test_all_five_entrypoints_auto_refresh(self):
        for i in range(1,6):
            with self.subTest(experiment=i):
                module=stage(i)
                runner_name='run_endpoint_discovery' if i==1 else 'run'
                with patch.object(module,runner_name), \
                     patch.object(module,'refresh_report') as refresh, \
                     patch.object(sys,'argv',['test']):
                    module.main()
                    refresh.assert_called_once_with()

    def test_failed_experiment_does_not_report_completed(self):
        module=stage(3)
        with patch.object(module,'run',side_effect=lab.LabError('Lab not started')), \
             patch.object(module,'refresh_report') as refresh, \
             patch.object(sys,'argv',['test']), \
             redirect_stderr(StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                module.main()
            self.assertEqual(ctx.exception.code,1)
            refresh.assert_not_called()

    def test_report_failure_cannot_mask_successful_experiment(self):
        with patch.object(lab,'latest_run',side_effect=lab.LabError('missing results')), \
             redirect_stderr(StringIO()) as stderr:
            result=refresh_report()
        self.assertIsNone(result)
        self.assertIn('Report update warning',stderr.getvalue())
        self.assertIn('python3 report.py',stderr.getvalue())

    def test_private_examiner_evidence_never_in_summary(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'results'/'new-run'
            (root/'01_endpoint_discovery').mkdir(parents=True)
            (root/'private').mkdir()
            (root/'01_endpoint_discovery'/'predictions.json').write_text(
                '{"endpoints":[],"mode":"active_queries"}')
            (root/'private'/'examiner_schedule.json').write_text('SENSITIVE_SECRET_DO_NOT_SHARE')
            with patch.object(lab,'latest_run',return_value=root):
                html,markdown=refresh_report()
            self.assertNotIn('SENSITIVE_SECRET_DO_NOT_SHARE',html.read_text())
            self.assertNotIn('SENSITIVE_SECRET_DO_NOT_SHARE',markdown.read_text())

if __name__ == '__main__':
    unittest.main()
