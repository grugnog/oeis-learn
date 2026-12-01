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
export OEIS_SOLVER_WORKERS="${OEIS_SOLVER_WORKERS:-8}" && \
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
  oeis-learn:hip run --catalog /catalog --state /state --device hip --solver-workers "$OEIS_SOLVER_WORKERS"
```

The catalog is mounted read-only. `--userns=keep-id` gives the process the host account's access to the catalog and state. With `crun`, `--group-add=keep-groups` preserves the account's supplementary groups for GPU access. Set `OEIS_RENDER_NODE` before launch if the GPU uses a different render node. These settings also apply when `docker` is a wrapper for local rootless Podman. [Podman user namespaces and device groups](https://docs.podman.io/en/latest/markdown/podman-run.1.html)

The lab command defaults to eight CPU solvers, alongside one fast fitter and two checkers. To try four, press Ctrl-C once, wait for the save and container exit, then run `export OEIS_SOLVER_WORKERS=4` and paste the same block. The new pool picks up the saved cursors. Set the variable to `8` to return to the lab default.

Live progress reports the configured `solver_workers`. To compare two settings, take two progress lines within each run window. Divide the increase in `solver_capacity_skips` by the increase in `elapsed_seconds` for skipped fits per second. Divide the increase in `solved_full` by the same elapsed time and multiply by 3,600 for new full solves per hour. The printed `new_full_solves_per_hour` averages over the entire saved run, including earlier settings.

For completed model proposal batches, `decoded_tokens` counts one decision per active program, including its final EOS. `decoder_steps` counts one decision per batch step. Divide the increase in tokens by the increase in steps to get the mean number of active programs per step over that window. Divide the increase in tokens by elapsed seconds for model proposal tokens per second across the whole run window. These two counters start at zero on the first upgrade from a checkpoint that predates them.

`proposal_sources` reports `submitted` and `first_full_solves` for model samples (`model`), independent grammar draws (`independent`), and usable parent edits (`edit`). A proposal counts once when it enters fast fitting. If several proposals solve the same full entry, the first one admitted receives the credit. `unattributed` includes submissions and solves from older checkpoints whose origin was never recorded. Use differences between reports to compare sources over the same run window.

The first build compiles the locked Rust dependencies, the WASM guest and the native extension. Podman can reuse these layers when Python code or the Git revision changes. The final step packages the current Python files and revision with the compiled extension. In CI, the workstation workflow caches these build layers in GitHub Actions. Pull requests and manual runs also load the pinned ROCm image and exercise the installed wheel. A push to `main` refreshes the shared build cache for subsequent pull requests.

### Compare proposal batch sizes on lab

Stop the current trainer with Ctrl-C and wait for its save and container exit. For an overnight comparison, paste this block into Bash from the feature checkout. It builds once, runs four one-hour trials on the idle GPU, then resumes continuous training on the **original state directory** at the selected width.

```bash
export OEIS_CATALOG="${OEIS_CATALOG:-/home/owen/oeis-corpus-001/}"
export OEIS_RUN="${OEIS_RUN:-/home/owen/oeis-state}"
nohup bash -ec '
  git pull --ff-only
  revision=$(git rev-parse HEAD)
  podman build --build-arg "OEIS_CODE_REVISION=$revision" -t oeis-learn:hip .
  exec bash scripts/compare-batches.sh --resume-training 3600 8 16 32 64
' </dev/null >>"${OEIS_RUN%/}-overnight.log" 2>&1 &
echo "Overnight launcher PID $!"
```

On the default lab paths, the build and launch log is `/home/owen/oeis-state-overnight.log`. The comparison writes to `/home/owen/oeis-state-trials/latest/`. With a custom state path, the reports directory is `-trials` appended to the resolved state path. Each invocation retains its own directory when `latest` moves.

| File under `latest/` | Contents |
| --- | --- |
| `results.jsonl` | One row as each width finishes, including failed trials. The `trial` field locates its progress, saved statuses and stderr. |
| `selection.json` | The width chosen for continuous training, the reason, and the observed rate when a trial won. |
| `training.jsonl` and `training.stderr.log` | Live JSON progress and diagnostics from the resumed main trainer. |

The winner has the highest `full_per_hour` among completed trials that decoded new proposals and added a full solve. On an exact tie, the saved width takes precedence, then the smaller width. A failed or shortened trial stays in the results and the sweep continues. When no trial qualifies, training resumes at the checkpoint's width, or eight for checkpoints that predate the setting. The resumed container uses `OEIS_CONTAINER` (default `oeis-discovery`) and runs until stopped. Send `kill -TERM PID` to the printed launcher PID to stop during the sweep or after handoff and allow the active trainer to save.

For a ten-minute comparison that exits after the last trial, use the same checkout and run this block.

```bash
git pull --ff-only && \
oeis_revision=$(git rev-parse HEAD) && \
podman build --build-arg "OEIS_CODE_REVISION=$oeis_revision" -t oeis-learn:hip . && \
bash scripts/compare-batches.sh 600 8 16 32 64
```

The first argument is the number of seconds per invocation. The remaining arguments are proposal widths. The command uses the same local image ID, eight solver workers, the shared read-only catalog and separate writable copies of one completed checkpoint. It defaults to `/home/owen/oeis-corpus-001` and `/home/owen/oeis-state` and honors `OEIS_CATALOG`, `OEIS_RUN`, `OEIS_RENDER_NODE` and `OEIS_SOLVER_WORKERS`. The host needs Bash, `jq`, `flock` and GNU `cp`. The copies sit beside the baseline and use copy-on-write when the filesystem supports reflinks.

Compare `tokens_per_second`, `mean_active_rows`, and `skips_per_second` in the short trials. The comparison-only command exits with a failure status if any trial failed. This command compares widths 8 and 32 for one hour each using the same image and baseline.

```bash
bash scripts/compare-batches.sh 3600 8 32
```

Use `full_per_hour` to compare new distinct full solves over each trial's recorded elapsed time, including startup and checkpoint I/O. `updates_per_1000_model_proposals` checks the training cadence. A ratio with a zero denominator is `null`. If the solve rates are close, repeat the pair in reverse order from a second completed checkpoint. You can recalculate a row from two saved status files.

```bash
jq -csf scripts/compare-status.jq before.json after.json
```

For a single timed run, add `--proposal-batch-size 32 --run-seconds 3600` to the ordinary `run` command with the desired state mounted. The timer starts anew at CLI entry. A clean stop finishes the current coordinator step and saves pending work, so the process can exit after the requested interval. The default proposal width is eight and the default run has no time limit.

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
