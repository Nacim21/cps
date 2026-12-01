# Testbed architecture

Five independent native OpenPLC runtimes execute role-specific Structured Text every 50 ms. Their native Modbus masters exchange mapped data around once per second. Each exposes a native Modbus server on internal TCP port 15020. Python field devices listen on internal TCP port 5020.

- Spillway PLC reads reservoir sensors, consumes supervisory advice, and is the only normal gate writer.
- Inlet PLC reads reservoir/inlet state and spillway peer status; it is the only normal inlet writer.
- Temperature PLC reads a synthetic sensor and publishes advice to the supervisor.
- Supervisor reads spillway, inlet, and temperature PLC registers; the spillway reads its selected decision.
- Downstream PLC monitors a synthetic discharge source and spillway status; it has no actuator output.

The reservoir maintains authoritative water-level physics and reads actual inlet position over Modbus. Temperature is configurable synthetic drift, not thermodynamics; downstream flow is a derived estimate. Peer heartbeat freshness controls fallback logic.

The HMI reads field-device registers and receives best-effort UDP PLC snapshots at 10555. Its internal telemetry is for operators and testbed validation, not black-box feedback. The normal PLC traffic continues during experiments and can overwrite field commands.

`compose.yaml` contains ten services and an internal bridge. `compose.override.yaml` supplies the HMI access bridge. There is no attacker container and no automatic attack or fuzzing job. Deploy a future client on the internal bridge to access target servers without publishing their ports.

Role-specific mappings are in `plc/config/mbconfig*.cfg`; programs are in `plc/*.st`. Do not assume field-device addresses and native PLC memory addresses are interchangeable. The spillway's native MW snapshots begin at holding-register offset 1024; the field-device gate command is holding-register offset 0.
