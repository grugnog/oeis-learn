# Implementation Plan — Reduce discovery storage

**Branch** `010-reduce-discovery-storage` · **Date** 2026-12-25 · [Specification](spec.md)

**Input** [Workstation observations and code review](research.md) against
[merged main](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614).

## Summary

**Start with the stopped import.** Preserve compact format-6 objects through
publication and keep each event as an ordered record of references and
decisions. Then use the same representation for repeated live proposals.
Measure peak space including recovery at every step. Keep the selected Rust
coordinator and its current saving strategy as the control.

The proposed short answer to the catalog question is **yes for a completed
visible screen**. Store the exact catalog and evaluation identity, completion
and survivors. An empty list is meaningful only with that proof. A timestamp
cannot establish coverage. The matcher already avoids individual rows for
visible misses. Later failures, unresolved evidence and origins have distinct
uses. Of the 40,100 observed historical events, 39,618 were positive
re-attestations. That makes compact history the first place to reduce disk use.

**Keep performance decisions separate from byte savings.** Compare the
same arrivals through drain and save, then check sustained completions
and actual learning steps on a populated run. The [historical timing
check](timing_probe.py) shows why. Even a same-build comparison that
averaged close to parity could not rule out a 9.2% increase in elapsed
time. Calibrate first and withhold a decision when the data are noisy.

The [layout](probe.py), [binary WASM](wasm_probe.py), [learning
step](step_probe.py) and timing probes run now without touching a save.
Production formats and commands remain unchanged.

## Technical Context

| Area | Choice |
| --- | --- |
| Project | Local Linux training CLI and isolated workers on CPU and HIP. Use the pinned [toolchain](../../rust-toolchain.toml), [native extension](../../crates/oeis-core/Cargo.toml) and [Python environment](../../pyproject.toml). |
| Runtime | Rust 2021, PyO3, rusqlite with the bundled SQLite, Wasmtime, CPython 3.12+ and PyTorch. Keep one owner for writes and one SQLite library per file per process. |
| Storage | Mutable work database and journal, immutable evidence, paired recovery, read-only source and catalogs. Try typed rows, local IDs, canonical bytes and existing codecs before adding dependencies. |
| Tests | Cargo, installed-wheel pytest, legacy fixture, independent direct WASM comparisons, deterministic replay, injected failures, matched CPU and workstation runs. |
| Scale | 29,970,545 legacy events, 5,000-position stress layouts, uncapped longer files, thousands of recipients per program and hundreds of thousands of pending recipients. |
| Goals | SC-001–009. Fit the device through the next save. Require elapsed time ≤103%, checks and learning rates ≥97%, and CPU per unit, p95 loads, saves and restore ≤105% of the reference under their respective confidence bounds. |
| Constraints | Preserve exact public behavior, one-action restart, previous recovery, scheduling, ordered releases, training and checkpoint cadence. No service or policy change. |

## Constitution Check

[Constitution 4.0.0](../../.specify/memory/constitution.md) applies before
and after design. These are design checks. Implementation must provide the
evidence in the [validation contract](contracts/measurement.md).

| Principle | Before design | After design and required proof |
| --- | --- | --- |
| I. Catalog learning | Preserve independent draws, model versions, full catalog and legal fitting. | Pass by design. Compare proposals, data order, RNG, structure and fitted runnable programs in replay. |
| II. Exact original positions | Preserve pinned split, signed arbitrary precision, every pair, first stop and original policy. | Pass by design. Reconstruct legacy layouts exactly. Verify unlimited authenticated ends, changed sources, all five bands, partial and limited results against the oracle. |
| III. Evidence weight | Keep at least 20 consecutive published pairs, complete source and at least one held-out pair for verified training. | Pass by design. Check weights, visible masks and errors after mismatch, edits, credit and absence of hidden feedback. |
| IV. Workstation time | Keep batched Rust processing, overlap and in-memory updates. | Pass by design. Check charged CPU, sustained checks and applied steps as well as full drain and durable save. Reject unaccounted work or order-sensitive performance claims. |
| V. Failures and restart | Preserve bounded attempts, all obligations and complete paired predecessor. | Pass by design. Test crash boundaries, isolated damage, exact retry, fresh restore and rollback. |
| Simplification and search review | Preserve originals, versions, assignment, evidence, selected replacements and quarantine. | Pass by design. Compare withdrawals, independent support and repair under both readers. Proposal policy stays fixed. |

## Project Structure

### Documentation

- [Specification](spec.md), [quality checklist](checklists/requirements.md)
  and [work breakdown](tasks.md).
- [Measurements and decisions](research.md), [logical records](data-model.md),
  [migration and recovery contract](contracts/storage.md),
  [Rust importer and relational layout](contracts/native.md),
  [performance gates](contracts/measurement.md) and [validation guide](quickstart.md).

### Source code

| Responsibility | Existing surfaces to change or validate |
| --- | --- |
| Capacity | `scripts/profile_report.py`, `profile_capture.py`, `src/oeis_learn/migration_io.py`, `cli.py` and monitoring. |
| Import | `format6.py`, `migration.py`, `migration_stage.py`, `evidence.py`, `qualification.py` and `publication.py` in `src/oeis_learn/`. |
| Live path | `crates/oeis-core/src/matching/`, `discovery/`, `training_seal.rs` and Python schema, evaluation and reader adapters. |
| Recovery and readers | Native store/recovery, `state.py`, `checkpoint_pages.py`, listings, replay, review, related results, rewrite repair, training snapshots and profile clones. |
| Validation | `tests/fixtures/`, `tests/test_*.py`, native unit tests, isolated benchmark driver and results under this feature. |

## Delivery sequence

At each phase exit, investigate missed thresholds, make reasonable fixes
and retest. If a miss or inconclusive result persists, **pause and ask
the operator** before advancing or deciding to drop the change. Follow the
[operator decision procedure](contracts/measurement.md#unresolved-thresholds).

### Phase 0 — Establish the reference and the capacity limit

1. Freeze the current release, test corpus, settings and arrival orders.
   Capture a cold start, steady training, pressure, drain, five saves, restore,
   activation and failure recovery. Record space as well as time.
2. Break down allocations by file, table, index and repeated field. Compare
   bytes written, allocated, reclaimable and retained. Count distinct values,
   sharing, fan-out, updates and lookup rates. Record the largest contributors
   and their required readers. Publish aggregate results only.
3. Sample a stopped input before rebuilding. Show which device fills first
   at each phase and when to stop. Give the operator this diagnostic even
   if every subsequent optimization is rejected.
4. Distinguish activation from repack before estimating. Report clear
   activation blockers early. Include capacity for the next save and
   measured continued growth over a stated horizon, initially 24 hours.
   Keep these outcomes distinct when training data are unavailable.
5. Calibrate the paired tests on the intended host. Exercise controlled
   delays, changed work, missing saves, order effects, zero completions
   and queue growth. Freeze the comparison manifest and decision rules
   before comparing any candidate.

**Exit** A reproducible baseline, tested pressure stop and credible peak range.
Reorder experiments if the measured ranking differs. Keep acceptance targets fixed.

### Phase 1 — Compact stopped import and prove installation (first capacity release)

1. Add a versioned reader and a canonical logical export before changing writes.
   Preserve legacy verification and ordinals. Build a differential oracle that
   catches changed bytes, order, owners and intermediate decisions.
2. Implement the [Rust migration engine](contracts/native.md) in
   `oeis-core`. Port the ordered format-6 read, validation, reassessment and
   publication loop, with binary WASM, narrow foreign keys and page-oriented
   resolution. Retain Python CLI, Torch loading and installation orchestration.
   Compare same-layout Rust and Python before combining changes.
3. Implement the dictionary **inside the working database first**. Hash and
   store authenticated raw objects once, map source IDs, and stream occurrence
   references into narrow indexed rows. Test whole qualifications, factored
   layouts and selective cold compression individually. Preserve explicit
   exceptions when links can be represented by shared evaluation ownership.
4. Profile duplicate lookups, evidence encoding, hashing, band changes, page
   writes and index builds independently. Compare ordered multi-row insertion,
   staged set-based joins and a bounded per-entry summary. Retain conflict,
   withdrawal and ordered paths wherever a bulk operation would change them.
   Parallelize only measured independent work. Bound reorder memory by bytes.
5. Move the private rebuild to committed verified chunks. Bind progress to
   frozen inputs, including inbox and catalog originals. Finalize indexes,
   reconcile and verify a fresh restore before issuing approval. Install
   directly from the sealed stage. Keep the existing destination lock,
   verification and rollback guarantees.
6. Test both legacy migration and current epoch activation. Introduce a
   separate same-policy repack for existing paired saves. It must include
   zero-hit attempts, failures, pending work and prior checkpoints. Do not
   rely on walking verdicts for this conversion. Check a second repack.
7. Replace large immutable result collections with ordered bounded reads
   before they spill to another database. Compare per-cut review ordering
   for full and qualification-only scans. Test sparse ordinals and partial
   cursors. Charge sort and temporary space even for unlinked files.

**Exit** SC-001, SC-002, SC-004 and comparable import/restore performance.
Run the full archive only after capacity is demonstrated. If copies still
dominate the peak, move the immutable-history part of Phase 3 forward and
repeat the whole gate before workstation use.

### Phase 2 — Reduce live writes without slowing discovery

1. Factor successful proposals into one record per cursor plus reusable
   immutable evidence. Preserve explicit searchable fields for support,
   review, withdrawal, donors and first-use queries. Keep the existing failed
   receipt and retry semantics. Measure compact keys and remove a redundant
   projection only after all its read plans have an equivalent.
2. Preserve the sparse visible screen. Try compact survivor pages and a
   bounded completed-screen cache only where profiling shows additional
   cross-restart savings. Require cache eviction, cold restart and new origin
   tests. A cache miss performs real checking.
3. Profile active work objects, leases, pins, spills, request history, learning
   receipts, cache overage, logging and WAL growth. Bound avoidable churn.
   Compare direct indexed reads with batched resolution. Leave unique records
   inline when sharing is more expensive.
4. Test the two [mature-read opportunities](contracts/native.md#bound-the-cost-of-mature-reads)
   independently. Restrict a donor lookup to the requested structure and
   share the snapshot and epoch across a covered learning history. Keep
   individual learning receipts and the original ordered support IDs.
5. Run the fixed and asynchronous comparisons after each change and again
   combined. Preserve independently releasable import changes even if the
   live changes fail.

**Exit** SC-003–005 and SC-007–009, including real disk saves, deferred
work reconciliation, mature reads and representative workstation validation.

### Phase 3 — Verify recovery and decide whether to change backups

Verify existing recovery on each compact representation, including
corruption of old learning references and interrupted compaction. Measure
work per image during rotation as prior history grows with fixed new work.
If copies still dominate, test isolating immutable evidence with verified
recovery replicas.
Then compare the existing frozen backup to independently addressable
image ranges. Separately test reclamation of unpinned cache and journal
pages. Adopt only components that improve measured device peaks and
pass the full damage, restore and timing gates. Never trade a lost
predecessor for lower reported disk use.

**Exit** Verify SC-004–005 and, if testing a backup change, SC-006.
Record the decision, remaining limits, instructions and retained artifacts.

### Phase 4 — Verify the combined release

Compare held-out fixed-work and fixed-duration runs on fresh and mature
states. Measure the whole run and final third with identical settings.
Check rates, tails and saved outcomes independently. Use the [decision
rules](contracts/measurement.md#decision-rules) to publish one disposition
per required metric with a reason. A regression or inconclusive result
blocks that deployment. Keep an independently proven diagnostic available.

**Post-design review** The additional checks preserve the constitution's
five principles. The suggested storage experiments retain exact visible
feedback, full original verification and replayable history. Moving work
outside the measurement window or reducing checks would violate these
constraints. No change to search or qualification policy is proposed.

## Complexity Tracking

No constitutional exception is required. The additional format reader,
verified chunk state and optional independent history stores each need an
explicit retirement or fallback test. Reject any component that requires
a second live writer, a dependency on the source after installation, an
unbounded lookup, or a weaker trust or recovery boundary.
