# Storage comparison controls

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

## Phase 24

The [scaling checks](local-recovery.md#checkpoint-scaling) exercise
installed history, read costs and the frozen writer. See the [remaining
decisions](local-recovery.md#remaining-decisions) before scheduling any
additional host work. The first restart is a short functional check. It
cannot qualify a sustained rate, a latency tail or a different engine.

## Convergence checks

The [latest validation](convergence-followup.md#validation) and the
[first two reviews](convergence.md#local-validation) identify the tested
builds, corrections, independent package checks and remaining HIP cases. The [two-shard checker comparison](convergence.md#isolated-two-shard-check)
supports retaining one checker on the measured cut. Both results leave the
release calibration below open.

## Current status

**T022 remains open.** The [reference history](baseline.md#changes-since-the-freeze)
separates the original CPU pilot, later diagnostic wheels and deployment
baseline. See the [Phase 16 reassessment](#phase-16-reassessment-of-t022)
for the effect of the revised SC-008. Start with the [workstation trace](#workstation-trace-2026-12-27)
and [local traces](#trace-one-group-at-a-time).
The legacy five-second probe and 36-second paired probe below explain
the existing data. Neither is a request to rerun the workstation. The
[delivery decision](plan.md#phase-0--establish-the-reference-and-the-capacity-limit)
allows isolated CPU sizing, import and recovery on disposable copies
(approved 2026-12-26). On 2026-12-27 the operator also approved the
[isolated CPU comparison](import.md#sharded-pilot) of sharded Parquet
and SQLite against SQLite alone. The [operation probe](quickstart.md#check-individual-training-operations)
adds the requested local CPU timings for individual operations. Sustained
training comparisons, release timing, adoption and production migration
remain on hold. Import needs separate fit, parity, install and timing
evidence. Check live performance, reporting and recovery independently.

### Phase 16 reassessment of T022

**Retain the reference.** On 2026-12-28 the operator removed the
independent historical lookup latency limit. None of the unresolved
rate or checkpoint controls depended on that limit. No new workstation
run was made for this reassessment.

| Control | Finding and disposition |
| --- | --- |
| Sustained demand | The longer reference trace resolved the two exhausted bursts and empty paced third from the five-second probe. Keep both runs and the slow observations. |
| SC-007 rates | Recomputing the [paired-only results](#private-transfer-and-safe-retry) matched all 24 metric records from the 72 observations. Twelve met calibration. Ten missed on bounds alone, one on execution order alone and one on both. Every workload still has a miss. Version 3 lacks the preflight files here. It cannot establish a complete version 4 calibration. |
| SC-005 training | The earlier 102-sample CPU pilot reported stable elapsed time and CPU but [inconclusive save and restore tails](#workstation-latency-retest). It cannot qualify equal work and CPU per unit on the intended fresh and mature workloads. Verified import timing is separate. |
| SC-008 reads | The [training probe](results.md#how-often-training-reads-history) counted 13 historical selections in 376 submissions with transfer, zero without it. The costs depend on locality. Those small controls cannot supply the full matched read matrix or representative frequency. Require exact results, bounded reads and complete samples. |
| SC-009 readiness | The reference checks and [reducer tests](#reducer-verification) establish what the tools reject. New builds and driver pins still need formal same-build controls on each target. The CPU migration rehearsal cannot authorize candidate timing, live changes or adoption. |

For the rate breakdown, compare each unrounded lower and upper bound
and each order estimate to [0.97, 1/0.97]. In the [original table](#hip-calibration-results),
burst 1× whole steps missed only on the AB median of 0.9684.
Burst 10× late steps missed on both the AB median of 0.9500 and
lower bound of 0.9647. All 36 burst observations contained just
90–105 steps and 1,136–1,344 checks in the last third. Moving one
typical group of five steps and 64 checks across the cutoff could
exceed 3% in every case. The second routine save overlapped the last
third in 9 of 12 fresh bursts and none of 24 populated bursts.
Keep the separate fixed-work measurement through both saves and drain.

Before a new study, check the [sizing proposal](#sizing-a-new-study)
against actual completion counts and save placement. A longer window
may improve resolution. It cannot explain the [fresh paced stalls](#what-varied)
or recover the missing preflight. The [targeted trace](#workstation-trace-2026-12-27)
identified rising coordinator cost but did not reproduce those stalls.
Preserve the current hold pending the [operator decision](#operator-decision).

### Which evidence carries forward

The [format-6 comparison](contracts/measurement.md#format-6-comparison)
supersedes the old expanded-output slope for SC-002. Keep the earlier
measurements as diagnostics. They cannot qualify either compact layout.
Use the original publication for evidence and byte counts, independent
format-6 imports for target decisions and equivalent post-activation
fixtures for training. [Phase 11](tasks.md#phase-11--direct-format-6-migration)
adds the missing direct comparisons and release checks.

## What the convergence controls establish

| Check | Local evidence | Outstanding decision or proof |
| --- | --- | --- |
| Import capacity | [Workstation census, CPU imports, scratch and forecast](capacity.md) and `tests/test_migration_capacity.py` | Remeasure the chosen format at each scale, with every copy, index, rollback and next save. |
| Import correctness | [Compact CPU fixtures](import.md#repacking-and-reactivation) cover the direct source, interrupted resume, approved retry, two same-policy repacks and a new catalog epoch on both installed layouts. | Repeat on any replacement engine. Verify operational rollback and historical portability on authorized cuts. |
| Recovery | [Standalone pairs and trial inventory](recovery.md), moved review saves, replay, scoring, independent damage and fallback | Repeat every fault on any compact or split representation. T116 still needs authorized isolated comparisons before selecting or removing trials. |
| Training and reporting | `tests/test_storage_comparison.py` checks independent receipts, replay, CPU attribution, ordinary decoded arrivals, retry, scope and malformed inputs. `tests/test_variety_observer.py` checks a disposable transition and resumed draws. | Small synthetic cases cannot qualify production demand. T073–T074 own operator activation. The current exact default remains in force. |
| Release | [Independent component decisions](contracts/measurement.md#release-decision-record), including missing and inconclusive evidence | Apply to the selected combination and repeat the relevant fault checks. There is no release decision on these controls alone. |

A v1 source with three sparse producing cursors and four recipients
must yield exactly twelve historical occurrences through two activations.
The control also withdraws one recipient, preserving its three occurrences
while reducing reusable links to nine. Small source and review pages
exercise page boundaries. A separate rowid test covers both signed
endpoints, gaps and a later page changed after the first row was read.
The native SQL cursor can spool the result before returning. Limit
the query itself and resume by ordinal. Count the first verified
receipt and all later lookups separately.

T040 exercises the installed resolver through a later epoch with three
new proposals, four recipients, a withdrawal and pre-existing historical
audits. Check each origin and recipient in order, count the historical
links only once in the next activation, and check every review position
with two-row pages. [First-page observations](import.md#sampled-peak-storage)
isolate cursor work from opening and authenticating the save.

### Local checks, 2026-12-26 to 2026-12-27 UTC

The installed release build passed the guest test outside the checkout,
CLI smoke checks and the local CPU suites. The initial parallel run
passed 1,128 tests. The serial suite passed 45, offline compilation
passed one and CPU kernel interpretation passed five. Late paging,
withdrawal and layout-sampling changes received targeted reruns on the
rebuilt wheel, including 131 import and recovery checks and 125 reporting
and replay checks. These overlap the full runs. The locked offline Rust
workspace passed 135 tests. The changed Rust files pass rustfmt.
The workspace formatting check still reports six untouched files.

The private paired-only reduction reproduced the 24 original HIP rate
results exactly. No new HIP data, candidate timings, production writes or
deployment decisions were part of these checks.

### Phase 11 sharded evidence checks

The release wheel at `83cc5072` passed the installed guest check from
outside the checkout, command smoke checks and 1,231 Python tests. The
CPU split ran 1,180 parallel cases, 45 serial cases, one offline AMD
compile and five interpreted kernel cases. The optional storage packages
were available. Triton reported its forthcoming floating-point fusion
default change. The locked offline Rust workspace passed 135 tests.
The two device-only cases were outside this run.

The [two CPU pilots](import.md#sharded-pilot) ran separately from these
suites. Each used six alternating pairs per case, two cases, 24 timed
direct imports, 120 evidence saves and 24 independent process restores.
These runs check storage behavior and identify costs on synthetic inputs.
They do not satisfy the live workload or installed migration gates.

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

The [launcher](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/scripts/pilot-storage.sh) reuses a matching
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

This historical sizing command used an idle HIP workstation. The longer
paired study superseded it.

```bash
bash scripts/pilot-storage.sh --hip-throughput || printf 'HIP probe failed (status %s).\n' "$?" >&2
```

This uses the installed wheel, the training accelerator and disposable
synthetic state. Only HIP modes pass through the render node
and KFD. They leave the training save unmounted. The six cases cover paced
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

### Private transfer and safe retry

Keep the entire printed output directory private. The rate inventory is
`pilot.log` and the following files inside `trial/`.

| Input | Purpose |
| --- | --- |
| `design.json`, `raw.jsonl`, `summary.json` | Frozen design, 72 paired observations and reported outputs |
| `preflight/design.json`, `preflight/raw.jsonl`, `preflight/summary.json` | The six individual controls that allowed pairing |
| `attempt.json`, `retry.json`, `failure.log` when present | Stage, pair boundary, preceding attempt and failure context |

Keep preceding attempts too. A summary is a cross-check. The reducer
recomputes it from the designs and raw rows. Run the following from the
matching checkout with `trial` set to the private trial directory.

```bash
python3 -B -m scripts.compare_storage "$trial"
python3 -B -m scripts.compare_storage "$trial" --paired-only
```

Only the first command checks preflight and paired evidence together.
The second is a diagnostic for a partial transfer. On the supplied
`536ec91b` data it reproduced all 24 metric records, 12 within margin
and 12 inconclusive. The original preflight files were absent. The
launcher and new proofs cannot be verified retroactively. Version 3
remains historical. New full reductions require version 4. Publish only
aggregates. Omit machine pins, private paths, records and logs.

After a failed paired attempt, use a fresh output and supply the original
trial directory with `--continue-from` on the same command. For the HIP
rate launcher set `OEIS_STORAGE_RETRY` to the previous trial directory.
Keep the revision, inputs, boot, CPU affinity, runtime, settings and
filesystem identical. Repeat preflight, keep every complete pair in order
and repeat both positions of an interrupted pair. Never discard a complete
slow pair or join results after changing a pin. An interrupted preflight
without paired records needs a fresh preflight.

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
including the slowest trial. The independent [timing probe](https://github.com/grugnog/oeis-learn/blob/76d89fb978bcb17f6697cbdec8c919e954a21fac/specs/010-reduce-discovery-storage/timing_probe.py)
agreed on the ratios, order medians and upper bounds. Every trial had
continuing demand, reconciled its drain and reproduced its own roots.
The full traces, including drain, completed 32,832 offers, 525,312 fresh
checks and 50,112 updates. Each trial saved twice, saved at shutdown
and reopened independently.

The [current estimator test](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/test_storage_comparison.py)
uses a fixed input with an independently calculable binomial distribution.
The [original timing script](research.md#isolating-one-repeated-field)
remains available with its input data.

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
  seconds, including verification and [independent replay](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/fixtures/storage_replay.py).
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

## Trace one group at a time

Use a release wheel and a private **new** directory outside the checkout.
The development command runs two pairs per case, alternating trace order.

```bash
python -m scripts.profile_storage "$work/groups" --trace-groups --waves 240 --repeat 2
```

Each pair uses fresh paced and separately populated 10× burst conditions.
Observe the real training loop and optimizer on injected fits. Verify
identical demand, individual delivery receipts, releases, work, clocks,
learning replay and restore before interpreting any phase. The driver
installs instrumentation in the traced subprocess only. It separates
preparation, startup, the timed interval, restore, verification and replay.
Each group partitions owner wall and thread CPU. GC, worker service, Linux
process, scheduling and I/O counters overlap these spans. An unavailable
counter stays unknown. Keep slow groups including initial worker setup.
These stress cases deliberately drain each group and trigger extra
learning. They cannot establish representative production rates.

The workstation equivalent, `bash scripts/pilot-storage.sh --hip-trace`,
runs one trace/control pair per case. The [combined command](quickstart.md#compare-real-format-6-samples-and-trace-hip)
adds a separate CPU comparison of installed layouts before the same HIP
diagnostic. The device question is the source of the unusual delays on
fresh paced inputs. Both layouts use the same active training tables.

### Workstation storage samples

The [sampler](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/fixtures/format6_cut.py) holds the producer's
shared lock, checks the published head and seeks in immutable images.
It rejects nonempty WAL or rollback journals and rechecks input stamps.
The command uses the following two cases once each.

- **Spread** selects one seeded position in each of 256 equal intervals
  of event rowids. Seeks advance to the next event. Gaps and collisions
  can bias or reduce coverage.
- **Reuse** keeps those events and adds up to the same number again,
  drawn round-robin from the first indexed occurrences of each sampled
  result. It runs only when the result index yields extra occurrences.
  The first case runs SQLite first, the second runs Parquet first.
  These are different workloads, so order effects remain possible.

The sampler keeps actual admission order, generation numbers, prompts,
programs, qualifications, metadata, representative seals, guest modules
and reachable rewrite chains. It copies catalog rows and available
original files for recipients and attempted entries. When the reader
must recover an offset or large main term, the sampler also copies the
pinned Git blob into an independent bare repository and verifies its
object ID. The sample reports the count in `main_entry_blobs`. Missing
rewrite histories stay missing. The global template set has no event
foreign key. Seeded digest seeks sample real keys in the first period at
the prior census ratio of 34,837,741 templates per 29,970,545 events.
The report includes counts and coverage for sampled dependencies. A full
scan of the operator's publication and its training seal is out of scope.

Subset manifests, a deterministic test learner and an empty pending
queue enable the ordinary direct importer. The sampler never loads the
operator's optimizer. The independent reader and expanded control check
the ordered stream and target decisions. Both compact layouts start
from the same private input with one checker, 128 rows per block and two
blocks per shard, subject to the shared byte budget. The pilot measures
preview, installation, reopening, random points and pages, aggregates,
full review, active receipts and donors, a second save and restoration
of its complete ordered export. It avoids executing arbitrary archived
programs. The next learner update is checked on each disposable copy
with active support. With no support, donor, receipt and learning probes
are unavailable.

Compare discovery bytes including all shards, installed bytes through
the next save, sampled peak extra allocation and individual CPU and wall
times. Raw timing pairs contain wall and process CPU nanoseconds in that
order. The summary reports median wall milliseconds. The growth estimate
divides the difference between the two images by added occurrences. It
includes template growth, origin differences, page rounding and shard
boundaries. Use these measurements to refine capacity scenarios. Fixed
costs, warm caches, sparse coverage and the small number of observations
leave full migration duration, peak fit, sustained rates and adoption open.

#### Local check of the combined command's storage stage, 2026-12-27

The default sampler and both installed writers took 122 seconds together
on the isolated CPU test run, including interpreter startup. The stopped
input was the generated 2,048-event balanced control. The first sample
covered 256 events across 45 generations. The second covered 478 events
with the same 245 results. Both layouts matched the ordered control and
each other through the second save, independent reopen and next update.

| Events | SQLite discovery bytes | SQLite + Parquet discovery bytes | Shards | SQLite / hybrid review ms |
| ---: | ---: | ---: | ---: | ---: |
| 256 | 2,650,112 | 2,158,592 | 1 | 214 / 1,349 |
| 478 | 2,842,624 | 2,367,488 | 2 | 419 / 3,050 |

The generated input shared one program structure and one compiled
module. Real admission diversity, b-file lengths and filesystem latency
can change both the timing and the size trade-off. Use the workstation
samples to check those effects before drawing conclusions.

### Held-out storage samples

The [held-out command](quickstart.md#collect-an-independent-format-6-sample)
reconstructs the two calibration selections above from the locked
publication. It excludes their result IDs and every occurrence of those
results. It also excludes the global template keys selected by the longer
calibration stream. Entries, structures, the shared guest and other
dependencies can legitimately recur. The unit held out is a result with
its admissions. Check the publication and both calibration row digests
against the original run before claiming independence.

Seed 10074 makes 1,024 stratified event seeks. An excluded result or
duplicate seek can reduce coverage. The second selection adds up to the
same number of sibling admissions for these fresh results. It includes
the first selection, so the two estimates are correlated. The sampler
reports coverage by thirds of the source rowid range, distinct generations
and entries, largest group, checked layouts, payloads and exclusions.
It never issues a full count against the real archive. Large gaps, heavy
reuse or few observed long tails limit generalization.

The pilot records consecutive, exclusive wall intervals for preview and
installation. The latter already includes the fresh-process restore.
The separate reopen and next save are independent operation samples.
Commit spans are a breakdown of evidence preparation and must not be
added to the enclosing phase. First and last full commits supply the
early and late rates. Check the throughput of the intervening full
commits too. Draining a prefetched queue can flatter the last interval.
A short final commit contributes to observed time.
With fewer than two full commits there is no late comparison.

For each layout the report explores 29,970,545 events at the fastest
and slowest observed full-commit rates. One scenario keeps all other
work fixed, another scales it with event count. These sensitivities can
miss nonlinear costs in index creation, catalog checks and restoration.
The discovery projection holds raw bytes per event constant, including
fixed costs. Per-device peaks during conversion and the next save are
sampled simultaneously within each phase. Never sum phase maxima or
credit scientific evidence against disk requirements. Full phase rates,
device bounds and the effect of the real optimizer remain unknown.
Use the existing migration forecast before considering any full import.

#### Local held-out rehearsal, 2026-12-28

Ran the installed CPU command at application revision `77ad3ef9` on
a disposable `stopped(..., shared=2048, sample="balanced")` publication.
The sampler reproduced the original 245 results and excluded those
results and 455 template keys. It retained 611 other results spanning
45 generations. Both layouts matched the control on each input, including
the second save, independent ordered read and next learner step.

| Cut | Source rowid thirds | Events | Full commits | SQLite discovery bytes | SQLite + Parquet discovery bytes |
| --- | --- | ---: | ---: | ---: | ---: |
| Spread | 266 / 268 / 261 | 795 | 3 | 5,664,768 | 4,427,776 |
| Nested reuse | 397 / 384 / 398 | 1,179 | 4 | 5,824,512 | 4,653,056 |

The comparison took 113 s and produced a 39,842-byte review ZIP with
only the status and comparison report. The largest result group had two
admissions. This fixture cannot demonstrate heavy fan-out or real program
diversity. Linux did not expose child process lists during sampling.
Open, unlinked files in descendants may be missing from peak measurements.
Both reports correctly left full-duration and peak bounds unknown.
The real held-out and 401,000-event comparisons remain separate.

### Local CPU findings, 2026-12-26

Ran the development trace against a release wheel of `cad7e1bd`, Python
3.12.14 and CPU Torch 2.15.0 on shared Linux with a four-core quota.
A private snapshot of the driver and fixtures isolated the timed work
from later edits to the reducer and retry handling. Tests ran separately.
All eight observations passed the work checks on reanalysis. Each ran
240 offers through 3,840 fresh verdicts, two routine saves, shutdown,
independent restore and actual learner replay. Paced runs had 480 updates
and identical delivery and final states within both pairs. Burst runs had
300 updates and different valid delivery orders. Each reproduced its own
ordered state and next step. The initial history had 1,280 verdicts
in the burst case. Both cases concentrate new work on the same 16 entries.

| Case and round | Untraced s | Traced s | Traced / untraced | Post-stop replay s, traced |
| --- | ---: | ---: | ---: | ---: |
| Fresh paced, off first | 79.74 | 64.97 | 0.815 | 53.43 |
| Fresh paced, on first | 67.09 | 67.50 | 1.006 | 53.15 |
| Populated burst, off first | 60.08 | 63.98 | 1.065 | 46.04 |
| Populated burst, on first | 63.71 | 68.05 | 1.068 | 45.62 |

The burst pairs suggest 6–7% tracing overhead. The first untraced paced
run was unusually slow. Its first group alone took 5.91 s versus
2.20–2.49 s for the other three paced observations. Its full difference
remains unexplained. The two orders are diagnostics, far short of a
confidence bound. Keep tracing off in comparison arms.

The table gives first-third → last-third medians per traced group,
in milliseconds except for rows. Each paced group handles one offered
fit and each burst group handles four. The two band spans are summed
per group before taking the median. Medians of distinct phases do not
sum to the median wall time.

| Case | Wall | Owner CPU | Rows refreshed | Native projection | Python materialization | Publication | Band queries | Worker wait and drain |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Paced 1 | 152 → 353 | 129 → 320 | 648 → 3,208 | 13 → 93 | 8 → 37 | 11 → 46 | 5 → 31 | 22 → 28 |
| Paced 2 | 152 → 366 | 127 → 330 | 648 → 3,208 | 12 → 99 | 7 → 39 | 10 → 49 | 4 → 33 | 22 → 28 |
| Burst 1 | 609 → 1,387 | 583 → 1,337 | 3,984 → 8,984 | 103 → 312 | 42 → 111 | 105 → 311 | 66 → 232 | 23 → 27 |
| Burst 2 | 695 → 1,331 | 634 → 1,288 | 3,936 → 8,976 | 114 → 300 | 47 → 113 | 121 → 298 | 69 → 226 | 34 → 30 |

The late groups spend most wall time on the owner CPU. One four-fit
group adds 64 supports but can refresh thousands of rows across multiple
publications. In paced runs median combined learner spans rose from
64–66 to 71–72 ms. Investigate narrower affected-key refresh, repeated
publication reads and qualification-band queries first. Verify ordered
support, origin-only changes, draws and rollback before any optimization.

The slowest group in each trace was the first. Worker selection took
1.83–2.31 s during those groups. Later individual pauses overlapped
main-thread GC for up to 350 ms in the observed slow groups. Per traced
run the group counters recorded 1.98–2.22 s of GC, 0.19–0.21 s of
owner run-queue delay, at most 3 ms of cgroup throttling, no major
faults and zero physical read bytes charged to the parent. Worker CPU,
writes, warm cache effects and unobserved host interference remain
distinct. These results identify repeatable CPU costs. They do not
explain the earlier extreme HIP stalls. No broad HIP campaign is
justified from this control.

### Workstation trace, 2026-12-27

The combined diagnostic at `8f61c7de` reported storage exit 1 and trace
exit 0. Keep the HIP observations and retry only the CPU storage stage.
All 11 driver and fixture digests matched that revision. Recomputing the
Radeon 8060S (gfx1151) results from raw traces reproduced both summaries. Each
observation finished 240 offers and 3,840 checks, saved twice and at
shutdown, reopened independently and reproduced its own recorded order.
The burst runs differed in completion order. Both pairs agreed on
verdicts, learner and optimizer state, draws and next update.

| Synthetic workload | Updates | Control s | Traced s | Traced / control | Traced post-stop replay s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Fresh paced | 480 | 32.55 | 32.88 | 1.010 | 25.44 |
| Populated burst | 300 | 24.37 | 24.77 | 1.016 | 20.17 |

The table below gives first-third and last-third medians per group.
Active time removes deliberate pacing. Refresh includes the native
projection, Python materialization, changed entries and length updates.
Publication includes linking. Band queries bracket publication. Each
column sums separate intervals within a group before taking medians.

| Workload | Rows refreshed | Active ms | Refresh ms | Publication ms | Band queries ms | Learner ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Paced, one offer | 648 → 3,208 | 68 → 146 | 10 → 65 | 5 → 18 | 2 → 12 | 20 → 22 |
| Burst, four offers | 3,856 → 8,976 | 238 → 466 | 71 → 185 | 44 → 105 | 26 → 77 | 64 → 52 |

Together refresh, publication and band queries used a median 66% and
79% of active group time in the last third. Nearly all that time was
on the coordinator CPU. These fixtures concentrate new structures on
16 entries. Test incremental updates to changed structures and per-entry
aggregates against ordered draws, changes of origin and withdrawal.
Production gains depend on how often real entries accumulate many
structures. This trace compares instrumentation on and off on a single
build. It provides no ranking of storage layouts.

The extreme earlier stalls did not recur. After the opening group, the
longest traced groups took 321 ms and 656 ms, including 166 ms and 172 ms
of main-thread garbage collection. Across those remaining groups the
coordinator recorded no major faults, 4 KiB of physical reads in total
and under 5 ms of scheduling delay per case. There was no CPU throttling.
One pair per workload cannot close T022 or explain the earlier outliers.

#### Format-6 capture and retry

The two samples from checkpoint 48 covered 45 generations and 226 entries.
The larger sample grew from 256 to 512 events with the same 226 distinct
verdict objects. Reachable rewrite records grew from 190 to 394 and
their uncompressed size rose from 641,892 to 1,394,038 bytes. Duplicate
results can still require different original programs and rewrite evidence.

The temporary catalog lacked the Git object for A102609. Projection
failed before either layout ran. The catalog sampler now carries the
required original records. A local, isolated test using three packed
main-entry blobs and both recovery paths matched the original visible
projection and passed both installed layouts at 256 and 478 events.

The first storage-only retry stopped during capture. The sampler rejected
all paths inside the bare repository, including Git LFS b-files. The
earlier fixture had used only inline Git b-files. A local Git LFS catalog
reproduced the failure. The sampler now accepts only the declared LFS
object's exact path inside the repository. A disconnected sample recovered
the same visible terms from a single-offset entry and its LFS b-file.

Repeating the local comparison with a mixed catalog (963 LFS and 106
inline b-file entries) took 80 seconds. Both layouts passed save, restore
and replay on the same 256 and 478 events. The source archive and catalog
remained byte-for-byte unchanged.

The retry at `4e1880b9` matched the original publication and sampled row
digests at both sizes. Each sample included five original Git entries.
SQLite completed the 256-event case in 7.9 seconds including capture and
control preparation. Its first discovery image and commit used 1,482,752
bytes against 2,166,784 allocated in the sampled format-6 archive and
lineage store (31.6% less). This excludes the learner, working copy,
staging and second recovery point. The ordered export and expected roots
matched. This single small sample leaves the full migration ratio open.

During Parquet installation, Linux denied the peak observer access to a
process's file descriptors. The observer exited and the next phase marker
hit a broken pipe. There is no paired result from this attempt. The
observer now records restricted descriptor or child-list access in
`proc_gaps` per phase. It counts affected polls even between recorded
highs. A poll at a phase boundary belongs to both adjacent phases.
Peak deltas can miss unlinked files on affected devices. Errors reading
the measured files still stop the comparison.

In an isolated CPU run, Linux denied descriptor access on every poll
and the kernel lacked per-thread child lists. Both layouts completed
at 256 and 478 events. Each reported both gaps in all six phases.
The work digests, first discovery allocation and total installed
allocation after the next save agreed with the earlier local comparison.
The samples cannot establish a complete peak. Use the
[storage-only retry](quickstart.md#compare-real-format-6-samples-and-trace-hip)
to measure the actual stopped samples.

## Sizing a new study

**Proposal for review.** Preserve the existing protocol until approved.
The 72 earlier HIP observations consumed 3.51 h of measured child lifetime
through the parent's last sample. This excludes preflight and separate
reopening. Their per-run allocation peaks sum to 12.78 GiB. Adding peaks
is a scale indicator only. It cannot estimate simultaneous free space or
bytes written. The existing 17-block matrix requires
6 cases × 12 positions × (17 fixed-work + 1 timed) = 1,296 training
runs and 3 fan-outs × 12 × 17 = 612 cold-read blocks just to calibrate.
At the earlier cost this is roughly **63 hours** and 230 GiB of summed
peaks before reads, preflight and the additional learner proof. The
stopped cases would also copy a full private input 432 times
(2 patterns × 12 × 18). For a cut of size S this is 432 S of logical
input, plus journals, scratch and outputs. Size peak by simultaneous
assets on each actual device, including both retained saves, the restore
and reserve. Never substitute the summed figures for that check.

| HIP case | Median last-third steps / checks | Paired log SD in percent, steps / checks |
| --- | ---: | ---: |
| Paced fresh | 144 / 1,152 | 40.6 / 40.7 |
| Paced 1× | 134 / 1,088 | 2.1 / 3.2 |
| Paced 10× | 114 / 912 | 5.2 / 5.6 |
| Burst fresh | 104 / 1,312 | 5.4 / 6.1 |
| Burst 1× | 105 / 1,296 | 5.4 / 4.9 |
| Burst 10× | 99 / 1,232 | 2.9 / 1.6 |

These are sample deviations of six B/A log ratios per case, with BA
positions reversed. In a 12-second late third, one burst group can move
five steps or 64 checks across a boundary. At 99 steps and 1,232 checks
that is about 5% each. At least 167 steps and 2,134 checks would put a
single group below 3%. Longer windows alone cannot settle the fresh
paced pauses. Isolate the cause before investing in more repetitions.

1. **Sizing only.** Once the cause is understood, first price one
   reference observation per distinct operation and age. Use the same
   cache, hardware, demand, real verification, scratch and save placement.
   Expose per-case seconds through reaping and reopening, bytes copied,
   bytes written and high water. Multiply by both positions and the
   blocks below, include cold-reader setup and release disk between arms.
   Stop for review if the proposed study cannot fit. Preserve all data.
2. **Duration.** A prospective first check is 72 seconds, 672 paced
   and 1,152 burst offers (one suffix per arm). The doubled window is a
   granularity hypothesis. Verify nonempty thirds, sustained outstanding
   demand, exact boundary deltas and the locations and overlaps of
   both saves before pairing. Report changing costs instead of scaling
   the 36-second rate linearly. Avoid scheduling a routine save near
   a third boundary by chance or tuning its placement after timing.
3. **Equal work.** Price one fixed-work run per position with the
   original 336 and 576 offers, full drain and two scheduled saves plus
   final publication. With six reference pairs that is 72 fixed-work
   runs, about 3.51 h at the historical child cost. Count each fixed
   and timed stopped case once per position (48 S during calibration).
4. **Dedicated tails.** On matched pinned cuts collect one cold restore
   and each cold read with its warm requests per block, and two routine
   publications per matched save block. Use independent processes and
   preselected checkpoint opportunities. Do not manufacture replicas by
   timing cached calls or including final shutdown as a routine save.

| Pairs | Blocks for each cold operation per position | Blocks for two-save opportunities per position |
| ---: | ---: | ---: |
| 6 | 17 | 9 |
| 12 | 9 | 5 |
| 24 | 5 | 3 |
| 48 | 3 | 2 |

Each column rounds up to at least 100 samples per operation per arm and
stratum. Charge the dedicated blocks separately, including any additional
copies. Verify that the pinned cuts reproduce the intended checkpoint
size and churn. If this cannot be established, retain full matched
blocks and reprice. Separate blocks would require a new versioned
collector and reducer. The current matrix still bundles the replays.

5. **Freeze and stop.** Use six adjacent balanced A/A pairs, alternating
   AB then BA, for sizing. For planning only compare
   `1.645 × paired log SD / sqrt(pairs)` with the log margin and check
   expected tail precision by whole-pair resampling. Choose the smallest
   of 12, 24 or 48 that covers all primary metrics in each stratum. Even
   48 would leave about 9.6% estimated half-width for fresh paced steps
   at the old noise level. Hold if none suffices. Lock the selected count
   before formal A/A on the frozen manifest, then require both order
   medians and the prescribed confidence bounds. Keep the 10,000 draws,
   seed 10, whole paired blocks within order, stopping and exclusion rules.
   No optional extension to obtain a pass. Preserve slow observations.
   A failure or inconclusive calibration keeps candidate timing closed.

## Method

Use two installed environments on the same device for the full study.
The following is the existing **bundled** matrix example, on hold.
The 48 pairs are illustrative. Select a count prospectively using
separate reference sizing before locking the manifest. Use
`--accelerator hip` in both commands for a separate HIP study.

```bash
common=(--matrix --candidate-python "$OTHER_PYTHON" --pairs 48 --repeat 17 --seconds 36 --waves 336 --burst-waves 576)
python -m scripts.profile_storage "$work/aa" "${common[@]}"
python -m scripts.compare_storage "$work/aa"
# Continue only with qualified A/A measurements.
python -m scripts.profile_storage "$work/ab" "${common[@]}" --calibration "$work/aa"
python -m scripts.compare_storage "$work/ab" --calibration "$work/aa"
```

The version 4 design pins the installed wheel RECORD, native file,
reported revision, accelerator, guest, SQLite flags, library versions,
host, worker settings, CPU set, device, driver and fixtures. Each worker
process opening the study, training, reading or independently restoring
checks installed files and actual pins. An A/B claim requires the pinned
`14ddde5e` release and a distinct candidate. Unknown, earlier, incomplete
and changed designs cannot qualify. Record every exclusion. Never pool
different hosts, builds, ages, devices or arrival patterns.

The stopped-copy option measures live training on equivalent activated
states. Supply paired test fixtures readable by the respective builds.
Do not pass the production format-6 archive to this harness. The direct
migration has its own [timing protocol](contracts/measurement.md#direct-migration-time).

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
When the two builds read different layouts, place the candidate copies
in `converted/control/` and `converted/held-out/` under the same root.
Use the same directory structure and identical ordered fit trace as
the corresponding source. The collector pins each physical inventory,
then requires an equal logical opening export across arms before
accepting a pair. The export includes the policy, catalog, work, epochs,
review positions and learner continuation. A different directory hash
cannot establish disjoint work. Control and held-out fits and producing
cursors must be disjoint. The two-page-size CPU control exercises this
distinction on private copies. No workstation conversion was performed.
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

Record the coordinator process CPU delta and add any CPU spent on
delegated coordination for SC-005. The current replay delegates evaluation
only. Keep a conservative inclusive guard adding **all** concurrent
worker CPU. Measure live Linux process clocks at entry, then waited
child usage through close. Reconcile the startup,
measured and postprocessing process intervals with child totals and the
parent's independent wait measurement, including interpreter shutdown.
A missing or reset clock holds the comparison.

Recompute each third from nanosecond receipts for fresh verdicts and
applied updates. Timed intervals include the start and exclude the end.
A completion exactly at the deadline belongs to the drain. Reconcile
releases, visible delivery, pending training, outstanding owners and ages
at the cutoff and all remaining obligations after drain. Check generation
sequence, publication windows, continued learning and fresh-process restore.
Synthetic offers require 16 fresh verdicts and 24 guest executions each,
with 24 comparisons per resolved recipient. Resident page hits do not
measure avoided calls. Keep differing stopped-cut execution work unresolved
unless reuse accounts for it independently.
Fixed-work thirds must account for the entire elapsed window and all
completed work. Reject fractional counts and unmatched windows even when
both arms report identical rates.

For each run replay the actual publication order and learner tickets
in a separate store after stopping. Compare rebuilt publication,
learning and membership roots. From the original learner state, replay
the actual ordered support, weights and draws through real updates.
Compare optimizer, model, version, RNG and a subsequent deterministic
step against a private restore. Compare final results directly across
identical orders. Across arms compare logical starting
cuts, offered IDs, completed work, drain, saved generation IDs,
order-independent verdicts and membership. Check cold and warm point
reads and 64-item donor pages against their exact outputs. Each cold
measurement includes opening in a fresh process and verifying the save.
The OS page cache is unmanaged. Check the cold duration against the sum
of open and first request. Require more than 20 clock ticks per duration
to preserve the original measurement precision. Reconcile each read
with its untimed SQL counts. Require nine sets of counts, one per cold
or warm request. The counted payload and metadata queries must each
stay within one for a point and 64 for a donor page. Inspect the
requested identities and decoded records independently.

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

For a complete read block, each arm's `reference` or `observed` value
is a nearest-rank p95 in nanoseconds. Report the B/A `ratio`, AB and
BA `orders`, and `lower` and `upper` ratio bounds even for noisy reads.
The `work` digest covers the number of unrelated donors, starting cut,
ordered request pages and both sets of results. Include the calibrated
and candidate summaries, training frequency and investigation in the
[release review](contracts/measurement.md#release-decision-record).
In either phase, a read stratum's `pass` establishes admissible data.
Its timing is diagnostic. Saves and independent restores keep their
separate SC-005 limits.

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

Phase 16 tests exercise a twofold pooled p95 change with order ratios
of 2 and 0.5, and a separate noisy result with bounds of 1 and 2.
These controls preserve the read observations in A/A and A/B. Six
cold and 48 warm samples per arm still yield exploratory estimates
when every planned block is present. They remain inconclusive below
100 per operation. Missing blocks, changed results, excess loads or
missing training counts hold the affected review. The same 6% increase
in save or restore p95 holds calibration and fails a candidate test.

## Interpreting estimated variety

The experimental `hll-v1` report can decrease while distinct inputs
increase. At calibration seed 26001, distinct key 111,806 reduced empty
registers from 1,024 to 1,023. The estimator switched from linear counting
to the harmonic estimate and the report went from 113,565 to 113,345
(−220). Both estimates are within 3% of their exact counts. A signed
delta is uncertainty in two estimates. It cannot identify lost history
or count new unique templates. Keep exact draw and repeat counters
separate. The native, restored and uninterrupted states must agree.
This calibration example leaves the independent SC-010 matrix and
approval requirements intact. A different estimator requires a version
change and fresh validation.

### Held-out synthetic counts

On CPU wheel `cde49ac2` the installed observer passed all 44 cells.
For every size each of four streams used the same distinct keys in
100 independent seeds (31,000–31,099). The unique stream, four copies
per key, ten draws per key with a hot first key, and a seeded shuffle
agreed on every register, estimate and restored byte. All 100 seeds in
**each** stream met the 3% error criterion at every size. The empty
stream was exactly zero. The table reports the worst case in each
stream, which was identical across the four.

| Distinct | Largest absolute error | Largest snapshot plus metadata, bytes |
| ---: | ---: | ---: |
| 0 | 0 | 33,146 |
| 1 | 0 | 33,146 |
| 32 | 0 | 33,147 |
| 100 | 2 | 33,148 |
| 1,000 | 11 | 33,149 |
| 10,000 | 94 | 33,150 |
| 80,000 | 1,314 | 33,150 |
| 110,000 | 2,371 | 33,151 |
| 113,500 | 2,459 | 33,151 |
| 120,000 | 1,496 | 33,151 |
| 1,000,000 | 12,694 | 33,152 |

Reproduce from the checkout with the installed wheel. Keep the raw
observations private. This is an accuracy check, so separate processes
may handle independent seeds. Stop it before measuring time.

```bash
PYTHONPATH="$PWD/tests" python -m fixtures.storage_variety "$work/accuracy"
```

Each draw enters the native observer, including duplicates. A separate
set verifies the population and a Python reference recomputes register
values. The reducer rejects duplicate seeds and changed draw counts.
The measured payload excludes file allocation and database overhead.
A separate run of `python -m fixtures.storage_variety "$work/draws" --confirm`
used seed 48023 and the installed CPU proposer to record 96 independent
submissions, including 40 failed fits and 30 distinct new keys. The
exact run performed 98 optimizer steps. A fresh observer consumed the
recording in order, including duplicate keys and the nine historical
strings. Its state matched the independent registers after restoring
at both the halfway and final cuts. Both reported 39 at the end. This
held-out stream is locally generated. It supplies no distribution or
timing claim for a workstation archive. Continue exact counting by
default.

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

### Matched independent draws

At `cde49ac2` the six isolated CPU processes used 1,024 seeded
templates plus nine legacy strings and the same 32 independent
submissions. There were 21 failed fits and 34 updates per process.
All three paths matched the complete draw and fit trace, both save
boundaries, failure receipts, resumed learner and next update in both
orders. Exact membership finished at 1,049. Time is wall milliseconds
in forward / reverse order. Observer probing is included in training.
The save column sums both pauses.

| Observer | Probe | Training outside saves | Saves | Restore | Work image bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original exact | 6.46 / 2.29 | 4,635 / 4,297 | 431 / 445 | 233 / 290 | 1,179,648 |
| Compact exact | 5.40 / 3.18 | 4,421 / 4,542 | 470 / 416 | 376 / 265 | 1,036,288 |
| Estimated | 0.10 / 0.18 | 4,531 / 4,772 | 454 / 478 | 233 / 303 | 987,136 |

The bounded observer took 33,089 serialized bytes in this period. It
eliminated exact promotions on this disposable run. It did not show a
stable training advantage. The compact exact table also kept all keys
and had a smaller image. The timing varies enough to preclude a speed
decision. Exact historical keys, earlier summaries and first publication
remain required even for an approved new reporting period.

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

Checkpoint calibration remains inconclusive. The earlier CPU summary
reported 102 observations per operation per arm. The p95 restore ratio
was 1.052 with bounds 0.972–1.089. The p95 routine save ratio was
0.915 with bounds 0.831–1.522 and order ratios 1.250 and 0.831.
Neither fits the two-sided calibration range [1/1.05, 1.05]. These
figures come from the earlier report. The paired HIP rate records
cannot replace the original CPU replay blocks. Preserve every sample
and predeclare any warm-up.

### Operator decision

After the [paired HIP run](#hip-calibration-results), the operator chose
further investigation under the existing thresholds. The subsequent
[SC-008 revision](#phase-16-reassessment-of-t022) affects only historical
read latency. Follow the [decision procedure](contracts/measurement.md#unresolved-thresholds)
before changing any other limit.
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

## Phase 17 — Operator boundary

At `bd5ab081`, run the installed Python 3.12 wheel with PyArrow 27
on disposable format-6 inputs. The shell tests use a Podman stand-in
to check the managed catalog, producer and private locks, explicit
operation selection, failure exit, review ZIP, CPU-only mounts, scratch
directory and read-only source and catalog. The real guest exercise
uses local Docker without networking, mounted wheel and dependencies
on `python:3.12-slim-trixie`, read-only inputs, one writable private
volume for stage, destination and scratch, and one thread per library.
No HIP device, operator state or production installation is involved.
The minimal guest reported an unavailable NumPy bridge. PyTorch completed
on CPU. This does not validate the workstation's Podman or ROCm build.

| Disposable source | Observed preflight | Projected files | Compressed review | Follow-up |
| --- | ---: | ---: | ---: | --- |
| 19,000 events | 2.77 s | 19 | 2,717 bytes | No stage or destination |
| 640 events | 1.98 s | 1 | 2,605 bytes | Prepare, reopen sealed preview, explicitly install, repeat same approval |

Times exclude interpreter and container startup. The small checkpoints,
catalogs and data volumes make proportional extrapolation of these times
unreliable. Both reviews contained only aggregate `preflight.json`. The
second prepare checked the first sealed report. Neither prepare exposed
a destination. The separate approved operation completed a fresh restore.
An idempotent second call returned the reviewed digest. The retained
format-6 archive matched the input byte for byte.

The [operator tests](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/test_migrate_storage.py) also interrupt
immediately after a committed shard, check progress through the resumed
prefix and independent pass, enforce the initial reserve under later
pressure and reject a changed installation, original database or catalog.
They cover missing pins, overlapping paths, indirect stages, active
writers, wrong approval and damaged shards. The regression in
`test_installed_evidence.py` substitutes a different valid layout and
requires the comparison with the source to reject it before sealing.
The [file-count exercise](recovery.md#phase-17--file-count-at-the-stopped-census)
and [CPU timing trials](import.md#phase-17--preparation-and-independent-verification)
use distinct inputs and measure different costs.

### Installed CPU validation

The locked release wheel at `bd5ab081` passed the following groups in
sequence. Run the [CPU and offline commands](../../tests/README.md)
with both optional storage readers installed. Do not overlap throughput
trials with this suite.

| Check | Result |
| --- | --- |
| Storage, WASM, learning-step and timing probes | 4 passed |
| Rust workspace and native PyO3 library | 136 and 26 passed |
| Launcher syntax, CLI help and installed guest outside the checkout | Passed |
| Parallel Python, four workers | 1,385 passed in 795.53 s |
| Serial Python including the 8,193-owner recovery | 45 passed in 816.91 s |
| Offline AMD compile and Triton CPU interpreter | 1 and 5 passed |

An earlier development overlay triggered six wheel-origin rejections.
All passed against the installed package with the original checks intact.
Offline compilation warned about Triton's default FP fusion setting.
The whitespace check passed. `cargo fmt --all -- --check` still reports
the same six unrelated Rust files, byte-identical to the Phase 16 log.
No Rust sources changed here. No workstation migration, installation,
training or GPU run was performed. T022 and T082 remain open.
