# Storage decision record

## Status on 2026-12-27

**Keep the workstation on format 6.** The [latest direct
imports](capacity.md#direct-references-and-exact-template-keys) cut
candidate discovery bytes by 55–58% on the 9,049-event sample. Relative
to the actual source, the hybrid was still 1.5% larger and SQLite was
about 10% larger. Both small hybrid cases beat format 6, and SQLite added
fewer bytes per extra occurrence than either alternative. The conclusions
change with reuse. Neither layout has met the full storage, timing and
recovery requirements for production. Preserve the stopped original,
its complete dependencies and producer for rollback.

| Decision | Evidence and remaining work |
| --- | --- |
| Writer | Both integrated writers passed the installed-reader and next-step tests. The native reader and range digests protect ordering and SQL publication. The reference checker still supplies decisions. Both layouts passed the [maintenance and activation checks](import.md#repacking-and-reactivation). Native proof preparation and release qualification remain open. |
| SQLite and Parquet | [Allocation by cut](capacity.md#direct-references-and-exact-template-keys) includes the commit marker, indexes and all shards. The hybrid used less space. All three full reviews took longer on the hybrid. The estimated new-evidence allowance was zero throughout. |
| DuckDB | Optional read-only checks on frozen copies matched the SQLite reader, including pending cases and multi-origin support. Duplicate joins and stale inventories failed closed. Startup, scan and spill costs remain unmeasured. No runtime dependency or adoption. |
| Recovery | [Five-save measurements](recovery.md#five-saves-after-direct-import) support retaining standalone backups, serial rotation, full verification and two independent resume points. Range sharing saved steady space but increased peak save allocation. |
| Release | The [v2 ledger](contracts/measurement.md#release-decision-record) rejects an incomplete, stale or substituted migration report. Its positive test uses constructed records. T082 requires a real, approved full conversion and cold restore, measured once and referenced by both training reviews. |

## Current component decisions

| Question | Observation | Decision |
| --- | --- | --- |
| Imported history | Linked occurrences, compact references and exact template keys remove repeated data. Ordered export, review, withdrawals, reactivation, scoring and the next update agreed on local fixtures. | Keep the direct candidates on disposable copies pending real-source sizing. |
| Frequent operations | [64 measured pairs](import.md#operation-costs-after-normalization) reproduced the same work. Saves were faster on long repeated histories. Reads remained slower. Repeated learner updates cost 6–7% more CPU. | Keep the expanded control available. No training speed claim. |
| Review | [Rechecking the 9,049-event sample](import.md#correcting-the-full-review-scan) after eliminating repeated scans took 10.71 s on SQLite and 55.46 s with Parquet. Both still exceed the earlier 5.50 s and 37.14 s. | Keep the indexed lookups. No storage allowance for the read regression. |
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

## Installed validation

The final installed CPU wheel at `5ecdaf38` passed the four scoping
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
did not establish a safe installation margin on the local volume.
Both full fixture installations and held-out cuts still need
measurements through the next save. Absolute time through
first cold restore remains unknown. T082 requires a separate decision.
