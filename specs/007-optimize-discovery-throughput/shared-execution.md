# Phase 21 — Sharing work across recipients

**Generate each needed term on demand. Share verified executions, keep
each recipient's audit independent.** The same executable can produce a
useful answer for several sequences. A match on one sequence gives no
credit on another. The earliest failure, source coverage, choice of
rewrite and eligibility still belong to each recipient.

## How far to evaluate

We compared demand policies on the same 10,001 signed values from the
release Rust guest, starting at index −7 with the identity plus zero.
Replay stops independently for each target, including the wrong value.
Compare the complete set of ending positions, failure indices, expected
and observed values, source ends and caps. All agreed. The fixture
models one program evaluated against aligned targets with ideal sharing.
The counts below describe guest calls required by each policy. They
exclude compilation, scheduling and catalog reads.

| Zero-based disagreement positions or source lengths | Independent | Shared stream | Doubling | Adaptive | Eager |
|---|---:|---:|---:|---:|---:|
| Four failures on the first value | 4 | 1 | 1 | 1 | 10,001 |
| Wrong at 20, 21, 22 and 25 | 92 | 26 | 31 | 31 | 10,001 |
| Wrong at 20, 110 and 213, one complete source of length 100 | 446 | 214 | 255 | 214 | 10,001 |
| Wrong at 1,000, 3,421 and 9,987 | 14,411 | 9,988 | 10,001 | 9,988 | 10,001 |
| Complete sources of length 20, 100, 1,000 and 10,001 | 11,121 | 10,001 | 10,001 | 10,001 | 10,001 |

The growing policy starts at one, doubles to 128 and stops at the
largest remaining source bound. The adaptive policy reverts to singles
with one survivor. Growing reduced the mixed case to eight batches,
adaptive to 94. Either still has to inspect every value in a disputed
batch to find the first mismatch. An earlier checkpoint alone cannot
prove that an intervening term agreed. The Rust verifier already loops
inside one call, so there is no per-term trip through Python to amortize.
The eager full prefix wastes the most work on early failures.

## Sharing in the application

A visible hit can be skipped, already pending, satisfied from a durable
answer, or assigned to another worker. Avoiding the audit queue to
handle a group synchronously would alter admission order, timeouts and
credit. A fixed cohort would also miss reuse between different probes.
Instead the [trial runtime](../../crates/oeis-core/src/runtime.rs)
checks local indexed answers first, then a [private page of results](../../crates/oeis-core/src/shared_execution.rs).
Both [qualification](../../crates/oeis-core/src/score.rs) and the two
sides of a [rewrite comparison](../../crates/oeis-core/src/comparison.rs)
read through the same mechanism. The stream only computes a requested
index. A recipient can stop on the first error even when another
recipient has already consumed the full prefix. The existing progress
receipts, fallback and [source checks](qualification-reuse.md) remain
in force.

- Only the built-in guest within the same sealed invocation participates.
  Keys include the whole WASM module, limits, ordered literal table and
  canonical signed index. The runtime requires byte equality of the
  package key and page number, and checks the entire page checksum before
  loading values. No held-out terms, catalog rows, status, progress or
  decisions are stored here.
- Check workers access one private RAM file on the HIP host. It has
  4,096 direct-mapped 8 KiB slots, at most 32 MiB across the invocation.
  Each slot covers 128 consecutive positions, including negative blocks.
  A stream reads when entering a page and writes changed values on leaving
  or stopping. The page size never dictates how many terms are evaluated.
  The file lives until all workers close. A restart begins empty.
- Only successful integer outputs enter the file. Large packages, values
  and indices can use ordinary evaluation. Collisions, torn writes and
  read errors cost hits. Concurrent cold workers can duplicate work or
  overwrite each other's updates. There is no inter-worker wait or new
  SQLite statement. The design assumes the same trusted private guest
  as the rest of the benchmark. Do not reuse a file across runs.
- [Tests](../../tests/test_shared_execution.py) use two interpreters,
  a wrong answer after 28 matches and an offset peer that reuses 27
  executions, then finishes independently at 355. Warm, truncated and
  corrupt pages, a literal change, a difference at 213 and exhausted
  limits exercise both comparison and qualification. Progress and
  publications match the control.

## Whole audits on CPU

Use the existing [admission cases](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/admission_cases.py)
through the actual worker audit function. Each arm starts a private
tested store. Each successive job gets a fresh catalog reader and pooled
runtime with 32 indexed programs and resolved imports. Only the trial
shares execution pages across these cold starts. Compare evidence,
errors and the traced tested-store SQL verb sequence. The three pairs
alternate control first, sharing first, control first. Wall times include
setup, compilation, SQL tracing and teardown. All answers agreed.

| Panel | Guest calls without / with sharing | Peer hits | Tested SQL statements in either arm | Paired wall times in ms, control / shared | Median reduction / control spread |
|---|---:|---:|---:|---|---:|
| Distinct work | 680 / 680 | 0 | 30 | 2,931 / 3,101 · 3,184 / 3,124 · 2,866 / 2,536 | +1.9% / 10.8% |
| Overlapping prefixes | 4,280 / 2,000 | 2,280 | 28 | 2,353 / 2,360 · 2,127 / 2,345 · 2,103 / 1,816 | −0.3% / 11.7% |
| Full and capped | 40,004 / 20,202 | 19,802 | 8 | 3,052 / 2,006 · 3,883 / 2,664 · 6,003 / 4,490 | +31.4% / 76.0% |

The panels use signed20, far20, early100, wide100 and loop100 in the
first case, signed20, shift20, dense1000, late1000 and sparse100 in the
second, and full10001 and cap10001 in the last. Median paired thread CPU
reductions were −0.5%, −0.2% and +31.0% against spreads of 7.8%, 11.8%
and 78.8%. **None establishes a speedup.** The work reductions are real,
but the shared VM was variable and the serial trials favor reuse over
simultaneous misses. Cache traffic, validation and compilation also cost
time. Keep this opt-in for the [combined test](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-21-matched-comparison).
Compare peer hits, writes and bypasses alongside completions, pressure,
GPU utilization, save and restart, [actual training draws](repeat-value.md)
and sustained submissions. If reuse is small, remove the shared path before
adoption. The existing tested store and qualification format stay intact.
