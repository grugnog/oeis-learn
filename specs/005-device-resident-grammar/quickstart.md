# Validate Spec 005

[Plan](plan.md) · [Specification](spec.md) · [Evidence contract](contracts/validation.md)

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
  tests/test_device_grammar.py tests/test_writer_replay.py tests/test_validate_005.py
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

Run the full CPU suite and its isolated wheel smoke check from the
[CPU workflow](../../.github/workflows/cpu.yml) before starting the workstation
command. [Detailed acceptance and receipts](contracts/validation.md)

## One HIP workstation command

Use an idle Strix Halo workstation with the repository's HIP build prerequisites
and a stopped, complete publication. The wrapper builds a revision-specific image
from a private worktree. It uses `OEIS_RUN`, `OEIS_CATALOG` and `OEIS_005_OUTPUT`
when set. Overrides are `--source`, `--catalog` and `--output`. Keep the output on
a volume with room for the pin and one active arm. Run this command from a
checkout containing the launcher.

```bash
bash scripts/validate-005-hip.sh
```

On first invocation freeze the checkpoint and catalog digests, learner and
controller revisions, effective worker counts and deadlines, model/policy settings,
fixture seeds and measurement schedule. Use settings from the verified save or the
matched workstation defaults (2 fast / 16 solver / 12 check, proposals 64, training
32). Run the same values in both arms. The proposed default is five minutes of warm
search per arm and a 65-active-minute window closing at the next qualifying progress
report. This gives the ordinary hourly publication an opportunity to fall inside
both arms. Use three alternating pairs once the fixed gates pass. Record the
actual windows and each pause/publication. [Workstation settings](../../scripts/run-hip.sh#L90) · [Spec 004 validation pattern](../004-harden-discovery/quickstart.md#workstation-validation)

The command runs HIP same-device parity and switch/fault checks first, then a
grammar-only compiler diagnostic, a short PyTorch ROCm trace and five warmed
fixed-batch pairs. The measured candidate uses eager tensor grammar. The
ordinary runs
use private fresh copies and lightweight progress collection. Each must save,
exit cleanly and reopen. Stop at a failed gate with its evidence. If the session
is interrupted, repeat the same command and output to verify and resume completed
stages. Preserve past attempts.

Read `result.json` and return the single `review.zip`. Verify zero unexplained replay
differences, fewer logical round trips per step with a multi-step interval, and
lower median fixed time/token. Recompute the all-source submissions per active
second from the discovery endpoints. Every pair must gain and the median must
clear both thresholds in the [evidence contract](contracts/validation.md#discovery-windows-and-decision).
A missing measurement, unexpected fallback, new failure, or unclean save/exit
keeps the reference. The report distinguishes a measured failure from unmeasured
stages and carries the source and final save verification. An unavailable or busy
workstation yields an incomplete review.

Recompute the decision directly from the portable archive on CPU.

```bash
bash scripts/validate-005-hip.sh --review /path/to/review.zip
```

To use the original writer with the same saved state, select `reference` on
restart with the run's usual worker and workload settings.

```bash
oeis-learn run --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --device hip --writer-backend reference
```
