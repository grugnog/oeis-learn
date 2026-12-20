# Whole-system discovery profile on AMD Strix Halo

**Updated 20 December 2026.** The [comparative assessment](refresh.md) and
[revised action register](refresh.md#revised-action-register) now guide
Spec 007. The refresh sustained 924.04 submissions/s with 12 check workers
versus 935.56 with 14 in the original. The two observations cannot isolate
the effect of worker count. Investigate exact program comparison alongside
worker coordination and CPU/GPU contention. The original analysis below
preserves the baseline, its assumptions and its ranking.

## Original assessment

[Spec 006](spec.md) · [Measurement tables](measurements.md) · [Ranked scenarios](measurements.md#ordinary-scenarios) · [Action register](#action-register) · [Reproduction](#reproduction-and-acceptance)

**Keep the current discovery settings. Investigate worker coordination and CPU/GPU sharing together.** During 65 minutes of steady-state discovery the learner submitted 3,651,233 proposals, decoded 20,571,981 tokens, made 38,531 updates and qualified 28 new sequence IDs. This gives **935.56 proposals/s including recurring pauses**, or **984.13/s in intervals clear of full collections and publication**. The full post-settlement rate was 25.83 new IDs per active hour. One measurement cannot establish a change in long-run yield.

Three findings drive the recommendation.

1. **A busier GPU often delivered less work.** In 111 pairs at similar positions in the search, higher CPU demand coincided with slower sampling in all 111 and lower proposal throughput in 103. The calibration independently shows that competing CPU copies can reduce device throughput. The experiment does not isolate a power limit.
2. **The next input often waited on the worker pipeline.** Worker coordination occupied 32.5% of ordinary coordinator time and 64.3% of the measured update-to-input gaps. Fast jobs averaged 27.7 µs of service. Moving replies, collecting them and refilling slots often took milliseconds. During sharp slowdowns the check pool approached capacity.
3. **Long pauses are real but bounded.** Four full garbage collections and one periodic checkpoint spanned 193.30 seconds, 4.95% of the window. One collection ran on another thread while the coordinator appeared stuck in sampling. A phase label alone can misidentify the expensive code.

![Ordinary proposal throughput, visible queue depth, process CPU cores and sampled GPU clock on a common timeline, with full collections and the checkpoint highlighted. Matched intervals average 1,021 versus 910 proposals per second.](timeline.svg)

## Evidence and scope

The [offline reader](../../scripts/profile_review.py) verified the returned HIP archive. Manifest SHA-256
`18a6c302b01fbef5a82acdf1d4c5befe8ad811747e338d052ec0b1bb7674bb12`.
The profile ID is `6336a51ebce020ba12e35dcdbff6b85370fa7a8ea434a04823a29db619455368`.
Capture and reader checkout [4f54c582](https://github.com/grugnog/oeis-learn/commit/4f54c582e48cebacb7953d7bd770fd922a9e7fe5), analysis digest
`85d2afd1f1eaa98e27fa16516e53d8b71f9641b92a080ed9b140a75489de2ccf`.
The 5,162,891-byte ZIP expands to 38,047,176 bytes. Export reduction level 0. The compact evidence retains hardware, software, timing and workload fingerprints. No local logs, raw stacks, catalog records or checkpoints are included here.

The source recheck passed. Each learner used a disposable copy starting at G7, two fast, twelve solver and fourteen check workers, a 30 s solver limit, batch sizes 64 for proposals and 32 for training, independent draw rate 1 and 100% comparison coverage. The ordinary writer was `reference` with zero fallbacks. Host Linux 6.18.50, x86-64, 32 logical CPUs, Python 3.13.15. Learner Python 3.12.3, PyTorch 2.15.0+rocm10.2.0, HIP 7.17.26434, gfx1151 with 20 reported compute units. See `manifest.json` fields `runtime`, `image`, `tools` and `passes`.

| Pass | Attempt and coverage | Active or gated s | Proposals/s | Tokens/s | Updates/s | Verified exit |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| System | 1 complete, representative | 3,902.727 | 935.56 | 5,271.2 | 9.873 | G9 |
| Python | 1 complete, wall stacks and handoffs | 121.052 | 791.78 | 4,511.4 | 8.302 | G8 |
| Native | 2 limited, learner counters only | 60.094 | 978.45 | 5,543.7 | 10.251 | G9 |
| ROCm | 1 complete, trace | 10.000 | — | — | — | G8 |
| Training | 1 complete, Kineto | 10.014 | — | — | —¹ | G8 |
| Calibration | 1 limited, two unsupported counters | 21.157 | — | — | — | No learner |

¹ The 71 training update records include one that straddles trace start. They do not establish an ordinary rate. Calibration time is the reported trial interval.

The earlier failed run and recovered partial interval contribute **zero** work to these totals. Compared with the preceding archive of this profile, only the native pass entry changed. The retry detected `perf` and verified a new learner save, but still returned `perf unavailable`. There are no native site records. The [collector at capture time](https://github.com/grugnog/oeis-learn/blob/4f54c582e48cebacb7953d7bd770fd922a9e7fe5/scripts/profile_capture.py) used the same reason for several recording and decoding failures. The archive cannot establish which one occurred.

Only the system window measures ordinary throughput. Separate clocks and disposable copies preclude joining passes by timestamp. Model / independent / edit / transfer shares were approximately 33 / 33 / 29 / 4% across the three counter windows. Python and native recorded zero timeouts and no routine save. Python reached 84.6% of ordinary submissions/s, native 104.6%. A drain took 315 µs per call with detailed Python diagnostics, 118 µs in ordinary summary mode and 99 µs in the native attempt. Hook work, worker order, CPU load and region mix all vary. There is no matched instrumentation-off arm to identify observer cost. The short passes locate mechanisms, with no direct extrapolation of their times.

## Steady-state throughput

The [measurement gate](../../scripts/profile-hip.py#L330-L343) waits for settled worker sizing and warm-up. The system clock started after 300.116 s of warm-up following the first live report. All five learner passes recorded a 2 / 12 / 14 split. The three passes with progress windows each have a single [compatible settings period](../../src/oeis_learn/discovery_windows.py) and identical worker settings. All 3,295 in-window system resource readings are marked `measure`. No worker ramp, restoration, final drain or exit publication enters the rates, comparisons or optimization priorities.

| Post-settlement view | Intervals | Seconds | Submissions | Submissions/s | Tokens/s | Updates/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| All ordinary work | 741 | 3,902.727 | 3,651,233 | 935.56 | 5,271.2 | 9.873 |
| Outside full GC and save intervals | 736 | 3,694.743 | 3,636,121 | 984.13 | 5,544.5 | 10.386 |
| Same filter, dropping another five minutes | 676 | 3,393.502 | 3,352,661 | 987.97 | 5,567.2 | 10.421 |

Use the first row for sustained discovery. The second describes processing between long pauses. It removes five **whole** reporting intervals, including 15,112 submissions done around the pauses. Both retain normal deferrals, short collections and worker replacements. In the pause-filtered view worker coordination accounts for 34.19% of elapsed time, generation 28.67% and training-specific operations 14.65%. Their ordering is unchanged. The last row checks for residual ramp effects by keeping only intervals starting at least 300 s after the measurement gate. This changes the pause-filtered rate by 0.39%. CPU demand versus sampling time correlation stays at +0.89. First IDs are available at window boundaries, so yield uses only the full post-settlement window.

## From proposals to discoveries

The `system` row of `windows.jsonl` has one continuous segment. The right and left counters independently give
734,955,827 − 731,304,594 submissions, 1,423,035,906 − 1,402,463,925 tokens, 2,710,959 − 2,672,428 updates and 237 − 209 first IDs.
Active time is 18,040.751705396 − 14,138.024653994 seconds. Keep waits, GC and routine publication in the denominator. The inherited 480,487,428 submissions without origin did not change.

| Population | Submissions | First IDs | Per active hour | Per million total submissions | Per million of this source |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | 3,651,233 | 28 | 25.828 | 7.669 | 7.669 |
| Edit | 1,064,408 | 20 | 18.449 | 5.478 | 18.79 |
| Model | 1,217,583 | 6 | 5.535 | 1.643 | 4.93 |
| Archive transfer | 151,659 | 2 | 1.845 | 0.548 | 13.19 |
| Independent | 1,217,583 | 0 | 0 | 0 | 0 |
| Original recipient | — | 22 | 20.294 | 6.025 | — |
| Cross-target | — | 6 | 5.535 | 1.643 | — |
| 20–99 | — | 1 | 0.922 | 0.274 | — |
| 100–999 | — | 6 | 5.535 | 1.643 | — |
| 1000–10001 | — | 21 | 19.371 | 5.751 | — |

Source, route and band are separate partitions of the same 28 events. Independent proposals can contribute ancestors and future edits. Exposure, backlog and target difficulty differ. These counts cannot support changing search policy.

| Stage | Open + entered − exited = closing | Assigned attempts | Completed | Mean service ms | Worker s | Entries/submission |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Fast fit | 96 + 4,100,378 − 4,100,380 = 94 | 4,100,395 | 4,100,380 | 0.02765 | 113.4 | 1.1230 |
| Solver | 6 + 2,193,243 − 2,193,241 = 8 | 2,193,258 | 2,193,098 | 2.230 | 4,891.2 | 0.6007 |
| Visible | 8 + 1,809,300 − 1,809,301 = 7 | 1,809,307 | 1,809,301 | 1.595 | 2,885.9 | 0.4955 |
| Direct admission | 1 + 46,683 − 46,683 = 1 | 46,683 | 46,683 | 112.91 | 5,270.8 | 0.0128 |
| Cross-target admission | 8 + 149,510 − 149,510 = 8 | 149,512 | 149,510 | 170.44 | 25,482.8 | 0.0409 |
| Stateful probe | 0 + 0 − 0 = 0 | 0 | 0 | — | 0 | 0 |

Every stage balances, including the 143 solver exits due to wall timeout and 12 requeued peers. Assignment and completion are different events. The [source breakdown](measurements.md#work-by-origin) covers every successful completion and omits timed-out work. [The coordinator](../../src/oeis_learn/run.py) can retry a failed fit on a subset, so 449,145 excess fast entries are plausible. Neither the precise retry split nor solver-capacity dispositions survive the compact export. No new verification retry, promotion, conversion or requalification was recorded. Stateful edits (88,635) and stateful probes (zero) are distinct.

Of 15,904,447 recipient decisions, 15,736,390 hit capacity (98.94%), 17,593 hit the fanout limit, 954 were pending and 149,510 went to checks. These are extra opportunities to test, with no evidence about how many skipped recipients would have qualified. The 196,193 admission results divide two ways. Eligibility gives 182,631 ineligible and 13,562 eligible, including 13,534 repeats and 28 first IDs. Archive acceptance gives 3,765 accepted and 192,428 unaccepted. Counts come from `system.counters`, `flow`, `stages` and `endpoints.events`.

## The ordinary critical path

### Coordinator time

Each row groups exclusive phases from `system.phase_ns`. The [call and duration table](measurements.md#coordinator-intervals) gives individual spans, percentiles and GC intersections. Time in a called function is excluded from its caller in this budget. The call histograms retain the full invocation.

| Area | Wall s | Share | Main CPU s | During update-to-input gaps, s |
| --- | ---: | ---: | ---: | ---: |
| Poll, select, dispatch, drain and handle results | 1,268.12 | 32.49% | 685.90 | 979.80 |
| Encode proposal batch, sample, decode pages | 1,081.89 | 27.72% | 1,041.57 | 2.74 |
| Draw, targets, forward, prediction, loss, gradients and optimizer | 543.53 | 13.93% | 230.06 | 3.25 |
| Page release, donor parent, stateful input | 358.41 | 9.18% | 278.44 | 260.22 |
| Prepare, upload, chunk and sequence encoding | 283.96 | 7.28% | 234.21 | 48.54 |
| Catalog read | 171.93 | 4.41% | 159.81 | 171.93 |
| Checkpoint phases | 121.32 | 3.11% | 99.42 | 0 |
| Other | 73.57 | 1.89% | 72.28 | 56.97 |

Exclusive wall time 3,902.726992370 s plus the signed residual 59,032 ns agrees with active time to rounding. Main-thread CPU was 2,801.68 s, or 71.8% of one thread. The 960.28 seconds in proposal deferral (24.61%) already include polling and useful work. They cannot be counted again as available savings.

There were 38,530 completed update-to-next-input intervals totaling 1,523.44 s, mean 39.54 ms. Median and p95 fall within 33.55–67.11 ms, p99 within 67.11–134.22 ms. One gap remained open. These are host markers, with no guarantee the GPU was quiet throughout. Worker coordination accounts for 979.80 s, release for 260.22 s and catalog for 171.93 s. This identifies the work separating successive submissions even when device traces are hard to interpret.

### What limits the next page

[Run.batch](../../src/oeis_learn/run.py) polls for replies and trains pending work. Above 96 pending fast, visible and direct admission jobs it polls again for up to 50 ms and defers another page. Otherwise it can release work from a decoded batch. A slow check can therefore inhibit both generation and the next update. A busy coordinator can also delay dispatch or collection after a worker is free.

| Pool | Available slot s | Unassigned | Assigned outside service | In service | Average slots serving |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fast | 7,805 | 16.89% | 81.66% | 1.45% | 0.03 / 2 |
| Solver | 46,833 | 53.61% | 26.82% | 19.56% | 2.35 / 12 |
| Check | 54,638 | 15.58% | 22.81% | 61.61% | 8.63 / 14 |

`system.occupancy` uses slot-seconds. Assignment includes transport, batching and outstanding replies. In-service measures elapsed execution, including waits within a job. Adding together worker and coordinator seconds would overstate exposure.

The pause-filtered comparisons exclude the intervals intersecting a major GC or periodic save (`system.timeline.4147, 4325, 4492, 4590, 4619`). The remaining 736 intervals pooled 984.13 submissions/s. Ordinary pending depth exceeded 96 at 660 endpoints. The median had 90 fast jobs queued and five visible. The slowest twelve intervals below 500/s averaged 372/s, 91.1% check service, 69 visible jobs queued and 58.9% deferral. The fastest 74 averaged 1,129/s, 59.2%, four and 25.6%. These twelve dips cover only 60.3 s. Their diagnostic value exceeds their direct contribution to total elapsed time.

One example at `system.timeline.4313` delivered 1,463 submissions and 17 updates in about 5 s. Selection alone took 3.37 s, sampling 0.47 s. The check pool reached 94.2% service, ending with 82 visible jobs queued. Conversely `4617` ended a slow interval with only six visible jobs queued and 94 fast jobs pending. Snapshots miss within-interval changes. The [queue distributions](measurements.md#queue-distribution) and multiple signals are needed to interpret these cases.

**Fast handoffs.** The [worker collector](../../src/oeis_learn/workers.py) already coalesces wakes, then visits every slot. There were 2,719,826 drains and 65,427,459 empty queue inspections, about 85.9% of 28 visits per drain. It handled 25,332,743 messages for 3,923,950 assignments. Of the blocking deferral polls 1,283,258 woke for replies and 183 timed out. Shortening the poll timeout has little direct leverage.

The [Python handoff record](measurements.md#handoff-detail) independently shows why faster fitting alone may barely help. Among 106,478 fast services the median took 16–33 µs. Median queue delay was 67–134 ms, batch delivery 0.52–1.05 ms and completion to collection 4.19–8.39 ms. Median eligible-to-refill delay was 1.05–2.10 ms. A typical batch contained eight jobs. The 1,196 job-seconds waiting for collection overlap across jobs. They cannot be subtracted from a 121-second pass.

Eight cursors connect retained proposal and receipt examples. For one model draw (`python.diagnostics.612 → 1133`, model version 13,003,059), submission to start took 13.002 ms, service 26.2 µs and finish to collection 5.899 ms. A different fast receipt (`1202`) waited 502 ms after 19 µs of work. These bounded recent examples identify paths, with no claim of representative frequencies.

Fast relays suppressed 270,715 notifications and coalesced another 53,591. The summed time entering the wake lock was 33.27 s for fast and 168.76 s for solver threads. It includes descheduling and instrumentation. Several threads can wait together. The observed Python-to-summary ratio was 2.67 for elapsed time per drain. Test fewer frames and cheaper collection with summary timing off as well as on. Preserve slot order, process exits, wake delivery, timeout receipts and prompt sparse refill. [Spec 002](../002-improve-discovery-yield/workstation-performance-review.md#g95-focused-trial-results) found a sparse-refill regression when draining only ready slots.

**Checks.** Cross-target verification used 25,483 of 33,640 successful check worker-seconds (75.8%), about 6.53 slots on average. Eight cross jobs were pending at 671 of 736 endpoints. The model supplied 51,706 completions costing 11,280 worker-seconds. Independent draws supplied 79,069 costing 5,493 seconds. Edits and transfers were much dearer per completion at 457 and 494 ms. In the Python diagnostic both admission paths had median service 8–17 ms but p99 4.29–8.59 s. A few long jobs can occupy many slots. Cross admission used 828 worker CPU-seconds over 853 service seconds. Split the long cases by comparison, simplification, execution and reuse before tuning capacity. Six first IDs came through this route.

**Solvers.** Only about 0.0065% of attempts timed out, yet the nominal 143 × 30 s allowance is 4,290 worker-seconds. Occupancy implies 9,162 service seconds against 4,891 on completed jobs. The 4,271 s difference is consistent with expensive timeouts, subject to boundary and replacement effects. No observed solver replacement in the Python pass means no replacement latency distribution. Ordinary `flow.unresolved_cache_deltas` is 143. Preserve failures separately from wrong answers and preserve work limits.

### CPU sites and scheduling

`python.diagnostics.1538` contains 141,541 idle-inclusive wall samples across threads. [The reducer](../../scripts/profile_report.py) groups leaf names and filenames. The table ranks the larger categories within each role. Workers can be asleep inside the same bucket as useful work.

| Role | Samples | Leading leaf groups |
| --- | ---: | --- |
| Coordinator | 2,399 | Training 724, unresolved 719, generation 336, worker 330, data 161, wait 114 |
| Check | 33,586 | Simplification 18,845, worker 13,474, qualification 849, data 285 |
| Fast | 4,798 | Worker 4,770, generation 14, unresolved 12, fitting 2 |
| Solver | 28,788 | Worker 28,743, unresolved 31, generation 14 |
| Background | 69,571 | Worker 67,171, unresolved 2,399, solving 1 |
| Other | 2,399 | All unresolved |

The simplification cluster on checks is worth investigating alongside the admission tail. Python leaves cannot separate time in Rust, SQLite, Z3, memory management or execution under those frames. Non-main threads include relays and helpers. A ranking of native CPU functions would require the missing samples. Inspect attempt 2's **local** supervisor log for recording, target mapping and symbolization errors before requesting any more machine time.

Ordinary `system.timeline.580–3874` has 3,295 resource readings. The sums below cover schedstat deltas on observed threads. Blocked uses a wait-channel estimate. Multiple sleeping helpers can accumulate many seconds in parallel. Process CPU comes from a separate tick series and includes threads absent from the schedstat sample pairs.

| Role | Mean process cores | Running thread s | Runnable s | Estimated blocked s | Unclassified s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Coordinator and helpers | 1.04 | 4,023 | 147 | 370,960 | 3,122 |
| Fast | 0.08 | 310 | 8 | 7,150 | 336 |
| Solver | 2.36 | 6,889 | 24 | 80,600 | 2,778 |
| Check | 8.37 | 28,482 | 383 | 14,124 | 7,525 |

At least one thread was missing in 144 samples. Treat the scheduler figures as partial, particularly around replacements. The coordinator main thread ran 0.718 s/s and waited runnable 0.008 s/s, consistent with phase CPU. Total process demand averaged 11.85 of 32 logical cores, cgroup CPU about 12.06 and other host demand about 0.58. The cgroup recorded no throttle time and about 24.5 s of some CPU pressure. This leaves scheduling headroom, without establishing spare power or memory bandwidth.

## Shared resources and workload position

Reported device busy averaged 37.51% in the full ordinary sample series. That statistic alone is a poor optimization target. For the 736 shorter intervals above, associate each resource reading with the half-open report interval containing its timestamp. Average available samples within each interval, then weight intervals equally. Sample timing is nominally 1 s with a maximum interval of 1.25 s in this pass. The 147 lowest and 147 highest intervals by process cores give a useful first comparison.

| Mean | Lightest fifth | Heaviest fifth | Matched lighter | Matched heavier |
| --- | ---: | ---: | ---: | ---: |
| Process cores | 10.24 | 14.89 | 11.36 | 14.31 |
| Solver cores | 1.27 | 4.13 | 1.90 | 3.68 |
| Check cores | 7.83 | 9.67 | 8.33 | 9.52 |
| Reported GPU GHz | 1.615 | 0.718 | 1.341 | 0.798 |
| GPU busy | 28.9% | 48.1% | 34.4% | 48.0% |
| Reported power W | 115.73 | 119.57 | 117.44 | 119.56 |
| Sampling µs/token | 44.45 | 59.75 | 47.40 | 57.22 |
| Backward ms/update | 8.08 | 8.88 | 8.16 | 8.64 |
| Proposal deferral | 25.70% | 27.89% | 25.92% | 26.18% |
| Proposals/s | 1,074 | 844 | 1,021 | 910 |

**Matching procedure.** Slow regions repeat around 0.133, 1.337, 2.539 million submissions and around 0.556, 1.758, 2.962 million (`system.timeline.4041, 4293, 4532` and `4128–4129, 4378–4379, 4616–4617`). Use the approximate 1,203,000 offset identified in the earlier recovery as a proxy for workload position. The archive lacks exact pass and page identities for this series.

1. Traverse `system.timeline.4013–4753` in order. Assign each report the cumulative submission count since gate start plus half its own submissions, with the cumulative count taken **before** the report. Include all work in these positions.
2. For each unused interval of at most 10 s, take the nearest midpoint to its position plus 1,203,000, breaking ties earlier. Skip targets beyond the last midpoint. Reject an already used partner, one longer than 10 s, one over 2,500 submissions away from the target or one differing by less than two process cores. Mark both used only after accepting a pair.
3. Order within pairs by CPU demand. Use `phase_ns.sample` wall divided by tokens, `backward` wall divided by updates, and actual report durations for rates. The lighter and heavier groups of 111 reports each had pooled tokens per proposal of 5.647/5.607 and updates per thousand proposals of 10.52/10.58.

The heavier interval had lower measured clocks and higher µs/token in 111/111 pairs, fewer proposals/s in 103 and higher backward time per update in 86. At offsets of 1,200,000 and 1,206,000 the slower-sampling counts are 115/116 and 117/118. Restricting the original pairs to within five percentage points of check service, three of deferral and 0.3 tokens/proposal leaves 19 pairs. Sampling averaged 47.44 versus 55.55 µs/token, with throughput lower in 18/19 heavier intervals.

The unrestricted correlation of CPU demand with clock was −0.857, with sampling time/token +0.893, and of clock with time/token −0.818. Pairs share a trajectory, workloads can differ and CPU demand responds to throughput. These observations come from a single nonrandomized run. A shared package power limit, memory interference, clock response to short bursts and more difficult jobs are all plausible. Sensor power clustered near 120 W but reached 136 W. Maximum reported temperature was 49 °C. Package limits, CPU frequency and thermal residency were unavailable. No fixed power cap or GPU speedup follows from this association.

### Memory, catalog and evidence reuse

The same samples show median private memory 19.37 GiB, shared 0.87 GiB, PSS 19.42 GiB and summed RSS 20.17 GiB. Shared pages can appear multiple times in RSS. Peak sampled PSS was 30.05 GiB. At `system.timeline.1377` solver RSS reached 12.80 GiB and fell to 1.86 GiB at `1378`, during `4197` with three worker failures. The timing suggests investigating pathological jobs. It does not identify a particular solver or a leak.

Available host memory stayed above 90.9 GiB. Cgroup memory peaked at 40.08 GiB on its high-water counter, with zero swap, 152 major faults, 4.19 million pages scanned including 251,930 directly, and 0.282 s of some memory pressure. Check workers dominated minor faults at roughly 2.13 million/s. Minor faults do not measure disk reads. The single physical device series showed 9.9% busy time, 16.0 GiB read and 21.1 GiB written (512-byte sectors). Host I/O wait averaged 0.28%, cgroup some I/O pressure totaled 27.0 s. Device and host readings include unrelated processes. Specific database lock waits remain unmeasured.

- **Coordinator catalog.** Of 171.93 s, 96.60 s were nested main-thread GC. The remainder is 75.32 s. `system.catalog_cost` records 59.45 s inside page calls, 46.83 s sourcing data, 0.51 s validating, 313,895 source reads and 903,694 prompt hits. These counters can nest.
- **Worker data access.** `system.flow.catalog.*` has 1,823,606 lookups, 407,592 source reads, 89,446 window hits, 72,372 evictions and 15,812,247 prompt hits. Lookup/source/validation took 190/430/9.9 worker-seconds. `cache.*` recorded 106.6 s reading, 589.8 s writing, 4.0 s validating, 373,543 invalidations and 2,529 evictions. Service can overlap other workers and catalog activity.
- **Reuse.** Hits divided by hits plus misses in `system.tested_signatures` were 0.112% for fit, 0.096% for visible, 35.63% for comparison, 77.80% for qualification including 222 hot hits, 46.49% for extension and 34.07% for loop witnesses. Fit and visible evicted 5.79M and 1.81M entries. Comparison and qualification recorded 359.8M and 34.4M avoided calls. These counts have different costs and can span many terms per hit. Keep exact durable reuse. Isolate write amplification by namespace before changing ephemeral caches.
- **Space.** The working state grew 5.84 GiB across sampled endpoints, including 3.08 GiB tested signatures, 0.66 GiB lineage, 0.26 GiB archive and 1.83 GiB WAL growth. Free space fell 6.77 GiB. Repeated WAL cycles and checkpoint rotation preclude linear extrapolation.

## Recurring pauses

### Garbage collection on two paths

The [GC callback](../../src/oeis_learn/timing.py) runs on the collecting thread. `system.gc_generation_ns` totals 119.282 s of wall time across threads. Generations 0, 1 and 2 had 28,849 / 2,623 / 4 collections and consumed 29.912 / 17.475 / 71.896 s respectively. Corresponding CPU times were 29.626 / 17.149 / 71.745 s. Only 99.282 s occurred on the main thread and can be reassigned from coordinator phases without assuming overlap. Of that, 96.604 s sat within catalog reads.

| System timeline GC ID | Start s | Duration s | Thread alias | Coincident report or gap |
| --- | ---: | ---: | --- | --- |
| 6885 | 673.78 | 18.217 | 420231b3a722 | Report 4147 charged 18.54 s to sampling, only 0.32 s of sampling CPU |
| 9726 | 1,585.37 | 17.904 | 53fb3a851f12 | Gap 16880 lasted 17.925 s, dominated by catalog reading |
| 12396 | 2,441.17 | 17.985 | 53fb3a851f12 | Gap 17047 lasted 18.019 s, dominated by catalog reading |
| 14421 | 3,211.88 | 17.790 | 53fb3a851f12 | Gap 17174 lasted 17.832 s, dominated by catalog reading |

In the first event the coordinator process averaged 1.01 cores while its main thread ran just 0.036 s/s. The collector used 18.19 CPU-seconds. The three later events each saw the main thread running at 0.98–1.00 s/s. This supports a helper-triggered collection interrupting sampling and three main-thread pauses, though the portable thread aliases lack explicit owner labels. The event ring retained 11,814 examples across 29 thread aliases. Short collections can disappear between reports. The cumulative clock and generation counts survive. Investigate which long-lived structures remain tracked following [earlier archive compaction](../002-improve-discovery-yield/workstation-performance-review.md). Disabling GC across discovery could trade stalls for unbounded retention.

### Publication and durability

In `system.timeline.17309` the periodic G8 checkpoint occupied 2,947.281–3,068.688 s (121.407 s). The discovery clock's inner stall counter advanced 121.320 s. The outer markers include progress and setup. The last update preceded capture by 90 ms and the next arrived 27 ms after completion. At least 8,612 more updates are in subsequent whole reports. Average sampled GPU busy during the checkpoint was 0.25%.

The bundle was 1,500,157,433 bytes. Loop capture 47.14 s, parent packing 37.88 s and generation commit 25.16 s together occupied 90.7% of the marker interval. Bundle serialization 4.49 s, training snapshot 3.30 s, hash 0.64 s, file fsync 0.57 s and directory fsync 0.004 s were much smaller. The exclusive write wrapper spent 0.019 s outside nested operations. It is unsuitable for calculating disk throughput. Commit work coincided with 1.83 GiB WAL growth. Splitting transactional work and locks would clarify its cause.

[Publication records](measurements.md#checkpoint-and-restart-detail) separate the periodic save from exit work. Only G8 on the system pass affects steady-state throughput.

## Model and device path

### Ordinary work

[Page release](../../src/oeis_learn/run.py) took 351.60 s across 152,202 calls (2.31 ms/call, 273.03 CPU-seconds). It draws independent structures, builds edits, records novelty and releases proposals. Measured edit operations comprised 345,954 constant refits, 629,819 expression mutations and 88,635 stateful mutations. Transfer included 75,068 mutations and 76,591 refits. The compact file does not split time by operation. Released pages lagged their proposal version by 0.88 updates on average. Combining pages or changing draw order may change downstream choices.

The [reference sampler](../../src/oeis_learn/writer.py) took 1,051.71 s and 1,012.24 main-thread CPU-seconds over 19,026 calls. It averaged 51.12 µs/token and 53.42 decode steps per call. Tokens divided by 1,016,371 steps imply 20.24 active rows per step at nominal width 64. Token readback, grammar work, small launches and changing batch shape are plausible contributors. The archive lacks a live writer comparison. [Spec 005](../005-device-resident-grammar/decoder-results.md) showed how faster fixed sampling can lose its advantage elsewhere.

There were 57,557 shared preparation and encoding calls, exactly 19,026 generation batches plus 38,531 training updates. Preparing input took 48.26 s, uploading 63.64 s, chunk encoding 147.03 s and sequence encoding 25.03 s. Of 2,450,551 feature requests, 308,156 required computation. Logical input totaled 10.47 GB, about 182 kB/call. Input terms filled 45.52M of 48.92M positions. This count measures logical data, with no guarantee each byte crossed a device boundary.

Training used 1,232,992 examples. Draw and target preparation took 5.72 and 23.35 s. Forward/loss wrapper, prediction and loss took 55.16, 45.47 and 28.18 s exclusively. Clearing gradients took 11.33 s, backward 318.78 s and optimizer 55.54 s. Backward averaged 8.27 ms/update with only 10.94 s total main-thread CPU. Device work, earlier queued work, runtime waits and autograd helpers could each explain parts of the difference.

Targets filled 45,462,778 of 93,090,336 positions (48.84%, mean 36.87 useful of 75.50 allocated per example). Padding is substantial but reducing it cannot be assumed to halve step time. Preserve draw order, valid masks, gradients and replay. The last 512 update examples in each of system, Python and native all advanced the consumed version by one. This is a sample of version continuity, insufficient to establish cross-build equivalence.

### Device timeline reconstruction

The [trace reducer](../../scripts/profile_report.py) fits three clock anchors per trace and sweeps clipped activity endpoints. Use the **union** of kernels and copies for elapsed busy time, with host API union separately. `rocm.diagnostics.0` and `training.diagnostics.0` both have zero reported loss, unknown time, uncovered edges, unmatched device records and duplicate copies. Each 10 ms activity series reconciles exactly to its parent totals.

| Observed quantity | ROCm | Training |
| --- | ---: | ---: |
| Gate ms | 10,000.175 | 10,013.592 |
| Kernel count / union ms | 193,089 / 826.780 | 212,483 / 1,395.876 |
| Copy count / union ms | 210 / 2.531 | 244 / 3.213 |
| Concurrent device ms / kernel-copy overlap ms | 0 / 0 | 0 / 0 |
| Device busy ms | 829.311 (8.29%) | 1,399.089 (13.97%) |
| Device idle ms | 9,170.864 | 8,614.503 |
| Host API records / union ms | 3,133,124 / 2,027.027 | 302,635 / 1,509.165 |
| API and device intersection ms | 140.330 | 239.904 |
| Neither API nor device ms | 7,284.166 | 7,345.242 |
| Idle gaps below 10 ms / total ms | 193,196 / 4,649.766 | 212,611 / 4,172.207 |
| Idle gaps ≥10 ms / total ms | 103 / 4,521.097 | 117 / 4,442.295 |
| Clock scale drift / residual / uncertainty | +2.24 ppm / 7.3 µs / 75 µs | +69.86 ppm / 348 µs / 1,873 µs |

Both short and long gaps matter. Observed mean kernel duration was 4.28 µs in ROCm and 6.57 µs in training. Direction was unresolved for 15,678,176 ROCm copy bytes. Kineto classified 17,919,424 bytes as host-to-device. A blocked host readback need not appear as a separately labeled bulk copy. The small copy unions do not rule out dependency costs. API scopes differ substantially across tools. Eight machine samples per gate averaged 23.0% and 33.4% GPU busy respectively. Their cadence, machine scope and hardware definition differ from the clipped process traces. Neither source identifies ordinary device idle precisely.

**Launch dependencies.** All 193,299 ROCm links used the unique issuer/parent fallback. All 212,727 training links used correlation IDs. Signed device start minus API return in µs had min / median / p95 / max of −2,016 / 4.16 / 48.16 / 1,508 and −1,264 / 3.95 / 441.76 / 12,089 respectively. Negative values allow execution before return. A positive offset can include previously submitted work. The archived launch exemplars (`rocm.diagnostics.104–135` and `training.diagnostics.118–149`) illustrate both rules. Clock uncertainty constrains sub-millisecond alignment to external host markers.

[The complete gap index](measurements.md#device-idle-intervals) assigns all 220 long gaps by largest overlapping host category and following activity. At the start of every long gap there were zero linked, already returned submissions still awaiting launch under the reader's definition. In-progress API calls, fences and unsampled host work remain possible.

- Worker spans contributed the largest summed host interval in 70 ROCm gaps totaling 2.197 s and 85 training gaps totaling 2.831 s. Generation led 22 and 27 totaling 1.597 s and 1.121 s. The remaining 11 and five were training or unresolved. Spans can nest. These counts describe co-occurrence.
- The longest ROCm gap (`23`, 166 ms) followed a kernel and ended at a copy. Data and generation each cover about 148 ms of it. The original ROCm gap rows lack next-API timestamps because the capture-time gap lookup used direct keys even where the launch linker accepted parent evidence.
- In training, 114 of 117 next APIs began within their gap. The clipped interval before the next API totaled 4.256 of 4.442 s. IDs 25, 26 and 82 already had a call in progress. The longest gap (`10`, 139 ms) included unresolved and worker activity. This supports investigating the host's ability to submit the next dependency. It does not prove the device could run useful work throughout those gaps.

**Within training.** All 71 records in `training.timeline.1686–1756` form a continuous sequence of single-version increments ending at 13,003,218. Their clipped spans total 1.952 s. They contain 84,478 useful of 171,264 positions (49.3%). Only 0.189 s of long idle gaps intersected these spans. Most long gaps separated recorded updates or occurred in other work.

The device bins allow a bound without assuming uniform work. In each bin of length L, with busy time B and update intersection U, at least max(0, B + U − L) and at most min(B, U) overlap. Summing `training.timeline.684–1685` gives **0.577–0.716 s** of device work during recorded updates, 41–51% of the busy union. Shrinking and expanding each update at both ends by the reported 1.873 ms clock uncertainty widens this to 0.512–0.734 s. Operations can outlive their submitting update, so overlap does not establish ownership.

`training.diagnostics.150` links 29,185 autograd pairs with zero unmatched. The reducer counts 600,262 memory events and sums 2.993 TB of positive allocation sizes over the exported activity file. That sum can cover repeated temporary allocations and multiple memory domains. It cannot stand in for peak residency or DRAM traffic.

The bottom-up device labels are coarse. ROCm grouped 784.77 ms unresolved, 21.69 training, 20.01 data and 2.84 wait. Training grouped 1,323.28 ms unresolved, 39.29 training, 27.96 data, 5.35 wait and 3.21 allocation. Roughly 95% remains unnamed in both traces. A per-kernel or per-backward-operation ranking is unavailable. Regrouping the retained traces with stable operator and launch identifiers is preferable to guessing from names.

## Roofline and speed of light

[All 23 operator cases and ten references](measurements.md#capacity-and-roofline) completed. `calibration.capacity.0` ties the trial selection to the Python shape digest. Frequency, work and tail selections represent 348,343 of 1,923,785 warm-up calls (18.1%). This is call coverage, with unknown time coverage. The estimates below apply to synchronized replay of those shapes.

| Resource | Idle CPU reference | Competing CPU copy | Change |
| --- | ---: | ---: | ---: |
| Single-thread host copy | 36.04 GB/s | — | — |
| 16-thread host copy | 131.16 GB/s | — | 3.64× single-thread rate |
| Device copy | 214.64 GB/s | 205.23 GB/s | −4.4% |
| Pinned host to device | 80.40 GB/s | 75.34 GB/s | −6.3% |
| Pinned device to host | 64.46 GB/s | 67.57 GB/s | +4.8% |
| FP32 matrix multiply | 3.926 TFLOP/s | 3.544 TFLOP/s | −9.7% |

One competing thread sustained 16.49 GB/s. The FP32 reference block ranges were 3.908–3.989 versus 3.521–3.595 TFLOP/s. This is direct evidence that the device reference changed under the second condition. The order was fixed, clocks were uncontrolled and the reverse transfer improved. Shared memory, power and benchmark history remain alternatives. This single synthetic load cannot predict the gain from changing worker counts.

For the idle references the crossover C/D is **18.29 operations/byte**. Use the lower of sustained compute C and bandwidth D times modeled intensity. For example, projection `29` has 20,971,520 operations over 1,016,320 ideal bytes. Its 20.64 ops/B gives a bandwidth ceiling of 4.43 TFLOP/s, making compute the lower reference. It achieved 1.87 TFLOP/s, **47.7%** of that limit.

- Forward projections `28, 30` at one row reach about 0.4% and 2.1% of their ideal limits. Training projections `31–32` have high modeled intensity but reach just 5.3% and 10.7% of compute. Issue takes about 146 µs of 150 µs service in both. Host issue can itself block. Low fractions alone cannot distinguish launch, library and arithmetic inefficiency.
- Forward attention `14–16` reaches at most 8.2% of the modeled bandwidth limit. Training attention `18` reaches 24.7% of compute at length 76. Normalization `24–27` peaks at 21.9% of the modeled bandwidth limit. Small shapes have very little work to amortize dispatch.
- Embedding `21` reaches 97.55 ideal GB/s (45.4% of copy), compared with 34.48 GB/s for training `22`. Single-parameter AdamW `11–13` tops out at 6.54 ideal GB/s. These are byte models. Full multi-parameter updates have different dispatch behavior.

The [counter probes](measurements.md#hardware-counters) cover only `11`. Cache hit/miss counters were unsupported. Writes were all zero and the memory-busy sensor was absent. Dispatch-level FLOPs, real traffic and sustained CPU execution ceilings for fitting or checking remain unknown. No claim of measured bandwidth saturation, occupancy or ordinary compute utilization is justified. The live service fractions, process cores and trace unions measure different kinds of activity.

## Conditional savings

[All 43 quantified findings](measurements.md#ordinary-scenarios) retain the archive's order, costs, stable IDs and three scenarios. The five largest are below. These are **optimistic bounds on this window at fixed work**. The lower bound is zero.

| Finding | 10% cheaper | 25% cheaper | 50% cheaper | Throughput ceiling at 25% |
| --- | ---: | ---: | ---: | ---: |
| `system.sample` | 105.12 s | 262.80 s | 525.61 s | +7.22% |
| `system.release_page` | 35.12 s | 87.80 s | 175.60 s | +2.30% |
| `system.worker_drain` | 32.05 s | 80.12 s | 160.24 s | +2.10% |
| `system.backward` | 31.88 s | 79.69 s | 159.39 s | +2.08% |
| `system.handle_results` | 27.96 s | 69.90 s | 139.80 s | +1.82% |

For cost C, reduction r, exposure E, fixed parallel path P and floor F, the [reader](../../scripts/profile_review.py) saves
`min(E, max(C,P) − max(C × (1−r), F, P))` seconds, giving a throughput factor `T / (T − saved)`.
The primary scenarios assume E = C, P = F = 0. They cover exclusive coordinator time after moving nested main-thread GC once. No worker or microbenchmark supplies a matching device floor on the ordinary clock. Poll (314.82 s), select (299.33 s) and other (73.57 s) retain unresolved exposure. Never add separate bounds.

Three checks illustrate dependence on assumptions. They leave the archived ordering unchanged.

- **Concurrent work.** For `system.sample` assume hypothetically that worker supply takes 90% of the original aggregate sampling time on the same path, holding P at 946.095 s. All three reductions then save at most 105.12 s. With P ≥ C they save zero. This is a sensitivity test, with no measurement of P at this granularity.
- **Helper GC.** If the full `system.timeline.6885` collection blocked sampling, exclude its 18.217298066 s from both C and E for `system.sample`. With C = E = 1,032.999330 s and P = F = 0, the bounds become 103.30 / 258.25 / 516.50 s. The evidence supports coincidence and a likely stall. The precise blocked fraction is unknown.
- **Pause scope.** Applied directly to the four complete collections (71.895979 s) the same isolated-event arithmetic gives 7.19 / 17.97 / 35.95 s. Applied to the outer G8 publication (121.406657 s), it gives 12.14 / 30.35 / 60.70 s per such save. These alternatives overlap the original findings. Future frequency and exposure can change.

## Action register

The first experiment should vary host demand with fixed work. The first software prototype I would consider is cheaper worker communication. They could affect several phases and distinguish bottlenecks before another decoder comparison. The archive ranks individual accounting buckets by maximum saving. The investigation order also accounts for past negative trials, observer effects and which measurements can settle several questions.

Ratings refer to implementation complexity, correctness or operational risk, and uncertainty of end-to-end benefit, respectively. L, M and H mean low, medium and high. The suggested screening thresholds below are engineering judgments for prioritization. They do not change the acceptance criteria of any spec.

| Group and decision | Impact evidence | Complexity | Risk | Uncertainty | Smallest useful check and decision rule |
| --- | --- | --- | --- | --- | --- |
| **A. Investigate CPU/GPU sharing first** | `system.timeline.4013–4753`, `calibration.capacity.3–10`. Several phases move together. Confounding prevents a recovery estimate. | M, controlled host load | L, isolated replay | H, power versus bandwidth | Alternate identical generation and training shapes with idle, compute-only and copy pressure. Record CPU/GPU clocks, package limits and achieved traffic. A repeatable >5% loss outside block spread warrants a fixed-work worker-split trial. Otherwise concentrate on queues. |
| **B. Prototype cheaper replies and collection** | Ranks 3, 5, 12, unresolved poll/select and `python.diagnostics.1`. No demonstrated exposure for waiting itself. | M, relay protocol | H, order, timeouts and liveness | M, probe overhead | Replay identical completions under sparse and saturated load. Compare per-slot readiness, fewer frames and aggregated counters separately. Advance only if CPU/job falls ≥10% with no p99 refill regression, dropped wake, changed receipt or replay difference. |
| **K. Profile costly checks** | `system.stages.cross_admit`, `system.timeline.4313` and `python.diagnostics.1538`. Parallel worker service has no direct elapsed bound. | M, stage timers and reuse | H, qualification and evidence | M, strong tail and queue evidence | Split admission by simplification, comparison, qualification and cache state. If a reusable substage consumes ≥25% of service in repeated congested regions, test exact evidence reuse. Require identical outcomes and full comparison coverage. |
| **D. Separate page construction costs** | Ranks 2, 24, 28. Only release has a sizable bound. | M, batch preparation | H, order and randomness | M, internal split missing | Time draws, edits, novelty and submission separately on fixed pages. Prototype only a component exceeding a quarter of release time. Check ordered proposals, budgets, RNG, versions and continuation exactly. |
| **F. Attribute training and padding** | Ranks 4, 10–11, 15, 17, 21–23. `training.diagnostics.150` and `calibration.capacity.17–33`. | H, autograd and shape changes | H, gradient and model drift | H, asynchronous attribution | Relink saved launches to update IDs, backward and preceding work. Replay the same examples and masks at fixed lengths. Pursue less padding or fewer launches only if synchronized step time drops ≥10% with identical updates and replay. Defer draw and gradient-clear changes in isolation. |
| **L. Bound solver outliers** | `system.timeline.1376–1379, 4197` and `system.worker_failure_causes`. Recovered worker time can be hidden. | M, per-attempt telemetry | H, censoring or bias | H, rare events | Record anonymous job shape, age, work used, peak RSS, replacement and queue delay on timeouts. If a repeatable family dominates timeout seconds or memory spikes, improve that fit path under unchanged limits. |
| **E. Defer a new writer change** | Ranks 1, 18, 26. `system.writer` and Spec 005. | H, state and graph capture | H, probability and replay | H, shifts work to checks | First separate host launch, readback and sampling CPU at equal clocks. Only reconsider a retained backend if ordinary paired throughput improves under the existing correctness and adoption gates. Small wrapper costs do not justify separate changes. |
| **G. Investigate input packing** | Ranks 6, 9, 13, 20 and `system.counters`. Tiny traced copy union limits a pure transfer explanation. | M, buffer lifetime | M, layout and reuse | M, host-heavy encoding | Compare packing and chunk encoding on identical mixed shapes. If batching cuts ≥10% of the combined path without changing feature bytes or introducing waits, test it in discovery. |
| **C. Reduce full-collection pauses** | Rank 7 and the four GC IDs. | M, tracked-object inventory | M, retention | M, owner unknown | Count objects visited and reclaimed by generation and owner during stopped-state replay. Pursue compact immutable structures if full pauses halve without memory growth. Keep cyclic collection enabled. |
| **H. Improve state representation before storage tuning** | Ranks 14, 16, 19, 25, 27 and 29–43, `system.timeline.17309–17310`. | H, checkpoint compatibility | H, durability | M, one routine save | Replay capture and packing independently. Consider reusable verified blocks only if ≥20 s/save can be removed with equivalent load, interrupted-save recovery and old-save readability. Leave hash, fsync, rotation and other small wrappers intact. |
| **I. Measure cache costs and retain catalog grouping** | Rank 8, `system.flow.cache.*` and `tested_signatures`. Worker writes overlap service. | M, per-cache instrumentation | H, stale proof reuse | H, marginal cost unknown | Split CPU, lock wait, bytes written and avoided execution by namespace. Reconsider low-hit transient writes only where measured maintenance exceeds avoided service. Preserve historical eligibility, validation and durable comparison evidence. |
| **J. Close attribution gaps first** | `system.other`, `manifest.passes.native`, `rocm.diagnostics.0` and `training.diagnostics.0`. No direct throughput bound. | L–M, offline classification | L, local data | M, retained detail unknown | Inspect existing logs and regroup local symbols, copies and synchronization sites. If a previously unresolved group exceeds 10% of device service or repeatedly precedes long gaps, promote it. Request new tracing only for unresolved decisions. |
| **M. Keep policy and hardware unchanged** | `system.endpoints.events`, `system.timeline.580–3874`. No matched alternative or useful-work ceiling. | L to retain | L to retain | H for alternatives | Revisit only with matched discovery evidence or sustained resource pressure. Avoid increasing audit capacity, shortening solver deadlines, adding workers, buying RAM or replacing storage on these observations alone. |

For an eventual adoption trial, use same-save copies, alternating order, ordinary windows with saves and post-save training, and an instrumentation-off sensitivity check. Require a gain beyond run variation, no correctness regressions and comparable qualifying work. A change that saves a local phase but worsens deferrals or changes what gets searched needs separate review. No optimization was tested in this assessment.

## Reproduction and acceptance

Use the [offline command](quickstart.md#review-offline) with the matching archive and an empty output directory. Verify the manifest digest above before comparing. The reader validates member hashes and schemas and rebuilds `summary.json`, `review.md` and per-pass SVGs. Work on one pass at a time. The original raw evidence remains on the workstation. The reader can verify compact contents and check recorded identities, but cannot independently reopen local checkpoints from the ZIP.

Use `windows.jsonl` rows by pass. For timeline, diagnostic or capacity references in this assessment, a range following an ID inherits the same pass and table prefix. For example `system.timeline.4013–4753` means items 4013 through 4753 inclusive. Read rates from right-minus-left counters divided by active elapsed seconds. Sum interval numerators before dividing for pooled rates. Comparisons labeled means average per-report values.

| Requirement | What can be reproduced | Coverage boundary |
| --- | --- | --- |
| FR-005 | `system.endpoints`, all 741 work intervals and first IDs | First IDs by source, band and route are marginal counts |
| FR-006 | `system.stages`, `flow`, `by_source` in the rebuilt summary | Retry and solver-skip subtypes incomplete |
| FR-007 | `system.phase_ns`, `calls`, `input_gap_phase_ns`, timeline 4754–17308 | Recent GC and longest-gap rings are bounded |
| FR-008 | `system.occupancy`, `python.diagnostics.1`, receipt examples 1026–1537 | Handoffs are diagnostic. No timed replacement example |
| FR-009 | `system.timeline.580–3874`, `python.diagnostics.1538` | Native CPU profiles unavailable on both attempts |
| FR-010 | `system.counters`, `training_metrics`, `system.diagnostics.1–512`, `training.timeline.1686–1756` | Allocation and gradient attribution partial |
| FR-011 | `system.catalog_cost`, `tested_signatures`, `system.timeline.17309–17310` | Specific lock times and some trace-pass publication details absent |
| FR-012 | Resource and work intervals in per-pass charts, [ordinary timeline](timeline.svg) | Machine-wide sensors, sampled waits, no memory-busy sensor |
| FR-013 | `rocm.timeline.753–1753`, `training.timeline.684–1685` and both gap sets | Fences, some caller identities and many kernel names unresolved |
| FR-014 | `calibration.capacity.0–40` | 23 selected replays, 10 references, limited traffic and cache counters |

### Checks against the spec

- **SC-001.** [CPU rehearsal](quickstart.md#cpu-rehearsal-observations) covers interruption, integrity and controlled continuation. The current review reran the collection, accounting, device, review, trace and dispatch CPU test modules. All 67 tests passed. Source verification and matching pass reuse held in the returned profile.
- **SC-002.** The same profile contains a verified representative measurement longer than 3,900 active seconds, periodic G8, resumed updates and verified G9 exit. Native and calibration remain explicitly limited.
- **SC-003.** All 741 submission, token, update and failure deltas reconcile to their window totals. Source partitions and six stage balances reconcile. No inherited credit.
- **SC-004.** Ordinary phase discrepancy was under 0.1 ms. Detailed timings and known-delay fixtures distinguish service from collection. GC is charged once. Diagnostic omissions are listed above.
- **SC-005.** The device unions and all 220 long plus 405,807 shorter idle intervals reconcile at nanosecond precision in the archive. Individual causes remain open where evidence is missing.
- **SC-006.** The appendix records each trial's inputs, observed rate, applicable bound and limitations. The arithmetic test with 1,000 operations/s and 100 B/s at 2 operations/B yields 200 operations/s.
- **SC-007.** The sensitivity table covers all positive eligible costs at 10/25/50%. Halving a serial 20% share gives 1/0.9 = 1.11×. The same change on a completely hidden path saves zero.
- **SC-008.** The compact archive fits the 30 MiB budget. The [appendix](measurements.md) preserves the original order and the decision groups above identify follow-up evidence, including where the correct action is to leave behavior unchanged.

## Measurement follow-up

The [follow-up collector](contracts/review.md#follow-up-measurements) addresses
the measurement gaps above. The assessment and appendix describe the original
capture. Rebuilding that compact archive reproduces the 43 ranked scenarios
and both 935.56 and 984.13 proposals/s rates. The current reader withholds
measured utilization when either traffic counter returned only zeros.
This applies to the recorded write counter and leaves the ideal-byte estimates
unchanged.

The [refreshed measurement tables](refresh-measurements.md) cover the new
worker intervals, device links and CPU pressure controls. The native decoder
and hardware counters still limit attribution. [Regrouping retained traces](quickstart.md#regroup-existing-device-traces)
remains available for a specific device question. The refresh establishes
priorities and leaves performance claims to controlled trials.
