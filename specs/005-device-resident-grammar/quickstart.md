# Validate Spec 005

[Plan](plan.md) · [Specification](spec.md) · [Evidence contract](contracts/validation.md)

Keep `reference` as the default. In the [Phase 10 comparison](decoder-results.md),
`triton-fused-graph` reduced fixed sampling time per token by 9.92% but
failed SC-005. The two completed discovery pairs changed throughput by
−0.37% and +1.02%. A reference shutdown failure excluded the other pair.
The [original eager trial](workstation-results.md) and
[Phase 9 comparison](bakeoff-results.md) stopped at SC-004.
No rerun is needed to decide this comparison.

## Select a writer

Ordinary runs use the Rust reference with reusable mask buffers. On a
disposable HIP copy, add `--writer-backend device --writer-variant NAME` to
`oeis-learn run` to request one of the following implementations. Omitting
the variant on a device request selects `compiled`. A CPU run uses the Rust
reference and reports any fallback. Restarting a save takes the selection
from the new command.

| Name | Grammar | Decoder |
| --- | --- | --- |
| `rust-expanded-graph` | Rust on the host, with a readback after each token | Cached attention bias and expanded graph replay |
| `compiled` | PyTorch tensor mask and transition compiled with TorchInductor | Ordinary incremental decoder |
| `triton-fused-graph` | Fused legality and FP32 score masking, then a Triton transition | Cached attention bias and expanded graph replay |

The tensor operations can also run directly without compilation in CPU
tests. TPU and non-AMD GPU execution remain unverified and outside the
supported runtime. The historical variants and comparison flags have been
retired. Existing models, saves and discovery evidence need no conversion.

## CPU setup and reference checks

Use a Linux checkout with Python 3.12, the native extension and CPU Torch from the
[CPU setup procedure](../004-harden-discovery/quickstart.md#install-on-cpu).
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

The differential panel covers 6,237 prefixes, 230,769 probability entries
and eight forbidden transitions. The fused path checks the actual masked
scores and both kernels (`legal_scores` and `advance`). The CPU graph tests
reuse the same output buffers across calls and optimizer updates. Real graph
capture, stream ordering and HIP performance require workstation verification.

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

Choose one implementation per output directory. For example, a future
comparison of the fused writer against the ordinary Rust reference uses
the following command from the checked-out revision.

```bash
variant=triton-fused-graph
./scripts/validate-005-hip.sh --variant "$variant" \
  --output "$HOME/oeis-005-$variant-$(git rev-parse --short HEAD)"
```

The same command and revision resume the same writer. The validator
defaults to `compiled` if `--variant` is omitted. It runs correctness and
restart checks, separate ROCm traces and five warmed pairs on the frozen
inputs. Only a passing device grammar advances to the three discovery pairs.
Allow at least seven additional hours for six discovery arms with the default
windows, plus setup, saves and recovery. The wall budget is 36 hours.

`rust-expanded-graph` is a decoder control. Its per-token readback prevents
it from passing SC-004. The command records fixed timings and stops before
discovery. A whole-run comparison of this decoder needs a separate protocol.
[Measurement contract](contracts/validation.md#retained-implementations)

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

For a current format 5 review, check `variant` and `criteria`. SC-004
reports ordinary median nanoseconds per token, paired savings, observed
waits and separate percentage savings for partial, singleton, simultaneous
EOS and lone-survivor cases. The raw calls and trace summaries are in
`evidence.json`. Return just `review.zip` and keep `attempts/` locally for
individual process logs and raw traces.

### Review historical archives

For review formats 2–4, use the last reviewer that understands the original
protocols. From a clone containing [`c29d5770`](https://github.com/grugnog/oeis-learn/commit/c29d5770fd773b9e98d17ef7d44615845cb21ba7),
extract that reviewer into a temporary directory. This leaves the current
branch and the original evidence in place. The offline command needs Git,
Bash, tar and Python 3.

```bash
reviewer=$(mktemp -d)
git archive c29d5770 scripts/validate-005-hip.sh scripts/validate_005_hip.py assessment src/oeis_learn |
  tar -x -C "$reviewer"
bash "$reviewer/scripts/validate-005-hip.sh" --review /path/to/review.zip
```

### Reproduce a first difference

Use the output that holds the pinned copy of the stopped archive, the validation
checkout and the image recorded in the review. This example extracts the first
saved difference from the current checks or the retained attempts. A passing
grammar diagnostic instead records its intentional suppression under
`stages.checks.expected_missing_choice` in `evidence.json`. A real difference
carries the writer variant into the reproduction command.

```bash
run=/path/to/validation-output
review=/path/to/current/review.zip
replay="$run/reproduction"
mkdir -p "$replay"
unzip -p "$review" attempts.json |
  jq -e 'map(.payload.first_difference // empty) | first' \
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
