# Quickstart — Validate the discovery loop

The CPU checks use a temporary indexed catalog. The HIP run uses the existing workstation cache and a ROCm-enabled PyTorch environment.

## Build and exercise the CPU path

From the repository root, use Python 3.12 in a virtual environment, current stable Rust, and a C/C++ toolchain. The Python build packages the native extension and the compiled guest.

```bash
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install z3-solver==5.4.1.0
export Z3_LIBRARY_PATH_OVERRIDE="$(python -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')"
export LD_LIBRARY_PATH="$Z3_LIBRARY_PATH_OVERRIDE${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
rustup target add wasm32-unknown-unknown
cargo build --locked --release -p oeis-bigint-guest --target wasm32-unknown-unknown --target-dir target/guest
python -m pip install -e '.[test]'
cargo test --locked --workspace
python -m pytest -q -m 'not hip'
```

Check that the distributable wheel contains a usable guest. Use the same CPU dependency source as the editable build. The standalone test uses the installed binding to execute an index plus one at index `2**100`.

```bash
(
  set -eu
  export OEIS_EXPECT_REVISION="${OEIS_CODE_REVISION:-$(git rev-parse HEAD)}"
  wheel_check=$(mktemp -d)
  trap 'rm -rf -- "$wheel_check"' EXIT
  python -m pip wheel --no-deps --wheel-dir "$wheel_check/dist" .
  python -m venv "$wheel_check/venv"
  "$wheel_check/venv/bin/python" -I -m pip install torch --index-url https://download.pytorch.org/whl/cpu
  "$wheel_check/venv/bin/python" -I -m pip install "$wheel_check"/dist/*.whl
  cp tests/test_installed_guest.py "$wheel_check/"
  cd "$wheel_check"
  env -u LD_LIBRARY_PATH ./venv/bin/python -I test_installed_guest.py
)
```

The integration tests use a temporary local catalog and state directory. Any known programs used to exercise a boundary belong only to those tests.

| Scenario | Expected result |
|---|---|
| Start with an empty archive and read entries including negative indices, a gap, and a 12-term entry. | The original pairs reach the learner. A full entry checks 20+80 positions. A short entry checks 6+6. |
| Exercise the ordinary native path with a typed branch, a stateful loop, a shared slot and two programs differing only in the literal pool. | The same grammar accepts generation and edits. Exact visible fitting uses the original indices. Replaying a package uses its own constants. |
| Flip admission by changing only the last reserved value. Hold the model and random choices fixed through both checks. | Parent eligibility, priority and the next edit agree after checking. Only the passing structure enters learning. |
| Compare parents that tie on exact matches, then on mean capped error. Include a candidate that matches a rare term after an earlier miss. | Lower mean error wins the first tie. The incumbent wins a complete tie. A parent covering a position the winner misses remains available. |
| Admit a program that returns its index as the first and only example. | That zero-slot target updates both encoder and writer. The next proposal uses the new version. A separate short example contributes less loss than a full one. |
| Deliberately block a solver and, separately, a checker during native module compilation. Cancel the blocked worker. | Other work completes and a replacement handles subsequent work. The interrupted check records a worker failure. |
| Trigger the hourly save with a fake clock and separately request a clean stop before the first solve. | Both resume at model version zero with the original cursor, pending work, edit parents, best visible counts and empty archive. |
| After one full solve and 50 seconds of work, spend 7 simulated seconds flushing the bundle and 3 committing the archive and pointer. Stop, advance the clock while stopped and resume twice. | Saved and restored progress shows 60 elapsed seconds and 60 full solves per hour. |
| Interrupt before the pointer commit, after it but before its elapsed total is recorded, and after the generation is complete. Also open a corrupt supported bundle and a valid bundle from a newer format. | Each restart sees a complete generation. Confirmed corruption allows a validated fallback. An unsupported format reports an error and preserves all discoveries. Two structures for an ID replay while the ID counts once. |

## Run on the HIP workstation

### Build and start training on lab

From the root of the `oeis-learn` checkout on `lab`, paste this command into Bash as `owen`. It builds the current revision with rootless Podman, then starts or resumes HIP training from the saved state.

```bash
export OEIS_SOLVER_WORKERS="${OEIS_SOLVER_WORKERS:-16}" && \
export OEIS_CHECK_WORKERS="${OEIS_CHECK_WORKERS:-8}" && \
export OEIS_PROPOSAL_BATCH_SIZE="${OEIS_PROPOSAL_BATCH_SIZE:-64}" && \
export OEIS_CATALOG=/home/owen/oeis-corpus-001/ && \
export OEIS_RUN=/home/owen/oeis-state && \
git pull && \
oeis_revision=$(git rev-parse HEAD) && \
mkdir -p -- "$OEIS_RUN" && \
podman build --build-arg "OEIS_CODE_REVISION=$oeis_revision" -t oeis-learn:hip . && \
podman --runtime=crun run --rm --init --name "${OEIS_CONTAINER:-oeis-discovery}" \
  --userns=keep-id --group-add=keep-groups \
  --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
  --mount "type=bind,src=$(realpath -e -- "$OEIS_CATALOG"),dst=/catalog,readonly" \
  --mount "type=bind,src=$(realpath -e -- "$OEIS_RUN"),dst=/state" \
  -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST \
  oeis-learn:hip run --catalog /catalog --state /state --device hip --solver-workers "$OEIS_SOLVER_WORKERS" \
    --check-workers "$OEIS_CHECK_WORKERS" --proposal-batch-size "$OEIS_PROPOSAL_BATCH_SIZE" \
    --training-batch-size "${OEIS_TRAINING_BATCH_SIZE:-16}" --archive-transfer --cross-target-matching
```

The catalog is mounted read-only. `--userns=keep-id` gives the process the host account's access to the catalog and state. With `crun`, `--group-add=keep-groups` preserves the account's supplementary groups for GPU access. Set `OEIS_RENDER_NODE` before launch if the GPU uses a different render node. These settings also apply when `docker` is a wrapper for local rootless Podman. [Podman user namespaces and device groups](https://docs.podman.io/en/latest/markdown/podman-run.1.html)

The lab command defaults to 16 CPU solvers, one fast fitter, eight checkers, 64 model proposals per batch and up to 16 verified examples per optimizer step. To change a setting, press Ctrl-C once and wait for the save and container exit. Set `OEIS_SOLVER_WORKERS`, `OEIS_CHECK_WORKERS`, `OEIS_PROPOSAL_BATCH_SIZE` or `OEIS_TRAINING_BATCH_SIZE` before pasting the block again.

Live progress reports the configured `solver_workers`. Under pressure, `solver_capacity_recoveries` counts fits admitted using spare solver capacity and `solver_capacity_skips` counts fits dropped. The checkpoint comparison reports the interval count and `recoveries_per_1000_submissions` alongside `skips_per_1000_submissions`. For a live window, divide the increase in `solver_capacity_skips` by the increase in `elapsed_seconds` for skips per second. Divide the increase in `solved_full` by the same elapsed time and multiply by 3,600 for new full solves per hour. The printed `new_full_solves_per_hour` averages over the entire saved run, including earlier settings.

For completed model proposal batches, `decoded_tokens` counts one decision per active program, including its final EOS. `decoder_steps` counts one decision per batch step. Divide the increase in tokens by the increase in steps to get the mean number of active programs per step over that window. Divide the increase in tokens by elapsed seconds for model proposal tokens per second across the whole run window. These two counters start at zero on the first upgrade from a checkpoint that predates them.

`proposal_sources` reports `submitted` and `first_full_solves` for model samples (`model`), independent grammar draws (`independent`), usable local edits (`edit`), and donor refits and mutations (`archive_transfer`). A proposal counts once when it enters fast fitting. If several proposals solve the same full entry, the first one admitted receives the credit. `unattributed` includes submissions and solves from older checkpoints whose origin was never recorded. Use differences between reports to compare sources over the same run window.

The first build compiles the locked Rust dependencies, the WASM guest and the native extension. Podman can reuse these layers when Python code or the Git revision changes. The final step packages the current Python files and revision with the compiled extension. In CI, the workstation workflow caches these build layers in GitHub Actions. Pull requests and manual runs also load the pinned ROCm image and exercise the installed wheel. A push to `main` refreshes the shared build cache for subsequent pull requests.

### Review strategy contributions

The lab command enables both searches on the continuing checkpoint. Archive transfer spends about one in eight eligible edit slots on another entry’s verified program. Cross-target matching checks whether a fitted program solves another visible prompt, even if it missed its original target. The first matching run builds `visible-index.sqlite` under the state mount. Subsequent runs reuse it for the same catalog revision. Remove either flag to turn that search off. Strategy tags are always recorded.

Capture a baseline after a completed save. Repeat the second command after roughly 24 active training hours, then compare the two published generations.

```bash
podman exec "${OEIS_CONTAINER:-oeis-discovery}" oeis-learn status --state /state > "$OEIS_RUN/strategy-before.json"
podman exec "${OEIS_CONTAINER:-oeis-discovery}" oeis-learn status --state /state > "$OEIS_RUN/strategy-after.json"
jq -csf scripts/compare-status.jq "$OEIS_RUN/strategy-before.json" "$OEIS_RUN/strategy-after.json"
```

`first_full` gives one finisher per new full ID. `contributed_full` counts distinct IDs a strategy finished, supplied code for, or found by matching. Strategies can share an ID. `earlier_full` shows how often the strategy found a meaningful partial before the winning proposal began. A model sampling a fresh program can have earlier milestones and no parent. Check the raw submission, score and audit counts alongside the yields. A `null` rate has no measured denominator.

Inspect and replay a representative match once one has been saved.

```bash
entry=$(jq -er '.strategy_metrics.example_full_ids.cross_target' "$OEIS_RUN/strategy-after.json") &&
podman exec "${OEIS_CONTAINER:-oeis-discovery}" oeis-learn status --state /state --entry "$entry" &&
podman exec "${OEIS_CONTAINER:-oeis-discovery}" oeis-learn replay --catalog /catalog --state /state --entry "$entry"
```

### Proposal width and timed runs

The default model proposal batch size is 64 on CPU and HIP. In one-hour trials from the same lab checkpoint, widths 8, 16, 32 and 64 produced 5, 9, 17 and 23 new full solves, respectively. Workers receive one eight-entry catalog page at a time, with learning updates between pages. To use another decode width for one invocation, add `--proposal-batch-size N` to `run`.

For a one-hour measurement, add `--run-seconds 3600` to the normal run command. It saves pending work and exits at a coordinator boundary. Starting the command again gives it a new time budget. Without a time limit, training runs continuously.

For a state with a completed checkpoint, capture the output of `oeis-learn status --state DIR` before and after the timed run as `before.json` and `after.json`. From the checkout, calculate the new full solves per elapsed hour and the corresponding proposal and solver rates.

```bash
jq -csf scripts/compare-status.jq before.json after.json
```

On lab, stop the current trainer and wait for its save and container exit. From the checkout, build once and run the first two one-hour windows on the **same training state**.

```bash
git pull --ff-only && \
podman build --build-arg "OEIS_CODE_REVISION=$(git rev-parse HEAD)" -t oeis-learn:hip . && \
OEIS_HIP_IMAGE=$(podman image inspect --format '{{.Id}}' oeis-learn:hip) && export OEIS_HIP_IMAGE && \
scripts/measure-hip-window.sh 64 2 && scripts/measure-hip-window.sh 128 2
```

Each window writes its checkpoint snapshots, progress, one-second GPU samples and `metrics.json` under `$OEIS_RUN/throughput/` (lab default `/home/owen/oeis-state/throughput/`). An older save gets one short baseline invocation before measurement starts. GPU busy and VRAM figures come from the selected render device when readable. `proposal_deferral_fraction` measures time spent processing the ordinary backlog. Compare it alongside `model_proposals_per_second`, `matching.checks_completed_per_second`, and distinct `full_per_hour`.

Keep the same image in this shell. At the selected width, run `scripts/measure-hip-window.sh WIDTH 4` to compare four checkers with two. Use 64 when the width result is inconclusive. A third argument sets the window length in seconds, for example `43200` for a twelve-hour confirmation. To continue indefinitely, use the regular lab command with the selected settings. [Decision criteria and optional HIP trace](plan.md#sustained-hip-throughput)

### Compare training batches of 8 and 16

The lab ran consecutive one-hour windows at 64 proposal rows, 16 solvers and eight checkers. The regular lab launch now uses 16.

| Training batch | Generations | Verified examples/s | Model proposals/s | Examples per released page | New full IDs | Full IDs/hour |
|---|---|---:|---:|---:|---:|---:|
| 8 | 40–41 | 391.7 | 306.9 | 10.15 | 18 | 17.8 |
| 16 | 41–42 | 505.3 | 405.9 | 9.91 | 23 | 22.6 |

### Compare training batches of 16 and 32

The lab ran three consecutive hours at 16 → 32 → 16 with 64 proposal rows, 16 solvers and eight checkers. The last two hours used the same image and catalog. Each optimizer step combines two ordinary training draws at size 16 and four at size 32.

| Training batch | Generations | Verified examples/s | Optimizer steps/s | Model proposals/s | Examples per released page | New full IDs | Full IDs/hour |
|---|---|---:|---:|---:|---:|---:|---:|
| 16 | 41–42 | 505.3 | 31.6 | 405.9 | 9.91 | 23 | 22.6 |
| 32 | 42–43 | 602.2 | 18.8 | 490.9 | 9.76 | 9 | 8.9 |
| 16 | 43–44 | 495.3 | 31.0 | 397.5 | 9.92 | 10 | 9.9 |

Returning to 16 increased optimizer updates by 64% and added one more new full ID than the preceding hour at 32. Five of each hour’s new full IDs came from cross-target checks. Local expression mutations and archive transfers finished 15, two and six new full IDs across the three hours. Those operations matched all 20 original visible terms 2,163, 2,534 and 2,004 times respectively. A perfect visible match still needs to pass the reserved checks, and an ID earns first-solve credit only once.

| Search measure per elapsed time | First 16 | 32 | Return to 16 |
|---|---:|---:|---:|
| Model proposals matching all 20 original visible terms per hour | 5,695 | 6,767 | 5,244 |
| Exact cross-target hit events per second | 5,145 | 6,251 | 5,025 |
| Completed cross-target checks per second | 480 | 492 | 469 |

Cross-target hit events can recur for the same ID. The completed checks include attempts on both previously solved and unsolved IDs.

To see which IDs gained a different verified full program in a later hour, run this from the checkout while training continues. It reads completed saves from the host using Python 3.10 or later.

```bash
git pull --ff-only && python3 scripts/compare-full-solves.py "${OEIS_RUN:-/home/owen/oeis-state}" 41 44
```

Across the three hours the archive gained 42 distinct new full IDs (`new_full`). Of the IDs unsolved at generation 41, 23, 28 and 30 gained a new full structure in the respective hours (`full_ids_unsolved_at_baseline`). At 32, 19 of those 28 were already solved in the first hour. On the return to 16, 20 of the 30 were already solved in one of the two earlier hours (`repeat_ids_from_prior_windows`). The archive deduplicates identical structures, and each hour inherits the earlier training, parents and donors.

Use 32 for the next sustained lab run. It produced 24% more model proposals/s and processed 22% more verified examples/s than the return to 16. These short windows leave the long-run rate of new full IDs uncertain. Run `export OEIS_TRAINING_BATCH_SIZE=32` in the same shell before pasting the regular launch command. Omit the final `44` from the archive comparison to include subsequent saves. [Build and start training on lab](#build-and-start-training-on-lab)

To measure another hour at 16 on the comparison image, run this after the trainer saves and exits. Each timed window writes `metrics.json` under `$OEIS_RUN/throughput/w64-c8-t*/`. Set `OEIS_TRAINING_BATCH_SIZE=32` in this command to measure a later hour at 32.

```bash
(
  set -o pipefail
  OEIS_HIP_IMAGE=29361f1c469794902a2410187b47fec418cb5917d16053b6b08529e9e8e895b4 \
  OEIS_SOLVER_WORKERS=16 OEIS_TRAINING_BATCH_SIZE=16 scripts/measure-hip-window.sh 64 8 |
    jq '{start_generation, end_generation, training_batch_size, new_full, full_per_hour,
         model_proposals_per_second, model_20_matches_per_hour: (3600 * .strategies.model.hits_20 / .seconds),
         cross_target_hits_per_second: (.matching.exact_hits / .seconds),
         cross_target_checks_per_second: .matching.checks_completed_per_second}'
)
```

### Capture a short HIP trace on lab

After a clean save and container exit, paste this command from the feature checkout on lab. It uses the installed image and resumes the same checkpoint.

```bash
git pull --ff-only && scripts/trace-hip.sh
```

The launcher first traces a small GPU operation and checks that the profiler wrote a kernel dispatch to its database. Both the profiler's temporary buffers (`ROCPROF_TMPDIR`) and its final database use writable directories under `$OEIS_RUN/throughput/trace-*`. The trainer opens the checkpoint after this check passes.

On lab the search workers took about 325 seconds to start. The default capture covers seconds 480–488 of the training invocation, which has a 600-second budget including startup and saves at a coordinator boundary. If recovery takes longer, pass a later start time, for example `scripts/trace-hip.sh 720`. Check that `model_version` advances around the window. After the save, the launcher prints the path and dispatch count for each database containing GPU kernels under `training/`. Use that database to inspect the gaps between kernels and the surrounding HIP calls and copies. [ROCm 10.2 profiler options](https://rocm.docs.amd.com/projects/rocprofiler-sdk/en/docs-10.2.0/quick-reference/rocprofv3-cli-options.html)

### Run the overnight independent-draw comparison on lab

The lab completed this comparison and selected full rate. The command here reproduces that earlier measurement. Current strategy comparisons use the continuing trainer’s regular saves. [Completed comparison](independent-draw-plan.md) · [Strategy contributions](#review-strategy-contributions)

To reproduce the measurement, stop the current trainer and wait for its checkpoint and container exit. Use Ctrl-C for an attached trainer. For the background trainer on lab, send `podman kill --signal INT "${OEIS_CONTAINER:-oeis-discovery}"`. From the feature checkout, paste this block into Bash.

```bash
export OEIS_CATALOG="${OEIS_CATALOG:-/home/owen/oeis-corpus-001/}"
export OEIS_RUN="${OEIS_RUN:-/home/owen/oeis-state}"
nohup bash -ec '
  git pull --ff-only
  revision=$(git rev-parse HEAD)
  podman build --build-arg "OEIS_CODE_REVISION=$revision" -t oeis-learn:hip .
  exec bash scripts/compare-draw-rates.sh
' </dev/null >>"${OEIS_RUN%/}-draw-rate-overnight.log" 2>&1 &
echo "Overnight launcher PID $!"
```

The launcher pins that image and catalog, uses 64-wide model batches and eight solvers, and makes private copies of each completed checkpoint. It tries full then half rate from checkpoint A, advances the original state for one hour at full rate to create checkpoint B, then tries half then full from B. This takes about five hours plus setup and saves. An optional positive argument to `compare-draw-rates.sh` sets the seconds per interval for a shorter rehearsal. The host needs Bash, Podman with crun, jq, flock and GNU cp. Send `kill -TERM PID` to the printed launcher PID to cancel and let the active trainer checkpoint.

On the default lab paths, follow `/home/owen/oeis-state-draw-rate-overnight.log` for build and launch output. Open `/home/owen/oeis-state-draw-rate-trials/latest/` for the results.

| File | Contents |
| --- | --- |
| `results.jsonl` | One row per trial with its pair, rate, image, catalog and settings. Completed rows include new full and short solves, submissions and first full solves by source, solver skips per 1,000 submissions, updates per 1,000 model proposals and newly verified alternative structures. |
| `A/1.0/`, `A/0.5/`, `B/0.5/`, `B/1.0/` | Each attempted trial's state copy, before/after status, progress and stderr. The full-rate production interval has its own logs in `bridge/`. |
| `selection.json` | Selected independent-draw rate and reason, with pooled rates when both pairs completed. |
| `training.jsonl`, `training.stderr.log` | Live progress and diagnostics from continuous training on the original state after handoff. |

A completed trial with zero new full solves counts. A failed, shortened or mismatched interval is ineligible. The control must submit one independent draw per model proposal. At half rate, the launcher checks the count against the expected binomial variation (five standard deviations). Half rate must win both pairs on full solves per hour and improve the pooled rate by at least 10%. Otherwise training resumes at full rate. [Trial design](independent-draw-plan.md)

### Other HIP installations

Set `OEIS_CATALOG` to the existing directory containing `snapshot.json` and `inventory.sqlite`. The legacy default was `data/oeis-corpus-001`. Retain its cached original b-files for incomplete projections and entries without a published terms digest. Set `OEIS_RUN` to a writable directory on local disk. Use a ROCm PyTorch build that can already access the GPU. The workstation Dockerfile uses AMD’s Python 3.12 release image for ROCm 10.2.0 and PyTorch 2.15.0, pinned by digest.

A wheel built in a Git checkout records the build revision. For a source archive or container build, pass the revision of the source you are building. For example, from the checkout:

```bash
docker build --build-arg OEIS_CODE_REVISION="$(git rev-parse HEAD)" -t oeis-learn:hip .
```

An operator can override the revision with `OEIS_CODE_REVISION` and record the deployed image’s manifest digest with `OEIS_IMAGE_DIGEST`. Pass these variables through with `docker run -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST` when using runtime overrides. A deployment without known metadata can leave the variables unset. Compatible resumes preserve the history of known revisions and image digests.

With the CLI installed on the workstation, start or resume the run with this command.

```bash
oeis-learn run --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --device hip
```

To use the image built above, choose the GPU's render node with `OEIS_RENDER_NODE` (the default is `/dev/dri/renderD128`). With a rootful Docker Engine and no user namespace remapping, the numeric `--user` below gives saved files the host user's ownership. The workstation needs the AMD kernel driver and Docker access to both device nodes. [ROCm container device access](https://rocm.docs.amd.com/projects/install-on-linux/en/latest/how-to/docker.html)

```bash
export OEIS_CONTAINER="${OEIS_CONTAINER:-oeis-discovery}"
mkdir -p "$OEIS_RUN"
render_node="${OEIS_RENDER_NODE:-/dev/dri/renderD128}"
docker run --rm --init --name "$OEIS_CONTAINER" \
  --user "$(id -u):$(id -g)" \
  --device /dev/kfd --device "$render_node" \
  --group-add "$(stat -c %g /dev/kfd)" --group-add "$(stat -c %g "$render_node")" \
  --mount "type=bind,src=$(realpath "$OEIS_CATALOG"),dst=/catalog,readonly" \
  --mount "type=bind,src=$(realpath "$OEIS_RUN"),dst=/state" \
  -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST \
  oeis-learn:hip run --catalog /catalog --state /state --device hip
```

The image entry point supplies `oeis-learn`. The host state directory persists when the container exits. Repeat the same invocation to resume.

### Record the workstation run

Watch the ordinary progress output. The first verified program makes a learning update possible even with a single example. Subsequent proposals report the newer model version. Record `first_verified_entry`, its `first_verified_model_version`, and the first newer version recorded in `later_proposal_model_version`. The live `proposal_model_version` identifies the most recent proposal batch. After a clean stop, copy `save_generation`, `visible_terms_matched`, `reserved_terms_verified`, `sequences_solved`, `solved_full`, `solved_short`, `elapsed_seconds` and `new_full_solves_per_hour` from status. Replay `first_verified_entry` on CPU and record the exit status and per-structure checks for T038. Stop cleanly with Ctrl-C. Run the same command to resume.

### If the container reports `catalog snapshot: Permission denied`

The reader opens `/catalog/snapshot.json` before opening the run state. On the workstation, check the actual source directory and try reading a byte as the launching user.

```bash
realpath -- "$OEIS_CATALOG"
id
namei -l -- "$OEIS_CATALOG/snapshot.json"
head -c 1 -- "$OEIS_CATALOG/snapshot.json" >/dev/null && echo host-readable
```

To test the same mount, UID and supplementary groups inside the image, replace the final `oeis-learn:hip run ...` line of your container command with this line.

```bash
  --entrypoint sh oeis-learn:hip -ec 'id; cat /proc/self/uid_map; ls -ldn /catalog /catalog/snapshot.json; head -c 1 /catalog/snapshot.json >/dev/null; echo container-readable'
```

- Directory lookup needs search (`x`) permission. If you own the catalog directory and its owner mode lacks `x`, use `chmod u+x -- "$OEIS_CATALOG"`. The snapshot file needs read permission. For a group-owned cache on a rootful engine without remapping, pass the numeric group granting access with `--group-add` if it is missing from the container's `id` output. [Linux pathname lookup](https://man7.org/linux/man-pages/man7/path_resolution.7.html)
- On Podman, `podman info` shows `host.security.rootless` and the OCI runtime. If the host owns the readable catalog but the probe shows its owner as UID 0 and the process has a nonzero UID in that namespace, use the rootless Podman command above.
- On Docker Engine, check `docker info --format '{{json .SecurityOptions}}'`. If it reports `name=rootless` and the daemon runs as the account that owns the catalog and state, use `--user 0:0` to run as that host account. A rootful daemon with `userns-remap` has a different mapping. [Docker UID/GID mapping](https://docs.docker.com/engine/security/rootless/uid-gid-mapping/)
- On an enforcing SELinux host using Docker's SELinux integration, check for a denial involving this path with `sudo ausearch -m AVC,USER_AVC -ts recent -i`. If the bind label is the cause, replace the two `--mount` lines with the two lines below. Docker relabels the host directories. The catalog label allows sharing across containers and the mount stays read-only. The state label is private to this container. Use `:rw,z` for state if other containers must access it concurrently. Apply these labels only to the intended catalog and state directories. [Docker bind labels](https://docs.docker.com/engine/storage/bind-mounts/#configure-the-selinux-label)

```bash
  -v "$(realpath "$OEIS_CATALOG"):/catalog:ro,z" \
  -v "$(realpath "$OEIS_RUN"):/state:rw,Z" \
```

Once the probe prints `container-readable`, restore the original `oeis-learn:hip run ...` line and retry with the same mount and identity settings.

### Diagnose a busy solver

Track the same solver PID and cursor across progress lines. To see whether the process is consuming CPU, compare its user and system CPU ticks in two samples of `/proc/PID/stat` inside the container (fields 14 and 15). On the first HIP run, one worker spent hours on a single unsatisfiable integer equation while other workers kept making discoveries.

A completed checkpoint contains the pending candidate, its original search cursor and its selected visible terms. From a second shell on `lab`, set `cursor` to the job you want to inspect. This command loads the latest checkpoint into CPU memory. A copy of the save can also be inspected on a separate machine using the same package.

```bash
cursor=2504184
podman exec -i "${OEIS_CONTAINER:-oeis-discovery}" python3 - "$cursor" <<'PY'
import json
import sys
from pathlib import Path

import torch
from oeis_learn.state import PayloadReader, header, saved_status

cursor = int(sys.argv[1])
root = Path("/state")
generation = saved_status(root)["save_generation"]
if not generation:
    raise SystemExit("No completed checkpoint yet.")
with (root / f"generation-{generation:08d}.pt").open("rb") as stream:
    header(stream)
    bundle = torch.load(PayloadReader(stream), map_location="cpu", weights_only=True)
for stage, job in bundle["pending_search"]["jobs"]:
    if stage == "solver" and job["cursor"] == cursor:
        prompt = job["prompt"]
        print(json.dumps(dict(generation=generation, stage=stage, cursor=cursor,
                              entry=prompt["entry"], structure=job["structure"],
                              terms=[prompt["terms"][i] for i in job["subset"]])))
        break
else:
    raise SystemExit(f"Cursor {cursor} was absent from checkpoint {generation}.")
PY
```

A job that started after the checkpoint can appear in the next save. For example, the captured `A219114` fit at index 3 required `3*p0 + p1 + 2*p1² = 2`. The possible left-hand remainders modulo 3 are 0 and 1, so the fitter can prove inconsistency before calling Z3. The [fitting regression](../../crates/oeis-core/tests/fitting.rs) also checks a valid assignment for the same structure.

To run a corrected image, stop the old run with Ctrl-C and let it finish saving and exit. Update the checkout, then repeat the build-and-start command with the same catalog and state paths. The new workers retry the saved pending jobs.

### Replace an interrupted worker

Choose the worker PID for the affected cursor from the current run's `active_workers`. In another shell, set `worker_pid` to that number. For a directly installed run, issue the signal on the workstation.

```bash
kill -KILL "$worker_pid"
```

For a container run, set `OEIS_CONTAINER` in the second shell to the name used at launch (the default above is `oeis-discovery`). Use Docker to inspect that container and signal the worker inside its PID namespace.

```bash
docker inspect --format '{{.Name}} {{.State.Status}}' "$OEIS_CONTAINER"
docker exec "$OEIS_CONTAINER" sh -c 'kill -KILL "$1"' sh "$worker_pid"
```

The supervisor stays active. If the worker reported starting the interrupted fit, the next progress report records its stage and cursor in `last_worker_failure`. Completed fits keep their results. Assigned fits still awaiting a start notification return to the queue with their original cursors. During migration of an older save, recovery reports its stage, entry and worker PID on stderr. Ctrl-C during a blocked migration, or killing that recovery worker, closes the run and preserves the archive. Restart the same command to retry the migration.

On CPU, inspect the latest save and replay an ID printed by the run. Set `OEIS_ID` to that ID.

```bash
oeis-learn status --state "$OEIS_RUN"
oeis-learn replay --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --entry "$OEIS_ID"
```

A successful replay identifies the structures and positions verified. The saved counts identify the same entries before and after resuming. [CLI contract](contracts/cli.md)
