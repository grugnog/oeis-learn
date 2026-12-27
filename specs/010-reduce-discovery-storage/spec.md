# Feature Specification — Reduce discovery storage

**Feature Branch** `010-reduce-discovery-storage`, based on `main` at `14ddde5e`

**Created** 2026-12-25

**Updated** 2026-12-26 · Retention policy agreed. Release acceptance remains open.

**Input** Fit historical discovery and continued training on the workstation.
Can we remember which catalog a program was checked against and retain just
the matches? Preserve the science and restart behavior. Show whether a
smaller save can sustain or improve the rate of useful work, including
when a researcher resumes a mature run.

**Goal** An operator can estimate the space needed before starting a long
import, finish it once and continue training with much slower disk growth.
A researcher can still explain every decision and reproduce a saved run.
The numerical targets below are proposed acceptance criteria. A claim
of equal performance needs a bounded comparison. A claim of improvement
needs a demonstrated gain. Implementation and measurements on the full
workstation save are outstanding.

## What the run retains

| Class | What the operator can rely on | When space can be reclaimed |
| --- | --- | --- |
| Active state | Current support, learner, optimizer, random state, search position, retry identities and unfinished work resume together. | Superseded copies may retire after durable publication and a check of every retained dependency. |
| Scientific history | Every attempt and outcome stays recoverable in order, including failed fits, unsuccessful checks, originals, rewrites, attribution, withdrawals and ordered training inputs. | Keep evidence indefinitely. Share identical content and retire redundant copies only when all readers and recovery points remain protected. |
| Diagnostics and temporary work | Only the count of distinct normalized independent draws may become an estimate. Observed repeats, fitted structure counts and scientific results stay exact. | Bound that estimate and replaceable caches. Retire completed scratch work once its results and obligations are durable. |

An operator can still investigate an unsuccessful attempt or restore an
older save. This change authorizes neither expiry of old saves nor cleanup
of the source archive. Charge the space and time of historical reads,
backups, moves and recovery to the design that needs them.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Know whether the run will fit (Priority P1)

A stopped archive of about 35 GiB holds nearly 30 million events. An operator
wants a useful warning before a preview consumes days of compute and fills the
disk. During training they need to see which costs will keep growing.

**Why this priority** The observed growth could exhaust the device during
the rebuild alone. Optimizing a small component could leave the problem intact.

**Independent Test** Compare the forecast and category totals to a measured
small import with separate temporary and destination volumes. Repeat with a late
cluster of unusually long records and with a nearly full device.

**Acceptance Scenarios**

1. **Given** a stopped save, **when** capacity is assessed, **then** the operator
   sees the input identity, sample coverage, uncertainty, bytes required per
   volume at each peak, reserve and a clear fit, insufficient or unknown result.
2. **Given** falling free space, **when** the next bounded step risks the
   reserve, **then** stop safely and identify the limiting volume and phase.
3. **Given** two complete training intervals, **when** their sizes are compared,
   **then** show growth per attempt, per completed check, per hour and per save
   with transient, reclaimable and retained bytes separated.
4. **Given** enough space for import but too little for the following save,
   **when** assessing readiness, **then** report the limiting phase and
   remaining training time under measured growth. If growth is unknown,
   withhold the duration estimate and explain what observation is missing.
5. **Given** a sample from a single entry, **when** estimating savings,
   **then** distinguish measured totals from projections. Report gaps in
   sampling across generations, repeated and unique data, and any history
   required outside the active save.

### User Story 2 - Bring forward the historical archive once (Priority P1)

The operator needs to carry the original evidence into a new save. Thousands
of events may share the same index sequence, prompt, program or history.
Preserve every occurrence while avoiding unnecessary copies within and
across subsequent conversions.

**Why this priority** 39,618 of the last 40,100 observed events qualified for
reuse. Removing failed comparisons would leave this cost largely intact.

**Independent Test** Import a stopped legacy save and a stopped current save
with shared and unique histories, partial evidence and revoked support.
Compare each reconstructed event to the original and every decision to the
existing import policy. Install, restore and repeat on a changed catalog.

**Acceptance Scenarios**

1. **Given** repeated values and distinct attempts, **when** imported, **then**
   each original remains recoverable in order, with its own source, decision,
   links, selection, restrictions, next action and contribution to totals.
2. **Given** an interrupted new preview, **when** independently verified pieces
   are resumed, **then** results agree with an uninterrupted preview and no
   finished piece needs its discovery decisions run again.
3. **Given** an approved complete preview, **when** installed or retried, **then**
   it reuses the approved work, validates the installed save independently
   and leaves the source unchanged. Any changed input or mismatched approval
   prevents installation.
4. **Given** a stopped current run with pending work and failed attempts,
   **when** only its storage changes, **then** the catalog, rules, generation,
   review positions, pending work and next decisions remain identical.
   Repeating the conversion preserves the same logical event count.
5. **Given** a different catalog, **when** activating its rules, **then**
   reassess each affected claim, distinguish newly required checks from
   completed ones and leave earlier evidence replayable.

### User Story 3 - Keep training growth proportional to new evidence (Priority P1)

One program can miss every entry, or match some visible examples and fail
later on reserved evidence. Many independent attempts may reach the same
program. A scientist needs to distinguish these cases without paying for
another full program and history on each attempt.

**Why this priority** The cost recurs throughout training. Losing even an
unsuccessful origin can change later search, repair or attribution.

**Independent Test** Replay identical offers under repeated, unique, failed
and very broad fits. Compare every visible score, check, outstanding obligation,
reward and subsequent model update to the reference. Change one input at a time.

**Acceptance Scenarios**

1. **Given** a complete visible screen against a fixed catalog and rules,
   **when** a program has zero survivors, **then** a recorded complete empty
   result distinguishes this from an unchecked program without listing misses.
2. **Given** a screen with an unresolved entry, **when** the run restarts or a
   limit changes, **then** the entry remains outstanding or is rechecked. No
   absence or timestamp counts as evidence of failure.
3. **Given** a visible survivor that fails later, **when** reviewed, **then**
   its first failure, checked extent and eligibility are still available.
   Reserved information never reaches the proposal or editing process.
4. **Given** two programs with identical executable bytes and different
   bindings, **when** listing outcomes or loading one for replay, **then**
   the listing reads only the needed metadata and replay uses exactly that
   binding, executable, rules and guest.
5. **Given** repeated attempts and an exact retry, **when** one origin is
   withdrawn, **then** distinct attempts retain their original order, credit
   and support. The retry adds nothing. Independent support still counts.
6. **Given** the same request for one result or a page of donors, **when**
   unrelated history grows, **then** the answer keeps its order and
   multiplicity. Loading details is confined to requested records and
   their dependencies.
7. **Given** a settled failed fit, **when** its temporary work has retired
   and the run restarts, **then** its exact inputs remain retrievable.
   Redelivery has no effect and a changed delivery is rejected.
8. **Given** two draws of the same structure with different fitted constants,
   **when** reporting variety, **then** count the fitted structure once
   and distinguish both attempts, bindings and outcomes.

### User Story 4 - Preserve recovery as history grows (Priority P1)

A run can outlive many checkpoints. A new save should avoid unnecessarily
copying old evidence. Both recent recovery points must be usable independently before damage.
Losing one new storage component must leave a complete recovery point.

**Why this priority** Preserving recovery is mandatory for every change.
Further reductions in backup size are optional and require separate proof.

**Independent Test** Save five generations with mostly unchanged history, inject
failure during save and reclamation, damage a new component, move the complete
save away from its source and resume from each of the two most recent
usable checkpoints independently. Inspect, replay and score every historical
generation exactly. Older checkpoints need no optimizer state for restart.

**Acceptance Scenarios**

1. **Given** a mostly unchanged archive, **when** saving repeatedly, **then**
   the operator can identify new bytes, shared bytes and peak temporary space.
2. **Given** an interrupted save or unreadable newest image, **when** resuming,
   **then** the last intact paired state restores with the correct learner,
   pending work, review position, evidence, random state and next decisions.
3. **Given** a retained historical checkpoint or a reader still using data,
   **when** maintenance runs, **then** everything reachable remains readable.
   Unverifiable state blocks reclamation.
4. **Given** new work against mostly unchanged history, **when** saving
   five times, **then** unchanged evidence can stay outside routine copying.
   A moved recovery point includes all required history. Losing one copy
   cannot break both recent recovery points.
5. **Given** a crash before or after retirement, **when** recovering without
   replaceable caches, **then** pending work, review, repair, training inputs
   and next decisions agree with recovery without cleanup.

### User Story 5 - Decide whether the smaller save keeps pace (Priority P1)

A maintainer needs to know whether the workstation makes as much progress
after the change, including on a large existing run. A fast first minute
could hide a growing queue, slower saves or long waits for the next update.

**Why this priority** The observed import slowed markedly as it grew.
Users pay for the complete run, including waits, storage maintenance and
recovery. A storage gain alone cannot justify a slower training loop.

**Independent Test** Compare the current release to itself and to controlled
changes that delay work, leave checks pending or omit a save. Repeat on a
populated save. Verify that only comparable runs can support a decision.

**Acceptance Scenarios**

1. **Given** identical starting conditions and completed work, **when** the
   comparison finishes, **then** show elapsed time, checks and updates per
   hour, active and waiting time, slow loads, save pauses and recovery
   separately for each workload, including late in the run.
2. **Given** faster submissions but omitted replies, altered results, fewer
   applied updates or outstanding maintenance, **when** comparing runs,
   **then** refuse a performance claim and identify the first discrepancy.
3. **Given** an apparent gain with too few observations, inconsistent
   results by run order or an untested target machine, **when** reporting
   readiness, **then** identify what remains unproven. Distinguish sustained
   performance within the allowed margin from demonstrated improvement.
4. **Given** a fast fresh run and a slower mature one, **when** reviewing
   results, **then** an average across the two cannot conceal the regression.
5. **Given** a missed threshold, **when** a routine fix and a comparable
   retest resolve it, **then** record both results and continue. If the
   miss persists, pause and ask the operator how to proceed before advancing.

### User Story 6 - Understand the cost and accuracy of variety reporting (Priority P1)

An operator wants to see whether independent draws explore new structures
without retaining a growing list of every distinct draw for that statistic.

**Why this priority** Tracking variety adds work to proposal submission,
migration and restore. Changing this measurement must never select
proposals, suppress a retry or alter credit.

**Independent Test** Compare the same recorded draws under exact and
estimated reporting. Interrupt conversion, save, reopen, repeat draws
from before the change and compare all search and training decisions.

**Acceptance Scenarios**

1. **Given** a save with exact counts, **when** previewing a transition,
   **then** show its scope, loss of individual diagnostic membership queries,
   accuracy limits and rollback. Reject changed membership even at equal
   counts. A normal reopen or storage-only repack keeps the existing method.
2. **Given** an approved transition, **when** resuming the same reporting
   period, **then** include the verified earlier draws exactly once, retain
   the exact count at transition and label subsequent estimates. Earlier
   saves still report their original values.
3. **Given** identical, mixed or all-new draws, **when** comparing methods,
   **then** only the designated statistic and its reporting metadata may
   differ. A missing or damaged estimate cannot silently restart at zero.

### Edge Cases

- Negative, gapped, enormous or repeated layouts, truncated legacy checks,
  extended and missing sources, main-only sequences and sparse retries.
- Same catalog label or time with different contents, same visible examples
  with different reserved pairs, different evaluation rules or execution limits.
- One-off records larger than a normal batch, all-unique data, incomplete scans,
  millions of repetitions, duplicate delivery with conflicting payloads.
- Failed fits, zero survivors, many origins and recipients, missing original,
  blocked rewrite, independent witnesses, a withdrawal followed by repair.
- Low space on a separate temporary volume, changed inbox during preview,
  concurrent save or reader, lost shared object and interrupted cleanup.
- No completed checks or updates in a time window, bursts after long idle
  periods, cold restart, delayed feedback, background cleanup after exit,
  or earlier generations that no longer fit in memory.
- Empty and very small reporting periods, repeated draws across a save,
  future or substituted keys, interrupted conversion and a new reporting
  period with the same program. Many readers may share a damaged copy.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001** Account separately for active work, retained evidence and learning
  history, indexes, caches, logs, checkpoints, rollback material, backups and
  temporary space. Report absolute bytes and change at equal completed work.
- **FR-002** Estimate peak additional space per device before the long rebuild,
  disclose uncertainty, monitor phase progress and stop before a known reserve
  violation. Report unavailable estimates explicitly.
- **FR-003** Preserve exact original evidence and logical order for every
  historical occurrence while sharing repeated immutable values. Preserve
  eligibility, bands, review, attribution, counters and repair outcomes.
- **FR-004** Preserve authenticated full-source checks, signed indices, every
  published pair, stops, retries and coverage. A changed, partial or unavailable
  source cannot gain eligibility through storage reuse.
- **FR-005** Support stopped legacy format 6 and current paired saves. A new
  preview must support verified restart, explicit approval, installation without
  rebuilding decisions, independent restore and rollback. Isolate older approvals.
- **FR-006** A visible miss can be inferred only inside a proven completed
  domain with identical immutable inputs and rules. Preserve survivors, gaps,
  exclusion counts by reason and unfinished checks. Outside a completed screen,
  absence never proves a miss.
- **FR-007** Retain exact attempt identity, order, delivery conflicts, original
  and selected programs, lineage, scores, donor and rewrite evidence, independent
  support and settled outcomes, including ineligible ones. Share repeated values.
- **FR-008** Preserve equal-work search, training, pending obligations, review,
  withdrawal and replay. Retain all visible origin feedback after mismatches
  and the boundary shielding reserved evidence.
- **FR-009** Keep checkpoint publication atomic and the latest two complete
  pairs independently recoverable, including their learner bytes when
  unchanged. Preserve exact historical inspection, evidence replay and
  scoring across all generations, portable copies and the existing restart
  action. Reclaim only demonstrably unreachable data.
- **FR-010** Evaluate each storage change against the unchanged baseline at equal
  work including backlog drain, durable saves and maintenance. Keep a safe
  fallback for changes that fail the performance or recovery criteria.
- **FR-011** Keep the exact executable bytes once per distinct shared program.
  Bind each use to its original constants, rules and execution environment.
  A listing or progress report must avoid loading unrelated executables.
- **FR-012** Include the next routine save and a stated period of continued
  training in the capacity assessment. Identify the limiting device, reserve,
  uncertainty and time to the next space constraint.
- **FR-013** Distinguish a storage-only conversion from a change of catalog
  or rules. Preserve every logical record and generation in the first case.
  In the second, authenticate earlier evidence before granting current credit.
- **FR-014** Compare fresh and mature runs, ordinary and burst arrivals,
  cold and warm reads, and earlier and later intervals separately. Measure
  completions, applied learning steps, waiting and pending work. Reject
  comparisons that change the work, release rules or durable outcomes.
- **FR-015** Report whether each workload improved, met the permitted margin,
  regressed or lacks sufficient evidence. Retain the observations, inputs,
  decision rules and reasons needed to reproduce the result. Escalate
  unresolved acceptance thresholds to the operator for a decision.
- **FR-016** Bound storage for distinct normalized independent submissions
  per reporting period. Label estimates with method, scope and accuracy
  information. Keep fitted structure counts exact as programs are added,
  rediscovered or withdrawn. Preserve the existing repeat sample.
- **FR-017** Verify earlier exact membership and carry the same period
  across an explicitly approved reporting change. Preserve the earlier
  count and verification record. An unchanged conversion retains the
  original method. A reporting change grants no new authority over evidence.
- **FR-018** Keep settled evidence separately reusable across saves.
  Retain exact failed deliveries, qualification failures, ordered training
  records and rewrite history. A portable save includes all dependencies.
  Protect two independent recent recovery points and every retained reader.
- **FR-019** Limit automatic pruning to replaceable data, reconciled work
  and surplus copies proven safe to retire. Measure space recovered, work
  repeated, deferred cleanup and impact on training. Uncertainty blocks
  retirement. Never weaken duplicate detection or discard outstanding work.

### Key Entities

- **Screen** records the precise visible domain checked for one program, the
  surviving entries and whether the answer is complete.
- **Attempt** represents one independent proposal with its origin and outcome.
- **Evidence and occurrence** distinguish reusable facts from each event,
  its chronology, recipients and later changes in standing.
- **Recovery point** binds the learner and outstanding work to their complete
  evidence. **Capacity report** describes where and when these bytes are needed.
- **Comparison** relates a reference run to a candidate using the same inputs,
  work, observation boundaries and acceptance criteria.
- **Variety report** distinguishes exact history at transition, the
  ongoing estimate for one period and exact measures of fitted structures.

## Success Criteria *(mandatory)*

### Measurable Outcomes

**For every applicable threshold below**, first investigate the cause,
try reasonable fixes and repeat the affected checks under comparable
conditions. If a threshold is still missed or cannot be verified,
**pause and ask the operator how to proceed**. Show the target, measured
result, impact and fixes tried. Wait for direction before advancing,
changing the target or closing the work.

- **SC-001** Reconcile every measured file without double counting, label any
  unattributed bytes and cover actual peaks on held-out runs with the reported
  upper estimate, including the next save. The training horizon must be
  supported by measured growth or explicitly unknown. Under injected
  pressure, zero partial installations or lost saves.
- **SC-002** On the agreed positive-heavy legacy fixture, reduce retained
  discovery bytes per imported event by at least 75% versus the reference.
  The full 29,970,545-event run must also fit every measured phase with its
  reserve intact before recommending it for the workstation.
- **SC-003** Reduce retained discovery growth per attempt by at least 50% on
  the repeated-fit workload and 25% on the mixed workload, with at most 5%
  growth on the all-unique control. Report whole-run space and growth per hour.
- **SC-004** Across fixed inputs, zero missing or extra events, changed
  decisions, lost obligations, double credits, leaked reserved information or
  changes in the next deterministic training steps. A second storage-only
  conversion adds zero logical occurrences. Every recovery test passes.
- **SC-005** Demonstrate a one-sided 95% upper bound of 1.03 or less on the
  ratio of candidate to reference elapsed time for equal training work through
  drain and save. Limit increases in coordinator CPU per unit of work, 95th
  percentile save pause and restore time to 5% each. Report migration time
  separately and require no slowdown on comparable imports. Apply these
  limits separately to fresh and mature runs on the intended hardware.
- **SC-006** For the optional checkpoint change, reduce peak incremental save
  space by at least 30% on the five-save workload with all recovery guarantees
  intact. Keep the existing backup strategy active pending any operator decision.
- **SC-007** On matched fixed-duration training runs, demonstrate a one-sided
  95% lower bound of at least 0.97 on both completed recipient checks per
  hour and applied learning steps per hour relative to the reference.
  Include final backlog drain in the matching equal-work comparison.
- **SC-008** On a mature save, keep the 95th percentile time to load one
  result or a requested donor page within 5% of the reference for each
  operation. Return exactly the same records in order.
- **SC-009** Every controlled comparison with missing work, an omitted
  save, a changed result or insufficient evidence must withhold approval.
  Claim an improvement only when the confidence bound clears parity and
  both run orders agree. Publish all required comparisons, including losses.
- **SC-010** Proposed diagnostic budget per active period is at most 64 KiB
  of persisted estimator state including metadata, independent of draw
  count. Empty input reports zero. For each tested nonempty size and mix,
  at least 95 of 100 predetermined trials must be within 3% of the exact
  distinct count.
  Repeating identical keys, saving and reopening must reproduce the same
  estimate as uninterrupted processing. Zero differences in exact measures
  and decisions. Report all additional storage under SC-001 and SC-003.
- **SC-011** Across five saves, interruption, relocation and cleanup with
  a pinned reader, retire zero reachable dependencies. Damage each recent
  copy separately. Restore the newest intact pair with zero missing records
  for that generation. Repeating cleanup at the same cut retires nothing
  further. Show retained, reused, reclaimed and peak bytes including
  independent copies. Apply SC-006 to any replacement backup strategy.

## Assumptions

The operator can keep a stopped source and supply its authenticated catalog.
The reported archive size is approximate. Actual per-device space, data mix and
training growth need measurement. Only the distinct independent-template
diagnostic may change precision. Scientific retention, search, eligibility,
model, hardware and checkpoint cadence stay fixed. Individual membership
in the old diagnostic set remains available from the unchanged old save.
Use the existing training schedule. Compare useful rates only on windows
that actually exercise both checks and learning. A zero reference rate
requires a longer or different representative workload. A 24-hour horizon
is proposed for the initial capacity report, with the next save shown
separately. The [plan](plan.md) defines workloads and adoption gates.
