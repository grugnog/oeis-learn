# Validation quickstart

Use disposable directories. Keep a stopped source, its catalog and its
producing binary together until you have verified the migration and rollback.

## CPU setup

From the repository root use Linux with `/proc`, `pidfd_open` and
`memfd_create`, Python 3.12, a C/C++ toolchain and Rust with the WASM target.
Follow the [CPU installation](../004-harden-discovery/quickstart.md#install-on-cpu)
in a fresh environment. Then run the [test matrix](../../tests/README.md).
This includes the locked Rust workspace, parallel and isolated Python tests,
offline AMD compilation and separately interpreted kernels.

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
  tests/test_evaluation_recovery.py tests/test_obligations.py \
  tests/test_related.py tests/test_search.py tests/test_progress_monitor.py
```

Expect the [complete comparison panel](contracts/validation.md) to agree
across independent and joint checks. Include the thousand-recipient replay
with a forced worker loss, exact execution-call counts, a signed binding
that fails at 11,362 after restart, a long valid program, a gapped source
and an original score with
hits after failure. Confirm frozen visible results under altered hidden terms.
The serial long-source replay generates both files locally and runs with
`python -m pytest -q -n 0 tests/test_extended_qualification.py -k replay_largest`.
For the private program panel, see [the historical run](results.md#historical-long-source-replay).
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
tier. Values 1 through 3 also request a retry. These options are also
available on `scripts/run-hip.sh`. A request captures the set already
parked. It returns work to the active pool in bounded waves. Resume after
interruption without repeating the flag. A new request starts a new pass.
A check that fails again waits for a future request. Ordinary training
can continue beside these obligations. They still consume disk space.
When the execution store is full, free physical space before retrying.
Keep all unresolved proofs and their pins with the checkpoint.
Resume or cancel paused optional reviews explicitly. For a catalog change
pass `--previous-catalog "$OLD_CATALOG"` to **both** migration commands if
the recorded predecessor path no longer works. The importer validates the
previous revision and inventory before reusing a verified prefix.

Supply `OLD` as a stopped disposable format-6 save and `CATALOG` as its
authenticated pinned catalog, including original files. A metrics export is
insufficient. Keep a manifest of OLD before the exercise. Use a fresh
destination. Inspect the preview before supplying its digest. The following
example keeps the prepared work so apply can skip rebuilding the archive.
Set `WORK` to a private directory with space for the stage, the working
copy, publication, rollback assets and temporary files.

```bash
: "${OLD:?set a stopped fixture path}" "${CATALOG:?set the matching catalog path}"
sandbox=$(mktemp -d "${WORK:?set a writable migration parent}/migration.XXXXXXXX")
new="$sandbox/current"
stage="$sandbox/prepared"
oeis-learn migrate --state "$OLD" --catalog "$CATALOG" --destination "$new" \
  --stage "$stage" --preview > "$sandbox/preview.json"
cat "$sandbox/preview.json"
```

Confirm historical totals, proven current proofs, pending coverage,
unsupported inputs and changes to donor and training availability. Check
`pending.blockers` and available space against `storage_estimate_bytes`.
The estimate includes the stage. Allow additional space for WAL, temporary
sorts and future training. Stop on any blocker and resolve it on the source
before preparing a new preview. Set `PREVIEW` to the reviewed digest and
run the following on the fixture with the same build, paths and policy.

```bash
oeis-learn migrate --state "$OLD" --catalog "$CATALOG" --destination "$new" \
  --stage "$stage" --apply "${PREVIEW:?use the reviewed preview digest}"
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

#### Progress, retries and space

The CLI prints one JSON report on stdout. Progress on stderr includes the
phase, elapsed seconds, coordinator peak RSS, work database bytes and free
space. During format-6 rebuild, `events` counts processed events in order.
The transaction can still roll back. `phase_eta_s` appears only after several
consistent samples with a known total. Later phases such as indexing,
retention and restore take additional time. Worker timings in `seconds` add
across processes and can overlap publication. Use `--no-progress` for quiet
operation. The importer checks proofs with two processes from 4,096 format-6
events onward, one otherwise. Override with `--workers N` for a positive
integer N. Try `--workers 1` when memory or I/O is tight. Current epoch
reactivation and SQLite publication remain serial.

For a disposable preview omit `--stage` from both commands. Apply then
repeats preparation. For a reusable preview, choose a nonexistent stage
on the destination filesystem, outside OLD, both catalogs, NEW and its
hidden installation directory. Avoid symlinks. For containers, mount OLD
and both catalogs read-only, mount the common work parent read-write and
preserve all in-container paths across invocations. Keep the staged files
private and unmodified. The seal covers the input identities, policy,
destination, staged files and expected restore results. An older ephemeral
digest cannot authorize a stage. The new audit indexes can change the storage
estimate and digest. Use the matching build for a previously reviewed
preview or review a fresh one.

An interrupted preview without a complete stage needs a new build in a
fresh directory. A completed stage contains `preview.json`. If apply stops,
keep that stage and any sibling `.current.migrating` directory and repeat
the same apply command. A compatible partial installation is independently
verified before activation. A changed source, catalog, stage, policy or
destination requires investigation and a new preview. After verifying NEW,
remove only the dedicated stage directory when retries are no longer needed.
Keep OLD, its catalog and producing build for rollback.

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

### 5. Exercise monitoring and detailed profiling

The monitor shows signed changes for five bands of distinct currently
qualified IDs, from 20–99 to 100,000+. A historical 1,000–10,001 count
cannot be compared with one of these bands. The monitor resets at a change
of run, catalog, policy or counter epoch. Track admitted, retired and
completed work separately from pending checks, parked owners and repairs.
See [the operations contract](contracts/operations.md) for the identities.

Stop training and use the installed wheel from a clean checkout. This
example runs a short CPU system profile on a private copy of a disposable
save. Use a new output directory for different inputs. Repeating the same
command reuses completed passes.

```bash
profiles=$(mktemp -d)
python scripts/profile-hip.py --device cpu --mode system \
  --state "$new" --catalog "$CATALOG" --output "$profiles/system" \
  --warmup-seconds 0 --system-seconds 8
python scripts/profile-hip.py --review "$profiles/system/review.zip" \
  --output "$profiles/offline"
```

The short window checks collection and recovery only. The
[profiling guide](../../README.md#profiling-a-stopped-run) covers
detailed traces. All three HIP writers, CPU execution, automatic and
fixed worker sizing share the same verification path.

## Reproducing archived measurements

See the [decisions and raw measurements](results.md), [retirement inventory](retirement.md)
and [historical instructions](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/quickstart.md). Run a historical
driver at its recorded revision, with the matching private inputs.
The shipped learner and its test suites require no study packages or uploads.
