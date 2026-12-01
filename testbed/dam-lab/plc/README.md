# Native OpenPLC runtimes

The Docker build pins OpenPLC v3 source to commit `b5d41356dab4aeadca0dd7ca64ba542f870b595d` and compiles one Structured Text program per `PLC_ROLE`: spillway, inlet, temperature, supervisor, or downstream. `build-runtime.sh` also runs the role's generated-code harness; build failures stop image creation.

`entrypoint.sh` selects the matching file in `config/`, checks required lab addresses, starts the native executable, and uses `start_modbus.sh` to enable its Modbus server on internal TCP 15020. Native remote-device polling is configured separately in each `mbconfig*.cfg`. The runtime runs without the OpenPLC web manager.

The role-specific `telemetry*.cpp` hardware layer observes internal memory and emits operator diagnostics and UDP snapshots to the HMI. Control logic remains in Structured Text. This instrumentation and the C++ harnesses validate the testbed; they must not supply feedback to the black-box fuzzer.

Rebuild modified roles from the testbed root with, for example, `docker compose up -d --build openplc`. Read `../README.md` for the current topology and validation commands. Historical single-PLC deployment notes were moved to the legacy demo archive.
