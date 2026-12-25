# Discovery state, evidence and learning history

**Scope** These are logical records. Reuse the current [work tables](../../src/oeis_learn/obligations.py),
[publication schema](../../src/oeis_learn/compact.py) and [save format](../../src/oeis_learn/state.py).
Only the successful-step history and its integrity metadata require new
durable fields in this design. Additional scheduling indexes are derived.
Names in `Entity.field` form identify the facts referenced by [tasks](tasks.md).
They group related values without prescribing new columns or wire formats.

## Identities and lifetimes

| Record | Identity and fields | Invariant |
| --- | --- | --- |
| Study | `Study.inputs` pins the catalog snapshot, policy epoch, settings and run identity. `Study.membership` and `Study.save` identify the membership and committed save generations. | The two generations have different meanings. A change of save cannot grant support. |
| Writer | `Writer.lock` is exclusive to the study. `Writer.incarnation` identifies the fresh process. `Writer.sequence` tracks the next event and last delivered effect. `Writer.permit` tracks authorization to update. | The incarnation never comes from checkpointed random streams. Reopening the same save cannot revive a lease. |
| Proposal | `Proposal.origin` preserves run, cursor, entry, source, generating version, draw and retry references. `Proposal.binding` records structure, fitted assignment, original and selected executable, rule evidence and parents. | Keep every origin even when evaluations coalesce. Retain historical proposal order. |
| Evaluation | `Evaluation.key` binds the canonical binding, source snapshot, execution rules, split and policy identity. | Many proposals can share one evaluation. Preserve the existing byte-derived IDs, including versioned blobs. |
| Source | `Source.identity` includes entry, revision and authenticated file. `Source.split` fixes the prompt and reserved tail. `Source.pairs` preserves complete ordered signed positions and source-end status. | The search projection contains only permitted visible data. Qualification uses exact integers without narrowing. |
| Arithmetic observation | `Observation.key` includes frozen executable and binding, exact signed index, execution rules and all applicable limits. `Observation.outcome` records the return or failure. | One return or classified failure per key during uninterrupted work. Share across applicable sources. A different allowance is a new key. |
| Recipient verdict | `Verdict.claim` links evaluation and entry, pinned source and split, originating proposal and evidence digest. `Verdict.result` records consecutive and held-out lengths, failure and reason, eligibility and weight. | At most one current definitive result per claim. Duplicate observations and alternative proposals cannot create additional credit. |

## Work and reservations

One fitted evaluation can have many outstanding portions.

- `Work.identity` includes the work ID, execution key, class and frozen versions.
  `Work.progress` contains half-open recipient spans, cursor, partial pages
  and per-entry gaps. `Work.manifest` preserves ordered pin references,
  including repetitions.
- `Work.lease` records birth and waiting ticks, attempt, epoch and owner.
  `Work.limits` distinguishes slice allowance from execution allowance.
  `Work.state` and the associated reason follow the transitions below.
- `Fit.resume` retains the source, stage, cursor, deadline outcome and
  retry position of an interrupted fit. Slots and processes are transient.

| From | Event | To and effect |
| --- | --- | --- |
| No outstanding owner | Admit a new demand | Ready with reservations, or join an existing demand and retain its new origin |
| Ready | Claim | Leased to one worker and attempt, exclusive by execution key |
| Leased | Valid incomplete reply | Publish settled recipients and return the remainder to ready with updated progress, or park blocked portions |
| Leased | Loss, timeout or restore | Interrupt the old attempt, retain committed progress and reissue only unfinished work under fresh identity |
| Ready or leased | Requires intervention | Parked with reason, next action, pins and no active charge |
| Parked | Eligible explicit repair with space | Ready once under that pass and its approved allowance |
| Outstanding | Completion or authorized cancellation | Remove the obligation and release exactly its reservations. Preserve terminal evidence and other subscribers |

An evaluation may split into several successor obligations in the same
transaction. Conserve recipient identity through splits. A fallback and its
audit track different duties even if both mention the same entry. Canceling
a review removes its subscription only. Record retirements, cancellations,
splits, reactivations and prior verdict reuse separately.

- Charge each active owner its full working set in `Load.active`. Count distinct
  durable object bytes once in `Load.stored`. Reference counts in `Load.pins`
  must match manifest multiplicity. Pinned data outlives cache eviction.
  Reconstruct counts, pages, outstanding recipients and ready order at recovery.
- `Clock.position` records committed ticks and class turn. `Repair.pass` fixes
  the original cutoff, visit cursor and extra tiers. `Review.scope` pins input
  digest, enrollment and four source watermarks. `Review.cursor` retains
  traversal position and in-group offset.
  Keep suspended work outside runnable capacity.
- For compatible snapshots, the change in `Flow.outstanding` equals admissions
  minus retirements. The change in `Flow.parked` equals suspensions minus
  reactivations minus cancellations while parked. Count remaining recipients
  separately from both balances.

## Evidence and publication

`Assignment.identity` identifies writer and worker incarnations, request and
member, work and execution key, frozen versions, attempt, epoch, cursor and
allowed work. `Result.assignment` echoes that identity. `Result.fragments`
contains progress, ordered fragments, final count, byte length and digest.
A prepared result is immutable, uncommitted and disposable. Only
[acceptance](contracts/coordination.md) can advance state.

1. Classify `Evidence.partition` into unavailable, excluded, exact survivors
   and unresolved across the full visible population. Keep the origin’s
   score in `Evidence.visible` at every visible position, including hits
   after misses. A missing position imposes no requirement on another entry.
2. For each survivor, `Evidence.coverage` distinguishes contiguous matches,
   sparse observations and the earliest known counterexample. A later
   mismatch rules out full agreement but remains provisional as the first
   failure until all earlier pairs are settled. A verified end requires authenticated coverage of the
   whole source. Neither an interrupted attempt nor a main-entry-only result
   can establish it.
3. Keep wrong values, invalid operations, resource effects, source faults
   and interruptions distinct. `Evidence.comparison` records the selected
   and original programs, comparison coverage, unchecked positions, reused
   observations and veto witnesses. Keep any mandatory audit linked across recovery.
4. Commit `Publication.effects` for evidence, ownership, usage projections,
   obligations and deliveries together. Exact repeats retain their lineage. Quarantine
   inconsistent receipts, preserve the dispute and withdraw affected trust
   under current policy. Use `Publication.events` to distinguish first
   historical and current gains, improvements, alternatives, repeats,
   withdrawal and reinstatement.

## Learning and handoff

- `Support.proof` joins a verdict to one entry and structure. Require a complete
  authenticated b-file, at least 20 consecutive matching pairs including
  at least one held-out pair, and no live veto. `Support.weight` is `h / (h + 80)`
  for held-out count `h`. A donor needs the same proof. Visible-only edit
  parents have a separate index and earn no verified credit.
- `Representative.verdict` is one active support per entry and structure. Preserve
  [the visible ordering](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/compact.py#L68) by assignment,
  rules, visible policy and binding. Set `Representative.origin` to the first
  surviving linked proposal under existing insertion order. Replacing it
  can change lineage even if the membership generation stays constant.
- `Delivery.change` carries an ordered visible change, membership refresh
  or withdrawal with `Delivery.cursor`. Acknowledgment advances the consumed prefix.
  Save outstanding deliveries with the matching learner view. Rebuild
  ordered projections from the accepted source on a gap.
- `Draw.size` is the intended size in FIFO order. `Draw.sample` records the
  generation, chosen support references, draw boundaries, order, model
  version and advanced learning RNG. A canceled sample remains sampled.
  In-flight batches must settle or be discarded before a clean save.
- `Update.state` goes from sampled to rejected or exclusively permitted, then
  to confirmed unused, successfully recorded, or uncertain. Only success
  advances step, version and applied counts. An uncertain update prevents
  saving and requires restoration of a complete pair.

### Successful-step history

Keep `learning_use`, `learning_entries` and `learning_state` authoritative
for their current aggregates. Add a versioned extension on the private
working copy at a clean boundary. Record its initial step, version and
aggregate baseline. Never backfill unknown historical first uses.

| New logical record | Content and bounds |
| --- | --- |
| Support reference | `SupportRef.id` is a stable explicit integer key. `SupportRef.identity` holds immutable verdict and supporting proposal IDs and exact weight bits. Resolve entry, structure, source and binding through the existing immutable records. Deduplicate on all identity fields. |
| Step | `Step.number` is unique. `Step.context` identifies consumed and produced versions, snapshot, epoch and membership generation. `Step.draws` holds draw lengths and packed ordered support keys. Keep repeated keys. Bound expansion by the configured batch size. |
| Coverage marker | `Coverage.range` holds the format, baseline, first and last covered steps and counts. Seal it with `Coverage.digest`, the ordered digest, in work metadata. Include the marker in the paired manifest outside the strict configuration. |

Write the step with the usage and version change. Require contiguous covered
steps, consistent transitions, valid support references and exact multiplicity.
Reconcile usage changes from the baseline and validate the digest on restore.
Keep independent historical roots reproducible. A missing or malformed
extension for a covered generation is corruption. A pre-extension save
explicitly reports aggregate-only history. Use a bounded offline step lookup
on a verified copy. Compare physical growth including backups per million
steps before accepting the representation.

## Recovery point and measurement

`Recovery.pair` binds work and model digests, generation, parent, settings,
roots and source identities. `Recovery.state` includes model, optimizer, RNG
streams, catalog order, outstanding pages, fit queues, eligibility, pending
draws, review and repair progress. A prepared file becomes a recovery point only
through the [durable commit protocol](contracts/learner-recovery.md).
Transient threads, devices, descriptors, sockets and permits never survive.

`Interval.identity` records revision, build, input and configuration digests,
starting generation, workload, attempt and host. `Interval.window` fixes clock
ranges and counter baselines. `Interval.observations` includes raw start and
end counts, ordered phase timings, resource use, final roots, censoring, stop
reason and missing fields. A restart or counter reset creates a new interval.
See [measurement rules](contracts/validation.md).
