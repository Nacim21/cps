# Black-box ICS research - organized experimental edition

This is a **reorganization of your uploaded blackbox_research.zip**, not a new
research methodology. It retains the read-only Docker observer, the original
experiment results, examiner isolation and the core classification/relationship
algorithms. No machine-learning, prediction, fuzzing or Modbus writes were added.

## The five named experiments

| Stage | One user-facing Python file | Question | Result in your original lab |
|---|---|---|---|
| 01 | `experiments/01_endpoint_discovery.py` | Which Modbus endpoints can the tool reach? | 9 of 9 |
| 02 | `experiments/02_protocol_fingerprint.py` | Do endpoints advertise device identities? | 9 unknown identities; useful negative finding |
| 03 | `experiments/03_device_classification.py` | Which endpoints resemble PLCs vs field devices? | 5 PLC and 4 field-device candidates |
| 04 | `experiments/04_register_interfaces.py` | What readable register interfaces exist? | 5 broad, 2 holding+input, 2 input-only |
| 05 | `experiments/05_functional_relationships.py` | Which endpoints repeatedly change together? | 18 register pairs across 3 endpoint pairs |

**Only one file per stage needs to be launched by the user.** The `tool/` files
are the internal Docker observer implementation, not extra experiments.
The `examiner/` files are separate host-only simulation controls and scoring;
they must never be put in the observer image.

Stage 02 is optional after initial investigation: it did not identify actual
device models or physical purposes. Stage 05 replaces the unsuccessful initial
single-run relationship pilot. The earlier pilot outputs are preserved inside
`results/`, not part of the active execution pipeline.

## Directory map

```text
blackbox_research/
  README.md                        Start here
  manage.py                        Docker setup: build, doctor
  experiments/
    01_endpoint_discovery.py       Experiment 01: independent inventory
    02_protocol_fingerprint.py     Experiment 02: device IDs (optional)
    03_device_classification.py    Experiment 03: likely PLC vs field
    04_register_interfaces.py      Experiment 04: readable register surface
    05_functional_relationships.py Experiment 05: repeated co-change
  core/
    lab.py                         Shared Docker host runner; NOT in tool image
  tool/                            Internal observer code (read-only)
    Dockerfile
    common.py
    scan.py
    fingerprint.py
    identify.py
    functional.py
    read_collector.py
    repeat_relationships.py
  examiner/                        HOST ONLY; not available to observer
    truth.py                       Lab reference for postscan scoring
    evaluate_classification.py     Examiner for experiment 03
    relationship_test.py           Reset, vary, score experiment 05
  tests/                           Offline test suite
  docs/
    EXPERIMENTS.md                 Individual steps and how to read results
    RESULTS_INDEX.md               Archived evidence and findings
    REMOVED_WORKFLOWS.md           What was intentionally removed
  results/                         YOUR ORIGINAL EXPERIMENTS, kept intact
```

## Install on your Mac WITHOUT losing old work

From your project root, back up the old folder and extract this package:

```bash
cd ~/cps-blackbox-research
mv blackbox_research blackbox_research_backup
unzip -q ~/Downloads/blackbox_research_organized.zip -d .
cd blackbox_research
python3 -m unittest discover -s tests -q
python3 manage.py build
```

Do NOT run the `mv` command if a folder named `blackbox_research_backup`
already exists; choose another backup name first. The ZIP includes your
existing results, but the original backup is recommended before changing
anything. Your `testbed/dam-lab/` folder is not in this ZIP and is not modified.

The cleaned folder is a **replacement**, not an add-on: merely unzipping over
an old folder would leave the now-obsolete Python files in place.

## Run each experiment (from inside blackbox_research)

First ensure the team's simulation is running in Docker Desktop:

```bash
cd ../testbed/dam-lab
# Only if you need to start/rebuild the simulated lab:
docker compose up -d --build
cd ../../blackbox_research
python3 manage.py doctor --lab ../testbed/dam-lab
```

Then run in numerical order:

```bash
python3 experiments/01_endpoint_discovery.py
python3 experiments/02_protocol_fingerprint.py        # optional negative-identity test
python3 experiments/03_device_classification.py
python3 examiner/evaluate_classification.py          # HOST ONLY, after 03
python3 experiments/04_register_interfaces.py
```

For experiment 05, open two Terminal windows. First reset the SIMULATED
conditions using the host-only examiner:

```bash
python3 examiner/relationship_test.py reset
```

Terminal 1 (observer, read-only):

```bash
python3 experiments/05_functional_relationships.py --seconds 600
```

Terminal 2 (separate examiner, start shortly after Terminal 1):

```bash
python3 examiner/relationship_test.py run --cycles 3
```

After both complete, privately score the independent findings:

```bash
python3 examiner/relationship_test.py evaluate
BB_REPEAT_DIR=$(cat results/REPEAT_LATEST.txt)
open "$BB_REPEAT_DIR/repeat_relationships.html"
```

The collector never receives examiner schedule files. Stage 05 reports
**possible co-changes**, not confirmed physical roles or direct network links.

## Important safety and reproducibility notes

- Only test your isolated, authorized Docker dam lab.
- Stage 05 examiner commands restart **simulated** Docker services by changing
  process variables; this is not a Modbus write. Do not use it on a real plant.
- The observer image is built using ONLY `tool/`, and gets only read-derived
  inventory, previously inferred interfaces, and its output directory.
- `results/` contains **private examiner truth**, evaluation schedules, and
  historical experiments. It is ignored by Git. Do not publish it as source.
- Previously saved experiments use legacy folder names (`active/`,
  `identification/`, `functional/`, `repeated/`). New runs use numbered folder
  names. Both are supported by the new code.
- The testbed's current code and Docker state are not included in the ZIP,
  so live integration requires the already-running original simulation.
- No proof of direct PLC-peer connections or exact physical PLC purpose
  should be claimed from repeated register co-changes.

**Offline verification:** 57 tests passed in the refactored edition. This
checks Python functionality, simulated Modbus fixtures and file-mount
construction. Docker live integration was not executable in this environment.
## Experiment 6 — HMI Identification

This experiment extends the original five Modbus experiments.

It uses external read-only observations to discover the
Human-Machine Interface (HMI) and compare HMI measurements
with the previously discovered Modbus endpoints.

### Run the experiment

From the hmi_identification directory:

python3 run_hmi.py --check-only
python3 run_hmi.py --rounds 24 --interval 3

### Latest verified findings

- 9 original Modbus endpoints reused.
- HMI web interface discovered automatically.
- HMI API /api/state discovered automatically.
- 5 PLC function names discovered.
- 2 PLC-to-IP matches confirmed by the examiner.
- 3 PLC functions remained unresolved.
- No Modbus write requests or examiner interventions
  were used during HMI observation.

### Results

Each fresh HMI run saves results in a new directory
under results/.

The latest report is named:

HMI_PLC_Identification_Report.html

### Limitations

HMI measurements did not provide enough information to
identify all five PLC-to-IP mappings reliably.
