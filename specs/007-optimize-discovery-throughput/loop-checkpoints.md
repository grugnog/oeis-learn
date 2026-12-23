# Phase 22 · Loop checkpoints

**Keep the Rust implementation private for the workstation comparison.**
[Phase 21](results.md#phase-21-sustained-hip-observations-and-phase-22-priorities)
spent about 48 seconds per routine save capturing loop evidence. The
local measurements isolate this cost and the cost of maintaining the
pool. The sustained comparison must include the full save, startup,
continuation, worker traffic and the effect on other training work.

## Validation and compatibility

The [trial pool](../../crates/oeis-core/src/retained_loops.rs) owns
per-entry slots, the pending examination queue and live witness order.
Each slot points to a training row by position. Replacing a binding
keeps its position, clears its previous receipt and live state and
queues a new examination if needed. The coordinator still consumes its
own random choices and checks worker replies against the current winner.
Python inspection can materialize both queue and live-example dictionaries.

[Capture](../../src/oeis_learn/state.py) walks entries in training order.
Every save still reads each current audit through the owner's original
SQLite connections, preferring a staged winner. Missing rows or mismatched
entries and structures still fail. The pool checks a SHA-256 fingerprint
of all eight columns, including the complete payload and executable, with
the [same typed, length-delimited encoding](../../crates/oeis-core/src/training_seal.rs)
as the archive seal. Only unchanged bytes in the same activation reuse a
validated signature. New winners, changes and the first transition from
staging to a committed generation go through the regular digest, policy,
index and eligibility checks. This avoids most repeated JSON and integer
work while retaining the SQL joins and view construction. There is no
extra database, write or connection.

The saved policy and list of seven-field records stay unchanged. Live
positions, waiting positions and pending probe membership are regenerated
on every save. A consumed failure has none of the three. Restoration checks
each winner and its signature against the archive before installing queue
and live order. The in-memory fingerprints never enter the checkpoint.
Resetting the activation discards the entire pool.

Use the trial wheel and `Run(..., native_loops=True)` to select this
implementation independently of parent storage. Omit the flag to resume
the same format-6 publication with Python. This is a host-only change
with no new device transfers or synchronization. The [storage regression
tests](../../tests/test_retained_loops.py) cover ordering, replacement,
stale probes, corruption of warm staged and committed receipts, missing
rows and interruption. [Continuation tests](../../tests/test_learning.py)
write and read in both directions with a pending probe. They compare the
next training draws, RNG state and learner after an optimizer update.

## CPU experiment

Three pairs ran in fresh CPython 3.12 processes on one pinned logical CPU
of the shared VM, in Python/Rust, Rust/Python and Python/Rust order. Other
validation jobs ran concurrently. Each arm copied the same synthetic
format-6 SQLite database and used the same ordered winners.

* The `winner` fixture supplied 256 entries with four loops each, at
  20, 100, 1,000 and 10,001 checked indices. One loop per entry was live,
  one consumed, one pending and one waiting. Executables were placeholders.
  The experiment exercises evidence storage and validation without
  executing programs.
* Install the 1,024 winners using `select_representative`, then restore
  and validate the saved pool. Capture the unchanged pool. Draw 2,048
  batches of 32 examples with seed 901 and no worker callback. Stage
  better winners for the two shortest loops in every fifth entry, 52
  replacements in total. Capture twice more without a commit in between.
* Compare the restored requests and first capture to their source and
  both subsequent captures to one another. Across all arms compare a
  digest of the changed records, all 65,536 draws and the final RNG
  state. The timings exclude database creation, process startup,
  checkpoint serialization outside the loop records and comparisons.
  Total is the sum of the measured operations in each arm.

The first table gives thread CPU milliseconds and the second elapsed
milliseconds. Each cell lists Python then Rust. Reduction is the median
of paired time reductions. Spread is the Python range divided by the
Python median. Use the greater of the spread and 3% for each operation.

| Operation | Pair 1 | Pair 2 | Pair 3 | Reduction | Spread |
|---|---:|---:|---:|---:|---:|
| Install | 54.5 / 48.3 | 47.9 / 55.2 | 35.5 / 43.8 | -15.3% | 39.6% |
| Restore | 2341.5 / 2301.5 | 2135.3 / 2020.6 | 2127.2 / 2134.3 | +1.7% | 10.0% |
| Capture unchanged | 2188.4 / 619.6 | 2270.8 / 527.8 | 2120.2 / 547.2 | +74.2% | 6.9% |
| Draw | 234.2 / 342.4 | 204.1 / 278.4 | 199.1 / 241.2 | -36.4% | 17.2% |
| Replace | 45.3 / 48.1 | 41.2 / 43.4 | 38.6 / 37.4 | -5.4% | 16.2% |
| Capture changed | 2118.5 / 618.7 | 2147.3 / 569.9 | 2021.4 / 645.2 | +70.8% | 5.9% |
| Recapture | 2372.4 / 552.6 | 2403.6 / 581.3 | 1976.7 / 560.0 | +75.8% | 18.0% |
| Total | 9354.9 / 4531.3 | 9250.2 / 4076.5 | 8518.8 / 4209.2 | +51.6% | 9.0% |

| Operation | Pair 1 | Pair 2 | Pair 3 | Reduction | Spread |
|---|---:|---:|---:|---:|---:|
| Install | 320.6 / 301.4 | 71.2 / 132.3 | 95.5 / 44.0 | +6.0% | 261.1% |
| Restore | 3807.4 / 8808.9 | 3425.0 / 3323.9 | 9548.3 / 2609.1 | +3.0% | 160.8% |
| Capture unchanged | 4693.1 / 2493.0 | 5196.6 / 858.8 | 4832.1 / 599.6 | +83.5% | 10.4% |
| Draw | 392.7 / 1390.6 | 302.7 / 516.2 | 321.2 / 265.5 | -70.6% | 28.0% |
| Replace | 92.1 / 199.5 | 41.2 / 73.3 | 84.0 / 37.4 | -78.1% | 60.6% |
| Capture changed | 4870.5 / 1735.7 | 4885.2 / 1033.1 | 3374.2 / 843.0 | +75.0% | 31.0% |
| Recapture | 5309.3 / 1756.3 | 8107.6 / 866.0 | 3526.0 / 671.8 | +80.9% | 86.3% |
| Total | 19485.8 / 16685.4 | 22029.5 / 6803.7 | 21781.3 / 5070.3 | +69.1% | 11.7% |

All six arms agreed on the captured records, training draws and RNG
state. Capturing unchanged winners took **74.2% less thread CPU**.
With 52 staged replacements the reduction was **70.8%**. Both effects
exceeded the corresponding spreads on CPU and elapsed time. Restoration
still validates all the evidence and showed no reliable change.

All-loop draws took **36.4% more thread CPU**, a median additional
1.1 microseconds per draw. The combined measured operations took 51.6%
less thread CPU for this specific mix of three captures and one restore.
CPU saved on just the first unchanged capture also exceeded the measured
draw penalty in every pair. Wall time varied sharply under load, especially
on restore. Do not extrapolate these percentages to a training run.

## Footprint and scope

A separate diagnostic used two fresh processes with 8,192 staged winners,
four per entry, twenty checked terms and 128-byte synthetic structures.
After collection, process RSS growth above the freshly opened archive
was 12.9 MiB for Python and 13.8 MiB for Rust after installation. It was
20.2 MiB and 21.2 MiB after restore and a warm capture. Two further
unchanged captures showed no additional RSS growth in either process.
The final increase in GC-tracked Python objects was 6,367 versus 4,318.
These are single observations that include Python and SQLite allocations.
Diagnostic collections ran outside the timed operations.

Native storage retains one source and training position per loop and
at most one digest and signature per slot. Replacing a winner drops its
receipt. The trial trades this extra memory and cross-language calls on
draws for fewer decoded arrays and fewer repeated checks at save time.
The CPU workload overrepresents long index vectors, exercises four loops
per entry and leaves the queues unchanged during draws. Actual vector
lengths, queue churn, large groups of alternatives, SQLite page traffic
and contention on the workstation can change the balance. No bandwidth
or device throughput claim follows from the CPU measurements.
