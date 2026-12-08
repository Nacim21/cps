# More detailed findings in plain English

This replaces only the report presentation. It keeps the five numbered experiments,
the automatic refresh after each completed experiment, and all saved JSON files unchanged.

The report now shows, for each completed experiment:

- **What we checked:** what the tool actually asked or observed
- **What we found:** the result and key numbers from the saved JSON
- **What it means:** how to interpret it, without overstating certainty

IP addresses, protocol specifics, and raw JSON evidence are still available in the
"Show supporting details" section below each experiment, but they no longer
clutter the first reading.

The two unwanted statements in the report's intro and footer were removed.
The terminal command `python3 report.py` also no longer prints the examiner wording.
This is only a change to displayed text: it does not change privacy isolation.

## Install

Download the ZIP into Downloads. In Terminal:

```bash
cd ~/cps-blackbox-research
unzip -o ~/Downloads/cps-blackbox-plain-language-findings-addon.zip -d .
cd blackbox_research
python3 -m unittest discover -s tests -q
python3 report.py
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/research_findings.html"
```

You do not need to run the scans again. The report will update automatically
following future experiments as before.
