# Phase 9 HIP comparison — keep the Rust writer

All six device variants reproduced the reference results. Rust was faster
in **all 30 ordinary pairs**. The closest candidate, `triton-graph`, took
**4.48% more time per token** at the median. No variant qualified for
discovery windows. Keep the existing reusable-mask writer as the default.

The [first workstation run](workstation-results.md) tested eager tensors
alone. This comparison used the same checkpoint, encoded inputs, seeds
and reference draws. Each variant had its own paired reference timings.

## Fixed sampler timing

Each arm generated 4,792 tokens in 254 steps over four ordinary 64-row
batches. Timings include setup, final transfer and Rust rendering. The
two time columns are independent medians over five warmed pairs. Savings
are the median of `100 × (reference − device) / reference` computed within
each pair using elapsed time per token. Positive savings are required.

| Variant | Rust (µs/token) | Device (µs/token) | Paired savings |
| --- | ---: | ---: | ---: |
| `eager` | 35.17 | 49.22 | −40.03% |
| `reuse` | 36.13 | 50.15 | −38.94% |
| `compiled` | 35.76 | 44.72 | −25.15% |
| `triton` | 35.05 | 38.86 | −10.79% |
| `compiled-graph` | 36.81 | 43.42 | −18.16% |
| `triton-graph` | 36.08 | 37.70 | **−4.48%** |

For `triton-graph` the paired savings in run order were −6.48%, −4.13%,
−4.48%, −4.39% and −4.83%. Rust ran first in pairs 1, 3 and 5. The median
gap across the four ordinary batches was 7.74 ms, or 30.48 µs per decoder
step. Rust also won each individual batch comparison across all eight cases
and six variants, 240 comparisons in total.

### Other batch shapes

These cases are diagnostic. Each cell gives median paired savings. In the
lone-survivor case, row 31 ran alone for 41 of 45 steps.

| Variant | Partial, 7 rows | Singleton | Simultaneous EOS | Lone survivor |
| --- | ---: | ---: | ---: | ---: |
| `eager` | −42.07% | −43.82% | −41.25% | −43.40% |
| `reuse` | −41.93% | −44.87% | −42.69% | −44.25% |
| `compiled` | −27.12% | −28.59% | −27.06% | −27.50% |
| `triton` | −11.48% | −13.16% | −15.11% | −12.59% |
| `compiled-graph` | −20.31% | −20.40% | −23.36% | −20.37% |
| `triton-graph` | −5.57% | −5.73% | −11.66% | −4.85% |

## What changed in the decoder

Separate ROCm traces cover the same four ordinary batches. The counts below
exclude setup, final history and harness waits. Direct kernel counts include
prefill. A graph launch can execute multiple kernels, so the direct count
does not measure total GPU work for graph variants.

| Writer | Decoding waits | Waits/step | Mask + transition kernels | All direct kernels | Graph launches |
| --- | ---: | ---: | ---: | ---: | ---: |
| Rust reference | 632 | 2.488 | 0 | 17,341 | 0 |
| `eager` | 271 | 1.067 | 11,627 | 29,681 | 0 |
| `reuse` | 147 | 0.579 | 11,627 | 29,681 | 0 |
| `compiled` | 147 | 0.579 | 2,440 | 19,921 | 0 |
| `triton` | 147 | 0.579 | 508 | 17,989 | 0 |
| `compiled-graph` | 147 | 0.579 | 2,440 | 17,421 | 500 |
| `triton-graph` | 147 | 0.579 | 508 | 15,489 | 500 |

- Pinned index reuse removed all 124 compaction waits. The 124 index
  uploads remained. The optimized paths waited only at 147 completion
  boundaries, a 76.7% reduction from Rust. Of those groups, 92 had one
  choice and the longest had six.
- Triton ran one mask and one transition kernel per step, cutting grammar
  kernels by 95.6% from eager execution. Each TorchInductor variant built
  four mask and four transition graphs. Each graph variant captured 114
  feed-forward graphs during warm-up. No timed call required a new build,
  Triton specialization or graph capture.
- Graph replay reduced direct decoder kernels by 2,500 and added 500
  device-to-device copies in each traced comparison with its corresponding
  uncaptured variant. The timings cannot isolate the cost of those copies
  or attribute the remaining gap to a single operation. A Rust writer with
  the same decoder graphs would be a useful control for a future experiment.

## Acceptance and evidence

| [Criterion](spec.md#measurable-outcomes) | Result for all six variants |
| --- | --- |
| SC-001 passed | All 37 choices agreed over 6,237 prefixes and 230,769 probability checks. Eight forbidden transitions were rejected. The deliberate omission was detected and reproduced. |
| SC-002 passed | Both reference runs and the device agreed on all eight cases, including draw order, attention, programs, RNG state and next draw. Both switch directions preserved 56 buffered releases at version 13,000,294 and 64 fresh releases at 13,000,295. Both graph variants also matched across an uninterrupted optimizer update. |
| SC-003 passed | Recoverable and unsupported cases preserved reference continuation. The injected unsafe fault submitted nothing. Restart and CPU reopen passed. |
| SC-004 failed | Every variant reduced waits and allowed multiple choices between waits. Every median paired time saving was negative. |
| SC-005 skipped | No candidate qualified. The run provides no end-to-end throughput or discovery yield estimate. |

The 19 December 2026 UTC comparison ran on the AMD Radeon 8060S
(`gfx1151`) with PyTorch `2.15.0+rocm10.2.0`, HIP `7.17.26434` and Triton
`3.9.0`. The replay used generation 7, model version 13,000,293 and seeds
95000–95007.

| Identity | Recorded value |
| --- | --- |
| Learner and controller | [`81426bfa`](https://github.com/grugnog/oeis-learn/commit/81426bfa0decd9fafc9648b1f231a6b718e8c474) |
| Catalog revision | `57bbd254e161585873f56950ff19ba6dc4aeb66c` |
| Checkpoint SHA-256 | `e99fa620f5ced42cf96815af9cb22d6263e85925a5b20779be02d0287a56bf9c` |
| Review ZIP SHA-256 | `8d071134feb38ca6340c29f4f37762e9c060ba8f81b01e05314e42173b6b72af` |

The [offline reviewer](quickstart.md#one-hip-workstation-command) reproduced
`measurement_status=failed`, `winner=null` and `decision=keep-reference`.
An independent calculation matched the 18 completed stage receipts and
their dependencies, 60 trace digests, 480 timed calls and the closing input
seal. The archive contains trace summaries and digests. Raw traces stay on
the workstation.

```bash
./scripts/validate-005-hip.sh --review /path/to/review.zip
```
