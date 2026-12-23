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

## Implemented CPU trial

The [CPU checks](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-12-cpu-checks) build the optional
`cache-trial` feature. Ordinary builds have neither LMDB nor the native
trial entry points. The only Python trainer change in this phase extracts
the existing cache counters for both implementations. Timing still uses
the existing opt-in settings.

- [The pool adapter](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/pool.py) configures
  the spawned worker entry point for either manager. It uses the existing
  worker loop and establishes the comparison identity before the first
  lookup. `indexed=(32, True)` keeps 32 programs per runtime and resolves
  Wasmtime imports ahead of use. The unconfigured runtime retains four
  programs and the original linker.
- [The service](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/owner.py) spawns one process.
  Its Python event loop accepts up to 64 private Unix socket clients.
  It groups complete requests already waiting for the next event loop
  turn, up to 32 requests or 16 MiB of key and value bytes. It adds no
  collection delay. [The Rust owner](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/crates/oeis-core/src/cache_trial/binding.rs)
  invalidates affected slots, applies each group to an exclusive SQLite
  connection, then publishes the final state. Each restart opens a new
  private LMDB directory. A full map discards hot entries as a group.
- [Clients](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/cache_trial/client.py) share one read-only
  mapping per worker process. The default 256 MiB map is a size bound.
  Mapped pages use the host filesystem cache. Hits still copy packed
  bytes, verify integrity and produce a fresh Python object. Measure
  bandwidth before projecting a benefit on a shared-memory workstation.
- A worker can own one active computation. A follower waits up to 250 ms,
  then checks SQLite and can compute independently. Losing a connection
  or finishing a job releases the claim. A 30-second socket timeout or a
  partial reply closes that connection. A failed writer invalidates the
  trial. Reopen SQLite in a fresh service to recover acknowledged records.

For a reference replay, pass the manager's usual arguments to the adapter.
For the writer control, open the service around the pool using
`service(path, map_bytes=0, singleflight=False)`. Pass the result as
`config`. Enable the mapping and duplicate suppression independently
by omitting the corresponding overrides. Keep the owner alive until the
pool closes. Use a different private database for every arm. The
[integration test](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/tests/test_cache_trial.py) shows both managers
using the standard trial capture.

## Disposition

[The measurements](results.md#combined-replay-t233) justify retaining
the single writer and LMDB as separate CPU controls. Long write stalls
improved under forced concurrency. The mixed results leave open whether
the service pays for itself. Keep the reference as the ordinary path
and retain the Rust manager for further comparison. Redis, Valkey,
redb, iceoryx2, sharding and alternate routing introduce no runtime
dependencies or switches. Any future experiment should isolate the
writer cost and compare both managers before combining them on hardware.
