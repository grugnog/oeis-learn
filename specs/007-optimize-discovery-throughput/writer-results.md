# Dedicated SQLite writer on CPU · T262

The dedicated writer and isolated cache harness were retired in Phase 20.
Use `ab1650f4` for the reproduction commands below.

**Keep direct writes in the live comparisons.** The dedicated writer
consistently shortened forced bursts. We could not establish a net
benefit at the observed average demand. [Repeating under different VM
loads](#virtual-machine-contention) changed the direction of the mixed
CPU comparison. Treat small differences and isolated p99s as uncertain.

In the original controlled panel the dedicated writer used more CPU in
all eight paced pairs.
Median paired increases were 20.56% with regular spacing and 19.97%
with random spacing. Median put latency rose in every pair. The owner
combined no transactions under regular spacing and typically saved one
out of 120 under random spacing. Workers still paid for a round trip
through a pipe. Summed worker service increased in seven of eight pairs.

Under forced contention the owner grouped 120 puts into a median of
25 commits. It cut burst elapsed time by a paired median of 62.05%
and put p99 by 90.63%, exceeding direct spreads of 22.24% and 21.99%.
The CPU change was within noise. Median put latency still rose from
1.95 to 5.00 ms. All 192 hits in each arm came from SQLite. No extra
local reuse explains the difference.

The [live review](short-results.md#sqlite-and-local-cache-capacity)
attributed only 1.43% of successful reference check service to the SQL
write operation. It does not establish that sustained bursts resemble
this stress test. Reconsider a dedicated writer only if actual overlap
and lock stalls justify the helper cost. This study changes no trainer
code or durability policy.

## Original fixed workload on CPU

Times are milliseconds. The first two tables use medians across four
runs per path, except for the largest observed put. Elapsed runs from
the common release time through the last worker's measurement. Service
sums all timed reads and puts, which may overlap. Total CPU sums worker process
CPU and the controlling thread, including the dedicated writer when
enabled. Open and close cover the SQLite connections and synchronization.
Process launch, fixture creation, seeding, open, close and independent
verification are outside the replay timer. Lag starts at the scheduled
release and ends at the first lookup. End-to-end latency includes that
lag, the lookup and any publication with acknowledgement.

The third table gives direct / dedicated in each pair. Compute each saving
as one minus dedicated divided by direct, then take the median. Direct
spread is range divided by median. A p99 from 120 puts is the second
slowest put in that run. Interpret the tails with the raw pairs.

| Load | Writer | Elapsed | Transactions | Service | Total CPU | Owner CPU | Open / close |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sparse | Direct | 3,126.09 | 120 | 344.42 | 291.63 | 2.19 | 5.84 / 4.88 |
| Sparse | Dedicated | 3,126.08 | 120 | 399.42 | 352.69 | 95.41 | 6.54 / 6.52 |
| Mixed | Direct | 3,135.26 | 120 | 355.47 | 270.42 | 1.81 | 6.28 / 4.91 |
| Mixed | Dedicated | 3,135.34 | 119 | 413.38 | 338.51 | 85.99 | 6.02 / 4.92 |
| Burst | Direct | 212.12 | 120 | 1,424.92 | 210.29 | 2.06 | 5.07 / 4.59 |
| Burst | Dedicated | 77.13 | 25 | 787.59 | 207.91 | 25.14 | 5.42 / 6.38 |

| Load | Writer | Put p50 / p95 / p99 | Worst put | Get p99 | Start lag p99 | End-to-end p99 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Sparse | Direct | 1.03 / 2.90 / 4.44 | 20.17 | 2.72 | 1.00 | 6.20 |
| Sparse | Dedicated | 1.42 / 3.92 / 6.96 | 38.23 | 2.87 | 1.21 | 6.82 |
| Mixed | Direct | 1.07 / 3.18 / 5.54 | 18.39 | 2.13 | 1.76 | 6.81 |
| Mixed | Dedicated | 1.49 / 4.79 / 8.90 | 18.20 | 2.20 | 0.99 | 7.51 |
| Burst | Direct | 1.95 / 55.24 / 120.31 | 190.26 | 1.98 | 208.81 | 210.23 |
| Burst | Dedicated | 5.00 / 9.57 / 11.17 | 17.99 | 2.41 | 75.15 | 75.48 |

| Load | Paired ms | Pair 1 | Pair 2 | Pair 3 | Pair 4 | Saving | Direct spread |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Sparse | Service | 343.3 / 413.6 | 358.5 / 385.3 | 345.6 / 509.4 | 341.7 / 381.8 | -16.10% | 4.90% |
| Sparse | CPU | 299.9 / 370.3 | 312.8 / 335.1 | 255.3 / 447.1 | 283.4 / 333.4 | -20.56% | 19.73% |
| Sparse | Put p99 | 4.2 / 6.0 | 4.2 / 7.0 | 19.8 / 21.4 | 4.7 / 6.9 | -46.12% | 353.30% |
| Mixed | Service | 415.8 / 459.9 | 325.3 / 433.2 | 316.3 / 393.5 | 385.7 / 374.3 | -17.50% | 27.99% |
| Mixed | CPU | 364.3 / 376.0 | 265.5 / 354.5 | 250.1 / 307.1 | 275.3 / 322.5 | -19.97% | 42.22% |
| Mixed | Put p99 | 5.5 / 9.5 | 5.6 / 7.8 | 3.6 / 15.3 | 16.7 / 8.3 | -56.33% | 236.55% |
| Burst | Elapsed | 212.6 / 85.4 | 212.6 / 76.0 | 211.6 / 73.3 | 165.4 / 78.3 | +62.05% | 22.24% |
| Burst | CPU | 211.8 / 221.5 | 207.0 / 204.3 | 225.4 / 204.9 | 208.8 / 210.9 | +0.15% | 8.74% |
| Burst | Put p99 | 107.7 / 17.0 | 132.3 / 11.2 | 134.1 / 10.0 | 108.3 / 11.1 | +90.63% | 21.99% |

### Sensitivities retained

Two earlier panels also completed all 24 arms and reopened cleanly.
They are excluded from the primary comparisons for different reasons.

- The initial screen held records fixed across arms but selected records
  in database fingerprint order. Fresh fixture file stamps change
  qualification and extension fingerprints, so the precise selection
  could change on a rerun. The writer increased median paired CPU by
  26.94% sparse and 27.24% mixed. Mixed put p99 medians were 14.92 and
  19.86 ms. Median paired burst elapsed savings were 64.79%.
- The next screen used the final entry ordering. Solver tests overlapped
  its middle interval. Median paired CPU rose 16.51% sparse and 2.61%
  mixed. Mixed put p99 medians were 8.90 and 7.64 ms. Median paired burst
  elapsed savings were 45.47%. We repeated the full panel without other
  scheduled CPU studies to avoid selecting individual favorable pairs.

## Workload and controls

The [short HIP review](short-results.md#sqlite-and-local-cache-capacity)
measured 190,571 misses, 304,229 durable hits and 84 local hits over
4,973.446 s. Count only the four tested-cache stages in the 17 measured
windows. Per second that gives 38.32 misses and 61.17 durable hits.
The review has no arrival trace or count of successful puts. We model
each miss as a publication with no execution delay before the put.
Some real misses can remain transient.

| Stage | Reviewed misses | Durable hits | Puts per arm | Seeded hits per arm |
| --- | ---: | ---: | ---: | ---: |
| Comparison | 119,506 | 82,188 | 75 | 52 |
| Qualification | 52,663 | 201,961 | 33 | 128 |
| Extension | 11,536 | 14,344 | 7 | 9 |
| Loop witness | 6,866 | 5,736 | 5 | 3 |

Each [CPU arm](https://github.com/grugnog/oeis-learn/blob/ab1650f48c041f8cb066edb2e0154bce66c248cb/assessment/short/writer.py) used 12 spawned workers,
312 reads and 120 first publications. Assign every twelfth event to the
same worker. Sparse releases one event every 10.05 ms. Mixed sorts 312
uniform offsets over the same 3.1356 s, equivalent to Poisson arrivals
conditioned on the count. Burst releases everything at once. Keep the same
records, order within each worker and CPU limit across both paths.
Run direct then dedicated for each load, reverse the six arms, repeat both
orders. The pace determines elapsed time for the first two controls.
Use summed get and put wall time, CPU and tails to assess their costs.

The [existing fixture checks](https://github.com/grugnog/oeis-learn/blob/ab1650f48c041f8cb066edb2e0154bce66c248cb/assessment/short/cache.py) produced
322 settled records from 110 admissions, 5,860,399 bytes including keys
and checksums. Signed, shifted and loop examples cover 20 to 10,001
positions. This is synthetic evidence with real encoding and independent
comparison and qualification checks. Seed 202 records on a fresh private
database per arm. Workers keep the ordinary 256-entry, 8 MiB local cache.
Each worker can block on at most one mutation. The controlling thread
serves as dedicated writer, batching only ready requests in one immediate
transaction without a collection delay. Workers read SQLite directly on both paths.

## Safety checks

The [writer tests](https://github.com/grugnog/oeis-learn/blob/ab1650f48c041f8cb066edb2e0154bce66c248cb/tests/test_short_writer.py) exercise three
concurrent identical puts in one transaction, conflicting evidence, forced
fingerprint collisions, changed stage and index order, a damaged digest and
a late rejection after repair. A failed batch rolls back without a reply.
An owner process exits immediately before commit or at the first send
after commit. Both leave the waiting client without an acknowledgement
or new local entry. Independent reopen finds the earlier acknowledged
record in both cases and the new record only after commit. Retrying on
a fresh connection leaves exactly one copy. This covers process death.
A storage power loss and automatic service replacement remain untested.

The owner has no local cache. An early test read through that connection
and exposed stale data after its own raw SQL mutation. SQLite's
`data_version` tracks changes by other connections. Keep all reusable
reads in workers, with their existing invalidation and conditional repair.
Every timed run checked WAL and FULL on all connections, compared each
reply, closed the connections, then used a new uncached connection
for SQLite integrity, row count and exact lookup of every expected value.

## Reproduce

Use Linux, Python 3.12 and the [trial build](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-12-cpu-checks)
from the repository root. Select fresh scratch on the filesystem to test.
No capture, learner state or device is needed.

```sh
python -m pytest -q tests/test_short_writer.py tests/test_short_cache.py tests/test_tested_cache.py
scratch=$(mktemp -d)
TMPDIR="$scratch" python -m assessment.short.writer > "$scratch/writer.json"
```

Python 3.12.14, SQLite 3.53.1, a release `pyo3,cache-trial` extension
and overlay storage ran under a four-core CPU quota on Xeon Platinum
8573C. The base revision was `c9df54e0`. The output retains every arm,
timing in ns and distributions as count, median, p95, p99, maximum.
The `signature` includes the full source keys, which depend on temporary
file stamps. The separate `schedule` identifies the selected entries
and stage order independently of those stamps.

The focused suite passed all 25 tests. The fixed-order panels reproduced
workload SHA-256
`24b6e2f268b3e2326f8cc5ccebad587760850402fc101d8267db0325ace18c89`.
The primary panel took 62.68 s including worker lifetime, private
database setup and verification. Its raw JSON SHA-256 was
`e4d0a1cfa79b9cbb26bb4c47029338ae49543fd3a2be51fee20bc0ac9059b0a7`.
All 72 reopens in the three original panels matched.

## Virtual machine contention

The Xeon VM exposes five logical CPUs. A cgroup budget of 400,000 µs
per 100,000 µs permits the equivalent of four busy CPUs. CPU affinity
limits placement without reserving a physical core. We used one thread
for each numerical library. The cache experiment needs multiple processes
to exercise concurrent writes. It uses 12 workers even on this VM.

The [writer benchmark](https://github.com/grugnog/oeis-learn/blob/ab1650f48c041f8cb066edb2e0154bce66c248cb/assessment/short/writer.py) now reads
`cpu_context` at the ready and completion barriers, outside the operation
timers. These counters include the common release delay and control
messages. Interpret the fields separately.

- Divide the change in Linux steal ticks by the sum of changes in the
  first eight CPU tick fields in `/proc/stat`. This is a VM-wide indicator
  of time the hypervisor withheld. It does not identify another tenant.
- Divide `cgroup_nr_throttled` by `cgroup_nr_periods` to count the share
  of periods with any quota throttling. This is **not** the fraction of
  time lost. Throttled microseconds can accumulate across CPUs. The
  cgroup covers competing jobs too.
- `runnable_ns` sums Linux scheduler wait time for the owner and worker
  main threads. Threads can wait simultaneously. Do not add this value
  to steal or throttle time or subtract any of them from elapsed time.
  Unavailable counters are omitted.

We repeated the same 24-arm schedule alongside a native build and
regression tests, then with other project jobs stopped. The intentionally
loaded run is a sensitivity check. The original panels predate the
counters and cannot be assigned a historical steal percentage.

All 72 additional arms used the same schedule digest and passed independent
reopen. The table gives the share of VM ticks stolen, quota periods
throttled, total runnable delay and median paired **change** (dedicated
divided by direct minus one). Negative time changes are savings. The
quiet repeats ran without other project jobs. The VM was still shared.

| Panel | Steal | Quota periods | Runnable s | Sparse CPU | Mixed CPU | Burst elapsed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | Unknown | Unknown | Unknown | +20.56% | +19.97% | −62.05% |
| Concurrent build and tests | 12.45% | 375/530 | 23.054 | +17.93% | +11.99% | −61.19% |
| Quiet 1 | 1.68% | 0/517 | 1.870 | +35.60% | −10.83% | −61.11% |
| Quiet 2 | 1.51% | 0/516 | 1.875 | +17.82% | −2.98% | −60.40% |

In the two quiet repeats, individual mixed CPU changes spanned −50.8%
to +105.5%. Median commits for 120 mixed puts were 118 and 117.5.
Median paired burst put p99 dropped 91.79% and 87.00%. Sparse put p99
moved in opposite directions across the two repeats. Do not select a
writer from short-run latency alone. Only forced bursts gave consistent
large elapsed savings. A representative switch would need measured
overlap and lock costs in the real system.

### Independent check of timing noise

We pinned a fixed release-build workload to logical CPU 2. Each block
made 1,024 calls to `_native.visible_batch`. Every call evaluated eight
copies of the same index-plus-one program on inputs −10 through 9 and
compared the output with a preverified answer. After two warm-up blocks
we measured 24 blocks with `monotonic_ns` and `thread_time_ns` before or
after each panel. Steal here uses only the selected virtual CPU. The
reference code and inputs stayed fixed.

| Conditions | Median elapsed ms | Median thread CPU ms | Selected CPU steal | Quota periods |
| --- | ---: | ---: | ---: | ---: |
| Concurrent build and tests | 171.28 | 133.52 | 13.07% | 43/43 |
| Quiet 1 | 108.02 | 108.01 | 31.61% | 0/31 |
| Quiet 2 | 80.68 | 80.09 | 12.09% | 0/20 |

We then rotated a single thread among all five CPUs in the order
`01234432102341001432`, with one warm-up and 12 measured blocks per
visit. The workload ran without another project job. No throttle event
occurred in 244 quota periods. Individual CPU medians varied from 77.08
to 88.90 ms. The per-block association with stolen time was larger.

| Steal share on the selected CPU | Blocks | Median elapsed ms | Median thread CPU ms |
| --- | ---: | ---: | ---: |
| No ticks reported | 28 | 75.94 | 75.93 |
| Above zero and below 25% | 164 | 81.83 | 81.76 |
| 25% to below 50% | 30 | 119.90 | 118.85 |
| At least 50% | 18 | 174.17 | 173.28 |

These tick counts are coarse on a short block. They show an association,
without isolating host scheduling, frequency, competing cache demand or
clock accounting. Even thread CPU tracked the slowdown closely. A high
CPU-to-wall ratio cannot certify an uncontended run. Use repeated equal
work in both orders with scheduling counters and dispersion. Preserve
all pairs. Treat sign changes or differences within noise as unresolved.
Confirm consequential timing choices on the target machine.
