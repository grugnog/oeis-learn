# Phase 20 — What repeat qualifications cost

Keep the exact tested cache for both routes and both verdicts. Remove
adjacent duplicate reads of the same catalog identity and one duplicate
index scan on an extension hit. This reduces SQL work deterministically.
The effect on discovery throughput remains unmeasured.

## Where repeats go

Across the 15 live Phase 19 windows, direct checks published 60,360 audits
(13,209 eligible) and cross checks published 160,586 (7,038 eligible).
Of 20,247 eligible events, 20,205 were repeats and 42 were first IDs
within the respective runs, one from cross checks. Repeating a discovery
still produces a receipt with the current origin and route.

The tested store already served 174,585 durable and 79 local qualification
hits against 46,283 misses, avoiding 50,332,330 indexed calls. Comparison
had 70,573 durable hits and 104,654 misses, avoiding 443,372,426 calls.
Hits far outnumber eligible events. The aggregates cannot link a hit to a
verdict or route. Qualification accesses and publications even differ by
one across window boundaries. Do not equate repeated eligibility with
repeated execution or bypass negative audits.

Across all tested namespaces, SQL reads took 364 summed worker-seconds
and writes 561. There were 422,328 local invalidations and 3,397 capacity
evictions. As in the [earlier controls](short-results.md#sqlite-and-local-cache-capacity),
a larger cache cannot prevent peer invalidations. Leave the identity,
peer version check, conflict handling, capacity and publication path intact.
Adding a preliminary lookup or a second negative cache would duplicate
the existing decision.

## SQL and correctness checks

The [regression test](../../tests/test_qualification_reuse.py) traces all
tested-store statements after opening. These fixtures compare two frozen
packages, qualify the winner, and only probe an extension on a full match.
Counts are per audit, identical before and after for the tested store.
The last column counts native catalog identity calls on either hit path.

| Receipt | Cold SELECT / INSERT | Local PRAGMA data_version | Reopened SELECT | Identity calls before → after |
| --- | ---: | ---: | ---: | ---: |
| Mismatch | 2 / 2 | 2 | 2 | 4 → 3 |
| Match with extension | 3 / 3 | 3 | 3 | 6 → 4 |

Hits issued no writes and completed while a peer held the WAL writer
slot. A separate [Rust connection](../../crates/oeis-core/src/catalog.rs)
executes one inventory SELECT per identity call and another if an objects
table is present. The fixture has no objects table. These counts exclude
unchanged catalog reads for the comparison and qualification windows.

The last freshness check follows the lookup and validation on a hit.
Fresh results still get checked before a cache write and after it can
block. The extension prediction still has to match the next index. Its
underlying index vector was just checked in the same call. Editing the
inventory during any qualification or extension get or put produced a
retryable source conflict. Peer corruption and wrong source IDs forced
recomputation. Fresh, local and reopened publications retained their own
origins, including failures at the first and thousandth positions. Warm
worker results matched `ab1650f4` on all 11 [admission cases](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/admission_cases.py).

## CPU diagnostics

One pinned Python thread on the shared Xeon VM used one reader and a
prewarmed durable store with local entries disabled. Each arm repeated
`signed20`, `early100` and `late1000` in order 500 times. Time includes
the exact qualification lookup, validation and final source check at
the caller or inside the helper. No SQL tracing during timing. Each
condition recorded 9,000 durable hits and 3,063,000 avoided calls.
Pairs ran old first, new first, old first. Cells show old / new wall
microseconds per check and the reduction.

| Writer | Pair 1 | Pair 2 | Pair 3 | Median reduction / reference spread |
| --- | ---: | ---: | ---: | ---: |
| Peer holding BEGIN IMMEDIATE | 903 / 663 (+26.6%) | 945 / 697 (+26.3%) | 725 / 850 (−17.3%) | 26.3% / 24.4% |
| None | 711 / 391 (+45.0%) | 448 / 391 (+12.7%) | 528 / 368 (+30.3%) | 30.3% / 49.7% |

A separate diagnostic timed full `audit_job` calls over seven alternating
pairs per cell during concurrent builds and tests. On 1,000 calls per arm
(9 early failures per short success), median paired wall reductions were
+2.5% durable and −6.5% local. On 300 calls split evenly between full
and late-failing thousand-term checks, they were −9.9% and +6.8%.
Individual wall reductions ranged from −98% to +59%. The VM cannot
establish a whole-job timing gain or a writer effect here. The basis for
the simplification is strictly less work for the same evidence and no
extra SQLite traffic. Keep the workstation comparison and adoption
decision separate.

A second check pinned the thread and shortened each block to 60 audits
to reduce the time separating each old/new pair. Each cell alternated
first position for 24 pairs. The same 11 warm cases matched before the
timing loop. The two mixes were 54 early failures with 6 short matches,
or 30 full with 30 late-failing thousand-term checks. The VM was still
running other validation. Thread time discounts descheduling but still
includes the effects of contention on execution.

| Store | Mix | Median thread time reduction | Faster pairs | Median wall time reduction |
| --- | --- | ---: | ---: | ---: |
| Durable | Short | 5.7% | 17/24 | 10.1% |
| Durable | Long | 14.5% | 21/24 | 16.9% |
| Local | Short | 0.0% | 12/24 | −5.4% |
| Local | Long | 5.5% | 16/24 | 7.2% |

The long durable case shows the clearest reduction in CPU work, consistent
with avoiding a repeated scan of the index list on a cached extension.
The short local case is inconclusive. In Phase 19, 174,585 of 174,664
qualification hits came from the durable store. Neither synthetic mix
estimates the distribution of prefix lengths in those hits.
