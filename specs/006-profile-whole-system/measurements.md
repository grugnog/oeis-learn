# Spec 006 measurement tables

For the follow-up capture, see the [comparative findings](refresh.md) and
[side-by-side measurement tables](refresh-measurements.md).

[Assessment and decisions](results.md) · [Reader instructions](quickstart.md#review-offline) · [Review contract](contracts/review.md)

These tables use manifest `18a6c302b01fbef5a82acdf1d4c5befe8ad811747e338d052ec0b1bb7674bb12`.
The suffixes below identify rows in the verified portable tables. All durations use the pass's own clock.
Values are rounded for display. Use the archived integers and trial arrays for calculations.

## Ordinary scenarios

The order is the reader's unchanged `ranking` from `opportunities.jsonl`, descending seconds saved at 25%, ties by ID.
Prefix each name with `system.`. The last column points to the decision groups in the [action register](results.md#action-register).
For the single observed publication, savings are per such save. All other rows refer to the entire ordinary window.
Costs move nested coordinator GC to its own row. The three savings columns are **upper bounds in seconds** for independent cost reductions.
The lower bound is zero throughout. The gain column converts the middle bound to throughput at fixed work.
No savings from parallel workers or separate diagnostic passes have been added.

| Rank | Finding | Cost s | 10% | 25% | 50% | Gain at 25% | Group |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | `sample` | 1051.22 | 105.12 | 262.80 | 525.61 | 7.22% | E |
| 2 | `release_page` | 351.20 | 35.12 | 87.80 | 175.60 | 2.30% | D |
| 3 | `worker_drain` | 320.49 | 32.05 | 80.12 | 160.24 | 2.10% | B |
| 4 | `backward` | 318.78 | 31.88 | 79.69 | 159.39 | 2.08% | F |
| 5 | `handle_results` | 279.59 | 27.96 | 69.90 | 139.80 | 1.82% | B |
| 6 | `chunk_encoding` | 146.87 | 14.69 | 36.72 | 73.44 | 0.95% | G |
| 7 | `gc` | 99.28 | 9.93 | 24.82 | 49.64 | 0.64% | C |
| 8 | `catalog_read` | 75.32 | 7.53 | 18.83 | 37.66 | 0.48% | I |
| 9 | `upload_input` | 63.64 | 6.36 | 15.91 | 31.82 | 0.41% | G |
| 10 | `optimizer` | 55.43 | 5.54 | 13.86 | 27.71 | 0.36% | F |
| 11 | `forward_loss` | 55.15 | 5.51 | 13.79 | 27.57 | 0.35% | F |
| 12 | `worker_dispatch` | 53.44 | 5.34 | 13.36 | 26.72 | 0.34% | B |
| 13 | `prepare_input` | 48.21 | 4.82 | 12.05 | 24.11 | 0.31% | G |
| 14 | `capture_loops` | 47.06 | 4.71 | 11.77 | 23.53 | 0.30% | H |
| 15 | `prediction` | 45.14 | 4.51 | 11.28 | 22.57 | 0.29% | F |
| 16 | `pack_parents` | 37.46 | 3.75 | 9.37 | 18.73 | 0.24% | H |
| 17 | `loss` | 28.18 | 2.82 | 7.04 | 14.09 | 0.18% | F |
| 18 | `encode` | 26.56 | 2.66 | 6.64 | 13.28 | 0.17% | E |
| 19 | `commit_generation` | 25.16 | 2.52 | 6.29 | 12.58 | 0.16% | H |
| 20 | `sequence_encoding` | 24.99 | 2.50 | 6.25 | 12.49 | 0.16% | G |
| 21 | `targets` | 23.35 | 2.33 | 5.84 | 11.67 | 0.15% | F |
| 22 | `clear_gradients` | 11.33 | 1.13 | 2.83 | 5.66 | 0.0726% | F |
| 23 | `training_draw` | 5.72 | 0.57 | 1.43 | 2.86 | 0.0367% | F |
| 24 | `stateful_input` | 4.79 | 0.48 | 1.20 | 2.40 | 0.0307% | D |
| 25 | `serialize_bundle` | 4.46 | 0.45 | 1.12 | 2.23 | 0.0286% | H |
| 26 | `decode` | 3.54 | 0.35 | 0.89 | 1.77 | 0.0227% | E |
| 27 | `capture_training_snapshot` | 3.30 | 0.33 | 0.82 | 1.65 | 0.0211% | H |
| 28 | `donor_parent` | 2.02 | 0.20 | 0.51 | 1.01 | 0.013% | D |
| 29 | `publish` | 1.13 | 0.11 | 0.28 | 0.56 | 0.00722% | H |
| 30 | `bundle_hash` | 0.64 | 0.0644 | 0.16 | 0.32 | 0.00413% | H |
| 31 | `bundle_fsync` | 0.57 | 0.057 | 0.14 | 0.28 | 0.00365% | H |
| 32 | `capture_state` | 0.46 | 0.0464 | 0.12 | 0.23 | 0.00297% | H |
| 33 | `seal_training_snapshot` | 0.40 | 0.0404 | 0.10 | 0.20 | 0.00259% | H |
| 34 | `lineage_flush` | 0.0263 | 0.00263 | 0.00657 | 0.0131 | 0.000168% | H |
| 35 | `bundle_write` | 0.019 | 0.0019 | 0.00474 | 0.00948 | 0.000121% | H |
| 36 | `compact_weights` | 0.0188 | 0.00188 | 0.0047 | 0.0094 | 0.00012% | H |
| 37 | `rotate` | 0.0169 | 0.00169 | 0.00423 | 0.00845 | 0.000108% | H |
| 38 | `export_fsync` | 0.00908 | 0.000908 | 0.00227 | 0.00454 | 5.81e-05% | H |
| 39 | `export_model` | 0.00813 | 0.000813 | 0.00203 | 0.00407 | 5.21e-05% | H |
| 40 | `publication` | 0.00541 | 0.000541 | 0.00135 | 0.00271 | 3.47e-05% | H |
| 41 | `bundle_directory_fsync` | 0.00363 | 0.000363 | 0.000907 | 0.00181 | 2.32e-05% | H |
| 42 | `export_serialize` | 0.002 | 0.0002 | 0.000499 | 0.000998 | 1.28e-05% | H |
| 43 | `bundle_serialize` | 0.000449 | 4.49e-05 | 0.000112 | 0.000224 | 2.87e-06% | H |

Excluded by the reader because exposure is unresolved — `system.worker_poll`, `system.worker_select` and `system.other`. They remain in the elapsed budget.

## Coordinator intervals

Window `system` in `windows.jsonl`, 742 live reports. Wall and main-thread CPU seconds are exclusive and include nested GC.
The GC column shows main-thread wall seconds already present. Gap seconds are intersections with completed optimizer-return to next-input spans.
The call histograms instead include subcalls. For example, writing a bundle can enclose parent packing.
Values in the final column are p50 / p95 / p99 **inclusive upper edges in ns**. For edge U above 1 the lower edge is U/2 + 1 ns.
No recorded histogram overflow or censored count. An open final gap has no completed duration.
A dash denotes no separate observation.

| Phase | Calls | Wall s | CPU s | GC s | Gap s | p50 / p95 / p99 ns |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `sample` | 19,026 | 1051.71 | 1012.24 | 0.49 | 0 | 67108864 / 134217728 / 134217728 |
| `release_page` | 152,202 | 351.60 | 273.03 | 0.39 | 256.15 | 4194304 / 4194304 / 8388608 |
| `worker_drain` | 2,719,826 | 320.66 | 260.17 | 0.17 | 239.13 | 32768 / 524288 / 2097152 |
| `backward` | 38,531 | 318.78 | 10.94 | 0 | 0 | 8388608 / 16777216 / 16777216 |
| `worker_poll` | 2,719,826 | 314.82 | 66.07 | 0 | 248.32 | 262144 / 2097152 / 4194304 |
| `worker_select` | 2,719,084 | 299.33 | 29.43 | 0.00031 | 236.72 | 16384 / 524288 / 2097152 |
| `handle_results` | 2,719,826 | 279.81 | 277.31 | 0.22 | 213.95 | 4096 / 1048576 / 2097152 |
| `catalog_read` | 19,026 | 171.93 | 159.81 | 96.60 | 171.93 | 4194304 / 33554432 / 33554432 |
| `chunk_encoding` | 57,557 | 147.03 | 142.64 | 0.15 | 0 | 4194304 / 8388608 / 8388608 |
| `other` | — | 73.57 | 72.28 | 0.00106 | 56.97 | — |
| `upload_input` | 57,557 | 63.64 | 51.84 | 0.00513 | 6.81 | 1048576 / 2097152 / 4194304 |
| `optimizer` | 38,531 | 55.54 | 54.54 | 0.12 | 0.34 | 2097152 / 2097152 / 4194304 |
| `forward_loss` | 38,531 | 55.16 | 53.49 | 0.0142 | 0 | 8388608 / 16777216 / 16777216 |
| `worker_dispatch` | 2,909,720 | 53.49 | 52.90 | 0.057 | 41.67 | 8192 / 131072 / 131072 |
| `prepare_input` | 57,557 | 48.26 | 15.42 | 0.0518 | 41.72 | 524288 / 2097152 / 8388608 |
| `capture_loops` | 1 | 47.14 | 34.54 | 0.0713 | 0 | 68719476736 / 68719476736 / 68719476736 |
| `prediction` | 38,531 | 45.47 | 43.71 | 0.33 | 0 | 1048576 / 2097152 / 4194304 |
| `pack_parents` | 1 | 37.88 | 36.44 | 0.41 | 0 | 68719476736 / 68719476736 / 68719476736 |
| `loss` | 38,531 | 28.18 | 27.78 | 0 | 0 | 524288 / 2097152 / 4194304 |
| `encode` | 19,026 | 26.63 | 25.85 | 0.0722 | 2.32 | 8388608 / 8388608 / 67108864 |
| `commit_generation` | 1 | 25.16 | 18.85 | 0.000369 | 0 | 34359738368 / 34359738368 / 34359738368 |
| `sequence_encoding` | 57,557 | 25.03 | 24.31 | 0.0364 | 0 | 524288 / 1048576 / 1048576 |
| `targets` | 38,531 | 23.35 | 22.89 | 0 | 0 | 524288 / 2097152 / 2097152 |
| `clear_gradients` | 38,531 | 11.33 | 11.03 | 0.00093 | 0 | 524288 / 524288 / 524288 |
| `training_draw` | 38,531 | 5.72 | 5.67 | 0 | 2.91 | 262144 / 1048576 / 8388608 |
| `stateful_input` | 2,404 | 4.79 | 3.44 | 0.000625 | 2.68 | 1048576 / 8388608 / 8388608 |
| `serialize_bundle` | 1 | 4.49 | 4.38 | 0.0255 | 0 | 8589934592 / 8589934592 / 8589934592 |
| `decode` | 19,026 | 3.55 | 3.48 | 0.00613 | 0.41 | 67108864 / 134217728 / 268435456 |
| `capture_training_snapshot` | 1 | 3.30 | 3.04 | 0.000317 | 0 | 4294967296 / 4294967296 / 4294967296 |
| `donor_parent` | 76,591 | 2.02 | 1.98 | 0.000351 | 1.39 | 32768 / 65536 / 65536 |
| `publish` | 1 | 1.13 | 0.71 | 0 | 0 | 137438953472 / 137438953472 / 137438953472 |
| `bundle_hash` | 1 | 0.64 | 0.64 | 0 | 0 | 1073741824 / 1073741824 / 1073741824 |
| `bundle_fsync` | 1 | 0.57 | 0.0479 | 0 | 0 | 1073741824 / 1073741824 / 1073741824 |
| `capture_state` | 1 | 0.50 | 0.37 | 0.0411 | 0 | 68719476736 / 68719476736 / 68719476736 |
| `seal_training_snapshot` | 1 | 0.40 | 0.34 | 0 | 0 | 536870912 / 536870912 / 536870912 |
| `lineage_flush` | 1 | 0.0263 | 0.00216 | 0 | 0 | 33554432 / 33554432 / 33554432 |
| `bundle_write` | 1 | 0.019 | 0.0189 | 0 | 0 | 68719476736 / 68719476736 / 68719476736 |
| `compact_weights` | 1 | 0.0188 | 0.0126 | 0 | 0 | 33554432 / 33554432 / 33554432 |
| `rotate` | 1 | 0.017 | 0.0126 | 0.000145 | 0 | 33554432 / 33554432 / 33554432 |
| `export_fsync` | 1 | 0.00908 | 0.000183 | 0 | 0 | 16777216 / 16777216 / 16777216 |
| `export_model` | 1 | 0.00813 | 0.00506 | 0 | 0 | 33554432 / 33554432 / 33554432 |
| `publication` | 1 | 0.00541 | 0.00169 | 0 | 0 | 8388608 / 8388608 / 8388608 |
| `bundle_directory_fsync` | 1 | 0.00363 | 3.03e-05 | 0 | 0 | 4194304 / 4194304 / 4194304 |
| `export_serialize` | 1 | 0.002 | 0.00199 | 0 | 0 | 2097152 / 2097152 / 2097152 |
| `bundle_serialize` | 1 | 0.000449 | 0.000445 | 0 | 0 | 68719476736 / 68719476736 / 68719476736 |
| `update_to_input` | 38,530 | — | — | — | — | 67108864 / 67108864 / 134217728 |

## Work by origin

`system.flow.origin.*` and `system.endpoints` in the window table. Each cell gives successful completions / completions per submission of this origin / milliseconds per completion.
These are flows across shared boundaries, including repeated fits. An entry can finish work from before the gate. No service estimate for zero completions.
All five measured stages reconcile by source to the successful completion counts. Failure attribution by source is unavailable.

| Stage | Model | Independent | Edit | Transfer |
| --- | ---: | ---: | ---: | ---: |
| fast | 1,426,383 / 1.1715 / 0.02586 | 1,351,132 / 1.1097 / 0.02332 | 1,163,127 / 1.0927 / 0.0332 | 159,738 / 1.0533 / 0.03985 |
| solver | 823,240 / 0.6761 / 2.741 | 511,111 / 0.4198 / 0.1493 | 789,131 / 0.7414 / 2.866 | 69,616 / 0.4590 / 4.258 |
| visible | 627,463 / 0.5153 / 1.551 | 723,357 / 0.5941 / 1.442 | 356,381 / 0.3348 / 1.835 | 102,100 / 0.6732 / 2.116 |
| admit | 12,138 / 0.0100 / 55.41 | 2,625 / 0.0022 / 31.83 | 31,264 / 0.0294 / 143.6 | 656 / 0.0043 / 39 |
| cross_admit | 51,706 / 0.0425 / 218.2 | 79,069 / 0.0649 / 69.47 | 14,578 / 0.0137 / 456.6 | 4,157 / 0.0274 / 493.9 |

### Queue distribution

`system.timeline.4013–4753`, excluding the five intervals with a full collection or periodic publication.
Each column gives p50 / p95 / p99 / maximum across 736 report endpoints. Use index floor(p × n) in the ascending zero-based list.
Pending includes assigned jobs. Depth is a snapshot, so values can change between the gate test and the next report.

| Stage | Queued | Pending |
| --- | ---: | ---: |
| fast | 90 / 108 / 112 / 117 | 94 / 109 / 113 / 117 |
| solver | 4 / 10 / 12 / 16 | 9 / 14 / 17 / 43 |
| visible | 5 / 73 / 86 / 97 | 7 / 76 / 91 / 103 |
| admit | 0 / 1 / 2 / 4 | 1 / 6 / 13 / 20 |
| cross_admit | 0 / 3 / 4 / 7 | 8 / 8 / 8 / 8 |
| stateful | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |

## Handoff detail

`python.diagnostics.1` covers the 121.051688 s measurement only. Columns count different events. Worker CPU spans the start and done message hooks.
Service is the worker's stamped elapsed interval. They have different boundaries. In particular CPU can exceed service on very short jobs.
Eligible time counts free slots with a dispatchable job. Collection time summed over jobs and lock time summed over notifications can overlap each other and other workers.
Observations are charged when received. A sample can cross an endpoint. Warm-up totals are subtracted and the final drain is outside the gate.

| Stage | Started | Completed | Eligible slot s | Assigned slot s | Service s | Worker CPU s | Collection s | Wake lock s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fast | 106,478 | 106,478 | 31.08 | 209.23 | 2.88 | 5.06 | 1196.32 | 33.27 |
| solver | 57,237 | 57,238 | 361.89 | 595.22 | 81.07 | 82.64 | 478.42 | 168.76 |
| visible | 50,033 | 50,034 | 114.80 | 372.34 | 76.69 | 78.91 | 498.21 | 114.70 |
| admit | 996 | 996 | 7.19 | 167.53 | 156.90 | 149.82 | 12.44 | 3.56 |
| cross_admit | 3,965 | 3,962 | 24.73 | 916.35 | 853.48 | 828.09 | 53.90 | 14.45 |

| Stage | Batches | Request frames | Request MB | Reply frames | Reply MB | Notified | Coalesced | Suppressed |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fast | 13,358 | 13,358 | 41.22 | 332,792 | 69.96 | 8,486 | 53,591 | 270,715 |
| solver | 56,109 | 57,237 | 40.79 | 228,950 | 44.01 | 15,066 | 213,884 | 0 |
| visible | 29,966 | 29,970 | 48.20 | 180,071 | 88.41 | 12,398 | 167,673 | 0 |
| admit | 979 | 996 | 2.21 | 6,076 | 13.28 | 489 | 5,587 | 0 |
| cross_admit | 3,865 | 3,965 | 6.33 | 23,807 | 45.10 | 1,600 | 22,207 | 0 |

The following table includes all 115 distributions in the handoff record. Each cell is **n · p50 / p95 / p99**.
Cells give rounded **upper bounds** in milliseconds for times or bytes for sizes. Batch items are literal counts.
The lower edge is approximately half the displayed upper edge. Exact bounds for bin b ≥ 1 are [2^(b−1), 2^b−1] ns or bytes. Bin 0 means zero.
For example 8.389 ms spans 4.194304–8.388607 ms. The compact file contains each exact pair of endpoints.
`queue` ends at assignment and `wait` at start. `batch_wait` starts after delivery. `drain` starts at relay publication.
`collection` starts at job finish. `handler` covers a frame, separate from coordinator result processing.
Send timings can ride on a subsequent frame. No worker replacement occurred in this diagnostic.

| Metric (ms, bytes or items) | Fast | Solver | Visible | Admit | Cross |
| --- | ---: | ---: | ---: | ---: | ---: |
| `batch_items` | 13,358 · 8 / 8 / 8 | 56,109 · 1 / 1 / 2 | 29,966 · 1 / 4 / 8 | 979 · 1 / 1 / 2 | 3,865 · 1 / 1 / 2 |
| `queue` | 106,462 · 134.2 / 268.4 / 268.4 | 57,236 · 0.5243 / 33.55 / 33.55 | 50,022 · 1.049 / 67.11 / 268.4 | 996 · 0.5243 / 33.55 / 67.11 | 3,964 · 1.049 / 33.55 / 134.2 |
| `ready_refill` | 13,358 · 2.097 / 8.389 / 16.78 | 56,109 · 0.5243 / 33.55 / 33.55 | 29,966 · 0.5243 / 33.55 / 33.55 | 979 · 0.5243 / 33.55 / 33.55 | 3,865 · 0.2621 / 4.194 / 33.55 |
| `prepare` | 13,358 · 0.06553 / 0.06553 / 0.1311 | 56,109 · 0.01638 / 0.03277 / 0.06553 | 29,966 · 0.01638 / 0.03277 / 0.06553 | 979 · 0.03277 / 0.03277 / 0.06553 | 3,865 · 0.01638 / 0.03277 / 0.06553 |
| `owner_queue` | 13,358 · 0.5243 / 2.097 / 4.194 | 56,110 · 0.5243 / 2.097 / 4.194 | 29,970 · 0.5243 / 2.097 / 4.194 | 979 · 0.5243 / 2.097 / 4.194 | 3,866 · 0.5243 / 4.194 / 4.194 |
| `request_bytes` | 13,358 · 4095 / 4095 / 8191 | 57,237 · 1023 / 1023 / 2047 | 29,970 · 2047 / 4095 / 8191 | 996 · 2047 / 8191 / 8191 | 3,965 · 2047 / 4095 / 4095 |
| `request_encode` | 13,358 · 0.06553 / 0.1311 / 0.1311 | 57,237 · 0.01638 / 0.03277 / 0.03277 | 29,970 · 0.01638 / 0.06553 / 0.1311 | 996 · 0.01638 / 0.03277 / 0.06553 | 3,965 · 0.03277 / 0.06553 / 0.06553 |
| `request_send` | 13,358 · 0.2621 / 2.097 / 4.194 | 57,237 · 0.2621 / 2.097 / 4.194 | 29,970 · 0.2621 / 2.097 / 4.194 | 996 · 0.2621 / 2.097 / 4.194 | 3,965 · 0.2621 / 2.097 / 4.194 |
| `request_decode` | 13,358 · 0.06553 / 0.1311 / 0.1311 | 57,237 · 0.01638 / 0.03277 / 0.03277 | 29,970 · 0.03277 / 0.06553 / 0.1311 | 996 · 0.03277 / 0.06553 / 0.06553 | 3,965 · 0.03277 / 0.06553 / 0.06553 |
| `delivery` | 13,358 · 1.049 / 2.097 / 4.194 | 57,237 · 0.5243 / 4.194 / 8.389 | 29,970 · 0.5243 / 4.194 / 4.194 | 996 · 0.5243 / 4.194 / 16.78 | 3,965 · 1.049 / 4.194 / 33.55 |
| `batch_wait` | 106,478 · 0.5243 / 1.049 / 1.049 | 57,237 · 0.01638 / 0.03277 / 0.03277 | 50,033 · 0.03277 / 8.389 / 16.78 | 996 · 0.01638 / 0.03277 / 0.03277 | 3,965 · 0.01638 / 0.03277 / 0.03277 |
| `wait` | 106,478 · 134.2 / 268.4 / 268.4 | 57,237 · 2.097 / 33.55 / 33.55 | 50,033 · 4.194 / 67.11 / 268.4 | 996 · 2.097 / 33.55 / 134.2 | 3,965 · 2.097 / 33.55 / 134.2 |
| `native` | 106,478 · 0.03277 / 0.06553 / 0.1311 | 57,238 · 0.2621 / 4.194 / 8.389 | 50,034 · 2.097 / 4.194 / 4.194 | 996 · 16.78 / 536.9 / 8590 | 3,962 · 16.78 / 536.9 / 8590 |
| `worker_cpu` | 106,478 · 0.06553 / 0.1311 / 0.2621 | 57,238 · 0.2621 / 4.194 / 8.389 | 50,034 · 2.097 / 4.194 / 4.194 | 996 · 8.389 / 536.9 / 8590 | 3,962 · 8.389 / 536.9 / 8590 |
| `reply_bytes` | 332,792 · 255 / 1023 / 1023 | 228,950 · 127 / 511 / 1023 | 180,071 · 255 / 2047 / 2047 | 6,076 · 2047 / 8191 / 8191 | 23,807 · 511 / 8191 / 8191 |
| `reply_encode` | 332,792 · 0.002047 / 0.008191 / 0.008191 | 228,950 · 0.004095 / 0.01638 / 0.01638 | 180,071 · 0.008191 / 0.03277 / 0.03277 | 6,076 · 0.008191 / 0.06553 / 0.06553 | 23,807 · 0.008191 / 0.06553 / 0.06553 |
| `reply_send` | 332,792 · 0.001023 / 0.002047 / 0.004095 | 228,950 · 0.002047 / 0.004095 / 0.008191 | 180,071 · 0.002047 / 0.008191 / 0.008191 | 6,076 · 0.004095 / 0.008191 / 0.01638 | 23,807 · 0.004095 / 0.008191 / 0.01638 |
| `reply_decode` | 332,792 · 0.002047 / 0.008191 / 0.008191 | 228,950 · 0.004095 / 0.008191 / 0.008191 | 180,071 · 0.004095 / 0.06553 / 0.06553 | 6,076 · 0.01638 / 0.06553 / 0.2621 | 23,807 · 0.01638 / 0.1311 / 0.2621 |
| `wake_lock` | 62,077 · 0.5243 / 2.097 / 4.194 | 228,950 · 1.049 / 4.194 / 4.194 | 180,071 · 0.5243 / 2.097 / 4.194 | 6,076 · 0.5243 / 2.097 / 4.194 | 23,807 · 0.5243 / 2.097 / 4.194 |
| `notify` | 62,077 · 0.002047 / 0.008191 / 0.1311 | 228,950 · 0.002047 / 0.004095 / 0.06553 | 180,071 · 0.001023 / 0.004095 / 0.06553 | 6,076 · 0.001023 / 0.008191 / 0.1311 | 23,807 · 0.001023 / 0.004095 / 0.1311 |
| `drain` | 332,792 · 2.097 / 33.55 / 134.2 | 228,950 · 1.049 / 33.55 / 134.2 | 180,071 · 1.049 / 33.55 / 134.2 | 6,076 · 1.049 / 67.11 / 134.2 | 23,807 · 2.097 / 67.11 / 134.2 |
| `collection` | 106,478 · 8.389 / 33.55 / 134.2 | 57,238 · 4.194 / 33.55 / 134.2 | 50,034 · 4.194 / 67.11 / 134.2 | 996 · 4.194 / 134.2 / 134.2 | 3,962 · 8.389 / 67.11 / 134.2 |
| `handler` | 332,792 · 0.008191 / 0.03277 / 0.03277 | 228,950 · 0.004095 / 0.03277 / 0.06553 | 180,071 · 0.008191 / 0.03277 / 0.06553 | 6,076 · 0.008191 / 1.049 / 2.097 | 23,807 · 0.008191 / 1.049 / 2.097 |

## Checkpoint and restart detail

**Capture checks only.** The assessment excludes all setup, warm-up and exit work. The only in-window save is system G8.

| Pass | Session to first live s | Warm-up s | Final drain s | Exit publication s | Stop to exit s |
| --- | ---: | ---: | ---: | ---: | ---: |
| System | 352.65 | 300.12 | 0.18 | 119.49 | 163.70 |
| Python | 336.39 | 302.92 | 0.19 | 80.11 | 122.15 |
| Native | 329.17 | 301.07 | 0.14 | 156.08 | 196.89 |
| ROCm | 415.55 | 300.53 | 0.21 | 77.95 | 128.53 |
| Training | 327.62 | 301.36 | 0.12 | 79.28 | 139.34 |

Drain and publication are included within stop-to-exit. Remaining exit time includes work outside those markers. Native published G8 then G9 during shutdown. [Run.finish](../../src/oeis_learn/run.py) can publish again to preserve late receipts after quiescence. The trigger for an individual receipt is unavailable. Preserve that safety property. The five detailed publications below have byte, memory and storage measurements. The traced passes retain shutdown totals and terminal verification only.


`<pass>.diagnostics.0` for the three ordinary-style startup records. Only restoration phases are shown.
Session start to first optimizer return is separate from the first live report. The startup phase snapshots also contain warm-up work, so summing the entire snapshots as startup would overcount.

| Phase in s | System | Python | Native |
| --- | ---: | ---: | ---: |
| `save_selection` | 0.000673 | 0.00011 | 0.000116 |
| `read_bundle` | 5.58 | 1.48 | 1.52 |
| `bundle_checks` | 0.81 | 0.78 | 0.78 |
| `bundle_load` | 9.11e-05 | 0.000105 | 0.0001 |
| `deserialize_bundle` | 12.57 | 12.53 | 12.71 |
| `verify_training_snapshot` | 10.02 | 5.37 | 5.46 |
| `decode_training_snapshot` | 2.97 | 2.91 | 2.89 |
| `membership_checks` | 4.68 | 1.70 | 1.73 |
| `restore_visible` | 167.58 | 166.80 | 158.41 |
| `unpack_parents` | 94.35 | 93.65 | 94.15 |
| `restore_loops` | 32.04 | 29.14 | 29.90 |
| `novelty_attach` | 19.22 | 19.44 | 19.21 |
| `recovery` | 1.55 | 1.46 | 1.37 |
| `recovery_worker_shutdown` | 0.0382 | 0.0311 | 0.0175 |
| `archive_activation` | 2.23e-05 | 2.07e-05 | 2.05e-05 |
| `activate_compact` | 0.000383 | 0.000386 | 0.000373 |
| `learner_restore` | 0.11 | 0.13 | 0.11 |
| `pending_dispatch` | 0.00238 | 0.00283 | 0.000221 |
| First update | 352.55 | 336.56 | 329.08 |

For each retained publication the following tables show elapsed seconds between markers on that pass, decimal MB for the bundle, GiB for filesystem and memory quantities.
Peak and change use samples within the markers. PSS is proportional set size. WAL is write-ahead log space. The training and ROCm summaries retain shutdown timing only.
Each export below was 1,160,765 bytes. Only the first row contributes to the ordinary measurement.

| Pass and timeline ID | Trigger | s | Loops s | Parents s | Commit s | fsync s | Bundle MB | Samples |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| system 17309 · G8 | periodic | 121.41 | 47.14 | 37.88 | 25.16 | 0.57 | 1500.16 | 101 |
| system 17310 · G9 | exit | 119.49 | 35.30 | 56.31 | 18.76 | 0.30 | 1500.71 | 99 |
| python 1225 · G8 | exit | 80.11 | 30.74 | 36.93 | 2.44 | 0.56 | 1497.49 | 70 |
| native 1015 · G8 | exit | 79.92 | 31.16 | 37.34 | 2.31 | 0.26 | 1497.52 | 70 |
| native 1016 · G9 | exit | 76.16 | 31.46 | 36.19 | 0.00778 | 0.27 | 1497.52 | 69 |

| Pass and timeline ID | Peak PSS | Peak cgroup | Peak state | State change | Peak WAL | WAL change |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| system 17309 · G8 | 23.980 | 39.817 | 33.898 | 3.491 | 1.837 | 1.832 |
| system 17310 · G9 | 23.689 | 39.974 | 34.783 | 1.473 | 1.837 | 0.000 |
| python 1225 · G8 | 21.632 | 23.022 | 29.333 | 1.779 | 0.362 | 0.356 |
| native 1015 · G8 | 21.549 | 21.890 | 29.314 | 1.785 | 0.370 | 0.365 |
| native 1016 · G9 | 19.083 | 20.711 | 29.318 | 1.395 | 0.370 | 0.000 |

## Device idle intervals

All gaps of at least 10 ms from `rocm.diagnostics.1–103` and `training.diagnostics.1–117`.
Each ID occurs in exactly one group below. Group by the largest summed host category overlapping the gap, then by the first device activity after it.
The first ROCm gap starts at the trace edge. Every other gap follows a kernel. No long gap had prior outstanding work under the reader's returned-API rule.
Host spans can nest and overlap. The category is context only. Individual causal dependencies remain unresolved.

The last column is the time from gap start until the next linked API begins, clipped to the gap. The ROCm reader retained parent links for launches but no direct next-API timestamp on gap rows.
A zero for the training pass can mean the call already started.
For exact start and end timestamps, other host categories, adjacency and outstanding counts, look up the listed suffixes in `diagnostics.jsonl`.

| ROCm host | Next | Diagnostic IDs | Gaps | Total ms | Max ms | Before API ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| worker | kernel | 2, 4–5, 7–8, 10–11, 15–16, 18–19, 21–22, 24, 27–28, 30–31, 33–34, 36, 39–40, 42–43, 45–46, 50–51, 53–54, 56–57, 59, 62–63, 65–66, 68–69, 73–74, 76–77, 79–80, 82–83, 87–88, 90–91, 93–94, 98, 100, 103 | 57 | 1835.13 | 49.24 | — |
| generation | copy | 6, 9, 12, 17, 20, 23, 44, 47, 67, 70, 75, 78, 86, 89, 92, 99 | 16 | 1302.94 | 165.96 | — |
| unresolved | kernel | 25, 37, 60, 96, 101 | 5 | 431.39 | 127.06 | — |
| worker | copy | 26, 29, 32, 35, 38, 52, 55, 58, 61, 64, 81, 95, 102 | 13 | 361.49 | 45.45 | — |
| generation | kernel | 13–14, 48–49, 71–72 | 6 | 294.29 | 87.35 | — |
| training | kernel | 1, 84–85, 97 | 4 | 247.69 | 85.68 | — |
| unresolved | copy | 3, 41 | 2 | 48.16 | 26.92 | — |

| Training host | Next | Diagnostic IDs | Gaps | Total ms | Max ms | Before API ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| worker | kernel | 1, 3–9, 12–13, 15–16, 18–19, 21–22, 27–28, 30–31, 33–34, 36–37, 42–43, 45–46, 48–49, 51–52, 56–57, 59–60, 62–63, 65–66, 70–71, 73–74, 76–77, 79–80, 84–85, 87–88, 90–91, 93–94, 97–98, 100–101, 103–104, 106–107, 111–112, 114–115, 117 | 69 | 2431.48 | 70.98 | 2417.95 |
| generation | copy | 2, 20, 23, 32, 35, 38, 44, 58, 61, 67, 89, 92, 99, 102, 113 | 15 | 586.41 | 76.48 | 579.18 |
| generation | kernel | 24–25, 39–41, 54, 68–69, 82–83, 96, 109 | 12 | 534.66 | 98.46 | 470.35 |
| worker | copy | 11, 14, 17, 29, 47, 50, 53, 64, 72, 75, 78, 81, 86, 105, 108, 116 | 16 | 399.29 | 37.04 | 397.35 |
| training | kernel | 26, 55, 110 | 3 | 286.89 | 96.41 | 189.72 |
| unresolved | kernel | 10 | 1 | 139.35 | 139.35 | 138.35 |
| unresolved | copy | 95 | 1 | 64.22 | 64.22 | 63.21 |

## Capacity and Roofline

Use `calibration.capacity.N` in `capacity.jsonl`. IDs below are the suffix N, distinct from the zero-based replay index.
The [calibration code](../../scripts/profile_roofline.py) uses three warm-ups, then seven blocks of eight calls each.
Issue is the median time to enqueue or run one call. Service divides the time through device synchronization by eight.
The range is min–max of the seven block means. Issue is part of service. All rates use decimal units.
Reference copies use 128 MiB. Read and write both count for host and device copies, payload once for pinned transfers.
The 4096-square FP32 GEMM counts two operations per multiply-add. Under pressure a separate host thread copied at 16.49 GB/s across the block.

| ID | Reference | CPU load | Issue µs | Service µs | Range µs | GB/s or GFLOP/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | host | idle | 7443.12 | 7448.68 | 7429.62–7907.95 | 36.04 |
| 2 | multicore | idle | 2041.04 | 2046.64 | 2030.66–2378.20 | 131.16 |
| 3 | device | idle | 3.13 | 1250.62 | 1247.50–1268.85 | 214.64 |
| 4 | h2d | idle | 2.19 | 1669.28 | 1667.34–1670.22 | 80.40 |
| 5 | d2h | idle | 1.84 | 2082.10 | 2079.20–2083.62 | 64.46 |
| 6 | gemm | idle | 9.28 | 35008.24 | 34453.05–35166.32 | 3925.90 |
| 7 | device | copy | 2.87 | 1308.00 | 1306.28–1323.11 | 205.23 |
| 8 | h2d | copy | 2.16 | 1781.52 | 1775.46–1791.42 | 75.34 |
| 9 | d2h | copy | 1.90 | 1986.22 | 1982.52–1990.08 | 67.57 |
| 10 | gemm | copy | 11.83 | 38782.30 | 38226.96–39029.17 | 3543.86 |

### Operator trials

Selection uses most calls, greatest call-weighted work and smallest leading extent for each operation and gradient mode, deduplicated.
F is forward, T is forward plus gradients, U is a single parameter update. A shape describes the principal input only.
Rows are FP32 with int64 indices for embedding. The portable record also gives strides, gradient requirements, attention and mask dimensions, output sizes and bias where applicable.
Calls describe warm-up frequency only. AdamW records count parameters, so weighting these replays as entire optimizer steps would be incorrect.

| ID | Operation | Mode | Shape | Selection | Calls | Issue µs | Service µs | Range µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 11 | adamw | U | 64 | frequent | 113,400 | 54.63 | 56.47 | 51.72–68.37 |
| 12 | adamw | U | 192×64 | work | 13,608 | 51.11 | 52.59 | 52.03–54.03 |
| 13 | adamw | U | scalar | tail | 1 | 50.34 | 51.99 | 50.87–55.26 |
| 14 | attention | F | 1×4×1×16 | frequent | 16,668 | 32.32 | 34.22 | 32.02–67.30 |
| 15 | attention | F | 64×4×1×16 | work | 9,050 | 33.83 | 39.10 | 35.14–118.70 |
| 16 | attention | F | 1×4×1×16 | tail | 8 | 15.14 | 18.18 | 15.96–38.87 |
| 17 | attention | T | 32×4×20×16 | frequent | 2,268 | 103.75 | 105.79 | 103.38–119.22 |
| 18 | attention | T | 32×4×76×16 | work | 286 | 95.09 | 146.31 | 144.74–148.29 |
| 19 | attention | T | 2×4×2×16 | tail | 4 | 94.23 | 96.03 | 94.64–245.65 |
| 20 | embedding | F | 1×1 | frequent | 8,334 | 4.98 | 12.42 | 11.39–18.10 |
| 21 | embedding | F | 64×20×16 | work | 1,127 | 5.75 | 28.55 | 7.41–29.34 |
| 22 | embedding | T | 32×20×16 | frequent | 2,268 | 79.03 | 80.78 | 79.33–90.20 |
| 23 | embedding | T | 2×2×8 | tail | 4 | 26.20 | 27.66 | 27.36–29.60 |
| 24 | normalization | F | 1×1×64 | frequent | 58,338 | 6.05 | 14.17 | 13.65–14.65 |
| 25 | normalization | F | 64×20×64 | work | 5,635 | 5.86 | 13.97 | 13.94–28.10 |
| 26 | normalization | T | 32×20×64 | frequent | 15,876 | 31.42 | 32.98 | 32.65–36.91 |
| 27 | normalization | T | 2×2×64 | tail | 8 | 31.25 | 32.77 | 32.15–33.71 |
| 28 | projection | F | 1×1×64 | frequent | 50,004 | 11.05 | 18.08 | 12.18–20.59 |
| 29 | projection | F | 64×20×64 | work | 4,508 | 9.84 | 11.20 | 11.01–12.13 |
| 30 | projection | F | 1×1×64 | tail | 33,336 | 9.99 | 11.18 | 11.07–11.83 |
| 31 | projection | T | 32×20×64 | frequent | 9,072 | 146.85 | 150.30 | 149.65–156.94 |
| 32 | projection | T | 32×20×256 | work | 4,536 | 146.14 | 150.37 | 147.53–161.26 |
| 33 | projection | T | 2×2×33 | tail | 4 | 155.72 | 159.38 | 154.93–164.67 |

### Limits by trial

For W modeled operations in t seconds over B ideal bytes, intensity I = W/B.
Compare W/t to C = 3,925.90 GFLOP/s and D × I, with D = 214.643 GB/s.
Use full-precision reference rows 6 and 3. SOL is the achieved fraction of the lower reference.
For W = 0 the arithmetic count is unspecified. Compare B/t with D only.
A lower bandwidth ceiling is a property of this model, insufficient to establish memory saturation.

Projection counts twice input elements times output width. Attention uses four times query elements times key length.
Normalization uses five per element. Training multiplies forward work by two plus an input-gradient term.
Operand bytes include the replay's inputs and output, doubled for training. Embedding uses indices and two output-sized transfers before the training factor.
AdamW uses seven parameter-sized transfers. These are proxies for traffic at the chosen level. Cache reuse, intermediates and actual instruction counts are unknown.

| ID | W | B | Ops/B | GFLOP/s | GB/s | D × I GFLOP/s | Lower limit | SOL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 11 | — | 1,792 | — | — | 0.0317 | — | bytes only | 0.0148% |
| 12 | — | 344,064 | — | — | 6.54 | — | bytes only | 3.05% |
| 13 | — | 28 | — | — | 0.000539 | — | bytes only | 0.000251% |
| 14 | 5,120 | 10,772 | 0.48 | 0.15 | 0.31 | 102.02 | bandwidth | 0.15% |
| 15 | 327,680 | 689,408 | 0.48 | 8.38 | 17.63 | 102.02 | bandwidth | 8.22% |
| 16 | 10,240 | 20,992 | 0.49 | 0.56 | 1.15 | 104.70 | bandwidth | 0.54% |
| 17 | 9,830,400 | 1,331,200 | 7.38 | 92.93 | 12.58 | 1585.05 | bandwidth | 5.86% |
| 18 | 141,950,976 | 4,980,736 | 28.50 | 970.19 | 34.04 | 6117.31 | compute | 24.71% |
| 19 | 6,144 | 8,320 | 0.74 | 0.064 | 0.0866 | 158.51 | bandwidth | 0.0404% |
| 20 | — | 520 | — | — | 0.0419 | — | bytes only | 0.0195% |
| 21 | — | 2,785,280 | — | — | 97.55 | — | bytes only | 45.45% |
| 22 | — | 2,785,280 | — | — | 34.48 | — | bytes only | 16.06% |
| 23 | — | 2,560 | — | — | 0.0926 | — | bytes only | 0.0431% |
| 24 | 320 | 1,024 | 0.31 | 0.0226 | 0.0723 | 67.08 | bandwidth | 0.0337% |
| 25 | 409,600 | 655,872 | 0.62 | 29.33 | 46.96 | 134.05 | bandwidth | 21.88% |
| 26 | 614,400 | 656,384 | 0.94 | 18.63 | 19.90 | 200.91 | bandwidth | 9.27% |
| 27 | 3,840 | 5,120 | 0.75 | 0.12 | 0.16 | 160.98 | bandwidth | 0.0728% |
| 28 | 8,192 | 17,152 | 0.48 | 0.45 | 0.95 | 102.52 | bandwidth | 0.44% |
| 29 | 20,971,520 | 1,016,320 | 20.63 | 1873.23 | 90.78 | 4429.10 | compute | 47.71% |
| 30 | 24,576 | 50,944 | 0.48 | 2.20 | 4.56 | 103.55 | bandwidth | 2.12% |
| 31 | 31,457,280 | 1,049,600 | 29.97 | 209.30 | 6.98 | 6432.99 | compute | 5.33% |
| 32 | 62,914,560 | 1,769,984 | 35.55 | 418.39 | 11.77 | 7629.53 | compute | 10.66% |
| 33 | 50,688 | 20,512 | 2.47 | 0.32 | 0.13 | 530.41 | bandwidth | 0.06% |

### Hardware counters

IDs 34–40 are default probes. Each supported counter was collected separately on index 0 (ID 11, AdamW on 64 floats).
The [counter path](../../scripts/profile_roofline.py) runs five warm-ups, resumes counting for one synchronized operation and reads per-dispatch values.
The portable rows omit individual dispatch identities. Matching the exact dispatches across replays cannot be independently verified.
These are multi-dispatch sums or ranges in the collector's stated units. Cycle counters can count different populations. Dividing them to infer stall percentage is unsafe.

| ID | Counter | Status | Values | Unit | Min–max | Sum |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 34 | `SQ_WAVES` | complete | 8 | waves | 16–16 | 128 |
| 35 | `GRBM_GUI_ACTIVE` | complete | 8 | cycles | 15823–28579 | 170925 |
| 36 | `TCC_HIT` | unsupported | 0 | requests | — | — |
| 37 | `TCC_MISS` | unsupported | 0 | requests | — | — |
| 38 | `SQ_WAIT_ANY` | complete | 8 | cycles | 57517–272337 | 826226 |
| 39 | `FETCH_SIZE` | complete | 8 | KiB | 1–2 | 11.5 |
| 40 | `WRITE_SIZE` | complete | 8 | KiB | 0–0 | 0 |

The reader records 11,776 B for this single probe because the write counter returned only zeros.
Fetches alone cannot establish complete read/write traffic. No measured-traffic fraction is used for any row.
