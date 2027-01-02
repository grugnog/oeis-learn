# Validation guide

Use Linux, Bash, Python 3.12, the pinned Rust toolchain and the CPU
PyTorch wheel. Keep test state, compiler caches and timing runs separate.
Follow the [trial record](trials.md) for CPU reproduction and the
[device guide](device.md) for the first private comparison. Training
can stay live during the optional panel collection only. No installation
or change to a production save is part of this guide.

## Existing baseline

From the repository root follow the [CPU installation instructions](../004-harden-discovery/quickstart.md#install-on-cpu)
including Z3 library paths. Add storage support for activated history.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
python -m pip install -e '.[test,storage]'
python -m pytest -q -m 'not hip and not serial' \
  tests/test_verification_receipts.py tests/test_extended_qualification.py \
  tests/test_evaluation_recovery.py tests/test_worker_replay.py
```

Expect exact coverage, first failure, independent retry, stale assignment,
ordered delivery and recovery controls to pass. These exercise the current
implementation. In particular the old test counting 8,193 parked requests
remains useful for the **input** to conversion. Preserve its evidence and
feedback assertions. After conversion, count one owner per compatible
demand plus every attachment. Keep a distinct-owner saturation test too.

The [research record](research.md) gives source checksums, sampling rules,
fixture definitions, measurement boundaries and limitations for repeating
the local analysis. No workstation files are needed for the baseline tests.

## Optional live collection

Training can continue. From the workstation repository run this once in
a separate shell during ordinary training. Use Linux with Python 3.12
and the unchanged catalog. The command leaves the checkout and managed
image alone. It starts no HIP job. Run outside a timed experiment because
hashing the catalog and compressing files use CPU, memory and disk I/O.

```bash
(
  set -euo pipefail
  git fetch origin 011-scale-program-qualification
  dir=$(mktemp -d "$HOME/oeis-011.XXXXXXXX")
  script=specs/011-scale-program-qualification/collect-panel.py
  git archive FETCH_HEAD "$script" src/oeis_learn/archive_reader.py | tar -x -C "$dir"
  python3 -B "$dir/$script" --live --output "$dir/upload"
)
```

The [collector](collect-panel.py) defaults to `~/oeis-state` and
`~/oeis-corpus-001`. Pass `--state` and `--catalog` to override them.
It checks the immutable projection and inventory, reads whole raw b-files
by digest and records skipped or damaged inputs. Keep the catalog pinned
during collection. Without `--live` it reads only static prompts and catalog
objects. With `--live` it also attempts a single read-only SQLite transaction
on the live WAL database, with no publisher lock, no busy wait and no
checkpoint. Reading can briefly delay WAL recycling. A progress handler
abandons a slow optional query after roughly ten seconds. It releases
the snapshot before file collection and compression. Missing WAL, query
errors or a busy database leave a labeled catalog sample. No need to
stop training or repeat a benchmark. This sample has no recovery authority.

Inspect and upload **visible.zip** and **panel.zip** from the printed
directory. The first contains the complete visible projection and
manifest. The second includes complete files for the busiest sequences
and controls where available, a deterministic sample across depths, the
selection and omission manifest and `sample.json`. The panel targets 256
files and 26 MiB compressed. These bound upload size only. Verify which
controls were available and parse each source before using it. Keep
qualification files separate from search inputs.

When present, the live sample includes the publication epoch, generation,
tick and turn, current structures per entry, learning counts, program
structures and constants by evaluation ID and up to 4,096 verdicts from
the rowid tail and spread blocks. Compaction can reorder rows. Use these
as fixture candidates only. The `checks` list samples up to 128 leased
then ready check jobs in waiting order within each state. It includes the
execution reference, age, wait, recipients and allowance, plus the selected
program and last saved active entries when available. Missing fields
indicate unavailable or oversized objects. An empty active list means no
saved subset. Neither gives the live in-worker cursor. The execution
reference groups work within this sample. Verify exact bindings before
joining other captures. No weights, checkpoint, raw database or operator
logs are exported.

| Positional array | Column order |
| --- | --- |
| observations | entry, evaluation ID, matched count, stop reason, eligibility |
| learning | entry, sampled, used |
| queue | queue, state, reason, jobs, distinct executions, recipients, bytes, maximum age and maximum wait in ticks |
| gaps | entry, reason, count for the largest 512 groups |

Check the projection against `sampling.json` from the study. Join only
compatible source receipts and exact binding identities. Label new
snapshots independently of the old backlog. Missing families need
explicit substitutes or a deferred claim. See the [per-story inventory](plan.md#evidence-required-for-local-decisions).

## Planned CPU acceptance

Extend the existing suites in place. Include the four deep programs,
A016825 and A093178 controls, signed gaps, complete and empty screens,
new origins during commit, late comparisons and long sibling continuations.
Use deterministic source fixtures for CI. Use the captured panels locally.

```bash
cargo test --locked -p oeis-core --test qualification --test comparison \
  --test simplification --test discovery --test workers
python -m pytest -q -m 'not hip and not serial' \
  tests/test_admission_cases.py tests/test_verification_receipts.py \
  tests/test_extended_qualification.py tests/test_evaluation_recovery.py \
  tests/test_worker_replay.py tests/test_training_snapshot.py \
  tests/test_evidence_restart.py tests/test_checkpoint_fallback.py
```

Compare independent results and full source receipts. The positive
deep case must qualify through 20,001 pairs with manual tiers off. The
negative case must have exactly 20,000 consecutive matches and report
the mismatch at index 20,000. Check invalid and unresolved outcomes
separately. Remove scratch between attempts. Verify base scoring and
sibling entitlements are unchanged. A successful release also needs
the [comparison matrix](contracts/measurements.md).

Run the [complete CPU suites](../../tests/README.md#cpu) with test and
storage extras, native compiler gate, launcher and wheel smoke checks.
Use separate jobs for offline AMD compilation and Triton interpretation
as in [CI](../../.github/workflows/cpu.yml). On a shared host run groups
in sequence. Keep all timing experiments isolated.

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip and not (serial or triton or triton_jit)' \
  -n auto --maxprocesses=4 --dist=worksteal
python -m pytest -q -m 'serial and not hip' -n 0
```

## Planned private recovery exercise

Use only a stopped **disposable** copy. Set `SOURCE` and `CATALOG` to
absolute paths. Check space for both checkpoint pairs, working state,
WAL and staging before running. The report lives outside the source.
`consolidate` and its machine-readable report are described in
[operations](contracts/operations.md).

```bash
set -euo pipefail
: "${SOURCE:?stopped disposable state required}" "${CATALOG:?pinned catalog required}"
trial=$(mktemp -d)
oeis-learn consolidate --state "$SOURCE" --catalog "$CATALOG" --inspect \
  > "$trial/inventory.json"
digest=$(python -c 'import json,sys
d=json.load(open(sys.argv[1]))
if d["blockers"] or d["unaccounted"]: raise SystemExit("inspect inventory")
print(d["digest"])' "$trial/inventory.json")
oeis-learn consolidate --state "$SOURCE" --catalog "$CATALOG" \
  --destination "$trial/new" --expect "$digest" > "$trial/prepared.json"
python -c 'import json,sys
d=json.load(open(sys.argv[1]))
if d["operation"]!="prepared" or d["blockers"] or d["unaccounted"]:
    raise SystemExit("inspect preparation")' "$trial/prepared.json"
oeis-learn status --state "$trial/new"
oeis-learn history --state "$trial/new"
```

Repeat the preparation invocation after interrupting a chunk in a
separate exercise. Expect verified reuse of prior chunks, identical
logical results and an unchanged original. Refuse incompatible input,
ownership conflict or incomplete recovery. Confirm the report says
prepared, both points verified, all effects accounted for and no blockers.
Test missing scratch and damaged latest generation on fresh private
copies. Compare historical scores and ordered effects to the producing
revision. Keep the untouched source available.

On a prepared CPU-compatible test fixture, exercise ordinary training,
clean stop, a second process and drain. Preserve saved device requirements
on a real workstation fixture.

```bash
args=(--state "$trial/new" --catalog "$CATALOG" --device cpu --log-progress)
oeis-learn run "${args[@]}" --run-seconds 60
oeis-learn status --state "$trial/new"
oeis-learn run "${args[@]}" --run-seconds 60
oeis-learn run "${args[@]}" --drain
oeis-learn status --state "$trial/new"
```

The short invocations exercise lifecycle behavior. They cannot prove
sustained throughput. Expect pending duties and grant history to survive,
new fits to be direct, inherited comparisons to proceed, and drain to
finish with no unaccounted work. Inspect parked reasons before using
a retry. Verify periodic saves separately by driving the save boundary.

## Conditional HIP study

For the remaining device question use the existing profiler on the
stopped source. Read [the device guide](device.md) before running.
Set `STUDY` to a new directory outside the source and catalog. Both arms
start from a private preparation and finish on separate private copies.

```bash
OEIS_COMPARE_REWRITES=0 python3 scripts/profile-hip.py --qualification-study \
  --state "$SOURCE" --catalog "$CATALOG" --output "$STUDY"
```

Repeat with the same directory to resume. Verify source stability, matched
input manifests, stage coverage and the [decision rules](contracts/measurements.md#device-decision).
Inspect `$STUDY/review.zip` before sharing. Keep ordinary profiling
available. Do not install a study destination.
