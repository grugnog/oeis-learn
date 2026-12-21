# Phase 12 implementation plan for execution and storage

[Comparison](results.md#backend-comparison-t226) · [Tasks](tasks.md#phase-12--reduce-repeated-execution-and-cache-contention-on-cpu) · [Acceptance](contracts/trials.md#timing-and-claims)

## Decision and boundaries

Select LMDB as a bounded shared read layer. Keep the local scheduler,
independent worker processes and the existing SQLite evidence file. Run
only on private CPU copies. The reference trainer needs no service,
runtime switch or new installation. The active store must have one
writer throughout the experiment. Never attach to live history.
A new owner starts with an empty mirror. SQLite WAL and full synchronous
commit still decide whether a write succeeded.

| Owner | Responsibility | Lifetime |
| --- | --- | --- |
| Trainer | Submission, priority, capacity, receipts, RNG, model version, autoscaling, timeouts and save cut | Existing run |
| Each worker | Typed checks, current source identity, canonical key, indexed execution, proof and independent credit | Killable process |
| LMDB | Read-only worker views of complete records in the private run directory | Disposable, rebuilt on restart |
| Native writer | Serialize mutations and batch concurrent requests on one SQLite connection | Close after workers and drain accepted writes |
| SQLite | Completed records keyed by fingerprint **and full identity**, value integrity and conditional removal | Existing tested-v2 format |

## Request path

1. Prepare the canonical key once per logical operation. Include stage,
   policy, binding, rules, guest, source and ordered inputs as today.
   A fingerprint only finds a possible entry. Check the entire key and
   packed value checksum before decoding. Keep semantic validation,
   source rechecks, coverage and independent qualification in the caller.
2. On a shared miss consult the authoritative store. Coalesce concurrent
   computations for the same exact key. Recheck after waiting. A failed
   producer cannot strand a follower or install a negative answer.
   Preserve independent receipts. Never wait for a second key while
   holding the first. A bounded bypass may repeat work safely.
3. Route insert, conflicting evidence and observed-value deletion through
   one owner. Invalidate the affected shared slot before a mutation. Reply
   only after commit. Populate the mirror from confirmed SQLite results.
   On capacity pressure drop disposable entries. On an unrecoverable
   service error surface the failure and discard the private mirror.
   A late rejection must leave a newer repair intact.
4. Keep the native per-index cache scoped to one guest and full lowered
   program. Compare bounded capacities while preserving fresh execution
   state and every execution limit. Reuse resolved Wasmtime metadata
   only where imports and types agree. Measure extra memory and
   locality. Keep cross-process transfers at whole-result granularity
   unless finer sharing has evidence. Model affinity without reordering.

## Implementation order and acceptance

First test replay and isolation. Exercise a single writer alone, the
shared cache, miss coalescing, and indexed reuse independently. Compare
sharding as a disposable storage control. Then combine with each
manager on the same CPU jobs, with cold and populated stores. Account
for helper CPU, traffic, waits, failures, setup, shutdown and restart.
Include conflicts, malformed records, eviction, killed workers, old
stores and delayed consumers. Require equal verified outcomes and
ordered work. Use the group K, B and I guards. A read microbenchmark
cannot pass them. Record adverse and inconclusive observations.

No shared host/device memory or GPU API is required. Charge copies and
worker CPU in the next mixed hardware assessment only after discussion.
Retain Rust scheduling for the combined retest. Any scheduling change,
weaker durability, default switch or fourth workstation round needs a
separate decision. Roll back by closing the private run and using the
unaltered reference on its original complete save.
