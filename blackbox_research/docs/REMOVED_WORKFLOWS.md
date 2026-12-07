# Archived/omitted experiments (source cleanup)

The five active experiments are the five files under `experiments/`.

Omitted from the **active code** on purpose:
- `relationship_run.py` and `relationship_evaluate.py`: preliminary, single intervention pilot. The later repeated-conditions experiment is the primary relationship method. Old pilot **results** remain in `results/<old-run>/relationships/`.
- `tool/capture.py`, `tool/analyze.py`, the obsolete pilot-only `tool/relationships.py` command and the privileged packet-tap `run_lab.py --mode both`: those workflows depended on supplied internal traffic and are outside the external-only research goal. Old recorded results (if any) are left untouched.
- `tests/test_capture.py`, `tests/test_analyze.py` and legacy pilot-launcher tests: tests for removed non-primary functionality.
- Standalone launcher/evaluator duplicates: `fingerprint_run.py`, `identify_run.py`, `functional_run.py`, `relationship_repeat_run.py`, `identify_evaluate.py`, `relationship_repeat_evaluate.py`, `examiner_repeat.py`, `examiner_conditions.py`, `relationship_repeat_evaluate.py`. Their working behavior was moved under `experiments/` or `examiner/`.
- macOS ZIP metadata, Finder metadata and Python caches.

**Do not confuse a deleted launcher with a deleted finding.** The project copies all prior experiment evidence in `results/`. Keep your original user-provided ZIP as a second backup before overwriting any local folders.

The internal repeated-test collector was streamlined and renamed to `tool/read_collector.py`; the old pilot HTML renderer and unused pilot correlation routine were removed. Repeated analysis remains in `tool/repeat_relationships.py`. The stage-05 examiner actions and evaluation were combined into `examiner/relationship_test.py`.
