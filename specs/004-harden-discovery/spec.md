# Feature Specification: Reliable simplification, faster training and better discovery analysis

**Feature Branch** `004-harden-discovery`

**Created** 2026-12-13

**Status** Draft

**Input** Improve the running discovery process while retaining its learned state, original
programs and evidence. Use the G52 review to test changes on copies while training continues.

The first priority is to make every rewrite defensible, repeat qualification affordably and
recover a complete save quickly. Measure useful work from the outset. A faster system can
discover fewer sequences in a harder part of the catalog.

**Decision for this draft.** Keep comparison at **100%**. Improve its performance first.
The [draft constitution](../../.specify/memory/constitution.md#evidence-for-a-simplified-program)
permits a later, explicit exception only if a particular rule set earns trust and the
remaining cost warrants it. Independent catalog qualification always applies. The studies
below are in scope even when their result is to keep the current behavior.

**Operating constraint.** Every HIP command and every upload takes an operator's time.
Use the evidence already available on CPU. Combine the remaining workstation checks
into one resumable command and one compact return file. Keep the decision to switch
the live run separate from validation.

**Post-G84 scope.** The approved follow-up enables all 27 registered rules at full
coverage and gives newly lowered programs 16,000,000 fuel per input. Keep the
64 MiB limit and recorded limits on queued and archived executables. Preserve a
validated training view in routine saves. Test one private continuation and restart
on HIP, using standalone work rates and time to a completed optimizer update.
Preserve the current encoder and storage engine. Keep live
deployment, deletion of old caches and hyperparameter tuning separate.
After T213 the operator chose automatic startup sizing by default with a
fixed override. SC-009 still governs claims of measured parity.

**Maintenance follow-up.** After that rehearsal, rebuild the current training set
and retrain before resuming discovery. [FR-031–036](#maintenance-after-the-rehearsal)
define the final supported scope in this feature. Earlier study procedures and
compatibility requirements describe their respective releases. The running
rehearsal and its review remain unchanged.

**Reading guide** [Stories](#user-scenarios--testing-mandatory) ·
[Requirements](#functional-requirements) ·
[Twelve studies](#required-studies-and-decision-criteria) ·
[Success criteria](#measurable-outcomes) · [Independent releases](#independent-releases) ·
[Evidence and limits](#assumptions) · [Results by study](results.md#current-coverage)

## Research coverage

The [coverage review](results.md#current-coverage) records the evidence and
remaining limits for each of the twelve questions. Earlier decisions in the
experiment log apply to the revisions tested at the time.

- [Program review](program-review.md) separates rewrite safety, simpler
  targets and qualification against OEIS. More fuel helped some programs
  and shifted the failure point for others.
- [Workstation results](workstation-results.md) cover both HIP returns. One
  verified restart took 574 s. The [combined HIP return](results.md#t213--combined-hip-return)
  reduced this to 415 s. Automatic sizing missed the training thresholds.
- [Input sensitivity](encoder-sensitivity.md) measures what the frozen models
  use. Keep the encoder and ordinary generation policy unchanged. The
  [solver budget comparisons](local-research.md#how-does-the-budget-change-the-result)
  explain how diagnostic masking changed the measured coverage.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Trust a shorter program (Priority: P1)

A researcher can explain why a program changed, reproduce a failure at the original index
and decide whether another simplification round is worthwhile.

**Why this priority** A shorter program can run out of work before returning a previously
correct answer. The G52 review found this even when removing unused locals.

**Independent Test** Replay the saved failure cases on CPU, isolate each rule and compare
the combined result with the original. Repeat on legal generated programs with new bindings.

**Acceptance Scenarios**

1. **Given** the two converted A000004 cases, **when** the replacements lose values at
   indices 982 and 976, **then** reject both and independently verify the original programs
   over all 1,001 published terms. Preserve both original bindings.
2. **Given** a program pair that first misses the catalog at 123 and differs at 500,
   **when** both checks run, **then** qualification stops at 123 and comparison finds 500.
   A cheaper replacement that recovers a value can still fail qualification.
3. **Given** a slot fitted to zero, **when** the template is fitted again with a nonzero
   value, **then** the old simplification cannot justify removal of that slot. The new fit
   must satisfy its own conditions.
4. **Given** faster full comparisons and no measurable benefit from checking fewer pairs,
   **when** the rule set passes every trust test, **then** coverage stays at 100%.
5. **Given** a known failure with a plausible explanation, **when** a different binding
   can still trigger it, **then** prevent the failure, disable the rule or require full
   comparison for the entire exposed class.

### User Story 2 - Recheck past discoveries without rebuilding for every idea (Priority: P1)

A researcher tries one rule on a small selection, sees time and extra disk use, then can
apply a chosen rule set to all originals in a completed save.

**Why this priority** Several generations can share a program while retaining different
origins. A missing original or an incorrect shortcut can change what the learner sees.

**Independent Test** Advance a small clean archive during a selective rebuild. Interrupt
and resume it, reconcile the intervening work and compare with an exhaustive recheck of
the final save. Include a second conversion of the first output.

**Acceptance Scenarios**

1. **Given** a rule absent from older traces, **when** it first applies to an earlier
   original, **then** selective review reaches the same result as checking every original.
2. **Given** A000982 from generation 3 and the same selected program admitted later,
   **when** its earlier history is moved, **then** the operator can locate the original
   through the remounted history and verify all 3,001 comparisons. Without it, report the
   missing reference. Later visits cannot stand in for it.
3. **Given** two originals with the same proposed replacement, **when** only one passes
   comparison, **then** each keeps its own verdict and link to the selected executable.
   Resuming after interruption selects the same training examples.
4. **Given** a completed catalog check of the original, **when** comparison was interrupted,
   **then** its fallback can be published with a pending retry. An interrupted catalog
   check instead leaves that original unresolved and blocks a complete replacement.
5. **Given** a rebuild pinned to G1, **when** training reaches G3 and adds a stronger
   binding for an existing template, **then** ordinary resume stays on G1. Before switching,
   reconcile G2 and G3, choose the new winner and carry forward the G3 learner and search.
6. **Given** two winning templates for an entry and an older superseded binding,
   **when** the stopped conversion merges both templates, **then** recheck both
   winners, keep both origins and retrain on one eligible result. The superseded
   binding remains replayable.

### User Story 3 - Validate, save and resume safely (Priority: P1)

An operator can start workstation validation once, see how long saving interrupts
training, resume the latest complete generation in one action and tell why a save failed.

**Why this priority** The observed recovery took 27 minutes. The history includes both
replaceable test results and the only surviving evidence for some discoveries.

**Independent Test** Restore intact copies with cold and warm caches. Interrupt publication,
damage one component at a time and exercise recovery with the previous save present.

**Acceptance Scenarios**

1. **Given** a partial publication or a learner and archive from different generations,
   **when** recovery starts, **then** identify the failed check and use the last complete,
   verified generation. If none exists, stop before learning.
2. **Given** altered data with unchanged dates or a stale saved verification result,
   **when** recovery reads it, **then** independently validate the affected evidence or
   reject it before use. Repeated work adds no duplicate credit.
3. **Given** an evicted test result, **when** the operator replays an original,
   **then** the historical binding, rule sequence and evidence remain available.
4. **Given** a CPU-tested candidate, **when** the operator starts the combined workstation
   checks, **then** repeats and evidence collection finish unattended. After an interruption,
   the same invocation resumes valid work without an intermediate upload or a live switch.
5. **Given** an old database holding the only full copy of a model, **when**
   assessing retirement, **then** preserve and test the model independently
   before marking that database disposable.

### User Story 4 - Find what limits discovery (Priority: P1)

An operator can distinguish faster proposals and checking from a change in how often
proposals solve new entries. A maintainer can compare worker settings on the same jobs.

**Why this priority** Saved intervals after G34 gained between 27 and 58 IDs apiece.
Queue depth includes running jobs and cannot establish whether workers are busy.

**Independent Test** Reconcile two saved generations and replay a fixed mix of direct
admissions and checks of the same program against other entries (cross-admissions).

**Acceptance Scenarios**

1. **Given** a first short qualification, a promotion, a retry and a repeated admission
   for one ID, **when** a window closes, **then** count one first solve and report the
   other events separately. A restart preserves that count.
2. **Given** two recipients sharing indices, **when** one fails early, **then** the
   other continues through its own window. Direct work continues to make progress.
3. **Given** equivalent work under two worker allocations, **when** discovery counts
   fluctuate, **then** the operator can decide using completed work, delays, resource
   use and failures, with the discovery counts visible alongside them.
4. **Given** an edit adding zero and another adding one to the index, **when**
   comparing normalized children with their parent, **then** only the first
   edit disappears. Count a child already identical at generation separately.

### User Story 5 - Find interesting matches (Priority: P2)

A researcher can list programs or sequences matching 1,000–10,001 terms, exclude
`easy` and rank the remaining results by how concisely a program describes the terms.

**Why this priority** A short description can highlight a useful recurrence. Growth,
repetition and the length of the listing can also dominate a ranking.

**Independent Test** Compare both listings with a hand-checked selection containing
multiple audits per entry, missing metadata, ties, short listings and a saved prediction.

**Acceptance Scenarios**

1. **Given** a long qualification on one audit and a possible extension only on another,
   **when** both are requested, **then** neither satisfies the combined selection.
2. **Given** A275611 and an entry with unknown keywords, **when** excluding `easy`,
   **then** omit both and count the unknown separately. With no keyword filter the label
   does not disqualify A275611.
3. **Given** an incomplete set of scored entries, **when** requesting the top ten,
   **then** show at most ten qualifying rows, their supporting audits and score coverage.
   A user with only saved state can still make the existing unenriched queries.
4. **Given** programs exported because they matched all published terms, **when** a
   researcher hides the last 100 of those terms, **then** the matches can illustrate
   compression but cannot establish predictive accuracy on those terms.

### User Story 6 - Understand what the model uses (Priority: P3)

A researcher can measure which numerical inputs a frozen model relies on and whether a
later checkpoint generates better solutions after learning from simplified programs.

**Why this priority** A change in the unsolved population can hide or imitate learning.

**Independent Test** Repeat one fixed panel with an intact model and a single group of
encoder inputs masked. Repeat the intact evaluation with a second checkpoint.

**Acceptance Scenarios**

1. **Given** identical prompts, seeds and proposal budgets, **when** one input group is
   masked, **then** fitting still sees the original visible terms and the independent
   checker still sees the same catalog. Only model proposals earn credit in this study.
2. **Given** only a single verified checkpoint, **when** reporting results, **then**
   report current reliance and leave adaptation over time unmeasured.
3. **Given** an initially unsolved ID that becomes a training example between checkpoints,
   **when** the later model solves it, **then** report the result under acquisition.
   Exclude that family from the unseen-family result.

### Edge Cases

- Preserve signed indices and gaps. A failure on the 100th pair leaves 99 matches. A
  projection ending at 120 pairs can still refer to a longer source.
- Removing an unused assignment can hide an invalid conversion. A zero-trip loop can
  still evaluate a failing bound or change a counter read on exit.
- Repeating an unchecked pair gives no new chance of detecting a defect under the same
  deterministic selection. At 0% the mandatory checks still run.
- A locked history, an absent key, a corrupt record and a worker interruption require
  different diagnostics. Only a completed result can be reused.
- Zero proposals, steps or active time give an undefined rate. An empty selection
  returns no rows. Missing terms or keywords never become a zero score or an empty tag set.

## Requirements *(mandatory)*

### Functional Requirements

#### Preserve the running experiment and measure it first

- **FR-001** Continue from a completed clean format-6 checkpoint, including a run already
  converted from G105 to G1. Preserve learner and optimizer state, random streams, data
  order, search progress, pending work, visible parents, training provenance, catalog
  identity, original bindings and replay. Keep one independent raw draw per usable visit,
  the current edit mix and training weights. Retain CPU operation, HIP launch and monitoring,
  listings, profiling, tracing, benchmarks and reusable conversion. Keep hardware,
  operating system and thread captures so a pause can be distinguished from a slow
  learner update. Leave the cause unknown when the capture cannot establish it.
- **FR-002** Freeze the current split before search. Show at most the first 20 terms
  and reserve a later portion in shorter entries. Keep the held-out terms for independent
  qualification. Use only visible evidence for generation, fitting, scoring near misses,
  selecting corrections and editing. Never feed held-out results, supplemental probes,
  reporting scores or keywords into these decisions.
- **FR-003** Independently check the selected frozen executable on the pinned catalog's
  published pairs in order. Stop at the first wrong value, execution failure, verified
  source end or 10,001 pairs. Preserve exact values, checked positions, held-out counts,
  coverage, first failure, source and policy. Distinguish missing, conflicting or truncated
  sources from a genuine end and a cap. Replay historical results under their own contract.
- **FR-004** Apply the following definitions to one audit at a time. Count distinct IDs
  once per applicable category. The categories overlap.

  | Result | Evidence required |
  | --- | --- |
  | Qualified | Authenticated, complete qualifying window through verified end or cap, at least one held-out match and at least 20 consecutive published matches including visible terms. Tiers are 20–99, 100–999 and 1,000–10,001. Only eligible results can train or act as verified donors. |
  | Full match | All available published pairs up to 10,001 match, including short and main-listing-only entries. A partial prefix can have a match band without qualifying. |
  | Possible extension | A full match below 10,001 with a saved integer prediction at the next valid unpublished index. The prediction adds no catalog credit. |

- **FR-005** Before comparing changes, report rolling intervals and selected generation
  windows within one run and settings period. Show distinct first qualifications, proposals,
  optimizer steps, active seconds, elapsed time, save stalls, proposals and steps per active
  second, and new IDs per million proposals, per step and per active hour. Label what the
  active clock includes. Exclude inherited totals and separate live observations from saves.
- **FR-006** Count the first qualifying event for each ID once across restarts, including
  20–99 solves. Separate conversions, requalifications, promotions and repeated solutions.
  Break down first solves by tier, direct or cross-target route and proposal source where
  known. Show missing attribution explicitly. Keep historical 100-match counters separate.

#### Make each simplification defensible

- **FR-007** Review every existing and proposed rule for all permitted types, inputs and
  bindings. State its preconditions, what evaluation it removes or moves and why that is
  safe. Allow individual and combined tests with stable rule order and versions. Preserve
  legal writer targets, shared fitted slots and the mapping to original bindings.
  Simplifying twice must produce the same result. Apply identical rules live and offline.
- **FR-008** Exercise each family alone and in combinations with seeded, randomized legal
  programs and boundary cases. Minimize every reproducible defect into a permanent test.
  Keep a link to the full original case, seed where applicable, rule sequence, assignments,
  execution environment, index, limits, outcomes and affected saved discoveries.

  | Rule families in the current review | Required challenges |
  | --- | --- |
  | `compare`, `branch`, `select` | Equal arms, failing conditions, statement branches that execute only the chosen arm and expression selection that evaluates both arms |
  | `add-zero`, `multiply`, `cancel`, `commute` | Zero factors, failing operands, evaluation order, asymmetric costs and shared slots with different fits |
  | `cast-round-trip` and literal folding | Negative and very large integers, signs, control bounds, increment overflow and literal loading costs |
  | `dead-store`, `identity-store`, `dead-loop` and liveness changes | Incoming paths, failing bounds, zero iterations, values carried between iterations and counters read after exit |
  | `compact` and combinations | Local initialization, slot deletion, renumbering, repeated references and exact reconstruction of the bound target |

- **FR-009** Report converted and live events, distinct bound pairs and affected IDs
  separately. Replay first differences under the recorded guest and limits. Distinguish
  behavior changes from catalog mismatches and from worker or source failures. Increased
  limits may diagnose a failure but cannot reverse its original verdict.
- **FR-010** Compare every changed pair by default. Use up to 10,001 ordered published
  indices first, supplementing deterministically to 10,001 distinct inputs only for a documented
  infinite domain. Record actual coverage and domain limits. Continue past shared catalog
  errors. A comparison can end early on a decisive rejection or inconclusive failure.
  Supplemental probes earn no credit.

  | Observed behavior at an index under equal limits | Required handling |
  | --- | --- |
  | Equal integers or the same invalid operation | Continue. Count equal errors separately from integer matches. |
  | Different integers, changed invalid-operation behavior or loss of a returned value | Reject the rewrite. Retain and independently qualify the original. |
  | Fuel or memory exhaustion becomes an integer | Record the recovered value and continue. The replacement must still pass the rest of comparison and earn its own catalog result. |
  | Both deterministically exhaust fuel or memory at the same input | Inconclusive. Independently qualify the original. The recorded exhaustion settles fallback for this exact context without another attempt. |
  | Comparison interrupted or required comparison inputs unavailable | Inconclusive. Independently qualify the original and retain a pending comparison retry. |

- **FR-011** For each round, rank surviving patterns by frequency, removable writer tokens
  and execution cost. Distinguish guards, rule age, fallbacks and missing transformations.
  Change one switchable family against the preceding accepted baseline. Count actual
  training tokens including termination, weighted by observed draw frequencies after
  resolving merged representatives and eligibility changes. Label estimates when only
  proxy weights exist. Keep identical structures together and reserve a separate set
  of structures that plays no part in choosing or tuning the rule.
  For Phase 12, prefer the shortest legal target preserving the generating rule.
  Preserve useful recurrence state and shared fitted slots. Forbid loop unrolling,
  branch duplication, sampled special cases and materializing a fit as a literal.
  Require a strict reduction in weighted writer tokens including EOS on **both**
  exploration and untouched confirmation against the last accepted rule set.
  Measure after full comparison, fallback, independent qualification and regrouping,
  at matched draw budgets. Account separately for any lost eligibility or draws.
  Speed, WASM size and instruction count confer no structural credit. Token savings
  are a proxy for learnability. A learning claim requires a separate model study.
- **FR-012** Measure the residual cost of full comparison after improving execution and
  reuse. On copies, evaluate deterministic rates from 0% through 100% against a fully
  checked reference. Honor exact prior verdicts first, including rejections. Apply the
  rate only to new comparisons. Select whole pairs by both programs and assignments, ordered
  input context, execution conditions, rule set, version and comparison policy. Preserve
  decisions across retries, worker schedules and restarts without consuming search randomness.
  Record the policy, selection reason and whether the result is fresh, reused or unchecked.
- **FR-013** No rule set starts trusted. A lower production rate requires the maintainer's
  recorded authorization under the amended constitution for that exact rule set and
  version. Record the rate, evidence, costs and accepted detection risk. Otherwise use 100%.
  Always check known regressions, any combination containing new, changed or untrusted
  rules, and cases relying on comparison for binding safety. For every known failure
  class, demonstrate a guard that prevents it, disable the rule or require full comparison
  wherever the failure remains possible. If the scope is uncertain, cover the entire rule.
  Revalidate guards after each fit. An authorized skip may select the guarded replacement,
  but supplies no evidence of agreement or improvement and cannot satisfy a later
  comparison request. Always apply FR-003, including on fallbacks.
- **FR-014** Invalidate trust on behavior changes. On contrary evidence, restore 100%,
  disable implicated rules and identify all exposed audits, representatives and donors by
  version and rule history, including unchecked cases. Withdraw suspect examples from
  future use, fall back to originals, requalify and reconcile membership. Preserve prior
  learning history. Only an authorized exception changes the universal comparison coverage
  in [003 FR-008–009](../003-requalify-discoveries/spec.md#functional-requirements) for
  future work. The verdicts for compared pairs remain unchanged.

#### Requalify, save and recover

- **FR-015** Support read-only inventory, bounded exploration and bulk requalification
  from an immutable snapshot of a clean generation and its predecessors while training
  continues. Find originals across current, converted and earlier histories after
  relocation or a container remount.
  Check references and content, distinguish missing from temporarily inaccessible records
  and report affected keys. Check access during preflight or as needed without adding a
  full history scan to routine startup.
- **FR-016** Confirm exact identity at each stage, even on a fingerprint collision.
  Reuse verified deterministic outcomes only. Evidence of dual exhaustion can justify
  only the original fallback. A generic inconclusive label is insufficient. Retry
  interrupted work when possible and resolve conflicts before reuse. Preserve provenance
  and credit on hits.

  | Reused result | Identity required |
  | --- | --- |
  | Fit | Legal structure, visible request, chosen fitting positions, solver settings, rules and limits |
  | Frozen execution | Program, ordered binding and literals, guest, execution rules, limits and exact index |
  | Rewrite comparison | Both frozen sides, ordered indices, published and supplemental coverage, domain, source context, rule set, version and comparison policy |
  | Qualification | Frozen execution, entry, visible split, pinned revision, authenticated source, ordered checked window and qualification policy |

- **FR-017** Consider newly applicable rules even if earlier traces omit them. If a
  selective pass cannot establish that an input is unaffected, re-evaluate it. Give every
  original one disposition, accounting for representatives, aliases, partials, fallbacks
  and unresolved inputs. Preserve distinct bindings through qualification. Select one
  eligible representative per entry and canonical template by strongest coverage, shortest
  legal target and stable binding order. Keep first provenance for an identical binding.
- **FR-018** Preflight available space and report progress, remaining work, throughput,
  elapsed time and peak **additional** allocated bytes above the intact installation.
  Include journals, write-ahead logs, temporary sorts, snapshots, caches, publication and
  rollback. Separate experimental copies from recurring costs. Leave interrupted builds
  and out-of-space destinations visibly incomplete. Resume against the original pin,
  reject incompatible changes and allow rollback.

  A completed qualification of the selected program settles the original's disposition,
  including a definite mismatch. A pending comparison retry can coexist with a published
  fallback. A retry that changes selection requires fresh or exactly reusable qualification
  and a new membership decision, preserving the prior audit. A missing required original,
  interrupted qualification or unresolved source conflict leaves the input ineligible.
  A complete replacement requires zero unresolved inputs.
- **FR-019** Time capture, serialization, hashing, durable writes, commit, publication and
  model export separately. Measure the pause in useful training directly. For cold and
  warm recovery, measure selection, search restoration, archive activation, integrity
  checks, reads, decoding and time from launch to the first useful training step.
  Report overlapping timings without double counting.
- **FR-020** Keep the last verified save until its replacement is durable. Bind reusable
  validation to a trusted complete generation, its component identities, content and
  policies. Verify the bytes consumed. On changed content or rules, migration, missing
  evidence, stale validation or integrity failure, fully verify affected data from
  authoritative sources or reject the generation with an actionable reason. Recheck the
  whole generation when the affected scope is unknown. Never mix components across saves.
- **FR-021** Report active state, recomputable tests and irreplaceable history separately.
  Measure growth per million proposals and per retained audit over matched intervals.
  Recomputable results may be evicted if a miss safely repeats the test. Retain originals,
  bindings, source and guest identities, replay assets, decisions, comparison evidence,
  provenance and membership history across migration, eviction and rollback.

#### Sustain throughput

- **FR-022** For direct and cross-target checks, report duplicate executions, cache hits,
  fan-out, recipients attempted and skipped by reason, coverage, checking time and new
  qualified IDs per unit of checking work. Share only identical frozen executions at
  identical indices. Keep each recipient's own qualification, stopping point and credit.
  Keep independent comparisons running when still required. Preserve direct admission
  priority and opportunities for other recipients.
- **FR-023** Measure waiting and active work separately by worker pool. Report queue age,
  service time, busy worker-seconds, proposal deferrals, throughput, CPU and memory
  headroom. Separate solver timeouts, worker losses and handler errors. Record the pool
  sizes and cross-admission cap with each window. A delayed job must remain recoverable.

#### Explore discoveries and learning

- **FR-024** For sequence and program listings, combine ID, tier, category, keyword
  inclusion and exclusion, and score thresholds on the same audit of one completed
  generation. Match any requested ID and any requested tier within their respective
  filters. Require all included keywords and none of the excluded ones. Reject conflicting
  include and exclude requests. Unknown metadata fails either keyword test and is counted
  separately. Reject an enrichment source from another revision. Preserve saved-state-only
  queries, default order and output when no enrichment is requested.
- **FR-025** Offer ranking and inclusive minimum thresholds for savings and ratio.
  Require the same matched count and ordered index identity as the audit. Let **M** be
  Σ log₂(|aᵢ| + 2) over matched published terms and **B** the versioned bit cost of the
  bound program. Show M, B, M − B and M / B. Label M as a magnitude proxy.
  Require a decodable program cost accounting for operators, control flow, references,
  literal sizes, signs, fitted values and reuse. State shared assumptions needed to
  decode. Count missing or misaligned data as unscored and omit it from score filters
  and rankings.
- **FR-026** After filtering, group by ID for sequences and by ID and bound program for
  programs. For a ranked query use the best surviving score per group, highest first,
  breaking ties by ID, program identity and audit identity in ascending order. Show the
  supporting program, audit, coverage and saved prediction for the ranked result. Limit
  the ordered groups last. Enrichment is read-only and confers no training or catalog credit.
- **FR-027** Compare verified, frozen models on identical visible prompts. Separate
  fixed-model masking from comparisons across generations. Preserve fitter inputs,
  proposal budgets, paired seeds and independent qualification. Report attempted and
  completed cases, distinct correct model-generated solutions, effects by family, cost,
  uncertainty and limits of the cohort. Report next-token accuracy separately from
  independently qualified solutions. Keep research outputs outside the live archive.

#### Minimize workstation interventions and protect the live run

- **FR-028** Start with a short inventory of required evidence, its availability,
  publication identities, checksums and commands to reproduce the checks. Reuse existing
  receipts. Distinguish a compact model for scoring from a full checkpoint for continuation.
  Request only gaps that affect a decision, combining compatible requests.
- **FR-029** Rehearse the handoff on CPU. Group the candidate's HIP integration, timing
  repeats, storage, recovery and worker checks in one bounded unattended run on copies.
  Include preflight, progress, failure diagnostics and a single small result archive.
  Keep bulky traces on the workstation. Reuse validated stages on resume and repeat
  affected stages when inputs change. Count manual commands and uploads separately,
  including setup, retries and any follow-up. Explain each extra intervention.
- **FR-030** A completed snapshot alone cannot replace an advancing run. Catch up while
  training continues. At an authorized clean stop, pin the latest complete save, verify
  it is the starting snapshot or a descendant and reconcile all intervening discoveries,
  retries and changed evidence. Recompute affected representatives, donors and counts
  across old and new inputs. Require the same result as exhaustive requalification
  of the final save under SC-004. Carry forward that save's learner, optimizer, random
  streams, cursor, pending work and visible parents. Preserve historical credit.

  Before switching, verify the candidate and run a bounded training step, save and
  reopen on a disposable copy. Never promote that copy. If the source advances again,
  ancestry is uncertain, validation fails or the agreed pause budget expires, leave
  the final source usable and withhold the switch. Reconcile against a fresh clean stop
  before trying again. Keep the previous complete state available for rollback.

#### Maintenance after the rehearsal

- **FR-031** For this one-time conversion, pin the cleanly stopped source read-only
  and build in a separate directory. Evaluate exactly one current eligible winner
  per entry and canonical template, including winning fallbacks. The current fitted
  program is the original for this operation. Preserve its earlier lineage under
  FR-021. This narrows FR-015–017 to the selected inputs. An advancing source
  invalidates the candidate for selection. Re-pin and rebuild affected work before
  proceeding. Keep the final identity and rollback checks of FR-030.
- **FR-032** Re-lower the original and proposed replacement at 16,000,000 fuel
  per input and 64 MiB with the same guest. Enable all 27 rules, compare 100%
  of changed pairs under FR-008–014 and qualify the selection independently.
  Reconcile every input, merge eligible winners deterministically, preserve
  distinct provenance and explain eligibility losses. Apply FR-018 throughout.
- **FR-033** Before new discovery, run a bounded training-only period on the
  rebuilt eligible examples with the existing model, optimizer, weighting and
  sampling policy. Save progress and resume after interruption. Protect pending
  search work and refresh version-dependent state. Keep discovery counters and
  credit unchanged by retraining.
- **FR-034** Measure simplification-induced loss of variation by proposal source
  on CPU. Distinguish edits undone, draws reduced to a trivial return, concentration
  on the same result, prior duplicates, partial shortening and uncertain cases.
  Check whether repeated forms still yield useful different fits. Keep live search
  unchanged. [Pilot evidence](research.md#does-simplification-erase-random-work)
  motivates a closer look at independent draws.
- **FR-035** Retain every available published model generation for independent
  testing. Identify missing generations. After verification and explicit selection,
  retain one active database with its recovery points and necessary evidence.
  Remove obsolete HIP test and conversion material only from a reviewed inventory.
  Retiring the source requires separate approval and a verified replacement.
- **FR-036** Support one current format and workflow after migration. Supersede the
  compatibility and experimental tooling obligations in FR-001 at that point.
  Keep the last compatible Git revision documented. Retire redundant paths, scripts,
  instrumentation and fixtures without a demonstrated ongoing use. Preserve routine
  monitoring, diagnostics, independent scoring, replay and recovery safeguards.

### Key Entities

- **Bound program** — a legal structure with its ordered fitted constants and execution
  rule. A reusable template may stand for many bound programs.
- **Audit** — one saved event for an entry, including its original, proposed and selected
  programs, comparison status, qualification result and references to earlier evidence.
- **Representative** — the selected training example among eligible bindings of one
  template for one entry. Other bindings keep their own evidence.
- **Publication** — one complete run generation linking learner, search and archive state.
  A requalification records its source publication and the fate of every original.
- **Execution environment** — the frozen program runs in a specified runtime (the guest)
  with an allowance for work (fuel) and a separate memory limit.
- **Measurement window** — named work, settings, endpoints, time and counters for a
  comparison.
- **Listing score** — a comparison of published term magnitudes and program size for
  one audit under a named cost version.

### Required studies and decision criteria

Use the existing runner, small fixtures and a short results table for each question. Start
with the inventory and the historical measurements in study 9. Freeze the work, settings,
baseline and primary measure before each comparison. Start timing studies with three
paired repeats, alternating order.
Report raw counts, median and range. Set a practical margin and tolerated regressions in
advance. Call a gain material only if the paired median improvement exceeds both that
margin and the baseline's observed range, with no breach of the other limits. Confirm
isolated gains on the end-to-end workload before adoption. Keep the simpler baseline if
evidence is insufficient. Correctness and integrity admit no regression.

The studies are required under the conditions below. Each yields a result and a decision.
The named alternatives are candidates to compare. Their adoption depends on evidence.

#### Simplification and requalification

1. **Which rules fail?** Replay the converted and live failures under the recorded limits,
   isolate rules and repeat with combinations. Include invalid operations, fuel and memory
   boundaries, recoveries and dual exhaustion. Produce a per-rule account of safeguards,
   counterexamples, affected IDs and dispositions. Fix or disable unsafe rules. Retain
   correct fallbacks even when the original program also fails the catalog.
2. **Which change pays for another round?** Start with backward liveness, dead stores and
   loops, empty branches and loops, and substitution of typed zero or false only when
   every incoming path proves the local retains its default. Also test folding literal
   control zero or one to an integer. Compare each change against the current baseline
   on representative and held-back structures. Report
   weighted tokens, time, merged examples, lost or new eligibility and interaction failures.
   For the [Phase 12 extension](simplifier-exploration.md), test control facts,
   local data flow and small algebraic rewrites separately. Use FR-011 for adoption.
   Stop discretionary expansion after two consecutive accepted rounds each saving
   **less than 1%** of weighted tokens on confirmation. An accepted saving of at
   least 1% resets the count. Faster execution alone cannot qualify or reset a
   round. Parallel probes, deferrals and rejections leave the count unchanged.
   Stop as well when no supported candidates remain. Continue correctness fixes
   regardless. Preserve earlier study decisions under their recorded criteria.
3. **How cheaply can a rule change be applied?** Compare exhaustive, selective and resumed
   runs. Time history reads, normalization, executable preparation, transfer between the
   trainer and native evaluator, paired execution, qualification, grouping and writes.
   Compare batching, sharing, parallelism and selective reuse. Among equivalent results
   meeting the turnaround target, prefer the lowest peak extra space. Early on, measure
   scaling across sample sizes, costs, reuse rates and worker counts. Before committing to
   a release approach, estimate full-build time, peak extra bytes and the final pause from
   measured throughput, stage peaks and the rate of incoming work. Show uncertainty and
   verify that catch-up can outpace new work. Use the ten-minute target only for exploration.
4. **Would fewer comparisons help?** Price hits and misses separately after optimization.
   Start each rate and the full reference with the same verified cache contents from
   before the window. Isolate subsequent writes. Replay the same ordered stream at 0%,
   10%, 25%, 50% and 100%, including mandatory overrides. Compare with the reference
   after recording decisions. Show saved time, missed events and distinct failures,
   affected eligible examples and work or time to first detection. Count failures
   never detected. Estimate risk separately by treating historical failures as unknown
   at the time of the decision.
   Require rule review, seeded differential tests, permanent regressions and full-rate
   validation on representative and held-back programs with zero unexplained discrepancies.
   Verify coverage of every known failure class under FR-013. Keep 100% unless these
   tests pass and both residual cost and end-to-end gain are material.
   A passing study still requires the decision in FR-013.

#### Save, storage and work allocation

5. **Where does recovery time go?** Compare ordinary saves and cold and warm starts on
   copies. Measure checkpoint selection and archive activation independently. Account
   for work shifted to save time or first use and avoid a new full scan on a routine
   verified start. Test avoiding repeated serialization, reading shared values directly,
   incremental integrity checks and reuse of verified training data. Report stage times,
   stalls and first useful step. Accept only end-to-end gains that pass the fault cases.
6. **Which data is worth keeping in each store?** Take two inventory readings and
   identify duplication and cache growth. Compare compact indexes, lossless compression
   and bounded eviction in the current SQLite store. Compare an improved layout with
   DuckDB over a fixed Parquet export for analysis. Report bytes, migration peak, scans,
   point lookups, replay, concurrent training and listing costs, misses and recovery.
   Change storage only if workload benefits cover migration and ongoing costs while
   meeting the recovery and retention requirements.
7. **Which recipient work repeats?** Replay a fixed recipient stream before and after
   sharing exact outputs and ending completed checks early. Compare executions, recipients
   per worker-second, direct delays, skip reasons and distinct gains. Require unchanged
   coverage and results, less checking work and no starvation of direct requests.
8. **Which worker split sustains more work?** After addressing duplicate checks, compare
   **2 fast / 16 solver / 12 check** with **2 / 12 / 16** at cap eight. Keep two fast
   workers throughout. Use matched queues and the measures in FR-023. Prefer a fixed
   split with a material throughput gain and no unacceptable latency, pressure or failure
   increase. The follow-up also asks whether automatic startup allocation can avoid
   manual retuning. Allow one additional solver or checker after sustained congestion
   within the declared pool bounds, processor and memory budget. Wait between changes,
   then freeze the allocation for the invocation. Reaching the budget is acceptable.
   Test settled proposal and optimizer throughput against the fixed reference with a
   5% non-inferiority margin for each. Check direct latency, failures and resources
   independently. Report ramp time separately. Keep fixed overrides and omit scale-down.

#### Discovery, reporting and learning

9. **Is the system faster or learning more?** Reconcile saved and rolling windows first.
   For adaptation, freeze the panel and family definitions before scoring either model.
   Compare shortened targets against similar unchanged ones. Use available training
   records through the later checkpoint, including before conversion. Separate retention
   of older examples, acquisition of intervening examples and generalization to families
   demonstrably absent from training. Report gaps in exposure history as unknown.
   Show counts, paired solution rates, uncertainty and cost by cohort. Account for
   policy, workload and remaining difficulty. Claim adaptation only for a repeatable
   paired gain beyond uncertainty. A difference between checkpoints alone cannot
   establish its cause.
10. **What does the compression ranking reveal?** Compare length-matched prefixes,
    repetition and growth, and report gains over constant, affine and difference codes
    including the cost of residuals. Include A083462, A275611, A004947–A004974 and long
    qualified examples. Account for IDs lacking a matching audit. The brief's A004947
    example agrees with 322n through index 160 and diverges at 161. Only 34 terms
    were supplied.

    The full-match export supports description. For prediction, select entries, generate
    candidates, fit and rank using prefixes alone, with no suffix exposure in training
    or selection. Alternatively freeze predictions before new terms are published and
    score only those new terms. Retain failures and abstentions in the denominator.
    Claim predictive lift only if the advantage over the baselines survives uncertainty
    on independent families.
11. **Which inputs does the writer rely on?** Mask exact index, value and delta
    representations separately and jointly. Include signs and sizes, magnitude,
    differences, modular residues, prime valuations and position, individually and in
    related groups. Compare with intact G52 weights using FR-027. Show paired changes
    in correct solutions and prefix accuracy by exposure group and family as in study 9.
    Report uncertainty. Repeatable effects across related masks and independent families
    can motivate a separate retraining study. Masking alone measures present reliance.
12. **How complete are keyword results?** Inventory the pinned catalog and compare a
    fixed selection with independently joined metadata. Report known, unknown and
    conflicting records, including `easy` with long matches and compression filters.
    Require exact agreement on returned IDs and audit keys. Limit coverage claims to
    the entries actually checked.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** The historical replay accounts for all 574 rejected events, 494 distinct
  bound pairs and 277 IDs. It reproduces 571 integers lost to fuel exhaustion and three
  changes from fuel exhaustion to invalid operation at A025469 (5,137), A193989 (1,698)
  and A100178 (5,139). Cover A096053 at 844 with compaction alone and positive resource
  recoveries on A028310, A321421 and A040002. No rejected replacement earns admission.
- **SC-002** Every enabled rule has a passing isolated example, a boundary or rejection
  example and combined coverage. Repetition preserves the same target and slot mapping.
  Every reproducible defect has a regression test. Each round records its decision and
  the two-round stopping test. There are zero unexplained discrepancies on the evaluation
  and held-back sets.
  Each Phase 12 adoption also shows positive incremental weighted savings on both
  sets at fixed draws with no eligibility loss, missing draws or unchecked changed
  pair. Demonstrate identical selected targets, traces, slot provenance, verdicts and
  qualification on live admission, offline replay and cache restart. A retuned
  family requires unused confirmation structures.
- **SC-003** At each tested rate, reordering and restart preserve decisions for the
  same inputs and prior evidence. Every mandatory case is checked and every selected
  executable is independently qualified. At 0%, an exact cached rejection still rejects.
  Reversing the order of the rate experiments leaves each run's hits, selections and
  misses unchanged. A result found only by the reference is absent from the other
  runs' starting caches. No known failure class can bypass its required protection.
  With either trust or material benefit absent, 100% remains effective. An injected
  faulty rule exposes every affected audit, including skipped comparisons, for fallback
  and requalification. Unrelated discoveries retain their outcomes.
- **SC-004** With the same final inputs, rules and retry outcomes, exhaustive, selective,
  resumed and repeated requalification agree on 100% of dispositions, origin links,
  selected programs, verdicts, representatives and counts. Varying each reuse identity
  or forcing a fingerprint collision produces zero false hits. A resumed pass counts
  each original exactly once.

  In a fixture with four originals, give two completed fallback audits, one after
  deterministic dual exhaustion and one after a worker interruption. Interrupt the
  third qualification and withhold the fourth original. Expect two settled inputs,
  one pending comparison retry and two unresolved inputs. Repairing only the latter
  two permits publication. Resume performs no repeat of proven dual exhaustion under
  the same conditions. A successful retry updates membership exactly once.
- **SC-005** Target a complete exploratory round in **ten minutes or less** on the
  proposed fixed 1,000-original CPU sample, including comparison and qualification.
  Report preparation separately. A space improvement must reduce peak extra bytes
  against the exhaustive baseline, including space needed for rollback. Set explicit
  budgets for bulk time, extra storage and the final live pause from the scaling study.
  Compare actual costs against them before switching.
- **SC-006** Target **under 300 seconds** from launch to the first useful step for
  routine recovery of an intact G52-sized save on the workstation. Report cold and
  warm medians independently, plus full verification when reuse is impossible. Report
  save duration and training pause separately. Claim a saving only on a measured
  reduction in the relevant end-to-end time.
- **SC-007** Interrupted writes, a full disk, corrupt payloads or digests, mixed
  generations, stale caches, incomplete publication and missing required history yield
  zero unverified training inputs, lost valid predecessors or duplicate discoveries.
  A verified recovery restores the expected next work and learning membership. An
  operator can identify the failed component and recover from the prior save.
- **SC-008** For saved G34→52, recover 706 additional qualified IDs including ten short
  solves from 66,490,692 proposals, 702,911 steps and 67,223.8 active seconds. Rates round
  to 10.62 per million, 0.001004 per step and 37.8 per active hour. The live tail remains
  separate. Changing only held-out values leaves visible search choices unchanged.
- **SC-009** On the same recipient stream, all required recipients finish with the
  reference outcome, with zero lost or duplicate admissions. Throughput claims require
  a material gain under the paired test and no breach of the declared direct-delay,
  resource or failure limits. For automatic startup sizing, test comparability
  after the split settles. Require median paired proposal and optimizer rates
  of at least 95% of fixed, median direct admission p95 and peak RSS no more
  than 105% of fixed, complete matched outcomes, no additional worker failures
  and compliance with the worker budget. Report ramp time separately.
  No fixed discovery count per hour is required.
- **SC-010** At G52, unfiltered category queries reproduce 7,014 distinct full matches,
  6,325 possible extensions and 5,086 qualified IDs, split 72 / 1,233 / 3,781 by tier.
  Both listings match the independent selection including support, ties and limits.
  On the supplied extract only 140 long-qualified IDs have aligned magnitudes. Excluding
  `easy` and unknown keywords leaves exactly A184628 and A265081 among those 140.
- **SC-011** Every scored program round-trips to its original structure and assignment
  under the declared code. Report all named cases and missing evidence. In a prefix-only
  test, changing only the hidden suffix leaves entry selection, candidates, fits and
  rankings unchanged. A retrospective split of selected full matches contributes zero
  predictive observations. Report missing independent outcomes as unmeasured.

  Account for each planned input group and proposal budget. In a panel with old, newly
  acquired, unseen and uncertain examples, only demonstrably unseen families contribute
  to generalization. A correct token prediction alone earns zero solutions. Neither
  study changes a live qualification, weight or search choice.
- **SC-012** Account for all twelve studies. Report evidence and a decision to keep,
  change or defer, or mark the study open with its missing evidence and the decision
  that evidence would inform. Record whether each conditional trial was triggered.
  Demonstrate that a missing second checkpoint leaves adaptation open while an
  independently verified recovery improvement remains releasable.
- **SC-013** Research supported by local evidence requires **zero HIP commands or
  uploads**. For one release candidate, demonstrate all compatible workstation checks
  with **one manual command and at most one upload** within the transfer limit
  (target 30 MiB or less). Include identities, outcomes, timing, resource use and
  diagnostics. On the CPU rehearsal, interrupt a stage and resume with one repeat
  invocation, zero intermediate uploads and no repeat of completed valid stages.
  No validation run changes the live state.
- **SC-014** On the advancing fixture in Story 2, the reconciled result matches an
  exhaustive G3 rebuild under SC-004. Reopening preserves the G3 learner, optimizer,
  next random draws, pending work and visible parents. Verify one continuation update,
  save and reopen on a disposable copy. Inject a later save, a different run, a failed
  continuation and an over-budget pause separately. Each prevents a stale or unsafe
  switch and leaves the latest valid source recoverable.

- **SC-015** On fixtures and a stratified slice the stopped conversion agrees
  with a serial full-check reference on identical winners, including interrupted
  and reordered batches. Reconcile the full run against the input inventory with
  zero unresolved inputs. Report end-to-end wall time, peak additional allocated
  space and total footprint. Aim for about a day and 300–400 GB extra. These are
  planning goals. Explain dominant costs and deviations before committing resources.
- **SC-016** A resumed training block on CPU matches uninterrupted training on a
  deterministic fixture. Verify before/after scores on fixed targets, effective
  updates, save, reopen and the next ordinary step. Report phase costs separately.
  No discovery-rate or model-improvement threshold applies.
- **SC-017** Reconcile attempts, denominators and uncertainty by source. Below
  roughly 10% erased work on a representative sample, keep the current policy.
  Near 50% erasure or strong many-to-one concentration, evaluate useful diversity
  per fitting budget, including redraw costs. Investigate intermediate cases only
  where savings look material. These guide research, never automatic filtering.
- **SC-018** With retired roots unavailable, verify retained models, historical
  and current evidence, listing, recovery and training. Account for every model
  and every removal, report space actually reclaimed and reject unsupported
  formats before writing, with guidance to the compatible revision.

### Independent releases

Keep one specification. Release each change when its own acceptance checks and applicable
integrity and compatibility checks pass. Apply SC-013 to workstation work and
SC-014 to advancing runs. For the stopped operation use SC-015–016 and FR-031.
FR-036 governs the tools retained after retirement.

| Deliverable | Evidence needed for release |
| --- | --- |
| Rewrite safety | SC-001–002 and the full-rate safeguards in SC-003 for the affected rules. Further optimization and sampling studies can continue. |
| Repeatable requalification | SC-004–005 and interruption and rollback checks in SC-007. |
| Save, recovery and retention | SC-006–007 and replay after any retention change. |
| Throughput and worker settings | SC-008–009 on matched work for the proposed change. |
| Listings | SC-010 and the score round-trip in SC-011. Predictive claims require separate evidence. |
| Stopped conversion and retraining | SC-015–016 and the integrity and recovery checks of SC-007. |
| Proposal study | SC-017. Any search change requires a separate decision. |
| Retirement and code cleanup | SC-018, after protecting all required evidence. |

Report outstanding research separately. An open study blocks the decision or claim that
depends on it. It cannot authorize a policy change or hold up unrelated releases.

## Assumptions

### Evidence and dependencies

- The baseline is [main at 20e60d20](https://github.com/grugnog/oeis-learn/commit/20e60d20dfd7c5dec9ffb8eb71a19cf8f2f8077b).
  G52 ran [45ec8bf9](https://github.com/grugnog/oeis-learn/commit/45ec8bf9c5835defeb6cf5ae3cc2999736ffa7d8)
  after [#81](https://github.com/grugnog/oeis-learn/pull/81). Use the repeated conversion
  and pending-work restoration fixes from [#82](https://github.com/grugnog/oeis-learn/pull/82).
  The guest and comparison semantics are unchanged. Retired trial options remain retired.
- The reference is run `07e09abfbd8a4aa0ad6df4ef88d59a11`, generation 52, model
  11,770,606 and catalog `57bbd254e161585873f56950ff19ba6dc4aeb66c`. Reproduce historical
  failures with the recorded `oeis.big.v1` guest, 10 million fuel and 64 MiB. The 19
  verified archives cover 12,128,610 scanned audits and 3,122,178 full-match events.
  All 1,327 sampled events with history references resolved, five only with earlier
  history. Eight interruptions had no reference. This sample overrepresents failures.
- G1 had 3,154,898 originals and 11,801 fallbacks. The [conversion receipt](../003-requalify-discoveries/tasks.md#t136-workstation-acceptance-for-generation-105)
  reports 11,687 retryable comparisons and zero unresolved originals. Preserve those
  historical labels. G1 had 114 rejections and G2–52 added 460. Counting fallbacks as
  defects would misstate the risk. A retrospective 10% simulation without mandatory
  overrides missed both eligible A000004 fallbacks.
- The clean conversion reported a 362 GB peak. The deleted 862 GB rebuild workspace
  included experimental copies. They overlap and neither establishes required headroom.
  At capture, 84.45 GB of 100.92 GB of writable history was a test cache. The single
  1,626-second recovery included 321 seconds for selection alone. That capture
  lacked separate save durations and sustained history growth. The [later
  workstation trials](workstation-results.md#recovery-and-publication) measured
  save time and pause on private copies.
- The supplied model supports local CPU studies. Authenticated pinned terms are needed
  for complete qualification and scoring. Of 7,029 selected catalog entries, 5,880
  carried `easy` and 25 lacked keyword data. Wider claims need a catalog inventory.
  Adaptation requires comparable earlier and later checkpoints. In the
  [Spec 002 evaluation](../002-improve-discovery-yield/workstation-review.md#what-the-weights-learned),
  the later model predicted 95.32% of next tokens on newly acquired targets. Neither
  endpoint solved any of the 64 fresh panel entries.

### Working choices and exclusions

- Use small offline copies and fixed workloads on CPU while the live run advances.
  Reserve the Ryzen AI Max+ 395 Linux/Podman HIP workstation for device integration,
  actual storage and memory behavior, sustained throughput, save pauses and release-scale
  recovery. Adapt the [Spec 003 handoff](../003-requalify-discoveries/quickstart.md#phase-8--validate-on-the-rocm-workstation).
  Record the data, settings and seeds for each comparison. A new experiment platform
  is outside scope.
- The ten-minute target and 1,000-original slice are proposed research defaults. Fix
  the sample and CPU allocation before timing. Include unchanged, changed, expensive,
  colliding and fallback examples, with separate held-back structures. Routine recovery
  assumes an intact generation with valid prior verification. Report exceptional recovery
  separately even when slower.
- Preserve search policy, historical execution limits, catalog credit and training
  example weighting. The maintenance pass issues new verdicts at the new budget
  and updates existing weights with the same encoder inputs and architecture.
  Recreating the G105 workspace, changing storage engines, tuning hyperparameters
  and reducing comparison coverage remain outside this pass. Finite agreement
  and high compression establish no general proof.
- Earlier contracts remain available for replay and interpretation in
  [Spec 001](../001-discover-oeis-programs/spec.md), [Spec 002](../002-improve-discovery-yield/spec.md)
  and [Spec 003](../003-requalify-discoveries/spec.md). No production exception or
  ratification follows from approval of this feature draft.
