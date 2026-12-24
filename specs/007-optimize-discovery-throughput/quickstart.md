# Running the consolidated learner

[Results](results.md#sustained-comparison-and-selection) · [Implementation](plan.md#phase-23--consolidate-the-training-implementation) · [Current status](tasks.md#phase-24--profile-the-consolidated-learner)

The learner dispatches checks early and reads recipient inputs on demand.
It reuses execution results and verified verdicts. Each matched recipient
still needs its own qualification for training credit. See the
[matching policies](../../README.md#matching-other-sequences) for the
three modes. Pulling this branch leaves a managed installation's
selected image unchanged.

## Run on CPU

Follow [Install on CPU](../004-harden-discovery/quickstart.md#install-on-cpu)
on Linux. Rebuild the extension if updating an editable install. The
worker supervisor uses Linux process descriptors, anonymous memory files
and `/proc`. Set `OEIS_CATALOG` to a pinned catalog. Use a disposable
state directory separate from any live run.

```bash
python -m pip install -e '.[test]'
oeis-learn run --catalog "$OEIS_CATALOG" --state "$HOME/oeis-smoke" \
  --device cpu --archive-transfer --cross-target-matching --log-progress --run-seconds 60
oeis-learn status --state "$HOME/oeis-smoke"
```

Repeat the run command to resume. The supervisor schedules isolated
processes and enforces fit deadlines. Training uses the fast fitter and
Z3, pooled Wasmtime, a per-run memory cache for indexed execution and
the durable SQLite store for verified results. A restarted process
recreates the memory cache. It restores parent and loop records into
Rust from the existing format-6 save.

## Run on HIP or profile a stopped save

Use the [HIP launcher and monitor](../../README.md#getting-started).
The [configuration table](../../README.md#configuration) lists the CLI
flags, environment variables and defaults.
It defaults to automatic startup sizing and full cross-target matching.
Explicit worker counts hold the allocation fixed. The ordinary writer
uses the Rust grammar. The [three device variants](../005-device-resident-grammar/quickstart.md#select-a-writer)
remain selectable in `oeis-learn run`. CPU and HIP use the same worker,
solver, verification and checkpoint code.

The current default is five seconds per started solver fit. The learner
qualifies the simplified program on its own. Enable `--compare-rewrites`
(`OEIS_COMPARE_REWRITES=1` on HIP) to test equivalence as well. The
[short solver profile](results.md#short-solver-profile) used a 30-second
override to estimate the cost and yield of longer fits.

For a [detailed profile](../../README.md#profiling-a-stopped-run), first
stop the learner and use a new output directory outside its data.

```bash
python3 scripts/profile-hip.py --output "$HOME/oeis-profile-007"
```

Repeat the command to resume. Share only `$HOME/oeis-profile-007/review.zip`.
Keep the original directory for trace regrouping and recovery. The
normal launcher leaves these collectors off. Rebuild the portable
review offline in a new directory with the following command.

```bash
python3 scripts/profile-hip.py --review "$HOME/oeis-profile-007/review.zip" --output review-local
```

## Local checks

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip'
bash -n scripts/run-hip.sh
python3 scripts/profile-hip.py --help
python3 scripts/monitor-progress.py --help
oeis-learn run --help
```

See [test suites](../../tests/README.md) for parallel, serial and offline
kernel checks. The [CPU workflow](../../.github/workflows/cpu.yml) also installs a
release wheel outside the checkout and checks the bundled guest, a
discovery, list, replay, score and resume. The [decoder tests](../005-device-resident-grammar/quickstart.md#cpu-validation)
include optional kernel checks.

## Roll back a checkout launch

Stop the run cleanly. Keep the current save, catalog, history and all
subsequent publications together. Use the [selected installation](../004-harden-discovery/quickstart.md#resume-the-selected-installation)
to return to its pinned image. Test an older image on a private copy
before allowing it to write a newer save. If the image cannot read that
publication, keep it intact and resume a separate copy of the last
compatible stopped state. Never splice generations into a live history.

## Historical studies

The one-off Spec 005 and 007 drivers, build variants and archive readers
are retired. Their evidence and interpretation stay in the repository.
Use the [original study instructions](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md)
in a detached checkout for the Phase 22 reader. Use the collection revision
listed in each earlier study for that study's exact tools.

```bash
git worktree add --detach ../oeis-studies c97b217d4a63740413dafceacc7ffae907b3f7df
cd ../oeis-studies
./scripts/benchmark-007.py review "$HOME/oeis-007-latency/review.zip"
```

For the sustained comparison, point the same reader at the confirmation
archive. Keep the original evidence and sealed inputs together.
