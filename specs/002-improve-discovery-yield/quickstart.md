# Run and benchmark the workstation learner

> Historical procedure. Use the revisions recorded below or the pre-retirement
> tree at `535462c4`. For the current archive and commands, use the
> [Spec 004 quickstart](../004-harden-discovery/quickstart.md).

The continuous HIP launcher resumes the selected discovery policy on the main state. The full benchmark measures disposable copies of a stopped save. [Start training on lab](../001-discover-oeis-programs/quickstart.md#build-and-start-training-on-lab) · [Workstation defaults](contracts/workstation.md#run-configuration) · [Completed trial revisions](workstation-performance-review.md#archived-workstation-trials)

## Run the full benchmark before a long training run

From the updated Spec 002 checkout on `lab`, with the main learner stopped, run this command. It uses the latest stopped save at `OEIS_RUN`, the matching `OEIS_CATALOG` and the selected `OEIS_RENDER_NODE`. Budget for two learner recoveries, two warmups and one ordinary hourly publication. The source stays stopped. The command prints one return archive.

```bash
./scripts/profile-hip.py --mode full
```

| Stage | What to review |
| --- | --- |
| Ordinary search | After five minutes of warmup the first copy runs for at least 20 minutes, through a routine publication and subsequent training. The command checks the final checkpoint SHA-256 after shutdown. `benchmark-review.json` gives the whole-window rates, five-minute blocks and rates excluding complete intervals with a publication, a completed full GC or a gap of at least ten seconds. It distinguishes recorded deadline expirations from other worker failures. |
| Pauses and headroom | The ordinary copy runs with phase timing. The host reads per-thread CPU and wait channels over two half-second intervals on up to three missed heartbeats. `pause-samples.json` records their timestamps. Align them with GC, hardware residency and pressure in the raw logs. Native stacks come from the separate diagnostic copy. The dedicated stall mode below can attach an unwinder during a recurring pause. |
| Learning | After shutdown the collector scores up to 32 distinct older IDs on the opening and ending models, using the first archived target for each ID in opening-generation order. `retention-panel.json` freezes exactly those prompts and targets. `retention.json` identifies both models, token counts, accuracy and loss. For a genuine held-out comparison, supply your own frozen panel with `--retention-panel FILE`. |
| Scheduler and software traces | A second copy starts from the same checkpoint, settings, GPU and image. After warmup it measures two minutes of worker handoffs, then takes bounded native stack snapshots of the coordinator and one reported worker per active stage, samples Python stacks for 60 seconds, and gates ROCm tracing for ten seconds. Native snapshots in `native-snapshots/` carry their own timestamps and have no statistical sampling weight. These windows run successively. Detailed worker accounting is enabled on this copy and ROCm collection is paused during the handoff and stack windows. `recovery.json` locates the accepted sessions. The cache hit fraction is over sampled successful indexed probes and is null for an empty sample. |
| Hardware calibration | After both learners stop, the collector runs the fixed G95 calibration on the same GPU and image if `~/oeis-g95-focused/inputs` exists. Use `--roofline-inputs DIR` for a different fixture location. `roofline-status.json` lists the manifest or the reason calibration was unavailable. |

Return the printed `.tar.gz`, including when a stage fails. A recovery from a failed counter inventory reuses the saved shape and bandwidth calibration when the pinned device, image and frozen inputs match. `./scripts/profile-hip.py --recover REPORT` can reuse a completed ordinary window and collect missing diagnostics. A failed ordinary shutdown remains visible on recovery. Compare G95 rates only when the opening checkpoint, search settings, GPU and measurement scopes match. One window can reveal a blocked pipeline or a quality regression on the frozen examples. Long-run discovery yield requires more observations.

## Measure the coordinator on a disposable copy

From a clean checkout with the main learner stopped, run the following to take a five-minute ordinary sample after the default warmup. Each invocation copies the latest complete save. The printed return path contains the input publication, image, settings, progress records and summary.

```bash
./scripts/profile-hip.py --mode system --system-seconds 300
```

The collector enables `OEIS_PHASE_TIMING=1` for the copied learner. In `system-summary.json`, `coordinator_timing.phase_ns` contains exclusive **[elapsed nanoseconds, coordinator thread CPU nanoseconds]** per phase within the measured window. `worker_select` is time inside the selector. Recent builds split `worker_dispatch` and `worker_drain` from the remaining `worker_poll` overhead. Older builds include dispatch and collection in `worker_poll`. The summary also reports worker counter deltas and startup archive timings sampled every 256 rows. Archive check time includes parsing. `handle_results` follows collection. The per-process counters reset on each launch and live in the report.

`input_gaps` counts intervals ending within the window, from optimizer return on the host to the call that transfers the next model input's first tensor. `input_gap_phase_ns` partitions their time by phase. `mean_input_gap_wall_ns` gives their average duration. Per-report `longest_input_gap` gives monotonic start/end timestamps, thread CPU time and its breakdown. The summary selects the largest reported example wholly within the window. Transfers and optimizer work remain asynchronous. Use `--mode traces` in a separate invocation to line up the host markers `oeis.optimizer_return` and `oeis.first_input` with actual device activity in the ROCm database.

Live progress in `trainer.log` retains the last eight phase segments or coordinator-process garbage collections lasting at least one second. Each slow collection identifies the native thread in the container, the coordinator phase at its start, and the number of objects collected or left uncollectable. `system-summary.json` reports `coordinator_timing.full_gc` for all generation-2 collections completed in the measured window, including subsecond collections. Its wall and thread CPU nanoseconds overlap the phase timings. A gap of ten seconds since the last progress heartbeat triggers a one-shot Python stack dump, including a stall that holds the GIL. Save timings distinguish state capture, bundle writing and hashing, compact-weight preparation, the database commit and model export. [Workstation evidence and comparison plan](workstation-performance-review.md#next-workstation-comparison)

### Capture the next coordinator stall

With the main learner stopped, run this from the workstation checkout. It watches a disposable copy for up to 30 minutes after warmup and finishes after the first missed heartbeat. The collector checks native attachment on a small HIP process before copying the save. It uses `eu-stack` from elfutils inside the learner image, a compatible host installation, or Nix. The diagnostic container gets `SYS_PTRACE`.

```bash
./scripts/profile-hip.py --mode stall --system-seconds 1800
```

The default checkout uses grouped reads. To diagnose an already-built comparison arm, add `--learner-checkout PATH` pointing to its checkout (`5fb8f3e` for the reference or `9dbcb48` for grouped reads). Allow time for recovery and the final save in addition to the watch window. Use the separate `--mode system` runs for throughput comparisons because native unwinding briefly stops threads.

Return the printed `.tar.gz`. Start with `stall/event.json`. It identifies the trigger, the busiest helper in each CPU interval, and the monotonic start and end of the native attach. The trigger is the learner's ten-second watchdog or a 10.5-second gap seen independently on the host. The collector waits up to 30 seconds for the next report. A partial capture records which threads produced frames. A window with ordinary progress throughout records `no_stall_observed`.

| Question | Evidence in the archive |
| --- | --- |
| Who used the core while the coordinator waited? | `stall/thread-cpu.json` ranks every thread present across each of two half-second intervals. 100% is one logical core. Read the main thread's state, wait channel and runnable wait. Match its **container TID** and each busy helper's container TID to the `TID` sections in `stall/native-stacks.txt`. Module names and build IDs help with stripped symbols. |
| What was the learner doing? | The Python watchdog dump is in `system-console.log`. Compare `coordinator_timing.slow`, its monotonic phase boundaries and the save generations in `stall/before.json` and `stall/after.json` when available. Those records can distinguish a catalog wait from a publication or a slow GC. The Python catalog line alone covers the binding call and JSON decoding. |
| Did temperature or a power limit coincide with the pause? | Compare two-second `system.jsonl` samples before, during and after the event. `hardware` includes the available CPU and GPU temperature channels, CPU frequencies, fan RPM, power, cooling states and throttle counters. For an AMD v3.0 metrics table, compare changes in the core, graphics and SoC thermal residency counters with changes in the power-limit counters. A clock or power drop while the GPU is idle is inconclusive on its own. `stall/sensors.json` maps sysfs paths, labels, limits and absent sensor groups. Unreadable values are null. [Kernel AMD metrics layout](https://github.com/torvalds/linux/blob/v6.18/drivers/gpu/drm/amd/include/kgd_pp_interface.h) · [Firmware counter definitions](https://github.com/torvalds/linux/blob/v6.18/drivers/gpu/drm/amd/pm/swsmu/inc/pmfw_if/smu14_driver_if_v14_0_0.h) |
| Could Linux have delayed the learner? | Compare host CPU, memory and I/O pressure, cgroup CPU throttling, faults and I/O counters in `system.jsonl` with `mpstat.txt` and `iostat.txt`. `stall/kernel.log` requests recent kernel messages around the event, including driver resets or thermal warnings visible to the current user. Cgroup CPU throttling measures scheduler quota enforcement. |

### Collect workstation metrics

For a short scheduler diagnostic, stop the source learner and run the following command on `lab`. It uses a disposable copy, the normal learner image and 60 seconds of measured search. Recovery, warmup and final publication add time. Omit `--handoffs` for an ordinary throughput comparison.

```bash
./scripts/profile-hip.py --mode system --warmup-seconds 30 --system-seconds 60 --handoffs
```

- In `system-summary.json`, `coordinator_timing.worker_polling` covers the measured window. An assignment is a batch. A reply is one relay message, including a start notification. `results_per_wakeup` counts completed or failed items collected in polls woken by the shared reply socket. Undefined ratios are null. The phase CPU clock measures the coordinator thread.
- `worker_handoffs` gives window deltas and latency percentiles. Nanosecond percentiles are upper bounds in power-of-two buckets. Batch-size percentiles are exact. Busy time counts occupied slots. Eligible time counts free compatible slots with queued work at the scheduler's current stage priority. Both are slot-seconds after dividing the nanosecond totals by one billion. Queue stamps are bounded to 4,096 entries, with drops counted. Every 32nd batch per worker, starting with the first, carries native timestamps. The most recent 32 receipts expose individual worker and cursor identities. Distinct recipient counts are cumulative at each endpoint and the selected and skipped sets can overlap.
- The model samples one proposal batch in 32 for live-row, handoff and compaction measurements. Per-step host time includes the existing token readback. No additional device synchronization occurs in ordinary search. Use per-step GPU events and synchronized fixed workloads for device timings. Target lengths, position counts, cache hits and release-version lag are coordinator counters.
- Align `phases.jsonl` with `lifecycle.jsonl` by host monotonic time. The phase records include collector and completed child CPU time for the copy. Once the learner starts, its private cgroup supplies cumulative CPU use, device I/O and pressure through recovery and shutdown where the host exposes them. Host-wide counters and missing cgroup samples are labeled separately.
- Add `--retention-panel FILE` to the system run to score both published endpoints on CPU after shutdown. Use a frozen Spec 002 panel with a publication receipt and an `older` or `held_out` array of rows containing `entry`, `visible` and `tokens`. The report records the panel hash and per-group token accuracy and mean token loss. Held-out IDs must be absent from both training archives. Older archived targets measure retention separately. `retention.json` identifies both models.

Use `./scripts/profile-hip.py --mode native --python-seconds 15` for a bounded native/Python stack sample without a ROCm profiler. Use `--mode traces` for the warm GPU pass with ROCTX spans. Trace timestamps and clock anchors are in the returned directory. In both cases the source learner stays stopped.

For hardware measurements, keep `~/oeis-g95-focused/inputs/{model.pt,inputs-hip.pt,training.json,publication.json}` and its sibling manifest `~/oeis-g95-focused/input-digests.json`. For a moved fixture, pass the inputs directory with `--inputs` here or `--roofline-inputs` to the full benchmark. The [original fixture builder](workstation-performance-review.md#archived-workstation-trials) can recreate it from the G95 save, catalog and evidence. It runs fixed work in the revision-checked image and can run without restoring a learner.

```bash
./scripts/profile-roofline.py
```

It prints a new `oeis-roofline-*` directory. `observed-shapes.json` records each observed forward linear shape and first device duration. `selected-shapes.json` includes the one-row decoder tail and the highest total logical FLOP shape in each replay class. `calibration.json` compares sustained linear rates and 64 MiB copy payload bandwidth in decimal GB/s. The contended pass overlaps a one-thread CPU copy on separate buffers. `manifest.json` identifies available counter passes and their CSV files. A missing counter provides no hardware utilization estimate. `--no-pmc` keeps enumeration and calibration and skips counter passes. The printed rates describe this workload and device configuration. [ROCm counter enumeration](https://rocm.docs.amd.com/projects/rocprofiler-sdk/en/docs-10.2.0/how-to/using-rocprofv3-avail.html)

## Exercise the failure and learning boundaries on CPU

Run these checks from the repository root in the project’s Python 3.12 environment with the pinned Z3 library, Rust WASM target and installed native extension.

```bash
cargo test --locked --workspace
OMP_NUM_THREADS=1 python -m pytest -q -m 'not hip'
```

The existing suites cover these outcomes.

| Exercise | Passing observation |
| --- | --- |
| Stall one solver before a query, during a check, and during result extraction with capture off. Race a valid completion with expiry. Save and resume during a batch. | One specific timeout for each interrupted started fit, a ready completion counted once, unstarted siblings recovered in order, and the next healthy job finishes. With capture off, the last confirmed stage is the acknowledged solver fit. Worker death and exhausted native work have distinct causes. |
| Use the [external fit replay commands](contracts/workstation.md#external-fit-replay) on selected requests. | A254294 at −9, −8, −7 with values 4, 5, 0 is inconsistent by the independent modulo-4 oracle. Replacing 5 with −22 is satisfiable. Any exact binding passes. A010034 gives the 173-bit slope `8936582237915716659950962253358945635793453256935559`. Test work exhaustion separately from wall expiry. |
| Open an older complete save, publish again and simulate a compact-model export failure. | The full save resumes with learning and pending work. Validate the compact file against its source publication, then reproduce fixed CPU scores in a clean directory containing only the model and prompts. The failed export leaves the published generation usable. |
| Use a seeded production structural edit on a return-only A003462 parent. Exercise two locals, a signed offset and a dead update. | The edited target round-trips, fits on visible terms, changes a returned integer when an update is neutralized after grounding the original binding and passes the independent check on all 100 original positions. The visible-only A019482 witness fails its reserved check. Only verified examples enter training. |
| Use repeated recipient IDs, different bindings, a full queue and ordinary work waiting. | Two reserved slots cannot hold the same recipient. Ordinary checks and alternative bindings still get service. Eight inherited general jobs drain in place. After one finishes, a reserved job can enter alongside seven general jobs. Resume restores pending jobs and reservations. Sampling remains uniform across solved IDs with their original full/short weights. |

The 30-second default leaves headroom over the CPU checks with the pinned build. The signed A254294 satisfiable control took up to 0.741 seconds, the 20-term loop with bounds 3,000–3,019 took about 0.09 seconds, and the recorded A010034 fit took under 0.004 seconds.

| Reviewed convergence commits | CPU evidence |
| --- | --- |
| Phase 7, T026–T039, through `151f9ed1` | The regressions cover partial solver frames, late receipts, supervised stateful witnesses, compact-weight integrity, both stopped collector modes and missing rate counters. [Commit range](https://github.com/grugnog/oeis-learn/compare/4e360b27...151f9ed1) · [CPU suite](https://github.com/grugnog/oeis-learn/actions/runs/47363719931) · [Image smoke](https://github.com/grugnog/oeis-learn/actions/runs/47363719915) |
| Phase 8, T040–T049, through `89e63074` | The regressions cover expiry during final publication, a worker’s empty exception, query commit receipts, interrupted frozen probes, historical model extraction, incomplete capture accounting and unavailable status deltas. [Commit range](https://github.com/grugnog/oeis-learn/compare/151f9ed1...89e63074) · [CPU suite](https://github.com/grugnog/oeis-learn/actions/runs/47371730684) · [Image smoke](https://github.com/grugnog/oeis-learn/actions/runs/47371730557) |

On the T038 fixed workload, all eight optional slots were occupied and each probe examined 16 hits. In Python 3.12 the median time per `accept_hits` call across seven sets of 25,000 calls fell from 11.56 µs to 7.67 µs. The before/after comparison preserved parent updates, visible counts, order and all 16 dispositions. T015 subsequently found that training occupied 160.707 ms of the longest fully joined queue wait. The capture times the whole optimizer update. The reviewed decision retains the tested trainer build. [Saturated-queue change](https://github.com/grugnog/oeis-learn/commit/c79ddb732c3edbfbfb04e4a12e42de2bda855615) · [T015 results](tasks.md#t015-workstation-evidence)

## Compare published windows

The historical G58 status deltas are the reference for the same collector calculation.

| Publications | New full IDs (original + recipient) | Active seconds | Submissions | Completed recipient audits | Full/hour | Full/million |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 138 (72 + 66) | 25,589.282 | 42,249,009 | 10,754,985 | 19.41 | 3.27 |
| G51–G58 | 74 (48 + 26) | 25,628.463 | 40,798,173 | 10,535,382 | 10.39 | 1.81 |

The collector can validate a compact snapshot at its stopped source with `--validate-model MODEL --state STATE`. Save the resulting receipt before distributing the model. `--score-compact MODEL PROMPTS` accepts JSONL rows with `entry`, `visible` and `tokens` and needs only those two files in the compatible CPU runtime. For a legacy publication, `--extract-legacy COPIED_BUNDLE OUTPUT_MODEL --state STATE --baseline-status STATUS` checks the copied full bundle against that publication and extracts one compact model.
