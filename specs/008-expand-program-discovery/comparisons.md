# Visible index comparisons

These are archived experiments. Reproduce each run at its recorded revision.
The [driver inventory](retirement.md) identifies the final research checkout.

These are local controls for [T029–T031](tasks.md). The question is which
method resolves every **visible** match with the fewest additional executions
and acceptable CPU, memory and build cost. Compare exact sorted recipient lists
before interpreting cost. Only precomputed, definitive answers appear on this
panel. No result measures qualification throughput, proves a source end or
estimates production capacity.

## Reproduce the panel

Use the CPU environment in [results.md](results.md) and private scratch space.
Run these commands from this directory. For the first command use the
historical learner from `d3454acb` with the recorded guest. Use the optimized
learner from **`d96e5498`** for the remainder while keeping these study
drivers. All references to production below describe the initial native
reader from that commit. DuckDB 2.0.1 and Polars 2.2.0 are local controls,
outside learner dependencies.

```bash
python study/probe_inputs.py "$EXPORT" "$PACK"
python -m pytest -q study/test_indexes.py
python study/index_comparison.py check "$PACK" --export "$EXPORT"
python study/index_comparison.py time "$PACK" --export "$EXPORT" --destination "$OBSERVATIONS"
```

Use an otherwise quiet machine for the final command. Its first three groups
can also run without the new learner using `--groups orders postings joins`.
Resume with identical arguments and binaries. Each selected schedule needs
its own directory. Raw per-query calls, complete receipts and timings remain
in that directory.

The [historical selection](measurements.md#cpu-probes-and-controls) reproduced
all six original packed-file SHA-256 values, pinned in
[probe_inputs.py](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/probe_inputs.py). The 128-query JSONL digest is
`a3f89d0a5020120b6b8e718c0509a515044249f0f591a01ca7efe952271e103e`.
The 64 synthetic queries precede the 64 archived non-loop queries. Archive
parents come from the previous exploration split. They supply regression
evidence only. The independent reference compares original decimal strings
at every required position after a first-value test. An entry can survive
without a value at a position that it omits. The packed grid interns each
exact value and each signed position separately. Code zero covers only an
absent value or definitive non-return. The JSONL preserves that distinction.

The input has 400,794 available prompts across 633 layouts. The 451 missing
export rows remain outside the comparison. An exact answer requires accounting
for all 400,794 rows per query, including every duplicate terminal. Sorted
row lists agree with the reference for **8,080 synthetic and 6,781 archived**
matches. The production check additionally compares original A numbers,
zero unresolved rows and the complete exclusion count.

## Methods

1. [Packed Rust controls](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/indexes.rs) use identical input arrays.
   Sort independent groups by layout and narrow value ranges in probe order.
   Compare signed ascending and descending, greedy uncovered support,
   historical endpoints and the production ordering. For compressed paths,
   compare a constant prefix directly until it branches. Try direct row checks
   after a range narrows to 1, 8 or 64 rows. Memoize every requested value
   within a query, including a failed lookup.
2. The inverted variants build postings for **every** position/value key.
   Intersect live rows with matching rows, remove the position's required
   set and restore only that intersection. Singletons sit inline. Other
   postings use sorted rows or a dense bitmap at the space crossover.
   The Roaring variant partitions longer postings by high 16 bits and
   stores low bits as arrays or 8 KiB bitmaps above 4,096 elements. This
   tests the container layout, without claiming library-specific speed.
   Compare endpoint order, known-first, adaptive order and direct checking
   at 32 or 1,024 live rows. Adaptive order recomputes remaining support
   lazily and divides by one plus the position's magnitude in bits. That
   is a cost proxy. It uses no unrevealed answers.
3. [DuckDB and Polars](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/joins.py) join the earliest historical endpoint
   of every row against the query values. A single pivot suffices for
   generating a superset. Include absent keys. Copy candidate IDs out of
   the engine and independently verify the rows in Python. Both engines
   returned 1,784,811 candidate pairs per sweep at batch sizes 1 and 64.
   This prices a bulk filter with explicit transfers and exact completion.
4. [The production path](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/ranges.py) reads the verified projection,
   writes the immutable index, opens a sealed mapping and calls the actual
   native matcher. Its build includes archive validation and decompression.
   Its lookups include Python conversion of the full decimal maps, dictionary
   resolution, JSON output and the checks on original A numbers. Packed
   timings omit those boundary costs. Use the packed production order as
   the common comparison baseline.

## Measurement protocol

The [driver](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/index_comparison.py) rotates identical queries by seeds
8, 19, 31 and 53 and alternates order within each group. Each arm starts a
new child. The first sweep tests a newly built in-process index or a new
submethod on the same index. OS page caches are uncontrolled. Subsequent
passes reuse it. Keep build, first sweep, repeated sweeps and two simultaneous
readers distinct. The packed and native reader tests split the same queries
between two threads. The database tests use one thread and report preparation,
copying, first join, repeated join and row checking separately. Replacing an
immutable snapshot requires rebuilding it.

Elapsed and process CPU nanoseconds are retained per sweep. Peak resident
memory includes the worker and its input arrays. Hardware memory traffic
is unavailable. The replay harness records preflight and per-arm cgroup
usage, competing CPU and throttle counters. It retries affected groups,
preserves raw attempts and separates uncontaminated timings. No build,
test or other comparison was scheduled concurrently with these measurements.

## Results

Study receipt `659766de12ad2e0bf6f530846e0c7aba35a823644b023c62c716776de32f7f6d`.
All 16 groups completed. Eleven groups showed more than one accounting
tick of other cgroup CPU in an arm. A single retry of each still showed
activity. No throttling or list disagreement occurred. Use only the four
order groups and postings seed 31 to compare timings. Each repeat reproduced
every method's per-query request counts, including across the eight native
checks. The native matcher agreed with the packed production order **on
every query**, including the number of newly required positions.

| Panel | Nonempty query/layout combinations | Distinct layouts hit | Empty queries | Largest result | Residual entries |
| --- | ---: | ---: | ---: | ---: | ---: |
| Synthetic | 581 | 82 | 6 | 797 | 0 |
| Archived | 530 | 70 | 0 | 763 | 0 |

All 633 exported layouts contain contiguous positions. The separate
[65,539-row test](https://github.com/grugnog/oeis-learn/blob/245386b04a1d011b78bbe9e54faa7c2d012cf84d/specs/008-expand-program-discovery/study/test_indexes.py) supplies sparse and disjoint
positions, a wide offset, duplicates, missing keys, a prefix terminal and
rows on both sides of a high-16 boundary. It passed for all packed and
database variants. The tables below describe the export, without assigning
its costs to sparse data.

### Probe order

Calls count distinct new positions per 64-query panel after the known
origin. These are requests on precomputed outputs. The study executes no
additional guest code during lookup. Times are µs per query across the
combined 128. First sweep and repeated CPU columns are medians. Individual
repeated CPU observations are in seed order. Two readers report median
elapsed time per query, including thread startup. Median single-reader
elapsed times differed from the corresponding first and repeated CPU
figures by at most 0.1 µs at the displayed precision. Packed workers
peaked at about 205 MiB including source arrays.

| Packed range order | Calls synthetic / archive | Build CPU ms | First CPU | Repeated CPU | Individual repeated CPU | Two readers |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Production | 5,552 / 5,526 | 425 | 63.8 | 42.6 | 43.3, 37.2, 41.9, 47.8 | 48.4 |
| Ascending | 12,846 / 12,769 | 424 | 73.8 | 43.4 | 44.3, 42.5, 36.8, 71.7 | 34.8 |
| Descending | 13,542 / 13,596 | 343 | 52.2 | 37.8 | 42.9, 32.7, 48.3, 32.2 | 26.7 |
| Greedy coverage | 5,835 / 5,743 | 401 | 70.5 | 40.0 | 55.2, 39.4, 38.1, 40.6 | 30.3 |
| Historical endpoint | 5,511 / 5,439 | 491 | 76.5 | 52.4 | 49.6, 41.1, 55.2, 56.1 | 31.1 |
| Endpoint, constant paths | 5,511 / 5,439 | shared | 40.4 | 34.7 | 32.6, 24.2, 36.8, 47.7 | 27.4 |
| Endpoint, direct at 1 | 5,606 / 5,441 | shared | 76.6 | 50.0 | 41.5, 41.6, 58.5, 59.9 | 40.2 |
| Endpoint, direct at 8 | 5,633 / 5,451 | shared | 71.9 | 57.6 | 68.2, 57.5, 55.1, 57.8 | 46.2 |
| Endpoint, direct at 64 | 5,635 / 5,455 | shared | 122.5 | 114.7 | 90.1, 110.3, 119.0, 125.0 | 72.0 |

The historical order breaks ties and orders remaining positions differently
from the production version. Bypassing binary search on constant paths
reduced repeated CPU on all four historical endpoint comparisons without
changing demand. Direct checks at one row slightly reduced median lookup
cost but required more positions. The larger cutovers lost on both measures.
One sweep per seed shares the same programs, so the spread describes
execution variability only.

### Inverted postings

Only seed 31 passed the timing guard. These are single observations with the
same units as above. Dense and Roaring tables took 523 and 732 ms of CPU
to construct. Their processes peaked at 246 and 242 MiB. The paired
production-order range control took 379 ms to construct and peaked at
205 MiB.

| Method | Calls synthetic / archive | First CPU | Repeated CPU | First / repeated elapsed | Two readers |
| --- | ---: | ---: | ---: | ---: | ---: |
| Production order | 5,552 / 5,526 | 47.7 | 40.2 | 47.6 / 41.1 | 38.2 |
| Dense, endpoint | 5,511 / 5,439 | 626.8 | 637.5 | 626.7 / 637.6 | 634.2 |
| Dense, known first | 5,511 / 5,439 | 704.1 | 760.4 | 704.0 / 771.6 | 684.7 |
| Dense, adaptive | 5,727 / 5,701 | 1,065.9 | 994.7 | 1,066.0 / 1,006.9 | 1,827.3 |
| Dense, direct at 32 | 5,509 / 5,438 | 649.6 | 557.8 | 649.6 / 557.8 | 473.8 |
| Dense, direct at 1,024 | 8,358 / 8,243 | 547.6 | 405.9 | 547.7 / 405.9 | 407.9 |
| Roaring, endpoint | 5,511 / 5,439 | 703.4 | 736.3 | 703.5 / 736.4 | 445.9 |
| Roaring, direct at 32 | 5,509 / 5,438 | 624.9 | 709.4 | 624.8 / 715.9 | 414.1 |
| Roaring, direct at 1,024 | 8,358 / 8,243 | 613.8 | 461.3 | 616.2 / 462.6 | 287.4 |

### Diagnostic observations excluded from selection

All native and join groups failed the timing guard twice. Across eight
attempts per method, each database configuration requested 5,898 / 5,591
additional positions on the two panels. Each production rebuild reproduced
50,026,392 bytes with SHA-256
`9fac3ae2e3509b56f9150f1be5efa512f22874c96dcbb8c162ff4c3c9fda6e02`.
The native library SHA-256 was
`b3f3d35f01682e6b60eb0405ff9b76b25a38496f6ef1f8fbcb1b329808f02c79`.

The following medians describe the flagged attempts only. They include
retries on the same seeds and **cannot establish a speed advantage**.
Observed competing CPU per database or native arm ranged from 15 to 685 ms.
The native build used 7.59 CPU seconds and mapping used 0.43 CPU seconds.
The worker peaked at 395 MiB. First and repeated sweeps took 770 and 796
CPU µs/query. Two readers consumed 1,125 CPU µs/query over 776 elapsed
µs/query. These include the Python boundary and receipt checks as described
above.

| Bulk filter | Grid prep CPU ms | Engine setup and copy CPU ms | First total CPU µs/query | Repeated join and copy CPU µs/query | Full row check CPU µs/query | Peak MiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| DuckDB, 1 | 1,149 | 941 | 20,091 | 10,250 | 12,341 | 326 |
| DuckDB, 64 | shared | shared | 12,826 | 4,133 | 7,353 | 327 |
| Polars, 1 | 1,146 | 304 | 24,503 | 11,207 | 11,257 | 329 |
| Polars, 64 | shared | shared | 15,439 | 5,959 | 7,299 | 353 |

## Interpretation

The immutable sorted ranges and endpoint-first probing resolved every
visible row. Straight numeric orders required over twice as many requests.
Bypassing range searches along constant prefixes saved work in the packed
control. The single unaffected postings comparison showed higher CPU for
each inverted variant. The database filters added transfers and required
more positions. These measurements establish no downstream fit rate,
discovery yield or net benefit for a changed live policy.
