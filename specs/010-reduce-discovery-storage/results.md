# Storage decision record

## Status on 2026-12-27

**Keep format 6.** The [direct-import controls](import.md) establish
source accounting, lossless reconstruction of prepared events on test
cuts and restart of a private comparison copy. There is no approved
installer, full conversion or change to training behavior.

| Decision | Evidence and remaining work |
| --- | --- |
| Writer | The native reader verifies bounded pages and order under a stopped lock. The reference checker still supplies decisions. Finish native preparation, integrated publication and direct restore under T030–T042 and T088. |
| SQLite and Parquet | Both allocated 472 bytes per extra event on the repeated check with 128-row blocks. Smaller groups cost more and larger groups decode more per point. Keep both under evaluation. These costs exclude the remaining active state. |
| DuckDB | Optional read-only checks on frozen copies matched the SQLite reader, including pending cases and multi-origin support. Duplicate joins and stale inventories failed closed. Startup, scan and spill costs remain unmeasured. No runtime dependency or adoption. |
| Recovery | Interrupted private segments and sealed inventories are testable. There is no paired training recovery, verified repack, subsequent activation or evidence of independent fallback on the new layout yet. |
| Release | The [v2 ledger](contracts/measurement.md#release-decision-record) rejects an incomplete, stale or substituted migration report. Its positive test uses constructed records. T082 requires a real, approved full conversion and cold restore, measured once and referenced by both training reviews. |

## Holds

The [same-build training controls](validation.md) remain inconclusive
under T022. T089 permits isolated CPU sizing, import correctness and
recovery on disposable copies. It does not authorize candidate timing.
No final layout, reduced retention, relaxed acceptance gate, production
migration or HIP run has been approved. A decision on isolated CPU timing
would affect only the measurements it explicitly covers.

Before scale-up, finish T088 on each viable arm. Compare the same
authenticated format-6 source and exact reporting mode, including active
lookup structures, order, next learner step and rollback. Recover a
second independent copy. Then qualify the 401,000-event fixture and
independent held-out cuts. File peaks need their full device charges
through the next save. Absolute time through first cold restore remains
unknown. A useful provisional comparison cannot substitute for T082.
