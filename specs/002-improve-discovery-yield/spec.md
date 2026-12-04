# Feature Specification — Improve discovery yield on the training workstation

**Feature branch** `002-improve-discovery-yield`

**Created** 2026-12-03

**Status** Draft

**Input** Continue the existing OEIS training run. Make stalled fits recoverable, expose where workstation time goes, and improve how often search discovers a new, independently verified sequence. Group changes that can be accepted together and use the existing tests and external workstation tools.

At generation 58 (G58), the model matched all 20 visible terms on original submissions 6.5 times as often as independent grammar draws. Yet new full discoveries fell from 19.41 to 10.39 per active hour across two consecutive seven-hour windows. A single fit occupied a worker for at least 11½ hours. On 255 unarchived full-length entries, the model produced no statement-level assignments, branches or loops in 2,040 draws. These observations motivate two decisions on the continuing run. [Workstation evidence](../001-discover-oeis-programs/tasks.md#t038-workstation-evidence) · [Strategic assessment](../001-discover-oeis-programs/strategic-assessment.md) · [Improvement plan](../001-discover-oeis-programs/improvement-plan.md)

| Decision | Changes considered together | Evidence for the decision |
| --- | --- | --- |
| Resume with maintenance | Bounded solver recovery, external replay, compact model snapshots, sampled timing and discovery counts. Include a measured speedup here when it preserves behavior. | Run the relevant existing regressions and fixed-input replays together. Resume the main run at its latest complete save. Use ordinary status, the next publication and a short workstation capture to confirm operation. |
| Keep or revert one search-policy change | Introduce edits that can build stateful programs, expose the learner to verified stateful alternatives, and spend some optional checks on distinct unsolved recipients. | Compare the maintenance-only window with the next comparable window on the main run. Use one short matched comparison only if uncertainty could change the decision. |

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

**Independent test** Use two published statuses, a sampled workstation trace and one frozen model snapshot. Produce the rate calculation, follow a fit from queue to next dispatch, and score fixed prompts outside the trainer.

1. Given two publications, when new full IDs are counted by original and cross-target discovery, the two counts add to the increase in distinct archived full IDs over that interval. Short discoveries, additional structures and earlier contributions have separate counts.
2. Given a sampled fit, when its worker appears assigned, the researcher can distinguish queueing, worker execution, completed work awaiting collection and time until refill. External profiling can then distinguish decoder work from device transfers or training.
3. Given a published snapshot, when frozen prompts are scored, its model identity and outputs agree with the corresponding saved model. An interrupted export or probe leaves the recovery point usable and identifies the evidence already collected.

### User Story 3 — Try a more productive search policy on the main run (P3)

The researcher can try one bundle that reaches programs with useful internal state and gives distinct unsolved entries a share of the checks. Each change has a cost. A stateful edit can displace a productive expression edit, favoring rare training examples can weaken older skills, and an optional recipient check can displace an original discovery or a useful alternative.

**Why this priority** Expression edits finished 102 of the 212 recent new full IDs. Cross-target checks finished 92. These are overlapping ways of describing a discovery, and both productive routes warrant protection.

**Independent test** Exercise a stateful edit and competing recipient hits on fixed visible inputs. At a publication boundary, enable the three changes together and observe the next ordinary training window.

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

- **FR-001** Retain the exact fitter, bounded presolver, Z3 and their work limits. Enforce one configurable elapsed-time limit from outside the started solver fit, covering preparation through result extraction. Choose the workstation limit from healthy fit durations with headroom. At expiry, honor a completed result once or replace the stalled worker, record one inconclusive timeout with cursor, age and last known stage, and requeue only unstarted peers. Preserve that accounting across resume.
- **FR-002** Allow a bounded sample of fits to be replayed outside training under external time and memory limits. Retain the original structure, selected visible index/value pairs, cursor, catalog revision, build and solver settings. Retain the query when Z3 is reached. Report a checked exact binding, proven inconsistency or an inconclusive outcome with its cause. Replay findings stay outside the training feedback path.
- **FR-003** Publish the frozen encoder and writer for a successfully saved generation with run, generation, model version, architecture, vocabulary, catalog and checkpoint identity. Evaluate one export at a time. The full save remains the recovery authority. Preserve completed diagnostic rows if a later step fails.
- **FR-004** Reuse progress and archive evidence. Sample worker timings and recipient hits, including skips, on request without consuming search randomness. Use window totals for source and route attribution. Report stage latency (median and p95 with sample count), worker CPU, and distinct eligible, admitted and skipped recipients with reasons. Separate repeated catalog error events from unique unavailable IDs. Measure publication and restore costs separately from ordinary training.
- **FR-005** Compare frozen models on common prompts and draw budgets outside the trainer. Report matched versus shuffled prompts, whole verified programs, older versus newly solved cohorts and draws where updated state reaches the return. On a fresh panel selected before inspecting outcomes, fit candidates on visible terms, freeze them, then use the ordinary independent check to credit novel valid programs.
- **FR-006** Allow general legal edits to introduce state and compose updates across locals while retaining expression edits and independent exploration. Preserve scope, original signed indices, exact integers, and existing program and execution limits. Keep fitted constants in supported positions and loop bounds independent of fitted slots.
- **FR-007** Continue sampling solved IDs uniformly. Within an ID, give a share of draws to structurally distinct verified alternatives whose updates can affect the output. Keep ordinary alternatives eligible and retain the existing full/short evidence weights.
- **FR-008** Within the existing optional-check cap, reserve some opportunities for distinct unarchived recipients with a complete 20-term visible match. Preserve ordinary check priority and a share for new structures on already-solved IDs. Selection uses visible evidence and known archive membership. The frozen executable must pass every required original index before admission to the archive or training.
- **FR-009** Apply the maintenance changes as one release. Include a timing improvement when a fixed workload demonstrates a gain and the same legal choices, row ordering, outcomes and recovery accounting. Group a change that alters sampling or fairness with the policy trial when it displaces productive work. Keep profiling, aggregation, frozen comparisons and trial summaries in the existing collector, profilers or short external scripts.
- **FR-010** Choose equal active durations in advance and observe the combined policy across unprofiled windows on the continuing run. Record boundaries, settings, counts and denominators. If an ambiguous result could change the decision, compare the two policies once from the same complete generation. Reuse a matching main-run window as one arm and run the other on a disposable copy. If both arms need rerunning, use separate writable copies sequentially on the same workstation. Isolate a component only to explain a specific regression.

### Key Entities

- **Full discovery** — the first independently verified executable for an OEIS ID at a pinned catalog revision with 20 visible and 80 reserved terms. Alternative structures and short checks have their own counts.
- **Replay case** — one captured visible fit and its provenance, with an exact witness or a recorded reason the fit was unresolved.
- **Published model snapshot** — the matching encoder and writer for a single durable generation, identifiable independently of its full recovery data.
- **Observation window** — starting and ending run counters, active time, policy and workstation settings, with enough information to identify interruptions and reproduce the rate calculation.

## Success Criteria

### Measurable Outcomes

- **SC-001** With sufficient resources, the captured A254294 fit at indices −9, −8 and −7 is proven inconsistent for values 4, 5 and 0. Changing the middle value to −22 yields an exactly checked binding. The A010034 replay recovers a binding that passes exact substitution with a 173-bit slope. Deliberate work exhaustion and a forced wall-time expiry produce distinguishable inconclusive outcomes. In the stalled-batch case, recovery begins by the first supervisor check after expiry, one timeout is recorded and all unstarted peers can finish once.
- **SC-002** After one maintenance rollout, the main run advances from its prior complete save to a new complete generation. Published counts reconcile with the archive, full and short examples replay at their saved indices, and the researcher can reproduce fixed-prompt scores at the recorded precision from the model-only snapshot with zero full recovery bundles loaded for that evaluation.
- **SC-003** From two ordinary published statuses, a researcher can reproduce both rates from window totals. Divide new full IDs by active hours for the hourly rate. Divide one million times new full IDs by submissions for the normalized rate. Original plus cross-target first solves reconcile to the same numerator. The G44–G58 reference contains 120 original and 92 cross-target first full discoveries. A separate five-minute trace can locate waiting time for a sampled fit. Size discovery windows in advance using the recent rate and retain zero-solve windows in the result.
- **SC-004** A fixed edit from a return-only parent produces at least one legal program whose loop update affects its output and which passes the independent check on a real catalog entry. A fresh-panel report gives counts of generated programs, programs with live updates and independently verified IDs, including zero outcomes. Use the 11 known recurrence witnesses and the failed reserved check on A019482 as regression examples outside this panel.
- **SC-005** The rollout record gives a keep or revert decision for the whole bundle. The primary measure is **distinct newly verified full IDs per active hour**. Also report **new full IDs per million submissions**, original and cross-target first solves, distinct new full recipient IDs per 1,000 completed recipient checks, older-cohort retention, and execution-limit failures. Before the trial, record which losses in these measures would outweigh a primary gain. Keep the bundle when the primary rate improves and those limits hold. If the result remains inconclusive after any decision-relevant comparison, use the simpler policy.

## Assumptions

- The latest complete main-run generation is the rollout point. G58 is a historical reference. Active hours include ordinary preparation, training, verification and saves and exclude stopped time. Report extra startup or warm-up wall time if it differs between windows.
- Use existing tests, replay, status and the external collector for acceptance. A short operator note derived from their output suffices for both rollout decisions. Exercise forced failures or old-save recovery on disposable state. Default to ordinary training for operational evidence and the bundled policy decision. The production changes are limited to discovery, recovery and the small amount of evidence only the trainer can supply. [Spec 001](../001-discover-oeis-programs/spec.md) · [Project constitution](../../.specify/memory/constitution.md)
- Further work depends on a measured need. The improvement plan records triggers for changes to scheduling, worker counts, transfer budgets, visible-perfect parents, warm training, storage, model size and hardware. A later offline cvc5 comparison would use the same saved queries if recurring inconclusive fits warrant it. [Improvement plan](../001-discover-oeis-programs/improvement-plan.md)
