# Phase 21 · Visible index and recipient matching

**Keep bounded lookup in Rust and keep the revision-scoped SQLite file.**
Repeated probes got cheaper on CPU. The measurements do not establish
a gain for fresh program execution or a specific change in training rate.
A probe only finds visible matches. No held-out term enters the index,
recipient selection or edit priority.

## What changes

[Matching](../../crates/oeis-core/src/matching.rs) reads a small positive
group once in ordinal order and keeps the IDs under its layout and
32-byte digest. A hit checks SQLite's connection-local data version in
place of counting and seeking members. Another writer's commit invalidates
the directory. A different path must open and check its own metadata.
The index stays read-only under the run's writer lock.

- Each reader uses the existing FIFO cache with at most 4,096 groups
  and 4 MiB of charged keys, values and overhead, plus allocator and table
  space. Fourteen readers have a combined charge limit of 56 MiB.
  There is no startup scan of members or new persistent file.
- A cold positive probe can fetch up to 256 IDs. Larger groups retain
  the two bounded seeks. Rotation, source exclusion, the 16-entry
  examination limit and the alternate layout every 64th probe are unchanged.
- Every candidate still requires exact equality of signed indices and
  values. [Catalog](../../crates/oeis-core/src/catalog.rs) now lends its
  cached prompt for that comparison. This avoids cloning up to 40 decimal
  strings for each warm recipient. An unreadable recipient is counted and
  skipped. The complete audit remains separate.

[Regression tests](../../tests/test_visible_index.py) exercise both sides
of the size cutoff, wraparound, differing continuations, metric counts,
an injected digest collision, a missing recipient and index changes.
Changing the requested path exposed a stale reader in the original code.
The final path check followed the timing runs below.

## CPU replay

Compare release builds on one pinned Xeon 8573C vCPU. R is the Phase 20
trial wheel, whose native sources at `ab1650f4` match `24b99d12`.
B changes only prompt borrowing. M adds the in-memory directory to B.
Use the same pinned Rust dependencies. Compare complete serialized
responses, including failure and truncation counters, outside the timers.

The primary component test measures wall µs per `indexed_visible` call
on a repeated stream. Use a signed 20-term prompt and 21 constant
programs. Seed 1234 selects a miss on three of ten draws, one of the ten
larger groups on five and one of the ten smaller groups on two. Sizes
range from 1 to 130. Of 12,000 probes, 8,475 select an existing group,
with 12.98 members examined per such probe. The hit rate approximates
the last HIP study. High **program** reuse deliberately isolates matching.
The fresh control varies the source and visible values on every call.

Start with a warm WASM runtime, fresh catalog reader and empty result
cache. Include first loads, scoring, serialization and reader teardown.
Alternate R/B/M and M/B/R every block and reverse the first order on
run two. Use 200 calls per block for repeated and missing groups, 100
for the large group and ten for fresh inputs. All responses agreed.

| Work per run | R, three runs | B, three runs | M, three runs | Paired wall reduction M vs R | R spread |
| --- | --- | --- | --- | ---: | ---: |
| Repeated, 12,000 | 376 / 323 / 363 | 353 / 302 / 265 | 173 / 179 / 168 | 53.75% | 14.65% |
| Fresh, 600 | 5,553 / 7,566 / 5,016 | 6,716 / 8,324 / 5,207 | 5,127 / 6,191 / 4,768 | 7.66% | 45.92% |
| 512 members, 3,000 | 461 / 436 / 402 | 480 / 381 / 354 | 381 / 305 / 308 | 23.37% | 13.63% |
| Misses, 6,000 | 114 / 108 / 124 | 110 / 101 / 111 | 132 / 118 / 134 | −9.09% | 14.06% |

On repeated inputs B alone reduced median paired wall cost by 6.54%,
inside control spread. M reduced it by 40.72% relative to B, above B's
29.08% spread. M's paired thread CPU reductions relative to R were
52.45%, 5.29%, 23.55% and −8.32% respectively. The large group never
enters the directory. Its result includes avoided prompt copies.
Misses pay an extra hash lookup and a metadata check. The miss direction
is a concern for low-hit catalogs. Fresh inputs dominate real training,
so treat the repeated-input saving as an isolated result.

The [historical visible export](solver-downstream.md) also supplied
a correctness check. Rebuild a private index from each distinct exported
entry and visible prompt, appending synthetic suffixes solely to preserve
the split. The result had 2,442 entries and 80 index layouts. Use the
verified bindings in the first Phase 17 reference order. All three arms
returned identical bytes on **339 incoming and 604 archived** programs,
including 14 alternate-layout probes. Only one hit another recipient.
This partial catalog omits almost all of the workstation's potential
recipients, so it cannot measure the live hit rate or audit yield.

### Sensitivity to the shared VM

The first series gave each arm a separate process on the same vCPU.
Run R/B/M, M/B/R and R/B/M. Values are wall µs per call. Output digests
agreed and process high-water RSS ranged from 284 to 286 MiB including
interpreter and stored replies. Short separate processes do not measure
the maximum cache population.

| Work per process | R | B | M |
| --- | --- | --- | --- |
| Repeated, 18,000 | 240 / 324 / 352 | 227 / 96 / 219 | 81 / 70 / 73 |
| 130 members, 5,000 | 175 / 354 / 532 | 130 / 94 / 203 | 144 / 47 / 44 |
| Misses, 5,000 | 71 / 83 / 122 | 50 / 42 / 81 | 66 / 32 / 36 |
| 512 members, 5,000 | 240 / 380 / 495 | 146 / 147 / 228 | 86 / 85 / 86 |
| Fresh, 1,800 | 4,761 / 4,988 / 4,042 | 4,179 / 3,820 / 4,836 | 2,013 / 2,318 / 1,936 |
| 800 draws among 2,500 singleton groups | 3,882 / 4,966 / 4,318 | 4,846 / 5,880 / 3,184 | 2,184 / 4,318 / 2,152 |

The control moved by a factor of three on the 130-member case. A
preliminary fixture check also saw just 93 µs per repeated control probe.
Separate processes suggested gains even on misses where M does more
work. This motivated short alternating blocks and the conservative
interpretation of fresh inputs above.

## Other directory designs

A separate Rust model used 400,000 synthetic 40-byte keys, one integer
payload per key, 1.2 million uniform probes and 359,946 misses. Reverse
the four implementations on run two. The medians below describe lookup
alone after construction, excluding SQLite, member lists, prompt checks
and WASM. Concurrent VM load varied substantially.

| Directory | Build ms | Lookup ns | Estimated table MiB |
| --- | ---: | ---: | ---: |
| Hash | 251 | 798 | 24.5 |
| Sorted vector | 166 | 1,717 | 18.3 |
| Sorted vector with 16-bit radix directory | 125 | 428 | 18.8 |
| Bloom filter and hash | 232 | 770 | 25.0 |

The four-probe 512 KiB Bloom filter passed 3,793 misses to exact lookup.
It cannot help a positive match. The radix directory was promising for
an eager shared table, but the current queries already supply the whole
visible prefix. A term trie adds build and storage costs without any
intermediate prefix queries. The radix directory alone
would replicate about 263 MiB across 14 workers before IDs. Reconsider
a shared directory if full-catalog measurements show enough remaining
probe cost to pay for construction and validation.
