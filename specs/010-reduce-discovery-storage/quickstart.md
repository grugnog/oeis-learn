# Validation guide

## Current command map

The generation-48 [workstation study](convergence-migration.md#workstation-evidence-and-operator-choice),
guarded preparation, installation and [first restart](first-restart.md)
are complete. Keep the launcher, checkout, driver files, image and input
paths at `fde6f6ad` until the [explicit directory exchange](#use-the-default-state-directory).
Retain the preflight review, [external review](migration-review.md) and rollback files.
Keep training stopped. The synchronous and fixed-worker trials and all
[three automatic trials](checkpoint-verification.md) passed. Retain their
reports and logs. No repeat conversion or checkpoint trial is due.
Check the [release review](results.md#release-review-after-phase-34)
and [branch requirements](convergence-recovery.md#branch-reconciliation)
before considering further workstation work.
Preserve the [401,000-event study and both earlier workstation samples](results.md#reconciliation-of-the-two-workstation-reviews)
and the [third rehearsal](results.md#phase-17--layout-selection-from-the-third-workstation-cut).
Earlier commands remain here for reproduction. Local development needs no training save.

### Workstation checker study

The [completed study](convergence-migration.md#workstation-evidence-and-operator-choice)
selected four checkers on this workstation. The portable default and
the matched engine control still use one. The standalone calibration
launcher has been retired. No repeat or resume is due.

For historical reproduction use the [original procedure](https://github.com/grugnog/oeis-learn/blob/f4f81606c3346f859a1105b54da00c1038d4a702/specs/010-reduce-discovery-storage/quickstart.md#workstation-checker-study)
and a detached checkout of the **recorded** revision. Keep its image,
settings and read-only inputs together. Do not pull a newer revision
into that checkout. The later resume records belong to their own builds.
See [the retained controls](cleanup.md#phase-26-preparation) for the
distinction between checker calibration and the open engine comparison.

### Read-only format-6 preflight

This step is complete for generation 48. For reproduction use a clean,
detached checkout of `fde6f6ad` with the same stopped publication.

```bash
./scripts/migrate-storage.sh --preflight
```

Allow **10–25 minutes** for planning, plus image setup if needed. This
is an estimate. The original authentication took minutes. One earlier scan took 314 seconds. It covered
65.6 GiB at the old rollback boundary. The current scan includes prior
scoring assets and also checks 30 million event
memberships, the training seal, 34.8 million template keys and catalog
dependencies. The private rehearsal authenticated small copies. Its
capture time cannot predict the full scan. Slow catalog or foreign key
checks can extend this substantially. The heartbeat continues once a
minute during long scans. No timeout or training run is involved.

Use the same `OEIS_RUN` and `OEIS_CATALOG` as the rehearsal. Defaults are
`$HOME/oeis-state` and its managed catalog, falling back to
`$HOME/oeis-corpus-001`. This command expects the original catalog revision.
It checks out no files, holds the existing shared writer lock and mounts
both inputs read-only in a CPU-only Podman container without networking.
It verifies the installed wheel and loads the real checkpoint on CPU.
The build can use the network and local image cache. Choose an existing
writable parent on the intended destination volume with `OEIS_STORAGE_ROOT`
(default `$HOME`). The launcher creates a private `oeis-migration.XXXXXXXX`
directory there for logs, pins and temporary work including checkpoint
scratch. It creates no stage, installation or approval. If desired set
`OEIS_RESERVE_BYTES` to raise the protected space above the default.

Return **only the printed `review.zip`**. Keep the workspace, matching
image, source, producer, catalogs and independent backup. The archive
contains aggregate measurements and the publication fingerprint used by
the rehearsal. On failure check the private log for the exception.
Confirm the same head and source census, current blockers, free bytes
and inodes, projected margins through the next save, stress case,
training growth and duration uncertainty. Review the
[asset and sharing assumptions](capacity.md#phase-17--workstation-recalibration).
Unknown capacity, especially for a population outside the measured
reuse range, needs a decision. A completed scan confers no approval.

### Legacy loop probes

The first scan counted 107 outstanding samplers. The calibration
subsequently found 107 waiting and zero dispatched. Its opt-in was
a simulation. The next fresh scan validates the complete training
policy, winner values and ordered witnesses again. Check the
decision in `capacity.loop_probes`. A dispatched sampler has no pending
qualification owner. A retired sampler contributes no fabricated success.
The original training membership and historical loop pool stay readable.

To opt in during the fresh scan, use
`./scripts/migrate-storage.sh --retire-loop-probes --preflight`.
Either order of the flags works for a fresh scan or guarded start.
The wrapper remembers the decision through preparation and apply. The
direct CLI requires repeating it on every invocation, including apply.
Declining leaves outstanding samplers blocked. A single-solution entry
can wait indefinitely. Check `capacity.mandatory` (fast, solver, visible,
admission, ready fits, transfers and rewrite comparisons) and
`capacity.queue_validation` separately. Eligible work is carried forward.
Unknown records, comparisons and required checks cannot be retired. If draining changes the stopped
save, renew the rehearsal and start with new pins. Do not reuse an earlier
workspace with another build or a different retirement decision.

### Guarded preparation

Generation 48 completed this step on `fde6f6ad`. Preserve its workspace
and independent backup. The following is the historical command for
that build. Do not repeat it on the installed run. Running it consents to
retire **only** authenticated optional loop waits and dispatches from
the new continuation. Omit `--retire-loop-probes` to keep that hold.

```bash
OEIS_CHECKERS=4 ./scripts/migrate-storage.sh --retire-loop-probes --prepare-if-ready 7cdf8f01f24dea0072a172933ecf7203b3c75054dca50803065518759e39fd8f
```

Guarded preparation took [45.46 hours](results.md#one-migration-and-its-forecast)
including preflight, exceeding the original 24–30 hour estimate. The
estimate was advisory. The command cannot install or start training.

Use the fingerprint of the reviewed rehearsal. To reproduce it from the
original rehearsal archive, set `REVIEW` to that ZIP and run

```bash
REHEARSAL_SHA256=$(python3 - "$REVIEW" <<'PY'
import hashlib, json, sys, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    data = json.loads(z.read("comparison/storage.json"))
    row = data["samples"]["spread"]
    assert data["matched"] and row["publication"] == data["samples"]["reuse"]["publication"]
    identity = {key: row[key] for key in ("publication", "population")}
    print(hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()).hexdigest())
PY
)
```

The command checks the publication, event, result and template counts,
rollback, learner and inventory sizes, source integrity, outstanding work
and sampled history and layouts. It requires the stress projection through
the next save to fit after reserve on each writing device, including a live
space recheck. It checks available inodes for the projected shards where
the filesystem reports a limit. This explicitly accepts remaining forecast
uncertainty. The stress case is an estimate and capacity may still be
`unknown`. Live space checks continue during the build.

On refusal inspect the printed log and `review.zip`. On success keep the
printed workspace as `WORK`. The command stops at an inactive stage.
After an interruption following clearance, resume with
`./scripts/migrate-storage.sh --prepare "$WORK"` on the same checkout.
Running the guarded command again creates a different workspace.

One checker is the default. Four matched eight within the variation
of the two orders and used a smaller pool on this workstation. Set
`OEIS_CHECKERS` only on a fresh preflight or guarded start. The
launcher reuses that count automatically. A changed count, build,
input or geometry needs a fresh workspace. Checkers read the catalog
and prepare proofs. A single coordinator owns the ordered commits.
For progress using real measured intervals, follow the [forecast guide](forecasts.md).
The direct CLI can read a matching local `OEIS_MIGRATION_FORECAST` file.
The workstation wrapper does not forward this variable or mount the file.
Its live rates describe individual phases. A forecast grants no extra space.
The stage includes an authenticated `membership-changes.jsonl.gz` with
one row for each gained, lost or changed key and a digest of decompressed
JSON lines in `preview.json`. Training slots, donor entries, supported
assignments, the selected assignment and held-out credit inputs are
separate counts. A missing producer winner snapshot is reported as unknown.

### Later operator decisions

The reviewed stage was installed once. Keep the following instructions
for separate, authorized recovery. Do not chain commands on preflight
exit status. After a successful guarded build, review starts at step 2.

Never remove a second hard link, orphan or temporary file merely
because its name looks familiar. If a sealed file changes before
retirement, preserve both the seal and scratch, investigate the disk
or competing writer and use a fresh directory for a clean build.
Look at `status.json` in `review.zip` after a handled failure. The
command hint never grants authority. Without a pins file, start a fresh
preflight. With pins, a repeated preparation validates its own committed
cut, including a completed sort and exact keys. A sealed stage may coexist
with private scratch after interruption. Keep both until inspection.
With a private installation, retry only the previously authorized apply
with its original digest. If the destination has advanced, preserve it
and inspect its current head. A hard kill can preclude a status update.

1. After [the remaining checks](#before-scheduling-a-full-migration) and
   separate authorization, `./scripts/migrate-storage.sh --prepare "$WORK"`
   uses the exact private directory printed by preflight. Keep the same
   checkout, immutable image, host paths and volume. This writes only
   private state. Repeat that one command to recheck the committed prefix
   in `.stage.preparing` and continue after interruption. It reopens and
   verifies an already sealed `stage` without installing it. Verification
   can take hours on a long prefix. The live free-space guard retains the
   original reserve. Stop on pressure and recover free space elsewhere.
   A hard kill can leave additional temporary files. Account for those
   before retry and preserve the private workspace for inspection.
2. Use the [external review ZIP](migration-review.md) to reconcile the
   completed preparation with preflight. Review `$WORK/stage/preview.json`
   locally, including historical event
   counts, support, pending work, blocked requests, learner and rollback
   identity. Check the disk margin again. Preserve the exact digest
   reviewed. Never source the approval automatically from a marker.
3. Only after explicit installation approval,
   `./scripts/migrate-storage.sh --apply "$WORK" "$REVIEWED_DIGEST"`
   rechecks the stage and rollback, verifies a fresh restore and publishes
   only `$WORK/new`. Retry installation with that same digest. Changed
   inputs, a damaged copy or a destination that has advanced require
   investigation. No command here edits the original run or its launcher.
   Switching a training process to the new installation remains separate.
   Verify any proposed runtime can open the shards first. This branch's
   `storage-comparison` and `runtime` targets both inherit PyArrow 27
   from `workstation`. Keep the pinned migration image, verify the independent
   backup and record the old reader revision before cutover. After new
   learning starts, rollback cannot merge those later updates.
4. With separate authorization after installation, the [first restart
   check](first-restart.md) can exercise the pinned build on a disposable
   copy. Leave the installed generation idle and keep the original intact.

### Use the default state directory

The installed generation and the format-6 original can **exchange
directories while stopped**. This is independent of another fault trial,
release acceptance and training authorization. Leave the pinned checkout
alone. From a clean checkout of `010-phase-24-local`, use

```bash
work="${OEIS_STORAGE_ROOT:-$HOME}/oeis-migration.ZWnrAr8O"
python3 -B scripts/swap_migrated_run.py --to-default "$work"
```

The command checks the operator's pinned paths and migration approval,
the reviewed installation identity, generation 1, its file inventory and
shard lengths. It holds the operator and writer locks through one Linux
`RENAME_EXCHANGE` and syncs both parent directories. Expect seconds for
the directory walks. There is no file copy, full data scan or training
launch. A busy save, different original path, different filesystem or
unsupported atomic exchange stops the operation. If interrupted, inspect
which directory has `installation.json` before taking another action.

| Path after exchange | Contents |
| --- | --- |
| `~/oeis-state` | Entire migrated installation, including prompts, recovery, history and the retained predecessor |
| `$work/new` | Entire original format-6 run. Preserve this directory even though its name says `new`. |

The approval, stage and receipts remain in the migration workspace. Older
migration tools expect their original paths. Do not retry apply or clean
the workspace. Only before starting the new trainer, the reverse command
is `python3 -B scripts/swap_migrated_run.py --undo-before-training "$work"`.
It requires the same stopped first publication. It does not read old
models or merge learning. Preserve the catalog and independent backup.
The original reader is recoverable from [the producing commit](https://github.com/grugnog/oeis-learn/tree/18b930e41ef9556022f1a16e3e7dde026abc126b).

For a later training launch, unset any stale `OEIS_RUN` override and
use the catalog path printed by the command for `OEIS_CATALOG`. The
old managed launch file belongs to the original state. Use the reviewed
current-format trainer from a separate checkout.

### Optional full-size loss exercise

For additional assurance, run this once **before training**, on either
side of the exchange. Use the same workspace and keep both runs stopped.

```bash
python3 -B scripts/checkpoint_recovery.py --approved-copy "$work"
```

The script checks the migration locks, protected inputs and reviewed audit,
and uses the existing installer to prepare a private copy. The [trial
image](recovery-inputs.json) can be rebuilt at its pinned commit if
missing. Only the copy step sees the installation, read-only. The
candidate containers receive the catalog read-only and their own private
volume. They cannot access the migration stage or another branch's files.
The command skips the producer restore, discovery benchmark and profile.

Expect roughly **1½–2½ hours** if the images are present. Five opens at
roughly 350–460 seconds and four saves at roughly 500–800 seconds account
for about 60–92 minutes before copies, reconstruction and two offline
reads. Disk contention can extend this estimate. The last pre-copy
budget was about 315 GiB plus a 144 GiB reserve. The command recalculates
the estimate, watches free space and reports progress every minute.
It removes private copies on normal exit or a handled failure. Keep the
printed `oeis-recovery.*/recovery.json` and console output for review.
Only `status=complete` and `phase=verified` record a pass. A repeat starts
from the protected installation again.

### Rehearse on the stopped workstation

The [held-out rehearsal](results.md#phase-17--layout-selection-from-the-third-workstation-cut)
is complete. Reproduce only in a separate checkout of `5d47f928` with
training stopped.

```bash
./scripts/pilot-storage.sh --compare-format6 --rehearse
```

Use the same stopped format-6 publication and catalog as the two earlier
reviews. The defaults use `$HOME/oeis-state` and its managed catalog,
falling back to `$HOME/oeis-corpus-001`. Keep any existing `OEIS_RUN` and
`OEIS_CATALOG` overrides for those inputs. The launcher checks the image
revision and runs the CPU comparison in Podman with read-only inputs,
no network and no accelerator. Only capture holds the shared source lock.
It reads SQLite counts, samples and catalog dependencies and stats the
learner files. It never loads the operator's learner. Every write,
interruption and simulated failure uses the disposable workspace.

Allow roughly **15–30 minutes** plus image setup. Scaling the prior
55.5 seconds for 862 and 1,724 events by the 16-fold increase in probe
count gives about 15 minutes. The independent restart, scattered reads
and source census add work. Exclusions, reuse, eligibility, disk cache
and system load can move this substantially. There is no time cutoff.
An ETA on the console applies to the current phase.

Upload the printed `$HOME/oeis-storage-compare-format6.*/review.zip`.
Keep the local `comparison.log` for troubleshooting. A normal failure
still packages completed measurements and a redacted traceback. The
script removes private samples on normal exit, including handled errors.
An external kill can leave scratch in the private output directory.
Rerunning the command creates a fresh output directory. The planned
resume happens inside the rehearsal.

#### Reading the rehearsal

1. Require zero `storage_exit`, null `trace_exit`, overall and per-case
   `matched` and `recovery.completed`. Check ordered work, classification,
   rank, restore, next learner proof where eligible and independence of
   both copies. A useful partial result can still identify the next fix.
2. Compare each earlier review's publication and sampled row digests
   against `samples.spread` fields `publication`, `calibration_rows` and
   `held_out_rows`. Seed 10075 excludes entire prior results and template
   keys. It takes up to 16,384 stratified event seeks and adds up to
   that many sibling occurrences in the second cut. The two new cuts
   share results. Check actual counts, holes, coverage, missing rewrites,
   occupancy and support before drawing conclusions. No siblings means
   no marginal cost estimate. No support means no donor comparison.
3. Compare one discovery image, installed storage, retained stage and
   measured peak through the second save separately. Compare the
   [compact model](capacity.md#phase-16--read-only-compact-estimates)
   with the new samples before applying it to the full census. Include
   the original save, rollback, temporary space, learner, prompts and
   reserve on the intended volumes. Keep unbounded costs explicit.
4. Use the uninterrupted arms for timings. Review commit rates and
   residual phases, sample bias and possible order effects. Investigate
   the extra read timings in the context of actual training frequency.
   Fresh application readers can share the OS and SQLite caches. These
   measurements cannot replace the paired cold-process controls.
5. For the largest cut, verify a strict committed prefix and positive
   resumed work, the reserve refusal, both independent restores, and a
   reopened rollback copy. A one-commit sample can test a sealed prefix
   but supplies no evidence for processing a remaining suffix.

Retain the sharded candidate if the real distribution supports its
installed space advantage and operational costs. Prefer compact SQLite
if it meets the requirements with less total cost and simpler operation.
If coverage, capacity or correctness is unresolved, keep the producing
format-6 system. A matched rehearsal alone cannot qualify a release,
approve a full migration or clear [T022](validation.md#phase-16-reassessment-of-t022).
Bring the evidence and remaining trade-offs to the operator first.

### Before scheduling a full migration

1. Keep the stopped format-6 save, its producing reader, original catalogs
   and an independent backup. Confirm their identities and a working
   rollback before choosing any destination. Never overwrite the source.
2. Recheck the actual volumes for source, staging, temporary files and
   destination. Include the sealed stage, rollback, work file and journals,
   private verification, real learner, two independent recoveries, next save,
   growth and the operator's reserve. The [sample projections](capacity.md#phase-15--sensitivity-to-reuse-in-the-stopped-archive)
   cannot prove a fit. Keep unknown peak or duration terms explicit.
3. On disposable copies, [interrupt and resume](#validate-the-staged-candidate-on-disposable-copies)
   with identical inputs and options. A preview can resume only its
   committed prefix. Retry an interrupted installation with the original
   reviewed digest. The retry rechecks the retained rollback and copied
   publication. Stop on a changed input, damaged checkpoint or advanced
   destination. Preserve all evidence before rebuilding on a fresh path.
4. Confirm the original and target decisions, unresolved obligations,
   learner continuation, cold restore, recovery after a second save and
   rollback with the old reader. Account for a failure after activation.
   Going back to the stopped save would leave subsequent work behind.
5. Resolve the open [measurement gates](contracts/measurement.md) and
   get a separate operator decision on layout, downtime, reserve and
   cutover. No full migration has been authorized.

### CPU diagnostics

The [dated controls](baseline.md#changes-since-the-freeze) identify what
each checked task demonstrated. The [operator hold](validation.md#operator-decision)
keeps T022 and adoption open. The scoping probes, read-only estimate,
[stopped sampling](capacity.md), [diagnostic commands](validation.md)
and [private CPU trace](validation.md#trace-one-group-at-a-time) are
available. The [installed comparison](import.md#installed-publication)
runs direct format-6 import and recovery on disposable CPU inputs.
It compares the same compact SQLite publication with either SQLite
evidence or immutable Parquet shards. It includes active receipt,
donor and replay checks. The [peak storage exercise](#observe-compact-saves-on-cpu)
adds repack and catalog activation. The five-second probe is historical.
The staged compact CLI and reporting transition are available for
disposable copies. Ordinary creation keeps exact templates, full failure
receipts and two standalone backups. Diagnostic samples have independent
retention. An operator decision is still needed for release.
Do not run the comparison matrix or a production conversion from this guide
while their prerequisites are outstanding.

The [historical scoping probes](research.md#isolating-one-repeated-field)
are pinned with their reproduction commands. They measured synthetic
layouts and replayed earlier timings. Use the installed checks below
for decisions about current saves.

## Observe compact saves on CPU

For the fixed-update experiment and the verified restart, use
[checkpoint scaling](local-recovery.md#checkpoint-scaling). The command
below measures disk occupancy and recovery under the earlier workloads.

Use the installed release wheel with the test dependencies on Linux.
Keep tests and other benchmarks idle during collection. Give this
command a new directory on the device to measure.

```bash
PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}" \
  python -m scripts.storage_peak "$fresh_directory"
```

The driver creates disposable format-6 saves and catalogs. It runs
compact SQLite on 64 and 640 occurrences of long results, then 301
mostly distinct short ones. Each case uses a separate interpreter
with private SQLite and Python scratch. The output directory retains
one JSON report per completed case. Use `--cases distinct` or
`--cases 64 640` with a fresh directory for a subset.

Read the per-device values in `readings`. Each phase records the
first, highest and last sampled allocation. `additional` is relative
to the start of that phase. To calculate the peak of several phases,
take the largest simultaneous allocation and subtract the starting
allocation once. The two repacks keep their predecessors for this
test. [Interpretation and limitations](import.md#sampled-peak-storage)
cover short-lived files and the separate free-space observation.
No operator save, migration approval or HIP run is required.

## Size the archive from observed aggregates

Use the installed CPU wheel with PyArrow and the test fixtures. On
Linux, point `fresh_directory` at a new directory. Keep the machine
idle during the comparison.

```bash
PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}" \
  python -m scripts.storage_peak "$fresh_directory" --cases balanced skewed reuse
```

This uses the [workstation counts](capacity.md#checked-positions-in-the-stopped-source)
to build synthetic format-6 inputs. It requires no operator save. Each
case creates a separate temporary tree and private scratch. The default
short peak exercise remains unchanged. To repeat one case, pass only
its name under `--cases` and use a new directory.

- `balanced` and `skewed` each have 2,048 events, 1,069 entries, 45
  generations and 177 contiguous layouts. They differ in the frequency
  and length of the runs.
- `reuse` increases the balanced case to 9,049 events while keeping the
  same number of results. It approximates archive-wide result sharing.
- Each `*-inputs.json` pins the source, measured shape, ordered export
  and independent import control before either layout runs. A completed
  `<case>.json` includes `arms.sqlite` and `arms.parquet`. Inspect
  `first.allocated`, `first.tables` and `second.installed` for the
  image breakdown and resident total. Use `readings` for physical peaks.
  Subtract the initial preview allocation **once** on each device.
- Settings, eligibility, program diversity and locality limit the
  interpretation. See the [sizing analysis](capacity.md#sizing-installed-format-6-samples).
  The results cannot establish a workstation fit or authorize a conversion.

## Compare long histories on CPU

Use a fresh private directory, an installed CPU wheel, PyArrow, the test
fixtures and Linux procfs. This exercise builds synthetic format-6 sources
without opening a live save. Start with the small cuts.

```bash
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
python -m scripts.profile_storage "$fresh_directory" --long-positions 64 640 2048
python -m scripts.storage_peak "$fresh_directory" --summarize \
  --cases long-64 long-640 long-2048
```

Each fixture repeats the same 64 signed results with 5,000 checked
positions. The arguments count events. The ordinary importer supplies
the target decisions. The diagnostic streams its complete records and
hashes every position. Its temporary ranking table omits the position
array. It publishes no control save. The control's scratch peak and
elapsed time are recorded separately in `control` in each `*-inputs.json`.

Both layouts start from the same authenticated source. Each uses one
worker, at most 128 rows per group and two groups per shard. The first
layout alternates by cut size. Each arm writes a separate diagnostic
file after teardown. Use only the completed `long-<count>.json` for
comparison. It requires equal ordered records, decisions, review queue
and inputs, roots, replay, receipts, donor selections and next update.
The summary shows the first discovery image, the newest one after the
next save, both resident totals and the peak above the initial allocation.
The summary orders these cuts by event count. Check each adjacent pair
in `intervals` for a change in growth as groups fill. For a comparable
set, the top-level `marginal_per_event` compares the two endpoints.
If the wheel revision, writer settings, request seed, producer or catalog
differs, `changed` identifies the differences. The `fixture` field records
the SQLite version that generated the inputs and the SHA-256 of the catalog
inventory. Identical rows can give different catalog files and receipts
across SQLite builds. The individual results and
matched intervals remain available. The affected rates and overall slope
are empty. Keep raw samples and process visibility warnings.

For [table costs](capacity.md#cost-of-a-repeated-event), read
`arms.<layout>.first` in each completed case. Subtract the earlier
`tables` values from the later ones and divide by the difference in
event counts. Each table already includes its indexes. Subtract
`indexes` for that table to isolate row pages. Reconcile the sum of
table pages plus `reusable` with the logical `image`. Charge any
difference between `allocated.image` and `image` separately. Sum
`allocated.image`, `allocated.commits` and `allocated.segments` for
the first discovery image. Use `copies[0].discovery`
after a save so the fallback's shards stay separate. Missing `dbstat`
leaves the attribution unknown. It does not invalidate the file totals.

To reproduce the [single block comparison](capacity.md#one-block-of-40100-events),
set `block_directory` to an unused directory path. Run both cuts with the same
release wheel and keep other builds and tests off the host during timing.

```bash
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
export RAYON_NUM_THREADS=1 PYTHONHASHSEED=0
python -m scripts.profile_storage "$block_directory" --long-positions 2048 40100
python -m scripts.storage_peak "$block_directory" --summarize \
  --cases long-2048 long-40100
```

This stops at one 40,100-event block, including 482 occurrences with
missing rewrite history. The 401,000-event comparison with 4,820
such occurrences is a separate study. Check
[duration and disk headroom](capacity.md#one-block-of-40100-events)
before scheduling it. The position distribution probe samples at most
2,048 evenly spaced row IDs. All evidence and ordering checks cover every
event. These repeated cases cannot establish a fit for the workstation.

### Run the 401,000-event comparison on the HIP workstation

The [earlier comparison](results.md#reconciliation-of-the-two-workstation-reviews)
ran at `6d6f29ee`. Use a separate checkout of that revision for historical
reproduction. It requires Podman, Git, Bash and host Python 3.
The launcher selects or builds the revision-pinned `storage-comparison`
image with PyArrow. Leave `OEIS_HIP_IMAGE` and `OEIS_STORAGE_RETRY` unset.
This diagnostic uses the CPU and disk. It mounts only the scripts,
fixtures and fresh output directory. It has no access to the GPU, the
training save or the operator catalog.

```bash
bash scripts/pilot-storage.sh --long-positions 2048 401000
```

Allow roughly **six hours plus any image build** based on the
[40,100-event measurement](capacity.md#one-block-of-40100-events).
The launcher first runs both layouts on 2,048 events, which takes
about two to three minutes. It checks the results and records a baseline
on the same filesystem before starting the larger case. That case
uses ten blocks, 396,180 reusable events
and 4,820 with missing history. Both cases run the independent control,
then compact SQLite, then SQLite with sharded Parquet.

Plan for about **30 GiB free after the image build**. The measured
trend suggests roughly 10 GiB of peak control scratch. While indexing,
the space guard also allows for database growth, temporary sorting and
the device reserve. The estimate is advisory. Actual write checks remain
active. To choose a different disk, set `OEIS_STORAGE_ROOT` to an
existing writable directory outside any save or catalog. It defaults
to `$HOME`.

Keep the session open and leave the checkout on this revision during
the comparison. The launcher prints stage changes, elapsed time,
free space, event counts during publication and a heartbeat every minute.
Estimates cover only the current phase. There is no elapsed-time cutoff.
Upload the printed `oeis-storage-long-positions.*/review.zip` even if
a stage fails. Keep `comparison.log` locally. The ZIP includes
`status.json`, build and timing details in `comparison/storage.json`,
the progress trace and the completed synthetic reports in
`comparison/cuts/`. It excludes databases, models and shards.

Check for zero `storage_exit`, null `trace_exit`, `matched: true` and
an unchanged interval in `summary.intervals`. Inspect process visibility
warnings in each layout's `peaks`. A partial report or an interrupted
arm cannot establish parity. A rerun starts fresh. This diagnostic
does not authorize migration or select a production layout.

## Compare real format-6 samples and trace HIP

Stop the format-6 writer. Keep the workstation idle through both stages.
Run from the updated branch with Podman, crun, flock and host Python 3.

```bash
bash scripts/pilot-storage.sh --hip-trace --compare-format6
```

The default state is `$HOME/oeis-state`. Set `OEIS_RUN` to override it.
The launcher uses `OEIS_CATALOG`, then the managed `launch.json` catalog,
then `$HOME/oeis-corpus-001`. Use the matching catalog where available.
Leave `OEIS_HIP_IMAGE` unset for automatic selection or build of the
revision-pinned `storage-comparison` target with PyArrow.

1. A CPU container with read-only source and catalog mounts takes two
   [small samples](validation.md#workstation-storage-samples). It runs
   the installed SQLite and sharded Parquet comparisons on private copies.
   Leave any SQLite journals intact if sampling reports an unclean stop.
2. A separate container with HIP devices runs the existing four synthetic
   trace observations. It has no mount for either original input. The
   standalone `--hip-trace` option still runs only this stage.

Upload the printed `review.zip` from `$HOME/oeis-storage-hip-trace.*`.
Check both exit codes in `status.json`, the overall and per-case
`matched` flags in `comparison/storage.json` and the two trace summaries
in `trial/summary.json`. Ordinary stage failures retain completed results
and return a nonzero status. Keep `comparison.log`, `pilot.log` and any
interrupted scratch private. The archive excludes these and the sampled
data. No active state is installed on the workstation.

If the HIP trace succeeded and only the storage comparison needs a
retry, keep the prior archive. Use the same stopped state and catalog.

```bash
bash scripts/pilot-storage.sh --compare-format6
```

This uses the same comparison image without GPU devices. Upload the new
`$HOME/oeis-storage-compare-format6.*/review.zip`. A successful retry has
`storage_exit` zero, `trace_exit` null and `matched` true. Compare the
publication and sampled row digests with the original attempt. For missing
original entries or rejected b-file paths, `comparison/error.json` includes
the entry and path. The full traceback stays in the local `comparison.log`.

If Linux restricts process inspection, the comparison continues and prints
a warning. Check `summary.<layout>.proc_gaps` in each case for affected
devices, phases and sample counts. Open files that were already deleted
may be missing from those peak measurements. The installed sizes and
work checks use the files directly. Keep the usual container permissions.

### Collect an independent format-6 sample

Use this only when the operator elects to take a fresh sample.
This CPU command needs the same stopped
publication and catalog as the original 256-position comparison.

```bash
bash scripts/pilot-storage.sh --compare-format6 --held-out
```

It uses the existing read-only mounts, CPU image and private output folder.
Keep the previous review ZIP. In the new `comparison/storage.json`, check
`matched`, each sample's `publication` and `calibration_rows` against
the previous `publication` and `sampled_rows` for **both** original cuts.
If they differ, independence from the earlier run is unverified. Retain
the measurements and describe the change in source.

Inspect `rowid_thirds`, generations, entries, result reuse, position
layouts and the missing-history and eligibility counts before extrapolating.
Each arm's `migration` separates the preview, durable commits and installation
including fresh-process restore. The OS page cache can still be warm.
The `forecast` section shows [sensitivity to the workload](validation.md#held-out-storage-samples)
and explicitly lists missing full-size measurements. It cannot approve a
production conversion or select a storage layout.

## Count historical reads during training

From the checkout, install the CPU wheel with the storage test dependencies.
Use a separate process per policy. Both commands create temporary saves.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
export PYTHONPATH="$PWD/tests:$PWD${PYTHONPATH:+:$PYTHONPATH}"
python -m fixtures.storage_reads --pages 16
python -m fixtures.storage_reads --pages 16 --no-transfer
```

Compare the two layouts **within** each policy. Check actual submissions,
updates, checkpoints and next-step proof. A donor can call selection,
so adding those counts double counts requests. The deliberate cold and
warm controls run after restore. The read counters and worker ordering
belong only to this untimed test.

## Check individual training operations

Use the installed CPU wheel and the same isolated setup as the peak
exercise. Run the [operation probe](operation_probe.py) with no other
tests running. On Linux, `taskset -c` can keep both arms on one available
CPU. Set `fresh_directory` to a new output path.

```bash
PYTHONPATH="$PWD/tests:$PWD${PYTHONPATH:+:$PYTHONPATH}" \
  python specs/010-reduce-discovery-storage/operation_probe.py "$fresh_directory"
```

Both writers import the original format-6 source independently. The
reference is the same build's expanded writer. Use it only on disposable
synthetic subsets. The command never takes an operator save. A new
copy opens for every arm. Pair zero is a warm-up and each subsequent
pair reverses the order. The default is eight measured pairs per case.
Run more pairs with `--pairs` and an even count.

For the hybrid comparison, install the optional `test-storage` dependencies
and use fresh paths for each group size. Both arms use compact active
tables. Only the hybrid uses Parquet for immutable detail.

```bash
for rows in 64 256; do
  PYTHONPATH="$PWD/tests:$PWD${PYTHONPATH:+:$PYTHONPATH}" \
    python specs/010-reduce-discovery-storage/operation_probe.py \
      "$fresh_directory-$rows" --sharded --rows "$rows" --shard-groups 2 --pairs 2
done
```

This short run covers both orders. Use more pairs for close timings.
The byte limit on each group still applies. Check `copies`, `segments`,
`discovery_bytes` and `installed_bytes` after the second save. These are
local allocated bytes, excluding the original source and staging directory.
The separate optional DuckDB analysis requires the local SQLite scanner
and works only on sealed, explicitly listed files. Training uses neither.

Each result file contains the two work digests and individual wall and
process CPU nanoseconds in `wall_cpu_ns`. Check for the complete set of
pairs. Compare each operation within each fixture, reporting both orders
and the tail. Historical review and donor selection exercise different
reads. Keep them separate. The additional `history_miss` timing repeats
the same review requests with the split-block and shard reader caches cleared
outside the measured calls. It checks every review result against its
first digest. The OS page cache and decimal strings stay warm. Use
`--pairs 16` for the latest comparison. The probe excludes solver and worker time
and cannot estimate sustained training rates.

## Establish the comparison inputs

Preserve the stopped format-6 publication and its producing build.
Use them to authenticate original evidence, count the full discovery
footprint and test rollback. For target decisions and training, use two
clean installations, one at `14ddde5e` and one at the candidate.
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
  tests/test_installed_evidence.py tests/test_storage_conversion.py \
  tests/test_publication.py tests/test_evaluation_recovery.py tests/test_proposal_receipts.py \
  tests/test_training_seal.py tests/test_review_recovery.py tests/test_rewrite_failures.py \
  tests/test_paired_recovery.py tests/test_checkpoint_timing.py tests/test_profile_accounting.py \
  tests/test_random_proposals.py tests/test_storage_comparison.py tests/test_storage_diagnosis.py
```

Use the disposable expanded oracle only for the historical controls.
Use the staged procedure below for all new deployments. Record the
source manifest, logical decisions, stage, bytes, device peaks and fresh
restore. Start each candidate separately from the same format-6 input.
Never give it the control output, a v1 stage or a previous approval.
The [checked-position sample](capacity.md#checked-positions-in-the-stopped-source)
informs fixtures. It cannot establish full-archive compression.

## Validate the staged candidate on disposable copies

The [read-only estimate](capacity.md) is available on this branch.
Run the [layout comparison](contracts/measurement.md#sqlite-and-parquet)
on two fresh disposable copies. Set `OLD` to a stopped format-6 fixture and
`CATALOG` to the authenticated target catalog. Supply the original catalog
when required by the pinned migration options. Set `WORK` to a private directory with ample space.
Use the same shell for subsequent steps. For the second copy, repeat
with a fresh scratch directory and `--layout parquet` in place of
`--layout sqlite`. Keep the stage and destination distinct for each arm.

```bash
: "${OLD:?}" "${CATALOG:?}" "${WORK:?}"
scratch=$(mktemp -d "$WORK/storage-test.XXXXXXXX")
new="$scratch/new"
stage="$scratch/stage"
args=(--state "$OLD" --catalog "$CATALOG" --destination "$new" --stage "$stage" --layout sqlite)
oeis-learn migrate "${args[@]}" --estimate
```

1. **US1** Check per-volume categories, confidence, reserve and upper bound.
   Test a separate constrained temporary volume first. For `insufficient`,
   free space or choose a larger volume and repeat the estimate. The compact
   projections normally report `unknown` because the stress case is not
   an upper bound. Review each device's `through_save_margin_bytes.upper`
   after reserve, inode count and unsampled risks. Continue only on an
   approved disposable fixture with room for the stress case. Compare
   actual peaks to the forecast. For a reviewed guarded start see
   [the separate operator command](#guarded-preparation).
   Test a known activation blocker before spending time on a rebuild.
   Compare immediate fit, the next save and the stated training horizon.
   Missing growth data must leave that last estimate unknown. Verify the
   [format-6 ratios](contracts/measurement.md#format-6-comparison) and
   retain the full physical peak. Once timing is authorized, include all
   phases through the first verified cold restore in the duration.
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
oeis-learn score-model --state "$new" --generation "${GENERATION:?set a retained generation}"
```

Repeat apply before training to verify an idempotent result. Compare with an
uninterrupted control. Move the candidate to a clean test location without
access to OLD or stage, retaining the normal catalog. Verify each original
fact against format 6. Compare new eligibility, remaining checks and
next learning decisions with the target control. Exercise two same-policy
compactions in the Spec 010 test fixture, then a separate catalog
activation. Test external inventory faults and independent copies for
the split layout. Cross-check optional analytics on a frozen copy.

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

For US3, test the [retention matrix](contracts/measurement.md#retention-comparison)
on identical inputs. Run the default and `--attempt-sample-hours 0`
on separate disposable states. Advance a test clock, restart and remove
the optional samples. Redeliver both an old failed attempt and a new
failure receipt. An exact retry adds nothing and a changed delivery fails.
Retain old payloads, pending work, every qualification and the next update.

For US4, move a complete export without OLD, stage or caches. Restore both recent pairs separately,
including a review-only save. Test losing either replica on separate copies.
Pin a historical reader during cleanup, then repeat cleanup at the same cut.
Verify no reachable bytes were removed, no further deletion occurs and a
deliberately unreadable inventory prevents reclamation.

## US6 — Check a staged reporting transition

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

Compare with an exact control, staged restart, repeated compaction and a
duplicate-heavy continuation. Expect unchanged draws and exact statistics.
Reject a same-count substitution, wrong approval or corrupt estimate.
Check the [accuracy matrix](contracts/measurement.md#validate-bounded-reporting)
independently. This change requires its own explicit approval.

## Local retention and recovery checks

Use a new private parent on Linux. Install the wheel and the same optional
readers as in the sizing exercise. Keep measurements separate from tests.
These commands generate their own disposable CPU fixtures. No access to
a training save or GPU is required.

```bash
scratch=$(mktemp -d "$WORK/retention.XXXXXXXX")
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
python -m fixtures.storage_variety "$scratch/accuracy" > "$scratch/accuracy.json"
python -m fixtures.storage_variety "$scratch/draws" --confirm
python -m scripts.profile_storage "$scratch/variety" --variety-trial --repeat 2 --draw-count 32 --history-keys 1024
python -m scripts.profile_storage "$scratch/receipts" --retention-trial --repeat 4
python -m scripts.profile_storage "$scratch/ranges" --range-trial --repeat 2 --copies 1 --updates 1
OEIS_PHASE_TIMING=summary python -m scripts.storage_peak "$scratch/recovery" --cases recovery-1 recovery-8
python -m scripts.storage_peak "$scratch/sizes" --cases balanced skewed reuse
python -m scripts.storage_peak "$scratch/sizes" --summarize > "$scratch/accounting.json"
```

The seed matrix checks distinct counts against independent sets and
registers. See the retired [screen cache](live.md#visible-results-after-restart)
and [step verifier](recovery.md#constant-new-work-with-growing-history)
experiments for historical results. The current CPU suite checks execution
reuse and full-prefix verification directly. The receipt trial requires identical ordered
deliveries, training and retry behavior across nine settings. The
range trials compare standalone recovery with two independent stores
at the same logical cuts. Compare capture costs separately. Keep the
full records private, including excluded or interrupted observations.

## US5 — Decide whether the candidate keeps pace

The [isolated CPU experiment](import.md#sharded-pilot) on disposable
format-6 copies is authorized. Use `python -m scripts.profile_storage
"$fresh_directory" --evidence-pilot` after installing the test extra
and adding `tests` to `PYTHONPATH`. This diagnostic has no learner.

Use equivalent post-activation training fixtures for the following
comparison. T022 still holds training timings and adoption.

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

### Local checkpoint overlap check

Use the [fixed CPU workload](checkpoint-overlap.md#how-much-work-actually-overlaps)
on disposable fixtures. It compares explicit synchronous saves with
periodic captures, drains, restarts and checks the next optimizer update.
For an in-progress training run, `pending_generation` is informational.
Only `save_generation` is available for recovery. On a verification error
investigate the reported failure before restarting. Do not promote a
private marker manually.

### Private HIP checkpoint overlap check

The fixed-worker study is complete. Keep both saves stopped. For
reproduction see the [private procedure](checkpoint-overlap.md#workstation-procedure)
with the reviewed audit. The launcher builds a separate image and
writes a compact restart.json under the printed output directory.
No original migration program or workstation training configuration
needs editing. The full-audit option is separate and takes considerably
longer.

### Short private checkpoint check with ordinary workers

The [three-save procedure](checkpoint-costs.md#workstation-procedure)
at `4c062214` used automatic sizing and the standard HIP batches on a
disposable copy. Its `restart.json` covers exit and fresh restart. Keep
the separate profile output for later analysis. Neither operation trains
on the installation.
