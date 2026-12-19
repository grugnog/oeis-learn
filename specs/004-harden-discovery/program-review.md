# Program review and fuel sensitivity

[Study decisions](results.md#current-coverage) · [Workstation evidence](workstation-results.md) · [Phase 12 trials](simplifier-exploration.md)

**Keep the original on a lost value, changed error or inconclusive comparison.**
Shortening programs removed duplicate targets and helped some genuine matches.
It also moved fuel boundaries in both directions. The approved configuration
for new programs remains 27 switches, 16 million fuel per input, 64 MiB and
full comparison. Old executable packages keep their own limits.

The CPU studies below use the G52 program archives and the two G84 pairs in
`OEIS-G84-review.pdf` and `OEIS-G84-programs-and-results.zip`. The latter
records engine `3382cf1a1c0f`, [the historical guest](research.md#evidence-available-before-implementation)
and seed 4052198. The G85 cases come from `OEIS-G84-rehearsal.pdf` and the
corresponding replay records. Catalog checks use the [pinned OEIS data](https://github.com/oeis/oeisdata/tree/57bbd254e161585873f56950ff19ba6dc4aeb66c)
from the OEIS Foundation under [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).

## How much shorter were the training targets?

The CPU study regrouped 230 evaluation and 259 previously held-back starts
from 47 IDs by ID and resulting structure. It simulated 4,096 draws per
split, counting the end token. The held-back starts had already been used
in earlier work. Accuracy measures a frozen writer predicting the supplied
target. Padded positions are means over 1,024 simulated held-back batches.

| Rules | Evaluation saving | Held-back saving | Distinct ID and structure pairs | Held-back accuracy | Padded positions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previous 12 | 0% | 0% | 489 | 67.70% | 1,504 |
| All 27 | 19.68% | 17.89% | 401 | 69.54% | 1,300 |
| Restricted 26 | 17.61% | 16.45% | 422 | 69.11% | 1,323 |
| Two additions | 6.65% | 5.24% | 470 | 68.12% | 1,491 |
| Three additions | 6.80% | 5.70% | 469 | 68.03% | 1,493 |
| Six additions | 8.18% | 6.50% | 466 | 66.45% | 1,471 |
| All 27 on loop-free programs, previous 12 on loops | 17.55% | 13.72% | 408 | 70.94% | 1,509 |
| All 27 on loop-free programs, three additions on loops | 18.12% | 14.46% | 407 | 70.84% | 1,498 |
| Restricted 26 on loop-free programs, three additions on loops | 16.37% | 13.63% | 427 | 70.78% | 1,487 |

Restricted 26 omits `control-literal`. The two additions are `empty-branch`
and `literal-neutral`, with the `strict-cost` guard. Three adds
`loop-liveness`. Six also adds `empty-loop`, `bounded-terms` and `copy-leaf`.
The final three policies recombine measurements after inspecting the results,
using the original program to decide whether it contains a loop.

All 489 stayed eligible with all switches. Of these, 365 shortened and none
grew. Their comparisons agreed over 2,108,751 positions. The 88 merges
spanned 30 IDs. All 37 merged groups had identical final constants within
each group. Eleven A000012 variants collapsed to `return 1` and seven
A000578 variants to `return n × n × n`. This removes arbitrary targets but
also removes possible starting points for edits. Relative sampling weights
change within an ID. The earlier original-program controls saved 21.19%
on 34 evaluation starts and only 6.02% on 13 held-back starts. Neither
token savings nor accuracy on rewritten targets establishes a training gain.

## Which changes failed?

A separate stress set contained 754 difficult historical loop cases. Each
test used **one recorded index** at 10 million fuel. New rejections count
losses absent with the previous 12. Dual exhaustion means neither returned
a value before the limit.

| Rule set | Rejected | New rejections | Dual exhaustion |
| --- | ---: | ---: | ---: |
| Previous 12 | 59 | 0 | 165 |
| All 27 | 40 | 16 | 73 |
| Restricted 26 | 42 | 12 | 85 |
| Two additions | 56 | 0 | 157 |
| Three additions | 40 | 0 | 120 |
| Six additions | 39 | 0 | 103 |

For example, three additions on loops retained 82 of the 88 merges while
avoiding all 16 new rejections here. That restriction also missed useful
loop rewrites such as A002061 below. A separate loop-free test covered
4,536 starts from 1,390 IDs. All 3,242 changed pairs agreed on 14 probes
each, with 41,338 equal integers and 4,050 equal errors. These finite
probes cannot replace full comparison.

### Binding and boundary checks

- On the 365 changed targets, 18 signed and boundary inputs yielded 5,453
  equal integers, 1,009 equal errors, 42 recoveries, 65 dual exhaustions
  and one rejection. At 2,147,483,647 the A002378 original exhausted fuel.
  Removing a loop exposed an overflowing increment. The checker correctly
  rejected that change beyond the published window.
- Three rewrites reordered parameter slots and three removed slots. A004972
  changed the order from `[3571, 3, -2]` to `[-2, 3571, 3]`. A158386
  dropped a multiplier fitted to one and A173267 an addend fitted to zero.
  Deliberately changing bindings while keeping a stale simplification
  produced **70 unequal integers in 2,052 probes**. Simplifying again at
  each new binding eliminated all 70. A new fit needs a fresh review.

## What did more fuel buy?

All 16 new rejections passed their **old failing index** at 12.5 million.
Replaying the same ordered input lists from the start gave a different
answer. Every lost value below was a fuel stop. Input hashes matched and
there were no unequal integers.

| Million fuel per input | Complete agreement | Lost value | Dual exhaustion | Positions attempted |
| ---: | ---: | ---: | ---: | ---: |
| 10 | 0 | 16 | 0 | 34,572 |
| 11 | 1 | 11 | 4 | 36,621 |
| 12.5 | 1 | 10 | 5 | 40,363 |
| 15 | 5 | 10 | 1 | 42,868 |
| 16 | 9 | 6 | 1 | 43,437 |
| 20 | 9 | 7 | 0 | 45,267 |
| 25 | 9 | 6 | 1 | 47,330 |

Nine originals already disagreed with OEIS. The other seven had exhausted
fuel. Reconstructing their four source files reproduced the archived
SHA-256 hashes exactly. Independent qualification of both versions at equal
limits gave the following first successes among the tested budgets.

| ID | Cases | Original matches at 10M | Proposed matches at 10M | First both qualify | Published terms |
| --- | ---: | ---: | ---: | ---: | ---: |
| A221882 | 1 | 2,893 | 2,856 | 11M | 3,000 |
| A198960 | 2 | 852 | 851 | 15M | 1,001 |
| A000042 | 2 | 770 | 766 | 16M | 1,000 |
| A002275 | 2 | 771 | 767 | 16M | 1,001 |

For A000042 both programs iterate `b ← 10b + 1` from zero. Removing an
explicit zero initializer still cost four matches at 10M. Comparing 16M
with 10M required 26% more positions across these 16 pairs.

### Separating fuel from simplification

Of 248 historical fuel-limited originals, 64 spanning 28 IDs had authenticated
terms and matching input hashes. This includes the seven cases above. Each
changed program received full comparison and fallback before independent
qualification. The figures count cases and distinct IDs in that order.

| Policy | 10M cases | 10M IDs | 16M cases | 16M IDs |
| --- | ---: | ---: | ---: | ---: |
| Original alone | 0 | 0 | 31 | 19 |
| Previous 12 | 0 | 0 | 36 | 20 |
| Three additions | 17 | 7 | 52 | 23 |
| All 27 | 27 | 13 | 57 | 26 |

At 16M the full set retained every qualification made by the previous 12.
Seven other pairs exhausted fuel together and used the original. These are
selected historical cases. They cannot be counted as fresh discoveries.

- **A024000** returns `1 − n`. With a checked bound and no unused accumulator
  updates, 556 matches became 1,001 at 10M. Increasing the original's limit
  to 16M alone reached only 705.
- **A002061** reduces `1 − (1 + (0 − b))` to `b`. Starting at one and adding
  `n − 1` on every iteration yields `1 + n(n − 1)`. All 27 reached 10,001
  terms at 10M. Three additions reached 8,101 even at 16M.

The four balanced 24-program CPU trials produced median reviews/s of 4.31
for the previous 12, 3.55 for three additions, 2.65 for three on loops
with all 27 elsewhere and 2.36 for all 27. Across the 64 difficult cases
summed worker time rose from 663.3 to 996.5 s. Four processes shared the CPU
and each ran 10M before 16M with exact reuse. Only 26,307 of 12,128,610
G52 qualification stops involved fuel (0.22%). Neither the selected timing
nor this historical fraction determines the cost for regular HIP training.

## What the returned programs computed

### G84 history at 10M

The review supplied both inconclusive pairs and no successful G84 pair
bodies. The local replay verified the input hashes and used the same guest.
Both originals and proposals already disagreed with OEIS after 20 matching
terms. Their later fuel stops did not cause these errors.

| ID and audit prefix | Tokens | First shared fuel stop | First OEIS mismatch in both programs | First tested budget with 10,001 equal integers |
| --- | ---: | ---: | --- | ---: |
| A055644 `000000f36f47` | 36 → 35 | 4,096 | At 20 both returned 20 instead of 100 | 25M |
| A322357 `0000128ff71f` | 47 → 25 | 6,681 | At 21 both returned 1 instead of 3 | 20M |

- A055644 reads the bound once before loop entry. Replacing a local holding
  the index with the index itself preserves the checked conversion. Later
  writes cannot affect the bound. Both return the index and miss the base-20
  encoding. Both still stopped at 6,589 under 16M.
- A322357 starts with zero locals, so the initializer tests `n + 0 + 0 < n`
  and selects zero. Dropping it leaves the recurrence
  `b(0) = 0, b(k+1) = 1 + (2 − b(k)) × b(k)`, alternating one and two.
  The proposal recovered 1,253 values before the shared 10M stop. At 16M
  it had 8,582 equal integers and 1,419 recoveries. The catalog checks used
  all 59 and 105 pinned main-list terms respectively.

### Private G85 rehearsal at 16M

All four inconclusive audits reproduced exactly on CPU, including the
ordered inputs, packages, parameter mapping and 2,444 recovered values
before the shared stops. A separate diagnostic at 32M produced 40,002
equal integers across the four windows. The last two use the same program
pair on overlapping inputs. Neither a higher diagnostic limit nor an equal
value changes the recorded fallback.

| ID and audit prefix | Tokens | First shared fuel stop | Recoveries at 16M | Equal integers at 32M | Catalog check |
| --- | ---: | ---: | ---: | ---: | --- |
| A028310 `514e2f016494` | 61 → 56 | 7,042 | 1,197 | 10,001 | All 10,001 match at 32M |
| A346418 `cf342583e0f9` | 62 → 38 | 5,713 | 109 | 10,000 | At 30 returned 1 instead of 2 |
| A276183 `6cf527ae5cee` | 40 → 32 | 9,931 | 569 | 10,001 | At 22 returned 0 instead of 1 |
| A280815 `0081f66e1ef0` | 40 → 32 | 9,931 | 569 | 10,000 | At 21 returned 0 instead of 1 |

A028310 returns one at zero and the index thereafter. An unused loop
calculation still consumes fuel. Its reconstructed source matched the
pinned file hash. A346418 returns one despite an unused recurrence. Both
remaining programs multiply an initially zero accumulator by 11. The pinned
prefixes establish all three mismatches in the originals and proposals.
Eliminating unused calculations or proving an invariant zero could help
execution if checked bounds, traps and live state are preserved.

Several different programs target A028310. In the [G52 qualification test](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/tests/test_g52_qualification.py)
history `9e7d5025` recovered 993 values. The earlier lineage lookup found
a different pair, history `9c26da09`, with 1,809 recoveries. Both covered
10,001 inputs. The 1,197 above belongs to a third audit.
