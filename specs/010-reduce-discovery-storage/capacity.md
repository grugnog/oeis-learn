# Stopped storage diagnostic

> **Current decision.** Installation and first private restart at `fde6f6ad`
> are complete. Keep both saves stopped. T503 needs [three private periodic
> saves with automatic sizing](checkpoint-costs.md#workstation-procedure).
> See [failure guidance](checkpoint-costs.md#diagnosing-a-stopped-trial),
> [evidence still needed](convergence-recovery.md#performance-decisions-and-dependencies)
> and the [PR fast-forward gate](convergence-recovery.md#branch-reconciliation).
> Keep PR #91 pinned pending workstation checkout and rollback checks.
> The original preparation used four checkers, SQLite and sharded
> Parquet with eight groups of 128 rows. Keep that installation.

The production source is the stopped **Spec 007 format-6** publication.
Use the [workstation recalibration](#phase-17--workstation-recalibration)
for the compact SQLite and sharded layouts. The command below
describes the original v1 importer. Its earlier preview never completed.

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

### Sizing installed format-6 samples

The [CPU sizing command](quickstart.md#size-the-archive-from-observed-aggregates)
at `61e237aa` asks two separate questions. How much does an installed
image cost with many different results? How much more does it cost to
keep publishing new occurrences of those results? Both writers start
from the same format-6 input. The independent control runs in a separate
temporary tree that closes before sampling. Its output never becomes a
candidate input.

**What the samples model.** The [catalog generator](../../tests/fixtures/storage.py)
assigns every entry a consistent signed domain. Three of every four entries
use short runs and the rest use long ones. The balanced case uses 275 or
545 terms. The skewed case uses disjoint starts and assignments, with 230
or 491 terms and a popular short run. Both sets of lengths were chosen
using the observed marginal totals. The skewed case tests sensitivity
to different frequencies. It cannot substitute for a blind holdout from
the workstation.

The [stopped format-6 builder](../../tests/fixtures/format6.py) writes
real membership and order commitments across 45 generations, optimizer
checkpoints, shared objects, lineage and exact proposal templates. The
new cases include the event, membership, fingerprint, evidence and
uniqueness indexes of the format-6 producer and its `WITHOUT ROWID`
template key. Each entry has one result and one representative. Results
share 596 programs, close to the archive's 1,972,589 programs per
3,540,593 results. Each new attempt has a separate event and identity.
Template counts follow 34,837,741 per 29,970,545 events with a 32-byte
period and distinct 64-digit hex keys. These are synthetic keys.

The 2,048-event cuts force at least 1,069 results to represent the
observed entries. The longer cut holds those same 1,069 results and
596 programs fixed and varies attempts and templates. Its 9,049 events
give 8.46 events/result. Repartitioning the events over 45 generations
changes individual seals. Use the difference to estimate average
additional allocation, never as a byte-identical append experiment.

**Limits on realism.** All bindings use one branch structure, the same
WASM and a simple original selection. The stratified workstation inventory
saw 255 distinct structures and 253 executable references among 256 sampled
programs. It also counted 733,938 representatives overall, about 2.45%
of events. Even the longer synthetic cut has 11.81%. Fewer structures,
shorter lineage and repeated values can reduce costs. Many representatives,
positive decisions and frequent indexes can increase them. Real fan-out,
program complexity, missing proofs, negative decisions, template arrivals
and history sharing are correlated in ways the aggregates cannot recover.
The old [long and mostly distinct controls](import.md#compact-comparison)
supply additional contrasts.

**What is charged.** The source includes the archive, indexes, template
membership and required lineage. The first independent installed discovery
image includes the checkpoint SQLite file, its whole commit marker and
all required shards, charged by allocated filesystem blocks. The marker
also covers non-discovery metadata, so this slightly overcharges the
candidate. No empty cost or incremental fact allowance is subtracted.
Separate totals charge the live working image, recovery copies, learner,
retained rollback and operational files. Sampling additionally includes
the stage, temporary storage and open deleted files. Source and catalog
remain on disk throughout. The 45 test learner checkpoints affect the
starting allocation, never the source discovery denominator.

Before each comparison the independent checker streams all ordered
records and the existing importer produces the expected decisions and
restore roots. Both candidates use one preparation worker, groups of
at most 128 rows and 8 MiB, and two groups per commit. The second save
republishes the restored learner. The comparison checks executable
replay and an unsaved next optimizer step separately. This isolates
storage and rotation from new arrivals. The earlier
[trained-save exercise](import.md#sampled-peak-storage) covers a
checkpoint after actual updates.

#### Source verification

Each generated source had one guest, one rule, 596 reachable histories
and 1,845 distinct stored objects. There were no missing histories or
unreferenced rows in the checked graph. The new source cases have
1,282,048 allocated lineage bytes each. The format-6 archive itself
occupies 6,955,008 bytes on balanced, 6,946,816 on skewed and
12,574,720 on reuse. Every event had contiguous checked positions.
The position totals describe one serialized field before source sharing.

| Cut | Events | Templates | All position bytes | Distinct position bytes |
| --- | ---: | ---: | ---: | ---: |
| Workstation probes | 2,048 | Unknown in sample | 3,987,026 | 418,819 |
| Balanced | 2,048 | 2,381 | 3,982,985 | 418,461 |
| Skewed | 2,048 | 2,381 | 3,988,799 | 417,545 |
| Reuse | 9,049 | 10,519 | 17,604,653 | 418,461 |

Ordered export SHA-256 values frozen before each candidate comparison
appear below, in balanced, skewed and reuse order. The private
`*-inputs.json` files include the corresponding decision and restore
roots.

```text
da6fbdad911afbb0f18a3fdebdf53ab173b63175dd8b3ebb024d9a7154b4bbd6
378bea0cbe2b16761da94cf9fdc337d2073beb0740962e9147f394bea34bc5b0
a3683d57ccbc86c9d8a029f43f6a65d7f345f16137366a0fe27a0dc5d206976d
```

#### First discovery image

**Neither installed layout meets the format-6 size objective on any
sample.** The main cost is storing each re-attestation across multiple
tables. Sharing the results and even all executable code did not remove
that cost. Each arm reproduced the frozen ordered export, decisions and
restore roots. The two arms also agreed on the review, lookup and
learner digests, including the next update. All events were reusable.
Source checks at the end of each case matched the original pins.

Allocated bytes below include a single 8,192-byte commit marker.
`D6` is the format-6 archive and lineage. `D10` is the independent
discovery image described above. Hybrid means SQLite plus sharded
Parquet. The new-evidence allowance `E` is zero because there is no
independently attributable increment on these fixtures. The raw and
adjusted ratios are therefore identical. These diagnostic results
cannot qualify the [full retention test](contracts/measurement.md#format-6-comparison).

| Case | D6 bytes | D10 bytes | D6/event | D10/event | D10/D6 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Balanced SQLite | 8,237,056 | 13,840,384 | 4,022.0 | 6,758.0 | 1.680 |
| Balanced hybrid | 8,237,056 | 11,796,480 | 4,022.0 | 5,760.0 | 1.432 |
| Skewed SQLite | 8,228,864 | 13,910,016 | 4,018.0 | 6,792.0 | 1.690 |
| Skewed hybrid | 8,228,864 | 11,886,592 | 4,018.0 | 5,804.0 | 1.444 |
| Reuse SQLite | 13,856,768 | 34,316,288 | 1,531.3 | 3,792.3 | 2.477 |
| Reuse hybrid | 13,856,768 | 33,067,008 | 1,531.3 | 3,654.2 | 2.386 |

The hybrid's first eight shards used 524,288 allocated bytes on
each short cut, for 511,550 and 510,337 logical bytes. Its 36 shards
on reuse used 2,318,336 allocated bytes for 2,260,363 logical bytes.
The second save doubled those shard counts and allocations. The
`dbstat` table and index totals reconciled to each SQLite file's
logical length. On reuse, the SQLite-only first checkpoint occupied
34,308,096 allocated bytes for 34,304,000 logical bytes. The extra
4,096 bytes stay charged as a filesystem residual.

#### Marginal cost of another occurrence

The difference between balanced and reuse adds 7,001 events and
8,138 exact template keys. Source growth is 5,619,712 bytes. SQLite
growth is 20,475,904 bytes and hybrid growth is 21,270,528 bytes.
That is **803 versus 2,925 and 3,038 bytes per additional event**.
The hybrid's first-image saving shrinks from 14.8% to 3.6% as reuse
rises. Even without fixed learner and recovery copies, both slopes
are more than 3.6 times the source slope.

| Additional bytes/event including indexes | SQLite | Hybrid |
| --- | ---: | ---: |
| Fitted proposals | 507.2 | 507.2 |
| Origin summaries | 397.8 | 397.8 |
| Selection history | 239.3 | 239.3 |
| Attestation links | 470.4 | 470.4 |
| Historical audits and order | 566.9 | 566.9 |
| Evidence occurrences | 338.7 | 332.9 |
| Evidence blocks | 138.1 | 1.2 |
| External shards | 0.0 | 256.3 |
| Exact template membership | 265.6 | 265.6 |
| Shared object dictionary | 0.0 | 0.0 |
| Remaining pages and allocation residual | 0.6 | 0.6 |

Rounded rows may differ slightly from totals. The first five groups
account for 2,182 bytes per additional event. The dictionary did
exactly what was intended. Its allocation stayed at 4,509,696 bytes
on SQLite and 2,240,512 bytes on hybrid while additional attempts
accumulated. On reuse the four origin and link tables plus audits and
order alone take 19,755,008 bytes in **each** arm. Even removing their
entire cost, which would lose indispensable information, would leave
the SQLite arm 704,512 bytes over the source.

**Next design to test.** Give an imported occurrence one owner for
its ordinal, origin and recipient relationship. Join the active view
to that record by compact local keys and reconstruct stable public
identities at the reader boundary. Today the same relationship
appears in the occurrence, proposal, selection, origin, audit and
link tables. Test removing duplicate fields and indexes together.
Preserve per-origin withdrawals, exact ordered history, comparison
owners and independent recovery. Also compare a single physical key
for exact template membership against the current row plus unique
index. Keep reporting exact for this comparison. Changing compression
alone cannot reach the goal. Re-run the matched operations before
choosing a new physical layout.

#### Whole-run allocation and peaks

Allocated bytes include both recovery copies after the second save.
The installed total contains rollback and recovery. The stage remains
separate. The source stays untouched. The first save is the installed
migration checkpoint.

| Case | Retained stage | First installed | After second save | Of which rollback | Of which recovery |
| --- | ---: | ---: | ---: | ---: | ---: |
| Balanced SQLite | 17,780,736 | 43,544,576 | 61,313,024 | 11,751,424 | 34,840,576 |
| Balanced hybrid | 15,736,832 | 38,932,480 | 54,657,024 | 11,751,424 | 30,752,768 |
| Skewed SQLite | 17,899,520 | 43,724,800 | 61,562,880 | 11,743,232 | 34,979,840 |
| Skewed hybrid | 15,876,096 | 39,153,664 | 54,968,320 | 11,743,232 | 30,932,992 |
| Reuse SQLite | 38,256,640 | 90,116,096 | 128,356,352 | 17,371,136 | 75,788,288 |
| Reuse hybrid | 37,019,648 | 85,307,392 | 122,302,464 | 17,371,136 | 73,293,824 |

Each peak in MiB below is the largest simultaneous sampled allocation
in that phase minus the **same** initial allocation before preview on
the one local device. No phases are added. Replay includes the later
look-ahead check. The sample gaps show why these are lower bounds.
The sampler counted up to 393,216 bytes of unlinked files in use.

| Case | Preview | Install | Reopen | Reads | Save | Replay | Largest gap ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Balanced SQLite | 38.33 | 69.93 | 58.56 | 58.75 | 78.79 | 88.51 | 96 |
| Balanced hybrid | 31.96 | 61.80 | 55.72 | 52.42 | 70.15 | 69.69 | 113 |
| Skewed SQLite | 38.57 | 71.98 | 72.10 | 59.03 | 79.14 | 88.93 | 109 |
| Skewed hybrid | 32.27 | 61.45 | 59.30 | 52.74 | 67.56 | 77.63 | 92 |
| Reuse SQLite | 92.82 | 155.13 | 155.25 | 122.72 | 162.29 | 190.96 | 118 |
| Reuse hybrid | 83.72 | 143.46 | 142.74 | 116.92 | 154.93 | 181.15 | 173 |

#### Time and scale sensitivity

These single observations in seconds are for context. SQLite ran
first on each input. They are subject to filesystem cache, process
startup, sampling overhead and neighbor effects. Reopen follows
the independent verification during installation. Review includes
enumeration, input resolution and hashing across the whole cut.

| Case | Preview | Install | Reopen | Review | Save |
| --- | ---: | ---: | ---: | ---: | ---: |
| Balanced SQLite | 30.229 | 7.821 | 0.428 | 1.050 | 0.274 |
| Balanced hybrid | 34.525 | 9.133 | 0.584 | 9.099 | 0.287 |
| Skewed SQLite | 32.806 | 8.088 | 0.427 | 1.201 | 0.341 |
| Skewed hybrid | 30.877 | 8.075 | 0.546 | 8.090 | 0.261 |
| Reuse SQLite | 129.826 | 9.752 | 0.898 | 5.496 | 1.043 |
| Reuse hybrid | 144.158 | 10.900 | 1.112 | 37.140 | 1.000 |

At 29,970,545 events, **if** the reuse averages held, one discovery
image would be 105.9 GiB for SQLite or 102.0 GiB for hybrid. Using
the skewed averages gives 189.6 and 162.0 GiB. Similarly, straight
multiplication of the reuse peak through save gives 525 and 501 GiB.
These are sensitivities only. They multiply fixed costs, miss some
transients and assume unchanged sharing, index depth and concurrency.
They give no lower or upper workstation bound. Even the fastest
observed single-worker preview per event would imply roughly 119 hours
at full scale without any speedup. No late-work rate, full transfer
or multi-worker scaling evidence supports a completion estimate.

Keep the full migration on hold. Before a workstation decision, measure
a smaller relational representation on the 401,000-event stress fixture
and real closed cuts across generations and fan-out. Include rollback,
actual device peaks, a new trained checkpoint and the intended growth
horizon. Revisit the time projection with the operator before committing
to a multi-day or unsupported run.

### Direct references and exact template keys

The installed CPU wheel `cde49ac2` repeated the [same three
sources](#sizing-installed-format-6-samples), without an intermediate
save. Each layout agreed with the independent input order and the other
layout's complete work and next update. These are measurements of
synthetic shapes. The inputs contain 1,069 results, 596 programs and
no unreachable or missing dependencies. Keep the production layout open.

**First discovery image**, allocated bytes. The columns include indexes,
commit and required external files once. Gross and adjusted are equal.
The allowance for new scientific evidence is zero.

| Cut | Format 6 | SQLite | Ratio | SQLite with Parquet | Ratio |
| --- | ---: | ---: | ---: | ---: | ---: |
| Balanced, 2,048 | 8,237,056 | 10,014,720 | 1.216 | 7,979,008 | 0.969 |
| Skewed, 2,048 | 8,228,864 | 10,108,928 | 1.228 | 8,097,792 | 0.984 |
| Reuse, 9,049 | 13,856,768 | 15,265,792 | 1.102 | 14,065,664 | 1.015 |

On reuse, `61e237aa` took 34,316,288 and 33,067,008 bytes. Resolving
originals from ordered occurrences and storing exact template keys
once at `89f46453` cut these to 16,941,056 and 15,745,024. SQLite
proposal keys then shrank from 2,863,104 to 1,617,920 bytes by using a
local evaluation reference. The occurrence table and indexes fell from
3,788,800 to 3,354,624. Including all related tables, the two final
images were 55.5% and 57.5% smaller than the earlier candidates.
Neither reached format 6 on this mix. The hybrid missed by 208,896 bytes.

The extra 7,001 occurrences from balanced to reuse added **802.7**
bytes each in format 6, **750.0** in SQLite and **869.4** with Parquet,
including the associated growth in exact templates. Early compact
SQLite was 2,924.7 bytes and the first normalized version was 936.1.
The lower SQLite growth is encouraging. The hybrid has a smaller fixed
cost on these shapes. Neither two-point slope estimates the effect of
changing the number of distinct results, layout frequency, free pages,
unsupported histories or long payloads. Do not extrapolate either to
workstation capacity.

**Whole trees and sampled peaks.** Installed bytes after the next save
include rollback, both independent recovery copies and working files.
The stage remains separate. Extra MiB start at the pre-preview allocation.
Conversion includes initial preview, install, restored checks and reads.
Save and replay are each relative to the same initial allocation.
Do not sum peaks from different phases.

| Cut | Stage bytes | Installed bytes after save | Conversion MiB | Save MiB | Through replay MiB |
| --- | ---: | ---: | ---: | ---: | ---: |
| Balanced SQLite | 13,959,168 | 49,836,032 | 57.16 | 64.20 | 69.84 |
| Balanced hybrid | 11,923,456 | 43,208,704 | 45.79 | 55.66 | 57.52 |
| Skewed SQLite | 14,098,432 | 50,159,616 | 57.48 | 61.38 | 67.71 |
| Skewed hybrid | 12,091,392 | 43,606,016 | 46.98 | 55.21 | 57.55 |
| Reuse SQLite | 19,210,240 | 71,208,960 | 82.62 | 89.55 | 98.20 |
| Reuse hybrid | 18,022,400 | 65,302,528 | 71.09 | 82.82 | 86.03 |

For reuse, both installed totals include 17,371,136 bytes of rollback.
The two recovery discovery images are 15,368,192 and 15,265,792 bytes
for SQLite or 14,172,160 and 14,065,664 for hybrid. Learners bring
their recovery allocations to 37,691,392 or 35,295,232. No recovery
files were unassigned on either cut. Working files including sidecars
cost 15,650,816 or 12,132,352 bytes. A reader pinned to an older
generation adds only the physical files missing from the inventory.
A hard link does not buy independent recovery.

The sampler saw open unlinked files up to 249,856 bytes and gaps up
to 181 ms. The free-space drop reached 98.23 and 86.59 MiB for reuse.
The filesystem is shared and neither sampled bound is a guaranteed
maximum. Full cost through the next save remains unqualified. See the
[recovery comparison](recovery.md#five-saves-after-direct-import)
for the effect of range sharing.

#### Recheck after the query correction

The [review query fix](import.md#correcting-the-full-review-scan) at
`5ecdaf38` repeated the 9,049-event case without a schema change.
SQLite used 15,261,696 allocated bytes, down one 4 KiB allocation.
The hybrid image stayed at 14,065,664 bytes. The source remained
13,856,768 bytes. The first SQLite sample had one allocation beyond
the logical image length. Treat this difference as filesystem variation.
After the next save, installed totals were 71,204,864 and 65,306,624
bytes. Extra allocation peaked at 89.32 and 79.46 MiB through that
save and 99.36 and 83.84 MiB through replay. The storage decision is
unchanged.

#### Large source preflight

The repeated source at `cde49ac2` authenticated 401,000 events, 64
representatives, 64 results and 64 programs, including 4,820 occurrences
with unavailable rewrite history. The archive and lineage occupied
223,477,760 and 151,552 bytes. The independent graph found no unreachable
objects. The source is the [controlled synthetic fixture](import.md#source).

The read-only SQLite estimate on the local volume found 4,134,068,224
bytes free and reserved 413,406,823. Its available conversion budget
at six copies was only 1,443 bytes per event after fixed costs.
The simple dry-write model still projected a 32,311,469,152-byte
central image. That scenario counts long repeated positions very
conservatively and substantially overstates costs on smaller normalized
fixtures. The estimate marked both conversion and next save **unknown**.
It neither proves a disk failure nor establishes a safe upper bound.

Only the source and preflight were run at that scale. No 401,000-event
installation was attempted on the shared volume. Neither the measured
9,049-event cut nor this estimate qualifies the missing two installations
or the held-out workstation cuts. Use a separate volume with enough
measured space for temporary growth and both recovery sets before
attempting the larger direct comparison.

#### Long-position cuts

Two small [installed comparisons](quickstart.md#compare-long-histories-on-cpu)
used the same 64 signed, 5,000-position results as the large control.
SQLite ran first at 64 events, Parquet first at 640. Each arm imported
directly, installed its own save, reopened it, exported and reviewed
history, published again and matched the other arm's replay and next
learner step. The temporary control hashes full rows before dropping the
position array from its private SQL ranking index. Its files never
supply either candidate. Local tests compared the resulting pins with
the ordinary expanded importer on 65 repeated events and separately on
five events with one missing original.

| Allocated first discovery image | 64 events | 640 events | Additional bytes per event |
| --- | ---: | ---: | ---: |
| Compact SQLite | 1,112 KiB | 1,500 KiB | 690 |
| SQLite with sharded Parquet | 996 KiB | 1,396 KiB | 711 |

Format 6 grew by 548 bytes per additional event. Installed bytes
including rollback and both saves grew by 2,617 and 2,510 bytes per event
respectively. The first-image advantage of the hybrid fell from 116 to
104 KiB. Shard and page allocation boundaries matter on these small
cuts. Do not extrapolate the percentage savings.

As a sensitivity check, extending only the first-image slopes to 401,000
events gives about 265 and 273 MiB against a measured 213 MiB format-6
source. Both would miss the raw storage goal. Block boundaries, different
history availability and the exceptionally high reuse make this a poor
predictor of the full comparison. The combined two-cut run took 103 s
including setup and independent checks. Multiplying that blended cost
by 401,000 / 704 gives 16 hours, with fixed setup charged repeatedly.
This illustrates the risk of a long study. It does not estimate migration
time or bound peak storage.

These are development observations with the native wheel at `fc0fe4cf`.
The subsequent changes record control peak separately, carry the
independent rank digest through the summary and reject redirected pages.
The small runs recorded process visibility gaps for child file descriptors.
##### Installed wheel on a separate CPU runner

The [isolated comparison](https://github.com/grugnog/oeis-learn/actions/runs/52165329358/job/161308231365)
used `56ffad52`, the test merge of `ad442170` for PR #91. The
[commands](quickstart.md#compare-long-histories-on-cpu) use one worker,
128 rows per group and two groups per shard. A fresh directory held
each source and the sorter scratch. Both layouts read the same stopped
source. The order was SQLite first, Parquet first, SQLite first. The
independent decisions, ordered export and review queue, learner state,
donors, replay and next update matched. All 64 results were distinct
at the first cut. The next cuts repeated them 10 and 32 times each.
These cuts contained no missing histories.

Gross allocated KiB, with zero deductions for extra evidence. Format 6
includes archive and lineage. The first discovery image includes the
marker, indexes and required shards. The next column counts only the
newest discovery image after saving. The installed totals include all
retained checkpoints, working files and rollback. The sealed stage
remains separate.

| Events | Layout | Format 6 | First image | Next image | First installed | After save | Recovery in after-save total | Stage |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | SQLite | 2,732 | 1,116 | 1,220 | 12,064 | 17,016 | 9,224 | 4,616 |
| 64 | Hybrid | 2,732 | 996 | 1,100 | 11,804 | 16,636 | 8,984 | 4,496 |
| 640 | SQLite | 3,040 | 1,500 | 1,604 | 13,140 | 18,476 | 9,992 | 5,000 |
| 640 | Hybrid | 3,040 | 1,392 | 1,496 | 12,812 | 18,040 | 9,776 | 4,892 |
| 2,048 | SQLite | 3,780 | 2,436 | 2,540 | 15,752 | 22,024 | 11,864 | 5,936 |
| 2,048 | Hybrid | 3,780 | 2,384 | 2,488 | 15,296 | 21,516 | 11,760 | 5,884 |

At 2,048 events the gross and adjusted ratios were 0.644 for SQLite
and 0.631 for the hybrid. The hybrid used one, three and eight shards.
Its first-image advantage narrowed from 120 to 108 to 52 KiB.
Compact encoding saves space on the 64 long position lists. Repeated
events already share those lists in format 6, so the saving does not
compound with each new event.

| Interval | Format 6 | First SQLite image | First hybrid image | Installed SQLite after save | Installed hybrid after save |
| --- | ---: | ---: | ---: | ---: | ---: |
| 64 to 640 | 547.6 | 682.7 | 704.0 | 2,595.6 | 2,496.0 |
| 640 to 2,048 | 538.2 | 680.7 | 721.5 | 2,580.4 | 2,528.0 |

The larger interval adds about 143 bytes per event over format 6 in
SQLite and 183 in the hybrid. Investigate costs shared by both layouts,
especially occurrence indexes and publication links, before tuning the
compression of the long arrays. These intervals measure total growth.
They cannot by themselves attribute it to particular tables.

Simultaneous additional MiB relative to the initial allocation before
preview, including the retained stage. Conversion includes install,
reopen and reads. Through replay is the maximum observed over all
phases. Child process visibility was incomplete during installation,
and also during replay for the 64-event hybrid. Gaps between samples
reached 61 ms. All peaks are lower bounds.

| Events | Layout | Conversion | Next save | Through replay |
| ---: | --- | ---: | ---: | ---: |
| 64 | SQLite | 16.55 | 24.48 | 24.48 |
| 64 | Hybrid | 16.81 | 23.99 | 23.99 |
| 640 | SQLite | 17.98 | 22.93 | 24.16 |
| 640 | Hybrid | 18.61 | 22.40 | 22.40 |
| 2,048 | SQLite | 23.50 | 27.32 | 27.32 |
| 2,048 | Hybrid | 21.04 | 26.76 | 26.76 |

##### Implications for a longer comparison

The three complete comparisons took 20.0, 48.8 and 118.2 seconds on
the same hosted runner. The independent control used 0.91, 4.63 and
13.81 seconds and peaked at 3.61, 18.18 and 54.04 MiB of additional
scratch. This private SQL work ended before each measured install.
Keep its peak separate from the candidate peaks.

Extend each adjacent interval linearly, keeping its intercept. The
40,100-event diagnostic would take about 33–34 minutes with roughly
1 GiB of control scratch. The full 401,000-event diagnostic would take
about 5.5–5.6 hours with about 10 GiB of control scratch. This last
requirement alone exceeds the original workspace's free space. Allow
separate headroom for inputs, other transient allocations and reserve.
The first images would be about 261–262 MiB and 270–277 MiB against the
measured 213 MiB format-6 source, raising a substantial SC-002 risk.

These ranges show sensitivity to the choice of interval. They do not
establish statistical precision or predict workstation migration time.
Each size ran once. Larger fixtures introduce missing histories, the
working set changes, and the sampled device peaks were non-monotonic.
Do not use the retained slopes to approve a device. Keep T127 open for
both large installations and representative held-out inputs.

#### Cost of a repeated event

T189 repeated the [three small cases](quickstart.md#compare-long-histories-on-cpu)
on a [separate CPU runner](https://github.com/grugnog/oeis-learn/actions/runs/52168824773/job/161319362457).
All six first images matched the earlier allocation exactly. The page
counts below come from the decoded first image. Subtract the 640-event
totals from the 2,048-event totals and divide by 1,408. Each index is
removed from its parent's row cost before listing it separately. The
SQLite page total includes internal and unused space on allocated pages.
The only other files in the first discovery image are the commit marker
and, for the hybrid, the required shards.

The two layouts shared 546.9 bytes of growth per event before the change.
The occurrence table accounted for 360.7 of those bytes, including 197.8
in three indexes. The proposal keys and their indexes added 174.5 and
the persisted review order added 11.6. The shared dictionary holding
the 64 long signed position lists needed no additional pages.

The [new installation](https://github.com/grugnog/oeis-learn/actions/runs/52169712854/job/161322494049)
at `b862a3e2` used the same recipe as the baseline at `199c80ab`.
These are GitHub's test merges of `6f832356` and `fbaa3939` respectively.
The source sizes, independent decisions and full work digests matched
at every cut. The new [owner link](results.md#paired-operation-checks)
saves space in every copy of the publication. The 64 original results
were all available. The separate missing-history regression removes
one original used by two events.

| Additional allocated bytes per event, 640 to 2,048 | Prior SQLite | New SQLite | Prior hybrid | New hybrid |
| --- | ---: | ---: | ---: | ---: |
| Occurrence rows without indexes | 162.9 | 87.3 | 162.9 | 84.4 |
| Audit ID index | 75.6 | 43.6 | 75.6 | 43.6 |
| Recipient route index | 93.1 | 20.4 | 93.1 | 20.4 |
| Status and entry index | 29.1 | 0 | 29.1 | 0 |
| Proposal keys with unchanged indexes | 174.5 | 174.5 | 174.5 | 174.5 |
| New proposal owner index | 0 | 11.6 | 0 | 11.6 |
| Persisted review order | 11.6 | 11.6 | 11.6 | 11.6 |
| SQLite blocks | 133.8 | 133.8 | 0 | 0 |
| Parquet shards | 0 | 0 | 174.5 | 174.5 |
| **First discovery image** | **680.7** | **482.9** | **721.5** | **520.7** |
| **Format 6** | **538.2** | **538.2** | **538.2** | **538.2** |
| Whole installation after next save | 2,580.4 | 1,986.9 | 2,528.0 | 1,925.8 |

Values round separately. The representative index, profile pages and
marker did not grow. The free list was empty. SQLite stores a selection
reference on each event while Parquet stores selections in the shards.
The new event tables differed by one allocated page at 2,048 events.
The full allocation after saving includes two independent checkpoints,
the working database and rollback. On this interval it grew 23.0% more
slowly with SQLite and 23.8% more slowly with the hybrid.

The earlier 64 to 640 interval gave 490.7 and 512.0 bytes per new
event against 547.6 in format 6. Over 64 to 2,048 events, SQLite fell
from 681.3 to 485.2 and the hybrid from 716.4 to 518.2 against 540.9.
The hybrid held the smaller total at 2,048 events by 56 KiB, down from
120 KiB at 64. SQLite grew more slowly in both intervals.

Allocated sizes below use **KiB** except the last two columns, which
show the additional peak in **MiB** above the initial allocation. The
first and next images each include a single discovery publication. The
recovery column is part of the after-save total. The sealed stage is
separate. No allowance was deducted for additional evidence.

| Events | Layout | Format 6 | First image | Next image | Installed | After save | Recovery | Stage | Conversion peak | Save peak |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | SQLite | 2,732 | 1,096 | 1,200 | 12,024 | 16,948 | 9,184 | 4,596 | 17.37 | 24.39 |
| 64 | Hybrid | 2,732 | 976 | 1,080 | 11,764 | 16,568 | 8,944 | 4,476 | 16.11 | 23.91 |
| 640 | SQLite | 3,040 | 1,372 | 1,476 | 12,884 | 18,084 | 9,736 | 4,872 | 18.63 | 25.77 |
| 640 | Hybrid | 3,040 | 1,264 | 1,368 | 12,556 | 17,648 | 9,520 | 4,764 | 17.98 | 25.24 |
| 2,048 | SQLite | 3,780 | 2,036 | 2,140 | 14,952 | 20,816 | 11,064 | 5,536 | 21.94 | 29.10 |
| 2,048 | Hybrid | 3,780 | 1,980 | 2,084 | 14,488 | 20,296 | 10,952 | 5,480 | 19.75 | 27.16 |

The observed high through replay equaled the save peak in every case.
Sample gaps reached 45 ms. Visibility of open files in child processes
was incomplete during installation except for SQLite at 2,048 events.
The 640-event SQLite run also had a gap during replay. Treat these
peaks as lower bounds. The independent control peaked separately at
54.04 MiB of scratch on the largest cut.

The new complete cuts took 19.9, 49.6 and 117.5 seconds. Extending
each adjacent interval with its own intercept gives these sensitivities
for both installations together. Image estimates refer to each layout
alone. Add setup, control scratch and device headroom separately.

| Events | Elapsed time | Control scratch | First SQLite image | First hybrid image |
| ---: | ---: | ---: | ---: | ---: |
| 40,100 | 33–35 min | ~1 GiB | 19.5–19.8 MiB | 20.5–20.8 MiB |
| 401,000 | 5.4–5.8 h | ~10 GiB | 185.7–188.7 MiB | 196.7–200.1 MiB |

Both larger estimates now fall below the measured 213 MiB format-6
source at 401,000 events. The later interval leaves only 17.5 bytes
per event of headroom for the hybrid. Wider integer keys, B-tree
occupancy, missing history and a different working set can erase that
margin. The earlier baseline job on another host finished the same
three cases in 14.8, 36.4 and 89.5 seconds. Use the paired operation
checks for performance comparisons. T127 and SC-002 remain open.

#### One block of 40,100 events

The [two CPU cuts](quickstart.md#compare-long-histories-on-cpu) at
`92558c3d` repeated 64 results with 5,000 signed positions each. The
40,100-event cut includes 482 occurrences with unavailable original
rewrite history. It has two generations and no template keys. The
[work checks](results.md#one-block-of-40100-events) cover every event.
Only the position distribution probe uses a sample of 2,048 row IDs.

Use the local 2,048-event baseline for growth. Compared with the
[hosted run](https://github.com/grugnog/oeis-learn/actions/runs/52169712854/job/161322494049),
the SQLite first image had one fewer 4 KiB page in the unique
`evidence_objects(kind,digest)` index. The stored guest payload was
40,689 bytes here versus 40,656 there. The work digests also differed
between builds. Both layouts agreed within each build.

**Allocated KiB.** The source includes archive and lineage. Each
discovery image includes its own indexes, marker and required shards.
The installed totals include the working files, learner, recovery
and rollback. The sealed stage is separate. No fixed cost or extra
fact allowance was deducted.

| Events | Layout | Format 6 | First image | Next image | Installed | After save | Recovery after save | Stage |
| ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2,048 | SQLite | 3,780 | 2,032 | 2,136 | 14,948 | 20,808 | 11,060 | 5,536 |
| 2,048 | Hybrid | 3,780 | 1,980 | 2,084 | 14,488 | 20,296 | 10,952 | 5,484 |
| 40,100 | SQLite | 24,232 | 20,300 | 20,404 | 71,940 | 96,068 | 47,596 | 23,804 |
| 40,100 | Hybrid | 24,232 | 21,764 | 21,868 | 68,008 | 93,600 | 50,520 | 25,300 |

At 40,100 events the 24,232 KiB source comprises 24,084 KiB of
archive and 148 KiB of lineage. Compact SQLite uses 20,292 KiB for the
database and 8 KiB for its marker. The hybrid uses 14,868 KiB for
SQLite, 6,888 KiB for 157 shards and 8 KiB for its marker. This gives
**618.8 bytes per event** for format 6, **518.4** for compact SQLite and
**555.8** for the hybrid. Gross and adjusted first-image ratios coincide
at 0.838 and 0.898 respectively.

**Why the ranking changes.** At 2,048 events the hybrid saved 52 KiB
on the first image. At 40,100 it cost 1,464 KiB more. After the next
save, however, its working database and sidecars used 15,244 KiB
against 20,668 KiB. That 5,424 KiB saving outweighs 2,924 KiB more
for two independent recovery copies and 32 KiB more for other files.
Both kept 27,668 KiB of rollback. The hybrid therefore saved 2,468 KiB
(2.6%) overall, excluding the stage. Each checkpoint pays for its own
shards. The working database does not need a third copy.

**Growth over 38,052 additional events.** Subtract the two cuts on
this host. Indexes below are separate from row pages. The interval
includes the missing histories. It cannot isolate their cost.

| Allocated bytes per additional event | SQLite | Hybrid |
| --- | ---: | ---: |
| Proposal rows | 83.1 | 83.1 |
| Proposal indexes | 105.5 | 105.5 |
| Audit rows | 88.5 | 86.9 |
| Audit indexes | 66.5 | 66.5 |
| Review order | 13.1 | 13.1 |
| Evidence blocks and inventory in SQLite | 134.8 | 1.3 |
| External shards | 0 | 175.9 |
| Filesystem allocation beyond database pages | 0.1 | 0.1 |
| **First discovery image** | **491.6** | **532.4** |
| Format 6 | 550.4 | 550.4 |
| Installed before next save | 1,533.7 | 1,440.3 |
| Installed after next save | 2,025.3 | 1,972.7 |

The table pages reconcile with the logical images. The free lists were
empty. At 40,100 events each database image occupied one extra 4 KiB
block beyond its logical size. The shards held 6,923,723 logical bytes
in 7,053,312 allocated bytes. All are charged. The proposal and audit
tables with indexes account for 70% of compact growth and 64% of hybrid
growth. Their indexes alone add 172.0 bytes per event in either layout.
The shared objects took no more pages. The additional cost of sharding
comes mainly from the settled detail, which grew by about 177 bytes per
event including its SQLite references versus 135 for SQLite blocks.

**Peak above initial allocation.** Each figure is the high observed
in that phase or interval, in MiB. The last column is the largest gap
between samples in milliseconds. The stage stays on disk.

| Events | Layout | Conversion | Next save | Through replay | Gap (ms) |
| ---: | --- | ---: | ---: | ---: | ---: |
| 2,048 | SQLite | 21.93 | 28.72 | 28.72 | 72.4 |
| 2,048 | Hybrid | 21.16 | 26.17 | 26.17 | 78.1 |
| 40,100 | SQLite | 113.39 | 120.05 | 136.78 | 123.5 |
| 40,100 | Hybrid | 98.75 | 117.11 | 129.26 | 132.2 |

At 40,100 events both maxima occurred after saving. The replay interval
also includes opening the learner for the next update. Its high sample
included 20,404 KiB and 13,704 KiB respectively classified as residual.
These bytes count toward peak without assigning them to a specific
operation. The VM did not expose child lists in procfs. Open, unlinked
child files and short spikes may be missing. All peaks are lower bounds.

**Scale sensitivity only.** The separate control took 14.3 and 268.6 s
and peaked at 54.02 and 1,027.13 MiB of additional scratch. The driver
released that scratch before running either candidate. The two
complete cases took 125.5 and 2,114.7 s. Extending the latest interval
linearly from 40,100 to 401,000 events gives about 5.8 hours for the
whole diagnostic and 10 GiB of control scratch alone. The local volume
had 3.4 GiB free after the build. Use a larger volume with room for the
source, scratch and reserve before scheduling any larger comparison.

The same calculation gives first images of 189.0 and 204.5 MiB against
the [earlier measured source](#large-source-preflight) of 213.27 MiB.
The hybrid has only about 4% projected headroom. Its first image at
40,100 already exceeded the previous 20.5–20.8 MiB projection. Reuse,
page allocation and index depth can change again. The [subsequent
workstation comparison](results.md#reconciliation-of-the-two-workstation-reviews)
supersedes these projections for 401,000 events. Neither study establishes
the full workstation cost.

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

## Phase 15 — Sensitivity to reuse in the stopped archive

**Full-volume fit and elapsed time remain unknown.** The two workstation
reviews cover a small fraction of the [earlier census](#what-the-stopped-archive-tells-us).
The 512-event calibration covers 0.00171% of occurrences and 0.00658% of
results. The 1,724-event holdout covers 0.00575% and 0.01946%. Their
respective averages of 2.20 and 2.50 events per result fall well short
of 8.46 in the census. The [source and work checks](results.md#reconciliation-of-the-two-workstation-reviews)
explain why the two cuts within each review are correlated. The builds
also differ. Fit each pair separately.

### Retained space

The [reducer](../../scripts/storage_workstation.py) uses the increase in
allocated bytes divided by added occurrences at a constant result count.
This slope `m` includes changes to origins, templates, pages and shard
boundaries. For each measured component with `B` spread bytes, `n` events,
`r` results and assumed fixed cost `F`, assign the residual
`q = (B − F − m × n) / r` to results. Then evaluate
`F + m × 29,970,545 + q × 3,540,593`. A negative slope or residual
invalidates this scenario. The residual can still contain fixed pages.
Neither pair independently identifies a per-result cost.

Hold the 3,514,368 bytes of rollback beyond the sample source fixed.
Assume one 3,526,656-byte test learner in the stage and one in each
recovery image. The following conditional amounts are GiB (2³⁰ bytes).
Totals include the stage once, rollback once, all installed files and
one recovery at installation or two after saving. Discovery is inside
recovery. The original stopped files are already present.

| Review and layout | First discovery | Stage | Rollback | Two recoveries | Total at install | Total after save | Save growth |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 256 → 512 SQLite | 78.11 | 88.21 | 147.65 | 157.74 | 404.61 | 488.52 | 83.91 |
| 256 → 512 hybrid | 40.28 | 50.38 | 147.65 | 82.08 | 282.31 | 328.39 | 46.08 |
| 862 → 1,724 SQLite | 77.49 | 87.05 | 161.02 | 155.49 | 413.43 | 492.80 | 79.37 |
| 862 → 1,724 hybrid | 35.06 | 44.62 | 161.02 | 70.64 | 276.63 | 313.57 | 36.94 |

Keeping the observed bytes per occurrence unchanged instead gives
93.04 / 54.45 GiB for the first SQLite / hybrid discovery image from
the larger holdout. Neither projection measures the actual rollback
inventory, trained bundles, pending work, heavy fan-out or index depth.
On that cut, the largest sampled extra allocations through save were
54,001,664 / 40,366,080 bytes. Take the larger of conversion and save on
each device. Adding maxima or multiplying them to infer a safe limit
would misstate coexistence. Journals, sorts, private restores and the
next save still need peak measurements against current device reserves.

### Wall time through installation

The calibration recorded only outer preview and install wall clocks
(3.64 / 3.72 seconds on 256, 4.64 / 5.14 seconds on 512). It has no
late rate. The held-out build also recorded exclusive phases. Below,
scale each phase by the ratio of census events to sample events. The
last two columns give **total hours** under two assumptions about the
fresh-process restore inside installation. All other phases, including
authentication, templates, indexing, sealing and rollback copy, scale
with event count in both totals.

| Holdout | Evidence preparation h | Publication verification h | Stage restoration h | Total with restore fixed | Total with restore scaled |
| --- | ---: | ---: | ---: | ---: | ---: |
| 862 SQLite | 17.38 | 6.85 | 1.78 | 38.01 | 58.99 |
| 862 hybrid | 20.14 | 7.19 | 1.91 | 40.93 | 61.79 |
| 1,724 SQLite | 16.08 | 6.36 | 2.51 | 31.48 | 41.91 |
| 1,724 hybrid | 14.85 | 6.44 | 2.61 | 30.86 | 41.41 |

Commit intervals are inside preparation. A separate reopen and save
fall outside the total. Using the fastest and slowest full commits on
1,724 events while scaling the residual phases gives 35.67–55.64 h and
36.56–52.50 h respectively. The last commit may drain prefetched work.
These scenarios leave nonlinear scaling, cold caches, interruptions,
retry costs and the duration of continued training unresolved. Review
the multi-day scenarios with the operator before any full run.

To reproduce on either successful private review with the installed
CPU package, supply the path as `REVIEW` from the repository root.

```bash
python -B - "$REVIEW" <<'PY'
import json, sys, zipfile
from scripts.storage_workstation import _forecast

with zipfile.ZipFile(sys.argv[1]) as review:
    assert json.loads(review.read("status.json"))["storage_exit"] == 0
    data = json.loads(review.read("comparison/storage.json"))
assert data["matched"] and all(c["matched"] for c in data["cases"].values())
print(json.dumps(_forecast(data["cases"], samples=data["samples"]), indent=2))
PY
```

## Phase 16 — Read-only compact estimates

The sampling and coexistence rules below still apply. The page and shard
rates in this section describe the model used in the rehearsal at
`5d47f928`. [Phase 17](#phase-17--workstation-recalibration) replaces
those rates using the larger pair of cuts.

Use the same explicit layout, fresh stage name, destination and reserve
as the intended disposable preview. For example, on a stopped private
format-6 copy run

```bash
for layout in sqlite parquet
do
  oeis-learn migrate --estimate --layout "$layout" --state "$OLD" \
    --catalog "$CATALOG" --stage "$WORK/stage-$layout" \
    --destination "$WORK/new-$layout" > "$WORK/estimate-$layout.json"
done
```

The CLI takes the writer defaults of 128 rows and eight groups. The
comparison calls `migration.migrate` with 128 and two. Preview preflight
uses the same settings as its writer. Omitting the compact layout keeps
the earlier v1 estimate. Keep the reports private. Authentication of a
stopped copy can read every pinned byte. The pure `compact_scenario`
helper instead accepts counts and sizes, so an inventory-only diagnostic
can use it without opening a checkpoint or hashing the original archive.

**Read these as conditional costs.** The estimate creates no stage,
approval or expanded audit database. `scenarios.central` uses the result
count and the average sampled source length. For a fully sampled cut the
result count is exact. Otherwise use the normalized result table count,
capped at the event count. Orphans can inflate it. Missing counts and
`scenarios.upper` assume a separate result per occurrence. The upper
scenario uses the largest sampled length, twice the journal allowance,
twice the learner plus 1 MiB and four times the prompt proxy plus 1 MiB.
These are sensitivity assumptions. An unsupported upper bound stays null
even with a positive scenario margin. Only a definite shortage such as
the mandatory rollback copy exceeding space after reserve warrants
`insufficient`. Keep conversion, next save and training unqualified
until measured on representative inputs.

### Reproducing the component estimates

The [workstation rehearsal](quickstart.md#rehearse-on-the-stopped-workstation)
reports a separate `capacity` object for the output volume. Read initial
free bytes before copying the samples. Use SQLite's B-tree counts for
events and results. Use the exact saved template count or count the tree
once when the counter is absent. Unreachable rows can bias the estimate.
The rollback charge includes the current archive and learner, plus any
lineage database and compact model that the importer would copy. Earlier
checkpoints and other retained files still occupy their original space.
They already affect free space. No original asset is credited as free.

For this command, assume occupied groups of 128 except the last group.
Use the original learner and inventory lengths as proxies in both cases.
The `low_sharing` case isolates an increase to one result per event with
a second image of journal space. The fully authenticated CLI estimate
above also varies group occupancy, learner and prompt sizes. Keep these
assumptions separate. The private cut's stage and optimizer are test
assets. They cannot measure the real optimizer's converted size.

For an out-of-sample check, evaluate `compact_scenario` using each cut's
event, result and template counts and the observed allocation for the
rollback, prompts and first learner. Compare projected `after_save` with
the second installed image plus the stage. Compare the maximum projected
additional bytes up to and including `next_save` with the observed
maximum of `conversion` and `next_save` on the same device. A sample
exceeding the scenario is evidence of underestimation. A lower sampled
peak cannot prove safety.

The [two nested cuts](results.md#reconciliation-of-the-two-workstation-reviews)
at `3bea6980` held 689 results constant across 862 and 1,724 events.
Use the first installed recovery's `tables` and `indexes` from
`comparison/storage.json`. Subtract secondary indexes from owning
tables once. Separate the group directory and its index, embedded file
inventory and template keys. The remaining 4 KiB pages are

| Component | Fixed | SQLite spread / siblings | Hybrid spread / siblings |
| --- | ---: | ---: | ---: |
| Tables including schema | 58 | 645 / 1,078 | 381 / 458 |
| Secondary indexes | 53 | 176 / 239 | 155 / 197 |

For each row let the increase be D, the spread pages S and fixed pages F.
Charge F plus the rounded-up sum of D × events / 862 and
(S − F − D) × results / 689. Fixed pages cover the root pages and
schema. Cache size, fan-out, extra proof bytes, page occupancy, number of
periods and index depth can all differ. The 2,003 template keys used
23 pages. The SQLite inline group payload adds 28 pages per 862 events
and two startup pages. The [401,000-event control](results.md#reconciliation-of-the-two-workstation-reviews)
provides the larger directory measurement. Its 3,133 groups used 76
table and 11 index pages. The 1,567-file inventory used 42 pages.
Keep a root page for each tree even when empty.

Assume the lesser of the row limit and the 8 MiB group budget divided
by the sampled length, with at least one row. Actual groups use encoded
record sizes and can close earlier or reject an oversize row. The report
shows last-group rows, last-shard groups, average occupancy relative to
the requested caps and commit counts. For Parquet, PyArrow 27 with the
writer's schema and settings took 3,895 and 7,207 bytes for one and two
single-row all-null groups in memory. This gives a 583-byte file term
and 3,312-byte group term. Allocate the remaining 552,927 − 7 × 583 −
14 × 3,312 logical bytes across 1,724 events. Round each file separately
to the destination allocation unit. A partial file has its own row and
group count. Compression, page alignment and filesystem overhead remain
uncertain.

In the former bootstrap path SQLite could retain a full-image WAL during
the private copy. Treat old post-copy observations as endpoint sizes only.
The [copy experiment](convergence-migration.md#recovery-maintenance-and-repeat-work)
switched the unpublished destination to DELETE journaling before copying
and budgeted rollback of the initial bootstrap pages. Normal WAL operation
resumes afterward. Use the measured checkpoint, stage and transient space
observations for the separate installation decision.

The same real cuts used 8,192-byte markers, 98,304 bytes of working
sidecars, 81,920 bytes of other files including the inbox and cache, and
106,496 additional SQLite bytes at the second checkpoint. Working
sidecars grew another 180,224 bytes. Carry these as observed fixed
amounts. Substitute the actual head bundle length and sum every retained
rollback name. Existing source allocation is reported once per inode
and already reduces device free space. The catalog inventory length is
a proxy for each prompt projection. Neither the converted bundle nor
future training growth is known from the old save.

`bytes.image` includes indexes, template keys and group metadata.
Shards live outside that image. Count them in the resumable and sealed
copies together during preparation, then in the sealed stage and each
independent recovery. The writable image reads the recovery shards.
The backup includes a temporary learner copy. Restore includes working,
SQLite temporary and Python scratch allowances. Journal scenarios use
one or two SQLite images, sort scratch up to two. Neither a rename nor
a later retirement creates another simultaneous copy. For each physical
device, `through_save_bytes` is the maximum across conversion and the
next save. Subtract that peak and the recorded reserve once. Later
rotation and maintenance costs are separate.

### Cross-check against the earlier reviews

Substitute measured allocated prompt, rollback and learner bytes and
the recorded two-group settings to isolate the storage model. Totals
include the stage after the second save. The last column compares a
central scenario with the greater of the conversion and next-save
samples on one device, excluding later replay. Polling can miss
short-lived files. A retained cut after the save can also include files
created during replay. All amounts are bytes.

| Events | Layout | After save, projected / observed | Through save, projected / observed |
| ---: | --- | ---: | ---: |
| 256 | SQLite | 22,921,216 / 23,101,440 | 24,354,816 / 23,093,248 |
| 256 | Hybrid | 21,659,648 / 21,782,528 | 22,716,416 / 21,774,336 |
| 512 | SQLite | 26,906,624 / 26,906,624 | 28,987,392 / 30,425,088 |
| 512 | Hybrid | 23,924,736 / 24,096,768 | 25,137,152 / 24,096,768 |
| 862 | SQLite | 36,503,552 / 36,503,552 | 40,050,688 / 36,225,024 |
| 862 | Hybrid | 32,178,176 / 32,141,312 | 34,435,072 / 35,659,776 |
| 1,724 | SQLite | 50,475,008 / 50,475,008 | 58,023,936 / 54,001,664 |
| 1,724 | Hybrid | 40,349,696 / 40,374,272 | 43,139,072 / 40,366,080 |

The larger pair supplied model parameters. The smaller pair used a
different build. The central estimate missed some peaks in both reviews.
These checks support a new rehearsal only. They do not establish SC-001,
full-device fit, training duration or permission to migrate.

### Out-of-sample check on the local rehearsal

Use the same comparison on the [19,000-event fixture](results.md#phase-16--private-rehearsal).
The first pair of values includes the stage as well as the installation
after the second save. The second pair compares the modeled peak with
observed additional allocation through that save. Values are bytes.
All four runs reported some inaccessible process descriptors. The peak
samples can miss open deleted files as well as short-lived allocations.

| Events | Layout | After save, projected / observed | Through save, projected / observed |
| ---: | --- | ---: | ---: |
| 4,785 | SQLite | 72,728,576 / 42,930,176 | 94,732,288 / 46,452,736 |
| 4,785 | Hybrid | 41,144,320 / 41,144,320 | 45,064,192 / 43,245,568 |
| 5,173 | SQLite | 76,996,608 / 44,089,344 | 100,958,208 / 44,089,344 |
| 5,173 | Hybrid | 42,790,912 / 42,418,176 | 46,940,160 / 45,940,736 |

The SQLite model substantially overstates the cost of these highly
repeated admissions. The original estimate assigns much of the increase
between the two real cuts to each extra event. In this fixture, the
SQLite evidence object table grew just one 4 KiB page when 388 events
were added. The same template, origin and history diversity cannot be
assumed across archives. Keep these data as a challenge to that model.
Do not refit it to this synthetic source or select a layout on projected
space alone. Check the slopes again on the fresh workstation sample.
The hybrid's closer agreement here also gives no guaranteed upper bound.

## Phase 17 — Workstation recalibration

**Capacity remains unknown.** On the [new workstation cuts](results.md#phase-17--layout-selection-from-the-third-workstation-cut)
the old model underestimated sharded discovery by 7.4% and 12.3%.
With the revised rates and eight groups per shard, the estimated peak
through the next save is **257.17 GiB** at the reported census mix.
Changing to one result per event and doubling the journal allowance
raises it to **538.13 GiB**. The rehearsal volume had **368.75 GiB**
available after reserve. Obtain current readings and check both the
working and scratch volumes before any decision about preparation.

### Observations and model error

Use the 128-row, **two-group** comparison settings for both estimates.
Supply each cut's template count and actual allocated rollback, prompt
and learner sizes as in the [earlier cross-check](#cross-check-against-the-earlier-reviews).
Each cell lists **observed / old estimate / revised estimate** in MiB.
Discovery includes the first image, segments and commit marker. Retained
space includes the stage and installed files after the second save.
The sampled peak uses the larger of conversion and next save on one
device. Later replay can add files to the retained cut.

| Events | Layout | Discovery | Retained | Peak through save |
| ---: | --- | ---: | ---: | ---: |
| 9,061 | SQLite | 29.30 / 28.62 / 29.33 | 197.33 / 194.61 / 197.46 | 197.07 / 248.09 / 252.36 |
| 9,061 | Sharded | 18.80 / 17.40 / 19.15 | 152.36 / 146.95 / 153.42 | 152.36 / 169.68 / 177.99 |
| 18,122 | SQLite | 54.41 / 50.61 / 54.41 | 358.88 / 343.67 / 358.87 | 358.61 / 441.13 / 463.94 |
| 18,122 | Sharded | 29.12 / 25.54 / 29.02 | 250.99 / 237.82 / 250.70 | 250.73 / 268.52 / 285.06 |

The revised retained costs are within 0.7% on the **calibration** pair.
The three-image restore scratch assumption puts modeled peaks 13.7–29.4%
above these samples. Polling and denied descriptor reads can miss
transients. Reapplying the model to the earlier 256–1,724 event cuts
gives discovery errors from −4.1% to +10.6%. The 512-event SQLite and
862-event sharded peaks still exceed the central projections by 1,089,536
and 368,640 bytes respectively. Neither the central nor the stress case
establishes an upper bound.

### Reproducing the rates

In `comparison/storage.json` at `5d47f928`, both cuts have 5,077 results.
Use the first recovery's `tables` and `indexes`, subtracting owned indexes
once. Exclude template keys, group directory and its index, and the
embedded file inventory. The residual 4 KiB pages are

| Component | Fixed | SQLite spread / siblings | Sharded spread / siblings |
| --- | ---: | ---: | ---: |
| Tables including schema | 58 | 5,826 / 11,135 | 2,918 / 4,047 |
| Secondary indexes | 53 | 1,226 / 1,890 | 1,005 / 1,433 |

For each row let D be the increase, S the spread pages and F the fixed
pages. Use F plus the ceiling of
`D × events / 9,061 + (S − F − D) × results / 5,077`. This attributes
the cost of additional siblings to events. The residual can include
other effects of the same workload, including hot origins and page fill.

* The 10,525 and 21,048 template keys used 121 and 239 pages. Allow a
  root plus 238 pages per 21,048 keys. Use the larger 3,133-group
  control for the directory and 1,567 files for the inventory. Allow a
  root for each plus 75 and 41 pages respectively, with another 11
  pages per 3,133 groups for the index. Round each term up and keep
  at least one index page. SQLite adds 657 inline pages per 18,122
  events, the measured difference between 662 and five directory pages.
* The larger sharded cut stored 6,926,019 logical bytes in 71 files
  with 142 groups. After the [PyArrow file and group costs](#reproducing-the-component-estimates),
  that leaves 353.95 bytes per row, up from 308.64 on the spread cut.
  Use the larger rate and round each file up to the allocation unit,
  including the partial last shard. This projects 6,963,200 allocated
  bytes against 7,065,600 observed. Real files vary in size.
* Each shard also appears in the evidence inventory and the stage
  digest map in both `preview.json` and `migration.json`. Allow about
  218 bytes per shard in **each** report, rounded up by report. This
  accounts for 8,192 and 16,384 additional bytes per report at 36 and
  71 files. Commit markers stay at 8,192 bytes per recovery. The
  writable store reads verified recovery shards directly.

### Projecting the stopped population

The rehearsal recorded 29,970,545 events, 3,540,593 result rows,
34,837,741 template keys, 70,439,096,438 bytes to copy for rollback,
a 1,666,435,641-byte head learner and a 2,130,874,368-byte catalog
inventory. The original files already reduce free space. Charge one
new rollback copy including the original learner. Use the head length
as a proxy once in the stage and once in each independent recovery.

The two-group `forecast.*.census_mix` calculation provides a separate
check on retained bytes. The rehearsal forecast scaled the sample source
to 187.40 GiB for rollback and held each test learner at 3,526,656 bytes.
With a matching census the reducer now removes the private rollback and
test learners from each cut before fitting, then adds the original sizes
above. This changes projected retained space after saving from 537.04 to
419.89 GiB for SQLite and from 346.04 to 228.89 GiB for the hybrid.
This check scales the sampled prompt projections along with other
residuals. It excludes transient space. Earlier reports without a census
retain the original assumptions. Partial asset counts or an inconsistent
target population invalidate the calculation.

The following component scenarios use the earlier capacity model.
See [the updated sensitivity](#phase-21--revised-single-volume-sensitivity) for the
additional restore and reserve costs. For historical reproduction pass `samples.spread.population` to
[`compact_scenario`](../../src/oeis_learn/migration_capacity.py) with
`rows=128`, `block_size=4096` and the stated `shard_groups`. Use the
catalog inventory length for each prompt projection. Sum roles within
each phase on one volume and take the maximum through `next_save`.
Subtract this once from the rehearsal's 439,933,403,136 free bytes less
43,993,340,314 reserved. Figures are additional GiB. Retained totals
include the stage. A negative scenario margin signals exposure even
when the mandatory rollback alone fits.

| Layout and case | Stage | Both recoveries | Retained after save | Index | Restore | Next save | Margin through save |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite, census | 87.15 | 170.33 | 408.68 | 420.05 | 574.35 | 492.29 | −205.60 |
| Sharded, two groups, census | 41.46 | 78.91 | 215.17 | 159.34 | 257.26 | 242.35 | +111.48 |
| Sharded, eight groups, census | 41.44 | 78.89 | 215.09 | 159.30 | 257.17 | 242.27 | +111.57 |
| Sharded, eight groups, 64 rows occupied | 42.14 | 80.29 | 217.23 | 160.77 | 258.69 | 244.43 | +110.06 |
| Sharded, eight groups, low sharing | 86.22 | 168.45 | 394.22 | 455.16 | 525.86 | 538.13 | −169.38 |

At full row occupancy the eight-group projection needs 234,145 groups
in 29,269 files per copy instead of 117,073 at two groups. The last file
has a single group with 113 rows. The 27.18 GiB working image includes
6.80 GiB of indexes and 1.50 GiB of template keys. The sharded history
adds 10.72 GiB per copy at either geometry after rounding. The later
maintenance scenario reaches 326.90 GiB, leaving 41.85 GiB. Continued
training growth is unknown.

The source has 8.46 events per result against 1.78 and 3.57 measured.
The estimator flags this extrapolation. The larger cut covers only
0.0605% of events. Large rewrite histories, high fan-out, unreachable
results, pending work, compression and index depth can change the costs.
The low-sharing row sets `low_sharing=True` while keeping both asset
proxies fixed. The authenticated preflight additionally varies learner
and prompt sizes and uses sampled lengths to estimate group occupancy.
Even with full groups, changing those proxies as in its upper scenario
raises the next save to 554.70 GiB. A positive central margin cannot
settle SC-001, training duration or permission to migrate.

### Operator update after cleanup

The operator subsequently reported **894G free**. Keep the original
409.72 GiB observation and reserve above for reproducing the rehearsal.
For a single volume and the default 10% reserve the new planning
sensitivity is as follows. All table cells are GiB.

| Interpretation | Usable after reserve | Hybrid central margin | Hybrid stress margin at full groups | SQLite central margin |
| --- | ---: | ---: | ---: | ---: |
| 894 GiB | 804.60 | 547.43 | 249.90 | 230.25 |
| 894 decimal GB | 749.34 | 492.17 | 194.64 | 174.99 |

This is a report of additional headroom, independent of archive contents.
The central SQLite projection is now plausible too. The selected sharded
layout leaves roughly 317 GiB more room at the projected peak and
retains the independent history files. Use the preflight's actual volume,
free bytes, protected reserve and group occupancy in the decision. Check
the publication fingerprint and required history after cleanup. An image
build can consume space on this volume before the preflight starts.
Neither the low-sharing case nor the new free-space reading establishes
a worst-case bound or a continued-training horizon.


## Phase 21 — Revised single-volume sensitivity

The Phase 17 scenario table above predates the new independent-restore
and device-reserve accounting. For an arithmetic check, reuse only the
old **generation 48** preflight's `scenarios.central` and
`scenarios.upper` inputs. For each invoke `compact_scenario` with the
original counts, result rows, sharing choice, block size, occupancy,
geometry, learner, projection and rollback bytes. Sum co-located roles
at each phase on the same volume. The following values in GiB assume
the old inputs unchanged, before adding any previously uncharged
scoring files or observing a new allocation.

| Historical inputs | Index | Independent restore | Next save | Later maintenance |
| --- | ---: | ---: | ---: | ---: |
| Central | 175.75 | 284.35 | 242.27 | 354.53 |
| Low sharing | 522.35 | 612.83 | 554.70 | 849.94 |

The low-sharing image alone raises the illustrative reserve to at least
**143.91 GiB** on this volume. Through the following save that gives a
combined requirement of about **756.74 GiB** including reserve. A later
maintenance operation in the same stress case could require about
**993.85 GiB** including reserve. Recompute each phase and floor using
the actual source, mount arrangement and new scan. These examples
establish neither a guaranteed maximum nor a current free-space margin.
A short successful diagnostic cannot settle later training growth.
