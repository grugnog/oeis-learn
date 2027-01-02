# Stopped-state qualification recovery

## Guarantee and boundary

`consolidate --inspect` acquires a non-writing publisher lock and pins the
recovery directory. It checks the portable closure, catalog revision and
inventory, guest digest, rules and policy. The two points must both
verify. Incompatible graphs, missing mandatory files, redirected paths,
live publication and unresolved sidecars are errors. A mutable working
tail is fingerprinted separately and cannot replace either sealed pair.
The digest covers the inputs, not the free space forecast.

`--destination PATH --expect DIGEST` copies verified files to a disjoint
private staging tree. It validates partial bytes before continuing and
rechecks completed files. Only a complete transition can be published
by directory rename. The original work markers, learner and historical
evidence remain immutable. A complete file can be reused. An interrupted
reconciliation restarts from the verified copy of that generation. Its
partial output never becomes an owner map.

The transition reconstructs and verifies each work image independently
and seals a route for each input obligation. It retains the old work
image in the destination for historical use. Restoring that predecessor
requires reproducing the sealed transition for that exact learner/work
pair. A subsequent normal checkpoint captures the current representation.
This incurs another reconstruction on each first open. There is no
permanent second copy of a new full work database for each old generation.

## What can merge

Use the native publication boundary for the durable join, including
count changes, revocation dependencies, work pins and the continuation
witnesses. The conversion iterates original jobs in stable pages.
Compare actual execution identity, responsible evaluation, source
positions and usable coverage before retiring a redundant job. Retain
different nonempty positions or obligations if equivalence is uncertain.
An interrupted lease is recovered once. Suspended jobs remain suspended.
Existing comparison, fallback, manual review, visible delivery and
repair responsibilities survive independently. A direct receipt cannot
discharge a comparison. Active and parked bytes are separate.

## CPU exercise

`tests/qualification_upgrade.py` creates two distinct two-generation
fixtures using the **producer** from main at `4bc422bd` and its guest.
Run `produce` and `rollback` with that interpreter and `verify` with
the candidate. Use the same disposable directory for all three commands.
No mutable workstation state, binary snapshots or old source trees are
tracked in Git. The two controls put actual old checks under load and
exercise a real trained model independently.

| Sealed work | Original owners | Kept independently | Attached | Attached recipients | Delivered cursors |
| --- | ---: | ---: | ---: | ---: | --- |
| Older G1 | 2 | 1 | 1 | 8 | 1, 2 |
| Newer G2 | 3 | 2 | 1 | 8 | 1, 2, 4 |

In both cases the surviving owner was responsible for all eight
members. The distinct new G2 occurrence survived. No work remained
after drain. `qualification_replay.verify_routes` independently reads
the original immutable SQL claimed by each commit and checks key sets,
epochs of inactive leases, execution, waiting order, grants, recipient
counts, delivery totals and flattened owner links. Reconstructing after
loss of the newest learner selected G1. The trained fixture started both
points at version 1. It finished further work, made a periodic and a
clean checkpoint and reopened in drain mode. Its original interpreter
could still reopen a separate untreated copy. Both generations returned
byte-identical replay and score output. These checks use private copies.

Additional fixtures keep failure injection independent of long drains.
The installed archive test exercises imported history and review, the
private preparation test interrupts a file copy, resumes after disk
failure and rejects a changed destination. Recovery tests also remove
scratch, corrupt continuation data, revoke supplier evidence, retry a
suspended gap, interrupt actual worker and solver assignments, and
compare ordered draws and pending batches. The serial 8,193-parked
fixture uses inherited comparison duties, more than twice its active
byte budget and an in-flight job across one checkpoint. It checkpoints
again partway through repair. Ordinary pressure and repeated-screen
consolidation have separate controls. A single fixture mixing all these
failure modes could hide which obligation was lost.

## Size and limitations

In a separate synthetic SQLite scaling exercise, 2,000 pending checks
with 500 recipients each and 20 distinct execution identities produced
1,000,000 recipient rows. At 4,096 bytes per page the in-memory database
grew from 97 to 124,214 pages (485.2 MiB) before folding. The controlled
overlap retained 20 jobs and 10,000 recipients. Of the same 124,214
pages, 122,577 were then free for reuse. A smaller logical ledger does
not immediately shrink SQLite files. The exercise checks index and
schedule growth. It excludes the corpus, learner, actual installed
evidence, filesystem allocation, worker memory and any forecast of
the real fraction of compatible jobs.

The upload contains no sealed production pair or full backlog.
The [private study](device.md) must still verify both. No user archive
has been installed or authorized for conversion here.

## Final schema rehearsal

Repeated production, conversion, restart from both points, delayed
suffix failure, historical reads and rollback after the prefix and
policy changes. The producer remained at `4bc422bd`. The two owner
maps and both delivery orders had the dispositions above. On fresh
evidence, changing a source preserves a compatible earlier verified
end even if a newly appended position fails. A new input has to earn
its own fuel. A grant for the old end cannot authorize it.

Sampling `du -s -B1` every two seconds during verification gave a
10,448,896-byte starting allocation and a 33,636,352-byte observed peak
across 25 samples on the final release build. The earlier rehearsal
had a 37,916,672-byte peak across 84 samples. This includes both old fixtures, the catalog, durable
destinations and transient test copies. It excludes compiler and Python
caches and any peaks between samples. The ledger-only fixture reported
832,345 portable bytes and 2,085,721 estimated bytes for its own
preparation. The trained case reported 8,218,500 portable and 9,914,244
estimated bytes. Do not use either estimate as a bound on a training save.
The [private comparison](device.md) inventories the real generations
before measuring. No real state was converted here.
