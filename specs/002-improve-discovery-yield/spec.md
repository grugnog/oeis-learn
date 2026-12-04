# Feature Specification: Improve discovery yield on the training workstation

**Feature Branch**: `002-improve-discovery-yield`

**Created**: 2026-12-03

**Status**: Draft

**Input**: User description: “Keep the main codebase lean. Avoid building a testing framework. Plan to aggregate and test changes together where possible, on the main training run where possible.”

At generation 58 (G58), the model matched all 20 visible terms on original submissions 6.5 times as often as independent grammar draws. Yet new full discoveries fell from 19.41 to 10.39 per active hour across two consecutive seven-hour windows. A single fit occupied a worker for at least 11½ hours. On 255 unarchived full-length entries, the model produced no statement-level assignments, branches or loops in 2,040 draws. Fresh weights produced at least one such statement in 761 of 2,040 draws under the same budgets. These observations motivate two decisions on the continuing run. [Workstation evidence](../001-discover-oeis-programs/tasks.md#t038-workstation-evidence) · [Strategic assessment](../001-discover-oeis-programs/strategic-assessment.md) · [Improvement plan](../001-discover-oeis-programs/improvement-plan.md)

| Decision | Changes considered together | Evidence for the decision |
| --- | --- | --- |
| Resume with maintenance | Bound solver recovery, enable external replay and export compact model snapshots. Use existing discovery counts. Include a measured speedup when it preserves behavior. | Resume from the latest complete save after the focused regressions and replays. Take one short [coordinator and worker handoff trace](#trace-the-handoff-between-the-coordinator-and-workers) to locate the fast-fitter wait before choosing a throughput change. |
| Keep or revert one search-policy change | [Construct stateful programs](#construct-stateful-programs) with typed accumulator edits, train on verified stateful alternatives, and [prioritize distinct unsolved recipients](#prioritize-distinct-unsolved-recipients) for a share of optional verification slots. | Compare the maintenance-only window with the next comparable window on the main run. Use one short matched comparison only if uncertainty could change the decision. |

Maintenance supplies recovery, validated snapshots and the short capture (FR-001–FR-004), including the pre-trial recipient sample in FR-008. FR-009 qualifies a maintenance speedup. The joint trial compares frozen endpoints (FR-005) and changes exactly three behaviors (FR-006–FR-008) under the rollout rule in FR-010. [Maintenance and fixed checks](../001-discover-oeis-programs/improvement-plan.md#1-ship-together-without-a-production-ab) · [Combined policy](../001-discover-oeis-programs/improvement-plan.md#2-try-these-learning-and-search-changes-as-one-challenger) · [Matched comparison](../001-discover-oeis-programs/improvement-plan.md#4-make-the-one-ab-inexpensive)

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Resume training and recover from a stalled fit (Priority: P1)

The workstation operator can leave discovery running when a fit stops responding. The recorded input and outcome let the operator investigate the failure later.

**Why this priority**: A254294 held one of 16 solver workers for at least 11½ hours while the run reported zero worker failures.

**Independent Test**: On a disposable copy of an existing save, interrupt one fit in a batch, resume training and replay the visible input. A healthy fit must subsequently finish.

**Acceptance Scenarios**:

1. **Given** a started fit with unstarted peers in its batch, **When** the fit exceeds its deadline, **Then** the operator sees one inconclusive timeout for that fit, the worker slot is recovered and the unstarted peers can finish.
2. **Given** a completion arriving at the deadline, **When** the run processes the result and later resumes, **Then** the fit has exactly one recorded outcome and each accepted discovery counts once.
3. **Given** a captured visible fit, **When** the operator replays it under the recorded conditions and a finite limit, **Then** the result identifies an exactly checked binding, proven inconsistency or the reason the replay was inconclusive.
4. **Given** a compatible published save, **When** the operator resumes after maintenance, **Then** the run continues with its prior learning, unfinished work and verified discoveries, and publishes a later complete generation.

---

### User Story 2 - Explain a change in discovery rate (Priority: P2)

The researcher can tell how many new sequences the run verifies, investigate where a fit waited and evaluate a published model on its own.

**Why this priority**: In the five-minute baseline the two fast fitters were assigned in 96.7% of reports, yet each used 3.4% of one CPU core. The host was 81.5% CPU-idle and GPU busy averaged 33.1%. A separate coordinator profile put 40.0% of samples in decoding, 27.0% in training and 25.3% in polling or result processing. These figures leave the wait unresolved.

**Independent Test**: On an ordinary run using the existing search policy, take two published statuses, one compact model snapshot and one short handoff sample. Use them to calculate discovery yield, score fixed prompts and locate the largest observed delay.

**Acceptance Scenarios**:

1. **Given** two publications from the same run, **When** the researcher compares them, **Then** original and cross-target first full discoveries add to the increase in distinct full IDs, and short IDs and additional structures are reported separately.
2. **Given** assigned fitters with a queue of waiting work, **When** the researcher traces one sampled fit through the next dispatch on its worker, **Then** the elapsed intervals show time in transit, in fitting, awaiting collection and awaiting refill, alongside the coordinator’s activity.
3. **Given** a published generation and fixed prompts, **When** the researcher evaluates its compact snapshot independently, **Then** the model identity and scores agree with the saved reference. A failed optional export or probe leaves the recovery point usable and completed results available.
4. **Given** a proposed speedup and a fixed workload with known choices, **When** the researcher compares the two versions, **Then** a faster version with the same legal choices, ordering, results and failure recovery qualifies for the maintenance rollout.

---

### User Story 3 - Try a more productive search policy on the main run (Priority: P3)

The researcher can try stateful program edits, learning from verified stateful alternatives and priority checks for distinct unsolved entries together. Each change can displace work that already produces discoveries.

**Why this priority**: All 212 recent first full solutions had statement-free bodies. Expression edits finished 102 of them and cross-target checks finished 92. Capacity skips accounted for about 84% of exact visible recipient-hit events over G44–G58. Repeated hits can name the same ID.

**Independent Test**: Use a return-only parent, an entry with verified alternatives and a bounded sample containing repeated recipient hits. The existing fitter and independent checker can demonstrate the three policy behaviors together before the main-run comparison.

**Acceptance Scenarios**:

1. **Given** a return-only parent and a real recurrence witness, **When** the search applies a typed accumulator edit and fits its constants on visible terms, **Then** changing the accumulator update changes a returned value, and admission requires the frozen program to pass every independent check.
2. **Given** a solved ID with verified stateful and expression-only alternatives, **When** training selects examples, **Then** both remain eligible within that ID, solved IDs retain equal selection probability, and full and short programs retain their evidence weights.
3. **Given** a bounded sample of exact hits with repeated capacity skips, **When** the researcher counts distinct unsolved recipients and then applies the priority rule, **Then** the report distinguishes events from IDs, an outstanding recipient uses at most one reserved slot, and ordinary checks retain priority.
4. **Given** fixed older targets and a fresh panel selected before viewing outcomes, **When** the researcher compares two frozen models using the same visible prompts and draw budgets, **Then** the report gives older-target retention, verified panel IDs and draws whose updated state affects the return.
5. **Given** two comparable main-run windows and acceptable losses recorded before the trial, **When** the researcher decides whether to keep or revert the bundle, **Then** the decision records the observed yields and retains discoveries and learning through the latest complete save under either choice.

---

### Edge Cases

- Queueing for a solver can take longer than the execution limit. Start the clock when the worker acknowledges the individual fit. The deadline covers a stall before a query exists. A selected request still supplies the original visible input for replay.
- A short entry can have 20 visible terms. Only the independent check determines whether its fixed reserved continuation qualifies as full. A perfect visible match that fails the reserved check earns no training example.
- An older recovery point may predate model-only exports. It remains usable. A missing export, a partial probe or a profiled interval is identified explicitly when interpreting a comparison. If a probe is killed, use available host evidence to identify the cause. Exit 137 alone is inconclusive.
- The archive grows between successive live windows. A restart, settings change, sparse discoveries or a different mix of remaining IDs can obscure an effect. Record these conditions before attributing a change to the policy.
- Keep a preselected window with zero new solves. A measured count of zero is valid. A missing counter at either boundary or a zero denominator makes the affected rate unavailable.

## Requirements *(mandatory)*

### Functional Requirements

#### Recover stalled fits and export models

- **FR-001**: The run MUST enforce one configurable deadline from the acknowledged start of a solver fit through completion of result extraction, including a stall before the solver is reached. A completion already available at expiry counts once. For a still-active fit, the operator must see an inconclusive timeout with the job identifier, elapsed time and last known stage. With diagnostic capture off, the acknowledged solver fit is a sufficient last confirmed stage. Report a finer stage only when observed. Its slot becomes available for healthy work, and only unstarted batch peers are retried. These outcomes survive resume.
- **FR-002**: The operator MUST be able to replay a selected fit outside training under finite time and memory limits. The submitted program structure, selected visible index/value pairs, job identifier, catalog revision, solver build and settings must identify the case even if it stalls before a query exists. For a selected fit, preserve its visible request before dispatch. Save the exact query for direct replay when it fits within the shared capture limits. If time, space or I/O prevents capture, report that outcome and retain the completed request. Label a query regenerated from that request as a reconstruction. Report elapsed time, last known stage, and either integer constants checked against the input, proven inconsistency or the cause of an inconclusive outcome.
- **FR-003**: The researcher MUST be able to evaluate one complete, compact encoder-and-writer snapshot for a successful publication without loading full recovery state. Its run, generation, model version, architecture, vocabulary, catalog revision and source checkpoint must be identifiable. Check provenance against the exact completed publication before distributing the snapshot. After that check, scoring fixed prompts requires only the snapshot and prompts in the compatible CPU runtime. The full save and completed diagnostic results remain usable after an export or probe failure.

#### Trace the handoff between the coordinator and workers

- **FR-004**: The operator MUST be able to observe one short, opt-in trace of sampled fast-fit jobs on the main run, outside the discovery-rate windows. For the same job identifier (cursor), show coordinator enqueue and dispatch, worker receipt, fit start and finish, and coordinator receipt using comparable monotonic timestamps on the same workstation. Retain the enqueue time before the batch is selected. Measure refill only while the same worker is free after its final sibling and eligible work is waiting, through its next dispatch even when the next batch is unsampled. The researcher can compare the gaps with coordinator decoding, training or polling in that capture and choose which change to benchmark first. Sampling must preserve search randomness and ordinary admission rules.

#### Compare learning on fixed prompts

- **FR-005**: The researcher MUST be able to compare the two endpoint models on one fixed panel for the combined trial. Use the same visible prompts and draw budgets, measure retention on fixed older targets, and select a small fresh panel of unarchived IDs against the exact baseline-start publication before either window. Distinguish IDs admitted to the verified training archive by each endpoint from those unarchived at both. Report completed and attempted cases for each model. Fit on visible terms, freeze each candidate, and credit a newly generated program only after independent verification.

#### Construct stateful programs

- **FR-006**: The search MUST be able to insert executable statements into a return-only parent using a typed structural edit. It can declare and initialize an accumulator, update it inside a bounded loop and return the accumulated value. Edits can compose across locals. Ordinary expression edits and independent draws remain available. Preserve scope, original signed indices, exact integers and execution limits, and keep loop bounds independent of fitted constants. Known recurrence formulas are external diagnostic examples.
- **FR-007**: Training MUST continue to select solved IDs uniformly. Within an ID, give a share of draws to structurally distinct, verified alternatives whose updates can affect the output, while keeping ordinary alternatives eligible. Retain the existing parameterized training targets and full/short evidence weights.

#### Prioritize distinct unsolved recipients

- **FR-008**: Before the trial, one bounded baseline sample of exact visible hits MUST give the researcher counts of capacity-skip events, distinct OEIS IDs skipped for capacity, and the subset of those IDs unarchived with 20/20 visible matches. During the trial, reserve a share of existing optional verification slots for distinct qualifying unsolved recipients. Apply the split to new admissions as inherited work drains, retaining each submitted job. Preserve original-check priority and opportunities for alternatives. Selection uses visible evidence and archive membership. A full discovery requires exact independent verification at all 20 visible and 80 reserved original indices.

#### Validate the bundled rollout

- **FR-009**: A speedup included with maintenance MUST demonstrate improved time or throughput on a fixed workload with the same legal choices, output order, results, handling of malformed work and recovery after interruption. A separate change to sampling, scheduling fairness or admission stays on its follow-up trigger. The combined trial changes only FR-006–FR-008.
- **FR-010**: The operator MUST be able to try or revert the three policy changes together from the latest complete save. Before either window, select equal active durations, a stopping rule, a minimum meaningful difference in overall full IDs/hour, and tolerated original-route and retention losses. Record the verified publications, actual active and wall time, source revision, settings and raw counts. If ambiguity could change the decision, use one matched comparison from the same saved archive and model with unrelated settings held fixed. Reuse a matching main-run window as one arm. If both arms need rerunning, run independently on the same workstation in sequence and reverse the earlier order where practical. Isolate a component only to explain a specific regression.

### Key Entities *(include if feature involves data)*

- **Full discovery**: The first independently verified executable for an OEIS ID at a pinned catalog revision that matches 20 visible and 80 reserved terms. Short IDs and alternative programs have separate counts.
- **Stateful program**: A program that carries a value between steps, such as an accumulator updated in a loop and used in the returned answer.
- **Cross-target recipient**: An OEIS entry whose visible terms match a candidate originally proposed for a different entry. Multiple hits can refer to the same recipient.
- **Replay case**: A captured visible fit with enough provenance to repeat it and assess an exact binding or an inconclusive outcome.
- **Published model snapshot**: The matching encoder and writer for one complete generation, identifiable and usable independently of its full recovery data.
- **Observation window**: The starting and ending run counts, active time, policy and workstation settings needed to reproduce a rate and identify interruptions.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: In the stalled-batch case the first ordinary progress report after the configured deadline shows one inconclusive timeout for the started fit. Each unstarted peer and the next healthy job can finish once. External replay distinguishes the inconsistent A254294 case from its satisfiable neighbor, confirms the exact 173-bit slope for A010034, and distinguishes work exhaustion from elapsed-time expiry.
- **SC-002**: After one maintenance rollout the run advances to a new complete generation with reconciled counts and outstanding work. One full example and one short example reproduce every saved answer. Once its publication identity has been checked, a researcher in a clean CPU environment reproduces the published scores at their declared precision using only the compact snapshot and fixed prompts.
- **SC-003**: A researcher can calculate new full IDs per active hour and per million submissions from two published statuses. On G44–G51 the rates round to 19.41/hour and 3.27/million. On G51–G58 they round to 10.39/hour and 1.81/million. Across both windows, 120 original and 92 cross-target first solves account for 212 distinct new full IDs.
- **SC-004**: Starting with a return-only parent on a real witness such as A003462, at least one edit produces a program whose state update changes an answer and whose frozen executable matches all 100 original positions. On the separate fresh panel the researcher can report verified IDs and programs with a live state update, including zero outcomes, alongside the older-target retention measure.
- **SC-005**: For each policy window the researcher reports distinct new full recipient IDs per 1,000 completed recipient audits and per active hour. On comparable windows, keep the bundle if its overall gain in distinct new full IDs/hour exceeds the preselected margin and both measured losses are at or below their limits. Revert if the decline exceeds that margin or either observed loss exceeds its limit. Without a measured breach, a gain or decline within or on the margin, or missing evidence needed to decide, is inconclusive. Use at most one decision-relevant matched comparison and adopt baseline if still inconclusive. Report new full IDs per million submissions separately.
- **SC-006**: From one bounded sample, the operator can read the elapsed intervals for at least one complete fast-fit handoff, including time in transit, in the fit, awaiting collection and awaiting refill. The operator can identify the largest observed interval and the coordinator activity that accompanied it. A speedup proposed from that evidence qualifies for maintenance when it reduces time on the fixed workload and reproduces all reference outcomes.

## Assumptions

- The latest complete save of the main training run is the rollout point. G58 is a historical reference. Active hours include ordinary preparation, search, verification, training and saves. Record extra startup or warm-up wall time separately when it differs between windows.
- The existing exact affine fitter, bounded presolver, Z3 build and work limits are compatibility constraints. Choose the fit deadline from representative healthy durations with headroom. External replay can use a selected request and, where available, its SMT-LIB query. The normal independent WASM check remains the admission authority for discoveries and training. [Spec 001](../001-discover-oeis-programs/spec.md) · [Project constitution](../../.specify/memory/constitution.md)
- The known A254294 fixture has values 4, 5 and 0 at indices −9, −8 and −7. The modulo-4 result supplies its independent inconsistency check. Changing the middle value to −22 gives the satisfiable control. The 11 unarchived G58 recurrence witnesses predicted all 80 reserved terms from fits chosen on 20 visible terms. Production’s best matched only two or three of 20 on each ID. Keep these fixtures and A019482’s reserved-term failure outside the fresh trial panel. [Replay cases](../001-discover-oeis-programs/improvement-plan.md#z3-operational-limits-and-external-replay) · [Panel evidence](../001-discover-oeis-programs/strategic-assessment.md#a-visible-only-reference-found-reachable-targets)
- Use the existing tests, replay, status, external collector and workstation profilers. Exercise forced failures on disposable state. A deep export and exhaustive A000012 replay are available if stored evidence or recovery changes. One short operator note suffices for each rollout decision. A separate comparison uses independent writable copies and preserves the latest main-run save. [Matched comparison](../001-discover-oeis-programs/improvement-plan.md#4-make-the-one-ab-inexpensive)

### Measurement choices

The routine decision uses new full IDs, active seconds and submissions from two published statuses. The ongoing additions justified by G58 are the timing and outcome needed to contain a stalled fit and the compact snapshot available at publication. Detailed captures are bounded and external. The pre-trial skipped-recipient count and the worker handoff trace can share a capture.

| Decision | Minimum evidence | Greater detail is useful when |
| --- | --- | --- |
| Keep or revert the policy | Overall and original-route full IDs/hour, older-target loss, full IDs/million submissions, recipient first solves per hour and per 1,000 completed audits, and one pre-trial count of distinct skipped IDs. | Which skipped candidates would pass could change the decision. Replay the same eligible sample under both policies. |
| Investigate a solver failure | The affected fit, its elapsed time, last known stage and recorded outcome. | A selected replay cannot locate a recurring stall and an external look at where its worker is waiting would change the fix. |
| Check learning | Compare two snapshots on fixed prompts. Measure mean per-ID loss on older verified targets, verified IDs on the fresh panel and draws whose updated state affects the answer. G58 held 1.13 MB of weights in a 2.344 GB save. | The small probe is ambiguous. Use shuffled prompts, age cohorts or structural diversity. The existing eight-draw archived reference reached 73 of 143 IDs with matched prompts and 20 with shuffled prompts. |
| Choose a throughput change | Compare the handoff trace with coordinator activity outside the discovery-rate windows. | A particular waiting interval or decoding activity accounts for the observed delay and a closer look would choose between candidate changes. |
| Investigate storage or catalog coverage | Use existing save gaps, restore time, inventory totals and error summaries. | If save time matters, separate time spent preparing, verifying, publishing and restoring a copied save. If coverage or yield falls, examine distinct, repeated and transient errors or sample per-edit costs and failures by source. |

### When to take the remaining improvements

The following opportunities depend on evidence from ordinary training. Their engineering options and fixed-input checks are recorded in the original plan. [Follow-up decisions](../001-discover-oeis-programs/improvement-plan.md#3-other-worthwhile-changes-and-when-to-take-them)

| Opportunity | Trigger and decision |
| --- | --- |
| Worker refill and backpressure | If ready work waits after a worker finishes, compare refill policies for ordinary-job latency and correct attribution of interrupted work. |
| GPU decoding and concurrency | If decoding transfers dominate or a worker stage saturates, compare one change on the affected workload for throughput, legal choices, program lengths and latency. |
| Transfer, refits and independent draws | If a source uses many attempts for few new full IDs, consider a modest shift toward transfer. Count parent and earlier credit as well as direct finishes before reducing independent draws or constant refits. |
| Second visible-perfect parent | If an unsolved ID repeatedly matches all visible terms, try retaining a second structurally distinct parent on a bounded sample. Choose on visible evidence and compare new verified IDs per edit and memory cost. |
| Warm training or update cadence | If stateful programs remain poorly learned or training time limits search, compare extra training on verified examples or fewer updates per search page, as appropriate. Include warm-up time, generation on new IDs and retention on older ones. |
| Checkpoint, archive and memory | If growth or save/restore time becomes material, assess compactness of parent state, identical structures across IDs and the lifetime of cached information on a copy. Compare recovery compatibility, replay and recomputation cost. |
| Model size and hardware | Consider a larger writer if varied verified programs are still underlearned after the sampling change. Consider hardware for a component with sustained saturation. |
| Second solver | If recurring inconclusive Z3 fits warrant a second opinion, compare cvc5 offline alongside Z3 on the same saved queries under separate limits. |
