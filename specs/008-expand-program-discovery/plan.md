# Implementation Plan — Expand program discovery across the OEIS catalog

**Branch** `008-expand-program-discovery` · **Date** 2026-12-24 ·
[Spec 008](spec.md) · [PR #88](https://github.com/grugnog/oeis-learn/pull/88)

## Summary

Give every fitted program one Rust evaluation against the entire pinned
catalog. Share exact values across recipients while keeping a separate
verified history for each one. Replace restricted matching and capped checks.
First determine whether the system can finish the mandatory work for distant
indices while sustaining ordinary discovery.

The [overnight analysis and local experiments](measurements.md) change the
order of work. Other recipients contributed 80 of 333 first entries under
the old policy. A shared probe order cut extra requests from 200 to 85 per
archived non-loop program on a local panel. Yet 62 of 64 loop programs ran
out of fuel somewhere on a deliberately hard set of probes. Test a sound,
rejection-only arithmetic filter and the scheduler **before** committing to
production integration. Keep exact matching and complete source evidence as
the acceptance standard, even when throughput falls.

Rebuild current eligibility from independently supported bindings, allow
opt-in continuous review, and use a single publication path for normal work
and review. Improve simplification with full differential checks. Use the
existing encoder **and** writer alongside structural search to generate
real donor proposals. Change the search mix only on comparable evidence and
with maintainer approval. The proposal retains no second production matcher,
legacy queue or capped verifier.

## Technical context

| Area | Design |
| --- | --- |
| Language and platform | Rust 2021, tested with 1.100.1, `wasm32-unknown-unknown` guest, Python ≥3.12, Linux CPU and AMD HIP. Retain ordinary PyTorch operations for learned scoring and explicit host/device transfers. No unified-memory assumption or new accelerator integration. |
| Primary dependencies | Existing Dashu, Wasmtime 51 with pooling, rusqlite, PyO3, Z3, PyTorch and native supervisor. Compare Roaring, DuckDB and Polars locally where appropriate. Add a runtime dependency only for a measured winner with license and packaging review. |
| Storage | Pinned inventory and original objects, versioned shared visible index, separate verifier source chunks, batched SQLite evidence and current membership, resumable continuation segments, sealed model/recovery assets. Enough RAM favors reuse. Measure bandwidth, page faults and write traffic independently. |
| Project type | Existing Rust workspace, Python trainer and CLI, workstation launcher, monitor and opt-in profile suite. No additional network service. |
| Testing | Cargo unit/integration and seeded differential tests, pytest-xdist, isolated serial and offline Triton groups, small exhaustive checkers, replay, fault injection, cold and warm CPU comparisons. Reuse the existing profile harness only for an unresolved device question. |
| Scale | 401,245 indexed IDs, 400,794 exported visible prompts, 6.87 million visible pairs, 92 disjoint layouts as a lower-bound witness, longest reported source 1,578,727 pairs. 594,352 archived memberships. Exercise both sparse offsets and very large sets of recipients. |
| Objective | Distinct newly verified entries per active hour including routine pauses, cross-checked per 1,000 fits at comparable effort. Measure completed programs and recipients, coverage, training use, unresolved age and drain separately. 591 grounded events/s is a historical load proxy. No speed or capacity forecast is a gate. |
| Constraints | Exact signed values and positions, fixed split, full authenticated files, strictly separate hidden evidence, one model version per proposal, bounded individual attempts, durable work, reproducible historical saves, no guessed cutoffs on a study. |

## Constitution check

Reviewed against [constitution 4.0.0](../../.specify/memory/constitution.md),
ratified 2026-12-24. Initial gate passed with the mandated replacement of
the previous cap. The existing implementation still needs migration.
The post-design gate checks the proposed design, without implying that the
future implementation has passed its tests.

| Principle | Before research | After design and required evidence |
| --- | --- | --- |
| I. Learn program structure | Keep the joint encoder/writer, legal grammar, independent draws, templates and fitted bindings. | Pass. New search sources use legal edits and visible fitting, continuous independent exploration and one shared training model. Validate cold and mature behavior. |
| II. Exact answers | Pin positions, splits and source identity. Remove the old stop and bands from current policy. | Pass. Every pair to verified end, individual first failures, signed indices, gaps, provisional counterexamples and five monitor bands. Arithmetic pruning can only exclude a provably impossible visible value. |
| III. Evidence weight | Keep the 20-pair minimum, held-out support and visible correction. | Pass. Full-source gate per binding and recipient, increasing weight, visible-only edits, offer/draw/update accounting and withdrawal on invalidation. |
| IV. Discovery efficiency | Batch in Rust, preserve in-memory learning and coherent weights. | Pass. Compare shared execution and scheduling, version every learned score, measure combined costs. Keep all supported devices and writing modes. |
| V. Containment and resume | Bound individual executions, support clean stop and roughly hourly saves. | Pass. Leases, committed cursors, backpressure, atomic recovery including model, optimizer and random order, fault injection, prior generation and rollback. |
| Simplification evidence | Preserve originals and versioned rules. | Pass. Full bound differential windows, held-back tests, trap and resource checks, independent qualification, explicit unchecked pairs and revocation. |
| Search review and governance | Compare selection policies with reproducible work. Respect recorded ratification and old policies. | Pass. Paired cost and diversity evidence, separate historical replay, preview migration and obtain review for behavioral defaults. |

No constitutional exception is requested. A failed correctness check blocks
the affected design. Uncertain benefit leaves the choice open to comparison
and cannot erase valid measurements.

## Project structure

### Planning artifacts

| Artifact | Purpose |
| --- | --- |
| [Scope and prior experiments](scoping.md) · [measurements](measurements.md) | Evidence provenance, denominators, local methods, findings and limitations |
| [Research](research.md) | Phase 0 decisions, alternatives, supplied research and alphaXiv checks |
| [Data model](data-model.md) | Phase 1 ownership, identities, access, states, invalidation and recovery |
| [Evaluation contract](contracts/evaluation.md) | Worker protocol, proof boundary, ordered qualification and publication |
| [Operations contract](contracts/operations.md) | Migration, maintenance, related CLI, live training, monitoring and profiling |
| [Validation contract](contracts/validation.md) | Comparison controls, selection, CPU evidence and conditional HIP protocol |
| [Quickstart](quickstart.md) | Existing prerequisites and proposed validation scenarios |

### Implementation surfaces

Stay inside the current packages. Split code by responsibility as it changes.
Use one native implementation each for evaluation, comparison and ranking.
Python owns orchestration, model calls and the CLI. Keep independent exhaustive
and alternative algorithms in tests or temporary study code.

| Repository path | Responsibility |
| --- | --- |
| `crates/oeis-core/src/catalog.rs`, `matching.rs`, `score.rs` | Visible and verifier views, exact shared probe engine, coverage and new evidence bands. Factor streaming and recipient state out of monolithic window reads. |
| `crates/oeis-core/src/runtime.rs`, `shared_execution.rs`, `tested_cache.rs`, `workers/`, `binding.rs` | Versioned execution table, pooled guest, budgeted slices, checksummed handoffs and native worker messages. |
| `crates/oeis-core/src/simplify/`, `comparison.rs`, `lowering.rs`, `fit/`, `grammar.rs` | Proved rewrites, complete differential checks, solver and coordinated edit experiments. Keep the guest ABI and legal writer space. |
| `crates/oeis-core/src/donors.rs`, `retained.rs`, `training_seal.rs` | Structural postings, dependencies, membership projection, efficient state and recovery verification. |
| `src/oeis_learn/run.py`, `workers.py`, `native_workers.py`, `matching.py`, `handoffs.py`, `qualification.py`, `tested.py` | Replace dual admission with one coordinator, visible-only correction, continuation scheduling, verdict validation, storage and backpressure. |
| `src/oeis_learn/state.py`, `archive_reader.py`, `compact.py`, `evidence.py`, `training_snapshot.py` | One-way importer, current versus historical evidence, review cursors, consistent publication and restore. |
| `src/oeis_learn/learning.py`, `encoder.py`, `writer.py`, `attribution.py`, `novelty.py`, `rewrite*.py` | Version-coherent scoring with existing weights, held-out loss weight, sampling, ancestry, rewrite and training use. |
| `src/oeis_learn/cli.py`, `listing.py`, `timing.py`, `discovery_windows.py`, `scripts/run-hip.sh`, `scripts/monitor-progress.py`, `scripts/profile*.py` | Related and review commands, operational settings, monitoring, benchmark comparison, profile summaries and recovery. |
| `crates/oeis-core/tests/`, `tests/fixtures/`, `tests/`, `README.md` | Shared regressions, oracle, replay, crash fixtures, supported operator workflow and retirement checks. |

## Implementation sequence

These increments describe execution order and exit evidence. They do not
authorize implementation. Estimates are engineering days for one contributor,
including local testing. They exclude optional device time and waiting for
review. Evidence can change the implementation within a step.

| Increment | Independent deliverable and exit evidence | Scope | Days |
| --- | --- | --- | ---: |
| A. Exact visible engine | Build a brute-force oracle and frozen panel first. Reconcile export gaps. Compare typed sorted ranges, adaptive postings and batch controls. Reproduce the archived and synthetic match lists, distinguish unavailable prompts and validate probe costs. | US1, FR-001–005, 022, SC-001–003 | 4–6 |
| B. Expensive disjoint groups | Test the rejection-only proof behind an independent checker. Stress all layouts, unsupported loops and extreme indices. Price partial failures, spills, unique cold work and duplicates with the filter on and off. Select a safe base even if the proof experiment loses. | US1–2, FR-002–005, 008–009, SC-001–003, 008 | 3–6 |
| C. Full joint verification | Stream and authenticate full sources, remove total-window limits, merge demands, calibrate escalating fuel, publish exact per-recipient results in fixtures. Locate the five late failures. Cover source, identity and budget incompatibilities. | US1–2, FR-003, 006–011, SC-001–003 | 5–8 |
| D. Durable production workflow | Connect all fit routes to the new evaluator. Implement fair scheduling, compact work and single publication. Compare worker ownership, caches and sustained finite drain. Crash, replay and vary worker counts. Prove score and training-use isolation before enabling admission. | US1–2, FR-001–011, 021–024, SC-001–003, 008–010 | 5–8 |
| E. Archive activation and review | Rebuild active views from all bindings, preview a stopped-save migration and prove rollback. Exercise finite and opt-in ongoing review, catalog changes, stale results and concurrent training. Update monitoring, listing and profile schemas alongside publication. | US3, FR-011–014, 021–023, SC-004, 009 | 5–8 |
| F. Safe simplification | Survey and implement promising rules individually. Replay historical failures, run seeded and full-window changed-pair comparisons, exercise withdrawal and original restoration. Reuse review to re-simplify and requalify. Apply the [reviewed guard](rewrites.md#follow-up-decision-before-convergence) to both training and maintenance. Distinguish semantic errors from fuel losses and recoveries. | US6, FR-015–016, SC-003, 005 | 3–6 |
| G. Structural and learned discovery | Deliver deterministic CLI reference, separate signals, explanations, stale-version tests, then live shortlist, typed transfer and independent rediscovery replay. Include missing donors and negative controls. | US4, FR-017–019, SC-006–007 | 5–8 |
| H. Allocation and system comparisons | Isolate draw, stateful and coordinated edit effects. Price alternative fits, normalization, retained memory, checkpointing and sampling balance. Compare combined candidates with common coverage. Document selections, including negative results. | US5, FR-019–022, SC-007–008 | 3–6 |
| I. Cutover and retirement | Rehearse end-to-end local import, resume, rollback, clean stop, profile and configuration. Delete superseded modes, readers, flags, prototypes, fixtures and temporary collection code after preserving reproducibility. Run CPU suites, assess remaining device questions, review behavior and publish operator guidance. | All, FR-021–025, SC-008–010 | 3–5 |

**Allow 36–61 engineering days.** The main uncertainty is how
many difficult obligations remain at real arrival rates and how much old
evidence can be reused. Treat A–D as the first integration milestone.
Document outstanding capacity risk after D. Keep E's migration separate
from activation on a real save. F and offline G can use validated fixtures
while E is being completed. Reassess search after the new coverage and solver
mix are measurable. Preserve one production path per responsibility at exit.

## Decisions before tasks

1. **Cost of universal coverage.** Recommend exact full coverage, slowing
   intake under pressure, with a conditional experiment on arithmetic
   exclusion. The lower-risk alternative keeps only direct calls and may
   leave many more long-index obligations unresolved. No silent cutoff.
2. **Migration and review.** Recommend activating only independently proven
   membership, with an opt-in background catch-up after preview. Pre-draining
   the affected entries before switching trades a delay for steadier training
   coverage. Both preserve old evidence and require complete current proof.
3. **Learned discovery.** Recommend exhaustive search for offline inspection
   and a measured, version-coherent shortlist in training. Compare lost
   recall with current-model compute. Do not keep stale scoring across updates.
4. **Allocation and credit.** Recommend smaller mature independent draws,
   more stateful and coordinated edits as isolated experiments, and retaining
   continuous weight behind the full-source gate. Review effective sampling
   balance and changed solver assignments before adopting a live default.

Plan for **zero dedicated HIP runs**. If a device-specific decision survives,
use the [single combined replay protocol](contracts/validation.md#evidence-lifecycle-and-hip)
and one compact upload. Observe long-run yield in regular training. No task
list or trial is authorized by this plan.

## Training after a rewrite veto

Following the second system capture, use the existing ledger and check pool
to finish remaining diagnostic work once the original is inevitable. Reserve
service across classes. Reuse the original lease identity, membership pages
and comparison cursor through save and restart. Only fresh universal execution
of the selected binding can publish a verdict. Apply the same quarantine to
late evidence. Track first optimizer consumption separately from repeated
draws. Compare matched work on CPU before another workstation decision.
