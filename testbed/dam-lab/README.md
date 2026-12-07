# OpenPLC dam testbed

An active, isolated target environment for developing a portable black-box Modbus TCP fuzzer. It contains five native OpenPLC runtimes, four simulated field devices, and a read-only operator HMI. No attacker service, attack scripts, or fuzzing demo runs in this testbed.

## Start and stop

Run commands from this directory (`testbed/dam-lab/`):

```sh
# Optional: copy .env.example to .env if you need custom defaults.
docker compose config --quiet
docker compose up --build -d
docker compose ps
```

The first build downloads pinned OpenPLC sources and compiles the runtime and each role's Structured Text. Images require network access during build. Runtime traffic stays on the internal `172.28.10.0/24` bridge; the HMI also has an access network and publishes only `127.0.0.1:8080`. No PLC or field-device ports are published to the host.

Open the operator dashboard at http://127.0.0.1:8080. Stop with `docker compose down`. Saved captures remain on disk.

## Targets and control roles

| Service | Internal address | Purpose |
|---|---|---|
| openplc | 172.28.10.10:15020 | Spillway gate control |
| openplc-inlet | 172.28.10.11:15020 | Inlet valve control |
| openplc-temp | 172.28.10.12:15020 | Temperature monitoring and advice |
| openplc-supervisor | 172.28.10.13:15020 | Gate arbitration |
| openplc-downstream | 172.28.10.14:15020 | Discharge monitoring |
| device | 172.28.10.20:5020 | Reservoir sensor and gate actuator |
| inlet | 172.28.10.21:5020 | Inlet valve actuator |
| temperature-sensor | 172.28.10.22:5020 | Synthetic temperature source |
| downstream-sensor | 172.28.10.23:5020 | Synthetic discharge estimate |

A future runner must join this internal network to reach these endpoints. Direct requests to an OpenPLC endpoint exercise the PLC server; requests to a Python field device exercise that simulator. No replacement fuzzer is implemented yet.

## Testbed validation

Portable model, mapping, reset, and device-protocol checks:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-test.txt
.venv/bin/python -m pytest -q
```

With Docker running, these read-only checks validate the deployed environment:

```sh
python3 tests/verify_expansion.py
python3 tests/verify_two_plcs.py
python3 tests/verify_plc_peer.py
python3 tests/verify_temperature_plc.py
python3 tests/verify_supervisor_plc.py
python3 tests/verify_downstream_plc.py
```

Run the checks at the default baseline, not while another experiment is active. They validate the testbed using operator telemetry; they are not black-box fuzzer scenarios or feedback.

## Reset and diagnostics

```sh
python3 scripts/reset_experiment.py --method baseline --seed 2026
docker compose logs --tail=40 openplc device inlet hmi
```

The reset recreates the ten testbed services and records a baseline under `captures/experiments/`. It uses existing images, so rebuild changed services first. Configuration overrides are inherited; clear custom temperature/drift/discharge overrides before expecting a default baseline. Scheduling makes exact state evolution nondeterministic.

Internal telemetry, HMI, ST harnesses, and reset checks are testbed maintenance tools. Their internal observations must not guide the strictly black-box fuzzer. The synthetic physics is educational rather than calibrated dam engineering.

See [architecture](docs/architecture.md), [field-device register map](docs/register-map.md), and [PLC deployment](plc/README.md). Superseded attack demonstrations and their historical evidence are in `../../legacy/dam-demo/`; none is required to build or test this environment. Historical verification records do not establish current runtime validation.

## HMI Dashboard and Environment Reset

The HMI provides a compact industrial monitoring interface
for the five-PLC dam simulation. The dashboard displays
reservoir levels, spillway gate positions, inlet valve
positions, temperature, supervisory decisions, downstream
flow, alarms, and PLC diagnostic information.

### Enable the HMI reset button

Start the simulation environment:

    docker compose up --build -d

In a separate host terminal, run:

    python3 scripts/hmi_reset_server.py

Open the HMI at:

    http://localhost:8080

The Reset Environment button allows the operator to restore
the simulation to a verified healthy baseline between
fuzzing experiments.

Stop any active fuzzing experiment before initiating a reset.

The reset service:

- Executes the existing reset_experiment.py script.
- Recreates all ten simulation containers.
- Restores the default reservoir initialization.
- Resets PLC runtime and simulated field-device state.
- Verifies a healthy five-PLC baseline.
- Preserves previously saved experimental captures.
- Prevents concurrent reset requests through the service.
- Reports reset progress and completion through the HMI.

The reset service runs on localhost port 8081 and does not
require mounting the Docker socket inside the HMI container.
The service must remain running on the Docker host, and the
browser must be on that same host, to enable the reset button.

The dashboard remains available for monitoring when the
reset service is not running. Reset functionality is intended
only for the isolated educational simulation environment.

### Run Test from the HMI

The HMI includes a Run Test button that allows operators
to launch a preliminary read-only Modbus measurement
directly from the dashboard.

Start the Docker environment:

    docker compose up --build -d

Start the host-side operation server:

    python3 scripts/hmi_reset_server.py

Open the dashboard at:

    http://localhost:8080

The Run Test functionality:

- Executes the existing Stage P measurement harness.
- Performs ten read-only Modbus timing measurements.
- Uses a temporary container on the isolated lab network.
- Displays execution status directly on the HMI.
- Prevents concurrent dashboard-triggered tests and resets.
- Generates uniquely timestamped JSONL results.
- Preserves previous results across environment resets.

Generated results are stored in:

    captures/experiments/hmi-tests/

Backend endpoints:

- POST /api/test
- GET /api/test/status
- GET /api/operations/status

The existing reset endpoints remain supported.

The current runner performs preliminary measurements.
The final adaptive fuzzer can be integrated into the
same execution framework when available.

The JSONL output can be consumed by the separate
HTML reporting component. Generated experimental
results are excluded from version control.
