# Experiment 4 — Independent findings versus the simulator's register definitions

This is a **postscan examiner test**. It does not change any of the five black-box
experiments, send Modbus writes, or reveal the examiner's reference to the observer.

## Run it on your Mac

From `~/cps-blackbox-research/blackbox_research` after completing Experiments 1–4:

```bash
python3 examiner/evaluate_register_interfaces.py --lab ../testbed/dam-lab
python3 examiner/verified_findings.py
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/research_findings_verified.html"
```

For an older run, supply `--run results/<run-id>` to **both** examiner commands.
You do **not** need to repeat any black-box scans. By default the examiner
verifies that the local Docker Compose configuration and running containers
correspond to the frozen run reference. If this check fails, first make sure
you are using the correct testbed checkout; **do not ignore a mismatch**.

## What it checks

It obtains an examiner-only reference by statically reading the actual Modbus
contexts and model register lists for these four local simulation services:

- Reservoir device: Function Code (FC) 2 at address 0, FC3 at address 0, FC4 at addresses 0–1
- Inlet: FC3 at address 0, FC4 at addresses 0–1
- Temperature sensor: FC4 at addresses 0–1
- Downstream sensor: FC4 at addresses 0–4

These are **source-derived results for the supplied five-PLC simulation**, not
hard-coded guesses made by the observer. If the source shape changes in an
unrecognized way, the scorer stops rather than guessing.

The examiner then checks the saved read/exception results from Experiment 3
(80 probes per endpoint) and Experiment 4 (40 additional probes per endpoint).
For the four field services, it reports:

- Readable locations found / known from source, including anything missed
- Claimed-readable locations not supported by the source
- How many individual probe success/exception outcomes matched the source
- Transport failures excluded from the probe accuracy calculation
- Register-level precision and recall **for these four services only**

## Important limitations

The five native OpenPLC servers' **complete** Modbus memory maps are **not**
scored. Their broad read access is recorded as observed, not assumed correct
for every possible address. Actual changing register **values**, the precise
physical functions of the PLCs, and direct PLC-to-device communication links
are not scored here. No source comparison can prove which code is actually in
an image that was built earlier; the runtime check verifies the lab service
layout, not a source-to-image byte-for-byte identity.

The independent HTML/Markdown report stays unchanged:

- Independent: `research_findings.html`
- Examiner-reviewed: `research_findings_verified.html`
- Private detail: `results/<run-id>/private/register_interface_evaluation.json`

Never mount `results/private/`, `examiner/`, or simulator source files into the
black-box observer container; do not publish examiner-private files as part of
the independent tool.

### Offline-only examiner check

For reviewing saved evidence on a machine without Docker, you may use
`--source-only`. This is **less reliable**: it compares against the current
source folder, but does not check the running simulator or its configuration.
The generated report explicitly identifies that limitation. Do not use it as a
substitute for the normal runtime-checked evaluation when Docker is available.
