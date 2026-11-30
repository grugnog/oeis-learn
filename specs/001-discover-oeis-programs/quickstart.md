# Quickstart — Validate the discovery loop

These commands describe the planned implementation. The planning commit contains documentation. A hardware run uses the existing workstation cache and a ROCm-enabled PyTorch environment.

## Build and exercise the CPU path

From the implemented repository root, use Python 3.12, Cargo, the native Z3 build prerequisites (C/C++ toolchain, CMake and Clang), and the Rust WASM target. The Python build packages the native extension and the compiled guest.

```bash
rustup target add wasm32-unknown-unknown
cargo build --locked --release -p oeis-bigint-guest --target wasm32-unknown-unknown
python -m pip install -e '.[test]'
cargo test --locked -p oeis-core
python -m pytest -q -m 'not hip'
```

The integration tests use a temporary local catalog and state directory. Any known programs used to exercise a boundary belong only to those tests.

| Scenario | Expected result |
|---|---|
| Start with an empty archive and read entries including negative indices, a gap, and a 12-term entry. | The original pairs reach the learner. A full entry checks 20+80 positions. A short entry checks 6+6. |
| Exercise the ordinary native path with a typed branch, a stateful loop, a shared slot and two programs differing only in the literal pool. | The same grammar accepts generation and edits. Exact visible fitting uses the original indices. Replaying a package uses its own constants. |
| Change only the last reserved value, and separately introduce a visible outlier before a correct rare term. | The former changes admission only. The latter retains the later match for edits. Rejected candidates never enter the training set. |
| Admit a verified structure and update the model. | Nonzero gradients reach both encoder and writer. Short examples have less weight. The next proposal uses the updated version with fresh learned caches. |
| Interrupt publication on either side of the final commit and resume twice. | Each restart opens a complete generation, counts remain consistent, and two verified structures for an ID both replay while the ID counts once. |

## Run on the HIP workstation

Set `OEIS_CATALOG` to the existing directory containing `snapshot.json` and `inventory.sqlite`. The legacy default was `data/oeis-corpus-001`. Retain its cached original b-files for entries whose index projection is incomplete. Set `OEIS_RUN` to a writable directory on local disk. Use a ROCm PyTorch build that can already access the GPU.

One HIP command covers data preparation, generation, fitting, validation, learning and periodic saves.

```bash
oeis-learn run --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --device hip
```

Watch the ordinary progress output. The first verified program makes a learning update possible even with a single example. Subsequent proposals report the newer model version. Actual time to a first solve and full solves per hour are measured on this run. Stop cleanly with Ctrl-C. Run the same command to resume.

On CPU, inspect the latest save and replay an ID printed by the run. Set `OEIS_ID` to that ID.

```bash
oeis-learn status --state "$OEIS_RUN"
oeis-learn replay --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --entry "$OEIS_ID"
```

A successful replay identifies the structures and positions verified. The saved counts identify the same entries before and after resuming. [CLI contract](contracts/cli.md)
