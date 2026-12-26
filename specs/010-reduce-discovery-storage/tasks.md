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

## Status and reading order

The [implementation inventory](plan.md#implementation-status) separates
code in regular use, disposable experiments and planned work. Checked
tasks cover their original scope only. The [five-save comparisons](live.md)
and [calibration](validation.md) provide diagnostic evidence. They do
not qualify a candidate. Keep the stopped source and earlier readers.

T001–T066 retain their identifiers. The three unstarted rollout tasks
previously numbered T067–T069 move together to T081–T083 to keep US6
and its tests ahead of release. Run the independent observer tests and
field profiling early as described in [dependencies](#dependencies-and-execution-order).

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
must identify which measurement is missing. T011 describes the original
prefix sample. Require T079 before using nested value estimates to size
a new design. Include T080 before approving device capacity.

## Phase 4 — US5 · Determine whether the smaller save keeps pace · P1

**Goal** Qualify the comparison method before selecting any storage change.
**Independent test** Exercise known equal, faster, slower, invalid and noisy
trials, then run the reference against itself on real disk (FR-010,
FR-014–015, SC-004–005, SC-007–009).

- [X] T015 [P] [US5] Add paired fixtures in `tests/test_storage_comparison.py` for ties, faster results, a 6% regression, crossed orders, noisy bounds, missing arms, zero rates, incomplete tails and a mature-only slowdown. Cross-check scalar ratios against `specs/010-reduce-discovery-storage/timing_probe.py`.
- [X] T016 [P] [US5] Extend `tests/test_profile_accounting.py` with missing releases, altered roots, omitted saves, shifted CPU, reset clocks, parked obligations, unequal demand and delayed cleanup. Require actionable mismatch reasons.
- [X] T017 [US5] Pin matched starting cuts, workload strata, balanced orders and frozen settings in `tests/fixtures/storage_replay.py` and `scripts/profile_storage.py` per [data-model.md](data-model.md#comparison) `Comparison.design`.
- [X] T018 [US5] Reconcile offered IDs, fresh verdicts, applied steps, backlog, drain and saved outcomes using `scripts/profile_workload.py` and `scripts/profile_report.py` per [data-model.md](data-model.md#comparison) `Comparison.work`. Compare asynchronous outcomes with their own deterministic replay.
- [X] T019 [US5] Extend the existing cold and warm probes in `scripts/profile_storage.py` and `tests/fixtures/storage_replay.py` per [data-model.md](data-model.md#comparison) `Comparison.samples`. Grow unrelated donors on the same entry, time actual saves and independent restores, reconcile charged and process-tree CPU and verify raw p95 sample sufficiency.
- [X] T020 [US5] Implement direction-aware paired bounds, run-order checks, block resampling for tails and the four outcomes in `scripts/compare_storage.py` per [data-model.md](data-model.md#comparison) `Comparison.decision` and the [decision rules](contracts/measurement.md#decision-rules).
- [X] T021 [US5] Extend the paired matrix in `scripts/profile_storage.py` and `tests/fixtures/storage_replay.py` beyond the short finite trace. Provide continuing demand, matched 1× and 10× histories, held-out stopped cuts, paced and burst orders, fresh and mature rates through the last third, backlog reconciliation and a fixed-work drain through save. Reject incomplete strata in `scripts/compare_storage.py`.
- [ ] T022 [US5] Verify calibration, sample counts and command reproducibility in `specs/010-reduce-discovery-storage/validation.md`. Exercise a resolved miss and a persistent miss requiring operator direction. Record raw data locations privately. Publish the comparison method and redacted results, including inconclusive controls.

**Comparison status.** The [version 3 harness](validation.md#method)
replays sustained demand across fresh and populated starts. It can
also verify and clone stopped inputs. The earlier 99-arrival control
remains a separate regression fixture. The cold reader and restore
processes, two routine checkpoints and fixed-time drain have synthetic
coverage. These checks establish harness behavior only.

**Reference investigation.** Follow the [operator decision](validation.md#operator-decision).
The [paired HIP control](validation.md#hip-calibration-results) resolved
empty windows and exhausted demand. Twelve of 24 rate measurements
remain inconclusive across the six workloads. Keep T022 open and pause
for operator direction under the [threshold procedure](contracts/measurement.md#unresolved-thresholds).
Preserve the reference, the original thresholds, the raw observations
and the earlier inconclusive checkpoint results.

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
- [ ] T025 [P] [US2] Cover two successive same-policy repacks, independent fallback, old seals, review cursors and later activation in `tests/test_storage_conversion.py`. Compare failed and zero-hit attempts outside the verdict stream, including exact failed bytes. Repack must preserve pending work.
- [ ] T026 [P] [US2] Add oracle cases for positive-heavy, changed guest, capped or extended coverage, missing original, withdrawal, alternate support, quarantine and repairs in `tests/test_qualification_reuse.py`.
- [ ] T027 [P] [US2] Exercise full and partial review ranges with gaps, priority ties and reusable rows in `tests/test_review_recovery.py`. Compare both orders before and after restart, counting sorts, temporary bytes and work across 1, 10 and 100 pages.
- [ ] T028 [US2] Implement native typed dictionary, binary WASM and guest fields, exact comparison, bounded resolution and lossless layout codecs in `crates/oeis-core/src/discovery/objects.rs` per [data-model.md](data-model.md#object) `Object.identity`, `Object.payload` and `Object.layout`.
- [ ] T029 [US2] Define narrow foreign keys, semantic identity and order columns, required constraints and optional secondary indexes in `crates/oeis-core/src/discovery/storage.sql`. Add explicit reader dispatch in `src/oeis_learn/compact.py`.
- [ ] T030 [US2] Add the owner-bound PyO3 migration session with bounded advance, cancellation and native source handoff in `crates/oeis-core/src/discovery/migration/mod.rs`, `crates/oeis-core/src/discovery/mod.rs` and `src/oeis_learn/archive_reader.py`.
- [ ] T031 [US2] Implement ordered immutable format-6 and lineage reads, asset authentication, membership, order and seal validation with paged distinct-ID resolution in `crates/oeis-core/src/discovery/migration/legacy.rs`. Compare to `src/oeis_learn/format6.py`.
- [ ] T032 [US2] Port authenticated prefix, provenance, compatibility and proof preparation into `crates/oeis-core/src/discovery/migration/checks.rs` using `crates/oeis-core/src/discovery/evidence.rs`. Compare each outcome to `src/oeis_learn/migration_checks.py`.
- [ ] T033 [US2] Implement native ordered audit, owner, selection and attestation publication in `crates/oeis-core/src/discovery/migration/publish.rs` per [data-model.md](data-model.md#occurrence) `Occurrence.order`, `Occurrence.evidence` and `Occurrence.decision`.
- [ ] T034 [US2] Adapt `crates/oeis-core/src/discovery/publication.rs` and `src/oeis_learn/publication.py` to the compact schema. Preserve winner ordering, prior offers, alternate evidence, withdrawal and band transitions. Retain a same-layout control.
- [ ] T035 [US2] Benchmark the optimized `src/oeis_learn/migration_io.py` control against `crates/oeis-core/src/discovery/migration/publish.rs` in `scripts/profile_storage.py`. Isolate multi-row sizes, ordered set-based joins, indexed duplicates, incremental bands, secondary index deferral and worker counts. Retain uniqueness, byte bounds, all intermediate transitions and serial fallback at conflicts.
- [ ] T036 [US2] Version the canonical export and seal inventory in `crates/oeis-core/src/training_seal.rs` with an independent projection rebuild. Verify all old seals and detect damaged cold objects.
- [ ] T037 [US2] Persist atomic chunk state, cursor, counts, append eligibility, digests, WAL checkpoints and restartable phases in `crates/oeis-core/src/discovery/migration/chunk.rs` per [data-model.md](data-model.md#stage) `Stage.chunk`.
- [ ] T038 [US2] Bind fresh inputs and versioned artifacts in `src/oeis_learn/migration_stage.py` per [data-model.md](data-model.md#stage) `Stage.pins` and `Stage.seal`. Authenticate every resumed range and separate v1 approvals.
- [ ] T039 [US2] Integrate early and final activation checks, verified preview, explicit resume, independent validation, approved install, retry and rollback in `src/oeis_learn/migration.py` and `src/oeis_learn/cli.py`.
- [ ] T040 [US2] Implement current-source activation and stopped repack in `crates/oeis-core/src/discovery/migration/current.rs` and `src/oeis_learn/migration.py`. Preserve generations, requests and attempts outside the verdict stream. Avoid multiplying shared history during reactivation. Replace eager audit spooling with byte-bounded ordinal reads on immutable images. Compare first-row delay and temporary space at 1× and 10×.
- [ ] T041 [US2] Resolve compact histories, replay, dependencies and watermarks in `src/oeis_learn/state.py`, `src/oeis_learn/review.py`, `src/oeis_learn/rewrite_failures.py` and `crates/oeis-core/src/discovery/review.rs`.
- [ ] T042 [US2] Bind review ordering to the exact verified cut and mode in `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/review.py` per [data-model.md](data-model.md#revieworder) `ReviewOrder.cut` and `ReviewOrder.page`. Compare repeated sorts with one reusable order per cut.
- [ ] T043 [US2] Compare optimized Python, compact SQL, native-only and combined variants on matched safe subsets. Separate rebuild from later template transfer, sealing, apply and cold open. Record early and late costs, restore roots, native engine decision and peak forecast in `specs/010-reduce-discovery-storage/import.md`.

**Control.** Paged format-6 reads, ordered preparation, a single guarded
publisher, batched audit and link inserts, deferred secondary audit indexes
and sealed-stage reuse already exist. A completed stage is reusable.
Restarting a partially built one still needs T037–T039.

**Checkpoint** No changed scientific export or weaker review is acceptable.
If the forecast misses the budget, address the dominant remaining component
and remeasure before a full run. Keep the old reader available.

## Phase 6 — US3 · Reduce growth in live training · P1

**Goal** Retain every independent attempt and check with minimum repeated
data. **Independent test** Replay repeated, unique and mixed cursors with
cold caches and failures through training and restore (FR-006–008,
FR-010–011, FR-014, FR-018–019, SC-003–005, SC-007–009, SC-011).

- [X] T044 [P] [US3] Add zero-hit, incomplete screen, hidden failure, missing origin scores, changed inputs, eviction and cold restart cases in `tests/test_evaluation_recovery.py`.
- [X] T045 [P] [US3] Test legacy compressed retry digests, failed fits, changed delivery, distinct original bindings and stable proposal order in `tests/test_proposal_receipts.py`.
- [X] T046 [P] [US3] Exercise origin and binding sharing, independent support, no Cartesian expansion, withdrawal and repair in `tests/test_publication.py` and `tests/test_rewrite_failures.py`. Extend `tests/test_proposal_receipts.py` for cold failed redelivery, altered bytes, codec, outcome and missing history after relocation.
- [ ] T047 [P] [US3] Add counted metadata and batched detail reads, random replay, donor ordering and changed-key cache invalidation in `tests/test_storage_loading.py`. Scale to 10,000 structures on the requested entry, revoke the first and last supplier and check stale generation rejection.
- [X] T048 [P] [US3] Test step lookup and prefix replay with changed boundaries, renumbered support, withdrawn evidence and sparse earlier coverage in `tests/test_training_snapshot.py` and `tests/test_learning.py`.
- [ ] T049 [US3] Preserve sparse visible coverage, stable hit order and gap ownership in `crates/oeis-core/src/matching/evaluation.rs` and `crates/oeis-core/src/matching/ranges.rs` per [data-model.md](data-model.md#screen) `Screen.key`, `Screen.coverage` and `Screen.survivors`.
- [ ] T050 [US3] Measure cross-restart reuse and compare bounded survivor pages with current caches in `src/oeis_learn/evaluation.py` and `src/oeis_learn/tested.py`. Report any increase in net cost at the acceptance checkpoint.
- [ ] T051 [US3] Integrate trial binary receipts and stable ordinals in `crates/oeis-core/src/discovery/admission.rs`, `src/oeis_learn/compact.py` and `src/oeis_learn/matching.py` per [data-model.md](data-model.md#attempt) `Attempt.delivery` and `Attempt.order`. Resolve exact compressed failures on retry. Keep legacy reads and ready-fit duplicate rejection.
- [ ] T052 [US3] Consolidate live proposals, bindings, prompts, origin tags, selection and rewrite subfields in `src/oeis_learn/publication.py`, `src/oeis_learn/attribution.py` and `crates/oeis-core/src/discovery/publication.rs` per [data-model.md](data-model.md#attempt) `Attempt.lineage` and `Attempt.evaluation`. Compare indexed projections with batched reads before removing redundant copies.
- [ ] T053 [US3] Implement compact settlement and links in `crates/oeis-core/src/discovery/evidence.rs` and `crates/oeis-core/src/discovery/membership.rs` per [data-model.md](data-model.md#verdict) `Verdict.identity`, `Verdict.check` and `Verdict.support`.
- [ ] T054 [US3] Add paged distinct-object resolution and indexed donor, review and repair queries in `crates/oeis-core/src/discovery/learning.rs`, `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/rewrite_failures.py`. Resolve the requested structure and verify only its verdicts against active support.
- [ ] T055 [US3] Update `src/oeis_learn/listing.py`, `src/oeis_learn/related.py`, `src/oeis_learn/evidence.py`, `src/oeis_learn/discovery_windows.py` and `src/oeis_learn/training_snapshot.py` to avoid unrelated payload reads. Compare outputs to the control.
- [ ] T056 [US3] Qualify the shared history boundary trial in `crates/oeis-core/src/discovery/history.rs` and `src/oeis_learn/training_snapshot.py` per [data-model.md](data-model.md#step) `Step.boundary` and `Step.receipt`. Verify original chains, exact ordered IDs, older baselines and direct reads across repack and growing history.
- [ ] T057 [US3] Extend `tests/test_tested_cache.py` and `tests/test_shared_execution.py` for pin overage, restart, eviction, ownership transfer and settlement rollback. In `src/oeis_learn/tested.py`, `src/oeis_learn/evaluation.py` and `crates/oeis-core/src/discovery/work.sql` bound reclaimable data per [data-model.md](data-model.md#retention) `Retention.retirement`. Preserve existing retirement triggers. Count recomputation, journal, request and log growth.
- [ ] T058 [US3] Use `scripts/profile_storage.py` for individual and combined live, pressure, load and endurance comparisons. Isolate borrowed SQLite reads and contiguous tensor hashing by build with byte parity, including the bounded tensor fallback. Record whole and late rates, save costs and dispositions in `specs/010-reduce-discovery-storage/live.md`.

The T047 baseline counts scalar donor queries, checks random receipts,
revokes both suppliers and exercises a 10,000-structure metadata
projection. Keep the task open for the compact batch reader, distinct
payload counts and changed-key cache checks.

**Live and checkpoint investigation.** The [five-save experiment](live.md)
compares binary delivery receipts, a shared step boundary and concurrent
range writes on disposable runs. T051, T056 and T061–T062 remain open for
integration and measurements. Keep the current writer and serial rotation
as defaults.

**Checkpoint** Investigate regressions or lost work and repeat activation
with live output, including attempts that never produced a verdict.
Pause for operator direction on unresolved results.

## Phase 7 — US4 · Preserve recovery as history grows · P1

**Goal** Protect independent fallback for every selected layout. Compare
standalone and split storage at constant new work and growing history.
**Independent test** Prove five-generation restore and single-component
damage isolation with retained readers (FR-009–010, FR-018–019, SC-004–006, SC-011).

- [ ] T059 [P] [US4] Inject faults at freeze, segment write, sync, marker, retirement and cleanup in `tests/test_paired_recovery.py` and `tests/test_recovery.py`. Damage each replica separately, an earlier step, a reused learner on a review-only save and a failed payload. Race reader pins, interrupt inventory walks and run cleanup twice.
- [ ] T060 [P] [US4] Verify cold clones, portable export, moved state, missing OLD and stage, full historical replay, retry and later activation in `tests/test_profile_recovery.py` and `tests/test_migration.py`. Drop all replaceable caches and prove independent fallback.
- [ ] T061 [US4] Compare compact standalone backups with the existing five-save and high-churn controls in `scripts/profile_recovery.py`. Isolate backup, model hashing, verification, sync and serial versus two-worker range rotation. Count scratch, retained images, cold reads and maintenance in `specs/010-reduce-discovery-storage/recovery.md`.
- [ ] T062 [US4] Instrument verification per image at constant new work and increasing history in `scripts/profile_recovery.py`. Compare bounded batch reads against independent full verification in `src/oeis_learn/state.py` and `crates/oeis-core/src/discovery/history.rs`. Check corrupt old prefixes before allowing any reuse.
- [ ] T063 [US4] Seal settled failures, qualification, rewrite and training detail into independently readable history replicas. Implement indexed resolution and reuse of unchanged segments in `src/oeis_learn/state.py` and `src/oeis_learn/checkpoint_pages.py` per [data-model.md](data-model.md#recovery) `Recovery.pair`, `Recovery.assets` and [data-model.md](data-model.md#retention) `Retention.location`, `Retention.replicas`. Extend stage sealing, apply and restore in `src/oeis_learn/migration_stage.py` to include cold dependencies.
- [ ] T064 [US4] If copies still dominate, compare independent verified range construction in `crates/oeis-core/src/discovery/recovery.rs` and `crates/oeis-core/src/discovery/store.rs` to the existing frozen backup digest.
- [ ] T065 [US4] Implement pin-aware inventory, sync, atomic publication, interrupted cleanup and retirement in `src/oeis_learn/state.py` per [data-model.md](data-model.md#recovery) `Recovery.commit` and [data-model.md](data-model.md#retention) `Retention.retirement`. Share enumeration with `scripts/profile_capture.py` and `src/oeis_learn/migration_stage.py`. Defer uncertain retirement on every layout.
- [ ] T066 [US4] Run five saves, high churn, cold restore, interrupted cleanup, replica loss, pinned reads, counter and peak checks for standalone and split storage. Record verified recovery, measured tradeoffs and the adoption decision in `specs/010-reduce-discovery-storage/recovery.md`.

**Checkpoint** Build and compare the split history candidate. Only
T064 depends on image copy cost. Keep standalone backups until SC-006
and all correctness and rate checks pass. T065–T066 apply to the
retained layout even if no backup change is selected.

## Phase 8 — US6 · Bound variety reporting · P1

**Goal** Report distinct independent templates with bounded space while
keeping fitted structures exact. **Independent test** Replay the same
draws across an approved transition, interruption, restore and repack.
Verify the [accuracy matrix](contracts/measurement.md#validate-bounded-reporting)
and exact decision stream (FR-007–008, FR-013, FR-016–017, SC-004–005,
SC-007–010).

- [X] T067 [P] [US6] Extend `tests/test_random_proposals.py` for old context bytes, normalization failures, empty and tiny periods, duplicate draws across cuts, altered state, skipped future keys and same-count substitution. Assert identical independent submissions and exact repeat evidence.
- [X] T068 [P] [US6] Add an exact-set oracle and deterministic draw streams in `tests/fixtures/storage_variety.py`. Include estimator switch boundaries, Unicode and noncanonical legacy keys, skew, seed isolation, biased and oversized controls. Test against `tests/test_storage_variety.py`.
- [X] T069 [P] [US6] Test exact first publication in `tests/test_publication.py` across historical preload, repeated bindings, re-attestation, rollback, withdrawal and a new epoch. Cross-check the aggregate against distinct published structures.
- [ ] T070 [P] [US6] Test old and new stage approval, first summary, restart, mixed periods, damaged state, predecessor fallback and repeated repack in `tests/test_storage_conversion.py` and `tests/test_paired_recovery.py`. An ordinary reopen must never opt in.
- [X] T071 [US6] Implement the deterministic bounded codec and golden vectors in `crates/oeis-core/src/discovery/variety.rs` and register it in `crates/oeis-core/src/discovery/mod.rs` per [data-model.md](data-model.md#variety) `Variety.method` and the [native contract](contracts/native.md#variety-accounting). Check cross-reader rounding and malformed states.
- [X] T072 [US6] Wire the observer into `src/oeis_learn/novelty.py`, `src/oeis_learn/run.py`, `src/oeis_learn/evaluation.py` and `crates/oeis-core/src/discovery/admission.rs` per [data-model.md](data-model.md#variety) `Variety.context` and `Variety.method`. Bypass exact staging, promotion and scanning only in estimated mode.
- [ ] T073 [US6] Implement explicit versioned conversion and preflight in `src/oeis_learn/cli.py`, `src/oeis_learn/migration.py` and `src/oeis_learn/migration_stage.py` per [data-model.md](data-model.md#variety) `Variety.transition`. Stream and verify the exact source once, bind the observer separately from optimizer continuation and reject incompatible approvals.
- [ ] T074 [US6] Validate the observer on save, restore, rollback and export in `src/oeis_learn/state.py` and `src/oeis_learn/novelty.py`. Publish explicit fields in `src/oeis_learn/run.py` and the first migrated summary in `src/oeis_learn/migration.py` per [data-model.md](data-model.md#variety) `Variety.report`. Check old and new status output.
- [ ] T075 [US6] Maintain transactional first-use accounting on the shared structure in `crates/oeis-core/src/discovery/storage.sql` and `src/oeis_learn/publication.py` per [data-model.md](data-model.md#object) `Object.shape`. Reconcile `src/oeis_learn/attribution.py` before removing the candidate's duplicate fitted-shape set.
- [X] T076 [US6] Extend `tests/fixtures/storage_oracle.py` and `tests/test_storage_parity.py` to validate only the approved reporting difference against its own oracle. Mutate sample, draws, retry outcome, credit, pending state and learner separately to verify rejection.
- [X] T077 [US6] Add exact, compact exact and estimated arms in `scripts/profile_storage.py` and `tests/fixtures/storage_replay.py`. Test a single primary tree, binary keys with lossless legacy fallback and shared periods in the disposable exact arm. Exercise actual pre-fit independent draws including failures. Time seeding, probes, promotion, training, checkpoint and restore separately. Verify bounded estimated storage.
- [ ] T078 [US6] Evaluate held-out accuracy, persisted size, repeated streams, real draw replay and speed in `scripts/compare_storage.py`. Record each cell, controls, end-to-end cost and fallback decision in `specs/010-reduce-discovery-storage/validation.md`. Keep private observations off the branch.

**Checkpoint** Preserve exact mode on uncertainty. Test the observer
separately from fitted-shape consolidation. Neither may change search.

## Phase 9 — Integration and rollout

- [X] T079 [P] Extend `scripts/profile_storage.py` and `tests/test_profile_accounting.py` with bounded stratified sampling across generations and entries, nested event fields, index owners, fan-out and template periods. Test a biased prefix, absent page statistics and a late outlier. Keep measured totals distinct from estimates.
- [ ] T080 Update `src/oeis_learn/migration_capacity.py`, `scripts/profile_report.py` and `tests/test_migration_capacity.py` per [data-model.md](data-model.md#retention) `Retention.accounting`. Charge exact or estimated reporting, both history replicas, stages, pins and maintenance. Test held-out peaks, unlinked scratch, next-save pressure and unknown horizons.

- [ ] T081 Run all CPU, serial and applicable workstation groups in `tests/README.md`. Compare combined release, baseline and rollback on real disk. Apply US5 to held-out trials including paced CPU and HIP confirmation with learning after a save. Publish only redacted metrics in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T082 After the fit gate, demonstrate the operator-scale staged preview, activation, cold restore and next save on an authorized stopped copy. Record measured limits, margins and any unvalidated environment in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T083 Update `README.md` and `specs/010-reduce-discovery-storage/quickstart.md` with selected commands, support matrix, approval versions, estimate labels and error limits, exact-mode rollback, capacity forecasts, portable history, retention and pressure recovery. Remove rejected prototype paths from the release build.

## Dependencies and execution order

- Complete T001 before collecting evidence. T002 and T003 can proceed
  independently. T004 precedes T005. T007 records the calibration pilot.
  T017 locks the confirmatory design before examining candidate timings.
  Start T079 after T011 and before sizing candidate layouts. T080 follows
  T079 and the layout definitions. Repeat T080 on each implemented layout
  before its capacity gate. These tasks are listed with cross-cutting
  integration so they apply to every candidate.
- US1 is the first independent release. US5 qualifies performance checks
  after baseline setup and before US2. US2 depends on the forecast and
  oracle. The first storage release covers US1, US5 and US2. All read paths
  needed to open a converted save must pass before enabling it. Include
  T059–T060 and T066 on that layout, even if no backup change is selected.
- US3 testing can begin on the baseline. Its writes depend on T028–T029,
  T034 and T036. US4 follows a measured compact image. If copies block
  US2, run US4 against that image first and repeat T043. T061–T062
  establish controls before T063. T065 and T066 guard every choice.
- Start T067–T069 against the reference. T070 follows T025 and the US4
  fault fixtures. T071–T072 follow T067–T068. T073–T074 need T038–T040
  and T070–T072. T075 needs T028–T029, T034 and T069. Run T076 before
  timing T077. T078 also needs the qualified US5 comparison harness.
- T081–T083 require the selected combination and documented exclusions.
  Retain the reference path while awaiting direction on an unresolved gate.
  Do not mark deferred work done.

## Parallel examples and implementation strategy

US1 can split T008 and T009. US5 can split T015 and T016 after US1.
US2 can split T023–T027. US3 can split T044–T048. US4 can split
T059 and T060. US6 can split T067 and T068. Serialize changes sharing the
publisher, schema, reader or migration files. Run benchmark arms one at
a time. Land measurement, compact import, live changes, reporting and
backup changes separately so each can be evaluated and reverted.
