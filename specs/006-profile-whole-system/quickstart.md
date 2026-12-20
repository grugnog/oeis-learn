# Validate whole-system profiling

[Plan](plan.md) · [Collection contract](contracts/collection.md) · [Review contract](contracts/review.md)

Run commands from the repository root. Collect once on the workstation.
The offline reader needs only the checkout's reporting scripts and
Python 3.11 or later. The raw traces and cloned learner stay on the
collection machine.

## CPU preparation

Use Linux, Bash and the project's [CPU installation](../004-harden-discovery/quickstart.md#install-on-cpu)
with the native extension, CPU PyTorch, Z3 and pytest. In a prepared checkout
activate the environment and run the current regression checks.

```bash
source .venv/oeis-env.sh
python -m pytest -q -m 'not hip' tests/test_trace_hip.py tests/test_dispatch_counts.py
```

Use the following test modules for the end-to-end rehearsal.
They create disposable format-6 saves, small catalogs, simulated clocks
and recorded or constructed tool outputs. These tests need no ROCm device,
elevated privileges or workstation state.

```bash
python -m pytest -q -m 'not hip' \
  tests/test_profile_collection.py tests/test_profile_accounting.py \
  tests/test_profile_device.py tests/test_profile_review.py
python -m pytest -q -m 'not hip'
cargo test --locked -p oeis-core
```

| Rehearsal | Expected outcome |
| --- | --- |
| Complete a full simulated schedule, interrupt during a trace, resume twice, then corrupt one result | A verified ordinary pass runs once. Attempts are visible. Only invalid work and its affected dependents repeat. |
| Exercise an active writer, a changed catalog or WAL, low space, a failed exit save and a missing tool | Refuse unsafe input, retain earlier evidence, never certify a failed exit and identify the missing capability. Source hashes stay identical on clean runs. |
| Replay fixed inputs, random state and worker order with timing off, summary and diagnostics, then restart | Equal ordered proposals, model updates, qualification and continuation. No duplicate discovery. Report observed timing overhead. |
| Inject slow assignment, service, receipt, training, nested GC and publication | Match the known delays and histogram bounds. Exclusive wall time plus residual reconciles within 1%. |
| Replay overlapping, truncated, uncorrelated and lossy traces and partial counters | Recover 60/10/40 ms busy/concurrent/idle in the complete example. Mark missing evidence unknown. Derive the 200 operations/s ceiling. |
| Export at realistic volume, remove access to local raw data and rebuild offline | Match exact counts, displayed rates, 1.11× serial bound, zero hidden gain and ranking. Reject corrupt or oversized archives. |

For a short real CPU check with a separate stopped test save and its matching
catalog, set `OEIS_RUN` and `OEIS_CATALOG` to those locations in a test shell.
Use a fresh parent directory outside both trees.

```bash
trial="$(mktemp -d)"
python scripts/profile-hip.py --device cpu --mode system --warmup-seconds 5 \
  --system-seconds 30 --output "$trial/profile"
python scripts/profile-hip.py --device cpu --mode system --warmup-seconds 5 \
  --system-seconds 30 --output "$trial/profile"
python scripts/profile-hip.py --review "$trial/profile/review.zip" --output "$trial/report"
```

The first run verifies a new save on the copy. The second reuses the capture.
The reader should show interval-only rates and missing whole-run coverage.

### CPU rehearsal observations

The implementation rehearsal used a small, stopped format-6 fixture
and one worker in each pool. With a fixed order of completions, timing
off, summary timing and detailed timing agreed on the next proposal
release, model, optimizer, RNG and qualification state across restart.
During two separate short runs, other CPU tests shared the machine.
The three successive live-report intervals gave these observations.

| Mode | Submissions/s by interval |
| --- | --- |
| Off | 75.4, 80.2, 81.0 |
| Summary | 83.5, 91.2, 101.9 |

These are checks on the reporting path. Concurrent CPU demand and
different worker completion order prevent an estimate of overhead or
speedup. The separate 30.42-second capture had zero job residuals across
all six stages and a 0.24 ms difference between phase and active clocks.
Its second invocation reused the original attempt. The offline rebuild
reproduced the headline counts and rates. A CPU-only PyTorch gate linked
3,360 forward/backward pairs and correctly reported missing device activity.

A synthetic 3,900-sample archive with up to 139 resource columns occupied
3.69 MiB compressed. Halving its serial 20% cost gave a 1.11× upper bound.
Holding a competing path at the original cost reduced the direct gain
to zero and moved the next opportunity to first place. This exercises
the arithmetic only. The workstation evidence and assessment are separate.

## Passes and recovery

The default `--mode full` uses separate copies for each learner pass.
Keep the workspace stable and avoid competing jobs. The ordinary pass
sets the worker counts for the other passes.

| Control | Default | Evidence |
| --- | ---: | --- |
| `--warmup-seconds` | 300 | Per learner, after recovery and before the measured gate |
| `--system-seconds` | 3900 | Active seconds including ordinary publication and waits |
| `--python-seconds` | 120 | Idle-inclusive 20 Hz wall sampling, handoffs and warm-up shapes |
| `--native-seconds` | 60 | Host perf user CPU samples, subject to permissions |
| `--rocm-seconds` | 10 | Each of the independent ROCm and training gates |
| Default calibration | 300 s budget | Operator and bandwidth trials followed by supported counters |

Use `--mode system` with `--ordinary-timing off` for an uninstrumented
coordinator comparison. The default `summary` adds host timing without
a token trace, tensor hooks or synchronization. Standalone `--mode python`
includes calibration and `--mode rocm` runs both device gates. Optional
HIP `--pmc NAME` repeats selected replays with a 120-second timeout
per trial. CPU mode omits both device gates. Missing tools or denied
attachments limit the corresponding evidence. Avoid changing perf
permissions for a profile.

The output includes a manifest, local summary, immutable attempts,
raw files and the portable review. A shared writer lock protects the
source and an exclusive lock protects the output. Use Ctrl-C once to
stop scheduling and allow a clean learner exit. Keep the original output
and rerun the same command. The collector checks the input inventory,
script and tool identities, dependencies, receipts and raw digests. It
reuses verified attempts and retries damaged or unfinished captures from
the stopped source. Choose a new directory after a changed configuration
or source. Never restart training from a disposable copy.

A successful exit can include limited diagnostics. Check the source
verification flag, pass statuses, limitations and ordinary coverage.
A failed capture or invalid archive exits 1, invalid arguments exit 2 and
an interrupted collection exits 130. If packing fails, preserve the raw
attempts. A compact archive is limited to 30 MiB compressed and 256 MiB
expanded. Review the sharing notice. Software, workload, timing and
hardware fingerprints remain in the compact archive.

## Single HIP profile

Use a clean checkout on the Strix Halo host with the
[normal launcher prerequisites](../../README.md#profiling-a-stopped-run).
Stop the learner and wait for the complete save. Check that the output
location has room for one working copy, subsequent saves, WAL growth
and retained traces. Use the selected installation in a fresh shell.
Start once with a stable destination.

```bash
python3 scripts/profile-hip.py --output "$HOME/oeis-006-profile"
```

Capability checks, all passes and calibration are included. Repeat that
command only to resume interrupted work. Read the final pass statuses,
source recheck and coverage. Look for at least 65 active minutes, an hourly
publication and later training. Record missing observations explicitly.
Inspect the sharing notice and send only the approved compact archive for
review. Keep the raw evidence local.

## Recover an unfinished system measurement

After the command exits, keep the original profile directory, including
`manifest.json`, `summary.json` and `attempts/`. The small failure ZIP alone
has no live reports. For future failures the learner writes tracebacks to
`attempts/system/0001/system/stderr.log` and the controller records its own
failures in `attempts/system/0001/supervisor.log`. Use the attempt number
shown in the console. Both logs stay local.

From a checkout with the recovery command, use Python 3.11 or later and a
new output path. This also reads captures from before recovery was added.
It needs no GPU, container, installed learner or access to the original
training state.

```bash
python3 scripts/profile-hip.py --recover "$HOME/oeis-006-profile" \
  --output "$HOME/oeis-006-recovered"
```

Check the recovered `review.md`, `summary.json` and `system.svg`. Share only
the recovered `review.zip` after inspection. Exit 0 means the offline
report was built. The system pass still shows `failed` or `interrupted`.
Use its interval for diagnosis. There is no verified terminal save,
whole-run ranking or credit toward a resumed capture. A new checkout
revision requires a fresh output directory for any subsequent HIP run.

## Follow-up CPU checks

The non-HIP suite passed 661 tests. Five optional tests passed separately,
four through the Triton CPU interpreter and one through offline gfx1151
compilation. All 78 Rust tests passed. The HIP-only test was excluded.

With one worker per pool, a 30.051 s ordinary interval and 10.058 s
Python diagnostic interval both reconciled all six stages. The signed
ordinary phase residual was −51,052 ns. Detailed page and admission
counters appeared only in the diagnostic interval. All eight work
intervals carried numeric catalog position. The second invocation reused
all four CPU attempts, including the limited native pass. The 83,647-byte
review rebuilt with the isolated standard-library reader. This small
fixture checks accounting and reuse, with no claim about overhead.

A separate CPU training gate recorded four updates and four matching
backward annotations. Regrouping fixtures using that trace and an older
CPU trace yielded 1,120 and 3,360 autograd links respectively. Neither
trace supplied valid GPU idle time. Across 500 randomized synthetic
timelines, the old and new device unions and link totals agreed. A
separate occupancy calculation reproduced the new per-update overlap
and per-gap synchronization intersections.

The original workstation review and earlier recovered interval both
rebuilt. Only the representative review produced a whole-run ranking.
Real host perf attachment, hardware sensors, HIP controls and regrouping
of the workstation's private raw traces remain unverified on this CPU host.

## Regroup existing device traces

Keep the completed profile directory, including its original `review.zip`,
selected receipts, RocPD databases and Kineto activity file. On the machine
holding those files, run this from the updated checkout with a fresh output
directory. No learner, GPU, Podman or installed PyTorch is needed.

```bash
python3 scripts/profile-hip.py --regroup "$HOME/oeis-006-profile" \
  --output "$HOME/oeis-006-regrouped"
```

The reader takes a shared profile lock and rechecks the capture identity,
selected trace attempts and raw file hashes. It rebuilds the device tables
and checks that the fitted gates and activity unions agree. The original
attempts and ordinary evidence stay intact. Review the new `review.md`
before sharing the new `review.zip`. This can take time and memory on a
multi-million-event trace. The compact ZIP alone lacks the necessary events.

Regrouping can recover parent links, fence overlaps, operator groups,
allocator events by device and update overlap. Old Kineto annotations
without batch IDs cannot identify the issuing update. Only a future capture
can measure additional counters or run the new calibration controls. Use
a fresh directory for a capture from a different revision.

## Reading additional diagnostics

- The ordinary rate still uses every active second after settlement.
  The second rate excludes entire reports touching full GC or periodic
  publication. It requires complete interval and full-collection counts.
  Catalog pass and usable offset describe the read position at report end.
  Buffered pages can delay release.
- Python diagnostics split page release, admission and tested-cache costs.
  See `windows.jsonl` for totals and `timeline.jsonl` for per-report flows.
  These clocks nest inside existing work. Avoid adding them to the outer
  phases or extrapolating detailed worker costs to ordinary elapsed time.
- On a limited native pass, look at `passes.native.perf` in the manifest.
  Inspect the local `attempts/native/NNNN/supervisor.log` for raw tool errors.
  A separate `--mode native` run can check host access with a short gate.
  Keep existing host permissions.
- HIP calibration replays the same forward and training projections with
  idle, arithmetic and copy loads in both orders inside the original budget.
  The background CPU thread runs only in calibration. Look for repeatable
  changes relative to both idle trials and the seven timed groups. Missing
  sensor readings and truncated controls cannot demonstrate a limit.

See the [measurement notes](contracts/review.md#follow-up-measurements)
for the exact scope of each observation.

## Review offline

In a checkout with the reader, put the returned archive in the current
directory and choose a new output path.

```bash
python3 scripts/profile-hip.py --review review.zip --output review-006
```

Check `review-006/review.md`, the charts and `summary.json` against the
[review rules](contracts/review.md). Trace the leading estimates back to
their supporting counts, windows and capacity trials. Record every area,
including unresolved and low-value findings, in the subsequent assessment.
Use the retained evidence first if the interpretation changes.


The rebuilt report gives the capture revision and the analysis code
digest. Inspect the SVGs for missing coverage before comparing rates.
Use per-pass clocks only. Blank sensor lanes mean no samples. CPU wait
channels are estimates. Summed RSS can include shared pages repeatedly.
Device interval unions count concurrent work once. Roofline calculations
distinguish ideal operand traffic from counter measurements.

The ranking assumes a phase can expose up to its exclusive ordinary wall
time. It gives independent upper bounds with zero lower bounds. Report
unsupported dependencies separately and never add these gains. To check a
different service floor or competing path offline, load the archive with
`profile_review.read` and pass `overrides` to `profile_review.summarize`.
Use seconds for `cost`, `exposed`, `floor` and `competing`. Keep the original
ranking and record the changed assumptions by finding ID in the assessment.
