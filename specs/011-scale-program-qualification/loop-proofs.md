# Loop elimination and comparison evidence

**Keep v6.** Ordinary discovery and pre-fit search keep their
existing inventories. The three names below select an explicit
`typed-rewrite/v7` trial in the native normalizer. Each supplies a proof to
the existing deletion rules. No fitted value becomes a writer literal.

## Obligations

[Lowering](../../crates/oeis-core/src/lowering.rs) evaluates a loop's
control expression once into a private temporary **before** writing zero
to the counter. The unsigned test executes the body only below that
temporary. [Type checking](../../crates/oeis-core/src/language.rs) rejects
any assignment or nested loop reusing an active counter. With M = 2³¹ − 1,
a successful bound B belongs to [0,M]. The implicit step k → k+1 therefore
never wraps. On every normal exit the counter is B, including zero trips.

* `loop-counter` restricts the active counter to [0,B−1] inside the
  body. If B is unknown use M as its upper bound. At B = 0 the body is
  unreachable. A checked increment is total only below M. An explicit
  second increment requires an independent upper bound for the first.
  Carry outer facts into nested bodies. Discard body facts on exit.
* `loop-range` uses the exact current fitted values and typed controls.
  Propagate finite intervals across conversions, addition, subtraction,
  multiplication and the union of both arms of a select. Unknown bigint
  range leaves control conversion unproved. Prove every intermediate
  conversion and increment separately. An eager select evaluates its
  test and both operands. A statement branch evaluates its test and only
  the chosen block. Preserve every potentially failing evaluation on
  its original path.
* `loop-bound` can reuse normal completion of a structurally identical
  bound in its body. Require stable operands. No mutable local read is
  permitted, including a pre-reset read of that loop's own counter. This
  rule cannot prove the original bound total before the loop.

Backward demand starts at the return expression. Each retained assignment
kills the previous target and adds its operands. A dead assignment still
demands every operand unless the complete expression is proven total.
Join both branch inputs. Join live exits with loop-carried reads, iterating
over the entire tree until every back edge is stable before deleting
anything. Include zero trips except at a known one trip, and no back edge
at literal zero or one. Crossing the reset kills the incoming counter
before adding reads of the bound. Empty body elimination keeps a single
assignment of that bound if the exit value is live or its evaluation can
fail. Any remaining possible trap keeps the relevant calculation.

The proof concerns successful integers and language errors. A different
amount of allocation, local setup, literal loading or work may change an
execution limit. Compare the **final bound programs** at equal budgets.
Keep both original and proposed bindings, ordered rule trace and version,
source window, first witness and all effect counts. Reject semantic
changes and lost returns. Retain the original on any unresolved comparison.
A higher-budget diagnostic never replaces the first observations.

## Registered local comparison

The unit for the generated panel is one source family with one surviving
polynomial, all four bindings, its entire signed source and all arms.
[Generator and replay](../../tests/fixtures/loop_study.py) use seed 511 and
the [registered partition](trials.md). Freeze the three v7 rules and test
each separately and jointly against the same original and v6 inventory.
Every 64-position window includes the invalid signed start, later successes,
gaps and end. Keep changes of binding within the same family. Retain useful
live recurrences, eager conversion traps, lazy branches and nested bodies.
Zero accepted semantic differences or lost returns are mandatory. Hold
unresolved comparisons on the original. Keep v6 pending independent review.

Keep the 26 direct and 48 inherited captured discarded loops as **known
controls**. Recompile the selected bindings with the local guest and replay
all 31 stress indices, then compare both sides at 64 M fuel wherever a
changed package met a resource limit at 16 M. These are supplemental
comparisons. They cannot authorize a rewrite for missing source files.

Use the same 74 controls in five paired CPU series. Compare v6 against v6,
each individual addition, then all three. Use six alternating pairs per
series per [order contract](contracts/measurements.md#controls-and-ordering).
Time a complete synchronous direct-policy offer, through worker returns,
publication and feedback. Repeat the offers with new occurrence IDs on
the same archive. Exclude setup, import and archive creation. Include all
32 pairs of a deliberately shared recipient, including short and sparse
indices up to 1,024. This estimates service on discarded-loop controls,
not the prevalence of these cases or the speed of a live run. Look for a
10% or larger cold cost reduction beyond same-build variation with no lost
returns. A close or noisy result cannot justify enabling the rules.

The unscored all-74 v6 preflight reached 58 owners, 1,856 guest calls
and 455,767,165 fuel, with all offers delivered and no pending checks.
Before any timing comparison, reduce the balanced timing series to the
first six pre-existing work IDs in each capture list for the local budget.
Keep all 74 for correctness. The smaller series has limited power,
especially for rules with few applicable inputs.

## Correctness results

Use `PYTHONPATH=tests:src python -m fixtures.loop_study dev` and repeat
with `holdout` or `control --capture evaluation.zip`. The CPU replay
recompiled both sides on the same local guest. Normalize the original
with each arm. Compare every position, even after an early trap. Reuse
answers only for byte-identical packages in the same window. Keep the
two named positive recipients out of the independent family counts.

The generated development windows had 3,224 equal values and 872 matching
invalid operations per arm. Holdout had 806 and 218. Every position agreed
in all arms. Table cells count families with a **different final package
from v6**, followed by the number of changed bindings. The different
number of affected bindings across rules illustrates why refits must
re-establish a bound proof.

| Panel | Families | Bindings | Counter | Range | Bound | Together |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Development | 16 | 64 | 2 / 8 | 2 / 2 | 2 / 8 | 6 / 18 |
| Holdout | 4 | 16 | 1 / 4 | 1 / 1 | 1 / 4 | 3 / 9 |

The captured controls have 463 equal values and 130 matching invalid
operations in direct, 883 and 240 in inherited. Other outcomes follow.
Each row uses the exact original selected for that work ID, including
any historical simplifications. “Changed” is incremental to current v6.
All rows share one identity return pattern, so they are dependent.

| Capture | Arm | Changed | 16 M recovered | 16 M dual | 64 M equal | 64 M recovered | 64 M dual |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct | v6 | 0 | 0 | 213 | — | — | — |
| Direct | Counter | 11 | 88 | 125 | 28 | 60 | 0 |
| Direct | Range | 11 | 91 | 122 | 23 | 68 | 0 |
| Direct | Bound | 3 | 26 | 187 | 5 | 21 | 0 |
| Direct | Together | 26 | 213 | 0 | 57 | 156 | 0 |
| Inherited | v6 | 0 | 42 | 323 | 42 | 41 | 77 |
| Inherited | Counter | 25 | 226 | 139 | 79 | 161 | 33 |
| Inherited | Range | 15 | 163 | 202 | 60 | 130 | 44 |
| Inherited | Bound | 0 | 42 | 323 | 42 | 41 | 77 |
| Inherited | Together | 41 | 357 | 8 | 97 | 260 | 0 |

Both 16 M and 64 M had zero semantic changes, newly hidden language
errors and lost returns. The 64 M columns cover affected positions only
when the final package differed from the original. In the combined arm
the eight dual exhaustions are on identical packages. Keep those limits
unresolved. Out of 570 combined recoveries, 154 now agree numerically
at 64 M. The remaining 416 still depend on the budget. A recovery at
one fuel setting does not prove unlimited semantic equivalence.

### Long positive control

Reproduce with `PYTHONPATH=tests:src python -m fixtures.loop_study long
--capture evaluation.zip --sources panel.zip`. The driver checks both
source digests, the selected binding and the guest. Its default original
prefix ends at exclusive offset 66,048. Use `--reference-stop 500001` for
an exhaustive empirical run of the original. Each output block reports
observed outcomes only, separately from the induction below.

Direct work 1352 selected its original. Recompile locally with guest
`df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
Counter alone and together gave the same single checked conversion and
identity return. The other arms preserved the package. The input digests
for A000027 and A001477 matched their manifest. Every ordered row was
exactly (n,n), with n respectively 1…500000 and 0…500000. The simplified
program returned n for **every** unique input at 16 M. Both programs ran
on the complete prefix 0…66047. The first 7,455 values agreed. The
next 58,593 original calls exhausted fuel. An additional 84 paired probes
at 65,536, 500,000, adjacent 65,536-block boundaries and 64 indices
sampled without replacement by Python Random(511) in [65536,500000]
all had original-only fuel exhaustion. These are recipient controls.
The full original proposal source is unavailable.

For the remainder the original limit is **inferred**, separately from
those observations, by the following argument specific to this package
and guest.

1. In [run_input](../../crates/oeis-core/src/runtime.rs) each input has
   a new store with equal fuel, literals and memory. Every n in
   [65536,500000] uses three positive-magnitude bytes and positive sign.
   The [guest](../../crates/oeis-bigint-guest/src/lib.rs) checks the same
   byte count and nonzero top byte. The pinned dashu-int 0.6.2
   `Repr::from_le_bytes` uses its inline double-word branch for three
   bytes. All these values convert to u32 and are below the signed limit.
   The transfer and conversion paths are identical. Only the contents
   of the immutable input, its bytes and the private loop bound differ.
2. The original starts b = 1. At k the body sets
   b = (k + 1) + (1 + [k < 2] + 1 + 1 − b).
   Neither the body nor its operands read n. For k below 65,536
   the loop test takes the same edge for all these bounds. By induction
   the guest calls, arena growth, outcomes, counter and metered work on
   this prefix are identical outside the unused input and bound.
3. To rule out exhaustion during output, a disposable diagnostic copy
   replaced only the post-loop `local.get $index` with `i32.const -6`
   at equal instruction width. This makes the host stop before
   serialization. With **32 M** fuel it reached the diagnostic invalid
   return for n = 1 and still exhausted at 65,536 and 500,000. Thus the
   unchanged loop prefix alone exhausts 16 M before a return. This copy
   never entered admission, qualification or a comparison receipt.

No inferred outcome supplies publication evidence. This reasoning
cannot be applied to loops reading the input in the body, other byte
widths or another budget without a separate proof.

### Rollback

The [fault fixture](../../tests/test_rewrite_failures.py) introduced
a wrong return at the final position after an earlier valid publication.
A fresh full comparison rejected the trial, quarantined its trace and
withdrew support. A previously sampled ticket could no longer commit.
After saving, the disabled rule stayed disabled. One original repair
completed and a repeated poll dispatched none. Separate historical
fixtures preserve alternate suppliers. Ordered trace changes miss the
comparison cache. An inherited guarded check still completes under a
direct restart while the new direct occurrence remains unchecked.

## Whole-worker comparison

Run `PYTHONPATH=tests:src python -m fixtures.loop_study timing --capture evaluation.zip`
and repeat with `--blocks 4`. The first six pairs gave a cold ratio of
0.369 for all three rules. Warm order medians differed sharply at 0.700
and 1.168. An additional four pairs per contrast retained the same order
balance, settings and workload. Both series include a separate warmup
and both contribute to the ten-pair summary. No leg was trimmed.

The main block on Xeon Platinum 8573C under a four-CPU quota took 51.10 s
including setup, with 36.17 user and 7.69 system seconds. Peak RSS was
228,216 KiB. No throttling was reported. Host steal counters advanced
and one-minute load went from 1.14 to 1.28. The extension block took
about 38 s. Both use a synchronous single-process CPU release worker.

The table counts physical work in each cold leg. All twelve occurrences
were delivered on each leg, with no pending checks or audits. Every
selected binding here matched the same identity recipient. Convergence
to fewer selected shapes reduced offers, verdicts and guest work.
Reoffering the twelve originals added no guest calls, slices or verdicts.
The work counts are identical across repetitions of each setting.

| Rules added | Guest calls and checked pairs | Fuel | New verdicts and offers | Slices | Page bytes written |
| --- | ---: | ---: | ---: | ---: | ---: |
| None | 384 | 91,020,263 | 12 | 24 | 32,760 |
| Counter | 256 | 52,133,690 | 8 | 16 | 21,840 |
| Range | 288 | 46,740,591 | 9 | 18 | 24,570 |
| Bound | 384 | 91,020,263 | 12 | 24 | 32,760 |
| Together | 96 | 246,296 | 3 | 6 | 8,190 |

### Paired elapsed and process costs

A is v6 and B adds the indicated rule. Report the median natural log of
paired B/A, its exponential and the latter's interval from ranks 25 and
975 of 1,000 resampled paired medians using Random(511). AB and BA show
the five-pair order subsets. The final column uses process CPU instead
of elapsed time. The resampling unit is the entire pair of runs.

| Contrast | State | Median ms A / B | Log ratio | Ratio | 95% interval | AB / BA | CPU ratio |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| A/A | Cold | 567.0 / 644.5 | 0.126 | 1.135 | 0.958–1.508 | 1.508 / 1.003 | 1.134 |
| Counter | Cold | 537.1 / 411.6 | −0.263 | 0.768 | 0.650–0.885 | 0.729 / 0.775 | 0.776 |
| Range | Cold | 544.6 / 467.3 | −0.168 | 0.846 | 0.651–0.905 | 0.842 / 0.849 | 0.840 |
| Bound | Cold | 605.2 / 581.2 | −0.021 | 0.979 | 0.906–1.071 | 1.047 / 0.963 | 0.955 |
| Together | Cold | 594.3 / 205.8 | −1.012 | 0.363 | 0.332–0.404 | 0.358 / 0.370 | 0.385 |
| A/A | Warm | 103.3 / 112.7 | −0.017 | 0.983 | 0.870–1.455 | 1.028 / 0.939 | 0.980 |
| Counter | Warm | 103.2 / 107.3 | 0.105 | 1.110 | 0.880–1.863 | 1.352 / 1.038 | 1.108 |
| Range | Warm | 99.9 / 89.6 | −0.143 | 0.867 | 0.662–0.928 | 0.887 / 0.815 | 0.862 |
| Bound | Warm | 103.0 / 111.7 | 0.061 | 1.063 | 0.961–1.417 | 1.101 / 0.983 | 1.063 |
| Together | Warm | 100.8 / 74.1 | −0.364 | 0.695 | 0.672–1.054 | 0.690 / 0.736 | 0.695 |

The joint cold effect on these controls exceeds the same-build drift in
either direction. The bound rule alone showed no physical saving on this
sample. The warm comparison remains sensitive to variation, with an
observed range-arm leg of 384 ms and a duplicate cold leg of 1,025 ms.
The single shared target, deliberately selected slow programs, noisy
A/A and existing missing sources preclude general speed or coverage
claims. Keep the trial off by default pending independent proof review
and representative workloads.

## Independent static review (T037)

I found no value or language-error counterexample in the three v7 rules.
I checked the following against the typed parser and WASM lowering.

* [LoopFacts and pruning](../../crates/oeis-core/src/simplify/locals.rs)
  traverse loops in the same reverse order. Starting from empty back-edge
  sets, each transfer is monotone over finitely many locals. The scan
  includes fallible dead stores and both branch inputs. At the reset it
  kills the old counter **before** adding bound reads. A replacement
  assignment evaluates that bound against the old locals and writes the
  exact exit value, including zero.
* [LoopScope](../../crates/oeis-core/src/simplify/casts.rs) adds the
  counter only inside its body. At B = M the last implicit step and one
  explicit increment both reach M safely. A second explicit increment
  can fail there. Range endpoints lie in [−M,M], so even their products
  fit in i64. Each fit supplies fresh bounds. `loop-bound` reuses only
  structurally identical bounds without local reads. The recursive check
  covers all three eager `select` operands. Dropping a lazy `if` with
  two empty blocks still requires a total test.
* Explicit increment overflow returns −6 immediately. The
  [guest](../../crates/oeis-bigint-guest/src/lib.rs) records conversion
  failures in a sticky status checked after computation. Fuel can run
  out first. [FullWindow](../../crates/oeis-core/src/comparison.rs)
  records obscured errors separately and treats dual exhaustion as
  inconclusive.

I inspected the [boundary and seeded tests](../../crates/oeis-core/tests/simplification.rs)
and recounted saved results without rerunning them. Each arm had 5,120
matching generated outcomes. The combined capture arm had 570 recoveries
at 16 M fuel (v6 had 42) and eight unresolved dual limits. Missing source
windows and inferred long-control outcomes still preclude adoption.
Keep v6 as the default.
