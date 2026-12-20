# Implementation plan for steady-state discovery throughput

**Branch** `007-optimize-discovery-throughput` · **Date** 2026-12-20 · **Input** [Spec 007](spec.md)

**Evidence baseline** [Spec 006 refresh](../006-profile-whole-system/refresh.md)
on the runtime at `a7d03d9f`, recorded in `f44cd6b8`. The refresh is
workstation round one. This plan covers design and validation. Implementation
tasks follow maintainer review.

## Summary

Aim for **25% more useful submissions per active second** on AMD Strix Halo.
At equal work that requires about 781 seconds off the refreshed 3,903 s
window. No single measured component offers that much at a 50% cost cut.
Target interacting costs in **exact comparison, worker coordination and
shared CPU/GPU resources** first. Keep the existing writer, ordinary
settings and search behavior as the control.

The refresh found 924.04 submissions/s with 12 check workers versus 935.56
with 14 previously. It is evidence for choosing experiments. It cannot choose
the worker count. More than 93% of sampled admission service fell in the
comparison step, which already calls Rust. Cross-target jobs consumed most
check service, while direct bursts coincided with severe stalls. Higher
CPU demand coincided with slower sampling in 122 of 124 pairs of intervals
matched by catalog position.
The central question is whether fewer CPU cycles per completed check or
reply both clear the queues and let the accelerator complete work sooner.

**Worker management moves to Rust as part of stage 2.** Implement the
[scheduler and process supervisor](research.md#b--transport-scheduling-and-deadlines)
alongside the smaller communication improvements. Keep the existing
automatic startup sizing, explicit overrides and independent worker
processes. Python continues to select search work and publish results.
Require behavioral parity and a measured benefit before retiring the
current implementation.

Use local differential, throughput and recovery tests to eliminate weak
candidates and decide contained improvements. Spend at most two more
workstation rounds on the remaining hardware questions and a conditional
combined measurement. A measured rejection or retained reference is a
valid outcome. Present behavioral and architectural choices before adoption.

## Technical Context

| Area | Design |
| --- | --- |
| Project and languages | Existing Linux CLI and native library. Python 3.12+, Rust 2021 edition, PyO3 and Maturin. Use Rust's standard library for child processes, sockets and queues, plus `rustix` for polling. Keep offline reporting in Python. |
| Dependencies | [Python project](../../pyproject.toml), [Rust workspace](../../Cargo.toml) and [native crate](../../crates/oeis-core/Cargo.toml). PyTorch 2.15+, Wasmtime 51, Dashu integers, SQLite, pinned Z3. Review an optional solver separately. No additional production service. |
| Deployment | Linux CPU development, AMD gfx1151 HIP via revision-pinned Podman/crun images. Preserve ordinary CPU and portable tensor paths. Account for separate host/device memory. TPU integration, model redesign, cross-page batching and new search policy are excluded. |
| Storage | Existing format-6 saves, SQLite evidence, lineage, tested cache, visible index, model exports and ordered training view. Read stopped inputs under lock. Private copies only for trials. No migration. |
| Test methods | Rust tests and pytest, seeded differential cases, fixed external events, real spawned workers, failure injection, paired release-build measurements, offline archive checks and conditional matched HIP trials. |
| Scale | 3.61 million proposals, 20.33 million tokens and 38,107 updates in R. Batches 64/32 and pages of eight. Up to 10,001 qualification positions. Measure both direct and cross workloads. Use bounded samples and stream summaries. |
| Success and limits | Three alternating pairs by default. Median gain strictly exceeds 3% and reference spread. Preserve coverage, eligibility, continuity and restart. Up to three workstation rounds including the refresh, one command and ≤30 MiB compressed per round. |
| Operational constraints | Capacity is ample. Price memory traffic, growth and maintenance. Bound work, wall, disk and memory. No new background collection, trial switches or diagnostics in ordinary use. |

## Constitution Check

The [constitution](../../.specify/memory/constitution.md) is version
3.0.0-draft.1. Apply it as the design gate. No amendment is proposed.

| Gate | Before research | After design and required proof |
| --- | --- | --- |
| I · Learn program structure | Pass. Keep the encoder, legal grammar, independent draws, edits and visible fitting. | Pass. Fixed pages, full feature channels, ordered draws, exact sampler and training replay in the [differential checks](contracts/trials.md#differential-checks). |
| II · Exact answers | Pass. Original signed positions and visible split precede search. | Pass. Freeze up to 20 visible terms, reserve later terms, independently execute the selected frozen WASM, preserve bands and stop reasons. Solver disagreement cannot waive verification. |
| III · Evidence and weight | Pass. Preserve candidate, donor and training rules. | Pass. Keep visible-only near misses, full qualifying window and held-out support for examples, evidence weights and historical policy. Negative controls perturb hidden data. |
| IV · Spend time on discovery | Pass. Compare both local and structural alternatives. | Pass. Preserve asynchronous batches, in-memory learning and version boundaries. Test native hot paths and net work at the smallest sufficient scope. |
| V · Contain failures and resume | Pass. Bound each worker and retain one-action recovery. | Pass. [Isolation](contracts/trials.md#isolation-and-deadlines), interrupted publication, earlier saves, single credit, routine save and verified reopen are explicit gates. |
| Simplification, search and governance | Pass. Keep full coverage and current policy. | Pass. Require every changed pair to have fresh or exactly valid evidence. Keep original on disagreement or uncertainty. Record authorization and rollback for any behavioral change. |

**Post-design result.** All design gates pass without exceptions. Passing the
design review grants no runtime acceptance. An unresolved difference blocks
the affected path. The [solver agreement](contracts/solver.md) and
[decisions below](#decisions-for-review) have explicit retain-current defaults.

## Project Structure

### Documentation

- [Spec and acceptance criteria](spec.md) and [requirements checklist](checklists/requirements.md)
- [Research and alternatives](research.md) and [evidence model](data-model.md)
- [Replay, timing and adoption](contracts/trials.md), [solver comparison](contracts/solver.md) and [workstation interface](contracts/workstation.md)
- [Validation quickstart](quickstart.md) and this plan

During implementation keep one reviewable `results.md` under this spec for
decisions, links to retained evidence, known limits and rollback. Keep raw
workloads, private logs, builds and review archives outside Git. The original
and refreshed profiles remain in Spec 006.

### Source code at the repository root

| Boundary | Responsibility |
| --- | --- |
| [crates/oeis-core/src](../../crates/oeis-core/src) | Keep exact evaluation in `runtime.rs`, `comparison.rs` and qualification. Test setup and reuse independently. `fit/` owns symbolic problems and the solver boundary. `binding.rs` and `features.rs` own batched conversion. |
| Proposed `crates/oeis-core/src/workers/` | Rust owns process lifecycle, stage queues, slot assignment, batching, fairness, transport, deadlines, replacement and ordered delivery through PyO3. Keep the scheduling logic testable without sockets. |
| [workers.py](../../src/oeis_learn/workers.py), [handoffs.py](../../src/oeis_learn/handoffs.py), [autoscale.py](../../src/oeis_learn/autoscale.py), [run.py](../../src/oeis_learn/run.py) | Python retains the worker entry point, startup sizing policy, search decisions, RNG, publication and saves. Read native counts and window summaries. Keep one source of truth for outstanding work. |
| [rewrite.py](../../src/oeis_learn/rewrite.py), [tested.py](../../src/oeis_learn/tested.py), [novelty.py](../../src/oeis_learn/novelty.py) | Exact comparison identity, validated reuse and ordered novelty history. Keep execution, observer and eligibility decisions separate. |
| [learning.py](../../src/oeis_learn/learning.py), [encoder.py](../../src/oeis_learn/encoder.py), [writer.py](../../src/oeis_learn/writer.py) | Packed input ownership, complete joint updates and the unchanged reference writer. |
| [state.py](../../src/oeis_learn/state.py), [training_snapshot.py](../../src/oeis_learn/training_snapshot.py), [archive_reader.py](../../src/oeis_learn/archive_reader.py) | Loop and parent state, existing bundle, publication and recovery checks. |
| [assessment](../../assessment) and [scripts](../../scripts) | Proposed thin `scripts/validate-007.py` dispatches local fixtures, rounds and offline review. Share independently tested host and replay helpers with 005/006. Keep arm-specific episode logic in assessment code. |
| [tests](../../tests) and [native tests](../../crates/oeis-core/tests) | Extend existing fixtures by boundary. Run throughput trials outside test parallelism. Keep CI deterministic, with small synthetic controller cases and no HIP dependency. |

Keep common [file identities](../../assessment/sampler_files.py),
[workstation restart](../../assessment/sampler_workstation.py),
[controlled draws](../../assessment/replay_sampler.py),
[attempt handling](../../scripts/profile_capture.py) and
[window accounting](../../scripts/profile_report.py). Extract a shared
primitive only when its second caller needs the same semantics. Retain
the old reader formats and original command tests. The older study scripts
in historical reports are unnecessary. No new installation mode is required.

## Delivery sequence and independent exits

Each step can close with a measured rejection. The [register](../006-profile-whole-system/refresh.md#revised-action-register)
supplies magnitude, complexity and uncertainty. The [trial contract](contracts/trials.md#screens-specific-to-the-opportunities)
defines the advancement thresholds. Never sum upper bounds or multiply a
diagnostic share into an ordinary speed prediction.

| Stage | Scope and alternatives | Evidence required to leave the stage |
| --- | --- | --- |
| 1 · Reference and replay | A/J/M, Story 1. Verify the two profile identities and missing-evidence sensitivity. Freeze the reference and representative workloads. Reuse existing replay and failure fixtures. | Deterministic self-replay, detected injected drift, validated attempt reuse and an A–M decision record. No new general profile. |
| 2 · Check and communicate | K/B/I, Story 2. Test cheaper per-index setup and bounded exact reuse. Port worker scheduling and supervision to Rust. Measure incremental frame and collection changes separately. | Differential checks, automatic sizing, sparse and congested throughput, mixed direct/cross queues, observed tails, deadlines, worker loss and restart. Compare baseline, K, B and K+B before selecting. |
| 3 · Ordered preparation and fitting | D/L, Stories 2–3. Batch pure novelty preparation. Screen [two-stage fitting](contracts/solver.md#two-stage-fitting) on CPU with the current solver. Compare one agreed challenger independently. | Exact continuation and lower page cost for preparation. Verify the cost of all first-pass misses and capacity effects. Separate ordinary and stress solver evidence with all assigned cases, disagreements and approval state. |
| 4 · Retained state | C/H/I, Story 2. Compare compact working state, verified loop lookups and parent block reuse. Charge cache maintenance and concurrency. | Natural cycles, bounded growth, full save cost, interruption matrix, old-save replay and continued training. Keep the existing representation if exposure is small. |
| 5 · Learning and inputs | F/G/E, Story 2. Test useful-token work and fewer copies under exact semantics. Require a residual writer-specific question to reopen E. | Identical model and random progression, portable-copy test and net consumer timing. No writer promotion from a kernel result. |
| 6 · Grouped screen | A/M/J plus surviving candidates, Story 4. Pair at fixed device work, bracket competing CPU loads, then compare worker allocations separately. | Complete controls, interaction evidence, one compact archive and a reviewed shortlist. Skip when all relevant decisions were local. |
| 7 · Qualification and close | Story 4. Select and clean the supported paths. Compare the final build against the unmodified reference only if a system claim is warranted. | Paired steady-state rates, useful work, subsequent training and restart, or a scoped negative result. Record all dispositions and remove rejected code. |

Stages 2–5 can proceed independently once their controls exist. Avoid mixing
solver changes into transport timing, packing into a GC comparison or a worker
split into a code comparison. If either member of a combination changes its
partner's result, retain the supported simpler case or withhold adoption.

## Validation and scope of claims

- **Local first.** Rehearse the workflows, deterministic schedules, failure and
  recovery paths on CPU. A self-contained win can end here. Mark hardware and
  production-scale unknowns explicitly.
- **Round two.** Bundle outstanding controls and multiple finalists in a
  single [screen](contracts/workstation.md#screen). One command resumes
  verified work and emits one archive. Do not recapture an hour for each
  component. Use private real inputs where synthetic results cannot settle
  the question.
- **Round three.** For a system claim, require [three matched pairs](contracts/workstation.md#qualification)
  with 300 s warm-up and 3,900 active seconds per arm, actual fixed split,
  matched starting region, routine save, later update and verified restart.
  Include summary-off sensitivity. Preserve a qualified smaller gain even
  if 25% proves unattainable. Report new IDs as descriptive.
- **Approval and rollback.** Review changes to scheduling, defaults, solver
  outcomes, arithmetic, numerical results or search behavior before use.
  Keep incompatible experiments on copies. Revert to the pinned build and
  its compatible complete save on failure. Preserve later evidence for
  independent review. Never rewrite historical evidence to fit a new policy.

## Decisions for review

| Choice | Recommendation | What changes the choice |
| --- | --- | --- |
| Worker management | Include the full Rust scheduler and process supervisor in the main work. Measure simpler changes as controls. | Preserve the simpler implementation on a tie or failed safety check. Remove the losing path after review. |
| Automatic sizing | Keep `--auto-workers` as the default. Use the same startup decisions and freeze the pool sizes after settlement. | Rebalancing during training can change solver eligibility and job order. Require separate evidence and approval for such a policy. |
| How to handle delayed replies | Preserve the existing buffered-reply rule and test pauses before enabling a new transport. | A strict wall-clock cutoff can change which jobs qualify. Treat any proposed change as a separate decision supported by late-reply evidence. |
| How much to solve early | Test a bounded Rust first pass on common cases before general solving. Compare the same rules on both sides of the worker handoff. | Keep existing routing on insufficient net gain or unresolved changes to eligibility. Any increase in time per residual fit needs a separate policy decision. |
| Whether to trial a different solver | The [Rust survey](research.md#rust-solver-survey) favors cvc5, with OxiZ as an alternative. Choose one. Propose 0.5 percentage point solve loss and 5% cost loss as maximum margins, subject to the [pre-trial rule](contracts/solver.md#proposed-decision-rule). | Decline or limit to exploration if budgets, independent groups or uncertainty are inadequate. Different valid wins still require approval before adoption. |
| How much workstation time to reserve | Use a grouped screen, then one final comparison for a system claim. Test 2/12/12 and 2/12/14 without changing automatic defaults. | Stay at the component or pipeline claim if there is no credible combined finalist. Consult before requesting any extra round. |

## Effort and risk

Budget **34–55 engineer-days** for the proposed scope, including the Rust
worker manager and one solver challenger. Allow 4–6 for controls and replay, 13–21
for K/B, 5–9 for D/L, 4–7 for C/H/I, 3–5 for F/G/E and 5–7 for integrated
validation, analysis and cleanup. These are planning estimates. Negative
screens can shorten the work. The extra 4–7 days cover process lifecycle,
queue and scaling parity, recovery and integration. Rewriting the worker
handlers in full, changing search policy or introducing a new save format
would require a new estimate.

Six qualification arms alone need **at least seven hours** of warm-up and
measurement. Allow additional time for region alignment, image preparation,
copies, recovery, exit publication and independent reopen. The major risks
are policy changes from scheduling or deadlines, noisy and rare solver
tails, cache validity and a CPU gain that increases bandwidth pressure.
The staged design makes each a decision point before the next expensive run.
