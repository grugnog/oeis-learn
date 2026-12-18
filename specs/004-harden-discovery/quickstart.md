# Validate Spec 004

[Plan](plan.md) · [Data model](data-model.md) · [Operator contract](contracts/operator.md) · [Measurements](contracts/measurements.md)

Use CPU for installation, studies and fault tests. Keep all data outside Git.
The [short rehearsal](results.md#t213--combined-hip-return),
[stopped build](workstation-results.md#stopped-maintenance-review) and
[approved switch](workstation-results.md#t233--approved-selection) passed.
The [T234 review](workstation-results.md#hip-return) passed on HIP and the
operator approved the [full cleanup list](workstation-results.md#proposed-cleanup-list).

## Apply the approved cleanup

**This permanently retires full pre-switch training rollback** when the
old installations pass their checks. Keep the trainer stopped at the reviewed
G3, leave the GPU idle and allow about 82 GiB of free space. Leave the
earlier receipts and `retirement/review.zip` intact. Run once from the usual
HIP Git checkout. Allow roughly 20–35 minutes, depending on disk speed.

```bash
rev=9827806d4710fa952aeea220742d8204a745309e && git fetch origin 004-harden-discovery && git show "$rev:scripts/retire-004-hip.sh" | OEIS_004_REVISION="$rev" bash
```

1. The command locks the launcher and stopped writer, authenticates the
   reviews and checks G3, the preserved models, lineage, compressed history
   and historical replay on a private copy using the installed image.
2. It checks the eleven directory identities and compares historical data
   to the preserved blocks. Before deleting a data directory, it saves and
   verifies its logs, diagnostics and ZIPs with SHA-256 manifests under
   `~/oeis-state/records/retired-004/`.
3. It rechecks each item, skips changed or busy candidates, and reports
   exceptions. It unlinks the two obsolete aliases only after retiring
   their targets. Only the approved unused test image is eligible.
   Keep the untagged active image and the `:hip` tag. Never prune globally.
4. A fresh copy of the surviving G3 must reopen, score and replay the
   current audit. The command checks the preserved records again, reports
   the net free space change and discards its private copies. It does
   not train, advance the live publication or start the launcher.

Keep training stopped for review. Return **only**
`~/oeis-004-maintenance-54dec8c45bf0/cleanup/cleanup.zip`, including on
failure if produced. A completed run returns the saved report on repeat.
An interrupted cleanup with a partial `cleanup/actions.json` cannot restart
automatically. Preserve the journal and any quarantined paths for inspection.
Do not repeat the inventory command below.

## Verify the installation and inventory cleanup

This records the completed review. **Do not rerun it for cleanup.** A
repeat replaces the ZIP that identifies the reviewed directories. It ran
in the HIP repository with the trainer stopped and GPU idle using the
installed T232 image. The initial space check includes the active
copies, room for the larger of historical replay or a normal save, and
16 GiB of headroom. At G3, plan for about 82 GiB free.

```bash
rev=3cd881831e55e39c5d672542eda60309abe9946f && git fetch origin 004-harden-discovery && git show "$rev:scripts/review-004-retirement-hip.sh" | OEIS_004_REVISION="$rev" bash
```

Keep `~/oeis-004-maintenance-54dec8c45bf0/retirement/review.zip` and
the separate parent and `switch/` reviews intact.

1. The command locks the launcher and stopped writer. It authenticates the
   build and switch receipts, copies the selected archive, lineage, active
   scoring files and two recovery checkpoints, and starts with a fresh
   search cache. The verification containers cannot see the rollback trees.
2. It scores the preserved models, checks the two checkpoints, lists a
   qualified program, checks rebuilt lineage and verifies every compressed
   history block. It restores just the predecessor archive and its lineage
   for a replay of the A361374 rejection at G46.
3. Automatic workers perform a normal discovery update on the copy.
   A fresh process must recover the exact save and replay a current audit.
   The host checks that the selected publication and retained files stayed
   unchanged. Only the command's own temporary copies are discarded.
4. Review `summary.json`, `inventory.json` and the three stage logs.
   Path estimates use allocated file blocks. Shared files, protected paths
   and image layer sizes are excluded from the total. A blocked review
   proposes nothing. This command has no deletion mode. Keep the trainer
   stopped through review to avoid invalidating the evidence.

## Resume the selected installation

Use the installed launcher from any working directory on the HIP host.
The first command starts continuous training. The second follows the monitor.

```bash
~/oeis-state/operations/scripts/run-hip.sh --detach
~/oeis-state/operations/scripts/run-hip.sh --monitor
```

The launcher reads the selected image, writable history and catalog from
`~/oeis-state/launch.json`. Automatic workers are the default. The updated
repository launcher also recognizes this file. Keep the maintenance work
directory and any exceptions reported by T234.

## Switch the stopped installation

The command below records the completed T233 operation. **Do not repeat
the switch or build to resume training.** This revision was specific to
the approved G84 and T232 output. It ran with the writer stopped and the
device idle, reusing the original image.

```bash
rev=3d531ab3ee0b652d171edb742b5eeecaa6d3a982 && git fetch origin 004-harden-discovery && git show "$rev:scripts/switch-004-hip.sh" | OEIS_004_REVISION="$rev" bash
```

The reviewed ZIP is `~/oeis-004-maintenance-54dec8c45bf0/switch/review.zip`.
Leave the earlier ZIP in the parent directory intact.

1. Under the launch and writer locks, the operator checks the approved ZIP,
   pinned image, both heads, checkpoint bytes, G84 archive and lineage, G2
   training block, every rebuilt history reference and the retained weights.
   It inventories older files under `oeis-clean-105/history/original` and
   `oeis-state.old` read-only. Missing proof remains a retention issue.
2. Before selection the operator allows an hour for checks and requires
   the T232 save allowance plus 16 GiB free. Linux directory exchange on
   the same filesystem keeps `~/oeis-state` present throughout. It exercises
   a real reverse exchange and verifies G84 again before selecting the
   trained G2. The earlier disposable G3 is excluded.
3. A normal learner with automatic workers releases at least one page,
   updates the model and saves a new G3. A separate process reopens the
   exact publication and replays an audit. Neither needs an old installation.
   The command stops after verification. It consolidates the
   [state tree](../../README.md#workstation-state-layout) without copying
   databases or deleting old installations. Check `left_in_place` for exceptions.
4. If learning fails before publication, the operator restores G84 only
   when both heads are clean and unchanged. A new or uncertain publication
   keeps both installations and blocks the managed launcher. Do not remove
   `switch.pending` or rerun the build. After an interruption the same T233
   command checks pending work and resumes a saved G3 at verification.
   A repeated success returns the original result without another update.

## Stopped maintenance

The command below records the completed T232 run. Its output before T233 is the verified
G2 candidate at `~/oeis-004-maintenance-54dec8c45bf0/active`. G3 was a
disposable restart check. An advance of the existing G84 source invalidates
this candidate for selection.

For a fresh build, complete a clean training save, stop the writer and
leave the HIP device idle. Keep training stopped through review and selection.
Use a persistent terminal in the existing checkout on the workstation.

```bash
rev=54dec8c45bf0350016fcb4d5e312f7e0b311fb80 && git fetch origin 004-harden-discovery && git show "$rev:scripts/maintain-004-hip.sh" | OEIS_004_REVISION="$rev" bash
```

Return **only `~/oeis-004-maintenance-54dec8c45bf0/review.zip`** after the final
message, including on a failure if produced. Keep the work directory, source,
model files and histories. The command holds the stopped writer lock, builds a
separate image, inventories prior runs and mounts the source and catalog
read-only. It never selects the candidate or removes any installation, test,
container image or retained model. Selection and retirement require separate
review. Do not apply the earlier cutover commands to this output.

The launcher defaults to `~/oeis-state`, its adjacent `.history` directory,
`~/oeis-corpus-001` and `/dev/dri/renderD128`. It checks `~/oeis-clean-105/history`
and the earlier histories at `~/oeis-clean-105/oeis-state.history` and
`~/oeis-state.old.history` when present. The overrides are `OEIS_RUN`,
`OEIS_HISTORY_DIR`, `OEIS_CATALOG`, `OEIS_RENDER_NODE`, `OEIS_CONVERSION_HISTORY`
and colon-separated `OEIS_HISTORY_ROOTS`. Duplicate history paths are resolved
once. For another volume, set `OEIS_004_WORK` to a new absolute path outside
all input directories. Use identical settings for resume.

1. The first stage verifies published models, records gaps and compresses
   offline evidence. Model gaps prevent releasing the affected originals.
   The earlier G84 restore alone took about 29 minutes. Allow hours overall.
   A day and 300–400 GB extra are planning targets. Free space, stage time,
   sampled peak allocation and estimates appear regularly. The first 1,024
   winners give a provisional projection. The input mix can change substantially.
2. Every current fitted winner uses all 27 rules at 16M fuel per input and
   64 MiB on each side, with full changed-pair checks and independent
   qualification. The offline evaluator uses up to 12 CPU processes with
   batches of 64. `OEIS_004_WORKERS` sets 1–32 processes. The default free-space
   reserve is 16 GiB, adjustable with `OEIS_004_RESERVE_GIB`. A low-space stop
   preserves committed work. Leave all old data intact for review.
3. Retraining starts from the existing optimizer and learner. The default
   budget is the new representative count in draws, rounded up to a complete
   batch. `OEIS_004_DRAWS` can set a positive budget before starting. Weighted
   sampling can repeat examples. Checkpoints preserve queued discovery and
   training progress. A separate container without the old mounts scores
   preserved models, replays an audit and runs discovery, an update, save and
   reopen on a disposable copy.
4. For interruption, repeat the same command. It rechecks the source, completed
   prefix and training plan, then resumes the last committed batch or saved
   optimizer step. A changed head or incompatible plan needs a fresh directory.
   See the [operator contract](contracts/operator.md#stopped-maintenance) and
   [local checks](#maintenance-checks).

## Short post-G84 rehearsal

Stop the trainer cleanly and leave the HIP device idle until the rehearsal
finishes. From any checkout of this repository on the workstation run the
following command once. It pins both the launcher and the build to the tested
revision. Later commits on the branch cannot change either during the run.

```bash
rev=de88eabf0cd0fffce648b710f32a33f298da2a69 && git fetch origin 004-harden-discovery && git show "$rev:scripts/rehearse-004-hip.sh" | OEIS_004_REVISION="$rev" bash
```

The launcher builds a separate image and verifies its revision by ID.
Defaults are `~/oeis-state`, `~/oeis-corpus-001` and
`/dev/dri/renderD128`. The existing `OEIS_RUN`, `OEIS_CATALOG` and
`OEIS_RENDER_NODE` overrides apply. No history mounts or operator cache actions
are required. The source and catalog are read-only. Allow free space under
`$HOME` for the active database with WAL, visible index, four times the source
bundle size and 2 GiB of headroom, plus the image. A filesystem supporting
reflinks may use much less. The launcher waits up to ten minutes for the writer
lock and releases it as soon as the private copy is pinned.

Allow roughly **40–55 minutes after the build** for a stopped G84-sized source.
This estimate uses the earlier direct read (29–31 minutes), save (4 min 46 s)
and snapshot restart (9 min 34 s). The source size, cache state and time to
finish queued fits can change it. Progress includes phase durations, worker
counts, pair numbers and a heartbeat every 30 seconds.

1. Copy the database and committed WAL, current bundle and available visible index.
   Load and verify the source. Export its compact model before any trial update.
2. Use normal training for one automatic startup, typically 20–90 seconds.
   Start at 2/12/12 on the workstation. Keep 64 proposals per batch, training
   batch size 32, cross-target matching, archive transfer and cap eight.
   Record the chosen split and stop reason. Save once and inspect the new audits.
3. Restart in a fresh process. Compare ordered winners, counters, upcoming draws,
   search state and pending cursors. Require the snapshot path and a completed
   optimizer step. Report launch time including the parity probe and separately
   subtract the probe. Cache residency is uncontrolled.
4. On that same private restart, compare 2/16/12 with the counts chosen in
   step 2. Alternate which goes first across three pairs. Warm the first split
   and each changed split for two seconds and drain the warmup work. Measure
   15 seconds per window plus the final drain.
   Preserve the evolving learner and change only idle workers. No further
   large saves or recoveries are needed.
5. Check that both splits complete the same jobs on fresh copies of a tiny
   two-sequence control. Each trial warms up on 192 proposals and measures
   480 per workload in waves of 96. This separates work equality and direct
   admission latency from the changing workload in step 4.

Upload only the printed `~/oeis-004-rehearsal-*/review.zip`. It includes the
summary, log tail and compact source model when available. An interrupted
stage retains its error and completed measurements. For a build failure the
launcher leaves `build.log` in the printed directory. The temporary training
copy is discarded.
There is no change to live state, history, image tag or launch selection. Use
the previous validated launcher to continue the original run.

**Recovery and storage.** New format-6 saves use the checked training snapshot.
Set `OEIS_TRAINING_SNAPSHOT=0` to skip it and use direct verification or
`OEIS_EXHAUSTIVE_RECOVERY=1` for the independent reference reader. Keep the
pre-upgrade state and image together. Older binaries cannot interpret packed
search parents. The new writable cache is `tested-v2.sqlite` in the live
companion directory. Explicit `OEIS_TESTED_SEED` still permits a read-only seed.
Preserve the former writer's `tested.sqlite` through rollback. Never remove a
file covered by a retained history seal. Retire approved older installations
as complete directories. Any later retirement of a standalone writable
cache needs a stopped, verified replacement and a separate operator decision.

## 1. Set up the checkout

Use Bash at the repository root on Linux with a C/C++ toolchain, Python 3.12 and
rustup. In the prepared cloud checkout run `source .venv/oeis-env.sh`. For a fresh
checkout follow the [CPU workflow](../../.github/workflows/cpu.yml) using Rust 1.100.1
for the historical guest.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
rustup toolchain install 1.100.1 --target wasm32-unknown-unknown
export RUSTUP_TOOLCHAIN=1.100.1
python -m pip install z3-solver==5.4.1.0
export Z3_LIBRARY_PATH_OVERRIDE="$(python -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')"
export LD_LIBRARY_PATH="$Z3_LIBRARY_PATH_OVERRIDE${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export OMP_NUM_THREADS=1
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install -e '.[test]'
```

## 2. Establish the CPU baseline

```bash
oeis-learn --help
cargo test --locked -p oeis-core --test simplification --test comparison \
  --test runtime_contract --test qualification
python -m pytest -q -m 'not hip' tests/test_requalification_handoff.py \
  tests/test_list_solutions.py tests/test_cross_target.py tests/test_tested_cache.py \
  tests/test_strategy_attribution.py tests/test_learning.py
python -m pytest -q -m 'not hip' \
  tests/test_requalification.py::test_binding_scoped_rewrite_and_finite_comparison \
  tests/test_requalification.py::test_counterexample_selects_original_after_independent_comparison \
  tests/test_requalification.py::test_resource_improvement_earns_independent_qualification \
  tests/test_requalification.py::test_conversion_pins_committed_frames_while_source_advances \
  tests/test_requalification.py::test_resume_matches_clean_after_source_advances \
  tests/test_requalification.py::test_comparison_retry_replaces_active_fallback \
  tests/test_requalification.py::test_rebuild_retries_source_failure_and_keeps_first_attempt
```

Expect all tests to pass. The existing fixtures check binding changes, a mismatch
at index 123 followed by a different comparison result at 500, recovery of an integer,
a live WAL pin, resume with changed worker counts, retry and preserved attempts.
Use the full CPU workflow and its isolated wheel check before release.

## 3. Check the G52 inputs

Set `EVIDENCE` to a directory containing the repacked summary, its 19 ZIPs and the
v4 review listed in [the inventory](research.md#evidence-available-before-implementation).
Links to the files suffice. The old nine-part program export has overlapping names.
Use the same shell for the following steps, with ordinary Python assertions enabled.

```bash
export WORK="$(mktemp -d)"
python - "$EVIDENCE" "$WORK" <<'PY'
import hashlib, json, sys, zipfile
from pathlib import Path
from assessment.collector import load_weights
from oeis_learn.learning import compact_weights_digest
root, work = map(Path, sys.argv[1:])
def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
summary = root / "00-summary.json"
assert digest(summary) == "ca8d9621824fa9c70c6ba668b4a104158ebc5e9aab89d5519369b72acfd9736c"
d = json.loads(summary.read_bytes())
assert d["pin_rechecked"] and d["scan"]["complete"] and len(d["files"]) == 19
for row in d["files"]:
    assert digest(root / row["file"]) == row["sha256"], row["file"]
assert digest(root / "OEIS-004-evidence-review-v4.zip") == "1156714fa063370e2a9b8e5a9c71ac6b02c2c6ec6f4cf6e006510fd57e61463e"
model = work / d["model"]["name"]
with zipfile.ZipFile(root / "05-model-001.zip") as z:
    model.write_bytes(z.read(model.name + ".part0001"))
assert digest(model) == d["model"]["sha256"]
_, weights, _ = load_weights(model)
pin = d["pinned"]
assert weights["publication"] == {k: v for k, v in pin.items() if k not in ("bundle", "compact_weights_sha256")}
assert compact_weights_digest(weights) == pin["compact_weights_sha256"]
print("19 parts, review and model verified", pin["run_id"], pin["generation"], pin["model_version"])
PY
```

Expect run `07e09abfbd8a4aa0ad6df4ef88d59a11`, G52, model 11,770,606. This verifies
weights for CPU evaluation. Continuation requires the full save and history.

Build the historical guest separately. Dependency source paths affect the binary.
The following Cargo path remap reproduced the recorded bytes in the cloud checkout.

```bash
export CARGO_HOME="${CARGO_HOME:-$HOME/.cargo}"
RUSTFLAGS="--remap-path-prefix=$CARGO_HOME=/opt/cargo" \
  cargo build --locked --release -p oeis-bigint-guest --target wasm32-unknown-unknown \
  --target-dir "$PWD/target/guest-g52"
export GUEST="$PWD/target/guest-g52/wasm32-unknown-unknown/release/oeis_bigint_guest.wasm"
printf '%s  %s\n' dde6818c7583bf75e0508c6c43327c37e98da1b1f8d1acf80db34d9ede6cadc6 "$GUEST" | sha256sum -c -
```

Require `OK`. Stop historical replay on a hash mismatch. Keep the ordinary installed
guest available for current-code tests.

## 4. Acceptance runs after implementation

Use fresh output directories on disposable storage. Follow the [measured
results](results.md) for each command's coverage and outstanding inputs.

### Reconcile, replay and measure on CPU

```bash
study=(python scripts/discovery-study.py)
inputs=(--evidence "$EVIDENCE" --seed 4052)
"${study[@]}" inventory "${inputs[@]}" --output "$WORK/inventory"
"${study[@]}" windows "${inputs[@]}" --output "$WORK/windows"
"${study[@]}" replay "${inputs[@]}" --guest "$GUEST" --output "$WORK/replay"
"${study[@]}" ranking "${inputs[@]}" --output "$WORK/ranking"
```

Expect 1,327 referenced events and 1,266 verified records. Count eight interruptions
without references. Check the G34–52 denominators and rates. Expect 574 historical
rejections across 494 bound pairs and 277 IDs, with 571 integer losses and three
changed invalid operations. Check the 140 aligned long entries and two known to lack
`easy`. Keep supplied summaries separate from recomputed magnitudes.
See the [results and control costs](results.md#t071t080--studies-10-and-12--g52-rankings).
Rerun `ranking` with `--catalog "$CATALOG"` and a fresh output directory to
check the pinned keyword inventory and compare both audit selections.

For a separate prospective evaluation, add `--panel forecasts.jsonl`. Provide
one row per independent forecast with `entry`, `family`, `source` set to
`frozen`, `prefix`, `suffix`, `forecast` (integer arrays or decimal strings,
null forecast for abstention), `frozen_at` and `published_at` as UTC Unix seconds,
and `new_terms_only` true only for previously unpublished terms. Verify the
dated forecasts and family assignments before assembling this panel. The tool
requires one stable family per OEIS ID and distinct forecast identities
(`forecast_id` if supplied, otherwise entry and prefix length). Later windows
must include the earlier published terms in their prefix and freeze no
earlier than that publication. Duplicate, overlapping or conflicting windows
block uncertainty estimates and lift. Family assignments still need review. Do not construct this panel by
splitting retrospective full matches. For a controlled prefix-only experiment
use `assessment.ranking_study.prediction` with a callback that reruns selection,
generation, fitting and ranking and returns their trace plus the forecast.
Report exact suffix hits including failures and abstentions, with 2,000 paired
family bootstrap resamples. Withhold lift below six families or if any control's
95% interval includes zero or favors the control.

For complete checks set `CATALOG` to an authenticated local snapshot of
`57bbd254e161585873f56950ff19ba6dc4aeb66c`. If necessary follow
[the catalog instructions](../../README.md#building-a-catalog) with that revision.
Supply study-specific JSONL files in `PANELS` and the original runtime limits.
For the timing trial freeze 1,000 representative originals with authenticated
terms in `round.jsonl`, reserve disjoint structures and allocate four CPU cores.
Record missing strata if only the selected G52 extract is available.

```bash
for name in round rates encoder recipients
do
  "${study[@]}" "$name" "${inputs[@]}" --catalog "$CATALOG" --guest "$GUEST" \
    --panel "$PANELS/$name.jsonl" --output "$WORK/full-$name"
done
```

Check both A000004 originals over all 1,001 published positions and cover SC-001–003.
Expect full qualification even at experimental 0%, no cache leakage across rates,
identical recipient results and preserved direct progress. Compare complete round time
to 600 seconds with preparation shown separately. Report missing inputs as open.
With G52 alone measure reliance and leave adaptation open.

### Compare shorter writer programs on CPU

Run from the repository root with the verified `EVIDENCE` and `GUEST` from
section 3. Leave `T093` on its validated checkout. This procedure reads the
archived data and writes to a fresh directory outside the checkout. It needs
neither a running model nor a new workstation upload.

Use an absolute scratch directory for `WORK`. To reuse the previous
[exploration](experiments/simplifier/README.md#reproduce), set `EXP` to
the directory holding `cat/` and `manifest.jsonl`. When `EXP` is unset
the command reconstructs them from the uploads. The current study uses the
native extension and needs neither `wasm-opt` nor the isolated egg executable.
The pinned manifest excludes all 7,660 previous starts including the 711
reserved ones. Group new raw and v4-normalized forms together across fits.

```bash
set -euo pipefail
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
export REPO="$PWD" EVIDENCE="$(realpath "$EVIDENCE")"
P12=$(mktemp -d "$WORK/phase12.XXXXXX")
if [[ -z ${EXP:-} ]]; then
  EXP=$(mktemp -d "$WORK/exclusions.XXXXXX")
  (cd "$EXP" && PYTHONPATH="$REPO" python -u \
    "$REPO/specs/004-harden-discovery/experiments/simplifier/freeze.py")
fi
common=(--evidence "$EVIDENCE" --catalog "$EXP/cat" --manifest "$EXP/manifest.jsonl")
python -m assessment.structural_panel "${common[@]}" --output "$P12/panel.jsonl"
printf '%s  %s\n' 5a7af567198513ab80cf4ef0a3e418e97f4777c25566901a4b563b9ec341b9ec \
    "$P12/panel.jsonl" | sha256sum -c -
families=loop-liveness,empty-loop,empty-branch,typed-default,control-small,range-proof,literal-neutral,cancel-pair,factor-product,bounded-terms,copy-leaf,redundant-set,sink-once
for split in history originals evaluation held_back timing
do
  python -u -m assessment.structural_report "${common[@]}" --guest "$GUEST" \
    --panel "$P12/panel.jsonl" --families "$families" --split "$split" \
    --output "$P12/$split"
done
```

The panel builder prints archive counts. Expect 3,122,178 scanned rows and
230 / 259 fresh examples. The report prints progress every ten examples and
writes a `result.json` per directory. The two fresh passes took about four
minutes each on the study host. Timing uses Linux process memory and three
alternating pairs of fresh workers. Give both arms the same CPU allocation.
Detailed [results](results.md#t159t198--native-structural-trials) and
[measurement fields](contracts/measurements.md#phase-12-output-files)
distinguish full comparisons, historical first indices and proxy draws.
To repeat the earlier v4 diagnostic, use a fresh output directory and
`--families loop-liveness,empty-loop,empty-branch,typed-default,control-literal`.
The last switch is quarantined.

For the separate historical round control, build the A000004 `catalog/`
and `panel` in `EXP` with the
[T112 reconstruction](experiments/simplifier/README.md#reproduce).
Run that reconstruction in `EXP` with `PYTHONPATH="$REPO/tests:$REPO"`
and the inventory result under `EXP/inventory/`. If needed, create it with
`python scripts/discovery-study.py inventory --evidence "$EVIDENCE" --output "$EXP/inventory"`
from the repository root. This exercises the normal
ranked-round path on audit origins, separate from the export matrix.

```bash
python scripts/discovery-study.py round --structural --seed 4052 \
  --evidence "$EVIDENCE" --guest "$GUEST" --catalog "$EXP/catalog" \
  --panel "$EXP/panel" --families "$families" --draw-budget 256 \
  --output "$P12/control"
cargo test --locked -p oeis-core --test simplification --test comparison
python -m pytest -q -m 'not hip' tests/test_rewrite_study.py tests/test_g52_qualification.py \
  tests/test_comparison_rates.py tests/test_requalification.py tests/test_tested_cache.py
```

The control stays flat on evaluation. Liveness reduces the held-back
total from 6,912 to 2,816. No family advances. A future observed panel
requires authentic origin receipts, draw ordinals and stateful membership.
Do not manufacture receipts to pass the gate. See the
[upstream sources and licenses](../../THIRD_PARTY_NOTICES.md).

### Run G52 encoder masks on CPU

Use the existing verified evidence directory and historical guest. The default
uses sampled training representatives. It recovers a temporary subset of the
original b-files locally and excludes every source without an exact archived
SHA-256 match. The exclusions are listed in `coverage.missing_sources`.

```bash
python scripts/discovery-study.py encoder --evidence "$EVIDENCE" --guest "$GUEST" \
  --seed 4052 --output "$WORK/encoder-g52"
```

Expect 25 IDs, the intact model and 17 masks, two seed panels and 1,800
draws. `panel.jsonl` records the fixed inputs. `observations.jsonl` contains the
draws, fits and qualification outcomes. `families.jsonl` breaks down counts
and costs by family. `result.json` includes the cohort totals, paired differences
and gaps. A null cohort means no observations. See the
[design and limitations](results.md#t083t087--frozen-writer-study-design).

To add an earlier comparison, supply `--from-generation 34 --baseline-model
/path/to/model-00000034.pt` with the corresponding compact CPU model and a
new output directory. For another opening save, adjust both values. The
publication must match the same run's saved receipt in `01-context-001.zip`,
including the checkpoint and tensor digests. Missing weights leave adaptation
open. Mismatched weights fail the check. The earlier writer runs intact only.

Use `--catalog "$CATALOG"` to check the sampled IDs on the full pinned
inventory. To supply separate cases add `--panel "$PANELS/encoder.jsonl"`.
Provide one JSON object per distinct ID with these fields.

| Field | Meaning |
| --- | --- |
| `entry`, `family` | OEIS ID and a fixed family name |
| `prompt_digest` | SHA-256 hex of the visible `CatalogReader.prompt` object serialized by `qualification.encode` |
| `source_id` | The published b-file's `sha256:` identity from `qualification_window` |
| `budgets` | Nonempty array of integer token limits from 4 through 128, one per draw |
| `structure`, `original_structure`, `audit_id` | Optional reference target, pre-rewrite target and provenance for token and shortening comparisons |
| `history` | Optional family membership evidence below. Any supplied `exposure` must agree with the derived cohort. |

Include one consistent `history` per family. Supply `run_id`, `reference`
to the source membership ledger, `members` including relatives outside the
panel, `trained` pairs of generation and ID (zero for pre-conversion),
`through` for the last completely covered generation, and
`preconversion_complete`. Verify this ledger and the family definitions
before use. The evaluator trusts those completeness declarations and
cross-checks positive membership against all exported representatives.
A sample alone cannot demonstrate absence. Use an empty history only by
omitting the field. Keep all study outputs outside live state.

### Measure recipient reuse and compare worker splits

Use a completed assessment capture from a run with cross-target matching.
The first 128 direct or hit-bearing probes fit within a separate approximate
1 MiB panel budget inside the existing assessment limits. The writer emits
only the contiguous prefix with dispatched jobs. Check `status.json` for the
count of undispatched rows. The separate `hits.jsonl` is a sampled diagnostic.
Use matching catalog data and the installed guest for a current capture.
For a G52 panel also supply `--evidence "$EVIDENCE" --guest "$GUEST"`.

```bash
python scripts/discovery-study.py recipients --catalog "$CATALOG" \
  --panel "$CAPTURE/recipients.jsonl" --output "$WORK/recipients"
python scripts/discovery-study.py workers --run-seconds 240 --output "$WORK/workers"
python scripts/monitor-progress.py --workers "$WORK/workers/result.json"
```

The CPU worker command creates a temporary publication and needs no workstation
input. The arm budget sets a fixed count for **each** of the three streams,
eight proposals per four seconds of budget, rounded down to a multiple of
eight and bounded to 8–8,192. A 240-second arm gets 480 per stream. Reserve
time for six fresh copies, their startup, one save each and their reopen.
Use new output directories. Inspect `settings.json`, raw arm JSON and
`result.json`. The [CPU results](results.md#t068t070--study-8-on-matched-cpu-work)
explain the limits of this artificial panel.

Use `OEIS_PHASE_TIMING=1` and `OEIS_HANDOFF_METRICS=1` for optional live
pool measurements. Each measures queue entry to start, native service and
reply collection separately. Wait and service percentiles retain up to
4,096 recent samples. Aggregate process RSS is sampled and can count shared
pages more than once. The candidate command below enables these diagnostics,
freezes the same trial rules in `worker-settings.json` and checks the actual
device on disposable clones. Read the paired medians, latency and resource
limits and pool failures with the same monitor command using
`--workers "$REVIEW/summary.json"`. No extra workstation command or upload is
needed to collect the worker measurements.

### Automatic worker counts

The CLI and HIP wrapper default to automatic startup sizing. To retain the
workstation split of 2 fast, 16 solver and 12 check workers, set
`OEIS_AUTO_WORKERS=0`. The CLI has `--no-auto-workers`. Any explicit count
also selects fixed sizing. Unset `OEIS_FAST_WORKERS`, `OEIS_SOLVER_WORKERS`
and `OEIS_CHECK_WORKERS` to resume automatic sizing. Explicitly requesting
automatic mode together with a count is an error.

The workstation starts at 2/12/12. Each five-second window records the
time spent on jobs, the wait before dispatch, and available CPU and memory.
Sustained pressure can add one process. A new process gets a full warmup
window. The controller stops at the budget, after three quiet windows,
at the first observation reaching 90 seconds, or on a failed launch.
The [measurement contract](contracts/measurements.md#studies-58--recovery-storage-and-workers)
gives the exact thresholds. Inspect `worker_scaling` in progress or saved
status for the split, observations and stop reason. The monitor shows the split
and elapsed startup time. A restart takes a fresh measurement. To return to
fixed counts, omit the option on the next launch.

For a local comparison, run from the repository root with an unused output
path and the CPU test environment. Allow about ten minutes on four CPUs.

```bash
OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 python -m assessment.worker_scale --output "$WORK/worker-scale.json"
```

This creates a disposable two-sequence catalog and runs three alternating
pairs. Each arm trains for at least 40 seconds and waits for any growth to
finish. It drains the warmup, measures 20 seconds of ordinary training plus
the final drain, and records proposals and optimizer steps separately.
Training paths can diverge. For a controlled check, each arm then uses
its settled counts on a fresh copy of the same checkpoint. After 192 warmup
proposals it processes 960 proposals per workload in fixed waves of 96.
Compare the outcome hashes, direct admission p95, RSS and per-stream rates.
The replay includes one optimizer step per wave, so its two rates are linked.
The ordinary training window measures how the optimizer actually keeps up.

The [combined rehearsal](#short-post-g84-rehearsal) uses shorter workstation
windows and a single calibration. Inspect `worker_study.pairs` in `summary.json`
for individual rates, drain time, queue depths, GPU samples when available,
new failures and timeout receipts. Each replay retains the per-wave outcome
digests. Use `worker_study.summary` for the paired ratios and guards. Check
for median proposal and optimizer rates at least 95% of fixed, direct
admission p95 and peak RSS at most 105% of fixed, equivalent work and clean
drains. A completed run can still miss the thresholds. Read the individual
windows and startup report before drawing conclusions. Fixed launches
remain the default.

### Withdraw a suspect rewrite

Stop use of the affected run for training and donor selection. Keep its save,
learner, history and policy intact for diagnosis. Prepare a separate candidate
with one or more implicated rule names. Use a new destination for each policy.

```bash
oeis-learn requalify --catalog "$CATALOG" --state "$SOURCE" --clean \
  --destination "$WORK/repaired" --history "$WORK/repaired-history" \
  --withdraw-rule add-zero
```

Repeat `--withdraw-rule` for each suspect rule, including previously disabled
rules. The conservative exposure list in `$WORK/.repaired.requalify/withdrawal.jsonl`
includes **every** original, including unchecked and missing traces. Its count
and digest appear in the report. Inspect `jq -c '{input,active_audit,representative,donor,attempts}' "$WORK/.repaired.requalify/withdrawal.jsonl"`.
Each row identifies the active audit and the preferred binding and donor
reference for its source template. The attempts array retains earlier
versions, traces and comparison coverage. Null means unknown. Count rows
for originals and sum array lengths for attempts. The rebuild qualifies the original programs
with rewriting off. Only settled, eligible winners enter the new training
and donor pools. Missing originals prevent publication. Keep the old run idle
while repairing dependencies. Repeat the same command to resume.

The replacement checkpoint records the disabled rules and rewrite version.
Subsequent direct and recipient admissions use the remaining defaults with
full comparisons, including requeued fits and exact cache hits. A version
change requires a fresh policy review. Inspect the exposure list and the
independent continuation checks before considering authorized maintenance.
This command never switches a running trainer.

### Validate a disposable advancing archive

Run the [complete fixture](../../tests/test_rebuild_advance.py#L290) on CPU.

```bash
python -m pytest -q tests/test_rebuild_advance.py::test_advancing_quickstart_and_next_draws
```

For the equivalent manual sequence, begin with only the first completed
publication in the disposable format-6 `SOURCE`. Use its matching
`FIXTURE_CATALOG`, a new `WORK` directory and the G1 history remounted at
`EARLIER`. Pin G1 **while its checkpoint still exists**.

```bash
rebuild=(oeis-learn requalify --catalog "$FIXTURE_CATALOG" --state "$SOURCE" --history-root "$EARLIER")
target=(--destination "$WORK/candidate" --clean --history "$WORK/history")
"${rebuild[@]}" --report-only --generation 1
"${rebuild[@]}" "${target[@]}" --generation 1
```

Retain `$WORK/.candidate.requalify`, the destination and its history.
Restore the fixture's G1 history to the normal writable location, publish
G2, admit the stronger binding, train once and publish G3. The test fixture's
`advance(train=True)` performs these steps. A fresh G1 pin now fails with
`missing retained checkpoint for generation 1`. The existing journal can
still resume from its private snapshot. Advance explicitly only after resume.

```bash
"${rebuild[@]}" "${target[@]}" --generation 1 --rebuild-workers 2
"${rebuild[@]}" "${target[@]}" --advance-to 3
oeis-learn status --state "$WORK/candidate"
```

All `--report-only` results above 1,024 originals stream in input ID order
to a private JSONL file. Read `details.path`, `details.count` and
`details.sha256` in the returned summary. Supply `--details-file "$WORK/inputs.jsonl"`
to choose a new path, including for small reports. The same threshold
applies to samples and single-entry queries. Smaller results stay inline.
Temporary reports belong to the caller and may be removed after review.

For an incomplete clean rebuild, read the last stderr JSON record. Large
runs give the path, count and SHA-256 in `affected`. Inspect the file with
`jq -c 'select(.retry_required) | {entry,input,history_ref,cause,detail}' "$FILE"`.
Restore missing or corrupt history, release a busy writer or correct the
worker fault. Repeat the same command against the same destination. Progress
lines are separate from this evidence. No incomplete replacement is selected.

Use the study’s chosen `--rebuild-workers N` for preparation and the final
delta. Add `--exhaustive` to both `requalify` and maintenance `select` if the
exhaustive arm wins. It bypasses the tested cache for new evaluations.
Use a fresh destination for an independent exhaustive comparison.

Expect ordinary resume to retain G1. Compare the advance with exhaustive G3 evaluation
and verify the stronger binding, latest model and optimizer, next random draws, parents
and pending work. Repeat the conversion. In the four-input SC-004 fixture expect two
settled, one pending comparison and two unresolved. Repair the unresolved cases before
publication. Replaying the pending retry must update membership once.

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip'
```

Include fault injection for changed source, missing history, fingerprint collision,
corruption with preserved timestamps, disk exhaustion and publication interruption.
Restore the verified predecessor or fail before learning. Force a later save, unrelated
run, failed continuation and expired pause separately. Each must withhold selection
and leave the final source usable. Interrupt the CPU handoff rehearsal and repeat it
once. Expect no repeat of validated stages and zero uploads.

### Measure cache storage on copies

Run `python scripts/benchmark-clean-state.py --storage --fixture --events 100 --repeats 3`.
DuckDB is optional and only used to read a fixed Parquet export. For cache
comparisons on a stopped checkpointed copy replace `--fixture --events 100`
with `--catalog C --state S --cache H/tested.sqlite`. Only the generated
fixture submits work for the two growth inventories. Use `saved_inventory`
and `growth` in `assessment/storage_study.py` for matched production copies.
Report simultaneous scratch separately and treat volume residuals as uncertain.

### Compare recovery readers on disposable copies

Run the CPU rehearsal from the repository root.

```bash
python scripts/benchmark-clean-state.py --recovery --fixture --events 10000 \
  --repeats 3 > recovery.json
```

For a complete stopped format-6 copy, replace `--fixture --events 10000` with
`--catalog "$CATALOG" --state "$COPY"`. Allow scratch space for a database
backup, a copy of the visible index, the input bundle and one new save.
The study holds a shared input lock, uses a fresh temporary directory per
trial and refuses an active writer.
The device defaults to CPU. Keep HIP measurement with the combined idle-window
validation.

Each trial records launch through optimizer completion, the save, the gap
between updates and stage intervals. Check `medians_ms` and the cache records.
An incomplete set of verified cold or warm trials leaves that median absent.
Routine trials use 2 fast, 16 solver and 12 check workers, a proposal batch
of 64, matching and archive donors. They dispatch restored work before the
first optimizer step and complete the usual four draws of eight. Cache
preparation covers the private archive, checkpoint and visible index. A
private index build is timed once separately in `index_setup`. A rebuilt
index during launch, fewer than 32 actual examples, CPU or fixture results,
or `--reduced` trials with default workers and two examples are diagnostic.
SC-006 requires three verified direct HIP trials in each cache state. The
comparison fails if the ordered training signatures differ. Fixture timing
cannot close SC-006. Use workstation results at G52 scale to decide whether
the sealed view trial is needed.

### Compare listings and hand off one candidate

Set `G52_STATE` to a complete read-only G52 archive. Skip this comparison when only
the extracts are available. Full catalog coverage can exceed extract coverage.

```bash
for category in full-match possible-extension qualified
do
  oeis-learn list sequences --state "$G52_STATE" --generation 52 \
    --category "$category" --format ids | wc -l
done
for kind in sequences programs
do
  oeis-learn list "$kind" --state "$G52_STATE" --generation 52 --catalog "$CATALOG" \
    --tier 1000-10001 --exclude-keyword easy --min-ratio 1 --rank ratio --limit 10 --format jsonl
done
```

Expect 7,014, 6,325 and 5,086 IDs respectively. Check scored rows and supporting
audits against the independent join, including ties, unscored cases and predictions.

### Recovery and troubleshooting

A seeded `requalify --report-only --sample 1000 --seed 4052` requires the same
state, catalog and histories as the full report. Use `--entry A000982` for one
entry. The four-core [1,000-original fixture](results.md#t044--study-3-on-four-fixed-cpu-cores)
took 6.10–17.97 seconds. This cannot certify the ten-minute reference budget
or price a production rebuild. The [Phase 11 measurements](results.md#t132--phase-11-validation)
include held-out work and transient allocations. The older 3.13 s cold
and 3.04 s warm recovery figures used a reduced CPU workload. G52 had a
single 1,626 s recovery on older code. Require both verified routine
workstation medians below 300 s before accepting the recovery target.

* Reserve temporary space for a full checkpoint per concurrent reader in
  `TMPDIR`. Loading hashes and copies 1 MiB blocks into a private snapshot
  that spills to disk above 8 MiB. Ensure the SQLite temporary volume has
  room for sort files, including those unlinked while open. Set
  `SQLITE_TMPDIR` before starting the process to choose that volume.
* A `transport_timeout` retires an unresponsive worker after 300 s
  without dispatch or reply progress. Inspect the stage and cursor.
  This watchdog leaves the configured solver and stateful execution
  limits unchanged.
* A busy lineage reader can retry when the writer releases its lock. For a
  missing key remount the directory containing `lineage.sqlite`, including
  earlier histories. Restore corrupt bytes from a verified copy. Match the
  referenced digest even if another visit solved the same entry later.
* Preserve the journal after interruption or a full volume. Free space
  outside the required evidence, repair the dependency and repeat the same
  request. Use a fresh destination for changed rules or a different run.
  `--rules ''` retains the original. Full comparison remains the default.
* Retry the usual launch after a failed publication. Check stderr for the
  failing component and `oeis-learn status --state "$STATE"` for the generation.
  Recovery can fall back to an independently verified predecessor. If both
  fail, preserve both bundles and restore a complete verified set before
  learning. Use `OEIS_EXHAUSTIVE_RECOVERY=1` on a copy for comparison.
* The [legacy workflow](../../README.md#re-evaluating-an-existing-run)
  retains `requalify --destination` followed by `clean-state`, the stopped
  handoff's `--resume-from` and the original conversion canary. The monitor,
  profiler, benchmarks and trace launcher retain their existing arguments.
  A watchdog gap has an unexplained cause until correlated with OS, device
  and thread measurements.

### Workstation validation

Reserve a **quiet, already idle** interval on the HIP workstation. Use the
usual account with rootless Podman, crun, Python 3.11+, access to `/dev/kfd`
and the render node, and a persistent terminal. The command never stops a
trainer. It takes a shared writer lock during an idle run, so wait for it
to finish before starting another writer. With an active writer the wrapper
tries a stable private archive and WAL capture and defers mutable history
and device timings. A deferred summary is incomplete.

Choose **one** launcher for the idle window. For the full simplifier
experiment use [all rules together](#all-rules-together). For the original
Phase 11 run use the command below. Both leave the training checkout intact.

```bash
git fetch origin 004-harden-discovery && git show FETCH_HEAD:scripts/validate-004-hip.sh | bash
```

If the checkout already contains the [Phase 11 launcher](results.md#t132--phase-11-validation),
run it directly.

```bash
bash scripts/validate-004-hip.sh
```

The [launcher](../../scripts/validate-004-hip.sh) can also run as a downloaded
file from the repository directory. It fetches the candidate if absent, adds
a separate detached worktree at `7d121e229c7ccf4ea667000979852caf0438233e`
and builds or checks the revision-labelled Podman image. The live checkout,
launch file and training image tag are left alone. It takes the latest
completed publication under the lock and records the generation, checkpoint
digest, model, guest, image and catalog identities. A newer pin requires
fresh measurements. Earlier launchers cover only their own
candidates. Keep those outputs separate from this review.

| Input | Host default or override |
|---|---|
| State and catalog | `~/oeis-state` and `~/oeis-corpus-001` via `OEIS_RUN` and `OEIS_CATALOG` |
| Current and sealed history | `$OEIS_RUN.history` and `~/oeis-clean-105/history` via `OEIS_HISTORY_DIR` and `OEIS_CONVERSION_HISTORY` |
| Earlier history | Both `~/oeis-clean-105/oeis-state.history` and `~/oeis-state.old.history` when present. Set colon-separated `OEIS_HISTORY_ROOTS` for other locations. |
| Render node | `OEIS_RENDER_NODE` defaults to `/dev/dri/renderD128` |
| Private output | `~/oeis-004-review-7d121e229c7c` or `OEIS_004_OUTPUT` outside every input. Use the same path for resume. |

The launcher calls `scripts/validate-requalification-hip.sh --candidate`
with the resolved source, catalog, read-only history roots and output,
`--run-seconds 240 --max-seconds 129600 --max-extra-bytes 274877906944`.
The **36-hour** wall limit and **256 GiB** sampled extra allocation limit
under the output directory are validation safeguards. Allow separate space
for the image. Neither limit prices a maintenance pause.

Plan for hours. Six arms allow at most 24 minutes of measured worker work
through drain, each with 480 proposals per stream. Recovery, history I/O,
cloning, save and reopen count separately. With four SQLite layouts there
are 40 recovery starts across parity (2), recovery (12), storage (12),
worker comparisons (12) and continuation (2). If every start took the
historical 1,626 seconds, startup alone would be about 18 hours. That single
older measurement is a planning scenario. The archive, readers and cache
state affect actual time. DuckDB adds three storage trials when installed.
The fixed storage sample takes up to 100,000 rows in fingerprint order.
It compares legacy v1 values byte for byte without using them for training.
The origin scan still checks every referenced audit.

The Phase 11 launcher tests its pinned installation's default rewrite policy.
Both launchers reject custom `--rules` lists, including an empty selection,
and require a save without a withdrawal policy. Parity reports the ordered
rules and version. Validation hashes
the mounted catalog tree, including raw sources and committed index WAL,
before parity and at final review. The first history root with a tested
cache supplies the storage trial. Its path is part of that stage's receipt.

**Watch the terminal.** Each numbered phase reports on stderr, including a
heartbeat every 30 seconds, elapsed time, remaining wall budget and sampled
peak bytes. Estimates use completed files, records, trials or arms and apply
only to the indicated work. See `progress.jsonl` and per-command stderr logs
in the output directory. A heartbeat confirms the wrapper is alive. A missed
estimate alone cannot establish the cause of a stall.

On Ctrl-C, a reported failure or repaired input, rerun the **same command**.
The wrapper rechecks dependencies, reuses valid receipts and restarts an
interrupted pair on two new clones. Check `failed_stage`, `last_passed` and
`detail` in a failed summary. A timeout or changed input may need review
before a retry. The review keeps the most recent 16 `attempts`, including
stage, arm, reason, sampled peak and reused or invalidated receipts. The
overall peak and command count span all attempts. `manual_commands` counts
launcher invocations, including the first. `retries` counts later invocations.
This single-command path needs zero separate setup commands and performs
zero uploads. Automated build and worktree steps do not require another
invocation. Record any separate manual repairs or uploads alongside the review.
Only after the final review line, return **one** `review.zip` (up to 30 MiB),
including on an unresolved failure. Keep detailed logs and all data local.
The wrapper never uploads files or selects a state.

Review the [operator contract](contracts/operator.md#workstation-validation).
A passed run is evidence for review. Check verified cold and warm medians,
exhaustive timings, update gaps and save pauses, matched work and resource
guards, growth and peak allocation, and a one-update continuation through
reopen. Missing verified cache medians leave SC-006 unmeasured.

#### All rules together

From the existing checkout on the idle workstation, run the
[experimental launcher](../../scripts/validate-004-all-hip.sh) once.

```bash
git fetch origin 004-harden-discovery && git show FETCH_HEAD:scripts/validate-004-all-hip.sh | bash
```

The launcher keeps engine `3382cf1a1c0f03cb98c9f386f5bd3fd1d3e47973` and
uses worker benchmark `51a22885dd262819c53ca50b81016934bddc0bdb`. It uses
the same inputs, lock, limits and timing stages described above. Wait for
any earlier validation to exit. Keep the entire output directory at
`~/oeis-004-review-all-3382cf1a1c0f` or the original `OEIS_004_ALL_OUTPUT`.

If an earlier run stopped with `nonstructural literal in writer target` or
`pair1 has unmatched inputs, outcomes or credit`, run the command above from
the same checkout. The launcher verifies both checkouts. It uses the original
code for the stages through storage and for continuation. It reuses completed
stages when their inputs and outputs still match. A change to the source,
image or other checked inputs can require fresh measurements.

The worker benchmark restarts affected pairs on fresh clones. It builds
solver coefficients from writer-compatible arithmetic and processes restored
jobs in fixed order before timing. All six trials must agree on restored
work, proposals, outcomes and credit. The review records the benchmark as
`worker_study_revision`. On a mismatch, inspect `worker_mismatch` in
`summary.json` for changed fields and the first differing batch when
available. The ZIP includes both worker reports up to 1 MiB each.

* The validator checks each of the 27 registered switches on a small input
  and repeats each example with the entire ordered list enabled. See
  `stages.parity.result.rule_checks` in `summary.json`. In combination,
  `control-literal` takes precedence over `literal-neutral`. The
  `strict-cost` guard can stop an expansion without emitting a rewrite.
* The history stage verifies every origin and checks up to 128 original
  fits in audit ID order under the installed guest. It preserves their
  bindings and resource limits. This sample does not requalify the archive.
* Recovery, both worker splits and continuation use the combined list for
  new simplifications on disposable copies. Changed executables receive
  full comparison. The storage benchmark only reads saved decisions.
  Inspect `measured_rewrites` for the history sample and each worker arm.
  Trace counts describe where each rule fired. A trace alone cannot
  identify which rule caused a failure.
* Return just `review.zip` after the final review line. When fallbacks occur,
  `failure_archives` lists the enclosed case ZIPs for the
  [CPU replay command](../../README.md#track-and-replay-simplifier-failures).
  Each includes the guest and frozen program evidence. Interrupted cases
  without an outcome pair remain diagnostic. The 30 MiB review limit still
  applies. Keep any files listed under `failures_kept_local` on the host.

This experiment includes unrestricted literal folding for stress testing.
A passed handoff means the checks ran. Inspect disagreements and resource
fallbacks before drawing conclusions. Live training and default rules stay
unchanged.

### Authorized maintenance only

No switch is authorized by this guide or by a passing validation. For a
separately approved maintenance window, review `python scripts/clean-state-canary.py
select --help` and the [cutover checks](contracts/operator.md#live-cutover-is-a-separate-decision).
Price the bulk, pause, free space, rollback and extra allocation limits on the
real workload first. Set `OEIS_LAUNCH_FILE` to the locked selection describing
the **current** absolute state, history, conversion history, retained roots,
catalog, immutable `image` ID and full 40-character `revision` from that
image’s OCI label. Preserve those host paths and access to the host Podman
image store in the maintenance runtime. Set `OEIS_IMAGE_DIGEST` and
`OEIS_CODE_REVISION` to the validated candidate image and installed engine
revision. Selection verifies both images before committing. Rollback verifies
the predecessor again. Missing labels, images or revisions block the change.
Prepare and advance the candidate before a clean stop. Only an authorized
`select` operation with `--authorize-cutover` can reconcile the final pin, test
the clone and select the untouched destination. It never starts training.
`elapsed_seconds` and `--pause-seconds` run from before launcher exclusion
through the last precommit check, including the stopped writer lock, final
delta or same-head verification, repack and clone. The atomic selection
write completes without interruption. Budget the separate online rebuild
before the stop and allow for the operator’s stop and restart time.

For a separately approved restart use the reviewed launcher checkout for
either selection. It reads the image and revision together from the locked
file. After rollback run the same command with that restored file.

```sh
git switch --detach "$REVIEWED_LAUNCHER"
OEIS_LAUNCH_FILE="$SELECTION" scripts/run-hip.sh --detach
```

An ordinary start without a selection builds and checks the current checkout.

```sh
git switch --detach "$ENGINE_REVISION"
env -u OEIS_LAUNCH_FILE -u OEIS_HIP_IMAGE scripts/run-hip.sh --detach
```

On failure verify the predecessor is still selected before resuming it. Before
any further save, an authorized `rollback --launch "$OEIS_LAUNCH_FILE"
--authorize-rollback` restores the previous selection after checking both
heads. If training has advanced, retain all new saves and reconcile them first.
Never point the launcher at the disposable canary or restore a stale head.

## Maintenance checks

Use the [CPU setup](#1-set-up-the-checkout) and disposable test directories.
Run the current baseline from the repository root.

```bash
python -m pytest -q -m 'not hip' tests/test_training_snapshot.py \
  tests/test_random_proposals.py tests/test_rebuild_advance.py tests/test_learning.py
```

Run the focused acceptance checks below.

```bash
python -m pytest -q -m 'not hip' tests/test_proposal_loss.py \
  tests/test_maintenance.py tests/test_retirement.py tests/test_switch_004.py \
  tests/test_review_004.py tests/test_retire_004.py
```

- Verify the add-zero edit, partial simplification, prior duplicate and useful
  constant controls against [SC-017](spec.md#measurable-outcomes).
- Convert a stopped fixture twice, serially and with interrupted parallel
  batches. Compare all decisions, credits and trained state. Simulate a full
  disk and a source advance. Neither may publish a stale replacement.
- Hide retired directories. Test every saved model, replay a historical failure,
  reopen the trained state and complete an ordinary update and save. Check
  retirement against a changed path, a shared file and a missing export.

The [stopped maintenance command](#stopped-maintenance) covers the full build.
Keep selection and deletion separate.
