# Black-box research: simple findings

Results from independent, read-only Modbus observations.

## Key numbers

- Responding services: 9
- PLC-like candidates: 5
- Field-device candidates: 4
- Possible related service pairs: 3

## What each experiment found

### 1. Find the devices

**Research outcome:** Succeeded

**What we checked:** We asked addresses in the selected network a basic, read-only question to see who answered.

**What we found:** 9 responding network services found. The tool tried 517 requests.

**What it means:** A response tells us a service is reachable. It does not prove that each address is a separate physical device, or tell us what it does.


**Examiner comparison (postscan only)**

**Actual system:** The examiner reference lists 9 Modbus endpoints.

**Compared with tool:** The tool found 9 of 9 real endpoints; 0 were missed and 0 were extra.

**Verdict:** Correct — all 9 endpoints matched.

### 2. Check device identity

**Research outcome:** Not achieved

**What we checked:** We asked the discovered services whether they would tell us their names or device types.

**What we found:** 9 of 9 services did not provide a useful identity. 5 rejected the identity request; 4 answered it.

**What it means:** Some services can answer a request without revealing a useful name or model. That is why this test alone could not tell us which equipment we found.


**Examiner comparison (postscan only)**

**Actual system:** The examiner knows the 9 service identities from the simulator configuration (5 PLC services and 4 field services).

**Compared with tool:** The tool obtained useful identity labels for 0 of 9 services. The missing labels were not false identifications; the devices simply did not reveal enough information.

**Verdict:** Not achieved — the tool could not identify devices from self-reported Modbus information.

### 3. Group likely device types

**Research outcome:** Succeeded

**What we checked:** We compared which kinds of Modbus read requests each service accepted and how many memory locations answered.

**What we found:** 5 look like PLC controllers; 4 look like field devices. All labels have low confidence.

**What it means:** A PLC is a small industrial computer that controls equipment. These are best guesses from read patterns—not confirmed device identities or jobs.


**Examiner comparison (postscan only)**

**Actual system:** The examiner confirms 5 PLC endpoints and 4 field-service endpoints.

**Compared with tool:** The tool classified 9 of 9 endpoints correctly (9 candidate classifications, 0 unexpected endpoints). This verifies category grouping for this simulation, not exact physical jobs.

**Verdict:** Correct — 9/9 device-type classifications matched.

### 4. Explore readable information

**Research outcome:** Succeeded

**What we checked:** We read more register locations and took snapshots to see what information each service makes available.

**What we found:** 5 allowed several kinds of reads; 2 allowed holding and input registers; 2 allowed input registers only. Across 4 snapshots, 1 sampled value changed.

**What it means:** A register is a small place that stores a number. We can see which numbers are accessible, but the numbers do not tell us what each PLC physically controls.


**Examiner comparison (postscan only)**

**Actual system:** The examiner checked source-defined Modbus addresses for 4 field services. The 5 PLC services use the native runtime and were not fully scored at the register level.

**Compared with tool:** The tool found 14/14 source-defined readable field-register locations, with 0 missing and 0 incorrectly marked readable. 480/480 individual read/exception outcomes matched the reference. 0 transport errors were excluded. Live values and PLC register maps were not scored.

**Verdict:** Partially verified — 14/14 field-register locations matched; native PLC register maps not fully verified.

### 5. Find possible relationships

**Research outcome:** Partially succeeded

**What we checked:** We read the services again and again and checked whether values on different services changed at nearly the same times.

**What we found:** 3 possible service pairs found using 16 register-level comparisons. The tool collected 112 rounds of readings. 1 constantly changing or weak channel was left out.

**What it means:** When readings change together, the services may be involved in the same process. This is only a clue; it does not prove the services communicate with each other directly.


**Examiner comparison (postscan only)**

**Actual system:** The examiner reference contains 12 configured PLC-originated request relationships. The examiner performed 18 simulated condition interventions.

**Compared with tool:** The examiner found timing alignment for 16/16 proposed register pairs across 18 simulated interventions. 16 pairs aligned with all six reservoir set/restore events. The tool confirmed 0 direct network links. The known system has 12 configured PLC request relationships, but the tool did not reconstruct those links.

**Verdict:** Partially verified — timing patterns matched, but direct connections were not identified.


## What we cannot conclude

- Which physical process each PLC controls is not established.
- Which devices communicate directly is not established.
- Devices that change together may simply share a process.

## Original evidence

- Experiment 1: `01_endpoint_discovery/predictions.json`
- Experiment 2: `02_protocol_fingerprint/fingerprints.json`
- Experiment 3: `03_device_classification/identification.json`
- Experiment 4: `04_register_interfaces/functions.json`
- Experiment 5: `05_functional_relationships/rr-20261205T221924-8add7f/repeat_relationships.json`
