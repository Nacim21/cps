# Research outcome labels

The HTML report clearly separates experiment execution from research achievement:

- **Succeeded (green):** The experiment produced the main intended independent finding. Example: discovering responding network services or mapping readable interfaces.
- **Partially succeeded (amber):** The experiment produced useful clues but could not verify the full physical conclusion. Example: low-confidence device candidates or repeated co-change between services.
- **Not achieved (red):** The experiment ran and produced observations, but the specific research question remains unresolved. Example: fingerprinting without any useful identity.
- **Not run yet (gray):** No result file for that experiment exists in the selected run.

These are evidence-based labels based on the independent observer's saved JSON, **not** a private examiner score. The colors are secondary to the text labels, and no old JSON, tests, or experiment scripts are changed.

To install the add-on, unzip it into `~/cps-blackbox-research` so it overlays `blackbox_research/reporting/human_report.py`. Then run `cd ~/cps-blackbox-research/blackbox_research && python3 report.py` and open `results/<selected run>/research_findings.html`.

Future experiment runs keep their existing automatic report generation.
