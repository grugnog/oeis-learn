# Feature Specification — Scale program qualification

**Feature Branch** `011-scale-program-qualification` from `main` at `4bc422bd`

**Study baseline** `study-evaluation` at `c8f56d4a`

**Created** 2027-01-02

**Status** Planned for implementation and controlled comparison

**Input** Make room for more discoveries by sharing repeated work, recovering the
existing backlog and spending more verification fuel on promising programs.
Keep expensive discoveries competitive, preserve learning across the catalog
and evaluate all nine workstreams on real examples.

**Goal** A researcher can resume a mature run, continue proposing and learning
while old checks finish, and see more distinct sequences independently qualified
per active hour. A program that keeps matching a long sequence can earn **more
computation than today's automatic maximum**. Its cost alone cannot disqualify
it or move it to the back of the queue.

### Why this matters

The [paired evaluation study](https://github.com/grugnog/oeis-learn/blob/c8f56d4aeec27046a6643a459a91a9392caecca4/scripts/evaluation-study.md) used two private
copies of generation 5, model 14,723,551. The ordinary recovery run submitted
zero proposals in 364 seconds. With inherited work paused, execution scratch
empty and comparison of original and simplified programs fully disabled, the
second run submitted 4,900 in 363 seconds. Its rate fell from 26.8 proposals/s
in the first measured minute to 4.2 in the last. Both runs kept checkers over
97% busy. They differed in workload, cache state and worker allocation. These
short observations identify bottlenecks. Neither sustained throughput nor
the isolated effect of one setting can be inferred from the pair.

| Observation from the second run | Consequence for this feature |
| --- | --- |
| The programs returning the index, zero or one and their variants with a control conversion accounted for 1,687,544 of 1,769,415 outstanding new recipient checks. All 163,085 checks they returned during measurement reused verdicts. | Share the obligation to check and publish. Sharing the arithmetic alone still leaves the queue full. |
| 36 programs with loops that returned the input consumed 64.4% of checker service. Slices containing fuel retries consumed 78.9%. These groups overlap. | Remove proven unnecessary work and reduce repeated execution. Track where the saved capacity goes. |
| Two sequences gained current qualifications across warmup and measurement. Both came from programs generated for other entries and matched 20,001 published pairs. Neither was a first historical discovery. | Protect universal matching, long checks and independent credit. Report new historical discoveries separately. |

The [service analysis](research.md#5-coverage-and-recurrent-learning)
also found a concentration invisible in completion counts. In the inherited
run, work whose opening recipients were A000027 alone or A000027 and
A001477 together occupied about 66% of observed evaluation service without
returning a recipient result in those slices. Both had several solutions.
Check service across programs competing for the same sequence.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Evaluate a repeated program once (Priority: P1)

As a researcher, I want every proposal to receive feedback even when many
proposals simplify to the same program and share the same verification work.

**Why this priority** Six executables occupied 2,217 of 2,335 runnable jobs.
A repeated answer can still have a new origin or a different rewrite history.

**Independent Test** Replay the six common programs with different origins,
both concurrently and after completion. Compare with independent evaluation
of every proposal, including one that misses its intended target.

**Acceptance Scenarios**

1. **Given** two compatible fits with different prompts, **when** the second arrives during checking, **then** both get their complete visible scores and the same outstanding recipient checks have one owner.
2. **Given** a completed evaluation, **when** a new proposal selects it, **then** the researcher can trace the new occurrence without another sweep or duplicate verified credit.
3. **Given** two programs that agree on common positive indices but differ on a negative index, **when** both are submitted, **then** each retains its own execution outcome.

4. **Given** many layouts with common first values, **when** a different visible order rejects most candidates early, **then** every origin score and the final partition still agree with exhaustive visible scoring, including unavailable inputs.

### User Story 2 - Remove calculations that do not affect the answer (Priority: P1)

As a researcher, I want shorter discoveries and faster checks when a loop
computes something the program never uses.

**Why this priority** A calculation can be irrelevant to the returned integer
yet still cause a language error. The distinction matters for correctness.

**Independent Test** Compare original and proposed programs with unused stores,
loop counters, nested increments, negative inputs, boundary values, zero trips
and control conversions. Include useful loops and held-back examples.

**Acceptance Scenarios**

1. **Given** a loop with no observable effect after its bound is checked, **when** simplified, **then** the unnecessary calculation disappears and any required bound check remains.
2. **Given** a discarded calculation that can change an invalid-operation result, **when** safety cannot be established, **then** the original behavior is retained.
3. **Given** a disagreement during rule testing, **when** it is reviewed, **then** the original, replacement, binding, rule trail, input and both outcomes can be replayed and affected discoveries located.

### User Story 3 - Resume a heavily backlogged save (Priority: P1)

As the operator, I want the installed run to benefit without deleting its queue,
discarding unfinished comparisons or waiting for every old job to finish first.

**Why this priority** The first study resumed above the intake threshold with
4,115 runnable jobs, 1,307 parked jobs and 1,433,243 pending recipient checks.

**Independent Test** Recover a stopped copy with duplicate work at different
positions, old comparisons, repairs, suspended checks and undelivered feedback.
Interrupt consolidation and restart from each supported recovery point.

**Acceptance Scenarios**

1. **Given** overlapping verified prefixes and unmatched obligations, **when** work is consolidated, **then** the operator sees the preserved evidence, genuinely outstanding work, attached proposals and blockers reconciled with the original inventory.
2. **Given** an old comparison and a new direct evaluation, **when** the run resumes, **then** the comparison continues under its recorded policy while eligible new work advances.
3. **Given** a crash or inconsistent evidence, **when** recovery runs again, **then** it resumes safely or identifies the affected conflict and preserves a usable previous save.

### User Story 4 - Give promising programs more fuel (Priority: P1)

As a researcher, I want verification to spend more on programs that keep
matching, especially a possible first solution, a meaningful improvement or a
candidate close to the verified end of a long source.

**Why this priority** Fuel limits the computation for one input. Repeatedly
starting over consumes capacity that could settle a deeper result.

**Independent Test** Use fixed programs that agree through long prefixes and
require more than the previous automatic maximum on a later input. Include
one true match, one late mismatch, one invalid operation and one unresolved
case. Run ordinary checks alongside them and restart between allowances.

**Acceptance Scenarios**

1. **Given** a qualifying deep candidate that would previously have stopped for fuel, **when** the new policy applies, **then** it automatically receives a higher bounded allowance and can qualify through the authenticated end without manual intervention.
2. **Given** a later failure, **when** more fuel reveals it, **then** the exact earliest failure is reported and the program earns no verified credit for that recipient.
3. **Given** recipients sharing an input but entitled to different allowances, **when** the more advanced one succeeds, **then** the other retains its own authorized outcome and the origin score is unchanged.
4. **Given** a very costly continuation, **when** a service turn ends, **then** other work can proceed and the program keeps its progress, place in the rotation and remaining entitlement.

### User Story 5 - Reach more sequences while retaining earlier learning (Priority: P1)

As a researcher, I want likely first qualifications to receive attention even
when thousands of alternatives match familiar entries. Older discoveries must
continue to contribute to learning.

**Why this priority** Two familiar entries gained 101 of 234 additional current
structures across the direct session. The useful cross-target matches also
required significant computation.

**Independent Test** Mix unsolved, sparsely supported and well-supported
recipients, including expensive candidates, an older waiting check, and a
useful improvement for a solved entry. Vary earlier independent partial
matches and the promise of each current attempt independently. Flood one
solved sequence from many programs while continuing to introduce fresh work.

**Acceptance Scenarios**

1. **Given** equally ready candidates of comparable promise and age, **when** one recipient lacks current support, **then** it receives earlier service than a routine alternative for a well-supported recipient.
2. **Given** a slow recipient sharing work with others, **when** it needs a long continuation, **then** other recipients can settle independently and the slow one continues to advance.
3. **Given** continued arrivals, **when** an older cohort remains eligible, **then** the operator can verify recurring service and actual learning use across old and new cohorts.

4. **Given** two unsupported sequences of comparable length, age and current promise, **when** one has only a short previous partial match and the other has a long one, **then** the former gets earlier attention. Advancing a live attempt cannot count as improving its own competition.
5. **Given** many different programs checking the same familiar sequences, **when** a promising first or improvement arrives for another entry, **then** it gets capacity as workers become free. Expensive incumbents continue receiving turns and unused capacity remains available.

### User Story 6 - Keep intake and publication moving under pressure (Priority: P2)

As the operator, I want training to resume promptly when capacity returns,
without repeatedly preparing the same blocked fit or publishing the same result.

**Why this priority** The inherited run made about 57,000 rejected admission
attempts. The direct run spent 175.5 seconds handling replies.

**Independent Test** Replay arrivals, repeated blocked attempts, bursts of
replies, delayed acknowledgments and a capacity release with fixed inputs.

**Acceptance Scenarios**

1. **Given** unchanged capacity and a waiting fit, **when** other events occur, **then** the fit stays recoverable without repeated full preparation and proceeds once eligible.
2. **Given** several recipients completing together, **when** publication is interrupted and retried, **then** each committed effect appears once and every unfinished effect remains owned.

### User Story 7 - Detect likely late failures selectively (Priority: P2)

As a researcher, I want to identify unlikely full matches sooner while keeping
the exact first failure and useful partial results.

**Why this priority** In a selected replay of 83 known late failures, probing
the 1,000th published term and then the end exposed 76. In a separate visible
replay, asking for the last visible term first increased distinct requests for
all 128 sampled programs. These tests address different decisions.

**Independent Test** Compare ordered checks with selective later probes on
short and long sources, sparse indices, valid programs, early and late
mismatches, expensive probes and missing data.

**Acceptance Scenarios**

1. **Given** a later counterexample, **when** an earlier gap contains a mismatch, **then** the earlier position becomes the first failure and the later observation stays distinguishable.
2. **Given** a successful or exhausted probe, **when** intervening pairs remain unchecked, **then** the prefix and credit stay unchanged. Ordered work remains eligible for service.

3. **Given** another recipient already paid for a compatible later answer, **when** it contradicts an outstanding check, **then** no new execution is needed for that answer. An interrupted gap resumes through the earliest ordered outcome without changing a sibling's permissions.

### User Story 8 - Adapt worker capacity to the workload (Priority: P2)

As the operator, I want automatic sizing to serve the current bottleneck and
adapt again when the mix changes. I also need repeatable fixed allocations.

**Why this priority** In the direct interval, twelve solver workers used only
4.5 worker seconds while fifteen checkers were nearly saturated.

**Independent Test** Alternate qualification pressure, a burst of fitting,
slow replies and recovery with the same total worker budget.

**Acceptance Scenarios**

1. **Given** idle capacity and sustained waiting in another pool, **when** sizing is automatic, **then** usable capacity can move to that work and return as demand changes.
2. **Given** fixed counts or a temporary coordinator pause, **when** delayed replies arrive, **then** fixed counts hold and the pause alone does not cause repeated resizing.

### User Story 9 - Spend exploration effort where it helps (Priority: P3)

As a researcher, I want a fresh model to bootstrap and a mature model to
explore alternatives to repeatedly proposing familiar programs.

**Why this priority** Independent proposals contributed to many repeated
evaluations, as did model proposals. The short study cannot establish the
discovery value of either source after work is shared.

**Independent Test** Compare fixed and maturity-aware exploration on fresh
and mature inputs. Vary independent draws, stateful edits and occasional
multiple edits separately before considering combinations.

**Acceptance Scenarios**

1. **Given** a fresh or struggling run, **when** exploration adapts, **then** independent legal programs continue to supply candidates even without learned donors.
2. **Given** a mature run, **when** effort moves to mutations, **then** source diversity, ancestry, fitting effort, cross-target results and verified gains remain attributable.
3. **Given** identical permitted search inputs, **when** only hidden values, verification timing or probe results change, **then** proposal choice, fitting and visible feedback are unchanged.

### Edge Cases

- A proposal arrives as a shared result is published, withdrawn, quarantined or superseded. A delayed worker returns a conflicting answer after reassignment.
- A program has no visible hits, matches a different origin, or hits again after an early miss. Two entries share a prompt but have different source ends or omit different signed indices.
- A recipient loses its last valid solution while another retains independent support. A review is paused while ordinary training needs the same calculation.
- A save contains old guarded work, a partly delivered proposal, a parked fuel retry, a source conflict and a completed comparison awaiting action. Scratch data is absent on restart.
- A rare expensive program reaches a fuel boundary exactly at a reporting milestone. A long file has gaps or no verifiable end. Neither a milestone nor a resource limit completes a check.
- All capacity is busy, a worker fails, storage fills, a learner update is pending, or a clean stop is requested. A subsequent drain has no new arrivals.

## Requirements *(mandatory)*

### Functional Requirements

#### Share evaluation across proposals

- **FR-001** Every successful fit MUST receive its complete visible origin
  score, including correct positions after a miss, and universal screening
  against the pinned visible catalog even if the origin fails. Account for
  every entry as excluded, matched, unavailable or unresolved. Share compatible
  visible answers across fits and with verification. Compare ways of
  eliminating candidates using shared and distinctive visible positions.
  Preserve complete scoring, exclusions, survivors and unresolved evidence
  under the same permissions. Use visible data alone to choose the order.
- **FR-002** Maintain one persistent evaluation for a selected frozen program
  and compatible catalog, split, execution and qualification rules. Attach
  repeated requests across batches, proposal sources, workers and restarts.
  Already settled recipients require no new qualification work while their
  evidence is valid. Join outstanding work once and request only missing,
  stale or explicitly reopened coverage. A completed empty screen needs
  evidence of complete coverage before it can be reused.
- **FR-003** Verify compatibility at the granularity of the claim. Reusing an
  integer requires the same frozen computation, signed index and compatible
  resource rules. Reusing a verdict also requires the same recipient, source
  identity and qualifying evidence. A matching prefix, similar structure or
  shared answer never certifies another recipient. Invalidate affected claims
  on source, rule, policy or trust changes and retain independent valid support.
- **FR-004** Preserve each occurrence's identity, model version, origin,
  ancestry, constants, comparison duties, visible feedback and attribution.
  Deliver each effect once, including proposals joining during settlement.
  Distinguish a repeated delivery from a new occurrence. Reuse cannot create
  duplicate credit, first discoveries, draws or learned support. A repeated
  executable may need a new origin score or comparison even when all its
  recipient verdicts are reusable.

#### Simplify safely

- **FR-005** Remove unused computation where its removal preserves every
  integer and invalid-operation outcome. Cover unused loop bodies, counters,
  bounds, stores, casts and nested increments. Preserve required evaluations,
  including errors in discarded expressions, reset and exit behavior and
  zero-iteration cases. Check binding-specific conditions on every new fit.
- **FR-006** Retain original, proposed and selected programs, fitted constants,
  rule versions and decisions. Ordinary training qualifies the selected
  executable directly and labels untested changes unchecked. Honor inherited
  comparison duties, explicit comparison modes, maintenance and quarantine.
  Reusing a qualification does not imply agreement between a changed pair.
- **FR-007** Before adopting a rule, require review, regression cases, seeded
  differential tests and equal-limit comparisons for each changed pair over
  the entire required window on representative and held-back programs. Report
  changed values, invalid operations, lost returns and resource recoveries
  separately by rule and work source. Retain the original on rejection or
  inconclusive comparison. A resource limit can hide the answer on one
  side. Recheck both at equal higher allowances when investigating that
  difference and retain the original observations. Quarantine semantic
  regressions, identify affected evidence, reinstate checking and support
  repair. Review systematic fuel losses even when individual cases fall
  back correctly.

#### Consolidate existing work and recover safely

- **FR-008** Accept the installed post-migration save with outstanding work.
  Provide a read-only reconciliation before any irreversible change. Inventory
  original requests, common evaluations, settled recipients, remaining ranges,
  pending feedback, retries, comparisons, reviews, repair and parked reasons.
  An operator MUST be able to account for every obligation before and after
  consolidation, including conflicts. Preserve the original rollback point.
- **FR-009** Retain proven compatible progress and outstanding permissions.
  Verify overlapping claims before combining them. Never infer coverage from
  the furthest cursor alone. Isolate conflicting evidence and report the
  required recovery action. Resume interrupted consolidation without starting
  over or forcing an operator to discard, pause or first drain the backlog.
- **FR-010** Preserve one-action restart, routine and clean-stop saves, the
  two latest independently usable recovery points, historical evidence,
  generation scoring and replay under the original policies. Recover learner
  and optimizer state, model versions, random streams, data order, candidate
  selection, pending draws and ordered deliveries consistently. A damaged
  newest save must leave a usable predecessor. Losing disposable caches must
  never lose a pending obligation or alter a settled decision.

#### Provide more verification fuel and fair service turns

- **FR-011** Increase the automatic per-input fuel available to promising
  programs beyond the current automatic ceiling. Use a recorded, reproducible
  policy based on verified progress, remaining authenticated coverage when
  known and the opportunity for first or improved support. A deep continuing
  match must be able to earn more fuel even for a solved entry. Estimated
  expense alone cannot reduce eligibility, priority or authorized fuel.
- **FR-012** Keep the base allowance for visible scoring independent. Record
  the applicable policy, qualifying evidence, authorized and used allowances,
  outcomes and next permissible attempt per recipient. Preserve earlier
  lower-budget evidence. A higher-budget success cannot stand in for a
  smaller-budget result without proof of compatibility. New permissions
  apply prospectively. Support deliberate retry of inherited suspended checks
  under a recorded grant without rewriting their history.
- **FR-013** Reduce repeated computation during escalation. Distinguish actual
  attempts from avoided work. Stop escalation on a wrong integer or definitive
  invalid operation. Keep exhaustion, interruption, memory limits and source
  failure distinct and resumable where applicable. Bound work, time and memory
  per attempt. Never infer failure or success from elapsed time alone.
- **FR-014** Adapt the work performed per turn to observed effort. Allow cheap
  checks to make progress together and expensive ones to yield between safe
  points. Preserve exact progress, authorized retries and waiting age across
  yields and saves. A yield cannot consume an unused grant or silently restart
  the entire prefix.

#### Prioritize coverage and protect learning

- **FR-015** Favor first support, scarce support and useful improvements.
  Distinguish the need of the sequence from the promise of this attempt.
  At comparable promise, age and source extent favor a weak previous best
  over a strong one among unsupported entries. Distinguish missing history
  from a known poor match. Exclude this attempt and its aliases from prior
  progress. Protect breakthroughs and near completions. Refresh on changes
  to evidence. Share capacity both across sequences competing through many
  programs and among recipients of one program. Preserve aged turns for
  costly checks, routine alternatives, fresh work, outstanding gaps, repairs
  and enabled reviews. Avoid idle capacity when eligible work exists.
- **FR-016** Independently qualify each recipient against every published pair
  through its authenticated end at the pinned revision, in source order up to
  the first definitive failure. Preserve signed indices and exact integers.
  Verified examples and donors require at least 20 consecutive published pairs,
  including at least one held-out pair, and complete agreement. Preserve
  existing evidence weighting. Limited, partial, stale and unresolved results
  earn no verified credit. Retain visible-only correction opportunities.
- **FR-017** Provide recurring opportunities for learning from earlier valid
  discoveries as well as newly qualified ones. Measure distinct recipients
  offered, drawn and actually used, time since use and coverage by cohort.
  Recheck support at use. Preserve ordered effects on withdrawal and repair.
  Separate changes in scheduling from any proposed change to the learning
  distribution.

#### Admit and publish efficiently

- **FR-018** Pace intake using outstanding distinct work and real resource
  pressure. Account for the cost of waiting proposals and pinned data too.
  Avoid repeated full preparation and complete queue counts while relevant
  conditions are unchanged. Resume admission on available capacity without
  starving existing work. Preserve explicit drain and suspension controls.
- **FR-019** Allow compatible results and their effects to settle together.
  Publish evidence, remaining work, support changes and delivery obligations
  consistently. Reject stale, conflicting and superseded replies. Make repeats
  harmless. With the same ordered decisions preserve the same learner inputs
  and visible outcomes regardless of grouping. Each proposal must use one
  consistent version of the model. Preserve the exact training examples,
  weights and order for a replay of those same decisions.
- **FR-020** Keep the [historical minimum](../010-reduce-discovery-storage/contracts/retention.md)
  including failed and partial qualifications. Bound rebuildable lookup data,
  empty-screen detail and diagnostics. Release scratch only after the last
  dependency is safe. Avoid a permanent negative record per catalog entry
  and a new traversal of prior history for each fit. Measure lookup, write,
  recovery and space costs including the proposal links that remain.

#### Evaluate selective probes and worker allocation

- **FR-021** Evaluate selective later probes after a promising prefix against
  ordered qualification, including intermediate and final published positions.
  Measure visible probe ordering separately, charging distinct executions
  after sharing. Keep later probes inside independent verification. Select
  positions by published order and resolve them to actual source indices.
  Compare ordered service, using answers already earned elsewhere, and
  deliberate extra execution separately. Include successful, short,
  expensive, unresolved and late-failing families in each applicable arm.
- **FR-022** A later contradiction can rule out full agreement and guide
  remaining verification. It cannot advance a consecutive count or identify
  the first failure across a gap. Settle earlier pairs, preserve the later
  observation and avoid further unnecessary demands past a known failure.
  Preserve the obligation to resolve earlier gaps through restart, including
  when remaining work moves to background service. Give it recurring turns.
  Never promote a speculative resource failure into an ordered verdict.
- **FR-023** Automatically rebalance available worker capacity as demand changes
  in either direction. Account for useful service, waiting and interference
  between workers. Distinguish a delayed coordinator, blocked storage or a
  burst of replies from sustained demand. Avoid repeated reversals in a
  stable workload. Preserve fixed counts, operator limits and work in flight.
- **FR-024** Recover worker loss and interrupted assignments with their last
  durable progress and a single valid owner. Expose effective allocations,
  reasons for changes and blocked work. Exhausted or unavailable work must
  wait for a relevant change or authorized retry without a busy retry cycle.

#### Evaluate adaptive exploration

- **FR-025** Compare the existing proposal mix with reduced mature independent
  sampling, increased stateful mutation and occasional coordinated edits.
  Measure each separately before combinations. Preserve independent legal
  sampling throughout, bootstrap opportunities, model proposals, ordinary
  edits and transfer. Record the policy, permitted maturity signals, ancestry
  and random state needed to explain and reproduce choices.
- **FR-026** Keep hidden terms, failure positions, speculative results,
  qualification cost and queue timing out of proposal selection, fitting,
  visible scoring, edit selection and donor ranking. Changes in verified
  membership and learned weights remain legitimate inputs. Evaluate policy
  changes at comparable active time and fitting effort. Preserve a way to
  reproduce the fixed comparison without maintaining parallel training paths.

#### Operate and evaluate the complete system

- **FR-027** Preserve CPU and accelerator operation, all three device decoder
  choices, current trained models, ordinary monitoring, historical review,
  replay, catalog maintenance and detailed opt-in profiling. Report distinct
  evaluations and recipient obligations separately from attached proposals,
  repeated returns, new verdicts, parked work and active service. Preserve
  the five qualification bands, first historical and first current counts,
  restorations, withdrawals and improvement attribution.
- **FR-028** Measure queue growth, ages, service by class and effort, fuel
  authorized and consumed, retries, useful progress, admission and publication
  costs, evidence reuse, storage growth, save and restore time. Distinguish
  measurement from startup, warmup, drain and shutdown. Include routine
  pauses in sustained results. Refresh the ordinary monitor once a minute
  by default. Keep detailed collection optional and report missing coverage.
  Attribute service, fuel, simultaneous work and waiting to sequences
  across programs from opening through close, including unfinished checks.
  Count joint service only once. Distinguish historical need, current
  promise, changes in support and unknown observations. Quantify the cost
  of profiling itself.
- **FR-029** Use existing captures, isolated local comparisons and failure
  tests first. Test plausible strategies beyond early proxies using
  native execution, independent held-back families and paired comparison
  with uncertainty and complete costs. Repeat close timings in isolation.
  Resolve remaining device-dependent decisions in one short resumable workstation
  command with a compact upload. Justify a longer sustained confirmation or
  another run to the maintainer first. Preserve partial results, uncertainty,
  operator stop and compatible resume. Forecasts and performance targets
  cannot stop a valid run or invalidate useful measurements.
- **FR-030** Report each workstream's measured benefit, side effects, unresolved
  questions and adoption decision. Assess enabling changes with their
  dependents. Discuss observable policy changes with the maintainer before
  adoption. Retire superseded paths, diagnostic experiments and unused
  controls after acceptance. Retain supported operations and regression cases.

### Key Entities

- **Proposal** — a particular attempt, with its origin, model version, source,
  fitted binding, feedback and rewrite lineage. Several proposals may select
  the same executable.
- **Evaluation** — the shared, persistent record of what a frozen executable
  has established under compatible catalog and policy identities, which
  proposals depend on it and what remains to be done.
- **Recipient obligation** — one sequence's independent qualification,
  source and split, exact prefix, observations beyond gaps, outstanding work,
  allowance and outcome.
- **Verification grant** — the authority to spend a bounded amount of fuel on
  an input, with the evidence and policy justifying that amount.
- **Learning support** — a current verified result that authorizes a training
  example or donor, its independent alternatives and its actual use.
- **Recovery point** — a consistent generation of learning, search, evidence
  and unfinished work with enough information to resume or identify a blocker.

## Success Criteria *(mandatory)*

### Measurable Outcomes

Correctness, recoverability and evidence integrity are release conditions.
Performance comparisons guide adoption. An inconclusive comparison remains
useful evidence. A change that costs more in isolation can stay when a
measured combined result justifies it. More raw checks or fewer pending rows
alone cannot establish improvement.

Use three comparisons so each claim has a clear denominator.

| Comparison | What to count |
| --- | --- |
| Fixed work | Replay the same arrivals, sources, starting progress and permitted budgets. Count each distinct evaluation and recipient once, with requests, retries and unresolved pairs reported separately. Compare expanded fuel as an additional policy change. |
| Matched discovery time | Count distinct entries receiving their first current support through ordinary discovery per active hour, including routine stalls. Separate first-ever historical gains, restorations, review and migration. Compare work outstanding at both ends. |
| Learning use | Count distinct newly offered supports used in a completed optimizer step, time to first use and the fraction of previously supported entries used again. Report repeat draws, withdrawals and offers still awaiting use at the cutoff. |

- **SC-001** On fixed proposals, every visible score, recipient, first failure,
  prefix, coverage gap, stop reason, support decision and attribution agrees
  with independent evaluation under the same rules. Changing only hidden
  evidence with permitted search inputs held fixed changes zero search
  decisions. Repeats and replay issue zero duplicate credits.
- **SC-002** Replaying the six common executables with repeated origins leaves
  at most six distinct active evaluations under one compatible policy. Once
  settled, the next identical wave adds zero recipient checks requiring
  qualification, performs no repeated full screen and still delivers all
  origin feedback. Demonstrate that a changed source, allowance or required
  comparison reopens exactly the work that needs it. For each candidate
  screening order reconcile all visible outcomes with the exhaustive
  oracle and report actual execution, lookup and index costs.
- **SC-003** For adopted simplifications, require zero changed integer answers,
  zero changes between an integer and an invalid operation, and zero accepted
  losses of a returned value in the comparison suites. Demonstrate less
  worker time on the captured discarded-loop cases, including long inputs.
  Report recoveries and regressions separately. A disputed rule can be
  disabled and its affected results traced and repaired.
- **SC-004** Reconcile 100% of the pre-existing obligations and published
  effects after consolidation, interruption, repeated recovery and loss of
  disposable data. Demonstrate continued training from a congested save,
  fallback from damage to the latest save, unchanged historical scoring,
  a finite drain ending with only explicitly explained suspensions and
  rollback against the untouched original with its producing version.
- **SC-005** At least one valid deep case requiring more than the previous
  automatic maximum on a single input reaches verified end automatically.
  A matched negative control exposes its exact late failure. Demonstrate
  a higher aggregate allowance for the same cohort of promising checks.
  Count each distinct input at its highest authorized budget once per
  evaluation, excluding duplicate requests and retries. Report actual fuel
  spent, additional pairs settled and cases recovered. Show less repeated
  effort at equal allowances, unchanged base-budget origin results and
  restartable progress on remaining gaps.
- **SC-006** Under continuous mixed arrivals, every continuously runnable
  class receives service within its declared rotation. In a fixed competition
  for capacity, a recipient with no current support advances before an equivalent
  routine alternative. Report time to first support, progress of expensive
  continuations and the fraction of each eligible cohort actually used for
  learning. Demonstrate the prior-depth preference under matched conditions
  and protected completion for a promising longer match. Compare per-entry
  service concentration, contention and wait tails including open work
  against a binary support preference. Show recurring use across successive
  learning windows.
- **SC-007** On the same blocked admissions and reply bursts, reduce repeated
  preparation, coordinator time per settled distinct result and time from
  released capacity to useful new work. At fixed distinct work, increasing
  repeats must not multiply recipient processing or permanent verdict data.
  Report space per distinct result and marginal space per repeat, lookup
  latency, total writes, peak space, save and restart costs on both fresh
  and mature histories.
- **SC-008** In the probe comparison, recover identical ordered conclusions
  for every case. Report earlier exclusions, distinct calls, fuel, time,
  inconclusive probes, background time to settlement, charged lookups and
  cost on valid programs. Adopt a strategy only with a demonstrated net
  benefit after filling gaps and sharing answers.
- **SC-009** At equal capacity, compare automatic and fixed allocations through
  changes in demand and recovery. Demonstrate a useful transfer in both
  directions, uninterrupted service for every needed pool, no lost work,
  unchanged fixed counts and lower waiting or more useful completions across
  the mix before changing defaults.
- **SC-010** For each exploration policy report distinct verified entries,
  time to first bootstrap support, structures explored, proposal diversity,
  useful learning draws and fitting effort by source, including cross-target
  effects. Preserve independent exploration at every maturity level. Require
  evidence of benefit beyond timing variation and review any coverage or
  diversity loss before changing defaults.
- **SC-011** On a matched replay of the failing workload, retain intake and
  learner progress through the closing interval while servicing the backlog.
  Replay repeated waves of the same fits with new origins. After the first
  wave settles, each subsequent wave must return to the same starting count
  of outstanding recipient checks and undelivered feedback before the next
  wave at a sustainable offered rate fixed in advance. Under deliberate
  overload demonstrate controlled intake, observable waiting and recovery
  when load falls. Reconcile attached and suspended work separately.
- **SC-012** Aim to increase distinct first current qualifications per active
  hour and useful learning from new and existing entries at comparable
  resources. Report first historical discoveries, improvements, time to
  actual use, terminal backlog, proposals and updates separately. Compare
  equivalent starting saves and settings, include routine saves and disclose
  changes in work mix. A short sample with few discoveries supports a
  mechanism or capacity finding only. Mark any sustained yield claim without
  adequate evidence as unresolved.
- **SC-013** An operator can identify why intake has paused, distinguish
  repeated requests from fresh work, see which checks gained fuel and
  determine how to resume blocked work from ordinary reports. Demonstrate
  these tasks on both a normal run and a recovery exercise. Record a
  supported outcome or a reason to defer for each of the nine workstreams.

## Assumptions

- The baseline is the installed [current save](../../README.md#workstation-state-layout)
  and the [study's direct qualification policy](https://github.com/grugnog/oeis-learn/blob/c8f56d4aeec27046a6643a459a91a9392caecca4/scripts/evaluation-study.md).
  Capture effective settings in comparisons. The two private study copies
  are evidence only. Production recovery must handle the actual inherited queue.
- With the standard 16 million fuel per input, today's automatic qualification
  allowances reach 64 times base after 10,000 consecutive matches. The
  previous automatic maximum is therefore 1,024 million fuel per input.
  Separately authorized retries are a different comparison. Determine the
  new grant sizes, fairness windows and operating budgets from local evidence
  before comparative trials. Document them in advance and preserve their
  versions. No new term-count stop is introduced.
- The [constitution](../../.specify/memory/constitution.md) governs discovery,
  evidence, search isolation and recovery. Preserve the scientific guarantees
  of [universal evaluation](../008-expand-program-discovery/contracts/evaluation.md),
  [coordinated learning](../009-migrate-coordinator-to-rust/spec.md) and
  [retention](../010-reduce-discovery-storage/contracts/retention.md).
  Where older comparison defaults differ, follow the constitution for new
  fits and preserve every inherited comparison commitment. Historical
  policies govern their own records. New scheduling and grants
  can change future training trajectories. Reproducibility applies to recorded
  inputs, decisions and supported recovery, without promising identical future
  discoveries under a changed policy.
- Use the paired study and existing local replays before collecting new
  workstation data. Cover the inherited and direct workloads separately.
  Keep A016825 and A093178 as positive cross-target examples and the six
  common executables as repeat controls. Include independent held-back
  cases, successful and failing long programs and workloads without repeats.
  Use observed concentrations and durations to select workloads. They impose
  no runtime limits.
- Shared evaluation, recovery, higher automatic fuel for promising work,
  fair progress and the evidence guarantees are required. Selective probing,
  allocation strategies and exploration changes require a comparison and
  an explicit decision. Keep existing defaults where a replacement lacks
  support. Discuss broader behavioral or retention changes before adoption.
- Model architecture, solver replacement, a new accelerator platform,
  wholesale storage replacement and reopening the retired format-6 import
  are outside this feature. The design may change substantially within these
  boundaries. Preserve portability across CPU-only, shared-memory and
  separate-memory accelerator systems.
