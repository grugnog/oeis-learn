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
pause cost. For scale, 36 seconds per active hour is 1%. The per-save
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

**Hold candidate timing and retain the reference.** These were CPU controls
on the same revision in [baseline.md](baseline.md), with synthetic
inputs on real disk. Each pilot had six pairs. Across 60 executions all
runs agreed on the 1,098 recipient verdicts, 2,004 reuses, 823 eligible
entries, three updates, 99 releases and zero pending. Compare times only
within a row. A and B seconds are medians of the arm totals. Lower and
upper values are one-sided 95% bounds on B/A.

| Pilot | Blocks per arm | Metric | A seconds | B seconds | AB median | BA median | Lower | Upper |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Shared | 1 | Wall | 13.138 | 12.164 | 0.990 | 0.782 | 0.836 | 0.965 |
| Shared | 1 | Coordinator CPU | 3.523 | 3.369 | 1.090 | 0.778 | 0.853 | 0.996 |
| Affinity | 2 | Wall | 22.387 | 24.525 | 0.971 | 1.044 | 0.948 | 1.046 |
| Affinity | 2 | Coordinator CPU | 6.450 | 6.926 | 0.979 | 1.051 | 0.924 | 1.030 |
| Quieter host | 2 | Wall | 20.471 | 19.627 | 0.954 | 0.938 | 0.918 | 1.002 |
| Quieter host | 2 | Coordinator CPU | 5.858 | 5.621 | 0.962 | 0.949 | 0.912 | 0.994 |

The first pilot showed a pronounced run-order effect. We doubled fixed
work and pinned the replay to CPUs 3–8. Other tests were confined to
CPUs 0–2 but still shared storage. The last pilot retained that affinity
and block size and stopped competing local test suites. There was no
exclusive host reservation. Neither the 1/1.03 to 1.03 elapsed range
nor the 1/1.05 to 1.05 CPU range held in both directions. No runs were
discarded. Per-arm save and restore counts were 6, 12 and 12 in the
three independent trials. None reaches 100. Pooling the trials would
hide changes in conditions.

Separate instrumented checks covered a fresh paced replay and a burst
after reopening ten prior misses. Both matched their own replayed roots
and applied two updates after the routine save. The five-second burst
sample completed 1,097 checks and two updates before the cut. It had
zero updates in the last third. The drain completed one further check
and update. This tests reconciliation and illustrates why the rate
window needs longer, continuing reference demand before acceptance.
The 64-item donor and point probes exercised cold opens and warm repeats.
Their latency bounds remain unqualified.

Controlled timing fixtures include a resolved miss, a persistent miss,
a 6% slowdown, a faster case, crossed orders, unequal work and missing
tails. The short pilot uses the archived driver pinned in the baseline.
The extended driver adds separate delivery replay and work accounting.
Recalibrate the actual instrumented driver before comparing binaries.
No HIP, operator archive, full matrix or candidate measurement was made.
The raw pilot and capacity JSONL files are retained privately with
the operator. There is no operator waiver.

## Workstation pilot

The operator supplied a summary of the short paced CPU pilot. The two
arms ran the same build. The table reports median seconds for each
two-replay arm and B/A ratios over six pairs. Both execution orders
and both one-sided 95% bounds passed for each metric on this host.

| Metric | A seconds | B seconds | Ratio | AB median | BA median | Lower | Upper | Allowed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Wall | 13.7234 | 13.9335 | 1.0133 | 1.0031 | 1.0151 | 1.0037 | 1.0240 | 1/1.03 to 1.03 |
| Coordinator CPU | 2.6397 | 2.6385 | 1.0018 | 1.0045 | 1.0021 | 0.9954 | 1.0075 | 1/1.05 to 1.05 |

The short design gave 12 routine saves and 12 restores per arm. Both
p95 results were inconclusive below the minimum of 100. Keep the short
observations separate from the longer pilot.

### Workstation latency retest

The operator supplied a second same-build summary from the [longer paced
CPU pilot](#workstation-with-podman). Increasing the number of replays
from two to 17 per arm in each of six pairs gave 204 runs. Each arm now
has 102 observations of each operation. Time and CPU still use six paired
totals. The table gives medians of those totals in seconds and operation
p95s in milliseconds. Order and bound columns are B/A ratios.

| Metric | A | B | Ratio | AB | BA | Lower | Upper | Calibration |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Wall (s) | 120.3884 | 120.6432 | 1.0072 | 1.0051 | 0.9842 | 0.9908 | 1.0248 | Within 3% |
| Coordinator CPU (s) | 22.4959 | 22.5911 | 1.0053 | 1.0044 | 1.0033 | 1.0012 | 1.0099 | Within 5% |
| Routine save p95 (ms) | 92.64 | 84.76 | 0.9150 | 1.2504 | 0.8307 | 0.8307 | 1.5219 | Inconclusive |
| Restore p95 (ms) | 246.52 | 259.29 | 1.0518 | 1.0285 | 1.0306 | 0.9718 | 1.0893 | Inconclusive |

Both orders and both one-sided 95% bounds must fall between 1/1.05
and 1.05 for each latency. Save p95 was higher in the second position
in both orders, by 25.0% for AB and 20.4% for BA (the reciprocal of the
BA ratio). Restore p95 differed by 12.77 ms. Both restore order ratios
were in range, but the upper bound exceeded 1.05. The pooled p95 ratio
uses both full samples and can differ from both order ratios.

Each order has three pairs and 51 observations per arm. Nearest-rank
p95 selects the third slowest value within each order and the sixth
slowest overall. Resampling keeps the paired blocks intact. The summary
alone cannot distinguish a few isolated stalls from a consistent position
effect. Neither pilot measures a storage change or HIP training.

### Operator decision

After reviewing the inconclusive latency retest, the operator chose to
continue investigating and give training throughput higher priority than
checkpoint latency. Retain [the existing thresholds](contracts/measurement.md#unresolved-thresholds)
and the baseline. Keep every observation. Mature reads, burst arrivals
and sustained learning in the final interval still require instrumented
calibration before candidate timing.

### Workstation training and checkpoint findings

The operator provided a read-only summary of 4,899 live reports. Six
routine saves took 1,578.166 seconds of 26,175.610 active seconds. The
earlier interval below comes from subtracting the late interval's time,
stall seconds, saves and implied step count from the whole observation.
Rates are rounded. Fresh verdict counts were unavailable throughout.

| Measurement | Whole | Earlier | Late |
| --- | ---: | ---: | ---: |
| Active seconds | 26,175.61 | 17,453.36 | 8,722.25 |
| Optimizer steps per active hour | 44,082 | 44,621 | 43,001 |
| Routine saves | 6 | 4 | 2 |
| Mean recorded seconds per save | 263.03 | 256.67 | 275.75 |
| Recorded stall share | 6.03% | 5.88% | 6.32% |
| Steps per hour excluding recorded stalls, diagnostic only | 46,910 | 47,410 | 45,904 |

Late throughput was 3.63% below the earlier interval. Subtracting the
recorded pauses leaves a 3.18% difference. The change in stall share
alone would reduce throughput by about 0.47% at equal work rates outside
saves. The remaining variation needs matched demand and workload data.
This single run cannot establish a regression or pass the 97% comparison
floor. It contains no matched candidate and no fresh verdict rate.

At unchanged work and time outside saves, halving these stalls would
recover about 13 minutes per observed run and raise throughput by 3.11%.
This is a sensitivity calculation. The log does not identify the time
spent on backup, hashing, verification, prior-image rotation or model
serialization. Measure them separately on matched mature states. Maintain
the hourly schedule, both independent recovery points and full checks.

The CPU pilot spent 0.85% of replay time saving and 2.21% in final stop.
Save medians by chronological position were 55.58 and 56.31 ms. The
corresponding p95s were 87.30 and 108.48 ms. Pair one accounted for
9 of 12 saves and 10 of 12 restores at or above their respective arm's
p95. The other slow saves were in pair six and restores in pair four.
This concentration limits any inference about order or startup. Keep
all six pairs. Any future warm-up must be specified prospectively.

### Replay measurement checks

The instrumented replay now reads the indexed `new_verdicts` counter and
the learner's `optimizer_steps` relative to their opening values. On
restore it reconciles both against the trace, verdict rows and model
progress. The previous per-publication row count scanned a covering
index. In a local SQLite 3.55.0 in-memory probe, the median cost of that
query grew from 1.44 µs at 1,098 verdicts to 503 µs at 300,000. The indexed
counter took 1.13 and 1.57 µs respectively. Each median used 12 alternating
blocks of 200 reads per query. This isolates measurement overhead.
The workstation training loop and the 204-replay pilot did not use this
instrumentation. Freeze the revised driver for a new instrumented study.

The physical inventory digest participates in the catalog snapshot and
membership root. SQLite 3.46.1 and 3.55.0 produced different inventory
bytes for the same ordered logical fixture rows in a local check. The
serial controls check all 1,098 recipient IDs and 823 eligible IDs across
hosts and preserve the pinned root assertion for the original inventory.
Every run must still reproduce its full roots under exact delivery replay.
Matched arms must still agree on snapshot and membership.
