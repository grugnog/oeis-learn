# Feature Specification: Whole-system profiling for discovery

**Feature Branch** `006-profile-whole-system` (based on `main` at `8f4e1a42`)

**Created** 2026-12-19

**Status** Draft

**Input** Run `profile-hip` once on the Strix Halo workstation and use the
evidence to decide where engineering time would most improve discovery.
Prepare and rehearse on CPU. Investigate the whole learner, from reading the
catalog to fitting, checking, learning and saving. Follow up on the workstation
only when a specific finding, missing measurement or proposed fix warrants it.

In the [previous workstation comparison](../005-device-resident-grammar/decoder-results.md#where-the-time-went),
50 seconds saved in sampling coincided with 34 more seconds in worker
coordination and 18 more in training. The runs did different amounts of work.
A maintainer needs to know **what delayed useful work, how often it happened
and how much faster discovery could plausibly get**. A busy worker, an idle
GPU or a faster individual operation alone cannot answer that question.

A profile combines an ordinary search with shorter diagnostic passes.
The ordinary pass measures how much work the learner gets through. The
diagnostics help explain what sets that pace. The same command starts
them all.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Collect a representative profile in one visit (Priority: P1)

An operator stops training at a complete save and starts one profile. They
can leave it unattended, recover from interruption and return a compact
archive for review without changing the selected installation.

**Why this priority** Recovery takes minutes and routine saves happen roughly
hourly. Separate trips to the workstation make it expensive to discover that
a measurement was missing.

**Independent Test** Rehearse on CPU with a stopped save and short windows.
Interrupt a diagnostic pass, resume, then repeat with an unavailable sensor
and a changed input. Compare the original state and the retained evidence.

**Acceptance Scenarios**

1. **Given** a stopped run, **when** the operator starts the full profile,
   **then** it records ordinary throughput and completes the available
   diagnostics from the same starting point, with progress, elapsed time,
   storage use and a final account of every requested measurement.
2. **Given** a valid ordinary pass and an interrupted trace, **when** the
   operator repeats the same command, **then** the ordinary pass is reused,
   the partial attempt remains visible and only unfinished or invalidated
   work is repeated. A changed starting save prevents reuse.
3. **Given** limited access to CPU or device diagnostics, **when**
   the run finishes, **then** the operator can still share the valid evidence
   and see precisely which conclusions remain open.

---

### User Story 2 - Explain what delayed the next useful result (Priority: P1)

A researcher starts with throughput and follows slow intervals down to
the work, dependencies and resources involved. They can also start with an
expensive function or device operation and trace its contribution back to
a stage of discovery.

**Why this priority** Work overlaps. A long wait can include useful work,
and a full queue can coexist with idle workers between assignments.

**Independent Test** Review recorded or constructed timelines with a slow
solver, a late result collection, overlapping transfers and computation,
a pause to reclaim memory and a save. Check each explanation against the known
event order and elapsed time.

**Acceptance Scenarios**

1. **Given** jobs waiting while workers are available, **when** a researcher
   follows a delayed proposal, **then** they can separate time awaiting
   assignment, transport, execution, collection and the next assignment.
2. **Given** a fixed stream with a retry, a skipped check and a repeated
   discovery, **when** the researcher follows the counts by source, **then**
   the extra work remains visible and the discovery receives credit once.
3. **Given** a long training step with little CPU time on the main thread,
   **when** the researcher inspects the same interval, **then** they can
   see work on other threads and the device, blocked time and any time
   the evidence cannot explain.
4. **Given** a pause during catalog access or an hourly save, **when** the
   researcher checks the timeline, **then** they can distinguish useful
   work, memory reclamation and storage delays where observed, with each
   elapsed interval counted once.

---

### User Story 3 - Decide which improvements merit a trial (Priority: P2)

A maintainer reviews the returned evidence away from the workstation.
They can rank improvements across the whole system, challenge an estimate
and identify the smallest next investigation that could change a decision.

**Why this priority** A large local cost can have little effect on discovery.
A credible decision to leave a component alone is a useful result.

**Independent Test** Give a reviewer a compact archive with a frequent
serial delay, an expensive operation hidden by parallel work and incomplete
memory measurements. Have them reconstruct the opportunity estimates and
identify which conclusions need more evidence.

**Acceptance Scenarios**

1. **Given** a frequent operation far below its measured capacity, **when**
   the reviewer estimates its potential benefit, **then** the report shows
   how often it delayed progress, what work could overlap it and what
   assumptions the estimate depends on.
2. **Given** several plausible causes and conflicting observations, **when**
   the review is complete, **then** it covers every investigated area,
   ranks all supported opportunities and records alternatives, uncertainty
   and the evidence needed to resolve each open question.
3. **Given** a question answerable from saved evidence, **when** the analysis
   changes, **then** the reviewer can revise it offline without another
   workstation run.

### Edge Cases

- A worker exits during a batch, its process identifier is reused or a late
  reply spans a reporting boundary. Preserve completed work and distinguish
  interrupted work, replacement time and outstanding jobs.
- A trace begins or ends while the device is busy, contains no training step
  or loses events. Show the observed coverage and leave gaps in evidence
  unknown. A silent trace alone cannot establish that the device was idle.
- A counter resets, settings change, an interval has no submissions or the
  workload produces no new discoveries. Preserve valid counts, split
  incompatible windows and explain any undefined rates.
- Another workload competes for shared resources, a save outlasts a normal
  progress interval or storage runs low. Flag interference, show the last
  known stage and preserve completed work on a safe stop.

## Requirements *(mandatory)*

### Functional Requirements

#### Collect once and preserve the search

- **FR-001** Extend the [existing profiling workflow](../004-harden-discovery/profiling.md).
  Complete preparation, validation and interruption rehearsals on CPU using
  representative saved or simulated evidence. The **only planned HIP run**
  is the full profile. Include capability checks, all measurement passes
  and calibration in that invocation. Require no separate workstation
  qualification, benchmark, trace or candidate comparison.
- **FR-002** Refuse an active or incomplete source. Use disposable copies
  of the same verified save, history, indexes and caches with the same
  read-only catalog. Leave the original installation unchanged and retain
  the ability to replay historical evidence under its original rules.
  Preserve proposal rules, model versions, random draws, the boundary
  between visible and held-out terms, qualification, comparison coverage,
  resource limits and normal save and recovery behavior.
- **FR-003** Measure ordinary search after training, generation and worker
  allocation have settled. Retain the ordinary worker counts and workload
  settings for separate diagnostic passes. Record actual work, timing and
  differences in workload mix or rates. Keep detailed tracing and calibration
  outside the ordinary throughput window. Preserve a baseline option with
  added instrumentation off.
- **FR-004** Record the starting identities, software and hardware versions,
  settings, schedule, clock references, measurement coverage and end state
  for each pass. Show progress and remaining storage. Verify clean exits and
  new saves for learner passes. Preserve failures and partial results.
  Reuse only verified completed passes with matching inputs and dependencies.
  Restart a partial learner pass from the original save.
  Detect changes to the original evidence before accepting a measurement.

#### Account for elapsed time and useful work

- **FR-005** Report submissions across all sources, generated tokens and
  training updates per active second. Include in-session waits, garbage
  collection and routine saves. Separate copying, recovery, warm-up, final
  drain, shutdown saves and analysis. Show first qualifying sequence IDs
  by band, source and route, per active hour and per million submissions.
- **FR-006** Follow proposals through fitting, visible matching, independent
  checks and acceptance. Account for retries, extra recipients, skipped work,
  cache reuse, failures by cause and jobs crossing window boundaries. Show
  service cost per completed job and work per submission by stage and source
  where attribution is available. Separate inherited totals from new events.
- **FR-007** In the ordinary window, break down the coordinator's elapsed
  and main-thread CPU time by major phase. Charge nested work once. Show
  call counts, durations and the time from each update to the next input.
  Record long pauses and garbage collection by generation, duration and
  thread. Show unaccounted time and state what is known about the effect
  of measurement on the workload.
- **FR-008** Track queue depth and time spent available, assigned and
  actually serving jobs for each worker pool. Separate dispatch eligibility,
  request preparation and transfer, execution, reply transfer, notification,
  collection, result handling and refill. Include message sizes, batch
  sizes, empty polls, contention, wake reasons, timeouts and replacement
  cost. Report CPU and elapsed time by stage. For each delay give the
  sample count, interval, median and 95th and 99th percentiles or their
  observed bounds. Separate warm-up and trailing samples.
- **FR-009** Identify where the coordinator, relay threads and workers spend
  CPU time, including native fitting, solving, execution, simplification,
  qualification, data access and memory management. Distinguish running,
  waiting for a CPU and blocked time. Report sampling coverage and unresolved
  locations when detailed attribution is unavailable.
- **FR-010** Separate page release, feature preparation, input transfers,
  chunk and sequence encoding, generation, training example selection,
  target preparation, prediction, loss, gradient clearing, gradient
  calculation and weight updates.
  Relate work across threads and the device to batches and model versions.
  Show representative sizes, padding, allocation and transfer volumes.
- **FR-011** Relate catalog and index lookups, validation, cache hits,
  invalidations and evictions, read and write delays and time waiting for
  storage locks to the stages involved. Time save selection, verification,
  loading, search restoration and the first training update. Separate
  state capture, packing, writing, durability checks and commit. Report
  bytes, peak memory, space consumed and the interruption to useful work
  for each observed save.

#### Explain limits and rank opportunities

- **FR-012** Provide aligned time-series views within each pass for
  throughput, queues, CPU and device activity, memory, storage and pauses.
  Show scheduling pressure, memory reclamation, page faults, clocks,
  power and thermal limits where observable. Distinguish learner use
  from whole-machine readings. Identify private and shared memory where
  possible and flag totals that may count shared pages more than once.
- **FR-013** Reconstruct each valid device timeline from overlapping
  computation, transfers and host activity. Account for submission delays,
  outstanding work, synchronization, resource overlap and idle intervals.
  Relate significant gaps to concurrent host work and the next dependency.
  Distinguish observed dependencies from coincidence. Never align events
  from independent passes as if they happened together.
- **FR-014** Use **Roofline analysis** to show how much work an operation
  can do per byte moved and which limit is lower at that ratio, arithmetic
  capacity or memory bandwidth. Compare observed rates with both limits.
  Cover forward and backward training, attention, normalization, embeddings
  and weight updates alongside projections. Measure dispatch and transfer
  costs, single-core and multicore bandwidth, and device throughput with
  and without competing CPU memory use. Distinguish measured traffic
  from estimates based on input sizes. Report available counters for
  device activity, memory traffic, cache reuse and stalls, with units
  and gaps in coverage.
- **FR-015** Deliver a compact review archive for offline analysis with
  counts, denominators, distributions, timelines, evidence references,
  limitations and pass outcomes. Keep full raw captures separately on the
  workstation with verifiable identities. Report missing sensors, dropped
  events, timing uncertainty and incomplete measurements explicitly.
  Exclude saved models, catalog records and raw stacks from the compact
  handoff. Identify potentially sensitive content before sharing.
- **FR-016** Produce a written assessment offline. Reconcile the top-down
  breakdown of elapsed time with bottom-up rankings of individual functions,
  worker stages and device operations. Use **pipeline analysis** to trace
  which work delayed progress. Use **speed-of-light (SOL) analysis** to
  estimate how close each resource came to its measured capacity and bound
  the savings once overlap is allowed for. Separate recurring costs from
  one-time costs and isolated pauses.
- **FR-017** Triage every result, including inconclusive and low-value
  findings. Rank opportunities by estimated whole-run impact, implementation
  complexity, correctness or operational risk and uncertainty. Cite evidence,
  alternatives and missing observations. For each follow-up, name the
  question, smallest useful test or logging addition and what would change
  the recommendation.

### Key Entities

- **Profile** — One requested investigation of a known save and workload,
  including its schedule, completed passes and earlier attempts.
- **Measurement window** — A bounded interval within one pass, with its
  clock, workload, counter endpoints and evidence quality.
- **Work item** — A proposal, related worker job, training batch or save
  whose progress and dependencies can be followed across stages.
- **Finding** — An observation linked to evidence, an explanation with
  stated limits and a decision to investigate, defer or leave unchanged.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** A CPU rehearsal demonstrates a complete run, an interruption,
  a failed save, unavailable diagnostics and rejection of changed inputs.
  No original files change, no verified pass runs twice on an unchanged
  resume and no failed pass is reported as successful. With fixed inputs,
  random state and completion order, observed and ordinary runs agree on
  proposals, training updates, qualification outcomes and continuation
  after restart, with zero duplicate discoveries.
- **SC-002** One workstation command produces the profile and identifies
  every requested pass as completed, limited, failed or interrupted.
  The default ordinary measurement covers at least 65 active minutes,
  including a routine save and subsequent training. A shorter window or
  missing save or continuation limits the review to the observed interval.
  Withhold whole-run estimates if the ordinary pass is invalid. Retain
  usable results even when individual diagnostics are unavailable.
- **SC-003** A reviewer can reproduce the headline counts exactly and the
  rates to their displayed precision from the compact archive alone.
  In a check with 1,000 submissions in 100 active seconds including 10
  seconds of saving, throughput is 10 submissions per second. No inherited
  submissions or first qualifications receive credit. For a fixed set of
  proposals, stage totals reproduce the known retries, skipped checks,
  outstanding jobs and first qualifying IDs by source.
- **SC-004** Known-delay examples distinguish a busy worker, an available
  worker awaiting dispatch, a delayed receipt, a training dependency and a
  storage pause. Each example identifies the slow stage and reproduces
  its delay distribution within the stated measurement precision. For each
  ordinary window, exclusive phase times plus explicitly unassigned time
  reconcile to elapsed time within 1%. Count time spent reclaiming memory
  only once even when it overlaps another phase.
- **SC-005** In each valid device window, busy and idle times reconcile to
  the observed duration within clock precision. The review covers every
  idle gap of at least 10 milliseconds, including unexplained gaps, and
  aggregates shorter ones. Two activities spanning 0–40 and 30–60
  milliseconds in a 100-millisecond window yield 60 busy, 10 overlapping
  and 40 idle milliseconds.
- **SC-006** A reviewer can reproduce the compute and bandwidth bounds
  for each supported workload and identify unavailable or estimated
  quantities. With capacity for 1,000 operations per second, bandwidth of
  100 bytes per second and two operations per byte, the lower ceiling is
  200 operations per second. Missing traffic data precludes a claim of
  measured bandwidth saturation.
- **SC-007** Every quantified opportunity shows the effect of reducing
  the relevant cost by 10%, 25% and 50% under stated assumptions. Halving
  a fully serial phase that occupies 20% of elapsed time yields at most
  1.11× throughput to two decimal places. Work fully overlapped by
  another limiting task contributes no direct time saving.
- **SC-008** The default review archive fits within 30 MiB. An independent
  reviewer can use it offline to account for each area in FR-005 through FR-014,
  reproduce the ordering of quantified opportunities and identify the
  evidence behind each decision. Every proposed improvement has an impact
  estimate or an explicit reason it cannot be bounded, plus separate
  assessments of complexity, risk and uncertainty. Each recommendation
  links to its supporting measurements and states what further evidence
  could change it. A review finding no worthwhile change is a valid outcome.

## Assumptions

- The operator has a stopped, complete installation on the AMD Strix Halo
  workstation. The [Spec 004 profiling guide](../004-harden-discovery/profiling.md)
  defines the starting workflow. Retain its worker occupancy and active-time
  accounting and the [Spec 005 review budget](../005-device-resident-grammar/contracts/validation.md#receipts).
- Allow five minutes of warm-up per learner pass after the first live report,
  extending until work and worker counts settle. Within the same invocation
  target two minutes of application sampling, one minute of native sampling,
  two ten-second device windows and a short calibration. Use shorter windows
  for CPU rehearsals. Native sampling identifies work inside compiled
  routines when the workstation exposes it.
- The analysis concerns the current discovery workload, including the
  default writer. Different live passes can follow different search paths.
  Treat first qualifications as descriptive. Claims of better search quality
  or a realized speedup require separate evidence.
- The deliverable includes the profile and a written assessment of its
  results. Tuning the learner, changing the model or search policy, comparing
  writer variants and deploying fixes are outside this first investigation.
  Iterate from the findings as needed. No additional HIP run is a prerequisite
  for completing the assessment.
