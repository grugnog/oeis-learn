# Evidence for the design

2026-12-24 · [Research decisions](research.md) · [Plan](plan.md)

These are descriptive observations and local feasibility tests. The deployed
learner still used the earlier capped policy. **No number below is a target,
a sample-size requirement or an estimate of verified yield under v4.**

## Provenance and denominators

Use the matched generation 29 export from [the collector](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/collect.py), run
`07e09abfbd8a4aa0ad6df4ef88d59a11`, model 13,852,446, source
`18b930e41ef9556022f1a16e3e7dde026abc126b`, checkpoint
`1800550ae85cb6a20e62dfe87d5754a67faa7b478ea3cc854583fc10d77cf84e`,
catalog `57bbd254e161585873f56950ff19ba6dc4aeb66c`. Checked the seven
parts against the collection receipts and the separate catalog audit against
this revision. The compact weights pass the save receipt check. The archives
are private inputs. Only aggregates, methods and public sequence IDs belong here.

| Input | Scope and limitations |
| --- | --- |
| 00 manifest, 01 metrics | 606 progress observations, 29 saves, two rule records. Cumulative counters span different settings. No complete arrival trace. |
| 02 structures | 594,352 membership rows for 6,647 entries, 480,416 distinct structures. Neither a list of every binding nor a current v4 donor pool. |
| 03 programs | 33,004 samples including 12,000 uniform draws. 26,933 exploration rows, 6,071 reserved. Enriched strata overlap. Original programs available in the sample. |
| 04 visible | 400,794 prompts including every represented archive ID. Use only this side for prompt geometry. |
| 05 qualification only | 32 selected files, 1,481,273 pairs for verifier testing. Do not feed these into ranking, edits or probe planning. |
| 06 compact weights | Frozen endpoint for exploratory scoring. Exposure to the training archive precludes a claim about unseen families. |

The independent inventory receipt reports 401,255 entries, 182,073 without
a b-file and two exclusions. The training index contains 401,245 entries.
401,245 minus 400,794 leaves 451 without an exported usable prompt. Reconcile
each status when building the index. A missing prompt alone does not imply a
missing file. The complete object check authenticates the captured snapshot,
without certifying every parse, export or historical verdict. Reported lengths
for the exported prompts show 15,504 sources longer than 10,001, up to 1,578,727 pairs and 354,535,942
pairs beyond the old window in total. Actual review work depends on which bindings survive.

## Settled overnight interval

Use [discovery_windows.window](../../src/oeis_learn/discovery_windows.py)
on the second through final progress records, subtract additive counters at
those endpoints, retain gauges separately and verify one worker session and
stable settings. Drop the first 60.35 seconds. The start still names generation
18, but its earlier saved metrics used another revision, 2/12/14 workers and
a 30-second solver. Do not splice those counters into this interval. Here the
settled split was 2 fast, 12 solver, 12 check, solver limit 5 seconds, independent
rate 1.0, stateful share 0.125, transfer on and full cross-target matching.

- 37,917.51 active seconds include 1,728.22 seconds of routine saves (4.56%).
  45,446,913 submissions (1,198.57/s), 480,668 updates (12.68/s) and
  15,381,376 training examples. The reported 3,011.36 deferral seconds are
  aggregated waits. They cannot be added to the elapsed clock.
- **333 first entries, 31.62 per active hour**. Old bands 20–99, 100–999 and
  1,000–10,001 contributed 4, 99 and 230. There were 253 direct and 80
  other-entry gains (24.0%). By proposal source, 75 model, 228 edits and
  30 transfers account for the same 333. The complete session saw 335.
  Restricting to save 19 through 29 gives 296 in 34,573.95 seconds (30.82/h).
- 3,264 solver wall timeouts, zero recorded worker losses and 379 source
  errors. Assigned fractions were about 65%, 42%, 86% in fast, solver and
  check respectively for the available occupancy interval. Assignment includes
  waiting. This is insufficient evidence for a new worker split.

### Proposal return

“First” below uses the strategy counters for the old 100+ category. The
short column accounts for the remaining first entries. Rates divide the two
100+ columns combined by submissions in millions. Alternatives and indirect
relationships are separate from first discoveries.

| Strategy | Submitted | Scored at 20 | First direct | First other | Short | First 100+ / M | Alternatives |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Model | 15,156,431 | 5,101,464 | 37 | 35 | 3 | 4.75 | 32,533 |
| Independent | 15,156,431 | 6,495,688 | 0 | 0 | 0 | 0 | 358 |
| Expression mutation | 7,820,046 | 2,725,564 | 164 | 17 | 0 | 23.15 | 26,820 |
| Constant refit | 4,322,425 | 252,654 | 9 | 0 | 0 | 2.08 | 1,089 |
| Transfer refit | 954,595 | 550,879 | 3 | 0 | 0 | 3.14 | 593 |
| Transfer mutation | 940,957 | 385,499 | 0 | 27 | 0 | 28.69 | 11,293 |
| Stateful mutation | 1,096,028 | 160,691 | 36 | 1 | 1 | 33.76 | 4,294 |

Independent draws accounted for a third of submissions and 41.4% of 20-term
scores. They also occur once as a parent and 200 times as an earlier attempt
in the 100+ counters. These overlap and cannot establish causality. Preserve
fresh draws and bootstrap. A reduced mature rate deserves a local comparison
without a long dedicated device trial. Stateful edits look attractive but
consume a different mix of fitting resources. All 27 first longer discoveries
from transfer mutation came through another recipient. Re-evaluate allocation
after universal checking changes the opportunity set.

### What the existing matcher leaves open

- 22,411,084 grounded events (591/s) are a useful load proxy. Record actual
  bound arrivals and duplicates in the new pipeline before making capacity
  claims. There were 371,303,835 visible completed calls (16.57 per grounded
  event), 326,829 alternate probes and 3,027,455 extra indices.
- 196,217,117 candidates examined, 195,709,851 exact hit events, 8,681,160
  submitted (4.44%). Skips split into 176,153,772 capacity, 10,811,417 fanout
  and 63,502 pending. The 1,101,851,140 truncated candidates were **unexamined**.
  Hits include repeats. Multiplying these counts by the accepted solve rate
  would produce a misleading forecast.
- 8,275,896 durable and 19,583 hot qualification hits against 986,846 misses,
  1,363,667,005 calls counted as avoided and 6,395,472 shared execution hits.
  Preserve reusable verdicts before optimizing individual calls. The old
  qualification stops included 8,749,523 mismatches, 282,264 ends, 35,015
  capped, 159,888 limited, 2,745 invalid and 2,572 fuel exhausted. These are
  events, distinct from current bindings and unique entries.

## Catalog geometry and exact matching

Parse the visible rows as ordered lists of signed indices and exact integers.
Group by the complete index vector. There were 6,870,801 pairs, 633 layouts
(all contiguous in this export), 1,339 distinct indices from −14,827 through
666,262,452,970,848,523 and 1,118,961 distinct values up to 4,481 bits.
382,572 distinct whole prompts had maximum multiplicity 241. Of 1,583,033
distinct (index, value) keys, 1,379,709 were singletons, 128,661 occurred two
or three times and 201 occurred more than 4,096 times. This favors compact
shared arrays with small inline cases over a heap allocation per key.

Sort these contiguous intervals by right endpoint. Take the first endpoint
and discard intervals containing it, then repeat. This picks **92** positions
and witnesses 92 mutually disjoint intervals. Any exact black-box check
starting without values, previous evidence or static proofs needs at least one
observation in each. The endpoint argument relies on contiguous layouts in
this snapshot. Some observations are already needed for the original prompt. At the
old grounded rate the cold scale is roughly 54,000 distinct requests/s before
reuse, with uneven execution costs. Thirteen layouts require an index of
absolute value above a million. A fast index alone cannot remove this work.

A different greedy order repeatedly maximizes the number of still untouched
entries containing the position, breaking ties by absolute then signed index.
It needs 98 positions. The first four (2, 10, 1, 5) cover 390,246, 7,008,
1,203 and 1,021 additional entries (399,478 total). Keep going even after
the common groups are empty. For both orders, append remaining positions by
absolute then signed index. Sort the endpoint set itself by descending coverage.

### CPU probes and controls

The scratch Rust experiment used `rustc 1.100.1 -O`, exact equality via
interned canonical strings and an absent sentinel. The native tests used
a fresh locked release build at `d3454acb`, with the same engine source as
the overnight run. Timings are exploratory on a shared four-CPU VM, with
concurrent work. Call counts and exact recipient checks are more useful
than fine timing differences. Setup, fetching archives and validation are
separate from lookup. CPU trials do not estimate HIP performance.
The [six baseline suites](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/quickstart.md#setup-and-baseline) passed all 85
selected tests on the existing implementation. The prototypes below ran
outside the learner. No new production path or HIP benchmark was run.

For a reproducible exploration subset, connect each sampled selected structure
to its original and proposed forms by exact structure text across bindings.
Exclude connected components touching any structure whose UTF-8 SHA-256
digest starts with a byte below 51, then take only exploration records. This
leaves 18,800 including 8,274 uniform-stratum rows. Selection after exclusion
is biased. Keep the reserved rows for later evaluation. Sort uniform parents
by the unsigned little-endian first eight digest bytes of
`"0 " + entry + " " + structure`, stable in collection order.

1. Precompute a 64-query stress panel over all 1,339 positions. Use constants
   −4 through 8, `a n + b` for `a` in −2, −1, 1 through 5 and `b` in −2
   through 3, powers 2 through 4 and nonnegative remainders modulo 2 through
   7. Treat indices 1 through 20 as already scored.
2. Use the first 64 non-loop parents in that order. Bind and execute each
   via the current Rust guest over all positions. Verify all original prompts.
   78,017 calls returned values and 7,679 returned definitive invalid operations.
   No exhaustion in this panel. Each row starts with its own prompt known.
3. For every query, compare **the sorted recipient list** against scanning
   all 400,794 prompts for exact equality at every required position. Count
   distinct newly requested indices beyond the known set, memoized across
   groups. Include calls for failed probes. Timings use precomputed outputs,
   a warm pass then seven runs of twelve repetitions, alternating method order.

| Group filtering in Rust | Extra calls, 64 synthetic | Extra calls, 64 archived | Archived lookup µs/query, median |
| --- | ---: | ---: | ---: |
| Increasing position, narrow sorted ranges | 12,846 | 12,769 | 62.6 |
| Decreasing position | 13,542 | 13,596 | 44.5 |
| Greedy coverage order | 5,835 | 5,743 | 47.7 |
| Endpoint cover, then highest coverage first | 5,511 | 5,439 | 57.2 |
| Endpoint order, switch to rows at eight survivors, known values first | 5,766 | 5,503 | 83.1 |
| One endpoint pivot per row, then check the matching lists | 5,898 | 5,591 | 703.1 |

All agreed. Synthetic controls gave 8,080 visible pairs (maximum 797 per
query, six empty), archived ones 6,781 (maximum 763, none empty).
Endpoint ordering cut archived requests from 199.5 to 85.0 per query.
The greedy row used its own run. Other times are from the endpoint run.
A separate Python/PyRoaring check over the 64 synthetic queries used per-index
required sets and postings for the queried values, checked against a vectorized
full scan. It reproduced all 8,080 and the two 5,835/5,511 totals. This
does not compare native inverted-index speed or full construction costs.
These are exact visible matches on the export only. Many short prompts
survive. No hidden check or yield is implied.

### Large index stress

Take the first 64 **loop** parents by the same rule, including 64 distinct
bindings. With current 16 million fuel per input, all returned at 2. At
−14,827 there were 3 returns, 59 invalid and 2 fuel exhaustions. At 10,000
there were 31 returns and 33 fuel exhaustions. At 666,262,452,970,848,504
all 64 were invalid. Magnitude alone is a poor proxy for actual cost.

Execute each on the 92 endpoint probes, regardless of early matches.
Of 5,888 program/index combinations, 2,959 returned, 1,195 were invalid,
**1,734 exhausted fuel across 62 of 64 programs**. Moving each endpoint to
the smallest absolute index shared by its group still left 1,730 exhaustions.
These forced calls on selected successes cannot estimate frequencies for
incoming proposals. A large unresolved tail is a credible operational
risk even with perfect indexing. Of 2,903 top-level loops in the wider
uniform exploration subset, 2,339 use `to_control $index` directly as the
bound. Evaluate proof-based rejection for suitable simple loops before
raising fuel on speculative calls.

### Can we eliminate expensive calls without a guess?

For a frozen arithmetic loop, any returned integer must have the same small
remainders as its expression evaluated modulo each divisor. On the supported
subset, propagate add/subtract/multiply and increment over residues. Determine
branch predicates and trip counts exactly outside the loop. Accept an inner
body only when it consists of unconditional bigint stores using arithmetic
and unmodified control inputs. Include the counter phase, ordered locals and
input residue in the state. Jump only between identical states in the same
loop. A failure of the proof, a non-exact comparison, a missing cycle within
the scratch search budget or any unsupported construct falls back to ordinary
evaluation. A trap cannot supply a matching integer. The test predicts
**neither** a trap **nor** successful execution.

- Feasibility pass over the same endpoint panel, trying remainders modulo
  2, 3, 5 and 7 in order. Compare against all visible values required at
  that position. The subset could exclude every demanded value at 1,404 of
  the 1,734 exhausted calls. On the supported returned cases the computed
  residues agreed with all 2,327 returned values tested at each divisor,
  plus 4,080 separate original-prompt residue comparisons. This retrospective
  pass used observed outcomes. Its counts motivated an independent ordering
  of work on the **same** panel.
- Timed pass from warm original prompts. Use the filter **before** seeing
  results, only on the 24 endpoints between 10,000 and the signed control
  maximum (exploratory choice). Cache cycles within a program, search up to
  4,096 transitions before fallback. Run the remaining inputs in one native
  call per program. Alternate whole-list versus filtered order for four
  passes. Total process CPU seconds per 64 programs were 5.02, 5.10, 5.56,
  5.33 versus 2.30, 2.29, 2.33, 2.51 including the Python filter. Median
  **5.21 to 2.32 seconds**. Of 5,888 forced calls, 1,210 were avoided,
  including 1,160 fuel exhaustions and 50 returned values. None of those
  50 values matched any required value there. All retained native outputs
  were identical. 574 calls still exhausted fuel.

This is a small in-sample stress test, with no queue or durable publication.
No actual values were available to confirm most exclusions. It cannot
establish soundness or general speedup. Treat the arithmetic argument,
independent implementation review, exhaustive small-domain comparisons and
higher-budget cross-checks as prerequisites. Use only for visible elimination
of other recipients. Never replace required direct scoring, authoritative
execution or a verifier outcome. The experimental index range and cycle count
are not proposed limits on discovery.

## Historical coverage and serialization

Among 9,609 representative, uniform, exploration records (before the stricter
rewrite partition), 9,120 stopped at source end and 489 at the cap across 42
affected IDs. **Exactly 10,001** included 1,633 recorded ends and all 489
caps. A317439 and A317440 supplied 135 caps. Authenticate both old outcomes
before reuse. The later first disagreement at 11,362 for five programs is
documented in the [prior verification](scoping.md#long-verification-and-partial-credit).

For each of the 21 deliberately selected long files multiply the reported
pairs after 10,001 by the corresponding structure membership count. This gives
1,971,999,793 possible additional checks across 14,037 memberships if every
prefix extends to the end and no work is shared. Of these, 1,883,267,652
(95.5%) are concentrated on A317439 (2,784 memberships, 245,051 terms) and
A317440 (5,228, 245,060 terms). This illustrative workload omits other bindings
and early exits. It is neither an archive total nor a runtime estimate.

The current qualification key and value can both carry the index vector.
For two compact JSON arrays of quoted decimal indices from zero, the arrays
alone cost 137,798 bytes at 10,001, 8,777,800 at 500,001 and 29,352,322 at
1,578,727. Already the middle case exceeds the 8 MiB tested-result size
in [tested.py](../../src/oeis_learn/tested.py). Replace repeated lists with
authenticated source references and ordered coverage receipts. Test the
actual storage, worker and replay path at the long end.

## Simplification and coordinated edits

Parse selected programs in the 8,274-row exploration subset above. Counts
overlap and describe syntax. Of 2,778 containing loops and the remaining
straight-line programs combined, 1,069 have an unread final control assignment
(405 with a conditional absolute value), 914 an unused declaration, 403 equal
select arms, 62 a single-store loop with no local reads in the expression.
168 trailing stores repeat a local-free expression already evaluated by a
prior top-level assignment or loop bound. Deleting just those in a syntax
experiment reduced total encoded size over those 168 from 49,828 to 43,618
bits (24–114 bits each). No equivalence claim follows.

A native control conversion of `abs(index)` trapped at both −2³¹ and 2³¹.
Removing it returned a value instead. A repeated dominating conversion retained
the original outcomes at −1, 0, 2³¹−1 and 2³¹ after removing the second.
Test lost traps, the zero-iteration path and fuel effects including A096053.
The 18,800 rows include 59 archived differences and 896 dual exhaustions.
They are deliberately enriched, unsuitable as prevalence estimates.

Normalize the recorded originals using all 27 current rules. The 8,274
uniform selections reproduced their stored structure and assignment. Across
all 18,800, dropping `literal-neutral` changed zero final triples of structure,
assignment and slot map. Dropping `control-literal` changed 4,320. On the
first 512 uniform originals, six alternating single-process CPU passes gave
median 0.313 seconds with both versus 0.240 without the former, with
overlapping ranges. Recheck proofs, traces, per-rule controls and complete
paired results before removal.

For each of the first 1,024 loop parents, seed the native edit call at step
`j` as above with `j` replacing 0, starting at 1. Count changed structures
within the current grammar length. Run `fit_batch` with the general solver
disabled to classify routing.

| Operation | Changed legal children | Required general solver |
| --- | ---: | ---: |
| Expression edit | 966 | 407 |
| Accumulator insertion | 948 | 948 |
| Two insertions | 331 | 331 |
| Refine with insertion fallback | 1,011 | 1,011 |
| Two such edits | 954 | 954 |
| Three such edits | 911 | 911 |
| Refine then expression | 1,009 | 962 |

The short solver pilot did not complete a paired comparison. These are
proposal feasibility and routing observations only. Price solver work and
verified gains before preferring repeated edits.

## Structural and weight-based retrieval

Parse balanced program trees in all membership rows. 201,139 contain loops
across 6,075 IDs. Group ordered loop statements by exact syntax, ignoring
outer initialization, bound and return, retaining names, slots and literals.
50,363 distinct bodies yielded 82,188 distinct (entry, body) postings.
6,899 bodies occurred on multiple entries, covering 5,268 IDs (1,363 with
shared multi-statement bodies). The largest entry has 10,310 structures.
Deduplicate evidence per ID when estimating rarity.

A277614, A362276 and A362281 have 20, 8 and 13 rows respectively. **No
pair shares an exact complete body.** Compute weighted Jaccard on sets of
top-level body statements with `ln(6076 / (1 + entry_frequency))` and ID
tie-breaks. A277614 and A362281 rank each other first and second. A362276
ranks 377th and 411th from them. Subtree overlap brings it to 79th from
A277614. A397776 and A345887 have visible inputs here and neither has a
donor in 02. Distinguish that from a failure to retrieve one.

Use receipt-checked generation 29 weights, CPU, one Torch thread, no gradients,
batches of 64. Sum masked encoder outputs, L2 normalize and rank by cosine,
excluding self with stable ID ties. For each query, ask if a suggested entry
shares **any** exact loop body. Compare the current Rust `DonorIndex.choose`
using one selection per query, sorted IDs, Python `Random(0..7)` supplying one
64-bit seed per query. This proxy measures the entry suggested, before
selection among its structures. The current donor uses a small sample from a
shape bucket. The exhaustive encoder has a larger search budget.

| Eligible queries | Current mean first hit | Encoder first | Encoder top 5 | Encoder top 20 |
| --- | ---: | ---: | ---: | ---: |
| 5,268 shared bodies | 389.5 (7.4%) | 2,745 (52.1%) | 3,909 | 4,414 |
| 1,363 shared multi-statement bodies | 20.25 (1.5%) | 367 (26.9%) | 683 | 872 |

Separately teacher-force one candidate per entry (shortest text, lexical
tie-break) and rank by mean negative log likelihood over non-padding labels
using raw vocabulary logits. A277614 → A362276 and the reverse ranked **2
and 4** versus encoder ranks **1,432 and 811**. One full encode of 6,647
entries plus two example prompts took about 6.1 process CPU seconds, and
writer scoring 6,647 structures for one query took 5.7–6.8 seconds in this
run. This makes indiscriminate live rescoring on every update unattractive.
No family was withheld from training these weights. The proxy, example ranks
and arbitrary representative cannot establish discovery yield or choose a
default. Use pre-exposure weights and independently assigned families next.
