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
not qualify a candidate. Keep the format-6 source and its producing reader.

**Local validation.** [Phase 17](#phase-17--choose-the-layout-and-prepare-a-read-only-production-preflight)
prepares the selected layout. [Phase 16](#phase-16--qualify-the-next-migration-rehearsal)
builds on the [installed CPU comparisons](results.md#installed-validation),
[two workstation reviews](results.md#reconciliation-of-the-two-workstation-reviews)
and [Phase 15](#phase-15--sharded-history-training-reads-and-migration-readiness).
Earlier checkmarks remain scoped to their own evidence. The outstanding
workstation and acceptance tasks below are separate.

**Revised 2026-12-27.** Production still runs Spec 007 format 6.
The only incoming migration is **format 6 directly to Spec 010**.
Use Spec 008 verification and Spec 009 coordination for expected target
behavior. Earlier paired examples remain test controls. T120–T129 below
extend the existing phases without renumbering earlier tasks. The
[Phase 11 sequence](#phase-11--direct-format-6-migration) established
the input and accounting controls on disposable CPU copies.
See the [decision criteria](spec.md#acceptance-at-a-glance).
The [revised SC-002](contracts/measurement.md#format-6-comparison)
replaces the historical expanded-output target, including in prior
review notes. All training margins and the T022 hold remain in effect.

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

**Comparison status.** The [version 4 harness](validation.md#method)
replays sustained demand across fresh and populated starts. It can
also verify and clone stopped inputs. The earlier 99-arrival control
remains a separate regression fixture. The cold reader and restore
processes, two routine checkpoints and fixed-time drain have synthetic
coverage. These checks establish harness behavior only.

**Reference investigation.** Follow the [operator decision](validation.md#operator-decision).
The [paired HIP control](validation.md#hip-calibration-results) resolved
empty windows and exhausted demand. Twelve of 24 rate measurements
remain inconclusive across the six workloads. The operator chose to
investigate growing processing costs and stalls under unchanged
thresholds. Keep T022 open and the reference active. Preserve the
raw observations and earlier inconclusive checkpoint results.

**Checkpoint** The estimator must reject deliberately mismatched work,
hold noisy comparisons and detect controlled gains and slowdowns. Use this
method after each remaining phase and again for the combined release.

## Phase 5 — US2 · Bring forward the archive once · P1

**Goal** Carry the stopped format-6 history directly into compact storage.
**Independent test** Start without any Spec 008 or 009 save. Compare the
original export and the decisions required under the new rules. Check
interruptions, retry, install, cold restore and later Spec 010 activation (FR-003–005,
FR-010–011, FR-013, SC-001–002, SC-004–005, SC-009).

- [X] T023 [P] [US2] Add order, representative, canonical JSON, binary guest, extreme decimal, missing reference, altered prompt and collision cases in `tests/test_migration_binary.py`.
- [X] T024 [P] [US2] Extend `tests/test_migration_fast.py` for worker and batch determinism, deferred index recovery, chunk replay, changed pins, v1 rejection, full disk and no rebuild at apply.
- [X] T025 [P] [US2] In `tests/test_storage_conversion.py` start with only format 6 and authenticated dependencies. Reject intermediate saves and incompatible approvals. After direct installation, compact a Spec 010 copy twice, preserving generations, review cursors, pending work, zero-hit attempts, versioned receipts and all required original bytes. Test later catalog activation separately.
- [X] T026 [P] [US2] Add oracle cases for positive-heavy, changed guest, capped or extended coverage, missing original, withdrawal, alternate support, quarantine and repairs in `tests/test_qualification_reuse.py`.
- [X] T027 [P] [US2] Exercise full and partial review ranges with gaps, priority ties and reusable rows in `tests/test_review_recovery.py`. Compare both orders before and after restart, counting sorts, temporary bytes and work across 1, 10 and 100 pages.
- [X] T028 [US2] Implement the typed dictionary, binary WASM and guest fields, exact comparison and bounded resolution in `crates/oeis-core/src/discovery/objects.rs` per [data-model.md](data-model.md#object) `Object.identity`, `Object.payload` and `Object.layout`. Compare inline signed start/count with shared layout IDs. Require byte-for-byte expansion and a lossless fallback for arbitrary ordered strings. Cross-check T121.
- [X] T029 [US2] Define narrow foreign keys, semantic identity and order columns, required constraints and optional secondary indexes in `crates/oeis-core/src/discovery/storage.sql`. Add explicit reader dispatch in `src/oeis_learn/compact.py`.
- [X] T030 [US2] Add the owner-bound PyO3 migration session with bounded advance, cancellation and native source handoff in `crates/oeis-core/src/discovery/migration/mod.rs`, `crates/oeis-core/src/discovery/mod.rs` and `src/oeis_learn/archive_reader.py`.
- [X] T031 [US2] Implement ordered immutable format-6 and lineage reads, asset authentication, membership, order and seal validation with paged distinct-ID resolution in `crates/oeis-core/src/discovery/migration/legacy.rs`. Compare to `src/oeis_learn/format6.py`.
- [X] T032 [US2] Port authenticated prefix, provenance, compatibility and proof preparation into `crates/oeis-core/src/discovery/migration/checks.rs` using `crates/oeis-core/src/discovery/evidence.rs`. Compare each outcome to `src/oeis_learn/migration_checks.py`.
- [X] T033 [US2] Implement native ordered audit, owner, selection and attestation publication in `crates/oeis-core/src/discovery/migration/publish.rs` per [data-model.md](data-model.md#occurrence) `Occurrence.order`, `Occurrence.evidence` and `Occurrence.decision`.
- [X] T034 [US2] Adapt `crates/oeis-core/src/discovery/publication.rs` and `src/oeis_learn/publication.py` to the compact schema. Preserve winner ordering, prior offers, alternate evidence, withdrawal and band transitions. Retain a same-layout control.
- [ ] T035 [US2] After timing authorization, compare direct imports from identical format-6 subsets in `scripts/profile_storage.py`. Use the pinned importer as an independent control. Isolate engine cost on equivalent layouts, including the optimized `src/oeis_learn/migration_io.py` and `crates/oeis-core/src/discovery/migration/publish.rs`. Vary batch size, joins, duplicates, bands, deferred indexes and workers under the same byte and ordering constraints. Never stage expanded output as candidate input.
- [X] T036 [US2] Version the canonical export and seal inventory in `crates/oeis-core/src/training_seal.rs` with an independent projection rebuild. Verify all old seals and detect damaged cold objects.
- [X] T037 [US2] Persist atomic chunk state, cursor, counts, append eligibility, digests, WAL checkpoints and restartable phases in `crates/oeis-core/src/discovery/migration/chunk.rs` per [data-model.md](data-model.md#stage) `Stage.chunk`.
- [X] T038 [US2] Bind format-6 source, producer, target policy, engine, selected layout, codecs and exact segment inventory in `src/oeis_learn/migration_stage.py` per [data-model.md](data-model.md#stage) `Stage.pins` and `Stage.seal`. Authenticate each resumed range. Reject v1 approvals, partial previews and cross-arm substitution before writes.
- [X] T039 [US2] Integrate direct staged preview, explicit resume, independent validation, approved installation and retry in `src/oeis_learn/migration.py` and `src/oeis_learn/cli.py`. Verify rollback to untouched format 6 with its producing build. Reject incompatible migration inputs early.
- [X] T040 [US2] Support subsequent catalog activation from **Spec 010** in `crates/oeis-core/src/discovery/migration/current.rs` and `src/oeis_learn/migration.py`. Reuse the selected resolver for maintenance and bounded ordinal reads. Retain requests and attempts outside the verdict stream. Check first-page work and scratch at 1× and 10×, and repeat T114. Exclude any converter for Spec 008 or 009 saves.
- [X] T041 [US2] Resolve compact histories, replay, dependencies and watermarks in `src/oeis_learn/state.py`, `src/oeis_learn/review.py`, `src/oeis_learn/rewrite_failures.py` and `crates/oeis-core/src/discovery/review.rs`.
- [X] T042 [US2] Bind review ordering to the exact verified cut and mode in `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/review.py` per [data-model.md](data-model.md#revieworder) `ReviewOrder.cut` and `ReviewOrder.page`. Compare repeated sorts with one reusable order per cut.
- [ ] T043 [US2] Record the [layout comparison](plan.md#layout-decision) and the independent engine decision in `specs/010-reduce-discovery-storage/import.md`. Require T088, T120–T125, T127–T128 and the relevant recovery controls on matched format-6 cuts. Report the optional T126 result separately. Publish raw and adjusted bytes, phase costs, absolute duration forecast, early/late rates, cold reads, restore roots, peak and next-save margins. Preserve exclusions and unknowns. Hold selection for T022 and operator authorization.
**Control.** Paged format-6 reads, ordered preparation, a single guarded
publisher, batched audit and link inserts, deferred secondary audit indexes
and sealed-stage reuse already exist. A completed stage is reusable.
Restarting a partially built one still needs T037–T039.

**Checkpoint** No changed scientific export or weaker review is acceptable.
If the forecast misses the budget, address the dominant remaining component
and remeasure before a full run. Preserve the original producing build.

## Phase 6 — US3 · Reduce growth in live training · P1

**Goal** Keep each admission receipt and qualification with minimal
repetition under the [retention policy](contracts/retention.md).
**Independent test** Replay repeated, unique and mixed cursors with
cold caches and failures through training and restore (FR-006–008,
FR-010–011, FR-014, FR-018–019, SC-003–005, SC-007–009, SC-011).

- [X] T044 [P] [US3] Add zero-hit, incomplete screen, hidden failure, missing origin scores, changed inputs, eviction and cold restart cases in `tests/test_evaluation_recovery.py`.
- [X] T045 [P] [US3] Test legacy compressed retry digests, failed fits, changed delivery, distinct original bindings and stable proposal order in `tests/test_proposal_receipts.py`.
- [X] T046 [P] [US3] Exercise origin and binding sharing, independent support, no Cartesian expansion, withdrawal and repair in `tests/test_publication.py` and `tests/test_rewrite_failures.py`. Extend `tests/test_proposal_receipts.py` for cold failed redelivery, altered bytes, codec, outcome and missing history after relocation.
- [X] T047 [P] [US3] Add counted metadata and batched detail reads, random replay, donor ordering and changed-key cache invalidation in `tests/test_storage_loading.py`. Scale to 10,000 structures on the requested entry, revoke the first and last supplier and check stale generation rejection.
- [X] T048 [P] [US3] Test step lookup and prefix replay with changed boundaries, renumbered support, withdrawn evidence and sparse earlier coverage in `tests/test_training_snapshot.py` and `tests/test_learning.py`.
- [X] T049 [US3] Preserve sparse visible coverage, stable hit order and gap ownership in `crates/oeis-core/src/matching/evaluation.rs` and `crates/oeis-core/src/matching/ranges.rs` per [data-model.md](data-model.md#screen) `Screen.key`, `Screen.coverage` and `Screen.survivors`.
- [X] T050 [US3] Measure cross-restart reuse and compare bounded survivor pages with current caches in `src/oeis_learn/evaluation.py` and `src/oeis_learn/tested.py`. Report any increase in net cost at the acceptance checkpoint.
- [X] T051 [US3] Integrate trial binary receipts and stable ordinals in `crates/oeis-core/src/discovery/admission.rs`, `src/oeis_learn/compact.py` and `src/oeis_learn/matching.py` per [data-model.md](data-model.md#attempt) `Attempt.delivery` and `Attempt.order`. Resolve existing failures byte for byte. Apply T169 only to new terminal no-assignment receipts. Keep ready-fit duplicate rejection.
- [X] T052 [US3] Consolidate live proposals, bindings, prompts, origin tags, selection and rewrite subfields in `src/oeis_learn/publication.py`, `src/oeis_learn/attribution.py` and `crates/oeis-core/src/discovery/publication.rs` per [data-model.md](data-model.md#attempt) `Attempt.lineage` and `Attempt.evaluation`. Compare indexed projections with batched reads before removing redundant copies.
- [X] T053 [US3] Implement compact settlement and links in `crates/oeis-core/src/discovery/evidence.rs` and `crates/oeis-core/src/discovery/membership.rs` per [data-model.md](data-model.md#verdict) `Verdict.identity`, `Verdict.check` and `Verdict.support`.
- [X] T054 [US3] Add paged distinct-object resolution and indexed donor, review and repair queries in `crates/oeis-core/src/discovery/learning.rs`, `crates/oeis-core/src/discovery/review.rs` and `src/oeis_learn/rewrite_failures.py`. Resolve the requested structure and verify only its verdicts against active support.
- [X] T055 [US3] Update `src/oeis_learn/listing.py`, `src/oeis_learn/related.py`, `src/oeis_learn/evidence.py`, `src/oeis_learn/discovery_windows.py` and `src/oeis_learn/training_snapshot.py` to avoid unrelated payload reads. Compare outputs to the control.
- [X] T056 [US3] Qualify the shared history boundary trial in `crates/oeis-core/src/discovery/history.rs` and `src/oeis_learn/training_snapshot.py` per [data-model.md](data-model.md#step) `Step.boundary` and `Step.receipt`. Verify original chains, exact ordered IDs, older baselines and direct reads across Spec 010 compaction and growing history.
- [X] T057 [US3] Extend `tests/test_tested_cache.py` and `tests/test_shared_execution.py` for pin overage, restart, eviction, ownership transfer and settlement rollback. In `src/oeis_learn/tested.py`, `src/oeis_learn/evaluation.py` and `crates/oeis-core/src/discovery/work.sql` bound reclaimable data per [data-model.md](data-model.md#retention) `Retention.retirement`. Preserve existing retirement triggers. Count recomputation, journal, request and log growth.
- [ ] T058 [US3] Use `scripts/profile_storage.py` for individual and combined live, pressure, load and endurance comparisons. Isolate borrowed SQLite reads and contiguous tensor hashing by build with byte parity, including the bounded tensor fallback. Record whole and late rates, save costs and dispositions in `specs/010-reduce-discovery-storage/live.md`.

The T047 control counts scalar donor queries, checks random receipts,
revokes both suppliers and exercises a 10,000-structure metadata
projection. The compact tests cover pages, repeated objects and
changed keys. The [restart probe](live.md#visible-results-after-restart)
retains the existing shared execution store.

**Live and checkpoint investigation.** The [five-save experiment](live.md)
compares binary delivery receipts, a shared step boundary and concurrent
range writes on disposable runs. See the [recovery trial](recovery.md)
for placement and image verification. T058 still needs separately built
controls for throughput. Keep the current writer and serial rotation
as defaults.

**Checkpoint** Investigate regressions or lost work and repeat activation
with live output, including attempts that never produced a verdict.
Pause for operator direction on unresolved results.

## Phase 7 — US4 · Preserve recovery as history grows · P1

**Goal** Protect independent fallback for every selected layout. Compare
standalone and split storage at constant new work and growing history.
**Independent test** Prove five-generation restore and single-component
damage isolation with retained readers (FR-009–010, FR-018–019, SC-004–006, SC-011).

- [X] T059 [P] [US4] Inject faults at freeze, segment write, sync, marker, retirement and cleanup in `tests/test_paired_recovery.py` and `tests/test_recovery.py`. Damage each replica separately, an earlier step, a reused learner on a review-only save and a required failure payload. Race reader pins, interrupt inventory walks and run cleanup twice.
- [X] T060 [P] [US4] Verify cold clones, portable export, moved state, missing OLD and stage, full historical replay, retry and later activation in `tests/test_profile_recovery.py` and `tests/test_migration.py`. Drop all replaceable caches and prove independent fallback.
- [X] T061 [US4] Compare compact standalone backups with the existing five-save and high-churn controls in `scripts/profile_recovery.py`. Isolate backup, model hashing, verification, sync and serial versus two-worker range rotation. Count scratch, retained images, cold reads and maintenance in `specs/010-reduce-discovery-storage/recovery.md`.
- [X] T062 [US4] Instrument verification per image at constant new work and increasing history in `scripts/profile_recovery.py`. Compare bounded batch reads against independent full verification in `src/oeis_learn/state.py` and `crates/oeis-core/src/discovery/history.rs`. Check corrupt old prefixes before allowing any reuse.
- [X] T063 [US4] Reuse the T124–T125 segment and inventory protocol to seal required receipts, qualification, rewrite and training detail into independently readable history replicas. Implement indexed resolution and reuse of unchanged segments in `src/oeis_learn/state.py` and `src/oeis_learn/checkpoint_pages.py` per [data-model.md](data-model.md#recovery) `Recovery.pair`, `Recovery.assets` and [data-model.md](data-model.md#retention) `Retention.location`, `Retention.replicas`. Share cold dependency checks with `src/oeis_learn/migration_stage.py`. Reuse the same fault tests if the split is already under comparison for US2.
- [X] T064 [US4] If copies still dominate, compare independent verified range construction in `crates/oeis-core/src/discovery/recovery.rs` and `crates/oeis-core/src/discovery/store.rs` to the existing frozen backup digest.
- [X] T065 [US4] Implement pin-aware inventory, sync, atomic publication, interrupted cleanup and retirement in `src/oeis_learn/state.py` per [data-model.md](data-model.md#recovery) `Recovery.commit` and [data-model.md](data-model.md#retention) `Retention.retirement`. Share enumeration with `scripts/profile_capture.py` and `src/oeis_learn/migration_stage.py`. Defer uncertain retirement on every layout.
- [X] T066 [US4] Run five saves, high churn, cold restore, interrupted cleanup, replica loss, pinned reads, counter and peak checks for standalone and split storage. Record verified recovery, measured tradeoffs and the adoption decision in `specs/010-reduce-discovery-storage/recovery.md`.

**Checkpoint** Build and compare the split history candidate. Only
T064 depends on image copy cost. Keep standalone backups until SC-006
and all correctness and rate checks pass. T065–T066 apply to the
retained layout even if no backup change is selected.

## Phase 8 — US6 · Bound variety reporting · P1

**Goal** Report distinct independent templates with bounded space while
keeping fitted structures exact. **Independent test** Replay the same
draws across an approved transition, interruption, restore and compaction.
Verify the [accuracy matrix](contracts/measurement.md#validate-bounded-reporting)
and exact decision stream (FR-007–008, FR-013, FR-016–017, SC-004–005,
SC-007–010).

- [X] T067 [P] [US6] Extend `tests/test_random_proposals.py` for old context bytes, normalization failures, empty and tiny periods, duplicate draws across cuts, altered state, skipped future keys and same-count substitution. Assert identical independent submissions and exact repeat evidence.
- [X] T068 [P] [US6] Add an exact-set oracle and deterministic draw streams in `tests/fixtures/storage_variety.py`. Include estimator switch boundaries, Unicode and noncanonical legacy keys, skew, seed isolation, biased and oversized controls. Test against `tests/test_storage_variety.py`.
- [X] T069 [P] [US6] Test exact first publication in `tests/test_publication.py` across historical preload, repeated bindings, re-attestation, rollback, withdrawal and a new epoch. Cross-check the aggregate against distinct published structures.
- [X] T070 [P] [US6] Test old and new stage approval, first summary, restart, mixed periods, damaged state, predecessor fallback and repeated Spec 010 compaction in `tests/test_storage_conversion.py` and `tests/test_paired_recovery.py`. An ordinary reopen must never opt in.
- [X] T071 [US6] Implement the deterministic bounded codec and golden vectors in `crates/oeis-core/src/discovery/variety.rs` and register it in `crates/oeis-core/src/discovery/mod.rs` per [data-model.md](data-model.md#variety) `Variety.method` and the [native contract](contracts/native.md#variety-accounting). Check cross-reader rounding and malformed states.
- [X] T072 [US6] Wire the observer into `src/oeis_learn/novelty.py`, `src/oeis_learn/run.py`, `src/oeis_learn/evaluation.py` and `crates/oeis-core/src/discovery/admission.rs` per [data-model.md](data-model.md#variety) `Variety.context` and `Variety.method`. Bypass exact staging, promotion and scanning only in estimated mode.
- [X] T073 [US6] Implement explicit versioned conversion and preflight in `src/oeis_learn/cli.py`, `src/oeis_learn/migration.py` and `src/oeis_learn/migration_stage.py` per [data-model.md](data-model.md#variety) `Variety.transition`. Stream and verify the exact source once, preserve historic keys with generation and period, bind the observer separately from optimizer continuation and reject incompatible approvals.
- [X] T074 [US6] Validate the observer on save, restore, rollback and export in `src/oeis_learn/state.py` and `src/oeis_learn/novelty.py`. Publish explicit fields in `src/oeis_learn/run.py` and the first migrated summary in `src/oeis_learn/migration.py` per [data-model.md](data-model.md#variety) `Variety.report`. Check old and new status output.
- [X] T075 [US6] Maintain transactional first-use accounting on the shared structure in `crates/oeis-core/src/discovery/storage.sql` and `src/oeis_learn/publication.py` per [data-model.md](data-model.md#object) `Object.shape`. Reconcile `src/oeis_learn/attribution.py` before removing the candidate's duplicate fitted-shape set.
- [X] T076 [US6] Extend `tests/fixtures/storage_oracle.py` and `tests/test_storage_parity.py` to validate only the approved reporting difference against its own oracle. Mutate sample, draws, retry outcome, credit, pending state and learner separately to verify rejection.
- [X] T077 [US6] Add exact, compact exact and estimated arms in `scripts/profile_storage.py` and `tests/fixtures/storage_replay.py`. Test a single primary tree, binary keys with lossless legacy fallback and shared periods in the disposable exact arm. Exercise actual pre-fit independent draws including failures. Time seeding, probes, promotion, training, checkpoint and restore separately. Verify bounded estimated storage.
- [X] T078 [US6] Evaluate held-out accuracy, persisted size, repeated streams, real draw replay and speed in `scripts/compare_storage.py`. Record each cell, controls, end-to-end cost and fallback decision in `specs/010-reduce-discovery-storage/validation.md`. Keep private observations off the branch.

**Checkpoint** Preserve exact mode on uncertainty. Test the observer
separately from fitted-shape consolidation. Neither may change search.

## Phase 9 — Integration and rollout

- [X] T079 [P] Extend `scripts/profile_storage.py` and `tests/test_profile_accounting.py` with bounded stratified sampling across generations and entries, nested event fields, index owners, fan-out and template periods. Test a biased prefix, absent page statistics and a late outlier. Keep measured totals distinct from estimates.
- [X] T080 Update `src/oeis_learn/migration_capacity.py`, `scripts/profile_report.py` and `tests/test_migration_capacity.py` per [data-model.md](data-model.md#retention) `Retention.accounting`. Charge exact or estimated reporting, both history replicas, stages, pins and maintenance. Test held-out peaks, unlinked scratch, next-save pressure and unknown horizons.

- [ ] T081 Run all CPU, serial and applicable workstation groups in `tests/README.md`. Compare combined release, baseline and rollback on real disk. Apply US5 to held-out trials including paced CPU and HIP confirmation with learning after a save. Publish only redacted metrics in `specs/010-reduce-discovery-storage/results.md`.
- [ ] T082 After subset qualification and explicit authorization, run the selected **direct format-6 migration once** on a protected workstation copy. Reuse the approved stage for installation. Verify matched export, unadjusted peak through the next save, first cold restore, elapsed hours against the T128 forecast and rollback. Record the full SC-002 comparison, error bars and limitations in `specs/010-reduce-discovery-storage/results.md`. No workstation rebuild per candidate or per accelerator.
- [ ] T083 Update `README.md` and `specs/010-reduce-discovery-storage/quickstart.md` with selected commands, support matrix, approval versions, estimate labels and error limits, exact-mode rollback, capacity forecasts, portable history, retention and pressure recovery. Retain one selected writer. Remove rejected variants, unneeded dependencies and obsolete intermediate migration selectors from the release build after acceptance. Preserve format-6 verification and rollback, the selected reader and historical evidence.

## Dependencies and execution order

- Complete T001 before collecting evidence. T002 and T003 can proceed
  independently. T004 precedes T005. T007 records the calibration pilot.
  T017 locks the confirmatory design before examining candidate timings.
  Start T079 after T011 and before sizing candidate layouts. T080 follows
  T079 and the layout definitions. Repeat T080 on each implemented layout
  before its capacity gate. These tasks are listed with cross-cutting
  integration so they apply to every candidate.
- US1 is the first independent release. US5 qualifies performance checks
  after baseline setup. T089 permits isolated CPU sizing, import and
  recovery on disposable copies before T022. US2 still depends on the
  forecast and oracle. T130–T133 add isolated CPU layout timing. T022
  gates training comparisons and adoption. The
  first storage release covers US1, US5 and US2. All read paths
  needed to open a converted save must pass before enabling it. Include
  T059–T060 and T066 on that layout, even if no backup change is selected.
- T120 and T121 precede T122 and T028. T028–T034 and T036 establish
  the common interface and parity tests for T123 and T124. Exercise
  both without building an intermediate save. Join T125 with T037–T039
  and run T040–T042 on the resulting Spec 010 fixtures. T088 precedes
  scale-up. Run the untimed parts of T126–T128 and T080 on each arm.
  T126 may report an unavailable optional tool without blocking either
  writer. A failing arm retains its disposition and need not be scaled.
- T035, release timing in T126–T128, T043 selection and T116 remain
  subject to T022 and operator direction. Apply T059–T066 early for
  any external dependencies. T043 records the subset recommendation.
  T129 checks the revised gates before release and consumes T082 for
  final sign-off. No subset result can certify the full archive.
- US3 testing can begin on the baseline. Its writes depend on T028–T029,
  T034 and T036. T061–T062 establish the recovery controls before T063.
  Reuse T124–T125 work and results. T065 and T066 guard every choice.
- Start T067–T069 against the reference. T070 follows T025 and the US4
  fault fixtures. T071–T072 follow T067–T068. T073–T074 need T038–T040
  and T070–T072. T075 needs T028–T029, T034 and T069. Run T076 before
  timing T077. T078 also needs the qualified US5 comparison harness.
- T081–T083 require the selected combination and documented exclusions.
  Complete T129's final review after T081–T082 and before T083 cleanup.
  Retain the reference path while awaiting direction on an unresolved gate.
  Do not mark deferred work done.

## Parallel examples and implementation strategy

US1 can split T008 and T009. US5 can split T015 and T016 after US1.
US2 can split T023–T027. US3 can split T044–T048. US4 can split
T059 and T060. US6 can split T067 and T068. Serialize changes sharing the
publisher, schema, reader or migration files. Run benchmark arms one at
a time. Land measurement, compact import, live changes, reporting and
backup changes separately so each can be evaluated and reverted.

## Phase 10: Convergence

**Review scope** — Spec 010 through `cad7e1bd`. These follow-ups cover all
six stories. An open implementation task still owns its original work.
Use the checks below alongside it, without repeating a successful experiment
or treating a diagnostic as release evidence. Severity reflects the impact
on a required capability or a release decision, including planned work.
The review found no reason to change qualification, search or learning policy.

**Review order at convergence** — Keep T022 open, the reference active
and all training margins unchanged. T089 records the approved ordering
exception. For the original investigation, start with T084–T085 and
T096–T098 on existing evidence and CPU controls. Use T101 to localize costs
and T102 before proposing a new campaign. Instrumentation must be opt-in.
Keep observations private and retain earlier failed and inconclusive results.

For storage, use T086 and T090–T095 to check feasibility and the independent
oracle before scaling the T088 exercise. Apply T087 and T103 to every
recovery design. Integrate the other checks with their cited tasks. Resolve
T107 against the selected combination before recommending deployment.
Keep the existing restrictions on production access and use disposable
copies for tests.

**Implementation checkpoint.** The [two CPU rounds](validation.md#local-cpu-findings-2026-12-26)
use a real optimizer and retain their order and startup effects. The
[sizing proposal](validation.md#sizing-a-new-study) awaits review before
any new confirmation campaign. The [release inventory](contracts/measurement.md#release-decision-record)
checks the coverage of reviewed evidence. It confers no deployment approval.

**Operator decisions, 2026-12-26.** T089 allows isolated CPU sizing,
import and recovery on disposable copies while T022 stays open.
The later Phase 11 authorization covers only the CPU evidence comparison.
Production migration and adoption remain on hold.
T103 requires independent restart from the two latest usable saves
with exact evidence, replay and scoring for all generations. Older
optimizer bundles may retire only after verification.

**Scope of the checkmarks.** [The local controls](validation.md#what-the-convergence-controls-establish)
exercise existing supported formats and disposable trials. T090 includes
[measured sizing alternatives](capacity.md#compression-of-settled-evidence).
No candidate has passed a performance or deployment gate. Carry these
checks into the named implementation tasks on each new layout.

- **T088** covers the [direct CPU chain](import.md#repacking-and-reactivation)
  on both integrated layouts through T134–T136 and T142–T143. The tests
  interrupt and resume, verify the approved installation and retry,
  repack twice and activate a changed catalog. Format 6 has no revocation
  table. The fixture revokes a real imported rewrite after installation.
  Repeat the chain on each replacement engine or layout before scaling.
  T037–T039 and T041–T042 remain independent release work.
- **T040 and T114** cover the original reader and the installed resolver.
  Two activations retain the three-by-four set of live occurrences,
  including the withdrawn recipient, with every review position checked.
  The [64 and 640 event cuts](import.md#sampled-peak-storage) separate
  opening scratch from first-page work. Mature cuts remain unmeasured.
- **T116** has a [per-build disposition](recovery.md#disposition-by-mechanism)
  and explicit creation rules. Isolated timings, combination and removal
  of rejected candidates must follow authorization and selection in
  T058, T066 and T083. The T022 hold still applies.

### CRITICAL

- [X] T084 [US5] **CRITICAL · F01** Reconstruct counts for the whole window, each third and the drain from compact timestamped verdict and applied-step deltas in `tests/fixtures/storage_replay.py` and `scripts/compare_storage.py`. Use one deadline convention for `windows` and `cutoff` (currently `<=` and `<`). Reject a transfer of counts to the drain that preserves every total but changes the result. Retest the reproduced case where one check and one step per third passed despite hundreds of completed offers per FR-014, SC-007, SC-009, T018–T021 (contradicts)
- [X] T085 [US5] **CRITICAL · F02** Verify the learner for each actual asynchronous delivery order. `Trace.replay` applies a no-op optimizer and `Publisher.verify()` covers aggregate learning state. Burst reduction even accepts a missing learner or RNG digest. Use independent replay outside the timed window to check ordered draws, support IDs, versions, optimizer, RNG and the next deterministic step. On proven deterministic cuts also compare final states directly. Reject each isolated mutation while allowing legitimate differences between orders. Keep the tested replay view reuse across consecutive tickets per US5/AC2, FR-008, SC-004, T003, T018 (contradicts)
- [X] T086 [US1] **CRITICAL · F03** Enforce the reserve before real allocations in `src/oeis_learn/migration.py`, `migration_io.py` and `migration_stage.py`. `_write` checks 4 MiB every 64 events and can publish a large selection before its size check. The template copy runs without a step check and sealing a current source counts `.pt` names although its learner is digest-named. Bound units by actual encoded bytes and write amplification, account for indexes, WAL and bundles, and inject pressure during each operation. Preserve OLD, any approved stage and the last usable save per US1/AC2, FR-002, SC-001, T009, T012–T013 (contradicts)
- [X] T087 [US4] **CRITICAL · F04** Close the shared-learner failure on the retained standalone path as well as any split design. `src/oeis_learn/state.py` with `reuse_learner=True` can give two recent review saves one learner file, and `tests/test_paired_recovery.py` asserts this sharing. Compare safe ways to retain independent bytes without reserializing unchanged state. Damage each physical copy separately after consecutive reviews and relocation, restore the intact generation and charge both copies. Keep the existing control until verified per US4/AC2, US4/AC4, FR-009, SC-011, T059, T063–T066 (contradicts)
- [X] T088 [US2] **CRITICAL · F05** In `tests/test_storage_conversion.py` exercise a complete direct format-6 import on each viable layout before scaling. Use repeated positives, a revoked witness and a partial check. Interrupt after a committed chunk, resume, verify export and independent restore, apply twice without rebuilding, compact the resulting Spec 010 save twice and activate changed evidence. Compare original facts to format 6 and target decisions to the independent oracle. Check approved bytes, unchanged inputs, no intermediate and next decisions per US2/AC1–AC7, FR-003–005, FR-013, T023–T042, T123–T125.

### HIGH

- [X] T089 [US5] **HIGH · F06** Reconcile the delivery order in `plan.md`, `tasks.md` and `validation.md`. The plan prioritizes stopped import while US5 currently gates all of US2 on noisy live controls. Present a decision on allowing isolated CPU import and sizing experiments under the hold, with separate gates for import, live changes, reporting and recovery. Record authorization before changing dependencies. Preserve the active reference, unresolved results and thresholds. Keep adoption, production migration and candidate timing blocked where applicable per plan Phases 0–1, FR-010, FR-015, T022, T043 (partial)
- [X] T090 [US1] **HIGH · F07** Turn the device budget in `capacity.md` into a measured design input before selecting a layout. Derive allowable bytes per event at every simultaneous peak after reserves, retained assets, copies, journals, sorts and restore space. The original 25%-of-expanded-image sensitivity check is historical. Apply the revised format-6 comparison via T120–T122 and T127–T128. The observed 57.29 KiB/event included transients. Check several subset sizes and low-sharing cases, and bring copy reduction forward if a layout meets the relative goal but cannot fit per US1/AC1, SC-001–002, T014, T035, T043, T080 (partial)
- [X] T091 [US1] **HIGH · F08** Connect `scripts/profile_capture.py:storage_snapshot`, `scripts/profile_report.py:storage_interval` and `growth_forecast` to a documented operator workflow and the stopped estimate. `migration_capacity.assess` always passes unknown growth and selects the work device. Validate run, build, policy, catalog, layout, work mix, interval continuity and save peaks. Report measured per-unit growth, transient versus actually reclaimable bytes, next-save margin and earliest limiting device over the stated horizon. Preserve unknown for unsupported inputs. Test a negative next-save margin despite a positive hourly forecast and a known shortage alongside an unknown device per US1/AC3–AC4, FR-001, FR-012, T010, T012, T080 (partial)
- [X] T092 [US1] **HIGH · F09** Map the actual scratch locations in `migration_capacity.guard_for` and check space before `_current` restores into a private store, before catalog projection and during sorts and fresh restore. Distinguish Python temporary storage from SQLite temporary storage when `TMPDIR` and `SQLITE_TMPDIR` differ. Protect the configured reserve on each, reject scratch inside pinned inputs, and exercise separate constrained devices and a full read-only source. Check the real call sites, beyond parameterized tests of `Guard.check` per FR-002, US1/AC1–AC2, T009, T012, T080 (partial)
- [X] T093 [US1] **HIGH · F10** Correct the forecast inputs in `migration_capacity._sample` and `assess`. The reported layout count uses WASM and verdict references instead of checked positions, and three rowid windows do not bound expanded rewrite lineage, origin/recipient fan-out or exact template transfer. Measure checked-position layouts and these independent contributors across generations, outcomes, entries and size classes. Use representative indexed dry writes, reconcile the authoritative event cut, and keep an unsupported peak unknown even when all small audit rows were sampled. Test a small event table with large ancillary state per US1/AC5, FR-001–002, SC-001, T011–T014, T079 (partial)
- [X] T094 [US2] **HIGH · F11** Make `tests/fixtures/storage.py` drive real matched legacy and live inputs. The first mixed block assigns 12 different first outputs to supposedly eligible fits of one entry, a failed fit raises `TypeError` in `pairs()`, and 64 legacy bindings produce one index layout. Separate immutable targets from offered programs, represent failures explicitly and generate the designated signed layouts. Verify counts, fan-out, reuse, outcomes and roots independently through the real readers at small scale before the 401,000-event and 65,536-cursor cases per SC-002–003, T002, T035, T043, T058 (partial)
- [X] T095 [US2] **HIGH · F12** Supplement the repeatability check in `tests/test_storage_parity.py:test_golden` with independently derived expected logical exports in `tests/fixtures/storage_oracle.py`. Current `SELECT *` projections sort some records by digest, omit delivery receipts, work objects, learning steps and other continuation fields, and reuse publisher roots. Preserve ordinals, ownership, original bytes, pending work, credit and next draws across encodings. Use unambiguous typed framing (`b'abc'` and the ordinary two-element list `['binary','616263']` currently hash alike). Reject omissions, permutations and changed stops even after rebuilding derived roots per FR-003–008, SC-004, T004–T005, T023, T036 (partial)
- [X] T096 [US5] **HIGH · F13** Reconcile each offer and release, including work still owned at the deadline, in `tests/fixtures/storage_replay.py`, `scripts/profile_workload.py` and `scripts/profile_report.py`. The sustained demand and offered IDs come from the same loop, queue samples are unused and `maint_done` checks two pending counts. Record independent release receipts, stage balances, parked work, repairs, visible deliveries, pending training, unfinished maintenance and oldest age. Test a dropped release offset by a duplicate and a leaked obligation with unchanged totals per US5/AC1–AC2, FR-014, T016, T018, T021 (partial)
- [X] T097 [US5] **HIGH · F14** Require complete durable observations in `scripts/compare_storage.py` and `scripts/profile_workload.py`. Validate successive save identities from the opening generation, save windows and nanosecond durations, actual post-save updates, restore identity, version, eligible entries, verification work and execution limits. Reconcile varying execution counts against documented cache reuse. Reject missing windows, identical bad save sequences such as 1/4/99, absent fields, invalid clock types and non-finite intermediate values in either arm with the first specific discrepancy per US5/AC2, SC-004, SC-009, T015–T021 (partial)
- [X] T098 [US5] **HIGH · F15** Bind the comparison to the approved reference and actual installed builds in `scripts/profile_storage.py:freeze` and `scripts/compare_storage.py`. A consistent design hash alone does not establish a complete manifest or which release was tested. Verify the required host, wheel, driver and fixture dependencies, guest, runtime, settings, cache conditions and device against independent observations. Distinguish the `14ddde5e` release, the `536ec91b` same-build diagnostic and later common optimizations. Reject mislabeled, incomplete and same-build candidate claims per US5/AC3–AC4, FR-010, SC-009, T001, T017, T020 (partial)
- [X] T099 [US5] **HIGH · F16** Support logically equivalent, physically different stopped cuts in `scripts/profile_storage.py` and `tests/fixtures/storage_replay.py`. `copy_stopped` currently gives both binaries the same physical tree and distinct directory hashes alone stand in for disjoint inputs. Pin the source, converted per-arm manifests and a logical opening export including policy, catalog, saved work, epochs, review positions, learner and RNG. Verify actual workload separation and fresh IDs. Test a changed auxiliary file with duplicate work and equivalent repacks with different physical roots per FR-013–014, SC-004, T017, T021, T040, T081 (partial)
- [X] T100 [US5] **HIGH · F17** Keep `sustained()` in `tests/fixtures/storage_replay.py` as a controlled stress case and add a representative arrival and learner control before drawing live conclusions. It drains each one- or four-fit group, adds an explicit update per offer, skips generation and fitting, and concentrates matches on 16 entries. Compare a bounded continuously backlogged path and a paced path with normal training opportunities, backpressure and save cadence. Reconcile active time including stalls to wall time. Keep fresh, populated synthetic and real stopped cases separate and confirm normal decoded proposals in endurance testing per US5/AC1, FR-014, SC-005, SC-007, T021, T081 (partial)
- [X] T101 [US5] **HIGH · F18** Turn the T022 operator decision into a CPU-first, opt-in diagnostic on the actual `Run` and optimizer in `tests/fixtures/storage_replay.py` and `scripts/profile_storage.py`. Separate preparation, worker service and waits, publication and band queries, native refresh, Python materialization, learner work, saves and post-stop verification. Record support size, CPU versus wall, GC, I/O and scheduling evidence for outliers. Check a fresh paced case and a populated burst. Measure trace overhead and identical work with tracing off. Keep rising cost distinct from unexplained stalls and request only a short targeted HIP trace if CPU evidence leaves a device question per FR-010, FR-014–015, T022, T058 (partial)
- [X] T102 [US5] **HIGH · F19** Make the measurement plan in `specs/010-reduce-discovery-storage/contracts/measurement.md` feasible before launching another matrix. With 17 repeats the synthetic design requires 1,296 training runs plus 612 read blocks just for calibration. Use measured noise, replication needs, completion granularity and checkpoint placement to size fixed-work, latency and fixed-duration blocks separately. Reconcile the matrix freezing the confirmation count before calibration with the contract selecting it from measured noise. Predeclare duration, order, repetitions and stopping rules. Estimate workstation time and copy volume first. Preserve paired resampling, both orders, confidence limits, sample floors and all slow observations. Seek direction on changes to the contract before collecting confirmation data per FR-015, SC-005, SC-007–009, T007, T019–T022 (partial)
- [X] T103 [US4] **HIGH · F20** Resolve the retention promise across `spec.md`, `plan.md`, `contracts/storage.md` and `README.md`. `state.py` exports older compact scoring weights and can retire their optimizer bundles. Distinguish exact historical inspection, scoring, evidence replay and resumable training by generation. Specify mandatory portable evidence and two-copy safety for every layout separately from the optional backup space gain. Obtain a decision on any changed retention guarantee, then test moved historical and recent generations in isolation from OLD and the stage, then with each replica damaged in turn per US4/AC2–AC5, FR-009, FR-018, SC-006, SC-011, T059–T066 (partial)
- [X] T104 [US3] **HIGH · F21** Define the durable evidence for a completed empty screen after work retirement separately from the optional reusable cache. `test_cold_screen_keeps_zero_hits_gaps_origin_scores_and_hidden_failures` in `tests/test_evaluation_recovery.py` checks the empty delivery before saving and a different fit after eviction. Reopen the same miss with all caches absent, contrast it with unfinished coverage and a hidden failure, then change the domain, origin and limits independently. Verify exact scores and gap ownership. Retain sparse proof or rescreen as the approved semantics require without creating one row per miss per US3/AC1–AC3, FR-006–008, T044, T049–T050, T057 (partial)
- [X] T105 [US3] **HIGH · F22** Give trial layouts explicit format and reader dispatch before integration. `admission.rs` infers binary receipts from an ordinal column, `compact.proposal_seen` probes both encodings, and `history.rs` detects a shared header separately. Validate each supported combination once at open, reject mixed or incomplete schemas and preserve old digest checks. Test changed storage IDs, shared WASM with distinct bindings, delivery retry order and learning prefixes through conversion and in listings, donors, review, repair, replay and recovery. Keep isolated trials out of ordinary creation per FR-007, FR-011, SC-004, T029, T045–T048, T051–T056 (partial)
- [X] T106 [US6] **HIGH · F23** Apply the independent reporting oracle to actual checkpoint, transition and resumed draw records. `compare_reporting()` in `tests/fixtures/storage_oracle.py` currently exercises hand-built dictionaries while `variety_trial()` in `tests/fixtures/storage_replay.py` compares a selected behavior digest. Compare exact membership and the approved cut, every unchanged field including failure receipts, search state and next updates, and only the authorized estimate against the oracle. Validate metadata, accuracy labels, persisted size including transition records, rollback and damage. Require explicit staged opt-in and retain exact defaults per FR-016–017, SC-004, SC-010, T070–T078 (partial)
- [X] T107 [US5] **HIGH · F24** Define one release decision record in `contracts/measurement.md` and the reporting tools. The matrix `pass` covers a subset of gates. Bind component and combined decisions to evidence for retained slopes, peak allocation, install and restore, repeated live rates, mature reads, recovery, observer accuracy, endurance and rollback on each applicable target. Reject a missing required result and distinguish a stricter native-engine win from parity. Preserve independent component decisions, unresolved results, fixes and operator responses. Keep the reference when a required result is inconclusive per FR-010, FR-015, SC-002–011, T043, T058, T066, T078, T081–T083 (partial)

### MEDIUM

- [X] T108 [US1] **MEDIUM · F25** Separate diagnostic footprint from discovery allocation in `scripts/profile_storage.py:measure`, `capacity_control` and `live_space`. The parent walks the entire trial directory every 100 ms, including catalog, oracle and readback, while the small next-save control stops without training. Track operation boundaries, allocated versus logical and written bytes, unlinked files, device minima and per-save peaks through retirement. Cross-check with an independent device measurement and a real trained next save. Quantify sampler interference on large copies per FR-001, SC-001, SC-006, T006, T014, T061, T080 (partial)
- [X] T109 [US1] **MEDIUM · F26** Expose sampling limitations in `scripts/profile_storage.py:_sample_keys` and `_sample_table`. A 64-row sample from a 500-key single-period `WITHOUT ROWID` table missed the middle half entirely. Provide bounded interior coverage where possible, disclose unsampled strata or biased ranges, distinguish omitted cells from NULL, and account for large keys fetched before the payload cap. Test sparse, composite and descending keys with late and interior outliers and the no-`dbstat` path per US1/AC5, T011, T079 (partial)
- [X] T110 [US5] **MEDIUM · F27** Separate measured coordinator CPU, shifted coordinator work and all worker CPU in `scripts/profile_storage.py` and `scripts/profile_workload.py`. The current inclusive guard adds every worker cycle, including evaluation. Keep this useful conservative diagnostic, document which charge drives SC-005 and validate it against the production profile. Exercise an isolated worker slowdown and a real transfer of coordinator work. Reconcile worker lifetimes without charging parent sampling or post-stop replay per SC-005, FR-014, T006, T019, T058 (partial)
- [X] T111 [US3] **MEDIUM · F28** Connect the counted metadata and repeated-key controls to timed real point and batch reads. `read_block` always uses the first key and 64 distinct scalar donor calls, while `test_storage_loading.py` separately exercises a synthetic projection. Rotate first, interior and last positions, include duplicate and out-of-order requests, and verify requested-only payloads, supplier changes without generation changes and exact ordering. Report cold open, first lookup and warm calls separately while keeping the combined cold metric per US3/AC4–AC6, SC-008, T019, T047, T054–T055 (partial)
- [X] T112 [US5] **MEDIUM · F29** Preserve usable evidence on interruption in `scripts/profile_storage.py` and `scripts/pilot-storage.sh`. Temporary run logs disappear on failure, the matrix aborts at the first exclusion and a fresh output is required. Record the phase, arm, last durable block, command settings, failure context and exclusions privately. Define safe pair-level retry or continuation with identical pins and both positions rerun, without dropping slow rows, mixing changed conditions or counting partial blocks. Exercise a killed child and a changed input per US5/AC3, FR-015, T006, T017, T022 (partial)
- [X] T113 [US5] **MEDIUM · F30** Harden reducer failure reporting in `scripts/compare_storage.py` and `scripts/diagnose_storage.py`. Check types, nonempty roots, numeric ranges and clock resolution before arithmetic. Treat malformed data as unavailable, distinguish changed scientific results from imprecision, and retain stratum, pair, arm, block and field in a redacted diagnosis. Test malformed nested records, missing files, invalid counts and a mixed-revision pilot without traceback-only output or private log disclosure per US5/AC2–AC3, FR-015, T015–T020 (partial)
- [X] T114 [US2] **MEDIUM · F31** Add tests in `tests/test_storage_conversion.py` for event counts and processing cost for `_active_events` and the new current-source reader. Existing re-attestations follow historical links, while live origins are enumerated per recipient. Exercise many-to-many links, explicit exceptions, sparse ordinals and revoked suppliers across two activations. Verify every logical occurrence and review position independently while bounding duplicate decoding, materialized links, scratch and time to the first page. Keep repack separate from reassessment per plan Phase 1, FR-003, FR-011, FR-013, T031–T035, T040–T042 (partial)
- [X] T115 [US6] **MEDIUM · F32** Characterize estimate changes across the `hll-v1` switch in `tests/test_storage_variety.py` and the reporting guide. On existing calibration seed 26001 the independent oracle drops from 113,565 to 113,345 at distinct draw 111,806. Check the native path, save/restore and reporting deltas across the boundary. Explain this uncertainty so a decrease is not interpreted as lost history. It does not by itself fail SC-010. Version and requalify any proposed estimator change per US6/AC2–AC3, FR-016, SC-010, T071, T074, T078 (partial)
- [ ] T116 [US3] **MEDIUM · F33** Make the disposition of each trial explicit in `live.md`, `recovery.md` and the release checklist. Isolate shared SQLite borrowing and tensor hashing by build, then compare binary receipts, shared step boundaries and serial versus parallel range writes at fixed layouts. Check byte parity, damage, failure and fallback before combining wins. Keep one creation path per selected format and remove rejected selectors and duplicate validation logic without losing earlier readers per plan Phases 2a–3, T051, T056, T058, T061–T066, T083 (partial)

### LOW

- [X] T117 [US5] **LOW · F34** Refresh the status and command map in `baseline.md`, `plan.md`, `validation.md` and `quickstart.md`. Date the original CPU freeze and prefix-only sampling, identify the later field sampler, experimental observer and post-stop replay reuse, and distinguish the obsolete short duration probe from the current investigation. Link checked tasks to their limited evidence and mark examples for unavailable commands as future work. Retain earlier measurements with their original build per FR-015, T001, T007, T022, T083 (partial)
- [X] T118 [US5] **LOW · F35** Document and test a private, reproducible handoff for the rate diagnostic in `validation.md`. The paired data reproduce all 24 rate results, but `assess_rates` also needs the original `preflight/design.json` and `preflight/raw.jsonl`. Include those files in the transfer inventory, label a paired-only reanalysis explicitly and distinguish it from checking the launcher end to end. Keep private inputs and machine fingerprints out of published findings per FR-015, T022, T081 (partial)
- [X] T119 [US5] **LOW · F36** Clarify the endurance instructions in `contracts/measurement.md` and `quickstart.md`. A segment lasting 3,900 active seconds with the normal hourly schedule need not include two routine saves. Specify how the separate two-save paced exercise and the representative uninterrupted system profile can share evidence when both conditions hold. Count actual save boundaries and post-save learning, preserve the normal schedule and avoid a redundant HIP run per SC-005, SC-007, T021, T081 (partial)

## Phase 11 — Direct format-6 migration

**Direct migration controls.** This phase brings together
US1, US2, US4 and US5. Follow the [dependencies](#dependencies-and-execution-order)
alongside the original tasks. Begin with the source and accounting on
disposable copies. The operator approved isolated CPU timing of sharded
Parquet against SQLite on these copies. Training comparisons, production
access and adoption remain on hold. Earlier results qualify only the controls they exercised.

**CPU evidence.** See the [source inventory, size controls and block
trade-off](import.md) and the [review status](results.md). T123 and
T124 cover the common pre-publication resolver and alternative writers
only. The Rust SQLite owner also manages the ordered index for the
optional PyArrow writer. T126 covers untimed aggregate equivalence.
T128 covers forecast calculations and progress, with full duration
unknown. No checkmark here authorizes migration or selects a layout.

T134–T136 extend T028–T031 and T037–T041 to a private integrated
preview, independent verification, install and training restore. The
existing checker still prepares proofs. T125 now includes interruption,
substitution and damage tests on these saves. The release CLI, native
preparation, long-chain repair and retirement checks and operational
rollback remain open. T129 still needs the actual T082 review.

T138–T141 extend the same installed cuts to active publication and
reader checks from T034, T036, T052 and T053. They cover the integrated
CPU comparison only. The ordinary importer remains an independent
control. The live release, scale and workstation gates stay separate.

### Establish the source and qualify the accounting

- [X] T120 [P] [US1] Freeze a format-6 inventory and dependency graph in `tests/fixtures/storage_oracle.py` and `scripts/profile_storage.py`. Record producer, publication, catalog, seals, exact templates, referenced lineage, distinct objects and per-device allocations. Build closed subsets without expanding shared results or double-counting history. Test sparse generations, missing references and unused files in `tests/test_storage_parity.py`.
- [X] T121 [P] [US2] Extend `tests/fixtures/storage.py` and `tests/test_migration_binary.py` with the [workstation sample](capacity.md#checked-positions-in-the-stopped-source) as a calibration shape, synthetic frequency skew, 64 signed runs, all-unique, huge, irregular and noncanonical positions. Validate every expanded byte and digest against the original. Check that equal layouts never merge different prompts or qualification outcomes.
- [X] T122 [US1] Implement the [format-6 comparison](contracts/measurement.md#format-6-comparison) in `scripts/profile_storage.py` and `scripts/compare_storage.py`. Test both ratios, empty cuts, newly required facts, inflated deductions, duplicate credits, missing indexes, changed template mode, unrelated history, an expanded denominator and unknown inputs in `tests/test_storage_comparison.py`. Verify that adjustments cannot lower the physical peak.

### Exercise both layouts on disposable CPU copies

- [X] T123 [US2] Add the SQLite arm in `crates/oeis-core/src/discovery/storage.sql` and `crates/oeis-core/src/discovery/objects.rs`. Keep metadata searchable. Compare inline, shared and bounded compressed blocks for settled detail. Verify single-result and ordered batch reconstruction, duplicate keys, oversized records, corrupt blocks and decoded bytes in `tests/test_storage_loading.py`.
- [X] T124 [US2] Prototype immutable Parquet segments under the same resolver in `crates/oeis-core/src/discovery/` with isolated optional dependencies. Implement stable IDs, generation and ordinal columns, byte-bounded groups, SQLite location indexes, manifest binding and exact exception decoding. Test short final groups, duplicate requests, absent vs null fields, huge decimals and wrong segment locations against T123 on the same input in `tests/test_storage_parity.py`.
- [X] T125 [US4] Join segment publication to T037–T039 in `src/oeis_learn/migration_stage.py` and `crates/oeis-core/src/discovery/migration/chunk.rs`. Inject failures before and after sync, rename, ledger commit, seal and install in `tests/test_storage_conversion.py` and `tests/test_paired_recovery.py`. Verify restart from the last authenticated cut, treatment of orphan files, reader pins, two independent copies, single-component damage, relocation and safe cleanup. Apply T059–T060 and T065 on each viable arm.
- [X] T126 [US5] Compare read-only DuckDB aggregates on frozen SQLite and hybrid copies in `scripts/profile_storage.py` against the exact application reader. Join only committed Parquet files by stable identity. Verify counts by generation, status, coverage, pending work and multi-origin support in `tests/test_storage_comparison.py`. Test missing extension, stale inventory and a duplicate join. Keep adoption optional. Record unavailable capability or defer cost timing until authorized.

### Shard and time the isolated comparison

- [X] T130 [US2] Split row-group size from shard size in `src/oeis_learn/evidence_store.py` and `crates/oeis-core/src/discovery/storage.sql`. Move immutable proposal, publication and origin detail into typed Zstandard columns. Retain the SQLite control and ordered indexes. Prove exact reconstruction, bounded point reads, short groups, multiple shards and manifest-only joins in `tests/test_storage_loading.py` and `tests/test_storage_parity.py`.
- [X] T131 [US4] Exercise multi-group commits, interruption, resume, substitution and independent recovery on the private evidence stores in `tests/test_storage_conversion.py`. Implement successive evidence saves in `src/oeis_learn/evidence_snapshots.py` with pinned reads, atomic publication, verified reuse within each independent copy, fallback after damage and safe cleanup. Leave training installation to T125.
- [X] T132 [US5] Add an isolated, counterbalanced CPU comparison to `scripts/profile_storage.py` with tests in `tests/test_storage_comparison.py`. Preserve ordered proof and aggregate parity, logical and allocated bytes, cold and warm lookups, import, page and replay costs, repeated saves, copied bytes and fresh restore. Keep timing separate from correctness suites.
- [X] T133 [US1] Run the paired controls on closed format-6 subsets with repeated and distinct inputs. Document parameters, repetitions, spread, limitations, reproducible commands and the next decision in `import.md` and `results.md`. Retain the independent T022, T088 and T082 gates.

### Install both layouts on small disposable CPU copies

- [X] T134 [US2] Exercise a real format-6 publication through the existing staged migration in `tests/test_installed_evidence.py`. Commit the evidence, hot rows, ordered decisions and cut together. Authenticate and resume without repeating committed checks in `src/oeis_learn/migration.py` and `src/oeis_learn/evidence_store.py`.
- [X] T135 [US4] Seal the layout, policy, ordered inventory and build. Exercise approved apply, interruption, substitution and stale pins. Bind recovery and stopped profile copies to the same independently readable evidence in `src/oeis_learn/state.py`, `src/oeis_learn/migration_stage.py` and `scripts/profile_capture.py`.
- [X] T136 [US2] Resolve installed point, ordered and review reads, original repairs and donor lineage. Compare original export, target decisions, roots and the next CPU learning step to the independent importer. Check physical rewrites and changed catalog activation in `tests/test_installed_evidence.py` and `tests/test_storage_conversion.py`.
- [X] T137 [US1] Account for both installed layouts on the same small stopped cuts. Record reader behavior, hot versus immutable bytes, recovery costs, CPU validation and outstanding limits in `import.md` and `results.md`. Keep the selection and scale gates separate.

### Compact the active publication on the same disposable cuts

- [X] T138 [US2] Extend `tests/test_installed_evidence.py` and the logical export in `tests/fixtures/storage_oracle.py` to distinguish active bytes from exact reader results. Require unchanged seals, order, links, live additions and learner continuation on both layouts.
- [X] T139 [US2] Share executable bytes and repeated proposal, binding and recipient proof data on the private SQLite publication in `src/oeis_learn/publication.py` and `crates/oeis-core/src/discovery/`. Preserve indexed selectors, canonical ordering and exact resolution without reading external shards for active lookups.
- [X] T140 [US4] In `tests/test_installed_evidence.py` exercise missing, misdirected and damaged references, transaction rollback, restart, physical rewrite, recovery and revocation. Check both readers and checkpoint evidence against the original importer. Run the full local CPU suites.
- [X] T141 [US1] Repeat the counterbalanced integrated CPU comparison using `scripts/profile_storage.py` and `scripts/compare_storage.py`. Include donor, review and replay, charge shared objects once, and document the new costs, uncertainty and outstanding gates in `import.md` and `results.md`.

### Repack and reactivate the installed publication

Continue on disposable CPU copies with compact SQLite leading. Retain the
sharded comparison for parity. The T022 and T089 holds still apply.

- [X] T142 [US2] Replace the test-only rewrite with verified, copy-out maintenance of installed saves. Exercise two repacks, pending work, changed pages, interrupted publication, both resumable saves, older replay and source immutability in `tests/test_storage_conversion.py`.
- [X] T143 [US2] Activate a changed catalog directly from an installed compact save through the staged writer and resolver. Check shared proposals, live and historical recipients, revoked rewrites, prefix restart and two successive epochs against the control in `tests/test_installed_evidence.py` and `tests/test_storage_conversion.py`.
- [X] T144 [US1] Use `scripts/storage_peak.py` to observe allocated space across direct preview, apply, cold verification, next save, repacks and later activation on private CPU cuts. Count overlapping inputs, retained assets, private scratch, deleted files and recovery images by device. Check first-page work and distinguish sampled peaks from operational bounds.
- [X] T145 [US1] Run installed CPU validation and record the measured peaks, residual risks, reproducible commands and remaining acceptance work in `import.md` and `results.md`. Keep release and workstation decisions separate.

### Check training operations on installed CPU copies

- [X] T146 [US5] Use `specs/010-reduce-discovery-storage/operation_probe.py` to compare live inputs, publication, refresh, reads, donor lineage, learning and save costs on matched private copies. Keep historical review separate. Alternate order, verify identical work and repeat close measurements. Guard against pulling historical blocks into ordinary learner updates and saves. Record regressions and remaining uncertainty. This component check cannot clear T022.

The [component results](import.md#cost-of-a-repeated-offer) leave
performance open. Carry cache misses, individual offers, donor and
receipt work into T127 and T043. Measure the relevant call frequencies
before estimating a training impact.
Preserve the exact review input digest and both independent saves
when evaluating narrower reads. SC-005, SC-007 and SC-008 remain open.

### Reduce review and publication work on installed copies

- [X] T147 [US2] Profile historical reads in `operation_probe.py`. Exercise byte-identical review inputs, comparison owners, damaged objects, budgets and repeated reads before narrowing SQLite resolution in `src/oeis_learn/evidence_store.py` and `src/oeis_learn/migration.py`. Preserve the full verification and export paths.
- [X] T148 [US3] Isolate repeated publication in `src/oeis_learn/publication.py`. Check redelivery, conflicting immutable bytes, rollback, distinct origins, supplements and withdrawal in `tests/test_installed_evidence.py` before reducing redundant work. Preserve independent verification on every delivery.
- [X] T149 [US5] Repeat the balanced isolated CPU comparisons in `operation_probe.py`, reconcile the work and report typical and tail costs by workload and order in `import.md`. Include receipt, donor and ordinary learning operations.

### Scale and forecast

- [X] T150 [US1] Build closed format-6 calibration and skewed holdout fixtures from the [observed layout aggregates](capacity.md#checked-positions-in-the-stopped-source). Test the generator, measure both installed layouts, charge all required files and recovery copies, and separate raw bytes, sampled peaks and extrapolations. Record discrepancies and limits on applying synthetic results to the workstation. This diagnostic cannot replace T127 or authorize a migration.
- [X] T151 [US1] Run local installed CPU validation, document the sizing procedure and evidence, and update the remaining gates in `results.md`.

The [installed sample results](capacity.md#sizing-installed-format-6-samples)
leave the retention target unmet. Use [Phase 12](#phase-12--retention-and-archive-layout)
for the narrower keys and indexed readers in T029, T034, T041 and T042
before scaling. The synthetic cases cannot replace
real held-out sources or the controlled fixture.

- [ ] T127 [US2] Drive T123 and T124 independently from the same format-6 source in `scripts/profile_storage.py`. Check export, order, target decisions and next learner step, then reconcile retained and peak bytes on the 401,000-event fixture and held-out cuts. After authorization, measure import, point and page reads, aggregate scans, review, save and restore under the [comparison protocol](contracts/measurement.md#sqlite-and-parquet). Charge indexes, temporary and small files, replicas and spill. Preserve any rejected layout's evidence.
- [X] T128 [US1] Extend `src/oeis_learn/migration_capacity.py`, `src/oeis_learn/migration_io.py` and `scripts/profile_report.py` to project elapsed hours and unadjusted device peaks from representative phase observations. Test late slowdown, fixed costs, interruptions, unknown rates and progress beyond estimates in `tests/test_migration_capacity.py`. Report a range through first cold restore and separate next-save risk. Seek direction on unsupported or multi-day forecasts before a full run.
- [X] T129 [US5] Version the [release review](contracts/measurement.md#release-decision-record) in `scripts/compare_storage.py`. Require original source pins, direct-path proof, raw and adjusted accounting, absolute duration, recovery and layout disposition. Test v1 isolation and rejection of a hidden intermediate, stale inputs, substituted denominator or missing full-scale result in `tests/test_storage_comparison.py`. Keep subset readiness distinct from final acceptance. Bind T082 once across relevant reviews. Record the separate DuckDB decision and remaining holds in `specs/010-reduce-discovery-storage/results.md`.

## Phase 12 — Retention and archive layout

**Goal.** Preserve the [historical minimum](contracts/retention.md#the-historical-minimum)
and current discovery behavior with a smaller working database.
Measure the cost of each relationship, each additional save and future
failed attempts separately. No destructive conversion or cleanup of
the operator's state. All six stories retain their P1 priority.

**Order.** T152–T161 are the first deliverable on disposable CPU
copies. Then exercise T162–T165 and T166–T172 independently before
combining them in T173–T175. Focus on installed SQLite first. Reuse
T123–T125 for the external layout. Keep the earlier reader as the
control. Existing permissions cover local operation timings, sizing
and recovery. T022, T089 and release holds still apply.

### US2 and US1 · Establish what has to survive

**Test.** Given only the closed format-6 publication, recover all
original records and explain each byte once per physical copy.
Reclassifying a table or moving it off the active path cannot count as
a saving (FR-001, FR-003–005, FR-010, FR-018, SC-001–002, SC-004).

- [X] T152 [P] [US2] In `tests/fixtures/format6.py` and `tests/fixtures/storage_oracle.py` build a field-by-field oracle from the [format-5 inventory](contracts/retention.md#the-historical-minimum) and the format-6 producer. Include optional origin, attempt, thresholds, rebuild and loop witnesses, missing originals, seals, tags, templates, model history and non-representative failures. Assert exact values, absence, order and export independently of the importer in `tests/test_storage_parity.py`.
- [X] T153 [P] [US1] In `tests/test_migration_capacity.py` and `tests/test_profile_accounting.py` construct disjoint and shared files, two recovery copies, a live tail, optional samples, open deleted files, indexes, rollback and a retained stage. Catch a missing segment, duplicate charge, uncounted pin and a false saving from changing labels.
- [X] T154 [US1] Extend `scripts/evidence_pilot.py` and `scripts/storage_peak.py` to inventory one logical image, current working files, immutable ranges, replicas, diagnostics and simultaneous peaks separately per [data-model.md](data-model.md#capacity) `Capacity.import` and [data-model.md](data-model.md#retention) `Retention.accounting`. Reconcile the [existing six measurements](capacity.md#sizing-installed-format-6-samples) before changing layout. Record gross and marginal bytes in `specs/010-reduce-discovery-storage/capacity.md`.

### US2 and US6 · Use imported evidence directly

**Test.** One result with 100 origins stays one result with 100
independently withdrawable sources. Review, reconstructed public IDs,
replay, historical reports, donors and the next update agree after
two repacks, a restart and a catalog change (FR-003–008, FR-013,
FR-016–018, FR-022, SC-002, SC-004, SC-008).

- [X] T155 [P] [US2] First extend `tests/test_installed_evidence.py` and `tests/test_publication.py` with repeated, broad and distinct cuts, same program from different origins, overlapping live and imported offers, different owners, revoked first supplier, conflicts, supplements and failed or pending checks. Assert order, credit, independent withdrawal and repair. Detect repeated full proposal writes, an origin × recipient expansion and accidental reliance on local key order.
- [X] T156 [US2] With T028–T029, implement the [single occurrence representation](contracts/retention.md#one-event-one-record) in `crates/oeis-core/src/discovery/storage.sql`, `src/oeis_learn/compact.py` and `src/oeis_learn/evidence_store.py` per [data-model.md](data-model.md#occurrence) `Occurrence.order`, `Occurrence.evidence` and `Occurrence.decision`. Keep narrow typed references, a unique source key, explicit exceptions and versioned lookup. Compare required query plans before adding secondary projections.
- [X] T157 [US2] Adapt `src/oeis_learn/migration_checks.py`, `src/oeis_learn/migration_evidence.py`, `src/oeis_learn/migration_io.py` and `crates/oeis-core/src/discovery/publication.rs` with T033–T034. Publish current support directly from verified occurrences without persisting synthetic fits, duplicate selection histories, origin summaries or redundant links. Preserve logical delivery and decision checks, owner exceptions, tie breaks and withdrawal rights. Reuse the independent oracle without requiring the whole engine port for this pilot.
- [X] T158 [US2] Route imported and live lookup through the same resolver in `src/oeis_learn/publication.py`, `src/oeis_learn/migration.py`, `src/oeis_learn/review.py`, `src/oeis_learn/rewrite_failures.py` and `crates/oeis-core/src/discovery/learning.rs` with T041–T042 and T054–T055. Recreate exact public bytes only when needed. Test mixed-origin donors, receipt resolution, attribution, both review orders, replay and quarantine with cold caches and damaged references in `tests/test_storage_loading.py`.
- [X] T159 [US2] Bind the new representation and every required dependency to the logical seal, chunk resume and installation in `crates/oeis-core/src/training_seal.rs`, `src/oeis_learn/migration_stage.py` and `src/oeis_learn/repack.py`. Re-run T088 in `tests/test_storage_conversion.py` with key permutation, stale pins, missing source after install, ordered export, independent restore and activation. Fail altered reconstructed relationships even when totals agree.
- [X] T160 [P] [US6] In `tests/test_storage_variety.py` and `tests/test_random_proposals.py` verify exact historic template keys, period, generation and first use after movement and reactivation. In `src/oeis_learn/migration.py` keep the source generation of each key separate from its activation generation, which `_templates` currently sets to 1. Use one compact exact index in `crates/oeis-core/src/discovery/admission.rs` and `src/oeis_learn/novelty.py` per [data-model.md](data-model.md#variety) `Variety.transition`. Reject same-count substitutions. No sampling or implicit estimator transition. Keep any separately approved future estimate out of the primary comparison.
- [X] T161 [US2] Repeat `specs/010-reduce-discovery-storage/operation_probe.py` and `scripts/storage_peak.py` on matching inputs before scaling. Include the repeated and distinct controls, balanced, skewed and reuse samples, long positions and a changed-policy cut. Compare digest parity, warm and evicted reviews, donor, receipt, publication, update and save costs with `61e237aa`. Record table growth, peaks, slower reads and uncertainty in `specs/010-reduce-discovery-storage/import.md` and `specs/010-reduce-discovery-storage/capacity.md`. Revisit costly projections on the same inputs.

### US4 · Separate working state and sealed history

**Test.** Five saves share unchanged immutable history within each
independent store. A single damaged component leaves a complete recovery
point. Earlier evidence can be inspected, replayed and scored without
OLD, stage or optional diagnostics (FR-009, FR-013, FR-018–019, FR-022,
SC-004, SC-006, SC-011).

- [X] T162 [P] [US4] Extend T059–T060 in `tests/test_paired_recovery.py` and `tests/test_profile_recovery.py` with an unsealed tail, history-only and review-only saves, overlapping readers, partial segment writes, two recent stores and a missing diagnostic directory. Inject failures around sync, manifest, marker, rotation and cleanup. Corrupt each physical copy separately, including shared learner dependencies.
- [X] T163 [US4] With T063 and T125, implement append-only evidence ranges and an indexed active tail in `src/oeis_learn/evidence_snapshots.py`, `src/oeis_learn/state.py` and `src/oeis_learn/checkpoint_pages.py` per [data-model.md](data-model.md#recovery) `Recovery.pair` and `Recovery.assets`. Bind the exact range end and working tail to one save. Reuse unchanged immutable segments only within independently verified stores. Verify no gap or double read across the boundary.
- [X] T164 [US4] Extend T065 in `src/oeis_learn/state.py`, `src/oeis_learn/migration_stage.py`, `src/oeis_learn/repack.py` and `scripts/profile_capture.py` for pins, portable copies, rollback and verified retirement of superseded files. Reject an incomplete inventory. Exercise movement, concurrent pins, ENOSPC and repeated cleanup in `tests/test_recovery.py`. Preserve the distinction between a profile clone and both recovery pairs.
- [X] T165 [US4] Use `scripts/profile_recovery.py` and `scripts/storage_peak.py` for the T061–T066 location comparison. Hold normalization constant. Contrast standalone compact SQLite, independently sealed history and the sharded Parquet alternative. Check five low-change and high-churn saves, cold fallback, historical scoring, next-step parity, bytes copied and total physical space including both replicas. Report component results and unmet release gates in `specs/010-reduce-discovery-storage/recovery.md`.

### US3 · Keep permanent outcomes and optional diagnostic examples

**Test.** Replaying the same arrivals with no diagnostics, a full sample
directory or expired samples gives the same admissions, exact counters,
visible feedback, corrections, rewards, learner state and next actions.
A changed retry still fails. Test with an injected clock, without a
24-hour wait (FR-006–009, FR-018–021, SC-003–004, SC-011–012).

- [X] T166 [P] [US3] Extend `tests/test_proposal_receipts.py` and `tests/test_evaluation_recovery.py` for old byte-checked failures, new terminal no-assignment receipts, a solver handoff, retryable exhaustion, parked work, a useful partial match, zero hits, hidden failure and a quarantined rewrite. Test duplicates, changed outcome or bytes, invalid version, corrupt or absent required data, rollback of a mixed batch and late redelivery after restart and expiry.
- [X] T167 [P] [US3] Add clock-driven tests in `tests/test_attempt_samples.py` and launcher cases in `tests/test_status.py`. Cover default, zero, invalid and changed settings, exact expiry, clock jumps, many restarts, a full bucket, inaccessible or truncated files, symlinks, unrelated logs and missing samples. Check redaction, no sample encoding when off and no change to monitoring or explicit profiling.
- [X] T168 [US3] In `src/oeis_learn/evaluation.py`, `src/oeis_learn/attribution.py` and `src/oeis_learn/run.py` reuse existing event counters and bounded distributions per [data-model.md](data-model.md#diagnostic) `Diagnostic.totals`. Increment once on committed transitions. Separate a terminal no-fit from retries, timeouts, visible misses and qualification failures. Preserve unknown reasons. Avoid per-cursor timing rows or changing the training RNG.
- [X] T169 [US3] With T051, implement [new failure receipts](contracts/retention.md#failed-deliveries) in `crates/oeis-core/src/discovery/admission.rs`, `crates/oeis-core/src/discovery/work.sql`, `crates/oeis-core/src/discovery/recovery.rs`, `src/oeis_learn/compact.py` and `src/oeis_learn/evaluation.py` per [data-model.md](data-model.md#attempt) `Attempt.delivery` and `Attempt.order`. Validate the version at admission and restore. Retain required bytes while owned. Test counter and receipt atomicity, moved saves, old strict byte comparison and changed-input rejection with no sample.
- [X] T170 [US3] Implement the [bounded sample store](contracts/retention.md#optional-runtime-capture) in `src/oeis_learn/attempt_samples.py` and post-commit hooks in `src/oeis_learn/evaluation.py` per [data-model.md](data-model.md#diagnostic) `Diagnostic.sample`. Check limits before expensive work. Keep only allowlisted visible data, drop excess without backpressure and sweep only owned files. Measure actual writes including metadata and verify repeated cleanup.
- [X] T171 [US3] Wire `--attempt-sample-hours` and `OEIS_ATTEMPT_SAMPLE_HOURS` through `src/oeis_learn/cli.py`, `src/oeis_learn/run.py` and `scripts/run-hip.sh` per [data-model.md](data-model.md#diagnostic) `Diagnostic.window`. Show effective duration, omissions and deferred cleanup in status. Leave the monitor, progress logs and `profile-hip` independent. Prove invocation changes never alter a checkpoint decision or renew an old sample.
- [X] T172 [US3] In `tests/fixtures/storage_oracle.py`, `tests/fixtures/storage_replay.py` and `tests/test_storage_parity.py` derive expected deliveries independently from the complete test trace. Compare admission order, fitted evidence, every qualification, counters, visibility masks, retries, pinned review inputs, ordered step references, RNG and next update. Attack the comparator with omitted receipts and altered outcomes. Exclude only optional diagnostic content and its own reporting from semantic equivalence.

### US5 · Measure and integrate

**Test.** The comparison detects a smaller database that silently moved
required data, dropped work or lost a retry. No claim of faster training
follows from a storage reduction (FR-001, FR-010, FR-012, FR-014–015,
FR-019–022, SC-001–012 as applicable).

- [X] T173 [US5] Add the [retention comparison](contracts/measurement.md#retention-comparison) to `scripts/profile_storage.py`, `scripts/compare_storage.py` and `tests/test_storage_comparison.py` per [data-model.md](data-model.md#comparison) `Comparison.source` and `Comparison.work`. Measure references, archive placement, receipts and capture independently before combining. Require SC-012 evidence in live and combined parity and recovery reviews with T129. Fail changed scope, output or work. Report disabled and default costs, warmed and cold reads, tails, maintenance, restart and allocations. Repeat close CPU pairs in both orders without concurrent suites.
- [X] T174 [US5] Run all applicable local CPU groups in `tests/README.md` and the targeted checks in `specs/010-reduce-discovery-storage/quickstart.md` on a pinned installed wheel. Publish per-component evidence, unresolved costs, diagnostics lost and remaining holds in `specs/010-reduce-discovery-storage/results.md`. Reuse T127 for the controlled fixture and real held-out cuts when prerequisites permit. Keep T022, T043, T082, T129 and workstation qualification separate. Add no new HIP run for this phase.
- [ ] T175 After acceptance, document defaults, sample limits, exact history, portable backups, rollback and remaining recovery requirements in `README.md` and `specs/010-reduce-discovery-storage/quickstart.md`. With T083 remove rejected selectors, redundant projections, duplicate writers and temporary benchmark instrumentation from `src/oeis_learn/`, `crates/oeis-core/src/discovery/` and `scripts/`. Keep supported readers, independent regression fixtures and the selected measurement path. Repeat affected checks on the cleaned build.

### Dependencies and parallel work

- T152 and T153 are independent. T153 → T154. After T152, T155
  and the T160 tests can run separately. Serialize T160 migration edits
  with T158 and reuse the result in T073–T075. T155 → T156 → T157 → T158 → T159.
  Run T161 after T154, T159 and T160. Use the same initial source
  across layout changes. This is the first useful decision point.
- T162 and T166–T167 can prepare separate fixtures while US2 proceeds.
  T161 and T162 → T163 → T164 → T165. T166 → T168 → T169.
  T167 and T169 → T170 → T171 → T172. Serialize shared schema,
  fixture and writer changes. Do not overlap timings with builds or tests.
- T165 and T172 → T173 → T174. Reuse the relevant Phase 11 and
  original story tasks instead of implementing a second path. T175
  follows actual selection and release approval. Unavailable real cuts,
  production authorization and release measurements stay open.

### Disposition of the CPU work

See the [decision record](results.md), [direct sizing](capacity.md#direct-references-and-exact-template-keys),
[full review correction](import.md#correcting-the-full-review-scan),
[retention evidence](live.md#terminal-attempts-and-diagnostics) and
[recovery measurements](recovery.md#five-saves-after-direct-import).

T064 was conditional. The measured SQLite backup took less time than
verification in every five-save arm. Keep the existing frozen backup
and serial rotation. T061 and T062 use the same save counters and the
independent step reader. The similarly named profile recovery script
handles interrupted profiler output.

The remaining conditions are separate from local parity.

- T022 still needs reproducible same-build rates or a new operator
  decision. A short trace can diagnose variability but cannot qualify
  a comparison. Phase 12 adds no HIP experiment.
- T127 has the [initial samples](validation.md#workstation-storage-samples),
  both [401,000-event installations and held-out cuts](results.md#reconciliation-of-the-two-workstation-reviews)
  and a [capacity analysis](capacity.md#phase-15--sensitivity-to-reuse-in-the-stopped-archive).
  The diagnostic pairs cannot establish the formal timing or peak bounds.
- T035, T043, T058 and T116 need approved build and engine comparisons,
  late rates and a layout decision. The component evidence above does
  not authorize selection.
- T081 and T082 require qualified release comparisons, separately
  authorized workstation conversion, cold restore and rollback.
- T083 and T175 follow acceptance. Keep the working producer, existing
  readers and experimental controls separate until then.

## Phase 13 — Sharded history and incremental training

**Scope.** Develop SQLite with sharded Parquet on disposable copies, using
compact SQLite as the control. Keep one live writer and the same publication,
credit, proposal, training, recovery and authorization rules. This is local
implementation and diagnosis under T089. T022 and the release gates remain
open. No production conversion, workstation run or new default in this phase.

**Independent tests.** Start with T176. T177–T180 may then proceed in
parallel on disjoint files, each starting with its own failing or differential
test. T181 uses only the frozen analysis process. T182–T184 combine the
changes. Do not run timed trials alongside builds, other tests or agents.

- [X] T176 [US5] Check the matched format-6 evidence, last HIP trace and earlier CPU prototypes against the [plan](plan.md), [contracts](contracts/measurement.md#sqlite-and-parquet) and [retention decisions](contracts/retention.md). Freeze the control, cases, measurement boundaries and work comparisons before timing.
- [X] T177 [P] [US2] In `tests/test_storage_loading.py` and `tests/test_installed_evidence.py` cover exact donor refits, wrong owners, stale segments and eviction. In `evidence_store.py`, `evidence_parquet.py` and `retained.py` resolve just the authenticated selection for an already bound donor, reuse bounded open shard readers, and retain full verification for repair, export and restart. Never copy hidden outcomes into edits.
- [X] T178 [P] [US3] In `tests/test_training_snapshot.py` compare incremental and complete projections across competing suppliers, rollback, withdrawals, restoration and origin-only changes. Patch only affected entry and structure keys in `discovery/membership.rs`, `discovery/learning.rs`, `training_snapshot.py` and `publication.py`. Preserve sorted choices, validation, draw order, RNG, step receipts and the next update.
- [X] T179 [P] [US3] In `tests/test_qualification_totals.py` and monitor tests compare independent maxima and all band transitions against current support. In `qualification.py` and `evaluation.py` maintain exact transaction-local changes across all eligible alternatives, withdrawal, conflict, rollback and reopen. Rebuild derived state without adding permanent history.
- [X] T180 [P] [US3] In `tests/test_publication.py` trace work on a new structure for a previously solved entry. In `discovery/publication.rs` avoid the competition query only when the exact key has no incumbent. Exercise normal competition, re-attestation, withdrawal, re-entry and counters.
- [X] T181 [P] [US5] Extend the existing private `scripts/evidence_queries.py` and storage comparison tests for exact Parquet summary columns, duplicate or stale rows and indexed SQLite parity. Keep DuckDB and its local extension optional and isolated. Record the ClickHouse, larger row group, sort order and aggregate alternatives.
- [X] T182 [US5] Exercise `operation_probe.py` on installed compact and hybrid saves with selectable group and shard sizes. Preserve the expanded comparison. Check work, reordered trials, learner proof, independent restore and allocation. Check that the diagnostic trace counts actual rows refreshed.
- [X] T183 [US5] Compare the integrated changes with the pinned build on isolated CPU fixtures including first support, sparse and concentrated winners, bursts and redelivery. Repeat close results in both orders, investigate regressions, and separate donor, active, summary and historical costs. Record limitations in `results.md`.
- [X] T184 [US4] Run the installed CPU suites in `tests/README.md`, native checks, recovery, analytical joins, CLI and offline kernels. Update the plan and quickstart, remove temporary code and document remaining rollout conditions.

### T127 follow-up — Review and controlled sizing

These CPU checks advance the open Phase 11 comparison on disposable
format-6 sources. Production selection, workstation migration and the
sustained comparison retain their existing prerequisites.

- [X] T185 [US2] Test exact review, mutation isolation, limits, page redirection, index and shard substitution on both layouts in `tests/test_storage_loading.py`. Project only the historical review fields and bound authenticated group reuse in `evidence_store.py` and `evidence_parquet.py`. Retain full activation, export and integrity checks.
- [X] T186 [US2] In `scripts/storage_peak.py` and `scripts/evidence_pilot.py` make the long-position fixture comparison practical without retaining a third, expanded history. Prove independent control parity with the original importer on safe cuts, including missing histories. Preserve separate sources for held-out evidence.
- [X] T187 [US5] Compare mixed and ordered reads against the previous wheel. Measure both installed layouts on increasing long-position cuts with identical inputs, independent proofs, first and second save allocation and simultaneous peak samples. Record limitations and the capacity and duration implications for the large fixture.
- [X] T188 [US4] Run the local CPU groups in `tests/README.md` against the pinned build, document reproducible commands and exceptions, and update the remaining gates in `results.md`.

[Repeated release measurements](results.md#repeated-release-comparison)
and [installed sizes](capacity.md#long-position-cuts) cover the small CPU
cuts. A dedicated GitHub-hosted runner completed the measurements after
the original executor disconnected. The CPU groups ran on separate
runners. The [sizing summary](quickstart.md#compare-long-histories-on-cpu)
reports adjacent intervals and preserves individual results when the
settings change. T127 still requires the large controlled fixture and
held-out sources. Keep the training and adoption holds in force.

### T127 follow-up — Repeated event storage

Use the same small, disposable format-6 inputs before deciding whether
to run a larger comparison. The held-out, workstation and adoption
conditions stay in force.

- [X] T189 [US5] Account for first-image growth in the 64, 640 and 2,048-event installed saves by SQLite table, secondary index, unallocated space and external file. Identify the largest common costs and separate single-copy savings from rollback and next-save totals.
- [X] T190 [US2] Add regression coverage for compact repeats, distinct events, missing history and damage before reducing the measured cost in the shared publication path. Preserve every historical fact, deterministic selection, indexed access and independent recovery.
- [X] T191 [US5] Repeat both installations and compare work, growth, operation costs and recovery. Run all CPU groups, remove temporary instrumentation and record the results and remaining risks in the spec directory.

The [page costs](capacity.md#cost-of-a-repeated-event) and
[paired operations](results.md#paired-operation-checks) cover these
three tasks. Both layouts grew more slowly than format 6 on these small
repeats. Keep T127 open for the larger fixture and held-out data.

### T127 follow-up — One block of 40,100 events

- [X] T192 [US2] Run the 2,048 and 40,100-event synthetic CPU cuts on the same release wheel using `scripts/profile_storage.py`. Check both installations against the independent importer and each other through replay and the next update. Reconcile discovery, whole-installation and peak costs in [capacity.md](capacity.md#one-block-of-40100-events) and compare operations in [results.md](results.md#one-block-of-40100-events). Stop before the 401,000-event comparison.

The [reproduction command](quickstart.md#compare-long-histories-on-cpu)
ends at one block. The ten-block and held-out comparisons remain under
T127. The workstation and adoption holds are unchanged.

### T127 follow-up — Prepare the workstation comparison

- [X] T193 [US2] Expose the synthetic long-position comparison through `scripts/pilot-storage.sh` using the existing revision-pinned comparison image. Keep operator paths and GPU devices out of the container. Check space, show progress and package completed evidence on success or failure. [Validate the launcher and both layouts](results.md#installed-validation) on small CPU inputs. Document the [401,000-event command](quickstart.md#run-the-401000-event-comparison-on-the-hip-workstation) without starting it.

## Phase 14 — Direct migration CPU cost and representative sampling

**Decision, 2026-12-28.** The operator authorized isolated CPU migration
timing on disposable inputs, including the engine and worker probes below.
Keep the ongoing 401,000-event diagnostic at `6d6f29ee`. No edits on
the workstation, real-source run, training comparison, threshold change,
layout selection or production migration. Keep T022, T043 and T082 open.

- [X] T194 [US2] Profile a direct format-6 import at the PR head. Separate reading, checks, evidence encoding, publication and verification on repeated long positions and low-sharing inputs. Freeze the same-layout control and comparison method before timing.
- [X] T195 [US2] Add differential and damage tests for repeated work in the shared import path. Remove redundant validation, serialization and hashing where the exact dependencies permit it. Bound reuse, preserve occurrence identities, original bytes, failures and every decision.
- [X] T196 [US2] Move measured costly per-event work into the Rust migration path used by both installed writers. Compare against the pinned reader and verifier, including interrupted and malformed inputs. Preserve independent restore, order, cancellation, stage pins and rollback.
- [X] T197 [US5] Measure direct imports with 1, 2, 4 and 8 workers in isolation. Compare matched releases on identical inputs in both orders, check exact outputs, record startup, CPU, wall, late rates and memory limits. Repeat close comparisons and explain any negative result. Keep exploratory measurements separate from T035 and release qualification.
- [X] T198 [US1] Prepare reproducible held-out format-6 sampling and phase forecasts. Exercise locally on disposable copies, report coverage and uncertainty, include indexing, install, cold restore and peak through the next save. Leave real observations for a separate decision.
- [X] T199 [US4] Record results, reproducible commands and remaining limits. Remove one-off instrumentation and unused branches. Run the installed CPU suites, native tests, recovery, CLI and offline probes from `tests/README.md`. Check the final diff and publish to the existing PR.

Run T194 first. Test before implementation in T195–T196 and T198.
Keep T197 free of profiling, builds and other test activity. Finish with
T199. No private samples or machine logs belong on the branch.

Timing protocol frozen after the separate call profiles. Use the installed
format-6 pilot on identical stopped cuts (640 repeated long results and
1,069 balanced events), rows 128, two groups per commit. Compare the
unchanged 92558c3d release (identical application sources at 6d6f29ee)
and the new wheel in opposite orders with one worker on SQLite. Check both
writers against the original ordered control and learner proof. Sweep
1/2/4/8 in both directions on the shared SQLite path. Use new processes
and disposable destinations, isolate all timed work and distinguish preview,
install and restore. Record first and later commits and worker overhead.

[Results and reproduction](import.md#direct-import-cpu-work-2026-12-28)
include the additional 2,048-event sweep and two extra pairs for the
close one- and two-checker result. The [local rehearsal](validation.md#local-held-out-rehearsal-2026-12-28)
and [validation record](results.md#installed-validation) close this phase.
T035 and T127 retain their formal comparisons and real-source requirements.

## Phase 15 — Sharded history, training reads and migration readiness

**Boundary.** Use the stopped-sample and controlled results to prioritize
SQLite with sharded Parquet for investigation. Keep compact SQLite as a
control. Use disposable CPU copies, the unchanged rules and the earlier
authorization for isolated CPU timing. No new production default, release
qualification, workstation run, conversion or adoption in this phase.

- [X] T200 [US5] Reconcile the 401,000-event and held-out format-6 reviews with the original calibration selection. Record work, eligibility, installed and recovery bytes, operation costs, source differences and limitations in the spec. Freeze the local comparison protocol at `3bea6980`.
- [X] T201 [P] [US1] Exercise the coverage and full-volume forecast on both real samples in `scripts/storage_workstation.py` and `tests/test_storage_workstation.py`. Separate occurrence and result reuse, phase scaling, rollback, staging, recovery, next save and unknown peak or runtime terms. Check that missing evidence cannot approve installation.
- [X] T202 [P] [US4] Exercise interrupted multi-group shard publication, resume, fresh install, independent recovery, tampering and rollback on private copies. Extend the relevant migration and installed recovery tests. Fix verified defects without weakening integrity or enabling a full conversion.
- [X] T203 [P] [US3] Instrument a representative, deterministic CPU training replay outside production. Count historical reads by purpose and frequency relative to actual work including edits, transfer, saves and updates. Compare the same requests and outcomes on both layouts. Exercise a fallback where the ordinary mix misses cold operations.
- [X] T204 [US2] Test authenticated donor selection reuse in memory or indexed SQLite against selective reads, including cold misses, eviction, damage, identity and mutation isolation. Keep only a justified optimization with bounded cost. Preserve exact refit inputs.
- [X] T205 [US2] Profile migration verification and stage restoration on both layouts. Add regression and corruption checks before removing measured redundant work. Preserve independent verification, continuation, ordering and source checks.
- [X] T206 [US5] With no competing jobs, compare small row groups in larger shards, active and cold reads, replay, migration, file counts, recovery, save costs and the pinned control. Repeat close comparisons in reverse order. Record CPU noise, negative results and the limits of generalization.
- [X] T207 [US4] Rehearse readiness and document the remaining production checks and operator decision, including disk reserves, retry and rollback. Remove temporary experiments. Run all local CPU groups, native and offline checks on the installed build, review the diff and publish to the existing PR. Stop before full migration.

T200 precedes the design and timing decisions. T201–T203 can use
independent files. Start each change with a failing or differential check.
Finish T204–T205 before T206. Keep builds, correctness checks and all
other workloads outside timed trials. T207 closes only this local phase.

[Measurements and local validation](results.md#phase-15--workstation-evidence-and-cpu-protocol)
include the low-locality control and both paired repeats on the diverse
fixture. See [remaining operator checks](quickstart.md#before-scheduling-a-full-migration).
T022, formal T127 comparison and production rollout remain open.

## Phase 16 — Qualify the next migration rehearsal

**Decision.** The operator relaxed the historical lookup limit. Keep exact
read behavior, record latency, investigate material changes and charge live
costs to training. Preserve training, save, restore, import, storage and
correctness gates. Keep T022 open until the relevant controls actually
pass. Use the selected sharded candidate and the existing SQLite control on
disposable format-6 samples. No activation, production migration, automatic
adoption, GPU training run or broad engine comparison in this phase.

- [X] T208 [US5] Align SC-008, acceptance examples, measurement contract and plan. Declare the study inputs, controls, costs and hold points before trials. Distinguish estimated capacity, the installed rehearsal, formal approval and the operator's full run.
- [X] T209 [P] [US1] Replace the generic estimate for compact layouts with per-layout accounting for occurrence and result reuse, groups, indexes, replicas, real source and learner assets, staging, scratch, reserves and next save. Exercise both layouts and unknown cases on CPU. Keep estimates read-only and show uncertainty.
- [X] T210 [P] [US5] Update the comparison and release checks to report historical point and donor tail latency without a fixed percentage veto. Preserve exact work, sample quality, calibration and every other limit. Reassess earlier calibration evidence and classify unresolved criteria. Test noisy and incomplete controls.
- [X] T211 [P] [US2] Build a larger reproducible format-6 sample from the stopped publication. Exclude entire results and templates from both earlier cuts. Bound capture work, verify closure and handle small or sparse populations explicitly. Preserve existing sample protocols.
- [X] T212 [US3] Investigate scattered donor and historical reads against the pinned CPU evidence. Measure exact ordered random reads with low locality on the new path. Keep changes only where justified. Report request counts, cold and warm tails, work digests and limitations separately from training.
- [X] T213 [US4] On the larger private cut, force an interruption after a committed prefix, exercise the real reserve guard, resume, compare against the uninterrupted control, reopen, save, test rollback and independent fallback after damage. Protect source and catalog and keep fault injection confined to disposable data.
- [X] T214 [US2] Combine measurement and rehearsal in one CPU-only workstation command with shared locks, read-only inputs, progress, preserved partial reports, a compact allowlisted ZIP and an ETA. Test command routing, failure paths and a real local dry run. Document how to make the final layout and migration decision from the returned evidence.
- [X] T215 [US5] Validate the installed build on all local CPU groups, probes, CLI, native and offline kernel checks. Review the diff, record evidence, remove temporary experiments and publish to the PR. Hand off only the workstation rehearsal. Leave T082 and adoption on hold.

T208 precedes the three independent tasks. Start behavior changes with
tests. Keep timed diagnostics isolated. T212–T214 share the installed
pilot and run in sequence. T215 closes local work. The operator runs
the workstation command separately. The returned measurements determine
the layout recommendation and whether to request full-run authorization.

See the [local validation](results.md#phase-16-local-validation),
[estimator check](capacity.md#out-of-sample-check-on-the-local-rehearsal)
and [workstation handoff](quickstart.md#rehearse-on-the-stopped-workstation).

## Phase 17 — Choose the layout and prepare a read-only production preflight

The operator approved local preparation. Stop at the preflight handoff.
No workstation conversion, activation, training, T022 waiver or release
decision is authorized. Preserve the format-6 publication and rollback
reader. Use tests before changes and keep timed work isolated.

- [X] T216 [US2] Reconcile both new workstation cuts and recovery against the controls. Record the SQLite working store with sharded Parquet selection in plan.md and results.md. Pin one checker, 128 rows and eight groups for the operator path while keeping the two-group comparison reproducible.
- [X] T217 [P] [US1] Recalibrate migration_capacity.py and storage_workstation.py from the nested cuts. Price the real rollback assets and learner separately from sampled discovery, account for geometry, recovery, reserve, skew and missing evidence. Check both layouts against observed sizes and stress cases in tests and capacity.md.
- [X] T218 [P] [US2] Investigate preparation and publication verification, redundancy, cache scope and parallelism using the workstation breakdown and isolated local controls. Keep only justified changes with differential and corruption checks. Record the result and remaining time risk in import.md.
- [X] T219 [US4] Exercise production file counts locally on a real filesystem. Check inventory, reopen, independent copies, corruption, recovery and geometry costs. Report filesystem, inode, byte and extrapolation limits in recovery.md.
- [X] T220 [US2] Provide one repeatable operator command for resumable private preparation with build and input pins, progress, disk safeguards and a sealed report. Require a separate explicit digest decision for installation to a distinct destination. Exercise pressure, changed inputs, damage, retries, rollback and interruption on disposable fixtures.
- [X] T221 [US1] Provide a read-only preflight for that exact setup, with stopped-source and catalog checks, aggregate capacity, blockers, uncertainty, estimated duration, safe paths, locks and a small review archive. Validate the launcher and packaged CPU build, document the operator boundary and run all local CPU checks. Hand off only the preflight command and ETA.

T216 precedes T217–T219. Finish the two local investigations outside
any other timed checks. Verify T220 and T221 together before handoff.
Workstation observations and authorization of T082 remain separate.

See the [installed validation](validation.md#phase-17--operator-boundary),
[updated free-space scenarios](capacity.md#operator-update-after-cleanup)
and [read-only handoff](quickstart.md#read-only-format-6-preflight).

### Phase 17 follow-up — Guarded start

- [X] T222 [US1, US2] Add an explicit opt-in command for preparation immediately after preflight. Bind it to the reviewed rehearsal fingerprint and census. Check current integrity, blockers, sampled coverage, devices and the stress margin through the next save after reserve before creating the stage. Keep read-only preflight, resumability and manual installation separate. Test pass and refusal paths with disposable inputs and record the operator contract. No workstation action from the development environment.

The operator and capacity suites passed on disposable CPU inputs (51 tests).
They cover the independent rehearsal fingerprint, changed inputs, a live space
drop, projected shortfall, blockers, incomplete history or layouts, inode
pressure, restart, inspection and explicit installation. The opt-in command
ends at the inactive stage. The workstation run remains an operator action.
