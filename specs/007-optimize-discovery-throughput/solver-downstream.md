# What happens after a solver answer? (T263)

**Keep the reference in training.** With 100 ms of cvc5 before Z3,
the same 51 assigned requests reached the direct audit queue. Seven
would send a different binding for independent qualification. The new
partial fit and changed edit parents could also affect the next search steps.
Lower aggregate solver time alone cannot establish a discovery gain.

[Original CPU comparison](solver-results.md) · [Decision rule](contracts/solver.md) · [Offline replay](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/solver/downstream.py)

## Evidence and controls

The input was the [Phase 17 visible export and sealed CPU receipts](solver-results.md#provenance-and-protocol)
from study `750540e469f415adcbf6f5056a1f1a70c34f8217a882096e8763c1a4034f427a`.
We read the two policies in **both existing passes**. Policy order
reversed in pass 2. Request order remained fixed. Each arm had its own
engine history across all 6,098 parameterized requests, including
hypothetical fits on 58 capacity skips. We excluded those skips from
downstream decisions and kept the 2,424 unparameterized requests,
archive and calibration sample outside the study.

- The primary panel contains all **4,076 original solver assignments**,
  including 1,575 captured retries. The context check adds the 1,964
  requests settled on the fast path. The panels overlap.
- We reconciled input digests, both policy plans, ordered batches and
  aggregate safety and outcome records. For each verified binding we
  [re-executed](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/trial_fitting.py) the visible positions,
  checked selected exact matches and the full-match flag, then ran the
  [visible worker](../../src/oeis_learn/workers.py). We validated the
  frozen executable for every resulting direct audit request. Both
  orders passed. An audit request still needs its own independent
  qualification.
- We fed terminal answers in export order to
  [`Run.accept_results`](../../src/oeis_learn/run.py) with separate empty
  parent pools, best counts and random generators seeded at 731. Timeouts
  left no answer. Each fit got its visible result immediately. We recorded
  the retry decisions without running new fits. Captured retries retained
  their recorded subsets, even if a replayed answer would have prevented
  the retry. This keeps the same denominators after decisions diverge.

## Verified effects on recorded requests

Both orders gave these counts. Numbers separated by a slash compare
reference with cvc5 first.

| Result | Assigned | With fast completions |
| --- | ---: | ---: |
| Requests | 4,076 | 6,040 |
| Verified on selected terms | 261 / 262 | 336 / 337 |
| Direct audit requests | 51 / 51 | 78 / 78 |
| Shared fits with different bindings | 83 | 83 |
| Changed bindings among direct audit requests | 7 | 7 |
| Changed visible match masks | 5 | 5 |

The candidate added one partial on a captured retry, matching just the
two selected positions out of 20. Across the 83 alternate bindings,
four gained exact matches, 79 tied and none lost any. The exact error
ratio improved on 47, worsened on 13 and tied on 23. One changed mask
therefore kept the same count while matching different positions.

## Modeled retries and edits

The export omits the opening RNG state, draws for other operations and
the optional fixed retry position for a loop refinement. We used the
ordinary random subset branch for every eligible full failure. This is
a controlled comparison of the actual decision code. It cannot reconstruct
the subsets drawn on the workstation. A captured retry flag records an
incoming request. An eligible failure in this replay creates a hypothetical
new request. Their counts need not agree.

| Paired observation, identical in both orders | Assigned | With fast completions |
| --- | ---: | ---: |
| Replay retry decisions per arm | 1,537 | 2,383 |
| Newly eligible / no longer eligible | 1 / 1 | 1 / 1 |
| Different subsets on common decisions | 106 of 1,536 | 218 of 2,382 |
| Requests after which RNG states differed | 299 | 566 |
| Entries with edit parents, reference / candidate | 241 / 242 | 300 / 301 |
| Different winning parents on common entries | 77 | 76 |
| Different ordered parent choices | 79 | 79 |
| Different parent selected for edit | 78 | 76 |
| Different edited structures returned | 1 of 241 | 1 of 300 |

A late cvc5 proof discarded under the 100 ms limit removed one retry.
An inconsistency on a full request where the reference timed out added
another later in the stream. The random states diverged temporarily.
They coincided at the end of the fixed stream and again after edits.

We asked `Run.edit_proposals` for one edit per common entry in first
request order, continuing the two random streams. We compared the chosen
parent's structure and binding, then the returned edit. A new binding
can leave the template unchanged. The edit operation was the same for
every pair. The one additional entry with a parent was outside this
paired draw. No edit was fitted or fed back into the stream.

## Recorded service and modeled queues

The original single-worker receipts include transport, fast checking,
general attempts and late work under one 30-second started deadline.
They show **three watchdog kills** per reference pass. The candidate
had **one kill and one cooperative timeout** per pass. We charged a
retired seat its measured kill and the next raw row's worker launch
exactly once, including launches on requests outside the assigned panel.
Initial worker setup, final close and separate verification work are
outside this warm solver queue. The service totals remain measured CPU
replay wall times.

| Assigned cost in seconds, pass 1 / pass 2 | Reference | cvc5 first |
| --- | ---: | ---: |
| Summed service | 107.23 / 107.56 | 46.00 / 46.34 |
| Retirement plus replacement | 0.449 / 0.482 | 0.169 / 0.156 |
| Service omitting four long pairs | 7.22 / 7.24 | 5.41 / 5.62 |
| Total elapsed including setup, checks and retirement | 108.159 / 108.543 | 46.633 / 46.977 |
| Total measured CPU including owner and subprocess | 107.720 / 108.084 | 46.417 / 46.733 |

The last two rows come from `assigned_cost` on the original 4,076
assignments. Each includes startup and retirement charged to those
requests. The [replay](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/solver/replay.py) measures
monotonic elapsed time, owner process CPU and child CPU, including
resource usage on reaping a killed child. The single-worker study was
pinned to virtual CPU 2. Across these four totals, CPU was 99.48–99.59%
of elapsed time. Both clocks show a large reduction on this cohort.
The [new VM checks](writer-results.md#independent-check-of-timing-noise)
show that both clocks can slow together. The old receipts lack
contemporaneous steal and throttle samples. They cannot rule out
a scheduling delay changing a deadline or a different result on the
workstation. Four expensive requests account for most of the saving.

We modeled FIFO arrivals on 12 warm solver seats with fixed service
and outcomes. Waiting consumes none of the started-fit limit. The
[short HIP study](short-results.md#reliability-and-scope) recorded
3,023,402 solver exits over 4,973 measured seconds. We used that rate
as a scale for even arrivals 1.645 ms apart and batches of 16 every
26.317 ms. Sixteen approximates 4,076 assignments across 256 pages.
The all-at-once burst stresses the queue. For the last row we removed
the same four pairs with more than one second of reference service
in each pass, as in the [prior sensitivity check](solver-results.md#a-small-number-of-expensive-requests).

| Arrival model | Reference p95 wait ms | cvc5 first p95 wait ms | Reference drain s | cvc5 first drain s |
| --- | ---: | ---: | ---: | ---: |
| Even | 0 / 0 | 0 / 0 | 30.931 / 30.923 | 30.878 / 30.862 |
| Groups of 16 | 0.290 / 0.285 | 0.207 / 0.205 | 30.913 / 30.918 | 30.860 / 30.844 |
| Burst | 647 / 653 | 490 / 496 | 30.324 / 30.320 | 30.254 / 30.239 |
| Burst omitting four pairs | 437 / 429 | 384 / 383 | 0.990 / 0.989 | 0.863 / 1.008 |

Drain spans the first arrival through the last seat becoming available.
With even arrivals the maximum wait was zero. A common watchdog expiry
kept both drains near 30 seconds. Without the four long pairs the burst
median wait **increased** from 199 / 205 ms to 248 / 247 ms despite
lower p95 waits. Concurrent throughput cannot be inferred from summed
service savings.

The projection excludes arrival and completion timestamps, parent
request IDs, worker placement, outstanding queues and private search
state. This model cannot infer capacity skips or recovery, requeued
siblings, engine history under parallel dispatch or changes to deadlines
under load. The decision replay also lacks the original parents, pending
audits, donor and novelty histories, cross-target index, hidden terms,
learner and checkpoint. It cannot measure published admissions, training,
restart, or the discovery trajectory after changed decisions. Those
require a separate [matched private comparison](contracts/solver.md#downstream-decisions)
and approval before adoption.

## Reproduce on CPU

Use the [Phase 17 environment and completed study](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#run-the-cpu-study-where-the-export-is-available)
with the same export, private batch directories and ordinary Python
dependencies including Torch. Run from the checkout root. The command
reads the study without modifying it or starting a solver.

```bash
python -m pytest -q tests/test_solver_downstream.py
python -m assessment.solver.downstream ~/solver-007-visible.zip ~/comparison-007
```

Standard output contains aggregates. Decision pairs are ordered
reference then cvc5 first. Queue records use nanoseconds. Keep the
inputs, bindings and per-request receipts private.
