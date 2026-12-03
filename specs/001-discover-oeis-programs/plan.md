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

## Search strategies

- **Archive transfer** samples up to eight distinct verified donors of similar visible growth, ranks them by exact agreements and direction on shared original indices, and uses one of the winning donor’s structures. One eighth of eligible edit opportunities can refit a donor or serve the oldest of up to 64 ready expression mutations. A scored miss or terminal inconsistent fit can request one mutation. The recipient’s visible terms drive both attempts.
- **Cross-target matching** indexes visible values by their exact ordered index layout and a length-prefixed digest. The checker reuses source WASM outputs and confirms every pair for potential recipients. Every 64th grounded candidate also probes another layout, executing only missing indices. Rotating indexed seeks examine up to 16 IDs and schedule up to four independent audits per candidate. The check lane holds up to eight optional audits and serves one after eight ordinary checks when both queues stay ready.
- **Attribution** records the generator, actual parent contributors, route and earlier visible progress on each verified structure. A partial can supply search evidence before a later model proposal solves the ID. Only independent verification admits an example to training. [Data model](data-model.md#strategy-tags)

### Review the continuous run

Compare two completed checkpoints from the continuing main run after roughly 24 active training hours. The interval report includes first full IDs per finisher, shared contributions, original-prompt 20/20 yields and alternative structures alongside model throughput and extra checking work. Inspect actual exposures, settings changes and a representative saved ID before interpreting a rate. The previous draw-rate comparison recorded 5,868,178 independent submissions with zero direct first full solves and five first full solves from edits. Earlier partials and ancestry were unrecorded in that sample. [Workstation commands](quickstart.md#review-strategy-contributions) · [Draw-rate comparison](independent-draw-plan.md)

## Sustained HIP throughput

The lab capture averaged 28.2% GPU busy, or 28.7% with samples at or below 10% excluded. In 60.3 minutes, training found 28 distinct new full IDs. Proposal width 64 averaged 23.9 active rows per decoder step. Of 15.55 million exact cross-target hits, 14.95 million reached the optional audit capacity limit. These counts include repeated matches. The two check workers used 1.24 CPU cores combined and the eight solvers used 0.39. The open question is what keeps the GPU waiting during ordinary training.

### Implemented changes

1. **Perfect visible matches.** The coordinator retains the first perfect parent and its ancestry even when its audit is skipped. Once all position witnesses reach the best possible score, repeat hits bypass ranking. It still counts every hit and constructs audit jobs for eligible bindings that pass the queue limits. Recovery derives the optimization from the saved evidence.
2. **Proposal delays.** Live and saved reports count deferrals and time spent polling and handling results while ordinary queues exceed 96 jobs. The checkpoint comparison reports the fraction of elapsed time deferred and the mean fast-fit, visible-check and admission depths sampled under that pressure.
3. **Worker concurrency.** `--fast-workers` and `--check-workers` set the fast-fit and shared checking pool sizes for fresh and resumed runs. The CLI defaults to one fast fitter and two checkers. The coordinator redistributes pending jobs when pool sizes change.
4. **Worker supervision.** The coordinator waits for replies and all worker exits in one OS call. An idle exit triggers replacement. When a worker exits with assigned jobs, the coordinator drains completed replies, counts any interrupted running cursor as one failure, and requeues unstarted jobs.

### Compare settings during regular training

Keep the same state directory, catalog, build, full independent-draw rate and both search strategies. Use clean saves and the existing one-hour timed run. All discoveries and training carry forward. Measure **64 proposal rows / 2 check workers**, then **128 / 2**. At the better-supported width, compare **2 vs. 4 check workers**. If width 128 and 64 are indistinguishable, use 64. [Workstation commands](quickstart.md#proposal-width-and-timed-runs)

Compare proposals/s, active decoder rows, updates/s, completed recipient audits/s and the fraction of time proposals were deferred. Sample GPU busy on the same device and check memory and worker failures. Wider decoding releases more pages from one model version, so also check original-prompt 20/20 yield. Repeat the baseline if differences are small or metrics disagree. Confirm a promising setting over 12–24 active hours before changing a default. Judge it on **distinct new full IDs per elapsed hour** and inspect first full IDs by route if the mix changes.

### Decide whether more parallelism is worthwhile

If sustained GPU use remains low and the comparisons leave the cause unclear, take one **5–10 second HIP timeline** spanning several warm updates and decodes, outside a checkpoint. Capture API calls, kernel dispatches and copies. Add phase labels for decode, update and CPU result handling only if needed. Match gaps between kernels to host activity, then measure any prototype at normal speed with tracing off. [ROCprofiler tracing](https://rocm.docs.amd.com/projects/rocprofiler-sdk/en/latest/how-to/using-rocprofv3.html)

| Evidence in the timeline | Next experiment |
|---|---|
| The GPU is idle during CPU result handling or input preparation while a decode or update is ready. | Overlap CPU work with a single GPU owner, buffering at most one batch. Test model-version consistency, ancestry, RNG state and recovery of in-flight work. |
| The next decoder step waits for grammar masks or sampled tokens. | Separate host mask preparation from the token copy back to the CPU. If preparation dominates, return a contiguous native mask for active rows. If the copy dominates, use the width comparison to see how much it costs per proposal. Preserve legal sampling and row order through mixed-length completions. |
| Small training kernels dominate dispatch. | Consecutive hours at training batches 16, 32 and 16 added 23, nine and ten distinct full IDs. On the same image, 32 produced 491 model proposals/s and processed 602 verified examples/s, compared with 397 and 495 on the return to 16. Use 32 for sustained training with 64 proposal rows, 16 solvers and eight checkers. [Continuing-state comparison](quickstart.md#compare-training-batches-of-16-and-32) |
| At training batch 32, fast fitting accounted for 100 of the 110 outstanding jobs on average when proposal release was deferred. | Use two fast fitters on the continuing lab run. The one-fitter hour provides a baseline of 491 model proposals/s and 23.8% of elapsed time in deferred result handling. Regular checkpoints also record whether the backlog moves to visible checking. [Overnight launch](quickstart.md#build-and-start-training-on-lab) |
