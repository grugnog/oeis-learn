# Feature Specification — Improve discovery yield on the training workstation

**Feature branch** `002-improve-discovery-yield`

**Created** 2026-12-03

**Status** Draft

**Input** Continue the existing OEIS training run. Make stalled fits recoverable, expose where workstation time goes, and improve how often search discovers a new, independently verified sequence. Group changes that can be accepted together and use the existing tests and external workstation tools.

At generation 58 (G58), the model matched all 20 visible terms on original submissions 6.5 times as often as independent grammar draws. Yet new full discoveries fell from 19.41 to 10.39 per active hour across two consecutive seven-hour windows. A single fit occupied a worker for at least 11½ hours. On 255 unarchived full-length entries, the model produced no statement-level assignments, branches or loops in 2,040 draws. These observations motivate two decisions on the continuing run. [Workstation evidence](../001-discover-oeis-programs/tasks.md#t038-workstation-evidence) · [Strategic assessment](../001-discover-oeis-programs/strategic-assessment.md) · [Improvement plan](../001-discover-oeis-programs/improvement-plan.md)

| Decision | Changes considered together | Evidence for the decision |
| --- | --- | --- |
| Resume with maintenance | Bound solver recovery, enable external replay and export compact model snapshots. Use existing discovery counts. Include a measured speedup when it preserves behavior. | Run the relevant regressions and replays together, resume from the latest complete save, and confirm the next publication. Use a short external profile only to investigate a specific bottleneck. |
| Keep or revert one search-policy change | Introduce edits that can build stateful programs, expose the learner to verified stateful alternatives, and spend some optional checks on distinct unsolved recipients. | Compare the maintenance-only window with the next comparable window on the main run. Use one short matched comparison only if uncertainty could change the decision. |

The plan’s seven maintenance areas and measured speedups map to FR-001–FR-005 and FR-009. The three policy changes map to FR-006–FR-008. FR-010 sets the main-run comparison order. [Maintenance and fixed checks](../001-discover-oeis-programs/improvement-plan.md#1-ship-together-without-a-production-ab) · [Combined policy](../001-discover-oeis-programs/improvement-plan.md#2-try-these-learning-and-search-changes-as-one-challenger) · [Matched comparison](../001-discover-oeis-programs/improvement-plan.md#4-make-the-one-ab-inexpensive)

## User Scenarios & Testing

### User Story 1 — Resume training and recover from a stalled fit (P1)

The operator can leave the workstation training when a native fit stops responding. Other work proceeds, the lost fit has a recorded outcome, and the operator can investigate its input later.

**Why this priority** A254294 occupied one of 16 solver workers even though the run recorded zero worker failures.

**Independent test** Use the existing worker recovery test to interrupt a fit in the middle of a batch, then replay the saved visible input externally. Use a disposable state for the forced failure.

1. Given a started fit that exceeds its limit, when the operator inspects progress, exactly one timeout names that fit. Its unstarted batch peers and the next healthy fit can finish.
2. Given a completion arriving as the limit expires, when work resumes or a save is reopened, the fit has one disposition and each accepted discovery is counted once.
3. Given the latest compatible save, when the operator resumes the main run for the maintenance release, training continues with its learned weights, optimizer, random state, pending work and verified archive. A saved discovery still passes ordinary CPU replay.

### User Story 2 — Explain changes in discovery rate (P2)

The researcher can investigate whether a slower window produced fewer attempts, weaker candidates or fewer checks of promising recipients. They can also evaluate a published writer without loading the entire recovery state.

**Why this priority** During the five-minute G58 capture, two fast fitters each used 0.034 CPU core even though both showed assigned work in 96.7% of reports. On the same run the model weights occupied 1.13 MB in a 2.344 GB recovery bundle.

**Independent test** Compute the two discovery rates from existing published statuses. Score fixed prompts externally from one compact snapshot. If an assignment gap could change a scheduling decision, investigate it with the smallest capture that can distinguish the alternatives.

1. Given two publications, first full solves by original and cross-target route reconcile to growth in distinct full IDs. Report short IDs separately. The archive can answer a specific question about alternative structures, earlier contributions or short-solve routes.
2. Given low fitter CPU with a queue of waiting jobs, when the operator considers changing dispatch, existing cursor reports and a short external profile are the first evidence. If a gap remains, a bounded capture can distinguish native work from time waiting for collection or refill.
3. Given a published snapshot, when frozen prompts are scored, its model identity and outputs agree with the corresponding saved model. An interrupted export or probe leaves the recovery point usable and identifies the evidence already collected.

### User Story 3 — Try a more productive search policy on the main run (P3)

The researcher can try one bundle that reaches programs with useful internal state and gives distinct unsolved entries a share of the checks. Each change has a cost. A stateful edit can displace a productive expression edit, favoring rare training examples can weaken older skills, and an optional recipient check can displace an original discovery or a useful alternative.

**Why this priority** Expression edits finished 102 of the 212 recent new full IDs. Cross-target checks finished 92. These are overlapping ways of describing a discovery, and both productive routes warrant protection.

**Independent test** Round-trip a fixed stateful edit through the program representation, fitter and executable check. Exercise competing recipient hits on a fixed input, then enable the three changes together at a main-run publication boundary.

1. Given a parent that only returns an expression, a general edit can introduce initialized state, update it in a bounded loop, and return a value that depends on the update. The ordinary fitter and checker can process the result.
2. Given an ID with several verified programs, both a stateful alternative and an ordinary expression remain eligible for training. Repeated hits for the same unsolved recipient use one reserved opportunity while its check is outstanding.
3. Given a decision to revert the policy, the operator can resume the previous search settings from the latest complete save and retain the discoveries and learning made during the trial.

### Edge Cases

- Queueing for a solver can take longer than the execution limit. Start the clock when the worker acknowledges the individual fit. A stall before a solver query exists is still covered and its original input can still be replayed.
- A short entry can have 20 visible terms. Only the independent check determines whether its fixed reserved continuation qualifies as full. A perfect visible match that fails the reserved check earns no training example.
- An older recovery point may predate model-only exports. It remains usable. A missing export, a partial probe or a profiled interval is identified explicitly when interpreting a comparison.
- The archive grows between successive live windows. A restart, settings change, sparse discoveries or a different mix of remaining IDs can obscure an effect. Record these conditions before attributing a change to the policy.

## Requirements

### Functional Requirements

- **FR-001** Retain the exact affine fitter, bounded presolver, Z3 and their current work limits. Have the supervisor enforce one configurable deadline from worker acknowledgement through result extraction, with headroom for healthy fits. At expiry, accept a completed result once. If the cursor is still active, replace its worker and record one timeout in the existing worker-failure record with cursor, age and last known stage. Treat that fit as inconclusive and requeue only unstarted peers. Preserve the outcome across resume.
- **FR-002** Replay selected visible fits externally with the recorded Z3 build under time and memory ceilings. Retain the submitted structure, indexed inputs, cursor, catalog revision and settings for selected cases before dispatch. Capture SMT-LIB before the solver check on an explicitly sampled request or replay. Report elapsed time, stage and an exactly checked binding, proven inconsistency or reason for an inconclusive result.
- **FR-003** Atomically publish the compact encoder and writer after a successful save, with run, generation, model version, architecture, vocabulary, catalog revision and checkpoint digest. The full save remains the recovery authority. The external collector loads one export at a time, records which steps completed and preserves partial results if a probe fails.
- **FR-004** Use published status and archive tags for routine decisions. If existing evidence cannot answer a question that would change an action, a temporary, bounded sample of the missing worker or admission data is sufficient. Preserve search randomness and admission order. Aggregate outside the trainer.
- **FR-005** Compare two frozen models once for the combined trial using common visible prompts and draw budgets. Check retention on fixed older targets. On a small fresh panel chosen before inspecting outcomes, identify unarchived entries, fit on visible terms, freeze candidates and credit programs that pass the independent check.
- **FR-006** Allow general legal edits to introduce state and compose updates across locals while retaining expression edits and independent exploration. Preserve scope, original signed indices, exact integers, and existing program and execution limits. Keep fitted constants in supported positions and loop bounds independent of fitted slots. The known recurrence formulas stay in the external diagnostic.
- **FR-007** Continue sampling solved IDs uniformly. Within an ID, give a share of draws to structurally distinct verified alternatives whose updates can affect the output. Keep ordinary alternatives eligible. Retain the parameterized writer targets and the existing full/short evidence weights.
- **FR-008** Within the existing optional-check cap, reserve some opportunities for distinct unarchived recipients with a complete 20-term visible match. Preserve ordinary check priority and a share for new structures on already-solved IDs. Selection uses visible evidence and known archive membership. The frozen executable must pass every required original index before admission to the archive or training.
- **FR-009** Include a behavior-preserving speedup with maintenance when a fixed workload demonstrates a gain. Examples include packing active-row grammar masks, removing a redundant conversion or coalescing worker messages. Check legal choices, row order and decoded output for fixed token choices. For transport changes, use existing tests for malformed batches, worker loss and resume. Group changes to sampling or fairness with the policy trial.
- **FR-010** Preselect equal active durations for unprofiled windows on the continuing run. Record boundaries, generation, model version, source revision, settings and raw counts. If ambiguity could change the decision, compare policies once from the same complete archive and checkpoint, holding solver limits and unrelated settings fixed. Reuse a matching main-run window as one arm. If both require rerunning, use separate writable copies sequentially and reverse the earlier run order when practical. Isolate a component only to explain a specific regression.

### Measurement choices

The rollout decision uses existing counters. The two routine additions worth their cost are a start time and failure outcome for solver recovery, and a compact model export at publication. Defer a diagnostic if answering it would require a permanent per-attempt log for an occasional question.

| Decision | Minimum evidence worth collecting | When greater detail earns its cost |
| --- | --- | --- |
| Keep or revert the policy | From two statuses, take new full IDs, active seconds and submissions. Original and cross-target first solves, completed recipient checks and aggregate failures come from those same snapshots. | If choosing or revising recipient priority depends on which skipped candidates would pass, replay a capped sample of eligible hits, including skips, through both rules. Capture candidate reference, recipient ID, visible length, archive status and reason only for that sample. Count distinct IDs offline. |
| Recover a fit | The existing worker, cursor and stage plus a start time and one failure outcome suffice. Run the fixed replay cases when the fitter or deadline changes. | Capture a query for a selected case. Take a native stack externally if a recurring stall still needs locating. |
| Check what the writer learned | G58 held 1.13 MB of weights in a 2.344 GB save. One compact export per save makes a small before/after probe practical. Measure mean per-ID loss on fixed older targets, verified IDs on the fresh panel and draws whose state update reaches the return. | Use shuffled prompts, wider age cohorts, distinct structures or raw loop counts if the small probe is ambiguous. Read the host’s existing memory-event counters if a probe is killed. |
| Choose a worker or decoder optimization | Begin with existing queue and cursor reports, decoded tokens/s and a short external CPU/GPU profile. | If refill versus native work is still unclear, sample only the missing boundaries from enqueue to next dispatch on one clock. Derive median or p95 offline when the sample supports it. Profile mask handling or readback separately before changing the decoder. Check tracing overhead if it affects the decision. |
| Investigate an unexplained cost or coverage loss | Check publication gaps, restore wall time, inventory counts and error summaries already available. | If saving is expensive, time serialization, digesting, archive publication and restore on a copy. If catalog coverage looks wrong, distinguish repeated, unique and transient errors offline. Sample per-edit cost or failures by source and stage only to explain a yield loss. |

The existing status comparison supplies the rate inputs, route totals and completed recipient checks. [Status comparison](../../scripts/compare-status.jq)

### Key Entities

- **Full discovery** — the first independently verified executable for an OEIS ID at a pinned catalog revision with 20 visible and 80 reserved terms. Alternative structures and short checks have their own counts.
- **Replay case** — one captured visible fit and its provenance, with an exact witness or a recorded reason the fit was unresolved.
- **Published model snapshot** — the matching encoder and writer for a single durable generation, identifiable independently of its full recovery data.
- **Observation window** — starting and ending run counters, active time, policy and workstation settings, with enough information to identify interruptions and reproduce the rate calculation.

## Success Criteria

### Measurable Outcomes

- **SC-001** With sufficient resources, the captured A254294 fit at indices −9, −8 and −7 is proven inconsistent for values 4, 5 and 0. The modulo-4 contradiction is the external test oracle. Changing the middle value to −22 yields an exactly checked binding. The A010034 replay recovers a binding that passes exact substitution with a 173-bit slope. Deliberate work exhaustion and a forced wall-time expiry produce distinguishable inconclusive outcomes. In the stalled-batch case, recovery begins by the first supervisor check after expiry, one timeout is recorded and all unstarted peers can finish once.
- **SC-002** After one maintenance rollout the main run advances to a new complete generation. Reconcile counts and outstanding work, and replay one full and one short entry. Check the compact export once against a copied generation’s tensor keys, shapes, values and fixed-prompt scores. Routine evaluation then loads zero full recovery bundles. Reserve the deep export and exhaustive A000012 replay for changes affecting evidence or recovery.
- **SC-003** Divide new full IDs by active hours for the hourly rate, and one million times new full IDs by submissions for the normalized rate. Two published statuses suffice. G44–G51 gives 19.41/hour and 3.27/million, and G51–G58 gives 10.39/hour and 1.81/million. Across both windows, 120 original and 92 cross-target first solves reconcile to 212. Retain zero-solve windows.
- **SC-004** A fixed edit from a return-only parent produces a legal program with a loop update that affects its output and passes the independent check on a real entry. Report the observed fresh-panel counts, including zeros. Keep the 11 known recurrence witnesses and A019482’s failed reserved check as separate regressions. The original probe’s archived-sample reference, for checking changes to that tool, is 73 of 143 IDs with matched prompts and 20 with shuffled prompts at eight draws per ID.
- **SC-005** Keep the bundle when the rate of **distinct new full IDs per active hour** improves and the agreed limits on original-route losses and older-target retention hold. Set those limits before the trial. **New full IDs per million submissions** explains how much of the change comes from proposal yield. Existing failures and new full recipients per 1,000 completed checks can explain regressions. If the evidence remains inconclusive, retain the simpler policy.

## Assumptions

- The latest complete main-run generation is the rollout point. G58 is a historical reference. Active hours include ordinary preparation, training, verification and saves and exclude stopped time. Report extra startup or warm-up wall time if it differs between windows.
- Use existing tests, replay, status and the external collector for acceptance. A short operator note derived from their output suffices for both rollout decisions. Exercise forced failures or old-save recovery on disposable state. Default to ordinary training for operational evidence and the bundled policy decision. The production changes are limited to discovery, recovery and the small amount of evidence only the trainer can supply. [Spec 001](../001-discover-oeis-programs/spec.md) · [Project constitution](../../.specify/memory/constitution.md)

### When to take the remaining improvements

Each follow-up has a trigger and a bounded first check. [Original trade-offs](../001-discover-oeis-programs/improvement-plan.md#3-other-worthwhile-changes-and-when-to-take-them)

| Opportunity | Trigger | Smallest useful follow-up |
| --- | --- | --- |
| Worker refill and backpressure | Workers wait between completion and the next job. | Try earlier refill or bounded completion batches. Replay slow and failed jobs and check ordinary-work latency and failure attribution. |
| GPU decoding and concurrency | Mask handling or readback dominates, or one worker stage is saturated. | Try batched grammar updates on recorded prompts, or one adjacent worker count or batch width. Compare tokens/s, legal choices, lengths and latency. |
| Transfer, refits and independent draws | A source uses many attempts for few first solves after the trial. | Try a modest shift toward donor refits or mutations. Check parent and earlier credit as well as direct yield before cutting independent draws or constant refits. |
| Second visible-perfect parent | Unarchived IDs repeatedly match every visible term. | Keep a second structurally distinct parent for a bounded sample, chosen on visible evidence. Compare new verified IDs per edit and memory growth. |
| Warm training or update cadence | Stateful programs remain poorly learned, or optimizer time limits search. | Try extra verified-archive training or fewer updates according to the bottleneck. Count warm-up time, generation on new IDs and retention on older ones. |
| Checkpoint, archive and caches | Save/restore time, archive growth or resident memory is material. | On a copy, try lossless parent-state compaction, canonical-structure deduplication or changes to feature and archive cache lifetimes. Compare restored state, replay and recomputation cost. |
| Model size and hardware | The writer still underfits varied verified programs after the sampling change, or a component shows sustained saturation. | For underfitting, compare one larger writer on frozen real prompts including decoding time. Consider hardware for the measured saturated component. |
| Second solver | Recurring inconclusive Z3 fits justify a second opinion. | Replay the same saved queries offline with cvc5 alongside Z3 under separate external limits. |
