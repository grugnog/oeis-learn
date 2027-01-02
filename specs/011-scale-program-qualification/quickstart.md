# Validation guide

Use Linux, Bash, Python 3.12, the pinned Rust toolchain and the CPU
PyTorch wheel. Keep test state, compiler caches and timing runs separate.
Only the first section runs on the planning branch. The remaining sections
describe the interface to deliver and verify before any live cutover.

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
`consolidate` and its machine-readable report are proposed in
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

No workstation run is needed to review the plan. Once implemented and
only for a remaining device question, use the proposed profile mode with
a stopped source. Review the estimated setup time and unresolved contrast
first.

```bash
python3 scripts/profile-hip.py --qualification-study \
  --state "$SOURCE" --catalog "$CATALOG" --output "$STUDY"
```

Repeat with the same directory to resume. Verify source stability, matched
input manifests, stage coverage and the [decision rules](contracts/measurements.md#device-decision).
Inspect `$STUDY/review.zip` before sharing. Keep ordinary profiling
available. Do not install a study destination.
