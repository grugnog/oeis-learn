# Operator, migration and recovery contract

This describes the proposed interface. Only the [current commands](../../../README.md#format-boundary)
are available on the reference build.

## Operations

| Operation | Effect |
| --- | --- |
| `migrate --estimate` | New read-only capacity assessment. Use the same paths and settings as preview. Bound scratch use and remove private samples. Produce no stage or approval. |
| `migrate --preview --stage PATH` | Prepare a fresh private stage. Check capacity first. A complete preview returns the digest, impacts, blockers and storage report. |
| `migrate --preview --stage PATH --resume` | New explicit continuation of a compatible incomplete stage. Validate pins, committed chunks and free space before proceeding. |
| `migrate --apply DIGEST --stage PATH` | Recheck approval and inputs, install only sealed bytes, verify in a fresh process and atomically activate. An exact retry does no duplicate work. |
| `migrate --repack` with one of the above modes | Proposed stopped current-save storage conversion with no policy, catalog, epoch, generation or learning change. Use a fresh destination. Reject legacy input and conflicting activation options. |

Keep existing unstaged behavior for compatibility. It requires a second
preparation at apply. Direct workstation guidance to staged use. Retain
`--workers`, `--previous-catalog`, archive-transfer settings, JSON stdout
and optional progress on stderr. Continue using the [existing drain and
review rules](../../008-expand-program-discovery/quickstart.md#2-preview-migrate-and-restore)
for epoch activation. Repacking must preserve pending and parked state,
requests, original ordinal watermarks and every retained generation.
Activation reassesses old evidence under a new epoch. Neither operation
changes the original save. Mixing source formats is an error.

## Check whether activation can proceed

Before expensive reconstruction, use a pure read of the authenticated
source. For a current run report definite activation blockers such as
outstanding requests, queued or sent review, unretired work, visible
deliveries and outstanding visible order. Keep the existing reason names.
A format-6 source has different checks. Defer prompt compatibility and
other checks requiring the target to their authoritative phase.

`--estimate` reports this information without creating a stage or calling
the mutating pending-work transfer. A blocked estimate advises how to
drain or cancel through existing controls. A new activation preview with
a definite blocker should return an actionable blocked report before
rebuilding, with no approval digest. Retain the existing preview behavior
on the legacy path. Recheck at the definitive transfer and at apply, even
after an earlier clear estimate. `--repack` preserves these queues and
does not use activation-only drain conditions.

## Capacity and progress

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
   A sealed v1 stage stays with its matching original build and options.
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

## Seals and consumers

The [existing training seal](../../../crates/oeis-core/src/training_seal.rs)
reads whole physical rows for several tables. Preserve old readers. Define a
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

## Save and reclamation experiments

First keep the normal frozen backup and two standalone recent images.
A smaller working database benefits this path immediately. If cold history
still dominates, compare two independently verified stores for immutable
objects, one for each of the latest pairs. Share only within a store unless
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
