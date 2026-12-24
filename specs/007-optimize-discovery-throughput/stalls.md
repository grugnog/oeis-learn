# Phase 20 · Long page release gaps

**Resolved in the [Phase 20 results](results.md#phase-21--retained-state-and-shared-execution).**
Full Python collections on the owner thread occupied 99.3% and 99.7% of
the longest startup gaps. Neither collection reclaimed an object.
[Phase 21](retained-state.md) tests a smaller retained graph.

## Original hypothesis

In the [Phase 19 screen](solver-screen.md)
at `ab1650f4`, all 15 application windows of 12,000 pages had a longest gap
of 19.69–20.98 s. Their p99 values were 105–121 ms. These maxima alone
cannot distinguish a Python collection, a worker wait or device work.
[Spec 006](../006-profile-whole-system/refresh-measurements.md#collections-and-saves)
recorded four full collections taking 72.75 s in total and reclaiming nine
objects. One ran on another thread. That makes collection a plausible
hypothesis worth testing directly in the short HIP comparison.

## Local release and recovery checks

On CPython 3.12.14, a CPU `Run` on a private copy of the 17-entry fixture
used the Rust worker manager with 1 fast, 2 solver and 3 check workers.
One automatic full collection took 166 ms in 16 warm-up releases.
The next 256 releases had no full collection, a median of 121 ms and
a maximum of 664 ms. The small saved state did not reproduce the symptom.

As a positive control, retain 131,072 synthetic parent pools alongside
the same learner. In separate 24-page windows force a generation-2
collection during release 13. Run it first on the coordinator and then
on a helper that the coordinator joins for this test.

| Collector | Longest gap | Gap duration | Full GC inside gap | Coordinator phase |
|---|---:|---:|---:|---|
| Coordinator | 13 | 1.491 s | 1.362 s | `release_page` |
| Helper | 13 | 0.949 s | 0.809 s | `release_page` |

The [observer](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/stalls.py) identified both threads
and releases correctly. There were zero worker failures. After dropping
the synthetic state the learner saved, reopened generation 3 and released
three more pages. The source opening was unchanged.

## Can a compact graph reduce collection time?

Use real [Parents](../../src/oeis_learn/run.py) pools with two synthetic
candidates per entry. Each candidate matches ten alternating positions.
The winner and twenty position references share those candidates. In a
growth run adding 512 pools at a time up to 524,288, the default collector
made 15 automatic full passes. They reclaimed zero objects. The longest
took 3.63 s wall and 1.87 s on its thread. Final RSS was 2,099 MiB.
Shared VM contention makes thread CPU a useful cross-check.

A second process tested reversible compaction using existing 512-entry
[checkpoint blocks](../../src/oeis_learn/training_snapshot.py). Each row
reports the median of three explicit full collections and process RSS
with that representation live. Automatic collection remained enabled.

| Retained state | Wall ms | Thread CPU ms | RSS MiB |
|---|---:|---:|---:|
| Imports only | 103 | 86 | 192 |
| 32,768 pools | 471 | 368 | 308 |
| 131,072 pools | 1,462 | 1,175 | 666 |
| 262,144 pools | 1,798 | 1,787 | 1,144 |
| Same pools packed, live graph released | 56 | 56 | 485 |
| Same pools restored | 3,368 | 3,103 | 1,563 |

Packing took 9.30 s and produced 6,761,492 compressed bytes. Restoration
took 29.80 s. Both representations of the live pools passed candidate
count and alias checks across every entry, plus value and validation
checks every 256 entries. This favorable synthetic case repeats the same
program structure and has no ties. It cannot predict workstation savings.

**Reject whole-pool packing around collections.** The 39.1 s round trip
already exceeds the observed HIP pause, and the learner needs random
access during training. Keep the existing GC policy. If HIP shows material
overlap, investigate reducing the number of tracked objects while keeping
pools directly usable. Measure lookup costs, growth, save and resume
before adopting any representation change.

## Reading the short HIP results

Read `startup.stalls` separately from measured `stalls`. The checkout-only
comparison uses the [existing callbacks](../../src/oeis_learn/timing.py)
and monotonic release timestamps. It adds no per-page synchronization.
The final device drain is part of the window and outside the last release gap.

- `events` retains generation-2 intervals intersecting the window, with
  thread CPU, coordinator phase at onset, owner flag and reclamation counts.
  `gc_ns` clips the intervals to that window.
- `longest` identifies the first maximum gap by one-based release number.
  Its `gc_ns` sums just the intersections with that gap. Its phase and
  owner describe the largest intersection. Even a large intersection on
  another thread can overlap useful work.
- `slow` gives whole coordinator spans of at least one second overlapping
  that gap, including any nested GC. Never add those durations to GC.
  Compare wall and CPU to distinguish work from waiting if GC is absent.
- If the 16-event full GC history overflows within a window, `missing`
  flags the loss and aggregate GC attribution is unknown. `slow_missing`
  independently flags losses from the eight-record slow span history.
  A missing pause or incomplete history leaves the cause open.
