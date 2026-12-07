# Examiner-reviewed readable research report

This single add-on **combines the two separate add-ons** named
`cps-blackbox-examiner-comparisons-addon.zip` and
`cps-blackbox-register-interface-evaluation-addon.zip`. It does **not** replace
your five experiment scripts or their original results.

## Install once (Mac Terminal)

Download `cps-blackbox-complete-examiner-report-addon.zip` into Downloads.

```bash
cd ~/cps-blackbox-research
unzip -o ~/Downloads/cps-blackbox-complete-examiner-report-addon.zip -d .
cd blackbox_research
python3 -m unittest discover -s tests -q
```

## Generate from your existing completed experiment results

With the simulated dam running (the same lab used during the experiment):

```bash
python3 examiner/build_verified_report.py --lab ../testbed/dam-lab
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/research_findings_verified.html"
```

You do **not** need to rerun any scans or change the Docker observer.

The command produces three things:

- `results/<run>/research_findings_verified.html`: simple side-by-side
  **Tool result / Actual system / Did they match?** for all five experiments
- `results/<run>/research_findings_verified.md`: plain-language text version
- `results/<run>/private/register_interface_evaluation.json`: examiner-only
  detailed score for Experiment 4

The original `research_findings.html` remains unchanged and continues to update
from observer-only evidence. The examiner-reviewed report is generated separately
**after** the experiment. Never give the examiner's results to the observer or
include `private` in a public GitHub repository.

### What was verified, and what was not?

- **Experiment 1**: discovered endpoint IP/port list vs frozen examiner list.
- **Experiment 2**: whether devices provided usable identity strings vs the
  known simulator service names.
- **Experiment 3**: likely PLC/field classification vs the known simulator
  device categories.
- **Experiment 4**: individual readability / exception results against the
  real source-defined register maps of **four field services only**. The five
  native OpenPLC register maps and changing values remain unscored.
- **Experiment 5**: candidate co-changes against the **matching trial's**
  private condition schedule. This is not a direct communication link test.

If you review an **older** run, supply `--run results/<run-id>` to the report
command. Run checks require that the current Docker configuration matches that
frozen run; if it does not, the command will stop rather than guess.

Only for offline review without Docker, append `--source-only` to compare against
source definitions without verifying the running lab. The report labels this
less reliable source-only result.
