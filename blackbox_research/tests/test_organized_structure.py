"""Confirm five experiments, legacy-data access, and host/container separation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core import lab
from load_stage import stage


class OrganizedStructureTests(unittest.TestCase):
    def test_five_experiment_entry_points(self):
        names=sorted(p.name for p in (lab.ROOT/'experiments').glob('[0-9][0-9]_*.py'))
        self.assertEqual(len(names),5)
        self.assertEqual([n[:2] for n in names],['01','02','03','04','05'])

    def test_privileged_tooling_removed_from_observer_image(self):
        tool=lab.ROOT/'tool'
        self.assertFalse((tool/'capture.py').exists())
        self.assertFalse((tool/'analyze.py').exists())
        self.assertFalse((tool/'relationships.py').exists())
        self.assertTrue((tool/'read_collector.py').exists())
        dockerfile=(tool/'Dockerfile').read_text()
        self.assertIn('COPY *.py /tool/',dockerfile)
        self.assertNotIn('COPY ../examiner',dockerfile)

    def test_legacy_and_new_stage_files_are_accepted(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            for stage_id, dirname, fname in [(1,'active','predictions.json'),
                                             (3,'identification','identification.json'),
                                             (4,'functional','functions.json')]:
                p=root/dirname/fname
                p.parent.mkdir(exist_ok=True)
                p.write_text('{}')
                self.assertEqual(lab.previous_file(root,stage_id,fname),p)
                p.unlink()
                fresh=root/lab.STAGE_FOLDERS[stage_id][0]/fname
                fresh.parent.mkdir(exist_ok=True)
                fresh.write_text('{}')
                self.assertEqual(lab.previous_file(root,stage_id,fname),fresh)

    def test_new_version_uses_no_privileged_tap_mode(self):
        stage01=stage(1)
        self.assertFalse(hasattr(lab,'CaptureGroup'))
        self.assertFalse(hasattr(lab,'run_analysis'))
        self.assertTrue(callable(stage01.main))

    def test_old_absolute_result_marker_can_be_relocated_safely(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            out=root/'results'/'old-run'
            out.mkdir(parents=True)
            (root/'results'/'LATEST.txt').write_text('/Users/someone/old/results/old-run\n')
            with patch.object(lab,'ROOT',root):
                self.assertEqual(lab.latest_run(),out.resolve())

    def test_no_experiment_launches_legacy_pilot(self):
        stage05=stage(5)
        self.assertIn('repeat_relationships.py',stage05.run.__code__.co_consts)
        self.assertFalse((lab.ROOT/'experiments'/'relationship_run.py').exists())
