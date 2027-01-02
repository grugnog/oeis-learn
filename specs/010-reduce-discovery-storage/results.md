# Storage decision record

## Post-exchange cleanup

The operator confirmed that both directories remain stopped after the
exchange. The installed save is now `/home/owen/oeis-state`, the
original is `/home/owen/oeis-migration.ZWnrAr8O/new` and the matching
catalog is `/home/owen/oeis-corpus-001`. The original path recorded in
the approval describes the installation cut. The path change does not
rewrite a receipt or authorize a second migration. The workstation was
not accessed from the cleanup checkout.

T426 and T427 reconcile [one installation](#release-review-after-phase-34)
and the [six private restores](checkpoint-verification.md#what-independent-recovery-has-already-covered).
The first restart by itself omitted repeated periodic saves, concurrent
learning, shutdown, independent damage and the end of the disk interval.
Later private runs establish learning, save, fresh restart and verified
fallback dependencies. They did not simulate losing each production-sized
copy. Smaller fault tests and [retained installation measurements](#release-review-after-phase-34)
cover distinct questions. No new full-size loss test or old-format reopen
was required to remove code. Keep the original backup and its revision.

### Limits of the decision

* T022 and T274 recorded 12 inconclusive same-build rate comparisons
  out of 24. T035, T043, T127 and T275 have useful sample evidence.
  The two-group comparison and selected eight-group install used different
  conditions. The matched held-out engine claim remains unestablished.
* T058, T081 and the comparative portion of T116 still lack isolated
  build comparisons and sustained whole/late application results. Retiring
  the experiments does not establish throughput parity or a save p95.
* T082 and T276 record the completed operation. Sampling and free-space
  observations cannot prove an unadjusted per-device high-water mark
  through the next save. Do not count private restart copies as a second
  installation or promise a production release from those observations.
* T375 and T394 are superseded for the routine save path by the
  [verification work](checkpoint-verification.md). Keep mandatory full
  checks on cold recovery and draining shutdown. Routine training can
  overlap verification and must stop on failure. The design preserves
  evidence at the cost of background work. No new performance claim follows.

For the selected runtime see [retirement decisions](cleanup.md#retired-and-retained-components)
and the [current commands](quickstart.md#current-command-map).

### Phase 37 verification

The installed Python 3.12 wheel used the native library built at
`11bed9e5`. All 70 packaged Python modules matched the working sources
in `c724aacf`. The only runtime edit between those commits removed an
unused import in rewrite replay. Shell syntax, the installed guest and
startup, CLI help, the stopped storage commands and the profile launcher
passed their smoke checks. Changed Python files passed Pyflakes and
changed Rust files passed rustfmt. The complete PR passed `git diff --check`.

A relocated ten-event copy from before retirement matched its recorded
score, replay, publication roots and continuation. The next activation
classified nine events as reusable and one as pending. The successor
verified all ten events and located both prior epochs with its source
and stage offline. This exercised the installed format on disposable
copies. It did not read the workstation or repeat the original import.

| Local check | Result |
| --- | --- |
| Rust workspace and PyO3 library | 136 and 29 passed |
| Python collection before and after reorganizing the tests | Same 1,506 cases |
| Parallel CPU group | 1,399 passed at first, nine required fixture corrections |
| Worker transport in isolation | 48 passed |
| Serial CPU group | 42 passed, including the 8,193-job recovery test |
| Offline AMD compilation and Triton interpreter | One and five passed |

The first parallel pass found five tests assuming older checkpoint
return values, three publication cases with absent readers or links
and a child process that lacked the parent fixture's occurrence data.
The tests now assert the new return values and the refusals explicitly.
The interruption check opens real shards in both processes.
All twelve parameter cases for the affected tests then passed in
isolation. All 126 parallel cases in those six modules passed together
with four workers. That covers 1,504 distinct CPU cases across runs.
The two hardware-only tests were excluded. Triton warned about a future
change to its default for floating-point fusion. The settings are unchanged.

The following records describe earlier builds.

### Verification on the cleaned CPU build

The review covered all 183 changed files since `0b0fdab7`, including
callers of deleted code, imports, the Rust boundary, builds, CLI arguments,
container mounts, CI selections, test helpers and archived links. The
selected wheel at `0c4812d7` matched all 68 tracked Python modules. The
follow-up changes are tests and documentation. The installed distribution
ran the bundled guest, initialized and resumed a run outside the checkout.
The shell syntax, operator help, launcher argument and refusal tests passed.
The checks used private CPU fixtures. They did not build a container or
access the workstation.

A ten-event pre-cleanup installation reproduced model score, replay,
publication roots and event count after relocation. The new build
authenticated its epoch-zero inventory, reused nine checks and rechecked
one incomplete result. The successor reopened independently with the
source and stage offline. Separate recovery fixtures rotated three times,
withheld either work image and trained from the surviving generation.
After saving and reopening, both branches agreed on learner state,
historical model score and replay. Repacking preserved the older review
pin. On a fully reusable fixture a qualification-only request had no
pending checks. Including simplification exercised the pinned job.

The Rust workspace passed 136 tests and the PyO3 library passed 29.
The Python suite covered 1,495 CPU cases across runs. The parallel pass
used the first cleanup build while fixtures were changing. It reported 1,371 passes and 32
failures. Every failed case passed after corrections or isolated retry,
including the pinned-review test above. The final serial group passed 42,
the isolated transport group passed 48, offline AMD compilation passed
one and Triton interpreter mode passed five. Four worker timing cases
moved from the original parallel set into the final serial count. The
checks retained the same deadlines. The counts combine the original
run and focused reruns. The two hardware-only tests were excluded.
Triton 3.9 warned about a future floating-point fusion default. This
cleanup leaves its arithmetic settings untouched.

### Small CPU comparison after retirement

The comparison used installed release wheels at `f6427e96` and `0c4812d7`.
The control's package and Rust sources match `0b0fdab7`. With no other
test jobs running, both wheels opened private copies of the same ten-event
fixtures on tmpfs. The first publication had no imported history. The
second was created by the retired importer. The third was a current
publication activated by the control. Scores and replay results matched
between wheels on all three. In each pair one wheel ran at a time and
the starting wheel alternated.

Times below are medians of five paired trials, in milliseconds, before →
after. Each trial reused a warm process. After a warm-up, it averaged
two calls per score, replay and open, 20 sets of four historical lookups,
40 single verdict reads and 12 membership verifications. The independent
repeat used the same installed bytes, ten pairs, the opposite initial
order and 128 membership checks per trial.

| Save | Score | Replay | Open | Four lookups | Verdict | Membership |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fresh | 94.777 → 91.197 | 32.208 → 33.675 | 112.277 → 120.129 | No history | 1.860 → 2.030 | 0.191 → 0.271 |
| Imported | 99.349 → 97.180 | 138.302 → 129.427 | 121.965 → 137.610 | 9.610 → 9.421 | 0.792 → 0.779 | 0.913 → 1.343 |
| Reactivated | 96.837 → 95.674 | 38.711 → 35.680 | 164.717 → 117.392 | 12.894 → 11.271 | 2.433 → 2.265 | 0.860 → 0.567 |
| Imported repeat | 97.320 → 89.333 | 130.867 → 112.138 | 144.064 → 123.727 | 9.489 → 9.434 | 0.873 → 0.852 | 1.325 → 1.248 |

The imported fixture's initial open and membership differences reversed
on repeat. Four historical reads took about 9.4 ms on both cleaned runs.
These small samples support reader interoperability. They are too
variable for a speed or throughput claim. They measure neither sustained
training nor disk pressure. If production throughput acceptance is
revisited, first review the existing system profile and the unresolved
controls above. No new migration or old-format restart is required.

## Generation 48 through private restart

T517 reconciles the retained reports for T426. The operator selected
**SQLite working state, postings and recovery images with immutable
sharded Parquet history**. The independent comparison requirements remain
open. The selected layout does not by itself prove that a release meets them.

| Evidence | Observation | Limit |
| --- | --- | --- |
| Original | Generation 48 at `18b930e4`, publication `9f2c82ec1decbe845622c0f960a508910aa91ebbdb956bb24ce7bca32f48dcac`. The source revision comes from `identity.producer` in the sealed review. | `f722d1cf` is a later code-review snapshot. Its diff from the producer contains only the constitution and Spec 008 files. Preserve the actual producing build for rollback. |
| Preparation | `fde6f6ad`, four checkers, 128 rows × eight groups. The last committed ordinal is 29,970,545. Preflight and preparation took 163,672.248 s. Device 66306 recorded a peak delta of 48,075,915,264 bytes and a minimum of 938,302,521,344 free against 154,863,345,664 reserved. | See [device observations](#device-observations-through-installation) for the separate installation interval. |
| Ordered history | 15,346,696 limited + 12,850,021 pending + 1,773,828 reusable = 29,970,545. No missing originals, changed splits or quarantined events. The old 733,938 winning structures and 7,110 entries remain available as history. | Pending history and mandatory jobs have different denominators. |
| Current publication | 699,093 training winners and 7,027 donor entries. 34,845 winners and 83 entries withheld. The staged 701,768 verdicts map to 701,767 supported assignments. One repeated assignment differs in fuel only and accounts for one new supplier. | Distinct verdicts do not all earn additional credit. Held-out data, memory, policy and revision agree for this repeat. |
| Learner and work | Model version 14,722,752, compact weights matched, 104 jobs, 13 converted fits, one transfer and no blockers. Preserve 117 unknown proposal versions. The [probe decision](convergence-migration.md#workstation-evidence-and-operator-choice) concerned 107 waiting samplers. | The collector inspects the stage. Execution and learning require a running copy. |
| Apply | The operator recorded `installed`, 8,987.916 s, no blockers or cleanup. Apply reported 23,542,246,680 stage bytes. The review counted 23,548,658,531 logical and 23,608,524,800 allocated bytes for the whole sealed tree. | The 6,411,851-byte preview manifest exactly explains the difference between apply and the logical total. Keep the original pinned marker and review. |
| Recovery | The first private restart published generation 2 after one update on 32 examples. A separate synchronous series reached generation 6 with a full history audit. The fixed-worker series reached generation 7. | The [automatic runs](checkpoint-verification.md) at `5c8f0265`, `2e569726` and `4c062214` each reopened generation 5 and advanced again. The installation stayed at generation 1. |

The external review ZIP has SHA-256
`d1789285ea38e3e5ddcb9d629eb2c61c78806771d5d948d7358c7e71c61bf9ac`.
Keep it with the launch pins and receipts. The rollback inventory lists
52 assets totaling 70,493,652,393 bytes. A return to the original will
not merge later learning.

## Release review after Phase 34

**The private copies resumed learning and restarted normally.**
Keep the existing backup strategy. The outstanding measurements for T082 and T276 are listed above.
Do not repeat the migration. [Two smaller fault rehearsals and six
full-size restarts](checkpoint-verification.md#what-independent-recovery-has-already-covered)
support a reversible directory exchange. The full-size restarts used intact saves.

### One migration and its forecast

Preflight and the external review agree on the source, rehearsal and
settings. The installation summary agrees on event count and stage size
after excluding the preview manifest. The preflight ZIP
has SHA-256 `6b0df7a5a66d5f588317abbf20ef4ff4f6d3aff730adb20e20657b3cb2c0a17a`.
Both uploaded copies contain the same preflight. The [pinned installer](https://github.com/grugnog/oeis-learn/blob/fde6f6ad8bd738054c30583b9569f0b97e6d98dd/src/oeis_learn/migration.py#L1234-L1263)
requires a successful independent restore before publishing the directory.

| Interval | Measured machine time | Accounting |
| --- | ---: | --- |
| Guarded preparation | 163,672.248 s | Includes 465.786 s of preflight. No resume. |
| Apply through publication | 8,987.916 s | Includes 498.398 s in the fresh-process restore phase. |
| Total | **172,660.164 s (47.96 h)** | Excludes operator wait and subsequent private trials. |

The original proportional estimate of 29.50–31.64 hours came from two
groups per shard. Actual time exceeded that range by 16.32–18.46 hours
(52–63%). It had no upper bound. The inputs, geometry and scale changed,
so this comparison cannot isolate a checker or engine effect. The later
[private first open and exhaustive audit](checkpoint-investigation.md#starting-evidence)
are separate observations. Charging either to apply again would overstate
the time until the installation was usable.

### Where installation time went

The private apply log has SHA-256
`e969ab2f7a243bab74ecf9cb9b447ba1ab7b384d6fdf4fa865d47f83812771c3`.
Its final record matches the operator's installation receipt, including
the approval digest, 29,970,545 events, stage length and empty blocker list.
The archive, stage and rollback byte counters reached their respective
reviewed totals. The run neither resumed nor performed a separate inspection.

| Apply phase | Seconds |
| --- | ---: |
| Load and verify the reviewed stage | 7,446.501 |
| Reconcile the continuation | 139.435 |
| Publish the recovery pair | 467.085 |
| Copy the rollback assets | 151.034 |
| Fresh restore and associated checks | 498.398 |
| Other input checks, catalog work and remaining time | 285.463 |
| **Total** | **8,987.916** |

Stage restoration consumed **82.85%** of apply. All 3,992,600 SQLite
pages had copied 8.35 seconds into that phase. The next 7,438.15 seconds
used 7,312.72 process CPU seconds, close to one busy core. The
[pinned stage reader](https://github.com/grugnog/oeis-learn/blob/fde6f6ad8bd738054c30583b9569f0b97e6d98dd/src/oeis_learn/migration_stage.py#L407-L424)
then checks the embedded inventory and calls the
[full ordered verification](https://github.com/grugnog/oeis-learn/blob/fde6f6ad8bd738054c30583b9569f0b97e6d98dd/src/oeis_learn/evidence_store.py#L484-L519).
The log cannot divide that interval between SQL, decoding and validation.
This cost belongs to the one-time installation. The separate fresh restore
took about eight minutes including checks.

### Storage accounting at 29,970,545 events

| What the reports measured | Bytes | Bytes per event |
| --- | ---: | ---: |
| Logical format-6 archive | 36,517,691,392 | 1,218.45 |
| Logical format-6 lineage | 32,253,808,640 | 1,076.18 |
| Logical full sealed stage | 23,548,658,531 | 785.73 |
| Allocated stage image and shards | 23,421,730,816 | 781.49 |
| Allocated full sealed stage | 23,608,524,800 | 787.72 |

The stage used 34.2% of the combined archive and lineage size in logical
bytes. Treat this as a rough comparison. The 70,493,814,784 allocated source
bytes also include the checkpoint and scoring files.
The stage includes its preview, learner and prompts. Neither inventory
isolates the [matched discovery allocation](contracts/measurement.md#format-6-comparison)
on both sides after installation. Count zero extra-fact allowance. Until
the source and installed inventories reconcile ordinary dependencies,
shared bytes, indexes, any journal, fixed costs and recovery-only copies,
the full raw and adjusted SC-002 ratios are unknown. Preserve the
[401,000-event control](#reconciliation-of-the-two-workstation-reviews)
and [held-out measurements](#phase-17--layout-selection-from-the-third-workstation-cut).
They used two groups per shard. T275 still requires matched eight-group
comparisons with one checker. The four-checker production choice answered
a different question.

### Device observations through installation

All migration roles used device 66306. The 24 apply records with device
readings agree on the initial free space and reserve. The [guard](https://github.com/grugnog/oeis-learn/blob/fde6f6ad8bd738054c30583b9569f0b97e6d98dd/src/oeis_learn/migration_capacity.py#L202-L225)
reports each interval's initial free space minus its running minimum.

| Interval | Starting free, GiB | Minimum free, GiB | Largest observed decrease, GiB |
| --- | ---: | ---: | ---: |
| Guarded preparation | 918.64 | 873.86 | 44.77 |
| Apply including fresh restore | 896.66 | 793.68 | 102.98 |
| From initial preflight across both sets of readings | 918.64 | 793.68 | 124.95 |

Apply started with 962,785,935,360 bytes free. The lowest reading,
852,210,339,840 bytes, first appeared after the child restore and held
through `installed`. That left **649.45 GiB above the 144.23 GiB reserve**.
Of the 110,575,595,520-byte observed decrease during apply, 65.65 GiB
occurred during the rollback copy and 37.33 GiB outside it. The
[post-seal forecast](migration-review.md#disk-arithmetic) allowed
165.30 GiB for restore in the measured scenario and 524.46 GiB under
stress. Both covered the observed apply decrease.

The combined decrease was 134,168,096,768 bytes from the original
preflight baseline. Adding the two interval peaks would count temporary
preparation space again. Device readings include unrelated writes and
can miss transient allocations between samples, including during the
498-second child restore. They cannot supply the installed file inventory
for SC-002 or a continuous record through the next save.

### Subsequent private saves and growth

The Phase 34 trial's sampled minimum was 516.38 GiB free, 372.15 GiB
above its reserve. Its own copy excluded the rollback tree. The original
installation and other workstation files still affected free space.
This covers the trial volume only. It cannot establish the production
peak through the first ordinary save.

- The saved SQLite image grew from 15.23 to 16.96 GiB through exit.
  The first save copied 7,008,198,940 history bytes. The following saves
  reused them. Rotation wrote 12.15 GiB in ranges and indexes, of which
  9.67 GiB belonged to the initial retirement. The two later retirements
  added 2.47 GiB together. Old images were reclaimed. These are distinct
  costs and cannot be summed as net growth.
- The [24-hour forecast](forecasts.md#prepare-matched-observations)
  remains **unknown**. Three forced saves with different amounts of
  background work do not measure growth at ordinary cadence. Use at least
  three consecutive representative post-retirement inventories with work
  counts, interval peaks, bursts and reserve on each device. Check the
  next save separately. A forecast horizon does not require a 24-hour
  benchmark. No headroom calculation assumes deletion of the rollback.

### Recovery and cleanup boundary

| Requirement | Evidence | Remaining decision or observation |
| --- | --- | --- |
| SC-004 and SC-011, normal recovery | The [first restart](first-restart.md) and three [automatic trials](checkpoint-verification.md#workstation-evidence) start at the same generation 1. The automatic runs verified publication through generation 5 and a fresh update. The [full audit](reviewed-audit.json) covers the imported prefix. | The automatic runs reuse that audit. Repeated success on the same starting state does not extend the duration or coverage of one trial. |
| Independent fallback and relocation | The [local fault cases](checkpoint-verification.md#independent-recovery-and-allocation) continued from either survivor with the source offline. The 18,122-event rehearsal also covered damage and recovery. | The [optional full-size exercise](quickstart.md#optional-full-size-loss-exercise) additionally checks continuation, parent, replay, scoring and subsequent restart after losing a complete peer. No workstation run is needed for the directory exchange. |
| Format-6 rollback | The installer protected 52 rollback assets. The [local drill](checkpoint-verification.md#independent-recovery-and-allocation) reopened a detached tree. | The operator waived another format-6 restore. Preserve the files, catalog, receipts and Git revision `18b930e4`. Reconstruct that reader from Git if required. Returning to the original loses later learning. |
| SC-006, optional backup replacement | [Five-save controls](checkpoint-verification.md#five-save-studies) reduced Parquet peak increments by about 8% on one update and 7.5% on eight. Other [split trials](recovery.md#five-saves-after-direct-import) increased peak. | Retain standalone backups. The 30% target applies to replacing them. Current checkpoint timing cannot qualify a replacement. |
| SC-003, SC-005, SC-007–009 | The [same-build review](validation.md#phase-16-reassessment-of-t022) left 12 of 24 metrics inconclusive. The three automatic trials differ in work and duration. | T022/T274 and T275 still lack calibration in both run orders, live growth, equal work, rate bounds and comparable mature tails. Historical lookup latency remains diagnostic. Keep controls for these decisions. |
| SC-010 and SC-012 | [Synthetic count trials](validation.md#held-out-synthetic-counts) and [retention checks](live.md#terminal-attempts-and-diagnostics) cover local behavior. | Keep exact counts by default and report optional diagnostics separately. Trials confer no approval for a precision or retention change. |

T426 stops here. [Phase 26](cleanup.md#conditions-for-phase-26) requires
the recovery and capacity evidence before T427 can retire readers, writers
or their controls. Reuse the recorded checks and [escalate missing evidence](contracts/measurement.md#unresolved-thresholds).
Keep comparisons, source and rollback available. Neither training cutover
nor a change to PR #91 follows from this review.

## Historical decisions

The sections below preserve the original decisions and estimates. Use the
[release review](#release-review-after-phase-34) for current status.

## Status on 2026-12-28

**Keep format 6 as the original.** Reuse the single private SQLite
and Parquet preparation under the [operator guard](quickstart.md#guarded-preparation).
The new review [distinguishes full-source checks from sample execution](convergence-migration.md).
The producer statistics pass, scheduler checks, file hashing, SQL and
payload verification have different costs. Anchor the next capacity
decision to the sealed stage.
In the [18,122-event rehearsal](#phase-17--layout-selection-from-the-third-workstation-cut),
the hybrid used **46.5% less discovery space** and **27.9% less installed
space after two saves** than compact SQLite. On 401,000 synthetic events
with only 64 results, SQLite used less discovery space. Even there, the
hybrid saved 2.6% across the installation. SQLite had faster review and
lower median donor latency. Keep both controls until the remaining
[capacity](capacity.md#phase-17--workstation-recalibration),
timing and recovery questions are resolved. Preserve the stopped original,
its complete dependencies and producer for rollback.

On [matched CPU imports](import.md#matched-releases), the shared
changes at `77ad3ef9` reduced wall time through independent restore
by **22–28%** versus the preceding implementation of each layout.
The benefit persisted with both orders on disposable cuts. It does
not predict training throughput. Keep [one checker](import.md#checker-count)
for the direct comparisons. The [held-out rehearsal](validation.md#held-out-storage-samples)
validated the sampling and reporting procedure. The 401,000-event
comparison used the earlier build. See the [local verification changes](#what-migration-verifies)
for the next set of comparisons.

The [private rehearsal](#phase-16--private-rehearsal) exercised both
layouts and recovered an interrupted sharded import locally. The
workstation subsequently passed the recovery drill on a matched cut.
The [file-count exercise](recovery.md#phase-17--file-count-at-the-stopped-census)
checks directory and manifest scaling independently.
Historical lookup times now inform the decision without a fixed veto.
The [other performance controls](validation.md#phase-16-reassessment-of-t022)
remain open.

Reuse matters. The [earlier synthetic direct imports](capacity.md#direct-references-and-exact-template-keys) cut
candidate discovery bytes by 55–58% on the 9,049-event sample. Relative
to the actual source, the hybrid was still 1.5% larger and SQLite was
about 10% larger. On the [small repeated cuts](capacity.md#cost-of-a-repeated-event)
both layouts grew more slowly than format 6. [Paired operations](#paired-operation-checks)
showed faster receipt reads and slightly slower historical input reads. The
[projected Parquet reader](#repeated-release-comparison) cut review
time by 61–83% against the previous wheel.

| Decision | Evidence and remaining work |
| --- | --- |
| Writer | Both integrated writers passed the installed-reader and next-step tests. Rust validates ordered indices, compares authenticated positions and protects ordering and SQL publication. The reference checker still assembles detached proofs. Both layouts passed the [maintenance and activation checks](import.md#repacking-and-reactivation). Release qualification remains open. |
| SQLite and Parquet | [Allocation by cut](capacity.md#one-block-of-40100-events) includes the commit marker, indexes and all shards. The first-image ranking changed between 2,048 and 40,100 events. The allowance for additional evidence was zero throughout. |
| DuckDB | Optional read-only checks on frozen copies matched the SQLite reader, including pending cases and multi-origin support. Duplicate joins and stale inventories failed closed. Startup, scan and spill costs remain unmeasured. No runtime dependency or adoption. |
| Recovery | [Five-save measurements](recovery.md#five-saves-after-direct-import) support retaining standalone backups, serial rotation, full verification and two independent resume points. Range sharing saved steady space but increased peak save allocation. |
| Release | The [v2 ledger](contracts/measurement.md#release-decision-record) rejects an incomplete, stale or substituted migration report. Its positive test uses constructed records. T082 requires a real, approved full conversion and cold restore, measured once and referenced by both training reviews. |

## Current component decisions

The following table records the original experiment decisions. See the
[implemented choices](cleanup.md#retired-and-retained-components) for the surviving paths.

| Question | Observation | Decision |
| --- | --- | --- |
| Imported history | Linked occurrences, compact references and exact template keys remove repeated data. Ordered export, review, withdrawals, reactivation, scoring and the next update agreed on local fixtures. | Keep the direct candidates on disposable copies pending real-source sizing. |
| Frequent operations | [64 measured pairs](import.md#operation-costs-after-normalization) reproduced the same work. Saves were faster on long repeated histories. Reads remained slower. Repeated learner updates cost 6–7% more CPU. | Keep the expanded control available. No training speed claim. |
| Review | [Projected reads on long histories](#t127--historical-review) improved both ordered and shuffled lookups. [Rechecking the 9,049-event sample](import.md#correcting-the-full-review-scan) after eliminating repeated scans took 10.71 s on SQLite and 55.46 s with Parquet. Both still exceed the earlier 5.50 s and 37.14 s. | Keep the indexed lookups. No storage allowance for the read regression. |
| Additional visible result cache | Shared pages already avoided every repeated guest call. Another store increased initial screen cost by 0.4–0.9 ms. | Leave the extra cache out. See the [restart trial](live.md#visible-results-after-restart). |
| Recovery | Both copies restored. Allocation increased by 6–9% at the incremental save peak in the split trial. | Hold the optional change under SC-006. Verify the entire prefix on each restore. |
| Template counts | The [seed matrix](validation.md#held-out-synthetic-counts) passed 44 cells. Six actual-draw runs agreed on training and replay. | Exact by default. An estimate would lose exact new membership and can decrease. Require separate reporting approval. |
| Other trials | Borrowed values and tensor hashing are shared by these CPU builds. Binary keys, reduced receipts, shared step headers and parallel writes use experimental declarations. | Keep a single normal creator. Build isolation, sustained comparisons and removal of rejected variants follow the existing gates. |

### What is retained

The compact import resolves original evidence, per-origin support and
comparison ownership from ordered occurrences. It preserves available
format-6 history, exact template keys, ties, withdrawals, failed
qualifications, pending work, scoring and replay. A no-assignment
failure with an explicit recognized terminal reason is the only
candidate for dropping the original failure input. The trial commits
a protected receipt and counters atomically. A conflicting retry still
fails. An older failure or one without a known outcome keeps its bytes.

All [36 retention checks](live.md#terminal-attempts-and-diagnostics)
agreed on behavior and the next update. Reducing the failure payloads
saved 753 compressed bytes and zero SQLite pages on this fixture.
Optional visible examples can expire or be omitted. A reduced receipt
cannot supply arbitrary diagnostic detail once the sample is gone.
The examples are separate from the recovery set, with a 24-hour default
and a 1 MiB hourly limit. Use `--attempt-sample-hours 0` to stop new
samples. No credit for diagnostic savings was applied to SC-002.

## What the CPU timings establish

The initial pilot and its single-row slice follow-up each completed
12 matched pairs from format 6. The hybrid copied 65.2% fewer payload
bytes over five growing evidence saves. Both layouts restored exact
records after moving independent copies. The hybrid still cost about
1.1–1.2 ms more per warm point by pooled medians, and about 77–79 ms
more to restore and read one record in a new interpreter. Initial
batch reads also incurred a delay. Direct import and ordered replay
varied with arm order. There is no established migration throughput
winner. See [methods and timings](import.md#sharded-pilot).

The [first integrated runs](import.md#integrated-measurements) at
`ef9b841b` added the active publication, reducing the hybrid's
installed saving to 7.0% and 1.3% after two checkpoints. Most of the
remaining space in the recovery images went to repeated active rows.

At `8f51c92f` the same publication used local references for modules,
offers and imported coverage. All 16 installations matched the
independent checks. The first complete image shrank 38.9–54.9%
relative to its earlier layout, including dictionary growth and
external shards. After two checkpoints, active compaction saved about
5.81 MB and 9.09 MB on the two cases. Choosing Parquet saved a further
1.93 MB and 0.39 MB. These are small, synthetic inputs with fixed
costs. They give no production growth or capacity result.

The hybrid added about 1 ms to each median donor lookup. Active
receipt medians were within 0.04 ms. On repeated results the hybrid
had faster install and executable replay, while SQLite had faster
export, review and second saves. SQLite had a longer tail on repeated
page requests. A [separate diagnostic](import.md#page-latency-follow-up)
measured full Python garbage collection during two slow page reads,
accounting for 60–63% of their elapsed time. Keep compact SQLite
as the control and defer selection until the real occurrence mix,
read frequency and peak are measured.
See [paired timings and distributions](import.md#read-and-write-costs).

## Maintenance and peak storage

The [three SQLite trials](import.md#sampled-peak-storage) at `dbb764b5`
retained the source, the approved stage, the installed save and both
catalogs. The highest observed extra allocation through the next trained
save was 33.36 MiB on 640 repeated events. Keeping two additional
maintenance copies and installing the next epoch brought the total
to 123.74 MiB on that cut, including open deleted files. A page of 16
records read one block at both 64 and 640 events after opening the save.

The first rewrite saved 0.44–2.16% of the two standalone database
images. A second saved nothing further. Keep repacking available for
offline tests and avoid periodic rewrites on this evidence. The useful
next experiment is to measure overlapping copies and distinct proof
costs on representative subsets. Keep both independent restart points
and every historical record recoverable.

The observations are sampled lower bounds from one synthetic run per
case. All three forecasts still classify fit as unknown. The 640-event
upper scenario was nearly 30 times the observed extra space through the
next save. A single multiplier cannot safely forecast production demand.

A [second pass](import.md#repeat-after-indexing-donor-selections)
at `0a71e77c` reproduced the 33.36 MiB extra through the next trained
save. The complete 640-event exercise peaked at 123.55 MiB with the
additional lookup index. The smaller repeated cut exposed sampling
uncertainty of 2.34 MiB. Both runs support the same maintenance decision.

## Earlier storage costs before normalization

At `61e237aa` the [synthetic samples](capacity.md#sizing-installed-format-6-samples) reproduce
the observed position counts and vary sharing on stopped synthetic
format-6 publications. They include exact template membership and the
source indexes. Both installed writers matched the ordered records,
decisions, review results, replay and learner continuation. On 2,048
events the discovery images cost 1.68–1.69 times the source for SQLite
and 1.43–1.44 times for hybrid. At archive-like result reuse the ratios
rose to 2.48 and 2.39. Increasing result sharing helps the original
format even more than it helps these writers.

Across 7,001 additional occurrences, including template growth, the
source added 803 bytes/event. SQLite added 2,925 and hybrid added
3,038. The shared dictionary did not grow. Proposals, origin summaries,
selection history, links and audits together cost **2,182 bytes per
additional event** on either layout. The [table breakdown](capacity.md#marginal-cost-of-another-occurrence)
pointed to duplicated relationships and indexes. The [subsequent
comparison](capacity.md#direct-references-and-exact-template-keys)
stores imported relationships once and uses local keys while preserving
public identities, verification, replay and independent withdrawal.

The larger case used an extra 162.29 MiB on SQLite and 154.93 MiB on
hybrid through the next save. The measured review passes took 5.50
and 37.14 seconds respectively. These are [single observations](capacity.md#time-and-scale-sensitivity)
with a fixed run order. Workstation fit, duration and real holdouts
remain open. The current evidence does not justify a full run.

## Earlier individual training costs

The [matched CPU comparison](import.md#individual-training-operations)
uses each build's expanded publication as the control on the same
format-6 inputs. The original compact reader fetched the whole history
for a donor. The indexed lookup and query changes cut median donor
time from 2.52 to 0.44 ms on distinct inputs and 3.77 to 0.41 ms on
repeated inputs. The final 12 pairs per case agreed on the exact work,
including optimizer state and the next step.

Learning and refresh were comparable or faster at the median. Repeated
saves improved from 236 to 112 ms. Distinct save results changed
direction with order. Publication cost about 5% more CPU on repeated
inputs. Donor and receipt calls still cost roughly 0.10–0.16 ms extra
at the median. A historical review input cost an extra 1.33–1.84 ms.
These are separate call costs. Their production frequencies are unknown.

The [follow-up at `61e237aa`](import.md#historical-review-and-repeated-publication)
compared 16 fresh pairs per case after narrowing review and avoiding
repeated writes. All 32 measured pairs agreed on the work. Median review
time fell to 0.34 and 0.45 ms. Evicting each block raised those figures
to 0.53 and 0.75 ms. On repeated input the median paired CPU overhead
for publication narrowed from 5.1% to 0.6%, with variation across pairs.
The second delivery can still cost more for a small offer. The aggregate
evidence is consistent with similar costs for ordinary publication and
learning. Donor and receipt reads, cache misses and opening largely
distinct histories still need attention. No sustained training rate or
mature lookup guarantee follows from these operation counts.

## Phase 13 — Sharded history and incremental training

The stopped workstation comparison on `2db350cf` matters more for the
layout decision than extrapolating synthetic repeats. The 256- and
512-event samples used 2,116 and 3,320 KiB in format 6. Compact SQLite
used 1,448 and 2,036 KiB of discovery storage. SQLite with Parquet used
1,144 and 1,388 KiB. Including the rest of the save at the next checkpoint
reduced the hybrid advantage to 5.6% and 10.2% over compact SQLite. The
samples contained only 17 active supports. They cannot resolve the cost
of concentrated training or establish a fit for the full archive.

### Incremental publication and training

A previous HIP diagnostic (`8f61c7de`) ended with 3,840 supported
entry and structure pairs but materialized 462,720 rows in the paced
case and 387,040 in bursts. On the workstation's later stopped samples,
donors took 0.20 ms with compact SQLite and 1.71/1.40 ms with the earlier
Parquet reader. These are separate measurements. They motivated
different changes to the live path and the historical reader.

The new writer records no extra permanent statistics. It avoids the
winner query on first support for the exact key and still compares
competitors in policy order. It updates temporary matched and held-out
maxima independently on each eligible insert. A withdrawal invalidates
the affected entry for one recomputation after the batch. A fresh
connection or changed database schema invalidates the derived view.
The learner reads only changed entry and structure keys, including
changes to the origin. The ordered draws, current supplier and fresh
validation at use still apply.

**CPU publication replay.** Compared the installed release at
`fc0fe4cf` with the pre-change core (`e3636b55`, identical `src`,
`crates` and Cargo inputs through `2db350cf`). Each worker process used a
single pinned CPU, one in-memory compact writer and no concurrent tests
or builds. Reused prepared, verified batches for 16 recipients of 24
terms, one distinct structure per wave. Preloaded the stated number
of structures per recipient. Alternated processes old/new/new/old,
with two warm-ups and seven measured repetitions per cell per process.
Each repetition published one new wave, four new waves with one refresh,
or an exact redelivery. Rollback, resetting the view, fixture preparation
and independent rebuilds were outside the clock. Receipts, affected
entries, origins, ordered choices, evidence roots, support, both maxima
and all bands agreed. There were no major faults or cgroup throttles
in the measured calls. Run queue delays totaled 86 ms across both arms.

| Prior structures per recipient | One new, ms | Four new, ms | Redelivery, ms |
| ---: | ---: | ---: | ---: |
| 0 | 3.42 → 4.84 | 17.33 → 16.90 | — |
| 1 | 5.72 → 3.91 | 20.19 → 15.73 | 2.43 → 2.19 |
| 8 | 9.72 → 5.10 | 31.41 → 17.71 | 2.85 → 2.12 |
| 80 | 64.96 → 5.06 | 149.24 → 19.22 | 19.29 → 2.35 |
| 240 | 214.01 → 6.27 | 410.58 → 23.57 | 39.12 → 2.35 |

These are median wall times, old → new. At 240, one wave fell from
62.68 to 4.46 ms in publication and 150.23 to 1.81 ms in refresh.
Median owner CPU for the combined operation fell from 213.85 to 6.27 ms.
The four-wave medians changed from 410.52 to 23.50 ms of CPU.
Summaries and exact-key deltas interact. These measurements cover the
three changes together. They do not predict whole-training throughput.

On the empty fixture rollback also discarded the first temporary table
and two triggers, charging setup on every repetition. Repeated the 0
and 1 cases with an initial empty lookup before the transaction, 31
repetitions per process. The first support still cost 3.00 → 3.14 ms
(p95 4.46 → 4.39). New recipients require a cold aggregate. With one
prior structure a redelivery cost 1.98 → 2.06 ms. Treat small changes
as unresolved. Four new waves on the initialized empty view took
16.98 → 14.15 ms. Retain lazy initialization so untouched writers
and read-only monitors allocate no projection.

The installed CPU burst trace started with eight structures for 16
recipients. Three batches added four structures each. In one run the old
fixture materialized 672, 928 and 592 rows as completions arrived. The
new trace and regression test require exactly 64, 64 and 64. Both
end with 320 supports. Completion timing may vary. The test checks the exact number of
changed keys.

### Sharded detail

The [operation probe](quickstart.md#check-individual-training-operations)
ran on the same release. Each layout imported its own stopped source.
Each cell used a warm-up, one pair in each order, 80 measured random
donor and review calls per arm and six CPU updates per copy. The
expanded control also passed both fixtures in both orders. Opening roots,
receipts, donor refits, review inputs, learner proof and final roots
matched in all 18 pairs including warm-ups. The second publication
yielded two independently accounted recovery images in every compact
and hybrid case. Values below are compact SQLite → SQLite with Parquet.

| History | Rows/group | Discovery KiB per newest image | Installed MiB after save | Donor ms, median (p95) | Review after reader eviction, median ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| Distinct | 64 | 2,672 → 2,084 | 23.51 → 21.64 | 0.61 (1.29) → 1.18 (2.15) | 0.52 → 4.33 |
| Distinct | 256 | 2,664 → 2,068 | 23.47 → 21.60 | 0.65 (2.36) → 1.12 (2.05) | 2.14 → 3.75 |
| Repeated | 64 | 1,604 → 1,588 | 23.88 → 23.61 | 0.56 (1.38) → 1.05 (1.90) | 0.77 → 3.99 |
| Repeated | 256 | 1,604 → 1,484 | 23.88 → 23.41 | 0.55 (1.13) → 1.17 (2.24) | 1.90 → 4.14 |

The hybrid saved 8% of the installed distinct fixture and 1–2% on
repeats. It lost on median donor and evicted review time in both orders
in every cell. The OS page cache stayed warm. Larger SQLite blocks
also raised review decoding cost. Do not tune the default on these
samples. Publication, save and update order effects were large. For
example, distinct 64-row median updates were 18.48 → 16.28 ms in
one order and 29.07 → 37.31 in the other. Only the prior storage
measurements include the migration peak. No HIP rate follows from
these CPU experiments.

**Selective donor reads.** A separate balanced fixture used 1,536
events, 1,069 active choices and six shards of two 128-row groups.
Restored the stopped source into fresh destinations and checked the
same publication before use. Four processes (old/new/new/old) issued
the same 20 warm-up and 200 measured random donor requests per arm
with alternating layout order. Every serialized parent and refit
agreed across both readers and builds. Medians and p95 in ms over 400
calls per layout per build were as follows.

| Layout | Old median | New median | Old p95 | New p95 |
| --- | ---: | ---: | ---: | ---: |
| Compact SQLite | 0.87 | 0.80 | 2.05 | 1.40 |
| SQLite with Parquet | 4.43 | 1.24 | 7.46 | 2.16 |

The hybrid improvement held in both orders (4.34/4.52 → 1.30/1.18 ms)
and owner CPU (4.41 → 1.25 ms). For an already resolved binding the
reader authenticates the file, proposal, slot, identity and ordinal,
then reconstructs only the selection. Eight open footers cover the six
shards here. A larger random working set can cause more misses. Tests
exercise eviction, replacement and corrupted slots. Keep unbound
repair and full verification separate. The hybrid still spends about
0.45 ms more per donor than the current SQLite control.

### Analytical alternatives

Two earlier local explorations used single-threaded, warm engines with
randomized and reversed orders. Times below are pooled medians in ms.
They isolate query execution. They exclude creating secondary tables,
keeping them consistent and loading a service. No additional database,
server, summary table or training dependency was introduced.

* On 1,536 installed fixture events with six shards and 1,069 active
  choices, 200 random donor requests took 0.91 with compact SQLite, 4.27
  with the previous complete Parquet read, 1.77 with a projected read,
  1.39 with retained footers, 2.94 with DuckDB and 6.05 with chDB.
  The prototype informed the selection path. Its timings do not include
  every integrity check in the integrated reader.
* A separate 131,072-row synthetic projection repeated the physical schema,
  varying generation, recipient, status, matched length, identity and
  selection. The scans below cover 14 queries per layout and the point
  medians cover 160. Only these synthetic scans use the large row groups.

| Shards | Rows per group | DuckDB summary | chDB summary | Reused Arrow handle, one selection |
| ---: | ---: | ---: | ---: | ---: |
| 128 | 128 | 117.22 | 87.29 | 0.62 |
| 4 | 128 | 98.26 | 50.57 | 0.28 |
| 4 | 16,384 | 7.44 | 12.84 | 1.65 |

On the same projected columns in native tables, ClickHouse MergeTree
statistics pruned a generation filter from eight parts to one, taking
7.34 ms down to 4.91 ms with standard granules. The entry filter still
took 11.51 ms. Sorting by entry reduced that to 4.82 ms while the SQLite
index took 0.39 ms. Whole-table statistics can answer a global maximum.
Current qualification needs two per-entry maxima over live alternatives,
including withdrawals. For a single ordinal, EmbeddedRocksDB, Join and
the ordinal-ordered MergeTree took 2.08, 1.39 and 2.42 ms respectively,
against 0.09 ms with indexed SQLite. The native whole-table group summary
took 69.62 ms with SQLite, 5.09 with DuckDB and 11.98 with MergeTree.
Reading the precomputed SQLite result took 0.23 ms before maintenance.

Keep evidence in occurrence order and retain the small, byte-bounded
groups for donor testing. Larger groups favor scans and can amplify
individual reads. Keep DuckDB optional for analysis on sealed copies.
The checked join validates status, matched length and prefix per ordinal
as well as identity, entry, generation and representative. A swapped
pair can preserve grouped totals. Duplicate, null, missing and stale rows
must fail. A separate check on the sealed 1,536-row fixture matched all 45
groups. The open SQLite reference took a median 70.4 ms (10 calls).
Across five fresh processes each, DuckDB took 534 ms attached to the
index and 524 ms with the checked join, including Python startup.
The corresponding CPU medians were 464 and 492 ms. Importing DuckDB
accounted for 106 and 111 ms of wall time. Loading the local extension,
opening inputs and executing the queries took 337 and 314 ms. Maximum
process high-water marks were 79.4 and 86.8 MiB. No block outputs were
observed. This is a small in-memory working set. The difference between
these two fresh-process timings is inconclusive. Larger-scale spill and
startup costs remain open under the [measurement contract](contracts/measurement.md#sqlite-and-parquet).

## T127 — Historical review

A point review needs the original, binding and decision. The Parquet
reader now skips the stored guest, publication, proposal and export
envelope. A reader may retain the last projected Arrow group up to
4 MiB. Shard replacement, eviction or reader closure invalidates the
projection. Each request rechecks the file identity, block metadata
and SQL fields and produces independent mutable Python data. Export,
reactivation and verification still read complete evidence. Both
compact readers now reject an occurrence index that redirects a page
request to a valid neighbouring slot.

An isolated CPU check compared the `fc0fe4cf` wheel with the changed
Python reader against one sealed 640-event Parquet publication. Each
event covered 5,000 signed positions. The publication used 128 rows per
group and two groups per shard. On one pinned core, first validate
each audit against the digest of the corresponding full record's
key, data and decision. Then time three passes per pattern and report
the median pass mean. The shuffled pass uses a seed-47 sample without
replacement. The repeated pass uses ordinal 5.

| Request pattern | Previous ms per audit | Projected ms per audit |
| --- | ---: | ---: |
| Ordered | 3.64 | 0.54 |
| Shuffled | 3.81 | 1.95 |
| Repeated | 3.47 | 0.39 |

The previous build ran first in this preliminary check. Keep its
results separate from the counterbalanced measurements below.

### Repeated release comparison

The [isolated CPU job](https://github.com/grugnog/oeis-learn/actions/runs/52165329358/job/161308231365)
ran the same requests on one pinned core with two installed release
wheels, `fc0fe4cf` and `56ffad52`. The latter is the test merge of
`ad442170` on PR #91. The temporary [job definition](https://github.com/grugnog/oeis-learn/blob/ad4421701ec6eb69cc0364369ddd1d9eb746b9b6/.github/workflows/cpu.yml#L137)
preserves the exact commands. Each process opened the same sealed
publication and verified the full stream. All four record digests
agreed. The first pair ran previous then updated, the second reversed
that order. Each cell is the median of three pass means in milliseconds
per review. The last column compares the medians of six pass means per
wheel. Thread CPU medians agreed with elapsed time within 0.002 ms.

| Pattern | Previous first | Updated second | Updated first | Previous second | Time reduction |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ordered | 1.880 | 0.321 | 0.322 | 1.838 | 82.7% |
| Shuffled | 1.880 | 0.720 | 0.723 | 1.847 | 61.3% |
| Repeated | 1.890 | 0.310 | 0.314 | 1.832 | 83.3% |

The smaller gain on shuffled reads fits the cost of switching projected
groups. The [operation probe](quickstart.md#check-individual-training-operations)
then compared the two installed layouts on distinct and repeated histories
on the same runner. It used one warm-up and two measured pairs in opposite
orders at each size. All 12 pairs including warm-ups matched, with two
independent saves per arm. Each cell below gives the median and p95 of 80
calls in milliseconds. Eviction clears reader state before the request.
The operating system's page cache stays warm.

| History | Group rows | Layout | Random review | Review after eviction | Donor |
| --- | ---: | --- | ---: | ---: | ---: |
| Distinct | 64 | SQLite | 0.288 / 0.469 | 0.416 / 0.451 | 0.507 / 0.569 |
| Distinct | 64 | Hybrid | 0.896 / 1.205 | 1.065 / 1.096 | 0.729 / 0.853 |
| Repeated | 64 | SQLite | 0.335 / 0.582 | 0.504 / 0.552 | 0.464 / 0.511 |
| Repeated | 64 | Hybrid | 0.959 / 1.188 | 1.135 / 1.173 | 0.664 / 0.705 |
| Distinct | 256 | SQLite | 1.809 / 2.654 | 1.775 / 1.826 | 0.519 / 0.767 |
| Distinct | 256 | Hybrid | 0.560 / 1.074 | 1.219 / 1.287 | 0.730 / 0.791 |
| Repeated | 256 | SQLite | 1.511 / 2.090 | 1.478 / 1.527 | 0.471 / 0.617 |
| Repeated | 256 | Hybrid | 1.307 / 1.450 | 1.494 / 1.558 | 0.682 / 0.723 |

Group size changes the review comparison. The compact reader can
reuse split blocks up to 128 rows and 128 KiB. The 256-row setting can
lose that shortcut. Hybrid donor reads remain slower in all four cells.
These are small, warm diagnostics. They cannot decide SC-008 or predict
sustained training rates.

On the [2,048-event cut](capacity.md#long-position-cuts) at 128 rows per
group, full review took 1.445 seconds on SQLite and 2.733 on the hybrid.
Preview took 31.71 and 32.38 seconds, installation 7.14 and 7.03, and the
next save 0.140 and 0.144. Each arm ran once. The hybrid's first image
saved only 52 KiB over compact SQLite here. Both added more bytes per
repeated event than the source. Keep both experimental and investigate
the shared costs before scheduling a long trial.

## T127 — Repeated event storage

The [page breakdown](capacity.md#cost-of-a-repeated-event) identified
duplicate links in both layouts. The [installed writer](../../crates/oeis-core/src/discovery/migration/publish.rs)
now records the first reusable recipient's ordinal as the owner of a
proposal. A second recipient of that proposal can share the owner.
A new attempt with the same fitted program retains its own identity.
The original comparison owner can differ from the first reusable
recipient. A withdrawn or unavailable original stays in the archive.

The owner and recipient form a unique route. Foreign keys bind both
directions of the link. The deferred direction closes in the same
transaction as the block. A live proposal can have a null owner. This
costs a small index entry for each such proposal and allows SQLite
to enforce the reference on imported events. The existing audit
profiles also share repeated reasons. The database reconstructs
the exact proposal and evaluation identifiers for the reader.

Point queries seek the full 32-byte audit identity and check its
canonical spelling. Review pages use the existing persisted order.
The former status, entry and ordinal index did not supply that order.
Building the final status counts now scans the rows once. The standalone
evidence experiment still needs its own identifiers because it has no
active publication. New private stages pin `ordered-publication/v6`.
The SQL range seal binds each owner and the resolved public identities.
The application uses bundled SQLite. An external SQL client reading
the installed `evidence_occurrences` view needs SQLite 3.41 or later
for the built-in `unhex` function.

### Paired operation checks

The [hosted job](https://github.com/grugnog/oeis-learn/actions/runs/52169712854/job/161322494049)
installed release wheels from `bc066038` and `b862a3e2` (the test
merge of `6f832356`). The [temporary workflow](https://github.com/grugnog/oeis-learn/blob/6f832356bbfc31f09b9ff25b464ea7dec31afe66/.github/workflows/cpu.yml#L137)
used the existing [operation probe](https://github.com/grugnog/oeis-learn/blob/0b0fdab713251a1c4094e5e1c3f477f21480cd4a/specs/010-reduce-discovery-storage/operation_probe.py) on one CPU core.
Each build installed both layouts from the same stopped source per case,
with 128 rows per group and two groups per shard. Cases used 301 events
with distinct programs or 640 events repeating 64 programs. Each trial
started with a fresh copy. The warm-up and four measured rounds agreed
on decisions, roots, inputs, receipts and all six learner updates.
All 40 copies had two recovery points after saving.

The builds alternated which ran first. The layout order also alternated.
Times below are milliseconds per call, previous → updated. Each cell
uses the median of the four within-round medians. Calls are per build,
case and layout after warm-up. Eviction cleared the application readers.
The host file cache remained warm.

| Operation | Calls | Distinct SQLite | Distinct hybrid | Repeated SQLite | Repeated hybrid |
| --- | ---: | ---: | ---: | ---: | ---: |
| Open | 4 | 600.03 → 599.33 | 594.75 → 594.38 | 102.25 → 100.20 | 102.33 → 100.12 |
| Receipt | 160 | 0.531 → 0.453 | 0.590 → 0.500 | 0.532 → 0.505 | 0.569 → 0.537 |
| Donor | 160 | 0.456 → 0.377 | 0.748 → 0.691 | 0.428 → 0.407 | 0.705 → 0.714 |
| Historical input | 160 | 0.250 → 0.257 | 0.948 → 0.963 | 0.310 → 0.320 | 1.053 → 1.065 |
| Input after eviction | 160 | 0.545 → 0.554 | 1.191 → 1.196 | 0.708 → 0.714 | 1.298 → 1.306 |
| Save | 4 | 94.77 → 93.82 | 91.09 → 90.98 | 95.50 → 94.27 | 97.27 → 94.01 |
| Enqueue | 40 | 1.658 → 1.664 | 1.682 → 1.683 | 1.804 → 1.836 | 1.809 → 1.819 |
| Publish | 80 | 1.281 → 1.265 | 1.256 → 1.258 | 2.777 → 2.770 | 2.774 → 2.775 |
| Refresh | 40 | 0.169 → 0.164 | 0.171 → 0.164 | 0.057 → 0.058 | 0.057 → 0.058 |
| Learner update | 24 | 10.83 → 10.71 | 11.26 → 10.84 | 24.75 → 24.15 | 24.34 → 23.71 |

Relative changes below are the median of the four paired changes.
Receipt times fell by 4.8–14.8%. Donor reads improved in three cells
and cost 1.5% more on the repeated hybrid. Publication ranged from
1.3% faster to 0.1% slower. Learner updates took 1.8–3.2% less time.
These small samples do not establish a training throughput gain.

Warm historical lookups cost 1.8–3.7% more. After eviction the penalty
was 0.3–1.8%. The full 2,048-event metadata aggregate now resolves
proposal and evaluation IDs through the owner. It took 3.4–3.5 ms
versus 0.9–1.0 ms on the baseline host. These measurements
used different hosts, so the cost of the extra lookups is uncertain.
The installed query-plan tests check indexed origin and route lookups.
Retain the space saving for the next comparison and track larger
review and aggregate reads there.

One repeated hybrid pair took 262 and 329 ms to save, while the other
three pairs stayed between 93 and 98 ms. Both processes used about
66 ms of CPU on the slow pair. Both also took longer to reopen.
All four pairs count. The save median changed by −3.3% in elapsed
time and −0.5% in CPU time. The source of the extra wait is unknown.

### One block of 40,100 events

The [CPU comparison](quickstart.md#compare-long-histories-on-cpu)
used the `92558c3d` release wheel on a Linux VM with an Intel Xeon
Platinum 8573C, a four-core quota, 16 GiB of memory, CPython 3.12.14,
PyTorch 2.15.0+cpu and PyArrow 27.0. SQLite went first at 2,048 events.
The hybrid went first at 40,100. Both used one worker, 128 rows per group,
two groups per shard and request seed 10073. No builds or other tests
ran alongside the measurements.

At each size both installations matched the independent importer's
ordered export, historical decisions, review order and expected
restored state. At 40,100 events, 39,618 were reusable. The other 482
kept their missing-history status without earning new credit. These
are historical classifications. The live ledger had no pending checks.
All 64 entries retained support. Both readers agreed on the review
inputs, sampled records, aggregates, receipts, donors, executable replay
of one supported entry and next unsaved optimizer update including RNG.
The second save republished the restored learner before that update.

Elapsed seconds per operation. Preview includes the checks and seal.
Installation reuses the sealed stage and verifies it in a fresh process.
Reopen then uses the current process. The host file cache was left
warm. Review walks the ranked inputs and hashes them. No qualification
workers or training loop ran during the timed reads.

| Operation | 2,048 SQLite | 2,048 hybrid | 40,100 SQLite | 40,100 hybrid |
| --- | ---: | ---: | ---: | ---: |
| Preview | 33.334 | 36.275 | 680.891 | 667.615 |
| Install | 7.326 | 6.571 | 76.432 | 78.111 |
| Reopen | 0.172 | 0.181 | 2.508 | 2.117 |
| Ordered export | 2.494 | 2.743 | 59.064 | 48.058 |
| Metadata aggregate | 0.0039 | 0.0040 | 0.0798 | 0.0697 |
| Full review inputs | 1.406 | 4.028 | 62.643 | 93.199 |
| Next save | 0.161 | 0.189 | 2.701 | 2.350 |
| Replay | 0.629 | 0.387 | 4.050 | 2.789 |

The 40,100-event preview, install and reopen took 759.83 s on SQLite
and 747.84 s on the hybrid. The observed 1.6% difference reversed the
order at 2,048. Neither comparison establishes an import speed advantage.

Shard modification times give a rough check on progressive write cost.
The intervals from shards 1 to 51, 51 to 101 and 101 to 151 took 141,
144 and 143 seconds for 50 shards of up to 256 events each. About 222 s of
preview remained after shard 157. This includes verifying the copied
publication, reconciling the target and sealing the stage. A forecast
from shard production alone would miss about a third of preview.

Median / nearest-rank p95 milliseconds on the 40,100-event copy.
Calls per layout used identical requests. With eight pages, p95 is
the largest observation.

| Request | Calls | SQLite | Hybrid |
| --- | ---: | ---: | ---: |
| Random event | 50 | 1.782 / 2.226 | 2.705 / 3.725 |
| 64 random events | 8 | 120.252 / 265.757 | 180.735 / 231.154 |
| Active receipt | 50 | 0.700 / 1.416 | 0.583 / 0.941 |
| Donor | 50 | 0.649 / 1.317 | 0.958 / 1.199 |

**Implications.** Compact SQLite used the [smaller discovery image](capacity.md#one-block-of-40100-events)
and had lower median point, page and donor latency. On the hybrid,
the ordered export took 19% less elapsed time, but reconstructing
review inputs took 49% more. The hybrid also had a smaller working
database, lower observed peak and a shorter save. These operations
occur at different frequencies. Adding the diagnostic times together
would misrepresent training throughput.

Review time per source event rose from 0.69 to 1.56 ms on SQLite and
from 1.97 to 2.32 ms on the hybrid. The [SQLite reader](../../src/oeis_learn/evidence_store.py)
can retain up to 16 eligible decoded groups. At 128 rows per group,
2,048 events fit that count and 40,100 require at least 314 groups.
The [Parquet reader](../../src/oeis_learn/evidence_parquet.py) retains
one review projection. Cache misses are a plausible contributor.
The run did not count them. If review becomes limiting, measure reuse
in ranked order before changing the cache budget.

Each size ran once per layout. The VM reported 2.7% aggregate CPU
steal time during the command and 54 ms of cgroup throttling. The
disk sampler ran in a separate process and traversed more files for
the hybrid. These are diagnostic observations with warm host caches.
They cannot decide SC-005, SC-008 or adoption. Keep compact SQLite as
the control for the outstanding comparison. Prioritize representative
inputs with varied reuse before extrapolating to the workstation.

## Installed validation

For T194–T199 the installed release wheel at `77ad3ef9` passed the
[CPU suites](../../tests/README.md) with PyArrow and DuckDB available.
The parallel group passed 1,331 tests, the serial group 45, offline AMD
compilation one and CPU kernel interpretation five. The first parallel
run found two layout tests that still called the previous private commit
interface. Both now exercise the real grouping and verify rejection of
an incorrect preceding hash. The entire parallel group passed on rerun.
The serial group included the 8,193-job interrupted recovery comparison.
Offline compilation emitted the Triton default FP fusion warning.

The Rust workspace passed 136 tests and the native library configuration
with PyO3 passed 26. CLI checks, the installed guest outside the checkout
and the position, WASM, step and timing probes passed. Formatting checks
passed for all changed Rust files. The workspace-wide formatting check
reported existing differences in six untouched files. No HIP tests or
operator data were used for this phase. See the [CPU profiles and worker
trials](import.md#direct-import-cpu-work-2026-12-28) and
[sampling rehearsal](validation.md#local-held-out-rehearsal-2026-12-28).

For T193 the [workstation comparison](quickstart.md#run-the-401000-event-comparison-on-the-hip-workstation)
ran the installed CPU wheel at `92558c3d` on 64 and 2,048 events in a
network-isolated Python 3.12 Docker container. The application sources
were unchanged. Both layouts agreed with the independent importer and
with each other through the second save, replay and the next learner
update. The 2,048-event case took 162 seconds. The combined review ZIP
was 81 KiB. The cloud kernel did not expose child lists under `/proc`,
so peak samples could miss open, unlinked files in subprocesses.
All 159 focused CPU tests passed. They include Podman argument and
mount checks with a test double, partial reports after a failure and
exclusion of private files. A final container check at 64 and 640 events
confirmed the first result persisted before the second started. Both
used the same catalog fingerprint. The ROCm image and 401,000-event
case remain untested here.

The host and container generated identical ordered format-6 event IDs,
optimizer checkpoints and SQL dumps of the source, history and catalog.
The catalog files differed bytewise with Python's SQLite 3.53.1 and
3.46.1. Reusing the container catalog with the host source reproduced
the container's ordered evidence digest. Receipts bind the physical
inventory. Compare digests within the same fixture and use the recorded
catalog hash when comparing runs. Reprocessing the prior 2,048 and
40,100-event reports with the stricter classification checks reproduced
the previous sizing summary exactly.

At `92558c3d` the [single block study](#one-block-of-40100-events)
and its 2,048-event baseline finished in 37 min 20 s combined.
The 40,100-event case alone took 35 min 15 s. All ten focused tests
passed after timing. They cover the streaming
control against the expanded importer with and without missing history,
charge reconciliation, independent saves, changed comparison settings
and peak sampling with limited process visibility.

The [T189–T191 CPU run](https://github.com/grugnog/oeis-learn/actions/runs/52169712854)
passed 135 Rust workspace tests and 25 PyO3 library tests. The installed
wheel passed 1,306 parallel checks including DuckDB and Parquet, 45 serial
checks including recovery under pressure, one offline AMD compilation
and five Triton interpreter checks. The comparison runner first repeated
four CPU probes and 25 focused checks. The [image smoke test](https://github.com/grugnog/oeis-learn/actions/runs/52169712831)
also passed. The cloud shell failed during startup, so validation used
GitHub-hosted CPU runners. No HIP trial or workstation migration ran.

For T187–T188 the original cloud executor failed to reconnect during
the release rebuild. [GitHub's CPU runners](https://github.com/grugnog/oeis-learn/actions/runs/52165329358)
ran the complete CPU groups at the same test merge on separate hosts.
Timing ran on its own runner after compilation. The four probes, shell
and CLI checks, wheel outside the checkout, 135 Rust workspace tests,
25 PyO3 library tests, 1,303 parallel tests with PyArrow and DuckDB,
45 serial tests, one offline AMD compilation and five interpreter tests
passed. The [workstation image smoke check](https://github.com/grugnog/oeis-learn/actions/runs/52165329385)
passed on CPU, including profiler capture and worker replacement. This
does not supply hardware confirmation or a timing comparison between
hosts. The larger migration gates below remain open.

The Phase 13 release wheel at `fc0fe4cf` passed all four scoping
probes, 135 locked offline Rust workspace tests and 25 PyO3 library
tests. Shell and CLI checks and the installed guest outside the checkout
passed. The installed Python groups passed all 1,349 CPU checks
(1,298 parallel, 45 serial, one offline AMD compile and five Triton
interpreter tests). This includes the two layouts, independent recovery,
8,193 suspended jobs, the checked DuckDB join, the group trace and
learner replay. Triton warned about a future floating-point fusion
default. The two HIP-only tests were excluded. Production migration
and release remain on hold.

The earlier installed CPU wheel at `5ecdaf38` passed the four scoping
probes, the locked offline Rust workspace (135 tests), the PyO3 library
configuration (25 tests), CLI and shell checks and an installed-guest
run outside the checkout. With the optional DuckDB and PyArrow readers
available, the full Python groups passed 1,272 parallel, 45 serial,
one offline AMD compilation and five Triton interpreter checks, 1,323
total. This includes recovery with 8,193 parked jobs. The only warning
was Triton's future floating-point fusion default. No HIP work ran.

The earlier installed build `549e3af0` passed the same groups before
the full-review correction. The isolated experiments used the release
wheel at `cde49ac2` and matching measurement drivers, with no concurrent
suite or build. After the correction we reran both 9,049-event layouts,
checked every work field against that earlier cut and repeated the
full test groups. The smaller timing panels retain their original
revision. See [local reproduction](quickstart.md#local-retention-and-recovery-checks)
and [test group definitions](../../tests/README.md). These results
cover the local part of T081. Its workstation and release conditions
remain open.

At `61e237aa`, the locked offline workspace passed 135 Rust tests and
the PyO3-enabled library passed 25. The installed release wheel passed
the command checks and the guest check outside the checkout. With
DuckDB and PyArrow present, pytest passed 1,212 parallel cases, 45
serial cases, one offline AMD compilation and five interpreted kernels
(1,263 in total). Triton warned about its future floating-point fusion
default. All four scoping probes passed. The isolated operation pairs
and six sizing runs finished before the suites started. No HIP device
was used.

The installed release wheels at `dbb764b5` and `0a71e77c` each passed
the command checks and the standalone guest check from outside the
checkout. On each revision the locked offline workspace passed 135
Rust tests. The PyO3 build also passed the focused verifier test for
sparse row IDs and SQL storage classes. Pytest passed 1,209 parallel
cases, 45 serial cases, one offline AMD compilation and five interpreted
kernels, or 1,260 cases per revision. The optional DuckDB and Parquet
dependencies were present. Triton warned about its future fusion default.
All four scoping probes passed. The timed comparisons and peak trials
ran separately from the suites. No HIP device was used.

The CPU release wheel at `8f51c92f` passed the CLI checks and the
installed-guest check from outside the checkout. Cargo passed 135
workspace tests with the lockfile. Pytest passed 1,203 parallel and
45 serial cases, one offline AMD compilation check and five interpreter
checks, 1,254 in total. The only warning was Triton 3.9's notice
about the future floating-point fusion default. No HIP code ran.
The main timing panel completed before the test suites started.
See the [installed procedure and measurements](import.md#installed-publication).

## Holds

The [same-build training controls](validation.md) remain inconclusive
under T022. T089 permits isolated CPU sizing, import correctness and
recovery on disposable copies. The operator also authorized the isolated
CPU evidence comparison with SQLite as the control and the individual
operation checks. The [short workstation diagnostic](quickstart.md#compare-real-format-6-samples-and-trace-hip)
combines isolated samples with the existing HIP trace. Sustained training
comparisons, layout selection, release qualification and production
migration remain on hold.

Repeat the small direct chain on any replacement writer or layout.
Verify full reporting, independent historical reads and rollback under
the original producer. Before scaling, check the capacity model on
representative cuts. The [401,000-event preflight](capacity.md#large-source-preflight)
and [installed cuts through 40,100](capacity.md#one-block-of-40100-events)
did not establish a safe installation margin on the original volume.
Both full fixture installations and the held-out cuts now include the
next save. Neither provides a peak upper bound for the entire archive.
Absolute time through first cold restore remains unknown. T082 requires
a separate decision.

## Phase 15 — Workstation evidence and CPU protocol

### Reconciliation of the two workstation reviews

Recomputed the controlled summary and the held-out sample summaries, growth
and forecasts from the uploaded JSON. The 401,000-event run at `6d6f29ee`
took 9,434 seconds including the small control and oracle. The held-out
run at `3bea6980` took 55.5 seconds excluding image setup. Both used one
checker, 128 rows per group, two groups per commit and PyArrow 27.
Neither measures sustained training. They predate the changes below.

| Input | Format 6 bytes | SQLite discovery bytes | Hybrid discovery bytes | Installed after second save, SQLite / hybrid MiB |
| --- | ---: | ---: | ---: | ---: |
| 401,000 controlled | 223,703,040 | 201,551,872 | 217,526,272 | 800.66 / 779.46 |
| 862 spread | 6,696,960 | 3,555,328 | 2,531,328 | 27.62 / 24.43 |
| 1,724 including siblings | 11,370,496 | 5,746,688 | 3,362,816 | 38.60 / 31.24 |

Both pass the gross size comparison on these fixtures with zero
allowance. This result covers the tested inputs only. T127 remains open. Each
discovery figure counts one image with required commits and segments.
Installed totals include the working copy, rollback, learners and both
independent saves. Sealed staging is separate. Observed extra peaks
through replay were 1,188/1,127, 34.7/34.0 and 53.5/38.5 MiB, respectively.
Sampling gives lower bounds. Some process descriptors were inaccessible
on the controlled run and the larger SQLite sample.

The controlled run had 64 results, 396,180 reusable occurrences and
4,820 pending with missing history. Both arms matched the independent
order, rank, classification, roots and each other's complete work,
including executable replay and the next optimizer step.
Preview plus install took 3,376/3,392 s. Publication verification and
stage restoration together accounted for 1,222/1,188 s. The run
predates the [direct CPU changes](import.md#direct-import-cpu-work-2026-12-28).

Both new samples match the stopped publication and both original
row-set digests from `2db350cf`. The sampler excluded the 233 original
results and 595 template keys. The two new cuts share 689 results and
607 entries across 45 generations. Their rowid thirds were 296/282/284
and 1,138/293/293. The second includes the first and intentionally adds
early siblings. Neither captures full fan-out. Recorded order, decisions,
evidence, membership, learning, lookup results, reopened export after
second save and next-step proof matched. Real programs were not executed
again. Of 1,724 occurrences, 126 were reusable, 721 had incomplete
coverage, eight stopped at the old cap and 869 had main-entry evidence
only. There were no quarantines. Counts are per occurrence.

The larger sample needed 8.68/8.58 s through installation. Median donor
latency was 0.199/0.406 ms, receipt 0.207/0.252 ms and historical lookup
0.472/0.848 ms. Full review took 317/1,045 ms. All 100 paired donor
requests across the two cuts favored SQLite. Both studies ran each
configuration once. Reversing order across different inputs cannot
establish timing equivalence. The larger cut's SQLite object table
fell from 3,764,224 to 1,056,768 bytes with 565,248 allocated bytes of
shards. Extra history and templates cost 5,422/2,542/965 bytes per added
occurrence in format 6, SQLite and hybrid respectively. This diversity
makes the hybrid the leading candidate for further tests. Keep SQLite
as the control and all adoption gates open.

### Local protocol

Freeze application control `3bea6980`. Use disposable direct format-6
copies, seed 10073, one checker, 128 rows per group. Compare the
hybrid with 2, 8 and 32 groups per shard and compact SQLite at 2.
Use 2,048 mixed events for sizing and reads, 640 long and 1,069 balanced
for import diagnostics. Preserve each ordered oracle, support, donor
requests, receipts, saved stream and next learner proof. Separate first
access with empty reader caches from repeats. Keep the host page cache
uncontrolled. Run in both orders on an otherwise idle executor, isolate
profiles from timing, collect CPU and wall time, and repeat close calls.
Count training requests separately. Do not convert diagnostic medians
into release confidence bounds.

### What migration verifies

Profiled the source comparison and stage reconstruction separately
with Python's call profiler. The probes ran outside the timing panel
on the control and the development version of the same code. Counts
include the underlying Python encoder and SHA-256 constructor, so they
include other work in those passes too.

| Input and pass | JSON encodings, before → after | SHA-256 calls, before → after | Binding identity calls, before → after |
| --- | ---: | ---: | ---: |
| 640 SQLite, publication | 18,371 → 17,731 | 2,699 → 2,064 | 1,280 → 704 |
| 640 hybrid, publication | 18,376 → 17,736 | 2,694 → 2,059 | 1,280 → 704 |
| 640 hybrid, stage | 1,925 → 1,925 | 1,281 → 646 | 0 → 0 |
| 1,069 hybrid, publication | 33,927 → 32,858 | 5,354 → 4,294 | 2,138 → 2,138 |
| 1,069 hybrid, stage | 3,216 → 3,216 | 2,139 → 1,079 | 0 → 0 |

The canonical record already contains its key and input data. Compare
the entire source pair including the field boundary against those bytes.
Re-encoding the copied pair separately was redundant. Ordinary Python
equality would miss changes such as false versus zero. Hash each verified
guest object once per block and check the digest claimed by **each** row.
The stage still decodes all groups and reconstructs the ordered chain.

On each format-6 pass, remember at most 128 successful executable checks
by exact structure, assignment, WASM and literals. Large inputs bypass
that cache. In the 130-event regression test this requires 64 native
reconstructions on each independent pass. A changed assignment on the
65th event fails. Use a separate binding cache during publication
verification. Every prepared record still gets its own validation. No
result from preparing the stage can approve that stage.

### Interrupted migration and recovery

The [fault tests](../../tests/test_installed_evidence.py) interrupt the
same preview after the first commit, inside the last shard, after sync,
after rename, after indexing and after the final commit. The first six
events stay committed. Only the uncommitted three can repeat. The final
resume needs no qualification. The test damages private orphan files
between retries and checks both database cuts and the unchanged prefix.

Found a gap on apply retries. A changed group number in the private
installation could survive if the outer checkpoint was resealed. An
identical rollback file could also be a hard link to the original.
On retry, require independent retained files and check the destination's
own generation, roots, learner continuation, evidence inventory and
ordered blocks against the approval. This additional full evidence
read is confined to retrying a private or already published installation.
The normal install still requires a fresh-process restore before rename.

After relocation, each recovery stands alone. Two damaged generations
cannot be combined to form a usable one. Losing the newest one permits
fallback to the older complete pair, then saving generation three with
generation one as its parent. The original rollback still opens with
unchanged evidence. These checks cover small disposable copies. They
leave [production readiness](quickstart.md#before-scheduling-a-full-migration)
open.

### How often training reads history

The [CPU replay](quickstart.md#count-historical-reads-during-training)
uses actual fitting, evaluation and learning with fixed batches of
worker replies. The fixture has 32 historical events, a verified donor,
near misses and a restored job. It deliberately exercises reuse on a
small support set. Patching the read boundaries happens only in the
probe. It counts logical requests, including nested ones, independent
of whether their pages were in memory.

| 16 pages, per layout | Transfer enabled | Transfer disabled |
| --- | ---: | ---: |
| Submissions | 376 | 376 |
| Model / independent / edits / transfers | 127 / 127 / 97 / 25 | 127 / 127 / 122 / 0 |
| Fit worker replies / fits | 549 / 264 | 549 / 258 |
| New verdicts / new eligible | 72 / 6 | 108 / 9 |
| Optimizer steps / saves | 17 / 2 | 17 / 2 |
| Donor requests / distinct | 23 / 6 | 0 / 0 |
| Nested historical selections / distinct | 13 / 3 | 0 / 0 |

With transfer, 23 refits used a donor and two transfers were mutations.
There were 61.2 donor requests per thousand submissions, of which 34.6
per thousand needed historical selection. All were in editing. Neither
updates nor saves issued these requests. No live page, receipt, full
verification or review queries crossed the instrumented boundaries.
After restoring each layout, separate cold and warm probes included
four donors, four receipt requests, four reviews and a page with a
duplicate and reversed ordinals. Each policy matched across layouts
on ordered requests and answers, fits, checkpoints, roots and next
learner proof. The policy difference is a control for access patterns.
No learning or training throughput decision follows from 16 pages.

### Repeating the installed comparisons

Use the [input and pilot instructions](import.md#inputs-and-controls)
with separate installed wheels at `3bea6980` and `bd32f0a3`. Add
`(2048, "balanced")` to the frozen inputs. Set `measure_phases=True`
in both pilots. Preload Torch Dynamo and, for the hybrid, PyArrow
Parquet before starting the clocks. For the 640 and 1,069 cuts run
both builds on each layout, then reverse the entire order. On 2,048
run the new wheel on SQLite, then the hybrid with `shard_groups`
set to 2, 8 and 32. Reverse those four runs too. Compare complete
`work` objects per cut with the original control and check that the
two recovery images have no shared files. Record the installed
inventories separately from stage and timing. Independent destination
names and saved timestamps can move SQLite page boundaries.

### Shard size on 2,048 balanced events

Both orders used the same 16 groups of 128 events. The 32-group limit
produced one half-full shard. The installation test measures one initial
copy and two separate saves by the second inventory. The tables give
allocated KiB (1,024 bytes), with ranges where the two observations
differ. Discovery includes the first image and its required shards.
Recovery is included in the installation, which excludes the stage.

| Layout and groups per commit | First shard count | Shards KiB | Discovery KiB | Two recoveries KiB | Installed after save KiB | Longest commit s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite 2 | 0 | 0 | 9,380 | 25,756 | 47,464–47,468 | 1.95 |
| Hybrid 2 | 8 | 512 | 7,388 | 21,768–21,772 | 40,972–40,980 | 2.46 |
| Hybrid 8 | 2 | 500 | 7,372–7,376 | 21,740–21,748 | 40,940–40,956 | 8.28 |
| Hybrid 32 | 1 | 496 | 7,372 | 21,736 | 40,936–40,940 | 13.40 |

Time through installation includes the fresh-process restore. The
CPU column measures the parent during that same interval and excludes
the separate process. Reopen is a later in-process operation. Report
the median of the two observations for each operation, pooling the
50 requests per run for points, donors and receipts and the eight
64-ordinal requests per run for pages. All times below are wall
milliseconds except the two seconds columns.

| Layout | Install incl. preview s | Parent CPU s | Reopen | Save | Replay | Export | Review | Point | Page | Receipt | Donor |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| SQLite 2 | 29.91 | 24.63 | 430 | 262 | 575 | 1,835 | 991 | 0.97 | 60.98 | 0.58 | 0.55 |
| Hybrid 2 | 29.90 | 24.73 | 381 | 236 | 512 | 1,769 | 1,494 | 2.31 | 77.18 | 0.65 | 0.81 |
| Hybrid 8 | 30.46 | 25.25 | 385 | 258 | 588 | 1,577 | 1,755 | 2.32 | 81.10 | 0.69 | 0.96 |
| Hybrid 32 | 30.70 | 23.95 | 434 | 258 | 588 | 1,690 | 1,626 | 2.34 | 81.63 | 0.65 | 0.88 |

A larger file reduces the number of directory entries, opens and
replicas. The 8-group limit saved 12 KiB in the shards. Raising it
to 32 saved another 4 KiB. Review and random lookup still favored
SQLite. The few percentage points separating installation times here
do not resolve a winner. The rollback cost of an interruption grows
with uncommitted work. At full packing, two, eight or 32 groups per
shard require at least 117,073, 29,269 or 7,318 files for the census
per recovery image. Byte limits can force earlier boundaries. Retain
two groups for comparisons with existing studies and leave the staged
importer's eight-group default unchanged. Neither the cost of that
many files nor a complete 32-group commit was measured here.

### Donor cache economics

Keep the selection projection in each authenticated hybrid reader, up to
32 groups and 4 MiB of Arrow buffers. There is no second durable index.
A file eviction or replacement drops all its projections. Every request
still checks file identity, sizes, indexed row, proposal and binding.
Restore a fresh history before returning it. The tests cover mutation,
damaged slots, replacement, eviction and a projection over budget.
The byte cap excludes Python bookkeeping and the pre-existing reader
and review caches. Oversized projections remain readable.

Isolated the effect on the new build with the same 1,069 installed
choices, five files, two groups per file, seed 10073 and 192 random
donors (182 distinct). Hash requests and returned parents outside
the clocks. Start a fresh archive session per arm. For the first pass,
close the reader's group cache before each request. SQLite has no
equivalent Arrow state to clear. Leave the operating system and
SQLite page caches alone. Run a warm-up pass and repeat the same
requests. Compare SQLite, the hybrid with the projection budget set
to zero, the normal hybrid and each hybrid with only one open file.
Repeat the entire order reversed, then do both directions again.
The zero budget and single file are test overrides in the private
process. No tuning flags were added to training.

| 768 requests per pass | First pass median µs | Repeat median µs | Repeat p95 µs | Repeat CPU median µs |
| --- | ---: | ---: | ---: | ---: |
| Compact SQLite | 460 | 460 | 995 | 462 |
| Hybrid, selective reads | 1,415 | 1,015 | 1,621 | 1,018 |
| Hybrid with reuse | 1,400 | 674 | 1,182 | 678 |
| One file, selective reads | 1,349 | 1,310 | 1,990 | 1,314 |
| One file with reuse | 1,370 | 1,474 | 3,088 | 1,477 |

The ordinary reader retained 234,281 bytes. Each of its four repeat
medians improved, with a 34% reduction in the pooled median. The
first-read cost barely changed. SQLite is still faster. With forced
eviction the median regressed 13%, and the tail moved more. The
preceding warm-up pass in that same test gave a much smaller difference
(1,337 vs 1,347 µs). Memory reuse is sensitive to locality.

A follow-up kept the normal eight-file reader and built 67 shards from
the same choices by using groups of eight rows for this diagnostic
only. The same request and answer digest matched every arm. Three
cached / uncached / uncached / cached sequences gave 1,152 calls per
condition per pass. Repeat medians were 1,351 vs 1,338 µs, p95
2,086 vs 2,049 µs. CPU medians were 1,354 vs 1,342 µs. Three of six
paired repeat medians favored each setting. This small difference
does not establish an advantage with little reuse. The smaller groups
also change the amount of data read per miss. Keep the bounded
projection for repeated donors. Avoid paying a second persistent
SQLite storage and consistency cost for every occurrence.

### Import and verification timings

Isolated the 32 runs from builds, other tests and profiles. Use the
[previous pilot](import.md#inputs-and-controls) environment with one
checker and the four-core quota. No comparisons were discarded. After
the slow 21.64 s control run, repeated both 1,069-event layout pairs
in both orders. These totals are medians across runs within each
build. The preview and install wall clocks are added **within** each
run before taking the median. Parent CPU excludes subprocess time.
Verification and stage reconstruction are included in the totals.

| Events and layout | Pairs | Verify s, old → new | Restore stage s | Through installation s | Parent CPU s | Wall reduction |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 640 SQLite | 2 | 3.16 → 2.70 | 0.69 → 0.70 | 13.23 → 12.50 | 8.74 → 8.03 | 5.5% |
| 640 hybrid | 2 | 3.29 → 2.28 | 0.80 → 0.64 | 14.28 → 12.13 | 9.77 → 8.00 | 15.1% |
| 1,069 SQLite | 4 | 3.93 → 3.95 | 0.97 → 0.82 | 18.82 → 17.70 | 13.90 → 12.85 | 6.0% |
| 1,069 hybrid | 4 | 4.06 → 3.59 | 1.03 → 0.81 | 18.53 → 17.28 | 13.48 → 12.48 | 6.8% |

All work matched within each input (8, 16 and 8 runs respectively).
The 640-event hybrid improved by 14.6% and 15.6%. On 1,069 hybrid
events the baseline spanned 18.42–21.64 s and the candidate 16.67–18.49 s.
Individual changes were −8.1%, −23.0%, +0.4% and −5.4%. SQLite improved
by 2.8–11.3% across the four pairs while its median verification alone
was slightly slower. Do not transfer any of these percentages to the
[workstation forecast](capacity.md#phase-15--sensitivity-to-reuse-in-the-stopped-archive).

During the installed trials the five virtual CPUs recorded 2.27–8.96 s
of aggregate steal time per run. The slow hybrid control observed
6.60 s compared with 2.79 s on its candidate. The counters cover all
virtual CPUs and cannot attribute a delay to a specific process. The
parent spent 0.029–0.153 s runnable but waiting for a CPU. The cgroup
was throttled once for 0.070 s across the 32 runs. The full process,
including startup, restore and filesystem activity, remains variable.

### Local validation and decision

The installed Linux release wheel at `bd32f0a3` passed all 1,397
non-HIP Python checks (1,346 parallel, 45 serial, one offline compile
and five interpreted kernel tests), 136 Rust workspace tests and
26 tests with PyO3. The four scoping probes, CLI smoke tests and
installed guest outside the checkout passed. The serial group included
the 8,193-job interruption and repair exercise. The offline compile
warned that Triton defaults to floating-point fusion. Workspace
`cargo fmt --all -- --check` reports the same six unchanged Rust files
as `3bea6980`. Its output matched after normalizing checkout paths.
No Rust source changed. The patch passed `git diff --check`.

Both 16-page policies on the release wheel reproduced the earlier
CPU replay on the pre-change application at `77ad3ef9`. Within each
build the layouts agreed on all raw fingerprints. Across builds only
the saved snapshots' fingerprints differed. Recomputing the two
snapshots and restored-state digests in memory with the prior producer
revision in metadata reproduced all the earlier values for each policy.
No saved data or production checks were changed for this diagnostic.

Continue with sharded history as the leading candidate and compact
SQLite as the control. Keep the existing producer and defaults.
Production timing, capacity, the operator's recovery rehearsal and
approval remain separate. This phase used prior workstation results
and disposable local CPU copies only. It did not run a new workstation
study, convert the production save or qualify either layout for release.

## Phase 16 — Private rehearsal

Ran the installed CPU wheel built from `531dd958` with the rehearsal
driver committed in `d335ce82`. The Docker test used Python 3.12,
PyArrow 27, no network, no GPU, read-only input mounts and the CPU
digest fallback without NumPy. The host has Docker. The Podman launcher
and image checks were tested separately with command doubles. Replayed
the full log through the host progress display. The input and catalog
file hashes matched before and after. The run took 642 s including
container startup, 633 s within the comparison and 107 s in the
separate recovery exercise. The 71,125-byte ZIP passed integrity and
content checks with only status and storage measurements.

Use a balanced 19,000-event stopped format-6 fixture. Reconstruct the
earlier selections at seeds 10073 and 10074. The new selection excluded
757 results and 2,182 template keys. Both cuts used 312 results, 45
generations and 142 position layouts. All sampled events were reusable.
This stresses repeated admissions. The [real 1,724-event cut](#reconciliation-of-the-two-workstation-reviews)
had only 126 reusable events and much more diverse origins.

| Cut | Layout | Discovery bytes | Installed after save, bytes | Preview + install, s | Full review, s |
| --- | --- | ---: | ---: | ---: | ---: |
| 4,785 spread | SQLite | 5,525,504 | 33,722,368 | 57.35 | 2.87 |
| 4,785 spread | Hybrid | 5,386,240 | 32,075,776 | 90.35 | 10.58 |
| 5,173 with siblings | Hybrid | 5,640,192 | 33,099,776 | 64.96 | 10.63 |
| 5,173 with siblings | SQLite | 5,730,304 | 34,680,832 | 81.08 | 4.87 |

The source allocations were 5,857,280 and 6,209,536 bytes. The 388
extra events included 229 more template keys. Marginal discovery cost
was 908 bytes per event in format 6, 528 in SQLite and 655 in the hybrid.
The hybrid's installed advantage was 4.9% and 4.6%. Import timing
reversed across inputs. The host recorded 26,409 additional steal ticks
and 22 throttled cgroup periods during the container run. Each cut ran
once in a different order. No timing winner or training speed claim
follows. Keep the [component projections](capacity.md#out-of-sample-check-on-the-local-rehearsal)
conditional on the measured data mix.

Both arms matched the independent ordered export, historical
classification, eligibility order, publication and continuation roots.
Ordered point, page, receipt, review and donor responses, reopened
export and next optimizer proof matched across layouts. The synthetic
optimizer proves continuation for this sample only. The comparison
does not rerun unbounded programs from an operator archive.

### Scattered reads on the larger cut

The probe uses 100 requests of each kind, the same order in each
layout, with response digests and per-request wall and CPU time.
The hybrid used 21 shards. A fresh application reader shares the
SQLite connection and OS cache. Repeat uses that same reader again.
Scattered keeps an application reader across the random requests.
A stress page requests 64 full donor parents with a forced duplicate
on every other page. No extra batching, sorting or deduplication is
allowed. Times exclude hashing the answers. These are p95 wall times
in milliseconds, using nearest rank.

| Request | SQLite fresh / repeat / scattered | Hybrid fresh / repeat / scattered |
| --- | ---: | ---: |
| Historical point | 8.83 / 6.08 / 6.34 | 8.75 / 7.38 / 7.50 |
| One donor parent | 1.97 / 1.20 / 1.32 | 4.47 / 2.84 / 2.76 |
| 64 donor parents | 58.20 / 66.42 / 46.04 | 116.92 / 134.20 / 137.06 |

The persistent page median was 35.94 ms for SQLite and 71.15 ms for
the hybrid. Median process CPU was 35.95 and 71.15 ms. Recovering one
cached projection can help an individual request. A random page can
reach more shards than the eight-file reader holds. Repeats did not
reliably help the tail. The [earlier cache experiments](#donor-cache-economics)
also found no repeat advantage under forced low locality. Keep the
bounded projection. A second persistent index would add writes and
another ownership check on all events. The [training replay](#how-often-training-reads-history)
issued 13 historical selections in 376 submissions with transfer
enabled. A 64-parent request is a stress case. Its latency cannot
be charged to each training submission. Keep separate paired,
cold-process, mature-archive and training requirements for release.

### Restart on a private sharded copy

The extra import stopped after ten complete shards and 2,560 events.
Requesting more reserve than device capacity exercised the real refusal
without filling the device. The ordinal, count and shard hashes remained
unchanged. Resume verified the prefix and committed the remaining 2,613
events. Prefix checking took 11.82 s, suffix preparation 19.51 s and
publication verification 24.11 s. The completed import matched the
uninterrupted control. After another save, withholding a shard from
each replica in turn left the other independently restorable at the
expected generation. Moving the private rollback copy out of the new
installation and reopening it as format 6 reproduced its asset manifest.
This is a controlled exception after a commit and a forced low-margin
check. Actual device failure and recovery of the operator's own learner
remain separate checks.

### Phase 16 local validation

Rebuilt and installed the release wheel at `d335ce82`. Checked its
revision before running the four scoping probes, shell syntax and CLI
checks, and the installed guest from outside the checkout. The probes
passed. Their historical comparisons remain diagnostics. The Rust
workspace passed 136 tests and the PyO3 library passed 26. The installed
CPU suites passed 1,366 cases across four parallel workers, 45 serial
cases, one offline AMD kernel compilation and five interpreter cases.
Triton warned about its floating-point fusion default. All timed
rehearsal work finished before the test suites started.

The revised tests cover wrong reader output and incomplete calibration,
pressure, changed control, independent restores, unindexed and sparse
inputs, a missing summary count, constrained SQLite parameter limits,
read-only mounts, host display and ZIP contents after success or failure.
The small two-cut and spread-only tests exercised the combined driver.
The failure test retained a matched comparison while withholding overall
success after a recovery error. The Git whitespace check passed.
Workspace rustfmt reported the same differences in six unchanged files
as Phase 15. No production save, workstation GPU or release selection
was involved.

## Phase 17 — Layout selection from the third workstation cut

The stopped workstation rehearsal on `5d47f928` completed in 505 s
including 17.6 s capture and 94.4 s recovery. Both nested samples
matched their independent checks. With seed 10075 the sampler excluded
the previous 922 results and 2,598 template keys. Of 16,384 rowid probes
9,061 supplied distinct selected events. Adding siblings doubled that
to 18,122 without changing the 5,077 results, 3,281 entries or 45
generations. Gaps and hot results can bias this sample. Even the larger
cut has 3.57 events per result against 8.46 in the source.

| Events | Layout | Discovery MiB | Installed after next save MiB | Observed peak through save MiB | Preview + install s |
| ---: | --- | ---: | ---: | ---: | ---: |
| 9,061 | SQLite | 29.30 | 161.54 | 197.07 | 33.709 |
| 9,061 | Sharded | 18.80 | 127.06 | 152.36 | 34.437 |
| 18,122 | SQLite | 54.41 | 296.18 | 358.61 | 64.215 |
| 18,122 | Sharded | 29.12 | 213.57 | 250.73 | 64.211 |

Format-6 discovery measured 59.88 and 117.40 MiB. Count the entire
candidate with zero allowance. The larger hybrid used 46.5% less
discovery and 27.9% less installed space than compact SQLite. Its
increment with siblings including additional templates was 1,195
bytes/event against 2,906 for SQLite. Installed size excludes the
retained stage. Peaks are sampled lower bounds, including one denied
descriptor observation on the smaller SQLite install. Both used test
learners and two groups per shard, with reversed order across sizes.
One observation per arm and size cannot qualify production rates.

The larger cut had 2,305 reusable, 5,502 pending (5,341 incomplete
and 161 capped) and 10,315 limited results, with 823 eligible keys
across 611 current entries and no missing histories. The drill kept
8,960 events after 35 commits, resumed 9,162, exercised reserve refusal,
restored each save after damaging its peer and reopened the rollback.
No original publication was activated or modified.

Select **SQLite working state and sharded Parquet history** for operator
preparation. Keep the [eight-group placement](plan.md#phase-17--operator-preparation)
and retain SQLite alone as a control. The larger sharded cut paid
1.232 vs 0.899 ms for scattered historical point p95, 0.628 vs 0.210 ms
for single refits and 32.47 vs 13.03 ms for 64-parent pages. Full review
took 15.44 vs 7.19 s. The prior CPU workload saw only 13 historical
selections in 376 submissions. Keep this trade-off visible. Neither
the frequency nor these timings establish sustained training cost.
SC-008 permits the latency difference. T022 and production gates remain open.
