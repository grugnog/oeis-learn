# Phase 1 — Data and state transitions

[Plan](plan.md) · [Evaluation](contracts/evaluation.md) · [Operator interface](contracts/operations.md)

## Identity and access

Use canonical, versioned, domain-separated encodings for all persisted keys.
Integers are exact signed values with one spelling in interchange. Preserve
source bytes separately. Use length-delimited fields, checked sizes and explicit
ordinals. Digests address immutable content. Check the corresponding identity
and bytes on conflicting insert, never accept a hash collision as equality.
No database row number, vector offset or mutable “best” pointer is a public ID.

| Entity | Identity and minimum content | Invariants |
| --- | --- | --- |
| Catalog snapshot | Revision, inventory and object receipts, parser and split policy, visible-index generation, coverage report | Every inventory ID has a prompt or an explicit unavailable reason. Rebuild derived indexes into a new snapshot and publish atomically. |
| Prompt | Entry, layout (ordered signed positions), exact values, split ID and visible digest | Preserve the split across visits. Index by the entire layout. Nonempty, unambiguous positions. No hidden fields in a prompt. |
| Published source | Entry, snapshot, authenticated original digest, canonical ordered pair digest, parser, pair count, verified end and visibility map | Verifier access only. Ordered chunks carry ordinal ranges, content hashes and predecessor commitments. Bind any raw file, seek index and derived pack to the same source. An incomplete projection cannot assert end. |
| Program and binding | Typed structure, parameter types, exact ordered assignment, legal grammar, canonical ground form, lowering version, WASM and guest identity | Validate slot count, order, type and range. Multiple bindings may share a structure. Multiple paths may select one executable. |
| Rewrite selection | Original binding, ordered rules and version, preconditions, trace, proposed binding and slot map, selected binding, comparison state and evidence | Preserve the original. Status distinguishes identical, unchecked, compared, reused, rejected and inconclusive. Comparison receipts retain scope, training or maintenance source, counts and first witness per effect. Reuse requires the same comparison window, both executions and limits. |
| Proposal | Durable proposal ID, origin prompt, operation and route, policy and RNG reference, coherent model version, solver and assignment, parents, retrieval scores and intermediate edits | Immutable ancestry. Every bound attempt links to an evaluation, even when its origin fails. Multiple origins may share execution without losing attribution. |
| Execution | Frozen binding and artifact identity, guest, semantics, input index, exact limits and outcome | Return integer, invalid operation with reason, resource class and consumption, or interruption. Keep attempt history and distinguish speculative work. A transient failure supplies no negative evidence. |
| Evaluation | Selected binding, visible snapshot, evaluation policy, compatible execution table, originating proposals, live groups and residual references | Track known scores per origin, exact survivors per recipient and any unresolved layouts. “Empty” is cacheable only when the complete visible set is resolved. |
| Recipient check | Evaluation, entry, prompt, source, execution and qualification policies | Independent even for equal prompts. References ordered coverage, sparse observations, retry history, first unresolved ordinal and any later counterexample. |
| Obligation | Stable work ID, input versions, queue class, recipient/group spans, cursor, shared result references, age, attempt, allowance, lease epoch and state | Split or merge without changing the union of outstanding work. One active owner per demanded execution key. Invalidate a lost lease before reassignment. |
| Verdict | Entry, selected program, binding, source, split, rules, execution and qualification identities, coverage reference, outcome and evidence digest | Immutable. Unique publication by semantic key. Repeated proposals link to prior results. Conflicting outcomes are quarantined for investigation. |
| Current membership | Policy epoch, entry, structure, binding, supporting current verdicts and activation/withdrawal events | Many alternatives per entry and structure. Keep one active training example per entry and structure with deterministic supporting binding. Removing one proof cannot withdraw a different valid alternative. |
| Learning event | Membership generation, offered IDs, sampled IDs, applied optimizer step and model version, per-example evidence weight and source | Count offers, sampler draws and committed uses separately. Join through membership. Summarize normal telemetry without retaining an unbounded per-update trace. |
| Related index | Archive generation and membership root, feature version, document frequencies, exact postings, optional model digest, scoring and tie policy | Preserve feature witnesses and program locations. Epoch changes invalidate incompatible features, statistics and pruning bounds. Weight changes invalidate learned results. |
| Review | Scope, desired catalog and rule identities, captured input generation, selected operations, cursor, expected revisions, proposed deltas, committed IDs and limitations | One-shot jobs have a finite input set. Persistent review advances a watermark and follows new changes. A paused job keeps its cursor. |
| Recovery point | Committed evidence and membership roots, outstanding work, configuration, catalog, model/optimizer and model version, RNGs, ordering, review cursors, aggregate counters and referenced objects | Durably publish as one generation. No mixed old weights/new evidence, dangling segment or unversioned pending task. |
| Study observation | Input and environment receipts, configuration, unit ID, seed, orders, timestamps, work, outcomes, cost, missing fields and reason | Original observations are immutable. Scientific validity, completeness and selection are independent fields. |

The worker performing search gets the prompt projection, permitted current
donors and committed model only. The verifier gets the selected program and
source authorization. Export a minimal eligibility/update projection back to
the trainer. Raw hidden values, source lengths, failure ordinals, retry counts
and bands stay with verification and reporting. A shared result for a hidden
input can satisfy an independently requested execution internally. It must
not affect prompt scheduling, cache-visible search signals or edits.

## Evidence progression

1. **Proposed → fitted → frozen.** Record a failed fit separately. Normalize
   once per original and binding-specific proof. Changed selection creates a
   distinct evaluation identity. An unavailable original cannot be silently
   reconstructed from a simplified structure.
2. **Unseen → active → excluded, visible survivor or deferred.** Exclusion
   requires a checked contradiction at a required visible position. Unknown
   values can coexist with other conclusive exclusions. For the origin finish
   every visible position even after exclusion. The result preserves the
   success mask, bounded numerical errors and explicit non-values.
3. **Survivor → verifying → end, first failure, limited or unresolved.**
   Track a contiguous prefix by **source ordinal**, its exact position identity
   and matched held-out count. Store sparse checked ranges and outcomes outside
   that prefix. A probe mismatch excludes full success immediately. It becomes
   the first failure only when all earlier ordinals agree. An earlier unresolved
   position can coexist with a known later failure. Advance across available
   observations without rerunning an identical successful call.
4. **Leased → yielded → ready**, **leased → committed**, or **leased →
   interrupted → ready**. Retryable resource exhaustion advances a recorded
   allowance. At the last allowance preserve a suspended obligation for policy
   revision. Distinguish this from waiting on missing source data, operator
   pause or a crashed worker. Superseded receipts can contribute historical
   evidence only. Acknowledge a handoff after persisting the successor.
5. **Historical → reusable or pending review → current or withdrawn.** An
   unchanged complete proof may be re-attested without execution. A pending,
   failed or limited proof supplies no current credit. Append a superseding
   event and recompute all dependent views at one publication boundary. No
   change to earlier weights. A repeated publication has zero net credit.

For an entry with complete authenticated source of length `N`, let `k` be
its contiguous matches from ordinal zero and `h` the number of those pairs
outside its fixed prompt. Current eligibility requires a compatible selected
executable, verified source end, `k = N ≥ 20`, `h ≥ 1` and no contrary or
unresolved evidence. Count membership among distinct entries with at least
one eligible binding. A 19-term exact end is reportable. A 10-visible,
10-reserved exact source qualifies. Training weight is `h / (h + 80)`.
A new binding need not cause a new optimizer target if it teaches the same
entry and structure. Keep all distinct proofs discoverable.

## Storage and recovery boundaries

- Use immutable visible segments for shared reads and a separate verifier-only
  source pack or authenticated streaming reader. Record sizes and checksums
  before publishing manifests. An index is rebuildable. Source authentication
  cannot rely on the continued existence of an old mapping.
- Maintain batched append-only SQLite evidence, versioned current views and
  compact continuation segments. A single publisher commits receipts, active
  deltas, replay order, provenance and work acknowledgments together. On
  interruption recover referenced segments and ignore uncommitted tails.
  A disposable accelerator or execution cache cannot own the only copy of
  progress. Keep needed results until all consumers advance past them.
- Store ordinals and chunk proofs instead of embedding all indices in each
  key, worker frame, result and save. A proof authenticates the exact ordered
  input and execution for a single binding. Reconstruct audit
  reports from retained sources and sealed evidence. Stream long comparisons
  and archive rebuilds in bounded memory.
- Restore model, optimizer, random streams, policy version, data order,
  outstanding work, unpublished deltas, sampler and worker intent together.
  Rehydrate derived donor, parent, training, extension and monitoring views.
  Validate their roots against independently rebuilt projections before resume.
  Retain the prior complete generation until its successor is durable. Archive
  old source and execution references under the producing revision.

## Dependency changes

| Change | Reuse allowed | Invalidate or review |
| --- | --- | --- |
| Append-only source, proven identical prefix and split | Checked contiguous pairs with compatible limits and source identity proof | Prior end claim and admission until the extension completes |
| Corrected value, inserted position or earlier offset | Independently compatible executions, authenticated unchanged prefix before first difference | Affected claims from first change onward, later end/first-failure assertions |
| Prompt, split or parser meaning changed | Executions still valid for identical inputs | Visible groups, dependent evidence, ranks, use of new training data and any old split-dependent accounting |
| New rewrite rules or fitted constants | Original plus proof of an identical selected executable when independently established | Binding-specific selection, comparisons, changed executions and their memberships |
| Budget changed | Equivalent successful calls under proven compatible rules, otherwise replay | Lower-limit exhaustion, earlier incomplete status and budget-dependent comparisons |
| New catalog or policy epoch during work | Unchanged source and binding proofs after explicit validation | Stale leases cannot publish over the new epoch |
| Model or membership changed | Model-independent structural representation if unchanged | Learned caches on model change, postings, frequencies and current donors on membership change |

### Disqualified training rewrites

A comparing obligation can become a background audit exactly once. The
transition retains the same frozen request, ordered membership pages,
witnesses and sealed cursor. In that transaction each distinct original
gets its own evaluation obligation. Only the latter can publish evidence
for learning. Audit completion finalizes the selection record and can
withdraw affected evidence. Audit backlog is separate from outstanding
recipient verdicts. Both kinds of work are part of the recovery point.
