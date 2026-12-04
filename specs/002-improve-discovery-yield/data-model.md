# Data model for discovery yield

The archive still owns verified evidence and the full checkpoint owns recovery. This feature extends generation metadata and creates two kinds of optional diagnostic output. [Existing archive model](../001-discover-oeis-programs/data-model.md) · [Workstation contracts](contracts/workstation.md)

The field labels group related values for the implementation tasks. Each record’s description gives its representation and lifetime.

## Solver attempt and timeout

| Record and lifetime | Identity, fields and rules |
| --- | --- |
| Scheduled attempt, in memory or in existing pending work | `ScheduledAttempt.identity` comprises run ID, cursor, entry and catalog revision. `ScheduledAttempt.structure` is the canonical parameterized program. `ScheduledAttempt.visible_pairs` is the ordered subset of original signed index/value pairs, both encoded as decimal strings. The same cursor can retry with a different subset. Include the subset or its digest when joining attempts. |
| Active attempt, one per solver slot | `ActiveAttempt.identity` ties the worker incarnation, logical batch, member ordinal and cursor together. `ActiveAttempt.started_ns` is the acknowledged monotonic start, `ActiveAttempt.deadline_seconds` is the configured duration, and `ActiveAttempt.stage` is the last known stage. The worker’s timestamp anchors the deadline even when the coordinator collects the acknowledgement late. Restored work receives a fresh start on its new worker. |
| Timeout receipt, carried to publication | `TimeoutReceipt.attempt` identifies the cursor, subset and worker incarnation. `TimeoutReceipt.elapsed`, `TimeoutReceipt.stage` and `TimeoutReceipt.cause` record the elapsed duration, last observed stage and specific timeout cause. Increment the existing worker failure total once and report the last failure in ordinary progress. `Generation.timeout_receipts` holds the sparse receipts since the previous publication in existing generation metadata. Clear them only after successful publication. Older generations imply an empty list. |
| Selected replay case, external file | `ReplayCase.request` preserves the exact visible-only input. `ReplayCase.provenance` identifies the build and settings. `ReplayCase.query` holds the optional complete SMT-LIB query tied to that attempt. `ReplayCase.capture_status` distinguishes a capture at the check, a pre-query outcome and a diagnostic failure. Keep reserved terms out of every capture. |

The lifecycle is queued → assigned → acknowledged → completed or timed out. The relay stops sending batch siblings while deciding expiry. A ready completion wins once. After interruption the owner joins and drains the old relay, accepts complete replies, attributes one inconclusive outcome to the still-interrupted attempt, and puts only unstarted peers back in order. Flush pending terminal receipts before the next ordinary report or save. A crash before a complete publication resumes the previous generation’s pending work under its usual idempotent admission rules.

## Published model

`PublishedModel.key` is the run ID, generation and SHA-256 of the authoritative full checkpoint. `PublishedModel.compatibility` includes model version, catalog and source revisions, architecture/feature identity and ordered vocabulary or its digest. `PublishedModel.weights` holds the matching encoder/writer state dictionaries. Exclude optimizer, archive, RNGs, parents and pending jobs.

The owner freezes both halves at the same save boundary. After the generation summary commits, write a temporary compact file, flush and atomically rename it. A temporary file, stale digest, incompatible architecture/vocabulary or incomplete generation is unusable as a published snapshot. The generation number can be reused after fallback. A collector can verify the digest association against the published SQLite row even after full-checkpoint rotation. A failed optional write leaves the full save authoritative.

## Stateful edit and verified training alternative

| Entity | Relationship and validation |
| --- | --- |
| Edited program | In the existing canonical tree, `Program.locals` declares typed locals, `Program.body` initializes and updates them in a bounded loop, and `Program.result` reads the updated value. Compose edits with fresh names and preserve old-value order when two accumulators depend on each other. Keep fitted slots in `Program.parameters` in supported arithmetic. Check scope, grammar round-trip, whole-program token budget and ordinary execution limits. |
| Verified alternative | `VerifiedAlternative.key` is the existing catalog revision, entry and canonical structure. Retain the parameterized writer target in `VerifiedAlternative.target`, frozen executable/binding in `VerifiedAlternative.executable`, visible prompt in `VerifiedAlternative.prompt` and evidence length in `VerifiedAlternative.reserved_count`. Only a successful independent check can add the row. |
| Stateful eligibility | `StatefulEligibility.by_entry` caches references to eligible verified alternatives per ID. Use the parsed target to filter loop updates that could reach the return, respecting overwrites. `StatefulEligibility.witness` is a live effect with the stored binding on a bounded set of visible positions. Both evaluations must succeed and at least one returned integer must differ when the update is neutralized. Classify lazily or at admission and reuse the result. An unconfirmed alternative remains available to the ordinary draw. |

The trial samples IDs exactly as today. Only the second choice within an ID changes. Training keeps its existing `reserved_count / 80` weight. The eligibility cache is derived from verified data and can be rebuilt. Legacy bindings can use the existing archived-structure validation logic that relates slot ordinals to the recorded literal table. No schema migration is required.

## Optional recipient audit

`RecipientAudit.key` is the existing pending audit key of entry, canonical structure and assignment. For the reserved share also track `RecipientAudit.recipient`, the ID of each outstanding reserved job. This set is bounded by the optional queue. A qualifying candidate matches all 20 visible terms, targets an ID without an accepted discovery, and has no outstanding reserved job for that ID. Account for newly accepted evidence as well as published archive membership. Only the independent audit establishes full or short status.

Inspect the whole producer hit list for the reserved class before its four slots can be consumed by ordinary hits. Keep stable order within each class, six general and two reserved outstanding slots, and the existing ordinary-check service rule. General slots remain open to other bindings and alternative structures. Preserve visible-parent updates even for skipped hits. Release reservations on completion or cancellation. A requeued unstarted job retains its reservation. Store `RecipientAudit.reserved` in existing pending-job data and rebuild the tiny set on resume. Legacy jobs default to general. Honor already submitted work across policy changes.

## Observation window and frozen panel

`ObservationWindow.endpoints` identifies two complete publications from the same run and catalog by generation and model version. `ObservationWindow.settings` covers code revision and intervening settings history. `ObservationWindow.time` records wall and active time. `ObservationWindow.counts` takes differences in total submissions, distinct full/short solves, first-full route counts and completed recipient audits. Additional structures and overlapping parent credit are separate measures. In `ObservationWindow.rates`, retain a zero-solve window and mark a rate with zero denominator unavailable.

For the external model comparison, `FrozenPanel.selection` records older verified targets, fresh panel IDs, selection seed, baseline archive membership and exclusions. `FrozenPanel.inputs` records visible prompts, token/draw budgets, random choices and reference precision. Freeze both before inspecting outcomes. Score each old ID first, then average IDs equally. Freeze each novel candidate before its independent check. `FrozenPanel.outcomes` records older-target retention, distinct verified panel IDs and draws with a visible update effect, including zeros. The result rows and snapshot references belong with the assessment, outside training.
