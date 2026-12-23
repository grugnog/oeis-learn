# Solver comparison and approval

The following contract describes evidence from the study revisions.
[Phase 23](../quickstart.md#historical-studies) retires the one-off runners
and readers. Their acceptance rules still apply to the results they produced.

[Spec 007, FR-010–012](../spec.md#comparing-solvers-and-reviewing-behavior) · [Replay contract](trials.md)

**Proposed for maintainer agreement before scoring.** Keep the incumbent
if no agreement is recorded. Case extraction, verification tests, resource
calibration and timings of behavior-preserving incumbent changes can proceed
independently. Approval to compare does not authorize a switch.

## Phase 16 archive recovery screen

The maintainer requested a separate [known-success comparison](../short-comparisons.md#recovery-of-known-fits).
This development screen explicitly selects archived successes to measure
coverage and cost on that population. Its separate optional incoming
prefix preserves actual subsets. Neither is a held-out solver evaluation.
Use the pinned Python binding only inside the solver trial image to
consume the incumbent's Rust equations. Retain the common general-engine
boundary and separate engine-specific limits. The rules below still
govern any representative replacement claim.

## Phase 17 CPU development exception

The maintainer requested [two sequential fallback policies](../solver-policies.md)
after seeing the Phase 16 coverage and costs. This exception initially
covered isolated CPU work only. Both engines share the same outer
deadline. The one-engine rule below remains in force for ordinary training
and any formal equivalence test. The opt-in export permits sharing only
the selected visible solver inputs described in the [quickstart](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-17-cpu-solver-comparison).

## Phase 18 downstream replay

The [CPU replay](../solver-downstream.md) checks the existing reference
and 100 ms cvc5-first receipts in both orders. Use the assigned requests
for the primary analysis. Separate observed matches from simulated
arrival schedules and downstream choices made with a fresh RNG. Export
no additional state. This development check cannot authorize a solver
change or replace the private comparison below.

## Phase 19 private application experiment

The [combined comparison](../solver-screen.md) at `ab1650f4` ran the frozen
`cv100_z3` policy on disposable learner copies and the exact assignments
from one fresh reference capture. [Phase 20](../finalist.md#solver-decision)
retired the live adapter. The following limits describe that experiment.

Use a cooperative 100 ms cvc5 limit within the original 30-second watchdog.
Fallback consumes the time remaining in that same job. Keep the fast
fitter and qualification rules fixed. Both replays finish fitting before
the first independent audit. Count every parameterized assignment,
including retries and timeouts. A different valid binding may qualify.
Show the matched changes separately from live application throughput.

This exception covers exploratory comparison only. The normal worker,
release dependencies, held-out evaluation and adoption rules stay unchanged.

## Cases and separation

1. Define one case per original logical assignment to the solver pool.
   Include assignments resolved before an engine call. Attribute worker
   replacements to the same case. Record the unmodified structure,
   ordered visible positions and signed integer terms actually
   selected, source and family, original subset selection, attempt order and
   budget. Include direct and subset work, retries, repeats, easy and
   difficult cases. Count one solve at most. Keep no-parameter fast-path
   proposals outside the solver denominator. Report capacity-skipped work
   before assignment separately in the pipeline comparison.
2. Select representative contiguous blocks of the natural assignment stream
   independently of success. Freeze them before running either solver.
   Include source, shape and workload mix, missingness and any sampling
   weights. Archive winners, timeout examples and the Spec 006 aggregates
   alone cannot form this population. Use private natural cases on CPU
   where available, otherwise collect and replay locally on the workstation
   in the grouped screen. Withhold equivalence if coverage is insufficient.
3. Use disjoint development, calibration and held-out evaluation groups.
   Keep retries and related structures for an entry together. Lock family
   definitions using visible data. Keep oversampled nonlinear, long-running,
   ambiguous, invalid, timeout, subset and restart cases in a separate stress
   set. A stress win never increases the ordinary solve rate.
4. Replay identical inputs independently of prior wins or solver-specific
   downstream decisions. Use a second pipeline replay to quantify the cost
   of changed retries, RNG consumption, queue load and qualification.

## Two-stage fitting

Screen a [broader Rust first pass](../research.md#a-broader-rust-first-pass)
on CPU. Keep the general solver and its limits fixed while evaluating the
first pass. Compare the incumbent, the same bounded rules inside the solver
worker, and the rules in the fast worker. First use synthetic cases and
development inputs. Advance only families with measurable coverage and
net savings. A negative result closes this option.

- Start from the same ordered **pre-routing** requests, including easy
  jobs. Track fast completions, proofs of inconsistency, deferrals, solver
  eligibility, capacity skips and recoveries, solver assignments, actual
  SMT calls, timeouts and subset retries separately. Count each original
  request once across the two stages. Keep the original solver-assignment
  cohort for the paired solver analysis even if a new first pass would
  remove some of those cases. Comparing only survivors biases the result.
- Stop the first pass at its small predetermined work and size limits.
  On an unsupported shape, inconclusive result or local budget exhaustion,
  defer to the existing route. Return `needs_solver` in a fast worker or
  continue the current fit in a solver worker. Preserve admission rules
  and original terms. Require a proof for rejection. In the solver worker,
  charge the early check against the existing started-fit deadline.
  A bounded search miss never warrants an inconsistency or a subset retry.
  Verify returned assignments and retain the existing failure taxonomy.
- Charge all preparation, checking, duplicate construction, serialization,
  queue waits and recovery. Compare total CPU and elapsed service per input,
  verified solves, completions, p95/p99 fast delay, deferrals, solver tails
  and downstream effects with and without congestion. Include a full solver
  queue, the 23/25-node boundary, unused slots, changed roots and restart.
  Keep each policy's caches separate. Check the novelty context and
  settings history. Review changed admission, ordering, RNG and bindings.
  Repeat with the selected scheduler before combining. Keep a first pass
  only with a measured net gain and approval for any behavioral change.
- Do not extend the per-fit limit on the strength of fewer solver calls.
  If total service drops and unresolved cases remain material, assess
  shifting saved time to harder fits as a **separate policy** on copies.
  Predeclare a fixed aggregate budget over matched input blocks, a hard
  per-job cap and a stop rule. Compare extra verified solves against lost
  work, delay and CPU pressure. Changing per-case limits cannot establish
  solver equivalence under FR-010. Seek agreement before this comparison
  and explicit approval before adopting any behavioral change.

## Downstream decisions

For each surviving routing, engine or budget change replay the affected
pipeline against the original policy, including retries, cache history,
subsequent draws, learning and restart. Repeat the routing comparison on
the scheduler proposed for adoption. If its selection depends on the
screen, predeclare the viable combinations in that command or withhold
the combined claim.

If the change alters proposal selection or which attempts may fit, follow
the [constitution](../../../.specify/memory/constitution.md#review-of-search-policies).
Freeze the opening state, input blocks, discovery-time and fitting-work
measures and matching tolerances before comparing policies. Use the smallest
representative workload that exercises selection and independent qualification.
Retain replay inputs privately. Show realized exposure, program variety and
distinct newly verified entries for each policy. An unmatched comparison or
solver-only evidence cannot support adoption. Preserve independent random
draws, full verification and the separate FR-012 approval.

When only the workstation has natural cases, freeze the sampling, partition
and pilot rules before the grouped command. The approved rule must determine
all pilot-dependent limits and the sample size without seeing evaluation
outcomes. If a decision is missing, run only development or calibration
work, keep the held-out set unscored and retain the incumbent. A lack of
approval never blocks unrelated comparisons.

## Common budget and candidate boundary

For an engine comparison freeze the parser, exact integer operations,
symbolic limits, fast path, residue policy, position order, substitution,
independent oracle and failure taxonomy. The
[current SMT boundary](../../../crates/oeis-core/src/fit/smt.rs)
accepts affine rows or integer DAG equalities. Preserve parameter ordering
and reconstruct a complete canonical binding, including unconstrained slots.
Choose one optional pinned challenger before scoring. The
[Rust survey](../research.md#rust-solver-survey) favors the `cvc5` crate
and matching native library. Consider OxiZ instead only if work limits and
complete model extraction hold across the required families. Keep both out
of ordinary builds during evaluation. Validate encoding on enumerable
small cases, large signed integers and rank-deficient systems. Reject a
translation with hidden bounds or different integer semantics. Review
licensing, build size, supported CPU targets and offline reproducibility
before including a dependency.

Use an isolated single-threaded worker per active problem, identical core
and memory allowances, one started-fit wall budget (30 s in the profile)
and common symbolic caps. Bound work explicitly. Keep the incumbent's
1,000,000-unit per-check Z3 limit. Its units have no portable conversion.
Use a disjoint pilot to fix and document a bounded challenger limit under
the agreed common envelope. If equal budgets cannot be defended, classify
the result as exploratory. A deferred first pass can reach one general
engine. Never chain general engines, restart a deadline within an assignment
or reward oversubscription.

Keep separate arm processes and caches. Bind any reusable fit to solver,
version, options, limits, ordered positions and exact problem. Never reuse a
timeout, indeterminate result or worker failure as an answer. Compare fresh
and production-like repeated work. Charge setup, IPC, conversion, extraction,
checks and failures. Report cold worker creation separately and include it
at actual frequency. Keep queue delay, attempted service, nominal deadline,
observed cutoff, replacement launch and time to next service distinct.
Charge retirement and replacement once. Do not charge overlapping jobs twice.

## Oracle and outcomes

Rebuild the binding with [validate_assignment](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/crates/oeis-core/src/binding.rs#L390-L410).
Independently execute the frozen program under the original exact rules at
every selected visible index. A proposed solution must match all selected
values. A fabricated, malformed or incorrect binding disqualifies its arm.
An oracle failure leaves that case unresolved and blocks a positive decision.
A different valid binding counts. Score the full visible prompt separately.
Each selected executable must earn its own independent qualification. Keep
held-out values out of fitting, case selection and tuning.

For every assignment retain a paired status. Distinguish verified solve,
established infeasibility, unsupported, indeterminate, skipped or abandoned,
resource limit, timeout, infrastructure failure and invalid binding. All
assigned cases remain in the denominator, including failures. Challenge
any infeasibility contradicted by a verified witness. Keep paired wins,
losses, shared solves, changed bindings, unresolved disagreements, p50/p95/p99,
total cost, timeout and recovery by family. Review every disagreement by
opaque case ID with the underlying replay available locally.

## Proposed decision rule

- Freeze one challenger after the pilot. On the natural mix use the difference
  in verified solves per assigned problem (candidate minus incumbent) and the
  ratio of total elapsed cost per assignment (candidate over incumbent).
  Compare means using the same weights. Include the full costs of unsolved
  cases. Keep successful-case latency and aggregate concurrent throughput as
  secondary measures.
- Suggested maximum losses are **0.5 percentage point** in solve rate and
  **5%** in cost. Require the lower one-sided 97.5% bound on solve difference
  above −0.005 and the upper one-sided 97.5% bound on cost ratio below 1.05.
  Both must pass. This splits a 5% joint error allowance between two tests for
  a single challenger. These are noninferiority tests. A speed claim also
  needs the [usual gain and spread checks](trials.md#timing-and-claims).
- Before scoring, fix the independent cluster unit, pilot-based sample size,
  maximum cases and wall time, resampling seed and estimator. Proposed method
  is paired cluster resampling with 10,000 replicates, keeping connected
  entry, retry and repeated-problem groups together within predeclared strata.
  Recompute both metrics on the same sampled groups. Use disjoint, balanced
  blocks for correlated arrival periods. Preserve the target mix. Check
  sensitivity to grouping and rare long cases. A pilot that cannot support
  enough independent blocks within budget leaves the trial exploratory.
- Stop once at the registered sample size. No peeking or selecting a winner
  on the held-out data. Missing problem pairs, zero cost denominator, too few
  independent groups, degenerate intervals or unstable timeout tails are
  inconclusive. Pre-agree a conservative alternative for sparse observations
  or retain the incumbent. A safety failure can stop the trial early.
- Example from SC-004. With 800 common solves and 12 unique wins each in
  1,000 cases, both rates are 81.2%. The difference is zero at the point
  estimate. Those 24 disagreements and their costs still determine uncertainty.
  Equal point estimates alone cannot authorize adoption.

Report any new failure, timeout, family loss, memory-bound violation or
downstream regression. Count changed timeouts as unsolved cases and inspect
them individually. Preserve the [safety guards](trials.md#timing-and-claims).
Review the trade-off, deployment burden and rollback with the maintainer
even if both bounds pass. Keep Z3 on any unresolved issue, absent reason
to switch or missing explicit behavioral approval.
