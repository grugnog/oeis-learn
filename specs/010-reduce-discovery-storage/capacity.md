# Stopped storage diagnostic

The production source is the stopped **Spec 007 format-6** publication.
The existing diagnostic reports the current importer’s scenarios. Rerun
the estimate with measured parameters for each proposed layout before
making a capacity decision. The earlier preview never completed.

Use a stopped disposable source with the same stage and destination you
would use for preview. Use a fresh directory name for each. From the
workstation installation with this branch's wheel, run

```bash
oeis-learn migrate --estimate --state "$OLD" --catalog "$CATALOG" \
  --stage "$WORK/stage" --destination "$WORK/new"
```

This takes the existing shared writer lock, authenticates the source,
checks membership and validates the continuation. For a current source,
opening the existing recovery point requires private restore space. For
the legacy source the original authentication and membership scans alone
took minutes. This is a sizing operation. It never transfers pending
work, issues an approval or creates the destination or stage.
`--reserve-bytes N` can increase the default reserve on each device.
Keep the JSON and source receipts private.

## Workstation sensitivity

The latest stopped snapshot shows approximately 244 GiB over the whole
tree. History accounts for 134 GiB, cold data 69 GiB, the SQLite archive
35 GiB, progress and records 2.2 GiB each, models 123 MiB and the visible
index 37 MiB. The remaining difference includes rounding and smaller
files. The data describes a shared ext4 NVMe device with 851 GiB free.
The source is already charged. Format 6 retains the archive, head bundle,
optional matching model and history/lineage.sqlite when present. Only an
actual inventory can size that subset. Cold data is outside this copy.

With the default 10% floor there is at most 765.9 GiB before new copies.
The following limits assume 29,970,545 events and no other allocations.

| Illustrative extra copy | Available GiB | KiB per event for each of three images | For each of four |
| --- | ---: | ---: | ---: |
| 35 GiB | 730.9 | 8.52 | 6.39 |
| 169 GiB | 596.9 | 6.96 | 5.22 |
| 244 GiB stress case | 521.9 | 6.09 | 4.56 |

During the operator's measured 40,100-event interval the work files
grew by 57.29 KiB per event. Publication accounted for about 98% of
elapsed time in that interval. Repeated positive receipts dominate
the workload. The observed slope would require about 1.60 TiB for
the working image alone if sustained. This is a stress calculation.
The workstation conversion and next save are **unverified**. Do not
start a full import on this evidence.

## Local controls

Two generated five-event saves use the independent format-6 fixture.
Both have four successful checks and one early failure. One uses 32
positions, the other 5,000. Rerun `python -m pytest -q
tests/test_migration_capacity.py` on the installed build. Staged preview,
approved installation, independent restart and the next normal save
used the same device. These figures are allocated file bytes including
retained stage, installation and sidecars, excluding existing source and
catalog. Sampling at 10 ms plus boundary cuts gives observed lower bounds
on the true peaks. A first scan lost a directory during rename. The
collector now counts disappearing paths, propagates sampler failures
and takes final cuts. Both rows are from the corrected rerun.

| Positions | Stage | Installed with stage | Conversion peak | Upper scenario | Through next save | Upper through save |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 | 4,042,752 | 12,496,896 | 12,771,328 | 64,832,501 | 16,936,960 | 81,451,425 |
| 5,000 | 4,182,016 | 13,053,952 | 13,328,384 | 70,062,880 | 17,633,280 | 87,700,155 |

The head learner bundle is about 3.52 MB on both fixtures. The mean
source payload rose from 1,458 to 28,510 bytes. Dry audit index pages
used 12,288 bytes in each case. Dry WAL and SHM rose from 106,960 to
247,040 bytes. These small fixtures cannot establish an operator-scale
compression ratio, tail bound or training horizon.

## Reading the output

- Compare additional allocations within each phase on each device.
  Renames reuse existing files. The installed state includes the first
  backup and retained rollback assets. Keep the original source.
- The lower limit includes mandatory extra rollback bytes. Central and
  low-sharing estimates use the sampled mean and maximum payload, audit
  indexes and explicit multipliers for other tables, projection, WAL,
  sort and restart space. See `migration_capacity.assess` for the model.
  The active write guard checks available space again during the operation.
  A single v1 transaction has no durable middle cursor.
- Incomplete windows, changed snapshots, unresolved activation expansion,
  capped payloads and missing scratch measurements leave uncertainty.
  A larger matched dry run is needed before relying on these scenarios.
  Unknown training duration requires comparable installed growth and
  burst observations. An unknown result does not authorize conversion.
- With training fully stopped, run the following from the checkout using
  host Python 3.12 or newer. Keep training stopped through completion.
  This opens only the standalone archive, current work and visible index
  files that exist, with SQLite immutable read-only mode and query-only
  guards. It checks file identity, size and modification timestamps before
  and after scanning. It may read the full databases. Keep sidecars intact
  if refused. Never remove them to make inspection succeed.

  ```bash
  out=$(mktemp -d "$HOME/oeis-readonly.XXXXXXXX") &&
    python3 -B -m scripts.profile_storage --stopped-databases "${OEIS_RUN:-$HOME/oeis-state}" > "$out/databases.json" &&
    printf 'Private report saved in %s/databases.json\n' "$out"
  ```

- In a separate process, use `python -m scripts.profile_storage --database
  "$COPY"` on a standalone, stopped SQLite copy. This reports page and
  index totals, free pages, sampled value sizes and fan-out. The exact
  row counts and page census may read the entire file. The field sample
  uses at most 256 rows per table, including both ends, interior rowid
  windows and indexed entry, generation or period groups where available.
  These are diagnostic samples. They cannot establish whole-table reuse.
  `index_owners` assigns indexes to tables and `unassigned` includes free
  pages. Nested sizes describe canonical JSON encodings of selected fields.
  They overlap the parent and must never be added to page totals. Check
  `sampling.omitted`, `invalid_json` and `nulls` separately. Keys are
  limited in SQL before passing them to Python. `oversized_key_seeks`
  counts skipped probes, which can encounter the same key more than once.
  Small composite tables (≤4,096 rows) use interior rank windows. On
  larger tables a shared prefix with a varying integer permits range
  seeks. Sparse ranges can overlap or hit only an endpoint. For opaque
  keys with unverified interior coverage, assume the sample is biased.
  Read `unsampled_rows`, `indexed_strata` and `limitations` before using
  any result. Without dbstat the independent sample rebuild excludes
  indexes and is unavailable if any sampled cell was omitted. Compression,
  shared extents and open deleted files require device-level reconciliation.

## What the stopped archive tells us

Two private inventories of the earlier workstation run agree on SQLite
page size, every object allocation and the page count. There are 8,915,452
pages of 4,096 bytes, 34.01 GiB in total, with no free pages. One 4 KiB
page is unassigned. These are file pages, independent of filesystem extent
sharing. The reports predate the most recent key-coverage warnings.

| Archive component | Measured observation |
| --- | ---: |
| Occurrences across 48 generations | 29,970,545 |
| Distinct program rows | 1,972,589 |
| Result rows | 3,540,593 |
| Event table | 19.47 GiB |
| Indexes on events | 6.15 GiB |
| Exact template rows | 34,837,741 |
| Template table | 3.83 GiB |
| Objects | 5,594,863 |
| Separate visible index | 401,245 entries in 633 layouts |

On average there are 8.46 events per result. That suggests sharing
potential but says little about rewrite history. The 256-row event
sample covers 216 entries in the stratified report and only one in
the prefix report. The template sample is a single period. The visible
index describes visible layouts only. Neither report counts complete
qualification layouts or proves a bound on expanded history. No further
device run was needed for these figures.

### Checked positions in the stopped source

On 2026-12-27 the operator supplied the aggregate result of
`--checked-layouts` on the workstation. All 2,048 evenly spaced rowid
probes produced readable events, covering 1,069 entries and 45 generations.
The verdict size limit was 1,048,576 bytes. No missing, oversized or
unreadable result was reported.

| Observed in the sample | Value |
| --- | ---: |
| Contiguous checked-position lists | 2,048 of 2,048 |
| Distinct ordered lists | 177 |
| Total position JSON bytes across events | 3,987,026 |
| Position JSON bytes counting each distinct list once | 418,819 |
| Difference before references, indexes and framing | 3,568,207 bytes (89.50%) |

This compares repeated serialization of one field with storing a single
copy of each list. Format 6 already shares result objects. The 89.50%
figure cannot be applied to the archive or to the full migrated state.
Rowid gaps may bias the seeks. The sample does not identify the frequency
of each list, the tails of the length distribution or the sharing of
rewrite history.

First compare signed start and count inline against an interned layout
ID for canonical consecutive strings. A short inline run may beat an
extra lookup. Retain a lossless exception path for arbitrary positions.
For the calibration case use 2,048 occurrences and 177 distinct contiguous
layouts across 1,069 entries and 45 generations. Report any generated
lengths and frequencies as synthetic. Include a skewed frequency variant,
the existing 64-layout stress case and disjoint real holdouts. Evaluate
both storage arms under the [same gates](contracts/measurement.md#sqlite-and-parquet).

### Feasibility before choosing a layout

An isolated CPU run used the existing staged importer, one worker and a
fresh format-6 fixture for each row. Each cell below holds allocated
bytes of the sealed, indexed work database after closure. Live page
counts times page size gave the same totals. The first five events
include one pending audit. Each additional occurrence has a different
fitted assignment implementing the same function on this entry. This
stresses low binding reuse. It still shares positions and program shape.
The 5,000-term branch uses a cutoff beyond the last tested index.

| Events | 40 positions | 5,000 positions |
| ---: | ---: | ---: |
| 5 | 487,424 | 626,688 |
| 37 | 1,044,480 | 2,277,376 |
| 133 | 2,822,144 | 7,348,224 |
| 389 | 7,426,048 | 20,713,472 |

Reproduce with `fixtures.format6.stopped`, lengths 40 and 5,000 and
`additional` values 0, 32, 128, 384. Use `migration.migrate` with a new
stage, then charge `work.sqlite` allocated blocks. Successive differences
are 17,408, 18,517 and 17,984 bytes/event at 40 positions and 51,584,
52,821 and 52,208 at 5,000. The earlier quarter-size targets of 4,496 and
13,052 bytes/event measured against this expanded image are retired.
[SC-002](contracts/measurement.md#format-6-comparison) now uses the
authenticated format-6 discovery inventory including dependent history.

#### Where the bytes went

The stopped format-6 archive, the expanded v1 database and the proposed
compact database are three distinct representations. The third has no
measured slope yet. To separate expansion from file rotation, repeat
the 133- and 389-event imports on fresh copies. Sum `dbstat.pgsize`
by object in each closed database and divide the difference by 256.

| Bytes per added event | 40 positions | 5,000 positions |
| --- | ---: | ---: |
| Format-6 archive | 2,320 | 37,552 |
| Separate source lineage | 2,128 | 2,128 |
| **Expanded v1 work database** | **17,984** | **52,208** |
| ↳ Historical audits | 4,688 | 38,912 |
| ↳ Fitted proposals | 5,456 | 5,456 |
| ↳ Fitted evaluations | 2,048 | 2,048 |
| ↳ Selection history | 2,048 | 2,048 |
| ↳ Recipient verdicts | 1,376 | 1,376 |
| ↳ Other tables and indexes | 2,368 | 2,368 |

On the long fixture the audit table accounts for 74.5% of v1 growth.
One successful audit serializes `qualification.checked_indices` as
33,891 bytes of JSON inside its 34,374-byte qualification. These bytes
are included in the table. All 388 successes at the larger cut share
that position list. The single early stop uses a different list. The
short and long fixtures differ by 34,224 bytes/event in the audit
table, explaining the full difference in v1 growth at these page sizes.
The long fixture already stores a separate source object for each result.
It has far less source sharing than the workstation archive. Applying its
source-to-work ratio to the workstation would be misleading.

First test a lossless layout reference for the ordered signed positions,
then isolate repeated bindings, selection history and proposal metadata.
Keep the original evidence bytes recoverable and the per-occurrence
order, owner and decision independent. Removing only the index list
would still leave substantial overhead. Verify both retained bytes and
the actual installation and next-save peaks before choosing a format.

#### Compression of settled evidence

This was a **size and exact-readback study**, using temporary dependencies
outside the project. It changed no production writer. Generate two
fresh stages as above with `additional=2048` and lengths 40 and 5,000.
Both have 2,053 events, including one early stop. The closed databases
occupy 37,421,056 and 107,663,360 bytes. The long audit table alone
occupies 79,863,808 bytes. Even free storage of this table would leave
27,799,552 bytes, or 13,541 bytes/event, elsewhere in the long image.

Export `historical_audits` in rowid order with an explicit 64-bit ordinal
and all ten original columns. Reopen each output, order by ordinal and
compare every reconstructed value, including the exact audit JSON. All
cases passed. Report logical file bytes per event rounded to the nearest
byte, including the layout dictionary when present. Each pair below
shows **inline / shared**. Sharing extracts only the exact checked
array from the JSON and stores the insertion offset and a local ID.
The reader restores the original bytes. No secondary indexes, seals,
manifest, rollback or restore scratch are included in these export sizes.

| Encoding | 40 terms | 5,000 terms | 64 signed layouts | Irregular layouts |
| --- | ---: | ---: | ---: | ---: |
| SQLite rows | 4,683 / 4,615 | 38,903 / 4,631 | 40,956 / 5,764 | 41,100 / 41,471 |
| SQLite with Zstandard per payload | 2,057 / 2,059 | 6,135 / 2,059 | 8,266 / 2,251 | 12,863 / 14,351 |
| SQLite with Zstandard per 64 records | 158 / 158 | 269 / 158 | 355 / 359 | 8,926 / 12,460 |
| DuckDB native | 2,304 / 2,432 | 644 / 2,432 | 644 / 2,432 | 11,753 / 13,413 |
| Parquet with Zstandard | 134 / 134 | 147 / 136 | 197 / 139 | 6,274 / 6,237 |

The last two columns are **codec stress tests**. Starting with the long
export, replace only the successful position lists. Cycle through the
64 signed ranges of `fixtures.storage.occurrences("legacy")`, or sample
5,000 distinct integers from [−5000, 5000) per row, sort and serialize
as strings using Python 3.12 `Random(10)`. Verify against these transformed
inputs. Do not treat them as authenticated discovery publications.

SQLite 3.53.1 used an integer primary key for the ordinal or first block
ordinal. Blocks held compact UTF-8 JSON arrays of ordered rows. The
Zstandard variants used level 3 (Python zstandard 0.26.0) and compressed
each separate layout individually. DuckDB 2.0.1 used one thread,
a checkpointed native file and ordered Parquet exports with row groups
of 2,048 and Zstandard level 3. Each Parquet table had its own file.
Small file and block overhead matter here. Physical space, individual
point reads, corruption scope and the cost of decompressing unrelated
records can all change the ranking.

One more lossless control replaced each dictionary entry by a signed
start and run length for consecutive positions or a signed start and
a bounded bitmap for the irregular test. On the two transformed cases
this yielded **168 / 1,536** bytes per event for compressed SQLite
blocks, **135 / 1,399** for Parquet and **2,432 / 3,709** for DuckDB.
The specialized encoding helps most when lists differ. A general reader
must bound the span before allocating and preserve original strings for
exceptions. A wide gap can make a bitmap much larger than the source.

For a separate backup sensitivity check, compress independent ranges of
the **entire closed image** and verify byte equality after decompression.
At 5,000 positions the existing 64 KiB zlib level 1 method required
31,763,754 payload bytes. Zstandard level 3 required 11,228,468 bytes at
64 KiB and 3,354,334 at 1 MiB. All ranges had distinct identities. At
40 positions these figures were 5,169,843, 3,929,412 and 2,547,472.
These exclude per-file allocation rounding, directories and manifests.
Larger ranges could increase rewrite cost when one page changes.
Compression of older backups cannot fix a peak caused by standalone
live images.

The next sizing comparison should include the full payload and access
indexes for both bounded compressed blocks in SQLite and Parquet segments
with a SQLite lookup index. Test point reads and interrupted recovery
before considering an external store. No format or new dependency has
been selected. The [workstation position sample](#checked-positions-in-the-stopped-source)
now measures this mix on one cut. For reproducibility, the command below
collects aggregates on a **stopped** format-6 archive with no training,
device work or full page census. No repeat is requested.

```bash
python3 -B -m scripts.profile_storage --checked-layouts "${OEIS_RUN:-$HOME/oeis-state}"
```

The command seeks up to 2,048 event rows across the rowid range, follows
the result to its verdict and counts repeated position lists. It reports
counts and sizes only. Sparse gaps can bias sampling. The command separates missing or oversized verdicts
(above 1 MiB) and unreadable lists from usable observations. The size of the distinct arrays is a sample
diagnostic. It cannot establish a full-archive ratio.

#### Absolute space limit

With 851 GiB initially free, 10% reserved and 169 GiB of rollback assets,
the budget is 21,385 bytes/event across all additional images before
fixed costs. Three simultaneous images allow 7,128 bytes each. Six allow
3,564 bytes each. These are optimistic ceilings with rounded inputs.
The latter represents a retained stage, working database, current backup,
next backup and two journal equivalents. The journal allowance is a
sensitivity assumption. A short-lived journal is not a retained image.
Neither the 57.29 KiB transient observation nor these slopes establish
the size of the new format.

Check `volumes[device].event_budgets[phase]` for fixed bytes, simultaneous
copies and allowable bytes/event. The calculation groups aliases on the
same device, includes sort and restore scratch, and subtracts the reserve
once. A negative value means fixed costs alone exceed the scenario.
A device without variable costs has a null per-event value. Remeasure
at each scale. Include the exact template transfer even on tiny audit
tables. The indexed dry write cannot bound all publication and work
expansion. The diagnostic therefore keeps an unsupported upper bound
unknown even after sampling every event. A known shortage takes priority.

**Design implication.** Measure both SQLite blocks and indexed Parquet
segments on bounded copies first. Compare temporary copies, journal
checkpoints, independent recovery replicas and the effect of retaining
the approved stage. Show phase costs and a range of hours through cold
restore. Keep rollback and both resumable pairs protected. Removal of an
approved stage remains a separate operator decision.

### Continued growth on the installed layout

Use the same stopped estimate and comparable **installed** run. Capture
one cut after retirement and another after each of at least two consecutive
routine saves. No directory walk is added to ordinary training. The
following host commands run from the checkout.

```bash
python3 -B -m scripts.profile_storage --growth-cut metadata.json "$INSTALLED" > cut.json
python3 -B -m scripts.profile_storage --growth-from intervals.json estimate.json > forecast.json
```

For each cut, supply JSON metadata with `phase` set to `retired`, the
matching `run`, `build`, `policy`, `catalog`, `layout` and `mix` identifiers
and a `work` object containing cumulative `active_seconds`, `saves`,
`attempts`, `resolved` and any other comparable counters. Keep the
monotonic clock continuous. Record the independent high-water allocation
including rotation on each device. In `intervals.json`, set `cuts` to
the ordered cut objects, `peaks` to one device-to-bytes map per interval,
`mix` to the intended workload identifier and `hours` to the desired
horizon. Do not fabricate peaks from the two endpoint totals.

The joined report preserves the immediate and next-save import scenarios.
Its training section shows unit growth, transient bytes, external residual,
largest observed rotation, next-save margin and the earliest projected
shortage. Cache growth is charged until actual release. Reclaimable space
remains unknown without an eviction measurement. A negative next-save
margin takes precedence even on a short horizon. Missing or incompatible
observations cannot certify a fit. A stopped import alone supplies no
training rate.

### Sampling cost and scope

The earlier parent poll walked the whole diagnostic directory. On a
private CPU scratch tree with 10,000 small immutable history files,
64 mutable files and an unrelated oracle, six alternating scans used a
median 161.2 ms of thread CPU for the whole tree and 0.86 ms for repeat
state-only polls. The first independent inventory used 1.52 s of thread
CPU. The state-only count agreed with the independent stopped allocation
of 41,222,144 bytes. These local figures describe the cost of a poll
on this filesystem. They do not predict a throughput gain. For an
existing stopped copy, inventory the sealed directories before launching
the child. Report that one-time CPU cost separately. Changed directory
stamps invalidate a cached inventory. Mutable files are always polled.

The held-out capacity control now performs a real optimizer update and
checks its version after the following save. It records separate cuts
before conversion, at the sealed stage, after verified installation,
after learning and after retirement. Compare logical and allocated bytes
with the device minimum as an independent cross-check. Concurrent writers
can make the device delta disagree with the file total. The original
two five-event measurements above predate this change.
