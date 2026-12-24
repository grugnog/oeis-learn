# Phase 17 CPU solver comparison

[Workstation data and CPU findings](solver-results.md) · [Reproduction](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-17-cpu-solver-comparison)

The first workstation archive screen recovered 604 of 606 known fits with
the current path. cvc5 recovered 596. It retained 151 of the 161 successes
that actually needed Z3 and solved both Z3 misses. The ten cvc5 failures
consumed 49.49 of 52.90 service seconds. On mutual engine wins cvc5 used
3.32 seconds against 7.89. The second study measures the cost of changing
engines on real requests. Timing projections from the first study cannot
account for fallback overhead or different solver state.

## Boundaries

The maintainer requested both fallback directions as development trials.
This is a narrow exception to the [one general engine rule](contracts/solver.md#common-budget-and-candidate-boundary)
for an offline experiment only. Keep the fast pass, presolver, Z3 limits,
independent oracle and one 30-second started deadline. No extra time for
fallback. Charge translation, repeated presolve, grounding and unsuccessful
attempts to the selected policy. cvc5 uses its own resource units and a
cooperative per-check time limit. Record overshoot and reject late cvc5
answers. The outer worker deadline remains enforced independently. Only
an unresolved attempt may fall back. Never retry a proof of infeasibility
or hide an invalid answer.

## Inputs and calibration

Recreate the 2,048 published pairs in Phase 16. Separately keep all
parameterized requests from the existing HIP capture in order with repeats,
actual visible subsets, retries, capacity skips and original assignment
flags. Compare the originally assigned subset as well as the entire
pre-routing stream. Skips replayed here are hypothetical attempts. Do
not include unparameterized programs in solve rates. Do not combine the
populations.

Use only additional archived pairs from an 8,192-pair draw for calibration.
Remove every entry or exact template represented in either evaluation
population. Use up to the first 512 remaining cases. Select the lowest
service cost among cvc5 limits of 10,000, 50,000 and 200,000 units under
a 250 ms ceiling that tie for the largest verified count. For structural
routing, compare a single split on control flow, parameter count or
multiplication count in either direction. Require both branches to have
engine calls. Prefer verified count, then service time. Keep a fixed
control-flow split and 50,000-unit default when pilot evidence is missing.
Report the pilot separately. Freeze the result before evaluation.

## Matched policies

- Current fast path, presolve and Z3.
- cvc5 at 100 and 250 ms, separately, followed by Z3 on resource
  exhaustion, a time limit or an unknown result. Keep the original
  1,000,000-unit cvc5 ceiling for both.
- Z3 followed only on actual Z3 resource exhaustion by cvc5 for 100 ms.
- cvc5 with the calibrated resource limit and a 250 ms ceiling.
- A single engine per request chosen by the calibrated structural split.

Use fresh single-threaded workers, one allowed logical CPU and opposite
orders for two passes per population. Preserve failed fits and all
disagreements, including alternate valid bindings. Report per-pass timing,
actual calls to each engine, rescues, tail cost, retries, CPU, service and
costs including setup and verification. No automatic selection or change
to training. Changes to retry decisions, archive contents or learning need
separate approval and downstream replay. No equivalence claim uses these
development cases.
