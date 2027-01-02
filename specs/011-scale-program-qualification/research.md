# Research and local experiments

**Decision record • 2027-01-02** • [Plan](plan.md) · [Specification](spec.md)

## Evidence and limits

The control for integration is [main at 4bc422bd](https://github.com/grugnog/oeis-learn/tree/4bc422bde64bf8e5c76112326b6b4be5a223172c).
The [study protocol](https://github.com/grugnog/oeis-learn/blob/c8f56d4aeec27046a6643a459a91a9392caecca4/scripts/evaluation-study.md)
describes the two separate private copies at `c8f56d4a`. Use the
study's direct behavior as the new-fit performance control. Main still
compares changed matches by default. Neither study commit is on main.

The local input was the operator's `evaluation.zip`, SHA-256
`99ccf074a80e8c15dcb0ff79705fd486184e78bce9d95c4450805a9e4483f761`.
Within each arm join `jobs.json` by work ID to `slices.csv` and
`outcomes.csv`. Filter on `start_ns < observed_ns <= end_ns` in
`study.json`. Keep observations through warmup for prior keys and
queue reconstruction. Times refer to coordinator observations. There
are no complete admission times or independent per-recipient timers.
One slice can cover many entries. The selected executable digest is
a grouping hint. The live store must check the full binding, permissions,
source and policy. Use the original files locally. This PR contains no
private captures.

Both arms started at generation 5, model 14,723,551. Backlog serviced old
work and submitted no proposals in 364 seconds. Direct paused old work,
cleared execution scratch, disabled comparisons for new training, and
submitted 4,900 proposals in 363 seconds. The worker splits differed.
These observations cannot isolate the effect of comparisons or predict
sustained gains. Preserve both cross-target positives A016825 and A093178
across warmup and measurement. Neither was a first historical discovery.

New local work used the available CPU release extension built at
`11bed9e5`. The crates, Cargo manifests, lockfile and pinned toolchain
have no diff against `4bc422bd`. The runs used the study guest,
Python 3.12.14 and a shared Xeon Platinum 8573C VM with a four-CPU quota.
The timed experiments ran separately. The cgroup reported no additional
throttling during either. Host contention remains possible. The following
timings describe mechanisms. They exclude the live learner, device and
whole-save transition. Earlier component replays are identified separately.

## 1. Persistent evaluation and independent effects

**Decision.** Attach occurrences to one durable computation under exact
compatible inputs. Give each recipient independent qualification and each
proposal its own origin, ordered effects, provenance and comparison gate.
Keep proof and outstanding work in the current publisher's transaction.

**Rationale.** `matching.FittedBatch` groups a single admission. The
payload addressed by `evaluation._ArchiveSession.enqueue` includes
proposals. The unique active lease for an execution serializes work
without eliminating siblings. `EvaluationWorker.committed` can recover
a verdict after another traversal has begun. In the direct arm the six
common digests (`977e5a`, `3c6c74`, `9246b7`, `6d5d64`, `a62c97`,
`14b7d8`, each unique by prefix) accounted for 2,217 ready work IDs
carrying 4,506 origin links at cutoff. All 163,085 returns across 221
work IDs mapped to 4,568 executable/entry pairs already observed by
the start of measurement. Each repeated tuple of matched count, stop
reason and eligibility agreed. There were 162,703 mismatch, 281 end
and 101 limited returns. This checks observable agreement only.

**Alternatives.** More memory for execution pages, canonicalizing by a
short output prefix, and suppressing concurrent calls alone cannot
establish exact prior completion. [Go singleflight](https://github.com/golang/sync/blob/v0.12.0/singleflight/singleflight.go)
coalesces in-flight requests but releases the group after completion.
[Bazel's ActionCache](https://github.com/bazelbuild/remote-apis/blob/v2.3.0/build/bazel/remote/execution/v2/remote_execution.proto)
separates action results from their referenced blobs. Borrow the dependency
check. We also need authenticated source ends, ordered deliveries,
invalidation and restart. Neither service is a runtime dependency.
[Gauthier and Urban, section 5](https://arxiv.org/abs/2202.11908) retain programs
found for other targets. Their finite natural-number test motivates sharing
and cross-target credit. It cannot replace original signed indices and
independent complete b-file verification.

### Visible screening remains open

The earlier visible replay used the 400,794 entries and 633 signed layouts
in the older projection with SHA-256 `fe875be2043819502f38a61b2c5853d9f9133ac31a28ca6d8554858315b5a09a`.
Its bytes differ from the study's `43a8fd3ad558df531b65626b0a9fe161227bd6bd62eacd1d0fb4e4d4ed0c628e`.
Check decoded equivalence before combining them. Using seed 511, sample
128 distinct direct executions with selected bindings and measured slices
from digest order, including 75 with loops. Include their origin demands
and memoize exact signed inputs. The table counts work in a simulation.

| Layout order | Distinct binding/index requests | Sum of intermediate survivor counts |
| --- | ---: | ---: |
| Current shared endpoint policy | 51,023 | 7,480,098 |
| First to last | 65,484 | 18,226,327 |
| Last then recursively split | 66,726 | 1,381,606 |
| Lowest equal-value collision probability first | 63,600 | 1,265,381 |
| Shared endpoints first, break ties by low collision probability | 51,147 | 1,291,563 |
| Same hybrid with origin indices preferred | 51,147 | 1,951,263 |

For each visible column use the sum of squared value frequencies divided
by squared layout size. The hybrid cut intermediate counts by 82.7% for
0.24% more requests. The native sorted range lookup can reject thousands
of rows in a few comparisons. Neither proxy establishes latency or total
fuel. Include origin-first costs, exact per-entry partitions and the
[full native test](contracts/measurements.md#high-accuracy-comparisons)
before choosing an order.

## 2. Rewrite only proven dead calculations

**Decision.** Extend the existing typed simplifier with local range and
liveness proofs. Test loop-body elimination, preserved bound evaluation,
and then nested increments and stores separately. Qualify new ordinary
fits directly as required by the constitution. Introduce each new rule
only after its own full comparison campaign.

**Rationale.** In direct, 36 index-returning loops accounted for 64.4%
of service. Slices with retries accounted for 78.9%. They overlap.
An earlier local replay of guarded replacements on 74 selected programs
at 31 supplemental inputs each saw 1,346 equal integers, 370 equal
invalid operations and 578 exhaustions become values. These cases
give regression seeds. They do not establish full agreement, a safe
rule, or a speedup on unseen programs. Recheck eagerly evaluated arms,
the counter before reset, zero trips and the final counter, including
the maximum representable control and negative indices.

**Alternatives.** Direct replacement with the observed return expression
can erase a trap. [LLVM LoopDeletion](https://github.com/llvm/llvm-project/blob/llvmorg-20.1.0/llvm/lib/Transforms/Scalar/LoopDeletion.cpp)
checks effects, live exits and termination. Use analogous proof obligations
under our own language semantics. [Willsey et al., egg](https://arxiv.org/abs/2004.03082)
describe propagating facts and conditional rewrites across equivalence
classes. Whole-program equality saturation would add binding, effect and
extraction machinery before the narrower rules are tested. Defer it.

## 3. Recover a congested save

**Decision.** Use a stopped, read-only inventory followed by a resumable,
same-catalog conversion into an independent destination. Verify the
old policy and save before any transformation. Keep the original usable.

**Rationale.** Before warmup the 5,422 inherited jobs had 1,639 selected
digests. Of 4,115 ready jobs, 2,242 were detached audits, 1,693 groups
and 180 checks. They covered 496 digests overall. The 1,307 parked jobs
covered 1,144. These sets overlap. The queue exceeded the normal 4,096
active-owner budget. Summing job `remaining` yields 122,891, while
`work_load.recipients` reported 1,433,243 including window obligations.
Reconcile the actual ledger, seals, pages, gaps, delivered work and
comparison rights. The capture cannot do this.

**Alternatives.** Draining first recreates the stall. Pausing old work
was a diagnostic intervention. Rewriting the installed store in place
would endanger both restart points. The existing storage migration's
drained-queue precondition and the exact `replay_inputs` and continuation
schema checks require an explicit transition. Reuse verifier and inventory
primitives without weakening their checks.

## 4. Higher fuel and shorter turns

**Decision.** Test direct invocation at the highest currently authorized
verification limit, with a proposed automatic maximum of 128× base.
Leave visible scoring at base. Grant more earlier on strong evidence.
Record real attempts and separate recipient permissions. Use cooperative
turn boundaries between bounded calls.

**Rationale.** Earlier CPU replay used 26 direct bindings and two sets of
eight indices. Both capped at **16×**, even the larger indices. Over five
alternating repeats, 1→4→16 versus direct 16× took 244 vs 208 calls
(medians 1.110 vs 0.746 s) and 393 vs 208 (4.040 vs 2.487 s). Terminal
outcomes agreed. This measures redundant retries at equal ceilings.
A direct invocation supplies no evidence about unexecuted lower limits.

### New test above the prior automatic ceiling

Use the direct source A016825, SHA-256
`fcdcb869a452048e0223ff0bb1b3a5df73c6adb0d2eb8a97740bc83e0249737e`.
All 20,001 published rows were exactly `(n, 4n + 2)` for n from 0 to
20,000. Keep captured work 3272 separate. These **synthetic** frozen
programs add a live initially false Boolean to that formula. Only at
20,000, execute K iterations toggling the flag using `select`. Add one
if true, except the invalid control converts −1 when true and 0 otherwise.
Use the pinned native `frozen_package` and `execute_frozen` with guest
`df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
Every variant agreed on all 20,000 earlier inputs at base. Run the tail
five times per limit in alternating order after warmup.

| K and variant | 1,024M fuel | 2,048M fuel | Median call time in ms, low / high |
| --- | --- | --- | --- |
| 100,000,000 | Exhausted | 80,002, correct | 102 / 163 |
| 100,000,001 | Exhausted | 80,003, wrong | 105 / 166 |
| 100,000,001 with invalid conversion | Exhausted | Invalid operation | 108 / 163 |
| 250,000,000 | Exhausted | Exhausted | 103 / 206 |

Every repeat agreed. This demonstrates a meaningful limit difference in
the existing executor. The policy, independent verifier, saving and
learning path still have to pass SC-005. The observations say nothing
about the frequency of such recoveries in training.

### New service-turn sensitivity check

For each check-lane slice of duration `t` model ideal equal pieces of
count `min(max(1, positions, guest_calls), ceil(t / target))`, at least
one. No extra work or overhead in this model. Compute the mean residual
busy time at a random service instant as `sum(piece²) / (2 sum(piece))`.
This is a sensitivity calculation. It does not reconstruct queue delays
or imply individual calls are divisible.

| Arm | Existing turns / residual ms | 500 ms target | 250 ms target | 100 ms target |
| --- | --- | --- | --- | --- |
| Backlog | 4,325 / 1,385 | 10,895 / 225 | 18,349 / 118 | 40,626 / 49 |
| Direct | 36,826 / 277 | 40,642 / 161 | 49,897 / 94 | 77,363 / 45 |

Start with 500 ms and compare 250 ms after deduplication and rewriting.
A 100 ms target creates many extra publications and even the positive
single-call control exceeds it. Measure overhead, tail service and progress
before selecting. No target is a timeout.

**Alternatives.** [Hyperband, section 3.1](https://arxiv.org/abs/1603.06560)
allocates increasing resources while eliminating candidates. Borrow staged
resource grants and keep every unresolved recipient. Hard pruning would
lose expensive discoveries. The pinned [Wasmtime Store](https://docs.rs/wasmtime/51.0.0/wasmtime/struct.Store.html#method.set_fuel)
traps at depletion. Async yielding would require enabling an additional
runtime feature and would still leave a live execution stack to recover
after a crash. Keep the synchronous pooled runtime and bounded attempts.

## 5. Coverage and recurrent learning

**Decision.** Schedule by sequence across programs as well as by
recipient within each evaluation. Give an underserved sequence a head
start, give a strong live attempt a reason to continue and protect turns
for waiting alternatives. Keep learning probabilities and the evidence factor fixed. Test
a separate opportunity to learn while new admissions wait.

**Rationale.** In a new join against `opening.json.structures`, the first
observed return per executable/entry for 122,422 of 122,680 distinct
direct pairs concerned an entry with no opening support (5,963 entries).
Of these 122,422 pairs, 102,582 stopped by 20 matches and only 422 reached
100. Backlog had 20,574 of 20,605 on entries without opening support.
These are returned pairs, subject to completion bias. Support can change
after opening. Splitting by depth changes the interpretation.

| Opening support in direct | Distinct returned pairs | Median matched | Reached 1,000 | Sum of matched counts |
| --- | ---: | ---: | ---: | ---: |
| None | 122,422 | 3 | 23 | 1,195,153 |
| Some | 258 | 1,001 | 228 | 4,385,628 |

Many returned verdicts were reused. These totals describe recorded depth.
They cannot price a return or describe the work still running. Inherited
work offers a separate service observation. Select opening jobs whose
active recipients are solely A000027 (11) or A000027 and A001477 (97).
Require every observed slice through cutoff, including warmup, to stay
in the check lane, ready, with matching open and opened counts and no
recipient settlement. These 108 work IDs produced 3,433 measured slices
and 3,725.706 of 5,683.536 cumulative worker seconds (65.6%), 99.35% of
check-lane service, 70.3% of evaluation fuel and all 390,703 retries.
The two entries had nine and eight current structures at opening.
The association uses opening IDs and stable counts. Individual service
shares within a mixed slice and direct-arm active membership cannot be
recovered. Compare binary preference against sequence-aware rotation,
including prior best depth and live progress separately. Measure arrivals,
concurrency and unfinished work through closure. `training_snapshot.offer_usage` tracks
first use of a verdict. Add recurring use by distinct entry and cohort.

**Alternatives.** Shortest-job-first harms slow continuations. [Linux
deficit round robin](https://github.com/torvalds/linux/blob/v6.12/net/sched/sch_drr.c)
rotates active queues with replenished quanta. Borrow rotation and track
effort, avoiding a test that requires a costly attempt to fit a small
quantum. [Schaul et al.](https://arxiv.org/abs/1511.05952) identify
diversity loss and sampling bias from prioritized replay. Their
reinforcement-learning correction does not establish an OEIS learning
policy. Change verification scheduling first and measure actual use.

## 6. Admission, publication and storage

**Decision.** Preserve one publisher. Maintain transactional counts of
dispatchable work and charged bytes. Wake blocked prepared fits on relevant
state changes. Group native validation and writes in existing ordered
reply batches and test each cost separately.

**Rationale.** Main already batches adjacent replies and counts distinct
unleased executions in `ready_training`. In direct, 39,633 replies used
25,684 batches and 157.890 s of SQL reply time, including 23.744 s for
outer release. Avoid summing nested times. A prior stopped-store capped
ready probe changed the backlog median from 2.067 to 1.681 ms and direct
from 0.673 to 0.674 ms. Reducing repeated calls matters more than a cap.

**New SQLite experiment.** Preload the six frozen digest keys and 4,568
unique observed tuples in an indexed, file-backed SQLite 3.53.1 database,
WAL and full synchronization. Alternate six paired transaction runs.
Both arms resolve the same 221 distinct returning work IDs by key, insert
the same work-to-evaluation links with reverse index and commit. One arm
also selects and verifies each of the 163,085 returned tuples by composite
primary key in a Python loop. The other assumes those prior claims have
already been certified. Median 490.6 ms (437.4–556.0) versus 4.9 ms
(3.3–6.3). Clear links and checkpoint between runs. With 221 links both
files fit in 135,168 bytes. In a separate sizing test, attaching 2,217
ready IDs added 49,152 bytes after checkpoint. Pagination, missing
payloads, and key distribution preclude a production bytes/link forecast.

This is a proxy for redundant lookups including Python overhead. It omits
authentication, screen certificates, proposal details, repeated credit
accounting and delivery. Production already reuses many verdicts. Use
operation counts and the full ledger tests before making speed claims.

**Alternatives.** Per-proposal recipient copies multiply writes. A broad
in-memory cache loses ownership at restart. Another store adds a second
commit protocol. Retain the current SQLite publication and immutable
history with compact, rebuildable access indexes. Compare marginal growth
on a no-repeat stream as well as the six-program stream.

## 7. Later probes

**Decision.** Keep ordered qualification as the control. Experiment after
100 confirmed matches with the 1,000th published pair, the final pair,
and both in that order. Also test geometric spacing and first try a
strategy using compatible answers already obtained. Keep [visible
screening](#visible-screening-remains-open) a separate experiment.

**Rationale.** Earlier direct replay reproduced 226 mismatches across 69
programs and 10 sampled sources. In a new simulation on those sources,
83 had at least 100 matches and at least 1,000 pairs. At base, ordinal
999 exposed 60 contradictions. Trying the final pair on the other 23
found 16 more. Seven remained unresolved. Of 106 probe requests, 87
lay past the actual first failure. The 82 distinct executable/index
keys included 69 outside the **entire** set of 99,567 ordered keys
needed through first failure across all 226 cases. This counts keys
under ideal sharing and ignores changes of allowance. It cannot establish
saved work. With first-failure reporting, a later contradiction still
requires all earlier gaps to be settled. Rechecking the 83 examples
found only six entries. A361338 alone accounts for 48 with 112 matched.
Reserve unseen source and program families and report leave-one-family-out
sensitivity. This is a selected failure panel with no estimate of the
false alarm rate on valid or resource-limited inputs.

**Alternatives.** Binary search requires a monotone predicate. Agreement at an individual
index is nonmonotone. Even a valid exclusion is useful only if avoiding
speculation, earlier notification or reordering saves enough work to pay
for probes, including on true positives. Keep any speculative result
inside verification.

## 8. Adaptive workers

**Decision.** Compare fixed and startup-only sizing to a reversible,
idle-only transfer between solver and evaluation pools after sustained
pressure. Keep the two fast workers and the same total capacity. Measure
the 16-worker per-pool ceiling as a separate constraint.

**Rationale.** Fifteen checkers were almost fully occupied while twelve
solvers used 4.5 worker seconds. At the current cap at most one additional
checker could serve that mix, and startup might already have reached
sixteen. A vacancy within the existing budget can be filled without
removing a solver. Test actual transfer at a full budget and greater
headroom separately. `workers.py` can run any stage. Transfer on an
acknowledged idle boundary to preserve the process and its local caches.
`discovery_windows.py` currently treats a changed split as a changed
setting. Account for integrated capacity and preserve comparable windows.

**Alternatives.** Increasing the cap without checking interference can
starve the accelerator or publisher. Restarting pools evicts pages and
introduces recovery races. The existing five-second startup observations
and supervisor provide a tested basis for continued decisions.

## 9. Exploration and isolation

**Decision.** Resolve pressure-dependent fitting before varying the
exploration mix. Test reduced independent draws at maturity, more stateful
edits and rare double edits one at a time after shared evaluation is active.

**Rationale.** At the direct cutoff, ready IDs included 966 independent-only,
661 model-only and 684 combining both. A queue sample overrepresents
delayed work. Supply from both sources and cheaper repeats change the
case for reducing either. The [earlier allocation screen](../008-expand-program-discovery/policy-evidence.md)
had no clean mature timing, and 17 of 21 apparent gains were on seeded
targets. In `run.py` a job can acquire `fast_only` from backlog, then
`_fit_result` uses current depths to defer a solver request. Pressure
must govern when work enters, with an obligation to handle each accepted
fit under its recorded policy. This may increase the solver backlog.

**Alternatives.** Keep the fixed mix as the control. Removing independent
sampling violates the constitution. [Budget-Conditioned Operator
Scheduling](https://arxiv.org/abs/2612.14209) compares operator policies
from matched prefixes and finds no clear advantage for deeper planning
in its pooled comparison. The setting is language-model program search,
with different feedback and budgets. Borrow paired prefixes and accounting
for total effort. Avoid a learned allocator or hidden rewards.

## Decision boundary

The five linked arXiv papers were checked through alphaXiv using their
paper texts. Software comparisons use the linked source versions and
the pinned local Wasmtime crate. They inform design choices. No third-party
scheduler, simplifier or external cache was benchmarked as a drop-in
replacement. No new service is proposed.

The [measurement contract](contracts/measurements.md) separates the
above findings from implementation acceptance. Unknowns that require
execution are expressed as controlled comparisons with a default,
decision rule and fallback. Changes to operator-facing policy need
maintainer review before adoption.
