# Feature Specification: Keep discovery and learning moving under heavy verification

**Feature Branch** `009-migrate-coordinator-to-rust`, based on `main` at `8560932b`

**Created** 2026-12-25

**Status** Draft for maintainer review

**Input** Move the discovery coordinator into Rust. Keep the learner supplied
with verified examples while workers handle checks across the full catalog.
Preserve the evidence, search decisions and ability to resume a running study.
See the [scope and measurements](scoping.md) for the proposed division of work.

**Goal** When one proposed formula matches thousands of sequences, the system
should spend less time processing the replies, finish more of the checks it
owes and let useful discoveries reach training sooner. A higher submission rate
alone cannot demonstrate success. A researcher must be able to trace a model
update back to the exact evidence that supported it.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Finish verification across the catalog (Priority: P1)

A researcher proposes a formula for A. It misses A, fits B and C, and has
thousands of other possible matches. B is easy to confirm. C needs a long
check. The researcher wants B to become available promptly and C to remain
accounted for until its answer is known.

**Why this priority** In the last short workstation observation, 24 of 26
newly solved entries came from other targets. Processing replies occupied
most of the interval, and unfinished work grew.

**Independent Test** Replay a fixed set of fitted programs against a pinned
catalog. Compare every recipient to an independent check. Vary the order,
size and grouping of replies and repeat with already verified results.

**Acceptance Scenarios**

1. **Given** B ends after 24 exact pairs and C first fails at pair 11,362,
   **when** C is still being checked, **then** B can be published and C
   receives no verified credit. C eventually reports 11,361 consecutive
   matches and the exact first failure.
2. **Given** two proposals produce the same executable and share recipients,
   **when** their replies overlap or arrive twice, **then** both origins remain
   traceable, shared computations are reused and each earned result counts once.
3. **Given** a worker is replaced or a source changes, **when** its old reply
   arrives, **then** no stale result advances the new work or releases its
   reservation. Unaffected recipients can finish.

### User Story 2 - Learn from the right evidence (Priority: P1)

A researcher wants checking to continue while the model generates programs or
learns. An example may be withdrawn while a batch is being prepared. The
researcher must know exactly which examples influenced each model version.

**Why this priority** Processing work concurrently can otherwise give credit to
an invalid example or silently change which proposals the learner explores.

**Independent Test** Fix the model, catalog, random state and ordered events.
Replay a draw, withdrawal, replacement and update at different points relative
to one another. Compare proposals, credits, actual uses and the next draw.

**Acceptance Scenarios**

1. **Given** an example loses its last valid support before an update takes
   effect, **when** that batch is applied, **then** the invalid batch changes
   neither weights nor successful-use counts. Its earlier draw remains a draw.
2. **Given** a valid update has completed, **when** support is later withdrawn,
   **then** the earlier use remains attributable and future draws exclude that
   support. Independently supported alternatives remain available.
3. **Given** verification finishes during generation, **when** proposals are
   released, **then** each carries its actual model version. For the same
   visible inputs, allowed archive, model and random state, changing only
   hidden terms cannot change the initial fit, edit or proposal order.

### User Story 3 - Resume an interrupted study safely (Priority: P1)

An operator stops training with outstanding fits, partly checked programs,
deferred comparisons, pending training draws and a review in progress. The
next run must resume a coherent study without discarding the hard cases.

**Why this priority** An apparent speedup is unacceptable if a failed worker
or an interrupted save can lose discoveries or repeat training credit.

**Independent Test** Start with a current save. Interrupt work before and after
publication, model update and save. Restart in a fresh process and compare with
an uninterrupted replay of the same ordered events.

**Acceptance Scenarios**

1. **Given** a failure between accepting a result and assigning more work,
   **when** the run reopens, **then** the result and its consequences agree.
   Unfinished work can be issued again without counting a discovery twice.
2. **Given** the model changed in memory but recording its use or saving it
   failed, **when** the run recovers, **then** it resumes a complete matching
   model and work history. It cannot publish a mixture of the two states.
3. **Given** a damaged newest save, **when** status, profiling or training
   opens the run, **then** each identifies the same prior usable generation
   and reports the rejection, or explains why none is usable.

### User Story 4 - Keep control when verification falls behind (Priority: P1)

An operator needs to distinguish a busy run from a stalled one, finish
recoverable work, and explicitly retry checks that need a repaired source or
a larger allowance.

**Why this priority** Moving work faster into an overloaded queue can hide
unfinished checks and delay useful feedback.

**Independent Test** Mix small jobs, a large group, rare index layouts, long
comparisons and suspended checks. Limit capacity, pause a review, interrupt a
repair pass, restore capacity and finish with intake stopped.

**Acceptance Scenarios**

1. **Given** a burst exceeds service capacity, **when** checks fall behind,
   **then** intake slows and the operator can see which work is growing and
   how old it is. Both new and previously deferred runnable work make progress.
2. **Given** suspended checks fill the former active allowance, **when** a
   small runnable check arrives with storage available, **then** it can finish.
   Suspended work stays recoverable without repeated automatic attempts.
3. **Given** a retry pass is interrupted, **when** the operator resumes and
   drains, **then** the pass honors its original scope and allowance, no new
   proposal pages are requested during drain and remaining blockers are named.

### User Story 5 - Decide whether the change helps discovery (Priority: P2)

A maintainer wants to know whether faster result handling improves the work
completed and the feedback used by the model, or moves the delay elsewhere.

**Why this priority** A short profile can locate a delay. It cannot by itself
establish sustainable throughput or improved learning.

**Independent Test** Repeat identical input streams with the current release
and the candidate. Include an overloaded interval, a quiet interval, a save
and a final drain. Reconcile the report against the completed evidence.

**Acceptance Scenarios**

1. **Given** one run accepts more programs but leaves more checks outstanding,
   **when** results are compared, **then** the report shows both the completed
   work and the cost of catching up, including work still unresolved.
2. **Given** worker computation dominates after the change, **when** detailed
   profiling is requested, **then** the maintainer can distinguish busy workers,
   waiting, reply processing, publication, model work and saving.
3. **Given** a run overruns an estimate, records no new discoveries or stops
   early, **when** the report is reopened, **then** valid observations remain
   available with limitations and only missing compatible work needs repeating.

### Edge Cases

- A recipient omits a signed index that fails for another. A correct sparse
  probe occurs beyond a gap or a later mismatch precedes discovery of an earlier one.
- A partial reply is oversized, corrupt or repeated with conflicting contents.
  A worker dies while another holds a reference to the same evidence.
- A rewrite loses a returned value. Its original needs another evaluation
  while the remaining comparison continues in the background.
- Maintenance changes membership during a draw. A clean stop, cancellation
  or publication failure arrives during a model update.
- All remaining checks need operator intervention. Real storage fills during
  publication. After restart a delayed reply belongs to an obsolete attempt.
- An interval begins with prior work already waiting, ends before first use,
  or spans a counter reset. An older profile lacks a newly measured quantity.

## Requirements *(mandatory)*

### Functional Requirements

#### Complete each discovery once

- **FR-001** One discovery coordinator MUST own admission, assignment, acceptance
  of worker results, continuation, publication, training eligibility, delivery
  and recovery of outstanding work. Training, maintenance, repair and drain MUST
  obey the same rules. The coordinator MUST be able to finish a check and
  assign its successor without a model call. The learner receives ordered
  changes and examples without processing each worker reply.
- **FR-002** Accept a reply only for its outstanding assignment, current attempt,
  program, source and policy. Validate completeness and identity before use.
  Ignore an exact duplicate's effects, isolate a conflict or damaged reply,
  explain the rejection and retain a safe position from which to resume.
- **FR-003** Make accepted evidence, remaining obligations, ownership, resource
  charges, withdrawals and counters agree as one change. Dispatch dependent
  work and expose new credit only after acceptance succeeds. Preserve the
  ordering of failures, fits, operator requests and model decisions when
  grouping or preparing replies concurrently.
- **FR-004** Preserve [universal evaluation](../008-expand-program-discovery/contracts/evaluation.md).
  Check every fitted program against all usable entries, including when it
  misses its origin. Within an uninterrupted evaluation, execute each
  combination of frozen program, binding, signed input, execution rules and
  allowance at most once. Share that result with every applicable recipient.
  Verdict reuse also requires the same recipient, authenticated source,
  visible split and policy. Count retries and changed allowances separately.
- **FR-005** Preserve exact integers and source order through every handoff.
  Check all published pairs to the authenticated end or first decisive failure.
  Preserve sparse observations separately from contiguous evidence, and
  distinguish wrong values, invalid operations, resource exhaustion, interrupted
  work and incomplete sources. No queue, time slice or reporting band ends a check.
- **FR-006** Preserve the selected executable, original, fitted constants,
  ancestry, rewrite decisions and independent evidence for every recipient.
  On a decisive veto, hand off the original and the remaining audit together.
  A background audit can record and revoke evidence but cannot issue another
  fallback or new credit. Keep complete rule tests and maintenance checks,
  including the distinction between semantic differences and resource effects.

#### Protect learning while work overlaps

- **FR-007** Keep all search inputs within the fixed visible split and permitted
  learned or donor information. Preserve the origin's full visible match pattern
  including later hits. Hidden values, failures, check order and cache timing
  MUST NOT guide fitting, edits, recipient filtering or proposal ranking.
- **FR-008** Make every independently eligible recipient available with the
  existing weight. Require an authenticated complete b-file with at least 20
  consecutive exact pairs and at least one held-out pair for verified training
  or donor use. Keep alternatives, improvements, repeats, withdrawals and
  reinstatements distinct. Multiple supports cannot multiply credit.
- **FR-009** Deliver each committed change in order. Revalidate sampled support,
  membership and model version before applying a batch. Define one observable
  order between an update and a competing publication or withdrawal. Record
  offers, draws, first successful use and repeat uses separately. A failed
  update earns no use or version advance. If weights and history can no longer
  be reconciled in memory, stop safely and recover a complete pair.
- **FR-010** Each proposal MUST use one consistent encoder and writer version.
  Invalidate model-dependent results when weights change. For identical
  inputs, random state and ordered decisions, preserve proposal identities,
  probabilities, random consumption, batch boundaries, training choices and
  next model version on the same backend. Log enough ordering information
  in controlled replay to identify the first difference.
- **FR-011** Allow independent checks to progress during model work where safe.
  Evaluate limits on time spent per assignment and the cost of preparing
  multiple replies together. Neither overlap nor regrouping may circumvent
  the ordering, evidence or resource guarantees. Demonstrate the overlap on
  independent work or document the limiting dependency. Consult the maintainer
  before adopting any change to observable search or learning policy.

#### Operate and recover the study

- **FR-012** Bound work, memory and time per attempt. Pace new work under
  pressure, serve fresh, continuing, rare and long-running classes fairly,
  and preserve automatic sizing and fixed counts. Recover failed workers
  without reissuing completed siblings. No unbounded waiting on a lost owner
  or silent loss of recipients is allowed.
- **FR-013** Preserve the [operating controls](../008-expand-program-discovery/contracts/operations.md).
  Suspended checks retain evidence and durable storage without occupying
  active capacity. Honor explicit repair cutoffs, additional allowances,
  cancellation, drain and opt-in maintenance. Continue required background
  audits with maintenance off. On true storage exhaustion pause intake,
  protect the last good save and report how to recover.
- **FR-014** Support one-action start and resume, roughly hourly saves and
  clean stop. Save model, optimizer, random streams, catalog order, buffered
  proposals, fits, draws, active evidence, pending deliveries, audits,
  maintenance and repair progress at one consistent point. Retain verified
  prefixes, outstanding recipients, retry history, pinned inputs and policy
  identities. Preserve the previous complete recovery point until the new
  one is durable. Never serve two active writers for the same study.
- **FR-015** Resume current saves and preserve existing model, archive, review,
  listing, related search, scoring, replay and import capabilities. Historical
  evidence remains reproducible under its original policies. If conversion
  proves necessary, obtain review before adoption, preview it on a stopped
  source, verify an independent destination and demonstrate rollback to the
  untouched original. Never merge learning from two branches on rollback.
- **FR-016** Retain CPU and accelerator operation, all three device decoder
  choices and the existing controls, defaults and saved settings. Preserve
  ordinary progress, per-minute monitoring by default, the five inclusive
  qualification bands and detailed opt-in profiling. Keep historical reports readable.
  Separate historical and current evidence, admissions, retirements, pending
  recipients, suspended work, reactivations, oldest age and actual training use.

#### Measure and select the replacement

- **FR-017** Establish a fresh local reference on the merged release before
  changing behavior. Measure time from result completion to accepted evidence
  and from offer to first successful use. Separate worker computation and
  waiting, transfers and decoding, validation, bookkeeping, storage operations,
  commit, assignment, training and saves. Report wall time, processor time and
  overlap with units and denominators. Identify unobserved costs and avoid
  double counting nested work. Keep detailed collection out of normal training.
- **FR-018** Compare the coordinator in isolation with fixed replies, then
  compare equal incoming work with real check workers and the learner. Test
  steady, bursty and overloaded arrivals, short and long checks, repeated
  results and interrupted recovery. Measure completed programs and recipients,
  verified pairs, processor and storage costs, backlog growth, age, drain,
  saves, restore, training use and distinct gains. Include routine pauses in
  steady operation and report startup separately.
- **FR-019** Isolate timed trials from other tests and shared writable state.
  Match starting work, resources, settings and inputs, record host noise,
  alternate execution order and measure repeat variation. Retain raw paired
  observations and explain uncertainty. Compare enabling changes together
  with their dependents and with each removed where safe.
- **FR-020** Use local replay, failure injection and endurance tests first.
  Reuse existing profiling and evidence readers. If a remaining decision
  requires the workstation, combine it into one short, resumable command
  using private copies of the same save and one compact, sanitized report.
  Explain the question and requested time. Obtain agreement before further
  runs. Never expose held-out values in search, monitoring or shared profiles.
- **FR-021** Keep safety and evidence integrity separate from estimates and
  adoption. Report progress, actual resources, outstanding work, stop reason
  and missing measurements. Retain valid partial, slow, zero-yield and negative
  results. Resume only compatible unfinished work. Quarantine corrupt evidence
  and block adoption of affected behavior.
- **FR-022** Document the outcome of each proposed move and its measured cost.
  Keep one production path for each accepted responsibility. Retire replaced
  implementations, trial switches and temporary instrumentation after
  acceptance. Preserve reusable regressions, operator diagnostics, reproducible
  comparison inputs and the reference revision.

### Key Entities

- **Discovery obligation** — A fitted program, its origins and the recipients
  still owed an answer, including verified progress, current attempt, allowance
  and reason for suspension.
- **Worker result** — Evidence for one assigned portion of work. It is tentative
  until accepted under the matching source and policy.
- **Publication** — An ordered change to recipient evidence, remaining work
  and the examples and donors available to learning.
- **Training use** — The support, weight, draw, successful update and model
  version that explain how an example influenced learning.
- **Recovery point** — A verified pairing of learner state and discovery history
  that determines what can safely resume.
- **Comparison interval** — Matched inputs, starting work, resources, elapsed
  time, completed and remaining work and the limits of the observation.
- **Resolved recipient** — One program and entry with a new definitive
  qualification outcome under the pinned policy, including a decisive failure.
  Count it once. Report prior verdict reuse, visible exclusions, unresolved
  checks, retries and background audits separately. Reusing arithmetic can
  still establish a new verdict.

## Success Criteria *(mandatory)*

### Measurable Outcomes

Compare the same work on the merged reference and candidate. Before comparing
candidates, record the primary outcome, workload mix, worker capacity and
repeat variation of the reference against itself. A gain must exceed that
observed variation and survive reversing run order. Report absolute counts,
paired changes and uncertainty. Mixed or insufficient evidence is inconclusive.

- **SC-001** On the complete fixed comparison set, every recipient, original
  index, outcome, earliest known failure, verified length, eligibility, weight
  and provenance agrees with the independent answer. Zero missing recipients,
  false admissions, duplicate credits or repeated identical uninterrupted
  executions. Include a 1,000-recipient group and the late divergence after
  11,361 matching pairs.
- **SC-002** For the same ordered decisions, every draw, proposal, support,
  successful update, model version and next random choice agrees with the
  reference. Hidden-only changes cause zero changes to visible decisions with
  model and permitted membership fixed. Every withdrawal race resolves to a
  valid order, with zero unsupported updates or unexplained uses.
- **SC-003** At every injected interruption, a fresh process either resumes
  a verified pair or identifies the blocker without modifying the source.
  With recoverable inputs restored, the final evidence, learning history and
  outstanding work agree with uninterrupted replay. Demonstrate clean stop,
  recovery from a damaged latest save, historical replay and rollback on a
  current save.
- **SC-004** Across a sustained overload and recovery exercise, every runnable
  work class receives service. After arrivals stop and capacity returns, the
  finite recoverable workload reaches zero. Every blocked item retains a reason
  and next action. For every compatible interval, pending change equals
  admissions less retirements. Suspended change equals new suspensions less
  reactivations and suspended cancellations. Repeat the [8,193-proposal
  endurance case](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279)
  including the restart, explicit repair and release of all reservations.
- **SC-005** For identical completed work, reduce coordinator processor seconds
  per 1,000 resolved recipients, including coordination shifted to helpers.
  Report total processor seconds, work per program, reply volume, bytes moved
  and median and 95th-percentile time to publication. For a zero denominator,
  report counts and elapsed time and leave the rate undefined. This is an
  efficiency target. SC-006 and SC-008 govern the adoption decision.
- **SC-006** At equal coverage and resources, demonstrate an improvement in
  the preselected integrated outcome — more resolved recipients per active
  hour, shorter time to finish the same arrivals including drain, or shorter
  median time from offer to first successful training use with no reduction
  in resolved recipients per hour beyond repeat variation.
  For latency, follow the same eligible offers for the same duration. Report
  the fraction reaching first use and how long the rest waited. A median
  requires at least half the offers to reach first use in both runs. A lower
  fraction served beyond repeat variation rules out a latency win.
  Report outstanding recipients and oldest age, plus distinct newly verified
  entries, offers, first uses and model updates per active hour. Break out
  long checks and audits so a shift toward easier work is visible. A gain
  bought by delaying difficult work, losing evidence or counting repeat use
  as new feedback does not qualify.
- **SC-007** An operator using ordinary reports can distinguish busy, blocked,
  draining and recovered work, select the correct repair action and verify
  the result against the saved history. For identical ordered events, enabling
  detailed profiling changes zero evidence or learning decisions. Demonstrate supported
  operating modes and recover an interrupted comparison without rerunning
  completed compatible cases.
- **SC-008** Record a retain, replace or defer decision for each candidate.
  Recommend adoption only with the correctness and recovery checks satisfied
  and a demonstrated integrated benefit. Present any cost shifted to workers,
  memory bandwidth, storage, saving, restart or learning for maintainer review.
  A slower component can stay if removing it loses a larger measured benefit.
  An inconclusive or negative result is a valid study outcome.

## Assumptions

- [Constitution 4.0.0](../../.specify/memory/constitution.md) and the merged
  [Spec 008 guarantees](../008-expand-program-discovery/spec.md) govern this
  work. No new evidence standard or constitutional amendment is proposed.
- Exact replay means the same ordered external events and fixed inputs on a
  reproducible backend. Independent live runs may finish work in different
  orders. Compare their safety, service and feedback separately. No new
  policy for reordering decisions or tolerating stale training is authorized.
- Keep the present learner, search mix, solver, fuel schedule, simplification
  policy and qualification rules. Moving existing decisions is in scope.
  Changing their meaning, adding a service dependency, replacing the model,
  adding an accelerator platform or automatically retraining are outside it.
- The last short workstation capture predates the final scheduling changes.
  It informs the workload selection. The attainable speedup is unknown. Plan for
  zero dedicated device runs unless a specific question remains. Short
  comparisons cannot establish long-term discovery yield or model quality.
