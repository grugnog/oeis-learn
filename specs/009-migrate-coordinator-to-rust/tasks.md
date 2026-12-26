---
description: "Implementation, validation and selection tasks for the Rust discovery coordinator"
---

# Tasks for moving the discovery coordinator to Rust

[Spec 009](spec.md) · [Plan](plan.md) · [Research](research.md) · [Data model](data-model.md) · [Quickstart](quickstart.md) · [Constitution 4.0.0](../../.specify/memory/constitution.md)

**Input and scope** Use the [coordinator](contracts/coordination.md),
[learner and recovery](contracts/learner-recovery.md) and
[validation](contracts/validation.md) contracts. Begin with merged
[8560932b](https://github.com/grugnog/oeis-learn/tree/8560932bcab895313e4ca36937fcb3b566aa7378).
Preserve the existing model, search, solver, rewrite, qualification and fuel
policies. Seek maintainer review before a behavioral change or required
conversion. A negative performance finding can close the study.

The [measurement record](results.md) distinguishes completion of an
experiment from selection for training. Paths under `study/` refer to the
[archived drivers](https://github.com/grugnog/oeis-learn/tree/b16194b3139a22e64af2e2d8f91ec440da4e59fa/specs/009-migrate-coordinator-to-rust/study).
Use the matching test inputs at that commit to reproduce the comparisons.
The [phase 9 comparison](phase-9.md) supersedes the original
[inconclusive selection](results.md#selection-by-responsibility).
The final tree uses one controller. The [decision and coverage](results.md#current-selection)
identify the accepted code and hardware questions still open.

| Phase | Tasks | Independently observable outcome |
| --- | --- | --- |
| 1. Setup | T001–T006 | Reproducible builds, inputs and isolation |
| 2. Foundations | T007–T018 | Reference variation, oracle and private native session |
| 3. US1 · P1 · MVP | T019–T042 | A fitted program can reach every recipient without the learner |
| 4. US2 · P1 | T043–T061 | Every new model step has ordered, valid support |
| 5. US3 · P1 | T062–T078 | A fresh process finds a coherent recovery point |
| 6. US4 · P1 | T079–T094 | Bounded, fair service, repair and drain under pressure |
| 7. US5 · P2 | T095–T113 | Matched evidence and a decision for each proposed move |
| 8. Closure | T114–T123 | One selected production path and reproducible evidence |
| 9. Optimization | T124–T134 | [Native profiles and repeated comparisons](phase-9.md) |
| 10. Cleanup | T135–T169 | [One active implementation per responsibility](cleanup-audit.md) with operator and recovery parity |

**Working conventions** Paths are repository-relative. A new file path
identifies its intended home. Extend existing modules and fixtures where they
already own the behavior. Each linked field resolves to its canonical rule
in the data model. Write the story's contract tests first, demonstrate that
the new cases detect the missing behavior, then implement and rerun them.
Keep existing characterization tests passing. Commit coherent increments.

**Isolation** A `[P]` group can proceed in parallel after its prerequisites.
Keep per-test state, caches and metrics private. Run serial, endurance and
timed work alone, including when other workers or agents are available.
Keep temporary study code outside the installable package and private data
outside Git. Record commands, revisions, input identities, raw paired
measurements, limitations and decisions in the study record. Never promote
a candidate merely because its component benchmark improved.

## Phase 1 — Setup

**Goal** Establish the exact comparison pair and reusable local inputs before changing behavior.

- [X] T001 Open `specs/009-migrate-coordinator-to-rust/results.md` with the [primary outcome](contracts/validation.md#before-comparing-candidates), current assumptions, reference SHA, candidate ledger and stop conditions. Distinguish the earlier HIP capture, the planning probes and the new comparison.
- [X] T002 [P] Prepare a reference worktree and a separate candidate environment using `specs/009-migrate-coordinator-to-rust/quickstart.md`. Check installed wheel and guest identities, lockfiles, toolchain, linked SQLite versions, PyTorch, Z3, CPU limits and free space. Record the exact setup and avoid importing the other checkout.
- [X] T003 [P] Extend `tests/fixtures/evaluation.py` using `tests/fixtures/catalog.py` for the [three fixed cases](research.md#fixed-replies), late divergence, shifted and signed sparse inputs, short and limited sources, duplicate proposals, earlier gaps and overlapping audits. Give each case stable origins and expected observable outcomes.
- [X] T004 [P] Define private per-attempt directories and manifests in `specs/009-migrate-coordinator-to-rust/study/runner.py`. Implement [`Interval.identity`, `Interval.window`, `Interval.observations`](data-model.md#recovery-point-and-measurement), atomic completion and resume by compatible digest. Reject shared writable state and keep failed or partial attempts with reasons.
- [X] T005 [P] Inventory every live work-file reader, mutation, trigger, seal, backup and operator request in `specs/009-migrate-coordinator-to-rust/results.md`. Name its destination owner and distinguish closed images, subprocess readers, caches and the separate request database. Include novelty, review, import and status.
- [X] T006 Run the reference checks and fresh-process drain from `specs/009-migrate-coordinator-to-rust/quickstart.md` with each case in its own directory. Record the selected generation, pending totals and model activity in `specs/009-migrate-coordinator-to-rust/results.md`. Verify successful optimizer steps independently of proposal or discovery counts.

**Checkpoint** The two builds can be identified independently and all input recipes can be recreated without a workstation upload.

## Phase 2 — Foundations for all stories

**Goal** Freeze the oracle, timing protocol and reference before measuring a replacement. Validate the ownership and identity boundary before publishing any native result.

### Reference and independent evidence

- [X] T007 [P] Implement an independent single-recipient oracle in `tests/fixtures/verification.py` using pinned catalog pairs and direct WASM calls. Compute the full visible mask, earliest decisive failure, contiguous and held-out counts, eligibility and weight without invoking the production matcher, publisher or coordinator.
- [X] T008 [P] Build capture and ordered replay in `specs/009-migrate-coordinator-to-rust/study/replay.py` around the reference wheel. Record the starting state, poll groups, fits, claims, raw frames, failure positions, operator events, model boundaries, logical roots and next random choices. Keep payloads local. Emit the first differing event and field on replay.
- [X] T009 [P] Add reference contract tests in `tests/test_profile_accounting.py` for exclusive and nested spans, same-clock correlation, helper CPU, counter resets, missing observations, unused offers and zero denominators. Include both a double-counting fault and a censored cohort.
- [X] T010 [P] Capture byte and type fixtures in `tests/fixtures/publication.py` for old manifests, compressed pins, visible-parent blocks, template IDs, evaluation digests, signed big integers, escaped text, float spellings, BLOBs in TEXT columns and typed row ordering. Retain expected hashes and a regeneration recipe.
- [X] T011 Collect separate opt-in timing and diagnostic passes in `specs/009-migrate-coordinator-to-rust/study/measure.py` using existing timing and profile readers. Split worker CPU and wait, transfer, validation, bookkeeping, SQL, outer release, refill, learner, optimizer and save. Compare observer-off outcomes and quantify overhead before using the measurements.
- [X] T012 Reproduce grouped reference replay against T007 in `specs/009-migrate-coordinator-to-rust/study/replay.py`. Require identical claims and verified roots across fresh destinations for each fixed stream. Include the singleton control and the three fixed slice sizes from [research](research.md#existing-controls-same-logical-results). Preserve the production grouped control.
- [X] T013 Calibrate and freeze the finite mixed arrival schedule in `specs/009-migrate-coordinator-to-rust/study/workload.py` on the reference only. Include starting debt, steady input, burst, overload, quiet, routine save, final drain and durable save. Fix the worker allocation, offered inputs, audit mix, model opportunities and common observation horizon.
- [X] T014 Run the [balanced reference repeats](contracts/validation.md#before-comparing-candidates) in isolation. Publish input hashes, clock boundaries, raw observations, order-specific variation and analysis seed in `specs/009-migrate-coordinator-to-rust/results.md` before any candidate timings. Record missing data and host interference.

### Shared native boundary

- [X] T015 Add the discovery module in `crates/oeis-core/src/lib.rs` and `crates/oeis-core/src/discovery/mod.rs`, enabling the installed rusqlite backup feature in `crates/oeis-core/Cargo.toml`. Refresh `Cargo.lock` only as required. Keep the reducer buildable without PyO3 and verify the guest digest.
- [X] T016 Implement the exclusive session and ordered events in `crates/oeis-core/src/discovery/session.rs` for [`Study.inputs`, `Study.membership`, `Study.save`, `Writer.lock`, `Writer.incarnation`, `Writer.sequence`](data-model.md#identities-and-lifetimes). Test simultaneous open, first-start remnants, repeated saved ticks, stop and lock release in `crates/oeis-core/tests/discovery.rs`.
- [X] T017 Establish private SQLite ownership in `crates/oeis-core/src/discovery/store.rs` and reuse typed row hashing from `crates/oeis-core/src/training_seal.rs`. Verify WAL policy, foreign keys, recursive triggers, savepoint rollback, schema compatibility and consistent reads. Prove the candidate cannot open the same live file through a second SQLite build.
- [X] T018 Implement the identity codec in `crates/oeis-core/src/identity.rs` and `crates/oeis-core/src/discovery/codec.rs` against T010 for [`Evaluation.key`, `Source.identity`, `Source.split`, `Source.pairs`](data-model.md#identities-and-lifetimes). Preserve opaque historic bytes and use compatible encoding for new identity-bearing data. Demonstrate exact equality or stop the incompatible move for review.

**Checkpoint** Block story integration until the reference is reproducible, the independent oracle detects a wrong answer and the private candidate can open and verify a stopped copy without modifying its source.

## Phase 3 — US1 · Finish verification across the catalog (P1, MVP)

**Goal** Handle an entire fit, its recipients and successor work through the
[synchronous coordinator](contracts/coordination.md) on a private database.
Cover FR-001, FR-002, FR-003, FR-004, FR-005 and FR-006.

**Independent test** With no model calls, compare every recipient with T007.
An origin miss must retain its later visible hits. Publish a 24-pair success
while another entry is unfinished, then locate its first failure at pair
11,362. Verify a thousand recipients, duplicate delivery, changed source and
worker replacement with zero duplicate credit or lost work (SC-001).

### Contract and differential tests

- [X] T019 [P] [US1] Extend `tests/test_universal_evaluation.py` to compare every fit source, rare layout, missing position, negative offset, huge integer, incomplete b-file and sparse contradiction with the oracle. Check the disjoint population after each slice and the exact earliest failure after gaps close.
- [X] T020 [P] [US1] Extend `tests/test_shared_execution.py` to count actual guest calls across overlapping origins, sibling continuation, concurrent requests and cache eviction. Vary binding, index, limits, policy and source independently to distinguish arithmetic reuse, verdict reuse and genuine new results.
- [X] T021 [P] [US1] Add worker contract cases in `tests/test_worker_transport.py` for reordered, missing, repeated, oversized and corrupt fragments, size overflow, false completion, unknown tags, forged spill paths, truncated storage and stale incarnations. Include an otherwise valid following member.
- [X] T022 [P] [US1] Add transaction faults to `tests/test_evaluation_recovery.py` before and after recording, refill, release and send. Inject a late conflicting member, source replacement, projection failure, storage exhaustion and ambiguous commit. Check evidence, ownership, counters, reservations and downstream visibility together.
- [X] T023 [P] [US1] Extend `tests/test_rewrite_failures.py` for visible-only misses, full comparisons, refits, invalid-operation changes, resource-only loss or recovery, mixed witnesses and interruption during fallback. Verify mandatory audit behavior with maintenance off.
- [X] T024 [P] [US1] Add poll-order and supervisor cases to `tests/test_worker_recovery.py` for dispatch delay, started solver expiry, complete buffered replies at exit, idle death, blocked consumers, unsent claims and an interrupted suffix. Check that healthy peers retain progress.

### Synchronous publication

- [X] T025 [US1] Implement proposal registration and fit completion in `crates/oeis-core/src/discovery/admission.rs` for [`Proposal.origin`, `Proposal.binding`](data-model.md#identities-and-lifetimes) and [`Fit.resume`](data-model.md#work-and-reservations). Preserve run and cursor idempotence, fast-only capacity decisions, solver escalation and the seeded proper-subset retry. Compare all producing paths against recorded fits.
- [X] T026 [US1] Implement outstanding work transitions in `crates/oeis-core/src/discovery/ledger.rs` using `crates/oeis-core/src/workers/scheduler/obligation.rs` for [`Work.identity`, `Work.progress`, `Work.manifest`, `Work.lease`, `Work.limits`, `Work.state`](data-model.md#work-and-reservations). Verify cursor monotonicity, splitting, joining origins and exclusivity across siblings.
- [X] T027 [US1] Bind object references, pages and gaps to ledger transactions in `crates/oeis-core/src/discovery/store.rs` for [`Load.active`, `Load.stored`, `Load.pins`, `Flow.outstanding`, `Flow.parked`](data-model.md#work-and-reservations). Recompute charges, multiplicity and outstanding recipients independently after every injected rollback.
- [X] T028 [US1] Implement claims in `crates/oeis-core/src/discovery/schedule.rs` using `crates/oeis-core/src/workers/scheduler.rs` and [`Clock.position`](data-model.md#work-and-reservations). Preserve class reservations, waiting and birth precedence, oldest fallback, headroom and fresh-lane pacing. Compare each choice to reference selection with blocked siblings.
- [X] T029 [US1] Route matching through `crates/oeis-core/src/matching/evaluation.rs` and `crates/oeis-core/src/discovery/evaluation.rs` for [`Evidence.partition`, `Evidence.visible`](data-model.md#evidence-and-publication). Preserve visible-only scoring, all prompt layouts and membership accounting for excluded, unavailable and unresolved entries across page boundaries.
- [X] T030 [US1] Integrate worker execution and shared result publication in `src/oeis_learn/qualification.py` and `crates/oeis-core/src/discovery/evaluation.rs` for [`Observation.key`, `Observation.outcome`](data-model.md#identities-and-lifetimes). Retain per-key coordination through cache flush, propagate pinned results across continuations and count interruptions and changed allowances separately.
- [X] T031 [US1] Prepare immutable recipient evidence in `crates/oeis-core/src/discovery/evidence.rs` for [`Evidence.coverage`](data-model.md#evidence-and-publication) and [`Verdict.claim`, `Verdict.result`](data-model.md#identities-and-lifetimes). Validate assignment, provenance, source, complete partition, ordered pairs, progress, terminal reason and digest once. Exercise the independent oracle and reject a correctly hashed false statement.
- [X] T032 [US1] Port comparison decisions to `crates/oeis-core/src/discovery/comparison.rs` using `crates/oeis-core/src/comparison.rs` for [`Evidence.comparison`](data-model.md#evidence-and-publication). Atomically enqueue original re-evaluation and residual audit, preserve hidden-independent feedback and restrict wider revocation to reproduced semantic differences. Retain full rule and maintenance comparisons.
- [X] T033 [US1] Commit [`Publication.effects`, `Publication.events`](data-model.md#evidence-and-publication) in `crates/oeis-core/src/discovery/publication.rs`. Recheck mutable facts against current rows and preceding group effects. Reuse prepared statements and validated values for evidence, links, existing support selection, deliveries, charges, counters and claims. Set up optional tables once and preserve independent recovery verification.
- [X] T034 [US1] Apply adjacent successes in poll order in `crates/oeis-core/src/discovery/session.rs`. Split around fits, failures, due requests and model barriers. Restrict refill to eligible polls and idle seats. Release commands after the outer commit, contain conflicts, replay unaffected uncommitted siblings and reconcile failed sends.
- [X] T035 [US1] Expose bounded private open, submit, advance, inspect and close operations through `crates/oeis-core/src/binding.rs`. Detach during waits and I/O. Keep database handles, Python references and mutable buffers on their owning side. Return stage, identity, committed cursor and cause on errors.
- [X] T036 [US1] Replay the fixed streams on separate reference and candidate copies in `specs/009-migrate-coordinator-to-rust/study/replay.py`. Compare canonical receipts, leases, membership, deliveries, accounting and final roots after each boundary. Document the first difference and rerun T019–T023 before live worker delivery.

### Real workers and integration

- [X] T037 [US1] Implement [`Assignment.identity`, `Result.assignment`, `Result.fragments`](data-model.md#evidence-and-publication) in `crates/oeis-core/src/workers/transport.rs` and `crates/oeis-core/src/discovery/receipt.rs`. Preserve current outer and advance framing, checked expansion, bounded private spill, exact end and cleanup on every exit. Bind terminal events to the issued member map.
- [X] T038 [US1] Connect the supervisor to the owner in `crates/oeis-core/src/workers/supervisor.rs` and `crates/oeis-core/src/discovery/workers.rs`. Preserve ordered prefixes, independent transport and started-work deadlines, process replacement and cancellation. Reserve bytes and seats before dispatch and keep control delivery available when replies saturate the queue.
- [X] T039 [US1] Wire fast, solver and evaluation worker startup and committed input reads in `src/oeis_learn/workers.py` and `src/oeis_learn/native_workers.py`. Support the existing batched handoff for comparison and direct native delivery of unchanged frames on separate builds. Avoid Python handling per-recipient results in the candidate.
- [X] T040 [US1] Drive real checks and bounded refill from `crates/oeis-core/src/discovery/session.rs` through a private process-pool integration test in `tests/test_universal_evaluation.py`. Verify prompt completion of short siblings, fair dispatch, peer recovery and an empty drain with the learner disconnected.
- [X] T041 [US1] Compare the grouped reference with one-time validation, prepared SQL, batched exchange and direct delivery of unchanged frames in `specs/009-migrate-coordinator-to-rust/study/measure.py`. Isolate each move, including sender CPU, staged bytes, rebuild and cancellation cost. Keep experimental switches out of the public CLI and default training path.
- [X] T042 [US1] Run T019–T024, the native discovery and worker suites, T036 and T040. Record SC-001 outcomes, actual call counts, coverage, failure traces and raw component observations in `specs/009-migrate-coordinator-to-rust/results.md`. Resolve every correctness difference before integrating model updates.

**Checkpoint** The MVP demonstrates the native path on disposable inputs. It must support a full independent replay before it can participate in training.

## Phase 4 — US2 · Learn from the right evidence (P1)

**Goal** Preserve the [learner exchange](contracts/learner-recovery.md#observable-decisions)
through replay, withdrawal and model work. Cover FR-007, FR-008, FR-009,
FR-010 and FR-011.

**Independent test** Replay pinned visible inputs, membership, ordered
polls, model and RNG state on one reproducible backend. Race replacement
and withdrawal around sampling, authorization and completion. Compare
the first differing decision, every successful use and the next model
version and draw. Require zero unsupported updates (SC-002).

### Contract and differential tests

- [X] T043 [P] [US2] Add hidden-only perturbations to `tests/test_proposal_receipts.py`. Hold permitted membership and model fixed while varying hidden values, source hashes, failure positions, cache timing and check order. Compare visible scores, fit subsets, edits, donor inputs and proposal ordering.
- [X] T044 [P] [US2] Extend `tests/test_training_snapshot.py` for incomplete coverage, threshold boundaries, alternatives, representative replacement at constant generation, repeated proposals, multiple origins and reinstatement. Verify exact weights, eligibility, offer counts and surviving lineage.
- [X] T045 [P] [US2] Extend `tests/test_writer_replay.py` with fixed-event replay through first and grouped draws, singleton choices, partial pending groups, catalog read-ahead and buffered proposal release after an update. Compare probabilities, batch boundaries, random state and producing versions.
- [X] T046 [P] [US2] Add deterministic races to `tests/test_learning.py` for withdrawal before and after authorization, unrelated generation change, duplicate completion, caller cancellation, late failure and lost acknowledgment. Compare parameter and optimizer state, gradients, versions, draws and actual usage.
- [X] T047 [P] [US2] Add step-history tests to `tests/test_verification_receipts.py` for repeated keys, wrong origins and weights, damaged draw lengths, missing middle steps, invalid transitions, historical unknown first use and aggregate reconciliation after withdrawal.

### Membership, selection and use

- [X] T048 [US2] Build ordered native training and verified-donor projections in `crates/oeis-core/src/discovery/membership.rs` and `crates/oeis-core/src/donors.rs` using [`Support.proof`, `Support.weight`, `Representative.verdict`, `Representative.origin`](data-model.md#learning-and-handoff). Consume US1 membership events with the existing visible tie break and refresh affected rows even when only lineage changes.
- [X] T049 [US2] Port ordered visible, support and withdrawal delivery to `crates/oeis-core/src/discovery/delivery.rs` using [`Delivery.change`, `Delivery.cursor`](data-model.md#learning-and-handoff). Handle legacy and current FIFO order, bounded folds, interrupted acknowledgment, replay and projection rebuild on a gap. Coalesce learning demand at the reference boundary.
- [X] T050 [US2] Connect retained search data in `crates/oeis-core/src/retained.rs` and `src/oeis_learn/retained.py`. Keep visible edit parents separate from donors, preserve refit premises and contribution order, and rebuild or invalidate changed data without exposing hidden outcomes.
- [X] T051 [US2] Implement pending draws in `crates/oeis-core/src/discovery/learning.rs` for [`Draw.size`, `Draw.sample`](data-model.md#learning-and-handoff). Reconcile against current availability, retain the first immediate update, grouping, fast dispatch and exact order of subdraws. Keep sampling and successful usage separate.
- [X] T052 [US2] Expose a bounded sample operation in `crates/oeis-core/src/binding.rs` over the immutable ordered view. Interleave CPython position sampling and structure selection using the caller's learning stream. Commit sampling and advance RNG once, reject invalid snapshots and recover on uncertainty. Reproduce the [draw probe](research.md#random-draws-and-recovery).
- [X] T053 [US2] Preserve the model loop in `src/oeis_learn/run.py` and `src/oeis_learn/allocation.py` over batched decisions. Keep opportunity and budget order, per-member capacity checks, independent and model sources, edits, transfer, retry seeds, novelty, partial pages and real generating versions. Move all live novelty writes through `crates/oeis-core/src/discovery/admission.rs`.
- [X] T054 [US2] Implement final revalidation and single-use authorization in `crates/oeis-core/src/discovery/learning.rs` and `crates/oeis-core/src/binding.rs` for [`Writer.permit`](data-model.md#identities-and-lifetimes) and [`Update.state`](data-model.md#learning-and-handoff). Include snapshot, epoch, generation, step, version, representative, surviving proposal, target and weight of every occurrence. Queue conflicting changes until completion without holding an SQL transaction across Python.
- [X] T055 [US2] Wire the permit into `src/oeis_learn/learning.py` around the existing optimizer. Reject stale batches before mutation, clear unused gradients, check synchronous CPU results and confirm HIP stream completion including dependencies. Commit success before exposing a new writer version or recomputing cached model outputs.
- [X] T056 [US2] Record successful use in `crates/oeis-core/src/discovery/history.rs` and `crates/oeis-core/src/discovery/publication.rs` for [`SupportRef.id`, `SupportRef.identity`, `Step.number`, `Step.context`, `Step.draws`](data-model.md#successful-step-history). Store the step, first and repeat counts, usage and next version atomically. Bound decoding and expose a bounded offline lookup on a verified copy through `src/oeis_learn/training_snapshot.py`.
- [X] T057 [US2] Establish [`Coverage.range`, `Coverage.digest`](data-model.md#successful-step-history) in `crates/oeis-core/src/discovery/history.rs` at a clean private boundary. Reconcile subsequent usage with the initial aggregates and preserve pre-extension roots. Exercise legacy saves, duplicate keys, gaps and corruption with T047.
- [X] T058 [US2] Implement stop and failure handling in `crates/oeis-core/src/discovery/session.rs` and `src/oeis_learn/run.py`. Keep confirmed unused draws, allow a permitted update to settle, and prohibit new work, retry on changed weights and every save path after possible mutation with an uncertain outcome.
- [X] T059 [US2] Compare packed references with grouped compression in `specs/009-migrate-coordinator-to-rust/study/measure.py`. Report insert and lookup time, logical bytes, physical growth per million steps including backups, verification and restore cost. Label estimates for later comparison with measured save costs.
- [X] T060 [US2] Run the reference and candidate from identical ordered events through the real learner in `specs/009-migrate-coordinator-to-rust/study/replay.py`. Compare proposals, supports, sampled and applied occurrences, versions, cached-output invalidation, optimizer state and the next choice on each stream. Include successful and canceled batches.
- [X] T061 [US2] Run T043–T047 and the current learner, donor, parent and writer suites. Record SC-002, unresolved completion risks and scheduling and mutation CPU costs in `specs/009-migrate-coordinator-to-rust/results.md`. Keep the current proposal algorithms unless a separate exact translation is justified by the measured cost.

**Checkpoint** A bounded training run can explain every new update using immutable evidence. A lost completion forces recovery and cannot trigger an exit save. Run with private state until recovery and operator checks pass.

## Phase 5 — US3 · Resume an interrupted study safely (P1)

**Goal** Publish and recover one coherent pair under the
[durability contract](contracts/learner-recovery.md#live-work-and-durable-publication).
Cover FR-014 and FR-015, including the recovery consequences of FR-003 and FR-009.

**Independent test** Use an untouched current save and a paired uninterrupted
control. Inject interruption at each publication and model boundary, restart
in a new process, replay the accepted event suffix and compare evidence,
outstanding work, model state and next choices. Require common recovery
selection, explicit failures, historical access and rollback (SC-003).

### Recovery tests

- [X] T062 [P] [US3] Add an interruption matrix to `tests/test_paired_recovery.py` covering freeze, standalone backup, learner serialization, sync, marker replacement, page retirement and interrupted first start. Inject a failed directory sync and prove previous verified pairs remain available.
- [X] T063 [P] [US3] Extend `tests/test_recovery.py` with fresh-process loss around optimizer mutation and usage recording, pending fits, signed gaps, buffered pages, deliveries, mandatory audits, interrupted review and repair. Compare with uninterrupted replay through the next draw and proposal.
- [X] T064 [P] [US3] Exercise a shared selection fixture in `tests/test_profile_collection.py` for stale or corrupt roots, damaged step history, broken page ranges, duplicate generations, valid hashes with invalid model state, no usable pair, transient allocation or I/O failure and unavailable catalog. Check reportable rejection reasons.
- [X] T065 [P] [US3] Extend `tests/test_migration.py` with an aggregate-only current save, old policy evidence, historical scoring, stopped format-6 preview and apply, changed preview digest, relocated predecessor and rollback using the original binary. Assert source digests remain unchanged.

### Freeze, publish and reopen

- [X] T066 [US3] Implement the ordered freeze in `crates/oeis-core/src/discovery/recovery.rs` and `src/oeis_learn/run.py` for [`Recovery.state`](data-model.md#recovery-point-and-measurement). Settle permits and accepted deliveries, pause publication, preserve in-flight fit cursors, retry history, retained parents, policy, pending review and repair, catalog read-ahead and backend RNGs. Exclude late replies.
- [X] T067 [US3] Implement consistent live verification and standalone backup in `crates/oeis-core/src/discovery/store.rs` and `crates/oeis-core/src/training_seal.rs`. Reconstruct pins, ledger, coverage, evidence, membership, learning aggregates and step history from authoritative rows. Compare incremental and cold seals with T010.
- [X] T068 [US3] Preserve the Python learner bundle and optimizer serialization in `src/oeis_learn/state.py`. Pair its paused version and RNGs with the exact native freeze token, capture an unchanged offline learner only after verification, and refuse stale, mismatched or unresolved completions.
- [X] T069 [US3] Coordinate durable publication in `crates/oeis-core/src/discovery/recovery.rs` for [`Recovery.pair`](data-model.md#recovery-point-and-measurement). Keep the marker format and strict settings, seal step coverage separately, allocate above occupied generations and preserve the accepted parent. Install and sync both images, atomically publish and sync the marker, then allow retirement.
- [X] T070 [US3] Preserve page sharing and scoring access in `src/oeis_learn/checkpoint_pages.py` and `src/oeis_learn/state.py`. Verify reachable immutable ranges and retained learner digests before retirement, keep both verified training pairs and preserve full historical learners when compact verification fails.
- [X] T071 [US3] Implement read-only candidate evaluation in `crates/oeis-core/src/discovery/recovery.rs` with isolated CPU learner checks in `src/oeis_learn/state.py`. Apply the [same selection rule](contracts/learner-recovery.md#one-recovery-decision) before any installation. Separate damage from transient failure, unsupported formats and settings mismatch. Restore caller RNGs after probes.
- [X] T072 [US3] Route training, current status, review and profile capture through the shared decision in `src/oeis_learn/run.py`, `src/oeis_learn/review.py` and `scripts/profile_capture.py`. Propagate selected and rejected generations and reasons. Keep explicitly requested historical and work-only comparisons pinned.
- [X] T073 [US3] Restore the chosen copy under the writer lock in `crates/oeis-core/src/discovery/recovery.rs`. Rebuild ordered indexes and counters, invalidate transport identities, interrupt old leases, restore pending deliveries, draw sizes and policy state and start workers only after validation.
- [X] T074 [US3] Move live review and import destination mutations in `src/oeis_learn/migration.py` and `src/oeis_learn/review.py` behind the native owner. Preserve stopped-source preview, digest checks and independent destination verification. Keep historical reads on verified images and seek review before any new conversion.
- [X] T075 [US3] Audit all consumers from T005 in `src/oeis_learn/evaluation.py`, `src/oeis_learn/novelty.py` and `src/oeis_learn/archive_reader.py`. Switch the candidate to exclusive native live access as one change. Test the candidate in a separate process and private copy with no mixed access to the same live file or dual writes.
- [X] T076 [US3] Exercise listing, related search, scoring, explicit replay and import through `tests/test_list_solutions.py`, `tests/test_related.py` and `tests/test_migration.py`. Check the requested version, policy, digest and evidence precision on both sides of the coverage boundary.
- [X] T077 [US3] Run T062–T065 and the [interruption matrix](plan.md#failure-and-equivalence-checks) from `specs/009-migrate-coordinator-to-rust/study/replay.py`. Verify clean stop, periodic saves with a controlled clock, fresh fallback, actual rollback on the untouched reference and no mixing of trained branches.
- [X] T078 [US3] Record SC-003, paired generation choices, first post-restart decisions, physical storage growth and full save, restore and verification costs in `specs/009-migrate-coordinator-to-rust/results.md`. Reconcile T059 and check that status and profiling cannot silently rewind a healthy run.

**Checkpoint** Current saves resume through the owner on private copies. Earlier readers can still reproduce historical evidence under its original policy. An uncertain generation cannot become a trusted source.

## Phase 6 — US4 · Keep control when verification falls behind (P1)

**Goal** Exercise the [operator contract](contracts/validation.md#operator-contract)
and [pressure controls](contracts/coordination.md#scheduling-under-pressure)
in the running application. Cover FR-012, FR-013 and FR-016.

**Independent test** Mix short work with a long shared group, rare layouts,
deferred audits and an opt-in review. Saturate the queues, interrupt repair,
restart, restore capacity and drain. Each runnable class must receive service.
All recoverable work must finish and the rest must name a reason and next
action. Verify both flow balances and ordinary monitoring (SC-004, SC-007).

### Control and endurance tests

- [X] T079 [P] [US4] Extend `tests/test_obligations.py` with active pressure, saturated parked storage, shared pins, repeated failed handoffs, boundary-sized successors, a lost owner, a new short request and real SQLite exhaustion. Check service and charges through recovery.
- [X] T080 [P] [US4] Extend `tests/test_review_recovery.py` with enrollment watermarks, changed sources, cancellation mid-fan-out, shared subscribers and an interrupted repair pass. Include a new suspension beyond the cutoff and an audit owed with maintenance disabled.
- [X] T081 [P] [US4] Test fixed and automatic sizing across coordinator pauses, delayed completions, blocked transport and worker loss in `tests/test_autoscale.py`. Check observed service, distinct timeout causes, replacement counts and backpressure before new input.
- [X] T082 [P] [US4] Add CLI and monitor cases to `tests/test_progress_monitor.py` and `tests/test_status.py` for idle, busy, waiting, draining, blocked, repaired and recovered sessions. Include band endpoints, repeats, withdrawals, old reports, counter reset and partial windows.
- [X] T083 [P] [US4] Adapt the [8,193-proposal fixture](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279) into a serial case in `tests/test_evaluation_recovery.py`. Keep the eight constants, outstanding identity lease, reduced byte budget, explicit repair, intermediate save after 4,096 service steps and two fresh reopens.

### Live controls and independent validation

- [X] T084 [US4] Connect admission, deferred intake and bounded dispatch in `crates/oeis-core/src/discovery/schedule.rs` and `src/oeis_learn/run.py` to actual stage depths, waiting recipients, storage, fresh work, retirement and claim progress. Keep independent stop and cancellation capacity and report the specific wait condition.
- [X] T085 [US4] Integrate native stage accounting with `src/oeis_learn/autoscale.py` and `crates/oeis-core/src/workers/supervisor.rs`. Preserve default and explicit worker counts, resizing decisions, started-work clocks and service across pauses. Count each completed interval once and release lost reservations.
- [X] T086 [US4] Implement suspension and [`Repair.pass`](data-model.md#work-and-reservations) in `crates/oeis-core/src/discovery/ledger.rs`. Preserve retry shrinking, pinned progress and explicit extra allowances, check source and capacity before reactivation, and resume the original pass without automatically retrying a newly parked item.
- [X] T087 [US4] Implement [`Review.scope`, `Review.cursor`](data-model.md#work-and-reservations) in `crates/oeis-core/src/discovery/review.rs` with operator requests from `src/oeis_learn/review.py`. Respect enrollment, effect order, resource limits, cancellation and shared subscribers. Keep mandatory audit work independent of opt-in maintenance.
- [X] T088 [US4] Route start, resume, repair, review, stop and drain through the owner in `src/oeis_learn/cli.py` and `src/oeis_learn/run.py`. Keep settings and one-action startup. Ensure drain requests no page and no artificial update, saves outstanding fits and returns explicit blockers on exhaustion.
- [X] T089 [US4] Publish inexpensive counters from `crates/oeis-core/src/discovery/session.rs` through `src/oeis_learn/run.py` and `scripts/monitor-progress.py`. Preserve minute updates and inclusive bands. Show current versus historical gains, service by class, live and suspended obligations, recipients, deliveries, audits, age with units, actual learning use, capacity and last save.
- [X] T090 [US4] Verify ordinary CPU and accelerator configuration, saved settings, reference writer and all three device variants in `tests/test_decoder_variants.py` and `tests/test_writer_variants.py`. Exercise CPU-compatible paths and offline kernel checks. Mark any unobserved hardware behavior explicitly.
- [X] T091 [US4] Compare ready selection by prepared SQL and a rebuildable native index in `crates/oeis-core/src/discovery/schedule.rs` using the same committed events. Measure build, invalidation, restart, paging, contention and service cost. Drop the index if selection diverges or its cost outweighs the benefit.
- [X] T092 [US4] Compare fixed 64, 256 and 512 work units with bounded deterministic adaptation for long continuations in `crates/oeis-core/src/discovery/evaluation.rs` and `specs/009-migrate-coordinator-to-rust/study/workload.py`. Check exact coverage, first publication, service gaps, cancellation, lost-work cost and drain. Keep the existing fuel and failure rules.
- [X] T093 [US4] Run T079–T083 serially, including the full endurance case and a separate sustained overload and recovery with real workers. Reconcile every compatible interval, test repair and cancellation from the CLI and compare the final evidence with the [pinned receipts](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279) in `specs/009-migrate-coordinator-to-rust/results.md`.
- [X] T094 [US4] Rehearse the operator workflow in `specs/009-migrate-coordinator-to-rust/quickstart.md` using ordinary reports alone. Reconcile both interrupted and completed runs against saved history. Record SC-004 and SC-007, worst service gaps, pending and suspended balances, and all residual reasons in `specs/009-migrate-coordinator-to-rust/results.md`.

**Checkpoint** Confirm the endurance totals of 8,202 admissions and retirements,
8,193 suspensions and reactivations, 16,388 checks, 16,384 reuses and two
offers. Require zero remaining charge, pins, deliveries and unfinished work
in that case. Keep deliberately blocked cases separate.

## Phase 7 — US5 · Decide whether the change helps discovery (P2)

**Goal** Establish the [integrated effect](contracts/validation.md#three-levels-of-evidence)
and make a supported decision on each proposed change. Cover FR-017,
FR-018, FR-019, FR-020, FR-021 and FR-022.

**Independent test** Replay the frozen inputs in both orders with and
without profiling. Interrupt and resume a comparison. Reconcile completed
work, latency, storage, backlog and use against final receipts. Check that
a faster partial run, changed workload or shifted cost cannot create a false
win. Report SC-005, SC-006, SC-007 and SC-008 separately.

### Measurement and compatibility tests

- [X] T095 [P] [US5] Add profile reconciliation tests in `tests/test_profile_runtime.py` for CPU work moved to helpers, I/O already counted elsewhere, overlapped model work, stopped clocks, routine saves, lost registrations and unmatched completion stamps. Verify ordinary training has no detailed tracing cost enabled.
- [X] T096 [P] [US5] Add report cases in `tests/test_profile_review.py` for zero denominators, retries versus reused verdicts, newly resolved recipients from shared arithmetic, prior offers, never-used cohorts, later withdrawals, censored medians, order reversal and misleading backlog growth.
- [X] T097 [P] [US5] Extend `tests/test_profile_recovery.py` with slow, failed, zero-yield and interrupted cases, input and build drift, corrupted artifacts, older reports and sentinel private values. Verify compatible resume, quarantine, review and regrouping with missing measures labeled.
- [X] T098 [P] [US5] Test overlapped preparation against serial order in `tests/test_worker_replay.py`. Exercise a full result queue during decode, simultaneous fit and review, cancellation, close, permit completion, lost owner and a save barrier. Assert bounded memory and identical committed effects under the same ordered events.

### Instrumentation and candidates

- [X] T099 [US5] Extend detailed collection in `crates/oeis-core/src/workers/supervisor.rs`, `crates/oeis-core/src/discovery/session.rs` and `src/oeis_learn/timing.py`. Correlate monotonic worker completion, transfer, preparation, mutable checks, bookkeeping, storage, commit, refill, delivery, model phases, permit waits and device completion. Keep diagnostic work opt-in and account for unavailable spans.
- [X] T100 [US5] Reconcile the [measurement definitions](contracts/validation.md#measurement-definitions) in `scripts/profile_workload.py` and `scripts/profile_report.py`. Account for coordinator work moved into helpers and workers, inclusive versus exclusive durations, interval intersections, both flow balances and per-activity denominators.
- [X] T101 [US5] Extend `scripts/profile_capture.py`, `scripts/profile_review.py` and `scripts/profile_recovery.py` to preserve generation decisions and compatible partial observations, redact sensitive fields and read older archives. Reuse existing manifests and restart logic. Exercise T095–T097 against a compact review archive.
- [X] T102 [US5] Compare a versioned transient binary payload with direct delivery of current frames in `crates/oeis-core/src/workers/transport.rs` and `src/oeis_learn/native_workers.py`. Exercise both ends, crossed versions and malformed lengths. Preserve historical byte-derived IDs and compare spill, copies, CPU and wall time using T041.
- [X] T103 [US5] Drive the same reducer on one owner thread in `crates/oeis-core/src/discovery/session.rs` and `crates/oeis-core/src/binding.rs`. Overlap bounded immutable preparation and authorized independent checks with model work. Demonstrate control progress, orderly shutdown and detached waits. Run T098 and document any dependency limiting safe overlap.
- [X] T104 [US5] Evaluate the measured scheduling and mutation costs from T061 in `specs/009-migrate-coordinator-to-rust/results.md`. Only if material, compare a separately pinned exact translation in `crates/oeis-core/src/discovery/admission.rs` with the current policy and rerun T043, T045 and T060. Record a justified retain decision when no translation is warranted.
- [X] T105 [US5] Run matched serial and overlapping streams with detailed collection disabled and enabled through `specs/009-migrate-coordinator-to-rust/study/replay.py`. Require identical decisions, roots, versions, next draws and obligation balances. Measure overlap, coordination waits and observer cost separately from adoption timings. Preserve historical profiles with absent observations.

### Comparison and decision

- [X] T106 [US5] Run fixed-reply trials alone through `specs/009-migrate-coordinator-to-rust/study/runner.py`. Report total and coordinator CPU including helpers, seconds per 1,000 resolved recipients, completed programs, pairs, reply counts and bytes, per-program work, and median and p95 completion-to-commit time for each workload (SC-005).
- [X] T107 [US5] Run the preselected integrated comparison in `specs/009-migrate-coordinator-to-rust/study/workload.py` with real check workers, model work and learner updates on equal fit arrivals. Include externally delayed inputs, ordinary pauses, periodic save, all recoverable work and final durable save. Report startup and restore separately. Confirm equal coverage and resources before comparing time.
- [X] T108 [US5] Run a separate proposal-to-fit replay with real fast and solver processes and a normal live feedback case in `specs/009-migrate-coordinator-to-rust/study/replay.py`. Check model, independent, edit, refit and transfer paths. Explain timeouts and ordering differences by replay. Keep differing arrivals outside the primary comparison.
- [X] T109 [US5] In `specs/009-migrate-coordinator-to-rust/study/measure.py`, apply the [declared paired analysis](contracts/validation.md#before-comparing-candidates) to T106–T108. Preserve every observation, report both run orders separately and include reference noise, uncertainty and missing measures. Report service by class, same-horizon feedback, served fraction and wait of unserved offers with distinct first and repeat use.
- [X] T110 [US5] Compare the retained combination with each safe removal using `specs/009-migrate-coordinator-to-rust/study/runner.py`. Reconcile work and evidence first. Charge changes in worker CPU, memory traffic, storage, actual save and restore, fairness, hardest checks and model waits. Explain unsafe removals and require measured combined benefit for any slower dependency.
- [X] T111 [US5] Execute the full local validation matrix from `specs/009-migrate-coordinator-to-rust/quickstart.md` on an installed candidate. Run Rust, partitioned pytest, serial endurance, fresh-process recovery, CPU interpreter and offline AMD compilation, monitor, profile review and compatible resume. Record environment, outcomes and any untested device behavior in `specs/009-migrate-coordinator-to-rust/results.md`.
- [X] T112 [US5] Decide in `specs/009-migrate-coordinator-to-rust/results.md` whether any unresolved device effect could reverse selection. If none, document why and finish locally. Otherwise specify the question and estimated setup, active and save time, combine the minimum paired windows through `scripts/profile-hip.py` into one resumable command on private copies of the same stopped save, verify one sanitized `review.zip` and record the result. Obtain agreement before further runs.
- [X] T113 [US5] Publish the decision matrix in `specs/009-migrate-coordinator-to-rust/results.md`. For each proposed move record retain, replace or defer, supporting observations, order sensitivity, shifted costs and limits. Require all correctness, recovery and operator checks plus a primary integrated gain for adoption. Present unresolved risks to the maintainer and keep the reference when evidence is insufficient.

**Checkpoint** A claim of faster discovery requires finishing comparable work
without hiding difficult checks or unused feedback. A short observation cannot
establish long-term learning quality.

## Phase 8 — Selection, cleanup and release validation

**Goal** Apply T113 to every responsibility. Retain one production path and
leave the evidence reproducible for either decision (FR-022, SC-008).

- [X] T114 Pin the last reproducible comparison revision, input recipes and sanitized raw paired observations in `specs/009-migrate-coordinator-to-rust/results.md`. Identify the selected owner, transport, scheduling, learning, recovery and profiling paths and the exact rollback procedure before deleting any trial code.
- [X] T115 On adoption, remove replaced Python admission, ledger, evidence and publication implementations in `src/oeis_learn/evaluation.py`, `src/oeis_learn/obligations.py`, `src/oeis_learn/publication.py` and `src/oeis_learn/compact.py`. Retain required worker and historical readers. For each deferred move, remove its unselected native equivalents in `crates/oeis-core/src/discovery/mod.rs` and its modules instead.
- [X] T116 Reduce `src/oeis_learn/run.py`, `src/oeis_learn/training_snapshot.py`, `src/oeis_learn/retained.py`, `src/oeis_learn/state.py` and `src/oeis_learn/review.py` to the selected responsibilities. Remove superseded projections, parallel writer routes, stale flags and unused shims. Preserve supported reads, current saves and rollback.
- [X] T117 Retire rejected payloads, shadow dispatch, alternate indexes, slice experiments and concurrency selectors from `crates/oeis-core/src/workers/transport.rs`, `crates/oeis-core/src/binding.rs` and `src/oeis_learn/native_workers.py`. Prune dead features and dependencies from `crates/oeis-core/Cargo.toml` and `Cargo.lock` without changing the guest.
- [X] T118 Remove temporary runners, comparison adapters and probes including `specs/009-migrate-coordinator-to-rust/study/runner.py` after verifying that the archived driver can target a separately installed wheel. Preserve reusable regression fixtures in `tests/fixtures/evaluation.py` and operator diagnostics in `scripts/profile-hip.py`. Verify private inputs and raw traces are absent from the diff.
- [X] T119 Migrate tests tied to deleted internals to the selected interfaces in `tests/test_evaluation_recovery.py`, `tests/test_training_snapshot.py` and `tests/test_worker_replay.py`. Consolidate fixtures, remove duplicate trial tests and preserve separate independent oracles. Review serial markers and isolation in `tests/README.md`.
- [X] T120 Update `README.md` and `specs/009-migrate-coordinator-to-rust/quickstart.md` for the selected architecture, actual configuration, monitor signals, attribution coverage, practical repair, profile recovery, historical access and rollback. Check commands against the selected wheel.
- [X] T121 Review the full diff against the pinned baseline and each changed file. Recheck the ownership inventory from T005, exports and retained dependencies in `crates/oeis-core/src/lib.rs` and `src/oeis_learn/cli.py`. Remove stale diagnostics, duplicate paths, trial names and obsolete references. Verify relative links after removing files.
- [X] T122 Rerun the clean installed-wheel and complete local matrix in `specs/009-migrate-coordinator-to-rust/quickstart.md` on the final tree. Repeat endurance, rollback and profile parity. Repeat the isolated integrated comparison using the archived driver when selection or cleanup affects behavior or cost. Reopen T113 on any material reversal.
- [X] T123 Reconcile each requirement and success criterion, unresolved measurements, tested revision, retained costs, cleanup and decision in `specs/009-migrate-coordinator-to-rust/results.md` and `specs/009-migrate-coordinator-to-rust/tasks.md`. Distinguish tested, deferred, rejected and hardware-unobserved outcomes. Leave no claim supported only by a removed trial default.

## Phase 9 — Profile and optimize the Rust implementation

**Goal** Locate the causes of the large difference between shared and
single-recipient publication. Test the strongest safe changes together
before reconsidering the decision at `85828af6`. Follow the existing
[protocol](contracts/validation.md) and keep the workstation free.

- [X] T124 Pin the preserved candidate, control and replay driver. Verify the fixed inputs and installed builds. Predeclare repeated paired trials, order and host noise controls in `phase-9.md`.
- [X] T125 Sample native stacks in the real release build across wide, small and continuation workloads. Attribute publication, SQLite, serialization and hashing costs. Separate inclusive samples from exclusive samples and verify coverage.
- [X] T126 Count Python/native transitions and identify unnecessary Python representations in `publication.py`, `evaluation.py` and the Rust bindings. Add regression tests for ownership, exact bytes and ordering before changing the boundary.
- [X] T127 Measure allocations, short-lived copies and repeated validation. Optimize the hottest safe paths under `crates/oeis-core/src/discovery/`. Keep independent input validation, collision checks and rollback at every trust boundary.
- [X] T128 Measure and improve repeated bookkeeping and transactional writes in the ledger, evidence and publication paths. Verify batching, dependent claims, cancellation and late failure against the fixed oracle.
- [X] T129 Profile save and restore on a populated checkpoint. Remove demonstrably redundant work where safe. Retest damage, verified fallback, maintenance and restart. Never trust an unverified image.
- [X] T130 Compare release code generation, link-time optimization and an alternative allocator locally. Include build costs, portability and process-wide effects. Keep temporary flags and tools outside normal training.
- [X] T131 Check exact replay and run isolated component comparisons of the combined changes and controls. Repeat close measurements. Record limits, regressions, per-program and per-recipient costs.
- [X] T132 Repeat end-to-end comparisons including real checks, optimizer, ordinary pauses, drain, durable save and separate restore. Alternate order, calibrate on reference pairs, retain every attempt and reconcile equivalent work before evaluating changes.
- [X] T133 Select one path using SC-001 through SC-008. Preserve the optimized Rust revision, measurement recipe and sanitized results. Remove temporary diagnostics and rejected alternatives from the active tree. Document any hardware question for later.
- [X] T134 Complete Rust and installed-wheel CPU validation, all pytest partitions, compiler and interpreter checks, operator rehearsal, profile parity, replay, rollback and endurance. Reconcile results, review the diff and update the operator instructions and decision after cleanup.

## Phase 10 — Remove superseded discovery code without changing behavior

**Goal** Finish the cleanup of Specs 008 and 009 on the selected Rust
coordinator. Use the [file-by-file audit](cleanup-audit.md) for the exact
scope, including the migration changes merged between them. This is one
phase across both specs. Earlier completion marks describe the original
releases. Use paths under
`src/oeis_learn/` for Python modules and `crates/oeis-core/src/` for Rust
modules unless a longer path is given.

**Acceptance** One implementation per responsibility, with CPU operation
and all three device decoders preserved. Keep the run, monitor, profile
and migration workflows and their dependencies. Keep the other public
commands and existing semantics. Do not change search, budgets, evidence,
formats, defaults or measured work to make a deletion easier. If an item
would require a behavioral decision, stop and ask before changing it.

The [audit findings](cleanup-audit.md#what-should-disappear) distinguish
deletions from changes that need a replacement first. Record a retained
dependency and its caller if it falsifies a proposed removal. Do not
silently change the behavior of a supported command to close a task.

### Establish what must survive

- [ ] T135 Pin the pre-cleanup head and refresh the three comparisons in [the audit](cleanup-audit.md#coverage). Trace every new caller, including dynamic PyO3 calls, subprocesses, packaged entry points and private test helpers. Record a disposition for any changed path outside that inventory.
- [ ] T136 Capture small deterministic controls on private copies before editing. Use `tests/fixtures/`, `tests/workstation_smoke.py` and [the operator contract](contracts/validation.md#operator-contract) to freeze CLI defaults, run and profile launches, archived queries, migration receipts, ordered replies, visible parents, proposals, RNG states, verdicts, offers, model steps, recovery and progress. Use fixed event order for exact comparisons. Track scheduling variation separately.

### Retire rejected experiments and old ranking

- [ ] T137 [P] In `tests/test_archive_transfer.py`, `tests/test_proposal_receipts.py` and `tests/test_related.py`, cover original lineage, constant refits, stale membership, version pins and off-target success through the selected donor path or saved query. Split mixed tests before deleting assertions specific to the rejected shortlist.
- [ ] T138 After T137 remove `Run.related_edit`, `attribution.related_origin`, `related.live_membership`, `live_search`, `RelatedSearch.live`, `_selection`, `dispatch` and the incremental live refresh. Simplify `_rank` and `_archive_donors` to the saved query. Preserve `scope.exhaustive`, `scope.shortlist`, `signals`, all four scoring modes, witnesses, stable ties and the selected archive-transfer mutation and refit flow.
- [ ] T139 Remove the corresponding `RelatedIndex.prepare`, `refresh`, `shortlist`, token-prefix and mutable posting maintenance from `crates/oeis-core/src/related.rs` and the shortlist-only `VisibleIndex` and anchors from `donors.rs`. Prune stranded fields and bindings. Keep feature extraction, distinct-entry frequencies, CLI scoring and `Donors`. Check identical ordered query output and seeded donor choices.
- [ ] T140 [P] Transfer any unique signed, trap, loop, fuel or alias regressions to the shipped evaluator tests. Retire the unselected arithmetic exclusion implementation, checker and arm runner under `crates/oeis-core/tests/` in `visible_exclusion.rs` and `support/{producer,exclusion,proofs}.rs`. Remove `OEIS_EXCLUSION_PANEL`, `OEIS_EXCLUSION_ARM` and `PROOF_RESULT`. Retain the independent exhaustive evaluator and link the research oracle to its producing revision in Spec 008.
- [ ] T141 [P] Replace the private archive replay in `tests/test_extended_qualification.py` with self-contained cases for late divergence, long sources, bounded slices and restart. Remove `tests/fixtures/long_controls.py`, private digests and `OEIS_LONG_EXPORT`, `OEIS_LONG_REWRITES` and `OEIS_LONG_SCALE` selectors. Preserve a discoverable isolated synthetic stress case without imposing a runtime gate.
- [ ] T142 [P] Remove timing-only counters, printing and capture bypasses in `tests/test_signature_scaling.py` and trial diagnostics in `crates/oeis-core/tests/simplification.rs`. Replace the historical `study` matrix with named guard and active policy cases where they cover the same risks. Retain distinct cold and warm checks, avoided calls, exact lookup counts, fuel boundaries, rewrite safety and resource outcomes. Check for orphaned fixture imports and unused dependencies.
- [ ] T143 Check downstream bindings before retiring the unreferenced `_native.program_bits` and `COST_VERSION` exports in `binding.rs`. Replace bit-codec-only assertions in `crates/oeis-core/tests/{language,simplification}.rs` with canonical token, assignment and malformed-input tests before dropping the obsolete `grammar.rs` bit codec and private helpers. Preserve writer vocabulary, masks, parser, actual strict token cost and imported evidence.
- [ ] T144 In `simplify/mod.rs`, `binding.rs`, `rewrite.py` and `novelty.py` distinguish active rules, the internal cost baseline, novelty normalization, explicit original execution and historical identifiers. Remove redundant old-policy entry paths and duplicate rule-version selection only after testing frozen replay, refused rewrites, slot maps, empty rules, quarantine and exact novelty keys. Keep one normalization engine.
- [ ] T145 Replace test-only two-field fit requests with the scoped shape from `workers.fit_inputs` in the worker fixtures, discovery, search and scaling tests. Retire `FitRequest::Standalone` and its unscoped cache-key branch in `binding.rs`. Preserve the fast stage, solver fallback, progress callbacks, malformed-member isolation, exact subset key and fit outcomes.

### Separate the test harness from the installed application

- [ ] T146 Remove the unused `attribution.admission_events` classifier. Replace test-only `rewrite_failures.affected_records` and `Publisher.events` with focused fixture assertions over persisted outcomes. Keep the live `CurrentDiscovery`, `affected_selection`, revocation, withdrawal, replay, historical attribution and failure export paths.
- [ ] T147 In `run.py` move test-only `Run.page` and `Run.drain` conveniences to reusable fixtures against `catalog_pages`, production result handling and learner scheduling. Check actual `--drain`, stop and blocked-exit behavior separately. Preserve `drain_step`, periodic saves and the pending final update.
- [ ] T148 In `evaluation.py` separate the shared archive session from `FittedReplay` test construction, explicit restore modes, direct `execute`, `step` and `drain` drivers. Move synchronous driving and test limit overrides to `tests/fixtures/`. Keep a single owner, verified startup under lock, normal dispatch, review-only claims, the verifier used by migration and the same publication and failure code in tests.
- [ ] T149 Remove the unused production eager branch of `FittedBatch.start` and the repeated `prepare=False` calls in `matching.py`, `evaluation.py`, `review.py` and `migration_checks.py`. Adapt fixtures to open the frozen group through the same identity checks. Keep deferred compilation, original fallback, completed-fit validation and saved sparse probes.
- [ ] T150 Trace `native_workers.py`, `workers.py`, `workers/{binding,supervisor,transport}.rs` and `discovery/{receipt,workers}.rs` after T148. Remove local-only frame adapters and injection branches that no longer have a caller. Share framing checks. Preserve real inline, spill, measured, pressure and queue-full processing, bounded decoding, deadlines, stale rejection and acknowledgment only after commit.
- [ ] T151 In `obligations.py` and `discovery/ledger.rs` retire test-only manual split, merge and single-item activation entry points. Transfer invariant tests to Rust or drive production coalescing, interruptions and explicit repair. Keep `Obligation.merge`, inclusion, scope validation, activation inside repair, parked pins, shared byte accounting and supported in-flight work. Check `workers/scheduler/obligation.rs` for newly unreachable helpers.
- [ ] T152 Review the [test-only accessors](cleanup-audit.md#boundaries-to-check-before-deletion) in `binding.rs`, `catalog/published.rs`, `matching/{evaluation,ranges}.rs`, `runtime/budget.rs` and `discovery/store.rs`. Remove purely redundant accessors or move assertions next to the native implementation. Keep independent decoder, page pressure, SQL transaction and guest smoke checks. Never create a separate test implementation of the coordinator.

### Consolidate ownership and isolate historical inputs

- [ ] T153 Replace dual live `visible_delivery` and `visible_order` polling in `evaluation.py` and `discovery/delivery.rs` with one ordered queue. Handle populated earlier inputs exactly once on a verified working copy. Check legacy-first sequence, unset heads, repeated payloads, old and new slots, byte charges, late acknowledgments, interruption and reopen. Keep migration inventory of pending source work. Never drop pending rows.
- [ ] T154 Consolidate fresh schema creation and verified working-copy upgrades across `compact.py`, `evaluation.py`, `obligations.py` and `discovery/{ledger,recovery}.rs`. Create final columns directly for new databases. Confine `slot`, `born`, `first_step`, `work_load.extra` and flow backfill to one upgrade boundary. Check triggers, indexes, pins, foreign keys, unknown first-use history, rollback and idempotence before removing scattered probes.
- [ ] T155 Isolate earlier allocation streams, missing retry seeds, converted fits, older parent receipts and embedded learner summaries at authenticated input boundaries in `allocation.py`, `run.py`, `matching.py`, `retained.py` and `state.py`. Remove dormant experiment decisions while keeping identities, unknown values, draw order, read-ahead, novelty bytes and original retry provenance. Reject unsupported inputs explicitly.
- [ ] T156 In `publication.py` and `training_snapshot.py` retire test-only `refresh_training`, `sample_examples` and unversioned sample shortcuts. Use `advance_training` and versioned `sample_batch` through production permits. Replace `Publisher.learning` and `learning_summary` with independent fixture assertions for aggregate use. Preserve verified per-step lookup and the profiler's `offer_usage`.
- [ ] T157 Remove the unused live `training_rows` list and `CurrentArchive` alias. Consolidate redundant row-to-verdict maps in `CurrentTraining` using the support key already returned by `TrainingIndex` where equivalent. Keep ordered entry and structure selection, Python tensor inputs, unchanged-row identity, exact support, origins and stale-batch invalidation. Check seeded draws, failed updates and resume through `tests/test_training_snapshot.py` and `tests/test_learning.py`.
- [ ] T158 Consolidate `compact.refresh_example` and the winner and offer updates in `discovery/publication.rs` behind one authoritative native operation for admission and withdrawal. Cover empty support, alternate winners, ties, first-offer counts and restoration. Preserve the ordered migration prefix optimization and verify every intermediate offer against full recomputation. Keep `training_seal.rs` rebuild independent.
- [ ] T159 Unify recipient-link eligibility in `publication.linked_proposal`, `discovery/membership.rs::linked` and their history, review and withdrawal consumers. Preserve actual query scope, revoked and missing supporters, recipient-specific re-attestations, replacement order and older historical audit links. Test current, imported, revoked and reused proofs together.
- [ ] T160 Narrow `training_seal.rs` to one current-image hashing path and the required format-6 input verifier. Move `related.saved_search` off the Python connection for current seals first. Preserve immutable path and sidecar checks. Trace `Publisher.verify`, `RecoveryPoints`, staged activation and profile readers. Remove unused incremental-prefix input and duplicate current traversal only after replacing test comparisons with an independent oracle. Keep block boundaries, typed fields, optional-table treatment, pinned transactions and every digest byte.
- [ ] T161 Reconcile repeated policy, binding, coverage and weight calculations in `evidence.py`, `publication.py`, `qualification.py`, `identity.rs` and `discovery/{evidence,membership}.rs`. Remove duplicate production calculations with byte-level agreement tests. Retain independent validation of untrusted worker, cache, imported and restored data and an independent full projection. Check malformed input and no credit across gaps.
- [ ] T162 Keep the `oeis-learn migrate` entry point and its format-6 and current input adapters. Audit `migration.py`, `migration_checks.py`, `migration_io.py` and `migration_stage.py` for superseded pre-batching helpers. Share proof and installation operations while retaining ordered serial and parallel processing, sealed preview reuse, progress, source locks, historical readers, rejection and restart.
- [ ] T163 In `review.py` and `discovery/review.rs` isolate earlier cursor and verdict-only recovery at intake. Consolidate repeated enrollment, scope and linkage decisions. Preserve offline and follow commands, mailbox durability, cancellation, reservations, exact original selection, independent mandatory audits and source changes. Check both recovery suites.

### Verify the shipped surface

- [ ] T164 Exercise `scripts/run-hip.sh`, `scripts/monitor-progress.py`, `scripts/profile-hip.py` and every `scripts/profile_*.py` dependency. Cover the [obsolete worker display fields](cleanup-audit.md#monitor-display-finding) in `tests/test_progress_monitor.py` and distinguish existing failures from regressions. Remove obsolete producer wiring and duplicate report definitions where equivalent. Track the existing monitor defect separately from cleanup. Isolate read-only historical counter translations. Check old and new reports, unavailable fields, intervals, sparse ordinary metrics, detailed trace opt-in, review, recovery, regrouping, redaction and standalone host imports.
- [ ] T165 Update `README.md`, `tests/README.md`, both quickstarts and the Spec 008 retirement notes. Remove trial names and stale switches from active code, comments, fixtures, examples, build inputs and workflow steps. Point historical reproduction instructions at pinned trees. Preserve receipts, accepted decisions, attribution, toolchain, packaged guest, solver loading, licenses and all supported configuration.
- [ ] T166 Recheck references, exported bindings, static and dynamic imports, build features and fixture consumers. Share the repeated catalog projection setup in `tests/fixtures/publication.py` and `tests/test_comparison_rates.py`. Extend `tests/test_retirement.py` for durable ownership or packaging invariants where useful. Avoid a permanent list of historical symbol names. Verify independent expected values and every transferred regression before removing superseded tests.
- [ ] T167 Run the [CPU validation](quickstart.md) and `.github/workflows/cpu.yml` partitions against a clean installed wheel, including locked Rust tests, isolated guest, parallel CPU, serial, offline AMD compilation and interpreter. Run resource-intensive recovery and endurance controls separately. Resolve failures without weakening oracle checks or introducing new timing gates.
- [ ] T168 Compare the T136 controls after cleanup. Exercise CPU start, interruption, save, resume, drain, repair, maintenance, historical access, staged and direct migration, and profile collection and offline replay on disposable inputs. Check launchers with mocked devices. Record any physical HIP coverage gap separately. No workstation performance study is planned.
- [ ] T169 Reconcile every row of [the audit](cleanup-audit.md) against the final diff, including new files, dependencies and actually installed artifacts. Report removals, required exceptions, tests transferred, deferred refactors and validation evidence in `results.md`. Mark closure only after all verified cleanup items pass and behavior matches T136.

**Order** Start with T135–T136. T137–T139 are one dependency chain.
T140–T142 may proceed independently after T136. Transfer regression coverage before
T143–T152 remove helpers. Settle T153–T155 before changing persistence or
projection code in T156–T163. Run T164–T169 on the combined tree.
Keep the [larger refactors](cleanup-audit.md#larger-refactors) separate
from this acceptance decision.

## Dependencies and execution order

```text
Setup (T001–T006)
  → Foundations (T007–T018)
  → US1 · Private native publication and workers (T019–T042)
  → US2 · Learning and usage (T043–T061)
  → US3 · Paired save, restore and ownership change (T062–T078)
  → US4 · Live pressure, operations and endurance (T079–T094)
  → US5 · Integrated comparison and selection (T095–T113)
  → Cleanup and release validation (T114–T123)
  → Native profiling, optimization and repeated trials (T124–T134)
  → Cross-spec cleanup and operator regression checks (T135–T169)
```

All P1 stories use the same writer. The order above keeps the ownership
change atomic. US1 establishes worker service and tests it without a model.
US2 consumes its committed deltas. US3 can then freeze both sides. US4
tests live controls with a recoverable session. US5 needs all four stories
for an adoption decision. Use captured events and seeded fixtures for each
story's independent checks. A private experiment never grants permission
to run two writers on the same live file.

### Parallel examples

The groups below share a starting point and change different files.
Parallelize fixture and test authoring only within a row. Keep large or
timed executions exclusive even when the tests themselves can be written
together.

| Ready after | Independent work |
| --- | --- |
| T001 | T002–T005 prepare builds, input cases, attempt manifests and the ownership inventory. |
| T006 | T007–T010 establish the oracle, capture format, accounting cases and byte fixtures. |
| US1 after T018 | T019–T024 cover the catalog, execution, framing, transaction, rewrite and worker faults independently. |
| US2 after T042 | T043–T047 cover search isolation, membership, proposal order, update races and usage history. |
| US3 after T061 | T062–T065 cover durable files, cold restart, shared selection and historical sources. |
| US4 after T078 | T079–T083 cover storage, review, scaling, reporting and endurance fixtures. Run the stress case alone. |
| US5 after T094 | T095–T098 cover timing, reports, comparison recovery and concurrency barriers. |

### Implementation strategy

1. Deliver T001–T042 as the first demonstrable increment. Compare private
   copies and the independent oracle before changing the learner.
2. Introduce training and recovery behind the private owner. Complete the
   candidate's live ownership change only after all accesses are accounted
   for. Exercise interruption and overload before optimizing overlap.
3. Evaluate the combined candidate and its safe removals. Keep valid partial
   evidence. Follow the measured selection through cleanup and final validation,
   even when the current release wins.
4. Use the selected tree and the [cleanup audit](cleanup-audit.md) to
   remove remaining experiments and duplicate live decisions. Close the
   phase against the same user-visible behavior and preserved evidence.
