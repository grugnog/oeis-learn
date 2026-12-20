# Solver comparison and approval

[Spec 007, FR-010–012](../spec.md#comparing-solvers-and-reviewing-behavior) · [Replay contract](trials.md)

**Proposed for maintainer agreement before scoring.** Keep the incumbent
if no agreement is recorded. Case extraction, verification tests, resource
calibration and timings of behavior-preserving incumbent changes can proceed
independently. Approval to compare does not authorize a switch.

## Cases and separation

1. Define one case per original solver assignment. Record the unmodified
   structure, ordered visible positions and signed integer terms actually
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

## Common budget and candidate boundary

Use the same parser, exact integer operations, symbolic limits, fast path,
residue policy, position order, substitution, independent oracle and failure
taxonomy. The [current SMT boundary](../../../crates/oeis-core/src/fit/smt.rs)
accepts affine rows or integer DAG equalities. Preserve parameter ordering
and reconstruct a complete canonical binding, including unconstrained slots.
Propose one optional, pinned cvc5 adapter in a killable process for comparison
with Z3. Validate encoding on enumerable small cases, large signed integers
and rank-deficient systems. Reject a translation with hidden bounds or
different integer semantics. Review licensing, build size, supported CPU
targets and offline reproducibility before including a dependency.

Use an isolated single-threaded worker per active problem, identical core
and memory allowances, one started-fit wall budget (30 s in the profile)
and common symbolic caps. Bound work explicitly. Keep the incumbent's
1,000,000-unit per-check Z3 limit. Its units have no portable conversion.
Use a disjoint pilot to fix and document a bounded challenger limit under
the agreed common envelope. If equal budgets cannot be defended, classify
the result as exploratory. Never grant fresh time to a retry within an
assignment, use a second solver on a miss or reward oversubscription.

Keep separate arm processes and caches. Bind any reusable fit to solver,
version, options, limits, ordered positions and exact problem. Never reuse a
timeout, indeterminate result or worker failure as an answer. Compare fresh
and production-like repeated work. Charge setup, IPC, conversion, extraction,
checks and failures. Report cold worker creation separately and include it
at actual frequency. Keep queue delay, attempted service, nominal deadline,
observed cutoff, replacement launch and time to next service distinct.
Charge retirement and replacement once. Do not charge overlapping jobs twice.

## Oracle and outcomes

Rebuild the binding with [validate_assignment](../../../crates/oeis-core/src/binding.rs#L390-L410).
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
downstream regression. Preserve the fixed-work safety guards. Review the
trade-off, deployment burden and rollback with the maintainer even if both
bounds pass. Keep Z3 on any unresolved issue, absent reason to switch or
missing explicit behavioral approval.
