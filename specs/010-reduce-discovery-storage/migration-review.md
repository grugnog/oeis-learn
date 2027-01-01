# Review the inactive format-6 stage

Leave the migration checkout, image, inputs, logs and private workspace in place.
Wait for [guarded preparation](quickstart.md#guarded-preparation) to exit.
Use the original printed `WORK` directory. Run the collector on that Linux host
from a separate checkout or download just
[`collect_migration.py`](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/scripts/collect_migration.py) to another directory.
It uses only the Python standard library. No build, engine import, container
launch, pull or checkout change is needed.

```bash
python3 -I -S /path/to/collect_migration.py "$WORK" "${WORK%/}-review.zip"
```

To keep using the migration checkout without writing the helper there, fetch
the separate branch and stream just that file. Use this **after the command
has exited**. Set `WORK` to the original private directory printed by the
launcher. Inspect the fetched commit if it differs from the reviewed branch.

```bash
git fetch origin 010-phase-24-local &&
  git show FETCH_HEAD:scripts/collect_migration.py |
    python3 -I -S - "$WORK" "${WORK%/}-review.zip"
```

Choose a fresh output outside the workspace, source and catalog. The command
takes the launcher's shared operator lock and refuses a busy workspace. Allow
one sequential read of the stage, including the large SQLite image and every
Parquet shard. The reader reports bytes checked about every 30 seconds during
the scan. By default the collector hashes these files without opening a
database. Neither mode opens the original run or catalog, loads the learner
or changes the stage. The only write is the new private ZIP.

Return **only this new ZIP** for review. It contains one `migration.json`
limited to 64 KiB before compression. Keep the original `review.zip`, pins,
logs, preview, membership rows, model and all other files private. The new
report excludes personal paths, raw identifiers, examples, executable inputs
and the installation key. Its `binding` and `stage_file_sha256` identify the
review and preview file. Neither can authorize installation.

## Reconcile verdicts with assignments

The preview counts eligible verdicts in `current.bindings`. The impact
report groups them by entry, program structure and constant assignment.
Distinct evaluations of the same assignment can therefore produce more
verdicts than support keys. The default collector stops if those counts
differ. To check the reason, rerun with a fresh output and `--verify-support`.

```bash
git fetch origin 010-phase-24-local &&
  git show FETCH_HEAD:scripts/collect_migration.py |
    python3 -I -S - --verify-support "$WORK" "${WORK%/}-review.zip"
```

This option needs Python with SQLite support and a sealed stage. After
checking the component hashes it opens only the staged `work.sqlite` in
immutable, read-only mode. The query groups current support in memory.
Allow extra time for the database scan and sort. The collector checks both
counts independently, verifies that repeated keys have distinct evaluations
and reconciles the credit totals. If it finds repeats it also checks the
uncompressed membership export digest and the count of newly eligible
suppliers. Inconsistent counts stop collection.

The ZIP adds only aggregate counts under `stage.support_check`. Compare
`extra_verdicts` with `repeated_assignments`. Each `differing_*` field
counts repeated assignments where the evaluations disagree on that field.
Several differences can occur together. `new_suppliers_on_repeats` counts
new supplier records for these same keys. An overlap alone cannot establish
why a supplier changed. No additional training credit or installation
approval follows from this check.

## Read the report

- Check `state`, `missing` and `failure` first. A sealed stage may coexist
  with scratch. Preserve both. A failure record can survive a successful
  retry. An interrupted or preflight-only workspace with valid pins can
  provide a partial report. Without a stage there is no remaining-space
  projection. An existing destination also suppresses that projection.
  Keep any partial destination intact.
- Match `identity` to the reviewed publication, rehearsal, generation,
  producer, build and checker settings. The collector checks the workspace
  device and inode, review ZIP ownership, sealed settings and inputs,
  versioned preview digest, reserve record, full stage inventory and
  recorded byte totals. These are consistency checks on local receipts.
  The original operator still has to reauthenticate the actual source,
  catalog and build. A changed or mixed record requires investigation.
- Compare the preflight queue with `stage.pending`, including conversions,
  jobs, transfers, unknown proposer versions and mandatory repairs. Review
  any carried or discarded draws and dropped parent state. Optional loop
  retirement covers only the recorded eligible probes. It cannot clear
  mandatory work.
- Check historical outcomes and reasons separately from current support.
  Compare training slots, donor entries, supported assignments, winners,
  supplier changes and held-out credit inputs. Unknown suppliers and an
  unavailable winner snapshot remain explicit. The membership digest
  identifies the private change export. The reader checks its compressed
  file against the stage. It does not replay the decisions. Review the
  learner version, matching weight commitment, continuation and root
  fingerprints. A fresh restore and resumed learning still need testing.
- `progress` summarizes a preparation log ending in the matching digest,
  event count and stage size. Inspections do not count as preparation.
  `observed_machine_seconds` includes preflight once. Guarded preparation
  already includes that time. On resume the total spent on previous attempts
  is unknown. Missing or truncated logs provide no completion time.
  Phase timings can contain overlapping worker activity. The component
  peaks are independent samples. Device deltas include unrelated writes.
  Neither is a measured simultaneous peak for this migration alone.
  The proportional preflight hours cover a different workload through first
  restore and have no upper bound.

## Disk arithmetic

All values are bytes. Match `devices` by device number and role. The original
`forecast` uses preflight free space after its own reserve. The lower case
covers the mandatory rollback copy. Central and upper cases retain the
original projections. A positive `allocated_minus_forecast` means the
sealed component exceeded that estimate. `stage.footprint` reports logical
lengths, filesystem blocks and per-file lengths rounded to allocation units.
The stage total includes the preview. The preparation log's stage count
excludes it. `source_pinned_bytes` is the preflight allocation of existing
source assets. The separate rollback copy includes prior scoring assets.

Use `remaining` for a fresh decision. Current free space already accounts
for the source, catalog, logs, stage and surviving scratch. Nothing is
credited for future deletion. The measured scenario uses the larger of
allocated and block-rounded stage components, retaining at least the
original checkpoint size for the learner. Stress takes the higher of
these values and the prior upper estimates and allows a two-image journal.
Both scenarios are conditional.

| Phase | Additional allocations or guard requirement |
| --- | --- |
| Source load and catalog projection | Learner spool, catalog inventory proxy, projection and sort scratch. |
| Restore stage and backup | The installer's stage-plus-rollback space check, then the working tree, private learner spool, publication budget and sort. |
| Rollback copy | One new rollback tree, live SQLite image with sidecars, prompts, service files, manifest and the first independent recovery. |
| Cold restore | Installed tree plus two work images, one sort and one restore workspace on their respective devices. |
| Next save | Add a second independent image, learner, immutable shards and marker. Include first-save growth and journal space. |
| Rotation | Keep both slots through publication. Add a replacement image and learner, journal and one retirement pack. Healthy immutable shards can be reused in the alternating slot. |
| Maintenance | Rotation plus another image, learner and temporary image. |

The fixed allowances follow
[`migration_capacity.compact_scenario`](../../src/oeis_learn/migration_capacity.py).
They include 98,304 bytes for working sidecars, 81,920 for service files,
8,192 per recovery marker and 393,216 for first-save growth. The retirement
pack uses the page archive bound. Apply the highest persisted reserve,
10% of fresh free space rounded up and twice the modeled largest indivisible
write as a maximum, once per device. Add simultaneous roles on each device.
Subtract each phase's additional bytes and the reserve from current free
space. A negative margin gives the extra free space required for that
phase. The largest deficit gives the scenario requirement. A read-only
volume needs no new bytes. Missing free-space readings on writing volumes
leave margins unknown.

A zero projected deficit grants no clearance. Check free inodes, checkpoint
growth, temporary journals, quotas, sparse files, shared extents, unrelated
writers and any deferred retirement. Continued training and later packs
require [measured intervals](forecasts.md). Keep the stopped source, matching
reader, catalogs and independent backup. Rollback cannot merge later learning.
The [separate installation decision](quickstart.md#later-operator-decisions)
and [acceptance checks](contracts/measurement.md#format-6-comparison) stay open.

## Local verification

[`test_migration_review.py`](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/tests/test_migration_review.py) runs a real
five-event guarded preparation and the standalone reader with site packages
disabled. It checks privacy, exclusive output, locking, interrupted and
resumed work, changed assets, mismatched inputs, inconsistent margins and
known shared and split device arithmetic. A second five-event preparation
varies the fuel budget by one for the same assignment. The collector
reconciled four eligible verdicts with three assignments and one new
supplier. All three winners and their credit were retained. Altered verdict,
assignment, credit and new supplier totals each stopped collection. A
640-event control returned 64 verdicts for 64 assignments and no repeats.

The read-only parser also processed both retained local CPU container
rehearsals from native revision `1500acf7`. Each had a separate preflight
and an already-installed disposable 640-event stage. Both stage inventories
contained a 1,187,840-byte working image and one 122,274-byte shard. The
logical stage occupied 4,889,365 bytes including its preview, with 4,919,296
bytes allocated. Both reported 10,144,502 logical rollback bytes. The
guarded logs recorded 19.701 and 25.003 seconds including their own
preflight. The parser identified the existing destinations. These guest
fixtures lacked the host launcher's lock. The separate five-event test
exercised that boundary. A fresh Docker preparation using the Phase 24 wheel and four checkers also
exercised the complete standalone collector before installation. The local
adapter supplied the host lock and used the launcher's log naming convention.
The inactive stage had ten files, five groups in one shard, the same logical
bytes and 4,915,200 allocated bytes. The 3,203-byte review ZIP reconciled
all 640 events and 64 training slots. It preserved the unknown supplier
and unavailable winner information. A second local control with the producer
winner snapshot and one waiting loop probe first refused unapproved retirement.
The authorized disposable preparation recorded that probe as retired,
retained all three winners and preserved four support keys. These results
cannot qualify workstation performance or deployment.
