# Direct format-6 evidence experiments

## Scope and decision

Keep the format-6 archive and its producing reader. No candidate is ready
for installation. The data below measure the immutable input to ordered
publication, including the prepared proof and the occurrence indexes. An
installed save must also support live membership, learner continuation,
review, repair, historical replay and recovery. These experiments cannot
stand in for SC-002 or SC-005. No evidence allowance was taken.

The dedicated driver is isolated from training and the normal migration
command. It reads the stopped source under the producer lock. The Python
preflight checks the original checkpoint, memberships, admission order,
training seal when recorded, catalog and reporting state. The paged Rust
reader takes ownership of the archive and history after the preflight
connections close. It verifies the order independently and resolves
distinct object IDs inside a bounded page. The existing validator and
checker still reconstruct and assess events in Python. A native reader
alone does not establish native publication or its cost.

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
Use fresh output paths for `inline`, `shared`, `sqlite` and `parquet`.
Repeat the two compressed arms at 16 and 1 rows. Supply the digest from
the matching completed command to the optional aggregate check. For a
private interrupted stage, repeat the preparation command with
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

## Remaining evidence

T022 still holds training comparisons and selection. The pre-publication
store is a diagnostic copy. It lacks a complete installed generation,
all historical scoring assets, a trained next-step comparison, paired
checkpoint recovery, later activation and a measured peak through
next save. No independent credit for new facts is claimed. Preserve the
originals and leave the complete direct-install and release checks open.
