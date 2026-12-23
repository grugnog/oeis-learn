# One HIP comparison of qualification and throughput

This historical design ran at `ab1650f4`. See the [results and decision](finalist.md#solver-decision).
Phase 20 retired the live adapter and preserved offline review.

[Run and resume](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-19-combined-screen-with-solvers) · [Prior downstream results](solver-downstream.md) · [Phase 18 controls](combined-results.md#one-hip-comparison) · [Solver agreement](contracts/solver.md#phase-19-private-application-experiment)

The previous replay found seven different bindings among 51 direct
audit requests. A different answer can still be correct. That export
contained only visible terms, so it could not settle whether both answers
would qualify. This run measures how often each route qualifies on the
**same work** and how much each route gets done **in the application**.
The new capture samples the current save. It need not reproduce those
seven requests.

## Fixed policy

Keep the current fast pass, exact integer rules and Rust presolver.
The reference uses Z3 5.4.1.0. The candidate uses the existing
[`cv100_z3` policy](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/solver/policies.py). It gives
cvc5 1.4.0 up to 100 ms cooperatively and 1,000,000 cvc5 resource units.
An unknown result, exhausted budget or timeout can send the job to Z3.
Do not retry a proof of inconsistency. Reject late answers and charge
overruns. Translation, repeated presolve and fallback all share one
30-second worker deadline. The two engines' resource units differ.

Only the opt-in disposable comparison image adds the pinned cvc5 wheel.
Preserve current training, the ordinary image, saved programs, the
archive and the original `combined` command.

## Stages 1 and 2 measure independent qualification

1. Run the existing [reference capture](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/trial_replay.py)
   on an independent copy. Freeze 256 pages in two regions, including
   the actual ordering, visible subsets, repeated jobs and retries.
   Keep the original pre-assignment skips and fast outcomes separate.
2. Give each route the same ordered parameterized solver assignments,
   including original failures. Reuse the common first-pass decision.
   Run one uncached CPU replay per route. A worker replacement does not
   create another assignment. Persist private rows as in Phase 17.
   On restart check the seals and continue from the saved rows.
3. After both replays finish, [verify](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/solver/qualification.py)
   each answer on the requested visible indices, then on the entire
   visible prompt. For each full fit freeze its own executable and run
   the normal rewrite, catalog audit and qualification validation. Use
   neither the other arm's evidence nor a previous publication. Fitting
   never sees the held-out terms. Interrupted audits can be recomputed
   from saved assignments.

Qualification requires at least 20 exact matches, including a held-out
match, with the normal source-end or cap rule. This tests the available
sequence prefix. It cannot prove a formula for every index.

| Result | Interpretation |
| --- | --- |
| Qualified / assigned | Primary paired rate. Timeouts and unsolved requests stay in the denominator. |
| Qualified / full visible fits | How often an apparently correct fit survives independent checks. |
| Both, reference only, candidate only, neither | Identify gains and losses even if the aggregate rate is unchanged. |
| Confirmed reference Z3 calls | The same paired counts restricted to recorded Z3 invocations. Shared presolve decisions and missing call receipts cannot explain this subset. |
| Different constants | Only cases where both routes fit every visible term and returned different bindings. Score both independently. |

Report empty fractions as unavailable. Missing sources, conflicting
sources or interrupted checks make the comparison inconclusive.
A malformed fit, failed verification or contradiction with a known
witness blocks successful completion. The paired CPU step has no
concurrent GPU load and does not estimate application speed.

## Stages 3–17 measure live performance

Run a drift control A, then **A B E F J H I** and **I H J F E B A**.
Each starts from a fresh copy of the same save. Keep automatic sizing
out of these short windows to hold the worker counts fixed. Warm up
for 1,200 pages and measure the next 12,000 per window by default.

| Contrast | What changes |
| --- | --- |
| J/F | Both use Rust management, pooled Wasmtime and 2 fast, 12 solver and 12 check workers. J runs cvc5 first with Z3 fallback. F uses the current Z3 path. |
| J/A | Includes the manager and pooling changes relative to the Python control. |
| Other comparisons | Retain Phase 18's manager, pooling and 12 versus 14 check-worker comparisons with Z3. |

Examine submissions and completed work per second, updates, wait tails,
backlog, worker losses and replacements in **both** orders. Compare
direct and cross-target qualifications separately, per second, per page
and as a fraction of published audits. Share differences use percentage
points. Published audits can include repeats and fast-path programs.
They do not count unique discoveries. The live arms can change subsequent
proposals, so use the paired replay to judge the same assignments.

The [live adapter](https://github.com/grugnog/oeis-learn/blob/ab1650f48c041f8cb066edb2e0154bce66c248cb/assessment/short/live_solver.py) runs in J's
disposable children, including replacements. The measured cost includes
the Python bridge, checks of new cvc5 bindings and diagnostic counters.
J bypasses the ordinary worker's process-local general fit cache. F
retains it. Interpret J/F as the performance of these implementations
including that cost. The live counters describe completed replies.
Hard timeouts and worker losses remain in the stage totals. A fallback
rescue means a returned fit, which still needs independent qualification.

## Review boundary

The [reader](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/report.py) checks the schedule,
opening, capture digest, versions, count balances and denominators.
Only aggregates go into the review archive. Retain the capture, raw
solver receipts, audit records and logs privately on the workstation.
If an arm sees few actual calls or few qualifying programs, treat the
result as limited evidence. Neither an equal count nor a throughput
gain authorizes switching solvers. Keep the current policy pending
review of the trade-offs and explicit approval.
