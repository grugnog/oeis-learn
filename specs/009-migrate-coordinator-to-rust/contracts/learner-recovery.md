# Learner exchange and recovery contract

## Batched in-process interface

Expose one opaque PyO3 session owned by the run. Rust receives owned
values or scoped immutable buffers. No Python object, SQLite pointer or
device tensor escapes to another thread. Release the GIL while waiting,
performing I/O or advancing native work. The native owner never calls
back into Python. A synchronous and a threaded implementation must accept
the same ordered input stream.

| Operation | Caller supplies | Owner returns or enforces |
| --- | --- | --- |
| Open | State, catalog, requested settings and mode | Exclusive writer or read-only selection, verified generation, effective settings and rejections |
| Advance | Poll boundary, prior delivery acknowledgment, model version, control requests | Committed prefix, bounded ordered visible changes and donor inputs, next draw sizes, pressure and page permission |
| Submit | Authorized page, actual producing version, ordered proposals and provenance | Accepted prefix and per-cursor decisions. No hidden data enters this exchange. |
| Sample | Immutable ordered view, pending sizes, Python learning RNG on caller thread | Ordered examples and weights, sampled receipt and single-use batch identity |
| Authorize | Batch identity, current version, snapshot, epoch, membership and exact supports | Rejection before mutation or one exclusive permit |
| Finish update | Permit, consumed version, definitive completion or fault | Committed step and next version, confirmed no use, or recovery required |
| Freeze and publish | Trigger, final delivery cursor, frozen learner bundle and search state | Committed generation and matching digests or an explicit failure |
| Inspect and close | Committed prefix or bounded historical query, stop mode | Counters, blockers, receipt references, final save status and lock release |

A session error carries stage, member or batch identity, last committed
position, cause and recovery action. Keep Python tracebacks and native error
chains. Exclude hidden terms, raw tensors and private payloads from reports.

## Observable decisions

1. Preserve [the existing poll order](../../../src/oeis_learn/run.py#L946).
   Fold up to 64 visible deliveries in committed order, including old
   sequence-only rows and current slot order. Preserve visible-parent
   updates and mutation opportunities, refresh supported entries and donors,
   and coalesce learning demand. Service ready fits, due review and dispatch
   at their existing boundaries. Apply automatic sizing before training.
   Record depth, time and operator observations as replay inputs where they
   determine decisions.
2. Reconcile pending draw sizes with current membership, drop empty draws
   and append at most the existing coalesced demand. Preserve the first
   immediate draw and subsequent groups of 1, 2 or 4 draws of up to eight.
   Keep the fast dispatch opportunity before each update. The CLI drain
   does not force a new update just to empty an incomplete training group.
3. Use sorted entry and structure order. Sample positions without replacement
   per draw using the existing CPython RNG. Choose a structure for **each**
   selected entry, even a singleton, before sampling the next draw. Select
   over a pinned native view, leaving only the random choices on the calling
   thread. Record draws before applying. Advance the learning stream once
   for an accepted sample, including if subsequently withdrawn. Discard a
   speculative RNG copy if sampling never committed. A sampling error with
   uncertain state requires recovery.
4. Respect intake deferral, page grouping, allocation opportunities, budgets,
   independently sampled draws, edits, novelty and retry subsets. Preserve
   [page release](../../../src/oeis_learn/run.py#L1146) in model, independent,
   edit order per entry, with transfer at its existing position. Supply
   bounded read-only inputs from Rust to the Python policy. Evaluate any
   capacity-dependent decision at the same logical member, including the
   effects of earlier submissions in that page. Snapshot the historical
   producing version of buffered proposals. Never relabel them after a step.
5. Keep search, learning, per-cursor retry, transfer and backend random
   streams separate as today, including their initial derivation. Generate
   with one encoder and writer version. Recompute model-dependent results
   after success. Keep an already generated page with its version. Disallow
   overlapping weight mutation and model reads.

During generation or training the supervisor may receive replies and
independent workers may compute. Overlap immutable preparation and service
of already authorized work. Allow a native-only evaluation poll to commit
and issue successors independently at a permitted publication boundary.
Keep any effect that could cross a reserved model decision, unresolved
permit or operator barrier queued. Compare against serial replay using
identical poll boundaries. An alternate ordering needs prior review.

## Withdrawal and update ordering

The owner checks the full snapshot, epoch, membership generation, step,
version, representative verdict, surviving origin, target and exact weight
for every drawn occurrence. Reject a stale batch even if some entries still
qualify. A lineage change can invalidate a sample without a generation bump.
Discard unapplied gradients and keep prior uses. A withdrawal accepted first
wins. Sampling alone never earns use.

Granting a permit serializes the update ahead of later competing changes.
No commit affecting the decision, another permit, decode, checkpoint or
clean exit may cross it. No database transaction spans PyTorch execution.
Keep the completion path independent of result queue capacity. On HIP,
confirm the optimizer's stream has completed, including dependencies, with
a completion event before acknowledgment. Measure this wait explicitly.
Use the existing synchronous CPU result on CPU.

- **Confirmed success** atomically write the [step record](../data-model.md#successful-step-history),
  usage, first-use and repeat counts and next version. Acknowledge once.
  Publish the new model version and invalidate caches before any next model
  action. A later withdrawal removes future support while preserving the step.
- **Confirmed no mutation** reject or cancel without applied credit or version
  advance. A request to stop before authorization can take this path.
- **Possible mutation with an error, missing acknowledgment, lost owner or
  failed recording** invalidate the working session. Stop dispatch, prohibit
  all saves including exception cleanup, close and restore from the last
  verified pair. Never retry on possibly changed weights. Duplicate or stale
  messages cannot consume a second permit.
- A normal stop after authorization waits for a definite outcome. Detect
  owner death and stuck work through the existing supervision and cancellation
  controls. An unresolved stop cannot certify a clean save.

## Live work and durable publication

Take `publisher.lock` non-blocking before first-start or restore decisions.
Hold it through shutdown. Use one SQLite library for all live access to
`current.sqlite` in the process, including novelty, membership, review,
repair, backup and seals. Workers may use their existing independent
read-only processes for committed inputs. Keep operator requests separate
from authoritative effects. Rebuildable worker caches are never a recovery
point. Preserve SQL ordering, typed hash inputs including BLOB values,
triggers, foreign keys and byte-sensitive pins. Resolve any incompatibility
before switching writers.

1. At periodic or clean-stop save, pause intake and settle model actions.
   Collect the allowed completion prefix, freeze publication and capture
   remaining jobs and committed positions. Late results cannot enter one
   half of the pair. Snapshot counters, deliveries, pending learning,
   review, mandatory audits, repair and all [current bundle fields](../../../src/oeis_learn/run.py#L467).
   Include catalog read-ahead, partially released pages, novelty, parents,
   allocation, model, optimizer, search and device RNGs. Keep any saved HIP
   stream on a CPU-only resume.
2. Produce a standalone SQLite backup in DELETE journal mode and a frozen
   PyTorch bundle. Validate evidence, membership, learning and step coverage
   against model and settings. Preserve the existing format-1 marker, input
   configuration and existing roots. Use separate versioned integrity
   metadata for step coverage. Require matching work and manifest markers.
   Validate the coverage boundary against the parent when present.
3. Install content-addressed files on the same filesystem, verify digests,
   flush files and directories, then atomically rename the synced marker
   and sync its directory. Allocate a fresh generation above all occupied
   numbers. Record the accepted parent generation and work digest. A failed
   installation cannot retire either predecessor.
4. Keep the latest two verified training pairs and historical scoring and
   work access. Reuse an unchanged verified learner for an offline save.
   Preserve shared immutable page ranges and full bundles when compact
   scoring cannot be verified. Retire only unreachable files after durable
   publication. On storage failure protect the last good pair and report
   the failed stage and required operator action.

## One recovery decision

For current status, run, review and profile capture, evaluate the same
candidate list, newest first. Verify marker, paths, hashes, page ranges,
parent, policy, input identity, SQLite integrity, work reconstruction,
typed roots, support, step coverage, model and optimizer consistency,
random state, pending jobs and catalog position on an isolated CPU copy.
Provide a common selection result including rejected generations and
reasons. Keep probes free of side effects on the source and caller RNGs.
Report unavailable external inputs separately from structural invalidity.

Fall back only on demonstrated damage or internal inconsistency. Do not
rewind for allocation, permission or I/O errors, an unavailable catalog,
unsupported settings or a newer unknown format. Fail explicitly with no
usable pair. Never silently initialize over uncommitted remnants. Install
only the selected pair into a private working copy, reconstruct indexes,
invalidate old leases, recover undelivered changes, restore streams and
then start workers. No obsolete reply can enter the new session.

An explicit historical generation never selects a different generation.
Keep work-only interval comparisons, scoring, listing, related search and
independent replay under their recorded policy. Preserve the stopped
format-6 preview and digest-bound import path. Rollback means opening the
untouched stopped source with its producing revision. No merging learned
branches or in-place downgrade. Obtain review before any required conversion.
