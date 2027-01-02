# Persistent qualification model

[Plan](plan.md) · [Verification contract](contracts/qualification.md) · [Operator contract](contracts/operations.md)

This is the proposed logical model. Extend current publication and work
records where they already express a fact. The same native writer owns
work, evidence, attribution and learning. Workers receive immutable inputs
and submit bounded deltas.

## Identities and cardinalities

| Record | Key and required fields | Dependencies and validity |
| --- | --- | --- |
| Admission and occurrence | Run and ordered cursor, canonical request receipt, model and policy versions, proposal source, ordered prompt and visible split, edit ancestry and retry position, fit outcome and assignment | Redelivery compares exact inputs and receipt. A distinct attempt has a distinct occurrence even for identical bytes. Preserve existing failed-fit receipts. Only a successful fit selects a binding. |
| Frozen computation | Canonical selected program with exact constants, emitted WASM, guest, ABI and execution rules including base limits | Reuse the existing framed identity and check canonical bytes on a digest hit. Different negative-index behavior, bindings, guests or incompatible limits never collide by design. |
| Evaluation | Computation, pinned catalog and visible projection, split and compatible verification policy, current revision, screen reference, pending totals and dependency stamp | Many occurrences may attach. One live record per exact key. Keep policy transitions explicit. A compatible subclaim may be imported only through validated evidence. |
| Occurrence link | Occurrence, evaluation, link kind, rewrite disposition, pending origin and delivery masks, supplier scope and attribution sequence | Ordinary links apply to the evaluation. Preserve restricted imported `attested_links` and converted skip masks. Multiple origins can require different scores and comparison duties. |
| Screen certificate | Evaluation, input manifest and partition version, covered ranges and exclusions, exact survivor page roots, unavailable and unresolved spans, aggregate counts, seal | Disjoint classifications cover the visible universe. Reuse complete results including empty only with verified dependencies. Retain the missing set until resolved. |
| Comparison | Original, proposed and selected bindings, fitted preconditions, rule versions and ordered trace, obligation scope, window sources, budgets, status and evidence references | Separate from the selected program's qualification. Preserve detached duties and explicit misses. A direct link cannot release another occurrence's gate. |
| Recipient | Evaluation, entry, original source receipt and split, claim revision, policy, state, consecutive count, held-out count, next ordinal, coverage and sparse receipts, grant cursor, first failure or unresolved reason | One current claim for the compatible key. Each reopening appends a revision referencing its predecessor. Independent source ends, even for equal prompts. |
| Grant and attempt | Claim, ordinal, signed index, authorized absolute limit, policy and reason, support snapshot and prefix, actual limit and outcome if called, used fuel, next allowed action | A grant is authority. A physical execution has a distinct invocation ID. Other recipients may reference its compatible answer. Interrupted calls retain their actual cost when known. |
| Verdict and support | Existing audit identity, evaluation and claim revision, source proof, outcome, counts, weight, supplier and dependency references, membership event and generation | One independently verifiable outcome per revision. Preserve failed and partial records. Eligible support is revocable. Multiple independent suppliers can sustain it. |
| Service and delivery | Work ID, class, recipient/page cursor, byte charge, immutable request revision, birth, last service, next turn, lease epoch, worker incarnation, attempt, ordered output ID and acknowledgment | Exactly one current owner for each outstanding obligation. One executing lease per frozen execution at a time initially. Joins and result fan-out can proceed separately. |
| Learner and allocation | Settings epoch, proposal policy and independent stream states, novelty and fit debt, demand, ordered pending draws, exact support IDs, versions, examples, weights and successful update receipt | Preserve candidate order and per-step state. Track first offer/use per support and last successful use per entry with active time and step. Mark missing historical timestamps unknown. |
| Recovery and transition | Source generation, manifests and roots, old and new schema and policy IDs, chunk ranges and seals, old-to-new ownership map, totals and conflicts, durable completion marker | Bind to both retained recovery points, catalog and exact input. A staged store has no authority over the live run. |

## Field constraints

The following logical fields group the columns and validity rules above.
Use them as stable review references across the native and Python boundaries.

| Field | Invariant |
| --- | --- |
| `Occurrence.cursor` | Unique ordered run position and exact request receipt, including failed fits and retries |
| `Occurrence.lineage` | Immutable model, policy, source, ancestry, visible origin, subset and assignment |
| `Computation.binding` | Exact canonical executable identity and limits, with byte comparison on digest matches |
| `Evaluation.key` | One compatible owner per computation, catalog, projection, split and policy |
| `Evaluation.revision` | Monotone linked revisions, dependency stamps and reconciled pending counts |
| `Link.scope` | Exact origin, attribution, supplier permission, comparison and delivery masks per occurrence |
| `Screen.partition` | Sealed disjoint exhaustive coverage and layout version, including empty, missing and unresolved cases |
| `Comparison.disposition` | Exact original, proposed, selected, rule and comparison receipts. Preserve detached obligations |
| `Recipient.coverage` | Entry-specific source, split, revision, signed positions, consecutive progress, gaps, end and earliest ordered failure |
| `Grant.limit` | Checked absolute authority tied to recipient, prefix, ordinal, policy, support snapshot and reason |
| `Attempt.outcome` | Unique invocation, signed input, actual limit, result, measured or unknown spend, interruption and next action |
| `Probe.observation` | Recipient-specific sparse witness with authority, invocation reference, ordered gap debt and earliest possible bound |
| `Verdict.support` | Revocable eligible proof per revision, independent suppliers, weight, attribution and membership history |
| `Lease.token` | Unique owner, request revision, epoch, worker incarnation, attempt and reservation. Reject stale completion |
| `Delivery.order` | Stable output cursor and idempotent acknowledgment with predecessor and capacity charges |
| `Priority.history` | Best compatible independent prior prefix, known extent, contributor and revision. Exclude self, distinguish absence, unknown and zero |
| `Priority.promise` | Current confirmed depth, relative progress, plausible improvement and support at decision time. Verification only |
| `Service.rotation` | Durable class, recipient/page, birth, wait order, last service, effort charges and next turn. Preserve aging through interruption |
| `Service.interval` | Unique invocation or slice in a clock domain with beneficiaries and measured or unknown costs. Persist scheduling inputs and aggregates, keep raw detail opt-in |
| `Learning.receipt` | Eligible support, ordered demand, model, step, verified use, cohort and time. Only successful updates count |
| `Capacity.reservation` | Atomic owner, link, byte, prepared head, solver debt, delivery and successor charges bounded by available capacity |
| `Worker.capacity` | Pool, incarnation, fixed or automatic policy, total budget, protected minimum and effective movement boundary |
| `Allocation.streams` | Versioned independent streams, parent availability, bootstrap position, edits, legal fallback and fit decisions |
| `Transition.roots` | Exact source and both recovery roots, catalog, versions, chunk seals, ownership map, conservation and completion marker |

Index the two best valid independent contributors per entry with a
repairable ordered backing index to exclude the current binding. Collapse
its aliases and revisions. Refresh on invalidation or reclassification.
Use a versioned comparable prior at dispatch. Never infer a poor prior
from a sample or missing history. Read extent only inside verification.
Record the priority inputs, active charge and stable tie break at the
scheduling boundary. Rebuild and compare indexes against authoritative
claims on recovery. Keep transient per-event profiling out of that proof.

### Why an evaluation can stay small

A new occurrence adds its own receipt and link. A screen stores the
projection identity and complete partition proof with page references.
Represent the excluded complement by authenticated completed traversal
plus exceptions. The survivor set, unresolved spans and unavailable
partitions must be exact. A count or a zero-length result alone cannot
prove traversal. A digest hit with different bytes is a conflict. Preserve the existing
`evaluation_identity` and immutable policy bytes for legacy results.
For new work separate the stable proof policy from occurrence-specific
comparison modes and the dynamic grant schedule. Resolve qualifying claims
by their actual authorization and evidence. A new mode alone must not
force a duplicate sweep of the same compatible binding.

Use the existing evaluation and verdict indexes for point lookups.
Reference immutable bound objects once. Keep a compact terminal screen
summary per reusable evaluation, including an empty result. Evict decoded
layouts, page payloads reproducible from evidence, and accelerators by byte
budget. Rebuilding an index must preserve the sealed answer and cannot
require rescreening a known settled evaluation on each occurrence.
If integrity fails, surface a blocker or re-establish missing authority.
Record marginal growth for unique empty fits. Avoid permanent per-entry
miss rows, a proposal × recipient product and deduplication by lossy filters.

Reuse `fitted_evaluations` and `evaluation_sizes`. A newly attached
ordinary proposal contributes the existing verdict multiplicity to repeat
accounting. A new verdict accounts for the attached ordinary proposals.
Derive those counts in the publisher under one revision, excluding
restricted re-attestations. Keep independent grants and evidence references
for unresolved recipients. Compact completed equal-grant runs and retain
exact exceptions plus aggregate service histograms. A per-call profiler
event has no place in the permanent record.

Index pending work by class and turn, evaluation and recipient revision,
lease owner, visible delivery sequence and changed dependencies. Map
source, rule and trust revisions back to affected claims. Keep exact
ready counts and owner byte charges transactionally, including reservations
for outputs and successors. Verify against an independent scan at recovery
and in tests. Only affected heads change when support changes. Query
receipts and winning suppliers via publication, without walking prior
generations or opening Parquet shards per fit.

## Transitions and consistency

### Admission and delivery

1. An opportunity becomes a versioned proposal, a fitting obligation and
   then a terminal fit receipt or a recoverable solver request. Reserve
   downstream capacity before admission. Persist queued work and randomness.
2. At fit completion resolve rewrite conditions and the selected binding.
   In one transaction validate the occurrence, attach to or create the
   evaluation, reserve visible delivery and enqueue missing work or reference
   sealed evidence. Revalidate prepared inputs after source or trust changes.
3. A worker owns a fixed slice of input and a revision token. A join never
   mutates the in-flight request. While it runs, append new links behind
   a durable delivery cursor. The publisher resolves them against the
   committed revision. Joining on either side of commit yields the same effects.
4. Revalidate the lease, source and rule dependencies, evidence and claim
   revision. Atomically publish proof, membership and supplier events,
   remaining work, counters and ordered output references. Acknowledge only
   after commit. Replay the same receipt harmlessly. Reject an old lease
   or a conflicting frame without accepting its metrics as useful work.
5. Deliver each origin's complete score in order. A new occurrence can
   still change visible edit candidates. Reproduce prior winner ordering,
   bounded ties, replacement after eviction and cross-target parent effects.
   Apply compact multiplicity accounting only where equivalence is tested.
   Emit any real changed effects once. A duplicate delivery changes nothing.

### Claim and grant

- A screen moves from unseen to partial to sealed. A sealed screen can
  still list blocked recipients. A complete empty result has no gaps.
  A repaired layout reopens affected coverage only.
- A recipient moves from waiting to leased, then advances, yields, parks,
  or settles. Preserve oldest birth across merges and waiting turn across
  interruptions. Rotate after service. Reissue on expired ownership with
  a new epoch. A deterministic exhaustion waits for new authority.
- A probe adds a sparse observation. Fold only compatible observations
  adjoining the verified prefix. A later failure bounds future demand.
  Retain any intervening gaps until an ordered conclusion is possible.
- Encode consecutive ordinals sharing identical grant metadata as ranges
  with exact exceptions. Keep actual attempt histories addressable by
  ordinal and limit. Reuse a lower-limit definitive answer only under a
  validated monotonic fuel contract with all other rules equal. Otherwise
  require an exact limit. Never promote an exhaustion or infer a lower
  outcome from an expensive success.
- Verification, visible scoring, comparison, extra predictions and repair
  have separate purposes. Share authorized execution answers, never their
  proof status. A screen retry can resolve an input at higher fuel while the
  saved origin score retains the base-budget observation.

### Support, invalidation and learning

A complete claim can become eligible under the [qualification rules](contracts/qualification.md).
Maintain the existing winner order, first historical and first current
events, improvements, restorations and withdrawals. A newly attached
occurrence receives provenance and repeat accounting. It cannot backdate
a first solve, create a draw, or reinstate withdrawn evidence. Reopening
adds an explicit revision to the existing entry/evaluation mapping.
Superseded verdicts and source stamps remain available to historical readers.

On source conflict or rewrite quarantine, invalidate the affected edges,
cancel stale leases and re-evaluate independent surviving suppliers in one
publication boundary. Fence affected pending draws. Revalidate exact
support immediately before an optimizer update. Record use on successful
`finish_update` only. An uncertain update follows the existing recovery
protocol. Never replay an optimizer change by guessing from the queue.

### Format and ownership

Retain the existing [historical minimum](../010-reduce-discovery-storage/contracts/retention.md).
Current continuation witnesses cover kinds 1–8 plus a schema witness,
with `user_version = 0x4f45_0001`. Verify them before conversion. Add a
new explicit schema identity and witnesses for evaluation links, screen
roots, claims, grants, counters, lease and delivery positions, fit debt,
policy transitions and learning state. Cover all new fields in checkpoint
roots, immutable selection, replay and tamper tests. Maintain old readers
for historical evidence and conversion. Write a single current format.

Seal the new configuration and append its activation boundary alongside
the original `replay_inputs`. Validate each generation and outstanding
request under its recorded configuration. Exact old configuration checks
remain in force. Move to a new grant or allocation policy through a recorded
transition, never by interpreting a missing flag as permission. Pin referenced
objects until evidence, work, both recovery generations, review, rollback
and replay requirements have been satisfied.
