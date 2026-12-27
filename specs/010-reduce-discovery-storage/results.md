# Storage decision record

## Status on 2026-12-27

**Keep format 6.** The [direct-import controls](import.md) establish
source accounting, verified restart and independent installation of
both candidate layouts on small CPU fixtures. Production migration,
selection and training changes remain on hold.

| Decision | Evidence and remaining work |
| --- | --- |
| Writer | Both integrated writers passed the installed-reader and next-step tests. The native reader and range digests protect ordering and SQL publication. The reference checker still supplies decisions. Native preparation, release repack and compact reactivation remain open. |
| SQLite and Parquet | [Compacting the active tables](import.md#compact-comparison) reduced installed allocation by 21.0–29.6% relative to the previous integrated builds. The additional hybrid saving was 8.8% on distinct inputs and 1.8% with repeated results. SQLite had faster donor, point and review reads in every pair. |
| DuckDB | Optional read-only checks on frozen copies matched the SQLite reader, including pending cases and multi-origin support. Duplicate joins and stale inventories failed closed. Startup, scan and spill costs remain unmeasured. No runtime dependency or adoption. |
| Recovery | Installed saves passed independent fallback, relocation and stopped profile capture. Test long-lived pins, repair, scoring and reclamation across rotated generations before rollout. |
| Release | The [v2 ledger](contracts/measurement.md#release-decision-record) rejects an incomplete, stale or substituted migration report. Its positive test uses constructed records. T082 requires a real, approved full conversion and cold restore, measured once and referenced by both training reviews. |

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

## Installed validation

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
CPU evidence comparison with SQLite as the control. Training comparisons,
layout selection, release qualification, production migration and HIP
runs remain on hold.

Finish T088 on each viable arm with the selected compact repack and
later activation writer. Preserve the installed tests and verify full
reporting, independent historical reads and rollback under the original
producer. Then qualify the 401,000-event fixture and held-out cuts. File peaks need their full device charges
through the next save. Absolute time through first cold restore remains
unknown. A useful provisional comparison cannot substitute for T082.
