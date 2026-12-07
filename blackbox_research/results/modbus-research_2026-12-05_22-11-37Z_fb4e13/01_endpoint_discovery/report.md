# Black-box discovery evaluation

Mode: **active_queries**.

Stage result: **inventory_pass**.

This result measures endpoint discovery, observed communication, and simple structural hypotheses. It does not demonstrate recovery of PLC code, exact physical meaning, causality, or a vulnerability.

## Device discovery

Found 9 of 9 expected Modbus endpoints.

Precision: 100.0%; recall: 100.0%.

## PLC communication relationships

Status: insufficient_observation.

Correct relationships: 0/12. Total claimed in scope: 0.

Precision: not available; recall: 0.0%.

The scope is PLC-initiated Modbus requests. HMI and field-device initiators are excluded from this score; response packets do not create extra reverse edges.

## Accepted write relationships

0/2 expected relationships had confirmed successful writes. This establishes protocol acceptance, not proof of physical actuation.

## Structural role hypotheses

Status: insufficient_observation. Correct: 0/5; unknown: 5; coverage: 0.0%.

These tags mean command writer, possible aggregator, or observer. Matching these tags is a structural proxy, not proof that the tool knows which device represents a gate or temperature sensor.

- 172.28.10.10 (examiner: openplc): predicted `unknown`; expected `command_writer`.
- 172.28.10.11 (examiner: openplc-inlet): predicted `unknown`; expected `command_writer`.
- 172.28.10.12 (examiner: openplc-temp): predicted `unknown`; expected `observer_candidate`.
- 172.28.10.13 (examiner: openplc-supervisor): predicted `unknown`; expected `aggregator_candidate`.
- 172.28.10.14 (examiner: openplc-downstream): predicted `unknown`; expected `observer_candidate`.

## Exact physical roles

Status: not_demonstrated. Correct: 0/5; unknown: 5.

The starter deliberately returns unknown physical labels. It does not guess spillway, inlet, temperature, supervisor, or downstream from address patterns.

## Missing and incorrect relationships

- Missing: 172.28.10.10 -> 172.28.10.13:15020; 172.28.10.10 -> 172.28.10.20:5020; 172.28.10.11 -> 172.28.10.10:15020; 172.28.10.11 -> 172.28.10.20:5020; 172.28.10.11 -> 172.28.10.21:5020; 172.28.10.12 -> 172.28.10.10:15020; 172.28.10.12 -> 172.28.10.22:5020; 172.28.10.13 -> 172.28.10.10:15020; 172.28.10.13 -> 172.28.10.11:15020; 172.28.10.13 -> 172.28.10.12:15020; 172.28.10.14 -> 172.28.10.10:15020; 172.28.10.14 -> 172.28.10.23:5020
- Incorrect: none

## Interpretation

An active-query-only run cannot directly observe ordinary traffic between two other nodes. Its graph and role status is insufficient_observation, not evidence that the system has no relationships.

A missing edge can mean missed packets, an inactive service, an inadequate observation period, or a configuration/runtime difference. Inspect the run metadata and capture quality before attributing a cause.

Behavior prediction is a separate optional train/test experiment. This discovery report does not score causal or future-state predictions.

Thresholds were recorded in the private reference before discovery: `{"edge_precision_min": 0.9, "edge_recall_min": 0.8, "endpoint_precision_min": 1.0, "endpoint_recall_min": 1.0, "structural_role_accuracy_min": 0.8}`.

Capture/analysis quality: `{"candidates_tried": 508, "confirmed_endpoints": 9, "elapsed_seconds": 44.317, "requests_attempted": 517}`.
