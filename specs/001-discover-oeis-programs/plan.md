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
| Dependencies | Start from the donor’s compatible Dashu integer arithmetic, Wasmtime 20 API, `wat`, `wasmparser` and native Z3 bindings. Generate dependency locks for this subset. Use Rust SQLite bindings for the old inventory and Python’s SQLite library for the new run archive. No additional inference service is necessary for v1. |
| Scale and performance | Stream the existing roughly 400,000 catalog entries over repeated passes. Batch across entries and overlap GPU proposal/training work with CPU fitting and checking. Report distinct new full solves per elapsed workstation-hour, including preparation, I/O and learning. |
| Storage and tests | Read-only versioned catalog, one local run database, immutable checkpoint bundles. Rust unit tests cover exact arithmetic and execution. Python integration tests cover the resident model, CLI and recovery. |

## Constitution check

| Principle | Before research | After design |
|---|---|---|
| I. Learn program structure | Fresh weights, real catalog, typed search and explicit slots. | Independent draws, learned proposals and typed edits share legal continuations. Branches and loops are reachable from the first pass. [Language and writer](research.md#2-legal-structures-and-the-trainable-writer) |
| II. Check original positions | Freeze the split and keep reserved pairs private. | Admission runs the saved bytes and literal table on the original signed indices. [Data model](data-model.md) |
| III. Weight by evidence | Only verified programs train the model. | Full and short examples have explicit weights. Near misses guide edits using a visible position mask. [Learning and scoring](data-model.md#visible-score-and-training-example) |
| IV. Spend time on discovery | One GPU, native hot paths and batched I/O. | Learned caches expire at the update boundary. CPU fitting and checking can continue across that boundary. [Legacy port map](research.md) |
| V. Contain failures and resume | Meter candidate execution and checkpoint roughly hourly. | Fuel and memory contain the guest. A blocked native solver can be interrupted independently. Disk publication ties the archive and learner to one save. [Recovery](data-model.md#recovery-and-publication) |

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
3. **Learn without reloading weights.** Feed batched visible values **and original indices** to the model. Fit and check previous proposals on native CPU workers while the next GPU batch runs. Isolate potentially blocking symbolic expansion and Z3 calls in a cancellable CPU worker so parameter-free and affine work can proceed. Start learning at the first verified example. Finish the current decode batch, update encoder and writer together, discard stale learned caches and use the next version. No checkpoint or disk transfer occurs at an ordinary update.
4. **Resume and measure one run.** Connect archive deduplication, full/short counts, per-entry best visible counts and elapsed workstation time. At roughly hourly boundaries and clean stop, publish the complete learner and archive state together. Reopen the same run after an interrupted save and replay two distinct solutions for one ID while counting it once. Exercise the hardware path using the single ordinary run command. [Operator validation](quickstart.md)

## Scope of reuse

The raw catalog cache, bigint guest, typed grammar, neural layer designs and exact fitting routines have specific consumers above. Legacy study controllers, synthetic teachers, benchmark runners, theorem mining, blanket deadlines and per-attempt audit records have none. Keep them and their tests on the legacy branch. This phase produces a design. The workstation’s catalog contents and HIP throughput will be exercised during implementation.
