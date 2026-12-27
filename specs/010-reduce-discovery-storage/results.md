# Storage decision record

## Status on 2026-12-27

**Keep format 6.** The [direct-import controls](import.md) establish
source accounting, lossless reconstruction of prepared events on test
cuts and restart of a private comparison copy. There is no approved
installer, full conversion or change to training behavior.

| Decision | Evidence and remaining work |
| --- | --- |
| Writer | The native reader verifies bounded pages and order under a stopped lock. The reference checker still supplies decisions. Finish native preparation, integrated publication and direct restore under T030–T042 and T088. |
| SQLite and Parquet | The first comparison at `7ed06b06` measured 472 allocated bytes per extra repeated event in both arms. The [sharded pilot](import.md#sharded-pilot) moves more immutable detail out of SQLite. Keep both under evaluation. |
| DuckDB | Optional read-only checks on frozen copies matched the SQLite reader, including pending cases and multi-origin support. Duplicate joins and stale inventories failed closed. Startup, scan and spill costs remain unmeasured. No runtime dependency or adoption. |
| Recovery | The evidence-only copies support independent fallback, relocation, interruption and pinned reads. Paired training recovery, verified repack and later activation remain open. |
| Release | The [v2 ledger](contracts/measurement.md#release-decision-record) rejects an incomplete, stale or substituted migration report. Its positive test uses constructed records. T082 requires a real, approved full conversion and cold restore, measured once and referenced by both training reviews. |

## Holds

The [same-build training controls](validation.md) remain inconclusive
under T022. T089 permits isolated CPU sizing, import correctness and
recovery on disposable copies. The operator also authorized the isolated
CPU evidence comparison with SQLite as the control. Training comparisons,
layout selection, release qualification, production migration and HIP
runs remain on hold.

Before scale-up, finish T088 on each viable arm. Compare the same
authenticated format-6 source and exact reporting mode, including active
lookup structures, order, next learner step and rollback. Recover a
second independent copy. Then qualify the 401,000-event fixture and
independent held-out cuts. File peaks need their full device charges
through the next save. Absolute time through first cold restore remains
unknown. A useful provisional comparison cannot substitute for T082.
