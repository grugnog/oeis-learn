# Implementation plan for steady-state discovery throughput

**Current implementation.** [Phase 23](#phase-23--consolidate-the-training-implementation)
supersedes the earlier side-by-side builds. Use the [current guide](quickstart.md)
for commands and the [results](results.md#sustained-comparison-and-selection)
for the limits of the evidence. [Phase 24](#phase-24--profile-the-consolidated-learner)
extends diagnostic coverage on that implementation.

**Branch** `007-optimize-discovery-throughput` · **Date** 2026-12-20 · **Input** [Spec 007](spec.md)

**Evidence baseline** [Spec 006 refresh](../006-profile-whole-system/refresh.md)
on the runtime at `a7d03d9f`, recorded in `f44cd6b8`. The refresh is
workstation round one. The [task list](tasks.md) groups the work by story.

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

The [grouped screen](results.md#phase-11--first-workstation-screen)
and [diagnostic](results.md#round-three-on-hip-t225) used the two remaining
workstation rounds in this original plan. The [Phase 12 architecture](cache-architecture.md)
and [CPU results](results.md#phase-12--local-cache-and-execution) cover
the initial follow-up. [Phases 13–15](cpu-experiments.md) examine nine
additional CPU changes and their interactions. The maintainer requested
a [supplemental short screen and separate solver replay](short-comparisons.md)
to assess transfer to real hardware and coverage of archived successes.
[Phase 17](solver-policies.md) adds an offline solver policy comparison on
the existing capture and archived successes. Keep these exploratory
results separate from any adoption decision.

### Original measurement strategy

Use local differential, throughput and recovery tests to eliminate weak
candidates and decide contained improvements. Spend at most two more
workstation rounds on the remaining hardware questions and a conditional
combined measurement. A measured rejection or retained reference is a
valid outcome. Present behavioral and architectural choices before adoption.

## Worker management

**Build the full Rust scheduler and process supervisor in stage 2**
(FR-003, groups B and M). Compare it with the unchanged reference and
smaller communication improvements. Require [behavioral parity and
recovery](contracts/trials.md#isolation-and-deadlines) and a
[measured benefit](contracts/trials.md#screens-specific-to-the-opportunities)
before adoption.

Rust takes over scheduling, queues, child processes, communication and
deadlines through the [existing native extension](research.md#b--transport-scheduling-and-deadlines).
Preserve independently killable workers. Python retains search decisions,
training, publication and the [startup sizing policy](contracts/trials.md#automatic-sizing).
Verify sizing on identical observations, then compare performance at
matched fixed counts. Keep automatic startup sizing as the default, honor
explicit overrides and exclude continuous rebalancing. Test delayed reads
using the existing buffered-reply rule, including a pause in either the
trainer or the native I/O thread.

Keep the Python handler and reporting interfaces. Verify both producers
and consumers under the [Python compatibility checks](contracts/trials.md#python-compatibility)
before choosing a worker implementation and again after cleanup. A native
thread may change the source of a timing sample. Preserve its meaning and
attribute the sample to the actual work.

## Fitting decisions

Treat these as separate questions under FR-010–012. Keep the current Rust
fitter and Z3 as the reference. The [CPU survey](research.md#rust-solver-survey)
established API feasibility only.

1. **Can cheap exact rules avoid work?** Screen the [bounded Rust first pass](contracts/solver.md#two-stage-fitting)
   before dispatch and inside the general worker on the same incoming
   requests. Hold the solver and its limits fixed. Measure the cost of
   misses, fallbacks and changed capacity decisions. Keep the current
   routing unless the whole fitting path benefits.
2. **Can a different general solver match Z3?** Freeze the original
   assignment set and common first pass. Prefer cvc5 via its Rust binding.
   OxiZ is a pure Rust alternative if its limits and model extraction
   qualify. Score at most one agreed challenger on the held-out set.
   Verify each binding independently, including different valid wins.
3. **Would harder fits merit more time?** Leave per-fit limits unchanged
   in both comparisons. Only revisit this policy if measured savings
   justify a separate, approved comparison under a fixed aggregate budget.
   No change to ordinary limits is authorized.

## Technical Context

| Area | Design |
| --- | --- |
| Project and languages | Existing Linux CLI and native library. Python 3.12+, Rust 2021 edition, PyO3 and Maturin. Use Rust's standard library for child processes, sockets and queues, plus `rustix` for polling. Keep offline reporting in Python. |
| Dependencies | [Python project](../../pyproject.toml), [Rust workspace](../../Cargo.toml) and [native crate](../../crates/oeis-core/Cargo.toml). PyTorch 2.15+, Wasmtime 51, Dashu integers, SQLite, pinned Z3. Review an optional solver separately. No additional production service. |
| Deployment | Linux CPU development, AMD gfx1151 HIP via revision-pinned Podman/crun images. Preserve ordinary CPU and portable tensor paths. Account for separate host/device memory. TPU integration, model redesign, cross-page batching, continuous rebalancing and a new search strategy are excluded. |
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

Keep common [file identities](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/sampler_files.py),
[workstation restart](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/sampler_workstation.py),
[controlled draws](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/replay_sampler.py),
[attempt handling](../../scripts/profile_capture.py) and
[window accounting](../../scripts/profile_report.py). Extract a shared
primitive only when its second caller needs the same semantics. Retain
the old reader formats and original command tests. The older study scripts
in historical reports are unnecessary. No new installation mode is required.

## Delivery sequence and independent exits

Stages describe experiments. Task phases describe execution order.
Stage 1 spans phases 1–3. Phase 4 covers stages 2–5 except the fitting
work in phase 6. Phase 5 rehearses the controller on CPU. Phase 7 runs
the remaining comparisons from stages 6–7 and closes all decisions.
Each experiment can close with a measured rejection. The [register](../006-profile-whole-system/refresh.md#revised-action-register)
supplies magnitude, complexity and uncertainty. The [trial contract](contracts/trials.md#screens-specific-to-the-opportunities)
defines the advancement thresholds. Never sum upper bounds or multiply a
diagnostic share into an ordinary speed prediction.

| Stage | Scope and alternatives | Evidence required to leave the stage |
| --- | --- | --- |
| 1 · Reference and replay | A/J/M, Story 1. Verify the two profile identities and missing-evidence sensitivity. Freeze the reference and representative workloads. Reuse existing replay and failure fixtures. | Deterministic self-replay, detected injected drift, validated attempt reuse and an A–M decision record. No new general profile. |
| 2 · Check and communicate | K/B/I, Story 2. Test cheaper per-index setup and bounded exact reuse. Port worker scheduling and supervision to Rust. Measure incremental frame and collection changes separately. | Differential checks, automatic sizing, sparse and congested throughput, mixed direct/cross queues, observed tails, deadlines, worker loss and restart. Compare baseline, K, B and K+B before selecting. |
| 3 · Ordered preparation and fitting | D/L, Stories 2–3. Batch pure novelty preparation. Screen [two-stage fitting](contracts/solver.md#two-stage-fitting) on CPU. Compare one challenger independently if agreed. | Exact continuation and lower page cost for preparation. Reconcile all requests, misses and capacity effects. Report solver assignments, disagreements, ordinary and stress evidence separately, or document why the reference stays. |
| 4 · Retained state | C/H/I, Story 2. Compare compact working state, verified loop lookups and parent block reuse. Charge cache maintenance and concurrency. | Natural cycles, bounded growth, full save cost, interruption matrix, old-save replay and continued training. Keep the existing representation if exposure is small. |
| 5 · Learning and inputs | F/G/E, Story 2. Test useful-token work and fewer copies under exact semantics. Require a residual writer-specific question to reopen E. | Identical model and random progression, portable-copy test and net consumer timing. No writer promotion from a kernel result. |
| 6 · Grouped screen | A/M/J plus surviving candidates, Story 4. Pair at fixed device work, bracket competing CPU loads, then compare worker allocations separately. | Complete controls, interaction evidence, one compact archive and a reviewed shortlist. Skip when all relevant decisions were local. |
| 7 · Qualification and close | Story 4. Select and clean the supported paths. Compare the final build against the unmodified reference only if a system claim is warranted. | Paired steady-state rates, useful work, subsequent training and restart, or a scoped negative result. Record all dispositions and remove rejected code. |

Stages 2–5 can start independently once their controls exist. Keep solver
changes out of transport timing, packing out of a GC comparison and worker
counts fixed for code comparisons. Before combining a broader first pass
with new worker management, repeat the routing comparison on the selected
scheduler. Check queue pressure, novelty history, retries and restart.
If the benefit disappears, retain the supported simpler case or withhold
adoption.

## Validation and scope of claims

- **Local first.** Rehearse the workflows, deterministic schedules, failure and
  recovery paths on CPU. A self-contained win can end here. Mark hardware and
  production-scale unknowns explicitly.
- **Dependent changes.** Before dropping a slower candidate, identify any
  specific improvement that needs it. [Test them together](contracts/trials.md#timing-and-claims)
  at the smallest sufficient scope. If the dependent change is dropped,
  remove the prerequisite unless it qualifies independently.
- **Round two.** Bundle outstanding controls and multiple finalists in a
  single [screen](contracts/workstation.md#screen). One command resumes
  verified work and emits one archive. Do not recapture an hour for each
  component. Use private real inputs where synthetic results cannot settle
  the question.
- **Round three.** After all six round-two contrasts failed, use the
  [focused diagnostic](contracts/workstation.md#short-diagnostic) for the
  remaining attribution questions. Compare storage, reuse and the two
  managers on identical KB code with the trained model. Preserve the
  original screen and require a separate decision on further rounds.
- **Conditional qualification.** For a system claim, require [three matched pairs](contracts/workstation.md#qualification)
  with at least 300 s warm-up and 3,900 active seconds per arm, actual fixed split,
  matched starting region, routine save, later update and verified restart.
  Include summary-off sensitivity. Preserve a qualified smaller gain even
  if 25% proves unattainable. Report new IDs as descriptive.
- **Approval and rollback.** Review changes to scheduling, defaults, solver
  outcomes, arithmetic, numerical results or search behavior before use.
  Apply the [selection check](contracts/solver.md#downstream-decisions)
  whenever eligibility or proposal selection changes.
  Keep incompatible experiments on copies. Revert to the pinned build and
  its compatible complete save on failure. Preserve later evidence for
  independent review. Never rewrite historical evidence to fit a new policy.

## Decisions for review

| Choice | Planned scope | Decision before adoption |
| --- | --- | --- |
| Worker management | Full Rust replacement with startup sizing and current deadline rules. | Retain the simpler safe path on a tie. Block any unapproved change in scheduling, capacity or timeout behavior. Remove the losing path after review. |
| Early fitting | Evaluate the bounded first pass. | Review any change to eligibility, history, retries or bindings. Inconclusive savings keep current routing. |
| General solver | Propose maximum losses of 0.5 percentage point in verified solve rate and 5% in elapsed cost per assignment, subject to the [pre-trial agreement](contracts/solver.md#proposed-decision-rule). | Keep Z3 if budgets or evidence are inadequate. Require a reason to switch and explicit approval even when both bounds pass. |
| How much workstation time to reserve | Use a grouped screen, then one final comparison for a system claim. Test 2/12/12 and 2/12/14 without changing automatic defaults. | Stay at the component or pipeline claim if there is no credible combined finalist. Consult before requesting any extra round. |

## Effort and risk

Budget **34–55 engineer-days** for the proposed scope, including the Rust
worker manager, a focused first-pass screen and one solver challenger.
Allow 4–6 for controls and replay, 13–21 for K/B, 5–9 for D/L, 4–7
for C/H/I, 3–5 for F/G/E and 5–7 for integrated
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

The [additional CPU experiments](cpu-experiments.md) extend the local
implementation and assessment work in Phases 13–15. The previous
workstation limits and behavioral approval boundaries still apply.

## Phase 18 — Combined candidates

The [short results](short-results.md) make per-page coverage a condition
for interpreting any throughput gain. Compare equal inputs and ordered
completion events first, then measure live queues separately. Report
direct and cross waits, admission reasons and published audits per page
as well as per second. Keep the Python reference and Python pooled
control at 2/12/12. Compare Rust pooled at 2/12/12 and 2/12/14 to test
the missing interaction. Keep Rust with the reference runtime at both
allocations to separate worker count from pooling. The [six-arm
design](combined-results.md#one-hip-comparison) specifies the contrasts
and coverage accounting. Use fresh copies, matched warm-up and work,
opposite orders, repeated reference and the same short-screen safeguards.
Investigate any lost job or mismatched decision under fixed inputs before
measuring. These short windows cannot qualify a release.

Use a separate CPU screen for the SQLite writer. Compare realistic
low-contention arrivals and concentrated bursts against direct publication.
Include acknowledgement, failure recovery and CPU cost. Require a safe
net benefit under representative use before adding it to a live arm.
Reuse [Phase 17](solver-results.md) for offline downstream effects of
100 ms cvc5 with Z3 fallback. Keep assigned work distinct from hypothetical
retries, and separate recorded service from modeled queueing. Document
which downstream effects need missing private state. Keep the current
solver in every application arm pending approval of behavioral changes.

## Phase 19 — Solver comparison in the combined screen

The maintainer requested a cvc5-first comparison of independent
qualification rates and application throughput. Extend the checkout-only
combined command with an opt-in flag. Keep the Phase 18 schedule available
unchanged. This permits testing the two engines in sequence on disposable
copies. It grants no permission to change ordinary training.

Freeze a fresh reference capture before scoring. Reuse the existing
256-page capture, ordered solver assignments, exact subsets, failures
and retries. Run the two general routes on the same visible work.
Keep the fast stage fixed. Use cvc5 1.4.0 with the Phase 17 cooperative
100 ms limit and Z3 fallback under the existing shared 30-second
watchdog. Score each complete visible fit independently on the private
catalog with the normal eligibility rules. Compare eligible outcomes
per assignment and per full visible match. Show paired wins, losses
and shared eligibility including the subset with different constants.

Separately compare the live candidate J against F in both orders on
the same stopped opening. Hold Rust management, pooled execution and
2/12/12 workers fixed. Count current application submissions, completions,
direct and cross eligibility, waits, failures and fallback activity.
Keep private data and raw receipts local. Report the whole comparison
in one review archive. This development run cannot establish solver
equivalence or authorize promotion.

## Phase 20 — Consolidate the finalist and explain the stalls

Keep Rust management with pooled Wasmtime and Z3 as the finalist. The
fixed comparison uses 2 fast, 12 solver and 14 check workers. Compare
automatic startup on the same stack. Retain the Python control, sizing
policy, capacity, full verification and ordinary configuration. There
is no authorization to change search, admit fewer checks or adopt a new
solver. The Phase 19 aggregate can establish neither the cause of a lost
worker nor the lifetime value of repeated discoveries.

Measure repeated positive and negative checks against the existing tested
cache. Check actual SQL reads, writes, invalidation, contention and time.
Count novel entries separately from repeated eligibility. Preserve every
audit, publication and source check. Only carry changes forward with
evidence of net benefit and no additional SQLite load.

Try to reproduce the page stalls locally and connect measured release
gaps to collection intervals using the existing timing machinery. Check
memory and later collections before considering any mitigation. Exercise
the existing worker failure boundary with the captured visible workload.
Keep attribution and private logs separate from aggregate evidence.

Use one resumable short command for unresolved hardware questions. Scope
the new measurements to private applications. Compare only after sizing
has settled. Consolidate the controller and remove superseded experiments
while preserving prior review readers and reproducibility at the pinned
commits. Include an untimed periodic publication, continued training and
a verified restart on each disposable copy. Reserve adoption and the full
comparison to the unmodified reference for separate review under FR-012
and FR-019. See the [decision record](finalist.md).

## Phase 21 — Share frozen execution and reduce retained Python state

Use the two verified Phase 20 windows at `24b99d12` for prioritization.
Compare local changes on the same code with the change disabled. Use
three or more alternating pairs for timing claims, compare median cost
reductions with 3% and control spread, and record inconclusive results.
Test correctness separately from timing. Include memory, construction,
maintenance, misses, eviction, save and restore. Retain ordinary sizing,
Z3, visible parent evidence and full comparison. Preserve the ordinary
Python path while the Rust, pooled and native-state combination is under
assessment. Use the approved experiments on private copies only.

1. Attribute late worker service to the windows in which it occurred.
   Keep the policy and history schema. Test a pause spanning whole batches.
2. Compare persistent Rust parent state and native storage through the
   existing save format with the Python graph. Exercise controlled GC as
   an independent alternative, including eventual cleanup. Keep recovery
   and the previous complete generation available throughout.
3. Measure repeat qualification value at publication and at use. Share
   only deterministic executions, under the exact guest, limits, literal
   table and signed index. Keep individual progress, rule and source
   validation, ordering, credit and durable caches. Count every matched
   sequence independently. Keep all held-out terms in the verifier.
4. Test an in-memory visible index and incremental streaming against
   bounded batches. Keep the visible-only and disabled modes explicit.
   Keep the full HIP default for bootstrapping. Explore deferring rewrite
   comparisons offline only under FR-006.
5. Rehearse the matched reference comparison with the same opening,
   workloads, counts and publication boundaries. Only an independent
   [qualification](contracts/workstation.md#qualification) of the
   reviewed, cleaned combination can establish the sustained target.
   Report descriptive comparisons separately. Stop before device use.

## Phase 22 — Reduce qualification delay and isolate remaining costs

Use the unchanged Phase 21 result as evidence and the full pooled Rust
trial as the starting point. The direct p95 guard is arrival to child
service start. Preserve both routes, every exact comparison, eligibility,
history, the 2/12/14 split, Z3, writer, catalog and stopped source. Local
controls cover bursts and lost workers, exact duplicate and stale evidence,
SQLite contention, native loop persistence, sampling under CPU pressure
and complete GC timing. Run three alternating local pairs where feasible.
For isolated gains use the 3% and variation rule. Keep uncertain treatments
private. Avoid attributing interacting effects to a single component.

Use a single resumable short screen on fresh copies with a common release
gate. Compare the original control, pooled candidate with and without
shared execution, and isolated changes to dispatch and reuse where viable.
Use equal work and observe admission, worker, sampler and resource costs.
After selection run one sustained A/B. If the prior stopped source is
still intact, allow a single candidate observation with the first prior
reference, selected by execution order before measuring the candidate.
The prior ZIP alone lacks a comparable source seal. Verify its manifest,
full source seal and render node locally before any reuse and require
the same opening, platform and active clock. Keep the alignment probes
specific to the short screen. Never label historical reuse as a new pair.

## Phase 23 — Consolidate the training implementation

Use the Phase 22 D configuration. Dispatch checks before the next
training or decoding batch. Read recipient inputs on demand and retain
the existing reuse of indexed execution results and verified verdicts.
There is no switch for the extra input cache. Keep one qualification
request and receipt per admitted recipient. Defer any scheme that
qualifies several recipients in a single operation to a future spec.

Keep the existing fit policy, CPU and GPU devices, three decoders,
automatic and fixed worker allocation, all three matching policies,
ordinary monitoring and detailed `profile-hip`. Preserve current saves,
exact verification, publication, recovery and evidence replay.
Remove alternate implementations, build flags, ad hoc environment switches,
one-off measurement code and dependencies. Use Git history to reproduce
retired studies. Keep regression tests for the actual production boundaries.

Check entry points, tests, scripts, dependencies and documentation
against the complete change from main. Exercise the installed wheel,
including checkpoint continuation and worker replacement. Preserve the
original revisions for historical evidence. The sustained run compared
R and C on `c97b217d`. HIP qualification of the cleaned D build and any
release decision remain separate.

## Phase 24 — Profile the consolidated learner

Use the existing stopped-save command, settled worker allocation and
separate passes. Bind the matching policy to the launch options before
computing the resume key. Count actual admissions, verified outcomes
and training draws without feeding observations back into search.
Separate local hits, shared execution and durable verdicts. Distinguish
logical bytes from physical traffic, service from elapsed time, and
periodic saves from startup and final publication.

Reuse existing observations first. Keep new diagnostics opt-in, aggregate
at the source and difference counters over a single settled window.
Use bounded histograms for latency. Preserve clock and sample coverage,
including missing observations. Ship only known numeric fields and
fixed categories. Test the replay of prior archives and the full CPU
capture path. The workstation operator runs the same profile command
once after local validation. No new benchmark driver or runtime choice.
