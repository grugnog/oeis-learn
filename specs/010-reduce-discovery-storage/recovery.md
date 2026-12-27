# Recovery decisions and controls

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
| SQLite blocks and indexed Parquet segments | Planned [direct import comparison](plan.md#layout-decision) | Test tampering, truncation, relocation, interrupted commit, first cold restore and ordinary read parity on each layout |
| Two immutable stores | Required for a split layout, tested during import and Phase 3 | Include each replica at peak. Exercise [orphan handling](contracts/storage.md#external-segment-publication), independent damage and pinned cleanup |

The ordinary creator has no trial marker. Experimental layouts use an
explicit version, receipt representation and learning boundary. A missing
or incompatible declaration cannot legitimize binary keys or a shared
boundary. Keep original digest verification on both paths. A future
selected version gets one creator. Retain verified readers and remove
unselected creation paths after the decision.

## Validation order

1. Run `tests/test_paired_recovery.py`, `tests/test_review_recovery.py`,
   `tests/test_training_snapshot.py`, `tests/test_proposal_receipts.py` and
   the [small import controls](../../tests/test_storage_conversion.py).
   Verify a cold moved copy, including older scoring exports, and damage
   each recent learner in isolation. Count both physical allocations.
2. Keep the reference and T022 hold. Candidate timing, a production
   migration and deployment still require separate authorization. The
   existing CPU regression tests exercise correctness only.
3. After timing is authorized, isolate build changes first. Then compare
   each single layout against the same control. Check write failure, stale
   references, full disk, independent fallback, post-save learning and
   cold restore. Combine supported changes only after these checks.
4. Record independent dispositions and the combined decision in the
   [release inventory](contracts/measurement.md#release-decision-record).
   Require the mandatory portability guarantee even if backup savings
   miss SC-006. Keep an inconclusive result visible and retain the control.
