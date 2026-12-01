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

- [Borrow and edit an archived program](archive-transfer-plan.md). Try a verified structure from a different OEIS ID on the current target. Refit its constants and try one expression change.
- [Find other sequences a generated program matches](cross-target-matching-plan.md). Keep the generated program and its constants fixed. Use a catalog index to find other visible matches and verify each recipient independently.

In the four draw-rate trials, 5,868,178 independent submissions earned zero first full solves directly. Five first full solves were credited to edits. The current reports combine expression mutations with constant refits and omit the origin of an edited parent. Add contribution metrics to the ordinary trainer first, so the existing strategies also become measurable. Then enable each new strategy on the main state after its CPU acceptance checks. Archive transfer can ship first because it reuses the fitter, expression editor and worker queues. All discoveries and learning updates accumulate in the same run.

### Measure strategy contributions

Record which operation actually produced each submitted candidate. Distinguish model generation, independent grammar draws, local expression mutations, local constant refits, reuse of an archived structure (with a target refit when it has slots), and mutations of transferred structures. Preserve the existing source totals for older reports. Ordinary constant fitting of a freshly generated structure keeps that generator's credit. Record whether admission checked the original target or another catalog entry as a separate field. One proposal can produce checks for several IDs. [Current proposal and credit paths](../../src/oeis_learn/run.py) · [Edit and refit operations](../../crates/oeis-core/src/binding.rs)

| Measure | Counting rule |
| --- | --- |
| Attempts and visible matches | Count submissions per operation. For original prompts with exactly 20 visible terms, count submissions, completed visible scores and exact 20/20 matches once per cursor at each stage. Report matches per submission and per completed score. Some short entries also have 20 visible positions. Other-target probes and audits have their own denominators. |
| Direct first full IDs | On an ID's first full admission, credit exactly one producing operation and one target route. The sum of these joint counts, including unknown origins, must equal the increase in `solved_full`. A later solution for the ID earns no first-solve credit. Count first short IDs separately. |
| Assisted first full IDs | For that first admission, credit each distinct ancestor operation other than the final producing operation once per ID. Include an earlier cross-target match as an assist if it supplied a recipient parent for a later edit. Several operations may assist the same ID, so show assists separately. |
| Other verified successes | Count new archive structures per operation only when the recipient and canonical structure are newly accepted. Also track the distinct full IDs each operation has demonstrably solved since instrumentation began. Update an ID's operation bits on each observed passing audit. Repeated passes by one operation add no coverage. Different operations can cover the same ID. |

For example, if an independent draw supplies a parent and its local mutation first solves a different sequence through catalog matching, the report gives the mutation one direct first solve, the independent draw one assist, and the cross-target route one first solve. The global full count increases by one.

Carry a small set of ancestor flags with retained visible parents, archived donor structures and pending jobs. Extend it when a chosen parent is reused. Keep provenance with the actual representative the archive retains. These flags record observed program descent. Model updates can also benefit from earlier discoveries in ways this measure cannot trace. Skipped duplicate audits contribute no new evidence. Collect the aggregates in memory and publish them with the normal checkpoint, together with the last first-full ID per operation and route for CPU replay. [Worker admission callback](../../src/oeis_learn/workers.py) · [Archive deduplication](../../src/oeis_learn/state.py)

Start the metric series at an identified generation. Keep known historical source totals and mark missing subtypes or ancestry unknown. For old pending jobs, preserve known direct credit and exclude pre-instrumentation submissions from the new 20/20 series at every stage. Include the flags and counters in normal resume and fallback. Mark bundles with incompatible pending work as requiring the newer reader, and check compatibility before cleanup. A CPU fixture should exercise the example above, a same-ID rediscovery by another operation, an old checkpoint, and a stop with an admission in flight. Verify the counting identities after resume and that observation alone leaves RNG choices, edit priority and training samples unchanged. [Recovery contract](data-model.md#recovery-and-publication)

### Review the continuous run

Capture `oeis-learn status --state "$OEIS_RUN"` at a completed save before enabling a strategy. Log settings at ordinary saves, including the feature flags, catalog revision, device, batch size, solver workers and independent-draw rate. Keep training on the same state with both strategies active as they become available. Read status again while training continues after roughly **24 active training hours** at a stable setting. A partial day gives an early read on cost. Give rare strategies more time if they have had few opportunities. Separate windows at a configuration or instrumentation change. Extend `jq -csf scripts/compare-status.jq before.json after.json` to summarize the new counters and identify older intervals with incomplete attribution. [Interval report](../../scripts/compare-status.jq)

Show elapsed hours, submissions, raw direct and assisted counts, verified alternatives and first full IDs per million submissions. Report other-target yield per probe and per completed recipient audit as well. Put these beside total new distinct full IDs per elapsed hour, model proposals and updates per second, solver capacity skips per 1,000 submissions, and optional check work dropped at capacity. Show a missing rate when its denominator is zero. CPU-replay a representative credited ID. Use existing progress and save boundaries for this report.

Neither feature calls the GPU model for another proposal. Donor refits still share the CPU solver lane. Same-layout lookups reuse computed outputs but add catalog reads, and other layouts or recipients require more WASM execution. Record cold index-build time separately while including it in elapsed run time. Contributions show which paths furnished solutions under the observed mix. If their opportunity cost remains an important open question, briefly alternate one feature on and off across successive saved windows of the same continuing run. Each window retains its training and discoveries. Differences in throughput can still reflect model growth and the remaining catalog.
