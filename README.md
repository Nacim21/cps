# Adaptive black-box Modbus fuzzer

This repository is being reorganized for a portable, scenario-based Modbus TCP fuzzer. The new framework is not implemented yet.

## Agreed scope

- Generate boundary-value, register-exploration, write, function-code, malformed-request, random-sequence, and controlled-load scenarios.
- Construct common requests through shared builders, with a separate path for deliberate byte-level changes.
- Execute against configurable isolated PLC or Modbus targets.
- Observe network responses, exceptions, timing, disconnects, readback, and network health checks.
- Analyze observable differences and adapt scenario and parameter selection.
- Record exact inputs and results for replay.
- Report observations; users determine acceptable behavior, authorization, and security implications.

The initial framework uses strictly black-box feedback. Internal PLC telemetry, instrumentation, and execution coverage are outside its initial scope. AI/RL, additional protocols, custom network-layer packets, and distributed campaigns are deferred.

## Active testbed

The existing OpenPLC lab remains an active part of the project in [testbed/dam-lab](testbed/dam-lab/README.md). It provides real PLC runtimes, simulated field devices, and an isolated Docker network for developing and evaluating the new fuzzer.

Run its Compose commands from `testbed/dam-lab/`. The active setup contains ten services: five PLCs, four field devices, and an operator HMI. Testbed-only unit/integration checks and reset tooling remain available. Internal telemetry is for maintenance, not black-box guidance.

## Legacy material

The removed attacker code, attack-specific tests, historical captures, event-export demo, and superseded documents are in [legacy/dam-demo](legacy/README.md). They are not dependencies of the active testbed. No replacement fuzzer code has been added.

Run the active testbed checks from its directory, or run `python -m pytest -q` from the repository root with the testbed dependencies installed. Root test discovery excludes legacy demos.
