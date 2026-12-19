# CPU probes for Study 2, Phase 12

[Algorithm sources and third-party licenses](../../../../THIRD_PARTY_NOTICES.md)

The code and commands below are historical. Use Git revision `535462c4`
for the final copy of the experiment. The recorded measurements stay here.

This was a disposable experiment on the Spec 004 engine at `17edaf2a`.
The nested Cargo workspace imports only the repository's typed parser.
Its JSON-line process returns typed source, a slot map, a trace and work counters.
The installed extension owns the actual writer encoding, lowering and execution.
No Binaryen output is executed. Do not import the probe in the learner.

## Reproduce

Use a fresh `WORK` outside Git and the [quickstart](../../quickstart.md)
environment, verified 19-part `EVIDENCE` directory, v4 review supplement and
digest-checked `GUEST`. Use absolute paths. Run the quickstart's verification
block first. Keep Python assertions enabled. Run from the repository root.

```bash
set -euo pipefail
export REPO="$PWD" D="$PWD/specs/004-harden-discovery/experiments/simplifier"
export PYTHONPATH="$REPO" EVIDENCE GUEST WORK
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
unset PROBE_NODES SIMPLIFY_PROBE
for study in inventory replay
do
  extra=()
  if [ "$study" = replay ]; then extra=(--guest "$GUEST"); fi
  python scripts/discovery-study.py "$study" --evidence "$EVIDENCE" --seed 4052 \
    --output "$WORK/$study" "${extra[@]}"
done
cargo test --locked -p oeis-core --test simplification
python -m pytest -q tests/test_comparison_rates.py tests/test_rewrite_study.py tests/test_g52_qualification.py
cargo build --manifest-path "$D/Cargo.toml" --target-dir "$WORK/target" --release --locked
cd "$WORK"
python "$D/freeze.py"
printf '%s  manifest.jsonl\n' ca6112e19ab29c54b74084e30c6c65fb1b9a8de77e5ff4e4902052ef18ea0de8 | sha256sum -c -
```

For the separate T112 control, use the authenticated A000004 catalog and `round`
panel from [T025](../../results.md#t025t029--successive-rounds-indexed-execution-and-coverage).
To reconstruct them using the same test fixture on this checkout, run in `WORK`.

```bash
PYTHONPATH="$REPO/tests:$REPO" python - <<'PY'
from pathlib import Path
import json
from conftest import catalog
from assessment import study
rev = json.loads(Path("inventory/result.json").read_text())["evidence"]["publication"]["catalog_revision"]
root = catalog.__wrapped__(Path.cwd())({"A000004": [(n, 0) for n in range(1001)]},
                                      revision=rev, trailing_newlines=9)
source, = (root / "git-bfiles").iterdir()
rows = [json.loads(line) for line in open("original.jsonl")]
with open("panel", "x") as out:
    for prefix, split in [("0fbe9f04", "held_back"), ("e2e9572a", "evaluation")]:
        row, = (r for r in rows if r["audit_id"].startswith(prefix))
        assert row["qualification"]["source_id"] == "sha256:" + study.digest(source)
        print(json.dumps(dict(origin=row["audit_id"], split=split)), file=out)
PY
python "$REPO/scripts/discovery-study.py" round --evidence "$EVIDENCE" --seed 4052 \
  --guest "$GUEST" --catalog "$WORK/catalog" --panel "$WORK/panel" --output "$WORK/round"
```

Use `wasm-opt` 120 on PATH or set `WASM_OPT` to its absolute path.
On x86-64 Linux the measured CLI is from [Debian binaryen 120-4](https://deb.debian.org/debian/pool/main/b/binaryen/binaryen_120-4_amd64.deb)
(SHA-256 `47be56009e56170f4338a0154fbff2028bd607bc3c8b6a5414658a985bef6470`).
For an unpacked package include its `usr/lib/x86_64-linux-gnu` in `LD_LIBRARY_PATH`.
Only `binary.py` needs this tool.

```bash
python "$D/binary.py"
python "$D/stress.py"
python "$D/sharing.py"
mapfile -t arms < "$D/frozen-arms.txt"
for split in explore hold
do
  python -u "$D/run.py" "$split" screen "${arms[@]}"
  python -u "$D/run.py" "$split" verified "${arms[@]}"
  python "$D/boundary.py" "$split"
  python "$D/summarize.py" "$split"
done
python "$D/report.py"
```

The runner prints the audit prefix every 20 inputs. Use a fresh directory for
a new run. The original exploration added candidates in batches, with identical
proposals memoized per audit. The commands above rerun the frozen list in order.
Timing depends on load and cache warmth. No output or cache from the learner
is needed. Replaying the same holdout does not create a fresh test set.

## How to read the results

- `frozen-arms.txt` gives the one-based row numbers used in `matrix.csv`.
  Before `:`, use native defaults with zero (`base`), all (`five`) or the named
  opt-ins. After `:`, run the selected Rust prototypes between native passes.
  `+` groups rules. `|` starts a new pass from the preceding candidate and
  preserves it on a tie, expansion or budget stop. Shell arguments need quoting.
- `manifest.jsonl` joins the two origins to all reports by full audit ID.
  `screen-*.jsonl` stores unverified structures, bindings, trace, slot map,
  resource counters and elapsed microseconds. `boundary-*.jsonl` covers only
  the recorded first difference. Neither earns adoption credit.
- `verified-*.jsonl` records proposed text plus independent verdicts. Resolve
  `exec.fallback` to the original source and binding before counting. Exact
  repeats within one input reuse their result. `stress.jsonl` is generated data.
- `matrix.csv` has one row per split, origin and arm. `screen_changed` and
  `proposal_changed` count changed structure or binding against v4 in the broad
  and execution panels. `w/t/l` count shorter, equal and longer targets on all
  execution rows after fallback. `screen_*` use unverified proposals.
  `declined` counts rows with a cost-gated proposal, which can also have an
  earlier win. `limited` and `unstable` count budget stops and second-pass failures.
  Resources and timing are for the structural screen, including process I/O.
- `eligible` counts qualified events before grouping. `gained/lost` use the
  v4 event set. `merged` counts excess eligible rows per (entry, structure),
  `reps` the survivors and `pool` the eligible ID count. `tokens` uses fixed
  draws on `common_ids`, `expected` is the analytic mean scaled to that budget.
  `increment_saved` subtracts this arm's draw total from the arm in `vs`.
  These comparisons are experimental. No candidate became an accepted baseline.
  `indices/qual_indices` are logical work, including reuse. `report.py` prints
  distinct work and timings. `first_*` and `new_rejections` count partial
  historical probes only, the latter against v4 on the same events.
