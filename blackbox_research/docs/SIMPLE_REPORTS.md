# Simple reader-friendly report

This replaces only the presentation layer from the automatic-reporting add-on.
It keeps the five experiments, read-only scanning, original JSON files,
examiner isolation, and automatic report updates unchanged.

## Install

From Terminal on your Mac:

```bash
cd ~/cps-blackbox-research
unzip -o ~/Downloads/cps-blackbox-simple-reports-addon.zip -d .
cd blackbox_research
python3 -m unittest discover -s tests -q
python3 report.py
```

## Open the report

```bash
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/research_findings.html"
```

The first page contains four summary numbers and a one-sentence result for
each of the five experiments. Technical addresses and evidence links are
hidden under "Show supporting details" for readers who want them.

Each future completed experiment updates the same HTML/Markdown files
automatically. The report works with partial data on a first run and marks
uncompleted experiments "Not run yet".

* No experiments need to be rerun just to change the report design.
* Original JSON evidence is left intact.
* Examiner records in private/ are never read.
* Possible functional associations are not presented as proven connections.
