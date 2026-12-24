# Phase 22 — Repeated recipients and SQLite cost

The CPU controls below isolate the cost of reusing recipient catalog
inputs. The [short comparison](results.md#phase-22-short-hip-comparison)
found no clear throughput gain. The [selection](results.md#sustained-comparison-and-selection)
keeps full matching on HIP and independent publication. Workers read
inputs on demand and reuse verified results.

## What changed in the sustained workload

[Phase 21](results.md#phase-21-sustained-hip-observations-and-phase-22-priorities)
had 587,853 reference and 666,622 candidate publications. Sum all three
windows for each variant. The tested namespaces here are comparison,
qualification, extension and loop witness. They exclude the native fit
and visible caches. SQL counters cover all four namespaces combined.

| Cost or count | R | C |
| --- | ---: | ---: |
| Misses per publication | 0.705 | 0.734 |
| Durable hits per publication | 1.214 | 1.195 |
| Misses per active second | 35.4 | 41.8 |
| SQL read ms per publication | 0.457 | 0.511 |
| SQL write ms per publication | 2.696 | 3.605 |
| SQL write ms per miss | 3.825 | 4.912 |
| Digest check ms per publication | 0.0213 | 0.0217 |

Read plus write rose by 0.96 ms per publication, including 0.91 ms in
writes. At R's cost per miss the extra misses would explain just 0.11 ms
of the write increase. Misses approximate attempted writes. A transient
can skip publication, and concurrent writers can produce a duplicate.
The elapsed SQL counters include time off CPU. They cannot distinguish
commit latency, lock retries and descheduling. In C, 531,752 of 532,387
qualification hits came from SQLite. Increasing the local decision cache
would still leave [peer invalidation](qualification-reuse.md) intact.

## Scope of the retired input cache

In C, [RecipientStore](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/src/oeis_learn/tested.py#L177)
added a private LRU per check worker. It held at most 256 serialized
windows and 8 MiB of payload, plus bounded keys and bookkeeping.
Each window held the native reader's JSON for one operation, entry,
revision and authenticated source identity. The catalog identity covered
the inventory context and file stamp. The worker checked freshness
before and after a read. A missing or changed identity, oversized input,
eviction or restart forced a new read. No SQLite statement was added.

The comparison and qualification inputs were kept separate because
qualification can omit supplemental indices. Each request decoded a new
copy.
[Review](../../src/oeis_learn/rewrite.py) still checks both entire packages,
source, policy, prompts, index order, first failure, actual coverage and
the next-index prediction. The tested store still verifies the exact key
and checksum, invalidates on peer writes and quarantines observed bad
records. No new result or eligibility cache participates. Two workers can
still race to compute the same answer. This avoids waiting on a producer
or suppressing an independent origin, progress record or alternative.

[Regression tests](../../tests/test_qualification_reuse.py) compare direct
and cross publications, including a barrier forcing both workers to miss
on comparison, qualification and extension. Both published, with just
three durable entries on reopen. Current tests also cover SQL counts,
negative audits, corrupt peer rows, changed packages, truncated and
missing originals and source changes around reads and writes. The [historical tests](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/tests/test_qualification_reuse.py)
cover the input cache itself.

## Concurrent CPU controls

Fourteen Python 3.12 processes shared a fresh SQLite 3.53.1 WAL database
in FULL synchronous mode. Each process ran ten real
[audits](../../src/oeis_learn/workers.py) and publications, three direct
and seven cross, on two signed-index recipients. The 100-term recipient
failed at position 20 except for two successful recipients. The 6,000-term
recipient failed at positions 220 through 675. Positions are zero-based.
Alternate add-zero, subtract-zero, multiply-by-one and identity programs
to reach a common selected executable. This synthetic schedule approximates
the C publication rate and comparison and qualification miss fractions.
It deliberately favors repetition within a worker. It cannot recover
recipient locality from aggregate HIP data.

Prime the 32-program indexed runtime before timing, reopen each catalog
reader and tested store for every arm, and disable local decision entries
to hold durable traffic fixed. Release at 57 audits per second or release
everyone together. Replay the burst again after reopening the populated
store. The three pairs ran control first, trial first, control first, with
a separate 64 MiB SQLite read mapping at the outside of each ordering.
Time from common release through the final job, excluding process startup,
priming, database open and close, and independent integrity checks. Sum
thread CPU only over worker service. Other tests and builds ran on the
same four-CPU quota. Detailed cache timers ran throughout. Treat the
results as diagnostics under contention.

Every arm preserved the ordered evidence digest per worker, database
contents and integrity, 10 eligible publications, 33,655 checked positions
and 262 tested SELECTs. Each cold arm had 67 comparison, 28 qualification
and two extension writes, 165 validated hits and 350,531 indexed hits.
The warm replay had 262 validated hits and zero writes. The trial avoided
84 of 112 comparison input reads and 112 of 140 qualification input reads.
Underlying source reads remained at 28 because Rust already caches the
authenticated raw window. The remaining savings are in catalog queries,
index construction and serialization.

| Workload | Elapsed ms control / trial, three pairs | Paired reductions | Median paired elapsed reduction / control spread | Median paired CPU reduction / control spread |
| --- | --- | --- | ---: | ---: |
| Paced | 2,673 / 2,981 · 3,070 / 2,824 · 2,520 / 2,559 | −11.5%, +8.0%, −1.5% | −1.5% / 20.6% | −13.5% / 17.3% |
| Burst | 2,404 / 2,363 · 2,743 / 2,139 · 2,668 / 3,103 | +1.7%, +22.0%, −16.3% | +1.7% / 12.7% | +9.9% / 19.3% |
| Warm | 1,065 / 964 · 1,421 / 1,535 · 1,231 / 1,238 | +9.5%, −8.0%, −0.6% | −0.6% / 28.9% | +18.0% / 20.6% |

Spread is the control range divided by its median. No workload clears the
[component gate](contracts/trials.md#timing-and-claims). The read mapping
gave median paired elapsed reductions of +4.9%, −15.5% and +26.7%,
with a slower burst and no convincing warm gain. Discard that setting.

## Sensitivity to reuse and eviction

A second control used one thread, no diagnostic timers, a prewarmed
durable store and one catalog reader. Each arm opened and closed its
own connection with local decision caching disabled. Alternate the two
[admission cases](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/admission_cases.py) in
each row. Use the same three orders, replacing the mapping control with
a two-window limit that forces eviction before each reuse. All returned
evidence matched. All qualification lookups were durable hits.

| Cases · audits | Elapsed ms control / trial | Paired reductions | Median reduction / control spread | Median CPU reduction trial / forced eviction |
| --- | --- | --- | ---: | ---: |
| signed20, early100 · 60 | 931 / 411 · 300 / 438 · 270 / 257 | +55.8%, −45.8%, +5.0% | +5.0% / 219.9% | +16.9% / −3.1% |
| dense1000, late1000 · 32 | 1,366 / 1,200 · 985 / 703 · 475 / 434 | +12.1%, +28.6%, +8.5% | +12.1% / 90.4% | +16.8% / −6.2% |
| full10001, cap10001 · 10 | 341 / 744 · 738 / 779 · 685 / 1,373 | −118.4%, −5.5%, −100.3% | −100.3% / 58.0% | −0.5% / −21.1% |

The longest case was slower in all three wall measurements, with a nearly
flat median CPU difference. Forced eviction added CPU across all sizes
by the median, so low locality may actively hurt. The VM was running
other work throughout. No isolated speedup is established.

## Is the SQLite writer contended?

Replay just the 262 lookups and 97 mutations recorded from the same
fixture, with fourteen independent processes and the same two release
schedules. Check each lookup and acknowledgement, then reopen the file
and check integrity and row count. The table gives three-run medians.
Service totals sum overlapping operations across workers, including
packing, validation and waiting. The schedule alternated which ran first.

| Schedule | Elapsed s | Get wall / CPU s | Put wall / CPU s | Put p95 ms | Puts overlapping another put |
| --- | ---: | ---: | ---: | ---: | ---: |
| Paced | 2.48 | 0.67 / 0.32 | 9.19 / 0.28 | 416 | 94 / 97 |
| Burst | 2.21 | 0.71 / 0.30 | 16.70 / 0.33 | 1,000 | 96 / 97 |

A separate Linux syscall trace confirmed actual contention. During
74 of 97 paced puts and 79 of 97 burst puts, a request for the WAL
write lock returned EAGAIN at least once. Count only failed exclusive
single-byte locks at offset 120 within that worker's put interval.
Tracing itself stretched elapsed to 8.35 and 7.86 seconds. These counts
establish the mechanism on this overloaded VM. They cannot tell us how
often the workstation encounters it.

Keep the direct FULL writer for the screen. The [dedicated writer](writer-results.md)
previously helped forced bursts and cost CPU at ordinary rates.
The transferable question is how often live writes overlap and how much
of their time is off CPU. Compare the window hit, miss, bypass and eviction
counts in both namespaces with SQL time, audit volume, route tails and
training value. A low hit rate, lost evidence or a regression closes the
trial by returning to the ordinary store. No migration is needed.
