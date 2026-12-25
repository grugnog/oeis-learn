# Implementation Plan: Move the discovery coordinator to Rust

**Feature branch** `009-migrate-coordinator-to-rust` | **Date** 2026-12-25 | **Spec** [spec.md](spec.md)

**Input** [Keep discovery and learning moving under heavy verification](spec.md)
and [the original scope and measurements](scoping.md). The comparison
revision is [merged main at 8560932b](https://github.com/grugnog/oeis-learn/tree/8560932bcab895313e4ca36937fcb3b566aa7378).

## Summary

Move admission, worker control, evaluation progress, evidence publication,
retained discovery state, training selection and checkpoint coordination
into one Rust owner. Keep the existing Python learner, PyTorch model,
decoders, CLI and presentation. A completed check can immediately make
a short recipient available and dispatch the next long comparison without
a round trip through the learner.

First build the synchronous Rust path against fixed replies on separate
copies. Move all live work-file access together. Then measure the benefit
of direct worker delivery, reduced encoding, retained scheduling state and
overlap. One logical writer orders every effect. An authorized model update
holds its position in this order until its outcome is known.

The [local reference observations](research.md) found repeated validation
of all 1,104 measured new verdicts. The current grouping already saved
about 95 ms on 192 replies compared with individual release. Preserve
grouped processing as the baseline. The adoption question is whether the
same finite workload finishes sooner, including drain and durable saving,
while verified evidence and learning remain correct.

## Technical Context

| Area | Decision |
| --- | --- |
| Language and versions | Rust 2021, [toolchain 1.100.1 and WASM target](../../rust-toolchain.toml), CPython 3.12 or later. Pin the same Python and Torch builds for replay. |
| Primary dependencies | [oeis-core](../../crates/oeis-core/Cargo.toml), PyO3 0.30.1, rustix, rusqlite 0.43 with bundled SQLite and backup support, serde, SHA-256, Wasmtime 51 and existing Z3. [Python package](../../pyproject.toml) with PyTorch ≥2.15, z3-solver 5.4.1.0 and maturin. No new service. |
| Storage | Live SQLite work ledger and versioned compressed objects, pinned catalog, separate operator requests and rebuildable execution caches. Standalone work backups paired with content-addressed learner bundles and immutable historical pages. |
| Testing | Cargo tests, installed-wheel pytest with isolated fixtures, serial failure and pressure suites, independent WASM oracle, fixed-event differential replay, CPU launches, offline kernel checks and existing profile readers. |
| Target platform | Linux with process supervision and local sockets, CPU and HIP. Exchange host-owned values and explicit device completion. Assume no unified memory. |
| Project type | Local training CLI with an in-process native extension and existing isolated worker processes. |
| Performance goals | Lower coordinator CPU seconds per 1,000 newly resolved recipients. Preselect shorter wall time for identical mixed arrivals through drain and save. Require a gain beyond same-build variation under both orders. |
| Constraints | Preserve existing search, solver, rewrite, credit, fuel, model and save semantics. Use one live SQLite library per file per process. No unbounded queues, speculative credit, dropped recipients or new duration gates. |
| Scale and scope | Single fits with 1,000+ recipients, signed sparse layouts and uncapped b-files. Reproduce 8,193 suspended proposals, restart and repair. Include backlog sizes motivated by the earlier observation of 459,838 outstanding recipients without claiming that its distribution is known. |

## Constitution Check

[Constitution 4.0.0](../../.specify/memory/constitution.md) governs both
reviews. The pre-design check assessed the requested scope. The post-design
check assesses the design and defines the evidence still needed for release.

| Gate | Before research | After design |
| --- | --- | --- |
| I. Learn program structure | Pass. Keep full catalog access, fresh joint model, grammar, independently sampled programs and edits. | Pass. One version per page, exact proposal order and streams, fixed visible inputs and unchanged structure targets. |
| II. Exact answers | Pass. Keep the original signed positions, authenticated end and visible split. | Pass. Universal partition, shared exact results, sparse evidence, retryable gaps, five monitor bands and independent historical replay. |
| III. Evidence and weight | Pass. Preserve complete b-file eligibility and visible-only edit selection. | Pass. Recheck each support at update, preserve weight and alternatives, distinguish offers, samples and actual uses. |
| IV. Workstation time | Pass. Target measured CPU work and reuse native routines. | Pass. Batched in-memory exchanges, ordered overlap, end-to-end comparison and accounting for shifted cost. |
| V. Recovery | Pass. Keep bounded attempts, one-action resume and paired saves. | Pass. One publisher, persisted positions, guarded learner commit, verified predecessor, interruption and rollback tests. |
| Simplification evidence | Pass. Rule changes are outside scope. | Pass. Independent checks, original fallback and mandatory audit remain coupled. Keep full comparisons for rule tests and maintenance. |
| Search policy and governance | Pass. No amendment or distribution change. | Pass. Pin replay and existing controls. Require review for changed decisions or conversion. Keep prior policies and historical evidence reproducible. |

No exception is required. These checks approve a design for testing.
Adoption still depends on the evidence below.

## Project Structure

### Documentation (this feature)

```text
specs/009-migrate-coordinator-to-rust/
├── spec.md
├── scoping.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
├── tasks.md
└── contracts/
    ├── coordination.md
    ├── learner-recovery.md
    └── validation.md
```

### Source code (repository root)

```text
crates/oeis-core/src/
├── discovery/             proposed owner, storage, publication, delivery and recovery
├── workers/               existing scheduler, supervision and transport
├── matching/              matching and evidence primitives
├── retained.rs            retained values and parent projections
├── training_seal.rs       typed row hashing and verification
└── binding.rs             PyO3 session boundary
src/oeis_learn/
├── run.py                 model loop and operator integration
├── learning.py            tensors, optimizer and model completion
├── writer*.py             existing backends and proposal generation
├── state.py               learner serialization and historical access
└── cli.py                 existing commands and controls
scripts/                   monitor and profile capture, recovery and review
tests/                     shared fixtures, replay, interruption and operator suites
```

**Structure decision** Keep the reducer and its typed records independent
of PyO3 so Rust tests can drive the same transitions as the application.
Reuse [native workers](../../crates/oeis-core/src/workers/) and the current
grammar, matcher, execution engine, donor and retention code. Keep bindings
thin. The [data model](data-model.md) maps durable facts to existing tables
and defines the added step history. A derived index can always be rebuilt.

## Implementation sequence and decision points

Each increment has a separately testable outcome. Intermediate comparison
paths run on private copies. Production retains one accepted path.

### 1. Freeze the baseline and independent answers

Capture the merged version's poll groups, ordered decisions, receipts,
private input and frame digests, logical roots and next random choices.
Reproduce the [local probes](research.md#local-observations-before-design)
and extend them to real workers and a learner. Establish a complete
same-build repeat series before candidate timing. Pin the primary workload
and outcome in [the comparison protocol](contracts/validation.md).
Preserve fixed inputs for failure, control and restart cases.

Check each recipient independently against signed source pairs using
single-entry execution. Compare every visible position, held-out length,
first decisive failure, source end, selection, lineage and weight. This
catches defects shared by both coordinators. Preserve the first differing
input, decision and state digest in controlled local replay.

### 2. Prove native publication on isolated work copies

Build the synchronous [coordinator](contracts/coordination.md) from the
inside out. Validate and prepare immutable evidence once. Keep mutable
lease, policy, source, conflict and support checks at commit. Batch prepared
writes and successor claims in the existing release groups. Compare
ordered results after each publication against a different copy owned by
Python. Test constants and arbitrary signed integers, sorted JSON, compressed
identity bytes, typed SQL digests and old pins before issuing live work.

Use the same authority for the work ledger, origin and novelty records,
review, audit, repair, delivery, training, backup and restore. Do not stage
a partial takeover by opening the live WAL through Python and Rust together.
A compatibility failure blocks this cutover until resolved or a conversion
is reviewed. Exit when all reference and independent results agree, including
rollback on failed publication and full storage.

### 3. Connect workers and control pressure

Drive fit, solver and evaluation transitions through the existing isolated
workers. Compare batched Python handoff, direct delivery of current frames
and the compact inner payload in that order. Measure encoding, copies,
spill, validation and commit separately. Compare prepared SQL selection
with a rebuildable ready index. Test fixed and adaptive work per reply
against the current default and preserve configured execution allowances.

Exercise enrollment, cancellation, repair, automatic sizing and fixed seats
under mixed arrivals. Require service for every runnable class. Repeat
loss, partial delivery, full-storage and replacement cases. Exit when the
synchronous native session can drain the finite workload, report remaining
blockers and explain every charge without a learner callback.

### 4. Join the learner and checkpoint at a single ordered boundary

Transfer membership, visible deliveries, retained state, pending draws and
actual usage to the owner. Keep Python's random streams and PyTorch updates
under the [exchange and recovery contract](contracts/learner-recovery.md).
Add verifiable successful-step references without inventing older history.
Benchmark step storage, backup size and restore time. Keep proposal scheduling
and mutation on their current algorithms unless measured cost warrants a
separate exact translation.

Prove save and restore across the old and new generation boundary before
running the full CLI on private copies. Exercise off-line review, cancellation,
shared page retention and the last-good-generation decision under damage.
Require attribution of every new model version and exact next draws after
an uninterrupted run and after a restart.

### 5. Evaluate overlap, integrated benefit and removal

Compare synchronous processing with one owner thread and bounded concurrent
preparation. Progress independent checks while Python generates or trains.
Trace time that useful work actually overlaps, permit waits, device completion
and worker stalls. Keep the same logical decisions. A dependency that
prevents useful overlap is a valid finding. Escalate any proposed policy
change before adoption.

Repeat integrated runs in both orders with each safe removal of an enabling
change. Account for total CPU, memory traffic, storage growth, pauses, new
evidence and actual feedback. Use local evidence first. A workstation
comparison is conditional on an unresolved decision about a device effect.

Record retain, replace or defer per responsibility with raw observations
and costs. If the candidate passes, remove replaced coordination from
`evaluation.py`, `obligations.py`, `publication.py`, `compact.py`,
`training_snapshot.py`, worker adapters and run, review and recovery
helpers. Keep required offline readers and model-facing policy. Remove
temporary selectors and private diagnostic code, update documentation and
rerun the full checks on the selected path. If the benefit is absent or
uncertain, retain the working reference and retire rejected experiments.

## Failure and equivalence checks

| Exercise | Expected result |
| --- | --- |
| Miss the origin, share 1,000 recipients, settle one at 24 and fail another at 11,362 | Publish the short result promptly. Preserve 11,361 consecutive matches for the late failure. Zero duplicate executions at identical limits or missing recipients. |
| Reorder independent replies, repeat an identical or conflicting fragment, corrupt a spill, kill a worker mid-group or replay an old incarnation | Accept only valid current work. No duplicate release. Resume the uncommitted suffix. Report the reason. |
| Interrupt fallback and audit, cancel a subscribed review, withdraw one of multiple supports | Preserve obligations, unaffected support and prior attribution. No additional fallback or award from an audit. |
| Change hidden terms alone, race withdrawal before and after authorization, change support without a generation bump | Preserve visible decisions for fixed permitted inputs. Reject stale batches and keep only valid ordered uses. Compare probabilities, versions, draw boundaries and next random state. |
| Interrupt before and after mutation, receipt, database release, file sync, marker rename and retirement | Fresh process selects the same complete pair for run, status and capture. Protect both predecessors on a failed publication. Verify rollback on an untouched source. |
| Corrupt latest work or learner, fail allocation, deny file access or supply mismatched settings | Reject proven damage with a specific reason. No silent rewind on transient or configuration errors. |
| Exceed active capacity, park 8,193 owners, stop with one lease, resume and interrupt repair after 4,096 steps | Reproduce [the endurance receipts](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279), including 8,202 admissions and retirements, 16,388 checks, 16,384 reuses, two offers and zero residual charges. |
| Interrupt measurements, enable profiling, reset counters and reopen old reports | Preserve compatible completed cases. Detect unknown intervals, report costs once, recover ordinary progress and expose no held-out data. |

## Requirement coverage

The [implementation checklist](tasks.md) groups the work by story and lists
which increments can be validated on private copies before integration.

| Story | Requirements | Success criteria | Design evidence |
| --- | --- | --- | --- |
| Finish verification | FR-001, FR-002, FR-003, FR-004, FR-005, FR-006 | SC-001 | [Publication and transport](contracts/coordination.md) |
| Protect learning | FR-007, FR-008, FR-009, FR-010, FR-011 | SC-002 | [Learner and model order](contracts/learner-recovery.md) |
| Resume safely | FR-014, FR-015 | SC-003 | [Recovery selection](contracts/learner-recovery.md#one-recovery-decision) |
| Control pressure | FR-012, FR-013, FR-016 | SC-004, SC-007 | [Scheduling](contracts/coordination.md#scheduling-under-pressure) and [operations](contracts/validation.md#operator-contract) |
| Decide on adoption | FR-017, FR-018, FR-019, FR-020, FR-021, FR-022 | SC-005, SC-006, SC-007, SC-008 | [Comparison](contracts/validation.md), [local validation guide](quickstart.md) |

The highest risks are changing byte-derived identities, exposing a stale
training batch, and moving time into storage or device synchronization.
The staged comparisons isolate each cost before the final decision.
