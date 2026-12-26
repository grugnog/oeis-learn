# Validate the coordinator on CPU

Use Linux with `/proc`, `pidfd_open`, `memfd_create`, a C linker, Git,
Rustup and CPython 3.12. Run from a clean checkout. Use a separate
environment and private writable state for each revision. Never use a
running study. For the measured revisions, costs and decision, see
[results](results.md).

## Selected path

The [optimized Rust coordinator](phase-9.md) owns the live SQLite writer,
work assignments, publication checks, training support and step history.
Python continues to run search, the PyTorch learner and operator commands.
The check slice remains 256 positions. Automatic sizing, fixed worker
counts, CPU and all three accelerator decoders keep their existing
settings. No owner switch or offline conversion is required. Keep an
untouched pre-upgrade copy for rollback. New generations can contain
step evidence the old release cannot interpret.

Build with zlib development headers and libraries installed. HIP records
an event on the current stream after the optimizer step and waits before
committing successful use. The CPU validation did not measure that wait.

During normal operation the monitor shows coordinator state and fits
waiting for admission. With profiling enabled, the session also counts
new committed verdicts and eligible outcomes independently of executions,
and replies by queue. Detailed mode estimates worker completion from the
send, queue and service clocks and measures time to the outer commit.
Several replies can share a commit. Do not add the shared release time
to each reply. A missing stamp or worker CPU attribution remains unknown.

For a controlled private replay with a common clock, use
`offer_cohort` in [the offline reader](../../scripts/profile_workload.py)
with maps of first offers and withdrawals, a list of successful uses and
the same start and end times in nanoseconds. Include prior offers and
uses. `compare_feedback` checks cohort and duration, censoring, served
fraction, order, rate and queue growth. Preserve any limitations alongside
the estimates. A shared review omits the identities needed to reconstruct
such a cohort. Never infer first-use latency from the aggregate use rate.

## Install the revision under test

```bash
set -euo pipefail
sandbox="$(mktemp -d)"
python3.12 -m venv "$sandbox/env"
source "$sandbox/env/bin/activate"
rustup toolchain install --no-self-update
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
python -m pip install '.[test]'
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export PYTHONHASHSEED=0 RAYON_NUM_THREADS=1
z3_lib="$(python -c 'from pathlib import Path; import z3; print(Path(z3.__file__).parent / "lib")')"
export Z3_LIBRARY_PATH_OVERRIDE="$z3_lib" LD_LIBRARY_PATH="$z3_lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
git rev-parse HEAD
python -c 'from oeis_learn import _native; print(_native.build_revision())'
oeis-learn run --help
```

Use the [pinned compiler and WASM target](../../rust-toolchain.toml).
For timed comparisons verify the wheel revision against the checkout,
record the guest digest and follow the [isolation rules](contracts/validation.md#before-comparing-candidates).
Build and test before starting the timer.

## Check the existing contracts

Run all [CPU test groups](../../tests/README.md#cpu) against the installed
wheel. The focused checks below are useful when changing delivery, repairs
or publication. The in-process test drivers live in [fixtures](../../tests/fixtures/drivers.py).
Use `oeis-learn run --drain` to exercise the operator path.

```bash
python -m pytest -q -n 0 \
  tests/test_universal_evaluation.py::test_process_pool_publishes_every_earned_binding \
  tests/test_universal_evaluation.py::test_current_run_real_fits_optimizer_order_and_pending_recovery \
  tests/test_evaluation_recovery.py::test_claim_and_reply_batches_do_not_expose_uncommitted_work \
  tests/test_evaluation_recovery.py::test_reply_releases_replacement_leases_once_after_commit \
  tests/test_evaluation_recovery.py::test_audit_split_rolls_back_original_on_interrupted_transition \
  tests/test_evaluation_recovery.py::test_pending_draws_shrink_with_live_and_offline_withdrawals \
  tests/test_evaluation_recovery.py::test_legacy_learning_use_keeps_unknown_first_step_after_new_draw \
  tests/test_worker_recovery.py::test_worker_loss_replaces_only_the_interrupted_fast_cursor \
  tests/test_obligations.py::test_real_sqlite_full_preserves_lease_and_rollback \
  tests/test_recovery.py::test_interrupted_publication_preserves_exact_next_draws \
  tests/test_recovery.py::test_semantic_fallback_rebuilds_learner_and_search \
  tests/test_recovery.py::test_transient_allocation_failure_does_not_rewind_a_healthy_head \
  tests/test_profile_collection.py::test_managed_current_profile_copies_verified_fallback_pages \
  tests/test_training_snapshot.py::test_native_delivery_acks_only_the_consumed_prefix \
  tests/test_training_snapshot.py::test_delivery_upgrade_failure_cannot_replace_working_copy \
  tests/test_publication.py::test_append_and_full_projection_agree_after_every_offer_and_withdrawal \
  tests/test_progress_monitor.py::test_detailed_worker_display_reads_current_and_historical_reports \
  tests/test_training_seal.py
```

Expect no uncommitted effects, duplicate lease releases or unsupported
updates. Recovery must preserve draws and use a valid fallback only for
a damaged head. Exercise older pending rows
and first-use history on disposable copies. An interrupted upgrade must
leave the original save and the last installed working image intact.

## Start, stop, resume and drain

Use a private synthetic signed-index catalog. The run clock includes
initialization. A busy host can spend the entire five seconds starting
up. Finishing, saving and the separate drain may take additional time.

```bash
case_root="$(mktemp -d)"
PYTHONPATH=tests python - "$case_root" <<'PY'
import sys
from pathlib import Path
from fixtures.catalog import fixture_catalog
fixture_catalog(Path(sys.argv[1]))({
    "A000001": [(i, i) for i in range(24)],
    "A000002": [(i, i + 1) for i in range(-3, 30)],
})
PY
run=(oeis-learn run --device cpu --catalog "$case_root/catalog"
     --state "$case_root/state" --fast-workers 1 --solver-workers 1
     --check-workers 1 --log-progress)
"${run[@]}" --run-seconds 5 > "$case_root/first.jsonl"
oeis-learn status --state "$case_root/state" > "$case_root/before.json"
"${run[@]}" --drain > "$case_root/drain.jsonl"
oeis-learn status --state "$case_root/state" > "$case_root/after.json"
printf '%s\n' "$case_root"
python - "$case_root" <<'PY'
from pathlib import Path
import json, sys
root = Path(sys.argv[1])
before, after = (json.loads((root / name).read_text())
                 for name in ("before.json", "after.json"))
assert after["run_id"] == before["run_id"]
assert after["save_generation"] > before["save_generation"]
assert not after["recovery_warnings"]
prior, drained = (status["allocation"]["counts"] for status in (before, after))
for key in ("model_opportunities", "independent"):
    assert prior.get(key, 0) == drained.get(key, 0)
if not prior.get("model_opportunities"):
    print("Only idle recovery was exercised. Repeat with a longer --run-seconds to cover proposals.")
else:
    print("Model opportunities before and after drain", prior["model_opportunities"])
assert not any(after["pending_by_stage"].values())
assert after["verification"]["pending"] == after["verification"]["parked"]
assert after["verification"]["pending_visible"] == 0
PY
```

Inspect `before.json`, `after.json` and progress with the
[monitor](../../scripts/monitor-progress.py). A run may discover nothing.
A parked item requires a reason and a next action. This example never
authorizes a larger execution allowance. For a real verified entry, use
`oeis-learn replay --catalog "$case_root/catalog" --state "$case_root/state" --entry A000001`
only if that entry has evidence.

## Check ordinary operation

Run these on the disposable smoke state. The follow request can do work
as soon as it starts. Cancel it by its own ID and check the committed
state before resuming training.

```bash
op=(--state "$case_root/state")
python scripts/monitor-progress.py < "$case_root/drain.jsonl"
oeis-learn review preview "${op[@]}" --catalog "$case_root/catalog" --operation both
oeis-learn review start "${op[@]}" --catalog "$case_root/catalog" --operation both \
  --scope follow > "$case_root/request.json"
id=$(python -c 'import json,sys; print(json.load(open(sys.argv[1]))["id"])' "$case_root/request.json")
oeis-learn review cancel "${op[@]}" --id "$id"
oeis-learn review status "${op[@]}" --id "$id"
"${run[@]}" --drain --retry-verification
oeis-learn status "${op[@]}"
```

Watch the verification balances and oldest age in ticks. A quiet
interval alone cannot establish a drain. Check outstanding fits, active
and parked work, deliveries, review and audit debt. Restore missing
source material or storage before retrying. A retry covers the opening
suspensions. New suspensions need another explicit decision. There is
no extra fuel allowance in this example.

For a real rollback, use the matching old wheel with an untouched
pre-upgrade copy and catalog. Keep new generations separate. For
historical results use explicit generations, including for scoring and
replay. See [operating instructions](../../README.md#profiling-a-stopped-run)
for profile input selection, offline review, regrouping and recovery.
Older profiles can lack clocks, fallback reasons or completion times.
Preserve those gaps when comparing runs.

## Exercise rejection, pressure and historical access

```bash
python -m pytest -q -n 0 -m 'not hip' \
  tests/test_worker_recovery.py tests/test_worker_replay.py \
  tests/test_obligations.py tests/test_evaluation_recovery.py \
  tests/test_extended_qualification.py tests/test_qualification_reuse.py \
  tests/test_tiered_qualification.py tests/test_publication.py \
  tests/test_training_snapshot.py tests/test_writer_replay.py \
  tests/test_recovery.py tests/test_paired_recovery.py \
  tests/test_discovery_review.py tests/test_review_recovery.py tests/test_migration.py \
  tests/test_progress_monitor.py tests/test_profile_collection.py \
  tests/test_profile_accounting.py tests/test_profile_recovery.py
```

Check [the interruption matrix](plan.md#failure-and-equivalence-checks).
Use private fixtures for faults. A rejected assignment leaves its replacement
untouched. An interrupted optimizer never produces a mixed save. Status,
profile capture and restore must agree on the last complete pair and any
rejections. Historical queries must stay bound to their requested generation.

For **reference-only** reproduction of the 8,193-proposal stress case,
use an installation of `8560932b` and a clone with the historical driver.
It uses private temporary state and the original Python test interface.

```bash
driver="$(mktemp -d)"
git show 245386b04a1d011b78bbe9e54faa7c2d012cf84d:specs/008-expand-program-discovery/study/endurance.py > "$driver/endurance.py"
PYTHONPATH="$PWD/tests" python "$driver/endurance.py" 8193
```

The serial recovery suite uses the same inputs and interruption positions.
Check the [expected counts and feedback](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279)
and require zero active charge, pins and pending work at close. The archived
evidence, membership and learning roots apply only to byte-identical guests
and inventories. Guest build paths and the SQLite writer version can change
those bytes. The test compares all three roots with an uninterrupted run
using the same wheel and catalog.

## Complete local checks and compare

```bash
cargo test --locked --workspace
python -m pytest -q -m 'not hip and not (serial or triton or triton_jit)' \
  -n auto --maxprocesses=4 --dist=worksteal
python -m pytest -q -m 'serial and not hip' -n 0
python scripts/profile-hip.py --help
python scripts/monitor-progress.py --help
bash -n scripts/run-hip.sh
```

Run [offline AMD compilation and interpreter checks](../../tests/README.md#kernel-tests-on-cpu)
in their separate environment. Run comparisons **after** these jobs exit.
Use the [fixed reply recipes](research.md#fixed-replies) and
[three levels of evidence](contracts/validation.md#three-levels-of-evidence).
Preserve the matched inputs, raw measurements and evidence hashes. Verify
a partial comparison resumes without repeating compatible completed cases.
A green test suite alone does not establish a speedup. No workstation
command is needed for these checks.
