"""The one-command reviewer must stay host-only and preserve observer results."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from examiner import build_verified_report as reviewer


class IntegratedReviewerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name) / 'results' / 'trial-1'
        self.run.mkdir(parents=True)
        self.lab = Path(self.temp.name) / 'testbed'
        self.lab.mkdir()
        self.readonly_result = self.run / 'research_findings.html'
        self.readonly_result.write_text('independent report unchanged')
        self.score = {
            'kind': 'private_postscan_register_interface_evaluation',
            'summary': {
                'correctly_discovered_registers': 14,
                'expected_readable_registers': 14,
                'read_probe_correct': 480,
                'read_probe_comparisons': 480,
                'missed_readable_registers': 0,
                'wrongly_reported_readable_registers': 0,
            },
            'reference_mode': 'source_only_runtime_not_checked',
        }

    def test_host_only_build_creates_private_score_and_separate_report(self):
        entries = {i: (Path('fixture.json'), {'dummy': i}) for i in range(1, 6)}
        fake_comparisons = {i: {'verdict': 'fixture'} for i in range(1, 6)}
        reviewed = self.run / 'research_findings_verified.html'
        md = self.run / 'research_findings_verified.md'
        with (patch.object(reviewer, 'run_folder', return_value=self.run),
              patch.object(reviewer, 'score_registers', return_value=self.score) as score,
              patch.object(reviewer, 'read_evidence', return_value=entries),
              patch.object(reviewer, 'make_comparisons', return_value=fake_comparisons) as compare,
              patch.object(reviewer, 'generate', return_value=(reviewed, md)) as generate):
            output, html, markdown, data, comparisons = reviewer.build(
                self.lab, source_only=True)
        self.assertEqual(json.loads(output.read_text()), self.score)
        self.assertEqual(output.parent, self.run / 'private')
        self.assertEqual(html, reviewed)
        self.assertEqual(markdown, md)
        self.assertEqual(self.readonly_result.read_text(), 'independent report unchanged')
        score.assert_called_once_with(self.run, self.lab, check_runtime=False)
        compare.assert_called_once()
        generate.assert_called_once_with(self.run, comparisons=fake_comparisons)

    def test_failed_score_does_not_create_a_fake_verified_report(self):
        with (patch.object(reviewer, 'run_folder', return_value=self.run),
              patch.object(reviewer, 'score_registers', side_effect=ValueError('changed lab')),
              patch.object(reviewer, 'generate') as generate):
            with self.assertRaisesRegex(ValueError, 'changed lab'):
                reviewer.build(self.lab)
        self.assertFalse((self.run / 'private' / 'register_interface_evaluation.json').exists())
        generate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
