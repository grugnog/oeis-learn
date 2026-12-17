# Workstation measurements from G84 and the private G85 restart

[Study decisions](results.md#current-coverage) · [Program checks](program-review.md#what-the-returned-programs-computed) · [Local recovery prototypes](local-research.md#what-could-shorten-recovery)

Both HIP reviews started from the same G84 checkpoint, digest
`7aef7b0f258f`, model 12,840,297, on the Radeon 8060S. Each used disposable
copies. The G85 saves from different tests are separate continuations.
Neither review changed the live selection.

| Evidence | Work performed | Limits |
| --- | --- | --- |
| `OEIS-G84-review.pdf` and first successful `review.zip` | Engine `3382cf1a1c0f`, worker benchmark `51a22885dd26`. All switches at 10M. Archive references, sampled comparisons, fixed workers, storage, repeated recovery and continuation. | Final invocation 8 h 34 min with five reused stages. Three invocations and two retries for the whole attempt. Peak extra allocation 156.1 GiB. Functional pass, one-command target missed. |
| `OEIS-G84-rehearsal.pdf`, `OEIS-G84-rehearsal-evidence.zip` and short `review.zip` | Revision `0a91af56`. One direct G84 open, 90 s training, first sealed save and verified G85 restart in 49 min 17 s. New work at 16M. | One cache state without eviction controls. No fixed-versus-automatic comparison. |

## How much of the archive was tested?

The first review checked 18,223,174 history references. Eight interruptions
had none. For behavior it tested the first 128 referenced audits by ID.
All 27 switches had targeted checks. The 406,122 historical comparison
positions exercised 24 rules in traces. The missing three were
`literal-neutral`, `factor-product` and the `strict-cost` guard.

| Scope | Audits | Identical | Agreement | Improvement | Inconclusive | Fresh / reused comparisons |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G84 history sample | 128 | 23 | 101 | 2 | 2 | 105 / 0 |
| G84 worker workload, per trial | 849 | 840 | 9 | 0 | 0 | 3 / 6 |
| Saved by that trial | 163 | 128 | 34 | 1 | 0 | 29 / 6 |
| Later short rehearsal | 3,360 | 538 | 2,800 | 18 | 4 | 2,802 / 20 |

The rows overlap. All changed pairs were checked. No rejection or numeric
disagreement occurred in these samples. The timed worker comparisons covered
only `add-zero`, `compact` and `multiply` across 30,375 positions per trial.
The later ledger retained ten 10M audits alongside 3,350 at 16M. Every
inconclusive pair kept the original. [Higher-fuel replays](program-review.md#what-the-returned-programs-computed)
explain why only one of the four later fallbacks could match the whole
catalog window at 32M. There was no control with the previous 12 rules on HIP.

## Recovery and publication

The first review verified cold or warm page residency for the private
archive, checkpoint and visible index where present. Three trials per cell
gave one matching signature across all 12 opens. Launch ends at the first
completed optimizer update. All values below are seconds. Save and pause
overlap. The stage medians are computed independently.

| Reader and cache | First update median (range) | Checkpoint selection | Restore search | Activate archive | Save | Pause |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exhaustive cold | 4,884 (4,877–4,981) | 429 | 172 | 4,244 | 228.7 | 228.7 |
| Direct cold | 1,874 (1,845–1,896) | 360 | 173 | 1,306 | 232.0 | 232.0 |
| Exhaustive warm | 4,672 (4,669–4,702) | 320 | 170 | 4,145 | 229.6 | 229.6 |
| Direct warm | 1,738 (1,730–1,741) | 295 | 173 | 1,230 | 229.7 | 229.7 |

Direct activation reused 17,570,961 index checks and walked 652,221.
The cold and warm reductions in median time to first update were 61.6%
and 62.8%. Within direct activation, JSON decoding took 557–564 s, digest
work 284–291 s and SQLite reads 248–316 s across the two medians. A
separate one-update continuation saved and reopened with a 225.5 s pause.

### First sealed training snapshot

The later rehearsal opened G84 directly in 1,747.6 s. Its private G85
opened by snapshot in 568.6 s. The first update finished at **574.2 s**,
including a 3.8 s signature check. These are different endpoints. The
seven checks covered ordered winners and ranks, statistics, six future
batches with sampler state, search state, pending stages and cursors,
generation and model version. G85 held 899,101 structures across 5,856
qualified IDs at model version 12,841,101.

| Operation | Seconds | Interpretation |
| --- | ---: | --- |
| Select checkpoint | 135.6 | Includes 105.8 loading the bundle |
| Restore search | 169.6 | Includes visible parent checks |
| Activate archive | 63.8 | 38.4 verifying the snapshot and 25.5 decoding it |
| Between activation and novelty | 163.9 | Combined loop restore and worker shutdown, split unavailable |
| Attach novelty | 34.4 | Check template membership |
| First save, total | 286.2 | Includes 182.4 capturing state, 6.1 capturing the snapshot, 41.7 writing the bundle and 54.3 sealing |

The file shrank 48.4%, from 2.98 to 1.54 GiB. Parents used 1.22 GB
(74%) and training rows 253 MB (15%) of the new file. The first seal
accounts for most of the difference from the earlier 229.7 s warm save.
Incremental seals and the separate pause were unmeasured in this rehearsal.
The initial ten-minute milestone was met once. SC-006 still needs cold
and warm results under 300 s. Even eliminating the snapshot verification
and decoding interval would leave over eight minutes to first update.

## Worker splits and queue pressure

Each of six fixed runs restored 117 pending items, submitted 1,440
proposals, completed 129 required recipient checks, 15 stateful probes
and 15 model updates, drained all queues and reopened G85. Outcomes
matched across all three pairs. There were no new IDs on this fixed stream.

| Stream | 2/16/12 proposals/s | 2/12/16 proposals/s | Median paired change | Baseline range / median | Direct p95 in ms, baseline → candidate |
| --- | ---: | ---: | ---: | ---: | ---: |
| Solver-heavy | 172.50 | 171.64 | +0.29% | 6.71% | 60.3 → 3.5 |
| Check-heavy | 263.65 | 261.57 | −1.40% | 2.12% | 88.7 → 93.1 |
| Mixed | 441.03 | 440.24 | −1.29% | 2.76% | 43.4 → 39.1 |

Rates include the final drain. Median paired changes can differ in sign
from a comparison of median rates. No gain exceeded both 3% and the
baseline range. At 2/16/12 median check occupancy ranged from 12.5%
to 14.1%. Per run, 5,747 visible hits yielded 5,125 capacity skips, 264
fan-out skips, 229 pending skips and 129 required checks. These counts
cannot establish how many skipped jobs would have succeeded. The three
streams together lasted only 5.70–5.87 s per run. No sustained congestion
window triggered the original allocation simulation.

### Short training window

The later 90 s window kept 2/16/12 workers with proposal batches of 64
and training batches of 32. It submitted 75,569 proposals (839.65/s) and
completed 804 optimizer steps (8.93/s) on 25,728 examples. Device busy
averaged 42.3% across 88 driver readings.

- Pending fast, visible and direct jobs together exceeded 96 in 78 of
  88 samples. Mean depths were 25.9, 80.6 and 1.5. Mean cross-admission
  depth was 7.91, solver depth 6.07 and stateful depth 0.32. These depths
  include assigned jobs.
- The trainer deferred proposals 53,891 times for a combined 26.85 s,
  including time polling for results. This overlaps other work. It cannot
  be subtracted from GPU time.
- Two solver fits hit the 30 s wall limit. One catalog prompt was unavailable.
  The original return omitted IDs and error text. The next rehearsal can
  retain these details. The wall limit is independent of WebAssembly fuel.

Keep 2/16/12 as the reference. The short window cannot establish a sustained
bottleneck. The [automatic worker trials](results.md#t205t207--automatic-worker-counts)
compare **settled** throughput separately from startup. The HIP comparison
remains open.

## Storage

The first 100,000 cache rows in fingerprint and identity order were all
legacy v1. Checks covered opaque bytes only. Medians over three trials per
layout follow. Space is for the sample. Recovery includes the rest of the
private state.

| SQLite layout | Allocated MB | Hits / 32 | Migration s | Scan s | Concurrent s | Replay s | Recovery s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Original | 1,463.7 | 32 | 3.78 | 1.66 | 50.18 | 10.87 | 1,886 |
| Compact | 1,388.0 | 32 | 2.79 | 1.76 | 49.89 | 10.85 | 1,862 |
| Compressed | 1,383.5 | 32 | 5.47 | 1.98 | 50.00 | 10.86 | 1,873 |
| Evict half | 731.8 | 16 | 2.46 | 0.84 | 49.94 | 10.88 | 1,867 |

Compact and compressed layouts saved 5.17% and 5.48%. Median peak extra
allocation including the private copy ranged from 127.56 to 128.24 GiB.
DuckDB was unavailable in the HIP image. The [CPU layout study](results.md#t056--cache-layout-trials)
and this sample leave the sustained cost of recomputing misses open.

Each fixed run added 163 audits. Measured extra bytes were about 3.34 GB
in active state, 425,984 in history and 7.39–7.46 MB in tests. The one-update
continuation alone added 3.30 GB of active files with zero new audits or
proposals. Publication dominates this short interval. Extrapolating that
file growth per proposal would be misleading. Retain SQLite, keep new
versioned cache writes separate and preserve existing rollback data.
