---
description: "Implementation tasks for Spec 005, device-resident grammar"
---

# Tasks — Device-resident grammar for program generation

**Branch** `005-device-resident-grammar`

[Spec 005](spec.md) · [Plan](plan.md) · [Research](research.md) · [Data model](data-model.md) · [Validation contract](contracts/validation.md) · [Quickstart](quickstart.md)

Each task names its repository-relative implementation or verification path. `[P]`
marks work that can proceed on separate files once the listed prerequisites are
complete. Story phases start with their tests. Use the reference writer and frozen
fixtures to establish expected results. Run the new candidate tests before implementation
to verify they detect the missing behavior.

## Phase 1 — Setup

- [X] T001 Establish the CPU environment from `.github/workflows/cpu.yml` and `specs/005-device-resident-grammar/quickstart.md`. Run the current Rust mask/language checks and Python sampler, search and recovery tests to establish the reusable-mask reference.
- [X] T002 Use `assessment/collector.py` and `tests/conftest.py` to identify a verified model/publication for fixed replay and make a disposable CPU save for recovery tests. Record the reference revision, native vocabulary, build and input digests with the fixture.

## Phase 2 — Foundational prerequisites

- [X] T003 [P] Provide CPU differential fixtures with the settled minimum completion cost from `crates/oeis-core/src/grammar.rs` and the current native mask/step API in `crates/oeis-core/src/binding.rs`. Keep mask and transition expectations independent of the tensor tables. [`Device state.Remaining and minimum completion`](data-model.md#device-state)
- [X] T004 [P] Adapt input preparation from the historical sampler replay into `assessment/replay_sampler.py`. Freeze the ordinary 64-row, partial, singleton, simultaneous-EOS and late-middle-row cases with mixed budgets. Pin the actual weights, model version, device/build, ordered inputs, budgets, seeds and separate search, learning, Torch CPU and device RNG states. [Historical replay](https://github.com/grugnog/oeis-learn/blob/9183b8f900f7f3c5ed9d5bf683a478c65370b4df/assessment/replay_sampler.py) · [`Replay case.checkpoint and weights`, `Replay case.model version`, `Replay case.device/build`, `Replay case.ordered prompt and page identities`, `Replay case.inputs or their digests`, `Replay case.budgets`, `Replay case.fixture seed` and `Replay case.start states`](data-model.md#pending-release-and-replay)

## Phase 3 — US1 · Trust every choice the model can make (P1, MVP)

**Goal** Prove tensor grammar equivalence to Rust on CPU before using it in the sampler.

**Independent test** At each prefix of fixed and seeded examples across budgets
4–128, compare all 37 legal-mask entries and exact probabilities with identical
scores. Verify transitions, first differing choice, EOS and completed text.
[SC-001](spec.md#measurable-outcomes)

### Tests

- [X] T005 [P] [US1] Extend `crates/oeis-core/src/grammar.rs` tests to verify that each legal transition preserves the native minimum-cost update and that EOS alone empties a valid prefix. Exercise exact finish budgets and one-token-too-expensive choices.
- [X] T006 [P] [US1] Write `tests/test_device_grammar.py` for the full budget and vocabulary matrix and every instruction family. Cover interleaved typed declarations, conversions, nested select/if/loop and counter reads, filtered writes and loop ordinals before and after exit, high local and slot ordinals, forbidden PAD/BOS/out-of-range choices, `next` at the last reference and exact completion at budgets 4 and 128. Compare every exact probability and transition, including rejection without mutation. Use fresh Rust prefixes for illegal probes. Suppress an unchosen legal option and require a reproducible first-difference receipt.
- [X] T007 [P] [US1] Extend `tests/test_model.py` to check batched Rust rendering of raw tokens in original-row order, including interleaved declarations and repeated slot references. Reject incomplete, illegal or trailing histories without returning a partial batch.

### Implementation

- [X] T008 [P] [US1] Build fixed-capacity per-row integer/Boolean state and native-ID mask tables in `src/oeis_learn/device_grammar.py`. Validate the ordered vocabulary. Combine top-action masks with typed availability, filtered control and slot ordinals, and minimum-budget guards. [`Proposal batch.real rows` and `Proposal batch.budget`](data-model.md#proposal-batch) · [`Device state.Pending actions and depth`, `Device state.Typed local counts`, `Device state.Active loop count`, `Device state.Slots and reference ordinal` and `Device state.Remaining and minimum completion`](data-model.md#device-state)
- [X] T009 [US1] Implement vectorized advances in `src/oeis_learn/device_grammar.py` using transition tables, tagged loop bodies, incremental minimum cost and bounded writes. Store real tokens by original row through EOS. Guard indices, record sticky faults and leave illegal transitions uncommitted. [`Device state.Pending actions and depth`, `Device state.Typed local counts`, `Device state.Active loop count`, `Device state.Slots and reference ordinal`, `Device state.Remaining and minimum completion`, `Device state.History and length` and `Device state.Active projection and faults`](data-model.md#device-state)
- [X] T010 [P] [US1] Add batched token-history validation and rendering in `crates/oeis-core/src/binding.rs` using `Prefix` from `crates/oeis-core/src/grammar.rs`. Use the original raw IDs, lengths and budgets to check EOS, resolve ordered locals/counters and slots, and return canonical text only after validating the entire batch. [`Proposal batch.budget` and `Proposal batch.original index`](data-model.md#proposal-batch) · [`Device state.History and length`](data-model.md#device-state)
- [X] T011 [P] [US1] Add the differential comparison and reproducible first-difference receipt to `assessment/replay_sampler.py`. Record row, step, raw prefix, budget, attempted token, exact scores, expected and actual masks/probabilities, model identity and RNG state at the mismatch. Verify that the receipt reproduces a deliberately missing legal option. [`Replay case.result` and `First-difference receipt`](data-model.md#pending-release-and-replay) · [Receipt contract](contracts/validation.md#receipts)
- [X] T012 [US1] Run the Rust minimum and language tests and `tests/test_device_grammar.py` and `tests/test_model.py` through the CPU quickstart. Record complete budget/family coverage and zero unexplained differences before starting sampler integration. [CPU validation](quickstart.md#cpu-validation)

## Phase 4 — US2 · Resume a search without changing its course (P1)

**Goal** Preserve the reference draw schedule, page releases, model versions and
durable recovery points when switching the writer.

**Independent test** Compare reference repeats and candidate draws on the same
device. Then save after one page release and a fixed optimizer update, switch
writers in each direction, and compare all buffered releases and the first fresh
batch against uninterrupted continuations. Exercise rollback and unsafe failure
from an existing save. [SC-002 and SC-003](spec.md#measurable-outcomes)

### Tests

- [X] T013 [P] [US2] Write sampler replay tests in `tests/test_writer_replay.py` using the frozen cases in `assessment/replay_sampler.py`. Compare two reference runs and actual candidate multinomial draws, including forced single-choice draws, raw tokens and canonical programs by original row, EOS positions, logical counts, final RNG states and the next draw. Check exact live scores and probabilities along with the reference row order, shape and valid attention extent at each step.
- [X] T014 [P] [US2] Extend the buffered-page fixtures in `tests/test_search.py` to save after one release and a real controlled optimizer update. Compare uninterrupted continuation with both restart directions using the same worker completions. Assert each older-version page releases once in order and the first fresh batch uses the updated weights. Use direct candidate invocation in CPU fixtures and the existing CPU reference entry point for ordinary runs.
- [X] T015 [P] [US2] Add fault and rollback cases in `tests/test_recovery.py` for unsupported input, a recoverable error after sampling starts, and an unsafe device error. Require the reference continuation from identical inputs/state or a successful reopen from the last complete save. Assert that no partial batch reaches verification, no work gets duplicate credit and prior discovery evidence still verifies. Cover an existing save opened by the original CPU writer. [Operator interface](contracts/validation.md#operator-interface)

### Implementation

- [X] T016 [US2] Add the bounded multi-step driver in `src/oeis_learn/writer.py`. Enqueue up to the smallest live minimum completion cost in each group using the existing eager decoder, K/V slices, masked softmax and multinomial calls. Read one completion/fault/bound packet at a boundary, compact survivors in original order with `DecoderCache.keep_rows`, and validate one final history transfer in Rust. Bind the cache to the invocation and joint model version. Expose raw histories for both writers at the replay observation points. [`Proposal batch.encoded memory and padding`, `Proposal batch.joint encoder/writer version`, `Proposal batch.original index` and `Proposal batch.ordered active indices`](data-model.md#proposal-batch) · [`Device state.Remaining and minimum completion`, `Device state.History and length` and `Device state.Active projection and faults`](data-model.md#device-state) · [`Pending release and replay.cache`](data-model.md#pending-release-and-replay)
- [X] T017 [US2] Add the failure boundary in `src/oeis_learn/writer.py`. Route unsupported inputs to the reference before draws and report the reason. Stage output and decode counts until validation succeeds. On recoverable faults restore pre-sampler Torch CPU and device RNG and retry the Rust writer with the identical encoded inputs and already drawn budgets. Surface unsafe faults so the coordinator can exit at the previous complete save. [`Proposal batch.budget`](data-model.md#proposal-batch) · [`Pending release and replay.pre-sampler RNG state`](data-model.md#pending-release-and-replay)
- [X] T018 [P] [US2] Add `--writer-backend {reference,device}` to the run parser in `src/oeis_learn/cli.py` with `reference` as default. Use the `writer_backend` argument for coordinator integration and cover the supported selections. [Operator interface](contracts/validation.md#operator-interface)
- [X] T019 [P] [US2] Wire `writer_backend` into `src/oeis_learn/run.py` and report the requested and actual backend and fallback cause, including a device request on CPU. Keep the runtime choice and scratch transient, persist buffered pages with their origin version through the existing schema, and exit on unsafe failure without saving the advanced cursor. Release validated proposals for their original catalog entries and prompts through the existing page path. [`Proposal batch.catalog entry`, `Proposal batch.prompt`, `Proposal batch.page position` and `Proposal batch.output`](data-model.md#proposal-batch) · [`Pending release and replay.(prompt, program) pages` and `Pending release and replay.proposal_version`](data-model.md#pending-release-and-replay)
- [X] T020 [US2] Run `tests/test_writer_replay.py`, `tests/test_search.py` and `tests/test_recovery.py` on CPU. Verify exact same-device draws, both writer switches, the first fresh batch, safe fault recovery and reference compatibility with existing checkpoints and archives. Preserve the parity and recovery results for the workstation gate.

## Phase 5 — US3 · Decide whether to switch on the workstation (P2)

**Goal** Deliver one resumable comparison command and a reproducible decision
from HIP correctness, decoder timing and full discovery evidence.

**Independent test** On disposable copies, prove multiple device choices between
host waits and a favorable warmed median time/token. Recompute all-source rates
from alternating matched discovery windows and verify every clean save/reopen
and adoption criterion from the review archive. [SC-004 and SC-005](spec.md#measurable-outcomes)

### Tests

- [X] T021 [P] [US3] Write CPU contract tests in `tests/test_validate_005.py` for pinned inputs, interruption and receipt reuse, restart of a partial timed pair on two new clones, source preservation and offline recomputation. Cover the exact 2%/reference-spread boundaries, a nonpositive pair, missing evidence, unexpected fallback, new worker failure and a failed clean publication. Distinguish incomplete evidence from a measured failure.
- [X] T022 [P] [US3] Extend `tests/test_trace_hip.py` with decoder trace fixtures that distinguish completion waits and implicit framework synchronization from independent final transfer and harness fences. Verify logical wait counts, copy direction/bytes and consecutive choices between waits against known events.

### Implementation and validation

- [X] T023 [P] [US3] Instrument `src/oeis_learn/writer.py` and `src/oeis_learn/timing.py` for logical decoding waits, including completion and terminal checks, choices per group and compaction work. Separate final history copies and use ROCm diagnostics for physical syncs and kernel launches by live width. Measure peak scratch with the allocator statistics in a diagnostic pass. Keep timed runs free of added per-token synchronization. [Fixed timing contract](contracts/validation.md#fixed-correctness-and-timing)
- [X] T024 [P] [US3] Add verified HIP fixed replay and whole-call timing to `assessment/replay_sampler.py`. Run same-device choice, real-draw, switch and fault checks before timing. Use separate diagnostics to price fixed-capacity grammar storage and compaction by live width, and to compare eager integer grammar with grammar-only `torch.compile` when supported. Record first-use cost, graph breaks and recompiles. Check exact replay for each eligible variant, then pin one before the five warmed alternating pairs. Time through final Rust rendering with fences only at timing boundaries. Report ordinary, partial, singleton and lone-survivor cases separately. [Fixed timing contract](contracts/validation.md#fixed-correctness-and-timing)
- [X] T025 [P] [US3] Adapt `scripts/profile-hip.py` to run ordinary reference/device windows with the same saved settings and private starting copies. Use `src/oeis_learn/discovery_windows.py` for all-source submission and active-time deltas including in-session pauses and saves. Retain raw endpoints, optimizer updates, first qualified IDs per active hour and per million submissions, sampler time per decoded token, worker failures and timeouts. Use `verify_ending_bundle` and check clean exit and reopen for every accepted arm. [Discovery measurement contract](contracts/validation.md#discovery-windows-and-decision)
- [X] T026 [US3] Implement the resumable controller in `scripts/validate_005_hip.py` using `assessment/validation_progress.py` and the source pin, lock and receipt patterns in `scripts/validate_requalification_hip.py`. Pin source, catalog, build/image and settings, use read-only inputs and private arm copies, validate stage receipts by identity and hashes, and retain interrupted attempts. Check source/catalog seals on resume and after validation. [Operator interface](contracts/validation.md#operator-interface) · [Receipt contract](contracts/validation.md#receipts)
- [X] T027 [US3] Wire the gate sequence and offline verdict into `scripts/validate_005_hip.py`. Require HIP parity/recovery, trace-confirmed fewer round trips per decoder step with at least two successive choices between waits, and a favorable median time/token over five warmed pairs before running at least three full discovery pairs in alternating order. Require every pair's gain above zero and median gain strictly above both 2% and reference spread. Apply the failure gate, including worker-recorded bounded solver timeouts. Keep every attempt and package the endpoints and reasons in `result.json` and one compact `review.zip`. [Decision contract](contracts/validation.md#discovery-windows-and-decision) · [Receipt contract](contracts/validation.md#receipts)
- [X] T028 [US3] Add `scripts/validate-005-hip.sh` as the single workstation entry point using the pinned worktree/image pattern in `scripts/validate-004-hip.sh`. Accept source/catalog/output overrides, reuse the verified pin on resume, run one arm at a time and defer device measurements when the workstation is busy.
- [X] T029 [US3] Rehearse the controller on CPU with `tests/test_validate_005.py`, `tests/test_trace_hip.py` and the focused quickstart tests. Use simulated arms to interrupt and resume the same invocation, check receipt reuse and source seals, and recompute both a passing and a keep-reference report offline. Run the full CPU suite and isolated-wheel smoke check in `.github/workflows/cpu.yml` before HIP validation.
- [ ] T030 [US3] Pin the stopped publication/catalog, available quiet workstation window and the declared settings, warm-up and timing schedule from `specs/005-device-resident-grammar/quickstart.md`. Run `scripts/validate-005-hip.sh` once, using the same command for any resume. Retain the compact archive and distinguish a complete negative result from an interrupted or missing measurement.

## Phase 6 — Polish and cross-cutting acceptance

- [X] T031 Align `specs/005-device-resident-grammar/quickstart.md` with the supported flags, CPU checks and single workstation command. Document how to verify the review archive and reopen the existing save with the reference writer.
- [ ] T032 Recompute the report from the retained receipts using `scripts/validate_005_hip.py` and check it against `specs/005-device-resident-grammar/contracts/validation.md`. Verify input seals and existing checkpoint/archive compatibility. Record the per-criterion verdict and keep the reference default pending any separately approved adoption.

## Dependencies and execution order

| Checkpoint | Prerequisites | Evidence |
| --- | --- | --- |
| Setup and foundation | T001–T002 before T003–T004 | Verified native reference and pinned CPU/replay inputs |
| US1, T012 | Foundation, then T005–T007 before T008–T011 | SC-001 on CPU and a reproducible deliberate mismatch |
| US2, T020 | T012, then T013–T015 before T016–T019 | FR-004–006 and CPU SC-002/003 sampler, resume and fault evidence |
| US3, T029–T030 | T020, then T021–T022 before T023–T028 | CPU launcher rehearsal, HIP SC-001–003, SC-004 before live-copy SC-005 windows |
| Final acceptance, T031–T032 | T030, including a report when a gate stops the run | Offline decision, verified receipts and operator instructions |

The dependency chain is **setup → foundation → US1 CPU parity → US2 replay and
recovery → US3 workstation evidence → final review**. A failed or incomplete
gate yields a report with the reason and a keep-reference decision.

### Parallel execution examples

- **Foundation** After setup, T003 prepares the Rust diagnostic surface while T004 prepares frozen replay cases.
- **US1** T005, T006 and T007 write tests in separate files. After they are defined, T008, T010 and T011 can build the tensor initialization/mask, Rust renderer and replay receipt in parallel. T009 follows T008 and T012 joins them.
- **US2** T013, T014 and T015 can add fixed-draw, checkpoint-switch and fault tests in parallel. After T016 and T017, T018 and T019 can implement the agreed CLI and coordinator interface on separate files.
- **US3** T021 and T022 build independent test fixtures. Afterward T023, T024 and T025 can prepare sampler instrumentation, fixed replay and discovery windows in parallel. T026 and T027 join the evidence paths before the CPU rehearsal. Run the workstation arms serially.

## Implementation strategy

**MVP** Complete T001–T012. The CPU differential harness proves legal-choice
coverage, typed transitions, exact probabilities and rendering before the device
grammar enters routine sampling.

**Incremental delivery** Complete US2 to prove exact draw and continuation
compatibility with the opt-in backend and reference recovery. Rehearse the US3
controller on CPU, then run the single HIP command. Advance to the long
discovery windows only after HIP correctness and fixed timing pass. Use the
final report to recommend a switch only when all five success criteria pass.

| Requirements | Verification |
| --- | --- |
| FR-001, FR-002, FR-007 | T005–T012 on CPU, T013/T020 for real draws, T024/T030 on HIP |
| FR-003 | T016 group scheduling, T022–T024 trace and fixed timing, T030 SC-004 |
| FR-004–006 | T013–T020 for row/version order, legacy resume and failure safety, T024/T030 for HIP replay |
| FR-008 | T021, T026–T030 and T032 for sealed inputs, interrupted/resumed validation and reproducible results |
| FR-009 | T024–T025 and T027–T032 for per-token time, all-source active rates, clean restart and the adoption decision |

## Implementation evidence

The CPU differential run covered 6,237 prefixes and 230,769 probability checks
with exact agreement. Both writer switch directions and failure recovery passed
on CPU. The Rust workspace suite, CPU regression sweep with isolated-wheel
canary reruns, installed-wheel smoke test and simulated workstation
receipt/review checks passed.

T030 and T032 require the Strix Halo workstation and its retained review archive.
The Cloud checkout has no HIP device. The CPU preflight records that case as an
incomplete comparison and retains the reference writer.

## Phase 7: Convergence

The review of `6f892995` found 15 high-priority tasks (T033–T047) and four medium-priority tasks (T048–T051). Complete these before the workstation run in T030 and the independent review in T032. Keep `reference` as the default.

- [X] T033 [US3] Open the verified, stopped `/source` pin immutably in `scripts/validate_005_hip.py` for both `saved_status` and `read_model` in `assessment/replay_sampler.py`. Exercise a closed WAL-mode archive with no sidecars on a read-only mount in `tests/test_validate_005.py`. Require successful replay preparation without creating files and retain rejection of a nonempty source WAL per T004, T026, FR-008 and SC-002 (partial)
- [X] T034 [US3] Bind `assessment/replay_sampler.py::read_model` to the selected head receipt before loading either writer. Compare the compact companion’s publication and weights with that generation, checkpoint, catalog and model version, then check the replay identity against the manifest. In `tests/test_writer_replay.py` put a valid older export at the head filename and require rejection or verified extraction from the pinned bundle per T002, T004 and FR-008 (contradicts)
- [X] T035 [US1] Run the forbidden-transition probes from `tests/test_device_grammar.py` in the HIP checks in `assessment/replay_sampler.py` as well as on CPU. Use fresh Rust prefixes for PAD, BOS, out-of-range IDs, tight budgets, exhausted references and active counters. Verify the sticky fault, unchanged stack, counters and history, and no published program. Record rejection counts alongside the full budget and family matrix per FR-001, FR-002, US1/AC3 and SC-001 (partial)
- [X] T036 [US1] Make the first difference reproducible across `check_grammar`, `observed_case` and `compare_draws` in `assessment/replay_sampler.py`. Preserve the case, row, pre-step prefix, remaining budget, model, pre-draw RNG, proposed token, scores and both outcomes even when status, live order, rendering or fallback diverges. Exercise a transition fault and a real-draw mismatch through serialized receipts in `tests/test_device_grammar.py` and `tests/test_writer_replay.py` per FR-007, T011 and T013 (partial)
- [X] T037 [US2] Give `assessment/replay_sampler.py::check_resume` an independent uninterrupted reference and a reference-to-reference restart from identical initial state and controlled completions. Observe budgets and raw histories during generation without changing saves. Verify the actual backend on both sides of the save. Compare ordered page releases and fresh work by entry, prompt, program, version and counts, plus optimizer state, RNG streams and next draw. In `tests/test_search.py` detect a fallback during initial decode and a page dropped before the save per FR-004, FR-005, SC-002 and T014 (partial)
- [X] T038 [US2] Extend `assessment/replay_sampler.py` and `tests/test_recovery.py` to exercise failure through the run entry point on disposable copies with existing sealed discoveries. Inject a recoverable rejection and an unsafe error after draws, verify the exact retry or unchanged complete checkpoint, then restart with the reference and compare the continuation, verification submissions, prior seals and discovery credit. Include the CPU reference reopen and HIP recovery receipts in the checks stage per FR-006, SC-003, T015 and T024 (partial)
- [X] T039 [US3] Make a nonzero checks exit or explicit failure override successful subcheck flags in `scripts/validate_005_hip.py::run_stages` and `assessment/sampler_validation.py::decision`. Stop before timing, retain the exit reason and reject adoption on review. Test a checks process that writes four passing flags and then exits 139 in `tests/test_validate_005.py` per FR-008, SC-005 and T027 (contradicts)
- [X] T040 [US3] Journal each completed arm and its failures, fallbacks, endpoints and publication outcome before starting its partner in `scripts/validate_005_hip.py`. Include earlier attempts in `review.zip` and retain measured disqualifications in `assessment/sampler_validation.py` across retries. Test a worker timeout in arm one followed by an interrupted arm two and a clean rerun on two fresh clones. The earlier timeout must still keep the reference per FR-008, FR-009, SC-003 and SC-005 (contradicts)
- [X] T041 [US3] Derive consecutive choices and logical waits from ordered choice and synchronization events in `src/oeis_learn/writer.py`, `assessment/replay_sampler.py` and `assessment/sampler_validation.py`. Coalesce calls serving one decision, split groups at hidden waits, retain the terminal check and separate setup, final copies and fences. Report the observed distribution and use its maximum in the gate. In `tests/test_trace_hip.py` reject a scheduled group of four interrupted after every choice even when the reference has more waits per FR-003, SC-004 and T022 (partial)
- [X] T042 [US3] Freeze the effective history roots, tested-cache inputs and visible-index reuse policy used by `scripts/profile-hip.py` in `scripts/validate_005_hip.py`. Keep output disjoint from these inputs, use the same sealed starting data for every arm, and record and recheck their identities on resume and exit alongside the source and catalog. Test changed history paths, modified cache bytes and interruption in `tests/test_validate_005.py` per FR-008, T025, T026 and the plan’s matched discovery windows (partial)
- [X] T043 [US3] Check that the selected HIP device is idle before launching diagnostics or timed arms in `scripts/validate_005_hip.py`. Account for other workloads and outstanding validation containers across restarts. Defer with an incomplete receipt if the device is occupied or cleanup is unresolved. Test a busy device with a free validator lock and an idle retry in `tests/test_validate_005.py` without stopping another workload per FR-008 and T028 (missing)
- [X] T044 [US3] Validate each stage’s schema, dependency identities and persisted output hashes in `scripts/validate_005_hip.py::Receipts` before reuse. Check the actual trace and retained arm records in addition to `payload.json`, include the controller helpers that affect the run, and invalidate dependent receipts when an input fails validation. In `tests/test_validate_005.py` delete a trace, alter an endpoint and change a dependency while retaining the old payload. Preserve the prior attempts and reuse unaffected checks per FR-008, SC-003 and T026 (partial)
- [X] T045 [US3] Distinguish unavailable evidence from measured failures consistently in `scripts/validate_005_hip.py` and `assessment/sampler_validation.py`. Preserve the original timeout or missing-output reason before comparing identities, and retry incomplete traces on resume with the same command. In `tests/test_validate_005.py` cover a fixed timeout with no identity, a trace missing required events and a measured negative result that remains final per FR-008, US3/AC2 and T027 (contradicts)
- [X] T046 [US3] Require detailed correctness and fixed timing evidence in `assessment/sampler_validation.py` and `scripts/validate_005_hip.py::review`. Check the frozen case order, seeds and start states, grammar coverage, deliberate omission, reference repeats, candidate outputs, switch and fault receipts, trace and pinned variant. Retain per-case work, output digests and times through all five pairs. In `tests/test_validate_005.py` reject bare success flags, zero prefixes, missing tail cases and unequal timed program hashes per SC-001 through SC-004, T004, T024 and T027 (partial)
- [X] T047 [US3] Validate all six discovery arms against the same manifest in `assessment/sampler_validation.py` and `scripts/validate_005_hip.py`. Check opening identity, effective workload settings, writer use, warm-up and active duration, publication advancement, clean exit and matching final bundle and reopen receipts. Recompute review status and attempt counts from evidence. In `tests/test_validate_005.py` reject different pins across pairs, unequal worker pools, a short window, a missing backend sample and a wrong reopened digest per FR-009, SC-005, T025 and T032 (partial)
- [X] T048 [US3] Attribute the first `decode_step` after each boundary to its new live width in `src/oeis_learn/writer.py` before starting that work. Include it in host timing, attribute asynchronous copies to the initiating API calls, and retain compaction bytes and time by width, grammar scratch and compiler recompile costs in `assessment/replay_sampler.py` and `assessment/sampler_validation.py`. Test a width change down to one row in `tests/test_trace_hip.py` without adding synchronization to timed calls per T023, T024 and SC-004 (partial)
- [X] T049 [US3] Report measured-window deltas and rates per active hour and per million all-source submissions for updates, worker failures, timeouts and first qualifying IDs in `assessment/sampler_validation.py`. Keep whole-arm failures for disqualification separately. In `scripts/validate_005_hip.py` retain pause, publication and lifecycle timings and test failures during warm-up, measurement and final drain plus an in-window save in `tests/test_validate_005.py` per FR-009, SC-005 and T025 (partial)
- [X] T050 [US3] Exercise `scripts/validate-005-hip.sh` through the real controller on CPU with simulated device and container calls in `tests/test_validate_005.py`. Handle malformed SQLite input, missing legacy settings without a verified default, interrupted setup and rejected resume in `scripts/validate_005_hip.py` with an actionable incomplete report. Preserve the previous verified review, recheck sealed inputs and prove that repeating the command resumes safely. Rerun the CPU workflow and isolated-wheel smoke check before T030 per FR-008, SC-003, T021 and T029 (partial)
- [X] T051 [US3] Update `specs/005-device-resident-grammar/quickstart.md` with workstation dependencies, history and cache inputs, the focused trace test, how to distinguish incomplete and failed reports, and a rollback example that preserves worker counts, deadlines, batch sizes, transfer and matching settings. Check the example against `src/oeis_learn/cli.py` and `scripts/run-hip.sh` and link the guide from the workstation section of `README.md` per US2/AC3, FR-006 and T031 (partial)

### Convergence evidence

The CPU rehearsal covers read-only replay preparation, first differences from
real draws and transitions, independent checkpoint controls, and retry and
restart through the coordinator. The shell rehearsal runs the workstation
controller with simulated HIP containers. It verifies interrupted setup and
arm recovery, sealed-input checks, raw receipt verification and offline
recomputation of the review. The physical-device preflight on the CPU checkout
recorded an incomplete measurement. T030 and T032 still require the Strix Halo
window and its independent review.
