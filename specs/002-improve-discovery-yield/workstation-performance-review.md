# Where the learner spends its time

Spec 002 workstation performance review, 5 December 2026. A full ID counts one previously unsolved sequence whose program passed all 20 visible and 80 independently checked reserved positions.

The best-supported throughput opportunity is the path between CPU decisions and short bursts of GPU work. Small model calls and CPU-side preparation repeatedly leave short gaps between GPU operations.

| Ordinary search | Measured result | What the result means |
| --- | --- | --- |
| Discovery | 74 full IDs in 30 m 8 s | 147.3 full IDs/hour, 27.35 per million submissions. The learner added 25 short IDs as a separate outcome. |
| Capacity | 18.5% host CPU, 33.2% GPU busy | The container averaged 5.79 logical CPU equivalents. At its lowest, system memory still had 88.53 GiB available. |
| Coordinator | 42.9% model generation, 26.3% polling/results, 24.5% training | A separate warm Python sample places most serial coordinator time in these three activities. |
| Decoder | 2,572 grammar-mask uploads paired with 2,572 token readbacks | Every pair matched the number of live sequences. Steps with eight or fewer live rows used 40.8% of steps for only 5.65% of tokens. |
| GPU timeline | 281,824 kernels in 10.001 s | Median kernel duration was 1.92 µs. The device spent 2.40 s in long gaps immediately after one multi-tensor update kernel family. |
| Recovery | 25 m 53 s to resume | Rebuilding and validating archived examples took 18 m 19 s. This is the largest repeatable saving for restarts and benchmark turnaround. |

## Priorities

**First,** tag the update-to-next-input interval and measure ready work on each lane. Then target decoder handoffs, small-batch overhead, catalog page handling and coordinator result delivery. Each has a visible cost in this capture.

**In parallel,** break down archive recovery and the long main-thread pauses. Preserve bounded Z3, independent WASM checks and the combined trial policy while comparing performance changes.

**Judge success by discoveries.** Report useful work per second and verified full IDs per million submissions alongside full IDs/hour. Faster sampling can change which proposals survive, which model version produces them and what the learner trains on.

The speedup estimates below are sensitivity calculations. The capture measured the existing code. See the [ranked opportunities](#which-engineering-changes-deserve-time-first), [next workstation comparison](#next-workstation-comparison) and [evidence register](#evidence-register-and-calculation-notes).

## What the three measurements cover

The ordinary run answers how fast the learner worked. The Python and ROCm windows explain mechanisms on a second copy of the same stopped state.

| Evidence | Scope and disposition |
| --- | --- |
| Ordinary system window | 18:52:18–19:22:27 UTC. Five minutes of warm search preceded collection. Two-second sensors gave 905 samples over 1,808.11 s. The start/end learner records span 1,808.09 s. The repaired log contains 345 progress records, including 85 recovered records. |
| Warm Python sample | 21:00:41–21:01:42 UTC controller window. py-spy sampled at 20 Hz with idle threads and subprocesses included. 56 thread profiles × 1,199 samples = 67,144 observations. The coordinator main thread represents 59.95 s and the attach log reported zero errors. |
| Warm ROCm trace | 21:01:48–21:01:58 UTC. Resume and pause both returned success. Kernel, copy and API timestamps lie inside the measured 10.001061 s gate. One GPU, one dispatch queue/stream, two host threads issuing device work. Dispatches and copies have complete timings. |
| Recovered collection | The original summary raised `KeyError('pid')` and an earlier attach preflight failed. The accepted retry and its full-sized database are explicitly named in `recovery.json`. The successful toy preflight had 78 Python thread samples, 678 kernels and 5,424 HIP calls. Only warm learner records enter the analysis. |
| Independent copies | Both started at G95, model 9,798,882, checkpoint a7d8c223…11390. Ordinary status advanced to G96, reaching model 9,835,022 by window end. The trace copy stopped cleanly at its own G96, model 9,805,203, digest ca5c36f3…e6932. The two G96 labels refer to different disposable publications. The main run stayed stopped at G95. |

### Hardware and configuration

Ryzen AI Max+ 395, 16 physical cores / 32 logical CPUs, Radeon 8060S integrated GPU (gfx1151, 40 compute units), 124.95 GiB OS-visible RAM, one NVMe drive, Linux 6.18.50. PyTorch 2.15.0+rocm10.2.0, rocprofv3 1.4.2, py-spy 0.4.0. The measured learner used revision **9c4051d** and image **b03bda3b…59b5**. Controller revision **7032456** changes the profiler, workflow and tests.

Trial policy, two fast fitters, 16 solver workers with a 30 s whole-fit deadline, eight check workers, 64 proposals per model batch, 32 examples per update, independent draw rate 1.0, archive transfer and cross-target matching enabled.

On the trace copy, complete progress intervals gave 1,445 submissions/s just before py-spy (55.1 s), 1,423/s inside its window (55.3 s), and 1,108/s in the one fully enclosed ROCm progress interval (5.02 s). This shows why the ordinary run supplies rates. These short sequential intervals also sample changing work.

**Evidence** · `environment.json` · `learner-command.json` · `recovery.json` · retry before/after, phases, profiler receipts.

## Two pauses interrupt a steady search

![Ordinary run over 30 minutes. GPU and CPU use dip at the two shaded report gaps while the cumulative number of new full IDs rises to 74.](figures/g95-search-timeline.png)

Orange spans cover gaps between consecutive learner reports. The GPU line is the driver’s busy sensor. CPU equivalents come from the container’s accumulated CPU time. Times below are UTC on 5 December.

| Ordinary interval | Device and CPU evidence | Interpretation |
| --- | --- | --- |
| 18:56:07–18:56:38<br>31.17 s | GPU averaged 4.69%. Coordinator main thread ran for about 96% of wall time. Cgroup writes stayed flat. Twelve consecutive polls read 0% GPU. | Generation stayed G95. No new worker failure or timeout. Inventory still advanced across the bracket. The pause is consistent with serial host work. Its code location is unknown. |
| 19:21:18–19:22:20<br>61.91 s | G95 → G96. GPU averaged 2.77%, main thread 0.97 core, cgroup wrote 3.08 GiB. Device power sensor averaged 36 W vs 91 W outside the bracket. | The save coincided with the longest lull. Twenty-seven consecutive samples read 0% GPU. The bracket includes 70 updates, so it overstates the duration of the save itself. |
| Other intervals | Median report spacing 5.008 s, p99 5.062 s. Excluding both long report intervals gives 1,571 submissions/s, 8,183 tokens/s, 17.96 updates/s. | Those rates describe the rest of this same run. Estimates for sustained deployment should include saves and recurring host pauses. |

### Why the machine could sound idle

Both gaps show the GPU workload and package sensor power falling as one CPU thread keeps working. The earlier gap matches the reported duration of roughly half a minute. The archive has no fan RPM samples or timestamp for the reported fan event, so either association with the audible change remains tentative.

The earlier gap deserves a low-cost heartbeat carrying the coordinator’s current phase, a monotonic timestamp, main-thread CPU time and garbage-collection start/end events. Add save subphase timings for the later gap. This would distinguish catalog, allocator, GC, serialization and filesystem work at little steady-state cost.

**Evidence** · `system-progress-recovered.jsonl` · `system.jsonl` (main_run_ns and cgroup) · `iostat.txt`.

## Queues, CPU, memory and storage

A deep queue tells us work is waiting. It takes service times, ready-worker waits and completion rates to locate the limiting stage.

| Stage | Pending<br>p50 / p95 | Assigned<br>mean / p95 | Reports with pending work and zero assigned | Interpretation |
| --- | --- | --- | --- | --- |
| Fast | 89 / 107 | 0.58 / 2 | 242 / 345 | Two fitters together used 0.065 core. Handoffs and batch release matter. |
| Solver | 6 / 12 | 2.49 / 7 | 76 / 345 | Solver pool used 1.47 cores including shared stateful work under the sampler’s role mapping. |
| Visible | 12 / 36 | 2.46 / 7 | 110 / 345 | Shares eight checkers with original and cross admissions. |
| Original admit | 0 / 1 | 0.06 / 0 | 41 / 345 | Short bursts can lie below a p95 snapshot. |
| Cross admit | 8 / 8 | 0.69 / 3 | 210 / 345 | Depth hit eight on 296 reports. This is a bounded optional queue. |
| Stateful | 0 / 1 | 0.20 / 1 | 0 / 345 | At most one optional stateful witness at once. No timeout in this window. |

Depth includes jobs already assigned in a batch. Assignment counts are point samples after coordinator work. The eight checkers consumed 3.17 CPU equivalents, the coordinator process 1.07 including its helper threads. Whole-process role totals can miss short-lived children. Cgroup accounting corroborates the overall scale.

The ordinary backlog gate runs beyond 96 pending ordinary items. It recorded 1,597,797 deferrals and 372.82 s inside a poll that also handles results (20.62% of the window, 0.233 ms/call on average). This is a reason to time dispatch, actual blocking and result processing separately. Raising the watermark can raise latency, memory use and model staleness.

### Available capacity

Host CPU averaged 5.91 logical core equivalents out of 32. Per-logical-CPU mean busy ranged from about 6% to 40%. The coordinator main thread ran for 1,346 s and spent 9.05 s waiting on the scheduler. The cgroup had no CPU quota, no measured throttling, no memory limit or OOM events. Host pressure totals grew by 4.46 s CPU “some”, 1.56 s I/O “some” and 0.11 s memory “some” over 1,808 s.

Container memory averaged 25.78 GiB and peaked at 31.99 GiB. No swap was configured. GPU allocation readings stayed near 149 MiB in the carveout and 0.58 GiB GTT. Outside the save bracket the NVMe device averaged 0.94% utilization and cgroup writes totalled about 1 MiB. During the bracket disk writes briefly reached 1.30 GiB/s and dirty memory peaked at 2.60 GiB in the full run. Ordinary search shows ample storage and memory capacity.

GPU sensor temperature averaged 40.7 °C (max 44 °C). Reported clock averaged 1.97 GHz (p95 2.13 GHz, max 2.18 GHz). The available power reading has unspecified package scope. Clock and power limit reasons, GPU memory-busy and fan RPM were absent. These measurements provide no case for cooling, RAM, pinning or a faster SSD as first-line fixes.

**Evidence** · `mpstat.txt` · `cpu.txt` and `storage.txt` · `worker_stages.csv` · [worker dispatch and depth](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/workers.py#L417).

## Where the coordinator and workers wait

| Coordinator phase | Samples / 1,199 | What the warm stacks resolve |
| --- | --- | --- |
| Generate model proposals | 514 · 42.9% | 261 in token forward/prefill, 118 in sampling/grammar and surrounding code, 63 reading the catalog page, 53 encoding prompts, 19 compacting live rows. |
| Poll / process results | 315 · 26.3% | 169 in selector stacks (14.1% of the full main-thread sample), 105 in dispatch, collection or IPC, 41 accepting results, matching or scheduling. A selector stack may be waiting for useful work. |
| Train model | 294 · 24.5% | 119 in backward, 69 encoder forward, 40 preparing features/targets or loss, 32 optimizer, 25 writer forward and 9 elsewhere. Backward alone is 9.9% of all main-thread samples. |
| Prepare other proposals | 73 · 6.1% | 45 in edit preparation, 28 elsewhere in release/submission. |
| Outside the batch loop | 3 · 0.25% | The sampled window concentrated on warm search. |

### Concrete sites

A linear-layer forward was the leaf in 97 proposal samples. Attention was the leaf in 55. The catalog page call alone was the leaf in 56. The model sampler’s mask/softmax/multinomial line and token readback line accounted for 43 and 45 leaf samples. Each stack has one exclusive phase. Python leaf time can include native execution or waiting for the device.

The catalog returns ordered pages of eight through a Rust-to-JSON-to-Python boundary. The native reader already caches prompts and prepared SQL. Group a larger read, split into the same eight-item logical pages, and keep the same wrap, invalid-row accounting, RNG ordering, pending work and saved cursor. Its full phase is 5.3% of the main-thread trace. Halving that phase models about 2.7% faster serial work.

Native indexed visible checks occupied 2,788 of 9,592 checker samples (29.1%). Independent audit calls occupied 732 (7.6%). The rest included 5,978 pipe-read samples. Solver children spent about 93.6% of their combined snapshots in reads and 6.3% inside native stages. The two fast workers were in pipe reads for 2,332 of 2,398 snapshots (97.2%). These stages overlap coordinator work.

A fast native batch already streams per-member messages, and the coordinator already refills eligible fast slots before training. Scope wakeups to ready slots or coalesce completion notifications while retaining per-cursor results, replay evidence, fairness and timeout fences. Faster indexed matching is another CPU target, subject to measuring the exact blocked path.

py-spy included idle threads, 26 relays and a supervisor. Dividing main-thread counts by 67,144 would erase the coordinator signal. The capture has Python source boundaries, without C++/Rust/Z3 stacks or hardware stall reasons. Successive stack samples can be correlated.

**Evidence** · `python/stacks.json` and `attach.log` · `python_phases.csv` and `python_leaves.csv` · [model proposal loop](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/run.py#L959) · [catalog reader](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/crates/oeis-core/src/catalog.rs#L253).

## Ten seconds of GPU and HIP activity

![Device and HIP API coverage per 100 milliseconds of the ten-second trace. Most of each bin falls outside either kind of event.](figures/g95-hip-timeline.png)

| Time on the 10.001 s clock | Amount | Interpretation |
| --- | --- | --- |
| Kernels or traced copies on device | 1.333 s · 13.33% | Kernel union 1.328 s. Copy-engine union 0.005 s. All observed device intervals were disjoint on this timeline. Kernels used one dispatch queue and stream. |
| Host inside HIP APIs | 1.916 s · 19.16% | 1.643 s on the main thread and 0.273 s on the second issuer. Kernel launches, copies, fills and runtime queries are included. |
| Device and host overlap | 0.250 s · 2.50% | Device only 10.83%, HIP API only 16.66%, neither 70.01%. The uncovered time includes framework work, the coordinator, worker waits and profiler perturbation. |
| Inter-event gaps | 8.668 s on the device timeline | 10–100 µs gaps totalled 3.955 s. 100 µs–1 ms gaps totalled 1.048 s. 134 gaps of at least 10 ms totalled 2.678 s. The longest lasted 35.21 ms. |

**The long gaps are structured.** Of those 134 gaps, 115 immediately followed the same multi-tensor division/update kernel and ended at a copy. They totalled 2.405 s. The other 19 lay between copy kernels (0.274 s). Just 18.7 ms of all 2.678 s overlapped a measured HIP API. This localizes a high-value interval after update work and before the next input. The intervening CPU activity has no application range in this trace.

**Most submissions begin executing promptly.** All 281,824 kernels matched a unique host API via the event’s parent stack ID and issuing thread. API return to kernel start was 4.16 µs at p50, 63.69 µs at p95 and 272.79 µs at p99. 2.89% started before the API returned, including all 7,926 stream-copy calls that launched a kernel. Conventional correlation IDs were zero, so matching those would falsely join unrelated events.

The ordinary GPU sensor averaged 33.2% over half an hour. The traced device-event union covers 13.33% of a slower ten seconds in a different clone. Different clocks, coverage, work and profiler overhead explain why each number needs its own label.

**Evidence** · `rocm/window.json` · rocpd_region, rocpd_kernel_dispatch, rocpd_memory_copy, rocpd_event · `gpu_long_gaps.csv`.

## A short kernel can cost a whole round trip

![Share of decoding steps and emitted token choices in each active-row range. Steps with eight or fewer rows account for 40.8% of steps and 5.65% of tokens.](figures/g95-decoder-rows.png)

In the HIP arguments, every one of 2,572 device-to-host token copies was preceded, among stream-copy calls, by a host-to-device copy with exactly 37 bytes for each 8 bytes returned. The source has 37 grammar tokens, a Boolean legal-token mask and 64-bit sampled token indices. Together these identify one mask upload and one readback per observed step. The result chooses the next legal grammar state on the CPU.

The readbacks covered 56,128 token decisions, averaging 21.82 live rows out of a starting capacity of 64 (median 13). The ordinary run independently averaged 21.26 decisions/decoder step. Of the traced steps, 372 had just one live row, 14.5% of steps for 0.66% of tokens. Ending or truncating these programs early would alter the search.

| API-level operation | Calls / payload | Measured host time and implication |
| --- | --- | --- |
| Host → device, with stream | 5,707 / 36.30 MB | 281.0 ms summed, median 360 bytes. This includes 2.077 MB of identified masks and larger feature inputs. |
| Device → host, with stream | 2,572 / 0.449 MB | 41.6 ms, median 104 bytes. The payload is small. Each readback sits on a dependency for the next token. |
| Device → device, async | 5,783 / 621.13 MB | 30.6 ms, median 3,996 bytes. Candidate sources include tensor copies and row compaction. Measure by call site. |
| Async zero fill | 26,519 / 870.09 MB | 138.6 ms on the host. 22,824 requests zeroed exactly eight bytes. Tag the allocating operation before changing initialization. |
| Copy-engine records | 353 / 28.77 MB | All CPU agent → GPU agent, 5.00 ms device service, ~5.76 GB/s during those copies. Other API copies can dispatch copy kernels. These counts overlap API requests. |

The first implementation candidates are reusable packed masks and input buffers, then reducing small launches and row-compaction copies. A device-side grammar or a scheduler that packs unfinished sequences would attack the dependency itself. Preserve per-row probabilities, sampled-token order or declared replay contract, cache ownership/model version and verification. A naive larger batch still has a long tail.

**Evidence** · `hip_copy_fill_sizes.csv` · `decode_rows.csv` · [sampler](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/writer.py#L131) · [feature uploads](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/encoder.py#L19).

## What Roofline and speed-of-light analysis allow

Roofline bounds a kernel’s attainable FLOP/s by the smaller of sustained compute throughput and sustained memory bandwidth × operational intensity (FLOPs per byte crossing the chosen memory boundary). This capture recorded dispatch timings and grid dimensions, with zero performance-counter rows. Neither executed FLOPs nor cache/DRAM bytes are available for an empirical point or a measured compute/bandwidth utilization percentage.

| Kernel family | Calls | Device service | % kernel time | % trace wall |
| --- | --- | --- | --- | --- |
| Matrix multiplies | 47,745 | 534.2 ms | 40.22% | 5.34% |
| Copies, layout and fills | 79,846 | 137.6 ms | 10.36% | 1.38% |
| Other elementwise | 66,685 | 132.3 ms | 9.97% | 1.32% |
| Attention forward / fused backward | 11,106 / 820 | 115.4 / 91.2 ms | 8.69 / 6.87% | 1.15 / 0.91% |
| Layer normalization | 22,949 | 106.4 ms | 8.01% | 1.06% |
| Reductions and softmax | 18,615 | 93.6 ms | 7.05% | 0.94% |
| Index, gather and scatter | 19,196 | 80.5 ms | 6.06% | 0.80% |
| Other / multi-tensor / sort / RNG | 14,862 | 36.7 ms | 2.76% | 0.37% |

The trace records two separate labels, `attn_fwd` and `bwd_kernel_fuse`. Families are exclusive symbol-name groupings. All symbols and the remaining four families are in the companion tables.

**Geometry and time.** Median dispatch had two workgroups, and 121,864 had one. 81.2% had fewer than 40 workgroups, contributing 46.5% of device kernel time. This compares launch size with the 40 compute units. Measuring actual wave occupancy requires additional counters. Median / p95 duration was 1.92 / 13.75 µs. 81.8% finished within 5 µs. The top GEMM (MT8×8×8 tile) took 232.46 ms in 4,213 calls. Finding the application’s full M, N and K requires a shape trace.

**Conditional memory roof.** AMD rates a matching 395/8060S platform at 256 GB/s. An FP32 vector add reading two arrays and writing one once moves 12 bytes per FLOP, giving a DRAM roof of 21.3 GFLOP/s at that rating. For the writer’s 64→64 linear layer, ideal FP32 intensity is `2M·64² / [4(2M·64 + 64²)]` FLOP/byte for M rows, ignoring bias. At M=1, 21 and 64 rows the values are 0.48, 6.34 and 10.67 FLOP/byte. These yield illustrative memory ceilings of 124, 1,623 and 2,731 GFLOP/s. Reused weights in cache, actual precision, extra traffic and the compute roof change the result.

**Wall-time ceilings.** With all other time fixed, halving GEMM service gives 1/(1−0.0534/2) = **1.027×** on this trace. Halving every kernel gives 1.071×. A change that also reduces host submissions or removes waits can affect a larger fraction. For the separate Python window, halving the whole proposal phase models 1.273×, or the training phase alone 1.140×. These scenarios estimate the effect on serial elapsed time. Their time budgets overlap. Discovery yield needs its own measurement.

The CPU has spare aggregate capacity, while the coordinator has serial dependencies. Sustained clock, cache throughput, achieved arithmetic efficiency and the memory controller’s share remain open. Calibrate attainable device bandwidth and GEMM for the observed shapes/dtypes and add supported per-dispatch counters in a separate pass.

**Evidence** · [Williams, Waterman & Patterson](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2008/EECS-2008-134.html) · [AMD hardware-block SOL](https://rocm.docs.amd.com/projects/rocprofiler-compute/en/develop/what-is-rocprof-compute.html) · [AMD platform rating](https://www.amd.com/en/products/processors/desktops/ryzen/ryzen-ai-halo/ryzen-ai-max-plus-395.html).

## Recovery, publication and bounded failures

Two independent recoveries reproduce the same 25–26 minute startup. Most of the time goes to reconstructing the learner’s verified archive.

| Timed phase | Ordinary copy | Trace copy | Interpretation and next decision |
| --- | --- | --- | --- |
| Select checkpoint | 248.09 s | 255.93 s | Membership validation, load and predecessor fallback are in this path. Time query plans, bytes scanned, checksum and deserialization individually. |
| Restore search | 132.71 s | 115.71 s | Measure cost by saved component, row/structure count and object materialization. |
| Archive examples | 1,099.35 s | 1,087.29 s | 70.8% / 71.0% of recovery. The code checks evidence and saved tags and rebuilds in-memory examples. Halving this phase would save about 9.2 min per ordinary restart. |
| Visible index | 71.56 s | 70.43 s | 399,183 indexed IDs, 633 layouts, ~36.3 MiB. The profiling snapshot copies archive and generation files. It omits the revision-keyed index. Ordinary production already supports reuse. |
| Setup, donor index, workers | 1.21 s | 1.11 s | Smaller combined costs. Provisioning the pools is negligible in this measurement. |
| Total elapsed | 1,552.92 s | 1,530.48 s | The phase totals are elapsed, not cumulative CPU time. Startup and warmup are outside the ordinary throughput window. |

Optimize the archive scan first for repeated starts. Count rows, unique entries/programs, bytes hashed, SQL time, JSON/tag parse, evidence checks and example insertion. Group equivalent reads or use a versioned, generation-bound derived cache with validated integrity, safe invalidation and full fallback. Preserve per-row validation guarantees, rollback, migration and first-solution markers. The durable save and archive remain the authority.

For the benchmark, copying a validated read-only derived visible index could recover about 70 s per cold copy. Label cached and cold starts separately. Reusing a stopped snapshot may also save copy time. On these two attempts, state copy took about 37 s and 10 s, much less than archive activation.

The publication bracket’s 3.08 GiB of writes and 59.9 main-thread CPU seconds point toward both serialization and writeback. Time capture, bundle encoding/hash, flush/fsync, SQLite commit, compact-model digest/export and cleanup separately. Even erasing the entire 61.9 s bracket would buy at most 3.55% more rate here, roughly 1.7% for one such bracket per hour. Compute-bound serialization can matter more than device write service. Asynchronous publication has substantial durability and replay risk.

All 16 newly identified worker failures were whole-fit Z3 wall expirations (individual receipts ranged from 30.001 to 30.040 s). There were zero new stateful expirations, worker losses or handler errors. The run also counted 501 solver-capacity skips, 192,268 capacity recoveries and normal search failures including 94,250 invalid operations, 6,840 fuel exhaustions, 1,032 resource exhaustions and 230 invalid edits. Those counts have different denominators. Retain deadlines and replay selected slow cases before changing allocation.

**Evidence** · `first-live.json` on both copies · timeout receipts and failure causes · [checkpoint and activation](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/state.py#L454) · [publication](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/state.py#L716).

## Which work actually produced discoveries

The measured delta was 74 new full IDs from 2,705,275 submissions, 40 on the original sequence and 34 on another sequence. An ordinary model batch also drives edits, fitting, checking and future training.

| Proposal strategy | Submitted | First full<br>original / cross | Full IDs per<br>million submitted | Verified alternatives |
| --- | --- | --- | --- | --- |
| Model | 901,835 | 4 / 28 | 35.5 | 6,826 |
| Independent generator | 901,835 | 0 / 0 | 0.0 | 2,414 |
| Ordinary expression edit | 458,097 | 25 / 0 | 54.6 | 3,760 |
| Typed stateful edit | 64,939 | 10 / 1 | 169.4 | 164 |
| Local constant refit | 265,635 | 0 / 0 | 0.0 | 53 |
| Transferred mutation | 56,160 | 0 / 5 | 89.0 | 1,156 |
| Transferred refit | 56,774 | 1 / 0 | 17.6 | 198 |

The run archived 14,670 additional verified structures. It trained on 990,048 sampled examples in 30,939 updates, averaging 547.6 examples/s and 17.11 updates/s. It decoded 7,794 tokens/s and produced 498.8 model submissions/s out of 1,496.2 total submissions/s. Repeated training examples and alternative programs have different meanings from first verified IDs.

**Reserved audit slots earned their place in this sample.** The reserved lane delivered 14 first full IDs from 131,489 completions (106.5/million). The general lane delivered 20 from 378,833 (52.8/million). The lanes select different recipients. Approximate Poisson counting ranges are 58–179 vs 32–82 per million. Clustering and selection add uncertainty. Preserve the reservation. Compare candidate-for-candidate against displaced general checks before expanding it.

Matching examined 12.69 million members, recorded 12.66 million exact hits, 11.29 million capacity skips, 0.439 million fanout skips, 0.414 million archived skips and 66.64 million unexamined members in truncated probes. Capacity skips are events and may revisit the same ID. Measure distinct unsolved recipients, check cost and verified outcomes of a bounded counterfactual stream before raising caps or adding checkers.

Independent draws supplied one third of submissions and zero direct full IDs here, alongside 2,414 alternatives and 38 later full IDs with an earlier independent proposal. Constant refits produced zero direct full IDs in this window and earned direct wins in the earlier seven-hour trial. Earlier exposure and parent/contribution counts can overlap and do not establish causation. Evaluate modest budget changes on frozen draws with downstream and retention measures. Keep an exploration floor.

Prior seven-hour baseline and trial windows yielded 6.70 and 98.18 full IDs/hour. They were successive arms with evolving sequences and weights. This later warm, half-hour trial window gives no controlled before/after estimate for system changes, independent draws, or stateful-alternative training. A simple Poisson range for the 74-count rate is 116–185/hour even before workload drift.

**Evidence** · `system-start/end.json`, strategy_metrics and recipient_audits · `strategy_yield.csv` · [prior measured arms](workstation-review.md).

## Which engineering changes deserve time first

Magnitude refers to the affected budget. Complexity is implementation effort. Risk covers changes to learning, recovery or correctness. Uncertainty describes the likely benefit on the live learner.

| Priority and likely magnitude | Candidate and evidence | Complexity / risk / uncertainty |
| --- | --- | --- |
| **High potential**<br>GPU feed and coordinator | Instrument and shorten the update-to-next-input interval. 115 long gaps after a multi-tensor update used 2.40 s of the ten-second trace. The CPU activity during them remains unresolved. Prepare the next host inputs while independent work runs. Consume them only at the correct model version and order. | Medium–high / medium–high / high for the remedy, low for the existence of the gap. |
| **High potential**<br>Decoder handoff | Reuse contiguous legal-mask and row-index buffers. Fuse eligible masking/normalization/sampling or move the grammar state close to the device if end-to-end cost warrants it. One host round trip per observed step. Fuse first on the measured small shapes. | Medium for buffers, high for device grammar / medium–high for numerical and RNG equivalence / medium. |
| **High potential**<br>Tail of a decode batch | Eight or fewer live rows accounted for 41% of steps and 5.65% of emitted choices. First compare fixed row buckets and compact-only-when-worthwhile. More ambitious persistent batching can share work across unfinished pages, at risk to versioning, RNG, recovery and page fairness. | Medium–high / high for cross-page changes / medium–high. Per-step wall time by live-row count remains unmeasured. |
| **High, per restart**<br>Archive activation | Optimize evidence loading, parsing, redundant projections or a verifiable derived index. Two recoveries independently spent about 18 min in archive_examples. A 2× phase improvement would save roughly 9 min per start. | Medium for read-path work, high for persistent caching / high integrity risk if caching / low uncertainty about cost, medium about speedup. |
| **Medium potential**<br>Collection and refill | Dispatch available work from ready notifications, batch lightweight messages and avoid sweeping idle slots when possible. Polling and results accounted for 26.3% of main-thread samples, including 14.1% in selector stacks. Preserve existing early fast refill and fairness. Bound batching by waiting time. | Medium / medium order and timeout risk / medium–high. The entire polling share is not recoverable. |
| **Medium potential**<br>Catalog and input delivery | Read multiple logical pages per native call while preserving eight-item releases. Pack features/target uploads into fewer contiguous buffers and reuse allocations. Catalog reads took 5.3% of main samples. Ordinary feature preparation consumed 22.6 thread-CPU s (nested timer). Existing SQL, prompt and position caches should be reused. | Low–medium / low–medium / medium. Read and upload costs overlap the broader proposal/training phases. |
| **Medium potential**<br>Indexed matching and audits | Indexed visible evaluation was the largest checker-native leaf. Reduce duplicate probes or reuse verified immutable index work with the same layouts and ordering. Keep independent reserved-term execution for admission. Change capacity only after pricing displaced candidates. | Medium / medium–high semantic and selection risk / medium–high. |

A policy-neutral improvement should preserve the native fit/replay outputs, visible-only inputs, independent WASM checks, the whole-fit deadline and publication integrity. Changes that alter RNG order, numerical precision or sample mix require outcome, original-route and retention comparisons.

## Smaller wins, policy tradeoffs and low priorities

| Candidate and magnitude | What the evidence supports | Complexity / risk / uncertainty |
| --- | --- | --- |
| **Medium** · model kernels and training dispatch | Begin with the repeated small linear, norm, layout and fill operations. Compare a backend-fused fixed-shape forward/training step or controlled graph capture where shapes and allocations are stable. SDPA, KV caches and multi-tensor optimizer ops already exist. A new attention backend or fused optimizer alone has a smaller device-only budget. | Medium–high / medium for exact behavior, high for mixed precision / medium–high. |
| **Medium to high, quality-dependent** · proposal and audit budgets | Keep the typed edit, verified alternative training and two reserved slots. Evaluate the contribution of the large independent/refit budget separately on fixed inputs. Report downstream parents, alternatives, both routes, retention and repeated starts. Audit-lane ranking/limit tuning could be valuable, given over 11M skip events. | Medium / high search-policy risk / high. No causal ablation in this return. |
| **Small to medium** · publication and mystery pause | Instrument both stalls. Prefer reducing serialization work or copy volume over changing save frequency. The 31.17 s interval by itself bounds any recovery at 1.75% of this window. Its cause is still open. | Low for timers, medium to high for publication format changes / high durability risk for a redesign / high for the earlier pause. |
| **Small for live search, useful on restarts** · copy the derived visible index | Its forced rebuild cost ~71 s on each scratch copy. Key reuse on catalog revision and format. Keep one cold-start mode to measure actual rebuilds. | Low / low with validation / low for warm-start harness time. |
| **Small** · tune selected matrix kernels | Top GEMM took 2.32% of trace wall. Halving that symbol alone is ~1.012× under fixed-other-time assumptions. Capture its actual shapes, dtype, strides and input reuse before changing kernels or precision. | Medium / medium–high for numerics / high for overall discovery gain. |
| **Small or unproven** · add fast workers | Retain two with early refill. In the prior stopped workstation replay, four vs two gained +0.62% endpoint and +0.38% archive fits/s. Early refill reduced two-worker p99 waits from ~12 ms to 0.17/0.18 ms. This live trace shows ample idle fast capacity. Revisit if ready-time evidence changes. | Low / low–medium scheduling risk / low for fixed-workload conclusion, high for live ID impact. |
| **Unproven** · add solvers/checkers, raise limits or relax timeouts | Median assigned solvers 2 of 16. Check pools have real CPU work, but optional cross checks are admission-limited by design. First measure service and unique verified yield. Keep 30 s Z3 bounds. Replaying the 16 expirations is cheaper than globally raising limits. | Low for a knob / medium–high for safety, search mix and tail latency / high. |
| **Low priority** · larger pools, hardware or system tuning | No persistent memory, swap, I/O, host scheduler or thermal-pressure signal explains the steady rate. Increasing batch size is a targeted experiment only after logging active-row shapes, stale model versions and queue latency. | Low for settings / medium learning risk / high for benefit. Hardware purchases have weak support. |

**Evidence** · [prior two/four-worker replay](followup-review.md#stopped-workstation-result) · [training step](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/learning.py#L105) · [coordinator polling](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/workers.py#L568).

## What the next capture should record

| Where and when | Fields to add | Decision unlocked |
| --- | --- | --- |
| Every ordinary run<br>cheap counters | Once per report, accumulate wall and main-thread CPU ns for page read, feature prepare/upload, forward, sample, grammar, backward, optimizer, poll-blocked, result processing, idle and publish. Use nesting or exclusive totals. Add a timestamped phase heartbeat and bounded slow-span ring, plus GC start/end and generation. | Attribute the 31 s stall. Identify precisely what fills the update-to-next-input gap. Reconcile CPU vs wait. |
| Worker scheduler<br>bounded handoffs | For each stage, record arrivals, started/completed items, batch size, actual ready+eligible seconds, busy seconds, queue/IPC/native/collection/refill p50/p95/p99. Include queue depth with and without in-flight jobs, deferral wake reason and results per wake. Identify PID, process start/incarnation, batch and cursor. | Separate launch/refill starvation, slow native work and policy limits. Preserve cross-target vs ordinary job labels. |
| Model and learning<br>aggregate histograms | Live rows, sequence length and padding, tokens/step/wall time, finished rows, compacted bytes, mask uploads/readbacks, sampled shapes/dtype/strides, cache hits and model version. Report per-strategy first full by route, alternatives/parents, distinct selected/skipped recipients, completion cost and held-out retention. | Price the serial tail and policy changes in verified discoveries. Separate training from inference and version staleness. |
| ROCm + Python<br>separate optional passes | Add ROCTX ranges for optimizer end, next input ready, page, feature upload, grammar, prefill/decode, cache compaction, forward/backward and collect. Include model/batch IDs and clock anchors. Sample input shapes or use fixed replay cases. Use native stacks on a bounded CPU-only tracing pass for Rust, SQLite, Z3 and WASM. | Join software spans to exact GPU launches to distinguish useful host work, framework overhead and synchronization. |
| Hardware Roofline / SOL<br>isolated fixed workloads | Enumerate supported counters on gfx1151. Record precision-specific instructions/FLOPs, cache hits and bytes, DRAM reads/writes, waves/CU, occupancy, execution and memory stalls, controller clocks and throttling reasons when available. Calibrate sustained CPU/GPU copy bandwidth and GEMM at measured shapes, also with shared UMA contention. | Obtain achieved compute, bandwidth and hardware-block SOL. If counters are unavailable, retain shape-based bounds and mark missing metrics. |
| Recovery and publication<br>one explicit cycle | Record archive rows and bytes per phase, SQL plans/times, evidence digests, object construction, serialize/hash/fsync/DB commit/export, dirty pages and bytes per device. Record cold/warm index flag, start/stop publication identities, pressure and CPU run time through startup, snapshot, save and close. | Separate disk, allocation and hashing. Compare warm and cold recovery while preserving validation. |
| Collection integrity<br>all modes | Window manifest with clone/image/checkpoint, source and collector commits, paired clocks, flags, event counts and drops. List missing sensors, optional EC fan RPM and package limits. Keep heavy traces short and separate. | Tie events to audible pauses and distinguish preflights, warm workloads and profiler overhead. |

Compare the same stopped input, output contract and fixed workload for engineering changes. Then use independent matched, unprofiled discovery windows and frozen endpoint scoring for training or policy changes. A counter/fixed-workload pass can be short. The production-rate window should be long enough to cover multiple publications and full catalog phases when lifecycle or learning is the target.

This capture provides the timing and capacity evidence. Saved compact endpoint models would support retention, fixed-input logits and quality comparisons after a proposed change.

### Next workstation comparison

Use the next workstation booking for one focused before-and-after on disposable copies of the stopped G95 state.

1. Add phase timestamps and both wall and main-thread CPU time around optimizer completion, worker polling, result handling, catalog reads, input preparation and the first GPU submission for the next batch. Add a slow-phase recorder for the unexplained 31-second pause. Capture a reference with these timers before changing behavior.
2. Prepare one catalog-read change on CPU. Fetch several logical pages per native call and preserve the release order of each eight-item page. Verify the rows, invalid-row accounting, catalog wrap and saved cursor against the reference.
3. Compare reference and candidate on the same fixed workload with heavy tracing off. Check ordered results and record elapsed time, submissions/s and model updates/s. Keep scheduling, solver deadlines and the trial policy fixed throughout the comparison. Use a separate short trace if the timers still leave the largest gap unexplained.

If input preparation fills the gap, pack or prepare inputs earlier. If the coordinator is waiting on worker results, investigate collection and refill. If the gap largely disappears with heavy tracing off, prioritize the decoder handoff. Hardware-counter passes become useful once the team selects a specific kernel. Evaluate changes to sampling, precision or learning policy in matched unprofiled discovery windows with frozen endpoint scoring.

### CPU implementation and fixed-read results

The timing reference records exclusive elapsed and coordinator-thread CPU time, each completed optimizer-to-next-input interval, long phase segments and slow garbage collections. A missed ten-second heartbeat captures thread stacks. The catalog candidate reads up to 64 rows in one call with the G95 settings and releases the original eight-row scheduling pages. The collector can now copy the stopped visible index and records whether recovery reused it. A cold-index option reproduces the earlier rebuild. [Pinned builds and workstation commands](quickstart.md#compare-the-catalog-change-from-the-same-stopped-publication)

The local CPU replay used 4,096 consecutive synthetic IDs, 30 terms of `i + n²` per ID, and a one-term invalid row at every 19th ID. It warmed the filesystem, alternated read widths across four paired rounds, and ran a second pass through each native reader. The timer includes the native fetch and JSON decoding. Digest calculation runs outside the timer.

| Reader state | Calls per pass, 8 → 64 rows | Median elapsed, 8 → 64 rows | Median thread CPU, 8 → 64 rows | Reduction in elapsed read time |
| --- | ---: | ---: | ---: | ---: |
| Fresh prompt cache | 512 → 64 | 745.4 → 670.0 ms | 739.9 → 669.6 ms | 10.1% |
| Warm prompt cache | 512 → 64 | 94.4 → 74.5 ms | 93.9 → 73.4 ms | 21.1% |

All passes ended at A004096 with 215 invalid rows and the same ordered-page SHA-256 `89a1a73bb35105723a2c5453b889170f602d1988f3633204b227f9bf21eadb8b`. A separate regression covers a wholly invalid scheduling page, an invalid terminal key, a partial last page and pass wrap. The existing pressure-and-resume test checks page release and model version across a save. These figures come from a development build on a synthetic catalog. The G95 run will establish the effect on submissions/s and updates/s.

## Evidence register and calculation notes

The raw capture contains the logs, system samples and profiler database. The derived tables are in the separate evidence archive. The identifiers below tie each measurement to its input and build.

| Evidence | Identifier |
| --- | --- |
| Raw capture | `oeis-perf-4lmji6bx.tar.gz` |
| Raw capture SHA-256 | `6f37d1dfdb3e79e5b75c4fd800c11e3c5587c5bf1eb9a3eb3e2f40d800424bb6` |
| Derived tables | `oeis-performance-evidence-tables.zip` |
| Image digest | `b03bda3b588d574e20d688b031864b9ada56d453984340a461330a4dde9a59b5` |
| Catalog revision | `57bbd254e161585873f56950ff19ba6dc4aeb66c` |
| Starting G95 checkpoint | `a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390` |
| Stopped trace-copy G96 checkpoint | `ca5c36f3e42960d4ccbf76533e9d66efee93bf2da088ef519a0e74948dee6932` |

| Source group | Files, method and limits |
| --- | --- |
| Ordinary sensors and progress | system.jsonl, mpstat.txt, iostat.txt, cpu.txt, storage.txt, coordinator.json, system-start/end.json, system-summary.json, system-progress-recovered.jsonl and trainer.log. Deduplicate by learner elapsed time. Rates use endpoint counter deltas. Lifetime counters span earlier runs. Recovered statuses contain 2,231 worker assignments with PIDs. |
| Python | trace-retry-i5jsm8lh/python/{stacks.json,counts.json,attach.log}. Samples were equally weighted at 0.05 s. Stack ancestry assigns one broad phase per coordinator sample. Inclusive functions/stacks are preserved separately. Native service is observed at the Python/native boundary. |
| GPU trace | trace-retry-i5jsm8lh/rocm/{window.json,counts.json} and 34580f7e682a/2_results.db. Validate timing against gated monotonic clock. Use interval unions to avoid double counting. The full capture had 4,265,900 runtime and 363,850 compiler HIP events, plus two marker records. There were no recorded PMC samples or graph-launch records. |
| HIP call ranking | 181,925 `hipLaunchKernel` calls occupied 0.880 s and 47,745 `hipExtModuleLaunchKernel` calls occupied 0.289 s. The stream-copy API took 0.323 s, memset 0.139 s. 3.44 million hipGetDevice calls used only 0.114 s in recorded bodies. Reducing higher-level operations can remove many such calls together. Instrumentation overhead outside each API is unpriced. |
| Joined arguments and geometry | Mapped all device kernel parents using stack ID within the single process/database and verified issuing TID. Copy bytes and direction come from API arguments. These logical requests can overlap copy-engine events. Workgroups use the product of ceil(grid dimension / workgroup dimension). Symbols in the CSV retain original text. |
| Startup, trials and integrity | before.json, first-live.json, both phase logs, both learner commands and `trace-retry-i5jsm8lh/after.json`. The collection outcome appears in `recovery.json` and `result.json`. Root preflight, original-result.json, trace-errors.json and the older retry are provenance only. Independent trace closure and database finalization happen after measurement. |
| Offline review files | The companion CSV archive contains the phase and leaf tables, role assignments, ordinary time series, kernel symbols and families, all HIP APIs, payload sizes, launch delays, 100 ms time bins, long gaps, decoder row counts and policy-yield deltas. Its README gives denominators, timestamps, identities and rounding rules. |

### Method and implementation references

The Roofline formulation and the hardware-block speed-of-light convention distinguish utilization from attainable FLOP/s or bandwidth. The GPU profile database and matching platform specifications provide the hardware context. [Berkeley Roofline](https://www2.eecs.berkeley.edu/Pubs/TechRpts/2008/EECS-2008-134.html) · [AMD profiler metrics](https://rocm.docs.amd.com/projects/rocprofiler-compute/en/develop/what-is-rocprof-compute.html) · [AMD platform](https://www.amd.com/en/products/processors/desktops/ryzen/ryzen-ai-halo/ryzen-ai-max-plus-395.html) · [py-spy sampling](https://github.com/benfred/py-spy)

Measured learner revision `9c4051d1268758ebd17bbbb646983dfb4fb810bb`. Trace collection revision `7032456be3b9b97682d6fe14fcfa5734fa27ee3e`. [Run loop](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/run.py) · [Writer](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/writer.py) · [State](https://github.com/grugnog/oeis-learn/blob/9c4051d1268758ebd17bbbb646983dfb4fb810bb/src/oeis_learn/state.py) · [Collector](https://github.com/grugnog/oeis-learn/blob/7032456be3b9b97682d6fe14fcfa5734fa27ee3e/scripts/profile-hip.py)

Reported percentages use their stated wall, sample or kernel-time denominator. Speedup scenarios use 1/(1−f+f/s), where f is the affected fraction and s is its improvement. They hold the remaining work fixed and do not add across rows. Magnitude labels rank opportunities for this workstation and workload.
