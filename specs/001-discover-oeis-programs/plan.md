# Implementation plan — Discover and verify OEIS programs

**Branch** `001-discover-oeis-programs` · **Date** 2026-11-29 · [Feature specification](spec.md)

## Summary

Build one workstation command that learns short WASM programs directly from the cached OEIS catalog. Start with a fresh encoder and writer. Search proposes typed structures, D3 fits unknown integers on visible positions, and an independent checker executes the frozen program against the catalog. Verified structures become training examples during the same run.

The [legacy port map](research.md) names each donor file and function, its v1 destination, its adaptations, and the test assertions worth moving. Use it when implementing each slice. The production corpus and trained weights are separate from the source repository.

## Technical context

| Area | Decision |
|---|---|
| Platform | Linux workstation, one HIP GPU. Use Python 3.12 and ROCm PyTorch for the learned layers and run control. CPU-only builds exercise the same interfaces on small fixtures. |
| Native work | Rust 2021 workspace. A batched PyO3 extension owns indexed integer preparation, legal instructions, fitting, WASM execution and comparison. Release the GIL during native work. Build the guest bigint runtime once for `wasm32-unknown-unknown` and package it with the core. |
| Dependencies | Use current stable Dashu, Wasmtime, `wat`, `wasmparser` and Z3 bindings. Lock the resolved versions and adapt the donor functions to these APIs. Use Rust SQLite bindings for the old inventory and Python’s SQLite library for the new run archive. No additional inference service is necessary for v1. |
| Scale and performance | Stream the existing roughly 400,000 catalog entries over repeated passes. Batch across entries and overlap GPU proposal/training work with CPU fitting and checking. Report distinct new full solves per elapsed workstation-hour, including preparation, I/O and learning. |
| Storage and tests | Read-only versioned catalog, one local run database, immutable checkpoint bundles. Rust unit tests cover exact arithmetic and execution. Python integration tests cover the resident model, CLI and recovery. |

## Constitution check

| Principle | Before research | After design |
|---|---|---|
| I. Learn program structure | Fresh weights, real catalog, typed search and explicit slots. | Independent draws, learned proposals and typed edits share legal continuations. Branches and loops are reachable from the first pass. [Language and writer](research.md#2-legal-structures-and-the-trainable-writer) |
| II. Check original positions | Freeze the split and keep reserved pairs private. | Admission runs the saved bytes and literal table on the original signed indices. [Data model](data-model.md) |
| III. Weight by evidence | Only verified programs train the model. | Full and short examples have explicit weights, including structures with zero slots. Search ranks edit parents on visible results alone. The checker sends successful examples directly to the archive and learner. [Learning and scoring](data-model.md#visible-score-and-training-example) |
| IV. Spend time on discovery | One GPU, native hot paths and batched I/O. | Learned caches expire at the update boundary. CPU fitting and checking can continue across that boundary. [Legacy port map](research.md) |
| V. Contain failures and resume | Meter candidate execution and checkpoint roughly hourly. | Fuel and memory contain the guest. A blocked native solver or checker can be replaced independently. Hourly and clean-stop saves work at model version zero. [Recovery](data-model.md#recovery-and-publication) |

All five principles pass both reviews. No constitution exception is needed.

## Project structure

| Proposed path | Responsibility |
|---|---|
| `crates/oeis-core/src/catalog.rs`, `features.rs` | Cached inventory adapter, fixed split and prepared visible batches. |
| `crates/oeis-core/src/language.rs`, `grammar.rs`, `fit/` | Typed structure, legal next tokens, scope-aware edits, exact affine and SMT fitting. |
| `crates/oeis-core/src/lowering.rs`, `runtime.rs`, `score.rs`, `lib.rs` | Executable package, isolated batch execution, visible scoring, independent checking and batch bindings. |
| `crates/oeis-bigint-guest/src/lib.rs` | Guest arithmetic and handle ABI. |
| `src/oeis_learn/encoder.py`, `writer.py`, `learning.py` | Trainable indexed features, structure generation and verified-example updates. |
| `src/oeis_learn/run.py`, `state.py`, `cli.py` | One GPU owner, batched CPU workers, saved state, progress and local commands. |
| `tests/` and Rust crate tests | Focused regression cases accessed through the v1 reader, model, executor and CLI. |

Design documents in this directory are [research and port map](research.md), [data model](data-model.md), [CLI contract](contracts/cli.md) and [quickstart](quickstart.md).

## Build order and acceptance

1. **Read and verify one real entry.** Read the cache by revision, preserve its indices and expose the two views. Port the typed language, guest, lowerer and executor. On a small fixture, verify the final bytes plus literal table on a full and a short entry and reject an altered last reserved term. Persist a replayable result. This establishes the authority for later training.
2. **Discover from an empty archive.** Use the same incremental grammar for independent draws, masked model proposals and typed subtree edits. Give short complete programs positive sampling probability and keep an independent draw path active after learning starts. A sampled finite tree size guides expansion and leaves room to close scopes. From the first pass allow arithmetic, comparisons, conditional branches, scoped locals and counted loops that carry state. Fit only explicit slots. Run grounded candidates over all visible positions, including those after an error. Preserve edit parents covering different positions. [D3 fitting](research.md#3-d3-constant-fitting)
3. **Learn during search.** Feed batched visible values and original indices to the model. Isolate potentially blocking symbolic expansion and Z3 work from fast fits. Run native checking, including WASM compilation before fuel starts, in replaceable CPU workers. Reuse workers and compiled modules across ordinary batches. The supervisor can cancel a stuck worker from outside its native call while other workers proceed. Start learning at the first verified example, even if it contains zero slots. Finish the current decode batch, update encoder and writer together, discard stale learned caches and use the next version in memory.
4. **Resume and measure one run.** Save between batches on an hourly trigger or clean stop, including before the first solve. The recovery protocol publishes the elapsed total after the model and discovery writes are durable. Exercise restart from an empty archive, supported corruption and an unsupported format. Verify that two structures for one ID replay and count as one solved entry. On CPU, install a built wheel outside the checkout and execute an indexed bigint program with its packaged guest. The final workstation check uses the single ordinary run command. [Recovery protocol](data-model.md#recovery-and-publication) · [Operator validation](quickstart.md)

## Scope of reuse

The raw catalog cache, bigint guest, typed grammar, neural layer designs and exact fitting routines have specific consumers above. Legacy study controllers, synthetic teachers, benchmark runners, theorem mining, blanket deadlines and per-attempt audit records have none. Keep them and their tests on the legacy branch. This phase produces a design. The workstation’s catalog contents and HIP throughput will be exercised during implementation.

## Proposed search strategies

1. Add strategy tags and checkpoint metrics to the ordinary trainer. This makes the existing model, independent draws, local expression edits and constant refits observable before the new strategies arrive. [Strategy tagging plan](strategy-tagging-plan.md)
2. Borrow a verified structure from another OEIS ID, refit its constants and try one expression change. This can ship first because it reuses the fitter, editor and worker queues. [Archive transfer plan](archive-transfer-plan.md)
3. Look up a generated program's actual outputs among other visible prompts, then verify the frozen executable against each recipient independently. [Cross-target matching plan](cross-target-matching-plan.md)

### Measure strategy contributions

The last draw-rate measurement recorded 5,868,178 independent submissions with zero direct first full solves and five first full solves attributed to edits. The new plan records which strategies found a useful partial, which supplied code to the verified program, which finished it, and whether catalog matching found the target. An ID can carry several tags and still counts once toward `solved_full`. An operator will be able to inspect those roles on an individual solution. [Tag definitions and worked example](strategy-tagging-plan.md#what-a-tag-means)

### Review the continuous run

Deploy tagging first. After each strategy passes its CPU acceptance checks, enable it on the same main state and leave training running. Read `oeis-learn status --state "$OEIS_RUN"` at completed checkpoints. Record the generation where metrics start and when a new strategy becomes active. Keep catalog revision, enabled features, batch size, solver workers and independent-draw rate with the status so mixed settings are visible. Preserve all training updates and discoveries.

Review the first roughly **24 active training hours** of each new strategy alongside the others. Show actual opportunity counts when a strategy has seen few candidates. Use `jq -csf scripts/compare-status.jq before.json after.json` with the planned report extension for tagged distinct IDs, assists, visible partials, original-target 20/20 hits and verified alternatives. Include full IDs per elapsed hour, model submissions and updates per second, solver capacity skips, index build time and extra check work. Read both snapshots while training continues and CPU-replay a representative tagged ID. [Metrics readout](strategy-tagging-plan.md#readout-on-the-live-run) · [Interval report](../../scripts/compare-status.jq)
