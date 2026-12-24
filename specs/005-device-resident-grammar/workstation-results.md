# Spec 005 HIP result — keep the reference writer

The eager device writer took **39.89% more time per token** at the median
across five warmed pairs on Strix Halo. It reproduced the reference programs
and reduced host waits, but lost every pair. The controller stopped at SC-004.
The Rust grammar with its reusable mask remains the default. This result
settles the adoption decision for the tested candidate. No rerun is needed.

## Acceptance

| [Criterion](spec.md#measurable-outcomes) | Verdict | Evidence |
| --- | --- | --- |
| SC-001 | Passed | All 37 choices agreed across 6,237 prefixes and 230,769 probability checks for budgets 4–128. All eight forbidden transitions were rejected. The diagnostic caught the deliberately omitted `one` after `body return`. |
| SC-002 | Passed | Both reference runs and the candidate agreed on all eight cases, including ordered draws, programs, final RNG state and the next draw. Both writer switches reproduced the uninterrupted run. Seven buffered pages kept version 13,000,294 and eight fresh pages used 13,000,295. |
| SC-003 | Passed | Unsupported input and recoverable failure preserved the reference continuation. An unsafe fault after a draw submitted nothing and left the saved bundle intact. Reference restart and CPU reopen passed. The CPU rehearsal covered interrupted validation and receipt reuse. |
| SC-004 | Failed | Waits fell and the device made up to six choices between waits. Median paired time savings were −39.89%. The gate requires positive savings. |
| SC-005 | Incomplete | The controller skipped all three discovery pairs after SC-004 failed. There is no measurement of end-to-end throughput or discovery yield. |

## Fixed sampler timing

Each arm replayed the same four ordinary 64-row batches, totaling 4,792
tokens in 254 decoder steps. The [timed calls](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/replay_sampler.py)
include setup, final transfer and Rust rendering. Each pair uses the total
elapsed time divided by its token count. Savings are
`100 × (reference − device) / reference` on time per token.

| Pair | First writer | Reference (ns) | Device (ns) | Savings |
| ---: | --- | ---: | ---: | ---: |
| 1 | Reference | 171,425,840 | 238,909,971 | −39.37% |
| 2 | Device | 170,798,906 | 238,874,125 | −39.86% |
| 3 | Reference | 169,996,666 | 238,266,988 | −40.16% |
| 4 | Device | 170,414,206 | 238,386,717 | −39.89% |
| 5 | Reference | 170,482,252 | 238,494,563 | −39.89% |

The ordinary batches determine the timing verdict. The other cases show how
the same writers handled smaller batches and different completion patterns.
Each column reports its own median across the five pairs.

| Case | Tokens per arm per pair | Reference (µs/token) | Device (µs/token) | Paired savings |
| --- | ---: | ---: | ---: | ---: |
| Ordinary | 4,792 | 35.58 | 49.77 | −39.89% |
| Partial, seven rows | 133 | 164.96 | 233.62 | −42.00% |
| Singleton | 46 | 579.67 | 838.73 | −44.83% |
| Simultaneous EOS | 32 | 83.40 | 117.57 | −40.97% |
| Lone survivor | 297 | 89.26 | 128.66 | −44.15% |

## Where the waits went

In separate ROCm traces of the four ordinary batches, the device writer
eliminated all 254 mask uploads and cut completion checks from 254 to 147.
Both writers still waited 124 times to compact active rows. The device writer
read back final histories once per batch. The [wait accounting](contracts/validation.md#fixed-correctness-and-timing)
excludes setup, final history and timing fences.

| Ordinary traces | Reference | Device |
| --- | ---: | ---: |
| Scheduled completion checks per step | 1.000 | 0.579 |
| All observed decoding waits | 632 | 271 |
| Observed waits per step | 2.488 | 1.067 |
| GPU kernels including prefill | 17,341 | 29,681 |
| Kernels at 1–8 active rows (121 steps) | 7,813 | 13,519 |
| Kernels above 8 active rows (133 steps) | 9,320 | 15,942 |

The device writer still made just one choice in 92 of its 147 groups.
Observed waits fell 57.1%, while kernel launches rose 71.2%. The extra launches
appeared at both small and large widths. The traces suggest a cost worth
investigating, but they cannot isolate how much of the slowdown came from
launches. The separate grammar-only `torch.compile` diagnostic hit Dynamo's
recompilation limit of eight. Only eager execution was timed in the five pairs.

## Evidence and reproduction

The 19 December 2026 UTC run used an AMD Radeon 8060S (`gfx1151`),
PyTorch `2.15.0+rocm10.2.0` and HIP `7.17.26434`. The fixed replay used
generation 7, model version 13,000,293 and seeds 95000–95007.

| Identity | Recorded value |
| --- | --- |
| Learner and controller | [`94605dc8`](https://github.com/grugnog/oeis-learn/commit/94605dc800c80adb60a3d3efa4a25788347d79ae) |
| Catalog revision | `57bbd254e161585873f56950ff19ba6dc4aeb66c` |
| Checkpoint SHA-256 | `e99fa620f5ced42cf96815af9cb22d6263e85925a5b20779be02d0287a56bf9c` |
| Review ZIP SHA-256 | `7ee76d56fe6590938fa11ff2d8bc36075f740ad861ec53d5b0b87416edbd9fc1` |

The [offline review](quickstart.md#review-historical-archives) reproduced
`measurement_status=failed` and `decision=keep-reference`. Independent checks
matched all four stage receipts, ten trace digests and 80 timed calls to the
retained evidence. The closing seal matched the recorded source, catalog,
history and cache inputs. The original ZIP and raw traces stay outside Git.
