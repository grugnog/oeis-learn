---
description: "Implementation tasks for reliable simplification, faster training and better discovery analysis"
---

# Tasks — Reliable simplification, faster training and better discovery analysis

**Spec 004** · [Plan](plan.md) · [Stories and requirements](spec.md) · [Research](research.md) · [Data model](data-model.md) · [Operator contract](contracts/operator.md) · [Measurements](contracts/measurements.md) · [Quickstart](quickstart.md)

Start with **T001–T021** for the first CPU release candidate. This covers measurement,
replay and safer rewrites at full coverage. Keep later experiments separate from that
release. Use the [independent release checks](spec.md#independent-releases) for each
candidate. No task authorizes reduced production checking or a live switch.

**Completion.** The [stopped build](workstation-results.md#stopped-maintenance-review)
and [T233 switch](workstation-results.md#t233--approved-selection) passed.
The [T234 cleanup](workstation-results.md#hip-cleanup-return) recovered G3
after removing every approved item and reclaimed 616.17 GiB net. Training
can [resume](quickstart.md#resume-the-selected-installation). The
[final checks](results.md#t238--final-checks) passed for the single supported workflow.

## Where specialist experience matters

If specialist time is limited, prioritize **T019–T024** for rewrite correctness and
**T039–T045 with T051–T054** for safe migration and recovery. Involve those reviewers
when designing the adversarial tests in T011–T012, T032–T033 and T047. A mistake
in either area can pass ordinary success cases.

Keep each range below with one implementer where practical. Tests, evidence checks
and documentation can proceed separately where the dependency table allows.

| Phase | Specialist tasks | Experience and main risk |
| --- | --- | --- |
| 2 · Baseline | T007–T009 | Trainer state and counters. Counting a retry twice changes the apparent discovery rate. |
| 3 · US1 | T016–T021, T022–T025, T026–T029 | Rust compiler transformations, WASM resource limits and experiment design. Equal mathematical outputs can have different execution costs. |
| 4 · US2 | T034–T043, T044–T045 | SQLite snapshots, provenance, concurrency and cutover. A correct rebuild can still lose newer learning. |
| 5 · US3 | T050–T054, T055–T056, T057–T059 | Crash recovery, storage measurement and HIP integration. Validation must cover the bytes used and preserve the predecessor. |
| 6 · US4 | T064–T067, T068–T070 | Native execution, scheduling and performance analysis. Shared work must preserve each recipient's stopping point and credit. |
| 7 · US5 | T074–T077, T079–T080 | Reversible coding, query semantics and predictive evaluation. One audit must support every displayed claim. |
| 8 · US6 | T083–T087 | PyTorch feature isolation and paired statistics. Exposure gaps and stale caches can invalidate a result. |
| 9 · Release | T091–T093 | Integration and operational judgment. Validate on copies and review evidence before any maintenance decision. |

## Format and paths

Use `Tnnn`, optional `[P]` and a story label within story phases. `[P]` marks
independent work in the same group once its prerequisites are met. Paths start at
the repository root. Create named test and assessment files where absent. Keep large
inputs and run outputs outside Git. Use the existing Cargo, pytest and handoff tools.

Write the requested tests first. Show that new cases expose the missing behavior and
keep existing passing cases as controls. A checkpoint needs the named evidence.
Record an open result and its missing input if a study cannot conclude. For conditional
work, record the trigger and decision even when no change is justified.

## Phase 1 — Setup

**Purpose.** Establish the code and evidence baseline without interrupting training.

- [X] T001 [P] Follow sections 1–2 of `specs/004-harden-discovery/quickstart.md` on CPU. Record the checkout, toolchain, installed guest digest and focused test results. Separate existing warnings from new failures.
- [X] T002 [P] Match the repacked parts and v4 review to `specs/004-harden-discovery/research.md`. Reuse the G52 receipts, identify available catalog windows, model and history coverage, and list only gaps that affect a decision.

**Checkpoint.** Distinguish model-only evidence, authenticated terms and a restorable
save. Keep an unavailable host-only measurement out of the CPU prerequisites.

## Phase 2 — Foundational measurements

**Purpose.** Give every story a common CPU baseline and a way to report evidence.
Complete this phase before starting the story phases. Covers FR-001–006, FR-028 and the
historical part of study 9.

### Tests and local inputs

- [X] T003 [P] Add inventory and window contract tests in `tests/test_discovery_study.py` for a mismatched part, stale model, missing optional data, zero denominators, counter resets, mixed settings and a saved window overlapping the live tail.
- [X] T004 [P] Extend `tests/test_strategy_attribution.py` and `tests/test_search.py` with a short first solve, promotion, repeat, retry, conversion and restart. Perturb only hidden terms and compare visible decisions, independent draws and edit mix.
- [X] T005 Implement small shared JSONL panel and `result.json` helpers in `assessment/study.py` for the [measurement contract](contracts/measurements.md#inputs-and-results). Validate scope, seeds and disjoint output roots. [data-model.md](data-model.md#identity-and-ownership) defines `Study observation.Run or fixture identity`, `Study observation.version`, `Study observation.workload`, `Study observation.arm`, `Study observation.repeat`, `Study observation.settings`.
- [X] T006 Add `inventory` to `scripts/discovery-study.py` using `assessment/collector.py`. Check part hashes, history keys, model publication and tensor digest, distinguish invalid evidence from unavailable inputs, and record commands and usable subsets. [data-model.md](data-model.md#identity-and-ownership) defines `Publication.Run ID`, `Publication.completed generation`, `Publication.bundle SHA-256`, `Publication.model version`, `Publication.code and catalog revisions`.

### Specialist work — First qualifications and timing

- [X] T007 Persist first eligible events through save, restart and conversion in `src/oeis_learn/state.py` and `src/oeis_learn/attribution.py`. Preserve legacy counters and distinguish promotions, repeated solutions and requalification by tier, route and source, including unknown attribution.
- [X] T008 Add rolling and saved endpoints to `src/oeis_learn/run.py` and `scripts/monitor-progress.py`. Separate submitted proposals, optimizer updates, active time, elapsed time and save stalls. Start a distinct clock period where historical timing is absent.
- [X] T009 Implement `windows` in `scripts/discovery-study.py` and `assessment/study.py`. Reconcile saved and live intervals independently. Apply the [paired timing rules](contracts/measurements.md#timing-and-acceptance) to later comparisons and report raw denominators, ranges and missing evidence. [data-model.md](data-model.md#identity-and-ownership) defines `Study observation.clocks`, `Study observation.counts`, `Study observation.costs`, `Study observation.coverage`, `Study observation.reason for missing data`.

### Baseline check

- [X] T010 Run the window fixture and available G34–52 evidence through `scripts/discovery-study.py`. Verify SC-008 including 706 first IDs, ten short solves and the three normalized rates. Freeze settings, workloads and margins before trial runs.

**Checkpoint.** Each study can reuse the same small result format. Compare performance
on matched work. Keep first qualifications visible without a fixed discovery quota.

## Phase 3 — US1 · Trust a shorter program (P1)

**Goal.** Reproduce each historical loss, protect new admissions and measure the value
of further simplification. Covers FR-007–014 and the execution reuse in FR-016, studies 1, 2 and 4.

**Independent test.** Run the [quickstart replay](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#reconcile-replay-and-measure-on-cpu)
and `cargo test --locked -p oeis-core --test simplification --test comparison`.
Reproduce the first differences, reject both A000004 replacements and verify each original over 1,001 published terms. A mismatch at 123 must leave
comparison free to find a difference at 500. Keep the historical single-index replay
and the complete authenticated check separate.

### Tests for US1

- [X] T011 [P] [US1] Extend `crates/oeis-core/tests/simplification.rs` with seeded legal structures, changed bindings, isolated, all-except-one and combined rule runs. Cover the FR-008 matrix, grammar round-trip, slot remapping and second-pass stability.
- [X] T012 [P] [US1] Add boundary cases to `crates/oeis-core/tests/comparison.rs` and `crates/oeis-core/tests/qualification.rs` for signed gaps, finite domains, shared errors, recoveries followed by losses, dual fuel or memory exhaustion, and independent stop conditions.
- [X] T013 [P] [US1] Test `replay` in `tests/test_rewrite_study.py` with altered guest bytes, repeated events, absent history and biased samples. Check per-era counts and a trace back to each original.
- [X] T014 [P] [US1] Test full coverage in `tests/test_comparison_rates.py` for new, changed and untrusted rules, combinations, refits and known failures. Include zero material benefit and missing trust as independent reasons to keep 100%.
- [X] T015 [P] [US1] Extend `tests/test_requalification.py` and `tests/test_tested_cache.py` to compare live and offline selections, force key collisions, distinguish deterministic exhaustion from interruption and check replay under historical policies.

### Specialist work — Historical replay and safe admission

- [X] T016 [US1] Audit every family against FR-008 in `crates/oeis-core/src/simplify/mod.rs`. Document moved or removed evaluations, guard scope and interactions. Version the ordered switches and retain actual traces and slot maps. [data-model.md](data-model.md#identity-and-ownership) defines `Rewrite attempt.Original and proposal references`, `Rewrite attempt.rule version`, `Rewrite attempt.ordered enabled rules`, `Rewrite attempt.actual trace`, `Rewrite attempt.guard and binding scope`, `Rewrite attempt.slot map`.
- [X] T017 [US1] Validate and regenerate both bound packages for replay in `assessment/rewrite_study.py` using `crates/oeis-core/src/binding.rs`. Check equality to archived packages and the path-matched G52 guest digest before execution. [data-model.md](data-model.md#identity-and-ownership) defines `Bound program.Canonical writer structure`, `Bound program.ordered assignment and rule`, `Bound program.verified WASM`, `Bound program.literals`, `Bound program.guest digest and limits`, `Bound program.target tokens including EOS`.
- [X] T018 [US1] Wire `replay` into `scripts/discovery-study.py`. Join audit and history keys, replay recorded differences before trying new rules, and separate converted and live events, pairs, IDs, worker failures and catalog failures. Minimize every reproducible defect into the T011–T012 suites with its source key.
- [X] T019 [US1] Update `crates/oeis-core/src/catalog.rs`, `crates/oeis-core/src/comparison.rs` and `src/oeis_learn/rewrite.py` to implement the [comparison decision order](data-model.md#decision-order) and FR-010 domain rules. Retain earlier attempts and first differences. [data-model.md](data-model.md#identity-and-ownership) defines `Rewrite attempt.comparison context`, `Rewrite attempt.coverage decision`, `Rewrite attempt.result`, `Rewrite attempt.prior attempt`.
- [X] T020 [US1] Route both live and rebuild selections through independent qualification in `src/oeis_learn/rewrite.py`, `src/oeis_learn/qualification.py` and `src/oeis_learn/workers.py`. Exercise original fallback, verified end, cap and incomplete sources. [data-model.md](data-model.md#identity-and-ownership) defines `Qualification audit.Selected program`, `Qualification audit.prompt`, `Qualification audit.entry`, `Qualification audit.catalog`, `Qualification audit.authenticated source`, `Qualification audit.ordered checked indices`.
- [X] T021 [US1] Fix or disable exposed rules in `crates/oeis-core/src/simplify/arithmetic.rs`, `crates/oeis-core/src/simplify/locals.rs` and `crates/oeis-core/src/simplify/mod.rs`. Recheck guards on refit, require full comparison for residual risks and replay SC-001–002 plus the full-rate cases of SC-003. Include A096053 and the positive recoveries.

**MVP checkpoint.** Require a safe disposition for each known class, 574 historical
rejections over 494 pairs and 277 IDs, and zero unexplained differences on evaluation
and held-back programs. Keep production at 100%. Do not wait for rate trials to release
a verified safety fix.

### Specialist work — Successive compiler experiments

- [X] T022 [US1] First add the `round` contract cases in `tests/test_rewrite_study.py` for merged examples and successive low-gain rounds versus independent probes. Implement switchable backward liveness for stores and loops in `crates/oeis-core/src/simplify/locals.rs`. Iterate loop edges to stability and challenge bound evaluation, zero iterations, carried values, counter reset and post-loop reads.
- [X] T023 [US1] Test empty branches and loops, then typed default substitution as separate switches in `crates/oeis-core/src/simplify/branches.rs` and `crates/oeis-core/src/simplify/locals.rs`. Intersect incoming proofs and invalidate them on possible writes.
- [X] T024 [US1] Implement the isolated literal control 0/1 fold in `crates/oeis-core/src/simplify/casts.rs`. Compare literal loading cost and eager versus lazy evaluation, then repeat the combination and binding tests.
- [X] T025 [US1] Add `round` to `scripts/discovery-study.py` and `assessment/rewrite_study.py`. Rank surviving patterns and test T022–T024 one switch at a time against successive accepted baselines. Regroup winners, replay observed draws including EOS, label proxy weights, measure costs and eligibility changes, and apply study 2's held-back and stopping rules.

### Specialist work — Exact execution reuse and risk

- [X] T026 [US1] Share prepared work across comparison and qualification in `crates/oeis-core/src/runtime.rs`, `crates/oeis-core/src/binding.rs`, `crates/oeis-core/src/comparison.rs` and `crates/oeis-core/src/score.rs`. Use bounded worker-local reuse, fresh limits on misses and independent cursors. Compare optimized hits and misses with uncached execution. [data-model.md](data-model.md#reuse-boundaries) defines `Single execution.Bound program and ordered literals`, `Single execution.guest`, `Single execution.rules`, `Single execution.runtime semantics`, `Single execution.fuel and memory`, `Single execution.one signed index`.
- [X] T027 [US1] First add `tests/test_comparison_rates.py` cases for cached rejection at 0%, reversed arm order, restart, worker reordering and an injected fault affecting unchecked donors. Implement the copy-only `rates` trial in `assessment/comparison_rates.py` and `scripts/discovery-study.py`. Honor exact prior evidence and mandatory classes before deterministic whole-pair selection. Verify all five rates against the full reference with private cache writes and unchanged search randomness. [data-model.md](data-model.md#reuse-boundaries) defines `Pair comparison.Both ordered sides with bindings and execution dependencies`, `Pair comparison.simplifier version and ordered rules`, `Pair comparison.comparison policy`, `Pair comparison.authenticated input source`, `Pair comparison.domain`, `Pair comparison.ordered index list`, `Pair comparison.published/supplemental boundary`.
- [X] T028 [US1] Exercise withdrawal in `src/oeis_learn/rewrite.py`, `src/oeis_learn/state.py` and `src/oeis_learn/rebuild.py`. On contrary evidence restore full checking, disable implicated rules, trace affected attempts by version, withhold suspect examples and donors, and requalify originals without erasing prior learning.
- [X] T029 [US1] Run study 4 in `assessment/comparison_rates.py` after T026–T028. Separate actual mandatory coverage, hypothetical trusted rules and historical risk without hindsight. Report residual cost, paired end-to-end gains, missed defects, eligible exposures and detection delays including never detected. Record the FR-013 decision boundary.

**Checkpoint.** Each optimization has its own keep, change, defer or open result.
An unchecked selection earns no comparison evidence. Any future production exception
needs the [maintainer's recorded decision](../../.specify/memory/constitution.md#evidence-for-a-simplified-program).

## Phase 4 — US2 · Recheck past discoveries without rebuilding for every idea (P1)

**Goal.** Inspect a pin, try a bounded change, then reconcile a resumable destination
with an advancing source. Covers FR-015–018 and FR-030, study 3.

**Independent test.** Run `python -m pytest -q tests/test_requalification.py tests/test_rebuild_cli.py tests/test_rebuild_inventory_scale.py tests/test_rebuild_advance.py`.
Check all four dispositions in SC-004, then advance G1 to G3 and compare every logical
record and the next learner update with the exhaustive G3 control.

### Tests for US2

- [X] T030 [P] [US2] Add CLI cases in `tests/test_rebuild_cli.py` for inventory, seeded sample, explicit history roots, separate clean output, incompatible resumes, repeated advances, exit status and safe diagnostics under the [operator contract](contracts/operator.md#inspect-or-build-a-separate-clean-destination).
- [X] T031 [P] [US2] Extend `tests/test_rebuild_inventory_scale.py` for bundle rotation and WAL activity, a second conversion, remounted earlier history, a cycle, broken keys and a later duplicate of A000982. Measure peak allocations under bounded batches.
- [X] T032 [P] [US2] Add the four-input retry fixture to `tests/test_requalification.py`. Compare selective and exhaustive outcomes after partial repair, lost workers, new rule applicability, equal proposals with different originals, changed reuse inputs, forced collisions and a disk-full resume.
- [X] T033 [P] [US2] Build the advancing G1–G3 fixture in `tests/test_rebuild_advance.py`. Include a stronger binding, repaired earlier evidence, interruption between intervals and the four independent SC-014 refusal cases. Exercise the switch only with disposable launch paths.

### Specialist work — Provenance and selective evaluation

- [X] T034 [US2] Extend `src/oeis_learn/archive_reader.py` and `src/oeis_learn/rebuild.py` to hold the matching bundle while taking a WAL-aware committed snapshot. Retry rotation races, release the live read promptly and preflight paths, space and ownership. [data-model.md](data-model.md#identity-and-ownership) defines `Publication.membership and qualification digests`, `Publication.conversion origin`, `Publication.prior publication reference`.
- [X] T035 [US2] Resolve conversion receipts recursively in `src/oeis_learn/rebuild_inventory.py` and `src/oeis_learn/clean_state.py`. Preserve stable chronological enumeration through repeated conversion and reject cycles. [data-model.md](data-model.md#identity-and-ownership) defines `Original.Source run`, `Original.original generation`, `Original.stable original audit or legacy input ID`, `Original.entry`.
- [X] T036 [US2] Authenticate the original payload from embedded, current, converted or relocated earlier history in `src/oeis_learn/rebuild.py` and `scripts/hip-history.sh`. Distinguish busy, missing and corrupt references. Verify A000982 from G3 across 3,001 inputs after remount. [data-model.md](data-model.md#identity-and-ownership) defines `Original.ordered visible prompt`, `Original.structure`, `Original.assignment`, `Original.execution rule`, `Original.prior history key`, `Original.chronological ordinal`.
- [X] T037 [US2] Preserve exhaustive evaluation as an independent control in `src/oeis_learn/rebuild.py`. Add selective normalization over originals, checking new rules even when absent from earlier traces. Confirm fit keys and isolate conflicting hits in `src/oeis_learn/tested.py` and `crates/oeis-core/src/tested_cache.rs`. [data-model.md](data-model.md#reuse-boundaries) defines `Fit.Structure`, `Fit.visible request including original indices`, `Fit.ordered selected positions and pairs`, `Fit.solver settings`, `Fit.build`, `Fit.limits`.
- [X] T038 [US2] Validate comparison, qualification and extension reuse independently in `src/oeis_learn/rewrite.py`, `src/oeis_learn/qualification.py` and `src/oeis_learn/tested.py`. Compare complete keys after hashing and repeat every check whose validity is uncertain. [data-model.md](data-model.md#reuse-boundaries) defines `Catalog audit.Selected bound program and execution dependencies`, `Catalog audit.entry`, `Catalog audit.visible split`, `Catalog audit.revision`, `Catalog audit.authenticated source content`, `Catalog audit.qualifying window`, `Catalog audit.index order`, `Catalog audit.qualification policy`. [data-model.md](data-model.md#reuse-boundaries) defines `Extension.Catalog context`, `Extension.next-index policy`, `Extension.next valid index`.
- [X] T039 [US2] Extend the journal and `save_evaluation` in `src/oeis_learn/rebuild.py`. Commit ordered batches and progress atomically, distinguish pending comparison from unresolved qualification, and append retry evidence without recounting originals. [data-model.md](data-model.md#identity-and-ownership) defines `Rebuild ledger.Input pin`, `Rebuild ledger.target rules and policies`, `Rebuild ledger.per-origin attempt and selected audit references`, `Rebuild ledger.qualification state`, `Rebuild ledger.comparison retry state`.

### Specialist work — Compact publication and advancing the source

- [X] T040 [US2] Reconcile winners, aliases, partials and fallback groups in `src/oeis_learn/rebuild.py` and `src/oeis_learn/rebuild_inventory.py` using `qualification.preferred`. On a changed selection recompute both affected groups, counts and donors. [data-model.md](data-model.md#identity-and-ownership) defines `Active example.Entry and reusable template`, `Active example.winning audit`, `Active example.preference`. [data-model.md](data-model.md#identity-and-ownership) defines `Rebuild ledger.group and winner`, `Rebuild ledger.stage cursor`, `Rebuild ledger.unresolved reason`.
- [X] T041 [US2] Stream selected results into `src/oeis_learn/compact.py` and seal through `src/oeis_learn/clean_state.py`. Keep attempts and independently replayable origins through another conversion. Reconcile memberships, tags, eligibility and unresolved totals before publication.
- [X] T042 [US2] Implement explicit interval reconciliation in `src/oeis_learn/rebuild.py` and `src/oeis_learn/clean_state.py`. Verify parent receipts or the legacy prefix, include changed evidence and retries, and transfer the [final continuation state](data-model.md#requalification-and-continuation) without dispatching jobs. Check pending work and novelty templates against `src/oeis_learn/run.py`.
- [X] T043 [US2] Expose `--sample`, `--history-root`, `--clean`, `--history` and `--advance-to` in `src/oeis_learn/cli.py`. Keep ordinary resume pinned and the legacy workflow usable. Report remaining work, time, peak extra bytes by volume, retries, failures, resume instructions and rollback location.

### Specialist work — Scaling and safe cutover

- [X] T044 [US2] Extend `scripts/benchmark-clean-state.py` with allocated-space accounting in `assessment/storage_study.py` for study 3. Compare exhaustive, selective and resumed runs over 100, 300 and 1,000 originals at 1, 2 and 4 workers. Test the 600-second complete round on four CPU cores, reporting setup separately. Time all stages, test batching and reuse, include rollback and temporary files, project catch-up versus arrivals and set measured bulk, disk and pause budgets under SC-005.
- [X] T045 [US2] Implement the separate [authorized cutover](contracts/operator.md#live-cutover-is-a-separate-decision) in `src/oeis_learn/clean_state.py`, `scripts/clean-state-canary.py` and `scripts/run-hip.sh`. Lock and repin after quiescence, reconcile the head, validate an update/save/reopen on a clone, then recheck identity and budgets before atomically selecting a launch configuration. Preserve the predecessor and never select the clone.

### Acceptance for US2

- [X] T046 [US2] Execute `tests/test_rebuild_advance.py` and the advancing archive section of `specs/004-harden-discovery/quickstart.md` on CPU. Compare clean, resumed, repeated and selective outputs, withdrawal repair, second conversion, rollback and the next draws and parents. Require unchanged source selection on each failed switch.

**Checkpoint.** SC-004 requires two settled, one pending comparison and two unresolved
on the initial four-input fixture. Repairing only the unresolved inputs permits
publication. SC-014 requires exhaustive equivalence at G3. Leave the live run alone.

## Phase 5 — US3 · Validate, save and resume safely (P1)

**Goal.** Recover a verified training state in one action, bound storage growth and
minimize workstation interventions. Covers FR-001, FR-019–021, FR-028–029, studies 5–6.

**Independent test.** Run `python -m pytest -q tests/test_recovery.py tests/test_clean_state.py tests/test_requalification_handoff.py`.
Damage one component at a time. Recover the latest valid predecessor with the expected
next work or stop before learning. Interrupt the CPU handoff and repeat it once.

### Tests for US3

- [X] T047 [P] [US3] Extend `tests/test_recovery.py` and `tests/test_clean_state.py` with faults at every publication boundary, full disk, stale seals, unchanged-date corruption, mixed saves, missing dependencies, failed activation and no valid predecessor. Compare exact next draws and membership on ordinary and converted saves.
- [X] T048 [P] [US3] Add retention and scaling cases in `tests/test_storage_study.py`. Include a cache miss after eviction, a required sealed file, shared files, temporary WAL growth, concurrent listing, replay and rollback.
- [X] T049 [P] [US3] Extend `tests/test_requalification_handoff.py` with candidate CLI tests for mount isolation, bad image or pin, interrupted timings, repaired input invalidation, resource limits, bounded packaging, legacy mode and zero writes to a simulated live source.

### Specialist work — Recovery correctness and performance

- [X] T050 [US3] Instrument `src/oeis_learn/state.py`, `src/oeis_learn/run.py` and `src/oeis_learn/timing.py`. Capture study 5 stage intervals, actual useful-training pause, first completed update and deferred work on copies before optimization. Keep overlapping time out of totals.
- [X] T051 [US3] Reorder `Archive.publish` and converted sealing in `src/oeis_learn/state.py` and `src/oeis_learn/clean_state.py` around the [publication rules](data-model.md#publication-and-recovery). Preserve the complete predecessor and its history through interruption. Keep optional exports off the critical recovery path.
- [X] T052 [US3] Isolate candidate validation, learner and RNG restoration, archive activation and novelty attachment in `src/oeis_learn/state.py`, `src/oeis_learn/run.py` and `src/oeis_learn/novelty.py`. Postpone pruning and job dispatch, discard failed in-memory attempts and diagnose the failed component before trying the predecessor.
- [X] T053 [US3] Remove repeated serialization, membership joins and decoding across `src/oeis_learn/state.py` and `src/oeis_learn/compact.py`. Verify each shared value on its consistent read, preserve winner and sampling order, and compare activation with the exhaustive path. [data-model.md](data-model.md#identity-and-ownership) defines `Active example.target`, `Active example.weight inputs`, `Active example.shared prompt`, `Active example.origin`, `Active example.stateful witness status`.
- [X] T054 [US3] Measure direct reads with `scripts/benchmark-clean-state.py`. Only if routine startup still misses SC-006, trial the [sealed training view](data-model.md#publication-and-recovery) in `src/oeis_learn/state.py` and `src/oeis_learn/clean_state.py`. Validate consumed and deferred evidence, exercise exhaustive fallback and price extra save work before adoption.

### Specialist work — Storage and retention

- [X] T055 [US3] Reuse the T044 space accounting in `assessment/storage_study.py`. Take two matched inventories, report active state, recomputable tests and irreplaceable history separately, and normalize growth by proposals and retained audits. Reconcile volume deltas and shared extents.
- [X] T056 [US3] Compare compact indexes, lossless compression and bounded eviction on writable SQLite copies in `src/oeis_learn/tested.py` and `scripts/benchmark-clean-state.py`. Compare the best safe layout with optional DuckDB over fixed Parquet, including migration peak, concurrent work, misses, replay and recovery. Preserve historical seals.

### Specialist work — One resumable workstation check

- [X] T057 [US3] Add mutually exclusive `--candidate` mode to `scripts/validate-requalification-hip.sh` and `scripts/validate_requalification_hip.py`. Check image, device, budgets and mounts, capture a verified publication without altering the live lock, and isolate all state, logs and caches under the output root.
- [X] T058 [US3] Extend stage receipts in `scripts/validate_requalification_hip.py` and `scripts/clean-state-canary.py` to cover CPU parity, history, recovery, storage, matched worker trials and generation-independent HIP continuation. Revalidate input and output seals, rerun affected stages and restart interrupted pairs together from equal copies.
- [X] T059 [US3] Enforce wall, arm and space budgets and emit progress, actionable errors, `summary.json` and one bounded `review.zip` from `scripts/validate_requalification_hip.py`. Count manual commands, retries and uploads separately. Keep bulky traces local and defer competing device timings to the same planned idle window.

### Acceptance for US3

- [X] T060 [US3] Run the CPU rehearsal in `tests/test_requalification_handoff.py` with its device shim standing in for `scripts/requalification_hip_fixture.py`. Verify clean recovery, one repeat invocation after interruption, no repeated valid stages, no intermediate upload and an unchanged live source. Leave real timings to the combined candidate run.

**Checkpoint.** Require SC-007 on copies and the CPU portion of SC-013. Report cold,
warm and full verification separately. The under-300-second target requires real
workstation evidence. A simulated device cannot close SC-006.

## Phase 6 — US4 · Find what limits discovery (P1)

**Goal.** Separate repeated checks and queue delays from genuine changes in yield.
Covers FR-005–006 and FR-022–023, studies 7–8 and the throughput part of study 9.

**Independent test.** Run `python -m pytest -q tests/test_cross_target.py tests/test_dispatch_counts.py tests/test_recipient_study.py`.
Replay one fixed stream. A recipient that fails early must leave another free to
continue. Require identical admissions, bounded direct delay and recoverable pending work.

### Tests for US4

- [X] T061 [P] [US4] Extend `tests/test_cross_target.py` with shared indices, different bindings or limits, divergent stops, independent comparison after termination, reserved slots and repeated admissions across restart.
- [X] T062 [P] [US4] Add mixed queues, slow workers, timeouts, lost replies and handler faults to `tests/test_dispatch_counts.py`. Assert ordered scheduling opportunities and separate queue, service and recovery accounting.
- [X] T063 [P] [US4] Define contract tests for `recipients` in `tests/test_recipient_study.py`. Verify fixed inputs, matched queue drain, raw counts, paired ordering, invalid trials, latency limits and the conditional allocation trigger.

### Specialist work — Recipient execution and fairness

- [X] T064 [US4] Capture ordered visible hits, dispatch opportunities, fan-out and skip reasons at `Run.accept_hits` in `src/oeis_learn/run.py`. Implement uncached reference replay and `recipients` in `assessment/recipient_study.py` and `scripts/discovery-study.py`. Establish per-recipient control outcomes before optimization.
- [X] T065 [US4] Extend `src/oeis_learn/handoffs.py`, `src/oeis_learn/workers.py` and `src/oeis_learn/timing.py` with queue age, service, busy worker-seconds, handler delay, deferrals, headroom and separate failure counts by pool. Record split and cap per window, and keep delayed jobs restartable.
- [X] T066 [US4] Integrate the T026 indexed execution primitive for direct and cross admission via `crates/oeis-core/src/binding.rs`, `crates/oeis-core/src/score.rs` and `src/oeis_learn/workers.py`. Stop recipients independently. Preserve direct priority, fairness after eight ordinary assignments, fan-out four, reserved opportunities and cap eight.
- [X] T067 [US4] Run study 7 in `assessment/recipient_study.py`. Reconcile exact outcomes, skips and credit before comparing duplicate work, hits, recipients and gains per check worker-second and direct p95 wait. If overlap is poor, trial bounded grouping of already eligible work and retain the simpler baseline on a tie.

### Specialist work — Allocation and integrated comparison

- [X] T068 [US4] After T067, add matched 2/16/12 and 2/12/16 trials to `assessment/recipient_study.py` and `scripts/validate_requalification_hip.py`. Use solver-heavy, check-heavy and mixed streams, measure through queue drain, and freeze throughput and regression limits before the first timed pair.
- [X] T069 [US4] Evaluate the [study 8 trigger](contracts/measurements.md#studies-58--recovery-storage-and-workers) in `assessment/recipient_study.py`. Only on variable winners and sustained congestion, simulate bounded one-worker increases with cooldown. Charge idle and startup costs, test scale-down only when justified and reject automatic saturation.
- [X] T070 [US4] Surface paired results and failure breakdowns in `scripts/monitor-progress.py` and `scripts/validate_requalification_hip.py`. Exercise the matched arms on CPU, send only device confirmation to the joint run, and record whether a fixed split deserves adoption after SC-008–009.

**Checkpoint.** Decide on a change only after materially higher end-to-end throughput
with preserved work and no guard breach. Keep live settings fixed during research.

## Phase 7 — US5 · Find interesting matches (P2)

**Goal.** Combine filters and compression scores in both listings and show the exact
supporting evidence. Covers FR-003–004, FR-024–026, studies 10 and 12.

**Independent test.** Run `python -m pytest -q tests/test_list_solutions.py tests/test_ranking_study.py`
and `cargo test --locked -p oeis-core --test language`. Match both listings to an independent audit-level join,
including ties and limits. On the supplied extract, 140 aligned long IDs leave only
A184628 and A265081 after excluding `easy` and unknowns.

### Tests for US5

- [X] T071 [P] [US5] Extend `tests/test_list_solutions.py` with combined CLI filters, contradictory keywords, missing metadata, wrong revision, different audits satisfying different predicates, exact threshold ties, saved predictions and unchanged state-only output.
- [X] T072 [P] [US5] Test reversible costs in `crates/oeis-core/tests/language.rs` with nested control, shared slots, large signed constants, EOS, negative zero, invalid encodings and trailing bits.
- [X] T073 [P] [US5] Test the `ranking` study in `tests/test_ranking_study.py` with aligned and misaligned index lists, missing terms, growth controls, residual costs, hidden-suffix substitution and retrospective selection.

### Specialist work — Reversible cost and audit selection

- [X] T074 [US5] Implement the [versioned bit code](contracts/measurements.md#studies-10-and-12--score-and-keyword-coverage) and decoder in `crates/oeis-core/src/grammar.rs` and `crates/oeis-core/src/binding.rs`. Require exact reconstruction of structure and ordered assignment before using a score.
- [X] T075 [US5] Read pinned keyword records and matched terms in `src/oeis_learn/catalog_build.py` and `crates/oeis-core/src/catalog.rs`. Verify source, count and ordered index identity, preserve unknown and conflicting metadata, and compute the magnitude proxy without narrowing large integers.
- [X] T076 [US5] Implement the [audit-level selection](contracts/operator.md#enrich-either-listing) in `src/oeis_learn/listing.py`. Combine filters before reduction, order by unrounded metric and deterministic IDs, limit complete groups last and return the supporting witness. [data-model.md](data-model.md#identity-and-ownership) defines `Qualification audit.exact counts`, `Qualification audit.held-out count`, `Qualification audit.band`, `Qualification audit.eligibility`, `Qualification audit.end/cap flags`, `Qualification audit.first failure`, `Qualification audit.stop reason`, `Qualification audit.optional saved prediction`.
- [X] T077 [US5] Expose enrichment options and validation on both listings in `src/oeis_learn/cli.py` and `src/oeis_learn/listing.py`. Preserve the indexed plain query, bare IDs and saved predictions. Report excluded or unscored reasons separately from machine-readable rows. Exercise the quickstart examples.

### Coverage check

- [X] T078 [US5] Implement `ranking` and study 12 in `scripts/discovery-study.py` and `assessment/ranking_study.py`. Independently join keyword metadata and audit keys. Verify the SC-010 category and tier totals, report unknowns and conflicts and separate extract coverage from the full pinned inventory.

### Specialist work — Interpretation and prediction

- [X] T079 [US5] Compare length-matched prefixes, growth and repetition in `assessment/ranking_study.py`. Price constant, affine and difference baselines with residuals. Account for A083462, A275611, A004947–A004974 and long cases, including missing audits and the 34-term limit on A004947.
- [X] T080 [US5] Implement the independent prediction check in `assessment/ranking_study.py`. Require prefix-only training and selection or frozen forecasts before publication. Perturb hidden suffixes, keep failures and abstentions, estimate uncertainty by independent family and leave lift unmeasured without eligible outcomes.

**Checkpoint.** Release listings on SC-010 and the SC-011 round-trip checks. Do not
count any retrospective full-match selection as a predictive observation.

## Phase 8 — US6 · Understand what the model uses (P3)

**Goal.** Measure reliance at one checkpoint and adaptation across checkpoints
separately. Covers FR-027, studies 9 and 11.

**Independent test.** Run `python -m pytest -q tests/test_encoder_study.py tests/test_exposure.py`.
Repeat a paired CPU panel with intact and masked G52 weights. Only independently
qualified model proposals count. Removing the earlier checkpoint must leave the
reliance result usable and adaptation open.

### Tests for US6

- [X] T081 [P] [US6] Add `encoder` contract and isolation cases to `tests/test_encoder_study.py`. Check model and prompt identity, unchanged fitter inputs, paired budgets and seeds, padding, feature cache misses, token-only success and absence of live writes.
- [X] T082 [P] [US6] Build an exposure fixture in `tests/test_exposure.py` with retained, newly acquired, demonstrably unseen and uncertain families, incomplete pre-conversion records, a later-trained relative and a missing earlier model.

### Specialist work — Frozen-model evaluation

- [X] T083 [US6] Extend the fixed-panel helpers in `assessment/workstation_retention.py` and `assessment/collector.py` for verified CPU publications. Freeze panels, families, proposal budgets, exposure through the later endpoint and matched shortened versus unchanged targets before scoring.
- [X] T084 [US6] Implement offline masks in `assessment/encoder_study.py` using the representations in `src/oeis_learn/encoder.py`. Isolate pooled index, value and delta chunks individually and jointly, signs and sizes, magnitude, differences, residues, valuation embeddings and position, including related combinations.
- [X] T085 [US6] Bypass stale prepared features and encoder memories in `assessment/encoder_study.py` when prompts, masks or models change. Pair `Writer.sample` calls by case and draw with fixed seeds. Keep original visible values for fitting and apply independent qualification under identical limits.
- [X] T086 [US6] Wire `encoder` and `--baseline-model` into `scripts/discovery-study.py`. Run intact and masked G52 on CPU. Report attempts, completions, distinct solved IDs and programs, prefix and teacher-forced accuracy, cost and gaps separately for each cohort.
- [X] T087 [US6] Compare verified endpoints when present in `assessment/encoder_study.py`. Separate retention, acquisition, unseen families and unknown history, resample paired families for 95% intervals and repeat on the second seed panel. Withhold generalization and causality claims beyond the evidence.

### Acceptance for US6

- [X] T088 [US6] Run the SC-011 panel checks in `tests/test_encoder_study.py` and `tests/test_exposure.py`. Account for every mask and budget, including unavailable cells, and confirm that a missing endpoint affects only adaptation. Record reliance or a concrete gap without modifying training.

**Checkpoint.** Report current reliance independently. Leave retraining and any
production input change outside this release.

## Phase 9 — Polish and cross-cutting acceptance

Apply the relevant checks to each independent candidate. Batch compatible host work.
Leave an unavailable measurement open for the decision that depends on it.

- [X] T089 [P] Update `README.md` and `specs/004-harden-discovery/quickstart.md` for the delivered CLI, history mounts, troubleshooting, measured budgets, fallback, rollback and legacy invocations. Distinguish CPU instructions, validation and authorized maintenance.
- [X] T090 [P] Check compatibility in `tests/test_progress_monitor.py`, `tests/test_stall_capture.py` and `tests/test_trace_hip.py`. Smoke-test launch, status, listings, replay, profiling, benchmarks and tracing. Retain OS, device and thread diagnostics and label unexplained stalls.

### Specialist work — Release integration

- [X] T091 Run the complete CPU and isolated installed-wheel checks in `.github/workflows/cpu.yml` and the applicable `specs/004-harden-discovery/quickstart.md` scenarios. Exercise interruption and repair after integrating selected components. Recheck changed performance assumptions and attach the CPU evidence to the candidate.
- [X] T092 For a workstation candidate only, prepare one fully parameterized `scripts/validate-requalification-hip.sh --candidate` invocation under the [operator contract](contracts/operator.md#workstation-validation). Pin the checkout and settings, bound time and extra bytes, and rehearse all compatible stages on the CPU shim before handoff.
- [X] T093 At an available idle window, validate only disposable copies via `scripts/validate-requalification-hip.sh`. Review the single summary and at most one return upload against SC-013, including device continuation, matched timings, cold and warm recovery, save stalls and allocated space. Explain any extra commands. Withhold a live switch.

### Evidence and decisions

- [X] T094 Consolidate the twelve study decisions in `specs/004-harden-discovery/results.md` from the small result tables. Record conditional triggers, missing inputs, manual actions and independent release outcomes under SC-012–014. Demonstrate that missing adaptation evidence leaves a verified recovery gain releasable.

**Checkpoint.** Report release readiness per deliverable. No collection on HIP for
questions the local evidence answers. Target one manual command and at most one
upload of 30 MiB or less for a combined candidate.

## Dependencies and execution order

Phase 1 → Phase 2 → six independently testable stories → Phase 9 for each selected
candidate. Follow task order within a group unless marked `[P]`. The graph below
shows where to join work if the stories are developed concurrently.

| Story | Can start after T010 | Integration dependencies |
| --- | --- | --- |
| US1 | Replay and full-rate safety | T021 → T022–T025 for successive experiments. T021 → T026 → T027–T029 for cost and risk. Remeasure after any later change to comparison reuse. |
| US2 | Pinning, history and exhaustive oracle | Join T019–T020 for retry decisions and T028 for the withdrawal case in T046. T041 → T042 → T043 → T044 → T045 → T046. No switch without a passing SC-014 rehearsal. |
| US3 | Recovery timing, durable saves and fault isolation | T050 → T051–T054. Share space accounting with T044 for T055. Use T034 and T036 for active-source capture in T057. Exercise the validation stages on fixtures independently of live cutover. |
| US4 | Reference stream and handoff metrics | T026 + T064–T065 → T066 → T067 → T068. Use T058 for integrated trials. Decide on T069 only after fixed-split results. |
| US5 | Both filters and reversible cost | T074 + T075 → T076 → T077 → T078. T079–T080 concern interpretation and can finish separately. |
| US6 | Frozen panels and G52 masking | T083 → T084–T086. T087 needs a second checkpoint for adaptation. Incomplete exposure records limit family claims throughout. No listing or live training change is needed. |

Serialize edits to shared Rust bindings, `src/oeis_learn/state.py`,
`src/oeis_learn/rebuild.py`, `src/oeis_learn/cli.py`, `scripts/discovery-study.py`
and the workstation wrappers. Use existing interfaces or small fixtures for early
story tests. If one person is implementing, follow numeric order and defer only
the conditional or evidence-dependent runs.

## Parallel examples by story

| Story | Independent work after the baseline | Join before |
| --- | --- | --- |
| US1 | T011 typed programs, T012 execution boundaries, T013 replay, T014 full coverage and T015 worker parity | T016 |
| US2 | T030 CLI, T031 history, T032 retry and T033 advancing fixture | T034 |
| US3 | T047 recovery faults, T048 storage and T049 handoff tests | T050 |
| US4 | T061 recipient outcomes, T062 queues and T063 stream contract | T064 |
| US5 | T071 listing CLI, T072 grammar and T073 ranking study fixtures | T074 |
| US6 | T081 mask isolation and T082 exposure fixtures | T083 |

Independent tests use different files. Keep performance trials off shared hardware
while another timed workload is running.

## Implementation strategy

1. **MVP.** Complete T001–T021 and the applicable CPU checks in T089–T091. Verify
   the historical guest, error classes and held-back safeguards. Continue to collect
   complete qualification evidence if only first differences are available.
2. **Incremental delivery.** Commit and push each tested logical group on the feature
   branch. Validate one story at a time against its independent check. Reuse the
   [release matrix](plan.md#delivery-order-and-release-gates) to decide which findings
   are needed for a specific release.
3. **Combined validation.** Before the first workstation candidate, bring forward T049 and
   T057–T060 with the capture and mount prerequisites in T034–T036. Combine compatible checks in T092–T093. Never require one trip to HIP
   per study. Maintain T094 as decisions arrive, with one row per study and links to
   the supporting results.

| Study | Principal tasks | Decision |
| --- | --- | --- |
| 1 | T011–T021 | Fix, guard or disable each failing rule |
| 2 | T022–T025 | Keep a transformation or stop successive rounds |
| 3 | T030–T046 | Minimize peak extra space among equivalent rebuilds meeting the time budgets |
| 4 | T014, T026–T029 | Quantify residual cost and risk while retaining full coverage |
| 5 | T047, T050–T054, T093 | Accept verified recovery improvements |
| 6 | T048, T055–T056, T093 | Retain or change storage after migration and replay checks |
| 7 | T061–T067 | Share work only with identical outcomes and a material gain |
| 8 | T068–T070, T093 | Choose a fixed split and record whether adaptive trials were warranted |
| 9 | T003–T010, T083–T088 | Separate throughput from adaptation |
| 10 | T072–T074, T079–T080 | Assess compression and separately establish any predictive value |
| 11 | T081–T088 | Measure current reliance and identify any case for later retraining |
| 12 | T071, T075–T078 | Establish keyword coverage and exact query parity |

## Phase 10: Convergence

- [X] T095 CRITICAL [F1] Authenticate pinned inputs and committed evaluation batches before reusing them in `src/oeis_learn/rebuild.py` and `clean_state.py`. In a two-row SQLite fixture a changed target in `inputs.data` survived `pending_inputs`, `import_selected` and `qualification.read_record` because publication computed a fresh digest. Bind outcomes, retry evidence, order and winners to the verified pin and evaluator, and reject or recompute damaged work before sealing. In `tests/test_rebuild_advance.py` corrupt the retained snapshot, the second target and a winner link separately between batches. Require an intact predecessor and zero unverified training inputs per Constitution III and V, FR-016, FR-020, SC-004, SC-007, T034, T039, T041 (contradicts)
- [X] T096 CRITICAL [F2] Restore the live sampling state in `src/oeis_learn/state.py`, `run.py`, `workers.py` and `compact.py`. Restart currently clears admitted loop witnesses and requeues all loops. Preserve or deterministically reconstruct the ordered witness pool, remaining probes and their audit and policy bindings, invalidating stale witnesses on replacement. In `tests/test_learning.py` and `tests/test_clean_state.py` compare uninterrupted draws, subsequent RNG state and one optimizer update against ordinary, fallback and clean recovery with a loop without a witness before one with a verified witness and a pending probe per Constitution V, FR-001, FR-020, FR-030, SC-007, SC-014, T047, T053 (contradicts)
- [X] T097 CRITICAL [F3] Bind admission order and the earliest binding provenance to the checkpoint in `src/oeis_learn/qualification.py`, `state.py` and `compact.py`. The manifest sorts IDs while `DIRECT_EVENTS` consumes row order. Preserve a verified logical order through save, conversion and both activation paths, with an explicit compatibility path for existing format-6 saves. In `tests/test_recovery.py` reorder two same-generation events without changing their IDs or counts. Require identical next draws, tie winners and donors or rejection before use per Constitution V, FR-001, FR-017, FR-020, SC-007, T047, T053 (contradicts)
- [X] T098 CRITICAL [F4] Connect withdrawal to the actual archive and admission workers in `src/oeis_learn/rewrite.py`, `rebuild.py`, `state.py`, `workers.py` and `run.py`. The panel helper returns lists while new admissions still use default rules. Persist disabled rules by version, trace all exposed attempts including unchecked or ambiguous ones, withhold affected examples and donors, requalify originals at full coverage and reconcile without erasing learned state. Extend `tests/test_comparison_rates.py` through save, restart, pending direct and cross admissions and cache hits. Document the operator procedure in the quickstart per Constitution “Evidence for a simplified program”, FR-007, FR-014, SC-003, T028, T046 (missing)
- [X] T099 CRITICAL [F5] Bind comparison and qualification to a stable source in `src/oeis_learn/qualification.py`, `rewrite.py` and `rebuild.py`. `check_selected` settles a mismatch across an identity change and `evaluate_one` can record a later identity. Preserve the observation as diagnostic evidence, mark the attempt unresolved and retry against a stable source. Revalidate or reject changed dependencies on ordinary resume as well as advance, keeping the pinned generation. Test source changes during success, mismatch, execution failure and before journal commit against a fresh exhaustive run in `tests/test_requalification.py` and `tests/test_rebuild_advance.py` per Constitution II, FR-003, FR-016, FR-018, FR-030, SC-004, T038, T042 (contradicts)
- [X] T100 CRITICAL [F6] Reconcile the first-ever ID ledger when sealing a clean rebuild in `src/oeis_learn/clean_state.py`, `attribution.py` and `run.py`. The current seal adds a conversion only and restart uses `setdefault`, leaving stale best tiers. Seed inherited membership before retiring legacy winners, preserve first route and source, and count requalifications and retries once without new solve credit. Extend `tests/test_strategy_attribution.py` through a clean rebuild, repeated publication, lost eligibility, re-admission and tier changes. Compare actual saved windows with the forensic path per Constitution V, FR-005, FR-006, FR-030, US4/AC1, T007, T041 (contradicts)
- [X] T101 HIGH [F7] Retain the incoming live audit on its first clean requalification in `src/oeis_learn/rebuild.py` and `compact.py`. `recover` copies a prior compact attempt only when `source_generation` already exists. Keep the original audit and history key, binding, ordered rules, comparison including first difference, qualification, source, guest and provenance replayable from the migrated state and its retained history. In `tests/test_rebuild_advance.py` change the rule set, unmount the live history and replay both the initial rejection and the later result after a second conversion per FR-009, FR-015, FR-021, US3/AC3, T019, T036, T041 (partial)
- [X] T102 HIGH [F8] Verify an existing clean destination before returning success from the matching-receipt branch of `src/oeis_learn/clean_state.py::publish_rebuild`. Membership and lineage checks omit the compact payloads. Require verified activation of the exact published candidate or equivalent content evidence. Add unchanged-date damage to a shared target, verdict, indexed result and guest after a successful publication in `tests/test_rebuild_advance.py`. Repeating the request must repair safely or fail with the affected component per FR-018, FR-020, SC-007, US3/AC2, T041, T052 (partial)
- [X] T103 HIGH [F9] Bound full `--report-only` memory in `src/oeis_learn/rebuild.py`, `rebuild_inventory.py` and `run.py`. `details=True` keeps every rewrite and the CLI serializes the entire list again. Stream detail or write ordered records to disk with count and digest, preserving small results, samples and entry queries. Extend `tests/test_rebuild_inventory_scale.py` and `tests/test_rebuild_cli.py` through the actual report path with distinct executable payloads at increasing sizes. Check complete output and bounded peak memory, and document retrieval in the quickstart per FR-015, FR-018, SC-005, plan § Technical Context, T031, T043 (partial)
- [X] T104 HIGH [F10] Reduce work under the stopped writer lock in `src/oeis_learn/rebuild.py`, `rebuild_inventory.py`, `compact.py` and `clean_state.py`. A same-head advance walks the full population and calls the worker per settled origin, while a changed receipt can repack the whole archive. Reuse verified per-source checks and read handles, move bulk work before the stop, and check the pause deadline within long scans, copies and clone validation. In `tests/test_rebuild_advance.py` instrument a large unchanged prefix, a small delta, a slow lookup and a slow clone. Show exhaustive parity and timely release of the lock without switching on expiry per FR-015, FR-030, SC-005, SC-014, T042, T044, T045 (partial)
- [X] T105 HIGH [F11] Preflight and track each writable volume in `src/oeis_learn/archive_reader.py`, `rebuild.py` and `rebuild_inventory.py`. Capture currently prices the database and bundle alone, and repeated advances retain full `advance-*` copies. Account for history, cache, WAL, transient sorts, staging, rollback and the intact baseline. Retire superseded pins only after a durable replacement. Include outstanding repairs in remaining work. Extend `tests/test_storage_study.py` and `tests/test_rebuild_advance.py` with separate low-space history, interrupted sorts, several advances and a retry-only resume per FR-018, SC-005, T034, T043, T044 (partial)
- [X] T106 HIGH [F12] Bind resumable workstation receipts to the catalog bytes actually read in `scripts/validate_requalification_hip.py`. Snapshot and index hashes omit external source files, and the final recheck covers only capture and history. Record and recheck the relevant catalog object identities and committed SQLite state before stage reuse and final success. Include the chosen cache root when multiple histories are supplied. In `tests/test_requalification_handoff.py` repair or alter a raw b-file with unchanged metadata, change a WAL-backed row and reorder cache roots. Repeat only affected stages and their dependants per FR-028, FR-029, US3/AC4, SC-013, T049, T058 (partial)
- [X] T107 HIGH [F13] Make candidate `--rules` describe the policy actually exercised by `scripts/validate_requalification_hip.py` and `scripts/clean-state-canary.py`. Parity currently checks rule names only and worker arms use defaults. Propagate and verify the effective ordered rules and version through direct, cross and continuation work, or reject unsupported overrides before issuing a receipt. In `tests/test_requalification_handoff.py` exercise empty, default and non-default selections with a discriminating rewrite and inspect the resulting audit. Document the supported modes per FR-007, FR-029, US3/AC4, T057, T058, T060 (partial)
- [X] T108 HIGH [F14] Correct interval accounting in `src/oeis_learn/handoffs.py`. `current` charges a running interval to native time and `retired` charges its entire elapsed time again under interrupted work. Use a monotonic service total or split elapsed work at each boundary. In `tests/test_dispatch_counts.py` time a single worker for 70 seconds with a timeout after the 60-second boundary. Require 60 and 10 busy seconds, one failure and agreement with cumulative totals. Also cover a delayed reply, worker loss and handler error across a boundary per FR-023, US4/AC3, SC-009, T062, T065, T069 (partial)
- [X] T109 HIGH [F15] Refresh the validation handoff after the convergence fixes. Rerun the full CPU workflow, isolated wheel, fault and resume checks and matched CPU rehearsal, then pin that tested candidate in `scripts/validate-004-hip.sh` and `specs/004-harden-discovery/quickstart.md`. The pre-review launcher selected `007bbe5987b8`. Keep the idle-window device run under the existing T093 and validate only disposable copies. Record the exact revision, command and upload counts, verified timings, resource limits and independent release decisions in `results.md`. Keep device-dependent claims open until measured and withhold live selection per FR-028, FR-029, SC-006, SC-009, SC-012, SC-013, T091–T094 (partial)
- [X] T110 MEDIUM [F16] Resolve durable cache conflicts across a writable store and a read-only seed in `src/oeis_learn/tested.py`. A fresh `put` replaces the empty marker, allowing the same stale seed to quarantine the result again on the next cold lookup. Persist the authoritative recomputation or mask the conflicting seed for that exact identity. In `tests/test_tested_cache.py` force collisions, disagreeing valid values and a damaged seed with hot caching disabled. Verify a single repair survives eviction, restart and independent readers without modifying the seed per FR-016, FR-021, T037, T038, T056 (partial)
- [X] T111 MEDIUM [F17] Reject masked counter resets in `src/oeis_learn/discovery_windows.py` before summing submitted proposals. A change from 20 to 0 in one source and 2 to 24 in another currently reports two new proposals. Check each source and timing period, define how absent legacy fields are treated, and keep saved and live windows separate. Add offsetting resets and mixed clock endpoints to `tests/test_discovery_study.py` and `tests/test_progress_monitor.py` while retaining the G34–52 denominators per FR-005, FR-006, SC-008, T003, T008, T009 (partial)
- [X] T112 MEDIUM [F18] Measure execution cost and classify surviving patterns before selecting the next switch in `assessment/rewrite_study.py::rounds`. The current sort uses only removable tokens and frequency, then adds costs after selection and treats every non-hit as absent. Distinguish guarded cases, missing transformations and fallbacks. Preserve evaluation-only selection and frozen held-back checks. Add equal-token, unequal-cost candidates and a blocked guard to `tests/test_rewrite_study.py` and record the ranking policy and evidence in `results.md` per FR-011, study 2, T022, T025 (partial)
- [X] T113 MEDIUM [F19] Bound memory for unlimited ranked queries in `src/oeis_learn/listing.py`. `sorted(rows())` retains every enriched group including rendered programs. Stream a disk-backed sort of compact keys and fetch witnesses in output order, preserving the bounded top-N path, exact score order and all tie breaks. In `tests/test_list_solutions.py` compare both listing shapes against an independent selection with many distinct programs, ties and no limit. Check peak memory and verify that each limited result is the corresponding prefix per FR-026, SC-010, plan § Join reports and evaluate the writer independently, T076 (partial)
- [X] T114 MEDIUM [F20] Show the selected audit’s own coverage and saved prediction in the ranked sequence table in `src/oeis_learn/listing.py::print_rows`. Group maxima and the group extension flag can belong to a different audit. Keep the program, audit, matched count, stop, next index and value distinguishable from aggregate fields. Extend `tests/test_list_solutions.py` with two surviving witnesses where the score winner differs from the longest or predicting program. Verify table and JSONL agree and plain and bare-ID output stay unchanged per FR-025, FR-026, US5/AC3, T076, T077 (partial)
- [X] T115 LOW [F21] Make the advancing-archive exercise in `specs/004-harden-discovery/quickstart.md` reproducible with normal two-bundle retention. Show how to pin G1 while available, retain the snapshot, create G2 and G3, resume the original pin and explicitly advance. `state.py` rotates the unpinned G1 bundle at G3. Link the runnable `tests/test_rebuild_advance.py::test_advancing_quickstart_and_next_draws` scenario, explain the remounted history and include the expected diagnostic when a fresh G1 capture is too late per FR-015, FR-018, FR-030, T046, T089, T090 (partial)

## Phase 11: Convergence

- [X] T116 CRITICAL [F22] Reconcile every format-6 event with its original in `src/oeis_learn/rebuild.py`, `qualification.py` and `compact.py`. After deletion of a non-representative verdict, membership and admission order still verified while the inner join reduced one input to zero. Enumerate from raw event keys and distinguish intentional mirrors and conversion prefixes from missing results, programs or objects. In `tests/test_requalification.py` and `tests/test_rebuild_advance.py` damage a partial and a shared alias separately. Require the affected keys, no complete publication until repaired and exhaustive parity after repair per Constitution II and Evidence for a simplified program, FR-015, FR-017, FR-018, SC-004, SC-007, T035, T041 (contradicts)
- [X] T117 CRITICAL [F23] Keep one verified catalog context per entry through publication and selection in `src/oeis_learn/rebuild.py` and `clean_state.py`. With batch size one, changing the dependency between two inputs for the same entry produced two sealed identities and zero unresolved rows. Bind earlier batches and reused prefixes to the final inputs, invalidate affected work on drift and recheck before switching. In `tests/test_rebuild_advance.py` change a source after commit, between intervals and during clone validation. Preserve the source selection and require a stable retry to agree with exhaustive evaluation per Constitution II, FR-003, FR-016, FR-030, SC-004, SC-014, T099 (contradicts)
- [X] T118 CRITICAL [F24] Make `src/oeis_learn/state.py::load_checkpoint` deserialize exactly the bytes it verifies. The file is hashed, rewound and read again. An in-place overwrite between the two reads reached a test decoder under the old digest. Use a bounded immutable snapshot or equivalent verified read and account for its memory, time and disk cost. In `tests/test_recovery.py` swap equal-sized valid payloads on the same inode at that boundary, restore timestamps and exercise routine and pinned loads. Require the verified payload or a diagnosed failure before learning, preserving the valid predecessor per Constitution V, FR-019, FR-020, US3/AC1, US3/AC2, SC-007, T051, T052 (contradicts)
- [X] T119 CRITICAL [F25] Bound stalled worker dispatch and replies in `src/oeis_learn/workers.py` and `run.py`. Fast and visible traffic can block indefinitely in `relay`, and the solver and stateful deadline begins only after a start message. Provide bounded recovery for a live but unresponsive worker, including partial frames, without changing native execution or solver limits. In `tests/test_dispatch_counts.py` and `tests/worker_fixture.py` stall before start and mid-batch, verify one operational failure, replacement, ordered completion of healthy peers and a bounded drain, save and reopen per Constitution V, FR-001, FR-023, US4/AC2, SC-007, SC-009, T062, T065 (contradicts)
- [X] T120 CRITICAL [F26] Verify grouping completeness on resume in `src/oeis_learn/rebuild.py`, `rebuild_inventory.py` and `clean_state.py`. Deleting a committed `dirty_groups` row left an eligible input at `reviewed` with no winner and zero unresolved inputs even after `verify_batches` and `group`. Protect or reconstruct affected groups and the stage cursor, reject nonfinal dispositions and reconcile winning links, membership and donor counts before sealing. In `tests/test_rebuild_advance.py` interrupt before grouping, lose a marker for a new group and for a moved winner, and require safe rejection or full agreement with uninterrupted G3 per FR-017, FR-018, FR-020, US2/AC3, SC-004, SC-014, T039–T041, T095 (contradicts)
- [X] T121 CRITICAL [F27] Enforce the full clean-stop pause in `src/oeis_learn/clean_state.py::cutover` and `scripts/clean-state-canary.py`. The launcher is excluded during reconciliation while the deadline is inactive. A simulated ten-second rebuild passed a one-second pause budget and reported zero seconds. Complete online preparation before the stop, lock and pin the stopped source, and charge all remaining reconciliation, verification, clone work and precommit checks to one deadline. In `tests/test_rebuild_advance.py` inject delays before the current writer lock, in a same-head check and during a delta repack. Verify timely lock release and unchanged selection on expiry. Document the measured interval in `specs/004-harden-discovery/quickstart.md` per FR-030, US2/AC5, SC-005, SC-014, T045, T104 (contradicts)
- [X] T122 HIGH [F28] Trace every exposed attempt in `src/oeis_learn/rebuild.py::withdrawal_inventory` and `compact.py`. The export reads only `incoming_audit`, so an unchecked retry under a later version disappeared behind the first trace. Retain the active audit ID, earlier attempts, version, trace, coverage and actual representative and donor links, with unknowns explicit and original counts distinct. Extend `tests/test_comparison_rates.py` through two conversions with a changed winner, an unchecked attempt, missing trace and unrelated control. Verify complete exposure, safe fallback, unchanged unrelated outcomes and full checking after restart. Explain how to inspect the export in the quickstart per FR-014, SC-003, T028, T098, T101 (partial)
- [X] T123 HIGH [F29] Bind the validated image and code revision to both launch selections in `src/oeis_learn/clean_state.py`, `scripts/clean-state-canary.py` and `scripts/run-hip.sh`. A simulated image labelled `fe2badf876d7` launched from its matching checkout but failed from `a347e0c`. Check launchability before committing, retain digest and revision verification and preserve ordinary checkout-based starts. In `tests/test_rebuild_advance.py` exercise selection, start and rollback with distinct predecessor, candidate and launcher revisions, including wrong labels. Document the exact checkout and launch commands for each path in `specs/004-harden-discovery/quickstart.md` per FR-001, FR-030, SC-014, T045, T090 (partial)
- [X] T124 HIGH [F30] Account for transient disk peaks during grouping, import, validation and rollback in `src/oeis_learn/rebuild_inventory.py`, `rebuild.py` and `clean_state.py`. A 4,096-row import sort held 33,248 allocated 512-byte blocks in an anonymous deleted file while `allocated` and the surrounding progress samples reported zero. Cover anonymous and named spills on the actual SQLite temporary volume, measure during long operations and enforce the space limit before promotion. In `tests/test_storage_study.py` and `tests/test_rebuild_advance.py` force a spill that vanishes between callbacks, then exceed a tight limit. Require a credible high water, incomplete destination or intact predecessor and safe resume per FR-018, SC-005, SC-014, T044, T105 (partial)
- [X] T125 HIGH [F31] Correct configuration selection and budget projections in `assessment/storage_study.py`. `budgets` considers only selective runs, the larger panel runs only at the maximum worker count, and its disk peak is ignored. A 2,000-input test returned a 375-byte budget despite a measured 1,500-byte peak. Compare equivalent deployable arms meeting the turnaround target by peak space, validate the chosen arm and worker count on disjoint larger work, and incorporate observed time, space, arrivals and maintenance bounds. In `tests/test_storage_study.py` cover a cheaper exhaustive run, a nonmaximum winner and a slower, larger held-out sample. Keep unsupported projections open and reconcile the results table per FR-018, study 3, SC-005, T044 (partial)
- [X] T126 HIGH [F32] Measure routine recovery under the intended launch settings in `assessment/recovery_study.py`, `scripts/benchmark-clean-state.py` and `scripts/validate_requalification_hip.py`. The target currently accepts default 1/2/2 workers, no matching or donors and a two-example update. Time the configured worker split, visible index, donor preparation, pending work and normal completed training batch on equivalent copies. Record settings and index state, distinguish exceptional rebuilds and retain reduced trials as diagnostics. In `tests/test_requalification_handoff.py` and `tests/test_storage_study.py` inject startup cost and require verified cold and warm routine medians before reporting SC-006 met. Update the quickstart and results interpretation per FR-019, FR-029, study 5, SC-006, T050, T054, T058 (partial)
- [X] T127 HIGH [F33] Handle concurrent stateful probes in `assessment/recipient_study.py::worker_stream` and `scripts/clean-state-canary.py`. A learner draw queued a string entry cursor beside an integer proposal cursor and the result sort raised `TypeError`. Keep proposal ordering numeric, give probe completions a deterministic order, account for them separately and preserve failure diagnostics. In `tests/test_recipient_study.py` and `tests/test_requalification_handoff.py` use multiple eligible examples with a loop lacking a stored witness, reverse reply order and exercise both splits through drain, save and reopen. Require matching work, draws and credit per FR-022, FR-023, FR-029, US3/AC4, SC-009, SC-013, T068, T092 (partial)
- [X] T128 HIGH [F34] Preserve finish timestamps and failure details together in `src/oeis_learn/workers.py` and `handoffs.py`. Handler exceptions send a string where `Handoffs.reply` expects an integer finish time. A call failing at 70 seconds recorded 60 and 0 busy seconds across windows and zero cumulatively. Extend `tests/test_dispatch_counts.py` through the actual `done` error path in `Workers.receive` as well as retirement. Require 60 and 10 seconds, 70 total, one handler failure and separate collection delay, including a reply collected after a boundary per FR-023, US4/AC3, SC-009, T062, T065, T108 (partial)
- [X] T129 HIGH [F35] Retain per-input failure reasons in large rebuild reports in `src/oeis_learn/rebuild_inventory.py::selection_report` and `run.py`. Above the inline threshold the CLI points to a file that drops the stored detail, including the missing history key. Stream the cause, reference, affected input and retry status for unresolved rows, keep progress separate and give a safe resume instruction. In `tests/test_rebuild_cli.py` exceed 1,024 originals with busy, missing and corrupt histories and an interrupted qualification. Require distinct actionable diagnostics, a nonzero exit, no published replacement and a successful repaired resume. Document how to read the report in the quickstart per FR-015, FR-018, US2/AC2, T030, T043, T103 (partial)
- [X] T130 HIGH [F36] Check listing filters and scores against the supporting audit in `src/oeis_learn/listing.py`. Changing only `clean_results.band` made a 100–999 query return a 20–99 verdict. Verify decoded tier membership and the event, result and bound program used for scoring. Diagnose inconsistent index fields and omit unverified or misaligned scores with a counted reason. In `tests/test_list_solutions.py` alter the indexed band, substitute a different legal assignment and break a shared reference separately. Exercise both listing shapes, thresholds, rankings and limits while preserving valid plain output and indexed lookup per FR-024, FR-025, FR-026, US5/AC1, SC-010, SC-011, T076, T077 (partial)
- [X] T131 HIGH [F37] Preserve an attempt history across workstation resumes in `scripts/validate_requalification_hip.py`. The marker keeps a command count while a repeat overwrites stage logs and starts a new summary. Carry forward bounded failure and deferral reasons, interrupted stage or pair, prior resource peaks, receipts reused or invalidated and actual setup, retry and upload counts. In `tests/test_requalification_handoff.py` interrupt an arm, repair an input and complete the next invocation. Require one bounded review archive explaining the extra intervention and retaining the earlier diagnosis without replaying valid independent stages. Document the counts in the quickstart per FR-029, US3/AC4, SC-013, T058–T060 (partial)
- [X] T132 HIGH [F38] Refresh the release evidence after the applicable Phase 11 fixes, including the measurement corrections below. Rerun the CPU workflow in `.github/workflows/cpu.yml`, isolated wheel, fault cases, matched trials and interrupted handoff rehearsal. Replace the Phase 10 pin `fe2badf876d7` in `scripts/validate-004-hip.sh` and `specs/004-harden-discovery/quickstart.md` with the exact tested revision. Record commands, limits, verified measurements and independent study decisions in `specs/004-harden-discovery/results.md`. Keep the single idle-window run on disposable copies under T093, leave unmeasured device claims open and withhold live selection per FR-028, FR-029, SC-006, SC-009, SC-012, SC-013, T091–T094, T109 (partial)
- [X] T133 MEDIUM [F39] Bind canonical proposal-template membership to its checkpoint in `src/oeis_learn/novelty.py`, `state.py` and `clean_state.py`. Substituting one digest without changing the count passed `Novelty.attach` and the next repeat raised the distinct count from one to two. Verify the period and actual template identities across save, predecessor fallback and clean transfer with an explicit compatibility path for older saves. Extend `tests/test_recovery.py` and `tests/test_random_proposals.py` with a same-count substitution, pending generations and an unchanged control. Preserve raw draws and the observation-only policy per FR-001, FR-020, FR-030, SC-007, SC-014, T042, T053 (partial)
- [X] T134 MEDIUM [F40] Repair semantically invalid cache hits in `src/oeis_learn/tested.py`, `rewrite.py` and `qualification.py`. A correctly checksummed seed comparison with inconsistent counts failed validation, but its hot value survived each fresh write. Four identical requests executed four comparisons and reopening produced a conflict. Invalidate the exact bad value in hot and durable lookups, mask a bad seed and retain the verified replacement without modifying the seed. In `tests/test_tested_cache.py` and `tests/test_comparison_rates.py` cover a bad count and a misaligned qualification under collisions, with one repair followed by reuse across readers, eviction and restart per FR-016, SC-003, SC-004, T037, T038, T110 (partial)
- [X] T135 MEDIUM [F41] Validate independent forecast identities in `assessment/ranking_study.py` before computing uncertainty. Repeating one frozen forecast for a single entry under six different family names yielded six families and a positive lift claim. Require consistent family membership and distinguish genuine successive forecast windows from duplicate or overlapping evidence. In `tests/test_ranking_study.py` exercise a duplicated ID, conflicting families, six independent controls, failures, abstentions and retrospective exclusions. Withhold lift when independence cannot be established and document the panel identity requirements in the quickstart per study 10, US5/AC4, SC-011, T080 (partial)
- [X] T136 MEDIUM [F42] Bound large single-entry and sampled report output in `src/oeis_learn/rebuild.py`, `rebuild_inventory.py` and `run.py`. The forced inline path bypasses the streaming threshold. With distinct 4 KiB payloads, peak Python allocation including JSON output grew from about 12 MB for 1,200 originals to 36 MB for 3,600. Preserve small inline responses and stream oversized details in stable order with count and digest. Extend `tests/test_rebuild_inventory_scale.py` and `tests/test_rebuild_cli.py` through both filtered paths, check bounded peak memory and complete retrieval, and update the inline guidance in `specs/004-harden-discovery/quickstart.md` per FR-015, FR-018, SC-005, T031, T103 (partial)

## Phase 12 — Shorter writer programs (US1)

**Goal.** Simplify the generating rule the writer sees. Preserve recurrence state,
shared expressions where useful, distinct parameter slots and all observable
failure behavior. [CPU exploration](simplifier-exploration.md) supplies candidates,
counterexamples and audit prefixes. Its [matrix](experiments/simplifier/matrix.csv)
contains no accepted rounds. Leave T093, the launcher, production defaults and
comparison coverage unchanged. Use copies on CPU. No workstation visit per family.

**Order and skill.** Start with T137–T142. Keep the four tasks for one family
together, in order, with a single implementer where practical. HIGH marks work
requiring compiler, execution-boundary, data-integrity or experimental-design
judgment. Test and documentation work marked MEDIUM can use the shared harness.
Run the families in the order below. A supported deferral ends that block without
requiring its implementation. Carry the last accepted baseline forward. When
the Study 2 stopping rule applies, complete safety work and T195–T198. Record
remaining discretionary families as deferred. No dependency on a rejected rule.

**Shared completion criteria for every block.** The named Rust files are relative
to `crates/oeis-core/src/simplify/`. Use the T137 test files first. Each rule
task includes its own guard, disabled-by-default switch or existing opt-in,
stable position and trace in `mod.rs`. Version every semantic or ordering change
and preserve replay of v4 material. Each integration task exercises both paths
and cold, warm and restarted caches from T140. Each decision task runs the
family alone, incrementally and removed from the combined set, then applies
T141–T142 on untouched structures. Require strict positive structural gains on
both panels, full safety and eligibility, and feasible cost. Otherwise keep
disabled. Document the decision per family, including a failed prerequisite,
in `specs/004-harden-discovery/results.md` and its guard and counterexample
in the rule inventory. A recommendation is subject to separate release review.

### Shared evidence, safety and scoring

- [X] T137 HIGH [US1] Before changing scoring or rules, add failing tests in `tests/test_rewrite_study.py` for a faster equal-token result, a slower feasible shorter one, a false saving from a lost eligible ID, a merged template, a missing draw, a rejected short proposal and two successive gains below 1%. In `crates/oeis-core/tests/simplification.rs` and `comparison.rs` add reusable assertions for EOS counts, exact round trips, repeatable traces, second normalization, slot maps and renewed guards on refit. Preserve T022–T025 and T112 as controls.
- [X] T138 HIGH [US1] After T137, extend `assessment/rewrite_study.py` and `scripts/discovery-study.py` with a Phase 12 structural round mode per FR-011 and `contracts/measurements.md`. Preserve historical results. Charge the selected writer after fallback, independent qualification and regrouping. Replay fixed observed draws and stateful pools where available. Label proxies, pair entry schedules, reconcile every eligibility change and block incomplete comparisons. Require strict savings on both sets. A runtime-only result neither advances nor resets the stopping count.
- [X] T139 HIGH [US1] After T137, exercise the existing registry in `mod.rs` and `crates/oeis-core/src/binding.rs` on disposable opt-ins. Give ordered versions, guards, traces and exact fit provenance one route through native normalization. Recalculate whole-program writer cost after first-use remapping, including any temporary. Reject an expanding new proposal and restore the preceding legal candidate on a work bound. Preserve prior assignments and original fallback. Test a removed middle slot, equal-valued distinct slots and the same template refitted out of range.
- [X] T140 HIGH [US1] After T139, add differential cases in `tests/test_comparison_rates.py`, `tests/test_requalification.py` and `tests/test_tested_cache.py`. Exercise `src/oeis_learn/workers.py` and `rebuild.py` through the same `rewrite.review`. Require FR-010 on every changed pair, independent qualification, exact verdict reuse in `tested.py` and invalidation on either bound program, fit, order, version, guest, limits, source, index order or policy change. Reopen v4 records, reverse worker order and resume after interruption. Test shared exhaustion, retries and a mismatch before a later comparison failure.
- [X] T141 HIGH [US1] After T138 and T140, freeze the acceptance panels in `assessment/rewrite_study.py` using local G52 data first. Verify original bytes, assignments, source and ordered inputs. Acquire or reconstruct missing authenticated long-loop, branch, repeated-binding, supplement and boundary cases before an adoption claim. Reconcile live exposure and stateful membership. Split connected canonical structures across all fits and origins. Keep generated controls separate. Exclude the inspected 6,949 rows from fresh confirmation and protect the 711 reserved rows. Use new groups after any retuning. Record missing evidence before scheduling one consolidated data request if needed.
- [X] T142 HIGH [US1] After T141, validate the decision report against the 574 historical rejections, 256 shared exhaustions, A000004 controls and the Phase 12 diagnostics. Separate new and resolved failures by audit and rule. Include per-arm applicability, guards, age, cost declines, budget stops, wins/ties/losses, merges, eligibility, draw coverage, fallback, timings and resource limits. Verify that an unqualified shorter proposal earns nothing. Require full windows through the correct stop and unresolved-risk review before recommending a switch. Preserve recurrence and slot examples in `results.md`.

### Loop liveness — original programs first

- [X] T143 HIGH [US1] After T142, first reproduce A024000 `a6a7644530dc` (35 → 13 tokens with liveness alone) and the generated accumulator with a dead sibling store (27 → 23). Check two back edges, a zero trip, a bound reading its counter, nested loops and an unused store with a failing RHS. The last must remain.
- [X] T144 HIGH [US1] Audit and tighten the existing `loop-liveness` switch in `locals.rs` and `mod.rs`. Compute stable backwards demand before deletion. Preserve entry reads, bound evaluation before reset, carried state and the live exit counter. Remove only total dead updates. Keep loop layout and operand order. Version any change.
- [X] T145 HIGH [US1] Exercise T140 for liveness through both admission paths, restart and v4 replay. Compare with and without dead-loop, empty-loop, typed defaults and compaction. Recheck the A000004 and A096053 fuel boundaries and A024000's 1,001 matches. Preserve original fallback when a removal changes an outcome.
- [X] T146 HIGH [US1] Run T142 on fresh authenticated stateful loops and document the liveness decision. Require a common-pool weighted gain without deleting the recurrence. The 389 shorter history structures and the single regained ID do not clear the zero incremental draw result.

### Empty and zero-trip loops

- [X] T147 MEDIUM [US1] After the liveness decision, first test A024000 `8f259dbefc27` (12 → 11), a zero-trip body containing a failing conversion, an old counter read by its own bound and an observed exit. Expect exactly one evaluation of a required bound and no body execution on zero trips.
- [X] T148 HIGH [US1] Review `empty-loop` independently in `locals.rs` and `mod.rs`. Replace the loop with the evaluated bound assignment if fallible or observed. Remove it only when the bound and skipped effects permit removal. Preserve zero reset, pre-reset reads and local versions. Revisit liveness and version the guarded switch.
- [X] T149 HIGH [US1] Use T140 for live and offline replay, cache separation and refitted bounds. Combine with liveness, dead-loop and casts, including an empty loop after a real recurrence. Challenge large bounds at the fuel edge. Check exit values and restoration of the original if comparison fails.
- [X] T150 MEDIUM [US1] Apply T142 and document the incremental decision. Require fresh coverage of both evaluated and removable bounds. The held full-match improvement was just 25 tokens in 4,096 draws. Reject a tie after earlier pruning.

### Empty statement branches

- [X] T151 MEDIUM [US1] After the preceding decision, first test A000012 `979980303f65` (17 → 4), two empty arms with a failing `to_control(index)` test, an untaken failing statement and a failing eager select. Only the safe statement test may vanish. Obtain if-rich exploration and confirmation panels before adoption.
- [X] T152 HIGH [US1] Review `empty-branch` in `branches.rs` and `mod.rs`. Require both statement arms empty and a total test. Rerun dead stores to remove exposed definitions. Keep select's eager obligations independent. Record guard, ordering and version.
- [X] T153 HIGH [US1] Exercise T140 for both paths and restarted caches after branch pruning. Replay changed conditions with a refit, changed literal loads, typed defaults and local compaction. Confirm the same target and fallback when the unused test still fails.
- [X] T154 MEDIUM [US1] Apply T142 and document the decision after removing overlaps with defaults and propagation. Require incremental weighted savings on both sets. The first probe had no statement-if examples in authenticated exploration and six wins on holdout.

### Typed default reads

- [X] T155 MEDIUM [US1] After the branch decision, first test A000012 `29974460c87e` (31 → 4), a one-arm write, a possible loop write, a counter after exit and a read before any definition for all three types. Reproduce A144972 `2386e2853e6d` at 861 and A032548 `14a445e484fc` at 3,371 as fuel controls.
- [X] T156 HIGH [US1] In `locals.rs` and `mod.rs` review `typed-default` independently. Substitute only when every predecessor proves the typed initial value. Invalidate possible loop writes and aliases. Do not derive a template constant from a binding. Revisit branch and dead-store guards and version the rule.
- [X] T157 HIGH [US1] Apply T140 on both paths to default reads combined with dead stores, loops, comparisons and literal loading. Replay before and after a fit and across restart. Show original selection for the fuel failures and no stale default proof after a write.
- [X] T158 HIGH [US1] Apply T142 and record the decision. The full-match proxy saved 1,913 / 3,767 tokens but three historical indices newly failed. Require guarded handling of those cases, independent eligibility and fresh incremental savings including originals.

### Small control expressions

- [X] T159 MEDIUM [US1] After the defaults decision, first test A144396 `3cc6c931eabf` (10 → 9), the two legal literal conversions, increment at maximum control, a negative fit, out-of-range refits and A112802 `ad2014bfd370` at 956. Expect no hard-coded parameter and no illegal control literal.
- [X] T160 HIGH [US1] Add a separately ordered, versioned `control-small` switch in `casts.rs` and `mod.rs`. Reduce only `increment(control 0)` to `control 1` and `to_control(int 0/1)` to the corresponding legal control. Preserve all fallible evaluations and cost the complete target.
- [X] T161 HIGH [US1] Apply T140 to live and offline admission, replay and restarted caches. Test interactions with `cast-round-trip`, `control-literal`, ranges, increment overflow and loop bounds. Check A112802 and both newly failing recorded indices with original fallback.
- [X] T162 MEDIUM [US1] Apply T142 and document enablement or deferral. Require gains after the already accepted defaults, full behavior on new control-boundary cases and no expansion or unexplained fuel shift.

### Proved ranges and comparisons

- [X] T163 HIGH [US1] After the small-control decision, first test A000290 `716e3e5200ac` (15 → 6, keep the square), A024000 `ee15dea4325d` (retain the unknown conversion), A304572 `1ec591154de1` at 2,403 and A112802 at 956. Include intersecting intervals, negative products, overflow, mixed joins and a discarded failing select operand.
- [X] T164 HIGH [US1] Add a versioned `range-proof` switch in `mod.rs`, `casts.rs` and `branches.rs`. Separate totality from interval facts. Widen to unknown on arithmetic overflow or uncertain inputs. Prove the full control interval before deleting a conversion. Fold a comparison only with a proof and total discarded operands. Keep every eager obligation and invalidate fit-specific facts.
- [X] T165 HIGH [US1] Apply T140 in live and offline review, replay and cache reopening. Combine with small controls, defaults, statement tests and eager select. Challenge refits across zero and 2³¹, extreme bigints, maximum increment, the three newly failing indices and asymmetric fuel.
- [X] T166 HIGH [US1] Apply T142 and document the decision against the preceding successful rules. Confirm gains beyond small folds alone, preserve every unknown or failing cast and reject any sample-derived proof. Use arm 41's held 70,451 tokens only as a research reference.

### Restricted literal materialization — conditional

- [X] T167 HIGH [US1] After the range decision, first reproduce A016813 `905e4dedb6ac` (13 → 14), A284562 `0770e1726f28` at 7,912, A024000's dual exhaustion at 556 and the 2,100-fuel zero and one witnesses. Test literals already loaded, a new literal in a lazy arm and repeated eager loop use. Quantify surviving opportunities before changing the guard.
- [X] T168 HIGH [US1] Only if a useful restricted subset survives, test and version a narrower `control-literal` guard in `casts.rs` and `mod.rs`. Restrict to literal control 0/1, account for the final literal table and require a strict whole-target reduction. Trial already-loaded literals separately. Never lower a fitted slot to a constant. Leave the unrestricted switch off.
- [X] T169 HIGH [US1] Apply T140 for both paths, replay and new-version cache separation. Exercise control-small, defaults, lazy branches, eager select, canceled expressions and loops. Preserve the original on any lost value or dual exhaustion, even for a shorter target.
- [X] T170 HIGH [US1] Apply T142 and document the restricted decision. Resolve all twelve new historical rejections and the seven broad expansions. Require fresh post-fallback gain over the preceding baseline before recommending any subset. Otherwise leave the family quarantined.

### Additional direct cancellation

- [X] T171 MEDIUM [US1] After the literal decision, first test A008586 `557b969f0b36` (14 → 10), `(x+y)−(x+z) → y−z`, reversed operands, two subtractions with correct signs, equal-valued distinct slots and A221882 `12884237043b` at 2,857. Include the 23 → 19 carried subtraction example and a failing common term that must remain.
- [X] T172 HIGH [US1] In `arithmetic.rs` and `mod.rs` add an independent versioned `cancel-pair` beside v4 cancellation. Match structurally identical total terms at one read version. Preserve the unmatched operand, sign, loop update and first-use mapping. Check actual cost after pruning and reject cross-definition or binding-only matches.
- [X] T173 HIGH [US1] Apply T140 to both admission paths, historical replay and cache restarts. Combine with commutation, zero multiplication, casts and liveness. Test changed fits, eager errors, operand-order fuel and A221882 fallback. Verify the surviving recurrence for multiple iterations.
- [X] T174 MEDIUM [US1] Apply T142 and document the marginal decision. Require fresh weighted savings beyond v4 cancellation in both splits and retention of carried updates. Investigate any new first-index regression before recommending the rule.

### Factoring shared products

- [X] T175 MEDIUM [US1] After the cancellation decision, first test A173267 `41c62ca61743` (17 → 15 with slots bound to 121 and 2). Cover shared left and right factors, subtraction direction, equal bindings in distinct slots, an eager failing factor and an expression where a temporary costs more.
- [X] T176 HIGH [US1] Add a separate versioned `factor-product` switch in `arithmetic.rs` and `mod.rs`. Match two products in a pure bigint expression with a structurally identical total factor and compatible read versions. Keep addition or subtraction direction. Do not distribute, duplicate work, add locals or assume a shared sampled value. Require strict cost improvement after slot remapping.
- [X] T177 HIGH [US1] Apply T140 on live and offline paths with replay, refitting and cold/warm restart. Combine with direct cancellation, commutation and casts. Test a recurrence product, large negative factors, memory and fuel boundaries, and original selection when changing evaluation cost loses an integer.
- [X] T178 MEDIUM [US1] Apply T142 and document the decision. Only two verified rows per split improved alone. Seek a fresh product-rich challenge set as well as representative draws. Reject if factoring only wins on hand-picked products or adds nothing over accepted cancellation.

### Bounded matching across sums

- [X] T179 HIGH [US1] After both arithmetic decisions, first test A135705 `cf7003d85432` (14 → 10), A158386 `0efa35e54deb` (14 → 11 with both slots), nested differences (14 → 8, map [1,2]), a ninth operand, unequal local versions and a failing shared cast. Test no-op and deterministic fallback on repeated work-limit hits.
- [X] T180 HIGH [US1] In `arithmetic.rs` and `mod.rs` add a versioned `bounded-terms` switch. Start with at most eight additive terms in one total expression. Match one cancellation or factor without crossing a definition, subtraction boundary with unknown sign, branch or loop iteration. Preserve original order elsewhere. Bound work deterministically, rerun the encoder and retain the previous legal target on a tie or exhausted budget. No production graph dependency.
- [X] T181 HIGH [US1] Apply T140 to live admission, offline requalification, replay and cache restart with explicit budget and version separation. Combine with each accepted arithmetic rule and test disabled predecessors. Check slot renumbering, resource costs and termination on long expressions. Compare with the isolated egg prototype on CPU only.
- [X] T182 HIGH [US1] Apply T142 and document the incremental decision over the accepted direct rules. The exploratory last step saved only 64 held full-match tokens. Require additional repeated structural wins after regrouping and bounded work. Leave this disabled on a tie. No evidence supports integrating egg.

### Copy and constant propagation — conditional

- [X] T183 HIGH [US1] After the arithmetic decisions, measure residual safe uses. First test A189836 `47d217c6ce9f` (17 → 12 with p0 retained), a two-arm agreeing constant, a disagreeing join, a write through an alias and an old value copied before its source changes. Test counter reset, loop back edges, zero trips and distinct slots refitted from equal values.
- [X] T184 HIGH [US1] Only with residual opportunities, add an independent versioned `copy-leaf` switch in `locals.rs` and `mod.rs`. Propagate only total typed leaves. Intersect equal facts at joins, kill both definitions and aliases on any possible write and invalidate counter and body writes before analyzing a loop. Keep parameter identity and avoid duplicating computations.
- [X] T185 HIGH [US1] Apply T140 on both paths, replay and restarted caches after a changed definition or fit. Combine with typed defaults, empty branches, dead stores and arithmetic. Exercise changes to evaluation count, literal loading and shared reads. Require idempotent whole-program output.
- [X] T186 MEDIUM [US1] Apply T142 and document the decision. The incremental held result was zero despite isolated wins. Require a fresh positive margin after earlier rules and demonstrate unchanged loop-carried versions. Otherwise defer.

### Redundant assignments — conditional

- [X] T187 HIGH [US1] After the propagation decision, separate redundant sets from dead sets. First reproduce A162256 `2d0b9f1216d9` (32 → 29 with the recurrence intact), A361374 `a2d6beb79b` at 1,547 and A306720 `c9ac89a273` at 1,233. Add overwritten sources, joins, repeated non-total evaluations and possible writes on previous iterations.
- [X] T188 HIGH [US1] Only with a useful safe subset, add a versioned `redundant-set` switch in `locals.rs` and `mod.rs`. Prove the prior value on every path including typed initialization. Delete only redundant total leaf assignments. Invalidate on source or destination writes, resets and loop interference. Do not compact loop locals.
- [X] T189 HIGH [US1] Apply T140 to both paths, v4 replay and cache restart. Combine with identity-store, liveness, propagation and typed defaults. Exercise initialization cost, literal loads, memory pressure and the ten newly rejected boundary events. Preserve original fallback and independent catalog outcomes.
- [X] T190 HIGH [US1] Apply T142 and document the decision. Require a guarded subset with incremental gains on both panels and no outstanding boundary defect. The zero held increment after other passes and ten new failures argue for keeping the present default unless that changes.

### Adjacent single-use definitions — conditional

- [X] T191 MEDIUM [US1] After propagation and redundant-set decisions, first test A189836 `47d217c6ce9f` as an overlap control. Find a residual non-leaf win before implementation. Test a repeated read, self-reference, source overwrite, intervening statement, lazy branch use, loop update, fallible conversion and a larger slot ordinal that cancels the expected saving.
- [X] T192 HIGH [US1] Only if an independent opportunity remains, add a separately versioned `sink-once` switch in `locals.rs` and `mod.rs`. Require a unique definition and use in the immediately following assignment or return in straight-line code. Prove totality, stable reads and no duplication. Charge every use, local and changed ordinal. Preserve shared computations.
- [X] T193 HIGH [US1] Apply T140 through live and offline paths, replay and restarted caches. Combine with propagation, compaction, cancellation and joins. Verify the 10 versus 14 and 26 versus 22 token sharing controls, and ensure a lazy or repeated use never receives a moved computation.
- [X] T194 MEDIUM [US1] Apply T142 and document rejection if no incremental opportunity remains. The single verified exploration win overlapped propagation. Require genuine new held-back savings and no damage to sharing before recommending a switch.

### Combined decision and documentation

- [X] T195 HIGH [US1] After the individual decisions or structural stop, in `crates/oeis-core/tests/simplification.rs` and `comparison.rs` run seeded adversarial combinations of the remaining rules, each removed in turn, with multiple fits. Reproduce and minimize every new failure including the 16 new first-index losses from arm 37. Preserve the original audit links, traces, limits and correct fallback. Include eager and lazy errors, recurrence state, setup costs and work limits.
- [X] T196 HIGH [US1] After T195, repeat T140 for the final ordered candidate in `tests/test_requalification.py`, `tests/test_tested_cache.py` and `tests/test_comparison_rates.py`. Compare clean admission, offline rebuild, requalification, withdrawal, old-cache rejection, interrupted restart and exact prior reuse. Reconcile every selected binding, verdict, independent qualification, representative and draw. Keep 100% comparison and preserve the validator.
- [X] T197 HIGH [US1] After T196, run `assessment/rewrite_study.py` on fresh complete CPU panels against the last accepted baseline and v4. Apply T142, report each incremental contribution, failures, withheld candidates and structural stopping count. Compare matched throughput and memory as feasibility constraints. Check whether any accepted family is redundant in combination. Drop unsupported changes and reconfirm any revised candidate on fresh groups.
- [X] T198 MEDIUM [US1] After T197, update `specs/004-harden-discovery/results.md`, `quickstart.md` and `contracts/measurements.md` with commands, versions, per-rule guards, examples, measured gains, compatibility, unresolved evidence and explicit enable/defer/reject decisions. Record why generic branch-tail motion, local packing, explicit CSE, Binaryen output and production egg integration remain excluded unless new evidence warrants a separate review. Keep learning claims separate. Do not repin or modify the existing T093 handoff.

## Follow-up after the G84 review

- [X] T199 HIGH [US1] Use all 27 rules with full comparison and original fallback. Give new executables 16 million fuel per input. Keep recorded execution policies for historical replay, comparison and withdrawal.
- [X] T200 MEDIUM [US2] Start a separate v2 tested cache. Avoid automatic use or duplication of obsolete v1 data without deleting rollback or sealed history.
- [X] T201 HIGH [US2] Seal a compact ordered training snapshot against the checkpoint and archive. Keep direct and exhaustive activation for old generations, verification and fallback. Check corruption, continuation, bindings, loop state, aggregates and draw order on CPU.
- [X] T202 HIGH [US2] Reduce safe checkpoint decode cost without relaxing validation or changing search state. Measure local parity and failure handling.
- [X] T203 HIGH [US2] Rehearse one private HIP upgrade and restart with a short real training window. Export compact model evidence, throughput, queues, timeouts and progress. Exercise the same path locally before handoff.
- [X] T204 MEDIUM Document deployment scope, recovery, storage, rollback, results, and the single HIP command. Keep the pinned prior validation available.

## Startup worker allocation after the G84 rehearsal

- [X] T205 HIGH [US3] Define and test a bounded startup controller using measured queue delay, busy time, CPU and memory headroom. Require sustained pressure, one addition at a time, cooldown and a permanent stop for the invocation.
- [X] T206 HIGH [US3] Integrate opt-in growth with real solver and check workers, scheduling, reporting and recovery. Preserve fixed launches, pending jobs, failure handling, the two fast workers and the cross-admission cap.
- [X] T207 HIGH [US3] Compare settled proposal and optimizer rates, direct latency, resources and failures on matched local trials. Separate startup, retain the measurements and document the combined HIP follow-up.

## Final recovery and workstation follow-up

Work in order. Add regression tests before each code change. Preserve the fixed
worker default, existing checkpoint commitments and full simplification checks.

- [X] T208 HIGH [US3] Batch at most 64 parent prompt reads per request in `run.py` and `workers.py`. Test ordered validation, cancellation and precise mid-batch errors with the recovery worker.
- [X] T209 HIGH [US3] In `state.py`, `qualification.py` and `novelty.py`, reuse checks on at most 16 identical index lists within one capture or restore and reuse the canonical digest prefix. Verify malformed inputs, per-record integrity, snapshot parity and local cost.
- [X] T210 HIGH [US4] Extend the worker study for one measured startup on HIP, alternating settled comparisons with 2/16/12 and matched controlled replay. Test rate, latency, memory, work, failure and budget guards and expose uncertainty.
- [X] T211 HIGH [US3] Combine this study with one private upgrade, save and fresh restart in `scripts/rehearse-004-hip.sh` and `scripts/rehearse_004.py`. Retain timing breakdowns, progress, diagnostics and one small review ZIP. Exercise the combined path on CPU.
- [X] T212 MEDIUM Run the integrated Rust, Python CPU and installed-package checks. Record results, limitations and a single pinned workstation command in the Spec 004 documentation.
- [X] T213 HIGH [US3] Review the returned combined HIP ZIP for exact continuation, restart and save costs, settled worker parity and failure causes. Document conclusions and any remaining uncertainty in `results.md` before closing Spec 004.

### Regression found during T212, required before the handoff

- [X] T214 HIGH [US1] Repair the G52 assessment helper's fuel mismatch without changing the new-program budget. Rebuild both sides and rule trials with the pinned G52 limits, reject mixed or tampered packages, and rerun the seven evidence-dependent Python checks.

## Phase 13 — Maintenance setup

Keep these follow-ups in Spec 004. HIGH marks specialist work. Keep T224–T226
together for correctness and throughput, T228–T230 for training continuity and
T231–T234 for operational safety. MEDIUM covers bounded studies, inventory and
integration checks. Tasks describing workstation operations do not grant approval.

- [X] T215 MEDIUM Run the CPU baseline in `specs/004-harden-discovery/quickstart.md` at the implementation revision. In `specs/004-harden-discovery/results.md` record the native build, rule set, local data coverage and known dependencies of the current launch and T213. Keep the pinned rehearsal intact.

## Phase 14 — Shared test inputs

- [X] T216 HIGH Extend existing fixtures in `tests/conftest.py` with a small stopped publication covering multiple winners for one entry, an improved binding, a winning fallback, a merge, prior partials, pending work, earlier evidence and two model generations. Record expected winners and credit independently of the converter.

**Checkpoint.** Inspect the fixture with the current reader. The following CPU
studies and tests can proceed independently using local evidence.

## Phase 15 — US4 · Measure loss of variation (P1)

**Goal.** Determine when a random contribution disappears and whether useful
work is lost. Follow [SC-017](spec.md#measurable-outcomes).

- [X] T217 [P] [US4] MEDIUM Add controls in `tests/test_proposal_loss.py` for adding zero, adding one, partial erasure, an invalid or unchanged edit, declaration removal, prior duplicates, slot remapping and a useful refit of the same form. Check denominators and unchanged live RNG.
- [X] T218 [US4] HIGH Use `assessment/proposal_loss.py` to implement [data-model.md `ProposalObservation.outcome`](data-model.md#maintenance-records). Recheck the pilot and sample production-size draws, visible parents, ordinary and stateful mutations, refits and transfers. Apply the [measurement contract](contracts/measurements.md#loss-of-random-variation) with separate uncertainty by source.
- [X] T219 [US4] HIGH On affected strata, especially independent draws, compare the current stream with bounded offline redraws in `assessment/proposal_loss.py`. Record useful diversity, time, fitting work, verification, remaining bias and a keep or investigate decision in `specs/004-harden-discovery/results.md`. Leave live sampling unchanged.

**Independent test.** T217 distinguishes reversions from partial changes and useful
fits. Reconcile all generated attempts. State which conclusions survive matching
the prompt and budget.

## Phase 16 — US3 · Protect model generations and identify disposable data (P1)

**Goal.** Know what each old root uniquely supplies before reclaiming space.

- [X] T220 [P] [US3] HIGH Add `tests/test_retirement.py` cases for duplicate generation numbers across runs, failed exports, corrupt weights, recoverable and missing bundles, hard links, changed paths, a busy run and a conversion root supplying required history.
- [X] T221 [US3] HIGH Implement [data-model.md `ModelCopy.publication`](data-model.md#maintenance-records) with `src/oeis_learn/state.py`, `src/oeis_learn/learning.py` and `assessment/collector.py`. Inventory published generations across roots, recover missing companions when possible, verify independent scoring and prevent future rotation of the only usable copy after export failure.
- [X] T222 [US3] HIGH Implement [data-model.md `Retirement.item`](data-model.md#maintenance-records) in the temporary `scripts/maintain_004.py`. Default to a read-only list of owned HIP tests, conversions, caches, scratch, old databases, images and containers. Trace dependencies and unique bytes. Test applying an approved subset on fixtures, rejecting stale, busy, shared or unsafe items.

**Independent test.** Hide the source databases, load and score all recoverable
models, flag gaps and show that a second cleanup of a disposable fixture is harmless.

## Phase 17 — US2 · Convert the winners and retrain (P1)

**Goal.** Meet [SC-015–016](spec.md#measurable-outcomes) without a second full
copy of the source. Use [FR-031–033](spec.md#maintenance-after-the-rehearsal).

- [X] T223 [P] [US2] HIGH Build a serial reference and fault cases in `tests/test_maintenance.py`. Cover 10M source limits, missed rewrites, changed bindings, merged winners, failures, out-of-order workers, disk exhaustion, restart during training, a moved head and missing history. Capture expected comparisons, qualifications and ordinary continuation.
- [X] T224 [US2] HIGH Resolve [data-model.md `MaintenanceInput.winner`](data-model.md#maintenance-records) in `src/oeis_learn/rebuild_inventory.py` and `src/oeis_learn/training_snapshot.py` from the locked read-only pin. Reconcile counts, order and winning audit identities against verified membership. Test stale flags and exclude ancestral programs from evaluation.
- [X] T225 [US2] HIGH Batch the 27-rule evaluation in `src/oeis_learn/rebuild.py`, `src/oeis_learn/rewrite.py` and `crates/oeis-core/src/binding.rs`. Lower both sides at 16M fuel per input and 64 MiB. Share authenticated reads and exact native work, bound worker queues by memory, compare every changed pair, exercise fallback, preserve failure reproducers and independently qualify the selection.
- [X] T226 [US2] HIGH Persist [data-model.md `MaintenanceInput.outcome`](data-model.md#maintenance-records) through `src/oeis_learn/rebuild.py` and `src/oeis_learn/compact.py` using one batched writer. Test exact resume, backpressure, deterministic regrouping and provenance with no expanded intermediate database. Report losses, retries and unresolved inputs separately.
- [X] T227 [US2] HIGH Measure a small worker and batch grid on representative CPU inputs in `scripts/benchmark-clean-state.py`. In `specs/004-harden-discovery/results.md` compare serial parity, bottlenecks, sustained input rate, memory, I/O, WAL, temporary bytes and projected time and space by stage. Tune the largest costs and retain a defensible default.
- [X] T228 [US2] HIGH In `src/oeis_learn/clean_state.py` and `src/oeis_learn/compact.py` preserve required history once, seal verified membership, rebuild witnesses and donors and transfer the learner, optimizer, RNG, cursor, parents, pending work and credit. Exercise replay, withdrawal, listing and restart with all retiring roots absent.
- [X] T229 [US2] HIGH Implement [data-model.md `TrainingBlock.progress`](data-model.md#maintenance-records) with `src/oeis_learn/run.py` and `src/oeis_learn/learning.py`. Apply the [initial draw budget](plan.md#convert-and-retrain-once), ordinary weighting and periodic saves. Isolate queued discovery, refresh version-dependent state and prove interrupted versus uninterrupted CPU parity, including the next normal update.
- [X] T230 [US2] HIGH Integrate the [stopped operation](contracts/operator.md#stopped-maintenance) in `scripts/maintain_004.py` and `scripts/maintain-004-hip.sh` with T221–T222. Rehearse the complete invocation on CPU, including progress, ETA, pin and capacity checks, compact reporting, fixed-panel scores, interruption and a disposable discovery, save and reopen check. Run CI and installed-package checks before issuing the pinned command in `specs/004-harden-discovery/quickstart.md`.

**Independent test.** On the stopped fixture, compare serial and parallel outcomes
and restored state. Reject a stale source and partial output. Match pending work,
credit and the configured number of training updates after interruption.

## Phase 18 — US3 · Validate on HIP and retire old installations (P1)

**Goal.** Keep operator effort low and retain a working source until the new
installation has proved it can stand alone. Follow [SC-018](spec.md#measurable-outcomes).

- [X] T231 [US3] MEDIUM After T213, review the HIP inventory from `scripts/maintain_004.py`. Include it in the normal preflight. If space is tight, identify disposable tests for earlier approved removal. Protect the source, all model generations, dependencies and unresolved diagnostics. Record any extra intervention in `specs/004-harden-discovery/workstation-results.md`.
- [X] T232 [US3] HIGH Use the T230 invocation in `specs/004-harden-discovery/quickstart.md` for the authorized stopped build and training block. Review the compact result in `specs/004-harden-discovery/workstation-results.md`. Reconcile all inputs, explain every loss, verify scoring and continuation, and report elapsed time and peak extra and total disk against the planning goals. Leave the old launch selected.
- [X] T233 [US3] HIGH On explicit approval, use `src/oeis_learn/clean_state.py` and `scripts/run-hip.sh` to recheck both heads under lock and select the verified candidate. Record rollback and the first normal training, save and fresh restart checks in `specs/004-harden-discovery/workstation-results.md`. Preserve both installations on failure.
  - [X] Implement and rehearse the approved operator in `scripts/switch-004-hip.sh`, `scripts/switch_004.py` and `scripts/switch_004_check.py`. Include reversible selection, older-model evidence, state consolidation and interruption tests in `tests/test_switch_004.py`. Document the backup layout in `README.md`.
  - [X] Review the live HIP ZIP, exact publications, restart, rollback, legacy files and relocation exceptions. Record the workstation results before closing T233.
- [X] T234 [US3] HIGH After T233, verify models, replay and recovery without retiring roots. Apply only the explicitly approved, rechecked list through `scripts/maintain_004.py`. Keep the active database and its recovery points. Recheck retained assets and record actual reclaimed bytes and remaining exceptions in `specs/004-harden-discovery/workstation-results.md`.
  - [X] Implement and rehearse one review-only HIP invocation in `scripts/review-004-retirement-hip.sh`, `scripts/review_004.py` and `scripts/review_004_check.py`. Exercise the checks and failure paths in `tests/test_review_004.py`. Record the accepted loss of original G1–G80 separately from the complete later series.
  - [X] Review the HIP evidence and inventory, including any unavailable or changed paths, retained dependencies, historical replay, model scores, disposable update and restart. Reconcile the three held test directories with earlier uploads and document conditional checks in [workstation results](workstation-results.md#proposed-cleanup-list).
  - [X] Obtain approval for the exact paths, aliases, retained evidence and resource identities listed at `976bf8d2`, including the three conditional directories subject to their checks.
  - [X] Implement and rehearse one cleanup and verification command in `scripts/retire-004-hip.sh` and `scripts/retire_004.py`. Reuse the inspection, locking and copy helpers in `scripts/maintain_004.py` and `scripts/review_004.py`. Exercise changed identities, protected data, interruption and repeat behavior in `tests/test_retire_004.py`.
  - [X] Review the HIP cleanup return. Confirm the checks before removal, retained evidence, surviving G3 recovery, scoring and replay. Record the measured space change and any exceptions in [workstation results](workstation-results.md#hip-cleanup-return).

**Independent test.** Rehearse the whole sequence on disposable directories,
including a changed selection, missing export and failed restart. Each must protect
the last usable copy. No destructive action belongs to the validation command.

## Phase 19 — US3 · Support one workflow (P1)

**Goal.** Keep one supported format and the smallest set of tools with a
demonstrated ongoing use. Use the [retirement plan](plan.md#retire-installations-and-duplicate-code).

- [X] T235 [P] [US3] MEDIUM Map active consumers in `README.md`, `Dockerfile`, `pyproject.toml` and `.github/workflows/`. Record the last compatible revision for each retired operation. Add `tests/test_retirement.py` checks for read-only rejection of unsupported formats, actionable guidance and the retained public commands.
- [X] T236 [US3] HIGH After verified migration, consolidate format handling in `src/oeis_learn/cli.py`, `src/oeis_learn/state.py`, `src/oeis_learn/archive_reader.py` and `src/oeis_learn/clean_state.py`. Remove obsolete readers, writers, conversion branches and compatibility flags. Keep integrity validation, independent evidence replay, model scoring and complete-predecessor recovery.
- [X] T237 [US3] HIGH After the final reports, retire `scripts/maintain_004.py` and `scripts/maintain-004-hip.sh`. Remove spent studies and scripts from `assessment/` and `scripts/`, obsolete instrumentation from `src/oeis_learn/` and unused fixtures from `tests/`. Update packaging and CI. Keep essential regression coverage, failure reproduction, queue and worker monitoring, supported recovery, installed and HIP smoke tests. Verify each retained diagnostic has a current use.

**Independent test.** Start, save, interrupt, recover, list, monitor, replay and
score from an installed package without historical tooling. Check that a retired
database is unchanged after an attempted open.

## Phase 20 — Final checks

- [X] T238 MEDIUM Run the retained Rust, Python CPU, installed wheel and launcher checks from `.github/workflows/cpu.yml` and `.github/workflows/workstation.yml`. Align `README.md` and `specs/004-harden-discovery/quickstart.md` with the single supported workflow. Mark historical commands with their revisions and close FR-031–036 in `specs/004-harden-discovery/results.md` only on recorded evidence.

### Maintenance dependencies and parallel work

- **First useful result.** T215–T219 give a CPU-only answer on random proposals.
  This study requires no conversion or change to live search.
- **Parallel work.** After T216, start T217, T220 and T223 together. Run
  T218–T219 independently of the archive work. T221–T222 and T224–T227
  can proceed in parallel. Coordinate changes to `scripts/maintain_004.py` at
  T230. T235 can start once T222 establishes what must be retained.
- **Conversion.** T224–T229 use the serial controls in T223. T228 also needs
  the dependency inventory from T222. T230 combines those paths. T213 and T230
  precede T231–T234. T231 normally shares T232's invocation. Space or safety
  issues may require a pause and resume.
- **Removal.** T233 and T234 are separate decisions. T236 depends on T234 and
  T235. T237 follows T219, T234 and T236. T238 checks the final installation.
  Preserve pinned commands in Git and leave missing evidence open.
