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

## Proposed search experiments

- [Borrow and edit an archived program](archive-transfer-plan.md). Try a verified structure from a different OEIS ID on the current target. Refit its constants and try one expression change.
- [Find other sequences a generated program matches](cross-target-matching-plan.md). Keep the generated program and its constants fixed. Use a catalog index to find other visible matches and verify each recipient independently.

In the four draw-rate trials, 5,868,178 independent submissions earned zero first full solves directly. Five first full solves were credited to edits. The reports leave open how many independent draws matched 20 visible terms or solved another entry. Start with archive transfer because it reuses the current fitter, edit operator and worker queues. Either experiment can ship independently behind its own opt-in flag. The proposed settings below are starting points for measurement.

### Visible-match reporting

For each generating source, count submissions on prompts with exactly 20 visible positions, completed visible scores on those prompts and exact 20/20 scores. Count each submitted cursor once at each boundary, including when fitting used a subset. Show 20/20 hits per submission and per completed score. Some short entries also have 20 visible positions. Keep these aggregates in live and saved status. Finish pre-counter pending jobs under their original rules and exclude them from the new numerator and denominators. This reporting change can land with either experiment.

Default absent fields when loading an older supported save. If a feature introduces pending work an older reader could silently discard, mark that bundle as requiring the newer reader. Check compatibility before fallback or cleanup. [Recovery contract](data-model.md#recovery-and-publication)

### Paired workstation trials

The earlier four one-hour arms produced 9–19 new full solves each. For **each feature separately**, use two-hour arms (`--run-seconds 7200`) so a single solve has less influence. Run control then treatment from two private copies of checkpoint A. Advance the original state for one hour under control, take checkpoint B, and run treatment then control from two copies of B. Allow about nine hours per experiment plus build, copy and save time. Pin one image and catalog revision. Use HIP, 64-wide model proposals, eight-entry pages, eight solvers and independent-draw rate 1.0 throughout. Enable only the feature being tested.

Reuse the existing launcher's writer lock, complete snapshots, signal forwarding, saved-status pairs and continuous-training handoff. Give each experiment its own results directory and record its actual feature flags. Adapt the arm labels and selector for control/treatment. Keep the independent-draw ratio check at 1.0. [Workstation launcher](../../scripts/compare-draw-rates.sh) · [Interval metrics](../../scripts/compare-status.jq)

Rank by `3600 × Δsolved_full / Δelapsed_seconds` across **all** sources, including startup and saves. Pool each arm's total solves over its total elapsed time. A completed zero-solve arm counts. Retain control on a failed, shortened or mismatched interval, a tie or mixed wins. Carry forward the existing operational threshold of two paired wins and at least 10% pooled improvement.

Compare the sets of newly full IDs from the saved archives. Record the latest first full ID credited to the feature alongside its cumulative counter and CPU-replay that ID when the counter increases. If a winning treatment has only indirect credit, replay a newly full treatment ID and report the attribution as unresolved. A failed replay disqualifies the treatment. Report alternatives and shorts separately. Resume the original state with the selected setting and retain the per-arm results. [Previous trial protocol](independent-draw-plan.md#overnight-comparison-on-lab)
