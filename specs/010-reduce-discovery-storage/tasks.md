# Tasks — Reduce discovery storage

Follow the [plan](plan.md), [storage lifecycle](contracts/storage.md),
[Rust boundary](contracts/native.md) and [measurement contract](contracts/measurement.md).
All paths start at the repository root. New files are created by their named
tasks. `[P]` permits parallel work on disjoint files once prerequisites
are complete. Run the tests for each phase against its control before
changing behavior. Keep production defaults until the relevant gates pass.

## Phase 1 — Setup

- [ ] T001 Pin reference and candidate revisions, installed wheel identities, compiler, catalog, seeds, CPU/HIP settings and volume layout in `specs/010-reduce-discovery-storage/baseline.md`.
- [ ] T002 [P] Add deterministic repeated, unique, skewed, legacy and mixed fixture generators in `tests/fixtures/storage.py` with independent expected occurrence counts.
- [ ] T003 [P] Restore the Spec 009 paired driver as a test-only harness targeting the selected coordinator in `tests/fixtures/storage_replay.py`. Freeze traces and equal-work boundaries.

## Phase 2 — Foundations

- [ ] T004 Capture canonical legacy and current golden exports in `tests/fixtures/storage_oracle.py` including event order, all original fields, missing values, scopes, identity bytes and next learner state.
- [ ] T005 [P] Validate the independent reference, unmodified training roots and direct WASM oracle in `tests/test_storage_parity.py`. Test deliberately changed inputs and re-ordered arrivals.
- [ ] T006 [P] Add the paired timing and high-water collector in `scripts/profile_storage.py` with independent calibration, process-tree CPU, replay counts, save tails and raw observation export.
- [ ] T007 Run reference/reference pairs and held-out fixture checks. Freeze workload counts, strata, noise and sample sizes in `specs/010-reduce-discovery-storage/baseline.md` before candidate timing.

**Checkpoint** The oracle must detect a missing occurrence, a changed
failure and an extra credit. Timing must resolve the declared margin.

## Phase 3 — US1 · Know whether the run will fit · P1

**Goal** Give the operator a safe, useful forecast before committing to
a long rebuild. **Independent test** Compare a normal, a skewed and a
space-limited fixture to actual per-volume peaks (FR-001–002, SC-001).

- [ ] T008 [P] [US1] Test inode sharing, sparse files, residuals, sidecars, external roots, distinct volumes and real allocation in `tests/test_profile_accounting.py`.
- [ ] T009 [P] [US1] Test skewed samples, uncertain estimates, reserve crossings, low space during sorting or restore, clean cancellation and timing-independent receipts in `tests/test_migration_capacity.py`.
- [ ] T010 [US1] Extend `scripts/profile_report.py` and `scripts/profile_capture.py` for device, category and work cuts following [data-model.md](data-model.md#capacity) `Capacity.scope`, `Capacity.bytes` and `Capacity.work`.
- [ ] T011 [US1] Add stopped table, index, free-page and repeated-field analysis with a fallback when dbstat is unavailable in `scripts/profile_storage.py`.
- [ ] T012 [US1] Implement stratified sampling, upper scenarios, path coexistence, per-device reserves and bounded step checks in `src/oeis_learn/migration_capacity.py`.
- [ ] T013 [US1] Wire `--estimate`, capacity checks, counters, phase resets and actionable pressure exits through `src/oeis_learn/cli.py`, `src/oeis_learn/migration.py` and `src/oeis_learn/migration_io.py`.
- [ ] T014 [US1] Reconcile measured and forecast peaks, attribute the largest growth and publish a redacted baseline breakdown in `specs/010-reduce-discovery-storage/capacity.md`.

**Checkpoint** Ship this diagnostic independently. An uncertain forecast
must identify which measurement is missing.

## Phase 4 — US2 · Bring forward the archive once · P1

**Goal** Preserve exact historical truth and avoid repeated payloads and
rebuilds. **Independent test** Compare old and new exports, interrupted
conversion, install, restore and subsequent activation (FR-003–005,
FR-010–011, SC-001–002, SC-004–005).

- [ ] T015 [P] [US2] Add order, representative, canonical JSON, binary guest, extreme decimal, missing reference, altered prompt and collision cases in `tests/test_migration_binary.py`.
- [ ] T016 [P] [US2] Extend `tests/test_migration_fast.py` for worker and batch determinism, deferred index recovery, chunk replay, changed pins, v1 rejection, full disk and no rebuild at apply.
- [ ] T017 [P] [US2] Cover same-policy repack, pending and failed attempts, independent fallback, old seals, review cursors and later epoch activation in `tests/test_storage_conversion.py`.
- [ ] T018 [P] [US2] Add oracle cases for positive-heavy, changed guest, capped or extended coverage, missing original, withdrawal, alternate support, quarantine and repairs in `tests/test_qualification_reuse.py`.
- [ ] T019 [US2] Implement native typed dictionary, binary WASM and guest fields, exact comparison, bounded resolution and lossless layout codecs in `crates/oeis-core/src/discovery/objects.rs` per [data-model.md](data-model.md#object) `Object.identity`, `Object.payload` and `Object.layout`.
- [ ] T020 [US2] Define narrow foreign keys, semantic identity and order columns, required constraints and optional secondary indexes in `crates/oeis-core/src/discovery/storage.sql`. Add explicit reader dispatch in `src/oeis_learn/compact.py`.
- [ ] T021 [US2] Add the owner-bound PyO3 migration session with bounded advance, cancellation and native source handoff in `crates/oeis-core/src/discovery/migration/mod.rs`, `crates/oeis-core/src/discovery/mod.rs` and `src/oeis_learn/archive_reader.py`.
- [ ] T022 [US2] Implement ordered immutable format-6 and lineage reads, asset authentication, membership, order and seal validation with paged distinct-ID resolution in `crates/oeis-core/src/discovery/migration/legacy.rs`. Compare to `src/oeis_learn/format6.py`.
- [ ] T023 [US2] Port authenticated prefix, provenance, compatibility and proof preparation into `crates/oeis-core/src/discovery/migration/checks.rs` using `crates/oeis-core/src/discovery/evidence.rs`. Compare each outcome to `src/oeis_learn/migration_checks.py`.
- [ ] T024 [US2] Implement native ordered audit, owner, selection and attestation publication in `crates/oeis-core/src/discovery/migration/publish.rs` per [data-model.md](data-model.md#occurrence) `Occurrence.order`, `Occurrence.evidence` and `Occurrence.decision`.
- [ ] T025 [US2] Adapt `crates/oeis-core/src/discovery/publication.rs` and `src/oeis_learn/publication.py` to the compact schema. Preserve winner ordering, prior offers, alternate evidence, withdrawal and band transitions. Retain a same-layout control.
- [ ] T026 [US2] Compare multi-row insertion, ordered joins, indexed duplicate handling, incremental band summaries and deferred secondary indexes in `crates/oeis-core/src/discovery/migration/publish.rs` and `scripts/profile_storage.py`. Bound worker and writer queues by bytes.
- [ ] T027 [US2] Version the canonical export and seal inventory in `crates/oeis-core/src/training_seal.rs` with an independent projection rebuild. Verify all old seals and detect damaged cold objects.
- [ ] T028 [US2] Persist atomic chunk state, cursor, counts, append eligibility, digests, WAL checkpoints and restartable phases in `crates/oeis-core/src/discovery/migration/chunk.rs` per [data-model.md](data-model.md#stage) `Stage.chunk`.
- [ ] T029 [US2] Bind fresh inputs and versioned artifacts in `src/oeis_learn/migration_stage.py` per [data-model.md](data-model.md#stage) `Stage.pins` and `Stage.seal`. Authenticate every resumed range and separate v1 approvals.
- [ ] T030 [US2] Integrate verified preview, explicit resume, independent validation, exact approved installation, retry and rollback in `src/oeis_learn/migration.py` and `src/oeis_learn/cli.py`.
- [ ] T031 [US2] Implement current-source activation and stopped repack in `crates/oeis-core/src/discovery/migration/current.rs` and `src/oeis_learn/migration.py`. Preserve generations, requests and attempts outside the verdict stream. Avoid multiplying shared history during reactivation.
- [ ] T032 [US2] Resolve compact histories, replay, dependencies and watermarks in `src/oeis_learn/state.py`, `src/oeis_learn/review.py`, `src/oeis_learn/rewrite_failures.py` and `crates/oeis-core/src/discovery/review.rs`.
- [ ] T033 [US2] Verify Python control, compact SQL, native-only and combined variants on matched safe subsets. Record phase costs, restored roots, engine decision and peak forecast in `specs/010-reduce-discovery-storage/import.md`.

**Checkpoint** No changed logical export or weaker review is acceptable.
If the forecast misses the budget, address the dominant remaining component
and remeasure before a full run. Keep the old reader available.

## Phase 5 — US3 · Reduce growth in live training · P1

**Goal** Retain every independent attempt and check with minimum repeated
data. **Independent test** Replay repeated, unique and mixed cursors with
cold caches and failures through training and restore (FR-006–008,
FR-010–011, SC-003–005).

- [ ] T034 [P] [US3] Add zero-hit, incomplete screen, hidden failure, missing origin scores, changed inputs, eviction and cold restart cases in `tests/test_evaluation_recovery.py`.
- [ ] T035 [P] [US3] Test legacy compressed retry digests, failed fits, changed delivery, distinct original bindings and stable proposal order in `tests/test_proposal_receipts.py`.
- [ ] T036 [P] [US3] Verify no Cartesian expansion, correct independent support, intermediate credit, withdrawal, review and repair in `tests/test_publication.py` and `tests/test_rewrite_failures.py`.
- [ ] T037 [P] [US3] Add counted metadata and batched detail reads, random replay, donor ordering and changed-key cache invalidation in `tests/test_storage_loading.py`.
- [ ] T038 [US3] Preserve sparse visible coverage, stable hit order and gap ownership in `crates/oeis-core/src/matching/evaluation.rs` and `crates/oeis-core/src/matching/ranges.rs` per [data-model.md](data-model.md#screen) `Screen.key`, `Screen.coverage` and `Screen.survivors`.
- [ ] T039 [US3] Measure cross-restart reuse and compare bounded survivor pages with current caches in `src/oeis_learn/evaluation.py` and `src/oeis_learn/tested.py`. Reject persistence if net cost grows.
- [ ] T040 [US3] Implement per-cursor receipt and order preservation in `crates/oeis-core/src/discovery/admission.rs` and `crates/oeis-core/src/discovery/history.rs` per [data-model.md](data-model.md#attempt) `Attempt.delivery` and `Attempt.order`.
- [ ] T041 [US3] Factor live proposals, bindings, trace, origin summary and selection in `src/oeis_learn/publication.py` and `crates/oeis-core/src/discovery/publication.rs` per [data-model.md](data-model.md#attempt) `Attempt.lineage` and `Attempt.evaluation`.
- [ ] T042 [US3] Implement compact settlement and links in `crates/oeis-core/src/discovery/evidence.rs` and `crates/oeis-core/src/discovery/membership.rs` per [data-model.md](data-model.md#verdict) `Verdict.identity`, `Verdict.check` and `Verdict.support`.
- [ ] T043 [US3] Add paged distinct-object resolution and indexed donor, review and repair queries in `crates/oeis-core/src/discovery/learning.rs`, `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/rewrite_failures.py`. Preserve individual step receipts.
- [ ] T044 [US3] Update `src/oeis_learn/listing.py`, `src/oeis_learn/related.py`, `src/oeis_learn/evidence.py`, `src/oeis_learn/discovery_windows.py` and `src/oeis_learn/training_snapshot.py` to avoid unrelated payload reads. Compare outputs to the control.
- [ ] T045 [US3] Measure pinned work, journal and cache overage, request and log growth in `scripts/profile_storage.py`. Test bounded reclaimable cache maintenance in `tests/test_tested_cache.py` and `tests/test_shared_execution.py` without discarding owners.
- [ ] T046 [US3] Run the paired storage, load, pressure, throughput and endurance matrix. Record individual and combined decisions in `specs/010-reduce-discovery-storage/live.md`.

**Checkpoint** Reject regressions or loss of work. Re-run activation with
live output, including attempts that never produced a verdict.

## Phase 6 — US4 · Save and recover efficiently · P2

**Goal** Reduce peak copy space if needed after compacting the working set.
**Independent test** Prove five-generation restore and single-component
damage isolation with retained readers (FR-009–010, SC-004–006).

- [ ] T047 [P] [US4] Test faults at freeze, write, sync, marker, retirement, cleanup and recovery in `tests/test_paired_recovery.py` and `tests/test_recovery.py`. Include damage to one replica and a pinned historical reader.
- [ ] T048 [P] [US4] Verify cold profile clones, export, moved state, missing OLD and later activation in `tests/test_profile_recovery.py` and `tests/test_migration.py`.
- [ ] T049 [US4] Compare remaining copy costs to compact standalone backups in `scripts/profile_recovery.py`. Document whether further experiments are warranted in `specs/010-reduce-discovery-storage/recovery.md`.
- [ ] T050 [US4] Prototype independent history replicas and transitive manifests in `src/oeis_learn/state.py` and `src/oeis_learn/checkpoint_pages.py` per [data-model.md](data-model.md#recovery) `Recovery.pair` and `Recovery.assets`.
- [ ] T051 [US4] If copies still dominate, compare independent verified range construction in `crates/oeis-core/src/discovery/recovery.rs` and `crates/oeis-core/src/discovery/store.rs` to the existing frozen backup digest.
- [ ] T052 [US4] Implement pin-aware inventory, sync, atomic marker publication, safe retirement and interruption recovery in `src/oeis_learn/state.py` per [data-model.md](data-model.md#recovery) `Recovery.commit`. Share enumeration with `scripts/profile_capture.py` and `src/oeis_learn/migration_stage.py`.
- [ ] T053 [US4] Validate five saves, high churn, restore, interrupted cleanup, replica damage and absolute device peak. Record adoption or retention of standalone images in `specs/010-reduce-discovery-storage/recovery.md`.

**Checkpoint** Skip optional T050–T052 with a recorded decision if T049
shows insufficient benefit. T053 still validates the retained scheme.

## Phase 7 — Integration and rollout

- [ ] T054 Run all CPU, serial and applicable workstation groups in `tests/README.md`. Compare combined release, baseline and rollback on real disk. Publish only redacted metrics in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T055 After the fit gate, demonstrate the operator-scale staged preview, activation, cold restore and next save on an authorized stopped copy. Record measured limits, margins and any unvalidated environment in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T056 Update `README.md` and `specs/010-reduce-discovery-storage/quickstart.md` with selected commands, support matrix, old approvals, disk forecasts, pressure recovery, rollback, known limits and maintenance. Remove rejected prototype paths from the release build.

## Dependencies and execution order

- Complete T001 before collecting evidence. T002 and T003 can proceed
  independently. T004 precedes T005. T007 closes the baseline.
- US1 is the first independent release. US2 depends on the forecast and
  oracle. The first storage release covers US1 and US2. All read paths
  needed to open a converted save must pass before enabling it.
- US3 testing can begin on the baseline. Its writes depend on T019–T020,
  T025 and T027. US4 follows a measured compact image. If copies block
  US2, run US4 against that image first and repeat T033.
- T054–T056 require the selected combination and documented exclusions.
  A failed gate retains the reference path. Do not mark deferred work done.

## Parallel examples and implementation strategy

US1 can split T008 and T009. US2 can split T015–T018. US3 can split
T034–T037. US4 can split T047 and T048. Serialize changes sharing the
publisher, schema, reader or migration files. Run benchmark arms one at
a time. Land measurement, compact import, live changes and optional
backup changes separately so each can be evaluated and reverted.
