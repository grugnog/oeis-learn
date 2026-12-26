# Storage comparison controls

## Inspect existing training and pilot data

Run this [read-only report](../../scripts/diagnose_storage.py) from the
checkout root on the workstation. It uses host Python and the standard
library. It reads JSONL files without opening any checkpoint or database.

```bash
python3 -B -m scripts.diagnose_storage \
  --progress "$HOME/oeis-state/progress" --latest-pilot \
  || printf 'Report unavailable (status %s).\n' "$?" >&2
```

Each input works independently. A progress directory selects its most
recently modified JSONL file. To select a specific run, give its log file
instead. `--latest-pilot` chooses the most recently modified
`$HOME/oeis-storage-pilot.*/summary.json` and reads the sibling
`paced/raw.jsonl`. For a particular pilot replace `--latest-pilot` with
`--pilot "$work"` using the directory printed by the launcher. Confirm
the replay total and A/B p95s match the intended pilot. Share the printed
table only. Leave logs, paths, hashes and raw reports on the workstation.

### Training throughput

The first table uses the longest continuous period of live reports in
the selected log. It separates sessions, settings, verification periods
and counter resets. It excludes the saved summary at shutdown. The late
window begins at the first report at or after two thirds of active
time. The earlier window ends at that same report. The two windows
partition all work and stalls without double counting the shared cut.
A missing endpoint or an older log without fresh verdict counts
gives `n/a`. Reused checks receive no credit as fresh work.

Read optimizer steps and fresh verdicts per active hour first. Both
include recorded save stalls. Compare the whole interval and the late
window. Save stalls as a percentage of active time measure the direct
pause cost. The per-save
figure divides accumulated stall time by the increase in save generation.
A period with no saves cannot establish their cost. The final row
divides the same steps by active hours after subtracting recorded stalls.
Use it only to check how much of a rate difference remains. Save stalls
stay in the primary throughput denominator. Live progress lacks
matched demand and independent replay, so these are diagnostic rates.

The [training loop](../../src/oeis_learn/run.py) checks after each batch
whether at least an hour has passed since the last save. The CPU pilot
forces one routine save at proposal 32 in every 99-proposal replay.
Its elapsed time includes the routine save and the final stop. Reopening
the stopped run is timed separately. Projecting that synthetic save
frequency or pause duration onto a mature workstation run would misstate
the cost of training.

### Checkpoint timing

The second table separates the two chronological positions in each
pair. Slash-separated figures in a pair row follow the displayed order.
For BA the first value is B. Counts include every operation at or above
its own arm's p95 across all pairs, including ties. The peak index is
the one-based replay number of the first maximum in that group. Look
for slow operations concentrated in a few pairs versus a repeated shift
in the second position's median. These observations alone cannot identify
a cause or qualify a storage change.

## Run a reference pilot

Run from the repository root on an otherwise idle machine. The replay
generates a synthetic catalog and owns temporary states inside the new
output directory. It needs no training save or production input.

### Workstation with Podman

If host Python cannot import `oeis_learn`, use the installed wheel in
the workstation image. Run the launcher as a separate Bash process.

```bash
bash scripts/pilot-storage.sh || printf 'Pilot failed (status %s).\n' "$?" >&2
```

The [launcher](../../scripts/pilot-storage.sh) reuses a matching
`oeis-learn:storage-pilot` or `oeis-learn:hip` image, or builds the
checkout under the pilot tag. To select a specific matching image, set
`OEIS_HIP_IMAGE`. The first build can take longer than the calibration.
The pilot uses CPU only. It mounts `scripts/` and `tests/` read-only
and writes to a fresh directory under `$HOME`. The default is 24 replays.
After each replay the launcher estimates seconds remaining from actual
elapsed time, including setup and cleanup of each replay. The estimate
excludes the image build and final analysis. The printed directory contains
`pilot.log`, the raw observations in `paced/raw.jsonl` and the final
`summary.json`.

Once wall and CPU timing are stable, run the longer save and restore pilot
on the same idle workstation.

```bash
bash scripts/pilot-storage.sh --latency || printf 'Pilot failed (status %s).\n' "$?" >&2
```

This uses 17 replays per arm in each of six pairs, 204 replays in total.
Each replay contributes one routine save and one restore. Elapsed time
includes the final stop. The routine save sample excludes it.
With 102 samples of each operation per arm, the pilot can estimate p95.
The two order ratios and both bounds still have to meet the 5% margin.
Keep the short and long results separate. Send only `summary.json` for
review and retain the raw observations privately.

### Host with the Python package installed

Install the repository CPU wheel and its test dependencies first. Paste
the whole block into Bash. It keeps the shell options and thread settings
local to the pilot and prints the output directory before starting.

```bash
work=$(mktemp -d "$HOME/oeis-storage-pilot.XXXXXXXX") && (
  set -o pipefail
  export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
  export RAYON_NUM_THREADS=1 PYTHONHASHSEED=0
  export PYTHONPATH="$PWD/tests"
  printf 'Pilot directory: %s\n' "$work"
  python -m scripts.profile_storage "$work/paced" --repeat 2 2>&1 | tee "$work/pilot.log" &&
    python -m scripts.compare_storage "$work/paced" --pilot | tee "$work/summary.json"
) || printf 'Pilot failed (status %s).\n' "$?" >&2
```

For the longer pilot change `--repeat 2` to `--repeat 17` in a fresh run.
Each completed replay adds a line to
`$work/paced/raw.jsonl`. On failure, read the error
in the terminal or inspect `$work/pilot.log`. Retry with the whole block.
The collector requires a fresh output directory and refuses to overwrite
an existing `paced` directory.

In the short pilot six alternating AB and BA pairs each run two independent
99-cursor replays per arm. Sum elapsed time and coordinator CPU within each arm
before pairing. Record routine save and restore as individual observations.
The short pilot can detect noise. It cannot qualify p95 latency or a
candidate. CPU process affinity on Linux can be set by prefixing the
collector with `taskset -c` and the selected CPU list. Keep the same
CPU set, filesystem and system settings throughout.

## Method

A full study uses `python -m scripts.profile_storage "$work/aa" --matrix
--candidate-python "$OTHER_PYTHON" --pairs 48 --repeat 17 --seconds 5`
with two separate installed environments. This is a long benchmark. The
pilot duration is exploratory. Fix the representative timed interval on
reference data before locking the design. Use no production save.

The collector records the design before running, including installed
wheel RECORD and native file hashes, reported revision, guest, SQLite
flags, library versions, host fingerprint, worker settings, CPU set,
device and driver. It uses reference/reference measurements first.
A comparison in a new directory requires the same arguments and
`--calibration "$work/aa"`. It refuses a changed design or a failed
calibration. To audit existing observations, run
`python -m scripts.compare_storage "$work/aa"` or add
`--calibration "$work/aa"` when inspecting a candidate directory.
Retain every excluded trial with its reason. Replace a failed pair
together using a separate campaign. No mixing across hosts or strata.

Fresh and two populated controls use zero, one and ten unrelated fitted
misses, with a real save and restart for populated controls. These are
synthetic age controls. They do not represent a mature workstation
archive. Run paced and saturated arrivals separately. Record first,
middle and last thirds by resolved work for fixed work and monotonic
time for fixed duration. The primary elapsed window starts at enqueue
and includes drain and final durable stop. Track startup, routine save,
first update, reopen and separately charged process-tree CPU. The latter
includes out-of-window setup and verification. The five-second cut must
still have demand. Zero reference rates remain inconclusive.

Reconcile each third before comparing arms. Timed thirds each span one
third of the declared duration. They can leave work for the drain, but
their combined verdict and update counts cannot exceed the durable totals.
Fixed-work thirds must account for the entire elapsed window and all
completed work. Reject fractional counts and unmatched windows even when
both arms report identical rates.

For each run replay the actual publication order and learner tickets
in a separate store after stopping. Compare rebuilt publication,
learning and membership roots. Across arms compare logical starting
cuts, offered IDs, completed work, drain, saved generation IDs,
order-independent verdicts and membership. Check cold and warm point
reads and 64-item donor pages against their exact outputs. Each cold
measurement includes opening in a fresh process and verifying the save.
The OS page cache is unmanaged. A timing clock coarser than the tested
margin invalidates the observation.

Scalar ratios are candidate divided by reference. Weight the two
order-specific mean log ratios equally. Resample pairs within order
10,000 times with seed 10. Use nearest-rank 5th and 95th percentiles
and both order medians. Recompute p95 across sampled paired blocks
on every draw, including within-order checks. The full design collects
102 routine saves and restores per calibration arm per fixed-work
stratum. Populated cuts also include 102 cold and 816 warm reads per
operation and arm. Production decisions require all relevant guards in
the [measurement contract](contracts/measurement.md). No aggregate
score compensates for a failed stratum.


## Local decision

**Retain the reference.** The same-build replay controls reconciled
their logical work. Longer trials, CPU affinity and isolation did not
resolve every timing check. Preserve the complete measurements and
exclusion history privately. The controlled tests cover both resolved
and persistent misses as well as changes in work and execution order.

## Workstation pilot

Keep calibration runs separate from comparisons between builds. The
short pilot tests the stability of wall time and CPU measurements.
The longer control probes checkpoint latency.

### Workstation latency retest

Checkpoint calibration remains inconclusive. An adequate sample count
alone cannot resolve order effects or broad uncertainty. Keep all
observations. Any warm-up must be specified before collecting data.

### Operator decision

Continue investigating with priority on training throughput. Retain the
[existing thresholds](contracts/measurement.md#unresolved-thresholds)
and keep the reference active until the comparison is qualified.

### Interpreting training changes

Use the [training report](#training-throughput) locally. Compare primary
rates across disjoint intervals first. Excluding recorded stalls provides
a sensitivity check. A residual difference needs matched workload data.
Keep private training totals, timings and raw results off the branch.

Separate database backup, hashing, verification, prior-image rotation
and model serialization on matched mature states. Maintain the hourly
schedule, both independent recovery points and full checks.

### Replay measurement checks

Read the indexed fresh verdict counter and the optimizer step counter
relative to their opening values. Reconcile both against the trace and
restored work. This avoids scanning the growing verdict table on every
publication. Freeze the driver again after any instrumentation change.

The physical inventory digest participates in the catalog snapshot and
membership root. SQLite writers can encode identical fixture rows
differently. Verify exact recipient and eligible IDs across hosts, and
the pinned root for its original inventory. Every run must reproduce its
full roots under delivery replay. Matched arms must agree on membership.
