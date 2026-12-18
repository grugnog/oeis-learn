# Where the learner spends its time

Spec 002 workstation performance review, updated 6 December 2026. A full ID counts one previously unsolved sequence whose program passed all 20 visible and 80 independently checked reserved positions.

The follow-up on the G95 publication measured grouped catalog reads and captured a 27-second pause. [Workstation catalog comparison](#g95-workstation-catalog-comparison)

The compact archive reduced the observed full-GC pause from 27.5 to 21.1 seconds and median coordinator memory by 3.7 GiB. Spec 002 retains it. [G95 compact archive results](#g95-compact-archive-workstation-results)

Spec 002 now reuses the legal-token mask buffer during program sampling. The change raised G95 submissions/s by **4.53%** across both run orders. [G95 program-sampling results](#g95-program-sampling-workstation-results)

Spec 002 also caches the last 32 distinct visible evaluations inserted by each indexed-matching reader. On 184 frozen G95 probes this saved **19–21%** of checker CPU on the first pass and **38%** on repeated passes. Both training packing variants took longer per update than the existing path in the follow-up. [Matching and training decisions](#g95-matching-and-training-follow-up)

| Original G95 capture | Measured result | What the result means |
| --- | --- | --- |
| Discovery | 74 full IDs in 30 m 8 s | 147.3 full IDs/hour, 27.35 per million submissions. The learner added 25 short IDs as a separate outcome. |
| Capacity | 18.5% host CPU, 33.2% GPU busy | The container averaged 5.79 logical CPU equivalents. At its lowest, system memory still had 88.53 GiB available. |
| Coordinator | 42.9% model generation, 26.3% polling/results, 24.5% training | A separate warm Python sample places most serial coordinator time in these three activities. |
| Decoder | 2,572 grammar-mask uploads paired with 2,572 token readbacks | Every pair matched the number of live sequences. Steps with eight or fewer live rows used 40.8% of steps for only 5.65% of tokens. |
| GPU timeline | 281,824 kernels in 10.001 s | Median kernel duration was 1.92 µs. The device spent 2.40 s in long gaps immediately after one multi-tensor update kernel family. |
| Recovery | 25 m 53 s to resume | Rebuilding and validating archived examples took 18 m 19 s. This is the largest repeatable saving for restarts and benchmark turnaround. |

## Priorities

**Measure polling and dispatch next.** The original warm profile put 26.3% of coordinator samples in polling and result handling. The two ordinary runs with reusable masks give separate timings for dispatch and collection together (12.6%) and the selector (10.0%). [Original stack breakdown](#where-the-coordinator-and-workers-wait) · [Measured times and proposed experiment](#polling-and-dispatch-after-the-sampler-change)

**Use the same workstation starts for recovery and search measurements.** Run the focused replays sequentially. A full restore or live comparison is needed only for the decisions the replays cannot settle. [Single-workstation implementation plan](#single-workstation-implementation-plan)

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

Magnitude refers to the affected budget. Complexity is implementation effort. Risk covers changes to learning, recovery or correctness. Uncertainty describes the likely benefit on the live learner. The implementation order accounts for work completed since this ranking. [Single-workstation implementation plan](#single-workstation-implementation-plan)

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

## Engineering decisions after the G95 trials

| Potential improvement | Result on this workstation | Disposition on Spec 002 |
| --- | --- | --- |
| Update-to-next-input gap | The ten-second trace contained 2.40 s across 115 long post-update gaps. Ordinary runs now separate coordinator activities in these gaps. No prefetch comparison ran. | Keep the gap attribution. Defer input prefetch until the host work and model version at first use justify it. |
| Decoder handoff | The reusable legal mask cut sampling time/token 13.79% and raised unprofiled submissions/s 4.53% in the four-window comparison. | Ship the mask. Row-index reuse and sampling fusion are untested. Device-resident grammar needs a replay specification. |
| Decoder tail | Slice compaction copied 2.75% fewer estimated bytes. Whole-pass cost rose 1.18% in one pair and fell 0.07% in reverse. | Retire the slice change. Fixed buckets and cross-page batching remain untested. |
| Archive activation | Compact records reduced activation from 19.01 to 16.40 min in the matched restarts. The checked-index cache made the frozen prefix 1.92–2.35% slower overall. | Ship compact records, retire the checked-index cache. A persistent recovery index still needs an integrity and fallback design. |
| Worker collection and refill | Counting free slots once per lane removed repeated scans. Readiness-directed draining cut queues inspected but increased sparse p99 refill latency (0.123 to 0.133 ms). The bundled CPU gain overlapped reference variation in one pair. | Ship lane counting and keep early refill. Retire readiness-directed draining. Keep fast-worker notification batching provisionally on the strength of the [backlogged throughput results](#g95-worker-notification-and-catalog-offset-results). |
| Catalog and input delivery | Grouped reads gained 9.75% over the full pair and 0.49% before the reference pause. Target packing made updates 4.10–9.60% longer. Combined feature and target packing made them 5.89–6.16% longer in the follow-up. | Keep grouped reads provisionally. Retire both packing variants. |
| Indexed matching and audits | The bounded cache saved 19–21% of CPU/probe in the first pass and 38% on repeats. All ordered outputs and independent audit verdicts matched. | Ship the cache. Preserve the two reserved audit slots. The [completed benchmark](#opportunities-from-the-completed-g95-benchmark) measured live reuse. Discovery impact remains open. |
| Model kernels and training dispatch | Fewer input transfers failed to improve the full update. Fusion, graph capture and alternate numerical precision have no trial result. | Keep the existing training path. Use measured shapes to size any kernel experiment. |
| Proposal and audit budgets | The frozen replay preserved 91 reserved and 270 general completions. It held the draws and audit policy fixed. | Keep typed edits, verified alternatives and the current allocations. Independent/refit budgets and recipient ranking need a separate yield comparison. |
| Publication and long pauses | The compact archive cut the observed full GC from 27.54 to 21.11 s and median coordinator RSS by 3.70 GiB. A separate 27.45 s sleeping-main event remains unexplained. Final bundle writing took 53–54 s in the catalog pair. | Keep compact records and stall capture. Serialization changes and save-frequency changes remain untested. |
| Derived visible index | Validation took 0.39–0.41 ms in the warm catalog pair. Cold rebuilds had taken about 71 s. | Reuse the revision-validated index. Keep cold rebuilds available for measurement. |
| Individual matrix kernels | The most expensive GEMM accounted for 2.32% of trace wall. No kernel replacement ran. | Defer until measured shape, bandwidth and attainable throughput identify a worthwhile kernel. |
| Fast workers | Four workers improved fits/s by 0.38–0.62% in the earlier fixed replay. Early refill brought two-worker p99 waits down to 0.17–0.18 ms. | Keep two fast workers and early refill. |
| Solver/check workers and timeouts | Median solver occupancy was 2 of 16. The captured expirations reached the configured bound. No capacity or deadline change was evaluated. | Keep the existing pools and 30 s solver limit. |
| Batch sizes, hardware and OS | The original ordinary window had at least 88.53 GiB available. During the diagnosed full GC all seven thermal/power-limit residency counters stayed flat. | Keep existing batch sizes and machine settings. Hardware and pool-size changes have no measured gain. |

[Sampler windows](#g95-program-sampling-workstation-results) · [Catalog and lifecycle pair](#g95-workstation-catalog-comparison) · [Compact archive](#g95-compact-archive-workstation-results) · [Five focused fixtures](#g95-focused-trial-results) · [Matching and training follow-up](#g95-matching-and-training-follow-up)

## Opportunities from the completed G95 benchmark

**The first trial measured fast-worker notifications.** Worker polling, dispatch, draining and result handling accounted for 483.8 of the 749.1 s between optimizer return and the next input. Preparing and uploading inputs took 13.8 s. Sampling remains the next throughput target at 566.3 s, or 28.2% of ordinary wall time.

The completed capture reuses the [2,006.61 s ordinary window](#integrated-g95-run-ordinary-window-complete) at learner revision `990726e4`. The recovered diagnostics ran on a separate copy of the same G95 checkpoint and image. Only the ordinary window measures throughput. Times below estimate **serial workstation time with a candidate ready**, excluding builds.

| Time to validate | Opportunity and evidence | First test and decision |
| --- | --- | --- |
| 5–10 min | **Batch fast-worker notifications.** Relays share one wake byte but take its lock on every reply. The coordinator was sampled at that lock 53/1,199 times. Fast native work and completion-to-collection had p99 histogram upper bounds of 0.131 ms and 67.1 ms. The lock’s share of the delay is unknown. | The candidate reduced backlogged CPU per job in both measured pairs. Backlogged jobs/s also rose in both pairs. Keep batching and early refill provisionally. [Trial results](#g95-worker-notification-and-catalog-offset-results) |
| 5–15 min | **Try a nonblocking legal-mask upload.** All 2,538 token readbacks in 51 traced sampling ranges followed a matching mask upload. Those uploads took 50.4 ms, about 0.5% of trace wall, so the direct opportunity is modest. Steps with 1–4 live rows used 26.8% of sampled step time for 2.9% of tokens. | Keep the reusable buffer and blocking upload. The nonblocking replay preserved the outputs but missed the timing screen. [Measured results](#remaining-g95-opportunities-on-one-workstation) |
| 5–10 min before kernel work | **Recover hardware counters.** Kernels and copies covered 1.199 s of the 10.001 s trace after merging overlapping intervals. All four fixed-shape counter passes failed creating `/trial/.rocprofv3`. | Keep the repaired collector. All 20 selected counter/shape passes returned dispatch data, including the one-row decoder projection. [Measured results](#remaining-g95-opportunities-on-one-workstation) |
| 10–20 min, offline | **Check for an offset-import bug.** Of 255 progress records with distinct increased source-error counts, 239 last-error examples named a malformed explicit offset. They sample the 4,460 errors in the window. | The pinned records confirmed valid single-integer offsets. Keep the reader fix. It recovered all 2,062 flagged IDs. [Catalog comparison](#g95-worker-notification-and-catalog-offset-results) |
| 10–30 min | **Skip padding in the training output head.** Only 30.18M of 75.48M target positions contained tokens. The writer projects every position before the loss ignores padding. Earlier transfer-packing trials slowed complete updates. | Keep the dense output head. Updated weights exceeded tolerance on all three frozen draws. [Correctness results](#remaining-g95-opportunities-on-one-workstation) |
| 10–20 min replay, plus ~23 min if a fresh restore is needed | **Recheck the indexed matching cache on real traffic.** One of 2,586 sampled probes hit (0.039%). The earlier 19–21% first-pass and 38% warm CPU savings came from a repeating 184-probe fixture. | Keep the shipped cache. Both alternatives used more CPU per steady probe in both orders. Exact recipient lookup is the better target for further checker work. [Checker results](#remaining-g95-opportunities-on-one-workstation) |
| 15–30 min to isolate, then one full restore and save | **Reduce checkpoint serialization and evidence-check cost.** Bundle serialization took 53.63 s wall and 53.43 s coordinator CPU, versus 0.61 s for fsync. On 11,556 sampled activation rows, evidence checks took 4.42 s, row reads 0.15 s and insertion 0.044 s. | Keep the existing serialization and catalog resolution. Parent serialization and validation against the catalog dominate their respective measurements. A persistent index or new checkpoint format requires a recovery spec. [Lifecycle results](#remaining-g95-opportunities-on-one-workstation) |
| Several hours per arm, after a frozen screen | **Test recipient ranking at fixed capacity.** Reserved checks yielded 18 first full IDs in 195,570 completions, general checks 24 in 563,407. The routes saw different candidates. The 11.82M capacity skips include repeats. | Keep both reserved slots. Replay rankings on identical probes and count distinct recipients reached and checks displaced. Advance only a promising policy to matched discovery windows. Compare full IDs/hour, downstream parents and retention. [Recipient replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_recipients.py) |

**What filled the GPU gaps.** The recovered timeline contains 136 gaps of at least 10 ms totaling 3.316 s. Of these, 109 followed the optimizer’s multi-tensor division and totaled 2.811 s, compared with 115 and 2.405 s in the original trace. Across all 136 gaps, the innermost coordinator markers attributed 2.075 s to workers and result handling, 0.859 s to page release and catalog reads, and 0.113 s to input preparation and upload. Only 0.020 s overlapped a HIP API. Work on those paths can serve the search even while the device is idle. Test changes against completed work per second. Median kernel time was 1.76 µs, and the largest individual GEMM family used 0.205 s of the ten-second gate.

For throughput candidates that beat replay variation, use [one unprofiled same-save pair](#when-a-full-restore-or-live-pair-earns-its-cost), about 66 minutes before copies and shutdown. Use the per-change metrics alongside the 2% submissions/s screen. The same starts and stops can validate lifecycle changes. The policy trial can wait until after the long run.

**Evidence** · `oeis-perf-xenximxh.tar.gz`, SHA-256 `ba8f7eef72a2d2a4242ec3fea9866e5c52ccf87683238b9fe618955126507cf7`. Ordinary deltas come from `system-summary.json`, `system-progress-recovered.jsonl` and the system endpoints. Accepted diagnostics are in `trace-retry-2t67ji_8` and counter logs in `hardware-rsdzcc6_`. [Earlier trial decisions](#engineering-decisions-after-the-g95-trials)

### Remaining G95 opportunities on one workstation

**Use the existing throughput defaults for the long run.** The reference was `de31422d` and the candidate was `516c681a`, both on the G95 frozen inputs. A timing candidate had to beat the spread between reference repeats in both run orders. None qualified for the ten-minute-per-arm live comparison. The archive therefore contains no new whole-learner submissions/s or discovery-yield estimate. [Reproduction command](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#run-the-remaining-g95-trial)

| Candidate | Workstation result | Decision |
| --- | --- | --- |
| Nonblocking legal-mask upload | Each block decoded 14,268 tokens in 804 steps. Whole-batch µs/token in A/B/B/A order were 46.85, 49.84, 36.76 and 37.21. The candidate took 6.39% longer in the first pair and 1.22% less time in the reverse pair. Reference spread was 22.93%. CPU and HIP each matched their own legal-choice, order, RNG and resume receipts. The separate 1–4-row diagnostic took 75.81 vs 75.89 ms over the same 125 steps. | Keep the blocking upload and reusable mask. |
| Real-target-only output head | All three 32-example draws matched on inputs drawn, RNG state and scalar loss. Gradients passed tolerance, with maximum absolute difference 1.43×10⁻⁶. After one AdamW update, maximum absolute weight differences were 8.33×10⁻⁵, 6.53×10⁻⁵ and 9.93×10⁻⁵. Each failed the elementwise check (absolute tolerance 2×10⁻⁵, relative tolerance 10⁻⁴). The fixture starts from frozen weights with cleared optimizer state. | Keep the dense head. The correctness check stopped this stage before update timing. |
| Indexed matching cache | Eight checkers supplied 256 consecutive probes each. The full-term cache hit 1/2,048, the ordered-index key hit 59/2,048, and disabling the cache produced zero hits. Across all modes, ordered answers matched the captured digest and 18,919 independent audit verdicts matched across replays. Over the 1,792 probes after warmup, the ordered-index key cost 1.83% and 1.78% more CPU/probe than the shipped key. Disabling the cache cost 0.52% and 1.71% more. Reference spread was 1.95%. | Keep the full-term cache. Extra reuse did not reduce steady checker CPU. |
| Borrowed catalog evidence | For 16,384 ordered activation rows, borrowing reduced wall time/row by 9.30% in the first pair and 0.38% in the reverse pair. Reference spread was 7.85%. Ordered evidence, tags, draws and the small publication agreed. | Restore the reference resolver. The improvement cleared the spread in only one order. Keep sampled catalog-validation timing. |
| Checkpoint string sharing | On the same stopped bundle, sharing immutable parent text and score keys cut bytes by 18.27% (2.79 to 2.28 GB). Preparation and serialization together increased from 53.42 to 55.79 s wall (+4.44%) and from 53.31 to 55.64 s CPU. Both files passed restricted-load round trips. | Keep the existing writer. The single paired write shows a space saving at a time cost. |
| ROCm counter collection | Four counters returned a finite dispatch row on each of five shapes. The true one-row 64×64 decoder projection took 15.11 µs warmed in isolation, with 16 waves and 0.70% reported occupancy. The device exposed none of the requested DRAM read/write counters. | Keep the writable per-pass directory, one-row smoke test and per-shape counter receipts. These measurements describe individual kernels. |

**Where the remaining time went.** The full diagnostic restore took 24 min 31 s, including 16 min 44 s for 2,958,327 archive rows, 4 min 22 s selecting the checkpoint and 84 s building the visible index. Across 11,556 sampled rows, the catalog-validation call took 4.296 of 4.569 s in evidence checking (94.0%). The earlier ordinary restore reused its visible index, so elapsed restart times are not a matched comparison. For search, exact recipient lookup accumulated 6.68 s wall across 2,048 probes in the shipped-cache verification pass. That includes the SQLite lookup and catalog confirmation. Timing those parts separately would distinguish the next checker opportunity.

For saves, serializing `pending_search.parents` alone took 51.24 s and produced 2.63 GB. The learner field took 7.62 ms and 3.50 MB. These isolated field times identify where a checkpoint redesign could pay off. The copied learner advanced from G95 to G97 and verified membership, resumed draws, rejection of corrupt evidence and the published G97 digest. Neither this diagnostic search nor its two publications entered the throughput screen.

**Evidence.** Returned `oeis-g95-opportunities-85o_ebbh.tar.gz`, SHA-256 `277bf4df94d1b3c5f48b876a0422f062ee5264e6842e6f7e5d42345570d922b3`. The checker-local FIFO hit counts reproduce from the raw probes, the paired decisions reproduce from the block receipts, and all 20 counter receipts match the raw CSV rows. The nonzero trial exit records the rejected training update. The retired alternatives and their fixtures remain available at the measured revision. [Measured controller](https://github.com/grugnog/oeis-learn/blob/516c681a80096add04c03a5c7c09c620ebbdb935/scripts/trial-g95-opportunities.py)

### G95 worker notification and catalog offset results

**Keep single-offset recovery.** On catalog revision `57bbd254`, the candidate recovered all 2,062 IDs flagged for malformed explicit offsets. Index membership rose from 399,183 to 401,245 (+0.52%). Every prior member retained its ordered visible indices and value digest. Invalid rows fell from 2,072 to 10, with 633 layouts in each index. The cold builds took 61.77 s and 72.64 s respectively. The first startup with the fix rebuilds a format-1 index once, then reuses format 2. These are newly usable prompts. Discovery yield still requires ordinary search.

**Keep fast-worker notification batching for the long run.** The G95 replay measured 1,024 jobs per scenario per block, in reference/candidate/candidate/reference order. Per-cursor result digests matched in all four blocks for each scenario. The percentages below compare the first pair and the reversed pair, respectively. Lock counts came from separate verification passes.

| Arrivals | Coordinator CPU/job | Relay locks/job | Jobs/s |
| --- | ---: | ---: | ---: |
| Sparse | −9.86%, −0.30% | −13.53%, −13.28% | +1.38%, +0.04% |
| Bursty | −10.11%, +3.50% | −42.77%, −42.97% | +10.34%, −1.56% |
| Backlogged | −4.92%, −7.64% | −48.05%, −49.56% | +0.22%, +0.57% |

The diagnostic handoff window averaged 89.2 queued fast jobs excluding in-flight work. That makes the 96-job backlogged replay the closest of the three scenarios to observed operation. Backlogged jobs/s increased in both pairs (+0.22%, +0.57%), compared with 0.044% between reference repeats. The backlogged CPU savings exceeded the 2.39% reference spread. The preset rule also required both candidate sparse p99 refill times to stay within the slower reference value. In run order these were 138.322, 131.590, 138.833 and 133.173 µs. One candidate improved on both references and the other missed by 0.511 µs. The recorded replay verdict was **inconclusive** under that latency rule. Backlogged p99 also varied from 0.180 to 0.413 ms on the candidate. For the throughput-first training decision, the repeatable reduction in coordinator work and the consistent backlogged completion-rate gains favor batching. Whole-learner submissions/s and discovery yield remain unmeasured for this change. At the next planned live comparison, use the same save and format-2 catalog in both arms. The [reference relay with corrected offsets](https://github.com/grugnog/oeis-learn/commit/b858dfaee33094da01f30138114dde719c46a22e) isolates the scheduling change.

Returned `result.json` SHA-256 `6737700bac41ece1627e4a0b7d556c1e5f28f45142b6aa1ea6694a3643fda748`. The reproduction command pins reference `990726e4` and candidate `cd579a7b`. [Trial command](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#run-the-fast-worker-and-catalog-offset-trial)

## Single-workstation implementation plan

**Budget one focused replay session for the engineering changes.** The direct changes below can ship after normal tests, with zero dedicated performance trials. Add one short reference/candidate search comparison only if a decision depends on live scheduling, overlap or overall throughput. Run one workload at a time on disposable copies of the stopped G95 state. Build images, copy inputs and analyze results outside measured intervals.

### Implement directly

- Keep the accepted reusable legal-mask buffer and compact archive, the provisional grouped catalog reads with eight-item releases, two fast workers with early refill, and revision-validated reuse of the visible index. Use these in both arms. The four completed sampler windows already measured a 4.53% gain. [Sampler results](#g95-program-sampling-workstation-results) · [Catalog comparison](#g95-workstation-catalog-comparison)
- Count free workers on the first assignment to each lane in a dispatch pass. Decrement the count as batches are assigned. Test exact job, slot and batch order on empty, busy, mixed-lane and fast-refill queues. This removes repeated full-pool scans and adds none to idle passes. Include it in the next worker replay at no extra workstation start. [Dispatch loop](../../src/oeis_learn/workers.py)
- Split dispatch and reply draining under the existing timing flag. Aggregate slots scanned, assignments, replies and wakeups. Report selector wall and coordinator CPU time separately. Add sampled archive read, parse, validation and insertion timings, and summarize the existing GC, save and input-gap counters offline. Timing-disabled runs should avoid per-row clocks and per-token synchronization. Use the existing native-stack and thermal capture if another unexplained stall occurs. [Timing and stall collector](quickstart.md#measure-the-coordinator-on-a-disposable-copy)

### Trial 1. One session of fixed-work replays

Use a common harness and identical counters for reference A (the Spec 002 learner at `d245abc6`) and candidate B (the combined changes). Freeze the G95 trial policy, proposal/training batches of 64/32 and the 2 fast, 16 solver and 8 check workers for comparisons that exercise them. Prepare the fixtures once. Record both commits and image digests, checkpoint, catalog revision, device, settings, seeds and fixture digests. Use existing measurements or the first reference pass to select expensive changes worth implementing. Keep each change independently removable. Extend the existing replay tools with one command that runs affected fixtures in sequence and saves each result so an interrupted session can resume.

| Fixture | Changes to implement together | What distinguishes their effects and protects correctness |
| --- | --- | --- |
| Worker dispatch and collection | Start with the lane counts. Where idle scans or many small messages dominate, drain signaled slots in stable order and coalesce lightweight replies with a bounded wait. Exercise sparse, bursty and backlogged queues. | Measure coordinator CPU per completed job, slots scanned/assignment, empty queues checked/reply and messages/wakeup. Check jobs/s and p99 ready-to-refill time. Verify per-cursor results, fairness, early refill, arrivals during drain, worker exits and 30-second solver deadlines. [Worker replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_fast.py) |
| Indexed matching and audits | Run the native index on the 184 frozen probes. If work repeats, reuse immutable visible evaluations within the same catalog revision, grounded program and layout. Apply cursor rotation and capacity rules to each probe. | Compare native evaluations/probe, checker CPU/probe and peak memory. Require the same ordered recipients, truncations, displaced checks and independent WASM verdicts. Keep the two reserved slots. [Frozen workload](followup-review.md#what-the-two-reserved-checks-bought) |
| Archive activation and publication | Extend the 16,384-row archive-prefix replay through the production evidence and example paths. Optimize the measured SQL, repeated decoding or projection work. If copying dominates a save, remove redundant serialization and time a small, fixed disposable publication. | Report rows/s, SQL/parse/hash/insertion time and resident memory. For saves, report bytes and time in capture, bundle write/hash, commit and export. Check ordered examples, seals, first-solution tags, resumed state, corrupt-bundle fallback and legacy recovery. [Archive replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_recovery.py) · [Recovery tests](../../tests/test_recovery.py) |
| Model inputs and training | Pack feature and target transfers and reuse buffers on frozen batches. If the host still leaves a gap, prepare immutable inputs early and consume them at the intended model version in the original order. Try fixed-shape fusion or graph capture for repeated operations that remain expensive. | Count allocations and uploads and measure preparation, transfer and whole-update time. Compare tensors, loss and the resulting update from identical weights and RNG. Check buffered work across resume. Timestamp each batch's preparation and first use to measure overlap in the live pair. [Input path](../../src/oeis_learn/encoder.py) · [Training path](../../src/oeis_learn/learning.py) |
| Decoder handoff and tail | Reuse the ordinary, partial and long-tail batches. Measure cost by live-row count on the current sampler. Try row-index buffer reuse, fixed row buckets or less frequent compaction. Try fused mask/normalization/sampling if handoff still dominates. | Compare time/token, copies and bytes compacted by live-row bucket, then whole-batch time. Check every legal choice, token/program order, final RNG and buffered-page resume on each device. Collect per-step diagnostics separately from whole-batch timing. [Sampler replay and equivalence checks](program-sampling-experiment.md#verify-and-time-the-actual-sampler) |

Check fixed outputs first and stop the affected fixture on a mismatch. Warm both arms, then run four blocks per fixture in A, B, B, A order. Reset inputs and RNG for each block. Size a block for 15–30 seconds of work and give both arms the same count. With five fixtures that budgets **5–10 measured minutes**, plus setup, warmup and correctness checks. Let a longer fixed pass finish and record its actual duration. Keep a change when its primary metric improves in both orders beyond baseline repeat variation. Check companion cases, peak memory and tail latency against their own baseline ranges.

The combined A/B measures the bundle. If two changes move the same metric, a faster ordinary batch hides a slower tail, or a gain comes with higher latency or observed memory pressure, rerun **only that fixture** with one suspect change disabled. That difference measures the change's contribution with its neighbors enabled. Drop an ineffective change and keep the reference behavior where the short repeat remains inconclusive.

#### G95 focused trial results

Matching and training advanced to a short follow-up to isolate their speed gains. The direct lane-count change stayed in the normal build. Readiness-directed draining, the archive checked-index cache and decoder slice compaction were retired. [Trimmed candidate T](https://github.com/grugnog/oeis-learn/commit/f5ce0c59eedec60e7fcb30e368b2b9533a97e4a6) · [Experimental PR #80](https://github.com/grugnog/oeis-learn/pull/80)

All five fixtures matched their fixed-output digests. The 20 unprofiled blocks finished in A, B, B, A order with equal work counts within each fixture, totaling 391.7 measured seconds. A was the instrumented reference `de3db8b7`. B was the combined experimental learner `7e0471ea`. The table gives the cost reduction for B against the adjacent A in each order. A positive number means less time. The RSS column is the difference between the two arms’ mean process high-water marks.

| Fixture and primary cost | First pair | Reverse pair | A repeat spread | Peak RSS change | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Workers · coordinator CPU/job | +7.28% | +12.92% | 11.09% | +8.8 MiB | Retire readiness-directed draining. Keep the independently shipped lane count. |
| Matching · checker CPU/probe | +40.88% | +39.07% | 3.10% | +9.5 MiB | Check how much the 32-entry visible cache saves on first and repeated passes. |
| Archive · activation time/row | −1.92% | −2.35% | 0.12% | +13.1 MiB | Drop the checked-index cache. |
| Training · time/update | +4.51% | +4.71% | 0.82% | +18.7 MiB | Separate target packing from feature packing. |
| Decoder · time/token | −1.18% | +0.07% | 0.40% | +30.2 MiB | Drop slice compaction. Keep the previously accepted legal-mask buffer. |

- **Workers.** Over 2,048 completed jobs per pass, reply queues inspected per message fell from 13.74–14.07 to 0.70–0.71. Backlogged p99 refill improved from 0.223 to 0.197 ms on average, while sparse p99 rose from 0.123 to 0.133 ms. Jobs/s rose 0.57%. The comparison bundled readiness with lane counting, and the first CPU reduction was within the A-repeat spread.
- **Matching.** Mean warm checker cost fell from 1.075 to 0.645 ms/probe. A performed 184 source evaluations per pass and B performed zero after warming on the same 184 probes. Both returned the same ordered recipients, truncations and independent verdicts, including 91 reserved and 270 general completions under the trial policy. The repeated stream measures cache hits. The live checker hit rate remains unknown.
- **Archive.** Sampled parse time fell 32.8%. Activation of the same 16,384 rows slowed from roughly 312 to 319 µs/row. The disposable publication wrote 1,176,968 bundle bytes in each arm. This result covers the prefix and small save.
- **Training.** A 32-example update averaged 8.13 ms on A and 7.76 ms on B. Feature uploads fell from five to one for the same 138,240 bytes. Target construction fell from 32 tensors to one, with one 2,816-byte target upload in both arms. Input tensors, logits, loss, updated weights and final RNG matched.
- **Decoder.** The 4,756-token pass copied 2.75% fewer estimated cache bytes. Partial-batch time improved 1.91%, while ordinary and tail times rose 0.89% and 0.98%. CPU and HIP token choices, output order and buffered resume matched.

Every fixture put both B peak-RSS observations above both A observations. Each receipt covers the whole process lifetime, including imports and warmup. The first return cannot attribute that offset to the timed operation. None of these fixed-work percentages measures live submissions/s or discovery yield.

**Evidence.** Returned `report.tar.gz` SHA-256 `016f5c3d777446f8d534e807420a36951a04751015dd63c3587c99939eb76ed9`. The returned manifest identifies the Radeon 8060S run at G95 checkpoint `a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390`, catalog `57bbd254e161585873f56950ff19ba6dc4aeb66c` and model version 9,798,882. All five summaries recompute from the block receipts, all ten output digests recompute from their checks, and the harness file hashes match the recorded checkout. [Original runner](https://github.com/grugnog/oeis-learn/blob/8f4e6dbcf133d7a188546a44bc4007a964cc1d19/scripts/trial-focused.py)

### G95 matching and training follow-up

**Adopt the 32-entry visible-evaluation cache and keep the existing training path.** The follow-up reused the original frozen G95 inputs and HIP reference image. All five verification receipts matched within their fixture. Matching preserved native outputs, recipient order, truncations and independent verdicts. Training reproduced input tensors, labels, logits, loss, updated parameters and final RNG state.

| Workload | First comparison | Reversed comparison | Decision |
| --- | ---: | ---: | --- |
| Matching, first pass with a fresh reader | 20.62% less CPU/probe | 18.99% less | Cache the grounded program and its visible executions. |
| Matching, repeated passes | 38.40% less CPU/probe | 38.31% less | Reference spread was 0.04%. |
| Training, target packing vs. reference | 9.60% longer/update | 4.10% longer | Retire target packing. |
| Training, feature and target packing vs. reference | 5.89% longer/update | 6.16% longer | Retire combined packing. |

Each matching block ran 77 warmed passes of 184 probes. The cache cut native source evaluations from 184 to 23 on the first pass and to zero on warm passes. Each reader keys entries by the grounded program and ordered visible terms. Recipient lookup, cursor rotation and independent audits still run for each applicable probe. Peak process RSS was 7.7–8.6 MiB higher with the cache. Most of that difference was present before the fixture started. Retained growth during the fixture was 0.2–0.4 MiB lower in the two cache runs. This fixture measured neither live hit rate nor end-to-end submissions/s.

Each training block ran 1,403 synchronized 32-example updates in A, T, B, B, T, A order. The reference took 7.35–7.38 ms/update, target packing took 7.65–8.09 ms and combined packing took 7.81–7.82 ms. Packing reduced target tensor construction from 32 to one and feature uploads from five to one. Adding feature packing to target packing gave mixed results, 3.38% faster in the first pair and 1.98% slower in reverse. The initial 4.5–4.7% whole-update gain did not repeat. All arms reserved 180 MiB of device memory at peak. Update time determined the decision.

The matching blocks ran in A, T, T, A order. The timing comparisons above were recomputed from all ten block receipts, and the correctness digests from their underlying checks. Returned `report.tar.gz` SHA-256 `5e6dc34ecf686c5c9cc2d1fecc3e01d08304db801db71ab73f67c43a971767c4`. [Reproduction command](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#run-the-matching-and-training-follow-up) · [Recorded controller](https://github.com/grugnog/oeis-learn/blob/9735386dae3f0f6d6f4c4db2176c63c6c90a5cb6/scripts/trial-focused.py)

### When a full restore or live pair earns its cost

**Recovery or publication alone.** Before adopting a recovery change, restore one complete disposable G95 copy and verify publication identity, archive membership and fixed resumed draws. For a save change, publish and read back the committed checkpoint. Use the candidate start and stop of the live pair below if it is already needed. Otherwise finish after validation. Add a matched full reference restore only to quantify a full-restart gain. The compact build spent **16.40 of 22.95 minutes** in archive activation. [Measured restart costs](#g95-compact-archive-workstation-results)

**Interacting search changes.** If worker readiness, message batching or input prefetch changes live scheduling, compare the surviving changes together. Use one unprofiled system run per arm from independent copies of the same checkpoint, with identical workers, policy, index reuse and collector. Give each five minutes of warmup and **five measured minutes**. The two recoveries and search windows together budget about **66 minutes** at the observed compact-build recovery time, before builds, copies and shutdown. Both copies must publish and stop cleanly. Reuse the start and stop timings for recovery and publication. [System collector and matched-run example](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#compare-the-catalog-change-from-the-same-stopped-publication)

Choose throughput changes by whole-window unprofiled submissions/s from the same save, with completed updates and verified discoveries alongside it. Use refill latency and optimizer-to-next-input gaps to explain changes in completed work. Preserve result integrity, fairness and solver deadlines. Show the full windows, one-minute blocks and rates after excluding complete report intervals containing GC, a save or a missed heartbeat. Use the previous 2% throughput target as a practical screen. If run order or pauses could decide adoption, run one reversed short pair only if the decision is worth another two starts. Otherwise record the result as inconclusive. Report verified IDs/hour and per million submissions by route as context for these short windows.

### Changes that need different evidence

- **Device-resident grammar or cross-page batching.** Pursue these only if the fixed decoder replay still shows substantial handoff or tail time. Write the batching, page fairness, model-version, RNG and checkpoint replay contract first. A persistent recovery index similarly needs a focused spec for generation binding, integrity, invalidation, fallback and migration. Changing save format or moving publication off-thread also needs crash and rollback tests. Reuse the same replay fixtures for prototypes.
- **Learning and audit policy.** Screen independent draws, refits and recipient ranking or caps on the same frozen draws and ordered probe stream. Count unique eligible recipients and displaced checks, and retain an exploration floor. For a promising policy or numerical change that alters draws or updates, use a separate matched discovery comparison. Freeze the endpoint panel and decision criteria up front. Measure downstream parents and alternatives, original-route and cross-target full IDs and held-out retention. Extend the windows only if more verified outcomes could settle the decision. [Policy evidence and criteria](workstation-review.md)
- **Pool size, kernels and hardware.** Keep the measured worker settings and solver bounds. Inspect captured timeout cases and ready-but-unserved work before changing capacity. Revisit an individual GEMM, larger proposal batches or machine tuning only if fixed-shape timings, queue latency, model staleness or hardware counters identify a bottleneck. Use the relevant fixture above for the first test. [Lower-priority opportunities](#smaller-wins-policy-tradeoffs-and-low-priorities)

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

### Pre-training benchmark on the integrated build

Use `./scripts/profile-hip.py --mode full` on the stopped workstation. The first copy provides the production-rate window, including a routine save and continued optimization. A second copy supplies the sampled live indexed-cache hit fraction, queue and refill distributions, native stacks and GPU trace. The hardware calibration runs last when the frozen G95 inputs are available. [Workstation command, outputs and recovery](quickstart.md#run-the-full-benchmark-before-a-long-training-run)

Start the review with the final checkpoint digest, worker failure causes, source errors, full-GC and publication intervals, and the weighted whole-window and pause-filtered rates. The five-minute blocks expose changes over the course of the run. Compare sampling time per token and polling cost with the G95 results in this report, then use the diagnostic copy to investigate the largest remaining cost. Check the paired older-target scores alongside full IDs/hour and full IDs/million submissions. The defaults select older archived targets. Held-out accuracy requires a supplied panel.

#### Integrated G95 run, ordinary window complete

Revision `990726e4` ran 2,006.61 measured seconds from the same stopped G95 checkpoint as the sampler trial. It submitted 2,963,684 proposals, made 34,776 optimizer updates and added 80 full IDs. The copy published G96 during measurement and stopped cleanly at G97. The collector read back and verified the 2,789,910,009-byte G97 bundle. The main state stayed at G95.

| Measurement | Integrated run |
| --- | ---: |
| Submissions/s, whole window | 1,476.96 |
| Submissions/s, excluding two pause intervals | 1,539.19 |
| Sampling µs per decoded token, whole window | 37.70 |
| Full IDs per million submissions | 26.99 |
| Full GC wall / collecting-thread CPU | 20.84 / 20.81 s |
| Recovery / archive activation | 22.78 / 16.29 min |

The two long report intervals bracketed a full GC (21.20 s interval) and the routine publication (60.56 s interval). All seven exposed thermal and power-limit residency counters stayed flat across the samples inside each gap. Core thermal and fast power-limit residency increased elsewhere in the window. Twelve worker failures were solver deadlines. No worker loss, handler error, swap use or cgroup OOM was recorded. The catalog recorded 4,460 source errors. The last-error examples included malformed offsets, insufficient terms and catalog conflicts. On 258 tokens from 32 older IDs the mean loss fell from 1.051 to 0.994, while token accuracy fell from 60.85% to 58.91%. The earlier G95 sampler windows averaged 1,595.30 pause-filtered submissions/s and 37.68 µs/token. This single integrated window had a different publication schedule and cannot attribute the throughput difference to a particular change.

**Diagnostics recovered.** The original return stopped at the native py-spy preflight. The completed return adds worker handoffs, native stacks, a Python profile and a GPU timeline. Four hardware-counter passes still failed. [Findings and validation times](#opportunities-from-the-completed-g95-benchmark)

### Measurement coverage on Spec 002

| Capture | Where to read the measurements |
| --- | --- |
| Ordinary coordinator and polling | `system-summary.json` gives exclusive elapsed and thread CPU deltas, input gaps, GC by generation, and scans per assigned batch and reply. Progress records carry the monotonic heartbeat, slow spans and overwrite counts. The ordinary collector enables phase timing on the disposable copy. |
| Worker scheduling | `--handoffs` adds six stage queues, service and eligible slot-seconds, arrivals, starts, completions, batch sizes and shared-wakeup outcomes. Queue, delivery, native service, collection and ready-to-refill latency distributions are reported for identifiable intervals. Cross-target audit and ordinary admission retain distinct stage labels. Recent sampled receipts contain PID, incarnation, batch, cursor, operation and route. |
| Model and yield | The system summary shows sampled decode steps, tokens and elapsed host time by live row count. Progress records include shape, dtype, strides, version, finished rows, logical compaction bytes, mask/choice transfers, encoder cache reuse, target lengths and padding totals. Compare per-strategy first full by route, parents and alternatives in `strategy_deltas`. Handoff captures include distinct selected/skipped recipients and sampled completion cost by stage, strategy and route. A supplied frozen panel produces paired CPU retention scores. |
| Software traces | The ROCm pass writes nested ROCTX ranges with batch and model version for coordinator spans, page read/release, upload, optimization, result collection and sampled decoder phases. Optimizer return and first input remain point markers. A separate bounded native stack pass covers the coordinator and its subprocesses. Host enqueue ranges and synchronized fixed replay timings have different meanings. |
| Hardware and attainable rates | The isolated Roofline command enumerates the selected device's counters, records forward linear shapes in the frozen training and decoder cases, and measures representative shapes plus CPU, GPU and host/device copy bandwidth with and without CPU copy contention. Raw per-dispatch counter CSVs retain hardware units. Unsupported or empty counters are marked unavailable. Logical FLOPs and operand bytes come from tensor geometry. |
| Recovery and publication | Sampled archive reads, payload bytes, JSON parsing, evidence seals, validation and object insertion accompany the activated-row count and SQLite query plan. Publication separates serialization, flush/fsync, directory fsync, hash, generation commit and model export. `lifecycle.jsonl` follows host CPU ticks, read/write bytes per device, dirty/writeback memory, pressure, clocks and exposed sensors across copy, startup and shutdown. Use phase timestamps for boundaries. Other host activity contributes to device totals. |
| Collection integrity | Each live copy writes `capture-manifest.json` with clone, image, revisions, publication identities, options, paired clocks, record counts, available profiler-drop messages and missing sensor groups. Native/profiler windows and preflight files have separate identities. An unknown drop total stays null. |

[Commands, units and sampling limits](quickstart.md#collect-workstation-metrics) · [System and trace collector](../../scripts/profile-hip.py) · [Fixed hardware calibration](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts/profile-roofline.py)

Compare the same stopped input, output contract and fixed workload for engineering changes. Then use independent matched, unprofiled discovery windows and frozen endpoint scoring for training or policy changes. A counter/fixed-workload pass can be short. The production-rate window should be long enough to cover multiple publications and full catalog phases when lifecycle or learning is the target.

This capture provides the timing and capacity evidence. Saved compact endpoint models would support retention, fixed-input logits and quality comparisons after a proposed change.

### Next workstation comparison

The following protocol was used for the comparison on disposable copies of the stopped G95 state.

1. Add phase timestamps and both wall and main-thread CPU time around optimizer completion, worker polling, result handling, catalog reads, input preparation and the first GPU submission for the next batch. Add a slow-phase recorder for the unexplained 31-second pause. Capture a reference with these timers before changing behavior.
2. Prepare one catalog-read change on CPU. Fetch several logical pages per native call and preserve the release order of each eight-item page. Verify the rows, invalid-row accounting, catalog wrap and saved cursor against the reference.
3. Compare reference and candidate on the same fixed workload with heavy tracing off. Check ordered results and record elapsed time, submissions/s and model updates/s. Keep scheduling, solver deadlines and the trial policy fixed throughout the comparison. Use a separate short trace if the timers still leave the largest gap unexplained.

If input preparation fills the gap, pack or prepare inputs earlier. If the coordinator is waiting on worker results, investigate collection and refill. If the gap largely disappears with heavy tracing off, prioritize the decoder handoff. Hardware-counter passes become useful once the team selects a specific kernel. Evaluate changes to sampling, precision or learning policy in matched unprofiled discovery windows with frozen endpoint scoring.

### CPU implementation and fixed-read results

The timing reference records exclusive elapsed and coordinator-thread CPU time, each completed optimizer-to-next-input interval, long phase segments and slow garbage collections. A missed ten-second heartbeat captures thread stacks. The catalog candidate reads up to 64 rows in one call with the G95 settings and releases the original eight-row scheduling pages. The collector can now copy the stopped visible index and records whether recovery reused it. A cold-index option reproduces the earlier rebuild. [Pinned builds and workstation commands](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#compare-the-catalog-change-from-the-same-stopped-publication)

The local CPU replay used 4,096 consecutive synthetic IDs, 30 terms of `i + n²` per ID, and a one-term invalid row at every 19th ID. It warmed the filesystem, alternated read widths across four paired rounds, and ran a second pass through each native reader. The timer includes the native fetch and JSON decoding. Digest calculation runs outside the timer.

| Reader state | Calls per pass, 8 → 64 rows | Median elapsed, 8 → 64 rows | Median thread CPU, 8 → 64 rows | Reduction in elapsed read time |
| --- | ---: | ---: | ---: | ---: |
| Fresh prompt cache | 512 → 64 | 745.4 → 670.0 ms | 739.9 → 669.6 ms | 10.1% |
| Warm prompt cache | 512 → 64 | 94.4 → 74.5 ms | 93.9 → 73.4 ms | 21.1% |

All passes ended at A004096 with 215 invalid rows and the same ordered-page SHA-256 `89a1a73bb35105723a2c5453b889170f602d1988f3633204b227f9bf21eadb8b`. A separate regression covers a wholly invalid scheduling page, an invalid terminal key, a partial last page and pass wrap. The existing pressure-and-resume test checks page release and model version across a save. These figures come from a development build on a synthetic catalog.

## G95 workstation catalog comparison

**Keep grouped reads provisionally.** The candidate submitted 9.75% more proposals per second across the full windows. Before a single long pause in the reference, the difference was 0.49%. The real catalog replay showed a small fresh-reader benefit and a warm-reader regression. The timing and index-reuse changes earned their place independently. The most useful next observation is the identity and native stack of the thread using CPU during a pause.

### Comparability and throughput

Both archives contain byte-identical `before.json` files for G95, model 9,798,882, checkpoint `a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390`. The same collector (`ac0d9d8`), GPU, catalog, trial policy, learner arguments and timing flags were used. Both ran with Python sampling and ROCm tracing off. The reference ran first. Each copy warmed independently for about five minutes. Their opening measured model versions were 9,804,074 and 9,804,042. Only the CPU replay fixes the exact rows processed in both arms.

| Measurement | Reference, full window | Grouped, full window | Reference, first 58 intervals | Grouped, first 58 intervals |
| --- | ---: | ---: | ---: | ---: |
| Active seconds | 321.05 | 300.75 | 291.38 | 290.69 |
| Proposals submitted/s | 1,357.57 | 1,489.88 | 1,484.74 | 1,492.08 |
| Optimizer updates/s | 15.779 | 17.317 | 17.263 | 17.345 |
| Decoded tokens/s | 7,004.2 | 7,657.7 | 7,659.3 | 7,663.0 |
| Completed recipient checks/s | 317.14 | 351.42 | 347.43 | 350.84 |
| Catalog elapsed ms per released eight-row page | 2.488 | 0.958 | 0.976 | 0.950 |
| Catalog thread CPU ms per released page | 0.963 | 0.949 | 0.959 | 0.941 |

The collector closes at the first qualifying progress report after 300 seconds. The last reference report interval lasted 29.67 seconds, taking it past the target. The first 58 complete intervals compare ordinary operation up to the last reference report before the pause. They are a sensitivity check chosen after inspection. Submissions and updates rose about 0.5%, and token throughput differed by 0.05%. The submission-rate difference ranged from −0.42% to +1.65% across five consecutive ten-interval blocks and the final eight intervals.

A second calculation removes only the 27.40 seconds that the main thread spent off CPU in the slow catalog span. It gives 1,484.25 submissions/s for the reference. Each build had one run, in fixed order, so the frequency of this pause and the size of any repeatable throughput gain remain uncertain.

![Proposal throughput in both runs and coordinator process CPU, main-thread CPU and GPU activity during the reference wait](figures/g95-catalog-wait.png)

The upper panel averages submissions between consecutive reports. Shading marks the timed catalog call in the reference. The lower panel uses two-second host samples. For CPU, 100% is one core and the process figure includes the main thread. GPU busy is device-wide.

### Where the pause occurred

At 23:10:47.77 UTC, the reference began a 27.471-second interval from optimizer return to the next input submission. One catalog page call occupied 27.445 seconds of elapsed time and 43 ms of main-thread CPU. At 23:10:55 UTC the ten-second watchdog placed the main thread on the line that calls the native catalog reader and decodes its JSON. All 14 system samples within the gap showed the main thread sleeping in `futex_do_wait`. Twelve consecutive GPU samples read 0%. There was no publication or recorded long main-thread garbage collection in that interval. The two measured solver expirations, A086168 and A129338, had already appeared in earlier progress reports.

**The coordinator process was still doing work.** Between the first and last in-gap samples, 26.00 seconds elapsed. The process used 26.16 CPU-seconds while its main thread ran for 38 ms and spent 0.28 ms runnable and waiting for a CPU. The container used 26.16 CPU-seconds in total. Coordinator read/write byte counters and major faults stayed flat. The NVMe samples recorded zero read operations and at most 3.25% device utilization. This localizes the activity to other threads of the coordinator process. The capture lacks per-thread CPU counters and native stacks to identify the busy thread or the owner of the wait. The catalog binding releases Python's GIL, takes a native mutex and returns JSON. Several boundaries can therefore share the same Python source line. The earlier 31.17-second G95 pause had a different signature, with its main thread on CPU for about 96% of the interval. [Reference call](https://github.com/grugnog/oeis-learn/blob/5fb8f3e709dd7ea09300e71005b63b38dce66d5d/src/oeis_learn/run.py#L594) · [Native binding](https://github.com/grugnog/oeis-learn/blob/5fb8f3e709dd7ea09300e71005b63b38dce66d5d/crates/oeis-core/src/binding.rs#L171)

### What usually fills the gap

The candidate completed 5,208 optimizer-to-input intervals averaging 21.17 ms. Per interval, dispatch, polling and selector waits took 10.41 ms, catalog work 3.44 ms, result handling and page release 5.09 ms, and preparation through the start of the input transfer 0.62 ms. The remainder includes training draws and other coordinator work. Over the first 58 report intervals, the two arms averaged 21.17 and 21.11 ms. Across the full windows they averaged 26.60 and 21.17 ms. These are host intervals. GPU work can overlap them.

Sampling programs was the largest routine coordinator phase, about 93 seconds in each pre-pause comparison, or 32% of elapsed time. GPU busy had the same 32% median in both full windows, with means of 29.75% and 32.45%. Host CPU was 16.82% and 17.34% busy. The candidate spent about 5.9% of its pre-pause elapsed time in catalog reads. With identical work and all other times fixed, even eliminating that phase would cap the throughput gain at about 6.3%. The ordinary windows collected no hardware compute or memory-traffic counters for a new Roofline measurement.

### Fixed catalog replay and lifecycle

The workstation replay traversed the first 8,192 rows of revision `57bbd254e161585873f56950ff19ba6dc4aeb66c`, ending at A008192 with one invalid row. Every pass produced the same ordered-page digest, `5072b307732446b01311725b92624f2bcd45b7ae194d9cede84318ed509da72d`. The filesystem was warmed first. Four paired rounds alternated which read width went first. Each fresh reader immediately repeated the traversal using its own prompt cache.

| Native prompt cache | Calls per pass, 8 → 64 rows | Median elapsed, 8 → 64 rows | Median thread CPU, 8 → 64 rows | Paired rounds |
| --- | ---: | ---: | ---: | --- |
| Fresh | 1,024 → 128 | 801.39 → 790.84 ms | 799.44 → 789.37 ms | Grouped faster in 3 of 4. Its median elapsed time was 1.32% lower. |
| Warm | 1,024 → 128 | 26.25 → 31.84 ms | 25.97 → 31.73 ms | Grouped slower in 4 of 4. Its median elapsed time was 21.28% higher, about 5.59 ms across all 8,192 rows. |

Both disposable learners reused the separate visible-matching index, validating it in 0.39 and 0.41 ms. The earlier cold copies spent about 71 seconds building it. Learner recovery still took 23.27 and 23.11 minutes, including 16.73 minutes activating archive examples in each arm. At the final save, bundle writing took 54.06 and 52.56 seconds, predominantly on the coordinator thread. Both stop-time watchdogs showed PyTorch serialization. Hashing added 1.19 seconds per arm. Neither measured search window included a save. Both copies then published distinct G96 checkpoints.

From the start of copying to completion, the collector took 40.06 minutes for the reference and 35.43 minutes for the candidate. The initial copy and prelaunch status stage accounted for 257.93 versus 10.10 seconds, before either learner started. After the final learner report, the collector took another 67.74 and 66.25 seconds to finish. Time the state copy, status reads and container teardown separately when optimizing benchmark turnaround.

The full windows yielded 12 new full IDs from 435,851 submissions in the reference (6 original, 6 recipient) and 18 from 448,079 submissions in the candidate (11 original, 7 recipient). The reference recorded two bounded solver expirations during measurement and one during warmup. Both candidate expirations occurred before measurement. Neither arm recorded a worker loss or handler error. These short asynchronous windows had no frozen endpoint scoring and provide insufficient evidence for a change to learning policy or solver deadlines.

**Next measurement.** On a missed heartbeat, collect two short per-thread CPU deltas for the coordinator, then the native stacks of the busy thread and the waiting main thread. Record the catalog cursor and requested width, time inside the native reader and time back in Python, plus GC activity with its thread ID. A separate diagnostic run can then distinguish native work, lock acquisition and GIL reacquisition without adding a heavy trace to an ordinary throughput window. For routine throughput, prioritize the measured sampling and poll/dispatch paths over further tuning of catalog read width.

| Returned evidence | SHA-256 |
| --- | --- |
| Reference `oeis-perf-mifoo4s7.tar.gz`, learner `5fb8f3e` | `c6fddd859da246af1d522f972dcdc94d4159a5846eb195a832a23a3b81df66eb` |
| Candidate `oeis-perf-57cq4l3c.tar.gz`, learner `9dbcb48` | `82c60b6a7b8d3e87bb881fb05b71b22605a80a7c93067911ba4524d7e08f7cc5` |
| `catalog-replay.json` | `af0270d060cde2540a11ce8155af1c309c09a51d5028ec76b9aa14a7eeaf8242` |

Recomputing both `system-summary.json` files from their raw samples with collector `ac0d9d8` reproduced every field. The prefix rates use endpoint counter differences divided by observed active seconds. The wait analysis joins `system.jsonl` and `coordinator_timing` on the host monotonic clock. [Collector](https://github.com/grugnog/oeis-learn/blob/ac0d9d80709eb7c436413199764be6608abdccbc/scripts/profile-hip.py) · [Fixed replay](https://github.com/grugnog/oeis-learn/blob/9dbcb481f5b19d4593018409210900fbb3a30e46/assessment/replay_catalog.py)

### Full garbage collection on G95

The diagnostic repeat on the eight-row reference (`5fb8f3e`, collector `05a4b34`) spent **27.620 s** in generation-2 garbage collection during a **27.621 s** catalog call. The main thread used 27.568 CPU-seconds inside GC. The Python watchdog located it in `json.decoder.raw_decode`. The native stack on container TID 2 showed CPython traversing a dictionary in `subtract_refs`, inside `gc_collect_main`. The dictionary's owner remains unknown. The earlier grouped-build capture independently caught a 27.810 s generation-2 collection while sampling, with the main thread traversing a list. The original 27.446 s reference event had a sleeping main thread and still lacks a native stack for the busy helper.

The two half-second CPU samples put the main thread at 99.1% and 100.9% of one logical core. Across 13 in-GC system samples, all seven AMD thermal and power-limit residency counters stayed flat. The main thread spent 0.92 ms runnable and waiting for CPU across the inner 24.00 s. Coordinator storage bytes and major faults stayed flat. Source archive `oeis-perf-c3vnr51r.tar.gz`, SHA-256 `04f27543e4ffd31af62131f9a42a3e0c1266a42c1d6a7d218444179f9932d2f0`. The matching Python ELF build ID is `337d65cf00021797985cc9f77c0cc334a9fbeb38`.

The last progress record before this collection counted 2,963,936 verified structures. Both admission and recovery now retain the visible terms, token IDs and example record as tuples of immutable values. CPython can remove these from cyclic GC tracking as they survive collections. Validated provenance stays in its existing JSON representation until a donor is selected. Recovery still checks each origin and evidence seal. Newly admitted records use the same archive encoding.

| Local CPU replay | Original representation | Compact representation |
| --- | ---: | ---: |
| First full collection after archive activation | 218.7 ms | 88.2 ms |
| Median subsequent full collection | 221.5 ms | 58.5 ms |
| Collector-tracked example records after the sweeps | 65,536 | 0 |
| Resident process memory after the sweeps | 465.3 MiB | 368.9 MiB |
| Mean donor-origin lookup CPU time | 1.42 µs | 4.01 µs |

Four fresh processes used the workstation's Ubuntu CPython 3.12.3 executable (matching ELF build ID) and CPU PyTorch. They loaded identical copies of a synthetic, sealed SQLite archive, in baseline, compact, compact, baseline order. Each of 256 IDs had the same 100 terms and 256 distinct programs returning the index through additions or subtractions of zero. Each process used the production archive activation path, then ran eight full collections. The subsequent-collection median uses the last five per process. Every measured collection reclaimed zero objects. Resident memory and first-collection figures are medians across processes. A separate CPython 3.12.16 replay measured 238 ms and 74 ms for subsequent collections.

All 8,192 fixed-seed example draws and 8,192 donor lookups agreed across revisions. A separate pair of runs resumed the same synthetic G1 checkpoint and trained for 12 CPU optimizer updates of 32 examples each. Encoder and writer weights had the same SHA-256 (`566094ad6b380ddc99af24a9de3df20a0cb9c553cd1a7e15a9b5145a05978946`), and the training RNG states matched, including after save and resume. The workstation had about 31 donor hits/s in the 582 s preceding its last pre-stall report.

### G95 compact archive workstation results

**Keep the compact archive.** The original build (`a4000c9`) ran first, then the compact build (`360d6c0`). Each resumed a separate copy of G95 against the same catalog revision, reused the visible index and ran the trial policy with grouped reads, proposal batches of 64 and training batches of 32. Both runs used five minutes of warmup and a 30-minute unprofiled measurement ending at the next progress report.

| Measurement | Original archive | Compact archive |
| --- | ---: | ---: |
| Measured search time | 1,810.19 s | 1,804.26 s |
| Completed generation-2 collections | 1 | 1 |
| Time in full GC (share of measured search) | 27.535 s (1.52%) | 21.113 s (1.17%) |
| Full GC seconds per observed hour | 54.76 | 42.13 |
| Median coordinator resident memory | 23.675 GiB | 19.980 GiB |
| Submissions/s over the whole window | 1,382.90 | 1,508.24 |
| Optimizer updates/s | 16.01 | 17.44 |
| New full IDs (per million submissions) | 72 (28.76) | 70 (25.72) |
| Archive activation / total recovery | 19.01 / 25.81 min | 16.40 / 22.95 min |

Both collections ran on the coordinator main thread during `catalog_read`, used 27.471 and 21.071 thread CPU-seconds respectively, and reclaimed zero objects. The observed pause fell by 6.42 s (23.3%) and median resident memory fell by 3.695 GiB (15.6%). One collection per run leaves the frequency and range of pause durations uncertain. The earlier 27.446 s wait with a sleeping main thread remains unexplained.

Whole-window submissions/s rose 9.06%. The reference published G96 in its final 62.44 s report interval, including 60.72 s in save phases. The compact run had no measured publication. Excluding complete report intervals containing a publication, a completed full GC or a gap of at least 10 s gave 1,453.46 versus 1,526.05 submissions/s (+4.99%). The reference was slower early and its cgroup read 254 MiB over the window versus 3.6 MiB for compact. After inspecting the five-minute blocks, we applied the same exclusions to complete report intervals between 15 and 30 minutes of measurement. Rates were 1,551.66 versus 1,546.52 submissions/s (−0.33%). Run order and differing I/O limit what this pair can establish about sustained throughput and recovery time.

The runs submitted 2,503,316 and 2,721,257 proposals. Full IDs per million submissions fell 10.6%. The 10 and 13 worker failures were all bounded solver timeouts. The fixed replay above matched example draws, donor lookups and resumed weights. The two asynchronous discovery windows leave the effect on yield unresolved. Use the compact representation in both arms of the sampler trial.

| Workstation report | SHA-256 |
| --- | --- |
| Original `oeis-perf-4m08e3j1.tar.gz` | `c9417fc1ef0948fe09730eb2acf2322b8a277638cac2630ece0c02a584811a25` |
| Compact `oeis-perf-k73xndid.tar.gz` | `f339db052d84216c63b19bb86acc9a52d5a50abdec10f15d580ecae42da0cbaa` |

Both reports completed. Their byte-identical `before.json` identifies checkpoint `a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390` and model version 9,798,882. Collector `05a4b34` omitted the full-GC aggregate from its summary. Recomputing each summary with `system_summary` reproduced every original field and recovered the all-thread generation-2 deltas from `system-start.json` and `system-end.json`. Rates use cumulative counter differences divided by elapsed time at the same report boundaries. [Collector with full-GC aggregation](https://github.com/grugnog/oeis-learn/blob/a4000c927cfa4412a2b70da7b184aca6c644562e/scripts/profile-hip.py)

## G95 program-sampling workstation results

**Keep the reusable mask in the default sampler.** The reference (`360d6c0`) and candidate (`2293549`) used the compact archive, grouped catalog reads and the same model and search settings. Each of four disposable copies started from the same stopped G95 publication, warmed up for five minutes and ran for 30 measured minutes without a profiler. Rust filled the candidate mask for unfinished rows in their original order. HIP still received the mask and returned the chosen tokens at each step. The CPU and HIP fixed replays matched token and program order, RNG state and save/resume behavior on each device. [Implementation and fixed replay](program-sampling-experiment.md#first-workstation-sampler-result)

| Measurement across the two windows per build | Reference | Reusable mask |
| --- | ---: | ---: |
| Submissions / measured seconds | 5,439,104 / 3,606.02 | 5,688,431 / 3,607.98 |
| Submissions/s, whole window | 1,508.34 | 1,576.62 |
| Submissions/s, excluding pause intervals | 1,526.20 | 1,595.30 |
| Sampling wall time per decoded token, µs | 43.71 | 37.68 |
| Model proposals/s | 502.83 | 525.60 |
| Decoded tokens/s | 7,857.04 | 8,210.09 |
| Optimizer updates/s | 17.52 | 18.30 |
| Mean live rows per decoder step | 21.23 | 21.32 |
| New full IDs/hour | 132.78 | 169.62 |
| New full IDs per million submissions | 24.45 | 29.89 |

Submissions/s rose **4.39%** with the reference first and **4.66%** with the candidate first. The pooled gain was **4.53%** using total submissions divided by total measured seconds for each build. It was also **4.53%** after excluding whole report intervals with a full GC, a publication or a gap of at least ten seconds. Both comparisons cleared the 2% target. Each window had one full GC of about 21 seconds and zero measured publications. The first reference collected during sampling. The other three collected during a catalog read. Sampling time per token fell **13.79%** across the full windows and **12.30%** after the exclusions.

The candidate windows found 91 and 79 new full IDs, compared with 72 and 61 in the references. The counts are relative to G95 in each copy and can overlap. Two runs per build leave the long-run effect on discovery yield uncertain. Bounded solver timeouts accounted for all 34 candidate and 20 reference worker failures. Both candidate copies and the final reference published G96 and exited cleanly. The first reference exited with code 139 during its final stop, after all its measurements had been written. Its native crash location remains unknown. [Per-run results, five-minute blocks and source archive](program-sampling-experiment.md#completed-g95-sampler-trial)

### Polling and dispatch after the sampler change

The two G95 candidate windows span 3,607.98 seconds of ordinary search. Subtracting the `coordinator_timing.phase_ns` counters in each `system-start.json` from its `system-end.json` gives the following exclusive times. Result handling after collection has its own phase. [G95 sampler evidence](program-sampling-experiment.md#completed-g95-sampler-trial)

| Coordinator activity | Elapsed seconds | Share of search | Coordinator thread CPU seconds |
| --- | ---: | ---: | ---: |
| Dispatch and collect worker replies (`worker_poll`) | 454.12 | 12.59% | 221.84 |
| Check for or wait for a worker event (`worker_select`) | 360.98 | 10.00% | 49.99 |

The sampler windows predate the change to count free workers once per lane per dispatch pass. The normal build still shares wakeups and checks each worker for replies. The fixed worker replay found a sparse-refill latency cost for readiness-directed draining. [Worker replay results](#g95-focused-trial-results) · [Worker implementation](../../src/oeis_learn/workers.py)

The system summary reports dispatch, select, drain and result handling separately in elapsed and coordinator-thread CPU seconds. It divides the window's dispatch and lane-count slot visits by assigned batches, drain slot visits and empty queues by reply messages, and results collected on a shared wakeup by the number of shared wakeups. Missing counters and zero denominators produce null ratios. [System collector](../../scripts/profile-hip.py)

## Archived workstation trials

Current workstation commands are `./scripts/run-hip.sh` for training and `./scripts/profile-hip.py --mode full` for the pre-training benchmark. The benchmark includes retention scoring, worker handoffs, stack sampling and ROCm diagnostics. Hardware calibration uses the frozen inputs when available. [Training quickstart](../001-discover-oeis-programs/quickstart.md#build-and-start-training-on-lab) · [Benchmark quickstart](quickstart.md#run-the-full-benchmark-before-a-long-training-run)

| Completed comparison | Decision or continuing use | Controller or fixture revision |
| --- | --- | --- |
| Independent-draw rate | The checkpoint pairs disagreed, so the selection rule retained full rate (1.0). | [`66035c38`](https://github.com/grugnog/oeis-learn/blob/66035c383ed0c58c83efe4c15c09084199cd5e80/scripts/compare-draw-rates.sh) |
| G81–G95 discovery policy and evidence export | The combined policy passed both rollout guardrails. The normal HIP launcher resumes it with `--discovery-policy trial`. | [`2d47a828`](https://github.com/grugnog/oeis-learn/blob/2d47a8288a2a91ea3231a5e639f5af54fb7f48ae/assessment/spec002-hip-handoff.sh) |
| Stopped edit, worker, recipient and recovery replays | The ordered recipient fixture measured reservations at fixed capacity. It also provides a starting input for future ranking work. | [`87e65358`](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_recipients.py) |
| Grouped catalog reads and archive garbage collection | Keep grouped reads and compact archive records. The general benchmark still captures stalls and GC. | [`9dbcb481`](https://github.com/grugnog/oeis-learn/blob/9dbcb481f5b19d4593018409210900fbb3a30e46/assessment/replay_catalog.py) · [`46b04b7d`](https://github.com/grugnog/oeis-learn/blob/46b04b7de2c40f64e4fd6c62bf710f270c6ad642/specs/002-improve-discovery-yield/quickstart.md#compare-garbage-collection-from-the-stopped-g95-save) |
| Program sampling | Keep the blocking reusable mask. The second controller recovered the interrupted measurement. | [`4025c486`](https://github.com/grugnog/oeis-learn/blob/4025c4863e8f5a2b1fe2860805198213e1c36caf/scripts/trial-program-sampling.py) · [`9183b8f9`](https://github.com/grugnog/oeis-learn/blob/9183b8f900f7f3c5ed9d5bf683a478c65370b4df/scripts/trial-program-sampling.py) |
| Five focused fixtures and the matching/training follow-up | The original controller builds the G95 inputs used for hardware calibration. The follow-up reused those inputs. | [`8f4e6dbc`](https://github.com/grugnog/oeis-learn/blob/8f4e6dbcf133d7a188546a44bc4007a964cc1d19/scripts/trial-focused.py) · [`9735386d`](https://github.com/grugnog/oeis-learn/blob/9735386dae3f0f6d6f4c4db2176c63c6c90a5cb6/scripts/trial-focused.py) |
| Worker notifications and catalog offsets | Keep batched fast-worker notifications and single-offset recovery. | [`de31422d`](https://github.com/grugnog/oeis-learn/blob/de31422de988a2949044b1fd91ff74b2d956ac1e/scripts/trial-worker-offsets.py) |
| Remaining G95 throughput candidates and counters | No candidate passed the screen for a live pair. Keep the hardware-counter repair and sampled catalog-validation timing. | [`516c681a`](https://github.com/grugnog/oeis-learn/blob/516c681a80096add04c03a5c7c09c620ebbdb935/scripts/trial-g95-opportunities.py) |

To rebuild missing calibration inputs, use the original five-fixture checkout at `8f4e6dbc` with the stopped G95 save, its catalog and original report or evidence export. Running `./scripts/trial-focused.py --fixtures decoder` in that checkout prepares the shared inputs before running the decoder comparison. Keep the resulting `inputs/` directory with its sibling `input-digests.json`. Subsequent benchmarks use these directly.

**Open measurements.** To measure the whole-learner effect of fast-worker notification batching, use the existing system benchmark on the same save with the same format-2 catalog in both arms. Pass each checkout to `--learner-checkout` and compare submissions/s over the ordinary windows. The [reference relay with corrected offsets](https://github.com/grugnog/oeis-learn/commit/b858dfaee33094da01f30138114dde719c46a22e) isolates the notification change. The [stall collector](quickstart.md#capture-the-next-coordinator-stall) also remains available for the sleeping-main pause.

Recipient ranking still needs a fixed-capacity comparison that measures distinct recipients reached and checks displaced on identical probes. A promising ranking would justify matched discovery windows lasting several hours per arm. The completed reservation comparison and the G95 throughput trials settled different decisions. [Opportunity and screening criteria](#opportunities-from-the-completed-g95-benchmark)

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
