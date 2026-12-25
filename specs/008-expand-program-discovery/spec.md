# Feature Specification: Expand program discovery across the OEIS catalog

**Feature Branch** `008-expand-program-discovery` from `main` at `18b930e4`

**Created** 2026-12-24

**Status** Draft for maintainer review

**Input** Find more distinct, independently verified solutions per hour. Try every
fitted program across the full catalog, follow promising matches further, keep
old discoveries current and use relationships between programs to guide new
discoveries. Start with universal matching. Protect the quality of training
evidence, favor local replay and consult the maintainer before changing defaults.

**Design goal** Replace separate direct and cross-target checks with one
catalog-wide evaluation. Aim to find more distinct verified entries per hour
and catch false successes, even if that means checking fewer proposals. Build
both structural and learned search into discovery. The current learner supplies
a comparison point. Its storage, worker boundaries, search heuristics and file
formats are open to replacement. Keep the scientific and recovery guarantees
below with one production path for each responsibility.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Discover every recipient of a fitted program (Priority: P1)

A researcher generates a formula for A. Even if it fails A, the learner checks
whether it fits B, C or any other sequence. It shares the arithmetic and reports
each recipient's result separately.

**Why this priority** Today capacity and which sequence prompted the formula
can determine whether a valid discovery is even considered. This is the largest
change to the discovery process and the first one to validate.

**Independent Test** Fix a catalog and fitted programs. Compare the complete
result set against checking each program on each entry separately. Repeat with
little worker capacity, duplicates, interrupted work and a different worker count.

**Acceptance Scenarios**

1. **Given** a program wrong for A but correct for B and C, **when** B starts at
   a negative index and C has gaps, **then** both are found at their actual
   positions and the visible score for A still includes hits after its first miss.
2. **Given** a probe of a later position, **when** one sequence omits it and
   another differs there, **then** only the latter is ruled out. Exhausting the
   common starting positions leaves all other groups accounted for.
3. **Given** a thousand exact visible matches, **when** the learner lacks immediate
   capacity, **then** it preserves outstanding work, makes progress across groups,
   and finishes the finite batch after restart without lost or duplicate credit.
4. **Given** B and C require the same value and B ends earlier, **when** both pass
   the shared checks, **then** B records its verified end and C continues alone.
   Once no recipient needs another value, evaluation for that group stops.
5. **Given** the same binding arrives twice and one recipient has a current
   verdict, **when** the remaining recipients qualify, **then** existing evidence
   is reused, each eligible recipient can contribute to learning and the report
   distinguishes new evidence from repeats and actual training use.

### User Story 2 - Trust long and expensive discoveries (Priority: P1)

A researcher wants a formula that matches thousands of terms to receive enough
execution budget to check the remaining published values. They can distinguish
a wrong answer from an unfinished check.

**Why this priority** Five archived programs agreed through the old 10,001-term
limit and failed later. An expensive evaluation can also stop a correct formula.

**Independent Test** Replay A317439 and A317440 against their pinned long term
files (b-files), a correct expensive program and a program that agrees at every
sampled position but fails in between. Interrupt and resume each.

**Acceptance Scenarios**

1. **Given** those five old successes, **when** checked under the extended policy,
   **then** their first disagreement at original index 11,362 is located, historical
   reports remain reproducible and they earn no current verified credit.
2. **Given** an expensive correct program with a long verified prefix, **when** a
   term runs out of execution fuel, **then** a larger bounded allowance can recover
   the value. If work remains, the record identifies the next outstanding check.
3. **Given** a sparse check fails far ahead, **when** intervening positions remain
   unchecked, **then** the known wrong program cannot earn credit. The report
   distinguishes that counterexample from the first consecutive failure.
4. **Given** 20 published terms split into 10 visible and 10 reserved, **when** all
   20 match through a verified end, **then** the short visible portion does not
   bar qualification. A 19-term source remains reportable below the minimum.

### User Story 3 - Keep historical discoveries current (Priority: P1)

An operator can opt into ongoing background maintenance or request a single
review. When new terms arrive or simplification improves, the operator can
see which programs need review, what changed and why.

**Why this priority** Existing discoveries can carry old limits and obsolete
simplifications into future training for years.

**Independent Test** Use a saved archive, a revision with appended and corrected
terms, and a revised simplification policy. Compare uninterrupted review against
pause, restart and repeated review while training publishes new discoveries.

**Acceptance Scenarios**

1. **Given** maintenance is off, **when** training starts, **then** no historical
   sweep starts. **When** enabled, **then** old capped discoveries with longer
   sources receive priority and other stale results eventually receive service.
2. **Given** only one source has changed, **when** review runs twice, **then**
   unchanged evidence is reused where justified. A corrected prefix or changed
   split invalidates dependent checks. Each replacement has a reproducible history.
3. **Given** an older review in flight, **when** a newer revision or result arrives,
   **then** the older result cannot replace it. A current mismatch withdraws that
   binding from future verified use without erasing independent alternatives.
4. **Given** a missing original or unauthenticated source, **when** maintenance
   reaches it, **then** it reports the limitation, preserves prior evidence and
   continues other work without claiming a new success.

### User Story 4 - Find and use structural relatives (Priority: P2)

A researcher asks for related sequences or programs from a saved generation,
including sequences with different outputs that share a recurrence. The learner
can try adapting a relative to a new target.

**Why this priority** Matching numbers alone misses reusable algorithms.
The existing model may also recognize a family before the target has any program.

**Independent Test** Hide one member of a known family, search by entry and
by program, explain the neighbors, then measure rediscovery from visible inputs
on a frozen archive with the target's solutions excluded.

**Acceptance Scenarios**

1. **Given** two loops with the same state update but different initial values,
   **when** searching by structure, **then** the report shows the shared update
   and differing parts. It does not assert equivalence.
2. **Given** an unsolved sequence, **when** searching by learned similarity,
   **then** its visible inputs suffice. The report identifies the scoring model,
   any unavailable signals and the reasons candidates were ranked.
3. **Given** a retrieved template, **when** fitting or mutating it for another
   target, **then** only visible evidence guides the attempt. It must earn its own
   qualification before use as a verified training example or donor.
4. **Given** a related-program proposal that fails its intended target,
   **when** it fits another entry, **then** the ordinary discovery process can
   publish that result with its donor, retrieval method and edits recorded.

### User Story 5 - Spend search time on useful proposals (Priority: P2)

The operator can keep broad exploration at startup and test a smaller independent
draw share on mature archives, more edits to stateful programs and occasional
multiple coordinated edits before evaluating the child.

**Why this priority** New discoveries, contributions to later successes and
diversity can differ substantially from raw proposal counts.

**Independent Test** Replay the same saved parents and prompts with fixed random
seeds, comparable fitting work and time. Include a child needing two changes
whose intermediate program performs poorly.

**Acceptance Scenarios**

1. **Given** cold and mature saves, **when** comparing allocations, **then**
   fresh legal proposals remain available in both and the report separates first
   solves, alternatives, indirect contributions and cost by strategy and route.
2. **Given** coordinated edits, **when** a child is generated, **then** it may
   cross a weak intermediate state. Its final program is legal, its parents and
   edits are attributable, and a restored run retains the chosen policy.
3. **Given** different amounts of verified continuation, **when** selecting
   training examples, **then** longer valid continuations receive greater weight.
   A known counterexample cannot become a positive target by passing a threshold.

### User Story 6 - Simplify discoveries without losing correct programs (Priority: P2)

A researcher wants shorter, reusable programs, including on historical
discoveries, with an explanation of each accepted or rejected change.

**Why this priority** Unused assignments, repeated computations and declarations
can obscure related programs. Removing them can change errors or execution costs.

**Independent Test** Test each proposed rule alone and together on representative
and held-back bindings. Include extreme signed indices, invalid conversions,
zero-iteration loops and programs near resource limits.

**Acceptance Scenarios**

1. **Given** an unused assignment that could still fail, **when** removal changes
   a value or observable error, **then** the original is retained and the first
   difference can be replayed.
2. **Given** a simplification valid only for a particular binding, **when** a
   related program receives different constants, **then** it must establish the
   preconditions anew. Any selected replacement earns independent qualification.

### Edge Cases

- Duplicate visible prefixes with different lengths, signed or sparse positions,
  integers wider than machine words, missing values, collisions and entries with
  no usable prompt.
- Constant, periodic and nearly identical outputs with very large recipient
  groups. A failure at one input cannot invalidate an entry that omits it.
- An exhausted probe can be retried at greater cost. A genuine invalid operation,
  a wrong value, a missing source and an interrupted worker have different meanings.
- An extended source can correct earlier terms, change the visible split or end
  before a prior projection. No unverified gap can be filled from a different source.
- Multiple proposed programs simplify to the same executable. One structure can
  also have several bindings, recipients and historical versions.
- A catalog update, training save or worker loss can coincide with maintenance,
  changed scoring weights or a large unfinished group of checks.
- A comparison can finish with no first solves, overrun an estimate, lose an
  optional metric or stop partway through. A changed catalog on resume can
  invalidate a comparison without invalidating the original observations.

## Requirements *(mandatory)*

### Functional Requirements

#### Universal evaluation

- **FR-001** Evaluate every successfully bound program from every proposal
  source against every usable entry of the pinned catalog in one workflow.
  The intended target identifies origin and receives a complete visible score,
  including nonconsecutive hits. Its failure cannot prevent other discoveries.
  Account separately for unusable entries.
- **FR-002** Matching MUST use each entry's fixed visible positions and exact
  signed integers. Missing positions impose no test. An early rejection requires
  conclusive evidence for that entry. A visible match requires every visible pair.
  A filter rejection need not produce a complete near-miss report for other entries.
- **FR-003** Resolve applicable verdicts first. Share simplification for the same
  binding and preconditions, and compute each required value once in a joint
  evaluation. Reuse visible results in qualification only for the identical
  frozen execution. Across stages, workers and saves check executable, binding,
  input, execution rules and budget compatibility. A failed lower-budget
  attempt cannot settle a higher-budget request. Verdict reuse also requires
  identical source, split, entry and qualification policy.
- **FR-004** Scheduling MUST preserve all unresolved recipients under pressure,
  bound outstanding work, expose backlog and age, and provide fair progress on
  new and deferred work, including rare layouts and very large groups. Defer
  or slow intake under pressure. No recipient count, queue size, time slice or
  examination limit may discard a match. Recover interrupted work and publish
  each distinct earned result once.
- **FR-005** Search, fitting, edit choice, transfer ranking and visible filtering
  MUST use only visible evidence and permitted saved training information.
  Reserve hidden terms for independent qualification and reporting. Do not leak
  other recipients' held-out values, failure locations or evidence lengths through
  caches, candidate order, relatedness features or search priority.
- **FR-006** For each visible survivor, independently establish the selected
  executable's outcome at the original positions. Preserve target, recipient,
  proposal source, ancestry, program and rule identities. Distinguish first
  solutions, repeats, new alternatives and improvements. Make every independently
  eligible recipient available to training. Measure distinct recipients offered,
  sampled and used in updates, with their weights. Repeated publication cannot
  multiply credit for the same discovery.

#### Extended qualification and learning

- **FR-007** Under constitution 4.0.0, checking MUST continue beyond 10,001
  terms to the authenticated end, first disagreement or definitive execution
  failure. Record unresolved work separately. Preserve exact consecutive count,
  held-out support, first failure when known, source identity and stop reason.
  Carry longer results through comparison, publication, recovery, training,
  monitoring and profiling. Keep historical bands comparable and report longer
  coverage explicitly. Refresh the monitor every minute by default with
  totals, changes and rates for distinct currently qualified entries at
  20–99, 100–999, 1,000–9,999, 10,000–99,999 and 100,000+ terms. Show
  outstanding checks and terms checked during the interval separately.
- **FR-008** Larger-index probes MAY be used for early filtering and
  counterexamples. Favor positions that eliminate many remaining entries for their cost.
  Record sparse observations separately. Only an unbroken run of checked
  published pairs in source order contributes to consecutive evidence.
  A mismatch rules out full agreement immediately. Resolve the earliest failure
  in order without assuming disagreement persists at later indices.
- **FR-009** Give longer verified prefixes access to larger, bounded per-input
  fuel budgets. Calibrate and record a reproducible retry schedule using observed
  recovery and cost. Contain time, work and memory per attempt. Exhausting the
  schedule leaves an unresolved check that can resume with a revised allowance.
  A speculative probe that exhausts its budget must not eliminate a recipient
  that could succeed under its ordered allowance. Do not escalate wrong answers
  or invalid operations. Distinguish resource limits, interrupted work and
  incomplete sources. Save progress, budget history and the applicable limits.
- **FR-010** Verified training and donor status MUST require at least 20
  consecutive exact terms, at least one held-out match and agreement throughout
  the qualifying window. Under constitution 4.0.0 that window ends
  at the authenticated source end. Give continuous, increasing weight to stronger
  eligible evidence. A failed, pending or inconclusive result earns no new verified
  credit. Visible near misses remain available for correction.
- **FR-011** Preserve previous evidence and replay under its original policy.
  On activation, distinguish historical eligibility from current verification.
  Pending review confers no current verified status. Withdraw disproved bindings
  from future verified use and keep independently valid alternatives. Report
  any temporary change in training coverage before switching a saved run.

#### Maintenance and simplification

- **FR-012** Provide an opt-in persistent background review and a finite
  on-demand review of existing discoveries. Support preview, progress, pause,
  resume, cancellation and independent selection of requalification and
  re-simplification. Allow operators to bound resource use and give training
  priority. No implicit network refresh or unrequested historical sweep.
- **FR-013** Identify affected records when an operator activates a new catalog,
  source, execution, simplification or qualification policy. Prioritize capped
  results with longer sources. Reuse a checked prefix only when its identity and
  meaning are established under the new policy. Revisit all affected bindings,
  even when a simpler alternative exists.
- **FR-014** Review MUST preserve originals, fitted values, earlier verdicts,
  changes and provenance. Publish updates consistently with training and saves.
  Reject stale completions, recover safely after interruption and make repeated
  review of unchanged inputs idempotent. Expose unresolved history and rollback.
- **FR-015** Measure simplification opportunities on recent and historical
  programs, including hard loops, redundant control assignments, unused locals,
  repeated updates and overlapping literal rules. Implement and test promising
  rules. Preserve traps, binding restrictions and returned values at
  resource boundaries. Keep the original on rejected or inconclusive comparison.
- **FR-016** New or changed rules MUST undergo review, regression and seeded
  differential tests, including every changed pair over its full comparison
  window on representative and independently reserved programs. Include published
  positions beyond the old cap. Supplemental test inputs cannot earn credit.
  Compare changed programs during training and re-simplification. Check whole
  windows on visible hits and maintenance. In training, once evidence rules
  out selecting a rewrite, atomically schedule the original for independent
  universal evaluation and finish outstanding comparisons in the background.
  Retain the remaining work across saves. No pending comparison may authorize
  a rewrite. A late counterexample still requires replay and quarantine.
  Keep maintenance and rule tests synchronous. Compare the visible demands
  of misses and retain opt-in full testing of their origins. Distinguish unchecked,
  fresh, unavailable and reused evidence. Always qualify the selected executable.
  Record replayable validation errors, newly exhausted inputs and recoveries by
  participating rule and work source. A reproduced changed integer or changed
  invalid-operation result requires quarantine and repair. A fuel loss retains
  the original for that case and calls for a cost review of the rule. Support
  disabling suspect rules and finding affected records for requalification.

#### Related programs and discovery policy

- **FR-017** Provide reproducible command-line search across the saved archive
  by entry or program, with a caller-selected result count, human-readable
  explanations and machine-readable output. Support structural similarity,
  learned sequence similarity, model likelihood of a proposed structure and
  a combined view when available.
  Show related IDs, program forms, fitted constants, shared and differing parts,
  score components, model and archive versions. Explain absent inputs and ties.
  Display qualification evidence separately after ranking.
- **FR-018** Structural similarity MUST account for reusable computation across
  renaming, constants, initialization and return differences, while distinguishing
  state dependencies and control. Treat similarity as a hypothesis. A retrieval
  representation alone cannot authorize an executable rewrite. Invalidate or
  refresh stale model-dependent results.
- **FR-019** Generate real proposals by transferring, refitting and editing
  retrieved structures. Send them through universal evaluation. Compare with
  existing donor selection and simpler baselines on held-back families and
  time-separated examples. Exclude target solutions, later information and
  evaluation labels from retrieval and fitting.
- **FR-020** Evaluate reduced mature independent sampling, increased stateful
  edits and occasional coordinated edits separately before combining them.
  Redirect freed capacity to stateful edits and related-program proposals.
  Compare fixed and maturity-aware allocations. Maintain independent legal
  exploration, strong bootstrap coverage, reproducible settings, ancestry and
  recovery. Compare distinct verified gains, diversity and cost at comparable
  discovery time and fitting effort.

#### Operations, replacement and validation

- **FR-021** Expose steady-state monitoring and detailed profiling of candidate
  counts, eliminated groups, execution reuse, checks per recipient, outstanding
  work, maintenance costs, evidence changes, proposal sources and resource
  pressure. Keep expensive diagnostics opt-in. Preserve CPU and accelerator
  operation, all three decoding choices, automatic and fixed worker sizing,
  existing trained models, archives and complete checkpoint recovery.
- **FR-022** Compare genuinely different designs for concurrent catalog access,
  joint evaluation and work distribution on equal coverage. Reassess fitting,
  proposal normalization, retained memory, checkpointing and caching against
  costs in the revised workflow. Record a decision for each. Evaluate enabling
  changes with their dependents, including any local slowdown.
- **FR-023** A migration may replace existing formats and policies. Demonstrate
  recovery from a current save and rollback to the untouched prior save. Preserve
  replay of historical evidence with versioned inputs and the producing revision
  where needed. Retire superseded modes, flags, readers and experiments from the
  live system. Document migration, operator controls and any changed behavior.
- **FR-024** Report the validity of evidence separately from the decision to
  adopt a change. Estimates of elapsed time, storage, throughput, utilization,
  backlog, sample size or yield MUST NOT reject, abort or invalidate a study.
  Show elapsed time, completed and pending work, actual resource use, warnings
  and stop reasons. Support a clean operator stop, retain valid results and
  resume compatible unfinished work.
  Isolate unsafe or corrupt work and exclude unsupported conclusions.
- **FR-025** Resolve comparisons locally with tests, existing evidence and
  replay first. Request accelerator time only for an identified decision that
  depends on the device. Combine unresolved checks in one resumable command
  with one compact upload. Prefer the shortest representative replay over live
  training. Justify any additional run to the maintainer before scheduling it.

### Key Entities

- **Fitted program** — structure, constants, executable identity, execution rules
  and proposal provenance.
- **Recipient** — catalog entry with a fixed visible prompt and an independently
  identified published source.
- **Qualification record** — a program and recipient's ordered evidence, separate
  probes, limits, disposition, policy, source revision and eligibility.
- **Review** — a resumable set of affected records, proposed changes, committed
  decisions and unresolved work.
- **Related-program result** — a ranked relationship with its evidence, differing
  parts, contributing signals and archive or model identity.

## Success Criteria *(mandatory)*

### Measurable Outcomes

The tests below separate correctness from benefit. A wrong result blocks the
affected change. A slow, short or negative experiment can still answer a
question. Record what the evidence supports, what remains uncertain and which
decision it informs. Counts in regression examples describe fixtures.

- **SC-001** On the agreed exhaustive comparison panel, every visible match and
  each survivor's final qualification, stop reason, first failure and eligibility
  agree with independent checks under the same policy. Zero lost recipients,
  false admissions or duplicate training credits after draining and restarting.
- **SC-002** Count actual program calls in an uninterrupted joint check. For
  the same executable, binding, rules and budget, evaluate each required index
  at most once regardless of recipient count. Include overlapping layouts and
  warm verdicts. Report speculative calls, escalations and interrupted retries
  separately. Request no further values once no recipient needs them.
- **SC-003** Locate the late failure on all five long regressions. Qualify a
  correct expensive control beyond 10,001 terms and recover its exact count,
  eligibility and weight after restart. Detect a rewrite differing only beyond
  the old cap. Award zero contiguous matches for unchecked gaps. Changing only
  hidden terms cannot change visible decisions in a replay with frozen weights,
  proposals and donor set.
- **SC-004** In a mixed maintenance replay, account for every affected record.
  Uninterrupted and restarted reviews reach the same current eligibility and
  provenance. A second unchanged pass creates zero new verdicts or credits.
  Historical results remain readable. With maintenance disabled, it schedules
  zero checks.
- **SC-005** On the independently reserved simplification panel, accepted changes
  produce zero changed integers, changed invalid operations or lost returned
  values. Report encoded bits, execution cost, recovered values and rejected
  changes per rule and in combination. Justify retention by measured benefit
  to the combined system, safety or removal of redundant behavior.
- **SC-006** Repeated related searches at the same versions return the same
  ordered IDs and explanations. Recover the expected structural relations on
  controlled examples. On independently labeled families report archive coverage,
  ranks, recall at stated result depths, latency and verified rediscovery versus
  baselines. Separate absent donors from ranking misses.
- **SC-007** Compare strategies using distinct newly verified entries per
  active hour, including routine pauses, and per 1,000 fits on held-back work
  under the same qualification policy. Break out direct and other-entry
  discoveries, improved solutions, alternatives, indirect contributions,
  training use and diversity. Report raw counts, costs and uncertainty.
  For a new default, show a benefit at comparable effort against an objective
  set before the comparison and review trade-offs with the maintainer. A short
  replay alone cannot establish long-term yield.
- **SC-008** Replay the same arrivals for each design. Use measured fitted-program
  arrivals where available, otherwise a labeled workload with explicit assumptions.
  Report backlog and oldest age over time, drain time or remaining work, elapsed
  time, completed programs and recipients per second, worker pressure, save and
  restore costs and model updates where observable. Compare against independent
  equal-coverage checks. Use the current restricted learner to quantify the cost
  of changing coverage. Report any lost capacity and any gain in resolved checks.
- **SC-009** Demonstrate save, restart, rollback and any migration on local fixtures.
  Recover frozen programs, outstanding work, model and optimizer state, random
  and data order state, policy identities and eligibility. Verify the supported
  device, decoding, worker, monitoring and profiling interfaces using shared
  tests and applicable prior evidence. Exercise changed device behavior where
  needed. Account for each experiment and remove superseded production code
  and temporary diagnostics.
- **SC-010** In local validation, exceed an estimate, finish a sample with no
  new solutions, omit an optional metric and interrupt a comparison. Preserve
  valid observations in each case. Resume only missing compatible work. Changing
  the source on resume must prevent combining incompatible observations. Inject
  a wrong result and verify that its candidate cannot be selected. Record any
  device time requested and used, its purpose and what it resolved or left open.

## Assumptions

- The maintainer ratified [constitution 4.0.0](../../.specify/memory/constitution.md)
  on 2026-12-24. The full-source rule and five monitoring bands govern new
  evidence. Activation on an existing run requires a reviewed migration.
  Historical results retain their original policy.
- Universal coverage replaces restricted matching modes. Preserve historical
  data, policy identity and independent reproducibility. Retaining old search
  paths, admission limits or identical future proposal streams is unnecessary.
- Review is prospective. Withdrawing a discovery does not undo prior training
  updates. No automatic retraining, catalog downloading, mathematical proof,
  new instruction language, model architecture change or new accelerator
  integration is in scope.
- Keep partially correct programs out of positive training by default. A separate
  offline study may assess visible-only guidance. Any live behavioral change,
  migration trade-off or different evidence standard needs maintainer review.
- Plan for zero dedicated HIP runs. If device evidence is necessary, aim for
  one short combined check. Use routine training to observe long-term outcomes.
  See [evidence and open comparisons](scoping.md) for the scope review, sources
  and collection instructions.
