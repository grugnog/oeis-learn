# What the run keeps

**Phase 12 design.** This policy applies to new writes after acceptance.
It grants no permission to prune existing saves. The changes to the
import and to future training solve different problems. Measure them
independently under [the comparison contract](measurement.md#retention-comparison).

## The historical minimum

Use the [format-5 producer](https://github.com/grugnog/oeis-learn/blob/77a85be54ed44f253838d227d430162137db060b/src/oeis_learn/state.py#L25-L65)
and its [audit payload](https://github.com/grugnog/oeis-learn/blob/77a85be54ed44f253838d227d430162137db060b/src/oeis_learn/state.py#L954-L979)
as a field checklist. The actual input remains Spec 007 **format 6**,
including referenced history. Import directly. Preserve all available
source facts, optional fields and original order. Report missing historical
inputs honestly. Do not invent older records or add a format-5 importer.

| Keep permanently | Why it survives |
| --- | --- |
| Original run, revision, generation, counts, summaries, digests, manifests, representative membership, first solutions, tags and seals | Reproduce reports and identify the original discovery even after withdrawal. |
| Every qualification audit, including partial, below-threshold, failed, interrupted and limited results, signed positions, splits, prompt, target, source, counts, stops, witnesses and predictions | Reproduce the original result under its own rules. Preserve optional attempt, origin, threshold, rebuild and loop-witness fields. |
| Bound programs, constants, WASM, guest and rules, originals, proposed and selected rewrites, comparison evidence and lineage | Replay, repair and requalify without relying on transient workers or caches. |
| Existing exact template keys with period and generation, repeat samples and fitted structure identity | Recover prior variety reports. Keep keys once in the archive. Exact mode stays the default. A separate US6 approval may change future counting only. |
| New coverage, first failures and unresolved positions, changes in eligibility and why, independent suppliers, revocations and repairs | Resume extended checks, prevent double credit and withdraw only the affected support. |
| Generation scoring assets and compact ordered learning receipts for recorded steps, including versions, draw boundaries and support IDs | Reproduce historical scores and validate the learning chain without retaining duplicate batches or every optimizer image. Preserve gaps in old coverage. |
| Compact admission receipts, exact counters and inputs behind a published result, policy review, retained candidate or disputed outcome | Reject conflicting deliveries and keep corrections and reviews reproducible. |

Keep each fact once per independently recoverable store. Sealed references
can carry large values. A derived index may be rebuilt when its cost and
ordering have been verified. Never let rebuilding change the historical
winner, weights or credit.

## What can be smaller

A solver that found **no assignment** produced no runnable program.
A runnable program that later failed qualification produced scientific
evidence. Only the former is eligible for the reduced failure receipt.

| Class | Contents | Lifetime |
| --- | --- | --- |
| Statistics | Routine solver outcomes and handoffs, failure reasons, retries, completed empty screens, reuse, worker events, waits and service distributions | Persist exact event totals and bounded histograms by generation and low-cardinality categories already observed. Keep the current monitor, attribution and backlog semantics. No permanent timing row or full message per event. |
| Diagnostic examples | Selected terminal no-assignment inputs, redundant empty-screen explanations and transient worker failure context | Keep a small local sample for up to 24 hours by default. It is optional and may be incomplete. |
| Operational records | Pending or parked checks, grants, leases, delivery queues, visible scores and edit candidates, search state, retries, review and repair requests | Keep fully usable until durable completion or transfer and release of the last owner. Age never settles work. Archive any evidence before releasing scratch. |
| Restart data | Learner, optimizer, RNG, coordinator and matching work state | Keep the latest two independently usable saves and any extra pinned dependencies. Retain older scoring and evidence assets. |
| Rebuildable data | Decoded caches, derived page orders, temporary sorts and redundant projections | Evict under pressure after verifying a deterministic fallback. Include reconstruction in the timing and capacity reports. |

**Precedence.** Evidence and live dependencies always win. A fitted
program with no visible hits still needs its exact binding, origin score
and ordered identity wherever required for edits, retries or rescreening.
Preserve a complete screen proof or rescreen. A gap is unfinished work.
Never store a negative row for every catalog entry. Keep every hidden
failure and simplification counterexample. A request under investigation
must acquire its own durable inputs before optional detail can disappear.

## Failed deliveries

The [existing admission check](../../../crates/oeis-core/src/discovery/admission.rs)
compares compressed failed bytes and their digest. Preserve that check
and the original bytes for existing receipts. For **new** terminal
no-assignment attempts, use a separately versioned receipt with the
run/cursor identity, order, outcome, codec, encoded length and digest
of the canonical delivery. Check the same frozen encoding on retry.
Keep full inputs while any retry, recovery, repair or evidence owner
needs them. Commit the receipt and counter delta in the same transaction.
A rolled-back batch leaves neither. A retry adds nothing. A changed
outcome or input is a conflict, including after relocation or expiry.

This trades exact byte comparison on new settled failures for digest
comparison, as on successful admissions. A receipt cannot reproduce an
arbitrary failed solver input. An optional sample must never decide a
retry. Reject an unknown version, missing required payload or damaged
receipt. Never infer the new version from a null payload. Keep a full
byte comparison for any path that cannot safely use this contract.

## Optional runtime capture

Proposed `oeis-learn run --attempt-sample-hours H` and
`OEIS_ATTEMPT_SAMPLE_HOURS` in `scripts/run-hip.sh` use nonnegative
whole hours per invocation. Default 24 covers an overnight run.
Zero disables sample construction and writes. The same flag works on
resume without migrating state. It has no effect on counters, required
receipts, evidence, `--log-progress` or explicitly requested profiles.

- After the relevant transaction commits, sample by known reason
  and solver without drawing training randomness. Store only local,
  allowlisted visible inputs and reason codes. Exclude hidden terms,
  credentials and unrestricted log text. Use a private, disposable
  directory outside saves, stage inventories, exports and profile clones.
- Start with a shared **1 MiB of encoded examples per UTC hour per state**,
  including restarts. Prefer rare outcomes. Count omitted and oversized
  samples. Measure and tune this trial budget locally. Skipping diagnostics
  must never delay a save or fail training.
- Record capture and expiry in UTC. Never serve expired examples. Sweep
  at startup, hourly and on clean stop, including when capture is disabled.
  Stopped runs can retain files until next startup. Disabling stops new
  writes and leaves old deadlines intact. Do not extend a recorded expiry
  on restart. If the clock is uncertain, suspend sampling and sample
  reads and defer cleanup until expiry can be trusted.
  Limit removal to owned sample files. Do not traverse links or edit user
  logs, exports or evidence. No secure-erasure guarantee.
- Report effective settings, coverage, dropped samples and deferred
  cleanup. Distinguish missing optional detail from a missing proof.
  No automatic expiry applies to independent operator captures.

## One event, one record

On the 9,049-event [calibration cut](../capacity.md#marginal-cost-of-another-occurrence)
all events were reusable. Five groups of tables and indexes occupied
19.76 MB of a 34.32 MB SQLite checkpoint. These are gross allocations.
Reducing future failed-fit detail cannot shrink that import.

1. **Archive.** Append immutable source occurrences in original order.
   Give each one a local ordinal, stable public identity, generation,
   original recipient, origin and shared evidence references. Append
   current decisions and changes as ordered records referencing the
   occurrence and policy epoch. Keep authoritative link exceptions,
   comparison owners, ties, withdrawals and alternative support explicit.
2. **Working database.** Keep current support, hot donor and review
   indexes, active obligations, counter and learner state, receipt lookup
   and the unsealed tail. Refer directly to imported occurrences. Derive
   historical proposal IDs, selection, origin summaries and publication
   records on demand with the existing canonical encoding. Store a value
   when reconstruction cannot be exact. A repeated event is still distinct.
   Avoid a second full proposal per import or an origin × recipient product.
3. **Checkpoint.** Freeze a verified archive range and active state together.
   Reuse old immutable segments within each independent replica. Publish
   a new marker only when every required file is durable. Neither recent
   pair may depend on the other's sole copy. Apply the [pin and retirement
   rules](storage.md#save-and-reclamation-experiments) to every transition.
   A reader sees all of a publication or none of it.

First measure compact relationships in SQLite. Then isolate the savings
from immutable segments and compare sharded Parquet on the same facts.
Retain a compact standalone control. Choose one production layout only
after measuring reads, saves, recovery and all physical copies.
