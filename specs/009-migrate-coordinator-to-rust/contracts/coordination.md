# Coordinator and worker contract

Applies to training, drain, repair and maintenance. Preserve the
[evaluation contract](../../008-expand-program-discovery/contracts/evaluation.md)
and [operating controls](../../008-expand-program-discovery/contracts/operations.md).
Names below describe internal operations. They introduce no service or public
transport API.

## One order of effects

The Rust coordinator owns the live ledger, work queues, retained discovery
state, supervisor integration and publication. Only it can grant a lease or
commit a change. Give each external event a sequence in the writer incarnation
at the existing observation boundary. Preserve the poll group and member
order. Record the ordered inputs and decision boundaries in private replay.

| Input | Required observation | Result |
| --- | --- | --- |
| Proposal batch | Generation and model version used, origin, cursor, retry and policy, visible inputs only | Idempotent admission by run and cursor. A changed payload at that cursor is a conflict. |
| Worker poll | Complete prefix in existing slot and member order, including failures | Ordered fit transitions and adjacent groups of successful evaluation replies |
| Operator request | Identity, current allowed mode, issue order, pinned review scope | Acknowledged once applied or rejected with reason. A cancel cannot be hidden by eager refill. |
| Model decision | Accepted publication prefix, page and draw boundaries, view and version | Ordered effects and a bounded batch as defined in [learner handoff](learner-recovery.md) |
| Save or stop | Settled permit, known delivery prefix and committed queue positions | Quiescent cut or explicit failure. No late publication into the frozen pair. |

Use one synchronous event reducer for replay and initial integration. For
overlap, drive the same reducer on one owner thread. The I/O thread drains
sockets, observes deadlines and reports completion without Python or SQLite.
It never commits. Reserve queue bytes before taking ownership, limit pending
members per seat and bound outstanding prepared results. Apply backpressure
to dispatch before saturating receive capacity. Keep stop, worker exit,
permit completion and cancellation independently deliverable. Never wait for
a model callback while holding a database transaction, worker lock or GIL.

## Worker delivery

1. Preserve the existing [local socket framing](../../../src/oeis_learn/native_workers.py)
   and [native transport](../../../crates/oeis-core/src/workers/transport.rs).
   Version 1 uses a 22-byte big-endian header (version, kind, token,
   timestamp, length), maximum 64 MiB per frame. Request, optional receive,
   start, metrics and completion use kinds 0, 4, 1, 3 and 2. Transport
   expiry and closure are supervisor observations. An evaluation advance
   lives inside a reply.
2. Bind each request to the current writer incarnation, process incarnation,
   token and ordered member map. Validate stage, worker, work ID, execution
   key, frozen program and binding, source and split, policies, epoch, attempt,
   cursor, allowance and ordered references. Keep an opaque nonce independent
   of model and search RNGs. A replayed checkpoint can reuse its old ticks.
   Replacing a worker invalidates its whole transport identity.
3. Retain `advance/v1` identity, ordered chunks up to 1 MiB, byte and
   fragment counts, rolling digest and explicit end. Preserve the large
   reply route through a coordinator-issued private file with checked
   length, digest and exact end of file. Bound decoded expansion, array
   counts and cumulative staged bytes against the issued work. Clean up on
   rejection, lost worker, abort and restore. Never accept a path chosen
   by the reply.
4. For the compact comparison, version the inner payload explicitly. Use
   fixed-width network-order lengths and identifiers, checked byte strings
   for exact values, ordered references and unchanged opaque durable blobs.
   Reject overflow, truncation, unknown tags, repeated or reordered members
   and trailing bytes before interpreting a result. Test crossed versions.
   Keep one selected inner format in production. No transport experiment
   rewrites `obligation/v1`, proposal identities or old pins.
5. Keep the existing 300-second transport watchdog separate from started
   work. The configured solver deadline defaults to five seconds from job
   start. Use completion stamps and drain complete
   buffered messages before classifying an exit or timeout. Reap and replace
   the worker, keeping the verified prefix. Only interrupted or unsent
   members become eligible for reissue. Treat a solver timeout, malformed
   reply, input error, worker loss and resource limit separately.

## Acceptance and refill

1. **Prepare** immutable fragments off the writer transaction. Validate
   binding and source identities, cursor bounds, ordinals, coverage,
   exact values, stop reason, allowance, complete recipient partition and
   provenance. Derive the validated verdict and digest once. Check every
   successor and every referenced page. A checksum alone cannot establish
   a correct result.
2. **Order** adjacent successes as in [Run.accept_results](../../../src/oeis_learn/run.py#L780).
   Preserve fit, failure, operator, learner and save boundaries. Preserve
   fast-only capacity decisions, solver escalation and the single seeded
   proper-subset retry. Do not delay a complete group waiting for more
   workers. An invalid member separates groups.
3. **Commit** with one outer transaction. Recheck owner, epoch, attempt,
   cursor, limits, policy and source, live pins, conflicts and current
   subscriptions against the affected rows, including prior effects in
   this group. Update evidence, proposal links, support and withdrawals,
   pending deliveries, review and repair positions, counts, claims, pins
   and capacity together. Preserve foreign keys, recursive triggers,
   existing storage classes and rollback on every error. No implicit commits
   in helpers.
4. **Refill** in this transaction only for an all-evaluation poll with no
   pending fit, due operator service, finish, drain or ordering barrier.
   Respect the current limit of eight leases per idle check seat less
   already queued work. An active maintenance queue disables this refill
   and reduces normal claims to one per idle seat. Send only after commit. A failed send interrupts only unsent
   claims. If a commit fails, expose no delta or dispatch. Reconcile from
   the committed prefix before retrying. An uncertain commit requires
   recovery before new effects.
5. **Deliver** only committed changes. Synchronize derived indexes after
   commit. On a projection error stop exposure and rebuild. A duplicate
   completion has no second effect. A stale reply cannot release its
   replacement. Isolate contradictory evidence with a reason and preserve
   the last trusted state. Validate a conflicting live claim under current
   withdrawal policy. Never promote a damaged reply to negative evidence.

Group rollback must preserve valid independent siblings. Resolve the first
invalid member at its position, replay valid uncommitted portions in order,
and contain the failed claim. A global storage failure pauses the whole
writer. Keep the previous recovery point intact.

## Evaluation and progress

Every successful fit enters universal matching even if it misses the origin.
Score all origin positions, including later hits. Evaluate every applicable
visible layout. Preserve exact signed inputs, independent recipient cursors
and verified ends. One short recipient may publish while a sibling continues.
Use the existing single-execution lease, shared arithmetic pins and coordinated
worker cache fill. Publish computed observations before releasing the key.
Keep required pins across eviction, continuation, sharing and restart.
Verdict reuse requires the same entry, authenticated source, split and policy
as well as the arithmetic identity. A probe after a gap cannot fill it.

Independently qualify the selected binding. A changed binding with visible
hits needs the full origin and recipient comparison windows. A pure training
miss keeps the current visible-only comparison unless full testing is
requested. Rule tests and re-simplification finish their complete windows.
An unfinished slice remains pending. Reject disagreement, loss of a return
or inconclusive final evidence. At a decisive veto, re-enter universal
evaluation with the original and commit the remaining audit at the same
time. Preserve already delivered visible feedback independently of hidden
vetoes.

Continue mandatory audits with maintenance off. An audit can record and
revoke within its scope. It cannot qualify, generate feedback or issue
another fallback. Only reproduced numerical or invalid-operation differences
revoke other uses of a rule. Record fuel losses and recoveries separately.
Use the existing rule rollback and affected-discovery review procedure.

## Scheduling under pressure

- Preserve the [class rotation](../../../crates/oeis-core/src/workers/scheduler.rs)
  across fresh, group, check, rare, maintenance and oldest work. Fall back to
  oldest ready by waiting tick and ID. Respect older check siblings for the
  same executable. Persist the turn with the claim. Any retained ready index
  must agree with ledger selection after every invalidation and restore.
- Keep the existing 4,096-owner and 256 MiB active defaults and reserve
  successor headroom at the 75% byte watermark. Keep the 128 MiB execution
  store target advisory. Preserve fit backlog and fresh-lane pacing,
  fixed counts and automatic sizing. Track active and parked owners
  separately. Measure time to first service and maximum
  gap in service for every runnable class. Do not use study duration or an
  expected throughput as a scheduler cutoff.
- Compare the current 256-unit slice with smaller and larger fixed slices
  and deterministic adaptation on long continuations. Consider doubling
  after full progress within the byte budget and halving after pressure,
  bounded by the tested fixed range and existing remaining work. Keep
  failure shrinkage and persisted slice limits authoritative. Compare
  service time, cancellation, fairness and replay cost. Slicing changes
  neither fuel nor the required source end.
- Preserve the failed-handoff rule of reducing the slice down to one and
  parking on repeated failure there. A full execution store parks immediately.
  On actual database exhaustion roll back, stop intake and name the storage
  requiring space. Retry only on confirmed capacity or operator action.
- Freeze repair cutoff, visit cursor and extra fuel tiers. Admit at most
  one eligible parked owner per refill. A new suspension waits for a later
  pass. Resume an interrupted review at its frozen membership and fan-out
  position, recheck identity and honor cancellation without losing shared
  work. Drain stops new pages, settles finite recoverable work, saves and
  names all remaining blockers.
