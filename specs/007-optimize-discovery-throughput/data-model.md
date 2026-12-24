# Spec 007 · Evidence and state

[Plan](plan.md) · [Replay and timing](contracts/trials.md) · [Solver](contracts/solver.md) · [Workstation](contracts/workstation.md)

The following are validation records. No new training schema, archive table
or checkpoint field is required. Reuse the existing format-6 reader, typed
inputs, evaluation outcomes and [window counters](../../src/oeis_learn/discovery_windows.py).
Keep exact workload contents and raw traces local to the trial machine.
Task citations use `Record.field` for the logical fields described here.
Existing Python report keys and checkpoint layouts retain their spellings.

## Relationships

- One **opportunity** names one or more groups from A–M, its baseline observation
  (profile, pass and record IDs), affected work, competing path, bound or
  reason unknown, effort, risk, uncertainty and trigger. Multiple candidates
  can address one opportunity. A combined candidate lists its exact members.
  For a dependent change record its prerequisite, the enabled improvement
  and the best feasible simpler comparison before timing.
- One **comparison** fixes a reference, candidate, scope (component, pipeline,
  recovery, solver or system), decision metric, [guards](contracts/trials.md#timing-and-claims),
  workload ID, number and order of pairs, permitted disruptions, stopping
  rule and any required prior agreement. Keep [comparison status](#attempt-and-decision-transitions)
  separate from adoption. Record interactions as separate contrasts.
  Never infer a single member's benefit from the combined result.
- One **round** contains a closed schedule of comparisons and dependencies.
  Each pair has two ordered arms. Each logical arm can have multiple physical
  attempts. Only a complete compatible pair contributes a relative gain.
- One **decision** refers to the opportunity, comparisons and exact attempts
  including failures. Include measured effect, bounds, scope, unsupported
  claims, simpler fallback, behavior differences, approval reference, retained
  changes, rollback and cleanup evidence. Account for all 13 groups.

## Identity and contents

| Record | Required fields and invariants |
| --- | --- |
| Source seal | Selected generation, bundle digest, run and catalog revision, inventory and file set digests, archive, lineage, tested cache and visible index including relevant SQLite sidecars, settings, execution guest and policy versions. Verify selected bytes before use and recheck inputs after all exits. |
| Arm build | Clean source commit, image or native binary and dependency identities, flags, solver and options, writer, device and runtime. Pin the controller and reader separately. Only declared factors can differ. |
| Matched workload | Source or fixture seal, seed streams, ordered input digest, cache construction, intended and actual split, batch sizes, draw and fitting rules, clock mode, preselected regions, alignment tolerance, warm-up and measurement boundaries, intentional differences. Freeze the intended values and record actual observations separately. |
| Replay case | Local sequence of cursor, source, page order, structure, budget, ordered visible subset and indices, bindings, external completion events, logical time and availability, model version and draw sizes as applicable. Keep qualification-only data in a separate verifier input. |
| Attempt | Round, comparison, pair, arm, repetition, ordinal, parent receipt digests, workload and build IDs, stage, status, monotonic durations, UTC start, exit and signal, error category, local artifact lengths and digests, source recheck. Never overwrite earlier attempts. |
| Timing window | Compatible endpoints, active time and report times, worker sizes and occupancy, stage deltas, input and output counts, pause markers, CPU, memory, queue and device observations with units, sample counts and missing reasons. Use distinct gate IDs for diagnostic and ordinary windows. |
| Proof of continuation | Opening, periodic and final publication identities where applicable, advance after periodic save, terminal report, verified bundle and shadow reopen, ordered continuation digest and first divergence if any. A later exit save supersedes the previous exit receipt. |
| Fitting request | Stable request ID before routing, parent request for a subset retry, ordered visible positions, first-pass rule and outcome, capacity decision, solver assignment if any, actual engine call, failure or verified answer, and costs by stage. |
| Solver comparison | Original assigned case and cluster IDs, ordinary or stress population, family, selection weight, ordered subset, agreed budgets, common first pass, both outcomes, independently verified solve flags, time components, disagreements and eligibility. See [solver rules](contracts/solver.md). |

Use canonical, versioned serialization with sorted object keys, ordered
arrays, unambiguous integer encodings and finite numbers. Bind dtype, shape,
device convention and exact tensor contents where needed. Keep raw timing
and process identities outside semantic equality. A digest locates evidence.
Validate the full underlying data at the producer and compare the first
different field on failure. A missing value carries a reason. Zero is data.

## Fitting populations

Link both worker stages to one request ID. A subset retry has a new ID
linked to its parent. Reassigning an untouched batch member after worker
loss preserves its ID. A fast worker answer or a capacity skip closes the
request without a general assignment. A solver worker can also finish
before invoking the engine. Record these counts independently.

Compare first-pass changes on all incoming requests. Compare engines on
the same frozen reference assignments, including misses and failures.
Keep changed downstream retries in the pipeline replay. A separate budget
study has its own comparison ID, limits and agreement. Never merge it into
either result.

## Worker and execution state

Identify a logical job by replay, stage, cursor and submission ordinal.
Identify each assignment by job, slot incarnation, attempt and batch index.
Process IDs can be reused. Rust owns the ordered queues, active batches,
incarnation IDs and `ordinary_since_optional` counter. Python retains
the original job and attribution by handle. Track queue entry, assignment
and start separately. On replacement, retire the incarnation, preserve
the completed prefix, record any affected failure once and requeue each
untouched member once in order. Requeueing creates no terminal outcome.
A retry or a downstream submission is a distinct linked event.

For each assignment record stage arrival, dispatch, started stamp, nominal
deadline, known frame availability, supervisor observation, actual cutoff,
ownership change and first replacement service separately. Leave readiness
unknown when unobserved. A controlled replay can specify frame availability.

Expose a consistent worker view of queued and active handles, including complete
replies awaiting collection. Use the same view for depth, pending audits,
recipient reservations, probes and capture. Resolve handles to original
jobs at the save boundary. Persist the existing sorted pending jobs,
`ordinary_since_optional` and separately tracked probes. No live slot IDs or new
queue format are required on disk.

Preserve the [`worker_scaling` report](../../src/oeis_learn/autoscale.py)
for automatic startup. It exposes `budget`, `split`, `elapsed_s`, `settled`,
`reason`, `error` and complete observation `windows`. For each observation
`worker_scaling.windows[].add` records the added lane or null. Keep
`reason` null while unsettled and `error` null without a failed launch.
Count an added slot only after successful launch and registration.
Replacing a failed process keeps its slot and pool size.
Report the effective split in settings history and restart sizing on each
automatic invocation. Fixed counts bypass the controller.

Comparison identity includes both bound executables and literal tables,
bindings, guest, rules, rewrite policy, source revision and identity, ordered
published and supplemental positions and limits. Distinguish identical,
fresh, exact reuse and interrupted or unchecked work. Record disposition,
executed count, numeric and invalid outcomes, improvements, first differing
pair and stop. Independent qualification attaches to the selected executable
under its own source, policy and ordered published positions. Preserve prior
results in their original policy. A cache hit cannot grant independent credit.

## Persistence boundaries

[Run.capture](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/src/oeis_learn/run.py#L611-L728) owns RNG states, learner
and optimizer, decoded pages and read-ahead position, pending draws, worker
jobs, milestone history, parents and ties, loop pool, novelty and attribution.
Keep one version per generated batch. Invalidate learned caches on changes
to either network. Keep prepared input reuse bound to exact immutable inputs.
Never recover a live socket, a transient buffer or a solver instance from a save.

[Archive publication](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/src/oeis_learn/state.py#L942-L994) flushes
lineage, writes the bundle, commits members, seals training state and publishes
the completion record before rotation. Preserve this order and validation
when reusing packed blocks. Retain the last complete save on incomplete writes.

## Attempt and decision transitions

1. Freeze identities and criteria before timing. A changed source, arm,
   contract or dependency invalidates reuse of affected evidence.
2. An attempt advances through preparation, execution, validation and sealing.
   Record collection status separately from guard outcomes. A completed
   measurement may contain a failed guard. Preserve it as a result.
   An interrupted or corrupt attempt cannot supply a successful arm.
3. On resume, reuse verified independent results. Repeat externally disrupted
   pairs in full. Never retry a candidate crash or failed guard as an
   external disruption. Retain the failure as evidence against that build.
   A missing mandatory result leaves that comparison inconclusive.
4. Classify each comparison as supported at its scope, rejected or inconclusive.
   A change affecting behavior is isolated pending explicit review even when
   supported. Record who approved what effect, version and rollback.
5. Record the disposition of each opportunity as adopted, measured rejection,
   retained reference or deferred with a concrete trigger. Remove superseded
   and rejected paths. Record retained proof and rollback before ordinary use.
