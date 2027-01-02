# Implementation Plan — Scale program qualification

**Branch** `011-scale-program-qualification` | **Date** 2027-01-02 | **Spec** [Scale program qualification](spec.md)

**Input** [specs/011-scale-program-qualification/spec.md](spec.md) and the
[paired workstation study](research.md#evidence-and-limits).

**Status** CPU implementation and experiments on the study branch. See the
[task record](tasks.md), [local evidence](trials.md) and [first device decision](device.md).
The device and adoption reviews are outstanding. This plan records the
original alternatives, including options the local evidence did not support.

## Summary

Make the selected frozen program the unit of reusable verification work.
Keep every proposal's origin feedback and every sequence's proof separate.
A repeat attaches to the existing evaluation. It can require a new visible
score or a comparison while requiring zero new recipient checks. Use the
capacity released by sharing and safe loop simplification to give promising
programs more fuel and keep old and new discoveries learning.

Start with the ownership and recovery design. In the direct capture, six
computations accounted for 2,217 of 2,335 runnable jobs. Every one of their
163,085 observed recipient returns repeated a previously seen result.
The inherited workload also includes thousands of required comparisons.
Dropping those jobs would invalidate the comparison and the save.

The proposed automatic maximum doubles from 1,024M to **2,048M fuel per
input** after 10,000 confirmed pairs. Keep improving candidates competitive
at lower depths. Preserve the full authenticated end as the success
condition. Use independent recipients, rotating service and responsive
intake to prevent a long computation from monopolizing the run.

Measure distinct first-current qualifications per active hour and actual
learning use. A short replay can demonstrate correct sharing, higher
allowances and reduced repeated effort. It cannot establish sustained
discovery yield. [Research](research.md) distinguishes observed evidence,
local experiments and extrapolation.

## Technical Context

| Area | Decision |
| --- | --- |
| Language and project | Existing CLI and training system. Rust 2021, pinned 1.100.1 compiler and wasm32 guest. Python 3.12+ with PyO3 0.30.1 and maturin. |
| Dependencies | Retain Wasmtime 51 pooled execution, exact Dashu integers, bundled SQLite via rusqlite 0.43, current Z3 and PyTorch stacks. No new service or accelerator dependency. |
| Storage | Single active SQLite publication, sealed recovery pairs and historical packs, existing immutable imported Parquet evidence via PyArrow 27. Preserve recovery pages, catalog, review inbox and history. Keep execution scratch disposable. |
| Testing | Cargo workspace and installed wheel, pytest with xdist for independent tests, isolated serial recovery, offline AMD compilation and Triton interpreter checks. Separate CPU release comparisons from validation. |
| Target | Linux CPU, AMD HIP workstation and existing device writers. Keep accelerator data movement independent of host memory sharing. |
| Scale | Installed post-migration save with 5,422 inherited jobs in the capture, 1,433,243 recipient checks and sources exceeding a million pairs in existing regression tests. Rehearse saturated, sparse, no-repeat and heavily repeated streams. Counts describe inputs, never processing limits. |
| Performance | At fixed work aim for zero repeat sweeps or requalification after settlement, lower total coordination per distinct result, fewer retries at equal authority, bounded wait by class, recurring learning and sustainable intake. Compare peak space, marginal bytes, save and restart alongside end-to-end outcomes. |
| Constraints | Preserve training saves and historical evidence. Protect expensive programs. Keep search independent of hidden evidence and pressure. No catalog redesign, new solver, model change, retired format-6 import or platform port. |

## Constitution Check

[Constitution v4.0.0](../../.specify/memory/constitution.md) applies. The
initial review found two integration risks on main. Changed matches
still incur automatic comparisons, and backlog can suppress a solver
request. Resolve both before using the implementation as the policy
control. Neither behavior is a desired exception.

| Gate before research | Resolution after design |
| --- | --- |
| I. Legal learned, independent and edited proposals | Pass. Preserve model inputs, bootstrap, legal generation and independent sampling at all maturities. Pressure can delay intake. Every accepted fit follows its recorded policy. |
| II. Exact ordered verification | Pass. Pin source, split, signed indices, full windows, integer semantics and limits. Require independent recipient claims and gap-aware prefix proofs. No probe or reporting boundary earns credit. |
| III. Learning and correction | Pass. Retain complete b-file coverage, at least 20 pairs and a held-out pair, the evidence weight and full visible miss feedback. Revalidate support at use. |
| IV. Workstation use | Pass. Rust owns frequent decisions, batching, execution and comparisons. Preserve in-memory learning, one model version per proposal, CPU, device and profiling support. |
| V. Containment and recovery | Pass. Bound attempts, protect committed progress and support one-action resume, hourly and clean-stop saves, two verified recovery points and historical scoring. Explicitly stage the format transition. |
| Simplification evidence | Pass. Direct new ordinary fits, preserved comparison duties, full rule trials, traceability, fallback and repair. |
| Search policy review | Pass. Fixed-time and fixed-effort controls, diversity and verified entries, separate policy trials and maintainer decision before adoption. |

**Post-design result** All seven design gates pass without amendment.
This review establishes a design, with release conditional on the
[acceptance evidence](contracts/measurements.md).

## Project Structure

### Documentation (this feature)

| File | Purpose |
| --- | --- |
| [spec.md](spec.md) and [requirements checklist](checklists/requirements.md) | Nine stories, 30 requirements, 13 outcomes and scope |
| [research.md](research.md) | Experiments, alternatives, source review and decisions |
| [data-model.md](data-model.md) | Keys, state transitions, transactions and compatibility |
| [contracts/qualification.md](contracts/qualification.md) | Search isolation, comparison, fuel and proof rules |
| [contracts/operations.md](contracts/operations.md) | Upgrade, service, controls and monitoring |
| [contracts/measurements.md](contracts/measurements.md) | Controls, test populations, accounting and adoption |
| [quickstart.md](quickstart.md) | Baseline, optional live collection and planned acceptance commands |
| [collect-panel.py](collect-panel.py) | Read-only planning sample for local replays. No training dependency |
| [tasks.md](tasks.md) | Delivery order, independent checks and final removal of trial paths |

### Source Code (repository root)

| Existing area | Planned change |
| --- | --- |
| `crates/oeis-core/src/discovery/` | Extend admission, ledger, schedules, work schema, publication, membership, learning, recovery and continuation witnesses. Add focused native evaluation ownership and conversion modules. |
| `crates/oeis-core/src/{identity.rs,matching/,runtime/,score/,comparison.rs,simplify/}` | Reuse framed identities and execution pages. Add screen proofs, exact-budget evidence, ordered recipient cursors, probe controls and local rewrite proofs. Check semantics against `lowering.rs`. |
| `crates/oeis-core/src/{workers/,binding.rs,retained.rs,training_seal.rs}` | Expose bounded native transitions, fenced transfers and versioned receipts. Preserve retained-candidate order and seal updates. |
| `src/oeis_learn/` | Integrate through `run.py`, `matching.py`, `evaluation.py`, `obligations.py`, `qualification.py`, `publication.py`, `rewrite.py` and native worker bindings. Update evidence, checkpoint, learning, allocation, review and reporting readers together. |
| `scripts/` and `README.md` | Extend supported launcher, monitor and profiler. Document effective settings, recovery, rollback and evidence semantics. |
| `crates/oeis-core/tests/` and `tests/` | Differential oracles, tamper and failure fixtures, worker and learner replay, installed evidence, serial scale and operator checks. |

**Structure decision.** Keep the native coordinator and single publisher
selected in [Spec 009](../009-migrate-coordinator-to-rust/phase-9.md).
Python coordinates processes, model execution and lifecycle. Rust owns
indexed decisions and transactional changes. Use one production path,
versioned decoding for retained facts and disposable comparison harnesses.

## Evidence required for local decisions

Use the paired capture, [supplemental panel](quickstart.md#optional-live-collection)
and synthetic cases independently. Record the actual membership, source
and policy coverage before matching rows. A later sample is a separate
cohort. No further HIP training is needed to begin any of the nine stories.

| Story | Existing inputs and useful additions | Remaining proof |
| --- | --- | --- |
| 1 | Six repeated executions and selected origins. Collect the full pinned visible projection because the older fingerprint differs. | Exhaustive oracle, native range replay, signed layouts, late joins and tamper cases |
| 2 | Loop bindings, traces and witnesses. Add complete A000027 and A001477 files and recent bindings where available. | Proof review, generated counterexamples and unseen full-window families |
| 3 | Opening jobs, generations, obligations and stopped fixtures. Live queue totals help size stress cases. | Synthetic interrupted conversions, then inspect and rehearse the real stopped pairs privately before installation |
| 4 | Captured tiers, retries, long positive controls and four deterministic deep programs. Add high-contention files. | Equal-rights replay, higher grants and mixed turns with measured guest fuel |
| 5 | Support and use at opening and close. Add current structure counts, learning totals, partial verdicts, gaps and sampled active cohorts. | Controlled arrival and age fixtures plus prospective sequence-level profiling of unfinished work |
| 6 | Admission and reply bursts, publication and storage evidence. Use later queue sizes to scale them. | Local transaction, query, blocked-intake and interrupted-save trials |
| 7 | Six late-failure families are concentrated. Add complete true ends, long misses, sparse and suspended cases. | Deduplicated real executions, order oracle, gap recovery and full drain |
| 8 | Allocations, service intervals and queue occupancy. No new machine telemetry required for local replays. | Synthetic pressure changes and native worker tests. Reserve device contention for a remaining material decision |
| 9 | Existing early and mature model panels, origin histories, visible controls and fixed fit responses. | Prove panel compatibility or use reproducible local checkpoints. Paired seeds and held-out families. No current weights upload |

The sample cannot recover old arrivals, rejected fits, complete partial
history, concurrent service by recipient or exact learning chronology.
Label those unknown. Add opt-in event joins before scheduler comparisons.
Keep short, repeatable controls for every plausible option even where an
early counter or timing favored a different choice. Use the [accuracy
protocol](contracts/measurements.md#high-accuracy-comparisons) across all
stories. Resolve numerical or semantic disagreement before scaling trials.

## Delivery sequence

Each increment has an independent stop condition. The sequence allows
failure investigation before a production format or policy is adopted.

### A. Establish controls and boundaries

Reproduce main's behavior first. Port the focused direct/guard/full modes
and missing-field compatibility from [the study change](https://github.com/grugnog/oeis-learn/commit/5ee62789ba6c130d61a2b797f4d13f027b82a5f1).
Keep the paused-backlog intervention private. Verify zero comparison
work on a direct-only fixture, explicitly separate inherited obligations,
and preserve maintenance and quarantine. Pin fixed visible and fitting
inputs, permitted solver routing and full ordered reference results.

Build the read-only inventory and per-class counters before changing
ownership. Map policy, recovery and reader dependencies and measure
the present baseline. Advance when old evidence, control outcomes and
the operator's outstanding work are independently explainable.

### B. Share work and make the backlog recoverable

First demonstrate a thin path on a fresh catalog. Admit one fit, a sibling
while leased, a later repeat, a different prompt and an empty hit set.
Store one screen certificate, current recipient revisions and independent
occurrence links. Make completion and delivery atomic. Test repair,
withdrawal, changed permissions, trust failure and restart. Verify exact
supplier, first-solve, model-version and feedback order before optimizing.

Compare the native visible index with last-first, discriminative and
hybrid shared-endpoint orders on pinned layouts. Measure the cost of
finding a smaller range and authenticating the same partition. Keep
origin scores complete and never build the order from hidden information.
Select the default after whole-screen and integration tests.

Then convert the congested save in bounded resumable chunks. Reuse the
two authenticated source pairs, history and review dependencies. Reconcile
every obligation, including detached guards and partially delivered origin
scores. Preserve original permissions on old work. Stage both output
generations, verify predecessor fallback and exercise training without
first draining. A conflict blocks promotion of the destination. Keep
the original and its producing build intact.

### C. Remove proven waste and invest in deeper answers

Develop loop proofs independently after A. Benchmark promising rules
against frozen originals and useful-loop controls. Require full pair
comparisons on development and held-back families before changing a
default. Demonstrate the kill switch and targeted requalification.

Once B can persist separated claims, change attempt encoding and execute
directly at the authorized limit. Prove equal-ceiling equivalence before
testing the higher policy. Run true, late false, invalid and suspended
deep fixtures across saves. Independently test a 64× grant from 1,000
confirmed matches for first support, an improvement or the last 10%
of authenticated coverage. Test 128× from 10,000 for every continuing
candidate. Compare aggregate entitlement and actual spend separately.
Apply the new policy to new work and deliberate transitions only.

### D. Keep service, intake and learning moving

Design sequence accounting alongside B. Replay identical queues against
binary support preference, then introduce prior coverage, current promise,
rotation across programs for the same entry and within each evaluation.
A previously weak partial deserves attention. An attempt about to finish
also deserves protection. Exclude its own progress from prior history.
Measure simultaneous cost on the hottest sequences, distinct entries
advanced and censored waits. Trial borrowing idle capacity around a soft
share with an independent age guarantee. Keep fuel entitlement intact.
Retain one execution lease and shorten costly turns between calls. Measure the remaining single-owner
critical path before considering concurrent disjoint ranges. Validate
coverage preference, oldest service, review limits and class service
bounds under continuous arrivals.

Move pressure to reservations and wakeups. Keep solver debt and partial
deliveries durable. Batch reply validation and writes in order. Verify
against independent publication and repeat under overload. Measure
cohort use before changing cadence. Keep selection probabilities fixed
while comparing opportunities during blocked intake.

### E. Evaluate optional policies independently

With the shared path stable, compare later probes, continuing worker
allocation and exploration changes using the [controlled arms](contracts/measurements.md).
First consume compatible later answers already available. Separately
measure paid intermediate, end and geometric probes. Time through ordered
reconciliation including resumable background gaps and valid cases.
Prioritize the worker test under alternating demand. Include the existing
per-pool cap as a control. Preserve current defaults for any inconclusive
choice. Seek review before promotion of behavioral changes.

### F. Integrated acceptance and retirement

Replay both congested and direct workloads with routine pauses, identical
starting duties and matched budgets for each contrast. Compare gains
per active hour and confirmed learning use. Report residual backlog,
first-ever solutions and operational costs separately. Rehearse a
stopped-source upgrade, failure halfway, private continuation, clean
shutdown, cold restart, historical readers and rollback. Use at most one
short consolidated device study for decisions that remain device-specific,
subject to the [workstation contract](contracts/measurements.md#device-decision).

Record one disposition per workstream. Remove replaced request scans,
duplicate budget logic, superseded queue decisions, abandoned rules,
temporary collectors, trial drivers and selection switches after acceptance.
Retain current CPU/device operation, all three device writers, explicit
comparison and maintenance controls, detailed profiling, historical
evidence readers and recovery tests. Refresh help and operator guidance.

## Acceptance and dependencies

| Story | Requirements | Outcomes | First evidence |
| --- | --- | --- | --- |
| 1. Sharing | FR-001–004 | SC-001, 002, 007, 011 | B, reference equivalence and repeat waves |
| 2. Simplification | FR-005–007 | SC-001, 003 | A and C, full comparisons and rollback |
| 3. Backlog | FR-008–010 | SC-004, 011, 013 | A and B, reversible conversion |
| 4. Fuel and turns | FR-011–014 | SC-001, 004–006 | C and D, equal and increased budgets |
| 5. Coverage and learning | FR-015–017 | SC-001, 006, 012 | D, class progress and cohort use |
| 6. Intake and publication | FR-018–020 | SC-001, 004, 007, 011 | B and D, burst and storage checks |
| 7. Probes | FR-021–022 | SC-001, 008 | E, ordered gap reconciliation |
| 8. Workers | FR-023–024 | SC-004, 009, 013 | E, mixed-pressure replay |
| 9. Exploration | FR-025–026 | SC-001, 010, 012 | A and E, isolated fitting and policy arms |
| Operations | FR-027–030 | SC-004, 007, 011–013 | A through F, release and cleanup |

## Trade-offs and adoption review

- **Recovery cost.** Prefer explicit staged conversion and extra temporary
  disk space over modifying live state. Do not schedule a second full
  corpus import. Measure the actual preflight and disclose peak space
  before any workstation preparation.
- **Depth and latency.** Doubling the deepest automatic ceiling worked
  on a synthetic control. Large calls can block one worker longer. Keep
  measured soft turns and separate hard per-attempt protections.
- **Fairness and policy.** Protect the oldest and expensive checks while
  giving earlier service to missing support and weak prior coverage.
  Preserve accepted solver obligations even when this reduces intake. Retain the draw distribution
  and assess recurring opportunities separately.
- **Operational risk.** New rules, dynamic workers, speculative probes and
  altered exploration remain evidence-dependent. Only evaluate higher
  worker ceilings at constant overall capacity. Discuss any adoption,
  longer device study or material retention change before proceeding.
