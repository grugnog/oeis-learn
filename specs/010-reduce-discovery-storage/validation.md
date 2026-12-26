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

## Select the duration on the workstation

Run this once on an idle HIP workstation from the checkout being tested.

```bash
bash scripts/pilot-storage.sh --hip-throughput || printf 'HIP probe failed (status %s).\n' "$?" >&2
```

This uses the installed wheel, the training accelerator and disposable
synthetic state. Only the two HIP modes pass through the render node
and KFD. Neither mounts the training save. The six cases cover paced
and burst arrivals at fresh, 1× and 10× history. The initial five-second
cut and 64 waves are exploratory. Each trial finishes the common suffix
and reopens the checkpoint in a separate process. Keep the raw records
and logs private. Share the six diagnostic records in
`trial/summary.json` to choose the duration. The ordinary CPU equivalent
is `python -m scripts.profile_storage "$work/probe" --throughput`.

Inspect `remaining_at_cutoff`, `first_update`, `last_completion`,
`issues`, and both whole and last-third rates. Lengthen the trace if
demand runs out. Use a longer clock if initialization dominates or a
third has no completed work. Repeat the reference diagnostic after
addressing the cause, then freeze the design. This probe cannot qualify
a candidate, replace paired measurements, or substitute for the separate
uninterrupted workstation endurance test.

### HIP reference observations

On `bb619ca`, all six records reproduced the original summaries from
the recorded design and nine matching driver files. The common suffix
drained to 1,024 fresh verdicts per case. Starting cuts and final
verdict digests matched across arrival patterns at each age. Each
trial reproduced its own publication and learning roots. The table
counts only work completed in five seconds. The last third spans
1.67 seconds. Save times include both full routine calls, even if one
fell after the cutoff.

| Arrivals | History | Offers left | Checks / steps | Last third checks / steps | Last completion (s) | Routine saves (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Paced | Fresh | 24 | 640 / 80 | 208 / 26 | 8.07 | 58, 61 |
| Paced | 1× | 24 | 640 / 80 | 208 / 26 | 7.94 | 59, 238 |
| Paced | 10× | 24 | 640 / 80 | 240 / 30 | 8.28 | 84, 608 |
| Burst | Fresh | 0 | 1,024 / 82 | 288 / 23 | 4.00 | 57, 61 |
| Burst | 1× | 0 | 1,024 / 82 | 160 / 13 | 3.88 | 58, 241 |
| Burst | 10× | 10 | 864 / 69 | 208 / 22 | 5.69 | 82, 608 |

Two burst trials exhausted demand. The first fresh paced update arrived
at 1.670 s, just after the first third ended. All paced trials kept up
with the 40 offers due, so their equal rates only establish delivery at
the offered pace. The longer second save at 10× warrants investigation.
One observation per case cannot establish a latency percentile or a
change in training capacity.

### Paired HIP rate calibration

The following command launched the longer control. See the
[operator decision](#operator-decision) before repeating it.

```bash
bash scripts/pilot-storage.sh --hip-calibrate
```

The launcher locks 36 seconds, 336 paced offers and 576 burst offers.
Each third now spans 12 seconds. At eight paced offers per second,
96 are due per third and 48 remain in reserve at the deadline. Bursts
have additional queued work. Each arm finishes its own identical
suffix after the cutoff. The input lengths are fixed across ages
within each arrival pattern.

Six unpaired trials check the revised windows first. Empty thirds,
exhausted demand or accounting errors hold the run before pairing.
The launcher estimates remaining time by case from these measurements,
including setup, drain, verification and independent restore. The 72
subsequent observations form six adjacent alternating AB/BA pairs in
each of six cases. The preflight contributes no paired samples.

Inspect `trial/summary.json` in the printed output directory. The
`routine_in_window` field counts only the seconds that routine saves
overlapped the timed interval. Check whole and final-third steps and
fresh checks per hour separately. Both order medians and both bounds
must be between 0.97 and 1/0.97. Recompute the summary from both sets of
raw records with `python3 -B -m scripts.compare_storage "$work/trial"`.
Keep `trial/preflight/`, `trial/design.json`, `trial/raw.jsonl` and
`pilot.log` together. A stable rate diagnostic still leaves elapsed,
CPU, latency, cold-read, stopped-copy and endurance checks open.

### HIP calibration results

**T022 remains open.** On `536ec91`, the longer run fixed demand
exhaustion and empty thirds. Nine of twelve whole-window metrics and
three of twelve final-third metrics met the calibration rule. Each
workload had at least one inconclusive metric. Both arms used the same
reference build. The results cannot establish a candidate regression
or speedup.

All nine driver digests matched. The six preflight summaries agreed
with the log. Their separate raw files were unavailable for this review.
The reducer reproduced all 24 decisions from the 72 paired records,
including the slowest trial. The independent [timing probe](timing_probe.py)
agreed on the ratios, order medians and upper bounds. Every trial had
continuing demand, reconciled its drain and reproduced its own roots.
The full traces, including drain, completed 32,832 offers, 525,312 fresh
checks and 50,112 updates. Each trial saved twice, saved at shutdown
and reopened independently.

Each row has six adjacent pairs. Whole covers 36 seconds and late
covers the last 12 seconds. A and B are median rates per hour. The
ratio uses paired log differences. Bounds are the 5th and 95th
percentiles of 10,000 resamples within order, using seed 10. Both
bounds and both order medians must fall in [0.97, 1/0.97]. Decisions
use unrounded values.

| Workload | Metric | A / B per hour | B/A | Bounds | AB / BA | Calibration |
| --- | --- | ---: | ---: | ---: | ---: | --- |
| Paced fresh | Whole steps | 52,200 / 52,100 | 0.9473 | 0.8980–0.9987 | 0.9962 / 1.0000 | Inconclusive |
| Paced fresh | Whole checks | 419,200 / 417,600 | 0.9474 | 0.8982–0.9987 | 0.9962 / 1.0000 | Inconclusive |
| Paced fresh | Late steps | 43,200 / 43,200 | 0.8296 | 0.6883–1.0000 | 1.0000 / 1.0000 | Inconclusive |
| Paced fresh | Late checks | 345,600 / 345,600 | 0.8306 | 0.6883–0.9977 | 1.0000 / 0.9863 | Inconclusive |
| Paced 1× | Whole steps | 51,000 / 51,000 | 1.0023 | 0.9993–1.0056 | 1.0000 / 1.0000 | Met |
| Paced 1× | Whole checks | 409,600 / 409,600 | 1.0020 | 0.9993–1.0053 | 1.0000 / 1.0000 | Met |
| Paced 1× | Late steps | 40,800 / 40,200 | 0.9840 | 0.9707–0.9951 | 0.9853 / 1.0000 | Met |
| Paced 1× | Late checks | 326,400 / 326,400 | 0.9853 | 0.9661–1.0025 | 1.0000 / 1.0000 | Inconclusive |
| Paced 10× | Whole steps | 45,200 / 45,200 | 1.0083 | 0.9985–1.0190 | 1.0044 / 1.0000 | Met |
| Paced 10× | Whole checks | 361,600 / 362,400 | 1.0075 | 0.9978–1.0189 | 1.0044 / 1.0000 | Met |
| Paced 10× | Late steps | 34,200 / 34,200 | 0.9862 | 0.9534–1.0144 | 1.0175 / 1.0000 | Inconclusive |
| Paced 10× | Late checks | 273,600 / 273,600 | 0.9835 | 0.9478–1.0147 | 1.0179 / 1.0000 | Inconclusive |
| Burst fresh | Whole steps | 48,000 / 48,000 | 1.0053 | 0.9958–1.0148 | 1.0146 / 0.9958 | Met |
| Burst fresh | Whole checks | 616,000 / 616,000 | 1.0048 | 0.9958–1.0136 | 1.0208 / 1.0000 | Met |
| Burst fresh | Late steps | 31,500 / 30,450 | 1.0013 | 0.9728–1.0308 | 0.9714 / 1.0000 | Met |
| Burst fresh | Late checks | 396,000 / 391,200 | 1.0160 | 0.9858–1.0491 | 1.0000 / 1.0000 | Inconclusive |
| Burst 1× | Whole steps | 47,000 / 46,500 | 0.9876 | 0.9788–0.9965 | 0.9684 / 0.9894 | Inconclusive |
| Burst 1× | Whole checks | 603,200 / 596,000 | 0.9916 | 0.9833–1.0014 | 0.9789 / 0.9920 | Met |
| Burst 1× | Late steps | 31,500 / 30,750 | 0.9870 | 0.9546–1.0172 | 1.0000 / 1.0000 | Inconclusive |
| Burst 1× | Late checks | 386,400 / 388,800 | 1.0191 | 0.9915–1.0479 | 1.0000 / 1.0247 | Inconclusive |
| Burst 10× | Whole steps | 40,200 / 39,750 | 0.9904 | 0.9785–1.0008 | 0.9875 / 1.0025 | Met |
| Burst 10× | Whole checks | 516,000 / 515,200 | 0.9932 | 0.9809–1.0046 | 0.9877 / 1.0000 | Met |
| Burst 10× | Late steps | 29,850 / 28,650 | 0.9746 | 0.9647–0.9846 | 0.9500 / 1.0000 | Inconclusive |
| Burst 10× | Late checks | 369,600 / 372,000 | 1.0042 | 0.9956–1.0129 | 1.0000 / 1.0132 | Met |

#### What varied

- **Fresh paced stalls.** Trial seven completed 48 late steps against a
  median of 144. The four longest admission-to-completion intervals
  starting between seconds 20 and 36 took 9.36 seconds combined. No
  routine save overlapped the final third. The full trace took 68.47 s
  against a median of 52.52 s, with 39.29 s of process CPU against
  39.18 s. No trial recorded cgroup CPU throttling. The counters cannot
  distinguish device, storage, worker and scheduling delays.
- **Growing work per offer.** Across all fresh paced trials, median
  admission-to-completion time rose from 55 ms for offers 21–60 to
  178 ms for offers 261–300. Fresh four-offer bursts rose from 102 ms
  to 422 ms per group over the same ranges. These diagnostics include
  the drain. The fixture adds structures to the same 16 entries.
  [Refreshing changed entries](../../src/oeis_learn/training_snapshot.py)
  rebuilds their examples. Profile this work separately before
  attributing the slowdown to it or extrapolating to production.
- **Timing boundaries.** At 10× history, all burst trials applied 720
  steps across 144 groups through drain. In two of the three AB pairs,
  A completed 100 steps in the last 12 seconds and B completed 95.
  Five steps, the average per group, already exceed the 3% tolerance
  at that scale. The AB median ratio was 0.95 and the BA median 1.00.
- **Checkpoint position.** In fresh bursts the second routine save
  finished before the cutoff eight times, crossed it once and started
  afterwards three times. It started after the cutoff in all 24
  populated burst trials. Retain the independent fixed-work comparison
  through the last save. The timed rates alone cannot qualify save cost.
- **Campaign cost.** The parent sampling spans alone totaled 211 minutes
  for the paired trials. Post-stop processing used 5,791 process CPU
  seconds, including verification and [independent replay](../../tests/fixtures/storage_replay.py).
  Replay constructs a training view for each learning ticket. This
  affects turnaround outside the measured rate window.

**Disposition.** Keep the reference, the original tolerances and
all observations. The earlier checkpoint p95 controls remain inconclusive.
The proposed next step is a focused diagnostic on fresh paced and mature
burst workloads. Time worker waits, publication, training view refresh,
learner updates and saves separately, with process CPU and wall time.
Measure post-stop replay separately. Check checkpoint placement and
completion granularity before freezing a new balanced calibration.
Follow the [operator procedure](contracts/measurement.md#unresolved-thresholds)
before another campaign or candidate timing.

## Method

Use two installed environments on the same device for the full study.
The following example shows the settings to lock **after** a reference
probe. Choose the pair count prospectively from measured noise. Use
`--accelerator hip` in both commands for a separate HIP study.

```bash
common=(--matrix --candidate-python "$OTHER_PYTHON" --pairs 48 --repeat 17 --seconds 36 --waves 336 --burst-waves 576)
python -m scripts.profile_storage "$work/aa" "${common[@]}"
python -m scripts.compare_storage "$work/aa"
# Continue only with qualified A/A measurements.
python -m scripts.profile_storage "$work/ab" "${common[@]}" --calibration "$work/aa"
python -m scripts.compare_storage "$work/ab" --calibration "$work/aa"
```

The version 3 design pins the installed wheel RECORD, native file,
reported revision, accelerator, guest, SQLite flags, library versions,
host, worker settings, CPU set, device and driver. Unknown, earlier,
incomplete and changed designs cannot qualify. Retain every excluded
trial with its reason. Replace a failed pair together in a new campaign.
Never pool different hosts, builds, ages, devices or arrival patterns.

For a separate stopped-copy study replace `--burst-waves 576` with
`--stopped "$cuts"` and choose one sufficient `--waves` count for both
arrival patterns. Provide disjoint `control/` and `held-out/` directories,
each containing a drained disposable `state/`, its matching `catalog/`
and `fits.json` with one successful proposal per wave in
[enqueue format](../../tests/fixtures/admission.py). Use distinct new
run/cursor identities and fresh matching evaluations. Pin the exact
logical cut on both arms. Do not supply a live run. The collector hashes
relative names and contents, checks each private copy before opening,
rejects links and keeps output outside the inputs. Allow scratch for
the whole copy, an independent replay image and subsequent generations.
A missing stopped cut limits conclusions to the synthetic cases.

Synthetic histories contain 0, 8 and 80 prior fits with 16 fresh
verdicts each. Populated states stop and reopen. The same suffix runs
across ages, with a disjoint range of templates for confirmation. Paced
releases are 125 ms apart. Bursts have all arrivals available at startup
and process up to four groups together. Checkpoint after the first and
second thirds of admissions and save again at shutdown. Charge fixed
work from first offer through the full drain, durable stop and teardown.
Keep initialization and independent reopen separate. Each timed pair
runs once per arm. Separate admissions and service completed before the
cutoff from outstanding batches, waiting offers, future arrivals and
subsequent drain. The timed denominator includes save stalls.

Record the coordinator process CPU delta and a conservative inclusive
guard adding **all** concurrent worker CPU. Measure live Linux process
clocks at entry, then waited child usage through close. This bounds the
cost of shifted coordination without identifying it separately from
evaluation. Keep both per-unit comparisons. Reconcile the startup,
measured and postprocessing process intervals with child totals and the
parent's independent wait measurement, including interpreter shutdown.
A missing or reset clock holds the comparison.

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
on every draw, including within-order checks. With 17 blocks and six pairs, the design collects
204 routine saves and 102 independent restores per calibration arm
per fixed-work case. Final publication is timed separately from shutdown.
Each dedicated read case has 64 requested structures and 1, 100 or
10,000 unrelated donors on the same entry. Each operation and fan-out
has 102 fresh-process and 816 warm observations per arm. Production decisions require all relevant guards in
the [measurement contract](contracts/measurement.md). No aggregate
score compensates for a failed stratum.


### Reducer verification

A generated 1,908-record equal-work control covered all 15 synthetic
cases at six A/A pairs and 17 fixed-work and read blocks. The reducer
returned the counts above, including six independent paired whole and
late observations per timed case. This verifies accounting only. A
controlled 6% elapsed-time offset held calibration. Removing the offset
on the new control resolved the miss. Repeating the offset kept it
inconclusive and required operator direction. Additional controls reject
missing strata, wrong ages, exhausted demand, altered donor results,
inconsistent CPU totals and truncated tails. The private campaign files
remain in each operator-selected output directory.

## Isolate proposal variety costs

Use a disposable directory with the installed CPU wheel for the comparison.

```bash
python -m scripts.profile_storage "$work/variety" --variety-trial --repeat 2 --draw-count 32 --history-keys 1024
```

The three isolated arms run forward and then in reverse order. Each seeds
the same prior distinct keys including escaped legacy text, commits that
cut and runs independent draws through the usual release, fitting and
learning path. Freeze the companion model tree and draw budget and
disable edits for this diagnostic. Include unsuccessful fits. Compare
draws, retries, assignments, sample bytes, counters, RNG, learner and
publication results before evaluating costs.

The exact control uses the installed writer. The experimental compact
control uses one retained primary tree with an integer period reference,
32-byte keys and a text fallback. Its staging table and save-time view
adapter are part of the measured cost. The estimated control uses the
[bounded codec](contracts/native.md#variety-accounting). It has no
per-key membership records. Measure normalization and probes inside
training, promotion inside checkpoints and the initial seeding separately.
The two timed pauses and non-checkpoint work partition elapsed time.
Reopen after stop and account for retained SQLite tables, indexes,
recovery and observer bytes. Leave unavailable figures unknown.

Keep the complete `variety.jsonl` private. This is an isolation experiment.
Neither the small fixture nor the reference-oracle tests qualify the
estimator or authorize changing the reporting method on an existing run.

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

After the [paired HIP run](#hip-calibration-results), the operator chose
further investigation with the [thresholds unchanged](contracts/measurement.md#unresolved-thresholds).
Prioritize training throughput and short targeted traces. Keep the
reference active and T022 open. Diagnostic results cannot qualify a build.

For subsequent controls, independent replay reconstructs the full
training view after each publication that precedes a draw. It reuses
that view across consecutive learning tickets only. Every ticket still
checks support and records the original sample and update. Replayed roots
must match. This affects post-stop verification time only.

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
