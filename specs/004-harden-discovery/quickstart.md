# Spec 004 quickstart

[Run and monitor](../../README.md#getting-started) · [Release evidence](results.md) · [Workstation measurements](workstation-results.md)

Use the same installed learner for CPU and HIP. Archive format 6 is the only
supported format. Earlier databases and one-time operations are covered in
[Historical revisions](#historical-revisions).

## Resume the selected installation

To resume with the original verified image if it is still available locally,
run these commands from any directory.

```bash
~/oeis-state/operations/scripts/run-hip.sh --detach
~/oeis-state/operations/scripts/run-hip.sh --monitor
```

The first command starts continuous training. Run only the second to attach to
a running container. Ctrl+C exits the monitor. To stop training, allow time
for the final save with `podman stop --time -1 oeis-discovery`.

The installed launcher reads `~/oeis-state/launch.json`. Keep the pinned
untagged image, catalog and [state tree](../../README.md#workstation-state-layout).
The selected engine is `54dec8c4`. A Git pull leaves the selected image in
place. The `:hip` tag is a different image. The completed installation was
last verified at G3 with G2 as its predecessor. No repeat conversion,
selection or deletion is needed.

### Build and run the checkout

Use this when updating the code or when Podman reports that the pinned
image is unknown. Stop any active writer first. From the updated repository
root, use the checkout's launcher.

```bash
bash scripts/run-hip.sh --rebuild --detach
bash scripts/run-hip.sh --monitor
```

For foreground training use `bash scripts/run-hip.sh --rebuild` alone.
The launcher keeps the managed catalog, state and writable history. It
builds `oeis-learn:hip` with Podman's cache, verifies the Git revision
label and runs by image ID. The old image need not be present. The checkout
build takes precedence over `OEIS_HIP_IMAGE`. A failed build or wrong
revision stops the launch.

The run writes normal saves to the same database. The command leaves
`launch.json` and the installed scripts unchanged. Repeat `--rebuild` for
subsequent checkout launches. A plain start still requests the saved image.

## Install on CPU

Use Bash on Linux with Python 3.12, a C/C++ toolchain and rustup. Start
at the repository root. In the prepared cloud checkout, use
`source .venv/oeis-env.sh`. For a fresh installation run

```bash
python3.12 -m venv .venv
source .venv/bin/activate
rustup toolchain install 1.100.1 --target wasm32-unknown-unknown
export RUSTUP_TOOLCHAIN=1.100.1
python -m pip install z3-solver==5.4.1.0
export Z3_LIBRARY_PATH_OVERRIDE="$(python -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')"
export LD_LIBRARY_PATH="$Z3_LIBRARY_PATH_OVERRIDE${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export OMP_NUM_THREADS=1
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e '.[test]'
```

## Start a separate run

Use a pinned catalog or [build one](../../README.md#building-a-catalog).
Use separate writable directories when testing independent runs.

```bash
export OEIS_CATALOG="$HOME/data/oeis-corpus-001"
export OEIS_RUN="$HOME/oeis-trial"
oeis-learn run --device cpu --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" \
  --archive-transfer --cross-target-matching --log-progress --run-seconds 60
```

Repeat the command to continue. Remove the time limit for continuous
training. On a HIP workstation the same catalog and state variables can
be used with `scripts/run-hip.sh --detach` and `scripts/run-hip.sh --monitor`.
For a fresh state the launcher builds and checks the checkout image.
A state with `launch.json` selects its pinned image and catalog by default. Do not run
two writers against one state. Ctrl+C or SIGTERM requests a clean save.
Startup and the final save can extend the wall time of a bounded run.

### Automatic worker counts

The default starts two fast fitters and a CPU-capacity-based split of
solver and checking workers. The supervisor uses five-second windows
for up to 90 seconds of startup. It can add workers to pressured pools
within its CPU and memory budget. It freezes the split until restart.
Check `worker_scaling` and the monitor's queue and occupancy display.

One explicit count selects fixed sizing. For a fixed HIP split of 2/16/12,
use `OEIS_AUTO_WORKERS=0 scripts/run-hip.sh --detach`. Override individual
counts with `OEIS_FAST_WORKERS`, `OEIS_SOLVER_WORKERS` and `OEIS_CHECK_WORKERS`.
The installed CLI accepts `--fast-workers 2 --solver-workers 16 --check-workers 12`.
Do not combine explicit counts with `--auto-workers`.

## Inspect and replay

The CLI reads completed publications while training continues. For the HIP
container prefix installed commands with `podman exec oeis-discovery` and use
`/state` and `/catalog`. New checkout tools such as `benchmark` and `score-model`
require this checkout's package. Use a local installation against a consistent
copy if the selected image predates those commands.

```bash
oeis-learn status --state "$OEIS_RUN"
oeis-learn list sequences --state "$OEIS_RUN" --format ids --limit 10
oeis-learn list programs --state "$OEIS_RUN" --limit 10
```

Choose an ID present in the listing. This example uses A000004 from the
verified installation. For any comparison across commands, use the same
completed generation.

```bash
oeis-learn status --state "$OEIS_RUN" --entry A000004
oeis-learn replay --state "$OEIS_RUN" --catalog "$OEIS_CATALOG" --entry A000004
oeis-learn score-model --state "$OEIS_RUN" --generation 1
```

Replay checks archived evidence independently. The model command verifies
the publication and tensor digest, then scores a fixed A001477 probe. The
score checks that the preserved model loads and runs. A single probe
cannot measure generalization. To score a model from the preserved collection,
replace `--generation 1` with `--checkpoint` followed by the full
`checkpoint_digest` from `models.json`. See the [inventory](workstation-results.md#older-models)
for the original G1–G80 gap.

[Export simplifier failures](../../README.md#track-and-replay-simplifier-failures)
from a completed interval. Use a fresh ZIP path. Keep the guest, bindings,
execution limits and first differences together. A worker interruption can
produce a diagnostic without a deterministic disagreement to replay.

## Recovery and troubleshooting

* A format error identifies the compatible Git revision. Leave the database
  intact. Never edit `user_version` to make an old file open.
* The active recovery point includes the full checkpoint, archive and model
  state. The reader checks snapshot membership and contents. If the snapshot
  is unavailable, it verifies the archive directly. If the head is unusable,
  it can recover a complete predecessor. Investigate any rejected generation
  before deleting recovery evidence. Compact scoring files cannot resume training.
* On a history error, check that `history/lineage.sqlite` was copied with the
  archive. The original cold evidence is independent of live writable history.

For the **reviewed G84 predecessor only**, the following command verifies
the [T232 manifest](workstation-results.md#stopped-maintenance-review) and each compressed block before publishing the archive
and its lineage into a new directory. Allow space for the expanded files.
Use a copy of the selected state and a destination that does not exist.

```bash
oeis-learn restore-evidence --state "$HOME/oeis-state" \
  --destination "$HOME/g84-evidence" \
  --manifest-sha256 c3ad89148bc7613947a53586dab8353b42c8b1766d0c80addac1ff59a0bef6e7
```

Use this directory for offline listing, replay or failure export. The
[cleanup record](workstation-results.md#hip-cleanup-return) explains why it
cannot restore a full earlier training installation. For another archive
take its digest from its own trusted build receipt.

## Performance checks

Compare two completed saves under unchanged settings. Replace the example
generation numbers with saves from your run.

```bash
oeis-learn benchmark --state "$OEIS_RUN" --start 1 --end 2
```

Use proposals, decoded tokens and optimizer steps per active second. Check
worker failures, deferral time, elapsed time and save stalls. First discoveries
vary with the workload. The command rejects mixed settings or reset counters
and reports null for a rate with a zero denominator.

For an instrumented CPU run set `OEIS_PHASE_TIMING=1` and
`OEIS_HANDOFF_METRICS=1` before `oeis-learn run`. Inspect the JSONL fields
`coordinator_timing` and `worker_handoffs`. Use ordinary runs for throughput.

For the [complete profile](profiling.md), stop training and run the following
from the checkout on the workstation. Use `--mode system`, `--mode python` or
`--mode rocm` to repeat a single pass in a fresh directory. Use `--device cpu`
in the installed environment for ordinary and Python measurements on Linux.

```bash
python3 scripts/profile-hip.py --output "$HOME/oeis-profile-$(date -u +%Y%m%d-%H%M%S)"
```

The lower-level interface used by the [workstation workflow](../../.github/workflows/workstation.yml)
runs **directly on a writable trial state** in the ROCm image. It bypasses
the host copy step. Mount the entire `scripts/` directory read-only at
`/tools` and the catalog read-only at `/catalog`. Mount an existing disposable
checkpoint and a writable output parent separately. Pass learner options
after `--`. This form starts the gate after the first live report by default.

```bash
python3 /tools/profile-hip.py --output /traces/window --seconds 10 -- \
  --device hip --catalog /catalog --state /trial --archive-transfer --cross-target-matching
```

The profiler checks `window.json`, the trace and the new publication. CI
exercises the signal and save sequence on CPU in the ROCm image.

## Release checks

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip'
bash -n scripts/run-hip.sh
oeis-learn --help
```

The [CPU workflow](../../.github/workflows/cpu.yml) also builds a wheel and
tests it outside the source tree. The workstation workflow checks the pinned
image, marker interval and replacement of an interrupted worker.

## Historical revisions

Use the [archived quickstart](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md)
only to investigate earlier work. The commands that wrote, switched or
deleted state have already run. The last complete tree before retirement
is `535462c4`. To inspect old software use a separate checkout and a copy
of the matching state.

| Operation | Git revision |
| --- | --- |
| Formats 1–5, requalification, clean-state conversion and the original research tools | `535462c4` or the archive's writing revision |
| G84 all-rules validation | Launcher `e71aa051`, engine `3382cf1a1c0f` |
| Combined rehearsal | `de88eabf0cd0` |
| Stopped build, selected engine and trusted manifest | `54dec8c4` |
| Approved switch | `3d531ab3` |
| Verification and cleanup inventory | `3cd88183` |
| Approved cleanup | `9827806d` |

See [release evidence](results.md#current-coverage) for measured results
and [third-party notices](../../THIRD_PARTY_NOTICES.md) for upstream sources
and licenses.
