---
description: "Implementation and validation tasks for scaling program qualification"
---

# Tasks — Scale program qualification

**Input** [Specification](spec.md) · [Plan](plan.md) · [Research](research.md) · [Data model](data-model.md) · [Validation guide](quickstart.md)

**Prerequisites** Read the [constitution](../../.specify/memory/constitution.md), [qualification](contracts/qualification.md), [operations](contracts/operations.md) and [measurement](contracts/measurements.md) contracts. Paths are relative to the repository root. New files are proposed where named. Reuse existing modules and suites where appropriate.

**Execution** Each checkbox identifies one deliverable. [P] marks independent work in disjoint files within a group. Run regression tests against the control first, verify the intended missing behavior or counterexample, then make them pass. Run all timed tests in isolation. Record populations, uncertainty, correctness and decisions in the indicated evidence files. Keep private inputs, machine-specific logs and temporary controls outside Git. No installation or policy adoption is implied by a passing experiment.

**CPU checkpoint** See [validation](validation.md), the [trial index](trials.md) and [the private workstation decision](device.md). The planned study driver is split across replay, isolated timing, learner flow and recovery tools so a timed trial cannot silently include setup or a different evidence source. The trained writer checks reuse the existing decoder suite. T132–T136 depend on workstation evidence and a decision on what to retain. No live migration or adoption is authorized here.

## Phase 1 — Setup

**Goal** Pin the controls and reserve independent evidence before tuning.

- [X] T001 [P] Pin main `4bc422bd`, study `c8f56d4a`, CPU release build, guest, toolchain, dependency locks, settings and hardware in `specs/011-scale-program-qualification/baseline.md`. Reproduce the existing baseline in `specs/011-scale-program-qualification/quickstart.md` with isolated caches.
- [X] T002 [P] Inventory the paired upload with `specs/011-scale-program-qualification/research.md` joins. Record checksums, distinct and reused populations, the two time windows, inherited obligations, missing fields, warmup overlap and first-current examples in `specs/011-scale-program-qualification/inputs.md`.
- [X] T003 [P] Map producer, reader, CLI, native and Python ownership of each proof, policy, work cursor and recovery root from `crates/oeis-core/src/discovery/continuation.rs` and `src/oeis_learn/state.py` in `specs/011-scale-program-qualification/compatibility.md`. Identify obsolete paths for eventual retirement.
- [X] T004 Verify `specs/011-scale-program-qualification/collect-panel.py` outputs if available against both projection digests, source receipts, guest and policy. Extend `specs/011-scale-program-qualification/inputs.md` with controls present, omissions, later-snapshot bias and deterministic substitutes. Keep unverified samples out of equivalence claims.
- [X] T005 Freeze a reproducible development and unopened holdout manifest in `specs/011-scale-program-qualification/trials.md` for all nine stories. Group related sources and normalized program families to avoid leakage, include rare and adversarial strata, register contrasts, workload weights, practical effects, seeds, AB/BA order, budgets, noise and stopping rules per the [measurement contract](contracts/measurements.md#high-accuracy-comparisons).

**Checkpoint** Every comparison has a pinned baseline, a stated uncertainty and a way to proceed locally when a sample is missing.

## Phase 2 — Foundation

**Goal** Establish independent oracles, explicit policy boundaries, fault injection and accounting before changing work ownership.

- [X] T006 [P] Build deterministic small signed catalogs, collision-heavy layouts, held-out partitions, the six common bindings, the cross-target positives and repeat-free inputs in `tests/fixtures/qualification_cases.py`. Include missing data, equal prompts with different ends and very long lazy sources.
- [X] T007 [P] Add a slow row-by-row verifier in `crates/oeis-core/tests/support/qualification_oracle.rs` using the independent guest interface with explicit fit, source and limit receipts. Compare every visible position, ordinal, stop reason, unknown, weight and exact end without production range or sharing logic.
- [X] T008 [P] Add a fixed-decision driver in `tests/qualification_replay.py` to reproduce solver responses, timeouts, proposal streams, ordered effects, crashes, saves and restarts with deterministic clocks and isolated temporary roots.
- [X] T009 [P] Add hand-calculated overlap, multi-recipient, incomplete-window, double-count, dropped-sample and phase-boundary tests in `tests/test_profile_accounting.py`. Require conservation including residual unknowns.
- [X] T010 Reproduce changed-match default behavior, missing saved settings, inherited detached duties and suppressed solver fallback under pressure in `tests/test_admission_cases.py` and `tests/test_comparison_rates.py`. Verify legal outcomes for direct, guard, full and maintenance separately.
- [X] T011 Port reviewed new-fit defaults from the [study change](https://github.com/grugnog/oeis-learn/commit/5ee62789ba6c130d61a2b797f4d13f027b82a5f1) to `src/oeis_learn/cli.py`, `src/oeis_learn/rewrite.py`, `src/oeis_learn/run.py` and `scripts/run-hip.sh`. Reject conflicting modes, decode historical obligations exactly and preserve quarantine. Leave paused-backlog diagnostics outside production.
- [X] T012 Record admissible fit and deterministic retry intent in `crates/oeis-core/src/discovery/admission.rs` and `src/oeis_learn/run.py`. Remove pressure-driven routing changes. Delay admission until service is possible, preserve already accepted solver duties and verify identical fit routing at fixed responses before creating the direct control.
- [X] T013 Implement stable invocation, request and service identities, monotonic timing domains and cheap independent counters in `crates/oeis-core/src/discovery/ledger.rs` and `src/oeis_learn/timing.py` per [data-model.md](data-model.md#field-constraints) `Service.interval`. Keep optional detail bounded and outside the decision path.
- [X] T014 Extend opt-in collection and joins in `scripts/profile_capture.py` and `scripts/profile_report.py` for opening and closing work, phase changes, observation times, unfinished ages, shared cost, actor capacity and missing coverage. Prove accounting against the hand-calculated cases.
- [X] T015 Build an isolated CPU comparison harness in `tests/qualification_study.py` using the frozen manifest. Preserve raw paired results locally, include cold/warm regimes, CPU quota, steal if available, throttling, RAM and I/O, paired ratios, order medians, whole-run intervals and family sensitivity. Keep tests, compilation and profiling out of timings.
- [X] T016 Verify the independent oracle and driver against unchanged main and the explicit direct control in `tests/test_universal_evaluation.py`. Record intended differences, required comparison work, solver decisions and uncontaminated A/A variance in `specs/011-scale-program-qualification/baseline.md`.

**Checkpoint** Both reference modes are explainable, new direct-only work requires zero comparisons, the standing backlog retains all duties and no measurement changes a decision.

## Phase 3 — User Story 1 — Evaluate a repeated program once (P1, MVP)

**Goal** Reuse compatible work across arrivals and restarts while preserving every independent proof and proposal effect. FR-001–004, SC-001, SC-002, SC-007 and SC-011.

**Independent test** Replay concurrent, mid-commit and later waves of the six programs with new origins, post-miss hits and comparisons on a fresh CPU state. Expect at most six compatible evaluations, complete feedback and zero repeat qualification or rescreening after settlement.

### Tests first

- [X] T017 [P] [US1] Add byte collision, negative index, incompatible guest, split, resource and changed policy tests in `crates/oeis-core/tests/qualification.rs`. Require exact partition and evidence equality against the independent oracle, including empty screens and provisional holes.
- [X] T018 [P] [US1] Add same-batch, cross-batch, cross-worker, post-save, late-join and duplicate delivery waves in `tests/test_qualification_reuse.py` with new origin misses, distinct model versions and different comparison duties.
- [X] T019 [P] [US1] Add conflicting dependency, selective reopening, alternate supplier, prior withdrawal, lost commit response and concurrent settlement races in `tests/test_evidence_ownership.py`. Verify exact prior and resulting support.
- [X] T020 [P] [US1] Add generated uneven layouts, common starts, identical tails, all hits, no hits, non-monotone matches and unavailable inputs in `tests/test_visible_index.py`. Require full masks after origin misses and a complete per-entry oracle.

### Implementation and comparison

- [X] T021 [US1] Extend `crates/oeis-core/src/identity.rs` and `crates/oeis-core/src/discovery/receipt.rs` with validated [data-model.md](data-model.md#field-constraints) `Computation.binding`, `Occurrence.cursor` and `Occurrence.lineage`. Check full framed bytes, including signed semantics, and distinguish retried delivery from a new occurrence.
- [X] T022 [US1] Add the current schema identity, unique work roots, reverse dependency indexes and compatibility checks in `crates/oeis-core/src/discovery/storage.sql` and `src/oeis_learn/compact.py` per [data-model.md](data-model.md#field-constraints) `Evaluation.key` and `Evaluation.revision`. Extend existing evaluations and support current creation and explicit old-format detection.
- [X] T023 [US1] Attach new and restricted occurrence links transactionally in `crates/oeis-core/src/discovery/evaluation.rs` and `crates/oeis-core/src/discovery/mod.rs` per [data-model.md](data-model.md#field-constraints) `Link.scope`. Handle simultaneous creation, leased joins and post-settlement fan-out without a proposal-by-recipient table.
- [X] T024 [US1] Seal versioned, disjoint screen proofs and exact page references in `crates/oeis-core/src/matching/ranges.rs` and `crates/oeis-core/src/matching/evaluation.rs` per [data-model.md](data-model.md#field-constraints) `Screen.partition`. Cover failed and unavailable queries, empty sweeps and unresolved ranges. Validate old offsets before reuse and reconstruct derived indexes after eviction.
- [X] T025 [US1] Share authorized signed inputs and preserve base origin errors, exact matches, scaling and tie order in `crates/oeis-core/src/runtime/pages.rs`, `src/oeis_learn/matching.py` and `src/oeis_learn/evaluation.py`. On attachment score only outstanding origin demands, including positions after misses. Keep negative controls for mismatched grants.
- [X] T026 [US1] Introduce independent source and evidence cursors in `crates/oeis-core/src/discovery/evidence.rs` and `src/oeis_learn/qualification.py` per [data-model.md](data-model.md#field-constraints) `Recipient.coverage`. Resolve openings against current claims, invalidate only changed dependencies and retain predecessor claims and comparisons.
- [X] T027 [US1] Fence one execution lease and idempotent reply per assignment in `crates/oeis-core/src/discovery/work.sql` and `crates/oeis-core/src/discovery/ledger.rs` per [data-model.md](data-model.md#field-constraints) `Lease.token`. Requeue once on loss and ignore stale epochs without hiding new attachments.
- [X] T028 [US1] Apply settlement, multiplicity, active supplier and reversible support changes in `crates/oeis-core/src/discovery/publication.rs` and `crates/oeis-core/src/discovery/membership.rs` per [data-model.md](data-model.md#field-constraints) `Verdict.support`. Preserve restricted links, firsts, later suppliers, repeats, supersession and conflict quarantine.
- [X] T029 [US1] Integrate ordered origin deliveries, pending comparisons, parent updates and acknowledgments in `crates/oeis-core/src/discovery/delivery.rs`, `src/oeis_learn/obligations.py` and `src/oeis_learn/publication.py` per [data-model.md](data-model.md#field-constraints) `Delivery.order`. Test rollback, delayed links and restart on either side of commit.
- [X] T030 [US1] Seal and verify new ownership, dependencies, delivery and pending roots on fresh saves in `crates/oeis-core/src/discovery/continuation.rs` and `src/oeis_learn/evidence_snapshots.py`. Drop all disposable caches between generations and verify identical continuation.
- [X] T031 [US1] Build study-only native order variants in `crates/oeis-core/src/matching/ranges.rs`. Include current, sequential, last then recursive split, collision-ranked, shared endpoints with collision tie breaks and origin-aware ordering. Pin layouts and charge extra mapping or sorting work.
- [X] T032 [US1] Run the [native screen comparison](contracts/measurements.md#three-priority-comparisons) on current and historical projections separately. Report per-entry agreement, actual range reads, build, memory, cold/warm origin and screen times, cache calls, fuel and holdout intervals in `specs/011-scale-program-qualification/screening.md`. Examine slow extremes and retain current order absent a demonstrated gain.
- [X] T033 [US1] Reconcile settled and changing waves against independent per-occurrence execution in `tests/test_shared_execution.py`. Measure unique, repeat, empty, hot and mixed streams with and without origin sharing. Report receipts, actual calls, queue growth, time and marginal storage in `specs/011-scale-program-qualification/sharing.md`.

**Checkpoint** Demonstrate the MVP on disposable fresh state. No existing save is upgraded here.

## Phase 4 — User Story 2 — Remove calculations that do not affect the answer (P1)

**Goal** Remove proven dead loop work with binding-specific proof, direct ordinary qualification and reversible safety controls. FR-005–007, SC-001 and SC-003.

**Independent test** Compare every changed pair over entire required windows, including live and dead loops, nested bounds, signed extremes, eager traps and resource limits. Demonstrate a real saving on discarded-loop families, no accepted wrong or lost returns and targeted revocation.

### Tests first

- [X] T034 [P] [US2] Encode loop counterexamples and boundary fixtures in `crates/oeis-core/tests/simplification.rs`. Include zero trips, pre-reset references, externally live counters, nested increments, altered bindings, signed extrema, illegal conversions and overwritten trapping values.
- [X] T035 [P] [US2] Add equal-budget, higher-budget, partial-window and dual-exhaustion controls to `crates/oeis-core/tests/comparison.rs`. Require comparison past an early mismatch and separate semantic failure, hidden result, recovered return and lost return.
- [X] T036 [P] [US2] Test unchecked direct use, exact reuse, guard-only, explicit full, inherited and maintenance decisions, revoked support, surviving suppliers and repair on restart in `tests/test_rewrite_failures.py`.

### Implementation and comparison

- [X] T037 [US2] Document proof obligations for each candidate rule in `specs/011-scale-program-qualification/loop-proofs.md` against `crates/oeis-core/src/lowering.rs`. Show bound evaluation order, exit values and totality of every erased expression. Have the rule proof reviewed before promotion.
- [X] T038 [US2] Implement conservative loop live-out and back-edge fixed points in `crates/oeis-core/src/simplify/locals.rs`. Include nested dependencies, stores, resets and exit counter reconstruction. Preserve operations whose safety remains unproved.
- [X] T039 [US2] Implement checked binding-aware totality and range proofs for counter increments, bounds, casts, eager operands and lazy branches in `crates/oeis-core/src/simplify/casts.rs` and `crates/oeis-core/src/simplify/branches.rs`. Register versioned rules in `crates/oeis-core/src/simplify/mod.rs` and recheck each new binding.
- [X] T040 [US2] Bind rule trace, version, comparison window, provenance and selected fallback to each occurrence in `crates/oeis-core/src/comparison.rs` and `crates/oeis-core/src/discovery/comparison.rs` per [data-model.md](data-model.md#field-constraints) `Comparison.disposition`. Keep exact reuse distinct from unchecked and fresh work.
- [X] T041 [US2] Integrate quarantine, disable and targeted requalification with `src/oeis_learn/rewrite_failures.py`, `src/oeis_learn/rewrite_metrics.py` and `src/oeis_learn/review.py`. Fence affected evidence and draws, preserve unrelated suppliers and demonstrate repair from a save.
- [X] T042 [US2] Run seeded original-versus-candidate differentials and minimize counterexamples in `crates/oeis-core/tests/simplification.rs`. Include useful-loop controls, maximum valid increments, invalid operations, cross-target bindings, crash and resource cases.
- [X] T043 [US2] Compare each rule alone and combined over every required source position on development and sealed families with `tests/qualification_study.py`. Retain equal higher-budget diagnostics separately. Record whole-worker costs, incidence by source and rule, regressions, recoveries, unresolved cases and rollback results in `specs/011-scale-program-qualification/loop-proofs.md`.

**Checkpoint** Reject semantic changes and lost returns. Retain the original when comparison is inconclusive. Review systematic resource effects separately before adopting any rule.

## Phase 5 — User Story 3 — Resume a heavily backlogged save (P1)

**Goal** Reconcile the installed post-migration store and both restart points without draining or changing the source. FR-008–010, SC-004, SC-011 and SC-013.

**Independent test** Convert an overloaded stopped fixture, interrupt each transition and resume. Match every opening duty and historical result, then train while older work remains. Recover from the predecessor with scratch absent, drain and demonstrate rollback on a different copy.

### Tests first

- [X] T044 [P] [US3] Create a two-generation installed fixture with ordinary and restricted suppliers, 8,193 parked requests, above-cap distinct work, sparse failures, deliveries, guards, partial origins, solver debt, audits, review and repairs in `tests/test_storage_conversion.py`.
- [X] T045 [P] [US3] Add hostile path aliases, live writers, WAL changes, corrupt seals, interrupted chunks, full disk, conflicting overlaps and wrong input digest to `tests/test_storage_boundaries.py`. Require explicit blockers and unchanged input trees.
- [X] T046 [P] [US3] Add ordered learner, pending step, optimizer, model, data order, RNG and attribution equivalence, historical score checks, corrupt-latest fallback and empty scratch to `tests/test_checkpoint_fallback.py`.
- [X] T047 [P] [US3] Verify the proposed inspect, prepare and resume JSON interface, stdout isolation, partial failure handling, progress and help in `tests/test_recovery.py` per [operations](contracts/operations.md#reconcile-the-installed-save).

### Implementation and rehearsal

- [X] T048 [US3] Implement `consolidate --inspect` in `src/oeis_learn/cli.py` and `src/oeis_learn/recovery_inventory.py`. Check stopped ownership, paths, WAL state, both generations, immutable packs, inbox, catalog, settings, current working tail, pins, capacity uncertainty and blockers without modifying the input.
- [X] T049 [US3] Verify existing schema, continuation witnesses and configuration before decoding work in `crates/oeis-core/src/discovery/recovery.rs` and `crates/oeis-core/src/discovery/continuation.rs`. Validate both roots independently and version all new witnesses per [data-model.md](data-model.md#field-constraints) `Transition.roots`.
- [X] T050 [US3] Implement bounded, deterministic claim reconciliation in `crates/oeis-core/src/discovery/consolidation.rs` and register it in `crates/oeis-core/src/discovery/mod.rs`. Verify overlapping positions, permissions, covered spans and source stamps. Classify every old key, preserve incompatible claims and block on unaccounted or conflicting evidence.
- [X] T051 [US3] Map leased and parked requests, old scheduled turns, active and waiting bytes, partial pages, origin delivery, retries and grants in `crates/oeis-core/src/discovery/ledger.rs` and `src/oeis_learn/obligations.py`. Reset stale leases once and keep work beyond the active owner budget serviceable.
- [X] T052 [US3] Preserve outstanding comparison and repair chains, manual authorities, restricted attestations, review inbox and disabled-review state in `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/review.py`. Demonstrate a direct join cannot discharge an old comparison.
- [X] T053 [US3] Implement `--destination` and `--expect` staging in `src/oeis_learn/consolidate.py` and `src/oeis_learn/cli.py` with sealed chunk boundaries, transactionally committed progress, independent resume checks, stderr progress and a versioned ownership report. Refuse aliases, changed sources and unrelated output.
- [X] T054 [US3] Rebuild and independently verify both learner and work generations, manifest, page dependencies and historical readers in `src/oeis_learn/checkpoint_staging.py`, `src/oeis_learn/search_checkpoint.py` and `src/oeis_learn/historical_receipt.py`. Preserve original policies and new activation boundary. Recheck source before sealing.
- [X] T055 [US3] Independently expand the map in `tests/test_evidence_continuation.py` and prove full conservation of ownership, grants, effects and coverage after every interrupted boundary. Reject missing, repeated, conflicting or superseded duties.
- [X] T056 [US3] Rehearse the [private sequence](quickstart.md#planned-private-recovery-exercise) on CPU with `tests/test_evaluation_recovery.py`. Include periodic and clean saves, continued training, new process, previous-point fallback, scratch loss, finite drain and original-build rollback. Record actual peak bytes, time, conflicts and operator actions in `specs/011-scale-program-qualification/recovery.md`.

**Checkpoint** Both restart points and original historical results are independently verifiable. Repeat after later schema changes. A private rehearsal gives no permission to switch live state.

## Phase 6 — User Story 4 — Give promising programs more fuel (P1)

**Goal** Remove redundant retries at equal limits, then increase authorized per-input fuel for promising work while yielding at safe boundaries. FR-011–014, SC-001 and SC-004–006.

**Independent test** Run all four [deep controls](research.md#new-test-above-the-prior-automatic-ceiling) to their exact outcomes with manual tiers off, across interrupted saves. Prove increased entitlement on fixed demands and less repeated work at the same ceiling, including a cheaper sibling.

### Tests first

- [X] T057 [P] [US4] Add table and generated boundary tests in `crates/oeis-core/tests/runtime_contract.rs` for every v1 and v2 threshold, exact 10% remaining, unknown extent, improvement, first support, solved continuation, explicit tiers, overflow, lower-limit reuse and unequal grants.
- [X] T058 [P] [US4] Add the four deep cases and a signed, sparse sibling with independent limits to `tests/test_tiered_qualification.py`. Verify 20,001-pair end, exact mismatch after 20,000, invalid conversion and unresolved exhaustion with no unearned credit.
- [X] T059 [P] [US4] Test interrupted calls versus exhausted grants, yield, replay, missing scratch, changed source, late withdrawal, damaged attempts and deliberate retry of old work in `tests/test_verification_receipts.py`.

### Implementation and comparison

- [X] T060 [US4] Version grant and attempt encoding in `crates/oeis-core/src/runtime/budget.rs` and `crates/oeis-core/src/discovery/codec.rs` per [data-model.md](data-model.md#field-constraints) `Grant.limit` and `Attempt.outcome`. Keep original retry vectors decodable and sparse observations explicit. Never fabricate attempts at skipped tiers.
- [X] T061 [US4] Extend native, worker, checkpoint and historical readers in `crates/oeis-core/src/discovery/evidence.rs`, `crates/oeis-core/src/discovery/continuation.rs`, `src/oeis_learn/evidence_records.py` and `src/oeis_learn/historical_audit.py`. Recompute bounds and validate receipts, missing evidence, policy activation and parked causes.
- [X] T062 [US4] Invoke the authorized ceiling directly in `crates/oeis-core/src/runtime/budget.rs` and `crates/oeis-core/src/runtime/pages.rs`. Protect independent base scoring, memory limits, paired comparisons and entitlement per recipient. Count compatible reuse, physical spend, interruptions and resumed inputs separately.
- [X] T063 [US4] Compare stepwise and direct execution at identical permissions on captured bindings, high indices and yield boundaries in `specs/011-scale-program-qualification/fuel.md`. Verify all terminal answers and retry authority, including steps that returned early and claims sharing a smaller limit. Isolate invocation, publication and restart costs.
- [X] T064 [US4] Implement [prospective grants](contracts/qualification.md#prospective-grants) in `crates/oeis-core/src/runtime/budget.rs` and `src/oeis_learn/qualification.py`. Exercise earlier priority 64× separately from universal deep 128×. Record policy transition, prefix and support witness. Honor manual tiers and inherited rights without lowering a granted amount.
- [X] T065 [US4] Implement cooperative turns in `crates/oeis-core/src/matching/evaluation.rs` and `src/oeis_learn/evaluation.py`. Grow cheap batches, yield expensive turns between calls and persist exact cursor, age and remaining grants in `crates/oeis-core/src/discovery/ledger.rs`. Park exhausted work until relevant conditions change.
- [X] T066 [US4] Bind a separate finite watchdog to the recorded work envelope in `crates/oeis-core/src/workers/supervisor.rs` and `src/oeis_learn/native_workers.py`. Calibrate automatic and manual long calls, test stuck worker replacement and preserve last committed progress. A soft target cannot kill an authorized call.
- [X] T067 [US4] Verify prospective retries and one-pass parked controls through `tests/test_extended_qualification.py`. Run all deep outcomes through real publication, cold restart, learning eligibility and audit replay. Account for maximum authorized fuel per distinct input and actual expenditure independently in `specs/011-scale-program-qualification/fuel.md`.
- [X] T068 [US4] Measure current turns against 500, 250 and diagnostic 100 ms targets on real mixed native calls after sharing. Report cheap throughput, single-call tails, service gaps, repeated work, extra commits and total time with unchanged grants, then raised grants in `specs/011-scale-program-qualification/turns.md`. Investigate disjoint concurrency only if measured single-owner delay remains material and seek review before changing lease semantics.

**Checkpoint** Demonstrate the extra complete qualification and exact late failure, preserving base evidence, old permissions and forward progress of ordinary and expensive work.

## Phase 7 — User Story 5 — Reach more sequences while retaining earlier learning (P1)

**Goal** Allocate service across sequences and within evaluations using separate need, promise and age. Preserve support rules and recurring use of earlier discoveries. FR-015–017, SC-001, SC-006 and SC-012.

**Independent test** Replay a flood of different programs for two familiar entries alongside first-support prospects, scarce improvements and long incumbents. At equal promise and age prefer the shorter prior match. Prove a near-complete incumbent, an expensive sibling and an older cohort all keep progressing.

### Tests first

- [X] T069 [P] [US5] Build a scan-based reference in `crates/oeis-core/tests/discovery.rs`. Cross no history, unknown, zero, short, long and withdrawn priors with live depth, repeated aliases, unequal lengths, unknown ends, changed support and near-completion. Hold age and current promise fixed in preference cases.
- [X] T070 [P] [US5] Generate continuous mixed demand in `tests/test_work_ledger.py` with one hot sequence across many executions, many pages under one execution and rotating eligibility. Check six-claim service, alternating repair/audit, oldest-queue bounds, empty peers, interruptions and restored age.
- [X] T071 [P] [US5] Add recipient-level trace fixtures in `tests/test_profile_collection.py` for overlapping workers, joint calls, a late join, interrupted retry, missing active IDs, phase changes, unfinished waits, dropped samples and double attribution.
- [X] T072 [P] [US5] Test support and donor eligibility, earlier and newly offered cohorts, weighted draws, invalidation between selection and use, repeated opportunity and failed update recovery in `tests/test_training_snapshot.py`.

### Implementation and comparison

- [X] T073 [US5] Maintain a revision-aware ordered prior index in `crates/oeis-core/src/discovery/membership.rs` and `crates/oeis-core/src/discovery/storage.sql` per [data-model.md](data-model.md#field-constraints) `Priority.history`. Track best independent compatible contributors, repair replacements and rebuild from authoritative claims. Compare query plans, update costs and results with the scan oracle.
- [X] T074 [US5] Build a verification-only ranking snapshot in `crates/oeis-core/src/discovery/schedule.rs` per [data-model.md](data-model.md#field-constraints) `Priority.promise`. Compare absolute and proportional historical depth, hold unknown evidence apart, prefer a weak prior on comparable cases and protect current breakthroughs, firsts, scarce improvements and near ends. Refresh at dispatch. No export to edits or fit selection.
- [X] T075 [US5] Implement the [class rotation](contracts/operations.md#pressure-and-service) and durable oldest-eligible order in `crates/oeis-core/src/discovery/schedule.rs` and `crates/oeis-core/src/discovery/work.sql` per [data-model.md](data-model.md#field-constraints) `Service.rotation`. Count successful claims, alternate repair and audit, reclaim vacancies, record skipped blockers and rotate recipients beyond the current page.
- [X] T076 [US5] Add sequence-level effort, active owners and borrowing to `crates/oeis-core/src/discovery/ledger.rs` and `crates/oeis-core/src/discovery/schedule.rs`. Charge each physical interval once with deterministic shared apportionment, preserve protected age and avoid hard rejection, reduced fuel or idle seats when only one entry can run.
- [X] T077 [US5] Seal prior revisions, turn positions, selected decision inputs and charges in `crates/oeis-core/src/discovery/continuation.rs` and `src/oeis_learn/search_checkpoint.py`. Verify post-loss reconstruction, active-seat release and exact scheduling replay given the same recorded observations.
- [X] T078 [US5] Extend `src/oeis_learn/timing.py`, `scripts/profile_workload.py` and `scripts/profile_capture.py` per [sequence profiling](contracts/measurements.md#sequence-profiling). Capture entry identities, previous best, current depth, competitors, service beneficiaries, queue transitions, grants and progress under one run/window clock. Bound optional sampling and report missing detail.
- [X] T079 [US5] Reconcile interval costs in `scripts/profile_report.py` and `scripts/profile_review.py`. Report shared/unknown totals, top one, two and ten concentration, concurrent checks, first and repeat service waits, censored ages, new bests, verified gains and first actual use by support and depth. Validate against synthetic truths and opening/closing counters.
- [X] T080 [US5] Run the [service comparisons](contracts/measurements.md#three-priority-comparisons) in `tests/qualification_study.py`. Recreate A000027/A001477 pressure, swap hot identities, vary demand and isolate binary, prior, promise, rotation and borrowing contributions. Compare both workload and family weights, residual work and waiting tails at fixed grants and fixed learning.
- [X] T081 [US5] Measure first-current progress, protected continuous service, costly continuation and uncertainty on held-out arrivals, then retest selected turns with higher grants in `specs/011-scale-program-qualification/service.md`. Explain conflicting absolute and fractional priors and sensitivity to skew before selecting a policy.
- [X] T082 [US5] Preserve exact full-source membership, donor eligibility and evidence weighting in `crates/oeis-core/src/discovery/learning.rs` and `src/oeis_learn/learning.py` per [data-model.md](data-model.md#field-constraints) `Learning.receipt`. Fence pending withdrawals, revalidate before update and record successful use only once. Verify zero partial or probe credit.
- [X] T083 [US5] Track first offer, sample, confirmed update, last use and recurrence by distinct cohort in `src/oeis_learn/training_snapshot.py` and `src/oeis_learn/discovery_windows.py`. Preserve absence of historical times. Check order, distribution, time-weighted exposure and interruption at update boundaries in `tests/test_learning.py`.
- [X] T084 [US5] Compare existing learner demand with one coalesced opportunity after a productive blocked rotation in `src/oeis_learn/run.py`. Persist the served rotation, avoid idle, failed, duplicate and drain triggers. Report recurrence, displacement, update counts and discovery impact over multiple windows in `specs/011-scale-program-qualification/learning.md`. Keep sampling probabilities unchanged.

**Checkpoint** Report service across all runnable sequences, including unfinished checks. Show age bounds, distinct progress and recurring confirmed use. Keep verification priority separate from search inputs.

## Phase 8 — User Story 6 — Keep intake and publication moving under pressure (P2)

**Goal** Pace admissions by distinct demand, keep solver obligations durable and reduce per-result overhead without changing ordered effects or retention. FR-018–020, SC-001, SC-004, SC-007 and SC-011.

**Independent test** Replay identical blocked heads, releases, response bursts and overloaded waves against one-at-a-time publication. Observe cheaper preparation and prompt wakeups, exact learner and parent order, and closing backlog returning to baseline after settled repeat waves.

### Tests first

- [X] T085 [P] [US6] Add waiter and reservation cases in `tests/test_admission_cases.py` for blocked head reuse, output saturation, retirement, solver debt, subset retry, changed inputs, lost wakeups, stop and resume. Assert no repeated full preparation or queue scan on idle polls.
- [X] T086 [P] [US6] Test regrouping, stale frames, late conflicts, duplicate commits, mixed model versions, ordered eviction ties and withdrawal during commit in `tests/test_publication_updates.py`. Compare every learner input, sample weight and attribution to serial publication.
- [X] T087 [P] [US6] Build fresh, mature, no-repeat, frequent-negative and hot-repeat storage stress tests in `tests/test_publication_queries.py`. Assert indexed point access, accurate charges, bounded decoded caches and dependency-safe eviction.

### Implementation and comparison

- [X] T088 [US6] Replace repeated queue scans with transactionally checked class counts, owner and attachment limits, byte reservations and independent release capacity in `crates/oeis-core/src/discovery/work.sql` and `crates/oeis-core/src/discovery/admission.rs` per [data-model.md](data-model.md#field-constraints) `Capacity.reservation`. Reconstruct against an independent scan on recovery.
- [X] T089 [US6] Preserve one prepared head, fit and solver debt including exact subset retries and wake predicates in `crates/oeis-core/src/discovery/schedule.rs`, `src/oeis_learn/run.py` and `src/oeis_learn/search_checkpoint.py`. Recheck the version before sleeping and admitting. Keep drain, retry, structural-blocker reporting and bounded release capacity usable.
- [X] T090 [US6] Validate compatible groups, evidence and member changes in order before atomic application in `crates/oeis-core/src/discovery/publication.rs` and `crates/oeis-core/src/discovery/delivery.rs`. Tie accounting and acknowledgments to the commit and recover exactly once from failure at each boundary.
- [X] T091 [US6] Integrate batched effects through `src/oeis_learn/publication.py`, `crates/oeis-core/src/retained.rs` and `crates/oeis-core/src/training_seal.rs`. Preserve winner ties, position diversity, cross-target parents, model and optimizer order, withdrawals and pending deliveries. Differential-test random batch partitions.
- [X] T092 [US6] Measure ready-head lookup, reservation, wakeup, batched validation and commit independently and together with `tests/qualification_study.py`. Record preparations per blocked head, utilization, release latency, coordinator cost, durable writes, active backlog and repeated-wave recovery in `specs/011-scale-program-qualification/publication.md`.
- [X] T093 [US6] Enforce shared page and proof pin lifetimes in `crates/oeis-core/src/discovery/objects.rs`, `src/oeis_learn/checkpoint_cleanup.py` and `src/oeis_learn/repack.py`. Preserve all historical outcomes, exact replay, current proofs, both recovery generations and review references through compaction and reactivation.
- [X] T094 [US6] Measure indexed hits and misses, cold and warm costs, marginal bytes per empty screen, unique result and attachment, peak files including WAL, saves, restore and repack in `specs/011-scale-program-qualification/storage.md`. Compare actual integrated work to the small lookup proxy and investigate any full-history scan or multiplied writes.

**Checkpoint** Repeat and low-repeat workloads both advance. Every admission and output is explainable, overload recovers and historical evidence survives.

## Phase 9 — User Story 7 — Detect likely late failures selectively (P2)

**Goal** Determine whether later evidence improves decisions after paying for final reconciliation. FR-021–022, SC-001 and SC-008. Visible screening has its own comparison in US1.

**Independent test** Reconcile each probe variant against exhaustive ordered qualification on true, false, sparse and limited sources through interruption and drain. Reuse-only adds zero speculative guest calls. The first ordered failure, source end, pending gaps and credit agree.

### Tests first

- [X] T095 [P] [US7] Add cases for mismatch followed by agreement, competing earlier failure, geometric and final ordinal collisions, signed holes, short files and resource traps in `crates/oeis-core/tests/qualification.rs`. Compare every prefix and sparse result to the ordered oracle.
- [X] T096 [P] [US7] Test same-answer sharing with unequal grants, wrong binding, stale source, changed window, later exhaustion and comparison obligations in `tests/test_qualification_reuse.py`. Require zero extra calls in reuse-only mode and unchanged sibling authority.
- [X] T097 [P] [US7] Test crash, cancellation, stale reply, interrupted protected gap, manual retry, restart and drain in `tests/test_obligations.py`. Verify the earlier cursor remains live and no provisional result changes learning, edits or solver choice.

### Implementation and comparison

- [X] T098 [US7] Represent compatible later evidence and the remaining ordered debt in `crates/oeis-core/src/discovery/evidence.rs` and `crates/oeis-core/src/discovery/continuation.rs` per [data-model.md](data-model.md#field-constraints) `Probe.observation`. Pin support identity, signed index, source ordinal, attempt, purpose, grant, contradiction and gap boundary independently for each recipient.
- [X] T099 [US7] Add a verification-only compatible lookup in `crates/oeis-core/src/runtime/pages.rs` and `crates/oeis-core/src/matching/evaluation.rs`. Measure hit and miss costs, skip absent observations and never launch a speculative execution on the reuse-only path.
- [X] T100 [US7] Add study policies for the 1,000th pair, last, combination and geometric ordinals after 100 confirmed matches in `src/oeis_learn/qualification.py`. Resolve actual signed indices, deduplicate and skip already covered or invalid targets. Apply only the authority earned at issue.
- [X] T101 [US7] Integrate ordered advancement and protected background reconciliation in `crates/oeis-core/src/discovery/schedule.rs` and `src/oeis_learn/obligations.py`. Bound new demands after a definitive contradiction except mandatory comparisons. Fold contiguous evidence only, preserve age, supersede later witnesses correctly and expose parked debt.
- [X] T102 [US7] Reproduce the 83 selected failures with `tests/qualification_study.py`, then evaluate separate success, non-monotone, short, unknown, sparse and expensive panels. Report A361338 separately and repeat without it, plus unseen source and program families in `specs/011-scale-program-qualification/probes.md`.
- [X] T103 [US7] Compare all variants to ordered qualification on identical arrivals and grants through final drain. Report time to contradiction and settlement, marginal keys beyond the ordered union, lookups, extra and avoided fuel, unresolved debt, true-end costs and impact on other entries in `specs/011-scale-program-qualification/probes.md`. Defer speculative execution if net value is uncertain.

**Checkpoint** Preserve exact ordered conclusions and recoverability in every trial. Only measured gains after deferred work and holdout costs can support selection.

## Phase 10 — User Story 8 — Adapt worker capacity to the workload (P2)

**Goal** Evaluate idle transfers and checker headroom independently at fixed total capacity, retaining manual control and lease safety. FR-023–024, SC-004, SC-009 and SC-013.

**Independent test** Replay checker saturation, a solver burst, then check pressure and a steady period. Observe both transfer directions at full budget, protected minimum service, no duplicated assignments, no churn on pauses and unchanged explicit counts.

### Tests first

- [X] T104 [P] [US8] Add deterministic windows for idle capacity, sustained pressure, saturated budget, missing samples, coordinator GC, blocked storage, delayed replies, cooldown and manual caps in `tests/test_autoscale.py`.
- [X] T105 [P] [US8] Exercise claim races, move acknowledgment, late output, slot reincarnation, lost worker, restart and failed transfer on the real native scheduler in `crates/oeis-core/tests/workers.rs`.
- [X] T106 [P] [US8] Validate integrated seat seconds, comparable windows across moves and explicit configuration boundaries in `tests/test_worker_observability.py`.

### Implementation and comparison

- [X] T107 [US8] Implement the [continuing sizing trial](contracts/operations.md#pressure-and-service) in `src/oeis_learn/autoscale.py` per [data-model.md](data-model.md#field-constraints) `Worker.capacity`. Apply startup sizing first, use sustained clean windows, fill vacancies before borrowing, protect all minima and review limits, skip disturbed observations and require cooldown and reevaluation.
- [X] T108 [US8] Implement fenced idle-only reassignment in `crates/oeis-core/src/workers/scheduler.rs`, `crates/oeis-core/src/workers/binding.rs` and `src/oeis_learn/native_workers.py`. Settle pending replies first, keep worker caches, apply lane changes atomically and recover interrupted handoffs from the last durable owner.
- [X] T109 [US8] Integrate policy identity, total and fixed budgets, restored split and movement reasons in `src/oeis_learn/run.py`, `src/oeis_learn/search_checkpoint.py` and `src/oeis_learn/discovery_windows.py`. Verify existing explicit count precedence and no false configuration changes from movement.
- [X] T110 [US8] Compare fixed, startup and continuing sizing at the existing 16-seat ceiling under alternating and stable arrivals in `tests/qualification_study.py`. Repeat with full budget, stalled work, process loss, recovery and fixed overrides. Verify both directions in `tests/test_worker_recovery.py`.
- [X] T111 [US8] Independently contrast 16, 20 and 24 checker ceilings where total capacity permits. Record seat integration, effective versus requested allocation, waits, service, publisher and memory pressure, solver debt, churn, throughput and coverage in `specs/011-scale-program-qualification/workers.md`. Identify any unresolved accelerator interference and retain startup defaults pending evidence and review.

**Checkpoint** Capacity is conserved during successful and failed moves. Require reproducible useful service gains before recommending new defaults.

## Phase 11 — User Story 9 — Spend exploration effort where it helps (P3)

**Goal** Evaluate policies grounded only in visible evidence at early and mature stages, keeping independent legal sampling available. FR-025–026, SC-001, SC-010 and SC-012.

**Independent test** Replay fixed permitted observations, membership, weights and fit responses with shuffled hidden inputs, probes, costs and pressure. Compare every draw and decision byte for byte. Then compare policy arms by paired seed, active time and equal fitting effort.

### Tests first

- [X] T112 [P] [US9] Add boundary cases for bootstrap, maturity reversal, unavailable parents, independent floor, transfer, ordinary edits, stateful choice and failed second edits to `tests/test_random_proposals.py`. Preserve legal sampling and independent stream replay.
- [X] T113 [P] [US9] Perturb hidden values, priority history, failure position, queue, probe, worker and timing signals in `tests/test_search.py`. Compare proposals, errors, routing, fitting subset, retained parents, donor order, random streams and versions at fixed permissible inputs.
- [X] T114 [P] [US9] Verify shared attribution, distinct success, seeded rediscovery, unseeded and cross-target gains across interrupted generation, subset retries and changed settings in `tests/test_strategy_attribution.py`.

### Implementation and comparison

- [X] T115 [US9] Version the policy, independent stream states, ancestry and retry receipts in `src/oeis_learn/allocation.py` and `src/oeis_learn/search_checkpoint.py` per [data-model.md](data-model.md#field-constraints) `Allocation.streams`. Require explicit activation and replay prior decisions under the recorded settings.
- [X] T116 [US9] Add independent study settings in `src/oeis_learn/allocation.py` and `src/oeis_learn/novelty.py` for the [visible-only arms](contracts/measurements.md#behavioral-experiments). Exercise full bootstrap, reduced mature supply with recovery, increased stateful mutation and rare two-edit attempts. Preserve model, ordinary and transfer opportunities.
- [X] T117 [US9] Integrate legal second-step validation, deterministic fallback, separate ancestors, solver timeouts and versioned fitting with `src/oeis_learn/run.py` and `src/oeis_learn/attribution.py`. Confirm no new signal crosses the verification boundary and a model update cannot split one proposal.
- [X] T118 [US9] Run isolation checks on fresh and mature controls, using verified checkpoints or reproducible CPU substitutes and independently held-back families. Compare each arm alone on paired prefixes and seeds in `tests/qualification_study.py`. Separate search decisions at fixed solver responses from actual solver work.
- [X] T119 [US9] Report paired time and equal fitting effort, attempted and successful fits, solver seconds, first bootstrap, program and structure diversity, unseeded distinct coverage, learning use, pending work and uncertainty by source in `specs/011-scale-program-qualification/exploration.md`. Evaluate supported combinations only after individual evidence. Review any diversity or coverage loss before promotion.

**Checkpoint** Supply and replay guarantees hold across maturity levels. Preserve existing settings on ambiguous evidence. No duplicate training implementation is needed.

## Phase 12 — Integrated acceptance, operations and cleanup

**Goal** Verify the combined path locally, resolve any remaining machine-specific questions in one short command and remove rejected work. FR-027–030, SC-004, SC-007 and SC-011–013 plus all story gates.

### Integration and local validation

- [X] T120 [P] Extend `tests/test_progress_monitor.py` for normal and recovery windows, unknown old fields, each actionable blocker, five inclusive bands, cumulative versus window counts, one-minute refresh, allocation moves and narrow terminals.
- [X] T121 [P] Extend `tests/test_profile_recovery.py` for resumed windows, unsupported metrics, actor loss, changed input rejection, incomplete archives, mismatched duties, short windows and stage isolation. Ensure normal detailed profiling remains usable.
- [X] T122 [P] Add frozen trained-model and device-independent replay checks to `tests/test_writer_variants.py` for CPU, compiled, rust-expanded-graph and triton-fused-graph. Verify consistent encoder/writer version, legal sampling and device data movement independent of unified memory.
- [X] T123 Update `src/oeis_learn/cli.py`, `scripts/monitor-progress.py` and `src/oeis_learn/discovery_windows.py` for [runtime behavior](contracts/operations.md#runtime-behavior). Distinguish evaluations, recipients, attachments, dispositions, current and historical gains, pressured capacity, oldest service, fuel and learning with actionable next steps.
- [X] T124 Recheck runtime, storage and evaluation timings across `scripts/profile-hip.py`, `scripts/profile_storage.py` and `scripts/profile_review.py`. Reconcile active, warmup, save, drain and restart intervals. Compare ordinary counters, detailed capture and instrumentation-off in isolation. Record bias, memory, output bytes and dropped observations in `specs/011-scale-program-qualification/profiling.md`.
- [X] T125 Run the [CPU acceptance matrix](quickstart.md#planned-cpu-acceptance) using `.github/workflows/cpu.yml` and `tests/README.md`. Include locked Cargo workspace, installed wheel/guest, native and launcher checks, isolated xdist, serial recovery, offline AMD compilation and Triton interpretation. Record versions, passes and any limitations in `specs/011-scale-program-qualification/validation.md`.
- [X] T126 Replay matched backlog and direct workloads separately on CPU. Calibrate sustainable load independently, repeat settled waves, exercise overload then relief, low-repeat steady demand, blocked admissions, routine saves and tail drain using `tests/qualification_study.py`. Verify SC-011 with unchanged permissions before testing combined higher fuel and policies. Record intake, updates, age, service and outstanding work in `specs/011-scale-program-qualification/integrated.md`.
- [X] T127 Compare integrated candidate, direct-policy control and promising combinations on held-out families under matched budgets, including actual pause and publication costs. Attribute distinct first-current gains per active hour, first historical, assisted learning, withdrawals, improvements and recurring successful use per SC-012 in `specs/011-scale-program-qualification/integrated.md`. Flag sparse or censored yield claims and explain any enabling trade-off.
- [X] T128 Repeat the complete two-generation upgrade exercise after all schema and policy changes. Include crash injection, invalidation, legacy duty completion, cold replay, historical scoring, maintenance, CLI history and rollback on private copies in `tests/test_installed_evidence.py`. Update `specs/011-scale-program-qualification/recovery.md` with conservation, peak disk and independent restart proofs.

### Device decision and acceptance

- [X] T129 Record the residual question for each story in `specs/011-scale-program-qualification/device.md`. Close all CPU-resolvable comparisons locally. Distinguish installed-state readiness from timing. If no decision depends on device timing, document the reason to skip the benchmark and retain the private pre-cutover integrity check.
- [X] T130 If needed, extend `scripts/profile-hip.py` and `scripts/profile_recovery.py` with the [single resumable comparison](contracts/measurements.md#device-decision) and test on CPU fixtures in `tests/test_profile_runtime.py`. Reuse compatible setup, isolate each arm, verify source and both restart pairs, keep inherited work active, record omissions, retain partial results and check compact archive contents. Otherwise record the skipped experiment in `specs/011-scale-program-qualification/device.md`.
- [X] T131 Present the smallest remaining contrast, copy and conversion costs, storage, command and ETA in `specs/011-scale-program-qualification/device.md` before any workstation request. Use one approved command and upload if needed, targeting six active minutes per arm. Discuss longer work first. Preserve partial evidence. Rehearse on a stopped private copy before any separately authorized installation.
- [ ] T132 Review all nine outcomes and all 30 requirements against the 13 success criteria in `specs/011-scale-program-qualification/decisions.md`. Record adopt, revise or defer per option, uncertainty, costs, adverse cases, fallback, joint gains and open issues. Resolve mandatory failures. Seek maintainer agreement on behavioral changes, retention or cutover before promotion.

### Retirement and release checks

- [ ] T133 Remove superseded per-request sweeps, redundant publication lookups, duplicate grant, ranking and wakeup logic from `crates/oeis-core/src/discovery/ledger.rs`, `crates/oeis-core/src/discovery/schedule.rs`, `src/oeis_learn/evaluation.py` and `src/oeis_learn/run.py`. Inspect every changed production file against the ownership inventory in `specs/011-scale-program-qualification/compatibility.md`. Preserve required historical decoding and original evidence.
- [ ] T134 Remove rejected policies, study-only ordering and sizing variants, temporary drivers, `tests/qualification_study.py`, the one-off `specs/011-scale-program-qualification/collect-panel.py` and expired collection instructions in `specs/011-scale-program-qualification/quickstart.md` after recording reproducible methods and producing commits. Remove obsolete test helpers and stale references. Preserve independent correctness oracles, supported profiling, recovery, fixtures and regression coverage.
- [ ] T135 Update `README.md`, `scripts/run-hip.sh`, `src/oeis_learn/cli.py` help and `specs/011-scale-program-qualification/quickstart.md` for actual configuration, defaults, costs, blockers, one-action restart, manual retry, inspection, preparation, rollback limits and the separate installation decision. Test documented commands on clean disposable states.
- [ ] T136 Audit the final diff for unused flags, dual implementations, stale promises, private data, hidden search signals, dependency changes and unsupported platforms. Repeat complete CPU CI and critical isolated comparisons on the retained path in `specs/011-scale-program-qualification/validation.md`. Recheck links, tests, all story checkpoints and operator instructions before release.

**Checkpoint** One supported production path with required compatibility, no accidental policy changes and a clear disposition for every experiment. Leave any unresolved release requirement visible.

## Dependencies and execution order

| Phase | Requires | Independent progress |
| --- | --- | --- |
| Setup → Foundation | Baseline and approved design | Isolate counters, oracles and fixtures from product work |
| US1 | Foundation | Fresh-state MVP before converting old state |
| US2 | Foundation for proofs, US1 for joined comparison and repair | Develop native proofs alongside ownership work |
| US3 | Foundation for inspection, US1 for conversion | Start inventory and failure fixtures early. Preserve inherited rules independently of US2 |
| US4 | US1 for claims, US3 for inherited retries | Build deep cases early. Compare fixed ceilings before changing grants |
| US5 | US1 for identity, US4 for service boundaries, US3 for restored age | Design service accounting with ownership. Test the scheduler under fixed permissions before joint trials |
| US6 | US1 and US3 for durable effects, US5 for integrated progress | Develop serial publication oracle early |
| US7 | US1, US4 and US5 | Ordered oracle and captured cohort selection can start after foundation |
| US8 | US4–US6 for comparable load | Replay synthetic transitions independently |
| US9 | Foundation for isolation, US1 and US6 for paired policy trials | Keep allocation independent of US7 and US8 decisions |
| Integrated acceptance | All nine checkpoints | Verify mandatory behavior with default fallbacks for deferred experiments |

## Parallel examples

Each row identifies disjoint test authoring after the common fixtures are ready. Serialize native schema work, edits to shared modules, installed-state exercises and all measured trials. Avoid parallel tests sharing a database, profile, output directory, clock, device or timing counter.

| Story | Example independent tasks |
| --- | --- |
| US1 | T017 native oracle cases alongside T018 waves, T019 evidence races and T020 layout tests |
| US2 | T034 bounds alongside T035 comparison windows and T036 quarantine |
| US3 | T044 overloaded fixtures alongside T045 path safety, T046 fallback and T047 CLI |
| US4 | T057 grants alongside T058 deep programs and T059 interrupted receipts |
| US5 | T069 ranking alongside T070 rotation, T071 attribution and T072 learning |
| US6 | T085 reservations alongside T086 grouping and T087 query plans |
| US7 | T095 sparse cases alongside T096 sharing and T097 recovery |
| US8 | T104 sizing alongside T105 native transfer and T106 capacity accounting |
| US9 | T112 legality alongside T113 isolation and T114 attribution |

## Implementation strategy

1. **MVP** Complete T001–T033 and demonstrate one persistent evaluation on fresh CPU state. Use this checkpoint to review identity, saved work, measurement overhead and dominant residual costs.
2. **Incremental delivery** Integrate one tested change at a time. Preserve controls and run the smallest decisive comparisons. Pair each marginal result against its noise and against combined performance before rejecting it.
3. **Acceptance** Complete the integrated gate and decisions before removing trial infrastructure. Keep deployment separate. Any material policy or safety conflict returns to the maintainer for review.
