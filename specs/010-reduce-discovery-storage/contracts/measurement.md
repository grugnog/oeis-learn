# Measurement and acceptance contract

Treat all thresholds as proposed before testing. A smaller file, a faster
microbenchmark or a statistically inconclusive run cannot authorize rollout.
Use [main at 14ddde5e](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614)
as the initial reference. Freeze exact commits, wheels, compiler, guest,
SQLite options, catalog, seeds, source manifests and machine configuration
before collecting comparison data. Keep raw private inputs off the branch.

## Define the denominator

- At each matched cut record every file's logical length and allocated bytes.
  Group by device and inode to avoid double counting hard links. Document
  extent sharing, sparse files, filesystem compression and unlinked open
  files. Use device free-space deltas on a dedicated volume to verify peaks.
  Label discrepancies and unavailable metrics explicitly.
- Include work and WAL/SHM, temporary sorts, free pages, active and parked
  obligations, immutable objects, execution and tested caches, prompts,
  requests, progress logs, models and optimizer, recovery, history, rollback,
  stage, installation and independent restore scratch. Report writes and
  reads separately from retained space. Record minimum free space.
- On stopped disposable copies inspect page size/count, freelist and table
  and index page usage with `dbstat` where supported. Otherwise report totals,
  payload lengths and separately rebuilt table estimates. Do not load a
  second SQLite library into the live process. Record sample cardinality,
  duplication, bytes per column, largest values, hot reads and fan-out.
- **Retained discovery growth** is final allocated bytes minus an identical
  empty schema cut for the active database and all necessary evidence,
  dictionaries, indexes and persistent side files, after the same drain and
  checkpoint protocol. Include remaining WAL and free pages. Report recovery,
  models, logs and disposable stores separately and also total them into
  whole-run storage. Candidate-specific dependencies count even off-device.
  Compare multiple sizes to distinguish fixed overhead from the slope.
- **Peak additional save space** is maximum allocated bytes during a save
  minus bytes present immediately before it on that arm, through verified
  retirement. Report absolute peak as well. Compare identical save generations
  and also the whole five-save window. Sample file open, truncate, sort,
  checkpoint, copy, rename, sync and unlink boundaries plus time series.
- Report bytes per attempted cursor, successful fit, distinct evaluation,
  settled recipient, imported event, applied update and active hour. Report
  new and reused work separately. A zero denominator is unavailable.
  Show both fixed-work growth and fixed-time growth at achieved throughput.

## Workload matrix

Use disjoint calibration and held-out data. Publish the generator inputs and
reference output roots before measuring a candidate. Run indexed, populated
databases as well as empty starts. Label synthetic distributions.

| Case | Fixed workload and checks |
| --- | --- |
| Legacy | Scale 10,000 → 100,000 → 1,000,000 events where space permits. The capacity fixture repeats a 40,100-event block with 39,618 eligible and 482 pending, independent occurrences, 5,000 signed positions and 64 shared layouts. Use 10 blocks for the retained-bytes gate. Include separate all-unique, capped, gapped, revoked and high-fan-out controls. This models the observed mix only. |
| Real archive | Sample early, middle, late, unusual lengths and popular entries in bounded windows of the stopped source. Test the full 29,970,545 only after both a forecast and dry run with reserves pass. Never force a reference run that would fill the disk. Report subset comparisons and the absolute full-scale result separately. |
| Live repeated and unique | 65,536 distinct successful cursors per arm. Reuse one binding across 64 entries for the repeat case. Generate distinct bindings for the unique case. Preserve the same origins, completions and order across arms. Include 40- and 5,000-pair variants, zero-hit and many-hit variants. |
| Live mixed | 65,536 cursors in fixed shuffled blocks of 16. Eight reuse eight common programs, four use distinct programs, two are fitted visible misses, two fail fit. Also run the measured workstation mix separately. Freeze actual counts and semantic roots from reference execution. |
| Screening and repair | Empty complete screen, new origin, changed catalog or allowance, visible partial matches, hidden failure, main-only, unavailable originals, retry, extension, sparse gap, quarantined rewrite and withdrawal with independent support. Test cold caches and full eviction. |
| End to end | Recover the [Spec 009 drivers and controls](../../009-migrate-coordinator-to-rust/phase-9.md) in an isolated test harness for the selected coordinator. The 99-arrival reference had 1,098 resolved recipients, 2,004 reuses, 823 eligible, three updates and zero pending. Verify counts on the pinned build first. Exercise burst and paced replay with identical opportunities and save schedule. |
| Pressure | 1,000+ recipients on one program, 8,193 suspended proposals and a large synthetic backlog scaled toward 459,838 recipients. Measure release tail, memory, active and parked work, overflow, recovery, retries and drain. Compare with the [workstation observation](../../009-migrate-coordinator-to-rust/scoping.md). |
| Recovery | Five matched saves with 95% of logical historical bytes unchanged, then a high-churn control. Include cold restore, damage, interrupted compaction, repack, later activation and moved copies. Repeat for enough save samples to time tails. |

## Isolate costs

1. Test the unchanged reference against itself. Compare compact references
   alone, raw vs shared binary, compact layouts, optional cold compression,
   narrow keys and indexed projections one at a time. Include all-unique
   data and random single-record loads. Measure requests, decoded bytes,
   cache hit rate, median and p95 load latency and CPU.
2. Compare Python and Rust using equivalent outputs and comparable SQL,
   then the combined native and compact design. Time authentication,
   ordered scan, canonical verification, checks, proof preparation, waits,
   duplicate lookup, encoding, hashing, support and band changes, insert,
   commit, WAL, indexes, seal, copy, activation and independent restore.
   Report events/s at early, middle and late cuts plus seconds per million.
3. Sweep 1, 64, 256 and 1,024 rows under the same byte cap with prepared
   inserts, multi-row statements and ordered staging joins. Vary prior
   supports per hot entry from 1 to 100 to 10,000. Compare query plans
   and visited rows. Check whether per-event time grows with prior fan-out.
   Compare 1, 2 and 4 workers if read or proof CPU warrants it. Count IPC,
   synchronization and backlog. Bound resident and temporary bytes.
4. Benchmark metadata scans, point replay, ordered page loads, donor batches,
   review, withdrawal, repair, resume and subsequent activation. Require
   zero unrelated WASM reads for metadata-only queries and page-bounded
   distinct object retrieval for batch reads. Verify index use with queries
   over large histories. Run diagnostics separately from selection timings.
5. Compare ordinary saves, immutable history replicas and optional image
   range reuse separately on real storage. Include learner, fsync, rotation,
   GC and eventual restore. Repeat the selected combination against the
   original pinned reference to catch cumulative regressions.

## Timing protocol

Use the same host, local device, thread and CPU limits, release builds,
seeds, cache state, learner opportunities and arrival trace. Run one
process tree at a time. Keep warm and cold runs separate. Include real
filesystem and workstation CPU/HIP measurements before recommending that
deployment. A memory-backed CPU fixture supports development decisions only.

- Primary window runs from first identical offered work through all replies,
  releases, updates, backlog drain, scheduled saves and final durable save.
  Charge any subsequent mandatory maintenance to the candidate. Separately
  measure cold startup, restore and time to first update.
- First collect six balanced reference/reference pairs. Select 12, 24 or 48
  balanced comparison pairs **before** examining candidate timings using
  the measured noise. Increase fixed work per run or isolate the host when
  the reference cannot resolve the margin. Pair adjacent runs, alternating
  AB and BA. Record every observation, order, build, throttle, device and
  exclusion reason. Replace an invalid pair as a pair and report both.
- For each primary metric compute paired log ratios of candidate to reference.
  Average the two order-specific means with equal weight. Resample whole
  pairs within order 10,000 times with a recorded fixed seed. Exponentiate
  the 95th percentile of resampled means for the one-sided upper bound.
  Require both order medians to pass as well. For p95 pause and restore
  metrics collect at least 100 observations per arm and resample entire
  paired run blocks, recomputing p95 on each draw. Publish sample counts.
  If order, noise or sample size prevents a decision, mark inconclusive.
- Report coordinator CPU per 1,000 resolved recipients and per 1,000
  attempts, child and whole-process CPU, peak RSS, allocations, queue
  depth, release latency, learner steps, save stalls and device utilization.
  Report absolute times even when ratios are small. Cover at least two
  routine saves plus final stop in a paced endurance run on each arm.

## Release gates

| Gate | Required result |
| --- | --- |
| SC-001 | Every measured byte categorized or explicitly residual. Actual held-out peaks fit the forecast upper bounds. Forced pressure and interruption preserve usable state. |
| SC-002 | Legacy retained discovery bytes per event ≤25% of reference on the positive-heavy fixture. Separately show the full import, installation, restore and next save fit actual devices with reserve. |
| SC-003 | Retained bytes per attempt ≤50% of reference for repeats, ≤75% mixed and ≤105% unique, including all new lookup structures. Show growth per hour and whole-state peak. |
| SC-004 | Exact deterministic parity of reconstructed evidence, independent comparison, ordered decisions, membership, credit, pending and next learner state. Under asynchronous execution compare equivalent work and order-independent roots, then replay each captured order deterministically. All damage and rollback cases pass. |
| SC-005 | Upper bound and both order medians ≤1.03 for equal-work time, ≤1.05 each for coordinator CPU per unit, p95 save pause and p95 restore. Comparable import through verified install ≤1.00. Require a strict improvement for selecting a new migration engine. Assess explicit load and memory tradeoffs before selection. |
| SC-006 | Optional backup change reduces worst peak additional save allocation by ≥30% over the five matched saves, with no higher whole-run peak, no common new failure and SC-004–005 intact. |

Publish separate go, hold or reject decisions for diagnostics, conversion,
live writes, caches and recovery. Missing representative evidence leaves
workstation adoption open. Preserve baseline operation on inconclusive
or negative results. Record remaining growth from unique evidence and
a measured disk horizon at observed throughput.
