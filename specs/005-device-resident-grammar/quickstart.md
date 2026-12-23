# Selecting and testing a decoder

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

These checks compare the three decoders against Rust, including masks,
draws, rejection, recovery and exact continuation across a writer change.

```bash
python -m pytest -q -m 'not hip' \
  tests/test_device_grammar.py tests/test_writer_replay.py tests/test_writer_variants.py \
  tests/test_decoder_variants.py tests/test_trace_hip.py
```

With Triton and NumPy installed, exercise the fused kernels in the CPU
interpreter and then compile them for the AMD target offline.

```bash
TRITON_INTERPRET=1 python -m pytest -q tests/test_writer_variants.py tests/test_decoder_variants.py -k triton
python -m pytest -q tests/test_writer_variants.py::test_amd_kernels_compile_offline
```

## Review historical archives

The standalone validation runner and archive reader were retired in
[Spec 007](../007-optimize-discovery-throughput/quickstart.md#historical-studies).
Use the [pinned instructions](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/005-device-resident-grammar/quickstart.md) and the
revision recorded in the original evidence for reproducibility. The
[current profiler](../../README.md#profiling-a-stopped-run) still collects
whole-system and device traces.

### Roll back the writer

Stop the run cleanly and resume with `--writer-backend reference` or
omit both writer options. The checkpoint contains model and search
state. Graphs and scratch buffers are recreated on demand.
