# Private checkpoint verification and recovery

## Decision

The Phase 34 private run at `4c062214` passed. It reopened generation 5
and applied another update. Keep sequential read-ahead on eligible private
images, module reuse within a scan, full verification, 64 KiB frames and
the existing two independent saves. The longest verification fell from
1,711 to 693 seconds while training continued. Foreground savings were
much smaller. No further checkpoint speed trial is needed for this review.

The operator subsequently confirmed the [stopped directory exchange](results.md#post-exchange-cleanup).
See [current commands](quickstart.md#current-command-map) for the installed save.
The private restart and study programs described below remain available
at their recorded revisions. The separate system profile and Spec 011
evaluation analysis are outside this result.

## Workstation evidence

The production reader revalidated the approved initial state, ordered
save receipts, exit, fresh restore and recomputed summaries. Each report
matched its console JSON. For Phase 34 the matching line was 329, before
the separate profile. The SHA-256 digests of the complete reports are

- `5c8f0265` — `f13be3a2ef8fac2344bb13136a157f6ecfd2733a7b24ea794530bee1d14d5c52`
- `2e569726` — `c4869eff5bf8ea2e92814eb94cb168874ef1ee518e3244ca320d123c018041dd`
- `4c062214` — `a369f8b9366f0e94b0b5cedc1cd6a39c9dfeeb2b1aca066d2a5d985911360c73`

The last run used candidate image
`75032a639e38b8c0019a2cac34c0665565afee1276e996c524f9f9c11b7eff25`.
All three used the same approved installation at `fde6f6ad`, device,
generation 1, inventory and [prior full audit](reviewed-audit.json).
The immutable prefix has 29,970,545 events in 234,725 blocks and 29,341
shards. All three reported 2 fast, 12 solver and 16 check workers before
each periodic save. Each ran a different continuation.

| Private run | `5c8f0265` | `2e569726` | `4c062214` |
| --- | ---: | ---: | ---: |
| Elapsed excluding build, s | 4,982.34 | 4,790.46 | 3,673.26 |
| Capture for generations 2, 3 and 4, s | 254.29 / 170.19 / 180.72 | 165.32 / 83.52 / 95.78 | 155.90 / 72.86 / 79.29 |
| Settlement for the same saves, s | 20.44 / 23.53 / 24.48 | 19.73 / 22.32 / 21.76 | 19.81 / 21.33 / 22.69 |
| Total foreground including settlement, s | 673.65 | 408.43 | 371.87 |
| Background verification, s | 2,534.64 | 2,671.67 | 1,578.86 |
| Training updates during verification / total | 315 / 397 | 384 / 462 | 293 / 377 |
| Updates during each background check | 91 / 177 / 47 | 126 / 191 / 67 | 109 / 91 / 93 |
| Examples | 12,704 | 14,784 | 12,064 |
| Exit selector entries / capacity | 1,776,534 / 1,835,008 | 1,776,938 / 3,670,016 | 1,776,471 / 3,670,016 |
| Fresh model version after one update | 14,723,150 | 14,723,215 | 14,723,130 |
| Cgroup reads / writes during verification, GiB | 116.88 / 110.93 | 160.46 / 130.39 | 38.98 / 92.89 |
| Exit publication, s | 561.13 | 492.90 | 518.33 |
| Fresh restore, s | 354.89 | 355.94 | 348.72 |
| Observed free space decrease / minimum free, GiB | 123.75 / 566.53 | 125.97 / 538.54 | 122.36 / 516.38 |

[Phase 33](checkpoint-followup.md) reduced foreground time by 39.4%.
Phase 34 saved another 36.55 seconds (8.9%) across the three pauses.
Exit took 25.42 seconds longer, including a SQLite backup that rose
from 29.76 to 77.85 seconds. The latest run had one synchronous exit
write, no evidence repairs and no outstanding retirement bytes.

The three background checks took 373.31, 693.48 and 512.07 seconds.
Training completed 293 of 377 updates (77.7%) during those checks.
The initial open took 461.81 seconds. The model
advanced from 14,722,752 to 14,723,129. A fresh process took 386.16
seconds including restore and advanced to 14,723,130. The run skipped
one short prompt and recorded no new solver timeouts.

Elapsed time fell 23.3% from the preceding run, with 85 fewer updates.
Verification overlaps training and a shorter check leaves less time for
concurrent work. Do not add background time to training time or interpret
these unequal runs as a throughput comparison.

### Why generation 3 matters

The first retirement compressed generation 1 into 9,887.96 MiB plus
18.09 MiB of index. The subsequent retirements reflect new work.

| Compressed data + index, MiB | Phase 33 | Phase 34 |
| --- | ---: | ---: |
| Retired generation 2 | 1,189.44 + 18.39 | 1,203.51 + 18.41 |
| Retired generation 3 | 1,373.35 + 19.11 | 1,293.28 + 19.03 |

The SQLite integrity statement at the first retirement took 419.91,
578.71 and 127.86 seconds in successive trials. The first trial's
foreign-key check took 752.31 seconds. Expansion was still in the
foreground for that build (79.45, 70.23 and 84.77 seconds).
On the Phase 33 run the ledger check spent about
419 seconds off CPU and charged more input than the image size.
Phase 34 spent under a second off CPU in that pass. Across the same
verification window, cgroup reads fell from 117.86 to 11.12 GiB.
Packing took 255.90 seconds versus 250.72 previously. Generation 3
verification fell by 1,017.49 seconds, accounting for most of the
observed 1,092.81 second reduction across all three background checks.

| Build and generation | Ledger wall / thread CPU, s | Ledger charged reads, GiB | Foreign keys wall / thread CPU, s | Foreign keys charged reads, GiB | Expansion wall / thread CPU, s |
| --- | ---: | ---: | ---: | ---: | ---: |
| Phase 33, 2 | 131.87 / 131.06 | 0.035 | 45.08 / 44.88 | 0 | 111.35 / unknown |
| Phase 33, 3 | 578.79 / 159.97 | 29.899 | 122.65 / 63.35 | 10.224 | 394.20 / unknown |
| Phase 33, 4 | 132.23 / 131.72 | 0 | 50.28 / 50.10 | 0 | 104.13 / unknown |
| Phase 34, 2 | 126.01 / 123.71 | 0.282 | 45.01 / 44.80 | 0.001 | 106.28 / 105.37 |
| Phase 34, 3 | 127.90 / 127.33 | 0 | 45.39 / 45.22 | 0 | 97.65 / 96.97 |
| Phase 34, 4 | 129.40 / 128.86 | 0 | 47.65 / 47.47 | 0 | 99.56 / 98.63 |

Read-ahead requested 15.50, 16.03 and 16.50 GiB in about 0.02 seconds
each. The issuing thread was charged zero input blocks for the hints.
Those counts cannot establish how many pages the kernel fetched. Thread
charges, cgroup I/O and requested bytes have different scopes. Cache
residency, scheduling and concurrent work can all change. This observation
supports retaining the changes without attributing the gain to either
one alone. The earlier run lacked thread counters for expansion.

## Integrity scans

T531–T532 used two private databases. The first contains a distinct
4,096-event format-6 conversion, 18,915,328 bytes. The second contains
160,000 sorted 32-byte keys encoded as hex and 160-byte payloads in a
WITHOUT ROWID table plus three shuffled traversals of the keys as 480,000
foreign-key references, seed 844. It occupies 79,519,744 bytes. Four
alternating orders per case flushed only the private file and requested
eviction with `POSIX_FADV_DONTNEED`. A second immutable connection
repeated the test warm. Read charges confirmed cold and warm conditions
on this host. Values below are medians in milliseconds on the earlier
release wheel. Cold time includes issuing any hint.

| Database and approach | Cold wall | Cold thread CPU | Warm wall | Cold MiB read |
| --- | ---: | ---: | ---: | ---: |
| Archive, standard | 1,205.6 | 215.2 | 72.9 | 18.02 |
| Archive, earlier 64 MiB SQLite cache | 1,228.6 | 184.7 | 68.9 | 17.98 |
| Archive, sequential read-ahead | 88.9 | 85.0 | 74.6 | 18.02 |
| Archive, memory mapping | 86.4 | 73.5 | 65.4 | 18.02 |
| Indexed, standard | 6,691.0 | 950.9 | 107.9 | 75.82 |
| Indexed, sequential read-ahead | 150.0 | 133.4 | 115.2 | 75.82 |

An earlier cache increase halved archive read calls but left cold waits
intact. Mapping performed well, with an undesirable process-level fault
risk if a file is truncated under a reader. Read-ahead preserved the
regular file API and full SQL checks. Across all five archive passes
including inputs, full expansion, membership and references, median cold
wall time fell from 1,866 to 763 ms. Warm medians rose from 631 to 715 ms
even though the warm integrity difference was only 1.7 ms. These small
databases fit in memory. Cold timings demonstrate a mechanism on this
filesystem, with no implied multiplier for a workstation NVMe device.

Only the private periodic verifier requests read-ahead, after authenticating
the image and imported prefix and immediately before the full ledger scan.
It issues 1 MiB hints because the kernel can truncate one large request.
It skips the hint if host or cgroup headroom is unknown or smaller than
the image. The kernel decides what to retain. Unsupported or refused hints
leave the same verification path in place. A warm image can still incur
hint overhead. The [workstation measurements](#why-generation-3-matters)
include the hint cost and concurrent reads. Keep the existing live writer cache and the
64 MiB cache for the immutable reader's subsequent reference checks.

`checkpoint_prefetch_bytes` counts requested bytes. The `prefetch` and
`expand` families separately count thread CPU nanoseconds and charged
input/output blocks, alongside `ledger`, `references` and `pack`. Multiply
Linux block counts by 512 for bytes. Compare those values with
`background_prefetch_work_ns` and `background_publication_expand_ns`.
These are elapsed intervals inside a verification and should not be
added again to the verification total. The compact profiler exports the
same numeric fields. Older exit receipts remain readable in complete
groups. Absent counters convey no measurement.

## Expansion and reuse

A compact evidence change invalidates an ordered leaf. The three
expensive leaves reconstruct bindings, offers and recipient verdicts.
The offer leaf depends on the binding leaf. Even one changed binding can
require both joins again. Membership is independently rebuilt. Nothing
in the HIP report says how much of the expansion was a lookup, decoding,
hashing, scheduling or disk wait. The new counters distinguish time on CPU
and read charges from wall time.

In the local 4,096-event archive, only three WebAssembly modules occur.
Bindings differ, and the same executable is encountered again in the
offer join and membership reconstruction. The old cache stored a separate
expanded binding for each distinct JSON spelling. Its working set was
much larger than the module dictionary.

T533 keys the existing connection-local cache by the validated object
digest and compares the actual packed bytes on every hit. An exact
binding can reuse its complete expansion. A different binding must parse
again and splice only the array of module bytes into its own token.
The first expansion records a byte range in its owned string. No
borrowed SQL buffer survives the call. Decimal spellings of the 256
possible bytes are shared. The cache still limits each scalar to 128
entries and 1 MiB of content. Offer substitutions, selector checks,
proof validation and every public row hash remain in force.

The test with 257 bindings first reproduced repeated module decoding.
Malformed bindings, a changed digest and altered bytes are refused.
Coverage includes every byte value, an empty module, multibyte Unicode
before the token, differing token lengths, repeated equal literals and
the exact decimal spelling of unrelated fields.

### Installed wheel comparison

Compared the Phase 33 wheel `36c4b7ab` and the final Phase 34 wheel
`fcb13ae7` on the same private copy. Four paired processes alternated
which version went first. Capture against the live fixture, verify a
fresh immutable backup and compare all roots with an uncached full
calculation. Repeat the same input, append one space to one binding,
then repeat again. The public evidence changed exactly on the edit.
All 32 checks matched. Each new connection starts with empty object
caches. Complete ordered leaves can survive across saves only when the
corresponding compact inputs match.

| Work on 4,096 events | Earlier median ms | Later median ms | Earlier / later module decodes |
| --- | ---: | ---: | ---: |
| Cold ledger including hints | 1,284.9 | 93.2 | — |
| First publication verification | 965.3 | 631.8 | 12,288 / 3 |
| Unchanged repeat | 112.3 | 92.6 | 0 / 0 |
| One changed binding | 639.2 | 473.6 | 12,288 / 3 |
| Repeat after change | 110.0 | 116.4 | 0 / 0 |

Publication verification includes checking inputs, membership and
references. The later expansion alone used median thread CPU of 346 ms
on the first cut and 222 ms on the changed cut. On both full and changed
checks, the revised wheel finished earlier in three of four pairs.
First verification ranged from 720–1,115 ms and 574–721 ms respectively.
The unchanged repeats have no module work to save.

### Sensitivity to reuse

One draft cached only the module. Repeating one identical binding cost
14.9 ms versus 10.9 ms on the earlier wheel. That led to retaining an
exact binding fast path. The final comparison used 8,192 rows with
384-byte pseudorandom modules, seed 728322, two process pairs in
opposite orders and eight alternating rounds per process. Each query
expanded every row and summed output lengths. Values are median thread
CPU milliseconds across 16 observations per build.

| Distinct modules | Distinct bindings | Earlier | Later |
| ---: | ---: | ---: | ---: |
| 1 | 1 | 12.1 | 11.4 |
| 32 | 32 | 13.3 | 12.3 |
| 32 | 8,192 | 72.5 | 14.7 |
| 8,192 | 8,192 | 83.3 | 69.0 |

High reuse across different bindings produced a clear reduction.
For unique modules the ranges overlapped considerably. A separate
four-pair check using shorter rows gave medians of 76.4 and 77.6 ms.
Treat unique inputs and small differences on exact repeats as
inconclusive. Local VM noise, the small working set and unknown
workstation module locality rule out extrapolating a percentage to the
394-second observation.

## Frame width and owner checks

T534 used the existing production packer in an isolated process at
`691290cc`. It captured real SQLite backup bytes from
`scripts.checkpoint_scale.trial` with 4,096 distinct format-6 events,
four periodic cuts and two updates after each. One initial update, four
worker completions, an exit save and exact generation 6 restore completed
the fixture. The six image lengths ranged from 18,767,872 to 18,927,616
bytes. These are CPU-generated databases. No workstation database file
was uploaded.

For each of four alternating orders, start each width in its own empty
directory. Pass the preceding work digest as the base to
`checkpoint_pages.archive`, with one compressor and retirement disabled.
Use the same ordered bytes for each width. Remove the private original
after packing, validate the sealed owners and materialize each image
into memory. Require exact byte equality. Count the pack, index and
manifest once via 512 × `st_blocks` on the workspace filesystem.
The local experiment changes only the process constant for a fresh
directory. Existing format 3 indexes require the original geometry.

| Measured quantity | 16 KiB | 64 KiB |
| --- | ---: | ---: |
| Initial allocated bytes | 9,363,456 | 8,626,176 |
| Five subsequent packs, compressed bytes | 766,991 | 2,059,579 |
| Five subsequent indexes, bytes | 439,052 | 109,820 |
| Five subsequent allocations, bytes | 1,314,816 | 2,273,280 |
| All six allocations, bytes | 10,678,272 | 10,899,456 |
| Initial archive including validation, ms | 908 | 749 |
| Five subsequent archives including validation, ms | 1,841 | 1,707 |
| Six separate sealed checks, ms | 102 | 113 |
| Six complete reconstructions, ms | 1,265 | 1,177 |
| Prior owner pack bytes covered by five checks | 48,036,372 | 47,543,276 |

Times are medians of per-order totals. All 48 reconstructions matched.
Both widths referenced one through five earlier packs directly. The
final indexes held 1,156 and 289 records respectively. Full owner
checks still had to hash large shared packs. File caching can change
how much physical I/O that entails.

For both widths the first pass also corrupted each index, the current
pack and each borrowed owner in turn, restoring the original bytes
between checks. The first draft of the fault injection flipped byte
zero of a prior pack. The newer image could reconstruct successfully
when that byte belonged to an obsolete frame. The corrected probe picked
a referenced offset for each owner from the actual index. Both the
full owner check and reconstruction rejected all 54 targeted corruptions
across both widths. Older images remained recoverable once the test
restored each owner.

For the two HIP trials, scale the measured compressed delta from the
4,096 stratified 64 KiB offsets to the target frame count and add the
exact full index size for the selected width. The sample describes
the change from generation 4 to 5. The real pack written at exit
covers generation 3, so it cannot validate the estimate directly.

| Projected delta including index, MiB | 8 KiB | 16 KiB | 64 KiB |
| --- | ---: | ---: | ---: |
| Earlier HIP trial | 501 | 594 | 1,307 |
| Later HIP trial | 589 | 708 | 1,532 |

**Keep 64 KiB.** The smaller frames saved 42.2% on subsequent allocations
but increased initial allocation by 8.5%. Savings across all six were
2.0%, with more index work and slower median reconstruction. SC-006
requires 30% lower peak incremental space across five real saves. These
pack totals and the two sampled deltas leave out active copies, overlap,
rollback and temporary files. They cannot satisfy that criterion. A
future change would need versioned geometry, a peak measurement, cold
owner checks, restore testing and explicit approval.

## Independent recovery and allocation

T535 first used the earlier release wheel to convert and install five
events with Parquet history. The new wheel refused to apply the earlier
approval to a different build. The source, stage and original installation
inventories stayed equal. With those trees offline, a relocated copy
reproduced inspection, four historical replays, scores and ordered record
bytes. It trained, saved and reopened generation 2. Hiding each history
replica in turn left its partner usable. Final history checks and all
offline inventories matched.

The permanent test in `tests/test_storage_boundaries.py` goes farther.
On a fresh relocated conversion, rotate periodic saves through generation 4.
On separate copies remove either generation 3 or 4's work file.
Each survivor trains and publishes generation 5 with the actual survivor
as parent. The fallback repeats the lost update. After reopening, compare
learner, optimizer, RNG, training draws and the *next* deterministic update.
Both paths agreed. Generation 1 replay, scoring and canonical weight
digests survived retirement. The weights-only file has a different name
and file hash from the optimizer bundle. Check each physical digest against
its own file. The earlier detached format-6 check matched the approved
asset list. Current tests check byte preservation without reopening it.

### What independent recovery has already covered

The workstation completed **two independent fault rehearsals** on
18,122-event cuts. The [earlier run](results.md#phase-17--layout-selection-from-the-third-workstation-cut)
used 35 shards, committed 8,960 events and resumed 9,162. The
[checker run](cleanup.md#phase-26-preparation) used nine shards,
committed 9,216 and resumed 8,906. Each hid one Parquet shard of
each replica in turn, restored generations 2 and 1, compared the
ordered roots and continuation, verified evidence, and reopened
the isolated format-6 cut. The first review ZIP has SHA-256
`651ab5fc0ef8e2bdb4d20706bf0ac19af364792e118d83b944c51507df942511`.

Six successful reports started from the same **29,970,545-event**
generation 1. The first, synchronous, fixed-worker and three automatic
trials reopened generations 2, 6, 7, 5, 5 and 5. Count each shutdown
once, excluding its duplicate per-write timing. The 23 observations
for `verify_fallback` or its background equivalent measured the
retained predecessor check during publication. Those checks ran with
both saves present. None of these reports establishes what happens on
a full-size restart after the latest save disappears.

The [optional exercise](quickstart.md#optional-full-size-loss-exercise)
converts the remaining question into a controlled comparison. After a
real update per save through generation 3, each disposable home receives
the portable inputs under `oeis-state`. Withhold the other save's work
image, learner and **all** its Parquet shards. Preserve markers and the
generation watermark. Require the intended survivor, the precise rejection
on fallback, and the reviewed imported prefix. Repeat the lost update
on the fallback. Each branch publishes 4 from its actual parent. Reopen
each in a fresh process, compare ordered support receipts, learning RNG,
weights and counters, and recheck the original generation's score and
one complete entry's replay. The workload measures recovery only.

A fresh-process CPU rehearsal passed this sequence on a five-event
installation with four replay receipts. The directory exchange and its
inverse preserved the original and installed inventories. The standalone
CLI also exchanged a copied 640-event fixture, rejected a repeat in
the same direction and restored both original paths. No workstation
directory was changed by the local tests.

### Five-save studies

Follow the [local recovery procedure](quickstart.md#local-retention-and-recovery-checks)
with `--cases recovery-1 recovery-8`. The 64-event fixtures exercise
the four layout controls in opposite orders with one and eight learner
updates per save. All four produced identical roots, step histories,
restored learner proofs and next updates within each case. All reopened
generation 6, checked generation 5, had zero unreferenced recovery
bytes and passed repeated cleanup.

| Peak above opening allocation, MiB | One update | Eight updates |
| --- | ---: | ---: |
| SQLite, standalone | 21.62 | 23.10 |
| SQLite, split | 19.92 | 21.39 |
| Parquet history, standalone | 21.21 | 22.69 |
| Parquet history, split | 19.50 | 20.98 |

For standalone Parquet history the opening allocation across source,
stage, installed tree and scratch was 30,097,408 bytes. First save peaks
were 41,140,224 and 41,766,912. The fifth saves peaked at 52,342,784 and
53,891,072. On reopening, 9,830,400 source bytes plus 4,628,480 stage
bytes plus 27,762,688 or 27,877,376 installed bytes reconcile exactly to
42,221,568 and 42,336,256. The installation already includes its own
9,830,400 rollback bytes.

These local readings are sampled allocations on tmpfs. The kernel
reported `children_unavailable`. Open, deleted files in subprocesses or
very short peaks could escape observation. The split controls use the
existing backup strategy experiment, independent of the retired frame
width study. No backup or format switch follows from these numbers.

## Whole-system profile

The [combined procedure](checkpoint-costs.md#workstation-procedure)
produced the checkpoint report above. Review the profile separately.
The second receipt measures ordinary training and independent diagnostics
on copies of the original generation. Neither advances the installation.
A failure in the first step prevents the second. Keep the validated
checkpoint receipt if an optional collector or a later pass fails.

### Measurement changes

* Sampling the entire shard and recovery inventory once a second would
  visit at least 29,341 files per tick. Keep per-second process, scheduler,
  WAL, root SQLite, device and free-space data. Separate complete logical
  byte counts for Parquet, packed frames and indexes on phase transitions
  and at roughly 60-second intervals. Report observer elapsed time. These
  sparse inventories cannot establish a physical peak.
* Reconcile a pending capture with its final generation and start time
  after shutdown. Keep settlement timestamps, verification CPU, wall and
  I/O counters, and separate exit saves. Recovery and shutdown can exceed
  30 minutes on a cold system. Report time since last progress and free
  space throughout. Keep operator interruption, free-space protection,
  evidence checks and trace-window bounds.
* Capture work counters, end backlog, SQL cost, worker flow and pending
  generation alongside coordinator and device progress. In the Python
  pass alone, record one private, monotonic-clock row for each timed
  reply released in a committed poll. The completion-to-commit delay
  includes collection and coordinator scheduling. Several rows can share
  one commit. A continuation has a nonzero input cursor. Worker service
  is elapsed time, not CPU consumption. Preserve full-window service,
  queue and delivery distributions alongside the exact maxima. Include
  completions from before-window dispatches and disclose their count.
  An anonymous work key is local to one attempt. No mapping from a
  shared slice to individual recipient cost is implied.

### Analysis after upload

1. Check both receipts, exact source and revision, worker counts,
   settings, maturity, archive size, policy, device, statuses, coverage
   and missing counters. Rebuild the portable archive offline. Describe
   failed or limited passes individually. Check continuity, conservation,
   clock boundaries, observer interference, dropped events, residuals
   and sample coverage before ranking anything.
2. Use the [Spec 006 refreshed analysis](../006-profile-whole-system/refresh.md)
   and [measurement method](../006-profile-whole-system/refresh-measurements.md).
   Exclude initial worker sizing. Report steady-state wall and active
   rates with routine pauses, and a separate sensitivity excluding
   complete pause intervals with their work. Account for startup, final
   verification, drain, exit and next restore separately. Compare like
   catalog positions, term lengths, search mix, worker allocations and
   pending pressure. Quantify within-run variability. One new run cannot
   isolate a causal regression against a different historical workload.
3. Reconcile pages, draws, proposals, fit attempts, guest calls, fuel,
   positions, comparisons, resolved recipients, eligible results, first
   solutions, actual proof uses and optimizer updates per second and per
   relevant input. Compare the [Spec 007 evaluation study](../007-optimize-discovery-throughput/qualification-costs.md)
   and [sustained selection](../007-optimize-discovery-throughput/results.md#sustained-comparison-and-selection)
   with the [Spec 008 universal evaluator](../008-expand-program-discovery/results.md#universal-evaluation-original-sources-and-worker-replay)
   and [Spec 009 coordinator study](../009-migrate-coordinator-to-rust/phase-9.md).
   The old SQL figures covered four cache namespaces per publication.
   Current claims, replies, recipient work and guest calls have different
   denominators. Compare shared components and label unmatched historical
   rates explicitly. Do not use a CPU replay speedup as a HIP prediction.
4. Trace the critical path from input selection through proposal, worker
   handoff, fitting, evaluation, qualification, learning and GPU dispatch.
   Join only events in the same pass. Stratify ordinary intervals by
   capture, verification, settlement and no-save activity. Check scheduler
   delays, queues, CPU and GPU idle gaps, backpressure, GC, cache reuse,
   WAL and physical I/O, memory pressure and temperature. Distinguish
   deferred worker completions from idle workers. Use Python and native
   stacks to explain high-service stages and tail costs. Check for
   differences in useful work before calling a slower stage a regression.
5. Use ROCm and PyTorch traces for launches, synchronization, transfer,
   kernel service, overlap and exposed gaps. Build Roofline bounds by
   actual shape, precision and direction using measured compute and
   bandwidth controls, including CPU pressure on shared memory. Separate
   ideal traffic estimates from reliable measured bytes. Calculate
   speed-of-light fractions for comparable operations, bottleneck service
   and critical-path throughput. Avoid adding concurrent work, replay
   peaks or independent trace clocks. Bound achievable whole-run gains
   with exposed time and realistic partial reductions.
6. Lead the findings with major **non-storage** regressions and new
   opportunities. Rank all supported findings by plausible impact on
   learning and throughput, confidence, complexity and risk. Document
   contrary evidence and the smallest discriminating replay. Attribute
   storage effects separately and leave evaluation tuning for Spec 011.

### Local rehearsal

The short CPU rehearsal migrated a format-6 fixture, then selected
the installed Parquet-backed generation 1. Both the ordinary and
detailed learners saved and verified independent generation 2 copies.
The original input verified unchanged. Calibration completed, and
the portable review rebuilt offline using Python in isolated mode.
All four scheduled CPU receipts were reusable without training again.
The short ordinary interval and missing host perf and py-spy limited
coverage. This was a functional check, not a rate comparison.

The first short Python measurement had queued work and zero completed slices.
A separate two-recipient regression exercised real worker replies,
transaction commits and trace readback. The review tests also cover
redaction, interval bounds, verification and SQL deltas, deferred
settlement, sparse sampling and the HIP gate. The training trace may
stop late if the first optimizer boundary after the deadline is late.
The separate ROCm marker check remains time bounded.


The follow-up at `4c062214` used the release wheel from `f6427e96`.
The package and native sources are identical. It measured a longer
Python interval on a fresh migration. The portable review contained 806
completed slices (566 fresh, 107 group and 133 check) over five reporting
intervals. Four dispatches predated the interval. The totals agreed
with both the SQL reply item count and the sum of exported interval
counts. The 832 positions illustrate why a slice count is a different
quantity. Running the command twice reused all four receipts. A changed
checkout refused that reuse during the earlier development pass.

A separate CPU container rehearsal of the three-checkpoint controller
injected delays in independent verification to exercise overlap. It
recorded 34 optimizer updates and 1,081 examples, verified the 640-event
original and checked fresh continuation and input isolation. This local
adapter used Docker with the candidate wheel and a fixture-specific
receipt. The hardware run uses Podman and the actual installation receipt.

### Local validation

All 2,042 non-HIP Python cases passed across the installed-wheel runs.
The storage build at `fcb13ae7` passed 1,932 parallel and 52 transport
cases. After adding the opt-in timing callback, the `f6427e96` wheel
passed 144 focused cases including all nine new profiler cases, 47 serial
cases including the 8,193-owner restart test, offline AMD compilation
and five interpreter cases. Counts overlap. The serial calibration test
exceeded its deadline under concurrent compilation and passed in isolation
with the original limit. Triton warned about its future floating-point
fusion default. No numerical setting changed.

The workspace passed 136 Rust tests and 29 PyO3 library tests. Shell
syntax, installed guest execution outside the checkout, reader and
native pins, both prior workstation receipts and the diff were checked.
Two hardware tests remain outside local CPU coverage. No device result,
adoption, deletion of prior state or release decision follows from this
rehearsal. Keep T082, T276 and T426 subject to their workstation evidence.
