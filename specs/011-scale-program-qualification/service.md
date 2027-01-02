# Recipient service

## Registered comparison

Use [the shared protocol](trials.md), seed 511. The independent unit is
a source with its own family of candidate bindings. Reserve one fifth by
the specified hash before opening the holdout. Use 240 synthetic families
plus A000027 and A001477 as separate pressure controls. No current
support, one current program and multiple programs are distinct strata.
Vary prior history, depth and length independently. Include a short,
nearly complete prior and a longer but proportionally shallow one.

Freeze arrivals, legal work and learning opportunities. Use the same
integer operation trace with the following ranking changes only.

1. Oldest on all checking turns.
2. Prefer unsupported entries on priority turns.
3. Add the independent prior, first absolute, then fractional, then combined.
4. Add current progress, breakthrough, scarcity and near-end protection.
5. Prefer less concurrent, less recently served and less charged entries
   on ties. Compare a one-owner soft share with borrowing.

Each six successful claims include one priority and one oldest opportunity
under complete class pressure. Reclaimable positions go to the oldest.
Partial results never count as current or as training examples. Compare
the same work under larger permissions separately. Stop after the same
fixed number of successful claims, include residual work and censored
ages, and resample whole paired families. Reverse which entry is hot,
omit each hot family, and vary the fraction of rival arrivals. Preserve
all adverse results. Require oldest protection and progress on costly
continuations even when more firsts are possible by excluding them.

Count comparisons are scheduling diagnostics. They cannot demonstrate a
new verified real discovery, a learner update or greater throughput per
active second. Use actual native fixtures for source checks, receipt
compatibility, drift, charge conservation and recovery.

## Opening pressure observed

The backlog join in `tests/fixtures/service_study.py` retained exactly
108 opening IDs after checking all slices through cutoff. Eleven had
A000027 alone, 97 had the two named entries. Their 3,433 measured
slices account for 3,725.706 of 5,683.536 cumulative service seconds,
46,363,948,850,765 of 65,934,889,910,799 fuel units and all 390,703
retries. Neither a split of those historical shared seconds nor all
actual arrivals are identifiable from those files. The following
arrival experiment recreates that pressure shape only.

## What the scheduler uses

The independent prior excludes the same binding across fit aliases,
incompatible source, revision, snapshot and split, withdrawn evidence and
conflicts. Verification reads an ordered index on entry, matched depth and
evaluation, falling through to a valid independent successor on exclusion.
For each entry and revision, snapshot and split, a connection-local table
holds the first compatible receipt and the first outside its binding. One
of the two survives exclusion of a candidate binding if any independent
receipt exists. New verdicts, withdrawals, conflicts, source repairs and
current membership changes invalidate affected entries in the same
transaction. Rebuild this table from receipts on reopening.

No attempt, an observed zero, incompatible history and a missing extent
have distinct representations. One unsupported applicant has need score
`m/(100+m) + m/n`, lower first, with integer millionths, absolute depth
`m` and known extent `n`. A missing denominator contributes one half.
Incompatible history uses the midpoint. No earlier attempt leads an
otherwise comparable observed zero. For equal extent both terms increase
with depth. For 20/25 versus 100/2,000, the absolute comparison favors
the first, the fractional comparison favors the second, and the combined
scores 0.967 and 0.550 favor the second. Unknown length cannot trigger
the 90% near-end preference.

Firsts precede already supported alternatives. Near ends, new bests,
live depth, scarcity and possible distinct additions or improvements
protect current progress. Among tied ranks prefer fewer active owners,
then earlier last service and lower cumulative charge. No hard quota
applies. A multi-recipient check interval is charged once. Divide
elapsed nanoseconds by distinct beneficiaries and give any remainder
to the earliest entries in lexical order. This is an allocation convention,
not a measurement of individual instruction costs. Durable decisions
carry generation, contributor and live progress, effort, waiting position
and owner count. Rebuild transient orders after restore. No prior,
charge or remaining source length goes to the search policy or learner.

## Prior lookup cost

A SQLite 3.53.1 in-memory check used 4,096 verdicts for one entry,
depths 0 to 4,095 and four aliases per binding. The progress handler
counted virtual machine instructions one at a time for the two uncached
queries in `schedule/priority.rs`. Both plans returned depths 4,095 and
4,091. With receipt 4,095 withdrawn both returned 4,094 and 4,091.
Without the expression index the plan sorted through a temporary B-tree
and used 495,599 instructions before withdrawal and 495,506 after.
With `service_best` the corresponding costs were 339 and 299, with no
temporary sort. Adding another evaluation, proposal and verdict took 107
instructions instead of 98. These counts isolate the backing index and
exclude connection-local invalidation and wall time. A long prefix of
excluded bindings can still require scanning those aliases.

## Checked predecessor projection

A saved predecessor from the original build had 64 active recipients at
depth 23, two unopened members on the next page and a live lease. Private
conversion retained those exact rows and the original waiting tick. The
ledger passed verification before and after recovering one interrupted
lease, and after reclaiming it.

A separate in-memory native ledger fixture exercised scale. Submit 2,000
checks with 64-character owner keys and 20 repeated execution identities.
For each use 500 identical entry keys in eight pages of at most 64 members,
no cursors or gaps, no visible deliveries and no divergent permissions.
Open every owner in one transaction before attempting any equivalence.
At this point the ledger verified 1,000,000 pending members. The main
database used 124,214 pages of 4,096 bytes, about 485 MiB, including the
synthetic manifests and all continuation checks. The temporary database
used 48 pages with 2,000 new-owner markers and zero materialized ranks.

The private equivalence check folded 1,980 checks into the earliest 20.
The main database retained 122,577 reusable pages. This space remains
allocated, so allow for the full projection peak when staging. The first
priority turn ranked exactly 10,000 surviving members. Three claims
assigned 192 recipients, leaving 17 dispatchable executions. Recovery
released all three while preserving the dispatch count and oldest order.
The ledger verified after folding, dispatch and recovery. Process peak
resident size reached 739 MiB including a 204 MiB interpreter baseline.
This checks the ledger projection and equivalent-owner case only. Actual
catalog work, cursor payloads, retained incompatible histories, source
revalidation, journaling and backup space require separate provision.

## Count experiment

The generator made 548 candidate bindings in 240 independent families,
plus the 108 controls. The hash reserved 58 families. The 900 check
dispatches represent the priority and oldest positions of 450 full
rotations. Arrivals stop at check position 442. Service advances up to
100 pairs for 10 units, or 10 pairs for 40 units on costly continuations.
An owner occupies one or four positions respectively. Publish progress
at dispatch, retain the lease through that interval, and charge shared
work once. Freeze all learner steps. A synthetic complete source creates a
first only when support was absent. Near-misses cannot create support.

| Arm | Distinct served | Settled | Firsts / reserved firsts | Median age at first | Open / blocked | New bests | Costly pairs¹ |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Oldest only | 206 | 163 | 10 / 3 | 281 | 479 / 14 | 227 | 503 |
| Binary | 213 | 171 | 16 / 5 | 300 | 463 / 22 | 229 | 660 |
| Absolute | 154 | 124 | 13 / 5 | 129 | 511 / 21 | 197 | 2,184 |
| Fractional | 149 | 115 | 12 / 3 | 86 | 520 / 21 | 193 | 2,286 |
| Combined | 149 | 115 | 12 / 3 | 86 | 520 / 21 | 193 | 2,286 |
| Add live promise | 162 | 183 | 33 / 8 | 27 | 459 / 14 | 172 | 553 |
| Fair ties | 162 | 183 | 33 / 8 | 27 | 459 / 14 | 172 | 553 |
| Soft share before rank | 162 | 183 | 33 / 8 | 25 | 459 / 14 | 172 | 541 |

¹ Non-control costly families only. All ages and waits count check
positions. Open work excludes blocked cases. New bests count crossings of
a known prior, not verified discoveries.

| Arm | First wait p95 / p99 | Repeat p95 | Open age p95 / max | Top 1 / 2 / 10 effort % | Overlapping turns | Work units |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Oldest only | 503 / 523 | 500 | 518 / 527 | 35.44 / 64.21 / 71.48 | 259 | 20,370 |
| Binary | 507 / 557 | 533 | 542 / 565 | 29.18 / 52.90 / 64.26 | 165 | 18,300 |
| Absolute | 632 / 675 | 585 | 667 / 682 | 23.34 / 44.87 / 79.01 | 161 | 22,110 |
| Fractional or combined | 637 / 677 | 592 | 676 / 687 | 23.09 / 44.21 / 79.82 | 156 | 22,350 |
| Promise or fair ties | 639 / 672 | 565 | 665 / 681 | 27.78 / 50.23 / 64.58 | 141 | 17,280 |
| Soft share before rank | 639 / 673 | 563 | 665 / 681 | 27.69 / 50.26 / 64.22 | 135 | 17,190 |

The 2,000 paired bootstrap resamples of 58 reserved families give a
95% interval of 0 to 7 additional firsts for fair ties over binary.
This describes uncertainty in these simulated families conditional on
one common queue. It does not establish a population effect. First
wait tails worsened and fewer families received any turn. Average
non-control progress rose from 212.0 to 226.3 pairs per family.
Weighting sequence progress by candidate multiplicity, including hot
controls and splitting joint votes equally, reversed that comparison
from 605.5 to 566.0. Failure to include unfinished work would hide
the tradeoff.

Reversing the hot identities leaves the counts unchanged. With 27, 108
and 324 hot candidates the binary/fair first totals are 16/34, 16/33
and 16/29. Removing either hot identity separately gives 16/33. In
a separate sensitivity that lets previously limited attempts continue
after one extra permission, fair ties settled 187 and yielded 35 firsts
(9 reserved), with 469 open and none blocked. Binary settled 173 with
16 firsts and 483 open. This is a permission sensitivity only. Actual
prefix grant and restart behavior require the independent native tests.

Keep the oldest reservation, live promise and tied allocation. Do not
move the soft share ahead of rank on this evidence. The oldest bound is
in successful dispatches. With N continuously eligible predecessors, each
oldest position serves the target or moves one predecessor behind it.
Later arrivals cannot jump that queue. Loss or a still-active execution
blocks a dispatch and cannot establish a bound in seconds. Native tests
exercise interrupted claims, an in-flight save, the second membership
page, 84 mixed claims with continuous hot arrivals, shared charges and
alternating repair/audit turns. For actual learning, use the independent
learning comparison. These synthetic firsts never enter a real archive.

Run `python tests/fixtures/service_study.py /private/evaluation.zip`
from the project environment to reproduce aggregate counts only. No
capture objects are copied into the repository.

## Small active budgets

The stalled-layout control has 130 recipients with 384 matching positions
and another layout that cannot finish. Opening successive fresh recipient
pages at a 64 KiB work budget left very little space to save a cursor.
An instrumented failure had 33 pressure events in 45 turns, 101 live
cursors and no completed recipients. Returning the turn to the same
owner's oldest cursor **after** picking the owner would let a deferred
sibling lend it an earlier place in the queue. A second regression puts
an independent owner between those two turns.

Apply eligibility before both orderings. When less than a full page of
cursor space remains at the existing sizing rate, a check with open
cursors continues those before starting further recipients. Other checks
can still begin. Restoring room makes the unopened recipients eligible
at their original age. The partial index covers only active cursors.
This is a scheduling preference. Actual byte accounting and rollback
still apply at publication. No unattempted work receives a charge or
a new waiting age. The rotation bound above is for eligible work.
[The ledger cases](../../tests/test_work_ledger.py) exercise competing
owners. The [stalled-layout case](../../tests/test_verification_receipts.py)
also checks spill, checkpoint, repair ownership and all 49,920 matched
pairs.
