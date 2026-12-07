# Validate maintenance and the combined policy on the workstation

The CPU regressions use disposable state. The workstation handoff resumes the existing main run and mounts its catalog read-only. [Interface contract](contracts/workstation.md) · [CPU setup and Z3 build](../001-discover-oeis-programs/quickstart.md#build-and-exercise-the-cpu-path)

**The lab run is stopped at G95.** T015, T023 and T024 have passed. SC-005 selected the combined trial. The operator requested that training stay stopped. The follow-up comparisons ran on CPU. The original workstation sequence is preserved below as a record of the completed handoff. [Stopped follow-up](followup-review.md) · [Measured windows](workstation-review.md) · [G81 maintenance evidence](tasks.md#t015-workstation-evidence) · [G95 workstation performance review](workstation-performance-review.md)

## Run the remaining G95 trial

With the G95 save stopped and the existing focused inputs at `~/oeis-g95-focused/inputs`, run this from the updated Spec 002 checkout on the HIP workstation.

```bash
./scripts/trial-g95-opportunities.py
```

The defaults use `OEIS_RUN`, `OEIS_CATALOG` and `OEIS_RENDER_NODE` from the earlier benchmark. Use `--inputs` if you moved the frozen directory along with its sibling `input-digests.json`. The command holds the source writer lock and copies state with reflinks where available. Allow space beside the output directory for two disposable copies and temporary checkpoint writes. Each completed stage leaves a JSON receipt. If a stage fails, check its log in the printed return archive.

The default runs the fixed-work screens, warms the restored search for one minute, takes up to two minutes of consecutive per-checker probes, and runs a single same-save pair only for eligible throughput candidates. Use `--focused-only` to finish after the screens and lifecycle checks. One full restore is needed for the screens and two more if the live pair runs. [Metrics and decisions](workstation-performance-review.md#remaining-g95-opportunities-on-one-workstation)

## Run the fast-worker and catalog-offset trial

The training build keeps single-offset recovery and fast-worker notification batching. The fixed replay favored batching for backlogged throughput. To reproduce the comparison of reference `990726e4` and candidate `cd579a7b`, run the following command from the updated checkout. [Measured results](workstation-performance-review.md#g95-worker-notification-and-catalog-offset-results)

```bash
(
  set -e
  replay=$(mktemp -d)
  git worktree add --quiet --detach "$replay" de31422de988a2949044b1fd91ff74b2d956ac1e
  trap 'git worktree remove "$replay"' EXIT
  "$replay/scripts/trial-worker-offsets.py"
)
```

The command uses Podman on CPU. It reads `OEIS_CATALOG` (default `/home/owen/oeis-corpus-001`) and its pinned Git and b-file caches. It uses the G95 jobs at `~/oeis-g95-focused/inputs/jobs.json` when available, otherwise deterministic native fit jobs. Pass `--jobs FILE` for another copy of the frozen inputs. Both arms use the same jobs and pauses. The script builds or reuses revision-labelled images, then runs A/B/B/A worker blocks with sparse, bursty and backlogged arrivals. It counts wake-lock acquisitions separately from timing, verifies per-cursor results, and reports coordinator CPU/job, jobs/s and p99 refill.

Each image also builds a private visible index. The comparison checks every previously indexed ID’s visible indices and value digest, lists newly usable IDs among the legacy offset exclusions, and records the remaining count. The script prints the path of one `result.json` to return. It can run without restoring a learner checkpoint. On the next normal startup the updated learner rebuilds its derived visible index once. [Benchmark findings](workstation-performance-review.md#opportunities-from-the-completed-g95-benchmark)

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

### Compare garbage collection from the stopped G95 save

The G95 comparison is complete. The compact archive is the reference for subsequent throughput experiments. The workstation review records both report hashes, the full-GC and memory measurements, and the effect of a save on submissions/s. [G95 compact archive results](workstation-performance-review.md#g95-compact-archive-workstation-results) · [Commands to reproduce the comparison](https://github.com/grugnog/oeis-learn/blob/46b04b7de2c40f64e4fd6c62bf710f270c6ad642/specs/002-improve-discovery-yield/quickstart.md#compare-garbage-collection-from-the-stopped-g95-save)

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

For hardware measurements, reuse the original G95 frozen inputs. This command needs only the model, frozen tensors, training rows, publication and input digests. It runs fixed work in the revision-checked image and can run without restoring a learner.

```bash
./scripts/profile-roofline.py
```

It prints a new `oeis-roofline-*` directory. `observed-shapes.json` records each observed forward linear shape and first device duration. `selected-shapes.json` includes the one-row decoder tail and the highest total logical FLOP shape in each replay class. `calibration.json` compares sustained linear rates and 64 MiB copy payload bandwidth in decimal GB/s. The contended pass overlaps a one-thread CPU copy on separate buffers. `manifest.json` identifies available counter passes and their CSV files. A missing counter provides no hardware utilization estimate. `--no-pmc` keeps enumeration and calibration and skips counter passes. The printed rates describe this workload and device configuration. [ROCm counter enumeration](https://rocm.docs.amd.com/projects/rocprofiler-sdk/en/docs-10.2.0/how-to/using-rocprofv3-avail.html)

### Run the matching and training follow-up

The follow-up is complete. The normal Spec 002 build caches visible evaluations for indexed matching and keeps the original training path. To reproduce the comparison on the stopped G95 workstation, use the completed Trial 1 directory and run the following command from the Spec 002 checkout. [Measured results](workstation-performance-review.md#g95-matching-and-training-follow-up)

```bash
(
  set -e
  trial_dir=$(mktemp -d)
  git worktree add --quiet --detach "$trial_dir/replay" 9735386dae3f0f6d6f4c4db2176c63c6c90a5cb6
  trap 'git worktree remove "$trial_dir/replay" && rmdir "$trial_dir"' EXIT
  "$trial_dir/replay/scripts/trial-focused.py" --followup
)
```

The command verifies and mounts the original frozen inputs read-only, reuses the original A and B images and builds or reuses the trimmed T image. Matching runs four mirrored blocks and training runs six. Each reference block targets 15 seconds, giving a nominal 2½ minutes of timed work plus checks and startup. All three training comparisons use the same inputs and repetition count. Each verification must reproduce the original output digest. The new memory counters separate startup, warmup and retained process memory. Training also reports peak allocated and reserved device bytes.

The input directory defaults to `$HOME/oeis-g95-focused`. If it was moved, pass its directory after `--followup`. The new results and `report.tar.gz` go to `$HOME/oeis-g95-focused-followup`. Repeat the command to resume. [Trial 1 results and decisions](workstation-performance-review.md#g95-focused-trial-results)

### Run Trial 1 on the stopped workstation

The five-fixture comparison is complete. To reproduce or resume the exact historical comparison, run the launcher from the recorded checkout at `8f4e6dbc`. It discovers the original G95 report or evidence export and runs all five workloads serially.

```bash
./scripts/trial-focused.py
```

The default output is `$HOME/oeis-g95-focused`. Discovery checks the handoff locations under `$HOME`, `$OEIS_REPORT_PARENT` and `$OEIS_EVIDENCE_PARENT`, plus `$HOME/Downloads`. It selects the recorded G95 checkpoint and prints the path. For a nonstandard location, set `OEIS_G95_CORE` or pass `--core` with the actual original `oeis-policy-*` report, extracted core, evidence directory, or standalone `core.tar.zst`. Split exports use their manifest and all listed core parts. With only the original report, the launcher reconstructs first solutions from the private archive copy. State, catalog and render node use `OEIS_RUN`, `OEIS_CATALOG` and `OEIS_RENDER_NODE` as usual.

Repeat the same command after an interruption. Keep the output directory on a filesystem with room for a private archive database, visible index, weights and fixed tensors. Return the printed `report.tar.gz`. The large frozen inputs stay in the output directory. The source save is locked during the comparison and mounted read-only. For a targeted rerun choose `--fixtures workers`, `matching`, `archive`, `training` or `decoder`. For an ablation, supply a full committed `--candidate` revision and a fresh output directory. `--device cpu` is a separate smoke comparison. Use HIP for workstation adoption.

Each workload must match the verification receipt before any timed block. After warmup, A runs complete passes for at least 20 seconds by default. The remaining B, B, A blocks use the same count. Compilation, freeze, process startup, warming, checks and evidence export add time. `results.json` gives paired reductions in the primary cost, A-repeat spread, companion metrics and RSS. The per-arm verification receipts include fixed outputs, training upload counts and bytes, and decoder step times and compaction bytes by live-row count. A mismatch or execution error fails that fixture and the command returns nonzero after attempting the others. [Trial design and candidate disposition](workstation-performance-review.md#trial-1-one-session-of-fixed-work-replays)

### Run the entire program-sampling trial

On `002-improve-discovery-yield`, the normal HIP build includes the reusable legal-token mask and the compact archive. Both the `baseline` and `trial` discovery policies use the same sampler on fresh and resumed runs. [Workstation launcher](../../scripts/run-hip.sh) · [Sampler](../../src/oeis_learn/writer.py) · [Completed G95 sampler trial](program-sampling-experiment.md#completed-g95-sampler-trial)

To reproduce the comparison, run this command from the Spec 002 workstation checkout with the G95 learner stopped. It uses the save and catalog selected by `OEIS_RUN` and `OEIS_CATALOG`, with the usual workstation defaults.

```bash
(
  set -e
  replay=$(mktemp -d)
  git worktree add --quiet --detach "$replay" 4025c4863e8f5a2b1fe2860805198213e1c36caf
  trap 'git worktree remove "$replay"' EXIT
  "$replay/scripts/trial-program-sampling.py"
)
```

The command runs the recorded G95 controller at `4025c486`. The default compares reference `360d6c0` with candidate `2293549`. Both use the compact archive, grouped catalog reads and all-thread GC timing. [Recorded controller and options](https://github.com/grugnog/oeis-learn/blob/4025c4863e8f5a2b1fe2860805198213e1c36caf/scripts/trial-program-sampling.py)

The command builds or reuses the two revision-checked images, validates the published weights, and freezes 256 visible prompts and their encoded inputs. It checks two reference replays and one candidate replay separately on CPU and HIP, including legal masks, exact token and program order, RNG states and buffered-page recovery. A mismatch stops the trial with the receipts. It then times five paired HIP replays in alternating order. The ordinary 64-row batches must be faster in at least three pairs with a lower median wall-time ratio to advance. Partial batches and long tails have their own timings.

On a passing fixed replay, four disposable system-only runs follow in reference, candidate, candidate, reference order. Each gets five minutes of warmup and 30 measured minutes, plus recovery and shutdown. Allow roughly four hours for the four runs on G95, plus initial builds. The stopped source is shared-locked throughout. The live copies publish independently.

The printed `oeis-sampler-*.tar.gz` contains the fixed receipts, the decision in `result.json` and the performance archives from the live runs. `windows.json` reports full-window rates, five-minute blocks and a sensitivity check excluding report intervals with a full GC, a publication or a gap of at least ten seconds. The 2% adoption target uses duration-weighted submissions/s, positive gains in both run orders and lower sampling time per token. If the 2% margin disappears in the sensitivity check, the result is inconclusive. [Experiment details](program-sampling-experiment.md)

### Resume the interrupted sampler trial

For an interrupted run, pass `--resume "$report"` to the launcher, with `report` set to the returned archive or its unpacked directory. Use the same stopped save, catalog, GPU and local images. The launcher creates a new output directory, checks the starting publication and builds, verifies the fixed replay receipts and imports consecutive measured windows in their original order. It repeats a missing or unfinished window and runs the remaining arms. The new bundle includes the original nested reports for every reused window.

An exit of 139 during the final stop can leave a complete measurement. The launcher checks the recorded stop phase, five-minute warmup, 30-minute endpoints, progress counters and raw system samples before using it. The failed shutdown stays visible in `windows.json` and `result.json`. A positive adoption decision requires both candidate copies and at least one reference copy to publish and exit cleanly. [G95 shutdown and recovery](program-sampling-experiment.md#first-workstation-sampler-result)

### Compare the catalog change from the same stopped publication

The G95 comparison is complete. The two returned runs and fixed catalog replay are analyzed in the [workstation catalog results](workstation-performance-review.md#g95-workstation-catalog-comparison).

The reference image at `5fb8f3e709dd7ea09300e71005b63b38dce66d5d` has the timing changes. The candidate at `9dbcb481f5b19d4593018409210900fbb3a30e46` adds grouped catalog reads. The CPU replay compares both read widths on identical catalog rows, verifies a digest of every ordered eight-row page including invalid rows, and measures the native read plus Python JSON decoding. Each pair runs once with a fresh reader and again with its prompt cache warm. The two HIP runs then start independently from copies of the same saved model, cursor and pending work. Asynchronous completions can make their later searches diverge.

Leave the main learner stopped. From the existing branch checkout, paste this block. It builds the two images as needed and uses the same collector, warmup, duration, settings and index-copy policy for both. On G95, allow roughly 70–85 minutes for two recoveries, warmups, five-minute measurements and stops, plus image build time.

```bash
(
  set -euo pipefail
  cd "$(git rev-parse --show-toplevel)"
  test "$(git branch --show-current)" = 002-improve-discovery-yield
  git pull --ff-only
  unset OEIS_HIP_IMAGE
  reference=5fb8f3e709dd7ea09300e71005b63b38dce66d5d
  candidate=9dbcb481f5b19d4593018409210900fbb3a30e46
  catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001}")
  out=$(mktemp -d "$HOME/oeis-catalog-compare.XXXXXXXX")
  git worktree add --detach "$out/build-reference" "$reference"
  git worktree add --detach "$out/build-candidate" "$candidate"
  image="oeis-learn:perf-${candidate:0:12}"
  podman build --build-arg "OEIS_CODE_REVISION=$candidate" -t "$image" "$out/build-candidate"
  podman run --rm --network=none --userns=keep-id --entrypoint python3 \
    -v "$out/build-candidate:/checkout:ro" -v "$catalog:/catalog:ro" -w /checkout \
    "$image" -m assessment.replay_catalog --catalog /catalog > "$out/catalog-replay.json"
  for arm in reference candidate; do
    ./scripts/profile-hip.py --mode system --learner-checkout "$out/build-$arm" \
      --warmup-seconds 300 --system-seconds 300 --output-dir "$out/$arm"
  done
  python3 - "$out" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
identities = []
for arm in ("reference", "candidate"):
    report, = (out / arm).glob("oeis-perf-*/before.json")
    saved = json.loads(report.read_text())
    identities.append([saved[k] for k in ("run_id", "catalog_revision", "save_generation", "checkpoint_digest")])
    measures = json.loads((report.parent / "system-summary.json").read_text())
    print(arm, "submissions/s", measures["submissions_per_second"], "updates/s", measures["optimizer_steps_per_second"])
if identities[0] != identities[1]:
    raise SystemExit("The starting publications differ. Keep both reports for diagnosis.")
PY
  git worktree remove "$out/build-reference"
  git worktree remove "$out/build-candidate"
  printf 'Return %s/catalog-replay.json and the .tar.gz from each arm under %s\n' "$out" "$out"
)
```

Each report includes `before.json`, `after.json`, `system-summary.json`, `trainer.log` and `visible-index.json`. The last file records whether a standalone index was copied and reused, rebuilt, or unused. The learner validates the copy against its catalog revision and format. Use `--cold-index` on **both** arms when measuring cold startup. Compare catalog time per released page, submissions/s, optimizer steps/s and the phase breakdown of the input gaps. These five-minute windows measure throughput. The fixed replay supplies the ordered-output check.

## Repeat the stopped worker comparison on the workstation

The stopped G95 workstation comparison is complete. Keep the default of two fast workers with early refill. The commands below allow the same comparison on a future build or another host with the extracted G95 core. T025 stays open for the deferred main-run resume. [Workstation results](followup-review.md#stopped-workstation-result)

From the existing clean checkout, paste this block. At the prompt, give the absolute path to the extracted G95 core directory containing `frozen.json`, `panel.json`, `capture/` and `evidence/`.

```bash
(
  set -euo pipefail
  test "$(git branch --show-current)" = 002-improve-discovery-yield
  git pull --ff-only
  repo=$(git rev-parse --show-toplevel)
  cd "$repo"
  read -er -p "Extracted G95 core directory: " core
  core=$(realpath -e -- "$core")
  test -s "$core/frozen.json" && test -s "$core/evidence/first-solutions.jsonl"
  revision=$(git rev-parse HEAD)
  image="oeis-learn:stopped-${revision:0:12}"
  out=$(mktemp -d "$HOME/oeis-002-fast.XXXXXXXX")
  echo "$revision" > "$out/revision"
  podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$image" .
  for mix in endpoints verified; do
    podman run --rm --init --network=none --userns=keep-id \
      --mount "type=bind,src=$repo,dst=/checkout,readonly" \
      --mount "type=bind,src=$core,dst=/core,readonly" \
      --workdir /checkout --entrypoint python3 "$image" \
      -m assessment.replay_fast /core --workload "$mix" --copies 16 --rounds 4 \
      > "$out/$mix.jsonl"
    jq -se --arg mix "$mix" \
      --slurpfile reference specs/002-improve-discovery-yield/followup-results.json '
      $reference[0].fast_sustained[$mix] as $fixed |
      [range(1; $fixed.rounds + 1) as $r | (2,4) as $w | (false,true) | [$r,$w,.]] as $expected |
      (map([.round,.fast_workers,.refill]) | sort) == $expected and
      all(.[]; .workload == $mix and .jobs == $fixed.jobs_per_arm and
        .jobs_per_update == $fixed.jobs_per_update and .updates == (.jobs / .jobs_per_update | floor) and
        .result_sha256 == $fixed.result_sha256)' \
      "$out/$mix.jsonl"
  done
  echo "Stopped CPU comparison complete. Results are in $out"
)
```

Each `true` confirms that every round contains all four configurations at the recorded update cadence and that the ordered native fits match the reference for that workload. Each row records fits/second and refill delays in milliseconds. The block ends after the two comparisons. If sharing a result for a new comparison, the complete return is `revision`, `endpoints.jsonl` and `verified.jsonl`. [CPU results and settings](followup-review.md)

### Replay the other stopped checks

Run these from the checkout in the compatible installed CPU environment. Set `CORE` to the extracted G95 core, `OEIS_CATALOG` to the pinned approved catalog and `ARCHIVE` to the stopped G95 `archive.sqlite`. All database inputs open read-only. The recipient generator rebuilds the ordered stream in the local output directory from the existing export.

```bash
set -eu
out=$(mktemp -d)
spec=specs/002-improve-discovery-yield
for retry in uniform missed; do
  python -m assessment.replay_edits "$CORE" "$OEIS_CATALOG" "$spec/followup-panel.json" \
    --retry "$retry" > "$out/edits-$retry.jsonl"
  test "$(wc -l < "$out/edits-$retry.jsonl")" -eq 192
done
python -m assessment.replay_recipients "$OEIS_CATALOG" --freeze-from "$CORE" > "$out/hits.jsonl"
python -m assessment.replay_recipients "$OEIS_CATALOG" --stream "$out/hits.jsonl" \
  --opening-archive "$ARCHIVE" --generation 81 > "$out/recipients-g81.json"
python -m assessment.replay_recipients "$OEIS_CATALOG" --stream "$out/hits.jsonl" > "$out/recipients-empty.json"
python -m assessment.replay_recovery "$ARCHIVE" --generation 95 --rounds 8 > "$out/recovery-time.jsonl"
python -m assessment.replay_recovery "$ARCHIVE" --generation 95 --rounds 1 --retained-keys > "$out/recovery-memory.jsonl"
```

For a new bounded capture, `python scripts/replay-fit.py "$CAPTURE/costly.jsonl" --sample 1` replays a recorded fit, visible execution or statefulness check. The capture stores at most four distinct costly shapes and the eight longest coordinator garbage collections of at least one millisecond. Samples can end at a wall deadline or report a native resource limit. The cost replay requires its original native build. Updated external collector SHA-256 is `99b7ebdfeac263b3781bf05cb68af0f6da0314c9b69ae523381ecbfe284f4061`. [Collector](../../assessment/collector.py)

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
| Open an older complete save, publish again, simulate an export failure and interrupt an external probe. | The full save resumes with learning and pending work. Validate the compact file against its source publication, then reproduce fixed CPU scores in a clean directory containing only the model and prompts. The failed export leaves the published generation usable. Completed probe rows survive interruption. |
| Use a seeded production structural edit on a return-only A003462 parent. Exercise two locals, a signed offset and a dead update. | The edited target round-trips, fits on visible terms, changes a returned integer when an update is neutralized after grounding the original binding and passes the independent check on all 100 original positions. The visible-only A019482 witness fails its reserved check. Only verified examples enter training. |
| Use repeated recipient IDs, different bindings, a full queue and ordinary work waiting. | Two reserved slots cannot hold the same recipient. Ordinary checks and alternative bindings still get service. Eight inherited general jobs drain in place. After one finishes, a reserved job can enter alongside seven general jobs. Resume restores pending jobs and reservations. Sampling remains uniform across solved IDs with their original full/short weights. |

The 30-second default leaves headroom over the CPU checks with the pinned build. The signed A254294 satisfiable control took up to 0.741 seconds, the 20-term loop with bounds 3,000–3,019 took about 0.09 seconds, and the recorded A010034 fit took under 0.004 seconds.

| Reviewed convergence commits | CPU evidence |
| --- | --- |
| Phase 7, T026–T039, through `151f9ed1` | The regressions cover partial solver frames, late receipts, supervised stateful witnesses, compact-weight integrity, both stopped collector modes and missing rate counters. [Commit range](https://github.com/grugnog/oeis-learn/compare/4e360b27...151f9ed1) · [CPU suite](https://github.com/grugnog/oeis-learn/actions/runs/47363719931) · [Image smoke](https://github.com/grugnog/oeis-learn/actions/runs/47363719915) |
| Phase 8, T040–T049, through `89e63074` | The regressions cover expiry during final publication, a worker’s empty exception, query commit receipts, interrupted frozen probes, historical model extraction, incomplete capture accounting and unavailable status deltas. [Commit range](https://github.com/grugnog/oeis-learn/compare/151f9ed1...89e63074) · [CPU suite](https://github.com/grugnog/oeis-learn/actions/runs/47371730684) · [Image smoke](https://github.com/grugnog/oeis-learn/actions/runs/47371730557) |

On the T038 fixed workload, all eight optional slots were occupied and each probe examined 16 hits. In Python 3.12 the median time per `accept_hits` call across seven sets of 25,000 calls fell from 11.56 µs to 7.67 µs. The before/after comparison preserved parent updates, visible counts, order and all 16 dispositions. T015 subsequently found that training occupied 160.707 ms of the longest fully joined queue wait. The capture times the whole optimizer update. The reviewed decision retains the tested trainer build. [Saturated-queue change](https://github.com/grugnog/oeis-learn/commit/c79ddb732c3edbfbfb04e4a12e42de2bda855615) · [T015 results](tasks.md#t015-workstation-evidence)

## One workstation handoff

For an initial rollout, leave the pre-Spec 002 trainer running while you prepare. Start the sequence below on `lab` as the account that owns the rootless Podman trainer. It builds the reviewed revision while that trainer continues, checks the installed wheel and HIP access, validates the G58 inputs, and reads the existing publication. It then checks the named container’s state and catalog mounts, sends one `SIGINT`, waits for exit code zero and the released writer lock, and reads the final completed save. The first updated start uses **baseline** on that same state. Allow the save and recovery to finish, including any late solver receipt. The script handles all subsequent starts and stops.

Run this from an existing `oeis-learn` checkout in a persistent terminal such as `tmux`. Have the reviewed 40-character commit and the path to either the G58 `core.tar.zst` or its extracted `assessment/panel-visible.jsonl` ready. The default lab paths are `/home/owen/oeis-state`, `/home/owen/oeis-corpus-001` and container `oeis-discovery`. For a different installation, export `OEIS_RUN`, `OEIS_CATALOG`, `OEIS_CONTAINER` or `OEIS_RENDER_NODE` before starting. If the old container retains its name after exit, set `OEIS_PREVIOUS_CONTAINER` to that name and `OEIS_CONTAINER` to a free name for the updated trainer. If the writer has already stopped cleanly, the sequence reads its latest complete save.

The host uses Bash, Git, rootless Podman with crun, Python 3, jq and the usual GNU tools including flock and tar with zstd. Model validation, replay and scoring use the built image on CPU. Reserve space outside the live state for one complete stopped copy. The report defaults to your home directory. Set `OEIS_REPORT_PARENT` to an existing directory on a larger disk if needed.

<!-- workstation-sequence:start -->
```bash
(
  set -euo pipefail
  if [[ -z ${SPEC002_COMMIT:-} ]]; then read -r -p 'Reviewed 40-character commit: ' SPEC002_COMMIT; fi
  [[ $SPEC002_COMMIT =~ ^[0-9a-f]{40}$ ]]
  export SPEC002_COMMIT
  git fetch origin refs/pull/79/head
  git merge-base --is-ancestor "$SPEC002_COMMIT" FETCH_HEAD
  checkout=$(mktemp -d "$HOME/oeis-spec002-XXXXXXXX")
  git worktree add --detach "$checkout" "$SPEC002_COMMIT"
  "$checkout/assessment/spec002-hip-handoff.sh"
)
```
<!-- workstation-sequence:end -->

The launcher and offline collector come from the reviewed checkout. The handoff records the collector’s SHA-256 with the report. The G58 archive supplies the historical visible panel. The collector records its digest, excludes its IDs from the fresh panel, and runs after the training container exits. [Launcher](../../assessment/spec002-hip-handoff.sh) · [Collector](../../assessment/collector.py)

| Stop point | What to expect and do |
| --- | --- |
| T015, before the switch | The launcher verifies the historical rates below. The old process may publish at shutdown or have just finished an identical hourly save. `before-maintenance.json` identifies the exact recovery point. A different mount, occupied writer lock or failed image check stops the handoff. |
| T015, maintenance pause | The new baseline reports the same run, catalog and opening generation, then publishes a later clean generation with reconciled counts. Check `maintenance-progress.json`, `maintenance-end.json`, `maintenance-model.json` and `publications/` for outstanding work and timeout receipts. Expect A004972 to pass all 100 indices and A003860 to pass every saved short index. The single capture runs for at most 30 seconds or 16 MiB. Review its longest observed interval, the longest interval on a complete handoff and its coordinator overlap. Read sampled, complete and incomplete recipient probes, unexamined members, capacity-skip events, distinct skipped IDs and distinct unarchived 20/20 skips. A measured zero is valid. Keep the capture’s `status.json` with the cases for direct SMT replay. |
| Before either measured window | Type `proceed` only once the build is settled. If the capture identifies a potential speedup requiring a build change, type `hold`, keep the stopped state and return the partial archive. Benchmark that fixed workload with the same legal choices, order, outputs, fairness, malformed inputs and recovery. An accepted revision must pass the CPU gates and publish cleanly before panel freeze. Reuse the original bounded capture. |
| T023–T024, paired windows | Enter the meaningful gain or decline in overall full IDs/hour, tolerated original-route full IDs/hour loss, and tolerated older-target loss increase in nats/token. The launcher records these in `criteria.json` with the stopping rule and equal active durations. Defaults are 25,200 seconds per arm and 120 seconds of tolerance, configurable with `OEIS_WINDOW_SECONDS` and `OEIS_WINDOW_TOLERANCE_SECONDS` before launch. `panel.json` and its receipt identify the exact baseline-start publication. The launcher runs unprofiled baseline, preserves and checks its stopped state, then switches directly to the combined trial on the same image and settings. CPU scoring starts after the trial stops. |
| T025, decision and resume | Read `main-decision.json` for the raw rates and guardrails. Interrupted probes retain each completed fit, audit and witness observation. The launcher retries missing CPU work against the same saved models and keeps the first interrupted report. If the decision is inconclusive, press Enter to resume baseline. Type `match` only if one comparison could change the decision and additional HIP time has been approved. A qualifying main trial supplies one arm. An inconclusive matched result selects baseline. The final start uses the latest complete **main** save. |

**For a decision-and-resume rollout**, send the printed `return.tar.gz` after the selected policy has resumed. It contains the bounded capture and summary, both archived replays, exact publication statuses and model receipts, historical and measured rates, frozen panel and endpoint probe results, decision, and first live status after resume. Keep `pre-trial-state/` and any matched state copies on the workstation. Send an earlier partial archive only when a failed gate or necessary build change blocks progress. If the capture status is missing, the launcher gives the log and capture path and leaves the updated baseline running.

## Continue after a maintenance return

Use the existing clean branch checkout on `lab` in a persistent terminal such as `tmux`, as the account that owns the state and rootless Podman image. This continuation applies to the historical G81 maintenance stop. The current G95 state has already completed both windows. If the old launcher is still waiting for a numeric threshold, press Ctrl-U and then Ctrl-D on the empty line. It exits before either measured window starts. Keep the original `oeis-policy-*` directory that contained your maintenance return.

The command pulls the handoff code. Both training windows use the already tested image from trainer commit `434c18f353e4c10e3c29e391ef45ac40011e0a8f`. The collector uses host Python 3.11 or newer, GNU tar, zstd and jq. Allow space for the full stopped baseline-end state, one temporary standalone copy of the trial-end database and its compressed parts. For an export volume other than the report directory, set `OEIS_EVIDENCE_PARENT` to an existing directory on that volume before starting.

<!-- maintenance-continuation:start -->
```bash
(
  set -euo pipefail
  git switch 002-improve-discovery-yield
  git pull --ff-only origin 002-improve-discovery-yield
  SPEC002_COMMIT=$(git rev-parse HEAD)
  export SPEC002_COMMIT
  read -r -e -p 'Absolute path to the original G81 report directory: ' report
  jq -e '.save_generation == 81 and .checkpoint_digest == "54a4416c063481f08221cc38a22ca1b061ada83964d6b10980343f33167c227d"' \
    "$report/maintenance-end.json" >/dev/null
  ./assessment/spec002-hip-handoff.sh --stop-after-trial --continue-from "$report"
)
```
<!-- maintenance-continuation:end -->

| Stop point | Expected result |
| --- | --- |
| Before baseline | The launcher checks the stopped G81, catalog, mounts, image, replay receipts and existing capture. It records the tools and trainer revisions, freezes the panel against G81 and writes `criteria.json`. Both arms default to **25,200 active seconds** with **120 seconds tolerance**. Each stops on the first live report at or above its opening elapsed time plus the target. |
| Baseline end | A clean publication is preserved in `pre-trial-state/`. Trial starts directly from this save on the same image and settings with all three trial features enabled. Each arm’s ordinary console output is retained. |
| Trial end | After a clean trial publication the learner stays **stopped**. The two endpoint models are scored on the frozen panel on CPU, with a retry of missing probe rows. A separate CPU check scores the same older targets with matched and shuffled sequence prompts. The collection runs outside both windows. The offline review records which policy the measured evidence supports. |

The reference margins for this review are **2 overall full IDs/hour**, **1 original-route full ID/hour** of tolerated loss and **0.10 nats/token** of tolerated older-target loss. These are planning choices. They represent about 14 overall IDs and seven original-route IDs over seven hours, and about 10.5% higher perplexity on older targets. To select different values, set `OEIS_GAIN_MARGIN`, `OEIS_ORIGINAL_LOSS_LIMIT` or `OEIS_RETENTION_LOSS_LIMIT` before launching. This mode uses the same two training windows for every choice and defers the decision.

**Return one evidence set.** In the printed `oeis-evidence-*` directory run `sha256sum -c SHA256SUMS`. Upload `manifest.json`, `SHA256SUMS` and **every listed payload together**, keeping the printed filenames. Read `issues` for any gaps. The following streams split into ordered parts at 450 decimal MB when needed.

| Stream | Contents |
| --- | --- |
| `core.tar.zst` | Raw console logs, first live and stop-trigger reports, statuses, historical and window rates, bounded G81 capture, frozen panel and probe rows, per-ID matched/shuffled results and model receipts. Inside `evidence/` are all published generation summaries, per-ID structure counts for each generation, the tagged first verified program for each ID, the descriptive window comparison, and available validated compact weights for G81 and both endpoints. |
| `archive.sqlite.zst` | One standalone SQLite backup at the exact trial-end publication. It includes the baseline history, tagged discoveries, alternatives, bindings, verified programs and checked indices. The manifest records both the compressed part hashes and the uncompressed database hash. |

Keep the full `pre-trial-state/` and the latest main save on the workstation. An interrupted export can be repeated on CPU from the branch checkout with `python3 -m assessment.export_stopped --report "$REPORT" --state /home/owen/oeis-state --out "$OUTPUT_PARENT"`, using the original report directory and an existing output parent. The exporter checks both stopped publications again and writes a new evidence directory. The completed review accepted T023 and T024 and selected the combined trial. T025 stays open for the deferred resume. [Decision and evidence](workstation-review.md)

## Compare published windows

The historical G58 status deltas are the reference for the same collector calculation.

| Publications | New full IDs (original + recipient) | Active seconds | Submissions | Completed recipient audits | Full/hour | Full/million |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 138 (72 + 66) | 25,589.282 | 42,249,009 | 10,754,985 | 19.41 | 3.27 |
| G51–G58 | 74 (48 + 26) | 25,628.463 | 40,798,173 | 10,535,382 | 10.39 | 1.81 |

The collector can validate a compact snapshot at its stopped source with `--validate-model MODEL --state STATE`. Save the resulting receipt before distributing the model. `--score-compact MODEL PROMPTS` accepts JSONL rows with `entry`, `visible` and `tokens` and needs only those two files in the compatible CPU runtime. For a legacy publication, `--extract-legacy COPIED_BUNDLE OUTPUT_MODEL --state STATE --baseline-status STATUS` checks the copied full bundle against that publication and extracts one compact model.
