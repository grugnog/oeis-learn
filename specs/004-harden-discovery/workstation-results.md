# Workstation measurements from G84, private restarts and stopped maintenance

[Study decisions](results.md#current-coverage) · [Program checks](program-review.md#what-the-returned-programs-computed) · [Local recovery prototypes](local-research.md#what-could-shorten-recovery)

## Stopped maintenance review

T231 and T232 used the [pinned command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#stopped-maintenance)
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
| Cold manifest SHA-256 from `summary.json` | `c3ad89148bc7613947a53586dab8353b42c8b1766d0c80addac1ff59a0bef6e7` |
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
activity. Reclamation was measured separately [during T234](#hip-cleanup-return).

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

T232 reported 80 gaps under `history/original`. Its fallback error alone
could not distinguish a missing compact model from a file without a stored
tensor digest. T233 [checked the files directly](#older-models).

The T232 inventory protected all 12 roots and identified zero immediately
reclaimable bytes. Two prior review directories accounted for 55.77 GiB.
The inventory included `oeis-state.old`, but the T232 model exporter had
no mount for it. Six image rows describe five IDs.
Shared tags, layers and container references make their sizes unsuitable
for summing.

## T233 · Approved selection

**Passed on HIP.** The operator approved the [switch](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#switch-the-stopped-installation)
from the stopped G84 to the trained G2 above. The new installation at
`~/oeis-state` saved and recovered its own G3, then stopped. All ten members
of the 20,914-byte return passed CRC checks. One command and one upload
covered selection, rollback checks, older models and consolidation.

| Identity | Recorded value |
| --- | --- |
| Return SHA-256 | `bf2ee404f94b660612d934b3d6367e1494f5bb57d5aff1685327e7705dbf4662` |
| Switch script revision | `3d531ab3ee0b652d171edb742b5eeecaa6d3a982` |
| Live G3 checkpoint | `fb77cb586ac9b6b94bcaeaea00f9f6e055c6040956c25f7e54c2d99bd44a62a7` |
| Live G3 tensor digest | `41950439c63f21a1aba260fe27af98fa5db3a305fa61565d4b9fe7a30aa2622b` |

### Live save and recovery

The launch receipt matches the original T232 ZIP digest, image ID, build,
catalog and both full checkpoint identities. The switch checked G84's
checkpoint and the archive and lineage bytes against their reviewed hashes.
It verified G2's training block, membership, 898,986 lineage references and
all 110 independent scoring files. Under both writer locks it exchanged the
installations, reversed the exchange, confirmed G84 again and then selected
G2. This tested restoring the stopped selection before any new learning.
The full G84 installation remained available until T234.

Ordinary HIP training with automatic workers released one page and advanced
the model from 12,854,874 to 12,854,875. The save intent, completed publication
and independent reopen agree. The earlier disposable G3 reached the same
model version but had a different checkpoint digest (`aa3d4d5ebc60…`).
The fresh process opened the live G3 and replayed A000004 without a change
before the old roots moved into the state tree. Both G2 and G3 compact files
matched their respective publication and tensor digests. The A001477 scoring
check gave 3/4 correct tokens on each. One update establishes continuity only.

The total was **1,363.73 s (22 min 44 s)**, within the 20–35 minute estimate.
ZIP member timestamps put the save intent about 412 s after preflight,
the save receipt another 132 s later and the reopen receipt another 322 s
later. These intervals include process overhead. Free space ended at
599.68 GiB.

### Older models

The two old roots each yielded 105 rows without archive errors. The table
counts generations once across `oeis-clean-105/history/original` and
`oeis-state.old`. The original snapshot checksums were anchored in the
reviewed cold manifest.

| Original generations | Evidence in both roots |
| --- | --- |
| G1–G24 | Publication identity invalid. No compact file, full checkpoint or corresponding snapshot checksum. |
| G25–G80 | The 56 publication receipts match across roots. No published tensor digest, compact file, full checkpoint or corresponding snapshot checksum. None of these checkpoint digests occurs among the 110 preserved copies. |
| G81–G103 | All 23 compact files match the snapshot, both roots and T232 copies. Full checkpoints have rotated out. |
| G104–G105 | Both compact files and both full checkpoints are present. The full files match their publication and snapshot hashes. Distinct checkpoints share the same weights. |

All 25 available original scoring files have identical file digests, tensor
digests and scores across both roots and the independent collection. They
cover 24 distinct weight sets. No additional model was recovered. The
original G25–G105 receipts identify run `675b6cdf05d24ece99805c8a45003da6`.
The complete G1–G84 series from `07e09abfbd8a4aa0ad6df4ef88d59a11` is
separate. It includes the G34 study checkpoint at model 11,067,695
(`2ff513b8b82a…`) in the workstation collection. The original G1–G80 gap
predates this switch. Recovering those generations would require another
source such as an earlier backup.

### Consolidation and retirement boundary

The switch grouped writable `history/`, `models/`, `models.json`, `cold/`,
launch configuration and records under the active directory. It placed the
predecessor and its history under `rollback/g84/`. The other two installations moved
to `rollback/oeis-clean-105/` and `rollback/oeis-state.old/`. No relocation
exceptions were reported. T233 left the previous names as links. T234
retained the live history link. Keep the separate catalog, pinned image and maintenance
receipts. See the [backup layout](../../README.md#workstation-state-layout).

The stopped archive file went from 24.90 GiB at G84 to 4.85 GiB at G2.
The corresponding lineage files measured 24.75 and 4.34 GiB. These file
lengths exclude other contents and the G3 update. T233 kept all old data.
The [T234 return](#t234--retirement-review) covers the new inventory and
the independent evidence, scoring and recovery checks.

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

The return review also reran all 13 switch and retirement tests and
cross-checked both ZIPs, the publication chain and all 210 older model
rows. The ZIPs contain receipts and logs. The full checkpoint and tensor
checks ran on HIP.

## T234 · Retirement review

**HIP verification and [cleanup](#hip-cleanup-return) passed. Every approved
item was removed with zero exceptions.** The operator accepts the loss of
G1–G80 of original run `675b6cdf05d24ece99805c8a45003da6`.
This closes the search for those weights. Preserve every available model,
including original G81–G105, the separate qualification G1, the complete
G1–G84 series from `07e09abfbd8a4aa0ad6df4ef88d59a11` and the active series
after the reset. Keep the two current full recovery points as well.

The [single review command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#verify-the-installation-and-inventory-cleanup)
pins the T232 ZIP and T233 switch receipt. Both hashes matched the supplied
returns. All available compact files and full checkpoints in the two older
model inventories matched the file or checkpoint digests of the 110 preserved
publications.

### HIP return

The 34,915-byte ZIP from `3cd881831e55e39c5d672542eda60309abe9946f`
passed all five CRC checks. Its SHA-256 is
`ff6d87ae0526570a8d2d2d0675b5c4cf15e749b71dcd4fba21949122b85aad55`.
The checks used the T232 image and completed in **22 min 1 s**. The live
publication stayed at T233 G3 (`fb77cb586ac9…`, version 12,854,875).
The verification containers had no rollback mounts.

| Check | Result |
| --- | --- |
| Retained files, 386.60 s | All 110 file receipts and fixed scores matched T232 exactly, covering 105 distinct tensor digests. All three active models scored. The G2 and G3 recovery checkpoints and scores matched T233. |
| Listing and lineage | A000004 listed 1,001 matched terms. All 898,986 rebuilt history references passed. |
| Historical failure | Verified 17,177 blocks across eight files (268.33 GiB expanded). Restored 49.65 GiB for replay. A361374 at G46 reproduced the same first difference at 1,547 with the same archived guest and case digest as the independent local replay. |
| Discovery and save, 544.83 s | Automatic workers released three pages. One optimizer step on the copy saved G4, version 12,854,876, digest `9a7da03c2c41…`. |
| Fresh restart, 359.43 s | Recovered that exact G4 and replayed A000004 successfully. The command discarded the private copy. |

### Proposed cleanup list

**Approved as listed at `976bf8d2fa0b092036e42f2c2cc976059b7b88b6`.** The
[cleanup command](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#apply-the-approved-cleanup) pins the ZIP
digest above. Paths below are relative to `~/`. Bind each directory
to its full `inventory.json` identity in the return above. Recheck ownership,
mounts, sharing, locks, contents, retained dependencies and the active head
before removal. Skip anything changed or unresolved. The estimates use
allocated blocks. No relevant container mounts or shared inodes were reported.

| Candidate | GiB | Review finding |
| --- | ---: | --- |
| `oeis-state/rollback/oeis-clean-105` | 334.095 | Prior conversion, original and qualified snapshots, earlier lineage and old caches. Retire as a complete installation only. |
| `oeis-state/rollback/g84` | 183.296 | Predecessor, old search cache and recovery files. T233 file identities matched. |
| `oeis-state/rollback/oeis-state.old` | 19.974 | Older installation. Confirm the archive still corresponds to the preserved original snapshot. |
| `oeis-004-review-7d121e229c7c` | 27.884 | First test copy, including a matching G84 checkpoint. |
| `oeis-004-code-3382cf1a1c0f`, `oeis-004-code-51a22885dd26`, `oeis-004-code-53d698f03cd6`, `oeis-004-code-7d121e229c7c` | 0.018 | Four detached Git worktrees. File paths and sizes match the indicated revisions apart from Git metadata and Python bytecode. Confirm clean status and use Git worktree removal without force. |
| **Eight proposed directories** | **565.267** | **606,951,047,168 bytes before retaining logs.** |
| `oeis-004-review-all-3382cf1a1c0f` | 27.887 | Conditional. Verify the G84 pin, the earlier review ZIP and the failure archive on the host. Preserve both ZIPs. |
| `oeis-004-rehearsal-0a91af5618fb-JSOgrO`, `oeis-004-rehearsal-de88eabf0cd0-gQHi1O` | 0.005 | Conditional. Both copies of `model.pt` matched the earlier uploaded G84 scoring file by SHA-256. Recheck both before removal. |

The three conditional directories were protected by the inventory. The
earlier all-rules upload contains `history.failures.zip` with SHA-256
`2b539498dfc219fe74ae75b92c8477653c0256e42754f3888378f0bba57015e4`.
Both dual-exhaustion cases reproduced locally. The separate HIP file had
the same length but was not hashed in this return. Require the exact digest
and the original G84 checkpoint before releasing that directory. Both rehearsal
files had SHA-256 `6507766d3f30853d4d0e02c48632c8b4ea0e58e21c2a2d5b0c0b6736ce1cde4d`.
Each uploaded copy independently matched G84's publication, tensor digest
and score despite different serialization from the preserved export.

Across the eight proposed directories, 135 compact files and eight full
checkpoints matched retained file or publication digests by generation.
The eight compressed evidence files match the corresponding source lengths.
Before retiring either older database, verify its content against the saved
evidence. The old installations include 232.79 GiB of search caches.
Do not remove individual files from any retained sealed snapshot.
Retiring these complete installations gives up **full pre-switch training
rollback**. The compact weights support historical scoring and the archived
data supports replay. Only the current installation keeps resumable checkpoints.

Preserve the seven data directories' JSON, JSONL, log and ZIP files under
`oeis-state/records/retired-004/` with original paths and checksums, including the prior
training logs and assessment cases. These account for 2.17 GiB. If all
eleven directories pass, **593.16 GiB gross leaves about 590.99 GiB**
after retaining those files. See the [measured change](#hip-cleanup-return).

- Unlink `oeis-clean-105` and `oeis-state.old` only when they still point
  to their respective retired directories. Keep `oeis-state.history`,
  the launcher lock, catalog, maintenance receipts, active state, models,
  compressed evidence and `oeis-state-backup-7-12-2026.tar.gz`. The backup
  was listed only. Its contents and recovery value are unknown.
- The only candidate image is `localhost/oeis-learn:requalification-7d121e229c7c`,
  ID `sha256:76b2e5e7afdfebe73c3a257b7c513958bc7538774a85351ae9cf1b1b32fe6fc2`.
  Require the same sole tag and no container references. Exclude its nominal
  size from estimates because layers can be shared. Keep the dual-tagged
  `:hip` image and the **untagged active image** `sha256:7d179d862fc5…`.
  Never use a global prune.

### HIP cleanup return

**Verified in 26 min 55 s (1,615.27 s).** One command at
`9827806d4710fa952aeea220742d8204a745309e` produced a 24,271-byte
`cleanup.zip` with SHA-256
`e2d0f86e121f132785b816c3cf8116a0a1f1bfae9840122c8569e820a7eae3b5`.
All three ZIP members passed CRC checks. The approval hash matches the
[review](#hip-return), which in turn matches the T232 build and T233 switch.

Before removal, the full retained-data result matched the earlier HIP review.
All 110 independent model receipts and scores matched T232. The checks
covered the three active models, G2 and G3 recovery points, 898,986 lineage
references and 17,177 compressed blocks across eight historical files.
A000004 listed 1,001 terms and the historical A361374 rejection reproduced
at index 1,547 with no mismatches.

All eleven paths, identities and allocated sizes matched the [approved list](#proposed-cleanup-list).
The seven data directories passed their content checks, including the three
conditional directories. The four clean detached worktrees were removed.
The only links removed were `oeis-clean-105` and `oeis-state.old`, each paired
with its retired target. The removed image ID and tag matched the sole
approved test image. The selected image remained `sha256:7d179d862fc5…`.
The report lists **no exceptions**. Full pre-switch training rollback is gone.

The host copied and checked 84 records under `~/oeis-state/records/retired-004/`
and verified them again after removal. The returned SHA-256 manifests
cover every expected path. The all-rules review, its failure ZIP and both
rehearsal ZIPs also matched the earlier uploads independently. The return
contains digests and log excerpts. The saved files remain on the workstation.

| Change in volume free space | Bytes | GiB |
| --- | ---: | ---: |
| Retain records and complete preflight | −2,330,411,008 | −2.17 |
| Remove directories and obsolete links | +636,901,429,248 | +593.16 |
| Remove test image | +27,031,916,544 | +25.18 |
| Final verification and reporting interval | −12,288 | <0.01 used |
| **Net increase** | **+661,602,922,496** | **+616.17** |

Free space rose from 599.68 to 1,215.84 GiB. The net change before image
removal was 590.99 GiB, matching the estimate. The table uses consecutive
volume readings, which include other filesystem activity. The individual
directory readings sum to 90,112 bytes more than the directory interval.
The image row uses the observed change, independent of its listed layer size.

After removal, a fresh private copy recovered the selected G3 on HIP.
The entire reopen result matched T233, including G2 as parent, G3 checkpoint
`fb77cb586ac9…`, version 12,854,875, the A001477 score and A000004 replay.
The live publication stayed at G3. The prior disposable G4 was only a
training test. [Resume with the installed launcher](quickstart.md#resume-the-selected-installation).

### Local checks for T234

| Local check | Observation |
| --- | --- |
| Historical evidence | The installed `54dec8c4` CPU build replayed the digest-verified G52 sample record for A361374, G46 audit `a2d6beb79b…`, with historical guest `dde6818c…`. At index 1,547 the original returned 1,547 and the proposal exhausted fuel. |
| Archived operator | A Podman stand-in checked the mount arguments and ran three separate CPU processes with fixture receipt hashes and a fixture audit. The retained-data check scored both independent models and all three active models, checked both full saves, listed the program and replayed the fixture rejection at 1,979. Only private copies were writable. |
| Save and restart | The copy advanced G3 to G4 and passed fresh recovery and replay. The selected G3 stayed unchanged. All five ZIP members passed CRC checks. |
| Failure paths | A busy writer, pending switch, dirty lineage, corrupt model or block, absent audit, failed restart or unavailable runtime inventory prevented proposals. Shared files, altered roots, unknown weights, aliases, container mounts and shared image tags received separate protection. |

The focused CPU suite passed all 205 tests across verification, retention,
selection, maintenance, rewrite failures, recovery, listing, caches, training
snapshots and assessment. The return review reran the 25 verification,
retention, switch and failure replay tests. All passed.

The earlier directory identities include their former paths. For the relocated
G84 the inventory compares all four T233 file identities. For the two older
roots it checks the recorded moves and allocated sizes, then reports fresh
identities and member lists. Equal sizes alone cannot establish unchanged
contents. The cleanup command rechecked the reviewed files before removal.

### Cleanup rehearsal

The approved HIP ZIP matched the eleven directories, two aliases, eight
preserved historical files and one image selected by the command. The 84
records to retain occupy 2,330,165,248 bytes. Deducting them from
636,900,229,120 allocated bytes gives an estimate of 634,570,063,872 bytes
(590.99 GiB) before image removal. The [HIP result](#hip-cleanup-return)
reports exceptions and the observed net change separately.

The archived command at `9827806d` ran locally with fixture receipts and
the installed `54dec8c4` CPU build. A Podman stand-in checked the image
and mount arguments. The rehearsal used seven disposable data directories
and four real detached Git worktrees at the reviewed revisions. All eleven
directories and the two obsolete links were removed. The active history
link and separate backup remained. All nine fixture records matched their
saved checksums. A fresh G3 copy recovered, scored and replayed with no
change to the selected G3. All three ZIP members passed CRC checks. A
second invocation returned the saved result without repeating any removal.
The simulation did not exercise physical HIP storage or remove a real image.

The focused CPU suite passed 213 tests. After adding an interruption test,
all nine cleanup tests passed, including the refusal to repeat a partial
cleanup and preservation of the action journal. The final HIP return review
reran 34 CPU tests across cleanup, inventory, switch, retention and rewrite
failure replay. All passed.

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
