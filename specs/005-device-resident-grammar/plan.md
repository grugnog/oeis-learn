# Implementation plan — Device-resident grammar for program generation

**Branch** `005-device-resident-grammar` · **Date** 2026-12-15 · **Input** [Spec 005](spec.md)

**Planning revisions** PR #84 at `edaaf5a3`, stacked on `004-harden-discovery` (PR #83) at `3c026ae4`.

## Summary

Move live grammar state, next-token masks and selected-token history onto the GPU.
First prove the tensor grammar against Rust on CPU. Then use the grammar's minimum
completion cost to enqueue several ordinary decoder steps between host waits. Keep
the exact live-row order, decoder/cache layout, softmax and multinomial calls. Read
only completion and scheduling information at group boundaries. Read final histories
in original order and validate and render the batch in Rust. The existing reusable-mask
writer is the reference, production CPU backend and rollback path. [Research](research.md)

## Technical context

| Area | Choice |
| --- | --- |
| Language and dependencies | Python 3.12+, PyTorch 2.15+, Rust/PyO3 through maturin and the existing native package. Profile on the pinned Strix Halo ROCm/PyTorch image. Prefer portable integer and Boolean tensor operations. |
| Platform and project | The existing Linux discovery CLI and model writer. HIP is the performance target. CPU exercises the same tensor grammar, replay and validation logic with the reference writer available throughout. |
| State and scale | 37 native vocabulary IDs, budgets 4–128 and a first candidate for 1–64 rows. Default model batches of up to 64 span the existing eight-entry pages. Tensor grammar and K/V caches are transient. Model weights, state dicts, durable checkpoints and archive data use their existing interfaces. |
| Correctness and tests | Rust and pytest differential cases, frozen real-draw replay on each device, buffered-page and weight-update continuation, fault injection and CPU rehearsal of the validation command. |
| Performance | Fewer host round trips per decoder step, at least two successive choices without a host round trip and a favorable median time/token over five warmed pairs. Whole discovery throughput must improve in all of at least three pairs and the median gain must exceed both 2% and the observed reference spread. |
| Feature boundary | Model-generated proposals within the existing batch and page schedule. Compatibility requires the existing model architecture, training, independent random proposals, edits, fitting, qualification and simplification. Cross-page batching and TPU integration belong to separate specs. Portable tensor operations can inform future TPU Research Cloud work. |

[Build and dependencies](../../pyproject.toml) · [Pinned HIP image](../../Dockerfile#L44) · [Data model](data-model.md) · [Adoption criteria](spec.md#measurable-outcomes)

## Constitution check

The pre-design gate passes under the constitution's draft principles. The design
review keeps the checks below as implementation evidence requirements.
[Constitution](../../.specify/memory/constitution.md)

| Principle | Design check and evidence |
| --- | --- |
| I. Learn structure from the catalog | Keep Rust as the authority over typed legal instructions, loops, state and slot identity. Compare every token and probability at each step. Reuse canonical targets and separate fitted assignments. |
| II. Check exact answers at original positions | Pass validated templates for the original ordered prompts into the same fitting and independent qualification path. Assert catalog and existing evidence seals in restart and workstation trials. |
| III. Weight training by evidence | Preserve admission, evidence and training draws. Exact replay exercises the same worker outputs and an intervening optimizer update, comparing the first new batch after the buffered releases. |
| IV. Spend workstation time on discovery | Batch waits, retain Rust for CPU grammar and rendering, bind each batch/cache to one joint model version and compare full HIP discovery rates with the existing sampler. |
| V. Resume from a complete save | Keep both backend choices compatible with existing saves, batch publication atomic and the last complete generation recoverable. Test both switch directions and faults, then require every timed arm to save, exit and reopen successfully. |

The design needs no constitution exception. Adoption depends on implementation
evidence under [SC-001–005](spec.md#measurable-outcomes).

## Project structure

| Path | Planned responsibility |
| --- | --- |
| [`crates/oeis-core/src/grammar.rs`](../../crates/oeis-core/src/grammar.rs) and [`binding.rs`](../../crates/oeis-core/src/binding.rs) | Authoritative Rust prefix and CPU mask/transition API. Reuse them for differential tests and expose a narrow batched token-to-template bridge. |
| [`src/oeis_learn/writer.py`](../../src/oeis_learn/writer.py) and a focused `device_grammar.py` in the same package | Keep the reference sampler, prefill and incremental decode. Add the tensor grammar and bounded multi-step driver beside the existing path. |
| [`src/oeis_learn/run.py`](../../src/oeis_learn/run.py) and [`cli.py`](../../src/oeis_learn/cli.py) | Thread through the opt-in sampler selection and report the actual backend/failure. Preserve the coordinator's existing checkpoint and FIFO layout. |
| [`tests/`](../../tests) and [`crates/oeis-core/tests/`](../../crates/oeis-core/tests) | Reuse native, sampler, page release and recovery fixtures. Add grammar differential and focused replay/fault coverage. |
| [`assessment/`](../../assessment) and [`scripts/`](../../scripts) | Adapt the historical sampler replay, use the current profiler and active-clock accounting, and implement the single resumable `validate-005-hip.sh` entry point. |
| `specs/005-device-resident-grammar/` | [Research](research.md), [data model](data-model.md), [operator/measurement contract](contracts/validation.md) and [validation quickstart](quickstart.md). |

## Implementation sequence

| Phase | Deliverable and independent exit check | Effort |
| --- | --- | --- |
| 1. Rust differential and tensor grammar | Establish the CPU reference oracle and a first-difference report. Implement the integer state and compare every mask/probability, legal transition, minimum-cost update and completed text on fixed and seeded cases at all 125 budgets. A deliberately suppressed legal option must be localized even if the drawn token would agree. Complete SC-001 on CPU before wiring the new backend into sampling. | 2–3 engineer-days |
| 2. Exact multi-step sampler | In the test harness reuse the eager decoder and live-row sampling path. Enqueue up to the live minimum completion bound, compact at real EOS boundaries, and publish only after validated final history conversion. Prove exact raw draws, order, counters and RNG on CPU first. Exercise full, partial, singleton, mixed-length and late-middle-row cases. Use per-step completion only as a diagnostic control. | 2–3 engineer-days |
| 3. Opt-in integration and recovery | Use the existing coordinator and checkpoint layout with a runtime selector. Fix worker completions and optimizer updates for reference/reference controls and both writer switches after one page release. Verify buffered origin versions, the first fresh batch, pre-existing archive evidence and the next draw. Inject recoverable and unsafe failures and exercise unsupported inputs. Rehearse the CPU fallback through the real entry point. | 1–2 engineer-days |
| 4. Resumable evidence command | Adapt the historical fixed replay and Spec 004 stage receipts, source pin/lock, private copies, timing and compact archive. Rehearse all logic that can run on CPU including interruption/resume, invalid input identity and offline recomputation of the verdict. Freeze the real workstation inputs and acceptance matrix before timing. | 2–3 engineer-days |
| 5. HIP trials and decision | In one command, check HIP correctness and recovery. Use a short diagnostic pass to price fixed grammar storage, grammar-only compilation and any measured compaction hotspot. Pin one exact candidate before the five warmed timing pairs on the predeclared ordinary cases. Advance to matched whole-discovery windows only when the fixed gate passes. Publish the result and rationale, including negative or incomplete outcomes. | 1 engineer-day plus workstation time |

Estimated **8–12 engineer-days** for a complete evaluation. Reserve **8–12
workstation hours** if the fixed gate passes and all six full windows run. The
default schedule allocates seven hours to warm-up and measurement alone, with
startup, copies, saves and reopens extra. A failed fixed gate shortens the session.
The durable review comes from the [validation command](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/005-device-resident-grammar/quickstart.md#one-hip-workstation-command).

## Risks and stop conditions

- A fixed-size padded sampler, skipping a forced draw, or sampling past EOS changes
  the draw contract. Model-only padding, changed attention extent and broad
  compilation may change scores or GPU RNG order. Use bounded groups to preserve the
  reference schedule and reject variants with any probability, token, state or
  continuation difference. [Replay analysis](research.md#decode-in-bounded-groups-between-host-waits)
- The bounded group can shrink to one choice late in a batch. Extra grammar kernels,
  cache copies, compiler churn or final Rust replay can exceed the saved wait time.
  Measure by live width and use the existing cache as the performance control.
  Advance only if the complete sampler and full discovery criteria pass.
  [HIP timing contract](contracts/validation.md#fixed-correctness-and-timing)
- A failure can occur after the coordinator has read pages and drawn budgets.
  Retry only with that sampler call's unchanged inputs and restored Torch state,
  or exit without publishing the advanced cursor and reopen the last complete save.
  Verify this through the normal run entry point. [Replay boundaries](research.md#replay-at-existing-commit-boundaries)
- The reference and candidate will have asynchronous live worker completions in
  timed windows. Exact replay fixes those inputs. For adoption, use the actual
  submissions, active seconds, failures and verified final publications from
  every arm. Discovery yield is descriptive. Record bounded solver timeouts, which
  the current worker-failure counter includes, under the strict failure gate.
  [Discovery decision](contracts/validation.md#discovery-windows-and-decision)

Before the workstation run, pin the available stopped publication/catalog and book
an idle window. The implementation can start with the CPU fixtures without a
maintainer decision. Any proposed relaxation of replay or the failure criteria
requires a spec decision. A passing report can recommend the candidate for a
separate maintainer decision about live use.

## Phase 9 follow-up

The [first HIP comparison](workstation-results.md) established a negative result
for eager tensors. In the matching 66-step trace, mask calculation accounted for
1,254 and state updates for 1,773 of the 3,223 extra launches. First test direct
guards and tensor-only compilation against Rust. Then test a pair of optional
Triton kernels, including completion status in the transition. Isolate index
buffer reuse and measure decoder graph capture with both optimized grammars.
Keep all draws, softmax, live widths, attention slices, updates and releases on
the established path. Use separate per-variant receipts on one pin. Only one
eligible device implementation can enter the discovery comparison.

## Phase 10 follow-up

The [Phase 9 comparison](bakeoff-results.md) missed SC-004 despite a 76.7%
reduction in waits. The first ordinary Triton-graph trace contained 132
grammar launches. Their HIP launch calls took 2.59 ms of CPU time and the
kernels occupied 0.60 ms of GPU time. The same trace showed 130 feed-forward
graph replays with five kernels each. These profiled durations identify
experiments. Use the unprofiled timings for selection.

[Phase 10](tasks.md#phase-10--compare-decoder-dispatch-and-grammar-costs)
isolates decoder work with four Rust controls, then compares two device
grammars on the expanded decoder. Cache only the additive visibility bias.
Keep backend alignment, K/V slices, live shapes, softmax and multinomial
calls unchanged. Limit expanded capture to the next deterministic projection
to avoid specializing by model position. The final trial combines legal
choice construction with masking logits in one launch. Retain the original
production reference and [all adoption gates](spec.md#measurable-outcomes).

## Phase 11 — Consolidate the retained writers

Keep the ordinary Rust reference as the default. Share one expanded decoder
between the fastest fixed-sampling control (`rust-expanded-graph`) and the
fastest device grammar (`triton-fused-graph`). Keep one portable tensor
implementation (`compiled`) with optional compilation of just the mask and
transition. Preserve the original model, exact-width draws, rollback,
checkpoint and archive formats. The tensor implementation is a starting
point for future portability work. No TPU or non-AMD support is assumed.

Replace the experiment matrix with one [pinned comparison](contracts/validation.md#retained-implementations).
Retire redundant variants, compiler probes, graph node histograms and kernel
specialization tracking. Keep replay, transfer and wait checks, sealed
inputs, interruption recovery and offline review. Verify on CPU, including
the Triton interpreter and offline AMD compilation. Defer new workstation
benchmarks and traces. The [Phase 10 decision](decoder-results.md) stands.
