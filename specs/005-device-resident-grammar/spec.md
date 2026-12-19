# Feature Specification: Device-resident grammar for program generation

**Feature Branch** `005-device-resident-grammar`

**Created** 2026-12-15

**Status** Draft

**Input** Let the GPU decide which instructions can come next while the model writes a
program. Keep the existing CPU grammar as the reference and fallback. Adopt the change
only if it preserves the search and speeds up discovery work on the HIP workstation.

Today the CPU tells the GPU which tokens (program-writing choices) are legal. The GPU
picks one per unfinished program and sends the choices back before it can continue.
[Spec 002](../002-improve-discovery-yield/program-sampling-experiment.md) observed one
round trip per step. Can the GPU make several choices in succession and still write
exactly the same programs? The reference and candidate below use the same trained
model. They differ in where they track the rules for choosing the next token.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Trust every choice the model can make (Priority: P1)

A researcher can check that the candidate offers the same choices at the same odds.

**Why this priority** One missing choice can silently rule out a whole family of
programs even if every result runs.

**Independent Test** Give both writers the same partial programs, remaining lengths
and model scores. Compare all choices and probabilities before taking the same step.

**Acceptance Scenarios**

1. **Given** an active loop counter, **when** the model chooses a variable, **then** it
   can read that counter but cannot assign to it or reuse it for a nested loop. Those
   restrictions lift when the loop ends.
2. **Given** exactly enough room to finish a program, **when** a new choice would require
   an extra token, **then** both grammars exclude it and retain every legal completion.
3. **Given** a forbidden choice, **when** it is supplied during replay, **then** both
   paths reject it and no program from that invalid sequence enters the search.

---

### User Story 2 - Resume a search without changing its course (Priority: P1)

An operator can try the candidate on a copy of an existing save and return to the
original writer without discarding training or changing which proposals come next.

**Why this priority** A change in the order of random draws can affect later proposals
even when the current batch looks right.

**Independent Test** Compare uninterrupted and restarted runs on the same device. Save
after releasing one page of a batch, switch writers on restart and follow the remaining
pages through the first newly generated batch. Repeat in the opposite direction.

**Acceptance Scenarios**

1. **Given** a batch in which only a middle row finishes late, **when** the writer
   completes it, **then** every program belongs to its original sequence and the next
   random draw matches the reference.
2. **Given** training has advanced since several pages were generated, **when** the run
   resumes, **then** each pending page retains its original programs and model version,
   is released once in order, and fresh work uses the updated model.
3. **Given** a CPU-only run or a request to use the original writer, **when** an existing
   save is opened, **then** the operator can continue without conversion or retraining.

---

### User Story 3 - Decide whether to switch on the workstation (Priority: P2)

An operator can tell whether removing the wait between choices increases the number
of proposals the full discovery run can process in the same time.

**Why this priority** Faster token selection may leave the rest of the run waiting for
fitting or verification. Correctness and recovery must be established first.

**Independent Test** Compare identical batches, then run matched discovery windows on
disposable copies of one save. Recompute the decision from the reported counts and times.

**Acceptance Scenarios**

1. **Given** a batch with several steps, **when** generation is observed, **then** the
   GPU advances multiple steps without waiting for the CPU to decide what comes next.
2. **Given** faster generation but an inconclusive whole-run gain, a replay difference
   or a failed save, **when** the trial is evaluated, **then** the original writer
   remains the default and the report identifies the reason.
3. **Given** all checks pass, **when** the operator reviews the report, **then** it
   recommends the candidate and leaves the live run untouched.

### Edge Cases

- A four-token program has room only for the body, return, a value and termination.
  At the 128-token limit the writer must still reserve room to finish.
- A program refers to the last of several variables of one type or reuses a slot for
  a constant to be fitted later. Advancing past the last available reference is illegal.
- All rows finish together, one finishes much later, or the last batch contains a
  single entry. Finished rows cannot consume further draws or contribute extra tokens.
- A device limit prevents the candidate from handling a batch. The operator needs
  either the original result from the same starting state or a safe, reported stop.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001** For every partial program and remaining budget, allow exactly the choices
  admitted by the reference. Preserve declaration order, variable types and scope,
  nested conditions and loops, constant-slot identity, reference order and termination.
- **FR-002** Preserve the probability of every legal choice for the same model scores.
  Preserve the order and number of random draws, including steps with only one choice.
  Reject illegal transitions. Never shorten a program to clear a batch.
- **FR-003** Keep each unfinished program's grammar state on the GPU across successive
  choices. Count each time the next step depends on the CPU for legality, the selected
  token or which rows finished. Report final result transfers separately.
- **FR-004** Preserve the association between sequence, prompt, budget, token history,
  finished program and originating model version through every change in active rows.
  Preserve page boundaries, release order and the counts of tokens and generation steps.
- **FR-005** Keep existing models and saves usable with either writer on supported
  hardware. Preserve pending work, training state, random streams and historical
  discovery evidence. A weight update affects fresh proposals only.
- **FR-006** Retain the original writer for CPU use, comparison and rollback. On an
  unsupported batch or failure, report the cause. Retry only from the unchanged
  pre-batch state with the reference or stop safely at the last complete save.
  Never publish partial results or count a discovery twice.
- **FR-007** Compare fixed and reproducible random examples. For the first difference,
  record the row, partial program, budget, model identity, random state and expected
  and actual choices so a researcher can repeat the failure.
- **FR-008** Keep validation separate from live training. Rehearse locally, then group
  the required HIP checks in one resumable workstation run. Record the inputs, versions,
  settings, run order, raw counts, times, failures, fallback use and decision in one
  report. Distinguish an incomplete comparison from a measured failure.
- **FR-009** Compare generation time per token and total submitted proposals per active
  second across all sources. Include in-session pauses and saves. Report training
  updates, worker failures, timeouts and newly qualified sequence IDs per hour and per
  million proposals alongside throughput. Keep the reference unless all adoption
  criteria below pass.

### Key Entities

- **Partial program** — The ordered choices for one sequence, its unfinished work and
  the number of tokens left, including termination.
- **Proposal batch** — An ordered group of prompts with individual budgets, written
  under one model version and released in catalog pages.
- **Replay case** — The fixed starting conditions and expected choices, results and
  continuation that allow a researcher to reproduce a comparison.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** For every budget from 4 through 128, compare all 37 choices at each step
  of seeded legal examples. Cover every instruction family and the boundary cases
  above. Require zero differences in legality, probabilities for identical scores,
  rejection of forbidden tokens, termination or completed program text. In a separate
  test, hide one legal option and verify that the report reproduces the first difference.
- **SC-002** On fixed real draws, reference repeats and candidate runs on the same
  device agree exactly on ordered tokens, programs, counts, final random states and
  the next draw. Cover full 64-row, partial, single-row and mixed-length batches.
  Both restart directions in Story 2 reproduce every buffered release and the first
  fresh batch, including sequence IDs and model versions. The original CPU run still
  resumes. No lost work, duplicate credit or changes to prior discovery evidence.
- **SC-003** On a forced failure and an unsupported batch, recover the reference
  continuation or demonstrate a safe stop and successful restart. No partial batch
  reaches verification. Interrupting the validation run and repeating the same command
  reuses completed valid checks and changes no live data.
- **SC-004** For identical ordinary batches, require fewer CPU round trips per step
  (including checks for finished rows) and at least two successive choices without
  a round trip. Across five warmed pairs, the median change in elapsed time per token
  must favor the candidate. Report partial batches and those with a lone survivor
  separately.
- **SC-005** Alternate which writer runs first across at least three matched pairs
  of full discovery windows. For each pair, measure the percentage change in total
  submissions per active second relative to the reference. Require a positive gain
  in every pair and a median gain above both **2%** and the reference's observed
  spread (range divided by median, expressed as a percentage). Report every attempt.
  Keep the reference if measurements are missing, the writer unexpectedly falls back,
  a new failure occurs, a run fails to save and exit cleanly or any check above fails.

## Assumptions

- The baseline is the current writer with its reusable mask. The **2%** margin follows
  [the earlier sampler trial](../002-improve-discovery-yield/program-sampling-experiment.md#when-to-keep-the-change).
  The spread check and active-time accounting follow
  [Spec 004](../004-harden-discovery/contracts/measurements.md#timing-and-acceptance).
  Preselect the save, catalog, settings, worker counts, number of pairs, warm-up and
  measurement duration. Use fresh copies and the same workstation throughout.
- Exact replay holds inputs, training updates and worker completions fixed. Compare
  each device with its own reference. Independent live runs may discover different
  sequences, so short-run discovery counts provide context for the timing result.
- Only model-generated proposals are in scope. Keep independent random programs,
  edits, training, fitting, qualification and simplification unchanged. Exclude TPU
  integration, architecture changes and regrouping unfinished work across pages.
