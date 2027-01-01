# Direct format-6 evidence experiments

> **After the exchange.** The current tree supports SQLite working state
> with sharded Parquet history. See [current commands](quickstart.md#current-command-map)
> and [results and outstanding evidence](results.md#post-exchange-cleanup).
> Historical commands and comparisons below belong to their recorded builds.

> **Workstation decision.** The [checker study](convergence-migration.md#workstation-evidence-and-operator-choice)
> completed. Use [guarded preparation](quickstart.md#guarded-preparation) on
> the same stopped format-6 save. Select four checkers explicitly for this
> workstation, SQLite with immutable Parquet history, 128 rows per group and
> eight groups per shard. Preserve the source. Review the inactive stage
> before any installation. T022, T127 and deployment remain separate.

## Current preparation architecture

Python owns the stopped-input lifecycle, ordered batch dispatch, canonical
records, PyArrow I/O and reconciliation. Rust authenticates source tables
and admission order, pages the archive, runs native checks and commits
and verifies typed publication ranges. The independent pass also decodes
evidence in Python. A second checker is a separate process. It can overlap
proof work, but introduces serialization, another catalog mapping and
ordered waits. Both the staged CLI and guarded launcher use one checker by
default. A fresh launcher records `OEIS_CHECKERS` in the preflight pins. The older
two-worker threshold at 4,096 applies to the expanded control alone.
In eight isolated two-shard previews at `7a317d01`, median wall time was
27.25 s with one checker and 27.35 s with two. Two checkers used 43%
more CPU time. All shard digests agreed. Those two positions alone could not select
a larger pool. The later workstation calibration supports an explicit
four-checker run. Full-catalog skew remains open.
See the [updated comparison](convergence.md#isolated-two-shard-check) and
[remaining release decisions](convergence.md#release-boundary-and-cleanup).

### Importer and layout decisions

At the direct-release boundary the Python importer at `14ddde5e` is
the pinned reference. A retained Python family can qualify at parity.
Changing the SQLite layout, Parquet geometry, proof version or worker
count does not establish an engine replacement. A replacement must win
both orders and the upper 95% bound against the pinned reference and
the Python importer on the **same layout**. Recompute the decision
from both builds and their engine families. See the [measurement
contract](contracts/measurement.md) for the independent storage,
time and combined release tests.

## Scope and decision

Keep the format-6 archive and its producing reader. The initial trials
measure the immutable input to ordered publication. The [installed
comparison](#installed-publication) includes the live publication and
independent checkpoints on small synthetic copies. Neither study
establishes SC-002 or SC-005. No evidence allowance was taken.

The dedicated driver is isolated from training and the normal migration
command. It reads the stopped source under the producer lock. The Python
preflight checks the original checkpoint, memberships, admission order,
training seal when recorded, catalog and reporting state. The paged Rust
reader takes ownership of the archive and history after the preflight
connections close. It verifies the order independently and resolves
distinct object IDs inside a bounded page. The existing validator and
checker still reconstruct and assess events in Python. A native reader
alone does not establish native publication or its cost.

The [final reader comparison](#final-reader-comparison) covers the
operator-approved CPU diagnostics. [Reproduce both arms](#sharded-pilot)
or see the [decision record](results.md) for the remaining conditions.

## Source

The closed 401,000-occurrence **synthetic source** contains 64 representatives,
64 results, 64 programs, 448 object rows, one rule, one guest and 64
referenced rewrite records. Another 4,820 occurrences deliberately have
unavailable history. No unrelated rows were counted. Allocations were
223,477,760 bytes for the archive and 151,552 for lineage, totaling
223,629,312 bytes. This is 557.68 bytes per event before fixed-cost
subtraction. Model and learner files are separate operational costs.
Only the source was exercised at this scale. T088 must precede candidate
scale-up.

The workstation sample has 2,048 contiguous runs, 177 layouts, 1,069
entries and 45 generations. It constrains the shape of the codec tests.
It supplies neither the joint frequencies nor a closed production cut.
A match on positions never establishes equality of prompts, programs or
outcomes. The signed-run encoding falls back to the original bytes unless
expansion is exact. The tests include negative starts, values beyond 64
bits, noncanonical spellings, gaps, duplicate and unordered strings.

## Local allocation experiments

The following two tables describe `7ed06b06`, with one file per group.
See the [sharded pilot](#sharded-pilot) for the revised writer.

These are differences between two populated cuts on a 4,096-byte block
filesystem. Measure allocated file blocks, including manifests, ordered
blocks, dictionary, indexes and Parquet files. Divide the difference by
the added source occurrences. No run changes the original. Each writer
starts from format 6 and checks its ordered reconstruction. The inline
and shared controls keep the same lookup columns. Inline stores the
variable JSON detail in uncompressed blocks. Shared also factors payloads
and packs positions. The compressed arms share that representation and
apply zlib level 1 if helpful to large objects, with zlib level 1 for
SQLite blocks and Zstandard for Parquet detail.

| Source case | Events | Format 6 | Inline | Shared | SQLite | SQLite + Parquet |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Repeated 5,000-term checks, 64 signed layouts | 64 → 576 | 544 | 40,400 | 936 | 472 | 472 |
| Distinct assignments, 40-term checks | 5 → 261 | 4,416 | 5,312 | 5,232 | 3,040 | 3,040 |
| Distinct assignments, 5,000-term checks | 5 → 261 | 39,712 | 39,088 | 5,232 | 3,040 | 3,040 |

All sizes are bytes per additional event. The initial short-check
prototype grew by 10,912 bytes per extra event in SQLite. Its rewrite
histories embedded complete original, proposed and selected programs.
The revised encoding reconstructs an equal program by reference, checks
the exact occurrence envelope, stores the guest once and compresses
distinct variable detail. Absent fields, nulls and different programs
round-trip independently. On the 576-row repeated cut the revised
SQLite and hybrid stores occupied 602,112 and 606,208 bytes in total.
The two compressed stores have identical incremental allocations at
this resolution. There is no basis here for preferring a split store.

The separate expanded importer control grew by 49,760 bytes per repeated
event, including 40,976 in historical audits. Keeping all five existing
relations for audits, proposals, origin summaries, selection histories
and re-attestation links still grew by 1,448 bytes per event when the
variable JSON bodies and tags were replaced by empty strings in an
isolated SQLite reconstruction. This is the cost of preserving those
specific keys and indexes on these cuts. It is neither an unavoidable
lower bound for a new implementation nor a valid source denominator.
Avoid materializing the old relations alongside a compact store.

## Block-size sensitivity

The same 64 and 576 repeated events produced the following results.
Each hybrid commit writes one immutable file with one row group.
Point lookup bytes are averages weighted by each block's occurrence
count at 576 events. The decoded column measures the canonical detail
block before object expansion. The stored column excludes separate
index and dictionary fetches. These quantities do not predict cache
hits, device I/O or latency.

| Rows per block | SQLite growth | Hybrid growth | Detail bytes decoded per point | SQLite stored bytes per point | Hybrid stored bytes per point |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 880 | 8,744 | 565 | 380 | 4,342 |
| 16 | 600 | 864 | 9,028 | 2,366 | 5,807 |
| 128 | 472 | 472 | 68,207 | 16,173 | 12,414 |

Only the 128-row cases came in under the 544-byte source slope. The
remaining 72 bytes per event are a warning about additional active
indexes. The point reader resolves only requested object IDs and charges
duplicate requests to the decoded byte budget. It still reads the whole
compressed block. A low allocation alone cannot justify adoption.

## Reproduction

Use a rebuilt wheel and a fresh private parent directory on a local
filesystem. The optional `test-storage` extra supplies PyArrow and the
matching DuckDB and SQLite scanner wheels. The analytical process disables
automatic extension installation. The default training dependencies do
not include those libraries.

```bash
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
python -m scripts.profile_storage "$old" --format6-inventory
python -m scripts.profile_storage "$copy" --evidence-stage "$old" "$catalog" sqlite --evidence-rows 128
python -m scripts.profile_storage "$copy" --evidence-queries "$digest"
python -m scripts.profile_storage "$inputs" --migration-forecast
```

Use `fixtures.format6.stopped` with `fixture_catalog` and separate
temporary roots. Set `shared=64` or `shared=576` for repeated attempts,
or `length=40` and `length=5000` with `additional=0` and `additional=256`
for the two distinct-assignment cases. The full source inventory uses
`shared=401000`. Keep the source and catalog the same for both writers.
Use a fresh path for each `sqlite` and `parquet` run. Repeat those
two compressed arms at 16 and 1 rows. The earlier `inline` and `shared`
controls were private experiments. To reproduce those tables, use the
[original driver](https://github.com/grugnog/oeis-learn/blob/7ed06b062831dae5b4682c40f63eda80b7030f21/scripts/profile_storage.py)
and matching wheel at `7ed06b06` with separate paths for all four arms.
Supply the digest from the matching completed command to the optional
aggregate check. For an interrupted private stage, repeat preparation with
`--resume-evidence` and its original settings. Never pass a comparison
directory to the migration installer.

The planning input contains `observations` and `volumes`. The first
contains `phases` keyed by `migration_capacity.IMPORT_PHASES`, optional
machine seconds already `spent`, `resumed` and `excluded_operator_wait`.
Use a completed marker, a list of fixed `seconds` observations, or a
`total`, `completed` count and lists of `early` and `late` rates per
second. Each device has `free`, `reserve`, `conversion` and `next_save`
bytes. Pass this same file to `--evidence-forecast` to see advisory
progress fields. Missing rates leave the total unknown. Review a
multi-day projection before launching a full migration. The elapsed
estimate never ends a run.

## Sharded pilot

On 2026-12-27 the operator authorized isolated CPU timings against the
SQLite control. This diagnostic uses generated format-6 fixtures and
the existing checker. It cannot select an installed layout or authorize
a release. The Phase 11 work uses a new disposable evidence domain.
Finish old private experiments with their original build. No producer
or training checkpoint format changes.

```bash
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
python -m scripts.profile_storage "$fresh_directory" --evidence-pilot \
    --repeat 6 --evidence-rows 128 --shard-groups 2
python -m scripts.compare_storage "$fresh_directory" --evidence-pilot
```

Use a release wheel with the storage test extra. Keep other tests and
benchmarks idle. This command only builds synthetic inputs in its own
private workspace. Retain `design.json` and `raw.jsonl` locally. The
design fixes the source receipts, oracle outputs, host, versions, seed
and boundaries. Each request clock records wall and process CPU in
nanoseconds. Preserve every observation including startup and outliers.

Freeze six exploratory pairs per case alternating SQLite first and
Parquet first, one process tree at a time. Both use up to 128 rows
and 8 MiB expanded per group, two groups per durable transaction. The
standalone stage defaults to eight groups. The pilot deliberately uses
two so small cuts span multiple files. Vary the group count independently
of the read bound. Check each writer against the ordered reference before
timing. Repeat the direct import, including source checks, preparation,
reconciliation and sync. Keep exact prepared records, duplicate requests,
lookup answers, order, coverage, dispositions and committed joins equal.

- Generate 261, 271, 281, 291 and 301 distinct-assignment events with
  40-term checks. Verify every cut extends the exact preceding prefix.
  Time the last import, then five growing saves. The repeated case times
  576 events with 64 signed runs of 5,000 terms and five unchanged saves.
- Per arm and pair, reopen and authenticate the inventory for each of
  100 random points. Repeat the same requests on one primed reader,
  then read eight 64-item pages with replacement. Measure 100 indexed
  aggregate scans and one full ordered decode and digest. DuckDB checks
  parity separately. File caches are unmanaged.
- Rotate two separate slots. Count copied and reused payloads, commit
  bytes and filesystem allocations. Force first use of a new reader
  in a fresh process after the fifth save. Include verification, lookup
  and lazy format imports in the restore interval. Interpreter launch
  and a subsequent full comparison of the restored stream are separate.
  Capture file sizes at publication boundaries in the untimed pass.
  These observations do not bound transient or whole-device peak space.

### Shard layout and recovery

The SQLite owner retains immutable guest, program, prompt, position,
qualification and proof objects plus active lookup keys. In the hybrid
writer a row group adds typed identifiers, disposition, coverage counters,
attempt and model fields. Origin, selection, publication and proposal
bodies have separate binary columns compressed together down each column.
A residual field preserves unknown, null and out-of-range values. A
reference to an existing prompt, origin, coverage record or source ID is
permitted only on equality of the encoded value. Changing an offer or a
qualification independently therefore changes the stored evidence.

Each shard has a closed footer, fsync, rename and directory sync before
SQLite publishes its group locations, lengths, file digest, projections
and ordered chain in one transaction. Reopening a sealed copy verifies
its entire inventory. An open reader keeps one footer and reads only
requested row groups. Resume verifies committed groups against the
producer before extending them. Private snapshot readers pin their
inventory with a shared directory lock. The writer rotates two physical
slots, verifies hashes before reusing immutable files within a slot and
publishes the new receipt before removing obsolete files. The latest
usable copy survives damage to the other slot. The old source and its
preparation directory can both go offline.

### Size of the immutable evidence

The first sharded implementation still duplicated facts across groups.
On 576 repeated events it occupied 581,632 allocated bytes and grew by
632 bytes per extra event. Factoring identical fields reduced that to
507,904 and 520. The 261-event short-check hybrid fell from 372,736 to
360,448 bytes. Both versions preserved the ordered export. The table
uses 128 rows and two groups per commit. Each cell lists file length
followed by allocated bytes. It includes the SQLite file, all sealed
shards and inventory, before recovery copies. These development
measurements are independent of the timed pairs.

| Input | Events | SQLite | SQLite + Parquet |
| --- | ---: | ---: | ---: |
| Repeated, 5,000 terms | 64 | 356,736 / 360,448 | 237,397 / 241,664 |
| Repeated, 5,000 terms | 576 | 598,402 / 602,112 | 502,531 / 507,904 |
| Distinct, 40 terms | 5 | 106,890 / 110,592 | 105,954 / 110,592 |
| Distinct, 40 terms | 261 | 885,134 / 888,832 | 354,348 / 360,448 |
| Distinct, 5,000 terms | 5 | 106,890 / 110,592 | 105,955 / 110,592 |
| Distinct, 5,000 terms | 261 | 885,134 / 888,832 | 354,437 / 360,448 |

On the repeated cut, SQLite grew by 472 allocated bytes per event and
the hybrid by 520. The original source grew by 544. The hybrid's smaller
initial dictionary saves space on this cut but the repeated contents of
each new group cost more. Only 24 bytes per event remain before reaching
the observed source slope, even before the outstanding active state.
On both distinct cuts, SQLite grew by 3,040 bytes and the hybrid by 976.
The two distinct hybrids differ by 89 bytes at 261 records, within the
same filesystem allocation. On the 40-term case, 278,528 bytes are in
the SQLite index and dictionary, 75,204 in two Parquet files and 616 in
the manifest. All components count. No slope estimates production size.

### First timing and follow-up

The release build at `58128025` completed all 24 arm observations on
the four-core Linux CPU limit with PyArrow 27.0.0. Both layouts agreed
with the original checker and each other. Every DuckDB inventory join
matched, including the pending case and 64 multi-origin groups. The
measurements below are medians in milliseconds. Each cell gives SQLite
first, then sharded Parquet. The last column counts samples per layout
and case. No outlier was discarded.

| Operation | Growing to 301 | Repeated 576 | Samples |
| --- | ---: | ---: | ---: |
| Direct import | 4,690 / 4,552 | 11,289 / 12,191 | 6 |
| Reopen and one point | 4.88 / 6.03 | 5.75 / 7.58 | 600 |
| Warm point | 2.99 / 4.74 | 4.40 / 6.43 | 600 |
| Warm 64-item page | 58.89 / 64.96 | 149.93 / 180.99 | 48 |
| Indexed aggregate | 0.165 / 0.167 | 0.279 / 0.272 | 600 |
| Ordered reconstruction and digest | 316.70 / 277.97 | 1,861.79 / 1,679.82 | 6 |
| One evidence save | 14.84 / 14.23 | 11.57 / 10.84 | 30 |
| Fresh restore with first point | 9.28 / 241.28 | 9.44 / 265.23 | 6 |

Warm points were slower in all 12 pairs. Their p95 values were
5.75 / 9.81 ms and 7.23 / 10.78 ms. Individual reopens reached
301 / 424 ms on the growing case. Neither arm consistently
won import or replay. Hybrid-to-control import ratios spanned
0.79–1.13 and 0.86–1.37. Replay favored each arm in three of six
pairs on each case. Treat differences near parity as unresolved.
The Linux process high-water RSS counter repeated the driver peak
across every child. These observations cannot distinguish arm memory.

The growing hybrid occupied 397,312 bytes against 1,011,712 on SQLite.
Over all five saves, it copied 1,640,775 payload bytes against 4,710,400
and reused 204,249 bytes within destination slots. The first two saves
established physically separate files. Each later save reused the
unchanged 68,083-byte first shard. Most of the saving came from the
smaller representation itself. Retained replica allocations including
receipts were 782,336 / 1,986,560 bytes (hybrid / SQLite). The unchanged
case copied 1,003,634 / 1,196,032 bytes across five saves and retained
1,019,904 / 1,208,320. Both layouts could reuse all payloads after the
first two saves. These byte savings did not translate into proportional
elapsed savings on this filesystem.

### Point lookup investigation

On a separate 261-event, 40-term fixture, the median first lookup
after opening the hybrid replica took 151 ms. Pre-importing Parquet
took 41 ms and still left 96 ms at first lookup. The authenticated
open itself took under 2 ms on that arm. Across 300 warm lookups,
the Python profiler attributed 526 ms of 1,738 ms to group reads
and another 223 ms cumulatively to Arrow's general gather operation.
Both layouts also paid for decompression and canonical serialization.

The follow-up tested a zero-copy slice for a single row. Open the
second of two saves in each fresh interpreter, read ordinal 143 and
then request 100 ordinals drawn with replacement from 1 through 261
using seed 10073. Reverse the order of the three variants on alternate
repetitions. All 18 ordered digests matched. Medians over six processes
per variant gave the following milliseconds. The last column is the
median of the six process-specific p95s.

| Reader | Restore through first point | Warm median | Warm p95 |
| --- | ---: | ---: | ---: |
| SQLite | 5.97 | 2.94 | 5.15 |
| Parquet gather | 177.63 | 4.59 | 7.32 |
| Parquet slice | 63.43 | 3.78 | 6.46 |

Use the slice for a single row and retain indexed selection for arbitrary
batches. The first multi-row gather may still incur lazy initialization.
The repeat also reads the child's own
Linux `VmHWM` when available so the parent fixture builder's peak cannot
mask a difference.

### Final reader comparison

The same protocol ran again on the rebuilt release wheel at `83cc5072`.
All 24 observations passed the work checks again, with identical
sizes and copied byte counts to the first pilot. All twelve pairs
matched the oracle, requested rows, decisions, occurrence keys, indexed
aggregates, DuckDB joins and the independent restored stream.
No test suite or other trial ran alongside a timed arm.

Each cell gives the median wall / process CPU time in milliseconds.
The two ratio columns use within-pair wall medians for each operation,
then the geometric mean of six hybrid-to-SQLite ratios. Equal numbers
of pairs used each order. This can differ from dividing the pooled
medians. A ratio above one means higher cost for the hybrid.

| Operation | SQLite 301 | Hybrid 301 | Ratio | SQLite 576 | Hybrid 576 | Ratio |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Import | 4,303 / 4,253 | 4,254 / 4,192 | 1.007 | 10,053 / 9,959 | 10,096 / 10,020 | 1.004 |
| Reopen and point | 4.33 / 4.33 | 5.20 / 5.09 | 1.227 | 5.12 / 5.12 | 6.64 / 6.59 | 1.309 |
| Warm point | 2.75 / 2.75 | 3.85 / 3.81 | 1.387 | 3.99 / 3.99 | 5.19 / 5.11 | 1.190 |
| 64-item page | 49.07 / 49.08 | 55.58 / 55.65 | 1.163 | 129.68 / 129.49 | 141.65 / 140.55 | 1.075 |
| Indexed aggregate | 0.164 / 0.164 | 0.165 / 0.166 | 1.008 | 0.259 / 0.260 | 0.268 / 0.269 | 1.024 |
| Ordered replay | 274 / 273 | 244 / 241 | 0.939 | 1,605 / 1,594 | 1,428 / 1,427 | 0.930 |
| Evidence save | 11.73 / 8.16 | 11.15 / 6.13 | 0.889 | 9.26 / 6.50 | 8.47 / 5.53 | 0.908 |
| Fresh restore and point | 6.46 / 6.47 | 85.58 / 85.48 | 11.500 | 8.65 / 8.66 | 85.45 / 84.64 | 9.576 |

**Order and tails.** Import ratios on the two cases averaged 0.967
and 0.968 with SQLite first, then 1.050 and 1.041 with Parquet first.
Replay also changed direction. Keep both inconclusive. Warm point
medians favored SQLite in 11 of 12 pairs. Warm-point p95s were
4.75 / 6.49 ms on 301 and 9.49 / 8.17 ms on 576 (SQLite / hybrid).
Rare stalls included 249 ms for a SQLite reopen on the growing case.
The first hybrid page in a process had medians of 314.50 and 197.33 ms.
Subsequent pages had medians of 54.07 and 140.61, against SQLite's
49.07 and 129.68. The page row above includes the first request in
each process. Slicing a single row reduced the first-point penalty.
Budget for initial batch processing separately. Six restores, 30 saves
and 48 pages per case and arm do not qualify a release tail.

**Space and memory.** The largest observed publication-boundary file
allocations in the untimed check were 1,015,808 / 471,040 bytes on
301 and 704,512 / 618,496 on 576 (SQLite / hybrid). They exclude
other working directories. Median process peaks were 376.5 / 443.7
and 464.7 / 520.4 MiB. These include import and reads in the arm,
excluding the separate restore and query processes. The second pilot
preserves the first pilot's storage advantage, including physically
separate replicas. It also confirms a point-read cost on these copies.

**Decision.** Continue testing the hybrid for settled history. Keep
frequent point lookups, pending work and support indexes in SQLite.
Verify how often actual review and learning operations require cold
bodies. The local probe authenticates the complete inventory even for
one reopen. The cost of doing that at scale and the mix of repeated
versus distinct evidence both matter. Do not select a deployment layout
from these synthetic cuts.

## Installed publication

### Method and scope

The integrated CPU comparison builds two fresh closed format-6 cuts.
One has 301 events with distinct assignments. The other has 576
occurrences over 64 shared results with 5,000 signed positions apiece.
The separate reference importer supplies decisions and reconciliation
roots. Neither candidate consumes its output. Run from the repository
root with a release wheel, the optional storage test dependencies and
an otherwise idle CPU. Reserve a new output path.

```bash
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
python -m scripts.profile_storage "$fresh_directory" --installed-pilot \
    --repeat 4 --evidence-rows 128 --shard-groups 2
python -m scripts.compare_storage "$fresh_directory" --evidence-pilot
```

The first command accepts no operator save. It builds all inputs under
a temporary directory and retains only the design and raw observations.
The order reverses in each successive pair. Every arm starts a new
interpreter. The install timer includes
independent process validation, copies, rollback and activation.
Restore opens a new archive session in the measuring interpreter. It
can benefit from warmed OS pages. Point and page samples include
reconstruction, with 50 point requests and eight 64-position requests
per arm. Review enumerates the actual `both` order and resolves each
input. The compact comparison adds 50 active receipts and 50 donor
requests per arm on the same seeded supports. Save publishes the same
continuation a second time to exercise the other replica. The compact
comparison re-executes every saved verdict on the first supported entry
with a fresh cache. The untimed next-step check compares the optimizer,
draws, RNG states, resulting model and ordered learning receipt on a
disposable writer. There is no live training comparison.

### Persistence and readers

1. The native reader takes ownership after the Python source preflight.
   Bounded checks feed the same ordered publisher as the control. The
   private sibling `.<stage>.preparing` holds one work image and any
   shards. Both arms keep active membership, fitted offers and recipient
   verdicts in SQLite. Searchable audit and selection fields point back
   to the original occurrence. The control also keeps its compressed
   blocks in SQLite. The hybrid seals a Parquet file per group of blocks.
2. A commit includes the immutable references, searchable rows, links,
   publication changes, counters, append state and ordered cursor. A
   Rust range digest binds the SQL projections and membership events.
   Resume verifies the chain, replays the sealed source stream up to the
   cut and rebuilds the decision digest without rerunning those checks.
   A failed last shard can be replaced only in this private workspace.
3. Finalization reads the independent compact copy back against the
   original source before indexing and sealing. It temporarily costs a
   second compact image and another copy of the shards. There is no
   expanded intermediate. The `migration/staged/v2` approval binds the
   actual files, build, engine, codecs, shape, source, policy, catalog,
   destination and decision roots. Applying it uses the reviewed bytes.
4. Every installed recovery image owns its SQLite index. External
   objects are copied by verified content address, alternating from the
   actual parent. Each copy opens with its own slot, including on
   fallback. Profile capture follows only the selected inventory and
   pinned review ancestry. Read paths resolve a point for review and
   refit, stream occurrences for activation and materialize an original
   for a required repair before retiring the old publisher.

### Compact active publication

The `ordered-publication/v2` pilot opts in only on an empty work image.
The build and engine version are pinned before the first group. The
reference importer keeps its original rows. Both candidate arms share
one active representation and one immutable SQLite object dictionary.

- Evaluations keep their structure, assignment, policy and target
  accessible to SQL. Each executable references its exact binary WASM
  in the dictionary used by the evidence reader. The original module
  is never regenerated from a newer compiler.
- A proposal keeps the solver, random reference and rewrite selectors
  in SQLite. Its dictionary body replaces exact appearances of the
  selected binding, proposal ID and hexadecimal random reference with
  three distinct bytes that cannot occur unescaped in canonical JSON.
  Expansion makes a single pass. Unequal program variants, extra fields,
  escapes, numeric spellings and missing versus null values survive.
- An imported verdict can reuse the coverage already in its authenticated
  proof only after a byte comparison. Remaining fields, including the
  exact weight, stay inline. A later live check without a corresponding
  import proof keeps its own coverage. The same publication supports
  mixed admissions, duplicate delivery and withdrawals.

The [native reader](../../crates/oeis-core/src/discovery/active.rs)
resolves local IDs with fixed SQL on the owning transaction. It checks
object type, digest, compression and size. Canonical reads use the
original SQLite storage classes and column order. Both winner queries
and the independent membership rebuild compare the expanded binding.
Local IDs cannot break a tie. Receipt reads need no shard access.
A donor can also request the original selection from immutable evidence.
The SQLite schema contains no application functions. Ordinary SQLite
can inspect projections and repack the image.

### Correctness evidence

`tests/test_installed_evidence.py` compares both installed saves with
the control and a separate format-6 export. It checks pending and
reusable evidence, the complete opening summary, repeated approval,
ordered and duplicate point reads, replay, donor inputs, a real next
CPU update and a moved profile copy. To compare the same update, the
test saves before collecting the pending fit. Normal shutdown can
collect that fit on either side of the checkpoint, changing the queue
and allocation counters with identical optimizer state.

A second test creates a real archived simplification, injects an
incorrect normalization after install and carries the resulting
revocation and repair into an extended catalog. Revocation is generated
after installation because format 6 has no revocation table. The test
replays the witness after activation. The original experiment used
the control writer for that next epoch. [The follow-up](#repacking-and-reactivation)
uses the embedded writer and an independent control on the same cut.

Faults cover pre-sync, post-sync, rename, uncommitted indexes, committed
cuts, pre-seal and pre-activation. Tests reject changed pins, projections,
counters, append state, proposals, decisions and shard bytes. Removing
the original source and preview does not break the installed reader.
Damage to the newest work image or external segment selects the other
generation and its own assets.

The active projection tests roll back an entire admission including
dictionary inserts. They compare mixed live delivery, withdrawals,
listings, related-search inputs and full proposal histories. They also
alter an object type, compressed body, selector, version and reference,
including a newest image with a recalculated file digest. A damaged
reference must fail before further checking or use the verified older
checkpoint. Transient device errors still propagate.

### Integrated measurements

The original two-pair run used `ef9b841b` with PyArrow 27.0.0 on
the four-CPU VM. The full paired diagnostic took about four minutes. All eight fresh installations agreed
with the independent checker's ordered export and the original importer's
decisions, counts and opening roots. The first case had 300 reusable
occurrences and one pending. All 576 were reusable in the second. For
each workload the four next-update digests agreed across both layouts
and both orders. No physical equality of files was required.

The first two rows are logical bytes. The remaining rows are allocated
bytes at the named snapshot, using the median of the two observations.
The installed directory includes the active database, recovery,
rollback and ordinary operational files. The stage and old directory
are separate. Recovery and rollback are already in the installed total.

| Space in bytes | 301 SQLite | 301 hybrid | 576 SQLite | 576 hybrid |
| --- | ---: | ---: | ---: | ---: |
| First checkpoint SQLite image | 4,984,832 | 4,284,416 | 5,607,424 | 5,402,624 |
| First checkpoint external segments | 0 | 84,294 | 0 | 108,601 |
| Closed source directory with learner files | 8,568,832 | 8,568,832 | 10,113,024 | 10,113,024 |
| Sealed stage | 8,536,064 | 7,921,664 | 9,201,664 | 9,105,408 |
| Rollback | 5,046,272 | 5,046,272 | 6,590,464 | 6,590,464 |
| First installed directory | 18,749,440 | 17,436,672 | 21,581,824 | 21,282,816 |
| Recovery at second checkpoint | 17,147,904 | 15,921,152 | 18,395,136 | 18,206,720 |
| Installed directory at second checkpoint | 27,670,528 | 25,743,360 | 31,133,696 | 30,740,480 |

The first image plus one copy of the shards fell by **12.36%** on
distinct assignments and **1.72%** with sharing. After the second save
the installed directory fell by **6.96%** and **1.26%** respectively.
Both independent copies were present. Shard lengths doubled to 168,588
and 217,202 bytes. None of these whole-directory counts is the SC-002
denominator. They include different numbers of copies, optimizer saves
and fixed overhead. They cannot measure growth without matched empty
layouts or a physical peak without concurrent volume observations.

`dbstat` attributes 1,699,840 and 3,248,128 bytes to `fitted_proposals`
including its indexes in each layout. The hybrid's fitted proposals,
fitted evaluations and recipient verdicts together occupy 65.3% and
64.0% of the first image plus shards. These remain in the existing
representations to preserve fast active lookups and the independent
training seal. On repeated results the proposal table alone costs
about 5,639 bytes per occurrence on this cut. That cost motivated the
[active projection](#compact-active-publication) and the repeat
comparison below.

All times below are elapsed milliseconds. Two observations per arm give
a median and the observed range in parentheses. Point and page rows
show pooled median and p95 for 100 and 16 requests per arm respectively.
These percentiles describe this sample only.

| Operation | 301 SQLite | 301 hybrid | 576 SQLite | 576 hybrid |
| --- | ---: | ---: | ---: | ---: |
| Prepare and seal | 6,354 (6,340–6,368) | 6,184 (5,904–6,463) | 14,571 (13,499–15,643) | 19,161 (18,421–19,901) |
| Apply and verify | 6,410 (6,095–6,726) | 5,746 (5,559–5,934) | 6,729 (6,591–6,867) | 7,198 (6,764–7,631) |
| Reopen | 112 (103–120) | 108 (100–116) | 122 (112–132) | 145 (135–155) |
| Point, median / p95 | 2.69 / 5.01 | 3.94 / 5.70 | 4.06 / 6.48 | 6.14 / 8.81 |
| Page, median / p95 | 48.4 / 60.1 | 57.1 / 130.4 | 158.5 / 503.2 | 192.3 / 404.3 |
| Ordered export | 229 (217–240) | 261 (254–267) | 1,542 (1,428–1,655) | 1,866 (1,628–2,104) |
| Resolve review inputs | 1,387 (1,133–1,641) | 1,395 (1,289–1,501) | 3,609 (3,355–3,864) | 4,553 (4,334–4,772) |
| Second save | 177 (141–214) | 130 (125–135) | 143 (112–174) | 142 (115–170) |

The hybrid used less space in both cases. It added 1.25–2.08 ms to
median point reads. With shared results the hybrid spent more time on
preview, export and review in both orders. On the distinct case the
ranges overlap for preview and review. A source that shares results
reduces the bytes left for Parquet to compress, while a point read still
opens a row group and resolves the referenced objects. These are short
CPU observations with substantial fixed startup costs. Keep both options
under comparison and avoid extrapolating these rates to the workstation.

### Compact comparison

**Compacting the common SQLite publication saved more space than
switching the immutable evidence to Parquet.** On the repeated case
it removed 9,089,024 allocated bytes from each installed directory
after the second checkpoint. Choosing Parquet saved another 393,216
bytes. The smaller difference came with higher donor and review costs.

The command above ran at `8f51c92f`. The four-CPU VM used PyArrow
27.0.0, 128 events per group and two groups per commit. Four alternating
pairs per case gave 16 fresh installations in 7 min 28 s. No correctness
suite or other timing trial ran alongside the measurements. The source
inventories, ordered records, classification and expected reconciliation
for both fixtures matched `ef9b841b`. All previously recorded work
fields matched for the eight common runs. Within the repeat comparison
every paired work digest agreed, including the added receipt, donor
and executable replay checks. The next learner update agreed across
all eight installations per fixture.

#### Storage

First image means one recovery SQLite file and its own shards, in
logical bytes. Installed means all files allocated under the destination
after the second checkpoint. It includes the working database, both
recovery copies, learner state, rollback and operational files. It
excludes the original and stage. Values are medians. The changes compare
each arm with its own previous build on the same source.

| Fixture and evidence layout | First image before | First image now | Saved | Installed before | Installed now | Saved |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 301 SQLite | 4,984,832 | 3,047,424 | 38.9% | 27,670,528 | 21,860,352 | 21.0% |
| 301 hybrid | 4,368,710 | 2,431,243 | 44.3% | 25,743,360 | 19,931,136 | 22.6% |
| 576 SQLite | 5,607,424 | 2,580,480 | 54.0% | 31,133,696 | 22,044,672 | 29.2% |
| 576 hybrid | 5,511,225 | 2,484,281 | 54.9% | 30,740,480 | 21,651,456 | 29.6% |

The first hybrid images contain 2,347,008 and 2,375,680 SQLite bytes
plus 84,235 and 108,601 external bytes. External lengths double after
the second checkpoint. Relative to compact SQLite, the hybrid saves
20.2% and 3.7% on one image and 8.8% and 1.8% on the installed totals.
On the repeated cut, the second checkpoint uses 2,686,976 bytes in
the SQLite control. The hybrid uses a 2,482,176-byte SQLite file plus
108,601 bytes of shards dedicated to that checkpoint.

The following page totals come from `dbstat` on the first closed image.
Each table includes its indexes. Both layouts have the same active
pages. The shared dictionary also holds historical evidence and grows
by the same amount in each layout. Its pages are already in the image.

| Page owner | 301 before | 301 now | 576 before | 576 now |
| --- | ---: | ---: | ---: | ---: |
| Fitted proposals | 1,699,840 | 163,840 | 3,248,128 | 299,008 |
| Fitted evaluations | 647,168 | 188,416 | 147,456 | 49,152 |
| Recipient verdicts | 503,808 | 299,008 | 131,072 | 86,016 |
| Dictionary, SQLite | 831,488 | 1,089,536 | 294,912 | 356,352 |
| Dictionary, hybrid | 167,936 | 425,984 | 163,840 | 225,280 |

The 300 reusable distinct offers reference 300 bodies totalling
221,653 payload bytes. The 576 repeated offers reference 64 bodies
totalling 49,234 bytes. The two fixtures use four and one distinct
WASM payloads respectively. Neither a table-only saving nor a whole
directory ratio to the old format-6 source establishes SC-002. The
trial lacks matched empty cuts and a device-level transient peak.

#### Read and write costs

Elapsed milliseconds. Each single-operation cell is a median with the
observed range in parentheses. Each point, receipt and donor cell is a
pooled median and p95 over 200 requests. Pages use 32 requests of 64
positions. Replay re-executed 300 verdicts per distinct run and one
per repeated run. Compare replay times within a fixture.

| Operation | 301 SQLite | 301 hybrid | 576 SQLite | 576 hybrid |
| --- | ---: | ---: | ---: | ---: |
| Prepare and seal | 5,750 (5,216–7,128) | 5,844 (5,651–6,201) | 13,096 (12,439–14,038) | 13,423 (13,356–14,405) |
| Apply and verify | 5,790 (5,402–6,732) | 6,038 (5,538–6,235) | 6,086 (5,589–6,397) | 5,277 (5,121–5,657) |
| Reopen | 126 (112–145) | 133 (110–226) | 132 (125–143) | 120 (111–133) |
| Active receipt | 0.91 / 1.99 | 0.92 / 1.50 | 0.93 / 1.62 | 0.96 / 1.57 |
| Donor with lineage | 3.27 / 5.31 | 4.23 / 6.28 | 4.25 / 6.35 | 5.29 / 7.44 |
| Evidence point | 2.69 / 4.17 | 3.87 / 5.87 | 3.72 / 5.16 | 4.77 / 7.68 |
| Evidence page | 48.21 / 57.43 | 56.26 / 117.01 | 131.75 / 408.62 | 130.12 / 185.14 |
| Ordered export | 224 (202–310) | 224 (209–288) | 1,189 (1,156–1,230) | 1,519 (1,408–1,679) |
| Resolve review inputs | 1,101 (1,005–1,330) | 1,362 (1,284–1,481) | 2,839 (2,610–3,326) | 3,439 (3,254–4,046) |
| Second save | 103 (91–115) | 113 (106–234) | 136 (96–141) | 165 (111–204) |
| Executable replay | 5,432 (5,238–6,395) | 5,216 (4,983–5,624) | 611 (556–632) | 531 (492–567) |

SQLite had lower donor, point and review medians in all eight pairs.
The receipt medians differ by less than 0.04 ms. A donor also resolves
original selection evidence. For the hybrid, that can require a separate
Parquet row-group read. On repeated inputs the hybrid installed and
replayed faster in each pair. Export and the second save took longer.

The pooled page medians on repeated inputs were similar. SQLite had
one 341–463 ms page request in each run, raising its p95. Process CPU
covered at least 97% of each long request. Several ranges overlap,
including preparation. The earlier build ran separately, so changes
in its timings cannot be attributed to compaction alone.

#### Page latency follow-up

After the full CPU suite, a separate diagnostic repeated the shared
fixture with the first two seeds (10073 and 10074) and both orders.
Each fresh interpreter ran `scripts.evidence_pilot._installed` on a
new private copy. An external `gc.callbacks` observer recorded start
and stop times for generation 2 with `perf_counter_ns`, the operation
and the request number. It did not change collector settings. All four
work records matched the corresponding uninstrumented runs.

| Evidence layout | Seed | Full collection during pages | Page elapsed | Collection share |
| --- | ---: | ---: | ---: | ---: |
| SQLite | 10073 | 215.5 ms on page 8 | 343.8 ms | 62.7% |
| SQLite | 10074 | 192.3 ms on page 8 | 319.3 ms | 60.2% |
| Hybrid | Both | None observed | Page ranges 124–265 ms | 0% |

Each SQLite page collection reclaimed 214 objects. The SQLite reviews
also had full collections lasting 235.1 and 214.6 ms respectively.
Neither reclaimed any objects.
All four previews had full collections. This explains most of two slow
requests in the follow-up. It does not identify the cause of every
long request in the main panel or predict the collector schedule during
training. Keep the original timings intact.

#### Working recommendation

Keep the compact publication for further testing. Carry SQLite forward
as the working control. The hybrid remains useful for movable history
and distinct evidence, with a cost for single-record access. Before
choosing a layout, measure how often bodies repeat, how often each
reader runs and the peak space needed while the stage, rollback,
work and recovery files coexist.

## Repacking and reactivation

The CPU pilot at `dbb764b5` keeps compact SQLite in the lead. The
control importer still supplies an independent check of the new
publication. Both SQLite and the sharded hybrid use the same active
tables. The layout selection and migration CLI remain on hold.

### Same policy

`oeis_learn.repack.repack` takes a stopped directory and a fresh
destination. It holds the producer lock for reading, hashes the source
inventory and checks each retained generation. The two standalone work
images can be rewritten individually with `VACUUM INTO`. The output is
private until the final verification, directory sync and rename.
Failure or loss of space before publication leaves the source usable.

The Rust verifier hashes schema definitions and ordered SQL values with
their storage classes, including implicit row IDs. Tables without row IDs
use primary-key order. A change in cursor positions, including any
renumbering by SQLite, rejects the rewrite. Each new marker still names
its own learner, generation and exact parent. Older compressed ranges,
scoring exports, external evidence and the request inbox travel with the
copy. A finite review authenticates a specific work-file digest. Its
referenced image stays byte-identical even if this prevents reclaiming
space. A test issues a request, advances the head, repacks and starts
that request on the copy.

The tests change the page size twice and compare the opening state,
ordered records and continuation. They exercise a trained update, three
generations including archived scoring and replay, fallback after damage,
interruption before publication and insufficient capacity. The ordinary
working database and companions are copied. The measured operation
rewrites the two standalone recovery images. It does not compress a
second copy of every earlier generation.

### New catalog

The staged writer now uses the target epoch and inherits the block list,
rejected rewrite witnesses and required repairs before checking a resumed
prefix. The activation must still pass the normal drain checks. Inputs
come from the installed reader in ordinal order. Coverage receipts stay
distinct from explicit format-6 positions, including an absent list and
an empty list. Reusable origins can have several recipient verdicts.
A proposal and recipient identify each link. The first reusable recipient
carries the selection for that proposal. The comparison owner is separate
and can have lost support. The SQL projection retains its original link
for review and quarantine.

A native count joins live origins to their recipient counts. Earlier
re-attestations already have historical rows and never enter the product
again. Tests compare current and historical counts over two activations.
They check withdrawal, review order, the matching decision roots and
unchanged original facts. Another test carries the original 10,001
matches into a 10,003-term target. The four former successes initially
receive no current credit. Review records a mismatch at index 10,002
without rewriting the earlier successes.

A staged activation retains the previous migration receipt, prompt files,
all committed generations, scoring data, inbox and transitive rollback
assets. The tests remove the previous installation and stage and replay
the earlier generation from the retained copy. This requires its normal
catalog. A missing earlier archive blocks installation. Every extra copy
is charged, including in subsequent epochs. Long-chain retention and
reclamation still need a separate decision.

## Sampled peak storage

The [CPU command](quickstart.md#observe-compact-saves-on-cpu) ran once per
case on 2026-12-27 UTC using the installed release wheel at `dbb764b5`,
before the full suites. A single checking worker prepared groups of
64 records with two groups per commit. The 64 and 640 cuts share 64
distinct 5,000-term histories. The third cut has 301 mostly distinct
short attempts, of which one was pending. All inputs were synthetic.

Each cut starts with the source, original catalog and the test's extended
catalog on one device. The original and private stage remain present for
the independent restore, worker drain, learner update and next save.
The extra space below is the maximum sampled file allocation over the
opening cut through each milestone. The save column isolates the increase
over the instant before the save. Figures are MiB.

| Events | Opening | Extra through preview | Extra through install | Save alone | Extra through next save | Total through next save | Device free-space drop through next save |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 16.43 | 4.61 | 17.73 | 2.79 | 25.12 | 41.55 | 27.44 |
| 640 | 16.73 | 8.67 | 22.34 | 6.37 | 33.36 | 50.09 | 33.40 |
| 301 | 8.23 | 9.21 | 22.48 | 6.45 | 27.77 | 36.00 | 27.94 |

The first two columns of sizes below sum the **logical sizes of the
two standalone SQLite recovery images**, in KiB. Each repack proceeds
to a fresh directory, leaving earlier copies available. The extra MiB
for each operation use that operation's own opening cut. Catalog
activation includes the later preview and approved installation. The
final peak includes the initial inputs, two stages, the installed
save, both maintenance copies and the new epoch.

| Events | Before KiB | After first KiB | Reduction | Extra first copy MiB | Extra second copy MiB | Extra activation MiB | Total peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 2,752 | 2,740 | 0.44% | 18.10 | 18.10 | 25.12 | 100.45 |
| 640 | 5,744 | 5,620 | 2.16% | 22.67 | 22.67 | 32.83 | 123.74 |
| 301 | 6,100 | 6,052 | 0.79% | 20.64 | 20.63 | 31.61 | 108.09 |

The second repack saved zero additional image bytes in all three cases.
Do not schedule routine repacks on the strength of these cuts. An older
fragmented image may behave differently. At the 640-event peak the two
disposable repacks alone occupied 45.34 MiB. The new epoch occupied
25.17 MiB including retained rollback data. An unlinked file added
2.90 MiB. Removing test copies from a forecast requires an explicit
retirement policy and proof that readers no longer need them.

Finishing the pending fit added 64, 64 and one live recipient occurrence
respectively. Extending every catalog by one term left 128, 704 and 302
occurrences pending, including 3,520,000 compatible prefix pairs on the
largest cut. First-page results cover only the first 16 occurrences
after authentication and opening. Five uninstrumented requests per case
were followed by one separate Python allocation measurement with a block
counter. All read one block. These narrow timings describe cursor cost
and do not establish training throughput.

| Events | First-page median ms | Range ms | Traced Python peak MiB | Extra sampled file bytes during page reads |
| --- | ---: | ---: | ---: | ---: |
| 64 | 117.4 | 108.9–233.3 | 19.18 | 0 |
| 640 | 151.1 | 133.6–309.9 | 19.21 | 0 |
| 301 | 57.4 | 55.9–63.9 | 2.68 | 0 |

A tenfold increase in occurrences barely changed opening-page Python
allocation. This excludes native memory and the scratch needed to open
the save. The 640-event and 301-event reopens already held unlinked
scratch matching a full work image, 2.90 and 3.02 MiB respectively.
Charge that space when another consumer is opened.

### Confidence and limits

An independent process polled the named trees and Linux process family,
including restore children and open deleted files under the private
roots. It counted allocated blocks once per device and inode and
sampled at phase boundaries. Python and SQLite used the private scratch
directory. Directory metadata, shared extents and very short allocations
can escape that count. Polling waited 10 ms between scans. The longest
intervals reached 124, 161 and 74 ms. On the 64-event cut one name
vanished during each of the highest install and save samples. The
independent device counter includes unrelated writes. Treat these as
sampled observations with uncertainty.

The forecast now charges the recoverable private SQLite image alongside
the independent copy through indexing and sealing. The old conservative
sensitivity model gave next-save upper scenarios of 171.83, 986.36 and
139.72 MiB. All three forecasts still reported `unknown`. In particular,
the 640-event scenario exceeded observed extra allocation by almost
30 times. Do not use this difference as a blanket discount or as
evidence of full-workstation fit. Measure the distribution on authorized
subsets and separate distinct proof cost from repeat cost before scaling.

### Repeat after indexing donor selections

The installed wheel at `0a71e77c` repeated the three SQLite cases in
reverse order after the [operation changes](#individual-training-operations).
This run added the direct reference to the existing selection object.
The two 640-event images together grew by 8 KiB, from 5,744 to 5,752 KiB
before repacking. The other two cases had identical image sizes to the
first run. Each first repack removed the same number of bytes as before.
The second saved zero additional bytes in all three cases.

The first three columns of extra space are cumulative from the opening
files through that phase. Repack and activation are incremental above
their own starting cuts. The last column includes every copy held at
the busiest sample in the entire exercise. All sizes are MiB.

| Events | Extra through preview | Extra through install | Extra through next save | Extra per repack | Extra for activation | Total peak |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 5.82 | 17.61 | 27.46 | 18.10 | 25.14 | 100.47 |
| 640 | 8.69 | 23.68 | 33.36 | 22.68 | 32.59 | 123.55 |
| 301 | 9.21 | 21.63 | 27.77 | 20.64 | 31.86 | 108.34 |

No name vanished in the peak samples of the repeat. Polling gaps still
reached 153 ms. The 64-event case illustrates why a sampled peak is a
lower bound. The device free-space drop through the next save was 27.18
MiB, close to the previous 27.44, while the file samples captured an
additional 2.34 MiB on the repeat. Both larger cases reproduced the
earlier extra allocation through the next save to two decimal places.
The first page still read a single block on every cut, allocating no
additional sampled files. Traced Python peaks were 19.08, 19.11 and
2.57 MiB. The forecasts still reported unknown fit.

## Individual training operations

These [matched CPU measurements](quickstart.md#check-individual-training-operations)
compare the leading compact SQLite writer with the existing expanded
publication in the **same** release wheel. Both start independently
from each small format-6 source. The expanded publication is a disposable
control for operation costs and correctness. It is never a candidate
input or a denominator for the storage target.

The 301-event case has mostly distinct assignments on a 40-term entry.
The 640-event case has 64 distinct signed 5,000-term histories.
Each arm first materializes its own approved stage and checks the
installation. Every subsequent sample starts with a new private copy,
opens it, looks up 40 active receipts, 40 donor parents and 40 historical
review inputs and publishes a second save. Each pair uses the same seed
and workload. Fresh inputs use five different fits with two origins
apiece. Check workers run synchronously outside the measurements. A
wrapper records the time inside each publication. The long fixture
diverges early to limit untimed execution cost. Refresh follows each
submission. Six real CPU learning updates each request two draws of
eight. A seventh untimed step checks continuation.

The work digests include the initial and resulting publication roots,
read results, fresh receipts, ordered draws, learner, optimizer, RNG
and next step. Pair zero warms both arms. Subsequent pairs alternate
order. We used one logical CPU (`taskset -c 1`), one PyTorch thread
and no concurrent test suites. All figures are local operation costs.
They cannot qualify a sustained rate, an absolute workstation cost
or an end-to-end training improvement.

### Where the extra work came from

The first eight measured pairs per case at `dbb764b5` exposed costs
that a compact SQLite versus Parquet comparison had missed. Both layouts
had been decoding the same full record on a donor request. The SQLite
donor medians were 2.52 and 3.77 ms against expanded medians of 0.34
and 0.30 ms. A CPU profile of 100 small lookups found 700 calls to the
native decompressor, including the guest executable. Review also encoded
the same record twice for its two byte budgets.

The `ordered-evidence/v5` index now references the shared selection
object. A compact SQLite donor starts with an already resolved binding.
It checks the occurrence ordinal and proposal identity, loads just the
verified selection object and restores the original history using that
binding. Full reads verify the extra index field against the block.
Sharded selections remain in their row groups. The installed tests
exercise both layouts and reject a wrong proposal and an object of the
wrong kind. They also reject historical block decoding during an active
receipt lookup, listing, a learner update or its save on the fixture.

A separate point-query check on SQLite with `ENABLE_STAT4` found that
bare bound IDs in these joins were expensive even on a repeated primary
key. On a binding lookup selecting just its ID, the median over three
batches of 200 requests fell from 18.2 to 2.6 µs with unary plus on the
parameter. It preserves the input type and leaves the indexed column
untouched. The fixed joins now allow plan reuse. The supporter existence
check uses the physical proposal keys. Reads that need the proposal
body still resolve and validate it. Evidence pages charge the same
encoded size for every requested occurrence, including duplicates.
A reader reuses just one guest decompression keyed by verified payload
bytes and the remaining budget. Full verification bypasses that cache.

### Matched costs after the read changes

At `0a71e77c` we ran `--pairs 12` on each case. All 24 measured pairs
and both warm-ups produced identical work between arms. This gives
480 observations per arm per read per case, 120 submissions, 240
publication calls, 120 refreshes, 72 optimizer steps, 12 opens and
12 saves. Both tables show **reference / compact** wall milliseconds,
pooled across calls. The nearest-rank p95 of 12 saves is the maximum.

For each pair we also divide the compact process CPU time for **all**
calls of an operation by the corresponding reference CPU time. The
last two columns give the median ratio overall and separately for
reference-first / compact-first pairs. Values above one cost more.
Totals include slow calls, so their direction can differ from pooled
wall medians. The VM has variable scheduling and shared resources.
These small samples cannot establish a confidence bound.

**301 mostly distinct events**

| Operation | Median ms | p95 ms | CPU ratio | CPU by order |
| --- | ---: | ---: | ---: | ---: |
| Open | 105.874 / 124.043 | 197.326 / 318.123 | 1.150 | 0.873 / 1.443 |
| Enqueue | 2.068 / 2.017 | 3.980 / 4.730 | 1.052 | 0.894 / 1.111 |
| Publish | 2.745 / 2.596 | 8.523 / 8.023 | 1.002 | 0.952 / 1.060 |
| Refresh | 1.224 / 0.617 | 2.253 / 1.952 | 0.860 | 0.884 / 0.856 |
| Learning update | 14.375 / 13.545 | 25.416 / 17.970 | 0.915 | 0.937 / 0.909 |
| Active receipt | 0.346 / 0.508 | 0.926 / 1.213 | 1.419 | 1.097 / 1.826 |
| Donor with lineage | 0.313 / 0.439 | 0.728 / 0.987 | 1.432 | 1.058 / 1.663 |
| Historical review input | 0.134 / 1.460 | 0.320 / 2.907 | 11.341 | 8.881 / 11.604 |
| Save | 86.651 / 94.964 | 115.523 / 341.961 | 1.103 | 0.888 / 1.522 |

**640 repeated events**

| Operation | Median ms | p95 ms | CPU ratio | CPU by order |
| --- | ---: | ---: | ---: | ---: |
| Open | 215.279 / 156.538 | 285.679 / 366.479 | 0.681 | 0.734 / 0.631 |
| Enqueue | 2.354 / 2.099 | 6.365 / 4.852 | 0.879 | 0.873 / 0.947 |
| Publish | 4.211 / 4.480 | 9.137 / 9.139 | 1.051 | 1.044 / 1.057 |
| Refresh | 0.071 / 0.069 | 0.137 / 0.133 | 0.949 | 0.949 / 0.928 |
| Learning update | 35.425 / 31.773 | 82.911 / 57.894 | 0.855 | 0.788 / 0.947 |
| Active receipt | 0.419 / 0.577 | 1.236 / 1.969 | 1.352 | 1.510 / 1.250 |
| Donor with lineage | 0.302 / 0.406 | 0.854 / 0.998 | 1.320 | 1.327 / 1.297 |
| Historical review input | 0.357 / 2.194 | 0.626 / 4.675 | 6.236 | 6.236 / 6.446 |
| Save | 235.620 / 112.314 | 324.601 / 197.339 | 0.450 | 0.552 / 0.445 |

### Interpretation for training

- **Updates and refreshes** showed no consistent regression. The update
  CPU totals were lower at the median in both orders. Submissions had
  mixed results on distinct data. Keep order and latency variation in
  view when interpreting close results.
- **Publication** was close on distinct input. Repeated input used about
  5% more CPU in both orders. The earlier compact-versus-sharded comparison
  used the same active tables on both sides and could not isolate this cost.
- **Donors and receipts** still cost more in both orders. Relative to
  the earlier compact measurements the median donor time fell by about
  83% and 89% on the two cases. The remaining median difference against
  this build's expanded writer is 0.126 and 0.104 ms per donor and about
  0.16 ms per receipt. Donor resolution occurs on archive transfer.
  A supporting receipt is relevant to supplement adjudication and explicit
  lookups. Charging either once per training example would misstate demand.
- **Background review** still reconstructs historical evidence for the
  dependency digest. It costs an extra 1.33 and 1.84 ms at the median.
  At 100 such requests per second this alone would occupy roughly
  13–18% of one core if those per-call differences held. This is a
  sensitivity calculation. The fixture gives no production request rate.
- **Open and save** on repeated material used less CPU in both orders.
  On distinct material order effects change the sign. One compact save
  took 342 ms. Twelve samples cannot settle the tail. Do not extrapolate
  a per-hour saving or claim broad parity.

Use compact SQLite as the lead for further investigation only. Collect
the actual mix of donor reads, supplements and background review from
existing reports where possible. Investigate narrower review reads that
still reproduce the exact dependency bytes, and the cost of publishing
small repeated offers. Keep full verification outside the learner. Avoid
adding a second permanent expanded copy to hide these regressions.

## Historical review and repeated publication

The follow-up used the [same operation driver](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/operation_probe.py)
on the installed release `61e237aa` and the earlier inputs. A CPU
profile of 80 review lookups on the repeated case showed 240 JSON
serializations and 562 native decompressions. Each single review
retrieved all 64 occurrence projections for its block. It reconstructed
the guest, proposal, publication and envelope, then recomputed a batch
seal and charged the whole serialized record. The review dependency
requires the original record and adjudication. Its caller already hashes
the exact restored input.

**Resolve just the requested occurrence.** The SQLite reader checks
the block digest and requested slot, projected fields, object kinds and
payload digests. It reconstructs the original and decision together.
A recipient with a distinct comparison owner still checks that owner's
original. Full export, install, activation and recovery retain the full
verification path. Parquet uses its existing group reader.

- Native splitting preserves raw JSON tokens. The per-reader cache holds
  at most 16 blocks keyed by the exact compressed payload, length and row
  count. A block over 128 KiB compressed or decoded, or over 128 rows,
  takes the uncached path. These cutoffs affect reuse only. The requested
  record is parsed afresh every time.
- A validated signed run expands from at most 64 cached pages of 512
  immutable decimal strings. Every caller receives a new list. Exceptional
  position strings still use the lossless decoder. A conservative byte
  bound skips a redundant serialization when a single audit clearly fits.
  Near the budget the reader measures the exact bytes.
- Tests compare the encoded review input to full reads, mutate prior
  results, damage warmed objects and slots, exercise signed extremes
  and verify the digest after eviction. No persistent copy or new
  storage domain was introduced.

**Redelivery.** The original profile of 40 compact publications recorded
80 compressions and 80 dictionary calls. In the compact writer the
dictionary and projected parents now compare immutable bytes before
inserting. A small codec cache keeps up to 64 inputs of 256 through
16,384 bytes and their packed bytes. Every transaction still checks
the database. No row ID, verification result or withdrawal status comes
from this cache. A complete live receipt identical to the verified
incoming bytes needs no JSON coverage join. A differing result or
imported reference still invokes the logical resolver. Supplement and
conflict handling remain active.

The installed tests reject a conflicting proposal under an existing
identity, changed physical bytes and altered targets. They forbid
parent inserts and repeated compression on a warm redelivery and
exercise rollback and redelivery after withdrawal.

### Repeated measurements

The [CPU procedure](quickstart.md#check-individual-training-operations)
used one warm-up and 16 pairs per case, with eight pairs in each order.
The extra evicted-block pass repeats the same 40 review requests.
It clears the compact block cache outside each call. Both arms keep
the host page cache and the process active. This approximates scattered
reads across a larger working set. It does not measure cold disk latency.

As in the previous table, each time shows **expanded / compact**
wall milliseconds. Each CPU ratio divides the sum of compact process
time for an operation in one pair by its expanded counterpart. Report
the median pair ratio and the medians for each order, reference first
then compact first. Each case has 640 observations per read per arm,
160 submissions, 320 calls to publish, 160 refreshes, 96 updates,
16 opens and 16 saves. The nearest-rank p95 of 16 saves is the maximum.

**301 mostly distinct events**

| Operation | Median ms | p95 ms | CPU ratio | CPU by order |
| --- | ---: | ---: | ---: | ---: |
| Open | 115.994 / 130.570 | 204.135 / 175.788 | 1.165 | 1.038 / 1.246 |
| Enqueue | 2.229 / 2.160 | 4.409 / 3.880 | 0.989 | 0.877 / 1.028 |
| Publish | 2.762 / 2.429 | 8.179 / 8.245 | 1.005 | 0.937 / 1.023 |
| Refresh | 0.856 / 1.065 | 2.366 / 1.739 | 0.826 | 0.846 / 0.826 |
| Learning update | 15.641 / 15.648 | 26.498 / 24.366 | 0.973 | 0.965 / 0.986 |
| Active receipt | 0.420 / 0.562 | 0.904 / 1.215 | 1.327 | 1.333 / 1.291 |
| Donor with lineage | 0.343 / 0.489 | 0.831 / 1.178 | 1.349 | 1.287 / 1.412 |
| Historical review | 0.142 / 0.344 | 0.396 / 0.850 | 2.235 | 2.326 / 2.211 |
| Review after eviction | 0.090 / 0.534 | 0.275 / 0.974 | 5.055 | 4.922 / 5.733 |
| Save | 93.549 / 99.322 | 369.804 / 147.448 | 1.040 | 0.933 / 1.246 |

**640 repeated events**

| Operation | Median ms | p95 ms | CPU ratio | CPU by order |
| --- | ---: | ---: | ---: | ---: |
| Open | 213.915 / 132.860 | 351.861 / 197.966 | 0.654 | 0.686 / 0.560 |
| Enqueue | 2.677 / 2.541 | 3.961 / 4.194 | 0.986 | 1.001 / 0.885 |
| Publish | 4.684 / 4.989 | 8.195 / 8.212 | 1.006 | 1.024 / 1.006 |
| Refresh | 0.071 / 0.069 | 0.200 / 0.174 | 0.938 | 0.802 / 1.032 |
| Learning update | 34.364 / 34.991 | 43.844 / 44.912 | 1.012 | 1.022 / 0.989 |
| Active receipt | 0.495 / 0.635 | 0.958 / 1.084 | 1.296 | 1.238 / 1.323 |
| Donor with lineage | 0.332 / 0.452 | 0.742 / 0.950 | 1.328 | 1.309 / 1.363 |
| Historical review | 0.418 / 0.454 | 0.808 / 1.045 | 1.179 | 1.160 / 1.210 |
| Review after eviction | 0.362 / 0.754 | 0.669 / 1.904 | 2.012 | 1.955 / 2.044 |
| Save | 249.100 / 105.074 | 333.848 / 149.643 | 0.487 | 0.541 / 0.379 |

### Cost of a repeated offer

The two warm-ups and all 32 measured pairs agreed on the work.
Every eviction reproduced the exact input. All observations, including
slow calls, are included. To see where time went, split each set of
20 publication calls into successive groups of four. Each group handles
two origins of the same fit. Each origin delivers the offer first,
then a check. Each cell shows the paired CPU ratio and the two order
medians in parentheses. Each row has 80 calls per arm and workload.

| Delivery | Distinct fixture | Repeated fixture |
| --- | ---: | ---: |
| First offer | 0.993 (1.036 / 0.987) | 1.131 (1.147 / 1.063) |
| First check | 1.014 (0.972 / 1.029) | 1.008 (0.909 / 1.036) |
| Second offer | 1.046 (0.956 / 1.067) | 1.044 (1.044 / 1.009) |
| Second check | 0.906 (0.845 / 0.984) | 0.962 (1.029 / 0.906) |

- **Publication** used less CPU in eight of 16 pairs on each case.
  The middle half of the repeated ratios spanned approximately 0.96–1.08
  (nearest ranks), versus 0.90–1.05 on distinct data. Repeated publication
  moved from a 1.051 median CPU ratio to 1.006, with 1.033 when summing
  all CPU time. The small offers still cost more. The larger second
  checks did better, with some order dependence. The pooled median
  falls between two very different call types, making it an unreliable
  estimate of total cost. No reliable overall win is established.
- **History** improved from 1.460 to 0.344 ms on distinct inputs and
  from 2.194 to 0.454 ms on repeated ones, about 76% and 79% lower
  respectively across runs. Relative to the matched expanded reader
  the median gap was 0.202 and 0.036 ms. On evicting every block the
  gaps grew to 0.444 and 0.392 ms. The expanded arm has no such cache.
  Its second pass follows a different access pattern without donor
  and receipt work between calls. Use the matched comparison for each
  pass. A 16-block cache holds these small histories, so assuming warm
  performance across a real archive would be optimistic.
- **Routine work** remains close on these inputs. Summing the measured
  enqueue, publish and refresh CPU per pair gives median ratios of 0.978
  (0.920 / 0.991) and 0.988 (1.037 / 0.977). Learning updates differed
  by a few percent at the median. Donor and receipt lookups still take
  around 30–35% more CPU. Opens on distinct data remain slower, and the
  direction for distinct saves varies by order. Repeated opens and saves
  improved in both orders. The profile does not establish production
  frequencies, end-to-end throughput or a pass on the mature-reader gate.

For storage, see the [installed sample measurements](capacity.md#sizing-installed-format-6-samples).
Keep the original operator save and the independent timing holds.

## Repacking after normalization

The installed wheel at `cde49ac2` repeated both repacks and the separate
longer catalog activation on three fresh SQLite cases. Images are the
sum of the two uncompressed work files in KiB. The last three columns
are lower bounds in extra allocated MiB above the initial source cut
through each operation. They count both retained repack predecessors,
stage, rollback and scratch while present.

| Original events | Reusable / pending | Images initially → first → second | Pending after extension | Next save | Two repacks | Activation |
| ---: | ---: | --- | ---: | ---: | ---: | ---: |
| 64 | 64 / 0 | 2,536 → 2,524 → 2,524 | 128 | 26.77 | 57.81 | 82.82 |
| 640 | 640 / 0 | 3,312 → 3,276 → 3,276 | 704 | 28.59 | 64.21 | 90.81 |
| 301 | 300 / 1 | 5,256 → 5,224 → 5,224 | 302 | 26.12 | 66.74 | 95.18 |

The first two exercise 5,000 positions. The third includes a non-reusable
event. The extended catalog adds obligations for live origins as well as
old records. Both repacks retained the new learner version and generation,
and all installations reconciled to their own preview. The longest
sample gap was 145 ms. Repeat compaction after the first pass offered no
additional saving. Retaining the original cut for rollback dominated
the gain from reclaiming 12–36 KiB of free pages.

## Operation costs after normalization

We ran [the same probe](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/operation_probe.py) on `cde49ac2` against the
expanded control in that wheel. The two independent panels each used
16 measured pairs per case with eight in each order after one warm-up.
A second CPU core was selected for the entire repeat. Runs were serial.
All 64 measured pairs matched their import, inputs after eviction,
ordered lookups, publication, receipts and learner checks. No outliers
were dropped. Disk, solver and worker throughput are outside this test.

Numbers are median paired process CPU ratios, compact / expanded.
The second column in each case shows the first and repeat panels,
separated by a slash. The earlier ratios use `61e237aa` with its own
expanded control. The intake row sums ten enqueues, twenty publications
and ten refresh calls per arm. A review miss clears only the compressed
block cache.

| Operation | Distinct earlier | Distinct now | Repeated earlier | Repeated now |
| --- | ---: | ---: | ---: | ---: |
| Warm review | 2.24 | 2.53 / 2.25 | 1.18 | 1.28 / 1.29 |
| Evicted review | 5.06 | 4.53 / 5.17 | 2.01 | 2.10 / 1.91 |
| Receipt | 1.33 | 1.77 / 1.59 | 1.30 | 1.47 / 1.53 |
| Donor | 1.35 | 2.15 / 1.91 | 1.33 | 1.78 / 1.75 |
| Publication | 1.01 | 1.14 / 0.99 | 1.01 | 1.04 / 1.05 |
| Combined intake | 0.98 | 1.17 / 0.99 | 0.99 | 1.00 / 1.02 |
| Learner update | 0.97 | 0.91 / 1.00 | 1.01 | 1.06 / 1.07 |
| Save | 1.04 | 0.98 / 1.02 | 0.49 | 0.53 / 0.44 |

In the repeat panel, warm and evicted compact review calls cost
0.459 and 0.672 ms on distinct histories versus 0.202 and 0.135 ms.
The corresponding 95th percentile wall times were 1.216 and 1.747 ms
versus 0.764 and 0.351 ms. For repeated histories compact receipt
and donor CPU medians were 0.931 and 0.731 ms versus 0.618 and 0.432 ms.
The wall tails were 2.305 and 1.875 ms versus 1.529 and 1.098 ms.
CPU times here use the median of per-pair means. Tails pool individual
calls using nearest rank. Save tails have just 16 samples per panel.

The new joins eliminate repeated payloads. They also reconstruct the
selected origin and its evidence for each lookup. The follow-up narrowed
donor queries to the requested structure and supplier, reused an already
checked receipt binding, and used an integer evaluation reference.
The intermediate `89f46453` receipt and donor ratios were 1.82 and 2.30
on distinct, 1.52 and 1.63 on repeated. Neither change consistently
closed the read gap. Retain independent source checks. Avoid a cache
that can return an origin after withdrawal.

The first panel's 17% distinct intake penalty fell to 1.02 and 0.99
in the two repeat orders. Repeated saves were faster in both orders
of both panels (ratios 0.78, 0.41, 0.43, 0.46). The repeated update
penalty persisted in all four orders (1.05–1.07). In the repeat,
its CPU medians were 38.86 and 41.85 ms and its wall tails 53.84 and
55.38 ms. This includes the optimizer. Attribution to a specific
lookup needs a narrower measurement. Keep the regression visible.
Do not infer an overall training gain or rank the layouts from these
component tests.

On the [larger synthetic cuts](capacity.md#direct-references-and-exact-template-keys),
the SQLite / hybrid full review took 9.23 / 18.27 s for balanced,
7.13 / 18.78 s for skewed and 117.22 / 140.83 s for reuse. On reuse,
preview was 209.11 / 205.41 s, installation 30.43 / 28.17 s, reopen
1.89 / 2.87 s and save 0.99 / 0.94 s. Each is one observation on a
shared host, with no claim of a cold OS cache. The hybrid saved
allocated bytes and imposed a material read cost.

### Correcting the full review scan

Point reads alone missed a severe regression. At `cde49ac2` a full
SQLite review took 117.22 s, up from 5.50 s at `61e237aa`. Explaining
the exact native page statements on bundled SQLite 3.54.1 showed a
scan of the occurrence table for **each row** on the nullable side of
a self join. The join evaluated even when the row had no separate
comparison owner. The origin query could also build a temporary index
over the entire selection view once per page.

At `5ecdaf38` a scalar lookup uses the existing unique expression
index on public identity. A bound proposal parameter searches both
parts of the selection view for eligible links. It preserves review
selection precedence and the fallback to the live rewrite. The
installed-copy regression test explains the native statements and
rejects the two scans. No index, table or retained byte was added.

The 9,049-event case was rebuilt separately from format 6 for each
layout, with the same source graph and oracle. Every work field
matched across revisions and layouts, including ordered export,
points, pages, selected donors, review digest and the next update.
The first four columns report elapsed seconds. The final column
contains the process CPU used by full review.

| Layout | Preview | Install | Reopen | Full review | Review CPU s, before → after |
| --- | ---: | ---: | ---: | ---: | ---: |
| SQLite | 154.58 | 28.31 | 1.96 | 10.71 | 117.03 → 10.66 |
| SQLite with Parquet | 186.54 | 38.56 | 2.58 | 55.46 | 139.21 → 50.72 |

This is one full repeat per layout. The plan change and identical
work support eliminating the repeated scan. Between-run variability
precludes a precise speedup claim. Both final reviews still cost more
than [the earlier layouts](capacity.md#time-and-scale-sensitivity).
The prior 2,048-event times above predate this correction.

## Direct import CPU work, 2026-12-28

The operator authorized isolated migration timing on disposable CPU
inputs. The reference wheel was `92558c3d`. Its application sources
match the running workstation revision `6d6f29ee`. The candidate
wheel was `77ad3ef9`. The two releases used the same interpreter,
native toolchain, fixture files, machine and pilot. No reader used
another arm's installed output. Builds, profiles, timing and test suites
ran separately.

### Inputs and controls

The repeated cut contains 640 admissions of 64 results with 5,000
checked positions each. The varied cut contains 1,069 distinct results
from 45 generations with the balanced signed-position fixture. Every
result in both samples was reusable. These synthetic shapes test two
degrees of sharing. They do not reproduce the full source mix.

The reference streamed control fixed the complete ordered SHA-256 before
candidate timing.

| Events | Ordered digest |
| ---: | --- |
| 640 | `7a738f0718bbb3d53e6606b22add1a23de716de90a0454ecec0d1d72a502634d` |
| 1,069 | `f8a600df316b6374a193c1fa01c046f273632bdb7f772b66c6fbdf3bb96bd621` |

Each run used a fresh interpreter, 128 rows per block, two blocks per
commit, seed 10073 and a new private destination. The machine had a
four-CPU quota. OMP, MKL, OpenBLAS and Rayon each used one thread and
`PYTHONHASHSEED` was zero. File caches could be warm. The pilot checks
the original decisions, reconciled install, ordered export and ranking.
The comparison also required equality of point, page, aggregate, review,
donor, receipt, replay, next-step and RNG results. Both layouts went
through a second save.

To repeat, install each release separately. Use the checkout's
`scripts` and `tests` on `PYTHONPATH`. Create both inputs once in the
reference environment with this script in a fresh directory specified
by `ROOT`.

```python
import json, os
from pathlib import Path
from fixtures.catalog import fixture_catalog
from fixtures.format6 import stopped
from scripts import evidence_pilot as pilot

root = Path(os.environ["ROOT"])
for n, sample in [(640, None), (1069, "balanced")]:
    folder = root / str(n)
    folder.mkdir()
    stopped(fixture_catalog(folder), folder, shared=n, sample=sample)
    pins = pilot.streamed_control(folder, n)
    (root / f"{n}.json").write_text(json.dumps(pins))
```

Save the following as a file and call it with the event count, layout
and worker count. Redirect each result to a separate file and compare
the complete `work` objects for a given count. Use the same catalog
bytes throughout. The pilot can use `measure_phases=True` with the new
wheel for commit intervals. The original timing runs observed the same
phase and commit boundaries outside the wheel on both releases.

```python
import json, os, sys
from pathlib import Path
from scripts import evidence_pilot as pilot

if __name__ == "__main__":
    root = Path(os.environ["ROOT"])
    n, layout, workers = sys.argv[1:]
    inputs = {n: json.loads((root / f"{n}.json").read_text())}
    settings = dict(rows=128, shard_groups=2, workers=int(workers))
    print(json.dumps(pilot._installed(root, inputs, layout, int(n), 10073, settings)))
```

### Matched releases

Each row covers two pairs with one checker, reference first and
candidate first. Times are arithmetic means in seconds. The last three
columns include preview and installation through the independent
fresh-process restore. The additional in-process reopen, read probes,
second save and learner proof run separately.

| Cut and layout | Preview before | Preview after | Through restore before | Through restore after | Wall reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| 640 SQLite | 13.63 | 9.10 | 19.60 | 14.18 | 27.7% |
| 640 SQLite + Parquet | 13.15 | 8.87 | 19.34 | 14.04 | 27.4% |
| 1,069 SQLite | 16.56 | 12.23 | 23.40 | 18.19 | 22.3% |

The candidate took less time in both orders in every row. Preview
process CPU fell from 13.52 to 8.99, 13.00 to 8.76 and 16.42 to
12.04 seconds respectively. Discovery allocation matched within each
pair. It was 1,404,928 and 1,298,432 bytes on the repeated inputs.
The varied input used 9,068,544 bytes in one pair and 9,064,448 in the
other. A one-page difference between runs is meaningful when checking
byte totals. These are exploratory comparisons of shared migration
changes within each layout. Two pairs cannot reliably rank layouts or
establish a training benefit.

### Where the time went

The first call profiles identified JSON encoding, catalog seeks, position
ordering and compression as common costs. For a like-for-like diagnostic
repeat, preload `torch._dynamo` before enabling `cProfile` around a single
SQLite preview on each frozen input, in the order shown above. Both wheels
used one checker with progress enabled. Times below are seconds within
instrumented runs. Rows overlap. Use the unprofiled pairs above for speed.

| Operation | Repeated before | Repeated after | Varied before | Varied after |
| --- | ---: | ---: | ---: | ---: |
| Build evidence and links | 8.42 | 4.55 | 10.45 | 9.10 |
| Verify committed ranges | 4.76 | 3.07 | 5.26 | 5.09 |
| Format-6 object reader | 1.76 | 0.59 | 1.81 | 0.77 |
| Position ordering including prompt checks | 1.15 | 0.05 | 1.32 | 0.10 |
| Authenticated prefix | 1.79 | 0.48 | 0.75 | 0.81 |
| JSON encoder self time | 3.75 | 2.84 | 3.45 | 3.70 |
| Compression | 1.14 | 0.13 | 1.94 | 0.25 |
| Publish groups | 1.59 | 1.27 | 2.33 | 2.83 |

Rust now checks arbitrary-length signed decimal order on each untrusted
position list. During the original authenticated scan it also establishes
whether every index forms a consecutive signed 64-bit run. The same
unchanged original can compare each claim to that run up to the first
mismatch. Changed originals still require comparing both streams. Gaps,
overflow and unsupported sources keep the full reader. No compact
position record supplies authority for reuse.

The writer uses the bytes it had to encode to check the block budget to
advance the existing hash chain. Verification independently reconstructs
and hashes its own bytes. The SQL projection uses the audit object that
produced the digest input. The importer reuses the verified guest digest
and at most two compressed guest objects with inputs up to 256 KiB each.
No database keys are cached. The integrated writer validates at publication
and again on independent verification, cutting receipt checks from three
to two per reusable event. Standalone copies still validate before writing.

Sharing matters. On the varied cut, the JSON encoder made 104,437 calls
instead of 118,333 but took longer in this profile. Publication and
prefix checks also took longer there. The stable savings were position
validation and guest compression. Independent verification, occurrence
identity and the format-6 JSON spelling remain substantial costs.

### Checker count

Keep one checker as the default for these direct comparisons. With one,
the caller performs reassessment. Larger counts spawn processes, pass
bounded batches to them and publish returned work in the original order.
Reading the archive, writing transactions and verifying the final copy
still involve the coordinator. This is a migration setting only.

The candidate swept 1, 2, 4 and 8 in ascending and descending order on
SQLite. The 1,069-event comparison of one and two changed winner between
orders. Two more pairs in opposite orders brought those cells to four
runs each. The short repeated cut had just two full commits, so we added
2,048 repeated events with the same recipe and eight full commits. Its
reference ordered digest was
`74acde30ac6fea491d4e901ce05c037609c40237c6872500b1cd8283508623a8`.
One extra reference install took 35.00 s for preview and 7.77 s for
installation. All 41 installs across the paired comparisons, extra
control and checker sweeps matched their reference work.

The table reports arithmetic means. First commit includes pool startup
and work through the first 256-event durable boundary. Preview CPU sums
parent process time and CPU of reaped children. The last column is
the rate of the last **full** commit. It excludes any partial group
and pool teardown.

| Events | Checkers | First commit s | Preview wall s | Preview CPU s | Through restore s | Last events/s |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 640 | 1 | 1.80 | 8.58 | 8.46 | 14.18 | 175 |
| 640 | 2 | 3.45 | 12.72 | 17.05 | 17.85 | 137 |
| 640 | 4 | 3.96 | 11.55 | 22.65 | 16.62 | 171 |
| 640 | 8 | 7.30 | 14.94 | 38.25 | 19.99 | 205 |
| 1,069 | 1 | 1.52 | 13.59 | 13.40 | 20.10 | 165 |
| 1,069 | 2 | 2.63 | 12.85 | 17.71 | 18.81 | 231 |
| 1,069 | 4 | 3.52 | 13.89 | 25.29 | 19.60 | 237 |
| 1,069 | 8 | 5.51 | 15.37 | 35.98 | 21.37 | 349 |
| 2,048 | 1 | 1.80 | 23.83 | 23.66 | 30.94 | 165 |
| 2,048 | 2 | 3.38 | 25.02 | 33.95 | 32.30 | 188 |
| 2,048 | 4 | 3.87 | 24.96 | 39.93 | 31.83 | 217 |
| 2,048 | 8 | 6.39 | 28.24 | 54.20 | 35.42 | 273 |

Two checkers won three of the four varied preview pairs, averaging
5.5% less wall time at 32% more CPU. Preview ranges overlapped
(12.17–15.53 s versus 12.02–13.90 s). There is no clear universal
win. On 2,048 events the intervening six commits averaged 163, 176,
179 and 180 events/s respectively. A pool can drain work already queued
in the last interval. The average time from the last commit to the
verification phase was under 0.01, 0.40, 0.50 and 1.07 s respectively.
The modest interior gain could matter at scale, especially with more
physical CPUs. Test that hypothesis on representative inputs before
changing a default.

The VM reported five logical CPUs with a four-CPU quota and a 16 GiB
memory limit. The change in system steal ticks divided by elapsed
ticks across all five CPUs was about 2.0–3.5% during the matched release
previews and 1.4–14.0% across all trials. All elapsed times include
the observed contention. On 2,048 events, the mean increase
in the cgroup throttling counter was zero for one or two checkers,
0.37 s for four and 5.68 s for eight. The parent high-water mark reached
441 MiB across the sweeps. The largest reaped checker reached 392 MiB.
These maxima cannot establish simultaneous process-family usage.
Eight checkers oversubscribe this host. Keep all trials, including the
slow 15.52 s two-checker preview on 640 events.

## Phase 17 — Preparation and independent verification

The [workstation rehearsal](results.md#phase-17--layout-selection-from-the-third-workstation-cut)
used one checker, 128 rows and two groups per shard on `5d47f928`.
For each phase, the proportional hours equal observed seconds per event
times 29,970,545 divided by 3,600. The share uses elapsed preview plus
installation.

| Sharded cut | Prepare s | Verify publication s | Combined share | Prepare h | Verify h |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 9,061 | 18.956 | 6.605 | 74.2% | 17.42 | 6.07 |
| 18,122 | 36.357 | 14.275 | 78.9% | 16.70 | 6.56 |

Both cuts had 5,077 results and 3,112 programs. Adding the sibling
events still cost 17.40 s in preparation and 7.67 s in verification.
Each event retains its identity, history, position in the ordered chain
and publication decision. The second cut had 14,389 histories instead
of 6,399 and 2,305 reusable occurrences instead of 871. Scaling solely
by unique results would miss this work. The two preview processes used
26.95 and 51.74 CPU seconds in 28.81 and 55.23 elapsed seconds. The
returned phase clocks do not separate serialization from source checks
or SQL inside those intervals.

The first, middle and last portions of the 35 full commits ran at 361,
537 and 539 events/s. The corresponding rates across 70 commits were
431, 536 and 507. Use the first and last quarter rounded to the nearest
commit, omit the final partial commit and divide events by total time
in each portion. Initial work matters on these small cuts. The last
quarter of the larger sample already slowed relative to its middle.
Neither trace exercises multi-hour index growth or sustained disk
pressure. Keep the 23.26–23.49 h proportional scenario for these two
phases separate from the remaining work. The complete proportional
scenario is 29.50–31.64 h through installation, before any operator
wait or recovery. These ranges describe the two samples only.

### Which work can be shared

* Both samples had 300 distinct contiguous position lists totalling
  989,093 JSON bytes. The occurrences carried 28,262,551 and 69,946,967
  bytes respectively. This establishes repetition across the cut.
  The review ZIP does not report reuse distances within each transaction.
* During preparation, the format-6 reader authenticates each admission
  and the checker reassesses each recipient. The coordinator owns the
  ordered writes, handles duplicate proposals and withdrawals, seals
  each committed range and checks the reserve. Keep each of these
  operations even on a repeated result.
* On a resumed prefix and again on the independent copy, re-read the
  source, decode every group and compare canonical keys, inputs,
  envelopes and guest bytes. Check receipts, SQL links, audit projections,
  cumulative decisions and range seals. Rebuild the publication roots.
  The copied publication starts with a fresh binding cache. A successful
  check in the writer cannot approve a damaged copy. Stage restoration
  and fresh-process restore remain separate installation costs.

### Local controls at eight groups per shard

Use the [same format-6 inputs and streamed controls](#inputs-and-controls).
The control used the Python sources at `5d47f928`. The trial changed two
things. The writer kept the first 512 exact position JSON strings and
their packed bytes within each transaction, subject to an 8 MiB combined
payload budget. It still encoded each occurrence. The source reader
constructed the executable dictionary in `literals, rules, wasm` order
to match the historical JSON and improve hits in the existing exact
binding cache. This also changed the input path during verification.
Neither change shared validation across passes.

Both versions used the installed native module from `d335ce82`, with
unchanged Rust sources. In separate interpreters, preload
`torch._dynamo` and `pyarrow.parquet`. Run `migration.migrate` once with
a fresh temporary stage and destination, progress enabled, Parquet,
128 rows and eight groups per shard. Stop after the sealed preview.
Outside the clocks, open its SQLite image read-only, check the embedded
inventory and compare every ordered record and review rank with the
frozen digests. Also compare all historical decisions, publication roots,
learner and continuation commitments with the streamed control.

Run the 640-event control and candidate, then repeat on 1,069 events
and add a two-checker candidate on that cut. Repeat the sequence in
reverse. Keep thread limits at one per library, with four CPU equivalents
available. The filesystem cache may be warm. These are all-reusable
controls. The corresponding fractions in the workstation cuts were
only 9.6% and 12.7%.

All ten previews matched their controls, including the ordered digests
above. Both versions also wrote identical shards per cut. The table gives
means of the two runs per row in seconds. Preview CPU sums the parent
and reaped children. Times include observed contention. Aggregate steal
across the virtual CPUs ranged from 1.51 to 9.67 seconds per preview.
The cgroup reported no throttling.

| Events | Version | Checkers | Prepare | Verify publication | Preview wall | Preview CPU |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 640 | Control | 1 | 4.953 | 2.700 | 8.225 | 8.061 |
| 640 | Trial | 1 | 4.923 | 2.728 | 8.121 | 8.004 |
| 1,069 | Control | 1 | 7.404 | 4.288 | 13.484 | 13.285 |
| 1,069 | Trial | 1 | 7.048 | 5.412 | 14.080 | 13.897 |
| 1,069 | Trial | 2 | 8.566 | 4.801 | 15.062 | 22.360 |

**Keep the existing preparation and verification.** Preparation improved
in all four one-checker pairs. Full preview changed by +0.03% and −2.63%
on the repeated cut. The varied cut took 4.78% and 4.02% longer, with
both verification intervals slower. Two pairs and variable host load
cannot assign the regression to either change.

To isolate repeated work, replay the exact JSON bytes through the packer
in 1,024-event chunks. Separately call `evidence.frozen_binding` on each
original followed by its selected binding with a fresh cache per pass.
Use three pairs in alternating order, count native calls and check every
output for equality. Median process CPU in milliseconds, including
counting, was as follows.

| Events | Pack calls | Pack ms | Native binding calls | Binding ms |
| ---: | ---: | ---: | ---: | ---: |
| 640 | 640 → 64 | 486 → 42 | 128 → 64 | 77 → 85 |
| 1,069 | 1,069 → 222 | 39 → 12 | 2,138 → 1,069 | 337 → 206 |

The isolated codec savings are clearest for the long repeated lists.
The small benefit on shorter varied lists does not establish a faster
import. Drop both changes. Retain the regression that substitutes valid
packed bytes for a different position list and requires the independent
source comparison to reject the stage before sealing.

**Keep one checker.** The pool can reassess recipients and build proofs
in parallel. On the varied control the two operations together averaged
3.17 s out of 13.48 s. The coordinator still reads the source, checks
worker input stamps, drains at most two queued batches per worker in
order, publishes and verifies the independent copy. With two checkers
the coordinator waited 2.67 s on average for worker results.
Both previews took longer than the same trial with one checker. Parent
and largest reaped child peaked at 480 and 398 MiB respectively, which
does not measure simultaneous family usage. Revisit on sustained cuts
only if checking dominates. Parallel decoding would also need bounded
buffers, independent readers and ordered reconciliation of the chain,
SQL links and publication seals. Give no forecast credit for either
parallelism or caching.

## Remaining evidence

T022 still holds training comparisons and selection. Qualify the release
engine, long-chain historical reads, rollback under the producing build,
repair and safe reclamation. Confirm peak allocation on the intended
devices with representative held-out cuts and a measured training horizon.
These CPU results give no production duration or full-device fit claim.
