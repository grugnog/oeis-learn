# Validate qualification, simplification and archive rebuilds

> Historical procedure. Use the revisions recorded below or the pre-retirement
> tree at `535462c4`. For the current archive and commands, use the
> [Spec 004 quickstart](../004-harden-discovery/quickstart.md).

Run the Phase 3 checks from the repository root. The later sections exercise the simplifier, archive rebuild and HIP continuation. The CPU build and test commands follow the [repository workflow](../../.github/workflows/cpu.yml).

## Build and run the CPU checks

Use Linux, Python 3.12 in a virtual environment, a C/C++ toolchain and stable Rust with rustup.

```bash
python -m pip install z3-solver==5.4.1.0
export Z3_LIBRARY_PATH_OVERRIDE="$(python -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')"
export LD_LIBRARY_PATH="$Z3_LIBRARY_PATH_OVERRIDE${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
rustup target add wasm32-unknown-unknown
cargo test --locked --workspace
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e '.[test]'
export OMP_NUM_THREADS=1
oeis-learn --help
python -m pytest -q -m 'not hip'
```

## Phase 3 — Qualify, save and replay

```bash
cargo test --locked -p oeis-core --test qualification
python -m pytest -q tests/test_tiered_qualification.py tests/test_strategy_attribution.py
python -m pytest -q tests/test_status.py tests/test_recovery.py tests/test_learning.py
```

The two regression fixtures include index zero. Their original b-files each contain 10,001 pairs, and their projections contain 120. Check these outcomes for the shortcut programs from the [specification](spec.md).

| Entry | Consecutive matches | Executions | First failure | Expected / returned | Band |
|---|---:|---:|---:|---:|---|
| A055642 | 100 | 101 | 100 | 3 / 2 | 100–999 |
| A004925 | 123 | 124 | 123 | 15,127 / 15,128 | 100–999 |

Both shortcuts remain available for visible-only correction and receive zero positive training examples. For A055642 the report should flag threshold 9 and two visible plateaus. A correct reference for each file should execute 10,001 indices, earn the 1,000–10,001 band and record source exhaustion. A longer matching file should reach the cap and record remaining coverage.

The boundary fixtures must assign no band at 19 matches, 20–99 at 20 and 99, 100–999 at 100 and 999, and 1,000–10,001 at 1,000 and 10,001. Reaching a band never suffices for training on its own. For an existing discovery state, inspect the recorded attempts and then replay the selected entry against its pinned catalog.

```bash
oeis-learn status --state "$STATE" --entry A055642
oeis-learn replay --catalog "$CATALOG" --state "$STATE" --entry A055642
```

The status result retains each attempt's original qualification. If an unavailable source has been restored, replay returns the fresh counts and verdict alongside the earlier diagnostic in `recorded`. Compare `audit_context` across retries and `audit_id` with the status record for each attempt. A missing original after 120 verified projection pairs records 120 matches and zero eligibility. A healthy 131-pair fixture subsequently reports an eligible source end.

## Phase 4 — Check rewrite fallbacks

```bash
python -m pytest -q -m 'not hip' tests/test_requalification.py
cargo test --locked -p oeis-core --test simplification --test comparison
```

The rewrite checks cover the following decisions.

- For the pair that makes the same wrong prediction at index 123 and diverges at index 500, the catalog audit stops at 123. The independent comparison reaches 500, rejects the proposed rewrite and records both outputs.
- Removing an eager invalid cast or an observable loop-counter update must preserve the original as the fallback. When both executions exhaust resources, the comparison must record an inconclusive result. When the rewrite recovers a value after the original exhausted resources, it must earn its own catalog qualification.
- Run a named pattern alone, then the full rule set. Check the binding map, stable canonical form on a second pass, original executable identity and rule trace. A new assignment requires its own evidence for a binding-dependent rewrite.

## Phase 6 — Rebuild and replay a completed archive

Set `CATALOG` to the legacy directory containing `inventory.sqlite`, `snapshot.json` and the original objects. Set `SOURCE` to a completed discovery state, `GEN` to its selected published generation and `DEST` to a fresh destination path. The report for A055642 can be run before rebuilding the full archive.

```bash
oeis-learn status --state "$SOURCE"
oeis-learn replay --catalog "$CATALOG" --state "$SOURCE" --generation "$GEN" --entry A055642
oeis-learn requalify --catalog "$CATALOG" --state "$SOURCE" --generation "$GEN" --report-only --entry A055642
oeis-learn requalify --catalog "$CATALOG" --state "$SOURCE" --generation "$GEN" --destination "$DEST"
oeis-learn status --state "$DEST" --entry A055642
oeis-learn replay --catalog "$CATALOG" --state "$DEST" --entry A055642
```

On the reported 391-row A055642 generation, verify that the inventory accounts for all 391 originals, including aliases and unresolved rows. Record the observed canonical template count, distinct fitted programs audited, bands and stop reasons. Replay the source’s historical short/full evidence using its recorded policy, guest and limits. Replay the destination’s tiered evidence and verify that positive training and donor views contain one eligible representative per entry and canonical template.

For recovery validation, repeat the rebuild into another fresh destination, interrupt after a committed batch and rerun the same command with the same destination. Compare that output with the clean run by original identity, disposition, representatives and qualification evidence. For a missing-object fixture, restore the pinned object and retry. The earlier diagnostic must remain traceable.

## Phase 5 — Measure tested-signature lookup at search volume

```bash
python -m pytest -q -s tests/test_signature_scaling.py
python -m pytest -q tests/test_tested_cache.py tests/test_worker_signature_reuse.py
```

The benchmark times 600 qualification lookups per configuration. Each stream contains 200 cached passes, 200 cached deterministic failures and 200 absent keys. The reopened measurement disables the process-local cache. The warm measurement preloads the two present keys. The test also counts native fit and visible evaluations, resubmits qualifying programs after reopening the database, and checks which fingerprint groups SQLite examines. The collision test forces two different identities into the same group.

| Unrelated signatures | Reopened lookups/s | Warm lookups/s |
| ---: | ---: | ---: |
| 10,000 | 28,574 | 37,470 |
| 100,000 | 27,517 | 36,961 |

At both sizes, the fit probe completed 2 native calls and avoided 8. The visible probe completed 4 evaluations and avoided 8. Initial qualification executed 32 terms across the pass and failure. Repeating both admissions added zero term executions and zero positive examples. The durable lookup examined one matching record for each present key and zero records for the absent key, with zero unrelated records examined. Throughput is specific to this hosted CPU run. [Phase 10 benchmark log](https://github.com/grugnog/oeis-learn/actions/runs/47997151084).

Submitting a cached pass or deterministic failure should add zero executions for the reused stage and zero duplicate training examples. Changing an input that determines that stage’s result, such as a visible fitting subset or the frozen audit policy, must cause fresh work. An interrupted check and an unavailable or conflicting source must permit a healthy retry.

## Historical proposal experiment

The original two-arm commands and fixtures are available in the
[Spec 003 checkout](https://github.com/grugnog/oeis-learn/blob/45ec8bf9c5835defeb6cf5ae3cc2999736ffa7d8/specs/003-requalify-discoveries/quickstart.md).
Current training uses one independent draw per usable visit.

## Phase 8 — Validate on the ROCm workstation

Run from the CPU-validated checkout using the pinned catalog and a completed source generation.

```bash
scripts/validate-requalification-hip.sh --catalog "$CATALOG" --source "$SOURCE" \
  --generation "$GEN" --output "$OUT" --run-seconds "$RUN_SECONDS"
```

The command uses rootless Podman and the same render-node and worker settings as `scripts/run-hip.sh`.
Set `OEIS_RENDER_NODE` for a device other than `/dev/dri/renderD128`. Set `OEIS_HIP_IMAGE` to use an
existing image that matches the checkout. Supply a closed source state with its writer lock file and
checkpointed SQLite archive. The source and catalog are mounted read-only. The output
directory contains the rebuild, a disposable HIP continuation, stage logs and `summary.json`.
Rerun with the same inputs to reuse completed stages. A failed continuation restarts
from the checked checkpoint and preserves its interrupted state for inspection.
Use `--rules` for a rule subset and repeat `--watch-entry` to select IDs for replay.

To stop and resume a compatible unpublished journal:

```bash
scripts/validate-requalification-hip.sh --stop-rebuild "$OUT"
scripts/validate-requalification-hip.sh --resume-from "$OUT" --rebuild-workers 8
```

The writer commits each batch. Resume verifies the source digest, destination and
evaluator identity before continuing; the number of CPU evaluators can change.

Large conversions store an individually queryable disposition and original generation for
each input in the published archive's `rebuild_inputs` table. Destination reports inline
the rows only for inventories of up to 1,024 originals. If more than 1,024 inputs remain
unresolved, the handoff writes each ID, entry and reason to `unresolved-inputs.jsonl` and
records its count and path in `summary.json`.

The handoff replays the selected representatives and checks first-draw parity on HIP
for both CPU- and HIP-origin checkpoints. It then trains a disposable copy, verifies
a later checkpoint, and exercises an optimizer update and reopen on its HIP fixture.

```bash
python -m pytest -q tests/test_random_proposals.py tests/test_requalification_handoff.py tests/test_rebuild_cli.py
```

## Continue training from the generation-105 clean state

From branch `003-requalify-discoveries-spec` on lab, run the following. The wrapper builds or reuses an image labeled with the checked-out commit. It mounts the corpus, original state and completed rebuild read-only. The default output root is `$HOME/oeis-clean-105`. Set `OEIS_CLEAN_ROOT` before the first command if a larger volume is needed.

```bash
git pull --ff-only
export OEIS_REQUALIFICATION="$HOME/oeis-requalification-003-gen-105"
export OEIS_CLEAN_ROOT="$HOME/oeis-clean-105"
export OEIS_ORIGINAL="$HOME/oeis-state.old"
export OEIS_CANARY_MANIFEST=configs/generation-105-canary.json
bash scripts/clean-state-hip.sh --dry-run
bash scripts/clean-state-hip.sh
bash scripts/clean-state-hip.sh --verify-only
bash scripts/clean-state-hip.sh --canary
```

Read progress in another terminal with `watch -n 30 cat "$HOME/oeis-clean-105/.oeis-state.cleaning/progress.json"`. Rerun the conversion command with the same paths after a stop. The source checkpoint is generation 1 of `$HOME/oeis-requalification-003-gen-105/rebuilt`, derived from generation 105 of `$HOME/oeis-state`. Keep the completed rebuild and its journal until acceptance. The importer uses the journal's original pin if generation 105 has since rotated. Dry-run sizes use the source's on-disk size as a reference. Allow space for both snapshots, the growing active archive, WAL, and the disposable canary copy on filesystems without reflinks.

The converter writes `oeis-state/conversion.receipt.json` and archives into `history/{original,qualified}`. Canary execution verifies the original generation-105 counts and both watched entries, performs one HIP optimizer update on a disposable copy, reopens it and writes `canary.receipt.json`. Keep both receipts. The conversion receipt reports changes to previously tied winners, actual active and historical bytes, observed peak workspace bytes, and full checkpoint recovery seconds. The current workstation keeps the checked training state at `~/oeis-state`. Its launcher uses these paths.

```bash
export OEIS_RUN="$HOME/oeis-state"
export OEIS_HISTORY_DIR="$HOME/oeis-state.history"
export OEIS_CONVERSION_HISTORY="$HOME/oeis-clean-105/history"
bash scripts/run-hip.sh --detach
```

The HIP launcher, trace script and new validation runs default to 12 check workers.
At most eight cross-target checks can be pending at once, leaving at least four workers
available for visible scoring and direct qualification. Set `OEIS_CHECK_WORKERS=8` to
reproduce the previous pool size. A validation run resumed with `--resume-from` keeps
its recorded settings. The rebuild worker count is independent.

For a running trainer, send `podman kill --signal INT "${OEIS_CONTAINER:-oeis-discovery}"`
and wait for the final save and container exit. Relaunch with the same `OEIS_RUN` and
history paths. Check `check_workers` in the first training progress record and compare
proposals per second after recovery.

Use `bash scripts/run-hip.sh --monitor` to attach to a running container. The monitor reads
`qualified_entries_by_band` from the training log. It shows distinct qualified sequence IDs
and their hourly rates for 20–99, 100–999 and 1,000–10,001 matched terms. Partial audit
results contribute to the separate `qualification_bands` histogram.

| Monitor row | What earns one count for an OEIS ID |
|---|---|
| **Full matches** | A single program matched every available published pair in the pinned listing, up to 10,001. This includes listings with fewer than 20 terms and entries where only the main listing is available. A missing referenced b-file, a source conflict or a partial match cannot establish full coverage. |
| **Possible extensions** | The same program earned a full match on fewer than 10,001 published terms and returned an integer at the next unpublished index. The audit records that index and the predicted value. |

For a 234-term listing starting at index 1, matching through index 234 earns a full match.
Producing an integer at index 235 earns a possible extension too. With a listing starting
at zero the first unpublished index would be 234. At 10,001 or more published terms, only
the full match is available. Each ID contributes at most once to each row, even if programs
predict different values. Predictions have no effect on training eligibility or catalog match counts.

For published qualification the pinned b-file is authoritative when present. The checker
uses the main listing when the entry has no b-file. The probe also checks for published
main-entry indices absent from a shorter b-file before it can record a prediction.
It uses the selected frozen executable, guest and limits and tries the successor of
a consecutive listing unless the catalog marks it finite or complete. A sparse listing needs
an explicitly documented infinite integer domain. When a program fails at the extra index,
its published full match still counts.

The training log and saved summary expose `full_matches` and `possible_extensions`. At
checkpoint reopen the learner recovers full matches from archived audits in the existing
recovery pass. Earlier audits have no saved predictions. They can earn a possible extension
on a later audit. A monitor attached to an older learner displays a dash for missing counters.

List the bound programs with a saved prediction for one entry in the running container.

```bash
podman exec oeis-discovery oeis-learn list programs --state /state \
  --entry A055642 --category possible-extension --format jsonl
```

For tier filters, multiple IDs and bulk exports, see the [README](../../README.md#list-solved-sequences-and-programs).

The first training progress report after each clean checkpoint reopen includes
`archive_recovery_seconds`. Its wall-clock seconds sum to `recovery_seconds.archive_examples`.
`sqlite_read` covers preparing and stepping the audit query, including SQLite's JSON
reconstruction. `json_decode` measures Python decoding. `index_validation` measures walking
the saved indices in order, once per distinct verdict used by the recovered audits.
`archive_index_checks.walked` counts these walks and `archive_index_checks.reused`
counts subsequent audits sharing a checked verdict during this reopen. Each audit still
checks its digest, visible prompt and other qualification evidence. `digests` covers canonical serialization and hashing of audits
and representative evidence. `training_pool` covers tallying outcomes and selecting examples.
`membership`, `assets` and `metadata_checks` cover provenance, rule and guest lookup,
and the remaining qualification and tag checks. `other` covers the rest of archive activation,
including cleanup. These timings are collected during ordinary startup.

After the first report, read the breakdown from the latest training log on lab.

```bash
python3 - <<'PY'
import json
from pathlib import Path

logs = Path.home() / "oeis-state/progress"
latest = max(logs.glob("*.jsonl"), key=lambda path: path.stat().st_mtime_ns)
with latest.open() as stream:
    report = json.loads(next(stream))
print(json.dumps(report["archive_recovery_seconds"], indent=2))
print(report["archive_index_checks"])
PY
```

The launcher mounts new lineage under `oeis-state.history` and can mount the separate converted history for historical queries. To roll back, stop the clean run and select the preserved source or rebuilt directory with its matching code and image. Each destination has its own generation history.

The synthetic writer benchmark is reproducible with `python scripts/benchmark-clean-state.py`. One scratch run wrote 50,000 events in batches of 128. The input represented 1,248,088,890 bytes with a 65,536-byte SQLite value limit. The active database used 24,158,208 bytes, history used 20,480 bytes, and peak combined disk use was 26,203,504 bytes (2,024,816 temporary bytes above the final total). Peak resident memory was 23,996 KiB. Throughput was 5,575.6 events/s. Opening a new SQLite connection and looking up an entry took 0.00085 s using `clean_event_entry` without a temporary sort. These figures describe the repeated-program fixture. Generation-105 conversion also copies and checksums the original snapshots, validates their evidence and restores the full learner.
