# Operator, migration and recovery contract

> **Current decision.** Installation and first private restart at `fde6f6ad`
> are complete. The [automatic checkpoint trial](../checkpoint-followup.md)
> also passed on a private copy. Keep both saves stopped.
> See [failure guidance](../checkpoint-costs.md#diagnosing-a-stopped-trial),
> [evidence still needed](../convergence-recovery.md#performance-decisions-and-dependencies)
> and the [PR fast-forward gate](../convergence-recovery.md#branch-reconciliation).
> Keep PR #91 pinned pending workstation checkout and rollback checks.

A periodic marker requires the same live publisher, immutable parent and
verified pair through settlement. Abnormal close cancels publication.
Unverified history blocks physical retirement. See the [recovery
decisions](../convergence-recovery.md#what-changed).

The selected operator path goes directly from a stopped Spec 007
format-6 publication to a new Spec 010 save. Keep the original and its
reader for rollback. The [reference commands](../../../README.md#format-boundary)
and [existing estimate](../capacity.md) support controls on disposable
copies. Specify `--layout sqlite` or `--layout parquet` on a fresh staged
preview. SQLite is the generic preview default. Parquet requires the pinned storage extra. Repeat the
same options to resume. Omission on apply uses the approved geometry.
A production migration needs explicit authorization.

The [workstation launcher](../quickstart.md#read-only-format-6-preflight)
pins the installed build, image, source assets and catalog originals,
host paths, private directory, physical device and minimum reserve.
Use the original catalog revision, exact template reporting, SQLite
working state, Parquet history, one checker, 128 rows per group and eight
groups per shard. The preflight lock covers the entire scan. Its local
pin record and aggregate upload cannot authorize installation.

An explicit [guarded start](../quickstart.md#guarded-preparation)
may create the private build under the same lock after checking the reviewed
rehearsal fingerprint, integrity, sample coverage, blockers and projected
space through the next save. Ordinary preflight stays read-only even on
success. Only explicit preparation using the original directory can
resume the build. A repeated preparation on a sealed stage verifies its
report, inputs and entire inventory without running the installer.
Only an explicit apply with the reviewed digest may install. A fresh
process validates the private install before publication at the new
path. No operation changes the active run selection.

## Operations

For direct format 6, offer the [explicit probe decision](../quickstart.md#legacy-loop-probes)
only after signed input, winner, membership, status and ordering validation.
Keep the observed counts and digest in the preview. The operator launcher
retains the choice in its pins. Approval always includes the actual
history, model dependencies and executable inputs. Full analysis of the
[convergence decisions](../convergence.md) separates this preparation
policy from the release gates.


| Operation | Effect |
| --- | --- |
| `history --state PATH` | Authenticate nested rollback inventories. Return the non-additive epochs, producing revisions, scoring gaps and original paths. |
| `cleanup --state PATH` | Inspect ownership and deferrals. Add `--apply` to retry safe retirements under the stopped lock. |
| `repack --state PATH --destination COPY` | Check every dependency, optionally requesting `--page-size N`. Read the skipped/pinned list and catalog requirement before using the copy. |
| `migrate --estimate` | Read-only capacity assessment. Use the same paths and settings as preview. Bound scratch use and remove private samples. Produce no stage or approval. |
| `migrate --preview --stage PATH` | Prepare a fresh private stage. Check capacity first. A complete preview returns the digest, impacts, blockers and storage report. |
| `migrate --preview --stage PATH --resume` | Explicit continuation of a compatible incomplete stage. Validate pins, committed chunks and free space before proceeding. |
| `migrate --apply DIGEST --stage PATH` | Recheck approval and inputs, install only sealed bytes, verify in a fresh process and atomically activate. An exact retry does no duplicate work. |
| `migrate --template-count estimated` | Opt-in trial change to the distinct independent-template statistic on a new staged activation. Include it in estimate, preview, resume and apply. Reject it with unstaged activation, ordinary maintenance or an old approval. Omission preserves the source method. |

Keep `--workers`, `--previous-catalog`, archive-transfer settings, JSON
stdout and optional progress on stderr. Require a staged conversion and
one approved installation. Reject mixed sources, unshipped paired inputs
and old stage approvals. Never prepare an expanded intermediate.

For later catalog changes on Spec 010, apply the [drain and review
rules](../../008-expand-program-discovery/quickstart.md#2-preview-migrate-and-restore).
Activation reassesses evidence under a new epoch. Same-policy compaction
preserves pending and parked state, requests, original ordinal watermarks,
reporting method and every retained generation. Exercise this maintenance
on the resulting save without requiring a new operator command.

## Attempt samples

Apply the [retention policy](retention.md) to new training writes.
`run --attempt-sample-hours H` controls examples independently of
template reporting, progress logging or a profile. A missing sample
is never a missing receipt. Exclude optional examples from required
files, model roots, migration and recovery. Include their physical cost
in diagnostics and whole-run accounting.

## Reporting transition

This option affects [variety reporting](../data-model.md#variety) alone.
Keep the existing exact path and old readers. Only a qualified release
may initialize a new run in estimated mode. Never change an existing
period implicitly at restart, upgrade or compaction.

1. Validate the old checkpoint, generation, active period, exact count
   and commitment over eligible keys. Exclude future rows and other
   periods. Fail on substitution even at equal counts. Bind the method,
   verified cut and state to the staged approval. A capacity estimate
   neither creates a new reporting period nor authorizes activation.
2. Seed the approved period once using the [native contract](native.md#variety-accounting).
   Keep the exact baseline, its commitment and the original keys with
   period and generation in sealed history. Do not duplicate those keys
   in the live estimator. Do not add the baseline to the estimate.
   Preserve prior reports and every exact-mode checkpoint that needs its
   own membership. Repeated conversion of estimated input preserves its
   verified state without attempting to manufacture old keys.
3. Preview names the source and target methods, period, original count,
   validation limits, the loss of individual membership lookup for
   subsequent estimated draws and the rollback path. Activate only the
   reviewed bytes. Bind a separate reporting-state digest to reconciliation,
   recovery and exports. The current optimizer continuation digest alone
   omits the random proposal observer.
4. Exact mode keeps `distinct_canonical_submissions`. Estimated mode
   publishes a distinct `estimated_canonical_submissions` field with the
   [report metadata](../data-model.md#variety), including in the first
   migrated summary. Consumers cannot interpret a missing exact field as
   zero. Reject unknown versions, damaged states and mismatched summaries.
   Roll back to the unchanged predecessor with its matching build. This
   cannot merge later learning or recover later exact template membership.

## Check whether activation can proceed

Before expensive reconstruction, use a pure read of the authenticated
format-6 publication. Check the producing version, receipt, checkpoint
and original assets. Defer prompt compatibility and checks requiring
target state to their authoritative phase. For a later Spec 010 catalog
activation, report definite blockers such as
outstanding requests, queued or sent review, unretired work, visible
deliveries and outstanding visible order. Keep the existing reason names.
Keep these drain requirements specific to the source and operation.

`--estimate` reports this information without creating a stage or calling
the mutating pending-work transfer. A blocked estimate advises how to
drain or cancel through existing controls. A new activation preview with
a definite blocker should return an actionable blocked report before
rebuilding, with no approval digest. Recheck at the definitive transfer
and at apply, even after an earlier clear estimate. Preserve queues during
same-policy compaction.

## Capacity and progress

Publish both [format-6 storage comparisons](measurement.md#format-6-comparison)
and the [time forecast](measurement.md#direct-migration-time). Base
capacity on the full physical inventory including any new evidence.

- Account for actual mounted devices, grouping paths that share one.
  Include OLD, retained rollback copy, catalogs, stage, NEW, prompts, history,
  learner, inbox, work, journals, temporary sorts, index build, save,
  installation copy and independent restore scratch including `TMPDIR`.
  Account for bytes already present only once. Observe the coexistence of
  files by phase, including the rename and checkpoint retirement intervals.
- Before full preparation sample deterministic windows at the beginning,
  interior and end, stratified by generation, layout length, status, unique
  payload fraction, and high fan-out where available. Use cheap source counts,
  size distributions and representative dry writes with actual indexes.
  Avoid whole-table random sorts and expensive offsets. Report sampling cost,
  unseen strata, outliers and lower, central and conservative upper scenarios.
  Include a low-sharing case and measured page, journal and index overhead.
- For each volume compute the largest simultaneous **additional** allocation
  over the remaining phases. Compare with current available bytes minus a
  recorded operator reserve. Proposed default reserve is the larger of 10%
  of initial available space and twice the largest bounded outstanding write.
  Preserve any larger operator setting. Do not silently classify unbounded
  sort, copy or restore overhead as zero. Report unknown when unsupported.
- Return `fit` only when every upper estimate fits. Return `insufficient`
  when even a lower bound exceeds capacity and `unknown` for ambiguity.
  Stop the long path on insufficient space. Refine unknown estimates with
  larger bounded samples before advising a full workstation run. Recheck
  before chunks, index construction, sealing, copy, backup and restore.
  On pressure or ENOSPC roll back the active unit, preserve verified
  progress and leave the original and last complete save intact.
- Add per-device estimates, actual high water, remaining margin, phase,
  event and byte counters, last committed ordinal, rows/s, bytes/event,
  CPU and timing breakdowns. Keep `work_bytes` compatible and document
  sidecars. Provide phase ETA only after rate stability. Reset on phase or
  mix changes. Separate measured work from extrapolation. Timings, free
  space samples and paths used only for scratch cannot alter logical roots.

### Space after installation

Return distinct assessments for the immediate conversion, next routine
save and continued training. Show the assumed duration, initially 24 hours.
For each device start at the installed state, include any retained stage,
and project growth from comparable completed training intervals. Use
observed bytes per active hour and per event at the expected rate. Include
step changes at each scheduled save, archive retirement, temporary work
and the worst observed burst without double-counting retained growth.
Subtract the reserve once. Report the first predicted crossing and the
category responsible. A nonpositive or uncertain growth estimate cannot
justify unlimited runtime. With no representative training evidence,
report that horizon as unknown and allow a separately qualified import.

Test three cases on a held-out trace. Include a successful conversion whose
next save would fail, a later cumulative overrun and an unmeasured horizon.
Never infer training growth from historical import bytes per event.

## Trust and restart

1. Authenticate the stopped producer, assets, old policy and catalog inputs.
   Verify previous receipt, model, source and configuration before any reuse.
   A path or timestamp is a hint. Preserve predecessor catalog checks, journal
   guards, safe path restrictions, destination lock and same-device stage rule.
2. Introduce a separate stage domain, proposed `migration/staged/v2`.
   Never accept an old digest for different bytes or interpretation.
   A sealed v1 stage stays with its matching build as a test control.
   An unfinished v1 work directory has no verified continuation point.
   Report that a fresh preview is necessary. Never modify either in place.
3. Replace the spanning private transaction with bounded atomic units.
   Commit event rows, object mappings, decisions, counters, append-mode flag,
   review state and cursor together. Drain outstanding earlier ordinals before
   advancing a cursor. Record canonical chunk digests and a chain over ordered
   boundaries. A commit includes its own ledger row. Checkpoint journals
   safely between chunks. Keep incomplete files outside any readable save.
4. On restart reauthenticate pins and committed ranges against the source
   and stored content. Verify roots, mappings, dependencies and counts.
   Use independently validated checkpoints or stream existing rows to
   reconstruct an old running digest. Never trust a serialized hash state,
   watermark or file length on its own. Reject altered data and roll back
   incomplete transactions. Repeat an interrupted index build independently.
   Stop after cancellation at a safe boundary and report how to resume.
5. Complete secondary indexes, foreign key and integrity checks, restore
   pending work, reconcile original counts, recompute support from evidence
   and check continuation. Validate an independent scratch restore before
   sealing. Bind the approval to the ordered logical roots, domain, pins,
   impact, blockers and the exact closed file inventory including cold data.
   Equivalent logical runs may have different physical file digests. Require
   approval of the actual files used. Do not rebuild decisions at apply.
6. Reject changed files, stage, input, inbox, policy, build, catalog, requests,
   destination or approval. Recheck while copying. Independently validate the
   closed private installation, sync files and directories, then rename
   atomically. An installed destination must work with OLD and the stage
   unavailable, given its normal authenticated catalog. Exact retries compare
   the installed receipt and roots. Reject unrelated or advanced destinations.
   Leave the previous run and original binary available for rollback.

### External segment publication

For the Parquet comparison, bound private segments by rows and bytes.
Validate and hash each closed file, sync it, rename it into the private
inventory and sync its directory before committing any reference. The
same SQLite transaction publishes the segment identity, schema, length,
hash, ordinal range, row-group locations, lookup keys and durable cursor.
A crash before commit may leave an orphan. Only committed inventory
entries authorize reads. Reclaim orphans after checking all readers,
stages and checkpoints. Never discover data by a directory scan.
After commit, missing, truncated or substituted files block resume or
restore of that copy. Exercise both crash windows and an independent
fallback. Include partial groups, orphans and both copies at peak.

## Seals and consumers

The [existing training seal](../../../crates/oeis-core/src/training_seal.rs)
reads whole physical rows for several tables. Preserve the original
reader for the format-6 source. Define a
versioned logical stream for new evidence with stable public IDs, ordinals,
canonical metadata and exact expanded content. Independently seal the object
inventory and reference relationships. Reject broken references, tampered
bytes, forged searchable projections or divergent rebuilds. Compare an
independent logical export to the old format before activation. Do not equate
physical hashes across formats.

Use one versioned resolver for ordinary listing, related results, evidence,
replay, membership, training, repair, review, activation, export and profile
clones. Carry every transitive dependency. A missing original stays explicitly
unavailable. Keep older historical reports and rollback assets accessible
under the producing version.

## Retention and portability

The operator approved two independently resumable recent checkpoints on
2026-12-26. Keep both complete work and learner pairs. A read-only copy
of just the selected pair for a profile serves a different purpose. A
portable historical archive carries the catalog, authenticated markers,
work images or all required ranges, evidence and policy history, replay
and step inputs, prompts, required originals and scoring weights. Verify
the moved tree away from the predecessor and any migration stage.
Older generations need exact evidence, replay, inspection and scoring.
Retire an older optimizer only after validating the compact model and
the two remaining usable recovery pairs. These requirements apply to
every layout independent of the optional SC-006 saving.

## Save and reclamation experiments

Keep the normal frozen backup and two standalone recent images as the
control. Compare a compact database alone with separate sealed historical
objects in two independently verified stores, one for each recent pair.
Keep indexed receipt lookup and explicit ordinals. Verify
[failed deliveries](retention.md#failed-deliveries) under their recorded
version. Existing failed receipts require exact compressed bytes and
their original codec. Samples are outside both recovery inventories.
Archive immutable qualification, rewrite and training detail with
its original dependencies. Keep active
support, queues and unanswered work available to the writer.

Write new segments privately, authenticate, sync and publish their
inventory with the paired marker. Reuse verified immutable segments
within a store. Never modify a segment referenced by an earlier save.
Include all segments in stage sealing, approval, apply, replica checks,
profile clones and portable export. Share only within a store unless
a separately verified redundant copy exists. Include both replicas in disk
accounting. A hard link or two filenames for one extent cannot establish
damage isolation. Keep the existing complete pair until its replacement and
fallback both validate.

If necessary, try streaming the native frozen image into independent ordered
range manifests. Verify the reconstructed image byte-for-byte against the
work digest. Count scanning, hashing, changed ranges, extra scratch copies
and fsync in the comparison. Never assemble a checkpoint from guessed page
changes, timestamps or a live WAL. Keep the current scheme active
while [awaiting operator direction](measurement.md#unresolved-thresholds)
on any persistent space or time shortfall.

Publish learner and work together under the existing freeze protocol. Pin
latest, fallback, all retained history, staged imports, active readers,
exports and in-progress saves. During cleanup take an exclusive inventory
snapshot, trace references, recheck pins before unlink, sync and make retries
idempotent. Defer cleanup on any ambiguity. Distinguish cache eviction from
deletion of evidence. Test every crash boundary, single-replica loss, broken
marker, full disk, stale references, missing OLD and cold recovery.

### Completed visibility and cache eviction

A missing recipient verdict proves neither completed coverage nor a
negative result. On the reference layout a completed visible delivery
can retire. The saved fitted proposal, binding, origin and pinned prompt
domain then allow the screen to be run again. Recompute when the cache
is absent. A pending slice or gap still owns work. A visible survivor
that later fails a hidden check retains its own qualification outcome.

A compact reader may reuse a completed screen only with explicit
evidence of complete coverage bound to the executable, guest, domain,
rules and limits, the exact survivors and applicable origin scores.
A new origin needs its own score. Recompute uncovered work on any
incompatible input. Never materialize a negative row per missed entry.
The [cold recovery control](../../../tests/test_evaluation_recovery.py)
checks the reference replay and score behavior. T049–T050 own the
future compact record and its reader.

Apply [retirement rules](../data-model.md#retention) to both layouts.
Retire completed pages and gaps only in step with durable settlement or
transfer of each remaining obligation. Existing work deletion triggers
already handle pages and gaps. Test their ownership boundaries before
extending cleanup. Evict verified disposable cache entries under a budget,
recompute on misses and charge pinned overage. Record freed pages separately
from actual filesystem space returned. Never delete evidence, old saves,
unsettled work, active request history or the operator's source by age.

## Periodic publication

After the first complete checkpoint the operator permits one periodic
checkpoint to overlap training. The freeze still authorizes exactly one
private record with fixed content. A released ticket cannot issue or
modify it. For changed compact evidence the authorization binds the exact
ordered physical input digests, membership, learning, generation and
image identities. This form is invalid as a public marker. The owner
may resolve only that evidence field and its metadata checksum, only
from the independently verified image with identical input digests.
Recheck the synced authorization, resolved marker, writer and dependencies
before the single public rename. The worker may read an immutable copy and prepare historical
replacements under a pin. It cannot change the published generation.
Full integrity, foreign keys, imported prefix, transition, roots, step,
learner, fallback and final dependency checks remain mandatory.
A later save must settle its predecessor first. Measure the next hour
from the end of foreground capture. A clean stop joins pending work and
saves subsequent progress before reporting success.

At the next coordinator boundary after a verification error, stop with a
visible failure. Never publish the failed image or an exit save over it.
A crash leaves only published markers eligible for restore. Keep both
prior recovery points through replacement and retain unverified or pinned
historical originals. Failure to compress an older image can defer
reclamation independently of checkpoint validity. Count this debt and
the time spent waiting, including at shutdown.

### Private audit reuse

A diagnostic may reuse the result of reconstructing every historical
occurrence only for the reviewed installation. Check its original image,
revision, device and first marker before copying. Reproduce its entire
starting snapshot and the reviewed reader source hashes. Require a
Parquet inventory with a committed immutable prefix. Authenticate each
shard of the restored slot, check the installed bounds and recompute the
sealed SQLite projections, events, profiles, block metadata and bounded
dictionary rows on both the starting and restarted copies. Recheck file
stamps after each scan. The same manifest and event count must persist
through all generations. A different or missing binding requires separate
review or an explicit fresh audit.

All normal publication checks still run on each new frozen image. Check
the captured learner against its committed marker even when live training
has advanced. Reopen the last clean exit generation in a new process,
verify that exact recovery point before another update, and distinguish
that update from persisted learning. A partial series or failed verifier
cannot provide passing evidence. A short trial grants no new authority
to switch the installation, prune the rollback archive or change reader
semantics.

### Changed evidence and cost attribution

A writer may remember successful selector checks for an offer. The
receipt covers the length-delimited compact projection, proposal ID
and complete reconstructed text. Always check dictionary contents,
substitution bounds, UTF-8 and typed SQL inputs. Cache hits must still
contribute the same bytes to the ID-ordered evidence seal. Never persist
a cache entry, share it with another writer, trust a count or skip
independent membership, reference, imported-prefix or integrity checks.
The frozen reader independently authenticates the inputs before using
any complete ordered digest from the writer.

In `checkpoint-production/v1`, require the reviewed audit, three
periodic captures and a separate shutdown. Require measured automatic
worker counts and ordinary batch settings in every nonempty activity
interval. Report unsettled sizing and little or no concurrent learning
as observations. For each periodic publication, reconcile the wait,
dependency check, learner probe, score export, commit and retirement
with the measured settlement. Distinguish a second synchronous exit
receipt. Include its cost, generation and verified image in the exit
totals without inventing an extra optimizer step.

Historical range counts refer to the image being retired, usually two
generations behind the writer. Range payload bytes exclude the separate
fixed-width index. Report the sampled sizes for alternative frame widths
independently of bytes actually written. Read the two retained images
after the timed exit. Leave the installed files, archive format and
source unchanged. Complete the existing fresh-process checks before
reporting success. Timing and sample outcomes have no release authority.
