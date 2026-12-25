# Validation quickstart

The setup, evaluation and migration exercises run on this branch.
Use the explicit current path for new checks. The historical comparison
path remains available pending selection.
Use temporary directories and stopped copies. Never enroll a live training
installation in a study.

## Setup and baseline

From the repository root, use Bash, Linux with `/proc`, `pidfd_open` and
`memfd_create`, Python 3.12, a C/C++ toolchain and Rust with the WASM target.
Follow the [CPU installation](../004-harden-discovery/quickstart.md#install-on-cpu)
in a fresh environment. With the environment and solver library path active,
run the focused existing tests before changing the engine.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python -m pytest -q -m 'not hip and not serial' \
  tests/test_visible_index.py tests/test_qualification_reuse.py \
  tests/test_tiered_qualification.py tests/test_shared_execution.py \
  tests/test_archive_transfer.py tests/test_progress_monitor.py
```

These characterize the old learner. Retain scientific and recovery cases
and replace assertions specific to capped or restricted checking at cutover.
For full validation use [the test layout](../../tests/README.md), including
offline AMD compilation and Triton interpreter checks in their own environment.

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip and not (serial or triton or triton_jit)' \
  -n auto --maxprocesses=4 --dist=worksteal
python -m pytest -q -m 'serial and not hip' -n 0
```

## Recover a synthetic CPU profile

Use an installed development build. The fixture creates its own temporary
catalog, trains on two verified entries with one worker per pool and checks
two committed saves. It then removes that state and rebuilds an offline
review solely from the compact archive.

```bash
D=specs/008-expand-program-discovery/study
scratch=$(mktemp -d)
python "$D/profile_smoke.py" "$scratch/profile"
cat "$scratch/profile/summary/review.md"
python -m pytest -n 0 -q tests/test_status.py tests/test_autoscale.py \
  tests/test_decoder_variants.py -k 'current_writer or current_profile_preserves or documented_container_command'
```

Expect a net gain of two entries, four completed recipient checks, zero
pending work, paired rewrite counts and separate worker and SQLite distributions. This short,
instrumented exercise is unsuitable for rate comparisons. The tests also
check automatic sizing after a fixed-worker save, a changed writer request
and unchanged proposal streams. Both HIP wrappers accept
`OEIS_WRITER_BACKEND=device` with `OEIS_WRITER_VARIANT` set to
`compiled`, `rust-expanded-graph` or `triton-fused-graph`. CPU runs use the
reference writer. Device throughput requires a separate HIP run.

## Fixed-input evaluation

Build the extension from this checkout. These tests run without private
inputs. They compare the shared execution and verification path to a
separate serial oracle. They also simulate worker loss on each side of
a durable transfer and check the study's timing safeguards.

```bash
D=specs/008-expand-program-discovery/study
python -m pytest -q -n 2 --dist=worksteal \
  tests/test_universal_evaluation.py tests/test_admission_cases.py \
  tests/test_visible_index.py tests/test_shared_execution.py \
  tests/test_worker_transport.py tests/test_worker_recovery.py
python -m pytest -q -n 2 --dist=worksteal "$D"
```

For the optional database challenger tests, install the versions in
[comparisons.md](comparisons.md) in a study environment. Ordinary CPU
validation does not depend on those engines. **Run measurements by
themselves** after builds and tests have finished. Each paired run locks
across all destinations for the same user on that machine. A lock cannot
stop unrelated processes. Check the preflight, the measured cgroup
deltas and the list of eligible timing pairs before comparing speed.
Use only `timing_pairs` with correct answers. Observed interference
appears in `retry_timing` after a noisy repeat. Missing or inconsistent
CPU counters put the comparison in `unverified_timing`. Both retain
correctness results. Resume requires an unchanged driver and inputs.

For the public CPU controls, run the following commands in sequence.
Both resume in place with identical inputs. The paired arrival study uses a
synthetic schedule. Its independent control checks the same recipients
without publishing evidence or training. The scheduling study isolates
cross-wave reuse, forces staged worker replies and varies service slices.

```bash
controls=$(mktemp -d)
python "$D/arrivals.py" "$controls/arrivals"
python "$D/scheduling.py" "$controls/scheduling"
```

Inspect `summary.json` and each saved pair. In the paced panel, compare
external arrivals waiting for admission, runnable work, suspended work and
age separately. A drained queue can still contain recoverable obligations.
The [local results](results.md#paired-arrivals-and-scheduling-controls) give
the expected counts, order reversal and timing limitations.

Use [the private panel instructions](comparisons.md) to create
`PACK`. With the original exports in `EXPORT`, provide a fresh private
directory `RANGES` for derived files. These two commands check correctness.
They do not collect comparative times.

```bash
python "$D/ranges.py" "$EXPORT" "$RANGES" "$PACK/queries.jsonl"
python "$D/fitted.py" "$EXPORT" "$RANGES" "$PACK/queries.jsonl"
```

The first checks all 128 lists with precomputed outputs. The second
executes the 64 archived bindings through the actual guest and repeats
them after releasing their local owners. Counts and digests should agree
between independent invocations. The panel covers the exported prompts
only. Neither command writes a training save or accesses verifier terms.

Keep the verifier-only ZIPs separate. To check the generation 29
supplement, set `SOURCES` to the directory with the three numbered ZIPs.

```bash
python "$D/verification.py" "$EXPORT" "$SOURCES"/07-sources-*.zip
```

Expect 756 verified originals and 55 main-only entries. This checks
membership and prompt agreement without executing any held-back program.

## End-to-end validation

### 1. Prove universal evaluation locally

Use the shared [signed fixture builder](../../tests/fixtures/catalog.py)
and [stopped publication fixture](../../tests/conftest.py). Keep independent
reference checks in the tests.

```bash
cargo test --locked -p oeis-core --test qualification
cargo test --locked -p oeis-core --test simplification
python -m pytest -q tests/test_universal_evaluation.py \
  tests/test_extended_qualification.py tests/test_discovery_review.py \
  tests/test_related.py tests/test_search.py tests/test_progress_monitor.py
```

Expect the [complete comparison panel](contracts/validation.md) to agree
across independent and joint checks. Include the thousand-recipient replay
with a forced worker loss, exact execution-call counts, all five regressions
at 11,362, a long valid program, a gapped source and an original score with
hits after failure. Confirm frozen visible results under altered hidden terms.
Check a rewritten hit, a visible miss and the same miss with
`--compare-rewrites`. Replay a changed pair differing only after the old
cap and see the original retained. Check `rewrite_checks.training` and
`rewrite_checks.maintenance` in the saved report. Use the
[comparison export](../../README.md#track-and-replay-simplifier-failures)
to reproduce semantic changes, fuel losses and recoveries independently.

### 2. Preview, migrate and restore

Fresh CPU and HIP runs select universal evaluation and start with background
review off. A format-6 archive must be migrated before training. For an
already current save with outstanding work, stop training and run against
its **existing** catalog first. This submits no new pages.

```bash
oeis-learn run --device cpu --state "$OLD" --catalog "$OLD_CATALOG" --drain
```

Check the final pending counts and repeat preview. If an input is unavailable,
restore its authenticated bytes and repeat the drain with `--retry-verification`.
For a fuel gap use `--extra-fuel-tiers 1` to authorize one additional fourfold
tier. Values 1 through 3 also request a retry. Suspended work remains recorded.
Resume or cancel paused optional reviews explicitly. For a catalog change
pass `--previous-catalog "$OLD_CATALOG"` to **both** migration commands if
the recorded predecessor path no longer works. The importer validates the
previous revision and inventory before reusing a verified prefix.

Supply `OLD` as a stopped disposable format-6 save and `CATALOG` as its
authenticated pinned catalog, including original files. A metrics export is
insufficient. Keep a manifest of OLD before the exercise. Use a fresh
destination. Inspect the preview before supplying its digest.

```bash
: "${OLD:?set a stopped fixture path}" "${CATALOG:?set the matching catalog path}"
sandbox=$(mktemp -d)
new="$sandbox/current"
oeis-learn migrate --state "$OLD" --catalog "$CATALOG" --destination "$new" --preview
```

Confirm historical totals, proven current proofs, pending coverage,
unsupported inputs and changes to donor and training availability. Then set
`PREVIEW` to the displayed digest and run the following on the fixture.

```bash
oeis-learn migrate --state "$OLD" --catalog "$CATALOG" --destination "$new" \
  --apply "${PREVIEW:?use the reviewed preview digest}"
oeis-learn status --state "$new"
oeis-learn score-model --state "$new" --generation 1
set -o pipefail
oeis-learn run --state "$new" --catalog "$CATALOG" --device cpu \
  --maintenance off --log-progress --run-seconds 60 | python scripts/monitor-progress.py
oeis-learn run --state "$new" --catalog "$CATALOG" --device cpu \
  --maintenance off --run-seconds 60
```

Sixty seconds is an operator-selected smoke interval. Completing it without
a discovery is valid. Verify active bands, progress, pending work, model and
RNG continuity, a fresh save and no historical sweep. Exercise fixed counts
and automatic sizing on separate copies. Verify the old manifest is unchanged.
Use the producing revision to restore a separate copy of OLD and compare its
checkpoint and replay. Never run that reader on NEW.

### 3. Exercise finite and background review

```bash
oeis-learn review preview --state "$new" --catalog "$CATALOG" --operation both
oeis-learn review start --state "$new" --catalog "$CATALOG" --operation both --scope once
oeis-learn review status --state "$new" --id "${REVIEW_ID:?use the returned review ID}"
```

On a long fixture issue `review pause` then `review resume` with the same
state and ID. Interrupt, restore and repeat a completed pass. Expect no
duplicate credit, zero new verdicts on the unchanged pass and a current
alternative after one withdrawal. Repeat with `--scope follow` during
training. Test cancellation, a stale in-flight result and a changed activated
catalog. A superseded result cannot replace the current one. Compare progress,
cost, history and pending counts with the [operations contract](contracts/operations.md).

### 4. Inspect relatives and test transfer

Use a generation with the controlled donor family. Choose `ENTRY` and
`GEN` from the fixture. Supply a legal program as `PROGRAM`.

```bash
oeis-learn related --state "$new" --catalog "$CATALOG" --generation "${GEN:?}" \
  --entry "${ENTRY:?}" --mode combined --limit 10 --format json
oeis-learn related --state "$new" --catalog "$CATALOG" --generation "$GEN" \
  --program "${PROGRAM:?}" --mode structure --limit 10 --format text
oeis-learn replay --state "$new" --catalog "$CATALOG" --generation "$GEN" --entry "$ENTRY"
```

Repeat for a solved and unsolved prompt. Check stable rankings and witnesses,
different initialization with a common update, missing-channel explanations
and refresh after a model change. Fit a related child on visible inputs only
and confirm a different recipient can win. Compare independently held-back
families and chronological controls before recommending any live policy.
See [controlled transfer and the eligibility audit](related-evidence.md)
for the runnable synthetic exercise and historical limitations.

### 5. Reproduce decisions and retire experiments

Use the [measurement methods](measurements.md) and
[validation contract](contracts/validation.md) to compare equal coverage,
cost and yield. Test a deliberate overrun, missing optional metric, zero-gain
sample, corrupt unit, clean stop and incompatible resume. Check that supported
results survive. Re-run the complete CPU and offline kernel groups, historical
rollback and CLI/configuration tests after removing prototypes. Confirm the
README, monitor and profile review match the shipped interface.

## Single workstation check before selection

The [second capture](results.md#second-private-system-capture-t267) at
`077135d5` completed this diagnostic. No additional workstation pass is
scheduled. The procedure below documents the capture. Use a new output
directory if another build is selected for a future comparison.

Run from the repository root with the ordinary format-6 installation
stopped. The command uses `OEIS_RUN` (default `$HOME/oeis-state`) and
the managed catalog, or `OEIS_CATALOG` (default `$HOME/oeis-corpus-001`).
Keep the checkout at the study revision until the command finishes.

```bash
git switch 008-expand-program-discovery &&
git pull --ff-only origin 008-expand-program-discovery &&
python3 specs/008-expand-program-discovery/study/worker_profile.py --output "$HOME/oeis-worker-profile-15"
```

The wrapper validates the latest compact model against the completed
publication in a pinned image. It opens the stopped source and catalog
read-only, projects the catalog once and writes a private seed with
the same weights, a fresh optimizer, empty training history and seed 8.
It reuses that image for a single system pass of `profile-hip.py` on a
copy of the seed. Automatic worker sizing overrides fixed counts for
this question. The last used writer is requested unless overridden by
the ordinary writer environment. Maintenance and optional rewrite
diagnostics are off. Normal simplification checks still apply.
No live activation, migration, archive sweep, traces or extra passes
are scheduled.

The two scheduled windows total 2 minutes 45 seconds. Count warmup
from the first live training report. It lasts at least 75 seconds and
continues until the worker split settles and both decoding and optimizer
steps advance. Measurement runs for 90 active seconds, rounded up to the
next progress report. The image build, seed preparation, catalog checks,
private restore, exit save and verification add wall time. The elapsed
clock printed for the system pass excludes the initial image and seed.
Use Ctrl-C to stop and the identical command to resume the same study.
A completed pass is reusable. A partial pass gets a fresh copy. A changed
model or build needs a new output directory. Keep the private seed and
logs on the workstation. Inspect the summary, then share only
`$HOME/oeis-worker-profile-15/profile/review.zip`. Short windows are
expected to say **limited**. The [decision record](results.md#workstation-decision)
explains what to check before drawing conclusions.

The [earlier system pass](results.md#first-hip-worker-profile-and-storage-failure-t142-t257)
identified a storage stall. Keep both receipts for comparison. Inspect
the pending audit count, first optimizer uses, completed programs, recipient
checks, deferrals, pending age, parked reasons, execution page reuse and
coordinator commit time alongside GPU activity. A rise in execution bytes
above the retention target can be normal while live work progresses.
A full volume requires freeing space before retrying verification.
Do not start an extra arm to compensate for a short or quiet interval.

For a local mechanics check use the stopped fixture and a fresh output.

```bash
python specs/008-expand-program-discovery/study/worker_profile.py \
  --device cpu --state "$OLD" --catalog "$CATALOG" --output "$sandbox/overlap" \
  --warmup-seconds 0 --system-seconds 8
```
