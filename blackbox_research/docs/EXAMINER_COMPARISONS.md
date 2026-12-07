# Examiner comparisons: one report with independent findings and ground truth

This add-on adds **a separate, postscan report** with a comparison inside *each* of
five experimental sections. It does not add ground truth to the Docker observer.

## Install (from `~/cps-blackbox-research`)

```bash
unzip -o ~/Downloads/cps-blackbox-examiner-comparisons-addon.zip -d .
cd blackbox_research
python3 -m unittest discover -s tests -q
```

## Create the report from an existing completed run

Run this **after** the tests and examiner evaluation have finished:

```bash
cd ~/cps-blackbox-research/blackbox_research
python3 examiner/verified_findings.py
BB_RUN_DIR=$(cat results/LATEST.txt)
open "$BB_RUN_DIR/research_findings_verified.html"
```

No new Modbus reads, Docker restarts, or interventions are required. This uses
results already saved in the run folder and the matching `private/` examiner
records. The `--run results/<run-id>` option lets you review another completed
run. The HTML and Markdown versions are generated together.

## What each section compares

1. **Endpoint discovery:** IP/port inventory against the frozen examiner
   inventory; matches, missed endpoints, and extras.
2. **Protocol fingerprinting:** usable identities supplied by Modbus against
   the examiner-known service identities. If the tool found none, it explicitly
   says the goal was not achieved rather than pretending a script failed.
3. **Device classification:** the tool's PLC/field candidate labels against the
   examiner's actual service categories. A 9/9 match is marked *Succeeded* in
   this **postscan** report, even if the independent report's own confidence
   labels were low.
4. **Readable interfaces:** actual PLC/field service categories versus the
   observed register-access patterns. No address-by-address map was separately
   graded; the report will not claim that every address or the equipment's
   physical purpose was verified.
5. **Functional relationships:** the candidate register co-changes versus the
   **same trial's** separate event evaluation, and the number of configured
   PLC-originated communication links. Repeated co-change is **not** direct
   communication evidence. If the matching evaluation is not available, this
   section says `Not independently verified`.

**The two reports serve different audiences:**

- `research_findings.html`: automatically updated, observer-only findings, safe
  for comparing the output of each test without a reference answer key.
- `research_findings_verified.html`: postscan examiner-reviewed findings that
  reveal parts of the simulator reference; **do not feed it to the observer**.

Your raw JSON files, the original HTML report, and the examiner's own private
JSON are never overwritten. The reviewed output should be treated as a
post-experiment research artifact and should not be shipped as part of a blind
test input or published without deciding which reference details can be shared.

The examiner records belong to **this exact simulated run**. If an experiment
has not been run, is missing ground truth, or lacks a matching postscan score,
the corresponding comparison says so. It never fabricates a correctness score.
