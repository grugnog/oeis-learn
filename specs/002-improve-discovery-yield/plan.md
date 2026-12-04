# Implementation Plan: Improve discovery yield on the training workstation

**Branch**: `002-improve-discovery-yield` | **Date**: 2026-12-03 | **Spec**: [Improve discovery yield](spec.md)

**Input**: [Feature specification](spec.md) and the [generation 58 improvement plan](../001-discover-oeis-programs/improvement-plan.md).

## Summary

Ship a maintenance release on the continuing run, then try one combined search policy. Maintenance bounds stalled fits, makes selected solver requests replayable, and exports the small model at a successful save. One short capture answers where fast-fit work waits and how many **distinct** unsolved recipients miss an audit. Use the existing generation counters for the actual rollout decision.

The trial gives the search a typed way to construct an accumulator, trains on verified alternatives that use state, and reserves some existing optional checks for distinct unsolved recipients. One switch enables all three. Reverting it resumes the latest complete save with the discoveries and learning made during the trial. [Design decisions](research.md) · [Workstation validation](quickstart.md)

## Technical Context

| Field | Project decision |
| --- | --- |
| Language/version | Python 3.12+ coordinator and CLI, stable Rust with edition 2021 for the native core and WASM guest. |
| Primary dependencies | Existing PyTorch, PyO3, Wasmtime, Dashu, SQLite and pinned Z3 build. The external replay uses the installed production build. |
| Storage | Generation-scoped SQLite archive and full PyTorch recovery bundles. Add a compact model file per successful publication, sparse timeout details in generation metadata, and bounded diagnostic files on request. |
| Testing | Existing Cargo and pytest suites, fixed native fixtures, archived WASM replay, the external frozen-model probe and the existing status comparison. |
| Target platform and project type | Single-writer Linux workstation CLI, ROCm training in Podman, CPU workers and CPU validation. |
| Performance goals | Reclaim a stalled solver by its configured deadline, and locate the largest fast-worker wait. Accept a behavior-preserving speedup on a faster fixed workload. Judge search policy by distinct new full IDs per active hour, with submissions and recipient audits as secondary denominators. |
| Constraints | Fit/select on visible original indexed values. Only independent execution of a frozen WASM candidate may consult reserved answers. Preserve complete recovery, ordinary checker priority, exact integers and existing budgets. Use bounded opt-in diagnostics. |
| Scale and scope | G58 baseline had 2 fast workers, 16 solvers and 8 checkers, with proposal/training batches of 64/32. It recorded 212 first full IDs over two roughly seven-hour windows. The initial deployment is one continuing workstation run. |

## Constitution Check

The specification passed the five design gates before research. The Phase 1 recheck found no exceptions. The checks below apply to the proposed implementation. [Constitution, version 1.0.0-draft.1](../../.specify/memory/constitution.md)

| Principle | Before research | Phase 1 design check |
| --- | --- | --- |
| I. Learn structure | Retain model proposals, independent draws and existing edits. | Typed edits use the same grammar and parameterized targets. Recurrence formulas stay in external fixtures. |
| II. Check exact answers | Keep the visible/reserved boundary and original signed indices. | Fit on visible pairs, freeze bindings and executable, then audit with the existing WASM checker. A short entry with 20 visible terms can still yield a short solve. |
| III. Weight examples by evidence | Preserve verified-only training and full/short weights. | Draw solved IDs uniformly before selecting a verified alternative. Use visible evidence for state liveness and recipient eligibility. |
| IV. Spend time on discovery | Reuse existing worker lanes, Rust hot paths and one joint model. | Fast batches stay intact. Detailed captures expire. Speedups must improve the identified workload and reproduce legal choices, ordering and recovery. |
| V. Contain failures and resume | Retain the single writer, checkpoint fallback and per-cursor ownership. | The solver relay can interrupt a stalled fit independently of the coordinator. The owner reconciles the result once. Compact export is optional after full publication. |

## Project Structure

### Documentation (this feature)

| Artifact | Purpose |
| --- | --- |
| [plan.md](plan.md) | Rollout order, ownership and acceptance gates |
| [research.md](research.md) | Phase 0 choices, evidence and alternatives |
| [data-model.md](data-model.md) | Fit, publication, policy and observation records and their lifetimes |
| [contracts/workstation.md](contracts/workstation.md) | CLI additions, diagnostic files and compatibility rules |
| [quickstart.md](quickstart.md) | CPU checks, replay and the continuing-run comparison |

### Source Code (repository root)

| Existing location | Change |
| --- | --- |
| [workers.py](../../src/oeis_learn/workers.py), [run.py](../../src/oeis_learn/run.py) | Add solver timing and targeted interruption to the relay, preserve batch ownership, and join sampled handoffs. Use current admission and result paths for recipients. |
| [fit/](../../crates/oeis-core/src/fit), [binding.rs](../../crates/oeis-core/src/binding.rs) | Expose the selected request’s stage and actual SMT query. Preserve existing fit work limits. |
| [grammar.rs](../../crates/oeis-core/src/grammar.rs), [language.rs](../../crates/oeis-core/src/language.rs) | Extend the typed editor over the existing tree representation, check update-to-return use and reuse existing encoding/validation. |
| [state.py](../../src/oeis_learn/state.py), [learning.py](../../src/oeis_learn/learning.py) | Publish a compact joint model and choose verified stateful alternatives within a uniformly selected ID. |
| [cli.py](../../src/oeis_learn/cli.py), [run-hip.sh](../../scripts/run-hip.sh) | Expose the elapsed deadline, one policy switch and a short capture on the existing launch path. Record settings at the publication boundary. |
| [scripts/](../../scripts), [native tests](../../crates/oeis-core/tests), [Python tests](../../tests) | Add one standalone fit replay script. Extend existing tests for specific failure, compatibility and policy cases. Adapt the supplied external assessment collector for panel scoring and summaries. |

**Structure Decision.** The implementation stays in the existing coordinator, worker pool, native editor and publisher. Use the current status comparer, read-only archive queries and external tools. A decoder or transport optimization earns a code change only after the handoff capture identifies it.

## Delivery and acceptance

| Order | Change and verification | Decision |
| --- | --- | --- |
| 1. Bound and replay fits (FR-001, FR-002) | Set a healthy-fit deadline with headroom. Exercise pre-query, in-check and result-extraction stalls, completion at expiry, ordered peers and resume on a disposable state. Replay A254294, its satisfiable neighbor, A010034 and a forced work exhaustion. | Ship with maintenance when a stranded worker is reclaimed, each cursor has one outcome and exact bindings reproduce the selected values (SC-001). |
| 2. Publish and measure (FR-003, FR-004, FR-009) | Compare compact versus full-save CPU scores, exercise failed export and legacy resume, then replay a full and a short discovery. [Trace a complete fast-worker handoff](spec.md#trace-the-handoff-between-the-coordinator-and-workers) through refill and reconstruct skipped recipient IDs offline. Benchmark the change indicated by the largest observed delay. | Resume baseline for this capture. Complete archived replays and any fixed-workload benchmark before opening either window. Include a speedup only with equivalent behavior and better time or throughput (SC-002, SC-006). |
| 3. Prepare the policy (FR-005, FR-006, FR-007, FR-008) | [Construct a stateful program from a return-only parent](spec.md#construct-stateful-programs) and reach a live A003462 accumulator. Check multi-local ordering, visible-only fitting, verified alternative selection and [priority for distinct unsolved recipients](spec.md#prioritize-distinct-unsolved-recipients). Freeze older targets and a fresh unarchived panel at the exact stopped baseline-start publication, outside both windows. | Start with conservative allocations behind the single trial switch (SC-004). |
| 4. Compare on the main run (FR-010) | Run baseline then trial on the same integrated build for equal target active durations. Predeclare the stopping rule, meaningful rate margin and loss limits. Verify shutdown publications. After both windows, compare their exact endpoint models on the frozen panel. | Apply the three-way rule in SC-005. Keep one stopped pre-trial state for a decision-relevant matched comparison. Reuse probe rows only from the actual endpoint publications. Prefer baseline if still inconclusive (SC-003, SC-005). |

If coverage falls, distinguish unique unavailable IDs from repeated or transient reads using external samples. If save time matters, time serialization, digest, publication and restore separately on a copy. Checkpoint compression, scheduling changes, GPU tuning, warm training, additional hardware and a second solver keep their documented triggers. [Measurement choices](spec.md#measurement-choices) · [Remaining opportunities](spec.md#when-to-take-the-remaining-improvements)
