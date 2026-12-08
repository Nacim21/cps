# Automatic human-readable findings

This single add-on includes the readable-report generator AND automatic updates
for all five experiments. **You do not need the older readable-reports ZIP.**

## Install once

From your Mac Terminal:

```bash
cd ~/cps-blackbox-research
unzip -o ~/Downloads/cps-blackbox-automatic-reports-addon.zip -d .
cd blackbox_research
python3 -m unittest discover -s tests -q
```

## Normal use

Run the five numbered experiments exactly as before. Each successful experiment
now updates these two files in the **current run's** `results/<run-id>/` folder:

- `research_findings.html` - plain-language report for a person to read
- `research_findings.md` - plain-language Markdown summary

After Experiment 01, the report includes the first findings and labels the
remaining stages **Not run yet**. As the remaining experiments finish, the same
files are refreshed; after Experiment 05, they include all five stages.

The report does **not** update while a long experiment is still running.
If a stage fails, it is not marked completed by a new automatic report.
Examiner evaluation is separate and never included in this public report.

## Open the report

```bash
cd ~/cps-blackbox-research/blackbox_research
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/research_findings.html"
```

If the project was moved and the `LATEST.txt` marker points to an old absolute
folder, use `python3 report.py` first (the report command can recover a moved
folder); then open the printed HTML path.

For a manual refresh at any time, run `python3 report.py`. You can also generate
from a specific run using `python3 report.py --run results/<run-id>`.

## What does not change?

- The five numbered experiment files retain the same CLI arguments.
- The Docker observer remains read-only; it cannot access the examiner schedule.
- The raw JSON files are preserved without modifications.
- The actual dam simulation and the examiner's controls do not change.
- A report-generation error prints a warning but does not convert a successful
  independent experiment into a failed scan.

**Privacy note:** Don't upload or distribute `results/private/` or examiner
answer keys as part of your public research tool.
