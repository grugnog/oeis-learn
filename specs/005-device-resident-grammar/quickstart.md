# Validate Spec 005

[Plan](plan.md) · [Specification](spec.md) · [Evidence contract](contracts/validation.md)

Keep `reference` as the default. In the [Phase 10 comparison](decoder-results.md),
`triton-fused-graph` reduced fixed sampling time per token by 9.92% but
failed SC-005. The two completed discovery pairs changed throughput by
−0.37% and +1.02%. A reference shutdown failure excluded the other pair.
The [original eager trial](workstation-results.md) and
[Phase 9 comparison](bakeoff-results.md) stopped at SC-004.
No rerun is needed to decide this comparison.

## CPU setup and reference checks

Use a Linux checkout with Python 3.12, the native extension and CPU Torch from the
[CPU setup procedure](../004-harden-discovery/quickstart.md#1-set-up-the-checkout).
Run the reference checks from the repository root.

```bash
cargo test --locked -p oeis-core grammar::mask_tests
cargo test --locked -p oeis-core --test language
python -m pytest -q -m 'not hip' tests/test_model.py tests/test_search.py tests/test_recovery.py
```

The native grammar, live-mask and page continuation checks should pass. A working
reference save with buffered work is the starting point for the switch tests.

## CPU validation

Run the focused modules from the checkout. Use the production CPU reference
path and exercise the tensor backend directly in the CPU replay fixtures.

```bash
python -m pytest -q -m 'not hip' \
  tests/test_device_grammar.py tests/test_writer_replay.py tests/test_writer_variants.py \
  tests/test_decoder_variants.py tests/test_validate_005.py
python -m pytest -q tests/test_trace_hip.py -k 'sampler_trace or first_decoder_work'
```

1. **All choices.** For every initial budget from 4 to 128, replay fixed and seeded
   Rust-legal prefixes against both implementations. Compare all 37 mask entries
   and exact probabilities with identical logits before advancing. Cover every
   token family and tight budgets, including exactly four choices and EOS at 128.
   Cover typed and interleaved declarations, conversions, nested select/if/loop,
   active counter reads, filtered writes and nested-loop ordinals before and after
   exit, and high local and slot ordinals. Test rejected PAD/BOS and out-of-range
   tokens, advancing past the last reference and superficially legal tokens that
   exceed the remaining budget. Expect exact masks, transitions, lengths and
   rendered text. Use fresh single-row Rust prefixes for the rejection probes because
   the native batch can advance earlier rows before it reaches a rejected token.
   Suppress one unchosen legal token and reproduce the first difference from its
   receipt.
2. **Actual draws and restart.** Reuse the historical pinned ordinary, partial and
   late-middle-row fixtures and add a singleton, simultaneous EOS and mixed
   budgets. Replay twice with the reference, then with the candidate on the same
   device. Compare raw tokens by row, canonical programs, counts, final RNG states
   and the next draw. On a disposable checkpoint release one page, perform a real
   fixed-input optimizer update with controlled completions, save with pending
   pages, and compare uninterrupted continuation with restart on fresh copies. Run
   once with reference-produced pages and once with candidate-produced pages,
   switching to the other backend in each case. Check each pending entry/program/version once in order, then
   the first newly decoded batch at the updated version. Compare learner and
   search state, worker outcomes and pre-existing discovery evidence. Reopen a
   prior save using the original CPU writer.
3. **Recovery and launcher rehearsal.** Inject a fault after draws and before output,
   plus an unsupported shape and an unsafe device failure simulated on CPU.
   Require exact reference continuation from the frozen inputs or a verified stop
   and restart from the last complete generation. Check that no partial batch or
   duplicate work is published. Interrupt the validator, repeat with the same
   output, verify receipt reuse and rerun a partial pair on new disposable copies.
   Test detection of altered inputs and reproduce the verdict from the handoff.

For optional kernel checks, use a separate environment with NumPy and the
Triton AMD compiler installed. Run the JIT and the interpreter in separate
processes. The regular CPU writer has no Triton dependency.

```bash
python -m pytest -q tests/test_writer_variants.py -k amd_kernels
TRITON_INTERPRET=1 python -m pytest -q tests/test_writer_variants.py tests/test_decoder_variants.py -k triton
```

The Phase 9 CPU rehearsal checked both optimized grammars against Rust over
6,237 prefixes, 230,769 probability entries and eight forbidden transitions.
Separate tests compare state, stack, history, safe tokens and sticky faults
through every active width from 1 to 64.

Phase 10 repeated this panel with the fused kernel. Its masked scores
produced the same 230,769 probabilities as the Rust masks with identical
logits. Triton 3.9.0 compiled `legal`, `legal_scores` and `advance` offline
for `gfx1151`. All six trials preserved draws, program order and RNG state
in CPU replay, including both checkpoint switches. The CPU tests emulate
graph replay by overwriting the same output buffers. Use the HIP comparison
below to verify stream ordering, capture,
exact replay and timing on the workstation.

Run the full CPU suite and its isolated wheel smoke check from the
[CPU workflow](../../.github/workflows/cpu.yml) before starting the workstation
command. [Detailed acceptance and receipts](contracts/validation.md)

## One HIP workstation command

Use a Linux Strix Halo workstation with an idle AMD GPU, access to `/dev/kfd`
and the selected render node, and readable `gpu_busy_percent` for that node.
Install Podman with crun, Git and Python 3. The wrapper builds a revision-specific
image with PyTorch for ROCm from a private worktree. It uses `OEIS_RUN`,
`OEIS_CATALOG` and `OEIS_005_OUTPUT` when set. Overrides are `--source`,
`--catalog` and `--output`. Set `OEIS_RENDER_NODE` or pass `--render` to select
the device.

Supply a stopped, complete format 6 publication. The launcher reads history
and `tested-v2.sqlite` from `$OEIS_RUN/history`. Use `OEIS_HISTORY_DIR` to
choose another stopped history or `OEIS_TESTED_SEED` to select a checkpointed
format v2 cache file. The launcher pins history databases and their WAL files
and gives each arm a writable copy with its own `history/`. It reuses a stopped standalone visible index
when present. Close any history or cache writers and leave the input paths
and bytes in place for resume. Keep the output outside the state, catalog,
history and cache inputs. Allow space for the pins, local traces, one active
arm and its ending copy for the recovery check. The default extra disk limit
is 256 GiB.

Run from the checked-out PR head. Repeat the same command on the same
revision to resume. Use the stopped save and settings from Phase 9 if available.

```bash
./scripts/validate-005-hip.sh --decoder-bakeoff --output "$HOME/oeis-005-decoder-$(git rev-parse --short HEAD)"
```

Phase 10 runs these trials in order. Each gets independent reference repeats,
same-device parity, both checkpoint switches, fault checks, ROCm traces and
five warmed pairs on the frozen inputs. A failed check ends that trial.

| Trial | Grammar | Decoder changes |
| --- | --- | --- |
| `rust-graph` | Rust | Capture the existing feed-forward residual |
| `rust-bias` | Rust | Cache the additive cross-attention bias |
| `rust-bias-graph` | Rust | Combine both changes with pinned compaction indices |
| `rust-expanded-graph` | Rust | Extend the combined graph through the next normalization and projection |
| `triton-expanded-graph` | Device | Same expanded decoder, original two Triton kernels |
| `triton-fused-graph` | Device | Same expanded decoder, fuse legality and logits masking and reuse scratch |

The reference side always uses the original reusable Rust masks and uncaptured
decoder. The four `rust-*` trials still require a token readback after every
draw. Their timing results are diagnostic. An eligible Triton trial must
independently meet every Spec 005 gate. See the [measurement contract](contracts/validation.md#phase-10-decoder-comparison).

**Earlier protocols**

To repeat Phase 9, use `--bakeoff` in place of `--decoder-bakeoff` with
a separate output directory. It selects these six device implementations.

| Trial | Device grammar | Other changes |
| --- | --- | --- |
| `eager` | Original tensor operations | Original compaction |
| `reuse` | Original tensor operations | Reuse pinned CPU and device indices for asynchronous compaction uploads |
| `compiled` | TorchInductor mask and transition | Reuse indices and emit completion with the transition |
| `triton` | One mask kernel and one transition kernel | Reuse indices and emit completion with the transition |
| `compiled-graph` | Same as `compiled` | Also capture the feed-forward residual at each exact live width |
| `triton-graph` | Same as `triton` | Also capture the feed-forward residual at each exact live width |

In either comparison, only the qualifying device trial with the highest median
paired savings enters discovery. Ties follow table order. If all trials miss the gate,
the command stops after the short comparisons. Otherwise allow at least seven
additional hours for six arms with the default windows, plus setup, saves and
recovery. The existing 36-hour wall budget applies to the entire invocation.
No separate `profile-hip` run is required.

On first invocation freeze the checkpoint and catalog digests, learner and
controller revisions, effective worker counts and deadlines, model/policy settings,
fixture seeds and measurement schedule. Use the explicit settings in the
verified save, including fixed worker counts for both arms. If a save lacks
them, produce a complete save with the intended settings before starting
validation. The default is five minutes of warm
search per arm and a 65-active-minute window closing at the next qualifying progress
report. This gives the ordinary hourly publication an opportunity to fall inside
both arms. Use three alternating pairs once the fixed gates pass. Record the
actual windows and each pause/publication. [Workstation settings](../004-harden-discovery/quickstart.md#automatic-worker-counts) · [Spec 004 performance checks](../004-harden-discovery/quickstart.md#performance-checks)

Omitting both comparison flags selects the original single-candidate workflow with its
separate compiler diagnostic and eager timings. Keep these outputs separate.
Discovery arms use fresh private copies and
measure from the learner's JSON progress. Each must save, exit cleanly and
reopen the ending publication through normal recovery on a separate copy.
Stop at a failed gate with its evidence. If the session
is interrupted, repeat the same command and output to verify and resume completed
stages. Preserve past attempts.

For a slow save, check the arm's `trainer.log`. Discovery enables
`OEIS_PHASE_TIMING=1`, so the learner writes lines such as
`checkpoint generation=8 phase=capture_loops elapsed=0.002s` to stderr.
Each line gives the elapsed time since the save began. Look for the last
phase entered and a final `complete` or `failed` line. The ten-second
stall watchdog pauses during hourly saves and stays off through shutdown.
Fatal-signal tracebacks remain enabled. These messages leave the JSON
progress stream unchanged.

The launcher's final line gives the current attempt's path after `evidence in`.
Use that `review.zip` and its neighboring `result.json`. A rejected resume can
write under `resume-incomplete-*/` and retain an earlier review at the output root.
Verify zero unexplained replay
differences, fewer logical round trips per step with a multi-step interval, and
lower median fixed time/token. Recompute the all-source submissions per active
second from the discovery endpoints. Every pair must gain and the median must
clear both thresholds in the [evidence contract](contracts/validation.md#discovery-windows-and-decision).
A missing measurement, unexpected fallback, new failure, or unclean save/exit
keeps the reference. An `incomplete` result names missing evidence, a busy
device, or unresolved container cleanup. Resolve that cause and repeat the same
command with the same output directory. A `failed` result records a failed
correctness check, measured disqualification or missed acceptance threshold.
The review retains those observations across interrupted and replacement attempts.

The launcher exits **0** when it writes a completed review, including a measured
failure. It exits **1** for unavailable or incomplete measurements, **130** for
an interruption, and **2** for invalid command-line arguments. Read
`measurement_status` and `decision` in the current review to distinguish a
completed recommendation from a completed keep-reference result.
Reviewing a valid archive on CPU exits **0** and prints the recomputed result.

```bash
bash scripts/validate-005-hip.sh --review /path/to/review.zip
```

For a comparison, read `variants` in the recomputed result for each gate,
median savings, ordinary waits and launches. `winner` identifies the trial
selected for discovery, or is null. When nobody qualifies,
`reported_variant` identifies the trial supplying the top-level criteria.
Phase 10 also reports `fastest_control`, the valid Rust control with the
largest median paired saving. Check the sign even for that control. Each
timed row includes separate partial, singleton, simultaneous and tail savings
and the ordinary trace dispatch summaries. The final decision depends on
all five criteria and the closing input checks.
Return just `review.zip`. Keep `variants/<name>/attempts/` locally for
individual process logs and raw traces.

### Reproduce a first difference

Use the output that holds the pinned copy of the stopped archive, the validation
checkout and the image recorded in the review. This example extracts the first
saved difference from the current checks or the retained attempts. A passing
grammar diagnostic instead records its intentional suppression under
`stages.checks.expected_missing_choice` in `evidence.json`. In a comparison,
look under `stages.variants.<name>.checks`. A real difference carries the
writer variant into the reproduction command.

```bash
run=/path/to/validation-output
review=/path/to/current/review.zip
replay="$run/reproduction"
mkdir -p "$replay"
unzip -p "$review" attempts.json |
  jq -e 'map(.payload | (.first_difference // .compiled.first_difference // empty)) | first' \
  >"$replay/difference.json" || exit
manifest=$(unzip -p "$review" manifest.json)
image=$(jq -er '.image' <<<"$manifest") || exit
catalog=$(jq -er '.settings.catalog' <<<"$manifest") || exit
render=$(jq -er '.settings.render' <<<"$manifest") || exit
podman --runtime=crun run --rm --network=none --userns=keep-id --group-add=keep-groups \
  --device /dev/kfd --device "$render" \
  --volume "$catalog:/catalog:ro" --volume "$run/pin:/source:ro" \
  --volume "$run/checkout/assessment:/trial/assessment:ro" --volume "$replay:/output" \
  --workdir /trial --entrypoint python3 "$image" -m assessment.replay_sampler reproduce \
  --state /source --immutable-source --catalog /catalog \
  --receipt /output/difference.json --output /output
```

`reproduction/result.json` records whether the same difference recurred on the
matched model, catalog and device. Use `--device cpu` with a CPU-recorded receipt
and a matching CPU installation.

### Roll back the writer

Stop the current run and wait for its final save. To roll back, select
`reference` with the same state, catalog, device and workload settings. This
example uses the installed HIP learner and `jq`. Keep the run's existing
history and tested-cache environment.

```bash
saved=$(oeis-learn status --state "$OEIS_RUN") || exit
settings=()
for key in fast_workers solver_workers check_workers solver_fit_seconds proposal_batch_size training_batch_size; do
  value=$(jq -er --arg key "$key" '.[$key] | select(type == "number")' <<<"$saved") || exit
  settings+=("--${key//_/-}" "$value")
done
for key in archive_transfer cross_target_matching; do
  value=$(jq -er --arg key "$key" '.[$key] | select(type == "boolean") | tostring' <<<"$saved") || exit
  if [[ $value == true ]]; then
    settings+=("--${key//_/-}")
  fi
done
oeis-learn run --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" \
  --device hip --writer-backend reference "${settings[@]}"
```

The standard `scripts/run-hip.sh` launch already selects the reference writer
and enables both transfer and matching. It uses the `OEIS_*_WORKERS`,
`OEIS_SOLVER_FIT_SECONDS`, `OEIS_PROPOSAL_BATCH_SIZE` and
`OEIS_TRAINING_BATCH_SIZE` environment settings for the container.
