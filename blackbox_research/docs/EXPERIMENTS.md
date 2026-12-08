# What each of the five experiment files does

`experiments/01_endpoint_discovery.py`
- Own read-only Modbus queries on a declared, approved subnet/port set.
- Output: `results/<run>/01_endpoint_discovery/predictions.json`, `report.html`.
- Cannot infer identities or direct device-to-device connections.

`experiments/02_protocol_fingerprint.py`
- Reads device-identification replies (when supported) and sample registers.
- Output: `02_protocol_fingerprint/fingerprints.json` and `.html`.
- This tested the hypothesis that identity strings might reveal device types.
- Result in this lab: no useful identities; all nine were `unknown`.
- **Optional** in future runs because stage 03 can work from stage 01 directly.

`experiments/03_device_classification.py`
- Broad but read-only, bounded Modbus register probes to classify interface types.
- Output: `03_device_classification/identification.json` and `.html`.
- Examiner score: run `python3 examiner/evaluate_classification.py` separately.
- The five broad interfaces were labeled `plc_candidate` with LOW confidence;
  the four sparse interfaces were labeled `field_endpoint_candidate`.
- Accurate in this simulated lab, not hardware-certified.

`experiments/04_register_interfaces.py`
- Samples addresses and changes over repeated short observations.
- Output: `04_register_interfaces/functions.json` and `.html`.
- Distinguishes broad multi-class, holding+input, and input-only surfaces.
- Does not assign physical meanings such as spillway/inlet/temperature.

`experiments/05_functional_relationships.py`
- Reuses stage 01/04 evidence and observes read-only registers repeatedly.
- Applies a frequency filter against timer-like or noisy channels.
- Output: `05_functional_relationships/<trial>/repeat_relationships.json`,
  `snapshots.jsonl`, `repeat_relationships.html`.
- Examiner: `python3 examiner/relationship_test.py reset`, then `run`, then `evaluate`.
- The private examiner changes ONLY simulated process conditions and stores
  the intervention schedule separately, never in the observer container.
- Co-change is only a candidate functional association, NOT a proven network
  connection, physical control relation, or causal direction.

## Why some files still exist under `tool/`

You wanted one **main Python file per experiment**. That is exactly how
`experiments/` is organized. Because your method requires a separate isolated
Docker observer and an examiner, a single Python file **for the entire test**
would risk copying examiner code or secrets into the observer. The modules
under `tool/` are shared implementation (socket I/O, validation, register
reads, analysis); they are not duplicate experiments or duplicate results.

`manage.py` handles only setup; it is not a sixth experiment.
