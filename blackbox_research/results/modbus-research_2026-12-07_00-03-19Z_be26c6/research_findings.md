# Black-box research: simple findings

Results from independent, read-only Modbus observations.

## Key numbers

- Responding services: 9
- PLC-like candidates: 5
- Field-device candidates: 4
- Possible related service pairs: not tested

## What each experiment found

### 1. Find the devices

**Research outcome:** Succeeded

**What we checked:** We asked addresses in the selected network a basic, read-only question to see who answered.

**What we found:** 9 responding network services found. The tool tried 517 requests.

**What it means:** A response tells us a service is reachable. It does not prove that each address is a separate physical device, or tell us what it does.

### 2. Check device identity

**Research outcome:** Not run yet

Not run yet. Complete this experiment to add its findings.

### 3. Group likely device types

**Research outcome:** Partially succeeded

**What we checked:** We compared which kinds of Modbus read requests each service accepted and how many memory locations answered.

**What we found:** 5 look like PLC controllers; 4 look like field devices. All labels have low confidence.

**What it means:** A PLC is a small industrial computer that controls equipment. These are best guesses from read patterns—not confirmed device identities or jobs.

### 4. Explore readable information

**Research outcome:** Succeeded

**What we checked:** We read more register locations and took snapshots to see what information each service makes available.

**What we found:** 5 allowed several kinds of reads; 2 allowed holding and input registers; 2 allowed input registers only. Across 4 snapshots, 1 sampled value changed.

**What it means:** A register is a small place that stores a number. We can see which numbers are accessible, but the numbers do not tell us what each PLC physically controls.

### 5. Find possible relationships

**Research outcome:** Not run yet

Not run yet. Complete this experiment to add its findings.


## What we cannot conclude

- Which physical process each PLC controls is not established.
- Which devices communicate directly is not established.
- Devices that change together may simply share a process.

## Original evidence

- Experiment 1: `01_endpoint_discovery/predictions.json`
- Experiment 3: `03_device_classification/identification.json`
- Experiment 4: `04_register_interfaces/functions.json`
