# Sampler validation contract — Spec 005

[Specification](../spec.md) · [Data model](../data-model.md) · [Run guide](../quickstart.md)

## Operator interface

The runtime selection is `oeis-learn run --writer-backend {reference,device}`.
`reference` is the default and is the production CPU writer. On supported HIP
inputs `device` requests the experimental writer. Report the requested and used
backend, including a reference run when `device` is requested on CPU. An unsupported batch is diagnosed before draws. A recoverable candidate
failure may use the reference after restoring the same sampler inputs and RNG
state. An unsafe retry exits at the last complete publication with a failure reason.
Select `reference` on restart to roll back using the existing state directory.
Every fallback is visible in the validation results.

For `--writer-backend device`, select `--writer-variant` from
`compiled` (the device default), `rust-expanded-graph` and
`triton-fused-graph`. Explicit variants require the device backend.
Record actual execution and any fallback in progress. Keep selection
transient so a restart always takes the new command's settings.

The workstation entry point is `bash scripts/validate-005-hip.sh`.
It selects one implementation with `--variant` using the same names and
device default as the learner. It accepts `--source`, `--catalog` and `--output` overrides and pins the selected
completed save, catalog and implementation on the first invocation. Rerun the
same command and output directory to resume. The validator requires an idle HIP
device and stopped or immutable source. It does not stop an active trainer.
Follow the shared source lock, immutable read-only mounts, output lock,
private copies, atomic stage receipts and progress heartbeat used by Spec 004.
Run one arm at a time and check that the source and catalog digests agree after
validation, including interruption. Measure and bound scratch space and wall time
and report any deferment as incomplete. [Spec 004 performance checks](../../004-harden-discovery/quickstart.md#performance-checks)

## Fixed correctness and timing

Freeze the matrix before measuring. Use the same real weights, prompts, order,
budgets, padding, initial RNG and sampler settings in each arm. Run both reference
repeats and the candidate separately within each device. Require exact agreement
in all 37 masks and same-score probabilities, raw draws by original row, finished
programs, logical tokens and steps, final random states, the next draw and the
restart continuation in both directions. Include a verified changed-model buffered
resume, CPU reference resume, deliberate missing choice, unsupported input and
recoverable/unsafe failure cases. [SC-001 through SC-003](../spec.md#measurable-outcomes)

A logical decoding round trip is a wait for a host decision or host-visible
data governing legality, the chosen token, active rows, or whether decoding can
continue. Count completion checks, including the terminal check, and dependencies
inside framework operations. A boundary with several API calls is one logical
decision when they serve the same wait. Record the physical synchronizations and
copy counts/bytes by direction separately. Distinguish setup, final history
transfer and harness fences from decoding waits. Validate the counts with a short
separate ROCm trace. Use explicit HIP API copy kinds and byte counts for transfers
recorded only by the runtime. Use GPU copy activity when both records share a
correlation ID. Report longest and distribution of consecutive choices between
waits, logical round trips per decoder step, kernel launches and time by live-row
count, compaction work and peak device scratch.

Pin the selected writer before starting any checks. For SC-004 use five warmed paired repetitions of the frozen ordinary
batches, alternating order and resetting RNG and batch state. Per arm divide synchronized
elapsed sampler wall time by actual decoded tokens, including EOS and excluding
BOS. Include sampler setup, final transfer and Rust validation/rendering. Time
complete calls with fences at the timing boundaries and no diagnostic replay
callbacks. Report the signed paired savings
`100 × (t_reference − t_device) / t_reference`, where `t` is time/token.
Require positive median paired savings and fewer round trips per step on the
ordinary batches, with at least two successive choices without a round trip.
Report partial batches, singleton and lone-survivor batches separately. Warm each case before timing. Reject graph captures or a
TorchInductor recompilation during warmed calls. Keep profiling separate. [SC-004](../spec.md#measurable-outcomes)

## Retained implementations

Format 5 pins one writer per output. Match the requested implementation,
observed grammar, compaction uploads and decoder counters across the
checks, trace and fixed stages. Require the same variant on resume and on
each discovery arm's live reports and reopen. The reference always uses
the original Rust masks and uncaptured decoder.

- **Rust graph control.** Check one 37-byte mask upload and eight-byte
  token read per live row per choice. Require zero device grammar storage
  and no final history transfer. Keep the independent tensor comparison to
  Rust for SC-001 and test the selected decoder for SC-002 and SC-003.
  Record all five timing pairs when valid. Report `control=true` with SC-004
  failed because each choice needs the host. Never advance it to SC-005.
- **Tensor grammar.** Compile only the optimized mask and transition. Keep
  the same operations available for uncompiled CPU differential tests.
  Verify the original sampling shape, exact probabilities, completion
  packets and sticky faults. Keep the decoder uncaptured.
- **Fused grammar.** Check the Boolean mask and the actual normalized
  probabilities from the FP32 masked scores. Require one mask launch and
  one transition launch per step and one fused choice per step.
- **Expanded decoder.** Both graph writers cache the additive attention
  bias after prefill. Verify its visibility, shape and dtype. Require two
  graph launches per incremental position and verify replay across an
  optimizer update. Capture the residual through the next normalization
  and projection. Keep attention, K/V writes, softmax and draws outside
  capture. Count graph launches separately from direct kernels.

Use the [historical reviewer](../quickstart.md#review-historical-archives)
for the original eager, Phase 9 and Phase 10 results. Each protocol retains
its original evidence and verdict. A format 5 run uses a fresh output.

## Discovery windows and decision

Predeclare same-save settings and cache policy, time endpoints and order. The
initial schedule is three pairs in reference/device, device/reference and
reference/device order. Both arms of every pair start from new copies of the same
pin with the same worker pools, solver deadlines and workload settings. A timed
pair interrupted before clean completion starts again on two fresh copies. Retain
the earlier attempt. A measured failure remains a failure.

For each arm use two monotonic progress endpoints in the same session and settings
period. Use the active-clock delta from `discovery_clock.active_seconds`, including
in-session GC, backlog waits and saves. Report open and final drain/save/reopen
costs separately when outside the window. Require a clean exit, verified
checkpoint digest and successful reopen. Do not count restore/warm-up, downtime
or offline validation as measured active time. Sum increments in `submitted` over
**all** `proposal_sources`, then divide by the active seconds. Reuse
`discovery_windows.window` to check continuity, reset detection and first-ID
attribution. Report new sequence IDs first qualifying in the window per active
hour and per million submissions, by band when available, along with optimizer
updates, worker failures by cause, timeouts, decoded tokens/s and sampler wall
ns per decoded token from the exclusive sampler phase totals. Separate
ordinary rejected program evaluations from worker failures. Bounded solver
timeouts counted as worker failures are included in the failure gate.
[Active-window accounting](../../../src/oeis_learn/discovery_windows.py) · [Spec 004 timing](../../004-harden-discovery/contracts/measurements.md#timing-and-acceptance)

For reference rates `R_i` and candidate rates `C_i`, the paired gain is
`g_i = 100 × (C_i − R_i) / R_i`. Require a positive gain in **every** pair. The median of `g_i` must be **strictly greater than both 2% and**
`100 × (max(R_i) − min(R_i)) / median(R_i)`. Missing or zero denominators make
relative evidence unavailable. With complete passing SC-001–005 the report can
recommend the device writer. An inconclusive or negative comparison, unexpected
fallback, new failure, or failed save/exit keeps the reference. A recommendation
is evidence for a maintainer decision about any live change. [SC-005](../spec.md#measurable-outcomes)

## Receipts

| Receipt | Required contents |
| --- | --- |
| `manifest.json` | Implementation and controller revisions, both writer modes/image digests, Torch/ROCm versions, GPU and driver, guest/vocabulary and model identity, generation and checkpoint digest, catalog digest/revision, case order, seeds, worker/solver and batch settings, warm-up, stops and timing schedule. |
| Fixed cases and parity | Case identities and start states, equality and coverage counts, ordered output and RNG digests, next-draw and restart checks, and a reproducible first-difference case on failure. Include the expected diagnostic from suppressing one legal option. |
| Timing and discovery endpoints | Individual fixed replays and paired rows, trace counts, raw start/end counter subsets and elapsed times, failures and fallbacks, and clean exit and reopen/seal records. Retain every attempt and the reason for a missing or ineligible measurement. |
| `result.json` and `review.zip` | Per-criterion status, inputs, counts/times, computed savings, per-pair gains, reference spread, verdict and reason. Include the manifest and sufficient raw evidence to recompute the result offline. Follow Spec 004's 30 MiB review budget. Keep large traces and checkpoints locally and reference their digests. |

Commit a stage receipt atomically after checks and output digests are complete.
On resume verify all dependency identities, schema, outputs and hashes before
reuse. Invalidate dependent results on a changed identity and keep the previous
attempt. Missing evidence is reported as incomplete. A complete negative
measurement produces a review and a keep-reference verdict. CPU rehearsal must
show that repeating an interrupted command reuses the verified stages and
leaves the sealed inputs intact.
