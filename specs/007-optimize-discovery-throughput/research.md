# Research and architectural alternatives

[Spec 007](spec.md) · [Plan](plan.md) · [Refresh](../006-profile-whole-system/refresh.md) · [Measurements](../006-profile-whole-system/refresh-measurements.md)

## What the evidence supports

**Decision.** Investigate A, K and B together. Establish their separate effects
before combining them. Pursue D, L and the smaller opportunities on CPU in
parallel with this investigation. Use the [revised action register](../006-profile-whole-system/refresh.md#revised-action-register)
for the complete ranking, magnitude, risk and uncertainty of A–M.

**Rationale.** The two steady-state observations sustained 935.56 and 924.04
submissions/s with different check counts. The refresh includes a 102 s save
and four full collections. At fixed useful work a 25% throughput increase
requires 20% less time, about 781 s over this window. The optimistic saving
from halving sampling alone is 510 s. Reducing CPU work could improve both
queue delay and sampling. Extra worker capacity could have the opposite effect.

**Alternatives.** A profile rerun, a decoder-only program and picking the
faster historical worker count all lack a discriminating control. The
[paired timing rules](../004-harden-discovery/contracts/measurements.md#timing-and-acceptance)
supply the starting point. Spec 007 supersedes the blanket memory-percentage
limit and the requirement for an end-to-end run for every local change.

## A and M · CPU demand and worker allocation

**Decision.** Test complete, fixed writer batches and optimizer updates under
controlled CPU demand. Start the live comparison at the refresh's 2 fast,
12 solver and 12 check processes. Compare 2/12/14 separately, changing only
check count. Treat both as test settings. Keep startup scaling in production.

**Rationale.** Sampling slowed in [122/124 position pairs](../006-profile-whole-system/refresh.md#shared-resources).
The compute signal survives the slower idle control but the training idle
medians differ by 28.6%. The [pressure probes](../../scripts/profile_roofline.py)
share the host runtime. Use repeated idle brackets, counterbalanced order
and a separate process to distinguish CPU work from same-process interference.
Record achieved load and issue versus synchronized time. Compare real worker
traffic on fixed jobs. Absent power limits and memory counters preclude
identifying a physical bottleneck from the clocks alone.

**Automatic startup sizing.** Retain the [current policy](../../src/oeis_learn/autoscale.py)
in Python. It runs only at startup. Rust supplies the existing per-pool
observations, including assigned time, service time and pre-dispatch queue
delay. Apply the decision at the [same batch boundary](../../src/oeis_learn/run.py#L1195-L1221).
Two fast workers stay fixed. The remaining initial counts follow CPU
capacity. After warm-up, two consecutive qualifying five-second windows
with CPU and memory headroom can add one solver or checker. Keep the caps
of 16 per growing pool and 30 total, the cooldown and all stop conditions,
including the 90 s decision horizon. Freeze the split until restart.
Keep fixed-count overrides. Turn off startup-only sampling on settlement.

**Alternatives.** A slow feedback loop could drain one idle slot and grow
the other pool after sustained pressure, with a cooldown and a rollback
threshold on throughput and tail delay. This would change the
[capacity skip decision](../../src/oeis_learn/run.py#L928-L969) when solver
counts move. More processes may also slow GPU work. Preserve the option
to resize through the supervisor. Continuous rebalancing, affinity and new
defaults need a separate policy decision and evidence across workload regions.

## K · Exact comparison on both admission routes

**Decision.** Split comparison into key and source construction, validation and
SQL, serialization, and fresh execution. Measure [whole admission](../../src/oeis_learn/rewrite.py)
and first profile internal costs on separate diagnostics. First native candidate
is a cheaper setup for each fresh evaluation. Compare against increasing
exact reuse and moving key and input preparation across the Rust boundary.

**Rationale.** [Python timers](../006-profile-whole-system/refresh-measurements.md#proposal-and-verification-detail)
charge 93.84% of sampled direct and 93.23% of cross service to the enclosing
comparison step. Cross accounted for 76.2% of successful check service in
ordinary discovery. Direct service credited per second increased from 1.36 to
5.39 in the slowest reports. Neither metric prices exposed time. Test both
loads and their overlap, including expensive edits and transfers.

[Pair execution](../../crates/oeis-core/src/comparison.rs) already uses Rust.
A miss in [Prepared::execute](../../crates/oeis-core/src/runtime.rs#L266-L332)
builds a Store, instantiates the guest, loads literals and index, resolves
imports, instantiates the program and serializes the result for each index.
Try pre-resolving export indices and validated import positions once per
compiled module. Instantiate with the current Store's functions in the
module's actual import order, including reordered same-signature imports.
Preserve fresh arenas, limits, denied-memory precedence, each charged guest
call and output conversion. Recheck cold compilation and module eviction.

**Alternatives.** Compare a bounded Wasmtime pooling allocator if allocation
still dominates. It adds a [build feature](../../crates/oeis-core/Cargo.toml)
and a per-process reservation. A native batch of key construction or a
reused validated encoded key could instead help repeated hits. Reusing a
live Store, bulk replacement of metered calls or an interpreter that bypasses
WASM can alter fuel and errors. Exclude those shortcuts. A different ABI
would require a separate compatibility and historical replay decision.

## B · Transport, scheduling and deadlines

**Decision.** Port the scheduler, process supervision and communication
together. Include the port in the main implementation regardless of the
incremental control's speed. Use the existing PyO3 extension. Keep fitting
and checking in separate, independently killable processes. Preserve the
current search decisions, training and durable publication in Python.

**Rationale.** [Coordination](../006-profile-whole-system/refresh.md#coordinator-and-queues)
used 1,319 s elapsed and 692 s main-thread CPU. Drain and result handling
together consumed 535.5 CPU seconds. A select wait can cover useful work.
[Workers](../../src/oeis_learn/workers.py) already coalesce wakeups and batch
work. Spec 002's [ready-only drain](../002-improve-discovery-yield/workstation-performance-review.md#g95-focused-trial-results)
regressed sparse refill. Screen a cheap empty-queue check with race-safe
wake reinspection and fewer counter frames separately. Combine a delta with
a terminal frame only where interrupted delivery and loss accounting agree.

**Processes.** Use `std::process::Command` and `Child` to launch the active
interpreter with a private module entry point and existing CPU handlers.
Pass one end of a `UnixStream::pair` as the child's standard input via
`Stdio`. Use that socket in both directions. Keep logs on stderr. This
requires no shell, Python fork callbacks or additional installed binary.
Preserve signal handling and per-process
catalog and cache initialization. Verify spawn, failed startup, idle exit,
kill, reap and shutdown in the wheel and container. Reuse the lifecycle
and framing for the isolated [recovery worker](../../src/oeis_learn/workers.py#L1041-L1109)
with its own stop checks and deadline.

**Scheduling.** Use a Rust `VecDeque` per [existing stage](../../src/oeis_learn/workers.py#L631-L717)
and a stable slot list. Run scheduling at the existing caller's dispatch
points. Batch submissions and return ordered results through PyO3. Keep
job payloads associated with unique handles until consumed. Only the
scheduler changes queue membership. A ready socket cannot bypass the
normal slot visit order, refill a new batch independently or publish a result.
This leaves the trainer in control of RNG, retry decisions and save cuts.

**Transport.** One native thread services nonblocking sockets and watchdogs
without acquiring the GIL. Use `rustix::event::poll` for readiness and the
nearest deadline. [`rustix`](../../Cargo.lock#L906-L915) is already transitive.
Declare a direct dependency with its `event` feature. A small set of
descriptors makes a linear poll practical to test. Use socket closure and
child status for exit detection. Bound work per ready slot. Use a wake
descriptor and bounded per-slot handoffs between the caller and I/O thread.
Reserve space for control and failure events so a slow consumer cannot
block other deadlines. Avoid blocking waits under a shared lock.

Use a compact versioned header for event kind, assignment identity,
timestamps and size. Let Rust parse control events without Python. Begin
with the existing pickle payloads confined to trusted child sockets. Measure all
serialization, copies and Python crossings, especially if encoding moves
onto the training thread. Replace heavy payloads with typed batches only
where justified. Preserve bounded audit progress and completed prefixes.

**Alternatives.** Tokio supplies asynchronous processes and timers, but
would still require explicit slot ordering, cancellation and deadline
rules. Reconsider it if a single polling loop struggles with fairness or
maintenance. Rayon threads cannot isolate a wedged native solver. A shared
broker adds another failure boundary for a single-host workload. A native
child binary would also require packaging the remaining Python handlers
or porting them. Compare the simpler Python changes on the same fixtures
and keep only the supported path.

**Deadline constraint.** [Frame reads](../../src/oeis_learn/workers.py#L84-L107)
try bytes before deciding whether to keep waiting. A complete buffered reply
may be consumed when the relay wakes late. A partial frame can still expire.
The two [GC coincidences](../006-profile-whole-system/refresh.md#solver-tails-and-deadlines)
do not prove late credit. A GIL-independent watchdog might change which
replies survive. Reproduce the current outcome with controlled availability
and paused observers. Escalate a new cutoff policy for approval.

## D and I · Ordered proposals and reuse

**Decision.** Batch pure canonicalization per page, then apply ordered
observation updates. Compare cheaper key preparation against changes to
transient insertion on fixed warm and cold histories.

**Rationale.** Novelty reached 47.9% of the sampled release phase. The
[release loop](../../src/oeis_learn/run.py#L1242-L1284) already batches native
draws. Precompute the canonical structure and raw fast-path indicator under
the exact [normalization rules](../../src/oeis_learn/novelty.py#L109-L138),
including invalid fallback. Preserve model submission, the live backlog
decision, history update, original independent submission and optional edit
in their existing order. Test ordered template membership and staging with
duplicate keys and across restart. Keep the normalizer out of fitting decisions.

**Alternatives.** A Rust owner of novelty history saves more crossings but
must reproduce exact context bytes, collision handling, heap tie order,
bounded eviction and the saved template commitment. Compare only if the pure
batch leaves a material cost. Keep these caches distinct.

| Scope | Existing behavior | Test and rejection condition |
| --- | --- | --- |
| [Rust fit and visible](../../crates/oeis-core/src/tested_cache.rs) | Bounded worker-local exact keys | Compare selective insertion and bypass for cheap misses against repeated expensive signatures. A low hit rate alone cannot justify removal. |
| [Runtime](../../crates/oeis-core/src/runtime.rs) | 128 recent modules, four eligible indexed packages with bounded answer bytes | Compare working sets using indexed hits and executions, eviction, faults, traffic and whole-route cost. Never share mutable instances. |
| [Tested evidence](../../src/oeis_learn/tested.py) | SQLite comparison, qualification, extension and witness records | Prepare exact key bytes once per operation. Preserve change detection, digest, semantic validation, stale-row repair and concurrent visibility. Reject weakened evidence. |
| [Catalog](../../crates/oeis-core/src/catalog.rs) and [model inputs](../../src/oeis_learn/learning.py) | Grouped catalog reads and immutable prepared rows | Charge validation, packing and invalidation at consumption. Preserve page boundaries, errors, cursor and model version. |

The [G95 repeat study](../002-improve-discovery-yield/workstation-performance-review.md#g95-matching-and-training-follow-up)
found 19–21% lower first-pass cost and 38% lower repeated cost on its
visible-probe fixture. Preserve that positive control alongside low-hit
production-like workloads. The [SQL observations](../006-profile-whole-system/refresh-measurements.md#catalog-and-reuse)
include descheduling. Separate writes, validation and actual recomputation
on replay. Consider transaction grouping only with equivalent crash and
reader visibility. Never trade durable comparison coverage for speed.

## L · Fitting an equivalent set of problems

**Decision.** Measure the incumbent first. Compare one challenger on a
common residual problem if its budgets can be matched. The proposed first
challenger is an isolated cvc5 integer solver with one pinned version,
single-threaded and optional for trials. No new production dependency follows
from this choice. The [solver contract](contracts/solver.md) separates
pre-trial agreement from any later adoption.

**Rationale.** The [Rust fitter](../../crates/oeis-core/src/fit/mod.rs) already
handles simple affine cases. [Symbolic construction](../../crates/oeis-core/src/fit/symbolic.rs)
can repeat the prefix preceding the first nonlinear output. Check its cost,
allocation and [residue filtering](../../crates/oeis-core/src/fit/residues.rs)
before changing construction or presolve. Keep existing node, integer and
iteration limits, variable order and failure classification. The residual
[Z3 search](../../crates/oeis-core/src/fit/smt.rs) uses exact integer
equalities over affine rows or an arithmetic DAG. This permits an isolated
comparison without reimplementing language semantics. In R, 189 cutoff
attempts accrued about 5,698 seconds versus 4,826 for completed solver
work. The replacement launches themselves took under four seconds combined.

**Alternatives.** Test allocation reductions and existing Z3 settings before
absorbing a second engine's packaging and license obligations. A stronger
presolver can change unknown to inconsistent, triggering a different subset
draw. Route this through behavioral review. Bounded bit-vectors can change
the solution set. A portfolio can double host demand or give one arm extra
budget. Keep a single engine per candidate and fail closed if comparable
resource bounds or independent checks cannot be established.

## C and H · Retained objects and checkpoint work

**Decision.** Use one representative stopped-state replay to locate retained
Python graphs and measure capture, packing and restore. Keep the format-6
publication protocol. Compare compact immutable state against reducing
repeated work at the save boundary.

**Rationale.** [Four collections](../006-profile-whole-system/refresh-measurements.md#collections-and-saves)
reclaimed nine cyclic objects in 72.75 s. This gives no count of visited
objects. The non-owner collection overlaps upload. Inventory retained objects
and growth across repeated cycles with forced collections only in diagnostics.
The [G95 compact archive](../002-improve-discovery-yield/workstation-performance-review.md#g95-compact-archive-workstation-results)
already led to shared immutable example tuples and encoded donor origins
in [state.py](../../src/oeis_learn/state.py#L619-L651). Inspect remaining
mutable parent, tie and lookup graphs first. Verify natural pauses,
memory traffic, donor lookup cost, worker deadlines and resumed training.

[Loop capture](../../src/oeis_learn/state.py#L680-L724) walks examples,
rechecks each loop audit and binds pending probes and consumed failures.
Try batched lookup of committed rows with staged winners taking precedence.
Preserve ordered signature verification. [Parent packing](../../src/oeis_learn/training_snapshot.py#L27-L85)
deduplicates shared candidates by identity and emits 512-row blocks. Compare
reusing a verified unchanged block against rebuilding every block. Bind
all ordered data, ties and alias references, invalidate on mutation or
reordering and rebuild on any uncertainty. Measure the cost of checking
reuse. The previous save already uses compressed blocks.

**Alternatives.** A compact Rust-owned pool could serve both GC and packing
if CPU measurements justify the boundary. Avoid globally freezing mutable
objects or disabling cyclic GC. Background publication needs a consistent
immutable snapshot across model, pending worker state and SQLite. Defer it
unless capture remains material after reducing repeated work. The 0.26 s
bundle fsync gives little reason to weaken durability.

## F and G · Useful work through the optimizer

**Decision.** Test the source of extra copies at the native boundary and
screen avoidable padded work. Keep the model, drawing order, weights and
optimizer semantics fixed. The [G95 training follow-up](../002-improve-discovery-yield/workstation-performance-review.md#g95-matching-and-training-follow-up)
found 4–10% slower whole updates after target packing, including a slowdown
with combined feature packing. Do not repeat simple concatenation or assume
fewer transfers will win.

**Rationale.** [Encoder upload](../../src/oeis_learn/encoder.py#L20-L41)
copies each packed buffer through a bytearray, then transfers three tensors
per occupied width plus padding and scalars. Try a writable owned packed
buffer with aligned typed views, explicit lifetimes and fewer transfers.
Preserve bucket order, index/value/delta channels, lengths, scatter map,
padding and all 41 scalars. Compare bounded pinned buffers only where
supported, keep them alive through completion, and test an ordinary copy
on CPU. Compare mixed large integers, repeated rows and cold caches.
Time the consumer and backward pass. A helper GC overlapped the apparent
upload regression.

[Training](../../src/oeis_learn/learning.py) already pads to batch maximum.
Only 48.94% of positions carried targets in R. Prioritize reducing work
on padded positions. Preserve BOS shift, PAD, per-example means and evidence
weights. A candidate can project only valid positions if the full
update remains identical, including gradient reduction order. Do not infer
a 51% saving. Temporal busy overlap exceeded tagged launch service and
backward time can include other work.

**Alternatives.** Full-update compilation or fusion is worth comparing only
if launch overhead remains exposed after packing. Include shape churn,
compilation and fallback. Sorting or changing batches can alter learning.
Use explicit host/device ownership and portable tensor operations. Neither
unified memory nor a particular HIP graph is required. TPU execution and
model redesign remain out of scope.

## E and J · Generation and evidence gaps

**Decision.** Keep the reference writer. Use the retained samples and
[existing replay](../../assessment/replay_sampler.py) for contention controls.
[Spec 005](../005-device-resident-grammar/decoder-results.md) found a 17.06%
fixed-panel advantage for the expanded Rust graph, which did not satisfy
the consecutive-choice gate. The fused finalist failed the positive-pair
gate and one reference exit was invalid. The three-pair result was withheld.
A faster component cannot authorize a writer change.

**Rationale.** In the refreshed traces, over 90% of long gap time elapsed
before the next linked issue. This motivates host work. Unresolved phase
labels, separate clocks, unsupported cache counters and zero-only writes
still preclude claims about individual stalls or measured memory saturation.
The native recording attached to 27 targets but decoding exited 129.
Use local stderr and existing trace identities before any new probe.

**Alternatives.** Reopen a retained backend only for writer-specific exposure
at matched clocks and work. Isolate its effect under all [writer gates](../005-device-resident-grammar/spec.md#measurable-outcomes).
Add a short targeted diagnostic only if it discriminates between named
alternatives. Do not schedule another general profile. Keep instrumentation
outside ordinary runs.

## Measurement design and remaining decisions

**Decision.** Reuse the existing [host receipts](../../scripts/profile_capture.py),
[workstation lifecycle](../../assessment/sampler_workstation.py),
[counter deltas](../../src/oeis_learn/discovery_windows.py) and
[offline reductions](../../scripts/profile_report.py). Use a small comparison
driver with a frozen schedule. No separate service or replacement profiler.

**Rationale.** The compact archives lack replayable jobs. CPU fixtures can
decide contained changes and expose semantic failures. A bounded private
capture can supply representative jobs for unresolved comparisons in the
same workstation command. A separate unmodified reference image guards
against a supposedly disabled experiment slowing both arms.

**Alternatives.** A single live run with every change enabled loses attribution.
Six full learner starts per idea waste workstation time. Use local elimination,
a grouped screen and a single conditional combined qualification. A failure
or negative result can close an opportunity.

All technical paths have a safe default. The maintainer can decline a
solver comparison or a hardware trial without blocking independent work.
[Decisions for review](plan.md#decisions-for-review)
identify proposals that still need agreement. None is treated as permission
to alter behavior.
