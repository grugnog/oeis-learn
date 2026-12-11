# Implementation plan for simplifying and requalifying OEIS discoveries

**Branch** `003-requalify-discoveries-spec` · **Date** 2026-12-07 · **Feature** [Simplify and requalify OEIS discoveries](spec.md)

## Summary

Use the existing legacy corpus for both search and verification. Preserve the visible search prompt, then qualify frozen programs against consecutively available published pairs through the first failure, verified source end or 10,001 executions. Record the band and stopping reason separately. An A055642 shortcut with 100 matches and a wrong answer at index 100 remains available for correction. An eligible program reaching an authenticated end after the same 100 matches can enter training.

Run one typed simplifier and qualification path for live discoveries and the archive rebuild. Compare a changed executable to its original independently of its catalog verdict. Give each eligible canonical template one place per entry in the donor and training pools. Repeated fitting, visible execution and frozen audits can recover prior results on an exact-context hit. Independent random proposals keep their ordinary distribution by default.

## Decision after the generation 105 rebuild

Retain typed simplification, frozen original-to-rewrite comparison and indexed catalog qualification for live discoveries and archive rebuilds. If the comparison rejects a rewrite or is inconclusive, qualify the original. Generation 105 illustrates why the catalog check matters. All 406 historical A055642 passes and all 19 A004925 passes replayed as partial matches under the corrected check. None qualified for positive training or verified donor use.

Both proposal policies used this same implementation. Their one-hour trial tested the effect of redrawing repeated proposals. Each arm had an unfinished fit at cutoff, and the fitting workloads differed. Keep observe as the default and redraw as an opt-in experiment. [Workstation results](tasks.md#t069-workstation-acceptance--source-generation-105)

The [clean-state conversion plan](clean-state-plan.md) specifies format 6, its historical archive, and migration from this publication. The operator chose to continue the generation-105 learner from its requalified generation-1 checkpoint, including optimizer state and valid search progress. Subsequent training uses the eligible selected programs.

## Technical context

| Area | Design choice |
|---|---|
| Runtime and dependencies | Rust 2021 with the locked Wasmtime, Dashu, Z3 and PyO3 stack for the hot path. Python 3.12+ coordinates workers, SQLite archive state and PyTorch training. Use the existing Wasm bigint guest. |
| Storage and inputs | Read the local pinned snapshot, inventory, indexed projections, and original b-files. Keep source generation membership, original programs, fitted literals, guest assets, rules and checkpoint provenance. Use a separate SQLite-backed rebuild journal and destination state. |
| Execution budget | Check up to 10,001 published pairs per candidate, each at most once per catalog audit. A rewrite has a separate budget of up to 10,001 distinct comparison inputs. Charge fuel and memory per execution. Hashing an original may require reading beyond the execution cutoff. |
| Throughput | Reuse prepared modules and authenticated windows within bounded memory. Use memory-bounded native hash lookups for deterministic fits and visible outputs. Use an indexed, collision-verified durable lookup for frozen audits. Record tests avoided and lookups per second at two history sizes. |
| Deployment and tests | Linux command-line application. Cargo tests cover typed rewrites, limits and numeric execution. CPU pytest and the installed-wheel smoke check exercise the public entry points. The workstation supplies migration counts and representative throughput for its actual archive. |

## Constitution check

The gates were checked against the [draft constitution](../../.specify/memory/constitution.md) before research and again against the proposed design.

| Gate | Before research | After design |
|---|---|---|
| I. Learn legal program structures | Keep constants fitted from the visible prompt and train on legal templates. | Check the canonical target with the writer vocabulary, retain its slot map and require renewed comparison for a new binding where appropriate. |
| II. Preserve exact values and original indices | Keep the existing split, arbitrary-precision values and pinned source. | Both admission and replay identify source, executable, rules and policy. Preserve gaps and negative indices. Only published pairs earn catalog credit. |
| III. Weight independent evidence | A known failed prefix can support a visible correction attempt. | Gate learning and verified donors on completed eligible coverage and held-out support. Sample entries first. For an eligible representative, weight `h` held-out matches by `h / (h + 80)`. Threshold diagnostics and hidden failures stay outside proposal decisions. |
| IV. Spend workstation time on discovery | Keep frequent operations native and preserve a reproducible search baseline. | Stop executions at the first failed pair; cache deterministic work and measure both hits and misses. Stochastic draws remain observable. Compare the optional redraw trial under matched budgets. |
| V. Resume from complete saves | Keep a stable source generation and its archived guest, execution rules and membership. | Journal each original, retry interruptions, and publish a reopenable destination from completed records. Keep earlier checkpoint learning traceable. |
| Simplification evidence and policy trials | Compare frozen behaviors independently; measure the effect of changing proposal selection. | Replay the first rewrite disagreement; report resource improvements separately. Run the redraw experiment from equivalent starting checkpoints and compare verified yield and diversity. |

**Gate result.** All gates pass at both reviews. The design requires no exception.

## Project structure

| Existing area | Planned change |
|---|---|
| `crates/oeis-core/src/catalog.rs`, `runtime.rs`, `score.rs`, `binding.rs` | Preserve the historical split and replay path. Add authenticated ordered qualification and single-index execution over a prepared program. Keep the visible matching index independent of hidden data. |
| `crates/oeis-core/src/language.rs`, `grammar.rs`, `lowering.rs` | Add a sibling typed rewrite module operating on parsed programs, with named rules, liveness analysis, slot maps and fixed-point tests. Lower and compare the final bindings through the ordinary runtime. |
| `src/oeis_learn/workers.py`, `run.py` and native fitting/checking bindings | Keep existing worker lanes, deadlines and per-attempt attribution. Share the reviewed admission path between ordinary and cross-target checks. Add visible-stage reuse and an exact-context durable audit lookup. |
| `src/oeis_learn/state.py`, `learning.py`, `cli.py`; `scripts/` | Store audit records and canonical representatives separately. Expose the side-by-side rebuild through `oeis-learn requalify` and a thin `scripts/requalify.py` entry point, using the same handler. Extend status/replay and add the trial report. Preserve existing historical evidence validation. |
| `crates/oeis-core/tests/`, `tests/` | Exercise native rule families and use the ordinary Python CLI, workers, archive and learner for integration. Exercise the installed package outside the checkout. |

## Design and delivery order

1. **Establish the qualification boundary (FR-001–005).** Freeze the prompt using the historical split. Use a projection only while it proves the next published pairs, then authenticate the original and check overlapping values. Run the frozen executable once per index. Keep exact counts, failure and eligibility searchable even for candidates below 20 matches. Derive the threshold and plateau count from the grounded decision and visible targets for reporting.
2. **Develop rewrite rules independently (FR-006–010).** Apply named rules bottom-up in deterministic order until stable. Preserve possible errors, loop-carried values and observable final counter writes. Order commutative operands deterministically and compact live registers and slots after pruning. Exercise each rule in isolation and validate combined idempotence. If frozen bytes, literals and rules are identical, record identity as the comparison evidence. Otherwise run paired executions on the deterministic input set. A failed or inconclusive comparison sends the original forward to qualification.
3. **Add exact-context reuse at stage boundaries (FR-012, FR-015).** This can proceed alongside the rewrite work once the identities are fixed. Key visible fitting on canonical input structure, ordered selected examples and fitting policy/limits. Cache visible program outputs independently from subsequent cross-target probe routing. A frozen-audit key adds the authenticated entry and source revision, guest, executable, literal table, limits and policy. A comparison key also covers both bound programs, input selection and rewrite rules. Index by a fingerprint and compare the full identity on a hit. Bound per-worker history by count and memory. Publish complete reusable results atomically; allow interrupted and source-conflicted attempts to run again. A hit still goes through the normal attribution and representative selection.
4. **Integrate live storage, then rebuild (FR-005, FR-011–012).** After both native contracts are stable, use them for ordinary and cross-target admissions. Pin the selected source generation and checkpoint before scanning. Journal every input, including aliases, rejections and unresolved rows. Choose representatives after checking distinct frozen behaviors. Publish the complete destination atomically and validate its evidence, training membership, donors, visible parents and legacy replay on reopen.
5. **Evaluate proposal selection and retire obsolete paths (FR-013–014, FR-016).** Apply novelty checks only to independent draws and only with pre-fit-safe normalization. Observe repeats by default. An opt-in trial gets up to three extra draws at the same size budget and falls back to its original draw. After migration, trace remaining callers of the old admission and normalization entry points, remove unused paths, and exercise archived short/full replay under the recorded guest and rules.

## Validation and handoff

| Evidence to obtain during implementation | Acceptance criteria |
|---|---|
| Both pinned originals, band boundaries, sparse inputs and missing original | SC-001–002. A055642 matches 100 of 101 executed pairs; A004925 matches 123 of 124. The two reference programs match all 10,001. A genuine source end and a wrong answer can earn the same band with different eligibility. |
| Per-rule, combined and differential fixtures | SC-003. Preserve eager invalid casts and live loop counters. Reject a rewrite first diverging at 500 even if catalog qualification stopped at 123. Distinguish shared exhaustion, equal language errors and a resource improvement. |
| Clean, interrupted and resumed rebuilds | SC-004–005. Account for every original, compare representative and provenance decisions, and replay both archive generations. On the reported 391-program A055642 input, report actual reductions and band counts. |
| Baseline and opt-in proposals | SC-006. Reproduce baseline draws, admit distinct templates with colliding fingerprints and bound duplicate-only retries. Measure verified entries per active hour and diversity at comparable fitting cost. |
| Positive/negative hits, cold misses, concurrent writes, restart and cleanup | SC-007–008. Avoid duplicate fitting, executions and training. Force collisions, change one identity field at a time, restore a missing source, and compare lookup work and throughput at 10,000 and 100,000 signatures. Run historical replay and both current admission paths. |

The [research decisions](research.md) document the alternatives considered. The [data model](data-model.md), [operator contract](contracts/operator.md) and [validation guide](quickstart.md) define the inputs, outcomes and checks for the next phase.
