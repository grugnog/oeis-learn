# Validation quickstart

This PR stage adds a plan. **Only the setup and baseline section runs on
the planning branch.** Later examples specify the intended interface. Use
temporary directories and stopped copies. Never enroll a live training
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

## Proposed end-to-end validation after implementation

### 1. Prove universal evaluation locally

Extend the shared [signed fixture builder](../../tests/fixtures/catalog.py)
and [stopped publication fixture](../../tests/conftest.py). The following
test modules are proposed. Keep independent reference checks in the tests.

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
Test both checked and unchecked rewrite evidence. Replay a changed pair
differing only after the old cap and see the original retained.

### 2. Preview, migrate and restore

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

### 5. Reproduce decisions and retire experiments

Use the [measurement methods](measurements.md) and
[validation contract](contracts/validation.md) to compare equal coverage,
cost and yield. Test a deliberate overrun, missing optional metric, zero-gain
sample, corrupt unit, clean stop and incompatible resume. Check that supported
results survive. Re-run the complete CPU and offline kernel groups, historical
rollback and CLI/configuration tests after removing prototypes. Confirm the
README, monitor and profile review match the shipped interface. No HIP
workstation command is required at this stage.
