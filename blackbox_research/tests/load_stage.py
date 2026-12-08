"""Import numbered experiment scripts for offline tests."""
from pathlib import Path
import importlib.util
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def stage(number):
    source=next((ROOT/'experiments').glob('{0:02d}_*.py'.format(number)))
    name='blackbox_stage_{}'.format(number)
    spec=importlib.util.spec_from_file_location(name, source)
    module=importlib.util.module_from_spec(spec)
    sys.modules[name]=module
    spec.loader.exec_module(module)
    return module
