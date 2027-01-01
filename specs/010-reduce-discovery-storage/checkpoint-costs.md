# Checkpoint costs under changing training data

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

## Workstation control

The [overlap procedure](checkpoint-overlap.md#workstation-procedure)
at `791c3c89` took 4,147 s excluding the build. Its five periodic
saves, clean exit and exact restart at generation 7 passed. The
controller checked 29,970,545 imported events and 234,725 blocks.
The saved learner advanced 143 times on 4,576 examples. Of those
updates, 125 completed entirely during verification. The fresh process
made another update. The minimum free space was 652 GiB.

| Generation | Capture s | Settle s | Background s | Retired image | New pack MB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 2 | 226.85 | 20.13 | 220.69 | — | — |
| 3 | 138.22 | 21.32 | 442.05 | 1 | 10,368 |
| 4 | 155.28 | 22.39 | 297.70 | 2 | 155 |
| 5 | 155.90 | 21.29 | 299.96 | 3 | 1,071 |
| 6 | 155.09 | 21.39 | 297.69 | 4 | 955 |

The first capture made the second copy of 7.01 GB of shards. Later
captures reused the shards. In the final three captures, expanding
logical evidence averaged 80.60 s, SQLite backup 36.89 s, compact
input scanning 13.42 s and membership 8.49 s. The last three
settlements averaged 21.69 s, with only microseconds spent waiting
for the verifier. A synchronous exit save cost 479.41 s. Capture
and settlement together took 938 s across the five periodic saves,
59% below the previous synchronous series. The workloads differ.

Only one worker ran in each lane. There were 50,094 evaluation,
3,729 fast fitter and 1,780 solver completions. Work images grew
from 16.35 GB at generation 2 to 16.88 GB at generation 6. New
compressed bytes in an older image can far exceed net file growth
because a single changed page rewrites its containing 64 KiB frame.
The measurements cannot separate random writes from long runs of
rewritten pages or extrapolate a rate per hour of ordinary training.

## Logical evidence

Rows are ordered by digest ID. A new ID may precede almost any old
row. A running SHA-256 state for an old prefix cannot authenticate
insertions earlier in the stream, and combining independent chunk
hashes would give different public roots. Keep the existing complete
leaf reuse and full ordered hash on a changed leaf.

Within that scan, a writer remembers a SHA-256 receipt after checking
that the expanded offer agrees with its stored selectors. The key covers
each length and every byte of the compact projection, proposal ID and
expanded JSON. The next scan reconstructs and hashes the real data
again, avoiding a second parse of the full nested program and rewrite
on a hit. Invalid inputs never enter the set. The measured writer kept up to
1,835,008 fingerprints, 56 MiB of keys plus table overhead and temporary
growth space. See [the revised allocation](checkpoint-followup.md#selector-receipts). A full set continues to check unfamiliar offers. No
expanded values or cache records go to disk. The independent full
seal and the immutable occurrence reader retain their original checks.

The offer template also contains runs of ordinary JSON between binary
placeholder bytes 0, 1 and 2. Copy each literal run at once, scanning
only the template for substitutions. This preserves byte order, escapes,
adjacent placeholders, UTF-8 checks, the expansion limit and the
original selectors. The same reconstruction is used by the uncached
reader. It does not participate in decoding historical Parquet blocks.

### Changed-input comparison

Use the same 4,096-distinct-event SQLite fixture as the earlier
[publication comparisons](checkpoint-overlap.md#publication-comparisons).
For each observation, add trailing JSON whitespace to a different
binding and verdict. This isolated byte-invalidation workload forces
all three dependent leaves to change without adding rows. It is
separate from the real insertions, withdrawals, dictionary faults
and independent restores in the functional tests. Run three installed
builds, one at a time, on separate WAL copies on a memory-backed
filesystem. Cycle through all six arm orders five times. Each writer
has one first scan and 29 changing warm scans. Reset the outer
leaf cache every five scans. Only the connection-local selector
receipts survive that reset. Compare the full evidence root at
every position. The 90 results matched across arms.

| Change | First roots ms | Warm roots ms | Warm CPU ms | Expansion ms |
| --- | ---: | ---: | ---: | ---: |
| Original | 553 | 572 | 572 | 480 |
| Selector receipts alone | 561 | 566 | 566 | 460 |
| Receipts and bulk literal copy | 540 | 453 | 453 | 371 |

Warm columns are medians. The combination won all 29 warm comparisons
against the original and 25 against receipts alone. The median of the
paired reductions against the original was 18.3%. The ratio of the two
warm medians gives 20.7%. Each single edited binding required one new
selector validation and reused 4,095. Treat first scans with caution.
Two earlier cold observations per arm with binding changes alone took
549 ms for the original and 567 ms for the combination. An initial
cache fill can cost time.

To isolate the value of the receipts, alternate full uncached
evidence and forced all-leaf checkpoint scans within the same build
after each of 24 further single-binding edits. With bulk copying the
receipt path won 17 of 24 comparisons and reduced median paired CPU
time by 10.1%. With the original literal loop it won 20 of 24 and
reduced paired CPU time by 11.1%. All roots agreed. The two effects
cannot be added. Keep the combination. Changes in workload, wall
clock noise and differences in the proportion of repeated offers
prevent translating a component speedup to seconds saved on HIP.

## SQLite page locality

Use 16,384 rows with 2,300 random bytes and 1,200 repeated bytes per
row in a 67,268,608-byte SQLite file with 4 KiB pages. Compare 4, 8,
16, 32 and 64 KiB frames in reversing order on the same images. For
each width, write the initial archive and four instances of each change
pattern, authenticate the previous index and reconstruct and hash the
entire resulting file. All 65 images matched. Each frame carries a
76-byte entry regardless of reuse. The values below are medians of
allocated bytes for the new pack, index and manifest in KiB. The
initial column is one observation per width.

| KiB per frame | Initial | 12 scattered rows | 112 scattered rows | 112 adjacent rows | Index alone, KiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 37,668 | 560 | 4,040 | 396 | 76 |
| 32 | 37,820 | 400 | 2,200 | 446 | 152 |
| 16 | 38,008 | 432 | 1,336 | 584 | 305 |
| 8 | 38,668 | 676 | 1,140 | 882 | 609 |
| 4 | 39,788 | 1,256 | 1,488 | 1,488 | 1,219 |

For 112 scattered updates, moving from 64 to 16 KiB reduced median
pack time from 371 to 208 ms and full reconstruction from 543 to
484 ms. On adjacent changes those times went from 173 to 191 and
462 to 487 ms. At 4 KiB the median restore cost was 698–762 ms.
This was a memory-backed filesystem. It isolates layout, compression
and lookup work from real disk traffic. The inputs do not establish
the workstation's locality. Retain 64 KiB, including the existing
readers, receipts and retry format. The writer now reports raw
changed bytes, frames, index bytes and compressed writes and reuse.

## Foreground backup

Twelve alternating rounds on a 33,636,352-byte file included a
committed change in the open WAL, a new independent destination, a
return to DELETE journal mode, file and directory sync, SQLite
integrity, an updated row check and byte comparisons. Damaging one
output left the others readable. Median times were 108 ms for the
single-step backup, 92 ms with private destination journaling and
sync disabled during the copy, 154 ms with a larger destination
cache and 85 ms with a mapped source. These are exploratory timings
from Python SQLite on the workspace filesystem.

Repeat the mapping comparison with the installed Rust store, its
bundled SQLite and the normal `current.sqlite` WAL policy on
67,268,608 bytes. A 1 GiB mapping reduced median read calls from
16,429 to 10. Across 16 paired backups, medians were 207 ms for the
control and 186 ms mapped. In another 16 pairs starting in reverse
order they were 207 and 225 ms. All pairs matched byte for byte,
including the committed WAL change. There is no consistent timing
win and the trial file fits entirely inside that mapping. Retain
the single-step backup, original sync policy and standalone checks.
No raw copy of a WAL database or sharing of recovery extents is
required.

## Settlement and exit

The coordinator now records elapsed time at consecutive boundaries
inside settlement. The future wait plus dependency recheck, training
restore, compact export, commit and retirement add up to internal
settlement time. The outer measurement includes owner bookkeeping.
Background phases are concurrent and must not be added to that pause.
The restore can touch process-wide random state, and export competes
with training in the [earlier CPU comparison](checkpoint-overlap.md#selected-schedule).
Keep both operations on the coordinator. The producer still fails
closed when a verified dependency changes before publication.

At shutdown, measure the original synchronous checkpoint and any
second save caused by a late worker receipt. Count both verified
images, both integrity passes and the exact final generation. Keep
worker drain, time in the enclosing publication call, time inside
the captures, phase counters and process close distinct. This lets
us tell whether shutdown is expensive because it repeats a save or
because a particular synchronous phase is expensive.

## Workstation procedure

The [checkpoint part of this procedure](checkpoint-verification.md#workstation-evidence)
passed at `4c062214` in 61 minutes 13 seconds excluding build. Keep the
procedure for reproduction. Reviewing the separate profile does not
require a new checkpoint trial.

Leave the original and migrated training runs stopped. Keep the
approved migration folder, installed image and prior rollback files.
From the repository on the same workstation, use a temporary checkout.

```bash
(
  set -euo pipefail
  git fetch origin 010-phase-24-local
  trial=$(mktemp -d)
  git worktree add --quiet --detach "$trial" 4c0622144c0fc9084d488ee01abe001a0849883b
  trap 'git worktree remove "$trial"' EXIT
  root=${OEIS_STORAGE_ROOT:-$HOME}
  log=$(mktemp "$root/oeis-checkpoint.XXXXXXXX.log")
  profile="$root/oeis-profile-$(git -C "$trial" rev-parse --short=12 HEAD)"
  echo "Private console log in $log"
  "$trial/scripts/checkpoint-series.sh" --approved-copy \
    "$root/oeis-migration.ZWnrAr8O" --overlap production --profile "$profile" 2>&1 | tee "$log"
)
```

Upload the printed `oeis-restart.*/restart.json` and the separate
`oeis-profile-*/review.zip`. Keep the console
log local. It can contain catalog identifiers and worker error text.
The option selects the usual HIP workload on the private copy. It
has no authority to train on the installation or modify the rollback.

1. Verify the reviewed audit, authenticate and copy the original
   installation, open generation 1 and recheck the immutable prefix.
2. Run with the standard automatic pool, 64 proposals, 32 training
   examples, reference writer, saved maintenance choice and ordinary
   attempt retention. Allow 95 s before the first forced due time
   and 15 s before each later cut and exit. Require actual worker
   completions and learner updates. Record allocation, sizing status
   and queue depths at the labelled sample time. A batch crossing verifier
   completion appears in the reconciliation but earns no overlap.
   Intervals with no full batch during verification remain empty.
3. Exercise three periodic saves. The second retires the original
   SQLite image. The third packs the first updated one. The normal
   exit then packs an image containing work done during verification.
   Quiesce workers before the exit write and fold any watchdog
   receipt into that publication. Preserve independent receipts if a
   prior implementation produced two writes.
4. After the timed exit, compare the two independent retained images.
   Select one position in each of up to 4,096 equal strata of 64 KiB
   frames with an isolated deterministic generator. Read at most
   256 MiB from each file. Record changed logical and compressed bytes
   for each width, separately from the exact whole-image index cost.
   These are samples. Only the counters from real rotations measure
   actual writes. If a late receipt caused a second save, the sample
   describes that short final interval.
5. Open the last committed generation in a fresh process, recheck the
   immutable prefix, verify the captured learner and make another
   update. Reconcile the report on the host.

6. Only after successful validation, release the trial copy and
   recheck the original installation and audit. Run the full
   [profile](../../README.md#profiling-a-stopped-run) with the same
   image and catalog. Start each pass from a fresh generation 1 copy.
   Use automatic sizing for ordinary training and its settled split
   for the diagnostic passes. The reserve applies on both paths.
   Have `perf` and `py-spy` available for stack attribution. See the
   [analysis plan](checkpoint-verification.md#whole-system-profile).

If the checkpoint trial succeeded and the profile was interrupted,
replace `--profile` with `--profile-only` on the **same revision** and
output. This command pins the measured revision even if the branch
advances. The profile checks its own inputs
and reuses matching completed passes. It cannot certify a checkpoint trial.

The original **80–100 minute** validation estimate included a typical
build and used the two earlier trials. The full profile adds 98 scheduled
minutes, five fresh recoveries and exit publications, independent
image and input checks, copies and any periodic saves. At the earlier
355 s restore and 493 s exit rates those two operations alone add
about 71 minutes. Allow **5–7 hours total**, potentially longer on
cold storage. This is an estimate. With the
previous filesystem and reserve, preflight asks for about 315.4 GiB
of scratch allowance plus 144.2 GiB reserve. The measured peak for
the longer predecessor was about 115.5 GiB. The launcher recomputes
requirements and checks free space as it runs.

### Diagnosing a stopped trial

The HIP attempt at `47b5ddf7` stopped after 1,472 s with 654.3 GiB
free at the low point. The last training sample showed 89 updates in
300 s during verification. The training guard fired before the fresh
restart. Its original report cannot distinguish execution storage
pressure, a catalog error or a worker failure. The sample duration
alone does not establish a transport timeout.

The next HIP attempt at `15faa4f5` stopped after 1,406 s. During
generation 2 verification the report recorded one source error,
no worker fault, no execution limit and 628.6 GiB free at the low
point. The console identified a sequence with insufficient terms.
Capture took 252.3 s and 99 updates completed in the following
296.8 s. Verification was still pending. Preserve this as a failed
attempt. It establishes neither a completed save nor a restart.

The trial now separates `short_prompt_skips` from new source faults.
The visible split needs at least one prompt term and one reserved term.
Only an exact `insufficient terms` result for the same entry in the
authenticated projection's unavailable set qualifies. A changed reason,
a previously eligible entry, a missing file, a malformed record or an
entire pass without a usable prompt still fails. Count each row, including
when several arrive together. The local log identifies the unexpected
fault even when an expected skip follows. The saved aggregate
`source_errors` still includes every unusable row. The separate skip
counter starts at zero on each open and is reconciled across capture,
verification and settlement. It earns no training progress.

At `5c8f0265` the six new short-entry tests first reproduced the
failure or misleading last-row diagnosis on the prior implementation.
All 124 focused CPU checks then passed. With the installed wheel, the
Docker adapter completed three automatic-worker saves on the 640-event
fixture, rotated both slots, shut down after five optimizer updates and
reopened generation 5 for another update. The fixture inventory was
unchanged. No complete update fell inside its short verification windows.

The retry uses the same temporary checkout procedure above. The only
package change for this fix is per-row accounting in `run.py`.
The [reader fingerprint](reviewed-audit.json) was renewed after checking
the earlier host reports. Native code, archived payloads, prefix checks,
installation, audit identity and checkpoint format are unchanged.

On a training stop the trial now prints a diagnostic before waiting for
cleanup. The host reads `failure` into the failed report before deleting
the private copy. Check `phase`, `generation`, `verification`,
`execution_full` and `changes`. These counters exclude prior history.
Ordinary solver wall timeouts remain nonfatal. Stage counters can identify
multiple failures in one poll even when only the last error has details.
`progress` counts completed batches before the failing batch and records
its duration separately. A finished background check alone does not
establish publication. A missing or malformed diagnostic, a full disk
or a killed process can leave only the host summary. Failed observations
cannot certify a save, restore or throughput result.

The evaluation error injected at `d1ac9a27` was a reporting test.
The host now distinguishes a recorded diagnostic, an absent file and
a rejected file in `failure_status`. Check restore and audit phases,
SQLite error class and execution-cache occupancy where available. A
`stalled` label identifies worker, learner or verifier budget expiry. Retain
the previous failure report. Reproduce a suspected cause on a disposable
fixture before drawing a conclusion.

The private exercise allows 1,800 seconds without either worker or learner
progress outside verification. The overlap container has a six-hour
diagnostic budget, including a stalled verifier. Set positive integer
`OEIS_CHECKPOINT_IDLE_SECONDS` or `OEIS_CHECKPOINT_MAX_SECONDS` on the host
to adjust these. A timeout leaves incomplete evidence. Neither the ETA nor
the 60–120 second pause objective is a cutoff. The host checks the last
sample and propagates monitoring errors after joining its sampler.

Version 2 reports bind the immutable inventory, each captured generation
and its parent, exact file sizes, replica work, and each archived image
(usually two generations older) to its measured frames and index. Read
selector occupancy against the number of proposal keys in the frozen cut.
Use full-batch counts for overlap and keep crossing and settlement activity
in the subsequent reconciliation. Missing samples remain unknown.
The host can still review earlier reports with their original limitations.

## Evidence boundary

The original full audit report SHA-256 was
`b06d02873edb7213bb6a6b5b14aebdd45e6d33efe62a44012a683505e612e172`.
The Phase 29 report was
`c19697fd1ba12c629083669e1938812d6824daf92d3d54a3a57ae0ef5af76380`.
Both host validators passed again. The installation and initial
snapshot match. The [reviewed receipt](reviewed-audit.json) retains
the earlier report and its producing revision. Its package and native
fingerprints identify the reviewed candidate. The candidate also changes
writer ownership, retirement, verification scheduling, clock and telemetry,
format-6 source attribution and active offer invalidation. The historical
block decoder, Parquet groups, immutable SQLite seal and shard authentication
are unchanged. An offer cache hit never substitutes for the prefix check.

A missing or changed binding stops the procedure. There is no automatic
switch to an exhaustive run. The workstation result, throughput and
capacity decisions, installation changes, retirement of old tools and
release remain separate.

## Local validation

The installed release wheel at `1fd1635a` matched the 64 application
Python sources and its embedded revision. A separate replay of the
final wheel against the original binding-only control reproduced all
nine independent roots, including three fresh backups. The eight warm
changes reused 32,760 selector validations and checked eight new ones.

The CPU rehearsal used a local Docker adapter for the Podman invocation,
a stopped 640-event fixture, the pinned original capture image for the
copy, the selected wheel for training and a receipt for that fixture's
prior full audit. The HIP receipt stayed separate. Both original and
candidate inputs were mounted read-only except for disposable scratch.
The source inventory matched before and after each rehearsal.

| Procedure | Periodic saves | Updates saved | Updates during verification | Fresh generation | Next updates |
| --- | ---: | ---: | ---: | ---: | ---: |
| Automatic sizing, reused CPU audit | 3 | 5 | 0 | 5 | 1 |
| Same with a test-only pause | 3 | 35 | 29 | 5 | 1 |
| Fixed workers, reused CPU audit | 5 | 7 | 0 | 7 | 1 |
| Fixed workers, full CPU audit | 5 | 7 | 0 | 7 | 1 |

The first automatic run recorded two fast workers, two solvers and
one checker under a four-CPU quota. It sampled all 32 frames in the
last work image. All eligible older generations retired. No whole
batch finished during verification in the small unmodified runs.
The separate positive control held each private verifier for nine
seconds using only the external CPU test adapter. No shipped driver
injects that delay. The duration of that control supplies no timing
evidence.

### Matched scheduling checks

Two sets of three pairs ran on the release wheel using the existing
CPU panel, isolated from other test and timing jobs. The first arm
alternated within each set. Each arm migrated 256 distinct events,
made four saves with two further updates between saves, exited and
reopened generation 6 after nine total updates. All six pairs matched
on learning, RNG and continuation.

```bash
PYTHONPATH=tests:. python scripts/checkpoint_scale.py --events 256 \
  --shape distinct --saves 4 --overlap-updates 2 --repeat 3
```

| Median | Synchronous | Periodic |
| --- | ---: | ---: |
| Coordinator pause per cut, 24 cuts per mode | 409 ms | 360 ms |
| Through shutdown | 2.652 s | 2.302 s |
| Process CPU | 2.648 s | 2.520 s |
| Clean shutdown | 502 ms | 369 ms |
| Worker drain | 38 ms | 33 ms |
| Sampled peak allocation | 33.53 MiB | 33.53 MiB |

Periodic saves finished the window faster in four of the six pairs.
The first three pairs favored synchronous on median, the second
three favored periodic. Compare scheduling choices within this
build. These results do not isolate the proposal changes or provide
a reliable workstation rate.

After the first periodic save in each arm, median internal settlement
was 190 ms. The medians by stage were 31 ms waiting, 0.5 ms rechecking
dependencies, 46 ms validating the learner, 86 ms exporting the older
score model, 1.6 ms committing and 20 ms retiring. Each individual
cut reconciled exactly. Medians are independent and need not sum.
Before an older score model existed the median settlement was 56 ms.
Real workstation contributions remain open. In particular, the CPU
panel explicitly waits after two updates. The HIP exercise trains
while verification is active.

### Validation groups

| Release checks | Passed |
| --- | ---: |
| Locked Rust workspace | 136 |
| Rust with PyO3 bindings | 28 |
| Ordinary Python, four processes | 1,832 |
| Ordinary worker transport and dispatch, isolated | 67 |
| Serial CPU, including recovery of 8,193 suspended jobs | 45 |
| Offline AMD compiler | 1 |
| CPU kernel interpreter | 5 |

All 1,950 distinct CPU Python cases passed. Worker transport and
dispatch were excluded from the parallel command and run separately.
The ten additional recovery checks were repeats and are excluded
from the total. Test groups and timed experiments ran consecutively.
The offline check emitted the existing Triton notice about the
future FP fusion default. Changed Rust files passed formatting.
Script syntax, whitespace, source fingerprints and the prior host
reports were checked again. No HIP run or production write was made.

After the failed HIP attempt, 89 focused CPU tests passed across overlap,
restart and checkpoint timing. The three-save Docker rehearsal restored
generation 5 and continued training. A separate simulated evaluation
error during generation 2 reached the host with its stage, exception
class, source location and one completed batch. The report retained
the failed status after scratch removal and excluded the private text.
Both rehearsals left the original fixture unchanged. The injected error
tests reporting only. The earlier attempt at `47b5ddf7` lacked a diagnostic.
