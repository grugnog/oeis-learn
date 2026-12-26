# Tasks — Reduce discovery storage

Follow the [plan](plan.md), [storage lifecycle](contracts/storage.md),
[Rust boundary](contracts/native.md) and [measurement contract](contracts/measurement.md).
All paths start at the repository root. New files are created by their named
tasks. `[P]` permits parallel work on disjoint files once prerequisites
are complete. Run the tests for each phase against its control before
changing behavior. Keep production defaults until the relevant gates pass.

**At every acceptance checkpoint**, investigate, try reasonable fixes
and retest. If any applicable threshold still fails or remains unverified,
[pause and ask the operator](contracts/measurement.md#unresolved-thresholds).
Wait for direction before advancing or marking the work complete.

## Phase 1 — Setup

- [X] T001 Pin reference and candidate revisions, installed wheel identities, compiler, catalog, seeds, CPU/HIP settings and volume layout in `specs/010-reduce-discovery-storage/baseline.md`.
- [X] T002 [P] Add deterministic repeated, unique, skewed, legacy and mixed fixture generators in `tests/fixtures/storage.py` with independent expected occurrence counts.
- [X] T003 [P] Restore the Spec 009 paired driver as a test-only harness targeting the selected coordinator in `tests/fixtures/storage_replay.py`. Freeze traces and equal-work boundaries.

## Phase 2 — Foundations

- [X] T004 Capture canonical legacy and current golden exports in `tests/fixtures/storage_oracle.py` including event order, all original fields, missing values, scopes, identity bytes and next learner state.
- [X] T005 [P] Validate the independent reference, unmodified training roots and direct WASM oracle in `tests/test_storage_parity.py`. Test deliberately changed inputs and re-ordered arrivals.
- [X] T006 [P] Add the paired timing and high-water collector in `scripts/profile_storage.py` with independent calibration, process-tree CPU, replay counts, save tails and raw observation export.
- [X] T007 Run reference/reference calibration pilots and check control fixture counts. Record workloads, strata, noise and proposed sample sizes in `specs/010-reduce-discovery-storage/baseline.md` before candidate timing.

**Checkpoint** The oracle must detect a missing occurrence, a changed
failure and an extra credit. Flag unresolved timing noise for US5.
It does not prevent work on the read-only capacity diagnostic.

## Phase 3 — US1 · Know whether the run will fit · P1

**Goal** Give the operator a safe, useful forecast before committing to
a long rebuild. **Independent test** Compare a normal, a skewed and a
space-limited fixture to actual per-volume peaks (FR-001–002, FR-012, SC-001).

- [X] T008 [P] [US1] Test inode sharing, sparse files, residuals, sidecars, external roots, distinct volumes and real allocation in `tests/test_profile_accounting.py`.
- [X] T009 [P] [US1] Test skewed samples, uncertain estimates, reserve crossings, low space during sorting or restore, cancellation, early blockers, a next-save overrun and unknown training duration in `tests/test_migration_capacity.py`.
- [X] T010 [US1] Extend `scripts/profile_report.py` and `scripts/profile_capture.py` for device, category and work cuts following [data-model.md](data-model.md#capacity) `Capacity.scope`, `Capacity.bytes` and `Capacity.work`.
- [X] T011 [US1] Add stopped table, index, free-page and repeated-field analysis with a fallback when dbstat is unavailable in `scripts/profile_storage.py`.
- [X] T012 [US1] Implement stratified sampling, upper scenarios, path coexistence, per-device reserves and bounded step checks in `src/oeis_learn/migration_capacity.py`. Add next-save and continued growth estimates per [data-model.md](data-model.md#capacity) `Capacity.horizon`.
- [X] T013 [US1] Wire `--estimate`, capacity checks, counters, phase resets and actionable pressure exits through `src/oeis_learn/cli.py`, `src/oeis_learn/migration.py` and `src/oeis_learn/migration_io.py`. Check [data-model.md](data-model.md#capacity) `Capacity.blockers` before any rebuild. Verify no source mutation, stage creation or transfer.
- [X] T014 [US1] Reconcile measured and forecast peaks, attribute the largest growth and publish a redacted baseline breakdown in `specs/010-reduce-discovery-storage/capacity.md`.

**Checkpoint** Ship this diagnostic independently. An uncertain forecast
must identify which measurement is missing.

## Phase 4 — US5 · Determine whether the smaller save keeps pace · P1

**Goal** Qualify the comparison method before selecting any storage change.
**Independent test** Exercise known equal, faster, slower, invalid and noisy
trials, then run the reference against itself on real disk (FR-010,
FR-014–015, SC-004–005, SC-007–009).

- [X] T015 [P] [US5] Add paired fixtures in `tests/test_storage_comparison.py` for ties, faster results, a 6% regression, crossed orders, noisy bounds, missing arms, zero rates, incomplete tails and a mature-only slowdown. Cross-check scalar ratios against `specs/010-reduce-discovery-storage/timing_probe.py`.
- [X] T016 [P] [US5] Extend `tests/test_profile_accounting.py` with missing releases, altered roots, omitted saves, shifted CPU, reset clocks, parked obligations, unequal demand and delayed cleanup. Require actionable mismatch reasons.
- [X] T017 [US5] Pin matched starting cuts, workload strata, balanced orders and frozen settings in `tests/fixtures/storage_replay.py` and `scripts/profile_storage.py` per [data-model.md](data-model.md#comparison) `Comparison.design`.
- [X] T018 [US5] Reconcile offered IDs, fresh verdicts, applied steps, backlog, drain and saved outcomes using `scripts/profile_workload.py` and `scripts/profile_report.py` per [data-model.md](data-model.md#comparison) `Comparison.work`. Compare asynchronous outcomes with their own deterministic replay.
- [ ] T019 [US5] Collect matched cold and warm point reads, donor pages, saves, restores, charged CPU and process-tree times in `scripts/profile_storage.py` per [data-model.md](data-model.md#comparison) `Comparison.samples`. Verify raw timings resolve the proposed p95 limits.
- [X] T020 [US5] Implement direction-aware paired bounds, run-order checks, block resampling for tails and the four outcomes in `scripts/compare_storage.py` per [data-model.md](data-model.md#comparison) `Comparison.decision` and the [decision rules](contracts/measurement.md#decision-rules).
- [ ] T021 [US5] Automate paired paced and burst trials on fresh and mature cuts in `scripts/profile_storage.py`. Compare fixed work through save and fixed duration with post-cut reconciliation, including predeclared late windows. Confirm all controls on the reference.
- [ ] T022 [US5] Verify calibration, sample counts and command reproducibility in `specs/010-reduce-discovery-storage/validation.md`. Exercise a resolved miss and a persistent miss requiring operator direction. Record raw data locations privately. Publish the comparison method and redacted results, including inconclusive controls.

**Reference investigation.** After [three noisy local pilots](validation.md#local-decision)
both workstation pilots passed elapsed time and CPU checks. The [latency
retest](validation.md#workstation-latency-retest) increased routine saves
and restores from 12 to 102 per arm. Save p95 varied by order and the
restore p95 upper bound exceeded 1.05. The [operator decision](validation.md#operator-decision)
is to investigate further, prioritizing training throughput. The
[workstation report](validation.md#workstation-training-and-checkpoint-findings)
shows 6.03% of active time in routine saves and lower late throughput
even after accounting for stalls. T019, T021 and T022 remain open for
matched latency and throughput evidence, including fresh verdicts.
Keep the reference active and the existing thresholds.

**Checkpoint** The estimator must reject deliberately mismatched work,
hold noisy comparisons and detect controlled gains and slowdowns. Use this
method after each remaining phase and again for the combined release.

## Phase 5 — US2 · Bring forward the archive once · P1

**Goal** Preserve exact historical truth and avoid repeated payloads and
rebuilds. **Independent test** Compare old and new exports, interrupted
conversion, install, restore and subsequent activation (FR-003–005,
FR-010–011, FR-013, SC-001–002, SC-004–005, SC-009).

- [ ] T023 [P] [US2] Add order, representative, canonical JSON, binary guest, extreme decimal, missing reference, altered prompt and collision cases in `tests/test_migration_binary.py`.
- [ ] T024 [P] [US2] Extend `tests/test_migration_fast.py` for worker and batch determinism, deferred index recovery, chunk replay, changed pins, v1 rejection, full disk and no rebuild at apply.
- [ ] T025 [P] [US2] Cover two successive same-policy repacks, pending and failed attempts, independent fallback, old seals, review cursors and later epoch activation in `tests/test_storage_conversion.py`.
- [ ] T026 [P] [US2] Add oracle cases for positive-heavy, changed guest, capped or extended coverage, missing original, withdrawal, alternate support, quarantine and repairs in `tests/test_qualification_reuse.py`.
- [ ] T027 [P] [US2] Exercise full and partial review ranges with gaps, priority ties and reusable rows in `tests/test_review_recovery.py`. Compare both orders before and after restart, counting sorts, temporary bytes and work across 1, 10 and 100 pages.
- [ ] T028 [US2] Implement native typed dictionary, binary WASM and guest fields, exact comparison, bounded resolution and lossless layout codecs in `crates/oeis-core/src/discovery/objects.rs` per [data-model.md](data-model.md#object) `Object.identity`, `Object.payload` and `Object.layout`.
- [ ] T029 [US2] Define narrow foreign keys, semantic identity and order columns, required constraints and optional secondary indexes in `crates/oeis-core/src/discovery/storage.sql`. Add explicit reader dispatch in `src/oeis_learn/compact.py`.
- [ ] T030 [US2] Add the owner-bound PyO3 migration session with bounded advance, cancellation and native source handoff in `crates/oeis-core/src/discovery/migration/mod.rs`, `crates/oeis-core/src/discovery/mod.rs` and `src/oeis_learn/archive_reader.py`.
- [ ] T031 [US2] Implement ordered immutable format-6 and lineage reads, asset authentication, membership, order and seal validation with paged distinct-ID resolution in `crates/oeis-core/src/discovery/migration/legacy.rs`. Compare to `src/oeis_learn/format6.py`.
- [ ] T032 [US2] Port authenticated prefix, provenance, compatibility and proof preparation into `crates/oeis-core/src/discovery/migration/checks.rs` using `crates/oeis-core/src/discovery/evidence.rs`. Compare each outcome to `src/oeis_learn/migration_checks.py`.
- [ ] T033 [US2] Implement native ordered audit, owner, selection and attestation publication in `crates/oeis-core/src/discovery/migration/publish.rs` per [data-model.md](data-model.md#occurrence) `Occurrence.order`, `Occurrence.evidence` and `Occurrence.decision`.
- [ ] T034 [US2] Adapt `crates/oeis-core/src/discovery/publication.rs` and `src/oeis_learn/publication.py` to the compact schema. Preserve winner ordering, prior offers, alternate evidence, withdrawal and band transitions. Retain a same-layout control.
- [ ] T035 [US2] Compare multi-row insertion, ordered joins, indexed duplicate handling, incremental band summaries and deferred secondary indexes in `crates/oeis-core/src/discovery/migration/publish.rs` and `scripts/profile_storage.py`. Bound worker and writer queues by bytes.
- [ ] T036 [US2] Version the canonical export and seal inventory in `crates/oeis-core/src/training_seal.rs` with an independent projection rebuild. Verify all old seals and detect damaged cold objects.
- [ ] T037 [US2] Persist atomic chunk state, cursor, counts, append eligibility, digests, WAL checkpoints and restartable phases in `crates/oeis-core/src/discovery/migration/chunk.rs` per [data-model.md](data-model.md#stage) `Stage.chunk`.
- [ ] T038 [US2] Bind fresh inputs and versioned artifacts in `src/oeis_learn/migration_stage.py` per [data-model.md](data-model.md#stage) `Stage.pins` and `Stage.seal`. Authenticate every resumed range and separate v1 approvals.
- [ ] T039 [US2] Integrate early and final activation checks, verified preview, explicit resume, independent validation, approved install, retry and rollback in `src/oeis_learn/migration.py` and `src/oeis_learn/cli.py`.
- [ ] T040 [US2] Implement current-source activation and stopped repack in `crates/oeis-core/src/discovery/migration/current.rs` and `src/oeis_learn/migration.py`. Preserve generations, requests and attempts outside the verdict stream. Avoid multiplying shared history during reactivation. Replace eager audit spooling with byte-bounded ordinal reads on immutable images. Compare first-row delay and temporary space at 1× and 10×.
- [ ] T041 [US2] Resolve compact histories, replay, dependencies and watermarks in `src/oeis_learn/state.py`, `src/oeis_learn/review.py`, `src/oeis_learn/rewrite_failures.py` and `crates/oeis-core/src/discovery/review.rs`.
- [ ] T042 [US2] Bind review ordering to the exact verified cut and mode in `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/review.py` per [data-model.md](data-model.md#revieworder) `ReviewOrder.cut` and `ReviewOrder.page`. Compare repeated sorts with one reusable order per cut.
- [ ] T043 [US2] Verify Python control, compact SQL, native-only and combined variants on matched safe subsets. Record phase costs, restored roots, engine decision and peak forecast in `specs/010-reduce-discovery-storage/import.md`.

**Checkpoint** No changed logical export or weaker review is acceptable.
If the forecast misses the budget, address the dominant remaining component
and remeasure before a full run. Keep the old reader available.

## Phase 6 — US3 · Reduce growth in live training · P1

**Goal** Retain every independent attempt and check with minimum repeated
data. **Independent test** Replay repeated, unique and mixed cursors with
cold caches and failures through training and restore (FR-006–008,
FR-010–011, FR-014, SC-003–005, SC-007–009).

- [ ] T044 [P] [US3] Add zero-hit, incomplete screen, hidden failure, missing origin scores, changed inputs, eviction and cold restart cases in `tests/test_evaluation_recovery.py`.
- [ ] T045 [P] [US3] Test legacy compressed retry digests, failed fits, changed delivery, distinct original bindings and stable proposal order in `tests/test_proposal_receipts.py`.
- [ ] T046 [P] [US3] Verify no Cartesian expansion, correct independent support, intermediate credit, withdrawal, review and repair in `tests/test_publication.py` and `tests/test_rewrite_failures.py`.
- [ ] T047 [P] [US3] Add counted metadata and batched detail reads, random replay, donor ordering and changed-key cache invalidation in `tests/test_storage_loading.py`. Scale to 10,000 structures on the requested entry, revoke the first and last supplier and check stale generation rejection.
- [ ] T048 [P] [US3] Test step lookup and prefix replay with changed boundaries, renumbered support, withdrawn evidence and sparse earlier coverage in `tests/test_training_snapshot.py` and `tests/test_learning.py`.
- [ ] T049 [US3] Preserve sparse visible coverage, stable hit order and gap ownership in `crates/oeis-core/src/matching/evaluation.rs` and `crates/oeis-core/src/matching/ranges.rs` per [data-model.md](data-model.md#screen) `Screen.key`, `Screen.coverage` and `Screen.survivors`.
- [ ] T050 [US3] Measure cross-restart reuse and compare bounded survivor pages with current caches in `src/oeis_learn/evaluation.py` and `src/oeis_learn/tested.py`. Report any increase in net cost at the acceptance checkpoint.
- [ ] T051 [US3] Implement per-cursor receipt and order preservation in `crates/oeis-core/src/discovery/admission.rs` and `src/oeis_learn/publication.py` per [data-model.md](data-model.md#attempt) `Attempt.delivery` and `Attempt.order`.
- [ ] T052 [US3] Factor live proposals, bindings, trace, origin summary and selection in `src/oeis_learn/publication.py` and `crates/oeis-core/src/discovery/publication.rs` per [data-model.md](data-model.md#attempt) `Attempt.lineage` and `Attempt.evaluation`.
- [ ] T053 [US3] Implement compact settlement and links in `crates/oeis-core/src/discovery/evidence.rs` and `crates/oeis-core/src/discovery/membership.rs` per [data-model.md](data-model.md#verdict) `Verdict.identity`, `Verdict.check` and `Verdict.support`.
- [ ] T054 [US3] Add paged distinct-object resolution and indexed donor, review and repair queries in `crates/oeis-core/src/discovery/learning.rs`, `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/rewrite_failures.py`. Resolve the requested structure and verify only its verdicts against active support.
- [ ] T055 [US3] Update `src/oeis_learn/listing.py`, `src/oeis_learn/related.py`, `src/oeis_learn/evidence.py`, `src/oeis_learn/discovery_windows.py` and `src/oeis_learn/training_snapshot.py` to avoid unrelated payload reads. Compare outputs to the control.
- [ ] T056 [US3] Compare a shared history boundary to repeated step metadata in `crates/oeis-core/src/discovery/history.rs` and `src/oeis_learn/training_snapshot.py` per [data-model.md](data-model.md#step) `Step.boundary` and `Step.receipt`. Compare original chains, direct reads, total recovery bytes and training cost.
- [ ] T057 [US3] Measure pinned work, journal and cache overage, request and log growth in `scripts/profile_storage.py`. Test bounded reclaimable cache maintenance in `tests/test_tested_cache.py` and `tests/test_shared_execution.py` without discarding owners.
- [ ] T058 [US3] Run the paired storage, load, pressure, throughput and endurance matrix. Record individual and combined decisions in `specs/010-reduce-discovery-storage/live.md`.

**Checkpoint** Investigate regressions or lost work and repeat activation
with live output, including attempts that never produced a verdict.
Pause for operator direction on unresolved results.

## Phase 7 — US4 · Preserve recovery as history grows · P1

**Goal** Protect independent fallback for every selected layout. Measure
further copy savings only when the remaining costs justify the work.
**Independent test** Prove five-generation restore and single-component
damage isolation with retained readers (FR-009–010, SC-004–006).

- [ ] T059 [P] [US4] Test faults at freeze, write, sync, marker, retirement, cleanup and recovery in `tests/test_paired_recovery.py` and `tests/test_recovery.py`. Include a damaged earlier step or support object, replica loss and a pinned historical reader.
- [ ] T060 [P] [US4] Verify cold profile clones, export, moved state, missing OLD and later activation in `tests/test_profile_recovery.py` and `tests/test_migration.py`.
- [ ] T061 [US4] Compare remaining copy costs to compact standalone backups in `scripts/profile_recovery.py`. Document whether further experiments are warranted in `specs/010-reduce-discovery-storage/recovery.md`.
- [ ] T062 [US4] Instrument verification per image at constant new work and increasing history in `scripts/profile_recovery.py`. Compare bounded batch reads against independent full verification in `src/oeis_learn/state.py` and `crates/oeis-core/src/discovery/history.rs`. Check corrupt old prefixes before allowing any reuse.
- [ ] T063 [US4] Prototype independent history replicas and transitive manifests in `src/oeis_learn/state.py` and `src/oeis_learn/checkpoint_pages.py` per [data-model.md](data-model.md#recovery) `Recovery.pair` and `Recovery.assets`.
- [ ] T064 [US4] If copies still dominate, compare independent verified range construction in `crates/oeis-core/src/discovery/recovery.rs` and `crates/oeis-core/src/discovery/store.rs` to the existing frozen backup digest.
- [ ] T065 [US4] Implement pin-aware inventory, sync, atomic marker publication, safe retirement and interruption recovery in `src/oeis_learn/state.py` per [data-model.md](data-model.md#recovery) `Recovery.commit`. Share enumeration with `scripts/profile_capture.py` and `src/oeis_learn/migration_stage.py`.
- [ ] T066 [US4] Validate five saves, high churn, restore, interrupted cleanup, replica damage and absolute device peak. Record adoption or retention of standalone images in `specs/010-reduce-discovery-storage/recovery.md`.

**Checkpoint** Skip optional T063–T065 with a recorded decision if T061
shows insufficient benefit. T066 still validates the retained scheme.

## Phase 8 — Integration and rollout

- [ ] T067 Run all CPU, serial and applicable workstation groups in `tests/README.md`. Compare combined release, baseline and rollback on real disk. Apply US5 to held-out trials including paced CPU and HIP confirmation with learning after a save. Publish only redacted metrics in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T068 After the fit gate, demonstrate the operator-scale staged preview, activation, cold restore and next save on an authorized stopped copy. Record measured limits, margins and any unvalidated environment in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T069 Update `README.md` and `specs/010-reduce-discovery-storage/quickstart.md` with selected commands, support matrix, old approvals, disk forecasts, pressure recovery, rollback, known limits and maintenance. Remove rejected prototype paths from the release build.

## Dependencies and execution order

- Complete T001 before collecting evidence. T002 and T003 can proceed
  independently. T004 precedes T005. T007 records the calibration pilot.
  T017 locks the confirmatory design before examining candidate timings.
- US1 is the first independent release. US5 qualifies performance checks
  after baseline setup and before US2. US2 depends on the forecast and
  oracle. The first storage release covers US1, US5 and US2. All read paths
  needed to open a converted save must pass before enabling it. Include
  T059–T060 and T066 on that layout, even if no backup change is selected.
- US3 testing can begin on the baseline. Its writes depend on T028–T029,
  T034 and T036. US4 follows a measured compact image. If copies block
  US2, run US4 against that image first and repeat T043.
- T067–T069 require the selected combination and documented exclusions.
  Retain the reference path while awaiting direction on an unresolved gate.
  Do not mark deferred work done.

## Parallel examples and implementation strategy

US1 can split T008 and T009. US5 can split T015 and T016 after US1.
US2 can split T023–T027. US3 can split T044–T048. US4 can split
T059 and T060. Serialize changes sharing the
publisher, schema, reader or migration files. Run benchmark arms one at
a time. Land measurement, compact import, live changes and optional
backup changes separately so each can be evaluated and reverted.
