# Workstation profiling

## Run it

Use the [collector](../../scripts/profile-hip.py) from the checkout you want
to measure. Stop the learner and allow its save to finish. On the HIP host
the usual [launcher prerequisites](../../README.md#profiling-a-stopped-run)
apply. The host needs Python 3, GNU cp, Git, Podman and crun. Install py-spy
on PATH or allow the collector to locate it with Nix. Only the Python pass
adds SYS_PTRACE to its isolated container.

```bash
python3 scripts/profile-hip.py --output "$HOME/oeis-profile-$(date -u +%Y%m%d-%H%M%S)"
```

The default state is `$OEIS_RUN` or `~/oeis-state`. The default catalog comes
from `launch.json` on a managed installation and otherwise from `$OEIS_CATALOG`
or `~/oeis-corpus-001`. Explicit `--state` and `--catalog` paths are supported.
The collector builds a separate image from the checkout, or checks the
revision of `OEIS_HIP_IMAGE` if supplied. It leaves the managed image pin
alone. Use a clean checkout for comparisons. The render node, automatic
or fixed worker counts, solver timeout and proposal and training batch
overrides follow [run-hip.sh](../../scripts/run-hip.sh).

Choose a new output path outside both input trees. The collector holds a
shared writer lock and copies the stopped format-6 files before opening
SQLite. Each pass has its own archive, current checkpoint bundles and
matching scoring companions, visible index, lineage and tested-results
cache, including SQLite sidecars. It copies no model history, cold evidence
or previous logs. The source state is never mounted in a container. Only
one working copy exists at a time. Allow space beside the output for the
active files, new saves, WAL growth, raw traces and their compressed archive.
A reflink can save most of the initial copy where the filesystem supports it.

| Pass | Default after warmup | Evidence |
| --- | ---: | --- |
| `--mode system` | 1,200 s | Ordinary active rates, queue depths, deferrals, new failures, lifecycle, one-second Linux and AMD samples |
| `--mode python` | 60 s | 20 Hz py-spy speedscope stacks, including idle threads and workers, coordinator phase and input-gap timing, GC, handoffs, observed projections and standalone calibration |
| `--mode rocm` | 10 s | GPU dispatch preflight, gated HIP calls, kernels, copies and rocTX markers, with the original RocPD databases |
| `--mode full` (default) | All applicable passes | One review and upload archive |

Every pass warms for at least 300 seconds **after** the first live report
and waits for optimizer and decoder activity and worker settling. During a
full run the ordinary pass sizes the pools. The traces reuse those settled
counts so instrumentation cannot change the split. Standalone passes and
traces without an ordinary result use the launcher defaults or overrides.
Use `--warmup-seconds`,
`--system-seconds`, `--python-seconds` and `--rocm-seconds` to change lengths.
Ordinary and Python accounting ends at a live report boundary. Use
`--system-seconds 3700` to include a normal hourly publication. All passes
also request a normal stop, verify a newer checkpoint and hash its bundle.
Shutdown can include draining workers, multiple saves and profiler flush.
Its elapsed time is separate from steady throughput.

On Linux CPU hosts use the installed project environment and add
`--device cpu`. This skips Podman and ROCm. Add `--mode system` to avoid
any trace dependency. For an individual failed pass use its mode with a
fresh output path and the same input. A nonzero exit can still leave usable
completed passes. Check `summary.json` for errors and the source digest before
combining results. A rerun after training advances represents a different
workload.

## Read the evidence

Start with `review.md` and `summary.json`. The sibling `.tar.gz` includes
those, per-pass results, logs and raw captures. It can contain paths,
program examples, device information and stack frames. Review before sharing.

1. **Measure the ordinary window.** Use proposals, decoded tokens and optimizer
   steps per active second. The same counter checks as `oeis-learn benchmark`
   reject settings changes or resets. Active time includes routine saves.
   Separate the copy, launch to first report, learner recovery breakdown,
   steady window and stop. Use `training.timeline` to distinguish recurring
   pressure from a single stall. First discoveries are noisy.
2. **Locate pressure.** Match `system/progress.jsonl` and `system/samples.jsonl`
   by monotonic time within this pass. Inspect main-thread runtime and runnable
   delay, CPU cores by pool relative to the CPU budget, cgroup throttling,
   pressure, memory headroom, disk activity, WAL and GPU sensors. Process
   rates use consecutive samples of the same PID and start tick. Very short
   workers can be missed. Summed RSS includes shared pages more than once.
   Device readings include competing jobs. Missing readings are unavailable.
   CPU ticks use the host clock rate in the summary. Disk sectors are 512
   bytes. hwmon power is in µW, temperature in m°C and frequency in Hz.
3. **Explain waits.** A five-second queue snapshot can catch a pool just
   after collection. In the system pass, compare the fractions of worker
   time assigned and in service in `training.occupancy` and each timeline
   interval with CPU cores by pool, pending depths and deferrals. Use
   `training.worker_failure_causes` for new deadlines and errors. The
   Python pass adds completions, queue and receipt delays.
   Handoff window deltas and trailing latency samples have different periods.
   A Python leaf includes native work and waits. Compare main-thread stack
   samples separately from relays and workers. During ordinary report gaps
   of ten seconds or longer, inspect thread states, wait channels and CPU
   ticks. In diagnostic passes the learner watchdog dumps stacks to
   `stderr.log`. Leave the cause open if the samples do not distinguish it.
4. **Read the timeline.** In `rocm/trace/` use the gated database and
   `rocm/window.json`. `rocm/preflight/` is a separate test. The report
   unions overlapping intervals, reports API/device and kernel/copy overlap
   and lists the longest internal GPU gaps as duration, start and end in ns.
   Inspect those gaps against the recorded coordinator markers and HIP
   calls. APIs can be asynchronous. Never add overlapping service times
   or align timestamps across independent passes. Instrumented rates and
   ordinary sensor readings answer different questions.
5. **Estimate ceilings.** The [calibration](../../scripts/profile_roofline.py)
   records linear layers during Python warmup, then removes the hook. It
   selects frequent calls, high total work and small tails for grad-enabled
   and inference forwards. After learner exit it replays the observed shapes,
   strides, bias and dtype. One-thread host copy, device copy, pinned transfers
   and large GEMM provide sustained references. Copy bandwidth counts reads
   and writes, transfers count payload once. For an M×K by K×N projection
   the model counts 2MKN FLOPs and one read of inputs, weights and bias plus
   one output write. The reference ceiling is the lower of GEMM throughput
   and copy bandwidth times ideal FLOP/byte. This estimate excludes backward,
   fusion and measured cache traffic. A low ratio alone cannot establish a
   memory bottleneck. Add e.g. `--pmc SQ_WAVES` only for a supported counter.
   This runs separate gated replays with checked dispatch rows. No counter
   replay occurs in the ordinary benchmark.

For a [speed-of-light analysis](../002-improve-discovery-yield/workstation-performance-review.md),
bound opportunities before ranking fixes. If a serial phase owns fraction
`f` of elapsed time, halving it gives a conditional `1 / (1 - f/2)` speedup.
Overlapping work can remove that opportunity. Use the measured fraction,
frequency and scenario bound to report magnitude. Assess complexity, risk
and uncertainty independently for every candidate.

| Signal to investigate | Magnitude to quantify | Complexity and risk | Remaining uncertainty |
| --- | --- | --- | --- |
| Recovery, index or publication spikes | Seconds per restart or per active hour, peak bytes | High for storage changes that affect recovery | Warm page cache, terminal drain versus routine save |
| Deferrals with sustained queue growth | Wait seconds and delayed throughput by pool | Moderate for sizing, higher for scheduling changes | Overlap with useful GPU work and selection bias at report time |
| Coordinator input gaps and tiny projections | Critical-path wall share, dispatch frequency and reference gap | Moderate to high for batching or fusion | Synchronization, cache reuse and trace overhead |
| Memory, CPU or device saturation | Sustained utilization, pressure and throttling against capacity | Low for isolating a competing workload, higher for layout changes | Shared sensors, missing counters and clock limits |

## What survived the cleanup

The [pre-cleanup tools](https://github.com/grugnog/oeis-learn/tree/535462c40f059e4bcb909ed024a6566128c2fdbf/scripts)
show what each experiment needed. T236 (`db793aff`) removed the clean-state
benchmark. T237 (`a2794955`) kept a gated trace and removed most collection
and analysis. This review restores a single host entry point.

| History reviewed | Retained purpose | Left in Git |
| --- | --- | --- |
| `d60befe2`, `47a8cccb`, `3e20efbb`, `f0f3a4a1`, `f71ca693` | Separate warmed measurements, publication, PID accounting, checked gate and extended HIP APIs | Earlier shell wrappers and alternative launch paths |
| `5fb8f3e7`, `05a4b34a`, `de3db8b7`, `827779ac`, `491a7248` | Input gaps, worker pressure, stall evidence, calibrated shapes and opt-in hardware counters | Special-purpose native attach sessions and frozen G95 inputs |
| `74a78edb`, `990726e4`, `77671170`, `222d4c5c` | One command, independently recoverable results and a review archive | Focused strategy trials, retention panels and archival retry machinery |
| `3dabbf4c`, `38c4e703`, `70fb4b5f`, `83f14557`, `ea378607` | Current recovery path, index state, actual training, I/O, disk high water and publication | Conversion grids, alternate readers, Parquet comparisons and winner requalification |
