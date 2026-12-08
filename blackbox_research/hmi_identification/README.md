# HMI-assisted read-only discovery

This is an optional sixth experiment. The original five black-box experiments and their verified reports are not changed. The observer discovers an accessible HMI, reads its publicly exposed role labels and measurements, and tries to match them with Modbus endpoints from the original read-only experiment. **Results are tentative unless the evidence distinguishes a unique candidate.**

## Run (macOS)

Start Docker Desktop and the simulated dam, then:

```bash
cd ~/cps-blackbox-research/blackbox_research/hmi_identification
python3 run_hmi.py --check-only
python3 run_hmi.py --rounds 24 --interval 3
```

If the strict dependency check says the saved original baseline is stale, a normal run automatically refreshes the necessary Modbus discovery, classification, and register evidence. It does not need to repeat original Experiments 2 and 5. You can request a complete fresh run using `python3 run_hmi.py --all-five`, but that takes longer and is not needed for the HMI-only feasibility check.

The HMI report opens automatically on a successful Mac run. To reopen the most recent successful run:

```bash
open "$(cat results/LATEST.txt)/HMI_PLC_Identification_Report.html"
```

The experiment collects 24 rounds of read-only HMI observations.
## Evidence boundary

The observer is given the independently discovered endpoint inventory and private-network connectivity. It is **not** given the known HMI address, HMI API path, PLC names, IP-to-role mappings, Docker socket, source code, or examiner truth. The observer requests HTTP information and Modbus FC03/FC04 reads only. The examiner checks the real mappings **after** observation.

## Cache identity and limitations

The host-only launcher checks the current Docker Compose project, Git commit, Docker networks, container identities, images, and start times before reusing the original Modbus baseline. Recreating or restarting the simulated services may require a new baseline even if the topology looks unchanged.

HMI labels are self-reported by the interface. A correct-looking candidate may be ambiguous because multiple PLCs expose the same process values. The previous successful 2-of-5 tentative run is preserved in `results/` and is not overwritten by this patch. No HMI-controlled-change functionality is included.

## Offline tests

```bash
python3 -m unittest discover -s tests -p 'test_offline.py' -q
```
## Experiment 6 — Verified Results

The HMI experiment was completed using read-only observations.

### Findings

- 9 previously discovered Modbus endpoints reused.
- HMI web interface discovered automatically.
- HMI API `/api/state` discovered automatically.
- 5 PLC functions identified by name:
  downstream, inlet, spillway, supervisor, temperature.
- 2 PLC-to-IP mappings confirmed correct by the examiner.
- 3 PLC-to-IP mappings remained unresolved.
- 0 incorrect mappings claimed.
- No Modbus writes or examiner interventions were used
  during HMI observation.

### Limitations

The HMI revealed equipment functions, but the available
measurements were insufficient to reliably associate
all five PLC functions with unique IP addresses.

Examiner verification was performed after the observer
completed its measurements.
