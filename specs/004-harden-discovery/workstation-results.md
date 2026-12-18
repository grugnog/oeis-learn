# Workstation measurements from G84, private restarts and stopped maintenance

[Study decisions](results.md#current-coverage) · [Program checks](program-review.md#what-the-returned-programs-computed) · [Local recovery prototypes](local-research.md#what-could-shorten-recovery)

## Stopped maintenance review

T231 and T232 used the [pinned command](quickstart.md#stopped-maintenance)
once and returned one 40,507-byte ZIP. Its seven members passed CRC checks.
The report ended at 03:44:44 UTC on 18 December 2026 with the candidate
verified and the live selection unchanged. No early cleanup or extra operator
command was needed for this review.

| Identity | Recorded value |
| --- | --- |
| Return SHA-256 | `959e74e6e5bc579462a75976fe8a12c2ab638c4bbdd82513b876ef477369a011` |
| Source G84 | `7aef7b0f258fc319f0bdd9bc886710c960cb2ca8e703dfa0dc18079f0ace7ec4` |
| Source membership | `cc1c84d6bab040d74d4d213df388b67f67e1374c3c1858e059eaa318bc2208d0` |
| Candidate G2 | `436b1c0b2ac789aed9cd465b0afc2fd2ad8a3981f4871af8318e5a7e064b98de` |
| Build | `54dec8c45bf0350016fcb4d5e312f7e0b311fb80` |
| Image | `sha256:7d179d862fc5687d860aabc561311e7deef7a10b7ff39a2c2da7d8a8b5dca491` |

### Winner reconciliation

The G84 checkpoint matches the earlier returns. The 899,064 count in the
[combined rehearsal](results.md#t213--combined-hip-return) describes its
private G85 after discovery. This conversion started from the stopped G84.
The publication, ordered input pin and processed counts all give 898,986.
Checks used the 27 rules in `typed-rewrite/v5`, the archived guest
`dde6818c…cadc6`, 16M fuel per input and 64 MiB per side. The guest digest
matched the path-remapped build documented in the quickstart.

| Check | Reconciliation |
| --- | --- |
| Simplification | 209,187 identical executables plus 689,799 agreements across 3,086,987,535 comparison positions. Zero rejections, inconclusive comparisons, skipped checks or retry requests. |
| Qualification | 4,123,604,281 positions. 842,540 stopped at source end and 56,446 at the cap. Zero unresolved or ineligible inputs. |
| Input tiers | 4,936 with 20–99 matches, 84,897 with 100–999 and 809,153 with 1,000–10,001. Counts precede grouping. |
| Training pool | 466,456 representatives plus 432,530 merges equals 898,986 inputs. The 5,851 represented entries retain at least one winner each. |

All of the 48.11% reduction came from grouping by entry and simplified
template. The chosen binding and competing audits remain traceable. Agreement
applies to the checked inputs at these limits. It does not prove equivalence
on unseen indices or mean every removed binding had identical machine code.
The ZIP contains the totals. The HIP archive retains the individual audits.
There are no rejected or inconclusive simplifications to export from the pass.

### Training and continuation

The existing optimizer completed 14,577 updates of 32 draws. Model version
12,840,297 advanced to 12,854,874. Rounding added eight draws to the budget
of 466,456. Ordinary weighted sampling reached 167,214 distinct targets
(35.85%). It did not visit every target. On the same 1,215 tokens in the
fixed training panel, mean loss fell from 0.72483 to 0.27930 (61.47%).
This measures fit to those training targets. Generalization and discovery
rate remain unmeasured.

With the original directories unmounted, a disposable copy replayed A000004,
released one discovery page, reached version 12,854,875 and saved and reopened
G3 (`aa3d4d5ebc60`). The retained candidate stayed at G2. Reopening the copy
took 351.36 s. This tests continuity and excludes a production launch or
steady-state throughput claim.

### Elapsed time and disk

The two measured stages took 35,329 s (9 h 48 min 49 s). The timer excludes
the image build and host inventory. The largest phases were conversion
(7 h 27 min 32 s), packing history (63.4 min), source validation (35.5 min)
and sealing (13.6 min). The 12 evaluators used batches of 64. Conversion
averaged 33.48 inputs/s. The first 1,024 ran at 206.92/s and substantially
overpredicted sustained throughput. Comparison dominated worker time.
Training updates took 143.6 s, with 538.1 s to load the pool and 48.5 s to
save. The timing supports the one-day planning goal on this workload.

| Allocation scope | GiB |
| --- | ---: |
| Retained source and mounted histories | 517.39 |
| Peak sampled additional work directory | 87.86 |
| Combined peak in that scope | 605.25 |
| Compressed offline history within the work directory | 68.25 |

The additional allocation was 94.34 decimal GB against a 300–400 GB
planning goal. The combined figure excludes the catalog, unrelated tests,
old installations outside the mounted inputs and container storage. Volume
free space was 705.28 GiB at inventory, reached 579.7 GiB in the available
log and ended at 599.84 GiB. That wider movement includes other filesystem
activity. No reclaim has been measured.

### Inventory and retention

All 110 independent model files loaded and scored on HIP without the source
mounts. They represent 110 distinct checkpoint digests and 105 distinct
tensor digests. These include all 84 current generations, a separate earlier
G1 from qualification and original-run G81–G105. The two G1 receipts have
different checkpoint digests despite sharing run ID, generation and weights.
Use the checkpoint digest to keep them distinct. Locally the earlier G52
and G84 weights matched their publication and tensor digests and reproduced
the reported four-token scores within 0.000001. G84 was separately serialized
for the rehearsal, so its file bytes differ.

**Keep the original model sources.** The older run has 80 unresolved entries
under `history/original`. G1–G24 lack a valid publication identity. G25–G80
reported missing full checkpoints after the compact checks failed. The earlier
writer at `5e8be9ea` could save compact models before `886c2035` added
tensor digests to the publication. A local fixture reproduced that message
with an intact compact file and no stored
digest. The original ZIP cannot distinguish all causes. The collector now
reports both failures. A missing digest still requires independent evidence.

The inventory protected all 12 roots and identified zero immediately
reclaimable bytes. Two prior review directories account for 55.77 GiB.
Keep `oeis-state`, `oeis-state.history`, `oeis-clean-105`, `oeis-state.old`
and the new work directory. The inventory included `oeis-state.old`, but
the model exporter had no mount for it. Six image rows describe five IDs.
Shared tags, layers and container references make their sizes unsuitable
for summing.

## T233 · Approved selection

**HIP result pending.** The operator approved switching G84 to the trained
G2 above and requested a single state tree. The [one-command handoff](quickstart.md#switch-the-stopped-installation)
pins operator `3d531ab3` and reuses image `54dec8c4`. The original T232 ZIP
digest binds the approval to both checkpoints, the catalog, the training
plan, the offline manifest and the model receipts. No further conversion
or build is planned. T234 retirement needs a separate reviewed list.

### Local rehearsal

On a private copy of the 1,024-input CPU fixture, the archived operator ran
with that fixture's review digest and the installed `54dec8c4` CPU wheel.
A Podman stand-in checked the arguments and mapped the paths into three
fresh processes. Linux directory exchanges, locks, SQLite, checkpoints and
learning were real. The test did not exercise ROCm or container isolation.

| Check | CPU result |
| --- | --- |
| Rollback | Restored the original head and its history under both writer locks, then selected the verified G2 again. |
| Ordinary training | Four pages released with automatic workers. Model version 32 advanced to 33. The new G3 checkpoint starts `00a1273007f9`. |
| Fresh restart | Recovered the exact save and replayed A900000. G2 and G3 scoring files matched their checkpoint tensors and yielded finite scores. |
| Consolidation | The active history, independent weights, cold evidence, receipts and rollback trees moved under the main state. Both older test roots retained working aliases. The installed launcher selected the expected mounts and pinned image. |
| Repeat | The 27.86 s run produced a 6,331-byte ZIP with ten valid members. Repeating the command returned the same G3 without training again. |

The focused CPU suite passed 138 tests. The five switch tests also passed
after adding the final rollback-file and scoring checks. Fault cases included
stale heads, a busy writer, a changed checkpoint after preflight, interrupted
exchange, pre-save failure, failed restart, a changed rollback identity and
older files with missing or inconsistent proof.

### What to check on return

Use `summary.json` to confirm both approved heads, the reverse exchange,
page and model progress, the live G3 digest, independent reopen and replay,
elapsed time, final rollback location and any paths left in place. The
20–35 minute estimate includes the prior 406 s start, 131 s save, 351 s
reopen and 95 s lineage pass plus reading the old archive and history.
Disk throughput is the largest uncertainty. This step plans one command and
one upload.

Use `legacy.json` to reconcile G1–G80 across `history/original` and
`oeis-state.old`. Compare publication identity, compact and full-file
digests, load and score results, and snapshot checksums. A snapshot match
can confirm that the archived file survived unchanged. It cannot supply a
missing publication-time tensor digest. Keep all sources through review.

## Earlier private G85 restarts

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
