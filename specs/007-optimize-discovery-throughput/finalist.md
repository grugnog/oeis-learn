# Phase 20 — Rust workers, pooled Wasmtime and Z3

**Keep this combination as the candidate.** Compare ordinary automatic
sizing with 2 fast, 12 solver and 14 check workers. Keep the existing
production manager, runtime, solver, worker policy, archive and monitoring
defaults. The [two-stage comparison](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-20-finalist)
has now finished. See the [results and next decision](results.md#phase-21--retained-state-and-shared-execution).
No further solver screen is needed.

## Phase 19 evidence

The [original protocol](solver-screen.md) ran at
`ab1650f48c041f8cb066edb2e0154bce66c248cb`. The uploaded archive had
SHA-256 `e9f337db315fae943ee4cc2a135e7ea5f7b854294f26963cd53bbe4704a045e7`.
The offline review verified all 17 stages on their first attempts, with
one sealed opening and balanced flows. Capture, solver replay and the live
windows took 16,647 s in total. The 15 measured windows covered 180,000
pages, 4,317,735 submissions and 4,314 seconds after excluding 1,200
startup pages each. We include the slowest releases in the measured rates.

The two columns of submissions per second follow forward and reverse order.
Remaining rates are the arithmetic means of the two windows. The extra A
at 888.93 submissions/s only measures reference spread, 2.81% across
three A windows. Qualification counts include repeated eligibility.

| Arm | Manager, Wasmtime, checks | Forward /s | Reverse /s | Updates /s | Cross audits /s | Eligible /s | First IDs in both windows combined |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A | Python, current, 12 | 898.36 | 914.19 | 9.65 | 38.79 | 4.56 | 9 |
| B | Rust, current, 12 | 979.27 | 1002.72 | 10.54 | 33.76 | 4.47 | 2 |
| E | Python, pooled, 12 | 941.91 | 933.14 | 9.98 | 41.86 | 4.75 | 7 |
| F | Rust, pooled, 12 | 1042.87 | 1016.54 | 10.96 | 38.32 | 4.96 | 4 |
| H | Rust, current, 14 | 1052.28 | 1041.74 | 11.08 | 34.26 | 4.68 | 7 |
| I | Rust, pooled, 14 | 1114.08 | 1128.65 | 11.85 | 38.85 | 5.11 | 7 |
| J | Rust, pooled, 12, cvc5 first | 1069.51 | 1073.41 | 11.34 | 34.73 | 4.71 | 6 |

Only J changed the general solver. Pooled execution also uses resolved
imports. All arms used 2 fast and 12 solver workers. Each window starts
from its own copy, so the same ID can appear in several windows.

I led both orders. Relative to A, submissions rose **24.01% and 23.46%**,
updates rose 23.45% and 22.34%, and eligible events per second rose
16.05% and 8.11%. Pending work changed by −9 and +16 jobs in I. I also
improved submissions by 6.83% and 11.03% over F and by 5.87% and 8.34%
over H. The measured I/A gain falls short of the 25% objective.

**Coverage is still a trade-off.** Eligible events per page fell 6.42%
and 12.44% against A. Cross audits per page fell 21.30% and 16.75%.
Faster page release nearly offset that change in cross audits per second
(−2.40%, +2.79%). The eight cross slots were full for 90.74% of
measured time. About one in 482 eligible events was a first ID
within its run. Only one of the 42 first IDs came from cross checks.
There is too little evidence for a discovery-rate conclusion or a policy
to suppress repeat submissions, skip checks or change queue capacity.
The [cache study](qualification-reuse.md) concerns work within an audit.
It leaves admission, conflict handling and publication intact.

## Solver decision

In the matched replay, both policies verified 264 of 3,991 assignments
on the requested subset. Each produced 51 full visible fits, of which
the **same 19** independently qualified. Among 267 cases that invoked
Z3 in the reference, seven qualified under both. Five full fits had
different constants. Both qualified one of those and rejected the same
other four. Each policy had zero unresolved cases and zero timeouts.
This sample shows why checking independent evidence matters more than
requiring identical constants in an exploratory comparison.

cvc5 made 267 calls, with 14 second attempts and two rescued fits.
Total solver replay service rose from 10.88 to 12.22 s. In the live
windows J reduced mean service per completed solver job by about 35%
and increased submissions by 2.55% and 5.59% against F. Eligible events
per second fell **6.56% and 3.53%**. The live request streams diverge.
J also had different cache and checking costs. Keep Z3. Neither a new
dependency nor a different binding policy is justified here.

The first J window contained the only unexplained loss among 2,671,688
solver exits. The other 202 worker failures were timeouts. Four
[CPU replays](solver-loss.md) covered 16,304 assignments without an
unexplained loss. The forced-failure controls verified deadline, abrupt
exit, replacement and peer accounting. Keep the existing failure and
retry behavior. The original private guest or host logs might distinguish
a crash from an interrupted connection. A fresh Z3 run cannot settle that
historical question.

## What the next run can establish

- **Sizing.** In I, check workers spent 89–90% of capacity assigned and
  61–62% in service. Solver workers were 44–46% assigned and 23–25% in
  service. Those window averages omit the consecutive queue, service and
  headroom samples behind the [startup decision](../../src/oeis_learn/autoscale.py).
  For a 32-thread host, the scaler starts at 2/12/12 with a total budget
  of 30. Two sustained check-pressure bursts followed by limited CPU
  headroom can produce 2/12/14 in a controlled test. The actual outcome
  could differ. Record every observation and compare the resulting
  allocation with I. Equal splits allow a repeatability check. If U
  settles elsewhere, check whether any speed difference accompanies
  changes in eligibility, saturation, failures or backlog. Retain
  automatic sizing unless repeated evidence supports a change and
  the maintainer approves it.
- **Pauses.** All 15 windows had a 19.69–20.98 s maximum release gap.
  [Local experiments](stalls.md) reproduced shorter collections and found
  whole-pool packing too expensive. Test the intersection with actual
  collection and coordinator spans during startup and steady state. If
  there is little overlap, check phase and thread time before attributing
  the delay to Python, workers or the device. Keep GC enabled.
- **Work and persistence.** Compare submissions, updates, published and
  eligible work per second and per page, queue changes, failures, waits,
  tested hits and cumulative worker SQL costs. Check save, continuation
  and fresh restart separately. Inspect both model version changes.
  Neither the smoke check nor the single U/I order replaces the paired
  unmodified control and routine save measurements under
  [FR-019](spec.md#functional-requirements). No training defaults change.

The [reader](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/report.py) retains Phase 16, 18 and
19 schedules for archive verification. Phase 20 retires the isolated
HIP panels, dedicated writer harness, unpooled indexed application option,
live J worker and its launch and capture paths. The standalone CPU solver
tools, paired qualification checks, ordinary and pooled controls, and
the Phase 18 comparison remain available. Use `cd7e17d70172` for the
original Phase 16 study and `ab1650f4` for the later experimental code.
