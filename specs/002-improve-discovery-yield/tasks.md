---
description: "Implementation tasks for improving discovery yield on the training workstation"
---

# Tasks: Improve discovery yield on the training workstation

**Inputs** · [Specification](spec.md) · [Implementation plan](plan.md) · [Research decisions](research.md) · [Data model](data-model.md) · [Workstation contracts](contracts/workstation.md) · [Validation runbook](quickstart.md)

The first release combines solver recovery, external replay, compact model publication and a short diagnostic capture. The second decision evaluates three policy changes together on the main run.

## Format

Each task has one ID. A story label identifies its user outcome. Tasks marked `[P]` can run together in the pairs listed under [parallel examples](#parallel-examples). The focused regressions below extend existing suites. Exercise the missing behavior before implementing it, then run the same assertions against the change.

## Path Conventions

Code and test paths are relative to the repository root. The [offline workstation collector](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/assessment/collector.py) is referenced as `$COLLECTOR` in the runbook. The G58 `core.tar.zst` contains the historical live sampler and the recorded visible panel. `$REPORT` is the operator’s existing output directory.

## Phase 1: Setup (Shared Infrastructure)

- [X] T001 Prepare the existing CPU build and a disposable state using `.github/workflows/cpu.yml` and `specs/002-improve-discovery-yield/quickstart.md`. Keep one small provenance-labeled input fixture under `tests/fixtures/` for the existing native and Python tests. Take A254294’s structure and three signed inputs from the cursor 195440939 handoff and A010034’s visible pairs from `first-generation-examples.jsonl`. For A003462 and A019482 copy the 20 visible and 80 independent indexed terms from `panel-visible.jsonl` and `panel-evaluation-only.jsonl`. Use the existing `tests/conftest.py` catalog helper. Keep reserved terms in the audit fixture and derive expected answers from the recorded terms. Ordinary CI must run these cases offline from the checkout. Time representative successful fits, including a slow valid fit, with the current native fitter or use the recorded workstation timings to choose a finite default with headroom.

## Phase 2: Foundational (Blocking Prerequisites)

- [X] T002 Wire the three [run options](contracts/workstation.md#run-configuration) through `src/oeis_learn/cli.py`, `src/oeis_learn/run.py` and `scripts/run-hip.sh`. Use the T001 deadline, default to `baseline`, and expose a single `trial` switch. Extend `tests/test_status.py` for invalid limits, wrapper forwarding, legacy defaults and settings history at the first affected publication. Baseline must reproduce the existing choices and RNG sequence.
- [X] T003 In `src/oeis_learn/run.py`, start optional capture when ordinary search begins. Give selected solver cases, whole fast batches and whole recipient probes the same fresh output directory and shared 30-second/16-MiB limit, with at most four solver cases. Select independently of search RNG. Apply both caps to all streams, including concurrent temporary writes, and reserve room for outcomes. Close on the first bound, keep only complete records and report truncation or failure. A capture error leaves training usable. [Bounded diagnostic files](contracts/workstation.md#bounded-diagnostic-files)

**Foundation checkpoint.** The existing entry points accept the new settings and a disposable run can exercise the bounded capture.

## Phase 3: User Story 1 - Resume training and recover from a stalled fit (Priority: P1) · MVP

**Goal.** Reclaim a stuck solver, preserve completed work and replay the exact visible input.

**Independent test.** On a disposable older save, stall a started member of a batch and race a second case’s completion against expiry. The first ordinary report shows one timeout for the interrupted fit. Unstarted peers and the next healthy job finish once across resume. Replay the inconsistency, satisfiable control, 173-bit slope and exhausted-work cases. [SC-001 and SC-002](spec.md#measurable-outcomes)

### Focused regressions

- [X] T004 [P] [US1] Extend the cancellation fixture in `tests/worker_fixture.py` and `tests/test_search.py`. Cover a queued fit, pre-query and in-check stalls, and an extraction stall after a solver response with capture off and the coordinator busy. Assert the coarse last confirmed stage, elapsed time, a ready completion at expiry and a healthy successor. Save and resume mid-batch and check the next report, one terminal outcome per started attempt, ordered unstarted peers and worker replacement.
- [X] T005 [P] [US1] Exercise native fitting and the planned external replay in `crates/oeis-core/tests/fitting.rs` and `tests/test_discovery.py`. Use T001’s A254294 modulo-4 oracle and −22 control, A010034’s exact 173-bit slope, intentional work exhaustion and a selected case that submits a query. Test original direct replay, a pre-query exit, and time/byte/I/O capture failure at the check while training continues. The preserved request remains replayable. Any offline reconstruction is labeled separately. Check exact bindings and distinct exhaustion and wall-timeout causes. [Replay oracles](quickstart.md#exercise-the-failure-and-learning-boundaries-on-cpu)

### Implementation

- [X] T006 [P] [US1] Enforce the acknowledged per-cursor deadline in the existing solver relay and slot cancellation path in `src/oeis_learn/workers.py`. Send one solver member of the assigned batch at a time. Cover the full acknowledged fit through extraction, using its coarse stage outside capture. At expiry drain a complete ready reply, recheck attempt and worker, interrupt the still-active fit, wake the owner and return unstarted peers in order. Keep fast-worker batching intact. [ActiveAttempt.identity, ActiveAttempt.started_ns, ActiveAttempt.deadline_seconds, ActiveAttempt.stage][fit]
- [X] T007 [P] [US1] In `crates/oeis-core/src/fit/mod.rs`, `crates/oeis-core/src/fit/smt.rs` and `crates/oeis-core/src/binding.rs`, expose stage and native outcome for a selected request. Save the actual assertions, variable mapping and effective settings atomically before the live check within T003’s remaining budget. Retain the request on failure, label the cause and preserve the ordinary affine, residue and Z3 work paths. [ReplayCase.provenance, ReplayCase.query, ReplayCase.capture_status][fit]
- [X] T008 [US1] Connect the two paths in `src/oeis_learn/workers.py` and `src/oeis_learn/run.py`. Enroll only a fully committed visible request before dispatch and distinguish subset retries. Drain terminal receipts before reporting or saving, count a timeout once as an inconclusive worker failure, and carry sparse receipts through successful publication and legacy resume using the existing generation metadata in `src/oeis_learn/state.py`. [ScheduledAttempt.identity, ScheduledAttempt.structure, ScheduledAttempt.visible_pairs, ReplayCase.request][fit] · [TimeoutReceipt.attempt, TimeoutReceipt.elapsed, TimeoutReceipt.stage, TimeoutReceipt.cause, Generation.timeout_receipts][fit]
- [X] T009 [US1] Add `scripts/replay-fit.py` with the [two replay modes](contracts/workstation.md#external-fit-replay). Run each case in a fresh child using the recorded build, a finite wall deadline and Linux address-space limit. Re-evaluate returned integers on the original visible pairs. Emit one JSONL outcome with stage, elapsed time and a supported cause. Run T004–T005 plus a disposable clean resume through a later publication.

**Checkpoint.** The operator can recover a slot and investigate a selected request offline from the same build.

## Phase 4: User Story 2 - Explain a change in discovery rate (Priority: P2)

**Goal.** Use published counts, frozen weights and a bounded handoff sample to distinguish a yield change from time lost in the pipeline.

**Independent test.** Published-status deltas reproduce 19.41 and 10.39 new full IDs/hour in the two G58 reference windows, and 3.27 and 1.81 per million submissions. Across both windows, 120 original and 92 cross-target first solves reconcile to 212 distinct IDs. A compact model alone reproduces the fixed CPU scores. A joined fast batch identifies the longest wait with work ready and the coordinator activity during it. [SC-002, SC-003 and SC-006](spec.md#measurable-outcomes)

### Focused regressions

- [X] T010 [P] [US2] Extend `tests/test_recovery.py` and `tests/test_model.py`. At the source, reject a stale digest after generation reuse, a partial export or an incomplete publication. After validation, reproduce fixed-prompt scores at reference precision in a clean directory with just compact weights and prompts. Cover failed optional export and legacy recovery.
- [X] T011 [P] [US2] Extend `tests/test_search.py` and `tests/test_cross_target.py` with enqueue before batch selection, missing pre-capture enqueue, siblings, delayed collection, a queue that becomes eligible later, an unsampled next dispatch and a repeated recipient. Check complete versus truncated observations, actual skip reasons, and identical ordinary choices and admission with capture enabled or disabled.

### Implementation

- [X] T012 [P] [US2] Export the frozen joint CPU weights from `src/oeis_learn/learning.py` and `Archive.publish` in `src/oeis_learn/state.py`. Reuse the full bundle’s digest and matching model version. Flush and atomically publish `model-XXXXXXXX.pt` only after the summary commits. Keep optional export failure independent of recovery. [PublishedModel.key, PublishedModel.compatibility, PublishedModel.weights][model]
- [X] T013 [P] [US2] Trace one fast cursor from coordinator enqueue and dispatch through worker receipt, native start/finish, coordinator receipt and the next dispatch on that worker in `src/oeis_learn/workers.py` and `src/oeis_learn/run.py`. Retain bounded enqueue times only during capture. Join the final sibling to the next dispatch on the same incarnation regardless of sampling. Separate free-and-ready time from empty-queue or sibling time, mark missing intervals, and correlate with decode/train/poll spans on the same monotonic clock. In the same capture, emit actual recipient dispositions for whole sampled probes to `hits.jsonl`. [Trace and hit records](contracts/workstation.md#bounded-diagnostic-files)
- [X] T014 [US2] In the external `assessment/collector.py`, separate source publication validation from standalone scoring of one compact model and saved prompts. Dispatch offline modes before live-container discovery. Use exact publication receipts and retain completed rows, attempted/completed counts and available memory-event evidence on probe failure. Support a verified legacy extraction or a single digest-checked copied full save. Join `trace.jsonl` through the last sibling. Summarize complete probes as capacity-skip events, distinct skipped IDs and distinct unarchived 20/20 skips. Reuse `scripts/compare-status.jq` to reconcile first-full routes, separate short IDs and alternative structures, and compute all runbook rates, including original-route full IDs/hour. Check the raw counters at both endpoints and test missing start/end counters, zero numerators, zero denominators and incomplete route tags. [ObservationWindow.endpoints, ObservationWindow.settings, ObservationWindow.time, ObservationWindow.counts, ObservationWindow.rates][window]
- [X] T015 [US2] Follow `specs/002-improve-discovery-yield/quickstart.md` for the maintenance rollout after T009 and T014. Run the existing CPU gates, resume the latest complete main save in baseline mode, reconcile outstanding work and counts, replay A004972 and A003860, and take one short capture outside the yield windows. Reproduce G44–G51 and G51–G58 from existing statuses. Record the largest observed wait and the distinct-recipient counts. If the trace identifies a candidate speedup, benchmark the indicated path, such as `src/oeis_learn/workers.py` or `src/oeis_learn/writer.py`. Include it when the fixed workload runs faster with identical legal choices, order, outputs, fairness, malformed-input handling and recovery. Otherwise close this task with the observation. [G81 workstation evidence](#t015-workstation-evidence)

**Checkpoint.** The maintenance release has a usable recovery point, a compact model and evidence for the first throughput decision.

## Phase 5: User Story 3 - Try a more productive search policy on the main run (Priority: P3)

**Goal.** Make state-carrying programs reachable, teach from independently verified alternatives, and direct some optional checks to distinct unsolved IDs. Try all three under one switch.

**Independent test.** A seeded production edit of a return-only parent yields a live A003462 accumulator passing all 100 original positions. A solved ID with two verified alternatives retains both, and repeated exact hits occupy at most one reserved slot per recipient. A paired frozen probe reports retention and verified fresh IDs, including zero. [SC-004 and SC-005](spec.md#measurable-outcomes)

### Focused regressions

- [X] T016 [P] [US3] Exercise the typed edit in `crates/oeis-core/tests/language.rs` and through production fitting and independent WASM admission in `tests/test_discovery.py`. Use T001’s A003462 fixture from a return-only parent. Cover two coupled locals, signed indices, dead updates, slot-independent loop bounds and token/fuel limits. Include an update with the sole use of the first fitted slot and a different surviving slot. Ground the whole verified binding first, neutralize that update, and require two valid, different integers at the same visible index. T001’s A019482 control must fail its reserved check.
- [X] T017 [P] [US3] Extend `tests/test_learning.py` and `tests/test_cross_target.py` for uniform ID choice, ordinary and live-state alternatives, full/short weighting, repeated recipient IDs and different bindings at capacity. Exercise newly accepted entries, a short entry with 20 visible terms, ordinary checker priority and save/resume across both switches. Start trial with eight legacy general jobs. After one completes, admit one reserved job alongside seven inherited general jobs. Check requeue and exactly-once completion after reverting.

### Implementation

- [X] T018 [P] [US3] Extend the Rust typed editor in `crates/oeis-core/src/grammar.rs` and its batched entry point in `crates/oeis-core/src/binding.rs`. Declare and initialize an accumulator in a return-only parent, update it in a loop whose bound is independent of fitted slots, and return it. Allow composition across locals, round-trip the whole tree and use existing execution to ground the whole binding before cloning and neutralizing the selected update. Test both variants at identical visible indices and limits. [Program.locals, Program.body, Program.result, Program.parameters][program] · [StatefulEligibility.witness][program]
- [X] T019 [P] [US3] Reserve two of the eight optional slots for distinct qualifying recipients in `Run.accept_hits` in `src/oeis_learn/run.py` and the existing queue in `src/oeis_learn/workers.py`. Inspect the complete producer hit list before fanout, preserve visible-parent updates, original checker priority and general slots for alternatives. Apply the six-general/two-reserved split only at new admission within eight total. Let inherited jobs drain in place. Preserve reservation on requeue and release once at completion or cancellation. Restore pending jobs and reservations across either switch. [RecipientAudit.key, RecipientAudit.recipient, RecipientAudit.reserved][audit]
- [X] T020 [US3] Use T018’s visible witness to cache eligible verified alternatives per ID in `src/oeis_learn/state.py`. Draw solved IDs uniformly, then apply the quarter-share when an eligible alternative exists within the chosen ID. Retain the training weights and parameterized targets in `src/oeis_learn/learning.py`. Reuse archived binding validation for legacy entries and keep unconfirmed alternatives in the ordinary pool. [VerifiedAlternative.key, VerifiedAlternative.target, VerifiedAlternative.executable, VerifiedAlternative.prompt, VerifiedAlternative.reserved_count, StatefulEligibility.by_entry][program]
- [X] T021 [US3] Wire all three mechanisms to the shared policy in `src/oeis_learn/run.py`. Give one eighth of eligible local mutation slots to T018 while retaining ordinary edits, refits, independent draws and transfer. Preserve prior source/parent credit in `src/oeis_learn/attribution.py`, including existing operation-bit positions. Check the normal proposal and follow-up paths and prove a baseline restart retains trial discoveries, learning and submitted jobs.
- [X] T022 [US3] Add `--freeze-panel` and `--compare-frozen` to the external `assessment/collector.py` using T014’s reader. Compare on CPU against a read-only catalog even when training is stopped. Require the exact baseline-start status, state and fresh seed. Test with a newer head present. Pin membership to the requested generation, excluding the 11 known witnesses and A019482. Derive each endpoint’s exposure from its own as-of archive, including matched forks. Use paired visible prompts and budgets, freeze each fitted candidate before independent verification, and use the visible update-effect check. Report per-ID older-target loss, distinct verified fresh IDs and live-state draws by exposure, including IDs unarchived at both endpoints. Keep attempted/completed counts, completed zeros and missing rows distinct. Exercise both modes after the training container has exited. On a small fixture, equal snapshots must reproduce equal scores and a reserved failure must earn zero verified IDs. [FrozenPanel.selection, FrozenPanel.inputs, FrozenPanel.outcomes][window]

**Checkpoint.** The combined policy and external probe are ready for a main-run comparison. The independent fixture results are sufficient to begin that comparison.

## Phase 6: Polish & Cross-Cutting Concerns

- [X] T023 Use `.github/workflows/cpu.yml` and `specs/002-improve-discovery-yield/quickstart.md` to verify the integrated build, reusing passing checks from that revision. Before either window, record equal target active durations, the stopping rule, the meaningful overall-rate margin and both numeric loss limits. Verify a clean shutdown and later complete publication on the comparison build. Confirm T015’s archived replays and complete panel preparation before measured training. Freeze the panel against that exact opening status and record its receipt in `$REPORT/panel.json`.
- [X] T024 Use `scripts/run-hip.sh` and `specs/002-improve-discovery-yield/quickstart.md` to verify a clean, advancing baseline end, copy that stopped state outside the live directory before rotation, and switch directly to the combined trial. Verify the same image, settings and stopping rule. After its clean endpoint, compare the two exact endpoint snapshots. Use `scripts/compare-status.jq` for raw deltas and the published-window rates. Record settings, generations, interruptions and wall versus active time in the operator’s report.
- [ ] T025 Record one keep/revert decision in `$REPORT/decision.md`. Apply the predeclared margin and original-route/older-target limits to comparable endpoints as specified in SC-005. Record keep, revert or inconclusive, with the raw guardrails. Report full IDs/million submissions and recipient first-full IDs per 1,000 completed recipient audits and per active hour. If ambiguity could reverse the decision, use one matched comparison from the preserved state, reusing a valid main-run arm or running independent copies sequentially in reversed order where practical. Score only missing rows for the actual matched endpoint digests and fixed inputs. An incomplete necessary guardrail cannot justify adoption. Prefer baseline if still inconclusive. Resume the chosen policy from the **latest complete main save** with `scripts/run-hip.sh`. [Decision rule](spec.md#measurable-outcomes)

## Dependencies & Execution Order

```mermaid
flowchart TD
    S["Shared setup and settings"] --> A["US1 · Solver recovery and replay"]
    S --> B["US2 · Publication and diagnostics"]
    S --> C["US3 · Policy mechanics"]
    A --> M["Baseline maintenance capture"]
    B --> M
    B --> F["Frozen panel probe"]
    C --> F
    F --> W["Main-run windows and decision"]
    M --> W
```

| Work | Prerequisites and handoff |
| --- | --- |
| Setup and foundation | T001 → T002 → T003. The fixed CLI and capture contract let each story use its own fixtures. |
| US1 | T004–T005 cover the boundaries. T006 and T007 can follow together, then T008 integrates them and T009 verifies the complete path. |
| US2 | T010–T011 cover the boundaries, then T012 and T013 can proceed together. T014 consumes both outputs. T015 uses the accepted US1 build and T014. |
| US3 | T016–T017 precede T018 and T019. T020 uses T018. T021 integrates T018–T020. T022 needs T014’s snapshot reader and T018’s update check. |
| Main run | T023 follows T015, T021 and T022. T024 follows T023, then T025 decides from the two published endpoints. Keep the capture and any speedup benchmark outside both windows. |

### Requirement coverage

| Requirement | Implementation tasks | Acceptance |
| --- | --- | --- |
| FR-001 · Bound the started solver fit | T001–T002, T006, T008 | T004, T009, T015 · SC-001, SC-002 |
| FR-002 · Replay a selected request or submitted query | T003, T007–T009 | T005, T009 · SC-001 |
| FR-003 · Export a complete joint model | T012, T014 | T010, T015 · SC-002 |
| FR-004 · Trace the coordinator–worker handoff | T003, T013–T014 | T011, T015 · SC-006 |
| FR-005 · Compare frozen models on fixed prompts | T014, T022 | T023–T025 · SC-004, SC-005 |
| FR-006 · Construct stateful programs | T018, T021 | T016, T024 · SC-004 |
| FR-007 · Train on verified stateful alternatives | T018, T020–T021 | T017, T024–T025 · SC-004, SC-005 |
| FR-008 · Prioritize distinct unsolved recipients | T003, T013–T014, T019, T021 | T011, T015, T017, T024–T025 · SC-005 |
| FR-009 · Qualify a measured speedup | T015, if the capture identifies a candidate | T015 · SC-006 |
| FR-010 · Try or revert the bundle on the main run | T002, T021, T023–T025 | T014, T023–T025 · SC-003, SC-005 |

## Parallel Examples

| Story | Work that can proceed together after its prerequisites |
| --- | --- |
| US1 | T004 cancellation fixture with T005 replay fixtures. Then T006 Python solver supervision with T007 Rust query capture. |
| US2 | T010 model publication regressions with T011 handoff/recipient regressions. Then T012 model export with T013 worker/coordinator capture. |
| US3 | T016 grammar/admission regressions with T017 training/queue regressions. Then T018 native structural editing with T019 Python recipient scheduling. |

When overlapping stories, serialize edits to the shared worker, coordinator, bindings, collector and test files. The examples above pair disjoint files within each story.

## Implementation Strategy

**MVP.** T001–T009 deliver a recoverable solver and bounded external replay, independently demonstrable on a disposable save. US2 joins that work in the maintenance release. US3 can be developed and checked on fixtures while maintenance is running. Use the same integrated build and unrelated settings for both measured windows.

**Follow-ups.** Keep other opportunities on the existing evidence triggers. Isolate a policy component only to explain a specific regression. [Spec follow-up decisions](spec.md#when-to-take-the-remaining-improvements)

[fit]: data-model.md#solver-attempt-and-timeout
[model]: data-model.md#published-model
[program]: data-model.md#stateful-edit-and-verified-training-alternative
[audit]: data-model.md#optional-recipient-audit
[window]: data-model.md#observation-window-and-frozen-panel

## Phase 7: Convergence

- [X] T026 CRITICAL Keep the acknowledged solver deadline active while receiving the entire result frame in `src/oeis_learn/workers.py`. With a real pipe, pause a worker after the frame header, verify one timeout and ordered recovery of unstarted peers, and retain the existing complete-reply-at-expiry case per Constitution V, FR-001, SC-001, T004 and T006 (contradicts)
- [X] T027 CRITICAL Preserve terminal results accepted after an hourly publication in `src/oeis_learn/run.py`. Exercise a timeout arriving during serialization with a clean stop in the same iteration. The final report and durable state must agree, and resume must exclude the timed-out cursor. Retain the single-publication case when no work changed per Constitution V, FR-001, US1/AC2, T004 and T008 (contradicts)
- [X] T028 CRITICAL Move compilation and execution of stateful eligibility witnesses off the training coordinator in `src/oeis_learn/state.py`. Bound the work taken from a backlog of alternatives, cache confirmed witnesses, and keep unconfirmed rows eligible for ordinary draws. Stall native compilation in a disposable regression and verify that training, reporting and saving can continue per Constitution V, FR-007 and T020 (contradicts)
- [X] T029 Enforce the shared capture cutoff during slow I/O in `src/oeis_learn/assessment.py` and `src/oeis_learn/workers.py`. Keep the coordinator and the active solver watchdog responsive while a diagnostic write is stalled, bound concurrent staging, and retain committed requests. Exercise an in-flight write across expiry and make a missing final status observable to the maintenance handoff per FR-002, FR-004, T003 and T007 (partial)
- [X] T030 Bind the exact SMT body written at the live check to its case and verify its integrity in `scripts/replay-fit.py` before direct replay. Change one valid numeral in an otherwise intact captured query and require an inconclusive result for that file while full-request replay still checks the original binding per FR-002, US1/AC3, T005, T007 and T009 (partial)
- [X] T031 Verify the compact encoder and writer contents against independently recorded evidence from the exact publication in `src/oeis_learn/state.py`. Exercise a one-bit change to a finite tensor that retains the publication metadata, shape and dtype. Reject the altered model at the source and preserve standalone scoring of the validated model after checkpoint rotation per FR-003, US2/AC3, T010 and T012 (partial)
- [X] T032 Supply an identifiable external `assessment/collector.py` that implements the maintenance commands invoked by `quickstart.md`. Exercise capture summarization, raw status comparison, source validation, standalone compact scoring and legacy extraction without a live container. Include the exact collector digest and focused results with the handoff so the operator can distinguish it from the supplied G58 collector per FR-003, FR-004, SC-002, SC-003, SC-006 and T014 (missing)
- [X] T033 Supply and exercise the external collector’s `--freeze-panel` and `--compare-frozen` modes with training stopped. Pin selection to the requested baseline-start publication with a newer head present, verify each endpoint against its own archive, and persist paired outcomes and attempted/completed counts across interruption. Cover equal snapshots, a reserved-check failure and a missing row per FR-005, US3/AC4, SC-004 and T022 (missing)
- [X] T034 Propagate unavailable raw counters at either boundary through `scripts/compare-status.jq` and the external status summary. Exercise G44–G51 with the opening audit count removed, incomplete route tags, measured zeros and zero denominators. Mark only dependent rates unavailable and retain the fully measured G44–G51 and G51–G58 reference results per US2/AC1, SC-003, SC-005 and T014 (contradicts)
- [X] T035 Distinguish a complete record of a bounded producer probe from the visible index’s scan limit in `src/oeis_learn/run.py` and the external capture summary. Count actual dispositions captured for examined hits, report unexamined members separately, and continue excluding partial capture records. Exercise a group larger than the 16-member scan budget with every returned hit skipped for capacity per FR-008, US3/AC3, T011, T013 and T014 (partial)
- [X] T036 Sample recipient probes independently of the native alternate-layout schedule in `src/oeis_learn/run.py`. Cover both same-layout and alternate-layout probes over a fixed serial range and verify identical ordinary admissions and search RNG with capture on and off per FR-008, T011 and T013 (partial)
- [X] T037 Record the empty-to-ready transition when `Workers.cancel` requeues unstarted fast jobs in `src/oeis_learn/workers.py`. Use two fast workers and verify the ready interval on the surviving sampled worker through its next unsampled dispatch, keeping the replaced incarnation separate per FR-004, US2/AC2, SC-006, T011 and T013 (partial)
- [X] T038 Bypass recipient repartitioning in `Run.accept_hits` when the total queue is full or both reservations are occupied. Reuse grouped hits on that path and benchmark a fixed full-queue workload with the same visible-parent updates, order, dispositions and counts per FR-008, the plan’s workstation performance constraints and T019 (partial)
- [X] T039 Execute the coupled edit in `crates/oeis-core/tests/language.rs` and check an independent old-value recurrence across several iterations. For the existing seed 3 and fitted slot value 2, indices 1, 2 and 3 return 3, 11 and 38. Make the test detect an overwrite before the second update per FR-006, US3/AC1, T016 and T018 (partial)

## Phase 8: Convergence

- [X] T040 CRITICAL Reconcile solver receipts before closing the worker pool on a clean stop in `src/oeis_learn/run.py` and `src/oeis_learn/workers.py`. Exercise a real expiry during the final non-hourly publication in `tests/test_recovery.py`. Resume with one durable timeout, the expired cursor removed and unstarted peers preserved in order. Cover both the CLI exit and the Run context manager per Constitution V, FR-001, US1/AC2, T008 and T027 (contradicts)
- [X] T041 CRITICAL Carry an explicit worker failure even when the exception message is empty in `src/oeis_learn/workers.py` and `src/oeis_learn/run.py`. Have a solver raise `MemoryError()` in the worker fixture. Exercise the production result handler, record one inconclusive failure for that cursor and finish a healthy successor through publication per Constitution V, FR-001, T006 and T008 (contradicts)
- [X] T042 CRITICAL Reclaim the candidate worker when a frozen scoring process exits abnormally in `assessment/collector.py`. Exercise a scorer killed while its solver is in an acknowledged fit. Verify that its process group stops, earlier completed rows survive, the interrupted row stays incomplete and the next arm can run per Constitution V, FR-005, T022 and T033 (contradicts)
- [X] T043 Make capture commitment at the live check authoritative across a delayed final rename in `src/oeis_learn/assessment.py`, `src/oeis_learn/workers.py` and `scripts/replay-fit.py`. Stall publication of `query.smt2` until the worker has received an I/O timeout and the shared capture has expired. Keep the visible request replayable and ensure direct replay cannot accept a query that missed its commit deadline. Cover the corresponding request-enrollment race per FR-002, US1/AC3, T003, T007, T029 and T030 (partial)
- [X] T044 Preserve fit, independent audit and statefulness outcomes separately in `assessment/collector.py`. Exercise a passing independent audit followed by a stalled witness in the real scoring-worker path. Retain the verified ID, report the missing witness as unknown and permit the missing observation to be retried. Also cover an interrupted audit so it cannot become a completed negative in the probe cache per FR-005, US3/AC4, T022 and T033 (partial)
- [X] T045 Support a historical status that predates `checkpoint_digest` in `assessment/collector.py --extract-legacy`. Match its run, catalog, generation and model version to the exact completed archive row and verify the copied bundle against that row's digest. Exercise the supplied G58 status shape with a newer head present, a bad copied bundle and a conflicting explicit digest per FR-003, US2/AC3, T010, T014 and T032 (partial)
- [X] T046 Account for sampled recipient probes that never reach `hits.jsonl` in `src/oeis_learn/assessment.py` and `assessment/collector.py`. Exercise a bounded writer that accepts two whole probes and commits one before cutoff. Report two sampled, one complete and one incomplete, and derive capacity-skip events and distinct IDs solely from the committed observation per FR-008, US3/AC3, T003, T011, T013, T014 and T035 (partial)
- [X] T047 Preserve coordinator activity up to the capture cutoff in `src/oeis_learn/workers.py` and `assessment/collector.py`. Exercise a complete handoff inside a polling span that ends after capture closes. Report the measured overlap for the largest interval and identify any interval whose activity coverage is unavailable per FR-004, US2/AC2, SC-006, T013 and T014 (partial)
- [X] T048 Bypass diagnostic request preparation in `src/oeis_learn/assessment.py` and `src/oeis_learn/workers.py` once capture closes or all four solver cases have been selected. On a fixed sequence of unselected fits, verify zero subsequent subset encodings and hashes, preserve the selected cases' outstanding receipts and check ordinary solver outputs per the plan's bounded diagnostic overhead, FR-004, T003 and T006 (partial)
- [X] T049 Propagate missing endpoint counters through decoder throughput, mean active rows, worker failures, solver recoveries, capacity skips per thousand submissions and updates per thousand model proposals in `scripts/compare-status.jq`. Extend `tests/test_compare_status.py` to remove the opening and ending counters independently. A missing G51 decoded-token count must make decoder throughput unavailable while the G44–G51 full-discovery rate still rounds to 19.41/hour. Retain measured zeros per the spec's observation-window edge case, US2/AC1, T014 and T034 (partial)

## T015 workstation evidence

The maintenance return `return.tar.gz` has SHA-256 `80184fc21dade7dfe65d2d1af83fdcdfca60a539eb742734cb22530e438796c6`. Both trainer exits were zero. The main run `675b6cdf05d24ece99805c8a45003da6` advanced from G79 to the pre-upgrade stop at G80, then resumed G80 in baseline on `434c18f353e4c10e3c29e391ef45ac40011e0a8f`. The image ID was `sha256:61093dd4e8940f4d8daff59906698509851878349050166f4ed7b1252d991cfc`. Both starts used catalog `57bbd254e161585873f56950ff19ba6dc4aeb66c`.

| Maintenance check | Reviewed result |
| --- | --- |
| Recovery and publication | First updated report matched G80’s model version, solved IDs and structures, with 130 pending jobs. G81 published model version 8,924,489, 117 pending jobs, zero worker failures, 2,126 full IDs, 681 short IDs and 2,362,109 structures. The interval added 539 optimizer steps and 372 structures. The 1,352.071 active seconds include recovery. |
| Publication identity | G81 checkpoint SHA-256 `54a4416c063481f08221cc38a22ca1b061ada83964d6b10980343f33167c227d`. Its source-validated float32 compact snapshot SHA-256 is `40915b5e3e32e9dea81fce8ede29c429ff131c4ea73aaffd5fbd954408888108`. |
| Replay and rates | All 12 archived A004972 structures passed 100 indices each. A003860 passed all five saved indices. Recomputing G44–G51 and G51–G58 gave 19.41 and 10.39 full IDs/hour, and 3.27 and 1.81 per million submissions. First-full routes reconcile to 120 original plus 92 recipient IDs. |
| Single bounded capture | The 30.000-second capture contained 13,575,094 file bytes and four committed visible requests. Each exited inconsistent before submitting an SMT query. There were 187 complete fast batches and two incomplete batches. The trace contains 64,536 of 64,539 enqueued coordinator spans, plus a clipped polling span in the status receipt. |
| Queue and refill | The largest measured interval was a 186.215 ms queue wait on cursor 424920286. A single training span occupied 160.707 ms (86.3%). The same span covered 87.1% of the 184.490 ms queue wait on the longest fully joined cursor, 424920225. Recorded polling occupied 19.806 ms on that wait. Delivery took 0.338 ms, receipt to native start 0.140 ms, native fitting 0.0055 ms, return and collection 43.195 ms, and ready refill 11.540 ms. The largest ready-refill wait across the sample was 15.326 ms, including 15.161 ms of training. Median ready refill was 0.103 ms. |
| Recipient opportunity | 346 probes sampled, 344 complete and two incomplete. Committed probes recorded 1,323 capacity skips affecting 753 distinct recipients, including 551 distinct unarchived 20/20 IDs. The scan left 9,283 members unexamined. |

The capture-level coordinator coverage is incomplete. The individual training span establishes the dominant activity on the joined wait even with those three records missing. The training span covers the entire update, from drawing examples through the optimizer step. Selecting a faster equivalent operation would require timings within that update. Retain the tested G81 trainer image for both measured windows. The reviewed maintenance return ends before criteria, panel freeze or either window. [Continuation from the stopped publication](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#continue-after-a-maintenance-return)

## Evidence available before the paired windows

The returned G58 and G80 publications extend the historical comparison through the last pre-upgrade save. All three intervals have complete first-full route attribution and a single settings period within the interval. The durations differ, so use rates when comparing them.

| Baseline interval | Active hours | New full IDs (original + recipient) | Full IDs/hour | Full IDs/million submissions | Original/hour | Recipient/hour | Completed audits/second | Recipient first fulls/1,000 audits |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 7.11 | 138 (72 + 66) | 19.41 | 3.27 | 10.13 | 9.29 | 420.3 | 0.00614 |
| G51–G58 | 7.12 | 74 (48 + 26) | 10.39 | 1.81 | 6.74 | 3.65 | 411.1 | 0.00247 |
| G58–G80 | 21.61 | 148 (110 + 38) | 6.85 | 1.23 | 5.09 | 1.76 | 409.5 | 0.00119 |

From G51–G58 to G58–G80, completed recipient audits per second fell about 0.4% while the number of new full recipient IDs per completed audit fell about 52%. Inspect which distinct recipients reached a check and which passed. The G81 sample’s 551 distinct unarchived capacity skips had matched all 20 visible terms; their reserved outcomes were unobserved. Over the same historical intervals, original-route yield also fell. The baseline data therefore support examining both routes and the remaining unsolved population. The G80–G81 maintenance stop produced 44,925 submissions and zero new full IDs and included recovery. None of these intervals enabled the combined trial.

## T023–T025 workstation review

The stopped return passed T023 and T024. The unprofiled G81–G88 baseline and G88–G95 trial used the same trainer image and differed by 4.07 active seconds. The panel was frozen against G81 before baseline. Both endpoint models completed all 512 fresh draws and 128 older-target scores. The G88 baseline endpoint was preserved on the workstation and matched the trial opening.

SC-005 selects **keep the combined trial**. Overall yield rose from 6.70 to 98.18 full IDs/hour. Original-route yield rose from 5.98 to 44.74/hour, and older-target loss increased by 0.02569 against a limit of 0.10. T025 remains open only for a future operator-requested resume. The main run is stopped at G95, checkpoint `a7d8c22312f61107ec74036ceca9b031760f5ee19f51102d73777ab9f0011390`. The comparison and probe rows are complete. [Decision, feature review and performance findings](workstation-review.md)

## G95 follow-up implementation

The operator requested the learning and performance improvements from the stopped review, including a four-worker arm. The main save stays stopped. These tasks qualify the next build on CPU.

- [X] T050 Refill available fast workers before an actual optimizer update. Compare two and four fast workers with and without refill on the identical bounded native workload. Record outputs, completion rates and refill delays.
- [X] T051 Within the existing typed-edit allocation, adapt a promising loop's initialization or update. Compare against ordinary edits on the same visible parents and seeds. Preserve slot-independent control, the token budget, independent verification, and the original training allocation.
- [X] T052 Record the general or reserved audit lane on new recipient discoveries and count submissions, completions and first full IDs by lane. Replay identical candidate streams with fixed verification capacity under both allocation policies.
- [X] T053 Expose solver deadlines, statefulness deadlines and other worker errors in saved status and window comparisons. Make costly examples replayable on visible inputs within a bounded diagnostic capture.
- [X] T054 Measure archive selection, example recovery and index preparation. Benchmark removing a repeated archive scan, preserve all integrity checks and keep an opt-in bounded way to identify coordinator and garbage-collection pauses.
- [X] T055 Run the integrated Cargo and pytest suites, document measured settings, limitations and stopped-state commands, and publish the revision.


All six follow-ups passed on CPU. Across 192 sequences the refined typed method improved 106 partial matches in 944 edits. The general/reserved comparison rechecked 184 fixed probes. Recovery retained 35.6% fewer bytes of lookup keys on 16,384 archived rows. The integrated checks passed 276 pytest cases and 29 Rust tests. T025 remains open for the deferred workstation resume. [Follow-up evidence](followup-review.md)

For T050, the stopped workstation reproduced both fixed-workload result digests. With early refill, four workers gained a median 0.62% over two on endpoint draws and 0.38% on verified programs. At two workers, early refill brought the 99th-percentile wait below 0.2 ms on both workloads. The workstation default is two fast workers with early refill. [Workstation comparison](followup-review.md#stopped-workstation-result) · [Replay commands](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#repeat-the-stopped-worker-comparison-on-the-workstation)
