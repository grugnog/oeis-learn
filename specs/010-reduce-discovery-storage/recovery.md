# Recovery decisions and controls

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

## Selected implementation

New checkpoints use standalone images and ordinary serial packing.
The range writer, parallel comparison arm and geometry switches have
been removed. Retain range readers, pinned dependencies, repack and
independent fallback. Normal publication overlaps verification.
Shutdown and cold recovery still require completed verification. See
[the installed trials](checkpoint-verification.md) for measured effects.
The experiment descriptions below refer to the archived builds.

## Required guarantees

Keep the two latest usable saves independently resumable. A training
pair consists of the authenticated commit, its complete work image
and learner bundle, including optimizer and random state. Keep the
matching catalog, configuration and transitive dependencies. Move the
complete tree for portability. Verify every historical generation for
evidence, ordered replay, inspection and scoring. Older optimizer
bundles may retire only after verification. The ordinary profile clone
is a selected working pair with review pins. It cannot replace the
portable archive.

For direct import, preserve the original format-6 publication, dependent
history and producing build as the rollback option. Verify the new
installation in isolation from its stage and the original. Establish
two independently resumable Spec 010 pairs before retiring any fallback.
An old scoring bundle cannot supply missing optimizer state.

The standalone implementation used to share a digest-named learner
between adjacent offline review saves. A hard link shares that failure
mode. Filesystem clones can share extents. Reserializing can consume
substantial CPU and can produce different container bytes. The retained
path copies the first unchanged bundle through independent writes to a
private file, checks its digest, syncs it and alternates verified names
on subsequent reviews. A committed marker selects either the original
name or its `.replica` companion. The logical digest is identical.
This protects against losing one learner file. Loss of the entire
device still requires a separate backup.

The additional charge is one learner file for a run of identical
bundles, with temporary space during repair. Existing saves are readable.
An older pair already sharing one file cannot acquire redundancy until
a new save completes. Do not remove a companion by inspecting only the
newest commit.

## Disposition by mechanism

| Mechanism | Evidence and status | Required before selection |
| --- | --- | --- |
| Frozen SQLite backup with two standalone pairs | Retained control with independent learner writes | Check two moved pairs and all historical publications on every new layout |
| Borrowed SQLite values | Common implementation from `57da8632` | Isolate against its parent with all other code held fixed |
| Tensor hashing from contiguous buffers | Common implementation from `0ab3a17b` | Compare to its parent with the same tensors, verify byte parity on the fallback |
| Binary delivery receipts | Disposable trial from `a315a5d9` and `0dd91ce0` | Measure ordinal, index, retry and damage costs alone |
| Shared learning boundary | Disposable trial from `0dd91ce0` | Verify ordered prefix, withdrawals and support in isolation |
| Parallel range writing | Disposable trial from `7c081f98` | Compare one and two writers on the same layout and recovery cut |
| SQLite blocks and indexed Parquet segments | Both passed small installed-copy parity, tampering, interruption, relocation and recovery tests | Complete [representative sizing](capacity.md) before selection |
| Version 2 range manifests | Disposable split recovery on both layouts | Charge backup, copy, verification, older scoring assets, maintenance and peak scratch to the same cut |
| Two immutable stores | Required for a split layout, tested during import and Phase 3 | Include each replica at peak. Exercise [orphan handling](contracts/storage.md#external-segment-publication), independent damage and pinned cleanup |

The ordinary creator has no trial marker. Experimental layouts use an
explicit version, receipt representation and learning boundary. A missing
or incompatible declaration cannot legitimize binary keys or a shared
boundary. Keep original digest verification on both paths. A future
selected version gets one creator. Retain verified readers and remove
unselected creation paths after the decision.

## Independent range stores

The split trial captures the working cursors for receipts, verdicts,
comparisons, rewrites and training steps from the frozen backup. The
external evidence inventory binds its final ordered event to the same
save. Recovery checks both boundaries and the full image digest, then
rechecks ledger, roots and steps. Readers resolve an ordered list of
64 KiB ranges from a single store. The working cursors are positions,
never event counts. A gap in row IDs cannot omit an event.

The next writer chooses the store opposite the verified fallback, even
after an interrupted generation. An immutable range may be reused within
that store only. Even identical images get two manifests. The writer
syncs files and directory entries before publishing a marker and checks
the reconstructed digest against the frozen backup. Reclamation waits
for readers and verifies retained manifests. The fault tests interrupt
writes, rotation and cleanup, damage one copy and relocate a stopped
tree. Loss of a range can invalidate other historical images in that
store. Keep a separate physical backup.

This approach shares unchanged ranges between saves while preserving
indexed queries in the working database. It still scans the complete
backup on every save, and a cold open expands it into scratch. No row
is removed from the working database on the strength of a cursor alone.
An immutable copy avoids rewriting unchanged bytes. It does not remove
the cost of reading them.

## Validation order

1. Run `tests/test_paired_recovery.py`, `tests/test_review_recovery.py`,
   `tests/test_training_snapshot.py`, `tests/test_proposal_receipts.py` and
   the [small import controls](../../tests/test_storage_conversion.py).
   Verify a cold moved copy, including older scoring exports, and damage
   each recent learner in isolation. Count both physical allocations.
2. Keep the reference and T022 hold. Candidate timing, a production
   migration and deployment still require separate authorization. Isolated
   CPU operation and recovery measurements on disposable copies are
   authorized. They cannot qualify sustained training.
3. After timing is authorized, isolate build changes first. Then compare
   each single layout against the same control. Check write failure, stale
   references, full disk, independent fallback, post-save learning and
   cold restore. Combine supported changes only after these checks.
4. Record independent dispositions and the combined decision in the
   [release inventory](contracts/measurement.md#release-decision-record).
   Require the mandatory portability guarantee even if backup savings
   miss SC-006. Keep an inconclusive result visible and retain the control.

## Five saves after direct import

CPU wheel `cde49ac2` used the same 64-event stopped format-6 input in
four independent installations for each workload. Each interval added
one or eight optimizer updates. All five checkpoints, ordered steps,
membership roots, resumed RNG and next update agreed within each
workload. Both rates used the reverse layout order of the other run.
The resulting last step was 7 or 42, including the original two steps.
The driver reopened the latest pair, checked historical scoring during
cleanup, verified a second cleanup reclaimed nothing, then required
the previous complete pair. Separate fault tests damage the latest
copy, interrupt writes and cleanup, and hold a reader pin.

All sizes are allocated MiB. **Pair** is the two newest complete
recovery sets, including learners, manifests and any external shards.
**Recovery** includes older files under the recovery directory.
**Installed** includes the complete installed tree. These columns
overlap. **Save growth** is the largest observed increase above each
save's own opening allocation. **Peak** is the simultaneous sampled
total across the source, stage, installed and scratch paths through
reopen. It excludes the catalog. Maximum observation gaps were 38–97 ms.
A short allocation may escape observation.

| Updates | Evidence and recovery | Pair | Recovery | Installed | Save growth | Peak |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | SQLite standalone | 9.602 | 15.117 | 23.688 | 6.391 | 47.199 |
| 1 | SQLite split | 7.852 | 13.098 | 21.668 | 6.922 | 45.512 |
| 1 | Parquet standalone | 9.398 | 14.773 | 23.211 | 6.160 | 46.516 |
| 1 | Parquet split | 7.672 | 12.793 | 21.230 | 6.543 | 44.680 |
| 8 | SQLite standalone | 9.652 | 15.203 | 23.797 | 6.414 | 48.777 |
| 8 | SQLite split | 7.875 | 13.141 | 21.734 | 6.961 | 47.047 |
| 8 | Parquet standalone | 9.449 | 14.855 | 23.316 | 6.199 | 48.066 |
| 8 | Parquet split | 7.691 | 12.836 | 21.297 | 6.574 | 46.242 |

Times below are wall milliseconds. Save is the median of five, followed
by one new runtime open, one fallback read and one full maintenance pass.
The runtime and database handles are fresh. The OS file cache was not
flushed. Neither these single reads nor the save timings establish a
speed ranking on the shared VM.

| Updates | Evidence and recovery | Save | Open | Previous | Cleanup | Range bytes written / reused |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 1 | SQLite standalone | 465 | 362 | 105 | 1,426 | 964,238 / 1,038,804 |
| 1 | SQLite split | 388 | 299 | 92 | 1,522 | 1,736,449 / 1,311,378 |
| 1 | Parquet standalone | 367 | 242 | 86 | 825 | 819,078 / 685,637 |
| 1 | Parquet split | 510 | 306 | 101 | 938 | 1,359,014 / 942,147 |
| 8 | SQLite standalone | 518 | 357 | 128 | 1,429 | 995,691 / 1,032,888 |
| 8 | SQLite split | 430 | 359 | 106 | 1,203 | 1,772,837 / 1,318,065 |
| 8 | Parquet standalone | 362 | 270 | 91 | 982 | 850,474 / 679,718 |
| 8 | Parquet split | 450 | 262 | 96 | 1,485 | 1,402,580 / 942,153 |

Range counters cover compressed writes and existing ranges found by the
writer. Standalone still compresses older saves. Both paths first write
a complete SQLite backup. Every arm wrote 17,638,625 learner bytes and
4,641,780 scoring bytes. In each Parquet arm, the separate evidence
writer copied 25,751 bytes and reused 103,004. These counters cover file
contents. Disk allocation and temporary space are in the first table.

Across the five saves per arm, SQLite backup took 48–114 ms, learner
hashing 18–43 ms and bundle sync 12–25 ms. Reading and verifying the
prior, fallback and new images took 696–1,718 ms in total per arm.
Range archiving added 120–234 ms plus 29–61 ms for range verification.
Independent verification dominates copying in these tests. The condition
for a further native range writer (T064) was absent.

**Keep standalone.** Split saved 1.98–2.06 MiB after five saves but
raised the observed incremental peak by 6.0–8.5%. SC-006 requires a
30% reduction. Neither compression nor reuse eliminates temporary
coexistence of the backup and new ranges. T066's local comparison
supplies no basis for replacing the default. Reproduce with the
[recovery commands](quickstart.md#local-retention-and-recovery-checks).

### One writer or two

The matching live exercise held binary keys and a shared step header
fixed. It used 80 arrivals and 10 updates over five saves per run.
The three processes ran in forward and reverse order. Each verified
all five markers, both current learners and the same direct first and
last step, chain, training, RNG and replayed roots. The two-writer
variant parallelizes only range compression and sync. The owner still
orders the manifest.

| Layout | Recovery MiB, forward / reverse | Median save ms | Slowest save ms | Range archive ms, sum | Restore ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Standalone | 13.65 / 13.66 | 262 / 395 | 293 / 499 | 78 / 140 | 208 / 422 |
| Split, one writer | 11.27 / 11.29 | 306 / 469 | 410 / 567 | 199 / 219 | 223 / 356 |
| Split, two writers | 11.27 / 11.27 | 466 / 490 | 553 / 765 | 155 / 214 | 308 / 367 |

Two writers cut range time by 44 ms in one order and 5 ms in the
other, while median and worst save times rose in both. Wall time for
the control went from 4.41 to 8.42 s across orders. This instability
precludes a throughput claim. Keep serial rotation. The comparison
uses the common CPU fixture and phase counters. The unrelated profile
recovery utility in `scripts/profile_recovery.py` repairs interrupted
profiler output and has no role in training checkpoint construction.

### Constant new work with growing history

The [verification probe](https://github.com/grugnog/oeis-learn/blob/549e3af026a87cd42692289a2d274d5d5e4d4a30/specs/010-reduce-discovery-storage/verification_probe.py) at `549e3af0` applied one new step
after a history of 63, 511 or 4,095. Each original and shared boundary
used identical draws and a zero aggregate baseline. A Python reader
recomputed ordered step hashes, bound each reference to its verdict,
proposal and weight, and checked both the parent and final digest.
It held the two fixture supports in memory and fetched one or 128
steps per batch. Native verification additionally reconciles the
baseline, usage, membership and revocations. All three paths rejected
a changed first step at every cut. The native checker verified the
repaired history again after rollback.

The [current prefix regression](../../tests/test_training_snapshot.py)
changes the first consumed step after another page of valid history. For the
historical timing series use the `549e3af0` checkout and its CPU wheel, with
`PYTHONPATH="$PWD/tests" python specs/010-reduce-discovery-storage/verification_probe.py "$work/verification"`
in a fresh scratch directory. For current costs use [checkpoint scaling](local-recovery.md#checkpoint-scaling).

| Steps | Boundary | Native full ms | One row ms | 128 rows ms |
| ---: | --- | ---: | ---: | ---: |
| 64 | Original | 0.960 | 0.280 | 0.248 |
| 64 | Shared | 0.794 | 0.389 | 0.300 |
| 512 | Original | 2.469 | 2.223 | 2.147 |
| 512 | Shared | 1.474 | 2.028 | 1.925 |
| 4,096 | Original | 8.860 | 24.140 | 21.102 |
| 4,096 | Shared | 8.721 | 22.384 | 22.398 |

Medians are process CPU over eight alternating rounds after a warm-up
on `cde49ac2`. These calls isolate the history inside an image from
the other save costs above. Batching the independent reader cannot
justify trusting a previous prefix. Keep the native verifier and
the complete walk. A shorter trusted-prefix scheme would need its
own protection against damage to old support or membership.

## Phase 17 — File count at the stopped census

Isolate file count from payload. On Linux overlayfs with 4 KiB blocks,
PyArrow 27 and one process, project 29,970,545 events at 128 rows per
group. Round up to 234,145 groups and again to whole files. Create one
directory per geometry with the names from `evidence_store._paths`.
Use small real Zstd Parquet files with page checksums, a single int64
ordinal column of zeros, one row per group, no stored Arrow schema.
Use the same group count even in the last proxy file. Encode once per
geometry. For each file write exclusively to `.segment.tmp`, flush,
fsync, replace the final name and fsync its parent. No sparse files,
links or in-memory filesystem. Release each geometry before the next.

| Groups | Files | Data bytes/file | Allocated MiB | Publish s | Inventory s | Seal s | Reopen s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 8 | 29,269 | 1,988 | 114.33 | 88.53 | 1.21 | 11.02 | 4.42 |
| 32 | 7,318 | 7,701 | 57.17 | 30.49 | 0.34 | 3.42 | 1.04 |
| 2 | 117,073 | 560 | 457.32 | 442.07 | 8.91 | 60.74 | 21.27 |

Use the real inventory and `migration_stage._manifest` for the unsealed
and sealed passes. The proxy stage includes empty image, bundle, summary
and prompt placeholders. The marker comprises both serialized maps.
Verify its bytes after reopening, compare file hashes, sizes and total
payload. The markers were 6,322,368, 1,580,952 and 25,170,959 bytes in
run order. Peak process RSS including the runtime and duplicate decoded
maps was 342 MiB through the first two cases and 629 MiB overall.

At eight groups also open all 29,269 footers (1.04 s), independently copy
and fsync each file and directory, and verify the new inventory (58.31 s).
Truncate the last original by one byte. Sealed verification rejected it,
the independent copy still matched, and replacing just that file restored
the complete original inventory. The [installed interruption and damage
drill](results.md#phase-17--layout-selection-from-the-third-workstation-cut)
separately exercises real publication, learner and recovery semantics.

All three counts passed. Only one observation per geometry, with some
concurrent correctness checks during the filesystem exercise. Treat these
times as indicative. This isolates directory and metadata handling. It
cannot predict workstation write, restore or training times, full row
compression, cache misses or power-loss durability. The default keeps
a smaller retry unit than 32 groups and avoids the fourfold inventory
at two. Allow at least 87,807 shard files for a retained stage plus
two recovery copies at full groups, before directories, temporary files
or lower occupancy. Check actual available inodes as well as free bytes.

## Smaller mutable checkpoint decision

For T388, retain the standalone serial writer as the control. Five-event
rotations showed repeated page copies and the [larger sample of 13
events](convergence-migration.md#recovery-maintenance-and-repeat-work)
still traversed every imported record. These samples cannot establish
the mature working set or pause distribution. Wait for the T082 recovery
decision and a mature five-save control before starting a prototype.

If unchanged history dominates measured growth or pauses, compare one
private split layout with the same stopped save and five fixed arrival
batches. Seal imported indexes and settled history separately. Keep live
work, new events, counters and pending continuation in the mutable store.
Bind the immutable roots, mutable snapshot, prompt image, exact templates
and learner to one atomic generation marker. Retain two independently
relocatable recovery sets including every immutable dependency. Require
equivalent proofs of B-tree integrity, ordering, uniqueness, free pages,
foreign keys and complete cross-store reachability before reusing a
changed-page proof.

Measure physical writes, peak incremental space by device with all
scratch, rollback and both pairs, cold and warm lookups, save stalls,
reopen and pinned cleanup. Interrupt each write, sync, rename and
retirement. Damage either copy, relocate each alone, replay all historical
queries, advance the restored learner and roll back to the prior epoch.
Reject any missing or shared required dependency, differing result,
unproved bound, saving below SC-006 or failure of SC-005, SC-007, SC-008
or SC-011. Keep the serial writer and prior negative results until a
replacement satisfies the whole comparison.
