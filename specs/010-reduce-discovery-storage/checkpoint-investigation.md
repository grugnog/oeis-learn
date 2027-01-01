# Phase 27 — Checkpoint cost after installation

> **Current decision.** Installation and first private restart at `fde6f6ad`
> are complete. Keep both saves stopped. T503 needs [three private periodic
> saves with automatic sizing](checkpoint-costs.md#workstation-procedure).
> See [failure guidance](checkpoint-costs.md#diagnosing-a-stopped-trial),
> [evidence still needed](convergence-recovery.md#performance-decisions-and-dependencies)
> and the [PR fast-forward gate](convergence-recovery.md#branch-reconciliation).
> Keep PR #91 pinned pending workstation checkout and rollback checks.

## Starting evidence

The [private first restart](first-restart.md) on the workstation used
`fde6f6ad`. Generation 1 restored the installed 29,970,545 events and
234,725 blocks. The learner took one step on 32 examples and reopened
generation 2 with the matching weights and history. Fast and solver workers
completed 64 and 29 jobs respectively. No evaluation finished during that
short interval. The live installation stayed at generation 1.

The initial 457.0 seconds include reconciliation against the installation.
The 7,065.3 seconds in the fresh process include an exhaustive check of
imported evidence. Neither measures ordinary startup alone.

| First save on HIP | Wall seconds |
| --- | ---: |
| Verify the publication in the frozen image | 136.2 |
| Verify ledger, including full SQLite integrity | 92.1 |
| Publish, including live roots on that build | 90.6 |
| Create the second independent Parquet copy | 84.7 |
| Check imported prefix | 17.1 |
| Check training | 14.2 |
| Remaining new-image work | 12.3 |
| Transition | 9.4 |
| SQLite backup | 7.5 |
| Other, including learner serialization and commit | 15.3 |
| **Total** | **479.4** |

The save used 400.2 process CPU seconds. It wrote 7,008,198,940 bytes of
shards and backed up a 16,353,689,600-byte work image. It did not have an
old pair to retire. Subtracting the copy time would miss the new cost of
archiving earlier work. A single result cannot establish the hourly penalty.

## What can be shared

[Native comparison](../../crates/oeis-core/src/training_seal.rs) reads the
compact inputs on each pinned transaction. It hashes typed SQL values, the
schema, epoch, dictionary objects, evaluations, proposals, recipient sources
and verdicts, conflicts, membership events and present supplements. The
proposal projection is mandatory. On an installed archive it is a view
over the proposal key, profile, target and original audit identity.
A fault test caught an early version that tested for a table and could
therefore skip that view. The regression changes profile data without
changing any row count.

The [writer](../../src/oeis_learn/publication.py) can reuse an expanded
evidence root when the new SHA-256 comparison matches the one that
produced it. Live and frozen readers each compute the comparison. The
first immutable check rebuilds the winners independently. A different
input requires expansion and a new rebuild. With equal inputs the writer
still reads the current support and winners and compares the resulting
membership digest with the prior independent rebuild. Learning is always
read again. A cache entry proves a computation on particular inputs.
It cannot authorize a marker, fallback or retirement.

The cache holds only the latest result in the writer process. Restore
clears it. Readers, cold validation, uninstalled archives and shadowed
schemas keep independent full checks. Nothing is added to a marker,
database schema or historical file. Both copies, actual file digests,
imported prefixes, template and rank checks, foreign keys, SQLite
integrity, ledger, steps, learner, fallback and precommit dependency
checks remain mandatory. This still reads data proportional to history.
It saves repeated expansion, sorting and winner reconstruction.

## Ledger and publication boundary

The ledger timer previously included SQLite's whole-database integrity
check. The native checker now returns its elapsed nanoseconds as a
**subset** of that timer. Subtract it once when estimating the maximum
benefit of optimizing the rest of the ledger. Foreign keys have a separate
exclusive timer. They include relationships outside the queue.

The [fault tests](../../tests/test_checkpoint_scale.py) introduce a
same-length disagreement between a row and its unique index. Both
`integrity_check(queued_sample)` and `quick_check` return success. The
required full check refuses the image. Queue deltas also cannot account
for global free-page ownership, old index pages and references from other
tables. Retain the full check. A safe incremental alternative would need
an authenticated description of the page graph and all changes through
the actual backup. The existing obligation counters do not supply it.

An independent immutable reader can finish after later writes. The
[detached snapshot experiment](local-recovery.md#why-keep-the-writer-boundary)
also proves the original freeze ticket then fails, even after a second
freeze. Releasing it early would need a separate durable owner of the
pending learner, work, shards and dependencies, ordered marker publication,
crash recovery and a rule for later updates after failure. Keep the current
synchronous owner while measuring the remaining pause. No early marker,
second publisher or background rotation is introduced.

## Local measurements

[Run the scaling panel](local-recovery.md#checkpoint-scaling) with five saves
each at 128, 1,024 and 4,096 events. The control used the `ab413069` release
wheel, identical application and Rust sources to `ceec496f`. The candidate
wheel was built at `fa55b1f3`. Both used the same compiler, single-thread
settings, Parquet layout, repeated and distinct populations and one
optimizer update per save. Each had one new throttled cgroup period
(34.2 ms and 4.3 ms respectively). No test jobs ran alongside the timings.
Both panels ran in the same fixture order. Control ran first. The smallest
differences are inconclusive, and neither panel estimates an end-to-end
rate, tail bound or HIP speedup.

All six pairs produced the same counts, draws, learning, optimizer, host
and Torch RNG, model version and next-step proofs. All 12 series reopened
generation 6 without fallback. The table shows the first save separately
and medians for saves 2–5, including retirement. CPU is process time.
Freeze measures the ledger boundary through marker commit. Times are
milliseconds, with the control followed by the candidate.

| Input | Events | First save | Recurring wall | Recurring CPU | Frozen interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| Repeated | 128 | 547 → 616 | 425 → 406 | 359 → 342 | 371 → 358 |
| Distinct | 128 | 266 → 273 | 400 → 387 | 337 → 314 | 357 → 345 |
| Repeated | 1,024 | 349 → 307 | 475 → 380 | 420 → 318 | 390 → 334 |
| Distinct | 1,024 | 553 → 462 | 725 → 619 | 661 → 527 | 574 → 512 |
| Repeated | 4,096 | 889 → 527 | 892 → 482 | 806 → 412 | 660 → 425 |
| Distinct | 4,096 | 2,762 → 1,505 | 2,250 → 1,144 | 2,160 → 1,065 | 1,654 → 987 |

Two small first saves were slower. At 4,096 distinct events the four
recurring saves were 2,742, 2,246, 2,255 and 2,227 ms before the change
and 1,488, 1,212, 1,075 and 1,051 ms after it. Calling-thread bytes
returned by reads fell from 436.9 to 264.3 MB per recurring save on that
case. On repeated data they were nearly unchanged at 30.4 and 30.5 MB.
These counts include cached reads. They are not physical disk traffic.
The candidate expanded evidence and rebuilt membership once per series.
For the two largest inputs the first saves wrote 780,442 and 1,229,374
bytes of Parquet respectively. The next four in each series wrote zero.

### Changed evidence

On a disposable copy of the last 4,096-distinct image, select the first
eight support verdicts ordered by entry, structure, assignment and verdict.
Withdraw one more using `Publisher.publish` before each pair. Back up the
result, then compare `roots()` on the writer and `verify()` on a new
immutable reader against the same operations with one shared
`CheckpointSeals` instance. Alternate which implementation runs first.
Both sides must agree with each other and with the copied projection.
Each withdrawal changed the roots, triggered one new expansion and
required a fresh membership rebuild.

This isolates publication and verification including reader setup. It
excludes backup and the rest of the save. In milliseconds, the full
path took 1,448, 1,468, 1,619, 1,229, 1,877, 1,463, 1,542 and 1,661.
The candidate took 909, 1,200, 1,247, 1,522, 1,232, 1,023, 900 and
1,022. Medians fell from 1,505 to 1,111 ms. One of eight pairs regressed.
This is evidence for computing the logical expansion once on changed
inputs. It does not justify skipping the independent checks.

### Integrity and cache alternatives

On that same image, run six pairs of new immutable readers, alternating
the order of 2 and 64 MiB SQLite cache targets. Time `verify_ledger()`
and `PRAGMA foreign_key_check` separately. Median SQLite integrity took
77.0 and 83.8 ms. The remaining ledger work took 1.2 and 1.0 ms. Reference
checks took 21.3 and 18.4 ms, with one 199.3 ms outlier at 2 MiB. The
larger cache did not consistently help. Keep the existing setting. Even
eliminating the entire application ledger pass would leave almost all
of the ledger interval intact on this fixture.

We also prototyped a physical comparison for the imported prefix on
the immutable image. Enumerate `dbstat` page numbers per main schema,
audit event and profile, block and four dictionary tables. Hash ordered
page numbers and page bytes per table. Across ten alternating observations
the prototype took a median 22.7 ms to map and read 1,903 pages versus
25.9 ms for the existing bounded logical seal. This is a feasibility
check with Python file reads, not a production proof. A change to an
evaluation counter or a dictionary append altered the physical result
while preserving the approved prefix. Editing an imported profile
invalidated both. A whole-table miss would pay both costs. Keep the
logical prefix check and avoid maintaining a second page index.

### Private rehearsal

The release wheel at `bcdf08ac` trained on a private 640-event installation
from a separate CPU build. The five consecutive saves alternated slots
1, 0, 1, 0, 1. The first wrote 122,274 bytes of Parquet. Each subsequent
save reused all 122,274 bytes and retired the older pair. The second and
third saves reused the earlier rebuild. The last two rebuilt after
changes. Fast, solver and evaluation workers finished 521, 162 and 41 jobs.
Nine optimizer steps used 281 examples. A fresh process reopened
generation 6 and verified the imported history. The source inventory
was identical afterwards.

The local adapter used Docker with read-only wheel and driver mounts
and an existing CPU base image in place of the two labeled Podman
images. It exercised both installed builds and the actual private
copy, worker, save and restore paths. Workstation image labels, HIP
and the mature archive remain to be checked. The shell launcher also selected the
expected revision, build target, tag and arguments in a temporary
checkout with stubbed Podman and Python commands for both a cached
and a missing image. The Docker fixture logged PyTorch's optional
NumPy warning. This exercise uses Torch tensors and completed the
full imported-history audit.

### Recovery checks

A RAM-backed fixture exposed a stale listing when a valid replacement
marker had the same length and directory timestamp as its predecessor.
A reused reader selected generation 1 while a fresh reader selected
generation 2. Recovery selection and strict retirement inventories now
read the directory again. A successful rename also invalidates the
writer's listing. The writer can still share names between pair checks.
The regression forces identical directory stamps, requires generation 2
without fallback and checks that a legacy shared pair still requires
repacking. The hourly-save fixtures retained the limit of three directory
walks per save. This fix followed the timed panel.

The initial parallel run also exposed three corruption cases with an outdated
test stub and six worker timing failures under load. The injection now
accepts the optional comparison argument and still supplies a bad root.
All 49 ordinary transport tests passed when run on their own with the
original watchdogs and deadlines.

The rebuilt release wheel matched all 63 Python source files and
reported the expected native revision. The final run covered 1,791
other parallel tests, the 49 isolated transport tests, 45 serial tests
including recovery with 8,193 parked jobs, one offline AMD compilation
test and five interpreter tests. All 1,891 passed. The compiler warned
about Triton's default floating-point fusion setting. Rust passed 136
workspace checks. The core library also passed 27 checks with PyO3
enabled. See the [CPU groups](../../tests/README.md) for the commands.
To reproduce this split, exclude `tests/test_worker_transport.py` from
the parallel group with `--ignore`, then run that file separately with
the same selection and `-n 0`. Leave the serial group intact.

## One private workstation run

Keep training stopped, the reviewed generation 1 unchanged and the original
backup, checkout, catalog and pinned migration image available. From the
existing repository use a temporary checkout of this branch. Confirm the
fetched revision against the published trial revision before launching.
The script accepts an absolute path to the completed migration workspace.

```bash
(
  set -euo pipefail
  git fetch origin 010-phase-24-local
  trial=$(mktemp -d)
  git worktree add --quiet --detach "$trial" FETCH_HEAD
  trap 'git worktree remove "$trial"' EXIT
  "$trial/scripts/checkpoint-series.sh" --approved-copy "${OEIS_STORAGE_ROOT:-$HOME}/oeis-migration.ZWnrAr8O"
)
```

[The launcher](../../scripts/checkpoint-series.sh) reuses or builds a
separately tagged `storage-comparison` image for the clean checkout.
[The verifier](../../scripts/verify_migrated_run.py) runs the original
installed wheel for the approval, rollback, catalog and copy checks. Only
that container sees the read-only installation. Only the candidate uses
the GPU. Both training and the fresh process check the candidate wheel
record, revision, image and matching guest, SQLite, PyArrow, PyTorch and
solver versions. Preserve the [original one-save command](first-restart.md)
for the pinned installation check.

The first two intervals seek worker completion and learner advancement.
The other three also allow time for completed evaluations, up to the
same 64 batch calls or 60 seconds between batches. Each interval needs
worker and learner progress. A zero evaluation count remains observable.
These brief windows sample checkpoint behavior. They cannot establish
steady-state training throughput. All five saves run on one private
copy with real learner updates. Generation 2 creates the other Parquet
slot. Generations 3–6 can reuse existing shards, replace older SQLite
images with range archives and retain scoring weights. The verifier
copies only checked ownership receipts for the original work and learner
so retirement can proceed. It reports deferred retirement or a recopy
as an observation. It checks the parent, marker, history, slot, learner
and worker progress on each save, then reopens generation 6 in a fresh
process and verifies the entire imported history once.

The initial space allowance extends the original two-pair estimate by
four times the sum of two work images and one input pair, including
possible deferred retirement. The previous workstation inventory implies
315.4 GiB for the trial plus a 144.2 GiB reserve. Allow **about 460 GiB
free after the build**. The script recalculates both at launch. The host
samples available space once per second through copy, saves and restart.
The minimum includes concurrent filesystem activity and can miss shorter
peaks. The terminal prints progress, elapsed time and free space. The
private trial is disposable. A failed run cannot publish a complete
report or advance the installed state.

Upload only **`restart.json`** from the printed directory. Look for
`checkpoint-series/v1`, `complete`, `verified`, five observations and
generation 6. The outer revision and image identify the installation.
The candidate fields identify the actual training build. Save phases
are exclusive wall intervals. The integrity counter belongs inside
the ledger interval. Fresh-process wall time includes restore and audit.
Do not add the nested durations again.

Budget about **3–4 hours** on the same idle workstation with a warm
build cache. Allow 10–30 minutes for building, copying and opening,
roughly 30–65 minutes for five short learning intervals, saves and
rotation, and about two hours for the fresh process including the
audit. The first archive pack and full-size proof costs have not been
timed on this build. These estimates are for scheduling only.

## How to interpret the result

Compare generation 2 with the original first save by phase. Separate
generation 3, which can pack the first SQLite image, from generations
4–6. Report the individual freezes, retirements and any copied Parquet
bytes. Separate intervals that expanded new evidence from those that
reused a verified rebuild. Relate these to completed evaluations and
learner steps. Report the full restore and the separate audit even if
the later freezes are short.

[T375 and T394](tasks.md) remain open. The writer still authenticates the
imported prefix and reads tables proportional to history. Full SQLite
integrity and foreign key checks still run on every candidate. Evaluate
the remaining synchronous cost on the workstation before considering
an asynchronous design. This trial supplies no matched training-rate
control for T274. It does not authorize a launch change, retirement of
the original backup, Phase 26 cleanup or release.

## Workstation result and Phase 28 baseline

The private HIP series at `a79cfa9e` passed. Replaying the report checks
in `scripts/verify_migrated_run.py` confirmed the same generation 1,
image and revision as the `fde6f6ad` control. Generation 2 matched the
earlier learner weights and all other reported checkpoint fields except
the marker digest. The two runs dispatched different amounts of work.
The series completed 384 fast jobs, 181 solver jobs, 37 evaluations and
five optimizer updates on 160 examples. The fresh process reopened
generation 6 exactly with all 29,970,545 imported events.

| Generation | Save s | SQLite backup s | Integrity s | Foreign keys s | Pair shards s | Pack s | Verify pack s | Rebuilt winners |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 2 | 455.0 | 38.1 | 92.1 | 36.2 | 89.2 | — | — | Yes |
| 3 | 620.0 | 50.2 | 99.0 | 36.4 | 2.2 | 165.0 | 49.8 | Yes |
| 4 | 475.0 | 27.2 | 92.2 | 36.7 | 30.8 | 31.1 | 49.5 | Yes |
| 5 | 377.8 | 27.8 | 93.4 | 36.8 | 30.8 | 24.7 | 49.5 | No |
| 6 | 369.9 | 27.3 | 91.5 | 36.0 | 30.7 | 20.3 | 49.9 | No |

Generation 2 took 5.1% less wall time than the original 479.4 s save.
All four subsequent saves reused the full 7,008,198,940 bytes of Parquet
and retired the eligible older pair. The first SQLite pack wrote 10.37 GB.
The next three wrote 8.2, 20.3 and 20.3 MB, reusing at least 99.8% of
the encoded range bytes. Verification still decodes the complete image.
File reuse alone does not explain the 2.2 to 30.8 s pairing change.

The report measured 10,247.9 s including the initial 484.8 s open and
2,297.7 s spent saving. The fresh process took 7,283.6 s including
347.5 s to restore and 6,933.1 s to audit. Minimum free space was
683.6 GiB, down 109.7 GiB from the first space check, with 144.2 GiB
reserved. Filesystem samples include unrelated activity. These five short
intervals do not establish the hourly change rate, a tail percentile,
the SC-006 matched space reduction or sustained training throughput.

The last two saves averaged 373.8 s. Integrity and foreign keys took
128.9 s, packing and verifying the older image another 72.2 s. Moving
this work off the training path could recover part of that time, subject
to contention and final drain. The native freeze contract still rejects
a thawed ticket even after a successful detached read. Phase 28 reran
`test_private_verification_cannot_commit_after_the_writer_advances`
on the installed CPU wheel and confirmed both rejection and recovery
of the last committed generation. Before changing publication, decide
whether updates may proceed while the next recovery point remains
unverified and what happens to those updates on failure.
