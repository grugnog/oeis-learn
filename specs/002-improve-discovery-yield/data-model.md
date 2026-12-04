# Data model for discovery yield

The archive still owns verified evidence and the full checkpoint owns recovery. This feature extends generation metadata and creates two kinds of optional diagnostic output. [Existing archive model](../001-discover-oeis-programs/data-model.md) · [Workstation contracts](contracts/workstation.md)

## Solver attempt and timeout

| Record and lifetime | Identity, fields and rules |
| --- | --- |
| Scheduled attempt, in memory or in existing pending work | Run ID, cursor, entry, catalog revision, canonical parameterized structure and ordered subset of visible index/value pairs. Keep decimal strings for both signed indices and values. The same cursor can retry with a different subset. Include the subset or its digest when joining attempts. |
| Active attempt, one per solver slot | Worker incarnation, logical batch, member ordinal, cursor, acknowledged monotonic start, configured duration and last known stage. The worker’s timestamp anchors the deadline even when the coordinator collects the acknowledgement late. Newly restored work receives a fresh start on its new worker. |
| Timeout receipt, carried to publication | Cursor, subset identity, elapsed duration, worker incarnation and last observed stage. Increment the existing worker failure total once and preserve the specific timeout cause. Report the last failure in ordinary progress. Store the sparse receipts since the previous publication in existing generation metadata and clear them only after successful publication. Older generations imply an empty list. |
| Selected replay case, external file | The exact request, build and settings, plus an optional complete SMT-LIB query tied to that attempt. Identify whether it was captured at the check, ended before a query, or suffered a diagnostic failure. Keep reserved terms out of every capture. |

The lifecycle is queued → assigned → acknowledged → completed or timed out. The relay stops sending batch siblings while deciding expiry. A ready completion wins once. After interruption the owner joins and drains the old relay, accepts complete replies, attributes one inconclusive outcome to the still-interrupted attempt, and puts only unstarted peers back in order. Flush pending terminal receipts before the next ordinary report or save. A crash before a complete publication resumes the previous generation’s pending work under its usual idempotent admission rules.

## Published model

The snapshot key is the run ID, generation and SHA-256 of the authoritative full checkpoint. Include model version, catalog and source revisions, architecture/feature identity, ordered vocabulary or its digest, and matching encoder/writer state dictionaries. Exclude optimizer, archive, RNGs, parents and pending jobs.

The owner freezes both halves at the same save boundary. After the generation summary commits, write a temporary compact file, flush and atomically rename it. A temporary file, stale digest, incompatible architecture/vocabulary or incomplete generation is unusable as a published snapshot. The generation number can be reused after fallback. A collector can verify the digest association against the published SQLite row even after full-checkpoint rotation. A failed optional write leaves the full save authoritative.

## Stateful edit and verified training alternative

| Entity | Relationship and validation |
| --- | --- |
| Edited program | A normal canonical program with typed locals, an initializer, a bounded loop update and a returned value derived from that update. Compose edits with fresh names and preserve old-value order when two accumulators depend on each other. Keep fitted slots in supported arithmetic. Check scope, grammar round-trip, whole-program token budget and ordinary execution limits. |
| Verified alternative | The existing key is catalog revision, entry and canonical structure. Retain the original parameterized writer target, frozen executable/binding, visible prompt and reserved count. Only a successful independent check can add the row. |
| Stateful eligibility | Cache references to eligible verified alternatives per ID. Use the parsed target to filter loop updates that could reach the returned value, respecting overwrites. Confirm a live effect with the stored binding on a bounded set of visible positions when qualifying an alternative. Both evaluations must succeed and at least one returned integer must differ when the update is neutralized. Classify lazily or at admission and reuse the result. An unconfirmed alternative remains available to the ordinary draw. |

The trial samples IDs exactly as today. Only the second choice within an ID changes. Training keeps its existing `reserved_count / 80` weight. The eligibility cache is derived from verified data and can be rebuilt. Legacy bindings can use the existing archived-structure validation logic that relates slot ordinals to the recorded literal table. No schema migration is required.

## Optional recipient audit

Keep the existing pending audit key of entry, canonical structure and assignment. For the reserved share also track the recipient ID of each outstanding reserved job. This set is bounded by the optional queue. A qualifying candidate matches all 20 visible terms, targets an ID without an accepted discovery, and has no outstanding reserved job for that ID. Account for newly accepted evidence as well as published archive membership. Only the independent audit establishes full or short status.

Inspect the whole producer hit list for the reserved class before its four slots can be consumed by ordinary hits. Keep stable order within each class, six general and two reserved outstanding slots, and the existing ordinary-check service rule. General slots remain open to other bindings and alternative structures. Preserve visible-parent updates even for skipped hits. Release reservations on completion or cancellation. A requeued unstarted job retains its reservation. Record the reserved marker in existing pending-job data and rebuild the tiny set on resume. Legacy jobs default to general. Honor already submitted work across policy changes.

## Observation window and frozen panel

A window has two complete publications from the same run and catalog, the intervening settings history and the difference in cumulative counts. Record boundary generations, model versions, code revision, wall and active time, total submissions, distinct full/short solves, first-full route counts and completed recipient audits. Additional structures and overlapping parent credit are separate measures. Retain a zero-solve window. A rate with zero denominator is unavailable.

For the external model comparison, freeze the older verified targets and fresh panel IDs, selection seed, baseline archive membership, exclusions, visible prompts, token/draw budgets, random choices and reference precision before inspecting outcomes. Score each old ID first, then average IDs equally. Freeze each novel candidate before its independent check. Record distinct verified panel IDs and draws with a visible update effect, including zeros. The result rows and snapshot references belong with the assessment, outside training.
