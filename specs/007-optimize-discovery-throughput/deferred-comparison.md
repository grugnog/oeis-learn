# Phase 21 — Should a failed qualification cancel simplification?

**Phase 21 kept the full comparison.** Checking the original first added work.
Skipping comparisons on a wrong integer saved executions in a private
stress test, but changed the saved program for every skipped case and
would hide some rewrite regressions. Neither shortcut shipped. See the
[later decision](#post-profile-policy) on skipping equivalence testing.

## Two different questions

[Comparison](../../crates/oeis-core/src/comparison.rs) asks whether a
proposed rewrite preserves the original, including resource failures.
[Qualification](../../crates/oeis-core/src/score.rs) asks whether the
selected program matches published terms. Only the latter can give
credit. A comparison can continue over additional inputs for an explicitly
infinite domain after qualification would have stopped.

- If the original returns a **wrong integer** on a published index,
  a replacement that changes that integer must be rejected. A replacement
  that preserves it cannot qualify either. This settles eligibility under
  the current rules for a fixed, authenticated source. It leaves the
  choice of executable, trace, comparison disposition and alerts unresolved.
- If the original **exhausts fuel**, the replacement may recover the value.
  In the historical 10-million-fuel control, the original matched 20 zeros
  then exhausted fuel at index 100,000. The `control-literal` rewrite
  returned zero there. Full comparison recorded an improvement and the
  replacement qualified on all 21 terms. Rejecting every failed original
  would lose a solution.
- In the [supplemental regression test](../../tests/test_comparison_rates.py),
  both programs fail on published index 20. They first disagree with
  each other on index 27, after the 25 published terms. Full comparison
  still rejects the planted regression and keeps the original. Returning
  at the first mismatch would miss that regression.

## CPU experiment

Use the Phase 20 trial wheel with the pooled Rust runtime, 32 indexed
programs, resolved imports and the normal execution limits. The native
sources are identical at `ab1650f4` and `24b99d12`. Run the real
[`audit_job`](../../src/oeis_learn/workers.py) on eight private entries
twice, reopening the same tested store between passes. Each arm starts
with an empty store and a fresh catalog reader against one immutable
fixture. Clear the runtime's indexed answers before each job to isolate
reuse within an audit. Compare three paths on actual comparison misses.

1. **Current** compares the original and proposed rewrite, then qualifies
   the selected executable.
2. **Check first** additionally checks the original with the native
   qualifier before comparing. Preserve the independent final check.
3. **Skip on mismatch** does the same preliminary check. Only on a wrong
   integer, record an unchecked pair privately, keep the original and check
   it independently. Never publish or train on this experimental output.

Every program returns `index + 0` and simplifies to `index`. All match
20 visible terms. Use zero-based mismatch positions. Increment just the
expected value at that position. The cases are intentionally rich in
costly negative outcomes.

| Original indices | Domain | First mismatch |
| --- | --- | --- |
| −19 through 80 | Unknown | 20 |
| −150 through 147 by 3 | Unknown | 80 |
| 0 through 10,000 | Unknown | 20 |
| −5 through 9,995 | Unknown | 10,000 |
| 0 through 79, two entries | Infinite | 20 and 79 |
| −11 through 88 | Unknown | None |
| −40 through 39 | Infinite | None |

Two control passes reproduced all evidence. Check first produced identical
evidence, including the comparison trace and qualification. Skip on
mismatch agreed on all 16 qualification results, including four eligible
events, and changed the selected executable on 12. The study also checked
the [11 admission fixtures and adverse pairs](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/admission_cases.py).
An initial test using separately created catalog files correctly saw
different source stamps. The matched study shares one immutable catalog
and checks the stamps too.

| Both passes combined | Current | Check first | Skip on mismatch |
| --- | ---: | ---: | ---: |
| Fresh / reused / unchecked pairs | 8 / 8 / 0 | 8 / 8 / 0 | 2 / 2 / 12 |
| Fresh comparison positions | 50,305 | 50,305 | 10,101 |
| Extra preliminary positions | 0 | 10,405 | 20,630 |
| Indexed executions on first pass | 100,610 | 100,610 | 30,427 |
| Indexed executions on repeat | 0 | 0 | 10,225 |
| Tested-store SELECT / INSERT statements | 36 / 18 | 36 / 18 | 36 / 12 |

The indexed cache already supplies the selected program's values to
the independent verifier. Checking first with full coverage added
10,405 indexed hits without saving any executions. Unchecked pairs
have no completed comparison to reuse. The speculative check ran
again for those six entries on reopening. Statement counts come from
separate traced checks after opening the tested store. They exclude
catalog queries, including the additional preliminary reads.

Run six complete blocks pinned to one logical CPU on the shared VM,
alternating the order above and its reverse. Include store creation,
reopening, the audit calls and close. Exclude fixture setup, worker
transport and publication. Turn SQL tracing off for timings.

| Median seconds for both passes | Wall | Calling thread CPU | Median paired wall reduction | Range of paired reductions |
| --- | ---: | ---: | ---: | ---: |
| Current | 5.115 | 4.974 | — | — |
| Check first | 4.698 | 4.600 | 4.5% | −5.1% to 28.1% |
| Skip on mismatch | 2.235 | 2.193 | 57.1% | 36.0% to 62.7% |

The control's wall range was 38.8% of its median. Checking first shows
no reliable gain. Skipping saved work on cold failures at the cost of
repeat work and different evidence. These fixtures cannot estimate the
rate of early failures among actual comparison misses. They establish
neither a throughput gain nor a reason for a HIP run.

## Decision

Phase 21 discarded both experimental paths and kept full comparison
with exact reuse and shared execution. At the time, FR-006 and draft 1
of the constitution required full coverage. The trial did not establish
the rule-specific trust, detection delay or end-to-end benefit needed
to reduce that coverage. None of its private outputs entered an archive,
training, search or a shared cache.

## Post-profile policy

The maintainer requested that ordinary training spend its check capacity
on independent qualification of the selected program. The learner still
saves both versions, their bindings and the rewrite trace. It marks changed
pairs as `unchecked` and makes no claim about their equivalence. Testing
simplifier changes with `--compare-rewrites` restores full comparison before
qualification. [FR-006](spec.md#what-must-remain-true) and the
[proposed draft amendment](../../.specify/memory/constitution.md#evidence-for-a-simplified-program)
record this policy change. The [short solver profile](results.md#short-solver-profile)
ran with comparisons off. It did not isolate their effect on throughput or yield.

This changes which solutions can be found. In the [A361374 regression
fixture](../../tests/test_rewrite_failures.py) the original returns a
value at index 1979 but the simplified version exhausts fuel. The default
declines that candidate. Comparison mode catches the regression and the
original qualifies. The frequency of such losses in training is unknown.
Ordinary runs cannot detect disagreements on supplemental inputs.

For the next launch, set `OEIS_COMPARE_REWRITES=1` to restore comparison
and `OEIS_SOLVER_FIT_SECONDS=30` to restore the earlier solver deadline.
The CLI equivalents are `--compare-rewrites --solver-fit-seconds 30`.
Prior evidence keeps its original policy. Changing settings cannot
recover past missed solutions or retroactively verify an unchecked pair.
Use the saved lineage to investigate suspect rules and requalify affected
programs before trusting them again.
