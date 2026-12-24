# Feature Specification: Expand program discovery across the OEIS catalog

**Feature Branch** `008-expand-program-discovery` from `main` at `18b930e4`

**Created** 2026-12-24

**Status** Draft for maintainer review

**Input** Find more distinct, independently verified solutions per hour. Try every
fitted program across the full catalog, follow promising matches further, keep
old discoveries current and use relationships between programs to guide new
discoveries. Start with universal matching. Protect the quality of training
evidence, favor local replay and consult the maintainer before changing defaults.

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

## Requirements *(mandatory)*

### Functional Requirements

#### Universal evaluation

- **FR-001** Every successfully bound program from every proposal source MUST be
  considered against every usable entry of the pinned catalog, including when the
  intended target fails. Account separately for unusable entries. Preserve the
  intended target's complete visible score, including nonconsecutive hits.
- **FR-002** Matching MUST use each entry's fixed visible positions and exact
  signed integers. Missing positions impose no test. An early rejection requires
  conclusive evidence for that entry. A visible match requires every visible pair.
  A filter rejection need not produce a complete near-miss report for other entries.
- **FR-003** The learner MUST reuse identical calculations across recipients in a
  joint evaluation. Reuse across stages, workers or saves requires matching
  executable, binding, input and applicable execution rules. A failed lower-budget
  attempt cannot settle a higher-budget request. Sharing verdicts also requires
  identical source, split, entry and qualification policy.
- **FR-004** Scheduling MUST preserve all unresolved recipients under pressure,
  bound outstanding work, expose backlog and age, and provide fair progress on
  new and deferred work. Exhausting a time slice, queue or examination allowance
  cannot silently discard a recipient. Recover interrupted work and publish each
  distinct earned result once.
- **FR-005** Search, fitting, edit choice, transfer ranking and visible filtering
  MUST use only visible evidence and permitted saved training information.
  Reserve hidden terms for independent qualification and reporting. Do not leak
  other recipients' held-out values, failure locations or evidence lengths through
  caches, candidate order, relatedness features or search priority.
- **FR-006** For each visible survivor, independently establish the selected
  executable's outcome at the original positions. Preserve target, recipient,
  proposal source, ancestry, program and rule identities. Distinguish first
  solutions, repeats, new alternatives and improvements. An unchanged cached
  result cannot multiply credit for the same discovery.

#### Extended qualification and learning

- **FR-007** Under the proposed policy, checking MUST continue beyond 10,001
  terms to the authenticated end, first disagreement or definitive execution
  failure. Record unresolved work separately. Preserve exact consecutive count,
  held-out support, first failure when known, source identity and stop reason.
  Keep historical bands comparable and report longer coverage explicitly.
- **FR-008** Larger-index probes MAY be used for early filtering and
  counterexamples. Favor positions that eliminate many remaining entries for their cost.
  Record sparse observations separately. Only an unbroken run
  of checked published pairs in source order contributes to consecutive evidence.
  A mismatch rules out full agreement immediately. Resolve the earliest failure
  in order without assuming disagreement persists at later indices.
- **FR-009** Give longer verified prefixes access to larger, bounded per-input
  fuel budgets. Retry fuel exhaustion under a documented, reproducible schedule.
  A speculative probe that exhausts its budget must not eliminate a recipient
  that could succeed under its ordered allowance. Do not escalate wrong answers
  or invalid operations. Distinguish resource limits, interrupted work and
  incomplete sources. Save progress, budget history and the applicable limits
  so expensive checks can resume.
- **FR-010** Verified training and donor status MUST require at least 20
  consecutive exact terms, at least one held-out match and agreement throughout
  the qualifying window. Under the proposed extended policy that window ends
  at the authenticated source end. Give continuous, increasing weight to stronger
  eligible evidence. A failed, pending or inconclusive result earns no new verified
  credit. Visible near misses remain available for correction.
- **FR-011** Preserve previous evidence and replay under its original policy.
  Identify pending historical review explicitly. On activation of a new policy,
  distinguish historical eligibility from current verification, withdraw
  disproved bindings from future use and keep independently valid alternatives.
  Report any temporary change in training coverage before switching a saved run.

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
  repeated updates and overlapping literal rules. Keep only justified, measurable
  improvements. Preserve traps, binding restrictions and returned values at
  resource boundaries. Keep the original on rejected or inconclusive comparison.
- **FR-016** New or changed rules MUST undergo review, regression and seeded
  differential tests, including every changed pair over its full comparison
  window on representative and independently reserved programs. Preserve ordinary
  opt-in pair comparison and distinguish unchecked, fresh and reused evidence.
  Always qualify the selected executable. Support disabling suspect rules and
  finding affected records for requalification.

#### Related programs and discovery policy

- **FR-017** Provide a reproducible command-line search from a saved entry or
  program, with a result limit, human-readable explanations and machine-readable
  output. Support structural similarity, learned sequence similarity, model
  likelihood of a proposed structure, and a combined view when available.
  Show related IDs, program forms, shared and differing parts, score components,
  model and archive versions. Explain absent inputs and ties.
- **FR-018** Structural similarity MUST account for reusable computation across
  renaming, constants, initialization and return differences, while distinguishing
  state dependencies and control. Treat similarity as a hypothesis. A retrieval
  representation alone cannot authorize an executable rewrite. Invalidate or
  refresh stale model-dependent results.
- **FR-019** Evaluate related-program transfer, refitting and edits as search
  proposals. Compare against existing donor selection and simpler baselines on
  held-back families and time-separated examples. Exclude target solutions,
  later information and evaluation labels from retrieval and fitting.
- **FR-020** Evaluate reduced mature independent sampling, increased stateful
  edits and occasional coordinated edits separately before combining them.
  Preserve nonzero fresh legal exploration, strong bootstrap coverage, reproducible
  settings, ancestry and recovery. Compare distinct verified gains, diversity and
  cost at comparable discovery time and fitting effort.
- **FR-021** Expose steady-state monitoring and detailed profiling of candidate
  counts, eliminated groups, execution reuse, checks per recipient, outstanding
  work, maintenance costs, evidence changes, proposal sources and resource
  pressure. Keep expensive diagnostics opt-in. Preserve CPU and accelerator
  operation, all three decoding choices, automatic and fixed worker sizing,
  existing trained models, archives and complete checkpoint recovery.
- **FR-022** Reassess fitting, proposal normalization, retained memory,
  checkpointing and caching only against measured costs in the revised workflow.
  Evaluate enabling changes together with their dependents. Document trade-offs,
  remove unsuccessful experiments and avoid permanent competing production paths.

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

- **SC-001** On the agreed exhaustive comparison panel, every visible match and
  each survivor's final qualification, stop reason, first failure and eligibility
  agree with independent checks under the same policy. Zero lost recipients,
  false admissions or duplicate training credits after draining and restarting.
- **SC-002** In an uninterrupted joint check, 100 recipients requesting the same
  100 positions under identical conditions require at most 100 program calls
  at one budget, starting with an empty cache. Report extra probes,
  escalations and interrupted retries separately. No additional recipient
  evaluation follows exhaustion of the group.
- **SC-003** Recover the correct late failure on all five long regressions,
  complete the expensive positive control, and award zero contiguous matches for
  unchecked gaps. Changing only hidden terms cannot change visible decisions in
  a replay with frozen weights, proposals and donor set.
- **SC-004** In a mixed maintenance replay, account for every affected record.
  Uninterrupted and restarted reviews reach the same current eligibility and
  provenance. A second unchanged pass creates zero new verdicts or credits.
  Historical results remain readable. With maintenance disabled, it schedules
  zero checks.
- **SC-005** On the independently reserved simplification panel, accepted changes
  produce zero changed integers, changed invalid operations or lost returned
  values. Demonstrate a net reduction in total encoded program bits or execution
  work for each retained change or dependent group and report both measures.
- **SC-006** Repeated related searches at the same versions return the same
  ordered IDs and explanations. Recover a known relative among the first 20
  results for each of at least two independently confirmed example families.
  Report broader retrieval quality, latency and rediscovery against baselines.
- **SC-007** Compare strategies using distinct newly verified entries per
  active hour and per 1,000 fits on held-back work, with alternative programs,
  first solutions, indirect contributions and diversity separated. Require
  better verified yield at matched effort on independent held-back work before
  changing a proposal default. Report uncertainty and losses in diversity. Bring
  conflicting rates or trade-offs to the maintainer. Preserve the current choice
  for inconclusive comparisons.
- **SC-008** Replay a fixed arrival trace at the measured baseline fitted-program
  rate. Report outstanding counts and oldest age throughout, time to drain and
  the highest rate at which work completes as fast as it arrives. If that rate
  falls below baseline, require explicit review. Compare total time,
  completed programs and recipients per second, worker pressure, save and restore
  costs, and model updates against the current learner and an equal-coverage
  baseline. Disclose any speed cost paid for added coverage. A short throughput
  test cannot establish a long-term discovery gain.
- **SC-009** A save and resume on each supported device and decoding choice
  preserves the frozen program, remaining checks, active policies and model
  identities. The same completed discoveries and eligibility are recoverable
  with ordinary monitoring and detailed profiling. The final review accounts
  for all experiments and removes unselected paths and temporary diagnostics.

## Assumptions

- The [constitution](../../.specify/memory/constitution.md) governs existing
  evidence. Its 10,001-term stop and band definitions require an explicit
  amendment and migration decision before activation. This draft proposes the
  policy, without ratifying it or changing a running learner.
- Universal coverage is the intended discovery behavior. Preserve the meaning of
  existing restricted modes for historical replay. No old sampling or capacity
  restriction can silently narrow a run advertised as universal.
- Review is prospective. Withdrawing a discovery does not undo prior training
  updates. No automatic retraining, catalog downloading, mathematical proof,
  new instruction language, model architecture change or new accelerator
  integration is in scope.
- Keep partially correct programs out of positive training by default. A separate
  offline study may assess visible-only guidance. Any live behavioral change,
  migration trade-off or different evidence standard needs maintainer review.
- Prefer local, reproducible component tests and replay. Aim for one short,
  consolidated workstation check only where concurrent training can change the
  choice. See [evidence and open comparisons](scoping.md) for provisional
  measurements, sources and collection instructions.
