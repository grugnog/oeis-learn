# Profile evidence model

[Plan](plan.md) · [Collection contract](contracts/collection.md) · [Review contract](contracts/review.md)

These are transient observations and profiler files. The learner's archive,
history, training snapshot, qualification rules and resume format stay
unchanged. Local identities can be richer than the compact export.

## Profile, pass and attempt

| Record | Identity and fields | Relations and invariants |
| --- | --- | --- |
| Profile | Schema version, profile ID, source manifest digest, code and image digests, runtime and hardware, normalized options, schedule, creation time | One stopped installation and workload. A different starting identity requires a new profile. |
| Source | Launch selection, catalog revision and file inventory, run ID, archive head and bundle hash, state, history, indexes, caches and sidecars with relative role, size and SHA-256 | Verify inventories before copying and on final recheck. Resolve the head on a copy. Record an absent optional file explicitly. |
| Pass | Kind, requested duration, timing mode, required inputs, capability results, effective worker counts, dependency keys, selected attempt ID | One ordinary pass owns the full profile's worker split. Each diagnostic references that split and the same source. Calibration references the selected shape digest and environment. |
| Attempt | Pass ID, increasing attempt number, start and end, stage intervals, owner identity, tool versions, coverage, failures, exit and save evidence, raw file inventory | One writable clone at a time. An attempt belongs to one pass. Keep prior attempts visible. An absent terminal receipt cannot authorize reuse. |
| Artifact | Attempt, logical role, byte size, schema or format, digest, record ranges, retention and sensitivity | Raw files stay local. The portable reference identifies a file and range without absolute paths. |

Store the current stage monotonically within each attempt. A planned learner
moves through preparation, restore, warm-up, measurement, drain, validation
and sealing. Calibration skips the learner lifecycle. An interruption leaves
the last stage and any raw files. Reconcile abandoned attempts under the
output lock. A new attempt always starts at preparation.

A terminal result is `completed`, `limited`, `failed` or `interrupted`.
Keep measurement validity, capture completion, source verification and
reusability separate. A clean short capture can be complete as a recording
and limited for inference. A failed learner cannot supply the ordinary
denominator. A missing optional capability has a recorded reason and scope.
The [collection rules](contracts/collection.md#resume-and-failure) govern
which dependencies can be reused.

## Clock, window and measurement

Use integer nanoseconds on a monotonic clock per pass. Record clock source,
unit, resolution, anchor pairs, estimated transformation and residual bounds
for each other clock. UTC locates logs. It never orders concurrent events.
A window uses half-open bounds `[start, end)`, a pass and attempt ID, phase,
settings period, active clock scope, endpoint IDs, covered subintervals,
drop counts and timing uncertainty. Keep original active seconds at their
reported precision. Look up durations only within a compatible clock domain.

Each measurement stores a metric ID, dimensions, unit, population, window,
value or numerator and denominator, provenance and quality. Distinguish
observed, sampled, modeled, bounded and unavailable quantities. A missing
value carries a reason. A measured zero is valid. Preserve count, sum,
minimum, maximum, fixed histogram edges, counts and overflow for delays.
Use the bin containing rank `ceil(p × n)` for percentile bounds. Show open
ends for censored observations. Subtract compatible cumulative bins before
estimating percentiles. Keep samples outside the window in separate groups.

## Work and outcomes

| Entity | Key and relationships | Validation |
| --- | --- | --- |
| Proposal | Session and cursor, source, route, originating cursor for a recipient, page and proposal model version | Count a submission at its existing decision point. Preserve inherited and unknown origins. One proposal may cause several jobs. |
| Job attempt | Proposal or recipient, stage, retry number, pool, worker incarnation, batch and member | One dispatch can have multiple replies. Track audit publications independently of eventual batch status. |
| Frame and wake | Direction, connection, frame sequence, bytes, member set, relay and wake IDs | A shared frame or coalesced wake has one physical cost. Associate all members without multiplying that cost. |
| Outcome | Item, cause, stage, cache disposition, acceptance, qualification band, source and route | Count the first-ever qualifying ID at the existing discovery event. Each marginal breakdown sums to that count. Rechecks and historical qualifications earn no extra credit. |
| Training batch | Session, update sequence, page links, versions consumed and published, draw and example counts, shape group IDs | Buffered work retains its original version. Relate forward, backward and optimizer work to the actual batch. A bypass has no invented transfer. |
| Publication | Generation, trigger, capture, pack, write, sync, commit, verification, export, rotation, bytes, peak sample, last and next useful work | Distinguish hourly saves, exit saves and shared purposes. Record pending or unobserved continuation. Link a save to the same generation only once. |

Track each stage's opening outstanding items plus new entries against its
terminal exits and closing outstanding items. A retry closes one attempt
and opens another. Transfers between stages, extra recipients and skipped
work have separate flows. Record late, duplicate and unresolved replies
and any residual. Count completed members before timeout. For interrupted
members use the watchdog cutoff or an explicit bound. Do not assign
replacement or join time to execution. Keep per-item records local and
export balances, distributions and selected anonymous event sequences.

## Time and resources

- A span has a parent, thread, work reference, begin and end, thread CPU
  readings and reason. Count calls on entry. Split exclusive time at
  nested transitions and clip at window edges. Keep inclusive durations
  separately. GC has generation and thread, and intersects parent time.
  Mark missing endpoints and censored update gaps.
- A resource sample has a scope (thread, process, pool, cgroup, device or
  machine), role, identity, timestamp and counters or gauges with units.
  Use PID and start tick plus thread identity and worker incarnation locally.
  Split series on replacement, reset or loss. Record sensor cadence and
  coverage. A sampled peak is a lower bound.
- A trace activity has a clock, interval, kind, device, stream, issuer,
  correlation and parent keys, batch, operation and optional byte count.
  A dependency links two activities with a rule and confidence. Keep
  unmatched or ambiguous edges explicit. Each observed gap carries its
  neighboring activities and outstanding submissions.
- A calibration group stores operator, direction, dtype, dimensions, layout,
  padding, gradient needs, occurrence count, selection reason, modeled
  work and bytes, repetitions, timing domain, pressure and counter readings.
  Rates reference compatible capacity measurements and their units.

## Findings

Each finding has a stable ID, area, evidence references, population,
frequency, exposed time or reason unknown, alternatives, limitations and
decision. Quantified findings retain the limiting path, overlap group,
capacity assumptions, scenario inputs and bounds. Preserve complexity,
risk and uncertainty as independent judgements. Link each proposed action
to its smallest distinguishing test and the result that would change the
decision. A revision identifies the evidence manifest and analysis version.
Changing an interpretation never rewrites a capture.
