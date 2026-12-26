# Stopped storage diagnostic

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
  `sampling.omitted` and `invalid_json` for gaps. Without
  dbstat the independent sample rebuild excludes indexes. Compression,
  shared extents and open deleted files require device-level reconciliation.
