# Validation guide

## Current command map

The [dated controls](baseline.md#changes-since-the-freeze) identify what
each checked task demonstrated. The [operator hold](validation.md#operator-decision)
keeps T022 and adoption open. The scoping probes, read-only estimate,
[stopped sampling](capacity.md), [diagnostic commands](validation.md)
and [private CPU trace](validation.md#trace-one-group-at-a-time) are
available. The five-second probe is historical. Resume, repack, compact
activation and reporting transition examples below describe future work.
Do not run the comparison matrix or a production conversion from this guide
while their prerequisites are outstanding.

## Run the four scoping probes now

From the repository root, use Python 3.12+ with standard-library SQLite.
Three programs use in-memory synthetic data. One replays committed timings.

```bash
python3 specs/010-reduce-discovery-storage/probe.py
python3 specs/010-reduce-discovery-storage/wasm_probe.py
python3 specs/010-reduce-discovery-storage/step_probe.py
python3 specs/010-reduce-discovery-storage/timing_probe.py
```

The first checks both shared and unique arrays and reproduces the observed
preview slope. The second reads back every WASM module in occurrence order
for each representation. The third checks every synthetic learning row
and 4,096 random lookups with and without a shared boundary. The fourth
replays earlier Spec 009 comparisons and rejects deliberately broken
pairs. Expect the same-build upper elapsed ratio to exceed 1.03 even
though its geometric mean is below 1.00. Compare to the [reference
observations](research.md). Exact local timings vary. The probes establish
neither full-save performance nor capacity.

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
  tests/test_paired_recovery.py tests/test_checkpoint_timing.py tests/test_profile_accounting.py \
  tests/test_random_proposals.py tests/test_storage_comparison.py tests/test_storage_diagnosis.py
```

Use the [existing preview and install exercise](../008-expand-program-discovery/quickstart.md#2-preview-migrate-and-restore)
on a small stopped format-6 fixture. Record the source manifest, logical
outcomes, stage, bytes, device peaks and fresh restore. Keep the digests
and binaries separate by build. Do not extrapolate the small fixture to the
entire archive.

## Validate the candidate after implementation

The [read-only estimate](capacity.md) is available on this branch.
The **resume**, **repack** and **template-count** examples remain planned.
Set `OLD` and `CATALOG` to a stopped disposable source and its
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
   Test a known activation blocker before spending time on a rebuild.
   Compare immediate fit, the next save and the stated training horizon.
   Missing growth data must leave that last estimate unknown.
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

For US3, redeliver an archived failed attempt after recovery. An exact
retry adds nothing and a changed payload fails. For US4, move a complete
export without OLD, stage or caches. Restore both recent pairs separately,
including a review-only save. Test losing either replica on separate copies.
Pin a historical reader during cleanup, then repeat cleanup at the same cut.
Verify no reachable bytes were removed, no further deletion occurs and a
deliberately unreadable inventory prevents reclamation.

## US6 — Check a reporting transition after implementation

Start a **separate** staged activation against the unchanged stopped
fixture. Use the same `OLD`, `CATALOG` and private `WORK` as above.

```bash
trial=$(mktemp -d "$WORK/variety-test.XXXXXXXX")
options=(--state "$OLD" --catalog "$CATALOG" --destination "$trial/new"
         --stage "$trial/stage" --template-count estimated)
oeis-learn migrate "${options[@]}" --estimate
```

After checking capacity, preview and review the transition.

```bash
oeis-learn migrate "${options[@]}" --preview > "$trial/preview.json"
cat "$trial/preview.json"
```

Check the period, verified count at transition, estimated field, method,
accuracy limits, storage, lost membership queries and rollback. Only
after explicit approval of this preview, use its own digest.

```bash
oeis-learn migrate "${options[@]}" --apply "${VARIETY_PREVIEW:?set the reviewed transition digest}"
oeis-learn status --state "$trial/new"
```

Compare with an exact control, staged restart, second repack and a
duplicate-heavy continuation. Expect unchanged draws and exact statistics.
Reject a same-count substitution, wrong approval or corrupt estimate.
Check the [accuracy matrix](contracts/measurement.md#validate-bounded-reporting)
independently. Neither an older approval nor a storage-only repack
authorizes this change.

## US5 — Decide whether the candidate keeps pace

1. Run a reference/reference calibration. Freeze the balanced sample
   count, workload, cache definitions and exclusion rules. Reject a
   sample with a changed setting, missing reply, save or altered credit.
2. Replay the same offered workload through drain and save. Repeat with
   the populated fixture and high-fan-out donors. Check slow reads,
   independent cold restore and both run orders.
3. Compare fixed-duration windows, then reconcile the unfinished work.
   Check new verdicts, applied optimizer steps and backlog in the final
   third separately. Verify that a controlled slowdown and a zero candidate
   rate cannot pass. Keep an underpowered run inconclusive.
4. Count two actual routine publications, subsequent applied learning
   and final shutdown on each paced arm. Separately require an uninterrupted
   representative system profile with at least 3,900 active seconds, decoded
   proposals and learning. Keep the normal schedule. Use one capture for
   both checks when it contains both sets of evidence. Otherwise complete
   only the missing exercise. Verify rollback against the original control.
5. Exercise the [operator decision procedure](contracts/measurement.md#unresolved-thresholds).
   Simulate a 6% elapsed-time slowdown against the 3% limit. Verify that a
   fix followed by a passing retest permits progress. Repeat with a
   persistent miss and confirm the reviewer pauses, reports the gap and
   asks the operator for direction. Leave the decision open until answered.

Apply the [full gate matrix](contracts/measurement.md) separately. These
commands check basic usability. They cannot establish throughput or safe
capacity for the operator archive. Preserve the previous installation
and original stopped save until recovery and rollback are demonstrated.
