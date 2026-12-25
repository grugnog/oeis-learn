# Why move the discovery coordinator into Rust?

[Spec 009](spec.md) covers the coordinator work discussed after the final
Spec 008 review. Its comparison point is [merged main at
8560932b](https://github.com/grugnog/oeis-learn/tree/8560932bcab895313e4ca36937fcb3b566aa7378).
This note preserves the evidence and architectural questions for planning.

## What we know

The [third short workstation capture](../008-expand-program-discovery/results.md#third-private-system-capture-and-endurance-t275)
on `4bbe9840` measured 91.37 active seconds after 78.26 seconds of warm-up.
The figures below include the system report from that same archive, identified
by the SHA-256 in the linked results. They describe one workload before
the final changes to admission, suspension and repair.

| Observation | Why it matters |
| --- | --- |
| Result handling occupied 79.13 s of wall time and 66.59 s of coordinator thread CPU time. | Measure work done for each reply before assuming where the time goes. |
| 21,927 replies arrived in 5,031 transaction batches. Those batches took 75.26 s including 11.26 s of commit time. | About 64 s elapsed inside the batches outside the final commits. This includes validation, encoding, queries, updates and native execution. |
| 19,520 of 21,944 claims already reused reply transactions. | Compare against the existing batching and immediate refill behavior. |
| The 16 check workers were assigned for 91.5% of available time and inside jobs for 86.3%, including waits. | Distinguish computation from waiting for input, storage or collection. Faster intake may expose a second constraint. |
| 781 obligations entered and 366 retired. Pending rose from 610 to 1,025, including 153 suspended at close. Unfinished recipients rose from 321,111 to 459,838. | Count both programs and the recipients they still owe. A single large program can dominate the backlog. |
| 26 new entries, 24 from other targets. Of 161 new offers, 79 reached an update within the window. | Protect universal matching and track how long evidence takes to reach learning. Offers still unused at the end may be used later. |

The [outer batch timer](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/evaluation.py#L556) surrounds
the whole operation. It overlaps [result handling](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/run.py#L1069).
Adding these durations would double count time. Neither the 64 seconds nor
the 79 seconds estimates the saving from moving code. There is no measured
post-cutover workstation rate. Start with a matched local baseline.

## Intended ownership

The requested direction is a Rust coordinator with a small batched boundary
to the existing Python learner. Preserve the existing Rust
[supervisor and scheduler](../../crates/oeis-core/src/workers/), grammar,
fitting, matching and execution. Focus the migration on the work still done
for each reply and each recipient.

| Scope | Direction to carry into planning |
| --- | --- |
| Worker results and scheduling | Move [reply handling](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/evaluation.py#L783), [ordering](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/run.py#L837), [assignment and continuation](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/obligations.py#L460), backpressure, cancellation, suspension and explicit repair together. |
| Evidence and persistence | Move [publication](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/publication.py#L236), support changes, accounting, checkpoint coordination and recovery of work. Start with SQLite and one authoritative writer. Sharing responsibility across two independently committing writers would break the recovery boundary. |
| Training and search | Move eligibility, retained discovery state, example selection, delivery and usage accounting. Keep the [membership and update guarantee](https://github.com/grugnog/oeis-learn/blob/8560932bcab895313e4ca36937fcb3b566aa7378/src/oeis_learn/training_snapshot.py#L100) across the boundary. Assess proposal scheduling and mutation separately against their measured cost and reproducibility. |
| Model and operations | Retain Python for PyTorch inference, gradient and optimizer work, model serialization, command handling, monitoring and reporting. Keep CPU, HIP, all three device decoder choices and portability to separate device memory. |

## Alternatives worth comparing

- Compare the [current worker messages](../../src/oeis_learn/native_workers.py)
  and compressed evaluation payloads with direct worker delivery, compact
  typed binary data and batched exchanges through the existing PyO3 boundary.
  Account for copies, large replies, shared storage and decoding on both ends.
- Compare prepared and grouped writes and retained scheduling state against
  the current durable path. Measure memory traffic, recovery cost and repeated
  reads before expanding caches. A replacement database service is outside scope.
- Compare bounded fixed and adaptive work per reply on small, large and
  long-running checks. Measure worker service, cancellation delay, fairness,
  visibility of early results and later drain together.
- Compare ordered batch handling with concurrent preparation and a coordinator
  that can progress during model work. A reply may be prepared early. Its
  effects still need a definite order relative to a fit, withdrawal, draw,
  model update, save or stop. Include failures after weights change and before
  their use is recorded.

Prefer local comparisons that isolate one cost, then test retained changes
together. Reuse the [matched CPU replay](../008-expand-program-discovery/results.md#matched-cpu-replay-t269t273),
[pressure and recovery cases](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279)
and [existing profile protocol](../008-expand-program-discovery/contracts/validation.md#evidence-lifecycle-and-hip).
Reconstruct a workload from aggregate rates only as a labeled sensitivity
case. A short workstation check is justified if device overlap, shared memory
bandwidth or a changed device interaction would alter the decision.
