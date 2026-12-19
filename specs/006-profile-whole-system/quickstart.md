# Validate whole-system profiling

[Plan](plan.md) · [Collection contract](contracts/collection.md) · [Review contract](contracts/review.md)

This is the validation guide for the proposed implementation. The new tests,
resume behavior, defaults and offline reader will become available during
implementation. Run commands from the repository root.

## CPU preparation

Use Linux, Bash and the project's [CPU installation](../004-harden-discovery/quickstart.md#install-on-cpu)
with the native extension, CPU PyTorch, Z3 and pytest. In a prepared checkout
activate the environment and run the current regression checks.

```bash
source .venv/oeis-env.sh
python -m pytest -q -m 'not hip' tests/test_trace_hip.py tests/test_dispatch_counts.py
```

Use the following planned test modules for the end-to-end rehearsal.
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
