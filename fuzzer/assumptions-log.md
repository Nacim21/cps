# Assumptions log

Seeded by **Stage P** (preliminary testbed characterization) per `PLAN.md`. Each entry
records a decision, the evidence behind it, and what it changes in the build. Later stages
append here whenever a check fails.

- **Date:** 2026-11-30
- **Testbed:** `testbed/dam-lab/`, all 10 services up; measurements from a throwaway
  container on `modbus-dam-lab_modbus-lab` using a pure-stdlib raw-Modbus client
  (`fuzzer/stage-p/mbmeas.py`). Raw evidence: `fuzzer/stage-p/out/*.jsonl`.
- **Scope:** measurement only; nothing here fed any scoring path. First intended fuzz
  target per `PLAN.md` is the reservoir field device `172.28.10.20:5020`.

> **Reproduce:** from `testbed/dam-lab/` with the stack up:
> `docker run --rm -i --network modbus-dam-lab_modbus-lab --entrypoint python modbus-dam-lab-inlet - <cmd> <host> <port> <unit> [args] < ../../fuzzer/stage-p/mbmeas.py`
> (cmds: `captures | fcsupport | timing N | connrate r1,r2,.. | dynamics secs ms | revert secs ms`)

---

## ✅ BLOCKER found in Stage P — RESOLVED (fixed 2026-11-30)

**Was:** the system could not be reset to a clean baseline because the spillway PLC
(`openplc`, `172.28.10.10:15020`) never exposed its Modbus server. `.10:15020` refused TCP
connections (no listener on `0x3AAC`) while peers `.11`/`.13` and field device `.20` served
normally; `reset_experiment.py --method baseline` failed (exit 1, "Clean baseline not
reached") after 76 s because the HMI reported `spillway.online: false`. Pre-existing (it
refused on the very first probe, before any write) and reproducible across a full recreate.

**Root cause:** `plc/start_modbus.sh` enables the OpenPLC Modbus server by sending
`start_modbus(15020)` to the runtime's command channel (`127.0.0.1:43628`) and accepting the
**first `OK`**, then exiting. At cold boot the channel answers `OK` a moment *before* the
server actually binds the port. The original helper trusted that premature `OK` and exited,
so the server never came up and it never retried. Confirmed live: a manual
`start_modbus(15020)` once the runtime was warm bound the port immediately; a fresh restart
left `43628` up but `15020` down indefinitely. Other roles won the race by luck; spillway
consistently lost it.

**Fix:** hardened `plc/start_modbus.sh` to **re-issue the command and poll `/proc/net/tcp`
until port 15020 is genuinely `LISTEN`ing** (up to ~60 s), only then logging
`modbus_server_started`. Role-agnostic, so it hardens every PLC, not just spillway. The file
is COPY'd after the expensive build layer in `plc/Dockerfile` (line 11), so the rebuild is
fast (compile layer cached).

**Validation (re-ran P4):** rebuilt + recreated the five PLCs → all five `:15020` servers
bind in ~0.1 s, spillway included. `reset_experiment.py --method baseline` now **PASSES in
~25 s** ("healthy five-PLC baseline at 65.5%", baseline saved). The spec assumption *"Reset
returns the whole system to a comparable state"* now holds.

**Residual note (still worth doing in the build):** even with reset working, the fuzzer
should own a black-box readiness gate rather than lean on `reset_experiment.py`'s HMI gate
(R1/R10) — the spillway case showed the HMI's view and a black-box Modbus client's view can
disagree. The decoupling is now a robustness improvement, not a prerequisite.

---

## P1 — Golden packet captures ✅

Captured valid request/response for FC2/3/4/6/16 (+ FC43) and exceptions, against `.20`.
Fixtures saved (`out/p1_device.jsonl`); these are the inputs Stage 1's round-trip tests
need. Observed device state: HR0 gate cmd = 25, IR0 level = 0x197D (65.25%), IR1 actual
gate = 25, DI0 = 0.

**Planted/known behaviors confirmed** (good for Stage 12):
- Out-of-range gate write (HR0 ← 200) → exception **`0x03`**, no state change.
- Unknown address (HR 500) → exception **`0x02`**.
- Multi-register read beyond map (qty 5) → exception **`0x02`**.

**Decision:** use these as fixtures (Stage 1) and as ≥3 of the planted behaviors (Stage 12).

## P2 — Register dynamics at rest ✅ (with caveat)

120 s passive sampling at 500 ms of IR0/IR1/HR0 on `.20`: **all three registers perfectly
static** (239 samples, 0 non-zero steps, `p99_step = 0`). The system sits at a single quiet
equilibrium (level 65.25%, gate 25%).

**Decisions:**
- The watched registers are **"quiet"** at the default baseline → the register oracle has a
  clean zero-movement envelope; use the `register_tolerance` floor (1 count), since
  `p99_step = 0`. Any write effect > 1 count is in principle detectable here.
- **Caveat (R3 stands):** the baseline captures only the equilibrium operating point. A
  regime change (filling/draining, the >90% high-water alarm) was not observed and would
  move the registers. Add the operating-phase dimension to the group key **only if** a run
  actually leaves equilibrium; at the default baseline it is not needed.

## P3 — Timing jitter & scan-cycle structure ✅ (target-dependent)

- **Field device `.20`** (2000 reads): response time **0.05–0.43 ms** (p50 0.12, p99 0.27),
  all `normal`. The spec floor `timing_resolution_ms = 1` is ~4–8× the whole range, so the
  timing term can only fire on ~10× slowdowns — which `timeout`/`partial` already catch.
- **PLC inlet `.11`** (800 reads): **~100 ms unimodal** (min 92.5, p50 101.4, p99 112.4),
  spread ~±10 ms, roughly bell-shaped — **not** a sharp 50 ms quantization. Timing is
  usable here (a few-ms IQR), but caps throughput at ~10 req/s per connection.

**Decisions:**
- `w_timing` is **target-dependent**: set **`w_timing = 0` (or ≪1) for field devices**;
  keep `w_timing ≈ 1` for PLC targets. Record per-target in config.
- Do **not** lower `timing_resolution_ms` below 1 ms for field devices (sub-ms OS jitter
  would dominate). For PLCs, 1 ms is fine.
- Budget note for Stage 12: a PLC's ~100 ms/request makes 50 000 serial tests ≈ 1.4 h of
  pure response wait before connect/readback/reset — factor into the wall-clock arm.

## P4 — Reset fidelity & cost ✅ (after the spillway fix)

Initial run **failed** at 76 s (spillway never online — see resolved BLOCKER). After the
`start_modbus.sh` fix, `reset_experiment.py --method baseline` **PASSES in ~25 s** and saves
a baseline; all ten services healthy.

**Decisions:**
- Per-reset cost ≈ **25 s** on success (recreate ~20 s + fast readiness). Feed this into the
  Stage 12 budget and R5 confound accounting — still expensive relative to a sub-ms
  field-device test, so a guided arm that disrupts often pays heavily; budget resets
  explicitly.
- **Reset-to-ready now functional.** Stages 9–10 are unblocked. (Still add the fuzzer's own
  black-box readiness gate per R1/R10, as a robustness improvement.)

## P5 — Connection-rate / self-DoS ceiling ✅

Ramp 10 → 2000 conn/s against `.20`: **zero failures at every rate** (4000 conns in 2 s all
`complete`). No ceiling near the fuzzer's planned rate (~3.5/s avg).

**Decisions:**
- No near-term self-DoS risk on the field device. Keep the Stage 2 rate limiter + watchdog
  as cheap insurance (sustained multi-hour runs can still accumulate client TIME_WAIT), but
  set the default cap generously (e.g. ≤ 200 conn/s) — it is not a bottleneck.
- `disconnect` outcomes during a run are therefore more likely to be real device behavior
  than fuzzer exhaustion — though still confirm per spec.

## P6 — Function-code support map ✅ (notable deviations)

Device `.20` (pymodbus-based):
| FC | Result | FC | Result |
|---|---|---|---|
| 1 read coils | exc `02` | 8 diagnostics | **answers (normal)** |
| 2 read discrete | normal | 17 report id | **silent timeout** |
| 3 read holding | normal | 43 read dev id | **normal (supported)** |
| 4 read input | normal | 100 | exc `01` |
| 5 write coil | exc `02` | 127 | exc `01` |
| 6 write single | normal | 7 read exc status | **silent timeout** |
| 15 write coils | exc `02` | 16 write multiple | normal |

**Notable, spec-anticipated deviations:**
- **FC7 and FC17 produce no reply at all (timeout/silent)** — not an exception. This is a
  distinct `exec_status = timeout` behavior and a candidate planted behavior.
- **FC43 (device identification) is supported** → the Stage 3 profiler can read vendor/
  version strings on field devices.
- FC8 is answered (echo-style), worth probing further.
- Undefined codes (100, 127) correctly return exc `01`.

PLCs: `.11`/`.13` answer FC3 normally; `.10` unreachable (BLOCKER). A full PLC FC map must
be re-run once spillway is fixed and when a PLC becomes the target.

**Decisions:**
- Profiler probes read-only; FC43 used for identification where present. Treat `timeout`
  as a first-class outcome in profiling, not an error.
- Non-mutating-profiling requirement (R7) holds: quantity-limit probing on writes must not
  mutate persistent state. On `.20` the only writable object is HR0 and the controller
  reverts it in ~0.5–1 s (P7), which bounds the blast radius but does not excuse mutating
  probes.

## P7 — Write-revert timescale ✅

HR0 ← 100 was accepted (`normal` echo), read back as 100 on the first post-write sample,
then **reverted to 25 by the next sample (~0.5–1 s**, the spillway master cycle). Level did
not move (too brief to affect physics).

**Decisions:**
- Write effects on controller-owned registers are **transient (~0.5–1 s)**. At 500 ms
  sampling only ~1 sample catches the written value.
- For write tests: take an **immediate post-write readback** (don't wait for the periodic
  sampler), and consider a faster sample (100–200 ms) during `post_test_window_ms`. Even so,
  lean primarily on the **echo/exception (`deviation`)** signal for writes, not on sustained
  register change — the controller erases it (reinforces R1).
- Writes are self-healing (safety-positive for reset), but the register oracle is weak for
  writes specifically.

## P8 — Distinct-behavior ceiling & evaluation power ⚠️

From P1/P6, the field device already shows ≥6 distinct response classes:
`normal`, exc `01`, exc `02`, exc `03`, `timeout` (FC7/17), and (expected) `disconnect` on
malformed frames. With `register_bucket` mostly 0 at equilibrium, plausible distinct
`discovery_signature`s on `.20` ≈ 6–12.

**Decisions:**
- The ceiling is modest but workable for a guided-vs-random comparison. **Power is limited**
  (small integer counts × 5 repeats) — report mean/spread with the caveat that a null result
  means "not demonstrated here," not "disproven" (Stage 12).
- To strengthen the comparison, plant additional behaviors beyond the 3 exceptions (e.g. the
  FC7/17 silent-timeout, malformed-frame disconnects) and/or count signatures at
  `(exec_status × response_type × exc)` granularity. Validate signature granularity against
  these known cases (spec "discovery signature" assumption).

---

## Summary of parameter changes feeding the Fixed-parameters table

| Parameter | Spec default | Stage P decision |
|---|---|---|
| `w_timing` | 1.0 | **0 (field device)** / 1.0 (PLC) — per-target |
| `timing_resolution_ms` | 1 | keep 1 (both targets) |
| `register_tolerance` | 1 | keep 1; `p99_step = 0` at equilibrium on `.20` |
| group operating-phase key | none | add **only** if a run leaves equilibrium |
| connection-rate cap (Stage 2) | — | default ≤ ~200 conn/s (ceiling ≫ that) |
| `sampling_interval_ms` (writes) | 500 | add immediate post-write readback; 100–200 ms during post-test window |
| per-reset cost (Stage 12 budget) | — | ≈ 25 s (after spillway fix; was failing at 76 s) |
| planted behaviors (Stage 12) | ≥3 | exc `03`, exc `02`×2 confirmed; add FC7/17 timeout + malformed disconnect |

## Stage P exit gate

- P1, P2, P3, P5, P6, P7, P8: **complete**, decisions recorded above.
- P4: **complete and passing** after the spillway fix (reset-to-ready ≈ 25 s).
- Spillway BLOCKER: **resolved** (`plc/start_modbus.sh` hardened; all five PLC servers bind;
  full reset reaches a clean baseline).

**Gate verdict:** Stage P is complete and the testbed is healthy and resettable. Stages 0–8
against field device `.20` are unblocked and well-characterized; Stages 9–10 (reset/confirm
loop) are now unblocked too. Recommended first target remains the field device `.20`. Carry
the parameter changes above into the Fixed-parameters table, and still implement the fuzzer's
own black-box readiness gate (R1/R10) rather than relying on the HMI-based reset gate.
