# Contract — Universal evaluation and publication

Proposed Rust/PyO3 worker boundary for FR-001–016, FR-021–024. Field groups
refer to the [data model](../data-model.md). The wire encoding can change
with profiling. The identities and transitions are normative.

## Inputs and results

| Message | Required information | Receiver obligation |
| --- | --- | --- |
| Evaluate | Proposal IDs and origin prompts, selected frozen binding, index snapshot, rules and policy epochs, current result references | Resolve exact reusable receipts, join identical pending work, register each origin. No hidden source access. |
| Advance | Work ID and lease epoch, manifest reference, active groups, execution requests, per-attempt limits and continuation | Validate ownership and receipt integrity. Run bounded native work. Return a complete result or a recoverable successor. |
| Visible delta | Origin scores, exclusions and witnesses by group, exact survivors, unknown groups, shared value references | Acknowledge every ID, including unavailable ones, by spans or explicit records. Keep visible-only parents independent of verification outcome. |
| Check | Frozen execution and visible result references, recipient IDs, authorized source descriptors, ordered and speculative work | Open the verifier-only view. Validate input and split. Merge compatible demands and advance each recipient independently. |
| Check delta | Source and execution receipts, observed ranges and outcomes, contiguous counters, outstanding requests, stop reason and lease | Reject stale input, gaps, counter overflow and conflicting identities. Persist progress before acknowledgment. |
| Publish | Expected epochs, evidence identity and lineage, new supporting bindings, withdrawals and successor references | Atomically append durable evidence, update projections and release consumed work. Return the committed sequence or the existing receipt on repeat. |

Treat a large delta as a stream of bounded frames with sequence, count,
checksum and end receipt. A frame size, watchdog, queue limit or cache budget
can restrict a slice only. Missing fragments or callback errors fail the handoff
and leave a recoverable owner. Do not drop a failed progress callback as
[the present binding can](../../../crates/oeis-core/src/binding.rs).
Keep transport expiry, execution fuel, memory exhaustion, source read errors
and interrupted leases distinguishable. Attach stage, work ID, attempt,
worker, last acknowledged cursor and traceback/error chain to failures.

## Visible evaluation

1. All proposal sources use the same coordinator after a successful fit.
   Validate the assignment and select a frozen executable under the rewrite
   policy. Resolve reusable work before requesting new calls. An existing
   per-recipient verdict covers only its exact claim. A repeated proposal with
   a different origin still requires its own visible score.
2. Evaluate every original visible position. Maintain the original scoring
   semantics for exact hits after a miss, bounded per-term numerical error and
   explicitly unknown outcomes. Share values with group filtering. An absent
   dictionary value or definitive invalid operation excludes only entries
   requiring that position. An omitted position imposes no requirement.
3. Filter every usable layout, including disjoint offsets. Account for short
   prompts, duplicate keys, distinct source ends and sparse original indices.
   A contradiction can end other-entry matching for that recipient. Otherwise
   check every visible pair before declaring an exact survivor. Terms outside
   its prompt are unavailable to this decision even if another prompt uses
   the same position.
4. After each slice, partition the snapshot into unavailable, excluded, exact
   survivors and unresolved IDs without overlaps or gaps. Preserve the cursor
   and accounting through spill and restart. Reuse a complete-group result
   only under the exact snapshot, selected binding and policy. Negative results
   cannot be inferred from limits or a partial traversal.

### Optional arithmetic exclusions

Require a separately reviewed allowlist of lowering and operation versions.
A proof must establish that **if this execution returns**, its exact integer
cannot equal a specified visible value. Record proof version, binding, position,
operation witnesses, modulus, residue, exact control inputs and any cycle
certificate. Replay the proof without relying on the producing optimizer.

For addition, subtraction and multiplication, reduction commutes with the
operation on integers. For a bounded loop, prove that its actual trip count
and every control dependency used by the abstraction are known, or return
unknown. Use induction over ordered stores, including initialization, nested
scope and final counter state. A cycle jump requires equal complete state,
unchanged transfer function, exact remaining iteration count and a verifiable
period. Never use equality of residues to decide integer equality, sign,
ordering, overflow, a branch condition or admission. Exclude unsupported
operations from the proof. Fall back on disagreement, resource pressure or
missing witnesses. Never synthesize a WASM result, classify a trap, replace
the origin score, or mark a verifier pair checked from a proof.

An independently reviewed proof may settle a visible rejection where the
bounded oracle only knows “unresolved”. Record that distinction explicitly.
Reproduce under the same proof policy with the independent checker. Require
agreement on all returns and all independently decidable visible matches.
If proof review cannot meet SC-001, leave the optimization out. Re-evaluate
all exclusions dependent on a revoked proof policy.

## Shared execution and full-source checking

- Within an uninterrupted evaluation, coalesce requests by exact frozen
  binding, guest, semantics, original index and budget. One owner executes
  per key. Memoize successes and deterministic failures until all consumers
  have advanced. Reuse across budgets conservatively, requiring a proof that
  identical deterministic execution and resource consumption are allowed
  under the requested limits. Same-budget equality is the starting rule.
  A failed smaller budget is no answer under a larger one. Report speculative
  calls, escalations and interrupted retries separately.
- Record a deterministic budget table by execution version, stage, consecutive
  prefix and attempt. Longer prefixes get access to higher tiers. Charge
  fuel per input. Coalesce requests for the same budget even across different
  prefix lengths. Never convert a failed speculative attempt to a final ordered
  failure. Stop escalation on a wrong value or definitive invalid operation.
- Authenticate the complete file and consistency of visible membership.
  Use indexed chunk receipts or a verified ordered stream. Check **every**
  published pair, including negative, pre-offset and noncontiguous indices.
  Only a genuine absence of a b-file permits limited main-entry reporting.
  A missing expected file, unparseable term, duplicate/conflicting position,
  truncation or stale digest leaves coverage unresolved.
- For each shared index compare the integer separately to every requesting
  recipient's expected value. Advance by source ordinal. Record sparse outcomes
  separately, consume them once contiguous and stop requesting beyond a known
  failure. Find the earliest failure by filling preceding gaps. A verified
  short source ends alone. Stop execution when no unresolved recipient or
  required origin needs another value.
- Example with prompts for A, B and C at overlapping indices. A fails at
  position 2 and later hits at 5. B omits 2 and ends after its twentieth pair.
  C requires 2 with the returned value and has more published pairs. Keep A's
  hit at 5. A shared value at 5 may satisfy B and C for the identical binding.
  Publish B once it reaches authenticated end. An early counterexample at C's
  ordinal 70 prevents admission. If ordinal 31 then fails, report 31 as first
  failure and keep the observation at 70 distinct. Ordinals here start at zero.

## Fairness and visibility

Reserve service in a rotating work-conserving scheduler for fresh evaluations,
unfinished groups and expensive checks. Age deferred work across yields. Bound
per-worker resources, pending bytes and admitted work. Redirect capacity to
draining before accepting more programs. Store compact obligations for every
affected member, including coalesced recipients and in-flight references.
A full store pauses intake while keeping the previous complete state. Never
return a partial set as success. Verify finite drains after capacity recovers.
An exhausted policy or missing source remains accounted for without busy retry.
Give enabled maintenance background service under operator controls.

Keep qualification-only reads, sparse counterexamples, timing and cache state
out of proposal choice. For fixed proposals, visible snapshot, donor membership,
model and RNG, changing hidden terms must preserve visible decisions. Enforce
separate projections, stable visible ordering and deterministic commit
tie-breaking. Real training can subsequently change through newly verified
membership and optimizer updates.

## Simplification and learning

In ordinary operation qualify the selected program. For changed bindings with
visible hits and both re-simplification operations, compare the full origin and
recipient windows before accepting the replacement. During training, an
observed loss, disagreement, inconclusive witness or source without a
verified end disqualifies the replacement. An unfinished slice alone does
not. Commit the original successors and the remaining audit cursor together.
The original re-enters universal matching, even if an earlier visible result
was delivered. A hidden veto cannot change visible feedback. Continue the
same comparison windows in background slices under the same ownership,
retry and evidence rules. These slices can report and revoke but cannot
select, qualify, generate feedback or issue another fallback. Rule tests
and maintenance must finish their windows before returning.
A pure training miss checks visible demands
only unless full origin testing is requested. Include probes excluding other
recipients even on a cached survivor set. Mark unchecked original pairs explicitly.
During rule validation compare every changed pair at every
published input in the full comparison window with identical execution rules
and limits, even where ordinary qualification would already stop. Cover every
applicable binding/recipient, plus supplemental probes recorded separately.
Never use hidden outcomes to select edits or templates. Reject changed values,
changed invalid behavior and lost returns. Dual exhaustion or uncompleted
comparison is inconclusive. Keep the original on rejection or inconclusive
evidence. Record a recovered return only when observed. A fallback changing
the selected executable invalidates dependent visible results and re-enters
universal evaluation under that executable. Store counts and the first witness
for each kind of difference, recovery or simultaneous exhaustion, even in mixed
windows. Attribute participation separately for training and maintenance. Only
reproduced numerical or invalid-operation changes revoke other uses of a rule.
A fuel loss rejects the affected selection and leaves the wider cost decision
to the maintainer. Recheck any proof relying on a
binding after refit.

One transaction records the distinct verdict and links all contributing
proposals. First entry, first current admission, restoration, alternative,
improvement, repeat and withdrawal are distinct events. An additional binding
for an already eligible structure cannot multiply credit. Make every eligible
recipient available to training. Use a stable sampler snapshot and revalidate
it before applying an update. Record actual consumption only on successful
optimizer commit. Include the membership epoch and RNG in recovery. No
retroactive model edits.

### Active reservations and repair

Reserve each active owner's full charge, including shared references and
exceptional positions. Count durable objects once in total storage.
A parked check keeps its original identity, pins and evidence in the
same database. Release its working reservation atomically at suspension.
An inactive maintenance request cannot consume a training seat. Preserve
the explicit full-volume stop.

After an operator requests repair, remember the publisher tick and
the authorized tier. Re-admit at most one waiting owner per claim under
the same active budget. A new failure gets a later tick. Resume the saved
pass after interruption without automatically revisiting any such failure.
A full queue can still serve earlier claims. During saturation, offset
the most recent intake by retiring work or allow fresh work after a
round of claims proportional to the active queue. Keep class reservations.
