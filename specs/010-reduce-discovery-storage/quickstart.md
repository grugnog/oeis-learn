# Validation guide

## Run the two scoping probes now

From the repository root, use Python 3.12+ with standard-library SQLite.
Both programs operate on synthetic data entirely in memory.

```bash
python3 specs/010-reduce-discovery-storage/probe.py
python3 specs/010-reduce-discovery-storage/wasm_probe.py
```

The first checks both shared and unique arrays and reproduces the observed
preview slope. The second reads back every WASM module in occurrence order
for each representation. Compare to the [reference observations](research.md).
Exact timings vary by host. A successful run demonstrates round trips and
field-level sizes only.

## Establish a production baseline

Use two clean installations, one at `14ddde5e` and one at the candidate.
Follow the [CPU setup and test groups](../../tests/README.md#cpu) and
[coordinator validation](../009-migrate-coordinator-to-rust/quickstart.md).
Check the installed build in each environment. Use identical pinned guests,
catalogs and disposable fixture copies. Never start training against the
operator's only historical save.

```bash
python -c 'from oeis_learn import _native; print(_native.build_revision())'
cargo test --locked --workspace
python -m pytest -q -n 0 \
  tests/test_migration.py tests/test_migration_fast.py tests/test_qualification_reuse.py \
  tests/test_publication.py tests/test_evaluation_recovery.py tests/test_proposal_receipts.py \
  tests/test_training_seal.py tests/test_review_recovery.py tests/test_rewrite_failures.py \
  tests/test_paired_recovery.py tests/test_checkpoint_timing.py tests/test_profile_accounting.py
```

Use the [existing preview and install exercise](../008-expand-program-discovery/quickstart.md#2-preview-migrate-and-restore)
on a small stopped format-6 fixture. Record the source manifest, logical
outcomes, stage, bytes, device peaks and fresh restore. Keep the digests
and binaries separate by build. Do not extrapolate the small fixture to the
entire archive.

## Validate the candidate after implementation

The following options are **planned**. Do not run them on the current
release. Set `OLD` and `CATALOG` to a stopped disposable source and its
authenticated catalog. Set `WORK` to a private directory with ample space.
Use the same shell for subsequent steps.

```bash
: "${OLD:?}" "${CATALOG:?}" "${WORK:?}"
scratch=$(mktemp -d "$WORK/storage-test.XXXXXXXX")
new="$scratch/new"
stage="$scratch/stage"
args=(--state "$OLD" --catalog "$CATALOG" --destination "$new" --stage "$stage")
oeis-learn migrate "${args[@]}" --estimate
```

1. **US1** Check per-volume categories, confidence, reserve and upper bound.
   Test a separate constrained temporary volume first. Continue with a fit
   result on the normal fixture. Compare actual peaks to the forecast.
2. **US2** Start a preview and interrupt after a reported committed chunk.
   Confirm OLD is unchanged and NEW absent. Repeat with changed inputs on
   a disposable copy and require rejection. Resume the unmodified fixture.

```bash
oeis-learn migrate "${args[@]}" --preview
# Only after interrupting an incomplete new stage
oeis-learn migrate "${args[@]}" --preview --resume > "$scratch/report.json"
cat "$scratch/report.json"
```

Review counts, impacts, pending obligations, stage identity, space and
blockers. Supply the exact digest from the complete reviewed report.

```bash
oeis-learn migrate "${args[@]}" --apply "${PREVIEW:?set the reviewed digest}"
oeis-learn status --state "$new"
oeis-learn score-model --state "$new" --generation 1
```

Repeat apply before training to verify an idempotent result. Compare with an
uninterrupted control. Move the candidate to a clean test location without
access to OLD or stage, retaining the normal catalog. Repeat separately
with a current fixture, including `--repack` on **all** calls for the
same-policy exercise. Use the fixture's retained generation for repack.

3. **US3** Run the fixed arrival, empty-screen, fan-out and withdrawal cases.
   Compare logical records, next draws and applied steps. Collect binary
   reads and queries by operation. Re-run with cold caches.
4. **US4** Save and restore five generations. Damage only a test copy at
   each commit boundary. Verify independent fallback and reclamation with
   a historical reader still pinned. Resume twice with the ordinary command.

```bash
oeis-learn run --catalog "$CATALOG" --state "$new" --device cpu --run-seconds 60
oeis-learn run --catalog "$CATALOG" --state "$new" --device cpu --run-seconds 60
```

Apply the [full gate matrix](contracts/measurement.md) separately. These
commands check basic usability. They cannot establish throughput or safe
capacity for the operator archive. Preserve the previous installation
and original stopped save until recovery and rollback are demonstrated.
