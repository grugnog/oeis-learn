# Feature Specification: Simplify and requalify OEIS discoveries

**Feature Branch**: `003-requalify-discoveries-spec`

**Created**: 2026-12-07

**Status**: Draft

**Input**: Replace short/full solves with measured prefix agreement, simplify discovered programs aggressively, and rebuild the archive from independently checked results. Reuse completed tests at search volume, retire the old admission path, and evaluate whether redrawing repeated random proposals improves discovery.

## User Scenarios & Testing *(mandatory)*

### User Story 1 - See exactly how far a program matches (Priority: P1)

A researcher examining a discovery sees how many consecutive published terms it predicts, why checking stopped, and whether it can be used for learning. New admissions and later replays use the same qualification policy.

**Why this priority**: A constant or linear shortcut can pass the historical 100-term check and fail on the very next published value.

**Independent Test**: Run the two shortcut programs below through the checker against the pinned local b-files. The existing legacy corpus has a 120-term projection and a local b-file with 10,001 indexed pairs starting at zero for each entry. Use those pinned originals to extend the projection. Record the failing pair and the number of executions in this audit.

| Sequence and candidate | Matched / executed | First failing index | Expected / returned | Band |
|---|---:|---:|---:|---|
| A055642, return 1 through index 9 and 2 afterward | 100 / 101 | 100 | 3 / 2 | 100–999 |
| A004925, return 0 at zero and otherwise return 123 times the index minus 1 | 123 / 124 | 123 | 15,127 / 15,128 | 100–999 |

**Acceptance Scenarios**

1. **Given** either shortcut, **when** the first wrong value is observed, **then** no later index is executed for catalog qualification. A correct reference for the same file earns all 10,001 matches.
2. **Given** two programs with 123 matches, **when** one reaches a verified end of source and the other returns a wrong value on the next pair, **then** both have the same band. Only the completed check with held-out support qualifies for training and verified donor use.
3. **Given** an observed mismatch, **when** its program is considered for correction, **then** it remains available through the usual visible-only candidate path. Changing only the hidden failing index or expected value leaves correction inputs, priorities and edits unchanged under the same random choices.

4. **Given** the digit-length shortcut and a visible prompt with one or two constant plateaus, **when** the report is generated, **then** it flags the index threshold and shows the observed plateau count. The flag has no effect on the match count, band, correction priority or training decision.

### User Story 2 - Simplify a program and explain any disagreement (Priority: P1)

A researcher runs an individual rewrite pattern on archived examples, reproduces a disagreement, and tests the patterns together. A compact runnable program can be useful for one fitted sequence even when its original template remains useful on other sequences.

**Why this priority**: Equivalent mutations occupy separate training and donor slots. A mistaken rewrite can also turn a failing input into an apparently correct answer.

**Independent Test**: Exercise each rewrite family on cases that simplify, cases that must retain their behavior, and an example that needs two families in succession. Compare original and rewritten programs with the same original fitted values.

| Family | Expected simplification | Boundary to exercise |
|---|---|---|
| Branches and comparisons | Fold a constant statement-level condition and comparisons of literals. | An expression-level `select` evaluates both arms. At index −1, removing an unselected conversion of the index to control can hide an invalid operation. |
| Arithmetic and ordering | Remove addition of zero and multiplication by one. Give commutative expressions a stable order. | Cancellation, multiplication by zero and self-comparison can discard failing expressions. Reordering can change which failure occurs first. |
| Casts and slots | Collapse a control-to-bigint-to-control round trip. Compact surviving shared slots. | Converting a bigint to control requires a range check. A fitted zero is evidence about one binding. |
| Locals and loops | Remove identity updates and unread stores when their evaluation can be dropped. Compact surviving locals by type. | An empty loop bounded by one leaves its counter at one. A later read observes it. |

**Acceptance Scenarios**

1. **Given** a parameter fitted to zero, **when** the addition of that parameter is eliminated, **then** the simplified discovery records its binding and comparison coverage. A later fit with a nonzero binding evaluates with that binding.
2. **Given** an eager selection whose unselected arm performs an invalid conversion at a negative index, or an empty loop whose final counter is returned, **when** a rewrite changes the outcome, **then** the report identifies the input, both outcomes and the rule sequence. The original remains available for qualification.
3. **Given** two programs that both disagree with the catalog at index 123 and disagree with each other first at index 500, **when** both checks run, **then** qualification stops at 123 and the comparison rejects the rewrite at 500.
4. **Given** a shorter source for a sequence with a known infinite domain, **when** supplemental inputs are needed for the 10,001-input comparison, **then** another run chooses the same inputs. Only published indexed pairs earn catalog credit.

### User Story 3 - Requalify every historical discovery (Priority: P2)

An operator runs one resumable script against a completed archive and its pinned catalog. The resulting archive is suitable for replay, reporting, future training and donor sampling. Each input discovery can be traced to its disposition.

**Why this priority**: Changing future admissions alone leaves existing duplicates and historical 100-term solves in circulation.

**Independent Test**: Rebuild a small archive containing duplicate programs, different fitted bindings, a failed rewrite, a partial match and an unavailable source. Interrupt and resume it, then compare the result with an uninterrupted run.

**Acceptance Scenarios**

1. **Given** several historical structures that simplify to a common template, **when** they have different bindings, **then** each distinct fitted behavior is qualified before choosing representatives. Every original has a traceable result.
2. **Given** a rejected simplification, **when** the rebuild continues, **then** it requalifies the original executable. A missing source or an unrecoverable historical binding receives an explicit unresolved disposition.
3. **Given** an interruption during a rebuild, **when** the operator resumes with the same inputs and policies, **then** the final representatives, evidence, per-input dispositions and totals agree with a clean run. The source save remains replayable.

### User Story 4 - Measure the value of redrawing repeated random proposals (Priority: P3)

An operator compares ordinary independent grammar draws with a bounded policy that redraws repeated canonical templates. The trial measures whether the saved fitting work produces more distinct verified discoveries per unit of workstation time.

**Why this priority**: Several raw draws may simplify to the same template. Raw variants can also provide different sites for future mutations. A higher count of unique submissions alone does not establish a gain in discovery.

**Independent Test**: Supply two different draws that safely normalize to the same template, a distinct draw with the same short fingerprint, and a stream that produces only duplicates.

**Acceptance Scenarios**

1. **Given** the default policy, **when** independent draws repeat a template, **then** their ordinary submission and edit opportunities are preserved and repetition can be measured.
2. **Given** the opt-in trial and an exact repeat in the same proposal context, **when** another independent draw is available, **then** the operator can see the redraw and its outcome. A fingerprint collision with a distinct template admits the distinct draw.
3. **Given** only duplicates across the retry allowance, **when** the allowance expires, **then** the slot submits its original valid draw through the ordinary path. Model, edit and transfer slots keep their allocations.

### User Story 5 - Reuse a completed test (Priority: P2)

When a search encounters a program it has already tested in the same context, it can reuse the answer. Both a verified pass and a reproducible failure can save work. An interrupted test can be tried again.

**Why this priority**: Repeated failures consume the same fitting and verification budget as new programs. At search volume, looking up a result must also be cheaper than rerunning the test.

**Independent Test**: Run a recorded stream with repeated passes, reproducible failures, distinct inputs sharing a fingerprint, and fresh candidates. Count repeated executions and measure lookup work as the tested history grows.

**Acceptance Scenarios**

1. Submit the same candidate twice under the same visible fitting inputs and frozen audit context. Instrument fitting, execution and training. A cache hit recovers the recorded result without repeating the completed solver or VM work or training twice on a duplicate. Repeat with a deterministic mismatch.
2. Change the entry, visible values, selected fitting positions, policy, source identity, relevant binding, guest or execution limit. Each affected test obtains a fresh answer. An exact identity check distinguishes two inputs assigned the same short fingerprint.
3. Evict an in-memory result, restart and request a durable audit again. Retrieve the result directly without examining unrelated saved programs. Interrupt the first test or remove its source temporarily. When the source or worker recovers, the test runs to completion.

### Edge Cases

- Band boundaries use the **number of consecutive available pairs matched**, including visible pairs. A mismatch on the 100th pair earns 99 matches. Negative starts and gaps in source indices have no effect on counting.
- An inventory projection ending at 120 pairs may point to a much longer original. A verified finite source, a deliberately capped check, a missing original and a worker interruption have different meanings. Reports distinguish them, including whether the 10,001st match also exhausted the source.
- A zero-iteration loop may overwrite a counter. An unused assignment may evaluate an invalid operation. Multiple references to a fitted parameter must retain their shared binding after renumbering.
- Historical programs may depend on their original execution rules and guest. A recovered checkpoint can include learning from examples subsequently reclassified. The rebuild records this history and identifies the eligible set for future updates.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001** Preserve the pinned visible split and hold-out boundary for each entry. Use up to the first 20 available pairs for search and retain the existing shorter-entry split. Only the independent checker receives later catalog values. Use the local pinned catalog, its original indices and exact signed integers.
- **FR-002** Audit each frozen executable in source order. Use verified projection values where available and consult the pinned original for coverage beyond the projection. Check source identity and overlapping values. Stop candidate execution at the first mismatch or execution failure, verified end of source, or 10,001 checked pairs. Never repeat earlier executions merely to cross a milestone.
- **FR-003** Save consecutive matches, executed and held-out counts, the exact checked positions or a reproducible reference to them, catalog revision and source identity, executable and binding, rules and policy version. Save the first failing source index with expected and actual value or error. Distinguish wrong answers, language errors, fuel/memory limits, infrastructure errors and unavailable or conflicting sources. Admission and replay must agree.
- **FR-004** Assign one inclusive band to each candidate with at least 20 consecutive matches. Use 20–99, 100–999, and 1,000–10,001. Keep shorter evidence in the audit report. Record end of source and coverage at the cap separately from the band. A previous `full` retains its historical checked count and policy until independently requalified.
- **FR-005** Only a banded program passing its whole qualifying window, including at least one held-out position, may become a training example or verified donor. Require verified source end or a successful capped check. Weight short exact continuations below long ones and bound the maximum training weight. Preserve entry-first sampling and count each eligible canonical template once within its entry. Partial programs remain reportable and eligible for visible-only correction. Hidden progress and counterexamples must never select fits, edits, redraws or correction priorities. Flag an index-threshold decision when its visible target values form only one or two consecutive constant runs. Include the threshold and the number of runs in the report. This observation contributes no evidence for qualification or correction.
- **FR-006** Use the same deterministic, typed simplification for new discoveries before archive admission and for historical discoveries during rebuild. Include constant comparisons and branches, arithmetic identities and cancellation, commutative ordering, valid cast round trips, dead stores and loops, and compaction of locals and shared slots. Simplifying an already canonical result must reproduce it. Respect eager expression evaluation, ranges of control values, reads after a loop, and values carried between iterations. Templates offered for retraining must round-trip through the writer’s legal vocabulary.
- **FR-007** Distinguish rewrites valid for every permitted binding from rewrites justified for a frozen program. Apply binding-dependent and empirically justified rewrites only to the binding tested. Retain the slot mapping and reusable template lineage. Rebinding requires a valid guard or renewed comparison. Derive each training target and its frozen executable from compatible evidence. Report finite agreement and the inputs on which it was observed.
- **FR-008** Compare original and simplified executions at up to 10,001 distinct original-domain inputs under matched rules and limits. Take the ordered published indices first. Where the documented domain admits additional inputs, supplement a short source deterministically to reach 10,001. Record the domain, input selection and coverage. Restrict genuinely finite domains to valid inputs and record exhaustion or unknown coverage. Continue this comparison past a shared wrong catalog prediction. Supplemental inputs yield zero catalog credit.
- **FR-009** Reject a rewrite on different integer results, changed invalid-operation behavior, or loss of a previously returned value under the same limits. If the original exhausts fuel or memory and the rewrite returns a value, record a resource improvement and qualify the new executable independently. Equal language errors may agree on error behavior and supply no matched integer. If both executions exhaust resources at any comparison input, record an inconclusive comparison and retain the original. Mark worker/source interruptions inconclusive and eligible for retry. Retain and requalify the original when a rewrite is rejected or cannot be validated.
- **FR-010** Allow each named rewrite pattern to be enabled, disabled and tested in isolation and in combination. Expose its version, deterministic application order, changed examples and a replayable counterexample with original input, binding, outcomes and rule sequence. Independent pattern tests may run concurrently. The combined result must be deterministic across worker schedules.
- **FR-011** Provide a script with a read-only inventory/report mode and a resumable rebuild into a separate destination. Enumerate every discovery in the selected completed source generation and its predecessors. Recover its original frozen evidence, simplify it, compare, and catalog-qualify the accepted executable or original fallback. Account for each input exactly once, including aliases, below-band results, rejected rewrites and unresolved entries. Publish a complete output with its policy, provenance, aggregate counts and unresolved inventory. An interrupted run must identify its incomplete output.
- **FR-012** Group within catalog revision and entry. Preserve distinct fitted bindings through qualification. Sharing a catalog audit requires the same frozen executable, literals, execution environment and limits, pinned source and qualification policy. Sharing a rewrite comparison additionally requires the same original and proposed programs with their bindings, comparison policy and inputs. If two originals simplify to the same candidate and only one agrees with it, retain the other original. Maintain links from every input to its disposition. Choose one trainable representative per eligible canonical template using strongest eligible coverage, then shortest legal target and a stable identity tie-break. Produce replayable evidence and a consistent membership history for the destination. Retain the input archive, prior checkpoints and historical learning provenance.
- **FR-013** Preserve the baseline random draw distribution. Measure repeats using only normalizations valid before fitting. Allow an opt-in experiment scoped to independent draws for the same recipient, visible prompt, fitting opportunity and policy version. Accept repeat opportunities across different recipients, fitting subsets or policies. Confirm exact canonical identity before suppressing a draw. A short hash alone is insufficient. Bound both retained history and redraws, preserve fallback and record raw-parent lineage for edits.
- **FR-014** Compare baseline and trial from equivalent checkpoints under matched active-time and fitting budgets. Report raw draws, exact repeats, redraws, cap fallbacks, distinct canonical submissions per fitting workload, and distinct newly verified entries per active hour by band. Include diversity of verified structures, including output-affecting loops. Use these observations to decide whether to promote the trial. Until then it is opt-in.
- **FR-015** Reuse valid and deterministically invalid tested signatures. Scope each lookup to the exact inputs, policies and environment that determined that stage's answer. Resolve fingerprint collisions by exact identity. A fit cache may use only visible inputs and fitting context. A frozen-audit cache also binds the entry, catalog revision and authenticated source, executable and literals, guest, execution rules and audit policy. Use bounded memory on the hot path and indexed lookup of durable audit results. Restore normal attribution and learning deduplication on a hit. Retry missing or conflicting sources, interruptions and other inconclusive outcomes.
- **FR-016** After migrating their callers, retire superseded admission and normalization paths and remove unused entry points. Maintain an executable replay and validation path for evidence written under the historical short/full contract, including its original guest and limits.

- **FR-017** Report distinct sequence IDs with a full match to all available published indexed terms, up to 10,001. Report a possible extension when the same frozen program also returns an integer at the next valid unpublished index and the listing has fewer than 10,001 terms. Preserve the prediction with its audit. Count a sequence once in each applicable total. Neither reporting metric changes qualification or training eligibility.

- **FR-018** List distinct sequence IDs and their selected bound programs at a completed clean generation. Filter saved evidence by qualification tier, full match or possible extension and by OEIS ID. Report the fitted code and exact saved prediction with its supporting audit. Apply category and tier filters to the same receipt before deduplicating.

### Key Entities

- **Qualification record** — one frozen executable, its catalog and policy, consecutive and held-out matches, band, source coverage, terminal outcome and replay evidence.
- **Rewrite comparison** — original and proposed programs, bindings, rule set, tested inputs, numerical agreement, resource changes and any first disagreement.
- **Canonical template and representative** — a legal reusable structure, its surviving shared slots, distinct fitted programs and lineage to historical originals.
- **Rebuild run** — fixed source generation, catalog and policy identities, resumable progress, output generation and a disposition for every input.
- **Random proposal trial** — proposal context, baseline or redraw policy, comparable budget, raw and canonical choices, and measured discovery outcomes.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001** Both regression shortcuts produce exactly the counts, indices and values in Story 1. Qualification executes zero further candidate indices after the first failure. A matching reference checks exactly 10,001 pairs in each file.
- **SC-002** Boundary fixtures with 19, 20, 99, 100, 999, 1,000 and 10,001 matches have the specified band and terminal reason. Replay reproduces evidence for a shorter genuine end and a longer capped source. An injected source-read interruption produces an inconclusive record. A healthy retry earns a fresh result with the earlier diagnostic still traceable.
- **SC-003** Every enabled rewrite family has a passing isolated case and a boundary or rejecting case. Combined testing reproduces the first disagreement and canonicalizing twice gives identical output. Differential and catalog runs independently produce the 500/123 stopping positions in Story 2.
- **SC-004** A completed rebuild accounts for 100% of original discoveries. A clean and an interrupted/resumed rebuild agree on every representative, verdict, count and origin link. Reopening the destination selects zero known-wrong prefixes as verified donors or positive training examples.
- **SC-005** For A055642 the report shows original row count, canonical templates, distinct fitted programs audited, and requalified programs per band and stop reason. On the reported 391-row input these dispositions account for all 391 rows. The observed reduction is an output of the run.
- **SC-006** With the trial off, fixed-seed independent draws reproduce the baseline. With the trial on, forced hash collisions drop zero distinct templates and every duplicate-only slot terminates within its configured allowance. The operator can compare verified yield and structure diversity alongside the duplicate work saved.
- **SC-007** Instrumented repeats cover a verified result and a deterministic failure, an exact-identity collision, fresh execution on a changed context and recovery after a transient failure. Each repeat adds zero fitting or execution calls for the reused stage and zero duplicate positive training examples. After a restart, repeat the same lookups with ten times as many unrelated saved signatures. A lookup for a present or absent signature examines zero unrelated records outside its fingerprint group. Report lookup throughput for both history sizes and the number of tests avoided.
- **SC-008** New admissions and rebuilds share one active qualification policy. A historical short/full fixture replays under its recorded policy and limits after the superseded paths have been removed.

## Assumptions

- One feature covers the live checker, rule development, archive rebuild and optional experiment. The rebuild consumes a stable published generation and its pinned local corpus. It can be run while later generations exist by fixing its input generation. Original assets remain available for historical replay.
- A verified end of source means the end of the complete, authenticated published b-file, including for an infinite mathematical sequence. An ordinary main-entry prefix with no evidence of completeness is source-limited. Report its available evidence, and report a missing or corrupt referenced b-file separately. A capped pass on a longer verified source explicitly records remaining coverage.
- The trial starts with at most three additional independent draws under the original slot’s size budget. Use the canonical template as the novelty key and send the selected raw draw through the same ordinary fitting and parent path as the baseline. This isolates redraws from the effect of growing programs. Its fallback guarantees progress. Fingerprint width, storage layout, worker count and performance tuning are planning choices.
- The draft constitution defines the new evidence policy. Earlier specifications and saved runs describe their historical contracts. [Project constitution](../../.specify/memory/constitution.md) · [Original discovery contract](../001-discover-oeis-programs/spec.md) · [Existing trial methodology](../002-improve-discovery-yield/spec.md)
