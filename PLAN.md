# PLC Fuzzer — Staged Implementation Plan

Implementation plan for the black-box Modbus TCP fuzzer described in the PLC Fuzzer
design specification (December 1, 2026). This is a planning document only; no fuzzer
code exists yet. The target of development is the local, isolated OpenPLC dam testbed
under `testbed/dam-lab/`.

Status: **not started.** Nothing in this plan has been implemented.

The plan has three layers:
1. **Stage P** — a preliminary, measurement-only characterization of the existing
   testbed that confirms or kills the risky assumptions *before* any fuzzer code is
   written. Its results set concrete parameters and gate later stages.
2. **Stages 0–12** — the build itself.
3. **Known risks & mitigations** — the design tensions found in review, each tied to the
   Stage P check that resolves it and the stage that carries the mitigation.

---

## Context that shapes the plan

Findings from reading the spec against the actual testbed (`testbed/dam-lab/`):

- **Network isolation.** Targets live only on the internal Docker bridge `modbus-lab`
  (`172.28.10.0/24`, declared `internal: true`). No PLC or field-device ports are
  published to the host — only the HMI at `127.0.0.1:8080`. The fuzzer **must run as a
  container joined to `modbus-lab`**; it cannot reach `15020`/`5020` from the host. The
  testbed README already anticipates "a future runner must join this internal network."

- **Two target classes.**
  - OpenPLC native servers at `172.28.10.10–14:15020` (spillway, inlet, temperature,
    supervisor, downstream).
  - Python field devices at `172.28.10.20–23:5020` (reservoir/device, inlet,
    temperature-sensor, downstream-sensor).
  - The spec's example config points at `15020` (a PLC). The field devices have a
    **documented, deterministic register map**, which makes them the better bring-up and
    planted-behavior target.

- **This is a live, coupled, feedback-controlled process, not a quiescent device.**
  The reservoir runs authoritative water-level physics; the OpenPLC runtimes execute a
  50 ms scan cycle and their native masters exchange mapped data about once per second;
  "normal PLC traffic continues during experiments and can overwrite field commands"
  (architecture doc). Consequences that pervade the design: watched registers move on
  their own, a written actuator value is reverted by the controller within ~1 s, and a
  write perturbs the whole coupled simulation. The spec's steady-state baseline and
  register-readback oracle were written for a quasi-static device and must be adapted —
  this is the single biggest source of risk and the main reason Stage P exists.

- **Known field-device behavior** (`testbed/dam-lab/docs/register-map.md`) gives free,
  externally observable behaviors for the evaluation's planted set:
  - IR0 water level, IR1 actual gate (FC04); HR0 gate command (FC03 read, FC06/FC16
    write); DI0 high-water (FC02).
  - Out-of-range gate value → exception `0x03` (Illegal Data Value), no state change.
  - Unknown address or multi-register write beyond the map → exception `0x02` (Illegal
    Data Address).
  - HR0 is the only writable register; FC16 is required even for the single output.

- **Hard-rule tension with reset.** `testbed/dam-lab/scripts/reset_experiment.py`
  verifies readiness via **HMI telemetry**, which the spec forbids from touching scoring
  or selection. The plan keeps the separation: the fuzzer may *invoke* reset as an opaque
  procedure, but its own readiness, baseline, and scoring go strictly through Modbus
  (health request + register readback), never the HMI.

- **Placement.** Build as a **new sibling package** (proposed `fuzzer/` at the repo root),
  not inside `testbed/dam-lab/`, so the testbed stays a clean target. A separate compose
  fragment attaches the runner to the existing `modbus-lab` network.

- **Dependencies.** `pymodbus 3.6.9` is used by the testbed itself. For the fuzzer it is
  allowed **only** as a decode reference / validity oracle and as a measurement client in
  Stage P / tests — never on the fuzzer's send path, per the spec.

### Two decisions to confirm before/at Stage 0

1. **First target.** Recommend developing Stages 1–6 against a **field device** (`5020`,
   deterministic map) and then pointing at a PLC (`15020`). Confirm or override.
2. **Reset coupling.** Plan is to call `reset_experiment.py` but ignore its HMI-based
   readiness and gate on the fuzzer's own black-box readiness. Alternative: drive
   `docker compose` restarts directly and never shell out to that script. Confirm which.

---

## Stage P — Preliminary testbed characterization & de-risking (do this first)

Purpose: measure the testbed so the spec's assumptions are confirmed, adjusted, or killed
*before* committing to the build. Every check is cheap, is run against the live testbed
with a measurement client (pymodbus and/or `tcpdump` — allowed; this is not the fuzzer's
scoring path), and ends in a recorded decision that sets a parameter or changes a stage.
All outcomes land in `fuzzer/assumptions-log.md`. Run Stage P at the default baseline with
no other experiment active.

- **P1 — Golden packet captures.** With `tcpdump` on `modbus-lab` plus a pymodbus client,
  record valid request/response exchanges for every configured FC (1,2,3,4,5,6,15,16) and
  for a known exception (out-of-range HR0 write → `0x03`; unknown address → `0x02`).
  Output: a fixtures set. **This is the input Stage 1's round-trip tests require** — it
  closes the ordering gap where Stage 1 assumed captures that nothing produced.

- **P2 — Register dynamics at rest.** Passively read the candidate watched registers
  (read-only FC03/FC04/FC02) at the intended `sampling_interval_ms` for several minutes
  with **no fuzzing**, across at least one full control excursion (let the level drift
  toward/away from the 90% alarm regime). Compute per-register step distributions.
  Decisions: classify each register as **quiet** (safe oracle) vs **driven** (moved by the
  control loop / physics, weak oracle); set realistic `p99_step` / `register_tolerance`;
  decide whether the group key needs an **operating-phase** dimension (Stage 5). If every
  candidate register is "driven," the register oracle is demoted and `deviation` becomes
  the primary signal — record that explicitly.

- **P3 — Timing jitter floor & scan-cycle structure.** Repeat one valid read many times
  and histogram `response_time_ms`. Decisions: is there usable separation above loopback +
  GIL + scheduler jitter? Is the distribution quantized by the 50 ms OpenPLC scan cycle
  (multi-modal)? Set whether the timing term is **kept, down-weighted, or dropped**
  (Stage 6) and whether `timing_resolution_ms` needs raising above 1.

- **P4 — Reset fidelity & cost.** Reset → baseline → reset again → compare the second
  baseline to the first (times, exception sets, register envelopes). Time the full
  reset + re-baseline cycle. Decisions: confirm reset returns a comparable state (else
  adjust `reset_settle_ms` or strengthen reset); record the **per-reset wall-clock cost**,
  which feeds the evaluation budget realism (Stage 12) and the run loop.

- **P5 — Connection-rate / self-DoS ceiling.** Drive connect→send→recv→close at rising
  rates against one device; find where `disconnect`/`timeout` outcomes begin appearing
  from client TIME_WAIT / ephemeral-port exhaustion or server connection limits.
  Decision: set a **safe maximum connection rate** and the client socket options
  (`SO_REUSEADDR`, linger) used in Stage 2, so the fuzzer does not mislabel its own
  resource exhaustion as a device finding.

- **P6 — FC support map (non-mutating).** Determine which function codes each candidate
  target actually answers using **reads and known-safe probes only**. Design the
  write-quantity limit probe (Stage 3) so it does not mutate persistent state, or runs
  only against a reversible/benign target and has its effect accounted for. Confirm whether
  FC43 is supported at all (OpenPLC may not implement it; field devices implement a narrow
  set). Decision: the profiling procedure for Stage 3, and the real seed set for Stage 7.

- **P7 — Write-revert timescale.** Issue one in-range HR0 write and sample how quickly the
  spillway PLC reverts it. Decision: tune `post_test_window_ms` and set expectations that a
  write's register effect may be transient; informs whether write effects are observable at
  all at the chosen sampling rate (spec's "readback sampling rate" assumption).

- **P8 — Distinct-behavior ceiling & evaluation power.** From P1/P6, estimate how many
  distinct `discovery_signature`s the testbed can plausibly produce. Decision: whether 3
  planted behaviors and 5 repeats give the evaluation enough power to falsify the
  hypothesis, or whether to plant more behaviors / widen the signature or accept a
  qualitative result (Stage 12).

**Stage P exit gate:** `assumptions-log.md` records a decision for each of P1–P8, and the
Fixed-parameters table is updated where a check moved a value. Only then start Stage 0.

---

## Stage 0 — Scaffolding, placement, and the runner's network foothold

- Create package layout:
  `fuzzer/{protocol,transport,observe,baseline,score,generate,select,run,confirm,report,eval}`,
  plus `tests/`, `fixtures/` (from P1), `configs/`, and `assumptions-log.md`.
- Runner Dockerfile + compose fragment attaching a `fuzzer-runner` service to the existing
  `modbus-lab` network (external/named), with no actuator traffic of its own.
- Fix dependency posture: thin hand-rolled encoder on the send path; `pymodbus` only as a
  decode/validity oracle and measurement client in tests. Pin versions.
- **Exit check:** runner container can open a TCP socket to `172.28.10.11:15020` and
  `172.28.10.20:5020`; the host cannot (confirms isolation is intact).

## Stage 1 — Protocol core (pure, no I/O)

- Message model: ordered named fields including explicit derived fields (MBAP length,
  FC15/FC16 byte count), each carrying a value **and** a formula; a `raw` escape-hatch
  field for arbitrary/malformed bytes.
- `normalize` (fills derived fields, enforces device-profile ranges — the **only** place
  validity lives), `serialize` (one honest serializer; computes and repairs nothing),
  `parse` (tolerant decoder → `{well_formed, mbap, function_code, exception_code, data,
  raw}` plus a coarse `response_type` that survives garbage).
- Per-FC encode/decode routines for 1,2,3,4,5,6,15,16 (+ FC43 sub-structure stub for
  profiling). Small, data-driven where possible — code, not one table.
- **Exit check:** round-trip unit tests against the **Stage P1 golden captures**; prove a
  malformed frame (bad length, truncation, trailing junk) serializes byte-exact with no
  repair; decode cross-checked against pymodbus as an oracle. (Note: this verifies only
  that generated *bytes* are correct/reproducible — not that device *outcomes* are
  reproducible, which the live system does not guarantee.)

## Stage 2 — Transport sender + action script

- Action-script interpreter: `connect / send(bytes, optionally split into N TCP segments
  with inter-segment delay) / wait(ms) / recv / send / disconnect`. Sends verbatim; never
  builds.
- Receive loop exactly as specified: read 6 bytes → MBAP length field → read exactly that
  many more → loop until complete or `response_timeout_ms`, capped at `max_recv_bytes`.
- Outcome classifier: exactly one of `complete / partial / timeout / disconnect /
  fuzzer_error`. `response_time_ms` via monotonic clock from send-complete to last byte of
  a complete reply; partial/timeout record elapsed + flag, not a response time.
- **Rate limiter + watchdog (first-class, from P5):** a global cap on connection rate /
  in-flight sockets and appropriate socket options, plus a per-action hard watchdog so a
  hung device cannot stall the loop. Prevents the fuzzer from mislabeling self-inflicted
  resource exhaustion as a device finding.
- **Exit check:** against a live field device, valid FC3 → `complete`; a deliberately
  truncated frame and a segmented frame classify correctly; capture validates framing; a
  sustained batch at the P5 safe rate produces no fuzzer-induced disconnects.

## Stage 3 — Config + startup device profiling

- YAML config loader matching the spec schema (`target / scan / observe / limits / reset`),
  with the Fixed-parameters table (as adjusted by Stage P) as defaults; every constant has
  a defined value.
- Device profile builder by probing: FC43 device identification where supported (per P6,
  may be absent); which function codes the device answers; largest read/write quantity
  actually accepted. **Profiling is non-mutating by construction (P6):** quantity limits
  are found with read probes; a write-limit probe runs only if it can be made
  reversible/benign, and any state it touches is recorded and excluded from the baseline
  window. Profile — not the spec — sets `valid_max` and supported FCs. Where probing is
  impossible, fall back to spec baseline marked **unverified**. Record every spec-vs-device
  disagreement as an observation; never a tool error, never a silent correction.
- **Exit check:** profile a PLC target and a field device; confirm they differ and that
  out-of-range boundary values are still kept for the sweep even when the profile is
  narrower; confirm profiling left no persistent state change that pollutes the baseline.

## Stage 4 — Observation subsystem

- Dedicated **persistent** health channel on a separate socket + readback sampler for
  watched registers across one or more devices, sampled at `sampling_interval_ms`,
  continuing through `post_test_window_ms` after a test.
- **Health-channel resilience:** explicit reconnect logic that distinguishes a stale/own
  socket failure from a genuine device-down condition, so a hard event (3 consecutive
  health failures) reflects the device, not the health socket itself.
- Mark each watched register **quiet** or **driven** per P2; the oracle prefers quiet
  registers and treats driven-register motion with phase awareness (Stage 5).
- Record `missing` explicitly; a missing readback is never treated as "no change."
- **Exit check:** sampler produces the expected series on an idle system; health probe is
  independent of the test socket and recovers from a forced reconnect.

## Stage 5 — Baseline collection, grouping, storage

- `group_key = (device_id, function_code, quantity_bucket, byte_len_bucket, unit_id,
  conn_mode)` with the specified buckets; writes baselined separately from reads.
  **If P2 showed threshold-driven regimes (e.g. the >90% high-water alarm), add an
  operating-phase dimension to the key** so a baseline frozen at one operating point is not
  scored against another.
- Per group: reservoir of ≤1000 response-time samples; set of `(response_type,
  exception_code)` pairs with counts; per-register signed steps → `p99_step` envelope
  (using the P2-informed values).
- Freeze per experiment; `baseline_id = sha1(settings + first-sample-timestamp)` recorded
  in every score. Live controls go to a **separate drift log**; never mutate the frozen
  baseline. `<min_samples_confident` (30) → low-confidence scores.
- Record `timing_resolution_ms` and `register_tolerance` (as adjusted by P2/P3) as the
  scoring floors.
- **Exit check:** baseline histograms are stable/interpretable and groups reach confidence;
  known-normal replays do not score as anomalies. Discrepancies go to the assumptions log.

## Stage 6 — Scoring

- `timing = max(0, (response_time_ms − median_t) / max(IQR, timing_resolution_ms))`
  (slower-than-normal only). **The timing weight follows the P3 decision — keep,
  down-weight, or set `w_timing = 0` — recorded in the assumptions log rather than assumed
  at 1.0.**
- `deviation = 0 if (response_type, exception_code) in group.seen_set else 1` (txn id
  ignored).
- `register = max over watched regs of max(0, (abs(step) − env) / env)`,
  `env = max(p99_step, register_tolerance)`. Driven registers (P2) contribute with caution;
  if all candidates are driven, the register term is down-weighted and the design leans on
  `deviation`.
- `soft_score = w_timing·timing + w_register·register + w_deviation·deviation` (defaults
  1.0 / 1.0 / 2.0, subject to the P2/P3 adjustments above).
- `hard = independent_health_consecutive_failures >= health_fail_consecutive` (3). Own-
  socket disconnect is a **soft** observation, not hard. Hard never folds into soft.
- `discovery_signature = (device_id, exec_status, response_type, exception_code,
  register_bucket)`; `register_bucket = 0 if register==0 else ceil(log2(1+register))`.
- Store all four measures, confidence, `baseline_id`, and signature separately.
- **Exit check:** known-normal control replays → near-zero soft scores; a deliberately
  anomalous request scores as expected.

## Stage 7 — Generation

- Seeds: ≥3 valid messages per configured FC (small / mid-range / at `valid_max`),
  grounded in the P1/P6 real seeds, saved with exact bytes, action order, parameters, and
  labeled outcome. Exception replies kept as observations.
- Methods: single-field sweep over the full boundary table (keeping out-of-range values
  even when the profile is narrower — testing past the device's own limit is the point);
  structured mutation; raw-byte mutation (flip/insert/delete after build, no repair);
  fixed sequence set S1–S5 with reorder / drop / duplicate / inter-message delay
  {0,10,100,1000}ms mutations.
- **Byte-level determinism:** for a given seed + `rng_seed` the generated *bytes* are
  reproducible. Device *outcomes* are not reproducible on this live system; confirmation
  handles that by matching on `discovery_signature`, not on exact replay.
- Each test carries `kind` + `mutation_desc` provenance, even for malformed frames.
- Batch composition: `random_fraction` (15%) fresh random, remaining 85% from corpus +
  sweep.
- **Exit check:** sweep reproduces byte-for-byte across runs for a fixed seed; provenance
  present on every generated test.

## Stage 8 — Selection / corpus / scheduler

- Sort candidates and corpus by (hard, `soft_score`).
- `discovery_weight(sig) = max(0, 1 − times_seen(sig)/discovery_cap)` (cap 20);
  `entry_priority = soft_at_discovery · discovery_weight(sig) · 0.9^times_mutated`.
- Keep `diversity_reserve` (10%) of corpus slots for low scorers; 15% of each batch stays
  fully random.
- **Exit check:** a repeated disconnect signature stops dominating after 20 sightings; low
  scorers still receive slots.

## Stage 9 — Readiness, reset, multi-device rule, run loop

- Black-box readiness: health reply type within `response_timeout_ms`, health value within
  envelope, and all watched registers within envelopes for `readiness_consecutive_ok` (3)
  consecutive samples. **Not** via the HMI. System ready = every observed device ready.
- Reset orchestration wrapping `scripts/reset_experiment.py` as an opaque procedure: run →
  wait `reset_settle_ms` → re-check black-box readiness → retry ≤ `reset_retries` (3) →
  else stop the run, flag the testbed for manual rebuild, label intervening tests
  `uncertain`. Reset wall-clock cost comes from P4 and is budgeted explicitly.
- Enforce one device at a time; any test invalidates every baseline until reset +
  re-verified readiness; reset the whole system and re-baseline before switching devices;
  never carry a baseline across devices.
- Every test records `start_condition` in {ready, uncertain, post_disruption}.
- **Resumable loop:** run state is checkpointed so a crash or the 4-hour boundary can be
  resumed without re-fuzzing completed tests. Guards: `max_tests` / `max_run_minutes`.
- **Exit check:** a disruptive test triggers reset → re-baseline; the readiness gate blocks
  tests from a non-ready system; a killed-and-resumed run continues from its checkpoint.

## Stage 10 — Confirmation

- Trigger when `hard`, or `soft_score >= replay_threshold` (3.0), or in the top
  `replay_top_fraction` (2%) of its batch.
- K=5 paired trials from a reset, ready system: Run A = 5 matching-group controls; Run B =
  the exact test + post-test health and recovery observation. A Run B attempt matches when
  its `discovery_signature` equals the original.
- Status: `confirmed` (≥ M_match=4 of 5 Run B match AND < control_abnormal_limit=2 Run A
  controls abnormal, abnormal = soft ≥ control_band_soft=1.0); `environment_unstable` (≥2
  Run A abnormal — kept, with recovery time); `not_reproduced`; `inconclusive`.
- Record every attempt with signature, health, `recovery_ms`, start condition.
- **Exit check:** a planted behavior reaches `confirmed`; an injected flaky environment
  yields `environment_unstable` rather than a false positive.

## Stage 11 — Records, persistence, reporting

- Implement the four record schemas (test / result / score / confirmation) as append-only
  JSONL under a per-run directory, written durably enough to support the resumable loop
  (Stage 9).
- Per-confirmed-case report: exact bytes and actions, parent chain, result, the four score
  components with the `baseline_id` they used, confirmation status + match count, recovery
  time, start condition. Separate built-in measurements / user-configured observations /
  user judgments. **Never** label a case a vulnerability.
- **Exit check:** a run is fully reconstructable from records; replay re-runs a stored
  action script exactly (bytes identical; outcome not guaranteed identical).

## Stage 12 — Evaluation harness

- Plant ≥3 externally observable behaviors first and verify the pipeline detects them
  before comparing arms. The field-device map supplies ready candidates: exc `0x03` on
  out-of-range gate write; exc `0x02` on unknown address / multi-register write; the
  single writable HR0. **If P8 shows the distinct-signature ceiling is low, plant more
  behaviors** so the comparison has something to separate.
- Arms: guided (sort by hard then soft, power schedule, 15% random) vs random (uniform pick
  from the same generators and seeds, 100% random selection); everything else identical.
- Compare on equal test budget (50000 tests) **and** equal wall-clock (4h), reported
  separately, counting confirmation + control traffic in the cost. A finding = a distinct
  `discovery_signature` with status `confirmed` (count distinct signatures, not requests).
- **Confound control (from review):** the guided arm pursues disruptive tests and so
  triggers more confirmations/resets; using P4's per-reset cost, **report reset and
  confirmation overhead per arm separately and also compare on active-fuzz time**, so the
  arm comparison is not dominated by reset overhead that correlates with the arm.
- **Statistical power (from P8):** 5 repeats over small distinct-signature counts has
  limited power; report mean and spread with that caveat, and treat a null result as
  "not demonstrated here," not "disproven."
- Tune all weights and thresholds on a **separate** seed set, never on the evaluation
  seeds.
- Optional lab yardstick: coverage-instrumented OpenPLC, measurement only, never fed back.

---

## Known risks & mitigations

| # | Risk | Where it bites | De-risk / mitigation |
|---|------|----------------|----------------------|
| R1 | Coupled closed-loop process: watched registers move on their own; writes perturb the whole simulation and are reverted in ~1 s. Register oracle may carry little signal and may produce false "findings" from legitimate physics. | Stages 4–6, 10 | P2, P7 classify quiet vs driven registers, set envelopes, tune `post_test_window`; Stage 6 down-weights driven registers and leans on `deviation`; confirmation's paired Run A controls expose process-driven motion. |
| R2 | Timing signal likely below loopback/GIL jitter and may be quantized by the 50 ms scan cycle. | Stage 6 | P3 decides keep/down-weight/drop `w_timing`; `timing_resolution_ms` raised if needed. |
| R3 | Operating-regime shift (e.g. >90% alarm) makes a single frozen baseline non-representative. | Stage 5 | P2 decides whether the group key gains an operating-phase dimension. |
| R4 | Fuzzer self-DoS (TIME_WAIT / port exhaustion / server conn limits) mislabeled as device finding. | Stage 2 | P5 sets a safe connection rate + socket options; rate limiter + watchdog are first-class. |
| R5 | Reset/confirmation overhead confounds the guided-vs-random comparison and may exceed the 4 h budget. | Stages 9, 12 | P4 measures per-reset cost; Stage 12 reports overhead per arm and compares on active-fuzz time. |
| R6 | Low distinct-signature ceiling → underpowered evaluation. | Stage 12 | P8 estimates the ceiling; plant more behaviors or accept a qualitative result. |
| R7 | Profiling writes mutate state before the baseline exists. | Stage 3 | P6 makes profiling non-mutating; any touched state is recorded and excluded from the baseline window. |
| R8 | Stage 1 needs golden captures that nothing produced (original ordering gap). | Stage 1 | P1 produces the fixtures; Stage 1 now depends on them. |
| R9 | Overclaimed reproducibility on a nondeterministic live system. | Stages 1, 7, 11 | Wording fixed: byte-level determinism only; confirmation matches on signature, not exact outcome. |
| R10 | Persistent health channel can report its own staleness as a device-down hard event. | Stages 4, 9 | Explicit reconnect/disambiguation logic in Stage 4. |

---

## Cross-cutting (from Stage 0 onward)

- **Assumptions log** (`fuzzer/assumptions-log.md`): seeded by Stage P (a decision per
  P1–P8) and updated whenever a later check fails. The spec's 10 assumptions map onto Stage
  P and the stage exit checks — baseline stability → P2/S5; median/IQR/p99 adequacy →
  P2/P3/S5/S6; reset fidelity → P4/S9; timing jitter vs signal → P3/S6; group-key quality →
  P2/S5; signature granularity → P8/S10/S12; threshold scale → S10/S12; TCP framing →
  P1/P5/S2; OpenPLC representativeness → S12; readback sampling rate → P2/P7/S4.
- **Strict black-box firewall:** HMI, telemetry, source, logs, and coverage never touch
  scoring or selection — enforced by construction (the fuzzer package has no HMI client on
  the scoring/selection path), not merely by convention. (Stage P's HMI/pcap use is
  measurement that informs parameters, never a runtime scoring input.)
- **One device at a time**, always from a ready, reset system; never fuzz two devices at
  once.

## Suggested sequencing / milestones

- **M0 (characterize):** Stage P — testbed de-risked; parameters set; assumptions log
  seeded. Gate before any build.
- **M1 (protocol + transport):** Stages 1–2 — can send honest and malformed frames to a
  field device and classify replies at a safe rate (byte-level reproducibility only).
- **M2 (observe + baseline + score):** Stages 3–6 — can profile a device non-mutatingly,
  build a frozen baseline, and score a single test with P2/P3-adjusted weights.
- **M3 (closed loop):** Stages 7–9 — generation + selection + readiness/reset run loop
  end to end on one field device, resumable.
- **M4 (confirm + report):** Stages 10–11 — confirmed findings with full records and
  reports.
- **M5 (evaluation):** Stage 12 — planted behaviors detected, guided vs random comparison
  with overhead accounting and a power caveat.
