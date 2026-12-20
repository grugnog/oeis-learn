# Profile refresh measurement tables

[Comparative findings](refresh.md) · [Original tables](measurements.md) · [Field definitions](contracts/review.md#follow-up-measurements)

B is the original capture and R the refresh. The [archive identities and method](refresh.md#evidence-quality) apply throughout. Numbers use the same offline reader. ID ranges include both ends. All times are within one pass. Decimal MB and GB measure bytes transferred or encoded. GiB measures footprint and disk totals. A dash means unavailable or inapplicable. Values are rounded for display.

[Rates and outcomes](#ordinary-accounting) · [Stages](#stage-balances) · [Coordinator](#coordinator-budget) · [Ranks](#ranked-sensitivity) · [Pressure](#workload-position-and-pressure) · [Workers](#worker-coordination) · [Comparison](#proposal-and-verification-detail) · [Solver](#fitting-and-deadlines) · [Caches](#catalog-and-reuse) · [Host](#host-and-memory) · [Saves](#collections-and-saves) · [Device](#device-timeline) · [Updates](#update-overlap) · [Capacity](#capacity-and-controls)

## Coverage

Each live pass starts on a separate G7 copy. Generations in different copies do not describe a shared trajectory. Source verification succeeded. The system pass alone is representative. Active seconds and rates use the selected interval in each progress window. Trace seconds are gate lengths. The calibration has no discovery rate.

| Pass | Attempt | Status | Workers | Warm-up s | Window s | Submissions/s | Tokens/s | Steps/s | Closing save |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B system | 1 | completed | 2 / 12 / 14 | 300.12 | 3,902.73 | 935.56 | 5,271.18 | 9.87 | 9 |
| B python | 1 | completed | 2 / 12 / 14 | 302.92 | 121.05 | 791.78 | 4,511.40 | 8.30 | 8 |
| B native | 2 | limited | 2 / 12 / 14 | 301.07 | 60.09 | 978.45 | 5,543.72 | 10.25 | 9 |
| B rocm | 1 | completed | 2 / 12 / 14 | 300.53 | 10.00 | — | — | — | 8 |
| B training | 1 | completed | 2 / 12 / 14 | 301.36 | 10.01 | — | — | — | 8 |
| R system | 1 | completed | 2 / 12 / 12 | 304.43 | 3,903.07 | 924.04 | 5,207.64 | 9.76 | 10 |
| R python | 1 | completed | 2 / 12 / 12 | 302.04 | 126.19 | 788.26 | 4,464.48 | 8.25 | 8 |
| R native | 1 | limited | 2 / 12 / 12 | 302.31 | 60.23 | 968.81 | 5,568.74 | 10.13 | 9 |
| R rocm | 1 | completed | 2 / 12 / 12 | 304.41 | 10.00 | — | — | — | 9 |
| R training | 1 | completed | 2 / 12 / 12 | 301.59 | 10.04 | — | — | — | 8 |

Both calibrations are limited by counter support. B ran for 21.16 s and R for 23.90 s. Each completed all selected timing trials.

The portable archives do not identify the stopped state by its full checkpoint digest. G7 and equal inherited counters support comparability but cannot certify identical state. Diagnostic overhead, coverage and position differ. For example, the refresh Python pass includes 5,287 cross admissions over 99,474 proposals. Cross admissions per 1,000 proposals were higher there than in ordinary discovery.

## Ordinary accounting

Use the system rows in windows.jsonl. For B use work IDs 4013–4753 and for R 4063–4806 in system.timeline. Rates pool numerators before division. The last two rows in each block remove reports intersecting full collections or the periodic save. The final row also requires start time at least 300 s past the measurement gate.

| Selection | Reports | Wall s | Submitted | Submissions/s | Tokens/s | Updates/s | p05 / p50 / p95 rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B all | 741 | 3,902.727 | 3,651,233 | 935.56 | 5,271.18 | 9.87 | 795.85 / 1,001.68 / 1,122.45 |
| B between | 736 | 3,694.743 | 3,636,121 | 984.13 | 5,544.53 | 10.39 | 813.96 / 1,002.21 / 1,124.39 |
| B later | 676 | 3,393.502 | 3,352,661 | 987.97 | 5,567.23 | 10.42 | 820.02 / 1,005.19 / 1,126.89 |
| R all | 744 | 3,903.075 | 3,606,592 | 924.04 | 5,207.64 | 9.76 | 634.14 / 993.31 / 1,140.87 |
| R between | 739 | 3,710.262 | 3,589,055 | 967.33 | 5,451.41 | 10.22 | 677.60 / 994.31 / 1,141.15 |
| R later | 679 | 3,408.529 | 3,313,938 | 972.25 | 5,480.11 | 10.27 | 690.56 / 996.87 / 1,141.65 |

The wall seconds above sum monotonic report intervals. The reported sustained rates use the discovery clock. Percentiles here and below use the zero-based floor of p × count in ascending order. For source-specific yield, the denominator is submissions of that source. Route and band are separate marginal totals.

| Origin | B submitted | R submitted | B first | R first | B first/M origin | R first/M origin |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| model | 1,217,583 | 1,202,687 | 6 | 7 | 4.93 | 5.82 |
| independent | 1,217,583 | 1,202,687 | 0 | 0 | 0 | 0 |
| edit | 1,064,408 | 1,051,290 | 20 | 22 | 18.79 | 20.93 |
| archive_transfer | 151,659 | 149,928 | 2 | 2 | 13.19 | 13.34 |

Each first-ID cell shows count / per active hour / per million **total** submissions. Rows in different partitions overlap.

| First IDs | B | R |
| --- | ---: | ---: |
| All | 28 / 25.828 / 7.669 | 31 / 28.593 / 8.595 |
| model | 6 / 5.535 / 1.643 | 7 / 6.456 / 1.941 |
| independent | 0 / 0.000 / 0.000 | 0 / 0.000 / 0.000 |
| edit | 20 / 18.449 / 5.478 | 22 / 20.292 / 6.100 |
| archive_transfer | 2 / 1.845 / 0.548 | 2 / 1.845 / 0.555 |
| cross_target | 6 / 5.535 / 1.643 | 5 / 4.612 / 1.386 |
| original | 22 / 20.294 / 6.025 | 26 / 23.981 / 7.209 |
| 100-999 | 6 / 5.535 / 1.643 | 9 / 8.301 / 2.495 |
| 1000-10001 | 21 / 19.371 / 5.751 | 19 / 17.525 / 5.268 |
| 20-99 | 1 / 0.922 / 0.274 | 3 / 2.767 / 0.832 |

| Other events | B | R |
| --- | ---: | ---: |
| repeats | 13,534 | 13,427 |
| promotions | 0 | 0 |
| conversions | 0 | 0 |
| retries | 0 | 0 |
| requalified | 0 | 0 |

| Count | B | R |
| --- | ---: | ---: |
| `accepted` | 3,765 | 3,843 |
| `eligible` | 13,562 | 13,458 |
| `ineligible` | 182,631 | 173,396 |
| `not_accepted` | 192,428 | 183,011 |
| `proposal.subset_retry.fast` | — | 444,822 |
| `proposal.subset_retry.solver` | — | 820,774 |
| `recipient.capacity_skips` | 15,736,390 | 15,510,244 |
| `recipient.checks_submitted` | 149,510 | 140,362 |
| `recipient.fanout_skips` | 17,593 | 13,681 |
| `recipient.pending_skips` | 954 | 1,238 |
| `submitted.constant_refit` | 345,954 | 343,179 |
| `submitted.expression_mutation` | 629,819 | 621,062 |
| `submitted.independent` | 1,217,583 | 1,202,687 |
| `submitted.model` | 1,217,583 | 1,202,687 |
| `submitted.stateful_mutation` | 88,635 | 87,049 |
| `submitted.transfer_mutation` | 75,068 | 74,275 |
| `submitted.transfer_refit` | 76,591 | 75,653 |
| `solver.capacity_recoveries` | — | 486,344 |
| `solver.capacity_skips` | — | 69,899 |
| `solver.timeout` | 143 | 189 |
| `solver.requeued` | 12 | 14 |
| `unresolved_cache_deltas` | 143 | 189 |

Capacity recoveries count fast-only proposals forwarded to a solver despite backlog. They differ from timeout replacement. The eligibility and acceptance counters refer to publications. Counts at distinct stages cannot be interpreted as a same-cohort funnel.

## Stage balances

Opening + entries − exits = closing. Attempts count assignments, service covers successful completions. Solver exits include timeouts. Compare [the original balances](results.md#from-proposals-to-discoveries).

| R stage | Open | Entered | Exited | Close | Assigned | Completed | Service s | Mean ms | B mean ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| fast | 101 | 4,051,414 | 4,051,491 | 24 | 4,051,499 | 4,051,491 | 111.59 | 0.02754 | 0.02765 |
| solver | 9 | 2,199,854 | 2,199,851 | 12 | 2,199,867 | 2,199,662 | 4,826.15 | 2.19 | 2.23 |
| visible | 4 | 1,782,381 | 1,782,296 | 89 | 1,782,301 | 1,782,296 | 2,676.53 | 1.50 | 1.60 |
| admit | 1 | 46,495 | 46,493 | 3 | 46,495 | 46,493 | 5,126.17 | 110.26 | 112.91 |
| cross_admit | 7 | 140,362 | 140,361 | 8 | 140,365 | 140,361 | 24,970.09 | 177.90 | 170.44 |
| stateful | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — | — |

| R completed / ms each | Model | Independent | Edit | Transfer |
| --- | ---: | ---: | ---: | ---: |
| fast | 1,409,546 / 0.02582 | 1,335,090 / 0.02322 | 1,148,859 / 0.03302 | 157,996 / 0.03962 |
| solver | 832,856 / 2.58 | 510,512 / 0.14 | 786,138 / 2.92 | 70,156 / 4.37 |
| visible | 614,261 / 1.46 | 714,420 / 1.36 | 352,912 / 1.73 | 100,703 / 2.00 |
| admit | 12,132 / 57.84 | 2,579 / 32.59 | 31,127 / 138.07 | 655 / 65.04 |
| cross_admit | 48,166 / 235.50 | 73,780 / 70.89 | 14,592 / 447.98 | 3,823 / 486.50 |

| Pool | Slots | Assigned | Service | Assigned outside service | Mean slots serving |
| --- | ---: | ---: | ---: | ---: | ---: |
| B check | 14 | 84.42% | 61.61% | 22.81% | 8.63 |
| B fast | 2 | 83.11% | 1.45% | 81.66% | 0.02905 |
| B solver | 12 | 46.39% | 19.56% | 26.82% | 2.35 |
| R check | 12 | 92.24% | 70.02% | 22.22% | 8.40 |
| R fast | 2 | 82.39% | 1.43% | 80.96% | 0.02859 |
| R solver | 12 | 49.50% | 22.46% | 27.04% | 2.70 |

Depth is sampled at report ends between pauses. Pending includes queued work. Cells show p50 / p95 / p99 / maximum. The page gate counts fast, visible and direct admission. Its threshold applies when the learner decides to release a page, which can occur many times between reports.

| Stage | B queued | R queued | B pending | R pending |
| --- | ---: | ---: | ---: | ---: |
| fast | 90 / 108 / 112 / 117 | 83 / 106 / 110 / 116 | 94 / 109 / 113 / 117 | 89 / 107 / 111 / 116 |
| solver | 4 / 10 / 12 / 16 | 4 / 10 / 13 / 32 | 9 / 14 / 17 / 43 | 9 / 15 / 19 / 80 |
| visible | 5 / 73 / 86 / 97 | 7 / 90 / 98 / 106 | 7 / 76 / 91 / 103 | 11 / 94 / 99 / 106 |
| admit | 0 / 1 / 2 / 4 | 0 / 1 / 3 / 5 | 1 / 6 / 13 / 20 | 1 / 6 / 15 / 23 |
| cross_admit | 0 / 3 / 4 / 7 | 0 / 3 / 5 / 6 | 8 / 8 / 8 / 8 | 8 / 8 / 8 / 8 |
| stateful | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |

## Coordinator budget

Each exclusive phase includes any nested collection on the measured thread. CPU is main-thread CPU. Gap means intersection with completed optimizer-return to next-input spans. Durations in seconds. The final gap is open in both captures. Nested timings in later tables cannot be added.

| Area | B wall | R wall | B CPU | R CPU | B gap | R gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| coordination | 1,268.12 | 1,319.07 | 685.90 | 692.19 | 979.80 | 1,041.66 |
| generation | 1,081.89 | 1,050.94 | 1,041.57 | 1,029.50 | 2.74 | 2.73 |
| training | 543.53 | 537.63 | 230.06 | 230.84 | 3.25 | 3.18 |
| release | 358.41 | 340.42 | 278.44 | 273.01 | 260.22 | 251.96 |
| shared | 283.96 | 298.70 | 234.21 | 232.56 | 48.54 | 64.49 |
| catalog | 171.93 | 176.49 | 159.81 | 160.17 | 171.93 | 176.49 |
| other | 73.57 | 77.67 | 72.28 | 76.25 | 56.97 | 61.13 |
| save | 121.32 | 102.16 | 99.42 | 98.25 | 0 | 102.16 |

| R phase | Calls | Wall s | CPU s | GC s | Gap s | p50 / p95 / p99 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `sample` | 18,793 | 1,021.20 | 1,000.62 | 0.59 | 0 | 67.11 / 134.22 / 134.22 |
| `worker_select` | 3,149,942 | 377.74 | 32.48 | 0.0008845 | 308.86 | 0.01638 / 0.52 / 2.10 |
| `release_page` | 150,340 | 333.68 | 267.57 | 0.52 | 247.93 | 2.10 / 4.19 / 8.39 |
| `backward` | 38,107 | 312.01 | 10.91 | 0 | 0 | 8.39 / 16.78 / 16.78 |
| `worker_drain` | 3,150,687 | 310.21 | 259.98 | 0.14 | 235.69 | 0.03277 / 0.52 / 2.10 |
| `worker_poll` | 3,150,687 | 300.68 | 72.19 | 0.0004429 | 241.32 | 0.13 / 2.10 / 4.19 |
| `handle_results` | 3,150,687 | 277.89 | 275.52 | 0.27 | 214.00 | 0.004096 / 0.52 / 1.05 |
| `catalog_read` | 18,793 | 176.49 | 160.17 | 97.03 | 176.49 | 4.19 / 33.55 / 67.11 |
| `chunk_encoding` | 56,900 | 145.57 | 140.85 | 0.23 | 0 | 4.19 / 8.39 / 8.39 |
| `upload_input` | 56,900 | 81.93 | 52.30 | 0.03578 | 24.87 | 1.05 / 2.10 / 4.19 |
| `other` | — | 77.67 | 76.25 | 0.001901 | 61.13 | — |
| `optimizer` | 38,107 | 55.28 | 54.32 | 0.20 | 0.33 | 2.10 / 2.10 / 4.19 |
| `forward_loss` | 38,107 | 53.81 | 52.14 | 0.01083 | 0 | 8.39 / 16.78 / 16.78 |
| `worker_dispatch` | 3,338,213 | 52.55 | 52.01 | 0.07239 | 41.79 | 0.008192 / 0.06554 / 0.13 |
| `prepare_input` | 56,900 | 46.25 | 15.36 | 0.0338 | 39.62 | 0.52 / 2.10 / 8.39 |
| `prediction` | 38,107 | 44.99 | 43.27 | 0.66 | 0 | 1.05 / 2.10 / 4.19 |
| `pack_parents` | 1 | 38.83 | 37.26 | 0.42 | 38.83 | 68,719.48 / 68,719.48 / 68,719.48 |
| `capture_loops` | 1 | 34.97 | 34.79 | 0.0807 | 34.97 | 68,719.48 / 68,719.48 / 68,719.48 |
| `loss` | 38,107 | 30.25 | 29.77 | 0.002679 | 0 | 0.52 / 2.10 / 4.19 |
| `encode` | 18,793 | 26.23 | 25.43 | 0.06249 | 2.33 | 8.39 / 16.78 / 67.11 |
| `sequence_encoding` | 56,900 | 24.95 | 24.05 | 0.12 | 0 | 0.52 / 1.05 / 2.10 |
| `targets` | 38,107 | 24.40 | 23.91 | 0.001147 | 0 | 0.52 / 2.10 / 2.10 |
| `commit_generation` | 1 | 19.03 | 17.40 | 0.0002167 | 19.03 | 34,359.74 / 34,359.74 / 34,359.74 |
| `clear_gradients` | 38,107 | 11.29 | 10.99 | 0.006037 | 0 | 0.52 / 0.52 / 0.52 |
| `training_draw` | 38,107 | 5.60 | 5.54 | 0.000784 | 2.85 | 0.26 / 1.05 / 8.39 |
| `stateful_input` | 2,480 | 4.79 | 3.53 | 0.00129 | 2.67 | 1.05 / 8.39 / 16.78 |
| `serialize_bundle` | 1 | 3.59 | 3.58 | 0.02567 | 3.59 | 4,294.97 / 4,294.97 / 4,294.97 |
| `decode` | 18,793 | 3.51 | 3.45 | 0 | 0.40 | 67.11 / 134.22 / 268.44 |
| `capture_training_snapshot` | 1 | 3.28 | 3.04 | 0.0003935 | 3.28 | 4,294.97 / 4,294.97 / 4,294.97 |
| `donor_parent` | 75,653 | 1.95 | 1.92 | 0 | 1.36 | 0.03277 / 0.06554 / 0.06554 |
| `publish` | 1 | 0.67 | 0.67 | 0 | 0.67 | 68,719.48 / 68,719.48 / 68,719.48 |
| `bundle_hash` | 1 | 0.65 | 0.65 | 0 | 0.65 | 1,073.74 / 1,073.74 / 1,073.74 |
| `capture_state` | 1 | 0.37 | 0.37 | 0.03951 | 0.37 | 68,719.48 / 68,719.48 / 68,719.48 |
| `seal_training_snapshot` | 1 | 0.32 | 0.32 | 0 | 0.32 | 536.87 / 536.87 / 536.87 |
| `bundle_fsync` | 1 | 0.26 | 0.04997 | 0 | 0.26 | 268.44 / 268.44 / 268.44 |
| `rotate` | 1 | 0.08109 | 0.07783 | 0.0001328 | 0.08109 | 134.22 / 134.22 / 134.22 |
| `lineage_flush` | 1 | 0.03683 | 0.008804 | 0 | 0.03683 | 67.11 / 67.11 / 67.11 |
| `bundle_write` | 1 | 0.01578 | 0.01572 | 0 | 0.01578 | 68,719.48 / 68,719.48 / 68,719.48 |
| `publication` | 1 | 0.01384 | 0.002082 | 0 | 0.01384 | 16.78 / 16.78 / 16.78 |
| `compact_weights` | 1 | 0.01167 | 0.01161 | 0 | 0.01167 | 16.78 / 16.78 / 16.78 |
| `export_fsync` | 1 | 0.00937 | 0.0002413 | 0 | 0.00937 | 16.78 / 16.78 / 16.78 |
| `export_model` | 1 | 0.006217 | 0.003758 | 0 | 0.006217 | 33.55 / 33.55 / 33.55 |
| `bundle_directory_fsync` | 1 | 0.002719 | 3.242e-05 | 0 | 0.002719 | 4.19 / 4.19 / 4.19 |
| `export_serialize` | 1 | 0.001937 | 0.001931 | 0 | 0.001937 | 2.10 / 2.10 / 2.10 |
| `bundle_serialize` | 1 | 0.0004803 | 0.0004755 | 0 | 0.0004803 | 68,719.48 / 68,719.48 / 68,719.48 |
| `update_to_input` | 38,106 | 0 | 0 | 0 | 0 | 67.11 / 134.22 / 268.44 |

Call latency uses the upper edge of the inclusive histogram bin, usually up to twice the lower edge. A call can contain other phases. For the gap row only the histogram applies. The three worker phases poll, select and drain are distinct exclusive spans.

## Ranked sensitivity

Original and new ranks refer to the reader's opportunities.jsonl. Each system phase is reduced in isolation at fixed work. Main-thread GC is removed from enclosing phases and shown once. Affected seconds span the measured window including one periodic save. Each saving is **zero to the listed seconds**. Gain is the throughput ceiling at a 25% cost cut, using T / (T − saved) − 1. No exposure is assumed for parallel worker seconds, other-thread GC or diagnostic activity. Poll, select and other remain unranked.

| R rank | B rank | Phase | Group | B cost | R cost | R 10% | R 25% | R 50% | R gain |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | `sample` | E | 1,051.22 | 1,020.61 | 102.06 | 255.15 | 510.30 | 6.99% |
| 2 | 2 | `release_page` | D | 351.20 | 333.15 | 33.32 | 83.29 | 166.58 | 2.18% |
| 3 | 4 | `backward` | F | 318.78 | 312.01 | 31.20 | 78.00 | 156.01 | 2.04% |
| 4 | 3 | `worker_drain` | B | 320.49 | 310.07 | 31.01 | 77.52 | 155.04 | 2.03% |
| 5 | 5 | `handle_results` | B | 279.59 | 277.62 | 27.76 | 69.40 | 138.81 | 1.81% |
| 6 | 6 | `chunk_encoding` | G | 146.87 | 145.33 | 14.53 | 36.33 | 72.67 | 0.94% |
| 7 | 7 | `gc` | C | 99.28 | 100.57 | 10.06 | 25.14 | 50.29 | 0.65% |
| 8 | 9 | `upload_input` | G | 63.64 | 81.89 | 8.19 | 20.47 | 40.95 | 0.53% |
| 9 | 8 | `catalog_read` | I | 75.32 | 79.46 | 7.95 | 19.86 | 39.73 | 0.51% |
| 10 | 10 | `optimizer` | F | 55.43 | 55.07 | 5.51 | 13.77 | 27.54 | 0.35% |
| 11 | 11 | `forward_loss` | F | 55.15 | 53.80 | 5.38 | 13.45 | 26.90 | 0.35% |
| 12 | 12 | `worker_dispatch` | B | 53.44 | 52.48 | 5.25 | 13.12 | 26.24 | 0.34% |
| 13 | 13 | `prepare_input` | G | 48.21 | 46.22 | 4.62 | 11.55 | 23.11 | 0.30% |
| 14 | 15 | `prediction` | F | 45.14 | 44.33 | 4.43 | 11.08 | 22.17 | 0.28% |
| 15 | 16 | `pack_parents` | H | 37.46 | 38.41 | 3.84 | 9.60 | 19.20 | 0.25% |
| 16 | 14 | `capture_loops` | H | 47.06 | 34.89 | 3.49 | 8.72 | 17.45 | 0.22% |
| 17 | 17 | `loss` | F | 28.18 | 30.24 | 3.02 | 7.56 | 15.12 | 0.19% |
| 18 | 18 | `encode` | E | 26.56 | 26.16 | 2.62 | 6.54 | 13.08 | 0.17% |
| 19 | 20 | `sequence_encoding` | G | 24.99 | 24.84 | 2.48 | 6.21 | 12.42 | 0.16% |
| 20 | 21 | `targets` | F | 23.35 | 24.40 | 2.44 | 6.10 | 12.20 | 0.16% |
| 21 | 19 | `commit_generation` | H | 25.16 | 19.03 | 1.90 | 4.76 | 9.52 | 0.12% |
| 22 | 22 | `clear_gradients` | F | 11.33 | 11.29 | 1.13 | 2.82 | 5.64 | 0.07235% |
| 23 | 23 | `training_draw` | F | 5.72 | 5.60 | 0.56 | 1.40 | 2.80 | 0.03587% |
| 24 | 24 | `stateful_input` | D | 4.79 | 4.79 | 0.48 | 1.20 | 2.40 | 0.0307% |
| 25 | 25 | `serialize_bundle` | H | 4.46 | 3.56 | 0.36 | 0.89 | 1.78 | 0.02281% |
| 26 | 26 | `decode` | E | 3.54 | 3.51 | 0.35 | 0.88 | 1.76 | 0.02252% |
| 27 | 27 | `capture_training_snapshot` | H | 3.30 | 3.28 | 0.33 | 0.82 | 1.64 | 0.02104% |
| 28 | 28 | `donor_parent` | D | 2.02 | 1.95 | 0.20 | 0.49 | 0.98 | 0.01251% |
| 29 | 29 | `publish` | H | 1.13 | 0.67 | 0.06701 | 0.17 | 0.34 | 0.004292% |
| 30 | 30 | `bundle_hash` | H | 0.64 | 0.65 | 0.06516 | 0.16 | 0.33 | 0.004174% |
| 31 | 32 | `capture_state` | H | 0.46 | 0.33 | 0.03292 | 0.08231 | 0.16 | 0.002109% |
| 32 | 33 | `seal_training_snapshot` | H | 0.40 | 0.32 | 0.032 | 0.08 | 0.16 | 0.00205% |
| 33 | 31 | `bundle_fsync` | H | 0.57 | 0.26 | 0.02621 | 0.06554 | 0.13 | 0.001679% |
| 34 | 37 | `rotate` | H | 0.0169 | 0.08096 | 0.008096 | 0.02024 | 0.04048 | 0.0005186% |
| 35 | 34 | `lineage_flush` | H | 0.0263 | 0.03683 | 0.003683 | 0.009209 | 0.01842 | 0.0002359% |
| 36 | 35 | `bundle_write` | H | 0.01896 | 0.01578 | 0.001578 | 0.003945 | 0.00789 | 0.0001011% |
| 37 | 40 | `publication` | H | 0.005415 | 0.01384 | 0.001384 | 0.00346 | 0.006919 | 8.864e-05% |
| 38 | 36 | `compact_weights` | H | 0.0188 | 0.01167 | 0.001167 | 0.002916 | 0.005833 | 7.472e-05% |
| 39 | 38 | `export_fsync` | H | 0.009077 | 0.00937 | 0.000937 | 0.002343 | 0.004685 | 6.002e-05% |
| 40 | 39 | `export_model` | H | 0.008132 | 0.006217 | 0.0006217 | 0.001554 | 0.003108 | 3.982e-05% |
| 41 | 41 | `bundle_directory_fsync` | H | 0.003626 | 0.002719 | 0.0002719 | 0.0006797 | 0.001359 | 1.741e-05% |
| 42 | 42 | `export_serialize` | H | 0.001996 | 0.001937 | 0.0001937 | 0.0004842 | 0.0009683 | 1.24e-05% |
| 43 | 43 | `bundle_serialize` | H | 0.0004485 | 0.0004803 | 4.803e-05 | 0.0001201 | 0.0002402 | 3.076e-06% |

## Workload position and pressure

Use system.timeline work intervals outside the five excluded reports in each capture. Pooled rates, equal-weight report means for other columns. Direct and cross columns are successful service seconds **reported on completion** per elapsed second. Long services spanning a boundary can cause a short report to exceed slot capacity on this measure. B lacks this split per report. Check service comes from occupancy, independent of receipt time.

| Reports | N | Wall s | Rate | Defer % | Check % | Visible queue | Cores | Sample µs/token | Direct s/s | Cross s/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B all | 736 | 3,694.74 | 984.13 | 25.89 | 64.65 | 10.75 | 12.37 | 50.85 | — | — |
| B visible ≥64 | 46 | 230.97 | 751.24 | 36.08 | 79.38 | 79.83 | 14.07 | 58.03 | — | — |
| B check ≥90% | 9 | 45.23 | 364.90 | 61.98 | 92.73 | 71.56 | 15.11 | 64.94 | — | — |
| B rate <500 | 12 | 60.28 | 372.11 | 58.90 | 91.12 | 69.42 | 15.33 | 65.78 | — | — |
| B fastest 74 | 74 | 370.93 | 1,128.96 | 25.64 | 59.23 | 4.12 | 10.47 | 44.29 | — | — |
| R all | 739 | 3,710.26 | 967.33 | 27.43 | 73.03 | 23.55 | 12.35 | 50.94 | 1.36 | 6.66 |
| R visible ≥64 | 136 | 682.58 | 803.37 | 36.42 | 82.55 | 83.66 | 12.95 | 54.57 | 2.11 | 6.39 |
| R check ≥90% | 30 | 150.63 | 530.97 | 55.42 | 92.29 | 80.70 | 13.10 | 58.61 | 3.52 | 6.11 |
| R rate <500 | 17 | 85.50 | 386.36 | 60.63 | 91.36 | 76.24 | 13.76 | 64.04 | 5.39 | 4.41 |
| R fastest 74 | 74 | 371.13 | 1,148.79 | 25.49 | 65.54 | 7.47 | 10.05 | 43.44 | 0.78 | 6.27 |
| R rate <500 ±2 reports | 62 | 311.24 | 765.45 | 39.33 | 80.24 | 48.52 | 12.86 | 55.13 | 3.40 | 5.90 |

The following refresh regions were identified from repeated dips. They are descriptive and subject to selection bias. Select whole reports by end-of-report usable count in the half-open ranges. Counters measure read-ahead position, which can lead the page being processed.

| Usable range | Pass | Work IDs | Rate | Defer % | Check % | Visible queue | Direct s/s | Cross s/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 14,000–20,000 | 610 | 4087–4091 | 624.54 | 44.46 | 84.34 | 78.20 | 3.89 | 6.44 |
| 14,000–20,000 | 611 | 4340–4344 | 732.52 | 40.69 | 82.33 | 70.80 | 4.16 | 5.62 |
| 14,000–20,000 | 612 | 4582–4587 | 772.52 | 34.89 | 77.36 | 52.00 | 3.31 | 5.93 |
| 45,000–51,000 | 610 | 4107–4111 | 906.69 | 31.67 | 77.63 | 45.60 | 2.51 | 6.73 |
| 45,000–51,000 | 611 | 4360–4364 | 795.12 | 42.49 | 83.88 | 39.40 | 4.24 | 6.19 |
| 45,000–51,000 | 612 | 4603–4607 | 856.84 | 37.66 | 82.50 | 37.40 | 3.66 | 5.58 |
| 155,000–162,000 | 610 | 4175–4181 | 629.58 | 41.85 | 79.53 | 60.29 | 3.69 | 5.10 |
| 155,000–162,000 | 611 | 4426–4431 | 657.88 | 46.82 | 80.86 | 47.67 | 4.42 | 5.40 |
| 155,000–162,000 | 612 | 4670–4675 | 643.34 | 40.85 | 79.73 | 50.83 | 4.21 | 5.07 |

Pair construction and sensitivity are described in the [assessment](refresh.md#shared-resources). A resource reading joins the half-open work interval containing its timestamp. Mean within interval, then mean across intervals. Percentages use elapsed time, except GPU busy which is the reported sensor value.

| Selection | N | Cores | Solver | Check | GPU GHz | Busy % | W | µs/token | Backward ms | Defer % | Rate |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B offset lighter | 111 | 11.36 | 1.90 | 8.33 | 1.34 | 34.37 | 117.44 | 47.40 | 8.16 | 25.92 | 1,020.72 |
| B offset heavier | 111 | 14.31 | 3.68 | 9.52 | 0.80 | 47.96 | 119.56 | 57.22 | 8.64 | 26.18 | 910.32 |
| R offset lighter | 123 | 10.99 | 1.86 | 8.02 | 1.36 | 33.39 | 116.73 | 46.95 | 8.08 | 27.51 | 1,014.31 |
| R offset heavier | 123 | 13.86 | 3.91 | 8.84 | 0.83 | 46.89 | 119.27 | 56.02 | 8.47 | 27.49 | 913.73 |
| R position lighter | 124 | 11.06 | 1.88 | 8.08 | 1.33 | 33.31 | 116.89 | 47.24 | 8.09 | 28.08 | 1,003.15 |
| R position heavier | 124 | 13.94 | 3.97 | 8.85 | 0.82 | 47.22 | 119.39 | 56.37 | 8.51 | 27.21 | 913.83 |
| R restricted lighter | 25 | 11.58 | 2.27 | 8.18 | 1.30 | 35.84 | 118.78 | 47.50 | 8.15 | 25.07 | 1,018.98 |
| R restricted heavier | 25 | 14.25 | 4.69 | 8.41 | 0.75 | 50.51 | 119.56 | 57.43 | 8.64 | 25.09 | 937.30 |
| R fifth lighter | 147 | 10.09 | 1.30 | 7.66 | 1.57 | 29.97 | 115.05 | 43.81 | 7.94 | 25.52 | 1,086.06 |
| R fifth heavier | 147 | 14.72 | 4.90 | 8.73 | 0.69 | 49.28 | 119.43 | 59.57 | 8.77 | 27.88 | 851.69 |

## Worker coordination

System counters. Visits use the settled slot count times drains as an approximation. Poll replies include wakes for useful results. A poll may contain nested work.

| Counter | B | R |
| --- | ---: | ---: |
| `assignments` | 3,923,950 | 3,461,335 |
| `calls.worker_drain` | 2,719,826 | 3,150,687 |
| `empty_reply_queues` | 65,427,459 | 71,582,692 |
| `reply_messages` | 25,332,743 | 25,080,194 |
| `blocking_poll_reply` | 1,283,258 | 1,499,213 |
| `blocking_poll_timeout` | 183 | 588 |
| `results_on_wakeup` | 8,275,937 | 8,197,432 |

The next tables use python.diagnostics.1 in each archive. Per-job sums overlap. Histogram p50 and p99 are upper bin edges in ms. The lower edge of each nonzero bin is approximately half. Queue ends at assignment, collection starts at worker finish, ready refill covers an eligible free slot. A frame carries a message. A job can use several frames.

| Stage | Jobs | Batches | Requests MB | Replies MB | Reply frames | Notified | Eligible slot s | Service s | Collection s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B fast | 106,478 | 13,358 | 41.22 | 69.96 | 332,792 | 8,486 | 31.08 | 2.88 | 1,196.32 |
| R fast | 110,343 | 13,902 | 42.57 | 72.43 | 344,931 | 8,430 | 36.71 | 2.96 | 1,206.18 |
| B solver | 57,238 | 56,109 | 40.79 | 44.01 | 228,950 | 15,066 | 361.89 | 81.07 | 478.42 |
| R solver | 59,478 | 57,594 | 42.26 | 45.62 | 237,914 | 15,581 | 384.00 | 127.53 | 470.07 |
| B visible | 50,034 | 29,966 | 48.20 | 88.41 | 180,071 | 12,398 | 114.80 | 76.69 | 498.21 |
| R visible | 52,168 | 20,641 | 47.20 | 90.79 | 177,142 | 11,496 | 76.06 | 76.20 | 610.38 |
| B admit | 996 | 979 | 2.21 | 13.28 | 6,076 | 489 | 7.19 | 156.90 | 12.44 |
| R admit | 1,000 | 946 | 2.21 | 13.94 | 5,851 | 497 | 7.36 | 127.21 | 11.47 |
| B cross_admit | 3,962 | 3,865 | 6.33 | 45.10 | 23,807 | 1,600 | 24.73 | 853.48 | 53.90 |
| R cross_admit | 5,287 | 4,933 | 8.38 | 65.03 | 31,365 | 2,144 | 30.47 | 844.17 | 74.06 |

| Stage | Queue | Delivery | Service | Collection | Ready refill | Reply encode | Reply decode |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B fast | 134.2 / 268.4 | 1.049 / 4.194 | 0.03277 / 0.1311 | 8.389 / 134.2 | 2.097 / 16.78 | 0.002047 / 0.008191 | 0.002047 / 0.008191 |
| R fast | 134.2 / 268.4 | 1.049 / 4.194 | 0.03277 / 0.1311 | 8.389 / 134.2 | 2.097 / 16.78 | 0.002047 / 0.008191 | 0.002047 / 0.008191 |
| B solver | 0.5243 / 33.55 | 0.5243 / 8.389 | 0.2621 / 8.389 | 4.194 / 134.2 | 0.5243 / 33.55 | 0.004095 / 0.01638 | 0.004095 / 0.008191 |
| R solver | 0.5243 / 67.11 | 0.5243 / 8.389 | 0.2621 / 8.389 | 4.194 / 134.2 | 1.049 / 33.55 | 0.004095 / 0.01638 | 0.004095 / 0.008191 |
| B visible | 1.049 / 268.4 | 0.5243 / 4.194 | 2.097 / 4.194 | 4.194 / 134.2 | 0.5243 / 33.55 | 0.008191 / 0.03277 | 0.004095 / 0.06553 |
| R visible | 4.194 / 536.9 | 1.049 / 4.194 | 2.097 / 4.194 | 4.194 / 134.2 | 0.5243 / 33.55 | 0.008191 / 0.03277 | 0.004095 / 0.06553 |
| B admit | 0.5243 / 67.11 | 0.5243 / 16.78 | 16.78 / 8590 | 4.194 / 134.2 | 0.5243 / 33.55 | 0.008191 / 0.06553 | 0.01638 / 0.2621 |
| R admit | 1.049 / 134.2 | 1.049 / 33.55 | 16.78 / 4295 | 4.194 / 134.2 | 0.5243 / 33.55 | 0.01638 / 0.06553 | 0.03277 / 0.2621 |
| B cross_admit | 1.049 / 134.2 | 1.049 / 33.55 | 16.78 / 8590 | 8.389 / 134.2 | 0.2621 / 33.55 | 0.008191 / 0.06553 | 0.01638 / 0.2621 |
| R cross_admit | 4.194 / 134.2 | 1.049 / 268.4 | 16.78 / 8590 | 8.389 / 134.2 | 0.2621 / 33.55 | 0.01638 / 0.06553 | 0.03277 / 0.1311 |

## Proposal and verification detail

R Python diagnostic. Counters under proposal and flow fields under admit and cross_admit report nested wall and thread CPU. Submission calls may release several proposals. The enclosing times are exclusive release wall or completed worker service. They come from distinct observation boundaries, so the fractions only locate likely costs.

| Stage | Substep | Calls | Wall s | CPU s | Share of enclosing wall |
| --- | ---: | ---: | ---: | ---: | ---: |
| proposal | draws | 4,146 | 1.24 | 0.81 | 11.30% |
| proposal | edits | 4,146 | 2.45 | 2.03 | 22.37% |
| proposal | novelty | 33,167 | 5.23 | 3.21 | 47.89% |
| proposal | submit | 37,313 | 1.96 | 1.87 | 17.91% |
| proposal | dispatch | 4,146 | 0.31 | 0.29 | 2.84% |
| admit | prepare | 1,000 | 0.36 | 0.36 | 0.29% |
| admit | simplification | 1,000 | 0.63 | 0.62 | 0.50% |
| admit | comparison | 1,000 | 119.37 | 114.71 | 93.84% |
| admit | qualification | 1,000 | 6.59 | 4.73 | 5.18% |
| admit | witness | 7 | 0.03036 | 0.01475 | 0.02387% |
| admit | evidence | 1,000 | 0.20 | 0.12 | 0.16% |
| cross_admit | prepare | 5,287 | 1.40 | 1.39 | 0.17% |
| cross_admit | simplification | 5,287 | 1.48 | 1.46 | 0.18% |
| cross_admit | comparison | 5,287 | 787.04 | 761.65 | 93.23% |
| cross_admit | qualification | 5,287 | 53.10 | 50.15 | 6.29% |
| cross_admit | witness | 101 | 0.27 | 0.14 | 0.03182% |
| cross_admit | evidence | 5,287 | 0.75 | 0.51 | 0.08842% |

| Route | Fresh | Reused | No comparison | Completed | Comparison ms/completion |
| --- | ---: | ---: | ---: | ---: | ---: |
| admit | 648 | 117 | 235 | 1,000 | 119.37 |
| cross_admit | 2,618 | 1,763 | 906 | 5,287 | 148.86 |

No comparison is the diagnostic label for a path that did not enter pair comparison, including identical executables. It does not indicate a lower configured coverage. No timing split between fresh and reused checks is available.

## Fitting and deadlines

R system.diagnostics.0–188, all 189 solver cutoffs. Age begins at arrival. Cutoff spans the recorded attempt. Replacement ends after launch. HWM is lifetime high-water memory for that worker. Subset size is the number of selected terms.

| Quantity | p50 | p95 | p99 | Max | Max ID |
| --- | ---: | ---: | ---: | ---: | ---: |
| Queue ms | 0.34 | 21.36 | 57.93 | 30,159.21 | 127 |
| Age s | 30.03 | 30.05 | 46.86 | 60.19 | 127 |
| Cutoff s | 30.03 | 30.03 | 35.49 | 46.83 | 25 |
| Replacement ms | 8.87 | 84.34 | 165.23 | 185.33 | 185 |
| Lifetime HWM GiB | 0.26 | 1.82 | 3.54 | 4.13 | 185 |
| Structure bytes | 241.00 | 417.00 | 598.00 | 643.00 | 147 |
| Subset | 4.00 | 20.00 | 20.00 | 20.00 | 1 |

For each R work interval between pauses, intersect all timeout spans with it and divide their summed seconds by interval length. This retrospective count of concurrent attempts that eventually timed out misses work whose cutoff is after the gate. The last row is a subset of the third.

| Average concurrent | N | Rate | Process cores | Solver cores | GPU GHz | µs/token | Check % | Defer % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| <0.1 | 186 | 981.16 | 11.09 | 1.23 | 1.31 | 47.42 | 75.65 | 30.32 |
| 0.1 to <2 | 272 | 987.03 | 11.93 | 2.33 | 1.14 | 49.29 | 73.23 | 27.36 |
| ≥2 | 281 | 939.12 | 13.60 | 4.20 | 0.85 | 54.87 | 71.09 | 25.58 |
| ≥4 | 48 | 883.03 | 15.04 | 5.69 | 0.66 | 60.50 | 70.57 | 25.37 |

## Catalog and reuse

System counters and tested_signatures. Hit fraction uses hits divided by hits plus misses for the namespace. Hot and durable hits count once each as reported. Avoided calls count operations and carry no time estimate.

| Namespace | Hits | Misses | Hit % | Avoided | Evictions |
| --- | ---: | ---: | ---: | ---: | ---: |
| B fit | 7,066 | 6,286,413 | 0.11% | 7,066 | 5,794,440 |
| R fit | 7,257 | 6,243,896 | 0.12% | 7,257 | 5,614,603 |
| B visible | 1,737 | 1,807,564 | 0.096% | 28,338 | 1,807,564 |
| R visible | 2,317 | 1,779,979 | 0.13% | 37,336 | 1,779,979 |
| B comparison | 55,481 | 100,240 | 35.63% | 359,787,848 | 0 |
| R comparison | 51,077 | 97,933 | 34.28% | 331,799,310 | 0 |
| B qualification | 152,640 | 43,553 | 77.80% | 34,432,423 | 0 |
| R qualification | 143,888 | 42,966 | 77.01% | 32,992,532 | 0 |
| B extension | 8,141 | 9,371 | 46.49% | 0 | 0 |
| R extension | 8,124 | 9,475 | 46.16% | 0 | 0 |
| B loop_witness | 2,266 | 4,386 | 34.06% | 0 | 0 |
| R loop_witness | 2,285 | 4,451 | 33.92% | 0 | 0 |

Only R python.flow has the namespace SQL split. Values are encoded payload sizes including integrity data. SQL time includes scheduling and waits. A missing row is not evidence of a free operation.

| Namespace | Operation | Calls | Wall ms | CPU ms | Payload MB |
| --- | ---: | ---: | ---: | ---: | ---: |
| comparison | read | 5,146 | 834.31 | 834.62 | 0.42 |
| comparison | validation | 1,880 | 36.36 | 38.10 | — |
| comparison | write | 3,266 | 10,601.64 | 852.26 | 1.83 |
| qualification | read | 6,287 | 843.29 | 842.04 | 6.00 |
| qualification | version | 134 | 2.10 | 2.30 | — |
| qualification | validation | 5,127 | 88.77 | 91.21 | — |
| qualification | write | 1,160 | 3,549.76 | 213.04 | 3.34 |
| extension | read | 270 | 30.93 | 30.83 | 0.0176 |
| extension | validation | 147 | 1.12 | 1.25 | — |
| extension | write | 123 | 306.29 | 20.06 | 0.01791 |
| loop_witness | read | 108 | 11.95 | 12.06 | 0.002374 |
| loop_witness | validation | 42 | 0.14 | 0.17 | — |
| loop_witness | write | 66 | 149.02 | 10.48 | 0.003749 |

## Host and memory

System samples within the gate only. Process rates are means over available readings. Main-thread scheduling rates sum over workers in that role. Running is scheduled CPU, runnable is ready but waiting. RSS double counts shared pages. CPU policy readings and GPU hwmon values are snapshots. For counters use last minus first, and for disk busy divide the delta by the sample span. Disk scope includes other host activity.

| Capture | Timeline IDs | Readings | Mean process cores | Host busy % | Other cores est. | I/O wait % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| B | 580–3874 | 3295 | 11.85 | 38.76 | 0.58 | 0.28 |
| R | 573–3861 | 3289 | 11.92 | 38.89 | 0.55 | 0.27 |

| Role | Cores | Main running s/s | Main runnable s/s | Minor faults/s | Major faults/s | Mean sum RSS GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| B coordinator | 1.04 | 0.72 | 0.008236 | 445.87 | 0.03625 | 16.66 |
| R coordinator | 1.02 | 0.72 | 0.007755 | 446.07 | 0.001707 | 16.51 |
| B fast | 0.07945 | 0.07944 | 0.002006 | 0.03064 | 0 | 0.07064 |
| R fast | 0.07825 | 0.07825 | 0.001755 | 0.02238 | 0 | 0.07327 |
| B solver | 2.36 | 2.36 | 0.006175 | 23,801.37 | 0.0007381 | 2.09 |
| R solver | 2.68 | 2.68 | 0.00581 | 24,688.65 | 0 | 2.05 |
| B check | 8.37 | 8.37 | 0.10 | 2,132,719.28 | 0.0002447 | 1.48 |
| R check | 8.13 | 8.13 | 0.0947 | 2,102,353.49 | 0 | 1.29 |

| Gauge min / mean / max | B | R |
| --- | ---: | ---: |
| cpu_min_khz GHz | — | 1.87 / 2.57 / 4.73 |
| cpu_mean_khz GHz | — | 2.18 / 4.02 / 4.93 |
| cpu_max_khz GHz | — | 4.21 / 4.68 / 5.15 |
| freq1_input GHz | 0.60 / 1.11 / 1.91 | 0.60 / 1.05 / 1.89 |
| power1_average W | 23.04 / 114.75 / 136.03 | 24.05 / 115.51 / 134.05 |
| temp1_input °C | 31.00 / 44.74 / 49.00 | 30.00 / 44.06 / 48.00 |
| gpu_busy_percent % | 0 / 37.51 / 60.00 | 0 / 38.50 / 61.00 |
| pss_bytes GiB | 16.95 / 19.55 / 30.05 | 16.84 / 19.20 / 24.85 |
| private_bytes GiB | 16.91 / 19.50 / 30.00 | 16.79 / 19.15 / 24.80 |
| shared_bytes GiB | 0.76 / 0.86 / 0.88 | 0.73 / 0.84 / 0.85 |
| memory.current GiB | 25.31 / 32.52 / 39.82 | 18.62 / 25.81 / 36.81 |
| MemAvailable_bytes GiB | 90.95 / 100.95 / 103.64 | 94.97 / 101.20 / 104.03 |
| memory.swap.current GiB | 0 / 0 / 0 | 0 / 0 / 0 |
| mem_info_gtt_used GiB | 0.56 / 0.56 / 0.56 | 0.56 / 0.56 / 0.56 |
| mem_info_vram_used GiB | 0.15 / 0.15 / 0.15 | 0.15 / 0.15 / 0.15 |
| state_bytes GiB | 27.47 / 29.86 / 33.90 | 27.48 / 29.82 / 33.81 |
| tested-v2.sqlite_bytes GiB | 12.42 / 14.01 / 15.50 | 12.43 / 13.97 / 15.42 |
| wal_bytes GiB | 0.005441 / 0.41 / 1.84 | 0.005441 / 0.41 / 1.82 |
| free_bytes GiB | 895.91 / 900.28 / 903.22 | 842.60 / 846.92 / 849.79 |

| Counter delta | B | R |
| --- | ---: | ---: |
| cgroup_cpu_some_us s | 24.50 | 22.94 |
| cgroup_io_some_us s | 26.96 | 13.98 |
| cgroup_memory_some_us s | 0.28 | 0.07025 |
| cgroup_nr_throttled  | 0 | 0 |
| cgroup_pgmajfault  | 152.00 | 7.00 |
| cgroup_pswpin  | 0 | 0 |
| cgroup_pswpout  | 0 | 0 |
| cgroup_pgscan  | 4,186,729.00 | 0 |
| disk0.busy_ms % | 9.87 | 10.15 |
| disk0.read_sectors GiB | 16.04 | 1.75 |
| disk0.write_sectors GiB | 21.14 | 20.80 |

The python.diagnostics.1538 thread sample breakdown is wall sampling. A thread can be off CPU. Worker and unresolved frames hide native detail. No native site table survived capture.

| Python role | Samples | Site counts, descending |
| --- | ---: | ---: |
| B background | 69,571 | worker 67,171, unresolved 2,399, solving 1 |
| B check | 33,586 | simplification 18,845, worker 13,474, qualification 849, data 285, generation 61, unresolved 36, training 34, execution 2 |
| B coordinator | 2,399 | training 724, unresolved 719, generation 336, worker 330, data 161, wait 114, qualification 14, simplification 1 |
| B fast | 4,798 | worker 4,770, generation 14, unresolved 12, fitting 2 |
| B other | 2,399 | unresolved 2,399 |
| B solver | 28,788 | worker 28,743, unresolved 31, generation 14 |
| R background | 64,773 | worker 62,373, unresolved 2,399, solving 1 |
| R check | 28,788 | simplification 16,966, worker 10,337, qualification 987, data 318, generation 70, unresolved 56, training 49, execution 5 |
| R coordinator | 2,399 | unresolved 751, training 682, generation 326, worker 326, data 189, wait 116, qualification 8, simplification 1 |
| R fast | 4,798 | worker 4,776, generation 12, unresolved 9, fitting 1 |
| R other | 2,399 | unresolved 2,399 |
| R solver | 28,788 | worker 28,747, unresolved 22, generation 19 |

## Collections and saves

System timeline full collections are embedded in the coordinator phases. Collecting thread CPU can belong to another thread. Only R records ownership and outcomes.

| Full GC ID | Start s | End s | Phase | Owner | Wall s | Thread CPU s | Collected / uncollectable |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B 6885 | 673.78 | 692.00 | — | — | 18.22 | 18.19 | — |
| B 9726 | 1,585.37 | 1,603.28 | — | — | 17.90 | 17.86 | — |
| B 12396 | 2,441.17 | 2,459.16 | — | — | 17.99 | 17.94 | — |
| B 14421 | 3,211.88 | 3,229.67 | — | — | 17.79 | 17.75 | — |
| R 6920 | 667.52 | 685.85 | catalog_read | True | 18.33 | 18.29 | 0 / 0 |
| R 9694 | 1,559.06 | 1,577.08 | upload_input | False | 18.02 | 17.96 | 0 / 0 |
| R 12339 | 2,409.63 | 2,428.15 | catalog_read | True | 18.53 | 18.47 | 0 / 0 |
| R 14283 | 3,137.18 | 3,155.06 | catalog_read | True | 17.88 | 17.83 | 9 / 0 |

| System | Gen 0 wall s | Gen 1 wall s | Gen 2 wall s | Main wall s | Main in catalog s | Session to first update s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| B | 29.91 | 17.47 | 71.90 | 99.28 | 96.60 | 352.55 |
| R | 29.92 | 17.85 | 72.75 | 100.57 | 97.03 | 339.11 |

First update is one-time context from system.diagnostics.0 in B and system.diagnostics.189 in R. Only periodic G8 in the following system timeline is in the sustained rate. Other publications and peaks outside the gate remain separate.

| ID | Trigger | Wall s | Loops s | Parents s | Commit s | Bundle fsync s | Bundle MB | Peak PSS GiB | Peak WAL GiB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B 17309 G8 | periodic | 121.41 | 47.14 | 37.88 | 25.16 | 0.57 | 1,500.16 | 23.98 | 1.84 |
| B 17310 G9 | exit | 119.49 | 35.30 | 56.31 | 18.76 | 0.30 | 1,500.71 | 23.69 | 1.84 |
| R 17402 G8 | periodic | 102.25 | 34.97 | 38.83 | 19.03 | 0.26 | 1,500.22 | 23.18 | 1.82 |
| R 17403 G9 | exit | 108.44 | 36.42 | 56.95 | 5.67 | 0.68 | 1,500.86 | 21.71 | 1.82 |
| R 17404 G10 | exit | 83.23 | 35.78 | 38.95 | 0.0007955 | 0.27 | 1,500.86 | 19.62 | 1.82 |

## Device timeline

Each row uses its own trace clock, matched to the corresponding pass via its clock anchors. Use rocm.diagnostics.0 and training.diagnostics.0 in each archive. The activity union includes traced kernels and copies. Delay is activity start minus linked API return and can be negative. API and device spans overlap. Long gaps are at least 10 ms. Gaps plus busy union exhaust each gate.

| Trace | Gate ms | Busy ms | Busy % | Kernel ms | Copy ms | API ms | API ∩ busy ms | Idle ms | Error µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B rocm | 10,000.17 | 829.31 | 8.29% | 826.78 | 2.53 | 2,027.03 | 140.33 | 9,170.86 | 74.98 |
| B training | 10,013.59 | 1,399.09 | 13.97% | 1,395.88 | 3.21 | 1,509.17 | 239.90 | 8,614.50 | 1,872.59 |
| R rocm | 10,001.50 | 783.43 | 7.83% | 781.14 | 2.28 | 1,894.46 | 132.95 | 9,218.07 | 178.78 |
| R training | 10,041.39 | 1,517.07 | 15.11% | 1,514.01 | 3.06 | 1,665.40 | 265.21 | 8,524.32 | 234.81 |

| Trace | APIs | Kernels | Copies | Linked | Unmatched | Lost | Unknown ms | Copy MB by direction | Delay min / p50 / p95 / p99 µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B rocm | 3,133,124 | 193,089 | 210 | 193,299 | 0 | False | 0 | unknown 15.68 | -2,016.04 / 4.16 / 48.16 / — |
| B training | 302,635 | 212,483 | 244 | 212,727 | 0 | False | 0 | htod 17.92 | -1,264.01 / 3.94 / 441.76 / — |
| R rocm | 2,798,480 | 171,891 | 206 | 172,097 | 0 | False | 0 | h2d 15.16 | -518.15 / 4.18 / 51.43 / 174.18 |
| R training | 286,414 | 201,340 | 224 | 201,564 | 0 | False | 0 | h2d 16.77 | -107,226.13 / 4.25 / 1,021.26 / 6,089.35 |

| Trace | Short n | Short ms | Long n | Long ms | Longest ms | Next issue known | Before issue ms | After return ms | Outstanding max | Fence ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| B rocm | 193,196 | 4,649.77 | 103 | 4,521.10 | 165.96 | 0 | — | — | 0 | — |
| B training | 212,611 | 4,172.21 | 117 | 4,442.30 | 139.35 | 117 | 4,256.12 | — | 0 | — |
| R rocm | 171,999 | 4,541.62 | 99 | 4,676.45 | 249.93 | 99 | 4,304.53 | 4.88 | 0 | 0 |
| R training | 201,456 | 4,006.31 | 109 | 4,518.01 | 451.38 | 109 | 4,289.13 | 4.62 | 0 | 0 |

For R, split each long gap at the issue and return of the next linked API, clipping both to the gap. The middle portion lies inside that API. Out-of-order starts and overlapping calls can obscure dependencies. Outstanding follows the returned-API rule. Group by the largest summed overlapping host category, breaking ties by first archived key. Host spans can nest. Following phase is the issuing context. IDs are suffixes of each pass in diagnostics.jsonl. See [B gap IDs](measurements.md#device-idle-intervals).

| R rocm host | Next phase | n | Total ms | Before issue ms | Inside API ms | After return ms | IDs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| worker | upload_input | 68 | 2,355.09 | 2,342.65 | 12.44 | 0 | 2–8, 10–11, 15–19, 21–22, 24, 26–28, 30–31, 33–34, 36–40, 42–45, 47, 49–54, 56, 60–61, 63–71, 73–77, 79–80, 82–83, 88, 90–91, 93–94, 98–99 |
| generation | upload_input | 15 | 1,147.82 | 1,145.93 | 1.89 | 0 | 9, 12, 20, 23, 29, 32, 41, 48, 57, 62, 78, 81, 86, 92, 95 |
| unresolved | upload_input | 6 | 500.33 | 498.60 | 1.73 | 0 | 25, 35, 55, 87, 89, 96 |
| generation | sample | 5 | 342.73 | 104.76 | 235.93 | 2.04 | 13–14, 58–59, 72 |
| training | unresolved | 4 | 243.68 | 126.80 | 114.95 | 1.94 | 46, 84–85, 97 |
| training | chunk_encoding | 1 | 86.81 | 85.79 | 0.11 | 0.91 | 1 |

| R training host | Next phase | n | Total ms | Before issue ms | Inside API ms | After return ms | IDs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| worker | upload_input | 82 | 2,614.03 | 2,601.36 | 12.67 | 0 | 1, 3–4, 6–7, 9–12, 14–20, 22–25, 28–33, 37–49, 52–58, 60–64, 66–73, 75–76, 78–79, 81–82, 84–85, 87–88, 93–94, 96–97, 99–103, 105–107, 109 |
| generation | upload_input | 14 | 936.48 | 931.92 | 4.56 | 0 | 2, 5, 8, 21, 27, 59, 65, 74, 83, 86, 89, 95, 98, 108 |
| unresolved | upload_input | 3 | 348.36 | 346.12 | 2.24 | 0 | 26, 77, 80 |
| generation | sample | 4 | 261.62 | 156.28 | 103.33 | 2.01 | 34, 36, 90, 92 |
| training | chunk_encoding | 1 | 108.16 | 107.67 | 0.03892 | 0.44 | 13 |
| training | optimizer | 1 | 102.26 | 101.11 | 0.0394 | 1.11 | 104 |
| training | prediction | 1 | 102.18 | 0 | 101.27 | 0.91 | 51 |
| training | sample | 2 | 24.86 | 24.68 | 0.07177 | 0.10 | 35, 91 |
| training | sequence_encoding | 1 | 20.07 | 19.99 | 0.03731 | 0.04921 | 50 |

R grouped durations are activity **sums** in ms. The three classifications view the same work. An unresolved phase can have a valid launch link. A missing operator table in ROCm reflects available trace scope. Values in the last column are summed durations attributed to same-thread launches tagged with a training batch, independently of temporal overlap.

| By phase | ROCm ms | Training ms | Batch-attributed ms |
| --- | ---: | ---: | ---: |
| unresolved | 308.64 | 592.21 | — |
| sample | 297.70 | 585.04 | — |
| chunk_encoding | 77.43 | 158.39 | 107.27 |
| prediction | 35.73 | 74.43 | 74.43 |
| forward_loss | 16.55 | 27.94 | 27.94 |
| sequence_encoding | 10.88 | 22.40 | 13.55 |
| encode | 11.20 | 19.73 | — |
| decode_step | 7.75 | 11.81 | — |
| upload_input | 7.56 | 9.59 | 6.64 |
| optimizer | 6.09 | 7.99 | 7.99 |
| loss | 2.91 | 5.84 | 5.84 |
| targets | 0.61 | 1.14 | 1.14 |
| prefill | 0.21 | 0.30 | — |
| backward | 0.14 | 0.27 | 0.27 |

| By kernel | ROCm ms | Training ms | Batch-attributed ms |
| --- | ---: | ---: | ---: |
| gemm | 312.69 | 574.46 | — |
| unresolved | 174.57 | 371.28 | — |
| elementwise | 95.81 | 185.56 | — |
| normalization | 61.82 | 122.04 | — |
| reduction | 48.70 | 94.13 | — |
| indexing | 46.93 | 89.84 | — |
| copy | 30.24 | 59.95 | — |
| softmax | 4.30 | 8.76 | — |
| optimizer | 6.09 | 7.99 | — |

| By operator | ROCm ms | Training ms | Batch-attributed ms |
| --- | ---: | ---: | ---: |
| gemm | — | 572.28 | — |
| unresolved | — | 440.72 | — |
| attention | — | 256.79 | — |
| normalization | — | 137.86 | — |
| indexing | — | 100.65 | — |
| softmax | — | 8.76 | — |

## Update overlap

Training timeline. Use only clipped update duration in the trace gate. Per-update busy sensitivity allows both edges to move by the reported clock uncertainty. Bounds truncate at zero and covered duration for fixed coverage. B predates exact intersections. See [the original estimate](results.md) for the binned bounds.

R 1680–1746 spans 67 consecutive updates, consuming 13,003,117 through publication 13,003,184. Each version advances one step. Total coverage 2,427.42 ms. Temporal busy intersection 743.58 ms (30.63% of coverage, 49.01% of gate busy), sensitivity 712.12–775.05 ms. Tagged issue sum 245.06 ms. Long-gap intersection 556.34 ms.

| Autograd | Links | Unmatched | Positive bytes | Positive events |
| --- | ---: | ---: | ---: | ---: |
| B training.diagnostics.150 | 29,185 | 0 | 2,993,071,089,220 | 600,262 |
| R training.diagnostics.142 | 28,232 | 0 | 2,835,694,292,436 | 283,907 |

| R device | Positive events | Negative events | Positive bytes | Freed bytes | Net bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| cpu | 28,648 | 28,648 | 2,590,676 | 2,590,676 | 0 |
| gpu | 255,259 | 255,242 | 2,835,691,701,760 | 2,835,691,208,704 | 493,056 |

## Capacity and controls

IDs in calibration.capacity.0 identify each selection. Counts are frequencies in the Python diagnostic shape inventory. They include per-parameter optimizer records and are unsuitable as time shares. The selection digest matches the corresponding Python pass. All reference, operator and pressure timings use seven samples following three warmups. Each service time is the median synchronized duration per repetition. Issue is the median dispatch duration and can include blocking.

| Selection | Selected | Recorded | Coverage | Seconds | Competing GB/s |
| --- | ---: | ---: | ---: | ---: | ---: |
| B | 348,343 | 1,923,785 | 18.11% | 21.16 | 16.49 |
| R | 343,922 | 1,885,166 | 18.24% | 23.90 | 16.32 |

| Reference | B / R IDs | Pressure | B rate | R rate | R issue µs | R service µs | R min–max µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| host GB/s | 1 / 13 | False | 36.04 | 36.85 | 7,278.06 | 7,285.23 | 7,270.87–7,581.42 |
| multicore GB/s | 2 / 14 | False | 131.16 | 131.97 | 2,028.47 | 2,034.09 | 2,008.43–2,102.58 |
| device GB/s | 3 / 15 | False | 214.64 | 214.77 | 2.35 | 1,249.88 | 1,248.08–1,255.16 |
| h2d GB/s | 4 / 16 | False | 80.40 | 80.16 | 2.17 | 1,674.29 | 1,673.34–1,675.49 |
| d2h GB/s | 5 / 17 | False | 64.46 | 64.61 | 1.82 | 2,077.46 | 2,076.93–2,079.90 |
| gemm GFLOP/s | 6 / 18 | False | 3,925.90 | 3,909.62 | 10.28 | 35,154.06 | 34,877.05–35,210.64 |
| device GB/s | 7 / 19 | True | 205.23 | 204.40 | 2.37 | 1,313.27 | 1,311.24–1,318.42 |
| h2d GB/s | 8 / 20 | True | 75.34 | 75.14 | 2.37 | 1,786.30 | 1,782.08–1,788.86 |
| d2h GB/s | 9 / 21 | True | 67.57 | 67.58 | 1.93 | 1,986.07 | 1,983.62–1,987.39 |
| gemm GFLOP/s | 10 / 22 | True | 3,543.86 | 3,520.65 | 11.58 | 39,037.95 | 38,670.27–39,187.01 |

R controls replay the two most frequent completed projections (operator indices 17 and 20, calibration IDs 40 and 43). Order within direction is fixed. Rate for compute is modeled GFLOP/s on the competing CPU thread, for copy read plus write GB/s. Frequencies bracket the entire trial. Per-repetition issue and synchronized service share host overhead.

| R ID | Index | Load | Rate | Reps | Block ms | Issue µs | Service µs | Min–max µs | GPU before / after GHz |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 17 | idle | — | 11,627 | 115.67 | 9.92 | 9.93 | 9.89–10.00 | 1.39 / 1.55 |
| 2 | 17 | compute | 396.62 | 11,627 | 129.02 | 10.55 | 10.56 | 10.48–13.95 | 1.54 / 1.71 |
| 3 | 17 | copy | 45.60 | 11,627 | 123.62 | 10.03 | 10.09 | 9.99–13.68 | 1.67 / 1.81 |
| 4 | 17 | copy | 45.88 | 11,627 | 117.02 | 9.95 | 10.02 | 9.98–10.06 | 1.77 / 1.89 |
| 5 | 17 | compute | 333.45 | 11,627 | 146.46 | 12.23 | 12.24 | 12.13–14.58 | 1.88 / 2.01 |
| 6 | 17 | idle | — | 11,627 | 115.97 | 9.97 | 9.98 | 9.80–10.06 | 2.01 / 2.11 |
| 7 | 20 | idle | — | 1,904 | 236.32 | 112.34 | 112.45 | 112.17–146.17 | 2.11 / 2.28 |
| 8 | 20 | compute | 366.50 | 1,904 | 308.86 | 161.30 | 161.39 | 159.61–163.62 | 2.28 / 2.44 |
| 9 | 20 | copy | 43.65 | 1,904 | 289.02 | 144.53 | 145.07 | 122.64–208.14 | 2.39 / 2.51 |
| 10 | 20 | copy | 44.56 | 1,904 | 277.09 | 144.46 | 144.79 | 143.67–146.28 | 2.45 / 2.55 |
| 11 | 20 | compute | 349.80 | 1,904 | 309.61 | 161.54 | 161.68 | 160.45–164.82 | 2.53 / 2.63 |
| 12 | 20 | idle | — | 1,904 | 275.09 | 144.53 | 144.65 | 141.07–146.61 | 2.63 / 2.69 |

### Operator trials

B service shown only for a matching operator, shape, mode, stride, dtype and gradient flags at the same index. B suffix = R suffix − 12. Inputs remain synthetic. See the [original trials](measurements.md#limits-by-trial) for other B shapes and the operand model. Each comparison is descriptive.

| R ID | Operation | Mode | Shape | R calls | B service µs | R issue µs | R service µs | R min–max µs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 23 | adamw | update | 64 | 111,500 | 56.47 | 45.07 | 46.68 | 44.43–56.31 |
| 24 | adamw | update | 192×64 | 13,380 | 52.59 | 43.50 | 44.99 | 43.97–46.40 |
| 25 | adamw | update | scalar | 1 | 51.99 | 43.09 | 44.59 | 44.16–47.95 |
| 26 | attention | forward | 1×4×1×16 | 16,532 | 34.22 | 26.97 | 28.25 | 26.98–68.16 |
| 27 | attention | forward | 64×4×1×16 | 8,914 | 39.10 | 27.09 | 34.74 | 33.88–56.71 |
| 28 | attention | forward | 1×4×1×16 | 10 | 18.18 | 12.32 | 13.94 | 13.07–38.61 |
| 29 | attention | training | 32×4×20×16 | 2,230 | 105.79 | 59.31 | 64.95 | 64.56–107.76 |
| 30 | attention | training | 32×4×76×16 | 262 | 146.31 | 54.76 | 146.70 | 145.46–147.43 |
| 31 | attention | training | 1×4×2×16 | 1 | — | 50.70 | 52.10 | 51.12–109.20 |
| 32 | embedding | forward | 1×1 | 8,266 | 12.42 | 4.84 | 12.44 | 11.35–12.95 |
| 33 | embedding | forward | 64×20×16 | 1,108 | 28.55 | 4.42 | 7.41 | 7.36–18.25 |
| 34 | embedding | training | 32×20×16 | 2,230 | 80.78 | 59.62 | 61.44 | 60.51–92.76 |
| 35 | embedding | training | 1×2×8 | 1 | — | 23.12 | 24.48 | 24.15–26.52 |
| 36 | normalization | forward | 1×1×64 | 57,862 | 14.17 | 5.85 | 14.20 | 13.88–14.62 |
| 37 | normalization | forward | 64×20×64 | 5,540 | 13.97 | 5.75 | 13.97 | 13.95–20.64 |
| 38 | normalization | training | 32×20×64 | 15,610 | 32.98 | 30.94 | 32.26 | 31.09–51.30 |
| 39 | normalization | training | 1×2×64 | 2 | — | 30.17 | 31.43 | 30.89–32.05 |
| 40 | projection | forward | 1×1×64 | 49,596 | 18.08 | 10.79 | 18.06 | 17.01–20.65 |
| 41 | projection | forward | 64×20×64 | 4,432 | 11.20 | 9.46 | 10.80 | 10.75–11.75 |
| 42 | projection | forward | 1×1×64 | 33,064 | 11.18 | 9.72 | 10.89 | 10.83–14.67 |
| 43 | projection | training | 32×20×64 | 8,920 | 150.30 | 108.87 | 110.49 | 108.77–131.18 |
| 44 | projection | training | 32×20×256 | 4,460 | 150.37 | 107.89 | 109.38 | 108.61–113.52 |
| 45 | projection | training | 1×2×33 | 1 | — | 109.64 | 111.11 | 110.89–111.72 |

### Ideal limits

For modeled work W, operand bytes B and elapsed t, intensity I = W/B. Use R idle compute C from ID 18 and device copy bandwidth D from ID 15. The speed-of-light fraction is (W/t) / min(C, D × I), or (B/t) / D without a defensible operation count. The lower modeled ceiling is identified in each row. Measured traffic and measured saturation remain unavailable.

| R ID | W | Ideal B | Ops/B | GFLOP/s | GB/s | D × I GFLOP/s | Limit | Ideal SOL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 23 | — | 1,792 | — | — | 0.03839 | — | bytes only | 0.01788% |
| 24 | — | 344,064 | — | — | 7.65 | — | bytes only | 3.56% |
| 25 | — | 28 | — | — | 0.000628 | — | bytes only | 0.0002924% |
| 26 | 5,120 | 10,772 | 0.48 | 0.18 | 0.38 | 102.08 | bandwidth | 0.18% |
| 27 | 327,680 | 689,408 | 0.48 | 9.43 | 19.85 | 102.08 | bandwidth | 9.24% |
| 28 | 10,240 | 20,992 | 0.49 | 0.73 | 1.51 | 104.77 | bandwidth | 0.70% |
| 29 | 9,830,400 | 1,331,200 | 7.38 | 151.36 | 20.50 | 1,585.99 | bandwidth | 9.54% |
| 30 | 141,950,976 | 4,980,736 | 28.50 | 967.64 | 33.95 | 6,120.92 | compute | 24.75% |
| 31 | 3,072 | 4,160 | 0.74 | 0.05896 | 0.07984 | 158.60 | bandwidth | 0.03718% |
| 32 | — | 520 | — | — | 0.04181 | — | bytes only | 0.01947% |
| 33 | — | 2,785,280 | — | — | 375.76 | — | bytes only | 174.96% |
| 34 | — | 2,785,280 | — | — | 45.33 | — | bytes only | 21.11% |
| 35 | — | 1,280 | — | — | 0.05228 | — | bytes only | 0.02434% |
| 36 | 320 | 1,024 | 0.31 | 0.02254 | 0.07211 | 67.12 | bandwidth | 0.03358% |
| 37 | 409,600 | 655,872 | 0.62 | 29.32 | 46.95 | 134.13 | bandwidth | 21.86% |
| 38 | 614,400 | 656,384 | 0.94 | 19.04 | 20.34 | 201.03 | bandwidth | 9.47% |
| 39 | 1,920 | 3,072 | 0.62 | 0.06109 | 0.09774 | 134.23 | bandwidth | 0.04551% |
| 40 | 8,192 | 17,152 | 0.48 | 0.45 | 0.95 | 102.58 | bandwidth | 0.44% |
| 41 | 20,971,520 | 1,016,320 | 20.63 | 1,942.55 | 94.14 | 4,431.71 | compute | 49.69% |
| 42 | 24,576 | 50,944 | 0.48 | 2.26 | 4.68 | 103.61 | bandwidth | 2.18% |
| 43 | 31,457,280 | 1,049,600 | 29.97 | 284.70 | 9.50 | 6,436.79 | compute | 7.28% |
| 44 | 62,914,560 | 1,769,984 | 35.55 | 575.21 | 16.18 | 7,634.03 | compute | 14.71% |
| 45 | 25,344 | 18,960 | 1.34 | 0.23 | 0.17 | 287.08 | bandwidth | 0.07945% |

### Counter scope

Default probes on index 0 only. Separate replays lack shared dispatch identities. Sums can span several kernels and counter populations differ. Zero-only writes cannot validate traffic, and wait divided by active cycles would have no reliable interpretation.

| Name | Unit | B / R IDs | B sum | R sum | R values |
| --- | ---: | ---: | ---: | ---: | ---: |
| SQ_WAVES | waves | 34 / 46 | 128.0 | 128.0 | 8 |
| GRBM_GUI_ACTIVE | cycles | 35 / 47 | 170,925.0 | 146,028.0 | 8 |
| TCC_HIT | requests | 36 / 48 | unsupported | unsupported | 0 |
| TCC_MISS | requests | 37 / 49 | unsupported | unsupported | 0 |
| SQ_WAIT_ANY | cycles | 38 / 50 | 826,226.0 | 609,502.0 | 8 |
| FETCH_SIZE | KiB | 39 / 51 | 11.5 | 11.5625 | 8 |
| WRITE_SIZE | KiB | 40 / 52 | 0.0 | 0.0 | 8 |
