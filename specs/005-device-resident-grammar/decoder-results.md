# Phase 10 HIP comparison — keep the Rust writer

**Keep the existing reusable-mask Rust writer as the default.** Both Triton
variants passed SC-001 through SC-004. The selected candidate,
`triton-fused-graph`, reduced fixed sampling time per token by **9.92%**.
In discovery, submissions per active second changed by **−0.37%** in pair 1
and **+1.02%** in pair 3. The reference trainer failed during shutdown in
pair 2. The [SC-005 adoption criteria](spec.md#measurable-outcomes) failed.

The best fixed result came from `rust-expanded-graph` at **17.06%** less
time per token. This control retained the Rust grammar and read back every
choice. It was ineligible under SC-004 and has no discovery measurement.
It is the strongest candidate for a separate decoder experiment.

## Fixed sampling

Each trial ran five warmed, alternating pairs against its own unmodified
reference. Each ordinary arm generated 4,792 tokens in 254 steps across
four 64-row batches. The time columns are separate medians. Savings are
the median of the five within-pair percentage reductions in time per token.
The last two columns come from separate ROCm traces of the trial arm.

| Trial | Reference µs/token | Trial µs/token | Paired savings | Decode waits | Direct kernels |
| --- | ---: | ---: | ---: | ---: | ---: |
| `rust-graph` | 36.52 | 34.64 | +5.28% | 632 | 14,841 |
| `rust-bias` | 35.52 | 33.85 | +4.72% | 632 | 15,849 |
| `rust-bias-graph` | 37.10 | 32.87 | +11.63% | 508 | 13,349 |
| `rust-expanded-graph` | 36.50 | 30.22 | +17.06% | 508 | 12,349 |
| `triton-expanded-graph` | 37.19 | 34.28 | +7.84% | 147 | 12,997 |
| `triton-fused-graph` | 36.39 | 32.77 | +9.92% | 147 | 12,489 |

All 30 ordinary pairs favored the trial. For the fused writer the savings
were 9.52%, 9.91%, 9.92%, 10.35% and 10.04% in run order. No timed call
required a new build, graph capture or Triton specialization.

| Trial | Partial, 7 rows | Singleton | Simultaneous EOS | Lone survivor |
| --- | ---: | ---: | ---: | ---: |
| `rust-graph` | +5.63% | +6.81% | +2.39% | +6.66% |
| `rust-bias` | +5.29% | +5.05% | +1.37% | +5.32% |
| `rust-bias-graph` | +11.15% | +12.12% | +3.92% | +11.73% |
| `rust-expanded-graph` | +18.04% | +18.14% | +6.52% | +18.09% |
| `triton-expanded-graph` | +7.14% | +7.30% | −1.45% | +7.57% |
| `triton-fused-graph` | +9.74% | +9.92% | −0.39% | +9.88% |

The reference issued 17,341 direct kernels and waited 632 times. Both
Triton paths waited 147 times, a 76.7% reduction, with up to six successive
choices. These counts exclude setup, final history and harness waits.
Each graph trial replayed 500 graphs. The original graphs ran five kernels
per replay and expanded graphs ran seven. Direct counts exclude those kernels.

Fusing legality and masking removed 508 direct launches across the four
ordinary batches. Both device variants still issued 254 grammar mask and
254 transition kernels. Correlated HIP launch calls for grammar work totaled
7.11 ms for the expanded variant and 6.16 ms for the fused one. Corresponding
GPU kernel times were 1.28 ms and 1.30 ms. These durations can overlap.
Only the unprofiled timings determined selection.

## Discovery on the same saved state

Each arm started from a private copy of generation 7. The workload used
2 fast, 12 solver and 14 check workers, a 30-second solver limit, proposal
batches of 64 and training batches of 32. After five minutes of warm-up,
each measurement covered at least 3,900 active seconds, including saves.
Rates sum changes in submissions from all proposal sources.

| Pair | First arm | Reference submissions/s | Fused submissions/s | Paired gain | Outcome |
| --- | --- | ---: | ---: | ---: | --- |
| 1 | Reference | 993.88 | 990.25 | −0.37% | Both reopened |
| 2 | Fused | 980.73 | 1,001.13 | +2.08% | Excluded, reference exited 139 |
| 3 | Reference | 980.74 | 990.76 | +1.02% | Both reopened |

Pair 2 is diagnostic only. Its start and end counters survived, but the
reference exited 64 seconds after the stop request without a verified final
publication and reopen. Exit 139 is consistent with a segmentation fault.
The separately collected tail of
`variants/triton-fused-graph/attempts/pair2-n3ldh0t1/reference/trainer.log`
ends midway through the ten-second watchdog's traceback of the main thread
in Python's JSON decoder. Loop capture alone took 34.14 seconds during the
preceding hourly save. This makes a timed dump during normal shutdown
plausible. The truncated traceback cannot establish the native fault's cause.
Subsequent runs pause the watchdog during saves and shutdown and log
[checkpoint phases](quickstart.md) to help locate delays.

The reviewer correctly withheld the three-pair median and reference spread.
Pair 1 alone rules out adoption because every pair must improve. Both
completed gains also fall below 2%, so even a successful third measurement
could not raise the median above the required threshold.

### Where the time went

In pairs 1 and 3, sampling occupied 27.3% and 27.6% of reference active time.
The fused writer reduced live sampler time per token by 4.38% and 3.24%.
At unchanged work volumes, these savings represent about 1.2% and 0.9% of
total active time. In pair 1 the sampler used 50 seconds less, while worker
polling, selection and draining used 34 seconds more and training used
18 seconds more. The arms performed different amounts of work, so these
phase totals cannot establish causation.

| Pair | Writer | Active s | Submissions | Sampler µs/token | Tokens/s | Optimizer steps | Solver timeouts | Source errors |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Reference | 3,903.79 | 3,879,883 | 48.71 | 5,600.7 | 40,948 | 171 | 35 |
| 1 | Fused | 3,901.66 | 3,863,606 | 46.58 | 5,585.6 | 40,787 | 198 | 34 |
| 2 | Reference | 3,903.21 | 3,827,987 | 51.15 | 5,533.9 | 40,417 | 169 | 32 |
| 2 | Fused | 3,901.27 | 3,905,699 | 46.21 | 5,642.0 | 41,241 | 162 | 36 |
| 3 | Reference | 3,910.72 | 3,835,401 | 49.89 | 5,536.1 | 40,485 | 190 | 34 |
| 3 | Fused | 3,904.77 | 3,868,689 | 48.27 | 5,585.4 | 40,853 | 178 | 34 |

The table counts events inside each measured window. From opening through
the last recorded endpoint across all six arms, there were 1,123 new worker
failures, all solver wall timeouts, and 211 new source errors. Last source
errors included insufficient terms and a catalog source conflict. Both
writers incurred both types of failure, independently disqualifying the run
under the [measurement contract](contracts/validation.md#discovery-windows-and-decision).
No writer fallback was recorded. The closing input check passed.

### Discovery yield

First qualifying IDs are descriptive. Independent live runs can diverge
after worker completions and training updates. These counts do not establish
a change in search quality.

| Pair | Writer | First IDs | Per active hour | Per million submissions | 20–99 | 100–999 | 1,000–10,001 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | Reference | 20 | 18.44 | 5.15 | 0 | 8 | 12 |
| 1 | Fused | 24 | 22.14 | 6.21 | 1 | 4 | 19 |
| 2 | Reference | 19 | 17.52 | 4.96 | 0 | 10 | 9 |
| 2 | Fused | 32 | 29.53 | 8.19 | 0 | 13 | 19 |
| 3 | Reference | 31 | 28.54 | 8.08 | 2 | 8 | 21 |
| 3 | Fused | 39 | 35.96 | 10.08 | 0 | 8 | 31 |

## Correctness and provenance

All six trials passed SC-001 through SC-003. The grammar checks agreed over
6,237 prefixes and 230,769 probabilities and rejected eight forbidden
transitions. The Rust controls retained the independent eager comparison.
All eight fixed draw cases matched the [Phase 9](bakeoff-results.md) receipts,
including attention, ordered programs, RNG states and next draws. Both switch
directions preserved 56 buffered releases at model version 13,000,294 and 64
fresh releases at 13,000,295. Fault injection, restart and CPU reopen passed.

The 19 December 2026 UTC run used an AMD Radeon 8060S (`gfx1151`), PyTorch
`2.15.0+rocm10.2.0`, HIP `7.17.26434` and Triton `3.9.0`.

| Identity | Recorded value |
| --- | --- |
| Learner and controller | [`17b98bc0`](https://github.com/grugnog/oeis-learn/commit/17b98bc0fef5a89aab6f89cfe2f1841bc946d7fd) |
| Catalog revision | `57bbd254e161585873f56950ff19ba6dc4aeb66c` |
| Checkpoint SHA-256 | `e99fa620f5ced42cf96815af9cb22d6263e85925a5b20779be02d0287a56bf9c` |
| Review ZIP SHA-256 | `362a75347396e151434afe32795711a57b2b9bc7b8cdb4490722caf1e91b982f` |

The [offline reviewer](quickstart.md#one-hip-workstation-command) reproduced
`winner=triton-fused-graph`, `measurement_status=failed` and
`decision=keep-reference`. Independent checks matched 21 stage receipts
and dependencies, 60 trace digests against the artifact records, 480 timed
calls, six sets of discovery counters and the closing input seal. Raw traces
and process logs remain on the workstation.

```bash
./scripts/validate-005-hip.sh --review /path/to/review.zip
```
