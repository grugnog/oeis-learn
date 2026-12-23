# Phase 21 — What does a repeated qualification add?

**Keep cross-target discovery available for bootstrapping.** A sequence
already counted as solved can still gain a new training example or a
better representative. The [window observer](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/value.py)
measures these separately in private comparisons. It does not run during
ordinary training.

## What the workstation already showed

In the two 12,000-page Phase 20 windows, counted after startup:

| Route | Publications | Eligible | First IDs | Summed worker service | Fresh comparison positions |
| --- | ---: | ---: | ---: | ---: | ---: |
| Direct | 8,128 | 1,799 | 9 | 987.6 s | 4,160,658 |
| Cross-target | 19,989 | 896 | 1 | 3,199.3 s | 28,026,864 |

The two windows started from separate copies. Counts are within-run
events. An ID can be first in each. Cross checks took 68.1% and 71.9%
of check-worker service charged to completions, including visible work
in each denominator. Workers run concurrently, so these seconds cannot
be subtracted from elapsed time.

Of 2,419,606 visible cross matches, 2,397,087 were skipped for capacity.
Only 19,989 checks were submitted. The archive identifies 197,152 probes
with hits but does not say how often one probe admitted several
recipients. Neither these totals nor the single first ID tell us how
many alternatives changed training. Even a skipped check can leave
visible evidence for future edits. Retain the current admission limits
and measure the missing links before changing policy.

## Reading the new counts

For each publication on each route, observe the actual state before and
after [archive acceptance](../../src/oeis_learn/state.py). An ineligible
publication is counted separately. Each eligible result falls in one
category.

| Counter | Meaning |
| --- | --- |
| `first` | The ID had no prior discovery event or active example. |
| `reactivated` | An ID with historical credit gained its first currently active example. |
| `alternative` | An active ID gained an additional structure. |
| `replacement` | An existing structure gained a preferred representative. Its training row can have the same values as before. |
| `unchanged` | The previous representative and its row remained in place. The publication still contributes audit history. |

A publication increments `triggered` only when it changes the pending
training request from false to true. Multiple requests can coalesce and
normal page release can request training too. Count actual sampled rows
at [training draw time](../../src/oeis_learn/learning.py). The route
that installed the sampled row gets one `draws` event. Together with
`existing_draws` for rows predating the window, these partition the
learner's example count. `replacement_draws` is the subset using a
replacement. `weight_changes` counts replacements with a different
held-out count, and `weight_draws` counts samples from those replacements.

An unchanged publication never takes credit from the row's producer.
`repeat_draws` counts samples from a row that the route observed
unchanged earlier in the same window. Both routes can observe the same
row, so these counts can overlap each other and producer counts. A
replacement clears that history. All counts describe exposure. Inferring
a change in learned quality or incremental discoveries would require
a matched policy comparison.

The five `fanout` bins count hit probes admitting zero through four
cross checks. Weighting each bin by its index recovers submissions.
Publication totals reconcile separately with completed evidence. An
opening job can publish inside the window, while a new job can remain
pending or exit without publication. Multi-recipient probes identify
opportunities to share execution. A cache hit, a different selected
rewrite or disjoint indices can reduce actual reuse.

## Local validation

On CPU, use the unmodified `f44cd6b8` build and a fresh private copy
of a generation-2 save with one structure and one active ID. The
17 signed identity sequences deliberately share the same 38 terms.
Use 1 fast, 1 solver and 2 check workers, 64 proposals per batch,
32 training examples per full update, both transfer and cross matching
enabled. After four warm-up pages, observe 64 more without a final
drain. The original state and catalog hashes were unchanged.

| Observation | Direct | Cross-target |
| --- | ---: | ---: |
| Eligible publications | 416 | 134 |
| First IDs | 9 | 7 |
| Alternatives | 12 | 7 |
| Unchanged | 395 | 120 |
| New training requests | 19 | 13 |
| Sampled rows installed by the route | 345 | 229 |
| Samples after an unchanged observation | 410 | 345 |

There were no replacements, reactivations or ineligible publications
in this window. The archive reached 17 IDs and 36 structures. The
learner sampled 633 rows over 24 updates, including 59 from the opening
archive. Of 418 hit probes, 295 admitted no cross checks, 108 admitted
one, 14 admitted two and one admitted four. That gives 140 submissions
and 134 publications. This intentionally favorable case demonstrates
bootstrapping and overlapping credit. It cannot estimate the same
fractions for a mature OEIS archive.

[Controlled tests](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/tests/test_short_value.py) also exercise
replacement of an equal-valued row, historical reactivation, interruptions,
negative evidence, pending jobs and malformed summaries. Observer on and
off give the same archive examples, discovery events, sampled rows,
RNG state and SQLite operation sequences on the archive and staging
connections. The observer tracks live row identities locally without
term scans or additional queries. Only integer counts leave the worker
host. Both arms should use the same observer because instrumentation
can affect live completion order.
