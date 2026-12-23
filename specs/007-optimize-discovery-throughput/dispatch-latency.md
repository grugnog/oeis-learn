# Phase 22 · Dispatch of qualification checks

[Plan](plan.md) · [HIP comparisons](contracts/workstation.md#phase-22-latency-screen-and-single-sustained-follow-up)

## What D changes relative to S

The previous [sustained results](results.md) put direct arrival-to-start
p95 at 61.62 ms, above the 34.58 ms guard. A poll dispatches before it
collects replies. Accepting replies then frees check workers and can add
new direct, visible and cross-target work. An idle worker can wait for
the coordinator to finish a training update, decode and page release.

In the private D arm the coordinator offers queued checks to idle workers
immediately after accepting the whole nonblocking poll. It charges the
dispatch to result handling and the usual worker dispatch timer. The
release, fast-only, deferral and drain boundaries remain in place.
Ordinary training and S keep the previous scheduling points.

* Use the Rust scheduler's preview. Commit only check assignments through
  the existing send and retirement paths. A preview leaves fast and
  solver jobs in place, including a pending stateful probe.
* Retain per-stage FIFO order, the batch limit of eight, the preference
  for direct checks and the turn for a waiting cross-target check after
  eight ordinary checks. Dispatching each submission separately would
  hide the rest of a burst from the scheduler.
* Keep each cursor owned through collection. The tests exercise direct
  bursts, mixed priorities, a reserved recipient, failure before or during
  send, preservation of unsent work, peer survival and reopening from the
  pending list. Blocking polls retain their prior behavior.

Earlier starts can change which replies are ready at the next poll.
This can change discovery order and the training data available later.
The trial preserves scheduling policy on identical inputs. Live training
trajectories remain asynchronous.

## Local controls

Use three fixed-work pairs in S/D, D/S, S/D order on Linux. Keep the
same warm pool of 2 fast, 12 solver and 14 check workers. Only the check
workers receive jobs. Replay 128 release groups per observation through
`Run.batch` with a fixed stream in place of upstream fitting, training
and model generation. Poll to drain all outstanding jobs at each indicated
boundary. Verify every cursor returns once without error.

| Workload | Jobs per release | Drain | Coordinator block |
| --- | --- | --- | --- |
| Direct burst | 28 direct | Each release | 56.4 ms every eighth release |
| Mixed | 2 direct, 4 cross-target, 2 visible | Every two releases | Same |
| No pause | Same mixed stream | Every two releases | None |

The deliberate sleep models a possible blocking interval. Its duration
uses 7.05 ms of observed sampling per page across the eight pages of a
64-prompt decode. The fixed stream starts at check submission, bypassing
the upstream recipient selection and duplicate filters. It can repeat
the same target across releases. The HIP observations do not establish
this distribution of blocking time or the frequency of bursts.

Take monotonic timestamps at submission, batch assignment and child
start. Assignment-to-start includes waiting behind earlier batch
members. Compute each p95 independently. The p95 values cannot be added.
Compare the median of three paired percentage reductions with both
3% and the S range divided by its median.

### Repeated qualification under CPU contention

Use the seven short [admission cases](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/admission_cases.py)
with 20 or 100 signed, shifted, sparse, wide, loop or mismatching terms.
Rotate cases with release number and position. Use pooled Wasmtime,
shared indexed execution and the same private warmed SQLite cache on both
sides. Check the independent expected evidence after timing. All 33,792
jobs returned once, including 30,720 audit publications. The test and
build load shared a quota of four CPUs. The cgroup reported 231 s of
cumulative throttling over 249 s of timed observations. Treat the
differences as sensitivity under contention.

Each cell gives the median of the three run-level p95 values in ms for
S and D. The final two columns use paired direct arrival-to-start p95.

| Workload | Direct to assignment | Direct assignment to start | Direct total | Cross-target total | Paired reduction | S spread |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Direct burst | 77.56 / 28.73 | 102.56 / 100.17 | 134.21 / 105.80 | — | 21.2% | 23.2% |
| Mixed | 62.83 / 8.84 | 35.04 / 30.33 | 73.99 / 32.79 | 83.41 / 64.01 | 56.6% | 10.9% |
| No pause | 16.06 / 7.92 | 30.30 / 26.97 | 31.87 / 27.20 | 61.89 / 67.48 | 14.0% | 6.0% |

For direct bursts, assignment improved by 63.8% against 14.4% spread.
Waiting for child service dominated the residual delay, and the total
reduction fell inside the control spread. Mixed direct p95 improved in
every pair. The no-pause control had one direct regression, and median
paired coordinator CPU time increased 29.8% against 18.2% spread.
Elapsed time fell 21.1% for direct bursts and grew 12.4% and 3.3% for
mixed and no-pause groups. The respective control spreads were 14.2%,
55.6% and 4.5%. The low cost of an empty scheduler preview does not
establish how concurrent delivery will affect the rest of the application.

### Scheduling control

Repeat the same three pairs with the existing
[`echo` handler](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/trial_workers.py), a 4 KiB payload,
and no catalog, execution or SQLite access. This isolates the queue and
process path. The CPU cgroup was throttled in 384 of 386 measured quota
periods. Warm-up and shutdown were outside the timed intervals.

| Workload | Direct p95 ms S / D | Cross-target p95 ms S / D | Direct paired reduction | S spread |
| --- | ---: | ---: | ---: | ---: |
| Direct burst | 77.36 / 23.71 | — | 67.7% | 11.5% |
| Mixed | 62.43 / 22.71 | 63.70 / 28.43 | 68.0% | 16.9% |
| No pause | 3.96 / 4.62 | 5.99 / 5.91 | −16.5% | 21.5% |

The no-pause difference in direct p95 fell inside control variation.
Elapsed time fell 23.1% on bursts and 16.7% without pauses. The mixed
case exposed a risk despite faster starts. Two D observations took
3.20 and 3.30 s versus 2.09 and 2.18 s in S. The third took 1.48 versus
1.75 s. Median paired elapsed time increased 51.5% against 20.3% spread,
and owner CPU increased 136.8%. Concurrent builds and tests limit
attribution. No throughput or CPU saving is established.

## Decision

Keep D private. Inspect D/S on the workstation for a reduction in
arrival-to-assignment p95 that also improves arrival-to-start. Check
the direct p95 guard against R, the p99 tails and cross-target waits,
page throughput, dispatch time, publications, training and losses.
If time after assignment dominates, earlier dispatch alone has limited
leverage. The control remains available without changing queue policy,
worker counts, the save format or catalog data.
