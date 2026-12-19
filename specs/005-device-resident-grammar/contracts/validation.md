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

Phase 9 adds `--writer-variant` to `oeis-learn run`. The default is `eager`.
Other variants require `--writer-backend device`. Only supported HIP
requests can enter an optimized path. A missing optional implementation
cannot silently substitute the eager grammar. The writer records observations
in progress. Restart always takes its selection from the new invocation.

The workstation entry point is `bash scripts/validate-005-hip.sh`.
It accepts `--source`, `--catalog` and `--output` overrides and pins the selected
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

Select the timing candidate using separate diagnostics, then pin its backend and
variant. For SC-004 use five warmed paired repetitions of the frozen ordinary
batches, alternating order and resetting RNG and batch state. Per arm divide synchronized
elapsed sampler wall time by actual decoded tokens, including EOS and excluding
BOS. Include sampler setup, final transfer and Rust validation/rendering. Time
complete calls with fences at the timing boundaries and no diagnostic replay
callbacks. Report the signed paired savings
`100 × (t_reference − t_device) / t_reference`, where `t` is time/token.
Require positive median paired savings and fewer round trips per step on the
ordinary batches, with at least two successive choices without a round trip.
Report partial batches, singleton and lone-survivor batches separately. Include
first-use compilation and recompiles in diagnostics. A heavy profiler pass provides
diagnostic costs only. [SC-004](../spec.md#measurable-outcomes)

## Phase 9 comparison

`--bakeoff` selects format 3. Freeze the order `eager`, `reuse`, `compiled`,
`triton`, `compiled-graph`, `triton-graph` at capture. Each trial runs the
same SC-001–004 protocol, including its own two reference replays and five
alternating fixed pairs. Use the same reference program, draw, RNG and
attention receipts across eligible trials. Bind all attempts to the trial
name and common pin. Run each stage in its own process and image instance.
Keep the single-candidate format 2 review path for the original measurement.

* **Correctness.** Compare the entire legal mask and exact probabilities before
  sampling. Verify the completion packet from the committed transition against
  Rust, including sticky faults. Preserve the batch shape and order for every
  `torch.multinomial` call. Check both writer switches on disposable saves.
  Graph trials also keep one writer alive for two decodes spanning an optimizer
  update and compare it to the uninterrupted reference.
* **Execution.** Require matching trial and runtime identifiers, observed
  index uploads for the reuse paths, successful TorchInductor builds for both
  compiled operations or Triton version and kernel identities for both native
  kernels. Graph trials must show captures and replays. Record warm-up wall time,
  compiler builds, capture costs and specializations separately. Disqualify new
  builds, specializations or captures during warmed timing. The graph covers
  only normalization, feed-forward work and its residual. Keep all attention
  slices, logits, softmax and sampling outside capture.
* **Tracing.** Attribute kernel activity by correlation to the launching phase,
  including the mask, transition, completion read and compaction. Count waits
  inside both grammar operations. Report graph-launch API calls separately.
  A graph can execute several kernels without ordinary launch records. The
  direct kernel total alone cannot establish a speedup.
* **Selection.** A measured failure or unavailable optional dependency
  disqualifies that trial. An interrupted or incomplete trial prevents
  selection until resolved. Among eligible trials use the largest positive
  median paired percentage saving. Break exact ties in manifest order.
  Recompute from the per-case calls, traces, attempts and criteria on review.
  A fixed win authorizes only a disposable discovery comparison. Check the
  selected variant through progress and reopen. Require graph replays within
  the timed window if selected. Never try another candidate after discovery
  starts. A missed final gate keeps the reference.

The compact archive stores the comparison under `stages.variants` with
variant-tagged attempts. The result lists all trial statuses. `winner` is
null until one qualifies. `reported_variant` identifies the source of the
top-level criteria, using the closest timed result when none qualifies or
the first trial when timing is absent. Check `decision` separately.

## Phase 10 decoder comparison

`--decoder-bakeoff` selects format 4 and the six ordered trials in the
[run guide](../quickstart.md#one-hip-workstation-command). The original format 2
and Phase 9 format 3 protocols remain available. A resume must match the
comparison, order, revision, controller, inputs and settings. Use the Phase 9
process isolation, receipts, trial tie break and single-winner policy.

* **Controls.** `reference` always runs the unmodified Rust sampling algorithm.
  The `device` column denotes the HIP trial arm. For a `rust-*` trial, the actual
  grammar is Rust. Check its 37-byte mask upload and 8-byte token read per live
  row and choice. It must have zero device grammar scratch, no final-history
  readback and no multi-choice group. SC-001 still compares Rust directly to
  the eager tensor oracle. SC-002 and SC-003 exercise the selected decoder.
  Collect all five timing pairs even though per-choice readback precludes
  SC-004. Report a valid diagnostic as `control` with SC-004 failed. Report
  its timing independently of eligibility. A compromised trial cannot become
  the fastest control.
* **Capture and bias.** Prepare additive zero or negative-infinity bias after
  prefill, then gather the surviving rows. Verify its dtype and exact values
  before comparing the original attention visibility. Count two graph replays
  per incremental position when enabled. Expanded graphs consume the same
  residual input and include the following normalization and QKV or vocabulary
  projection. Keep attention, cache writes, probability normalization and
  random draws outside the graph. Verify graph use across an optimizer update.
* **Device trials.** Require one mask and one transition launch per step.
  Match Triton kernel identities through warm-up and timed calls. The fused
  kernel writes both the complete Boolean mask and the FP32 masked logits.
  Check its actual normalized probabilities at every differential prefix and
  in the frozen draws. Verify counts of bias builds, expanded replays and
  fused draws against the warm-up and measured workloads. Require the winning
  decoder operations to advance during each measured discovery window.
* **Reporting.** Rank eligible device variants by the same signed savings
  as Phase 9. Only a device implementation can advance. Report the highest
  median paired saving among valid controls as `fastest_control`, even when
  all savings are negative. Keep raw traces local. Report correlated grammar
  launch and kernel microseconds separately, since they can overlap. The
  histogram `graph_kernel_counts` maps observed kernels per replay to replay
  counts. Zero denotes an unresolved replay. Tracing has no role in computing
  elapsed time per token.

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
