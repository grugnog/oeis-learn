# Supplemental comparisons on Strix Halo

[Workstation results](short-results.md) · [Tasks](tasks.md#phase-16--short-workstation-comparisons-and-independent-solver-replay) · [Solver contract](contracts/solver.md) · [Prior CPU results](cpu-experiments.md)

## Decision

Use one supplemental HIP screen to learn whether the small CPU host hid
gains at full concurrency or losses when the GPU shares memory bandwidth.
Keep the solver comparison independent and CPU-only. Neither command
changes ordinary training, qualifies a release, scores a held-out solver
set or approves a behavioral change.

The refreshed Spec 006 system pass has 739 reports between the five
reports containing long pauses. Starting at the first report in each
uninterrupted stretch, group whole reports up to the nearest five or ten
minutes and discard incomplete tails. The nine five-minute windows gave
911–1,010 submissions/s. The four ten-minute windows gave 927–986.
The 200k–300k usable-record segment in passes 610, 611 and 612 gave
915, 991 and 1,000/s using the closest report boundaries. These are
descriptive ranges from one build. Neither is a paired noise estimate.

## Application

Start from one verified stopped save and cache population. Repeat the
ordinary reference, then run forward and reverse orders across both worker
managers and three fresh execution configurations. Hold the allocation
at 2 fast, 12 solver, 12 check workers except for 14-check controls.
Use 1,200 warm-up and 12,000 measured page releases by default. At about
24 proposals/page and 967/s that is about five measured minutes. Count
work rather than interrupting a slow run. Record startup separately.
The application is live and asynchronous. Independent variations in
admission or scheduling can change the proposals, training updates and
queue depths even with the same initial randomness and input pages.

Measure submissions/s, completed stage work, elapsed/page, optimizer and
sampling work, deferrals, opening and closing queues, failures, helper
costs and host telemetry. Report both raw results and within-order
ratios. Avoid detailed traces, per-job instrumentation and forced exit
saves during timing. A growing queue, fewer audits or changed proposal
mix can explain an apparent gain. A short run seldom observes an hourly
save or a representative number of discoveries. Retain every attempt,
including slow or interrupted ones. No automatic adoption or time cutoff.
A finalist still needs the independent replay, three paired measurements,
gain above 3% and reference variation, tail, save and recovery checks in
the [trial contract](contracts/trials.md).

Use one short private capture of ordinary and congested catalog regions
for the component controls. Compare allocation and worker management,
compilation sharing, indexed execution, pooled allocation, ordered reuse,
admission costs, local cache sizes and a dedicated SQLite writer. Repeat
under concurrent accelerator work. Keep changes to cache ownership and
reuse isolated until their correctness and net value are established.

## Recovery of known fits

The primary solver population is a deterministic sample of published
entry/template pairs from the stopped database. Recover pre-simplification
source through the recorded rewrite history. Verify each stored assignment
against its visible prompt before replay. Do not give the binding, any
reserved terms, or the original answer to a fitter. Exclude programs with
no parameters and count them separately. Use all visible terms since
the archive does not reliably retain the original subset. Record any
separate replay of pre-routing requests with their actual subsets under
its own denominator. Never pool these results.

Replay the current fast fitter with Z3, the bounded Rust pass replacing
or following the fast fitter with Z3 fallback, the combined exact rules
without an SMT engine, and the current fast fitter with cvc5 in place of
Z3. Never chain two general engines. Keep the 30-second assignment
deadline, incumbent presolver, exact integer semantics and 1,000,000-unit
Z3 check. Use cvc5 1.4.0 with the same nominal resource limit as an
exploratory bound. Engine units differ. Charge the Python translation
and complete model extraction in this candidate's time. Use the same
logical CPU for the five serial strategies where possible. Independently
execute proposed bindings. A different valid binding can change learning.

Report recovery of the stored successes, recovery of the current route's
verified wins and the subset requiring an actual Z3 call. Compare speed
on mutual wins and total cost including failed attempts per recovered
fit. A strategy with little overlap or expensive misses can be dropped.
Avoided Z3 calls and lower combined costs can justify a first pass.
High verified coverage of the Z3-dependent cases with competitive cost
can justify a separate normal-workload replacement study. No minimum
coverage percentage is assumed. Empty cohorts are inconclusive.
