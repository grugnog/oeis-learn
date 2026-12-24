# Feature Specification: Improve steady-state discovery throughput

**Current scope.** [Phase 24](plan.md#phase-24--profile-the-consolidated-learner)
extends the stopped-save profile with launcher parity, complete numeric
export, qualification yield, cache activity, queue latency, checkpoint
costs and native CPU attribution. Additional observations must leave
ordinary training, saves and replay unchanged. [Phase 23](plan.md#phase-23--consolidate-the-training-implementation)
retains the [selected implementation](results.md#sustained-comparison-and-selection)
with early dispatch and on-demand reads of recipient inputs. Preserve CPU
and HIP, all three device decoders, all three cross-target policies, sizing
controls, monitoring and detailed profiling. Keep each recipient's
qualification independent. Joint qualification across multiple recipients
is outside this spec. Historical comparisons remain available by revision.

**Post-profile defaults.** At the maintainer's request, new fits have a
five-second deadline and equivalence testing is opt-in. See the
[policy change and rollback](deferred-comparison.md#post-profile-policy).
These settings differ from the measured trials. No throughput or yield
result from those trials establishes their effect.

**Feature Branch** `007-optimize-discovery-throughput` (from `main` at `a7d03d9f`)

**Created** 2026-12-20

**Status** Implemented on the branch. Release qualification remains open.

**Input** Make the learner do more useful discovery work per hour on the
Strix Halo workstation. Pursue all 13 opportunities from the
[revised whole-system assessment](../006-profile-whole-system/refresh.md#revised-action-register).
Start with exact comparison, worker coordination and shared resources.
Build and evaluate the [full worker management replacement](plan.md#worker-management)
alongside smaller changes. Preserve automatic startup sizing. Investigate
a broader first fitting pass and a different general solver independently.
Minimize workstation runs and maintenance. Keep the maintainer involved
in trade-offs and require approval before adopting any change in behavior.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Choose improvements from a fresh profile (Priority: P1)

As the maintainer, I want to know which costs actually slow discovery and
which promising changes we can test while the workstation is busy.

**Why this priority** The original and refreshed runs sustained 935.56 and
924.04 submissions/s with 14 and 12 check workers respectively. Neither
isolates the effect of worker count. In the refresh, repeated slow regions
coincided with busy check queues. At similar catalog positions, heavier CPU
work also coincided with slower sampling even at similar deferral rates.
Assess verification, worker coordination and shared resources together.

**Independent Test** Review the original and follow-up captures offline.
Withhold one source of evidence and check which decisions still stand.

**Acceptance Scenarios**

1. **Given** a valid new ordinary window, **when** the assessment is revised,
   **then** every action group has a decision, its supporting observations
   and an explanation of any change in priority.
2. **Given** incomplete device counters or a failed sampling pass, **when**
   priorities are set, **then** unaffected observations remain usable and
   the missing evidence limits only the claims that depend on it.
3. **Given** a candidate with a large local cost, **when** the work overlaps
   another stage, **then** the estimate distinguishes recoverable elapsed
   time from occupied worker time.
4. **Given** the same requested settings but different settled worker counts,
   **when** comparing two windows, **then** a speed claim is withheld unless
   the allocation difference is the declared factor under test.

---

### User Story 2 - Get more useful work from the same learner (Priority: P1)

As an operator, I want faster generation, training and checking without
changing what the learner searches, losing work or making saves unreliable.

**Why this priority** Submitting more programs helps only if the rest of
the learner can keep up. Small savings on frequent operations and shorter
periodic stalls both contribute.

**Independent Test** Replay the same workload through the current and
proposed paths. Check outputs and recovery, then measure the smallest
workload that includes all costs the change can affect.

**Acceptance Scenarios**

1. **Given** a self-contained improvement, **when** repeated local tests
   show a net gain and identical results, **then** it can be retained with
   a component-level claim and no dedicated workstation trial.
2. **Given** faster replies but slower reassignment under load, **when**
   queue delays or unfinished work grow, **then** a cheaper reply alone
   cannot justify adoption.
3. **Given** fixed inputs, worker completions and learning updates, **when**
   a run is interrupted and resumed, **then** the next proposals, training
   state and discovery credit agree with the reference.
4. **Given** ample free memory, **when** additional reuse increases traffic
   enough to slow concurrent training, **then** the decision accounts for
   that loss even if individual lookups are faster.
5. **Given** a burst of direct checks during sustained cross-target work,
   **when** verification or worker coordination changes, **then** compare
   queue delay and completion by route and account for every comparison,
   including those served from prior evidence.
6. **Given** identical jobs, available replies and clock observations,
   **when** the replacement manages workers, **then** assignment, priority,
   completion order, pending work and failure recovery match the reference
   under both sparse and saturated loads.
7. **Given** the same startup observations, **when** workers are sized
   automatically, **then** additions and settlement match the reference.
   Replacement preserves the settled counts. Restart repeats sizing.
   Explicit counts bypass sizing.
8. **Given** the same events with ordinary logging or a supported profiling
   mode, **when** a worker grows, fails or finishes across a reporting
   boundary, **then** the monitor, benchmark and profile readers account
   for the same work and preserve the distinction between missing and zero.

---

### User Story 3 - Compare solvers fairly (Priority: P2)

As the maintainer, I want cheap fits to finish early and hard fits to
reach a capable solver. A different solver can win on different cases
if solve rate and cost remain comparable and every answer checks out.

**Why this priority** Difficult fits can occupy workers for a long time.
Requiring identical winners would rule out useful alternatives. Comparing
successful cases alone would reward giving up early.

**Independent Test** Replay identical requests before routing to assess
early fitting. Separately compare general solvers on the original assigned
problems under equivalent limits. Include easy, hard, unsolved, timed-out
and multiple-answer cases. Inspect every disagreement.

**Acceptance Scenarios**

1. **Given** each solver wins some cases the other misses, **when** both
   meet the agreed solve-rate and performance criteria, **then** the
   alternative is eligible for review with gains and losses shown by family.
2. **Given** two different valid bindings, **when** both pass the original
   fitting task, **then** both count as solves. Each resulting program must
   still earn its own qualification.
3. **Given** a solver that gives up on a hard input, **when** rates are
   calculated, **then** that problem counts as unsolved and its elapsed
   time counts toward cost. An invalid answer or an inconclusive comparison
   keeps the current solver in use.
4. **Given** an inconclusive first pass, **when** its small work allowance
   runs out, **then** retain the original inputs and normal fallback rules.
   A miss alone cannot reject the problem or trigger a subset retry.
5. **Given** fewer jobs reach the general solver, **when** evaluating the
   first pass, **then** include its cost on every miss and report changes
   to skips, retries and verified answers. A higher time allowance for hard
   jobs is a separate decision.
6. **Given** a routing change that alters which proposals get fitted,
   **when** only a faster fit or a better solve rate has been demonstrated,
   **then** the existing policy stays in use pending the FR-012 comparison
   and approval.

---

### User Story 4 - Decide and deploy with few workstation runs (Priority: P1)

As the operator, I want one command and a small review archive per round,
a clear account of trade-offs and a lean, recoverable learner afterwards.

**Why this priority** Workstation runs interrupt real discovery. A shared
comparison can settle several choices while keeping their effects distinct.

**Independent Test** Rehearse a comparison with two competing candidates,
a compatible improvement and an interruption. Reject one candidate, then
inspect the surviving path and restart from an existing save.

**Acceptance Scenarios**

1. **Given** a completed measurement and an interrupted one, **when** the
   same command resumes, **then** valid evidence is reused and incomplete
   work is retried on a fresh copy without touching the source.
2. **Given** two individually faster changes, **when** the combination
   loses its advantage, **then** the report shows the interaction and
   keeps the best supported simpler choice.
3. **Given** a faster candidate that changes outcomes, **when** no approval
   has been recorded, **then** ordinary runs retain existing behavior.
4. **Given** a completed decision, **when** the learner is used normally,
   **then** rejected variants and one-off probes are gone and existing
   models, archives and saves remain usable.
5. **Given** extra preparation that allows an update to skip copies,
   **when** preparation takes longer but the full update meets its target
   and beats the best simpler option beyond measured variation, **then**
   the two changes can qualify together. Report the preparation cost and
   credit the gain only to the full update.

### Edge Cases

- A worker dies after sending a partial reply, or a late reply arrives after
  reassignment. Settle the job once and preserve the failure record.
- A pause spans a solver deadline. On resuming, the reference can read a
  complete buffered reply before checking whether it may wait longer. A
  partial reply can expire. Replay known arrival times and leave unobserved
  arrival times unknown.
- A cheap fit finishes while the solver pool is full. Check whether this
  changes which proposals get a chance to fit, their recorded history or
  the next draw, even if the returned values are correct.
- A cache hit belongs to a different binding, policy, source or model version.
  Recompute affected work even if the old answer looks plausible.
- A trial crosses a settings change, begins with inherited work or ends with
  a full queue. Separate incompatible periods and reconcile both boundaries.
- A save fails during publication. The previous complete save must still
  resume. A successful save must permit later training and a clean restart.
- A shared-memory shortcut hides a copy required on another device. Charge
  the copy where needed and retain a working portable path.
- A comparison has a zero denominator, a failed control or a nonrepresentative
  workload. Preserve the observations and withhold the affected claim.

## Requirements *(mandatory)*

### Functional Requirements

#### Priorities and scope

- **FR-001** Count the [completed Spec 006 refresh](../006-profile-whole-system/refresh.md)
  as workstation round one. Use its comparison with the original, including
  coverage limits, actual worker counts and workload position, to justify
  priorities. Show the maintainer any subsequent changes in priorities and
  the supporting trade-offs before selecting expensive work.
- **FR-002** Reconcile the ordinary timeline with component timings, resource
  limits and overlapping work. For every group below, record the plausible
  saving or why it is unknown, evidence, complexity, risk, uncertainty and
  the smallest test that could change the decision. Separate observations,
  bounds and measured gains. Never sum overlapping savings.
- **FR-003** Implement and compare the shortlisted improvements against the
  current path. Build the full worker replacement even if smaller
  coordination changes perform well. Require behavioral parity and
  a measured benefit before adopting the replacement.
  Close each group with an adopted change, a measured rejection, retention
  of the current approach or a specific reason and trigger for deferral.

| Group from Spec 006 | Decision the evidence must support |
| --- | --- |
| A · Shared resources | At fixed work, compare idle, CPU compute and memory traffic pressure. Bound drift with repeated controls. Separate host issue from synchronized service. Report available clocks and limits, and test any worker split against both queue delay and useful throughput. |
| B · Worker coordination | Compare the current system, cheaper message handling and a full replacement covering process lifecycle, scheduling, queues, communication, deadlines and recovery. Measure total coordination cost per job, tail refill delay, order and recovery under sparse and saturated loads. |
| C · Memory reclamation | Distinguish the collecting thread from the phase that stalls. Compare retained state, pause time, deadline handling and growth over repeated cycles. |
| D · Proposal construction | Separate draws, edits, novelty checks and submission. Compare the same ordered pages and budgets with both empty and populated history. Preserve recorded novelty and continuation. |
| E · Program generation | Revisit the writer only where fresh evidence exposes a cost. Separate host work, device work and result transfer. Apply the [Spec 005 acceptance rules](../005-device-resident-grammar/spec.md#measurable-outcomes) to any writer change. |
| F · Learning | Compare useful examples per update, padding and full update time on matched shapes. Check masks, gradients, weights and optimizer progression. |
| G · Input preparation | Measure preparation through consumption, including packing, encoding, transfers, synchronization and reuse. Verify identical input features. |
| H · Checkpoints | Separate capture and packing from durable publication. Compare the whole stall and recovery cost, including old saves and interrupted replacement. |
| I · Caches and catalog | Measure avoided work against lookup, validation, contention, insertion, eviction and memory traffic for each use. Preserve durable evidence and catalog grouping semantics. |
| J · Measurement gaps | Use retained evidence first. Keep native attribution, actual memory traffic and unresolved launch dependencies open where unsupported. Add targeted measurement only when it could change a decision. |
| K · Admission and verification | Compare fresh evaluation and exact reuse of changed pairs under direct bursts, sustained cross-target load and their overlap. Separate execution, reuse and bookkeeping from simplification, qualification and evidence assembly. Check completion and tail delay by route, including starvation of direct checks. |
| L · Constant fitting | Assess a bounded first pass before and after assignment to a solver worker with the general solver fixed. Separately assess incumbent improvements and, subject to agreement, one challenger. Distinguish assignments from actual solver calls. Include subset work, deadlines, replacement and downstream effects. |
| M · Operating choices | Preserve automatic startup sizing by default, its resource limits, fixed overrides and operational reporting. Hold counts after settlement until restart. Test allocations as a separate factor under matched work. |

#### What must remain true

- **FR-004** For performance-only changes, replay fixed inputs, initial state,
  updates, worker completions, clock observations and sizing inputs. Require
  identical job assignment and delivery order, sampling probabilities,
  random draws and consumption, proposal order, model versions, training examples,
  updates, results and continuation after save. Compare each device with its
  own reference. Natural changes in live completion order are permissible under
  the same scheduling rules.
  Preserve the Python interfaces and behavior, including errors, signals,
  progress logs, monitoring, benchmarking, recovery and all profiling modes.
  Keep field meanings, units, availability, timing boundaries and defaults.
  Compare live observations against actual events. Clocks, process IDs
  and the cost of changed operations can differ.
- **FR-005** Preserve the [discovery rules](../../.specify/memory/constitution.md).
  Keep independent random proposals. Fix visible terms before search, using
  at most the first 20 and reserving later evidence. Keep held-out data out of
  fitting and search. Independently check frozen programs with exact integers
  at original positions through the qualifying window of up to 10,001 terms.
  Preserve stopping reasons, match bands, full-window and held-out eligibility
  for training and donors, and historical evidence under its original policy.
- **FR-006** Retain both bound programs. By default, qualify the simplified
  executable and record the pair as unchecked. When testing simplification,
  compare every changed pair over the full comparison window. Keep originals
  on disagreement or inconclusive checks. Both modes require FR-005.
  Reuse only evidence valid for the same inputs, binding, rules, limits
  and source. Invalidate dependent results on change, including when
  weights change.
- **FR-007** Bound work, time and memory per candidate. Keep workers independently
  terminable. Preserve completed work, report the affected failure separately
  from wrong answers and requeue untouched jobs once in order. Prevent
  lost jobs, duplicate credit and starvation. Preserve pending work and
  scheduling priorities across saves. Check the reference outcome
  for replies before, at and after a deadline when a pause delays processing.
  Preserve distinct transport and execution deadlines. Record the nominal
  deadline separately from the observed cutoff.
  Preserve existing models, archives and one-action restart from complete
  format-6 saves. Restore model, optimizer, random state, data order,
  discovery evidence and search progress together. Keep the previous save
  until replacement is durable.
- **FR-008** Treat memory capacity as ample. Report footprint and growth, charge
  bandwidth and all maintenance costs under realistic concurrency, and require a
  net benefit for additional storage or reuse. Do not reject a bounded increase
  solely for exceeding a fixed percentage of resident memory.
- **FR-009** Assess portability to separate host and accelerator memory and to
  a future TPU environment. Identify required transfers, synchronization, device
  dependencies and unavailable tests. Shared memory or a vendor-specific facility
  may accelerate a supported path only if ordinary operation remains possible
  without it. Include a local check of that path.

#### Comparing solvers and reviewing behavior

- **FR-010** Before scoring a solver challenger, agree with the maintainer on a
  representative workload, equal problem budgets, material loss margins for
  solve rate and elapsed cost, a confidence rule and a stopping rule. Include
  direct and subset fits, ordinary cases and rare expensive families. Keep
  the ordinary mix separate from deliberately oversampled stress cases.
  Freeze one challenger, the original assigned cases, first pass and
  admission rules before scoring. A different first pass cannot select
  the problems used to judge the general solver.
- **FR-011** Count at most one verified solve per assigned problem. Check
  each binding independently on the exact selected visible terms. Include
  skips after assignment, unknowns, failures and timeouts in the denominator
  and distinguish them from proved infeasibility. Report elapsed time per
  assigned problem, tail latency, timeout and recovery cost, and paired wins,
  losses and changed bindings by family. Rule out a material loss on each
  measure under the agreed rule. Individual cases may differ. Invalid
  answers disqualify a candidate. If either the verified solve rate or
  elapsed cost comparison is inconclusive, keep the incumbent.

  For the first-pass comparison count every original request once before
  routing, including capacity skips. Track each subset retry separately.
  Require an independently checked fit, a proof of inconsistency or deferral
  under existing rules. Charge both stages, including failed early attempts.
  Keep general solver limits fixed. Only consider reallocating measured
  savings under a separately agreed total budget and per-job cap. That
  comparison cannot establish solver equivalence.
- **FR-012** Present material trade-offs in complexity, dependencies,
  portability or maintenance before committing to a direction. Before adopting
  **any behavioral change**, obtain explicit maintainer approval for its measured
  effects, scope and rollback. This includes a different set of solver wins
  or bindings, first-pass eligibility, budgets, scheduling rules, defaults,
  numerical results or search choices.
  If a change affects proposal selection, including which proposals have
  a chance to fit, compare it with the existing policy at comparable
  discovery time and fitting work. Preserve reproducible inputs and report
  program variety and distinct verified entries gained under each policy.
  Without that evidence retain the current policy.
  Keep trials isolated until approved. Approval cannot waive independent
  verification or the protection of existing discoveries.

#### Evidence, adoption and cleanup

- **FR-013** Use local CPU correctness, failure and throughput tests wherever
  feasible. A contained change can be decided in isolation if the trial
  includes all affected costs and there is evidence that other stages are
  unaffected. Escalate shared-resource, ordering, queue or durability effects
  to a representative pipeline or recovery test. Reserve workstation time
  for unresolved hardware effects and combined system claims.
- **FR-014** Before timing, fix the workload, comparison metric, allowable
  variation, regression limits and stopping rule. Alternate order on equivalent
  fresh copies with matched cache state and settings except for the factor
  under test. For pipeline comparisons, verify actual settled counts per
  worker pool and match starting position and preselected workload regions.
  Include ordinary and congested regions when queues can change. Treat
  realized load, deferral and completion rates as outcomes. Keep all
  attempts, explain disruptions and repeat affected pairs.
  Include preparation, conversion, waits and cleanup attributable to
  the change. Prefer the simpler path on a tie. Report the scope of each
  measured gain.
  A prerequisite may miss its own speed target or even slow work in
  isolation. Retain it only with the specific improvement it enables,
  when the combination meets the performance criteria at the smallest
  scope covering all affected costs and beats the best feasible simpler
  alternative beyond measured variation. All other safeguards still apply.
- **FR-015** Target at most three workstation rounds including the completed
  refresh. Combine independent finalist comparisons and competing alternatives
  in one command with separate controls. When warranted, qualify the selected
  combination in one further command. Merge or skip rounds where possible.
  Explain the decision an extra round could settle and consult the maintainer
  before requesting it.
- **FR-016** Each round must have one resumable command with fixed work
  and one compact review archive. Allow manual stopping and repeated
  resumption after external interruptions. Report progress and free space
  throughout collection. Leave elapsed time and storage decisions to the
  operator. Verify the stopped source before and after, use
  disposable copies, retain valid completed work and refuse incompatible
  resumes. Report progress, failures and missing evidence. Keep raw traces,
  source records, models and saves local. Reuse existing measurements,
  replay and recovery facilities where they cover the requirement.
- **FR-017** Measure sustained submissions across all sources per active
  second after warm-up and worker settlement. Include ordinary waits,
  collections, replacements and periodic saves. Exclude restoration, ramp,
  final drain and exit publication. Report time between pauses separately.
  Compare ordinary runs with detailed diagnostics disabled and check timing
  sensitivity to instrumentation. Keep separate trace windows out of the rate.
- **FR-018** Reconcile opening work, arrivals, completions, other exits and
  closing work per stage. Report proposal mix and variety, tokens, updates,
  fitting and qualification work, deferrals, delays, failures and first
  qualified entries by source, route and band. Separate direct and cross-target
  checks, subset retries, solver capacity skips and recoveries, recipient
  skips and worker replacements. Use diagnostic replays for detailed costs
  of fresh and reused comparisons. Investigate regressions against the
  agreed limits. Reject apparent gains from skipped work, backlog growth
  or reduced checking. Treat short-run discovery counts as descriptive.
- **FR-019** For a whole-system claim, compare the selected combination
  with the unmodified reference from the same complete save and catalog.
  Include a routine save, later training and verified restart for each arm.
  Report every pair and the median relative gain against reference variation.
  If the combined result falls short of the individual trials, check for
  interference before selecting a subset. Do not extrapolate from local gains.
- **FR-020** Document decisions, evidence, residual risks, approvals and
  rollback. Remove rejected and superseded implementations, temporary probes,
  switches and duplicated tests. Keep the selected paths, necessary portable
  fallback and reusable regression coverage. Ordinary training must require
  no comparison settings and incur no additional experimental monitoring.

### Key Entities

- **Opportunity** links one or more action groups to an observed cost, affected
  work, plausible saving, alternatives, evidence and final disposition.
- **Matched workload** fixes starting state, inputs, limits, settings and the
  work to compare. A replay also fixes the order of relevant external events.
- **Fitting comparison** links each original request to early outcomes,
  capacity decisions, general solver assignments and retries. Pair verified
  answers, costs and disagreements on the same visible task.
- **Decision record** ties a change to its control, attempts, evidence limits,
  effect on behavior and portability, approval where required and recovery path.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** All 13 groups have an evidence-backed disposition. A reviewer
  can trace each priority change to the revised assessment and distinguish
  a measured improvement from a bound, an unresolved question or a rejection.
- **SC-002** Across fixed-order performance replays there are zero unexplained
  differences, invalid qualifications, lost jobs or duplicate credits. Every
  changed pair has fresh or exactly reusable comparison evidence. Cover
  overlapping direct and cross-target demand and a pause across a solver
  deadline. Match startup sizing decisions under identical observations
  and preserve fixed counts. Forced worker failure, interrupted save and
  restart from a pre-change save all recover.
- **SC-003** Every claimed speedup has a positive net benefit beyond the
  declared variation at its claimed scope. A faster lookup that saves
  8 seconds while adding 10 seconds of maintenance fails on its own.
  For a combined gain, record each prerequisite's cost and the comparison
  with the best feasible alternative without it. A change requiring
  unavailable hardware features must pass the portable-path check without them.
- **SC-004** First-pass trials account for 100% of incoming requests,
  including deferrals and skips. General solver comparisons account for
  100% of the original assignments and every disagreement. For example,
  if each solver wins 12 distinct cases and they share 800 wins out of
  1,000, both score 81.2%. A switch at equivalent rates and cost requires
  the agreed uncertainty checks, an explicit reason to switch and
  maintainer approval.
- **SC-005** Aim for **25% higher sustained throughput** on the matched
  workload. At 1,000 submissions per active second this means 1,250, with
  routine pauses included. Claim a system improvement only if the median
  paired gain exceeds the declared margin and the reference spread, with all
  useful-work and recovery checks passing. A smaller gain that clears these
  checks is eligible for review under FR-012.
- **SC-006** Target at most three distinct workstation commands and three
  review uploads, counting the refreshed baseline. Repeating an unchanged
  command to resume stays in the same round. Each archive is at most 30 MiB
  compressed. An interrupted rehearsal reuses all verified independent results
  and leaves the source unchanged. Any extra round has a recorded rationale.
- **SC-007** At close, every behavior change in ordinary use has explicit
  approval. No rejected experiment, temporary switch or trial-only monitoring
  remains in the ordinary path. Existing Python consumers pass the FR-004
  checks on historical and current inputs, with zero unexplained missing
  fields or changes in meaning. A reviewer can reproduce the decision and find
  the rollback instructions for every retained change.

## Assumptions

- The [original measurements](../006-profile-whole-system/results.md#steady-state-throughput)
  and [refresh](../006-profile-whole-system/refresh.md#evidence-quality)
  inform priorities. Neither substitutes for a contemporaneous control.
  Up to two further workstation rounds remain within the target. A
  well-supported negative result is acceptable.
- Use the [paired timing defaults](../004-harden-discovery/contracts/measurements.md#timing-and-acceptance)
  unless a workload-specific rule is declared before measurement. Start with
  three alternating pairs. For throughput, require a median gain above both
  3% and the reference range divided by its median. Use FR-008 for memory,
  FR-010–011 for solver equivalence, FR-013 for trial scope and the additional
  Spec 005 gates for writer changes.
- The target is the current HIP workstation. Assess portability without
  requiring access to every accelerator. TPU integration, hardware purchases,
  continuous worker rebalancing, model redesign, cross-page batching, a new
  search strategy and relaxing verification are outside scope. Normal
  operations and high-level diagnostics remain available.
