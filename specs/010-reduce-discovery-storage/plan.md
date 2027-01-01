# Implementation Plan — Reduce discovery storage

> **Current decision.** Keep both runs stopped and PR #91 pinned.
> See the [installation and recovery review](results.md#release-review-after-phase-34)
> and [remaining dependencies](convergence-recovery.md#performance-decisions-and-dependencies).

> **Cleanup plan.** [Phase 25](tasks.md#phase-25--cleanup-during-private-preparation)
> removed unused code on `010-phase-24-local`. [Phase 26](tasks.md#phase-26--cleanup-after-verified-installation)
> now includes independent CPU checks and retirement of the completed
> checker calibration. Defer all remaining system removals until the
> recovery and comparison evidence is reconciled. See [the dependency inventory](cleanup.md) for what
> must stay available until then. Keep the original migration build pinned.

**Branch** `010-reduce-discovery-storage` · **Updated** 2026-12-31 · [Specification](spec.md)

The local branch `010-phase-24-local` descends directly from `fde6f6ad`.
The original driver owns preflight, retries and any separately approved
installation. The external reader checks a completed directory without
loading either wheel. A separate first-restart exercise uses the original
image. The local module split moves source reading, reporting and cleanup
accounting behind the existing locks. It changes the build fingerprint.
Never substitute it for the migration build on an in-progress stage.

Installation, the first private restart and the [five-save study](checkpoint-investigation.md) succeeded.
The migration build authenticates the original installation. The separate
candidate receives only a disposable copy and the read-only catalog.
Keep the existing backup strategy. The operator selected SQLite working
state and sharded Parquet history. Retain no SQLite-only historical copies
as supported installations. The tested format-6 importer will live at
its pinned revision once recovery is confirmed. Keep the format-6
producer, historical scoring, current readers and current-to-current
activation. The [three automatic trials](checkpoint-verification.md) used separate
checkouts. Retain each report with the build that produced it.

**Input** [Workstation observations and code review](research.md) against
[merged main](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614).

## Current preparation architecture

Python owns the stopped-input lifecycle, ordered batch dispatch, canonical
records, PyArrow I/O and reconciliation. Rust authenticates source tables
and admission order, pages the archive, runs native checks and commits
and verifies typed publication ranges. The independent pass also decodes
evidence in Python. A second checker is a separate process. It can overlap
proof work, but introduces serialization, another catalog mapping and
ordered waits. Both the staged CLI and guarded launcher use one checker by
default. A fresh launcher records `OEIS_CHECKERS` in the preflight pins. The older
two-worker threshold at 4,096 applies to the expanded control alone.
See the [updated comparison](convergence.md#checker-count) and
[remaining release decisions](convergence.md#release-boundary-and-cleanup).

## Summary

**Migrate once from Spec 007 format 6 directly to Spec 010.** The original
format-6 save remains stopped for rollback. The Spec 008 preview stopped
before activation. Keep its [observations](research.md#two-observations-from-the-stopped-format-6-preview)
as failure evidence. An expanded Spec 008 or 009 archive is neither
required nor produced along the candidate path. Preserve the old save,
its producing build and catalogs for rollback.

Authenticate original evidence and share unchanged objects across events.
Use Spec 008 discovery and verification rules when deciding current
support. Preserve the Spec 009 coordinator, learner, search and recovery
semantics. Compare these decisions and training outcomes to the pinned
release. Measure storage against the actual [format-6 source](baseline.md#production-source-and-comparison-roles).
The earlier 75% reduction goal against expanded output is superseded.

**Keep working state and permanent evidence separate.** Extend the
[retention work](tasks.md#phase-12--retention-and-archive-layout)
with [sharded history and incremental training](#phase-13--sharded-history-and-incremental-training).
Compare compact SQLite and the hybrid on installed CPU copies. Use the
[retention policy](contracts/retention.md) to determine what must
remain queryable. Expiring optional diagnostics affects future live
growth only. Keep the separate [variety experiment](#phase-2b--bound-variety-reporting)
out of the primary comparison.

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
check](research.md#separate-storage-gains-from-changes-in-useful-throughput) shows why. Even a same-build comparison that
averaged close to parity could not rule out a 9.2% increase in elapsed
time. Calibrate first and withhold a decision when the data are noisy.

The [four scoping probes](research.md#isolating-one-repeated-field) remain
reproducible at their planning revision. Current checks use the installed
reader, the real learning history and independent estimator expectations.
Keep format 6 untouched pending authorization and qualification.

Follow the [direct import tasks](tasks.md#phase-11--direct-format-6-migration)
alongside Phase 1. The existing controls below remain usable for their
stated purpose. Recheck any decision that used the expanded archive as
a storage baseline.

## Phase 17 — Operator preparation

Use SQLite for working state and immutable Parquet shards for history.
The [workstation evidence](results.md#phase-17--layout-selection-from-the-third-workstation-cut)
and earlier CPU geometry checks support one ordered checker, up to 128
rows per group and eight groups per shard. Keep the two-group paired
comparison reproducible. Recalibrate against source assets, investigate
the dominant preparation and verification passes, and test file count
separately from full data volume. Use the same pinned inputs and paths
from read-only assessment through resumable staging. Keep the completed
stage inactive pending separate review and explicit digest approval.
This choice authorizes local preparation only. T022, T082 and release
acceptance remain open.

## Phase 16 — Readiness on private samples

Update the read-only estimator for compact layouts. Validate both
with real stopped-sample evidence and exercise pressure, interrupted
publication and fallback on the sharded candidate. Preserve the two
earlier samples as controls. The next diagnostic uses up to 16,384
spread probes plus matched siblings on the same stopped publication.
Keep the earlier seed sequence distinct, one checker, 128 rows per
group and two groups per comparison commit. Keep exact work and
measure the cost of restarting separately from uninterrupted timing.
Use both build orders for comparisons where applicable. A single
workstation rehearsal cannot select a release.

Use the [workstation rehearsal](quickstart.md#rehearse-on-the-stopped-workstation)
to collect the two samples, compact projections, independent oracle,
read diagnostics and recovery evidence together. The [prior controls](validation.md#phase-16-reassessment-of-t022)
remain useful without repeating a GPU test.

The operator relaxed SC-008. Investigate cold and warm tails and
access frequency. Preserve exact bounded reads, independent recovery,
training rates, CPU, save and restore requirements. Resolve the
remaining calibration questions against those requirements. Keep
full migration subject to the returned evidence and explicit approval.

## Phase 15 — Preparing the sharded candidate

The [workstation results](results.md#reconciliation-of-the-two-workstation-reviews)
favor compact SQLite on repeated synthetic discovery bytes and the
hybrid on diverse real histories and whole-installation size. Proceed
with immutable Parquet history as the leading candidate. Keep active
state and transactional ownership in SQLite. Use the compact SQLite
writer as a control. The comparison cannot approve conversion.

* Separate the [sensitivity to reuse](capacity.md#phase-15--sensitivity-to-reuse-in-the-stopped-archive)
  from the actual volume reserve. Count staging, rollback, both saves
  and transient allocations independently.
* Count historical reads during real CPU edits and learning. Check cold
  operations separately. Investigate bounded reuse within an authenticated
  reader before adding a second persisted representation for donors.
* Vary groups per shard at a fixed 128 rows per group. Test committed
  prefix recovery, incomplete shards and independent rollback. Profile
  the complete ordered verification and stage restoration passes before
  optimizing them. Repeat the same control checks after each change.
* Keep T022 and the production release conditions unchanged. The operator
  must review the multi-day scenarios before scheduling the full migration.

## Phase 13 — Sharded history and incremental training

Keep mutable support, training, exact occurrence keys and checkpoint control
in SQLite. Put immutable detail in authenticated Parquet shards. Start from
the stopped format-6 source in both arms. No background server or dual
writer. Preserve the operator hold on adoption and full migration.

* For a donor with a known binding, locate its exact proposal and ordinal.
  Check the segment and slot, then read identity and selection columns only.
  Retain a small per-reader set of authenticated file handles. Full checks
  and unbound reads still need complete evidence.
* For [T127 on long histories](quickstart.md#compare-long-histories-on-cpu),
  load only review dependencies for the requested occurrence. Reuse at
  most one authenticated Arrow projection per reader within a 4 MiB
  buffer budget. Larger groups still work without retention. Bind
  requested ordinals to indexed slots, recheck the segment and projection
  on every access, and always verify the full stream on activation.
  Compare against the previous release wheel at `fc0fe4cf` and compact
  SQLite. Keep control digesting, audit ordering and learner parity
  independent of candidate storage.
* For [repeated events](capacity.md#cost-of-a-repeated-event), charge
  indexes to their owning tables and compare the incremental bytes on
  both installed layouts. Resolve the proposal and evaluation through
  the first reusable recipient. Preserve each attempt and recipient,
  including unavailable originals. Seek the full binary audit key.
  The [installed comparison with `bc066038`](results.md#paired-operation-checks)
  preceded the [40,100-event CPU study](results.md#one-block-of-40100-events).
  Keep first-image and two-save costs separate on larger cuts. The
  working database and the recovery images favor different layouts.
* Apply membership deltas to (entry, structure) choices in draw order,
  including origins changed by revocations. Maintain both qualification
  maxima over **all** live supports on the writer. Recompute on loss,
  replacement of the database or a cold read. Keep these summaries out of
  the save. Avoid a winner search only when that key has no incumbent.
* Compare the optional, isolated DuckDB join against indexed SQLite totals.
  Require row identity and each summary field to agree. Examine ordering,
  grouping and alternative aggregate stores separately from training.

Use the implementation at `2db350cf` as the pre-change CPU control. Run
isolated identical publications to 16 recipients after 0, 1, 8, 80 and
240 prior structures. Include one and four arrivals per refresh and
redelivery. Reverse process order, retain CPU and wall times, compare
receipts, origins, supports, bands and learner evidence, and check noisy
or adverse cases. Keep preparation and rollback outside the measured
publication and refresh. Compare installed compact and sharded arms
within the new build in both orders, starting at 64 and 256 rows per
group and two groups per shard. Measure random donor and full review
separately, including reader eviction. Record allocated bytes after a
second save. These synthetic CPU studies cannot settle T022, representative
storage or sustained HIP throughput.

## Implementation status

| Scope | Present on the branch | Remaining proof or change |
| --- | --- | --- |
| [Sharded history and incremental training](results.md#phase-17--layout-selection-from-the-third-workstation-cut) | The selected hybrid reads bound donor selections directly. Both layouts use changed-key refresh, transaction-local maxima and the first-support shortcut. | Confirm the actual volume margin and production recovery. Historical review and donor latency remain concerns. |
| [Direct migration experiments](import.md) | Paged native source ownership, two disposable integrated writers, verified chunk restart, installed readers, next-step parity, recovery, forecasts and optional DuckDB checks. [Offline repack and catalog activation](import.md#repacking-and-reactivation) cover installed CPU copies. | The [compact relationships](capacity.md#one-block-of-40100-events) reduced repeated-event growth. Finish native proof preparation and measure full allocation and timing on authorized cuts. |
| Operator import | [Read-only preflight, resumable preparation and separate installation](quickstart.md#read-only-format-6-preflight) use the same direct reader, ordered publication, independent verification and pinned inventory. | Review actual source and volume evidence before authorizing production work. Keep both the stopped original and its producer for rollback. |
| Diagnostics | [Read-only estimate and reserves](capacity.md), indexed field sampling, paired CPU driver, [work and checkpoint diagnosis](validation.md), private group traces and independent learner replay. | Verify coverage before extrapolation. Qualify representative sustained demand, mature reads, peak costs and HIP performance. T022 remains open. |
| Default execution | Sparse visible survivors, automatic retirement of work pages and gaps, borrowed SQLite values, [contiguous tensor hashing](../../src/oeis_learn/learning.py) with bounded fallback, standalone recent images and compressed older ranges. | Compare builds to isolate shared changes. Preserve byte identity and verify damage detection. No production throughput gain is established. |
| Disposable trials | [Five-save arms](live.md) exercise binary receipts, shared learning boundaries, their combination and two range writers. | Test separately at realistic scale and churn. Keep the original receipt layout, step layout and serial writer active. |
| Reporting | Disposable exact, compact and estimated trials are available. See the [control history](baseline.md#changes-since-the-freeze). | Stage and qualify the reporting transition and all readers. Exact reporting remains the default. |

## Technical Context

| Area | Choice |
| --- | --- |
| Project | Local Linux training CLI and isolated workers on CPU and HIP. Use the pinned [toolchain](../../rust-toolchain.toml), [native extension](../../crates/oeis-core/Cargo.toml) and [Python environment](../../pyproject.toml). |
| Runtime | Rust 2021, PyO3, rusqlite with the bundled SQLite, Wasmtime, CPython 3.12+ and PyTorch. Keep one owner for writes and one SQLite library per file per process. |
| Storage | One SQLite writer and shared exact data model. Compare compressed SQLite blocks and indexed immutable Parquet segments. Evaluate DuckDB separately for read-only aggregates. |
| Tests | Cargo, installed-wheel pytest, legacy fixture, independent direct WASM comparisons, deterministic replay, injected failures, matched CPU and workstation runs. |
| Scale | 29,970,545 legacy events, 5,000-position stress layouts, uncapped longer files, thousands of recipients per program and hundreds of thousands of pending recipients. |
| Goals | SC-001–012. Match or beat format-6 storage for equivalent evidence. Aim to migrate in hours and fit the device through the next save. Require elapsed time ≤103%, checks and learning rates ≥97%, and CPU per unit, p95 saves and restore ≤105% of the reference under their respective confidence bounds. Report historical read latencies separately. Qualify diagnostic error, storage and cleanup. |
| Constraints | Preserve one-action restart, prior saves, exact evidence, scheduling, ordered releases, training and checkpoint cadence. Only explicitly versioned distinct-template reporting may change precision. |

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
| Variety and retention | Report variety and preserve reproducible inputs. | Pass by design. Compare fixed draws with an exact oracle. Verify historical counts, exact fitted structures and unaffected proposals. Test recovery after reader races, relocation and replica damage. |

## Project Structure

### Documentation

- [Specification](spec.md), [quality checklist](checklists/requirements.md)
  and [work breakdown](tasks.md).
- [Measurements and decisions](research.md), [logical records](data-model.md),
  [retention policy](contracts/retention.md), [migration and recovery contract](contracts/storage.md),
  [Rust importer and relational layout](contracts/native.md),
  [performance gates](contracts/measurement.md) and [validation guide](quickstart.md).

### Source code

| Responsibility | Existing surfaces to change or validate |
| --- | --- |
| Capacity | `scripts/profile_report.py`, `profile_capture.py`, `src/oeis_learn/migration_io.py`, `cli.py` and monitoring. |
| Import | `format6.py`, `migration.py`, `migration_stage.py`, `evidence.py`, `qualification.py` and `publication.py` in `src/oeis_learn/`. |
| Live path | `crates/oeis-core/src/matching/`, `discovery/`, `training_seal.rs` and Python schema, evaluation and reader adapters. |
| Reporting | `src/oeis_learn/novelty.py`, `run.py`, `evaluation.py`, `publication.py`, `attribution.py`, `crates/oeis-core/src/discovery/admission.rs` and a native variety codec. |
| Recovery and readers | Native store/recovery, `state.py`, `checkpoint_pages.py`, listings, replay, review, related results, rewrite repair, training snapshots and profile clones. |
| Validation | `tests/fixtures/`, `tests/test_*.py`, native unit tests, isolated benchmark driver and results under this feature. |

## Retention and archive design

Implement the [new phase](tasks.md#phase-12--retention-and-archive-layout)
as independently testable increments across the delivery sequence below.

1. Freeze the [format-5 field inventory](contracts/retention.md#the-historical-minimum)
   and verify a direct format-6 export, including optional and uncommon
   fields. Keep generation evidence, models for scoring, exact template
   membership and independent recovery. Compare semantic contents against
   the original producer and eligibility against the current oracle.
2. Replace repeated imported proposals and their projections with
   [direct references](contracts/retention.md#one-event-one-record).
   Begin with the SQLite pilot. Produce current-policy decisions from
   the same checker. Resolve a logical proposal lazily from the original
   occurrence, its selection and the new decision. Keep non-derivable
   differences explicitly. Re-run the matched operation and sizing
   controls before moving immutable blocks outside the working database.
3. Separate the append-only record from working state. Compare the
   compact standalone control with indexed immutable segments, including
   sharded Parquet. The working set contains live changes and the indexes
   needed by actual readers. Checkpoint a sealed range and active tail at
   one cut. Reuse unchanged segments independently in each recovery store.
   Measure one discovery image, the live database, both replicas, rollback
   and actual simultaneous peaks separately.
4. In parallel with schema design, classify future operational records.
   Record aggregate outcomes in the writer transaction, use compact
   [failure receipts](contracts/retention.md#failed-deliveries) and sample
   only optional details outside that transaction. Exercise expiry using
   a test clock. Retain the exact old reader for existing commitments.
   No cleanup of the operator's files follows from this plan.
5. Compare the gains from schema, archive reuse and diagnostic policy
   separately. Verify the same authorization and measurement boundaries
   as Phase 11. Reuse existing probes and incident tests. Keep the
   production path unchanged until applicable gates pass.

## Delivery sequence

At each phase exit, investigate missed thresholds, make reasonable fixes
and retest. If a miss or inconclusive result persists, **pause and ask
the operator** before advancing or deciding to drop the change. Follow the
[operator decision procedure](contracts/measurement.md#unresolved-thresholds).

### Phase 0 — Establish the reference and the capacity limit

1. Pin the format-6 source, producer, catalog, required history and
   [storage denominator](contracts/measurement.md#format-6-comparison).
   Freeze the target-policy control, test corpus, settings and arrival orders.
   Capture a cold start, steady training, pressure, drain, five saves, restore,
   activation and failure recovery. Record space as well as time.
2. Break down allocations by file, table, index and repeated field. Compare
   bytes written, allocated, reclaimable and retained. Count distinct values,
   sharing, fan-out, updates and lookup rates. Record the largest contributors
   and their required readers. Use stratified field samples across
   generations and entries. Charge all required history and replicas,
   including those outside the work database. Keep raw samples private.
3. Sample a stopped input before rebuilding. Show which device fills first
   at each phase and when to stop. Give the operator this diagnostic even
   if every subsequent optimization is rejected.
4. Distinguish direct migration from later Spec 010 catalog activation
   and maintenance. Report operation-specific blockers early. Include
   capacity for the next save and measured continued growth over a stated
   horizon, initially 24 hours.
   Keep these outcomes distinct when training data are unavailable.
5. Calibrate the paired tests on the intended host. Exercise controlled
   delays, changed work, missing saves, order effects, zero completions
   and queue growth. Freeze the comparison manifest and decision rules
   before comparing any candidate. The current finite replay and lightly
   populated cuts suffice for diagnosis. Add continuous arrivals and
   matched mature histories before relying on whole and late rates.

**Exit** A reproducible baseline, tested pressure stop and credible peak range.
Reorder experiments if the measured ranking differs. Keep acceptance targets fixed.

**Ordering decision (T089, approved 2026-12-26).** While T022 remains
open, the operator authorized isolated
CPU sizing, import correctness and recovery work on disposable copies.
Import still needs a verified independent oracle, peak bounds, restart,
installation and its own paired timing gate. Live writes need rate, CPU,
latency and endurance evidence. Reporting needs explicit approval and
accuracy checks. Recovery needs independent usable copies and fault tests
for every retained layout. On 2026-12-27 the operator also approved
isolated CPU timings on these copies using SQLite as the control. Release
timing, training comparisons, migration and adoption still need their
applicable gates and operator direction.

### Phase 1 — Compact stopped import and prove installation (first capacity release)

**Input boundary.** Require the format-6 publication, its generation
bundle, original and target catalog identities and every referenced model
or lineage dependency. Verify memberships, seals and the operator's source cut.
Run the pinned control separately on safe subsets. It supplies expected
target-policy decisions and comparable import time. Never chain its
output into a candidate. Fail a direct-path test if it creates or reads
an expanded intermediate, even transiently. Unsupported sources or
approvals must leave the original untouched.

1. Add a versioned reader and a canonical logical export before changing writes.
   Preserve legacy verification and ordinals. Build a differential oracle that
   catches changed bytes, order, owners and intermediate decisions.
2. Implement the [Rust migration engine](contracts/native.md) in
   `oeis-core`. Port the ordered format-6 read, validation, reassessment and
   publication loop, with binary WASM, narrow foreign keys and page-oriented
   resolution. Retain Python CLI, Torch loading and installation orchestration.
   Compare same-layout Rust and Python before combining changes.
3. Build a common representation of immutable facts, ordered occurrences
   and target decisions. Map source IDs to authenticated content, keeping
   exceptions to shared ownership explicit. For checked positions, compare
   an inline signed start and count with dictionary reuse. Check canonical
   expansion byte for byte. Preserve an exact fallback for gaps, enormous
   integers and noncanonical strings. Use the [workstation sample](capacity.md#checked-positions-in-the-stopped-source)
   alongside skewed and all-unique cases. Run both [layout trials](#layout-decision)
   on these records with all access structures present.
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
6. Prove idempotent installation from format 6. Reorganize the resulting
   Spec 010 storage twice under the same policy, preserving failure receipts,
   zero-hit attempts, pending work, chronological positions, review
   cursors and earlier checkpoints. Then activate a changed catalog
   separately. This tests maintenance on the selected format. No upgrade
   path from unshipped paired saves or new operator command is required.
7. Replace large immutable result collections with ordered bounded reads
   before they spill to another database. Compare per-cut review ordering
   for full and qualification-only scans. Test sparse ordinals and partial
   cursors. Charge sort and temporary space even for unlinked files.

#### Layout decision

Keep all candidates on the same SQLite transaction owner for active
support, mutable work, occurrence order, lookup indexes and the durable
migration cursor. Write each candidate directly from the same format-6
cut. Exercise them independently on disposable copies.

| Candidate | Settled detail | What might change the decision |
| --- | --- | --- |
| SQLite | Normalized objects and bounded compressed blocks, with direct record lookup. | Record-level latency, block read amplification, WAL and checkpoint copying. |
| SQLite with Parquet | Ordered immutable segments with stable IDs, indexed row-group locations and a verified inventory. | Segment publication, random reads, partial groups, file count, cold dependencies, two complete recovery copies and cleanup. |

Use the [measured audit exports](capacity.md#compression-of-settled-evidence)
to seed the experiment. Compare whole indexed images and the full
[measurement matrix](contracts/measurement.md#sqlite-and-parquet).
Predeclare the sizes and workload mix. Preserve equivalent outputs,
durability and rollback. Test sizing and fault handling locally first.
Bring forward the relevant Phase 3 publication and recovery checks for
external segments. Use the [sharded Parquet experiment](import.md#sharded-pilot)
with independent row-group and commit controls. Isolate evidence import,
point reads, aggregates and replica costs. The [installed pilot](import.md#installed-publication)
also measures review, donor and receipt reads, executable replay and a
second checkpoint. Both arms use the same compact active publication.
Resolve exact binding bytes for winner selection, compare seals against
the independent importer and check the next update outside timing.
Measure training throughput and long-run recovery separately once
authorized. Keep SQLite if both qualify and the split offers no
meaningful advantage. Escalate a
storage versus performance trade-off or failure of both arms.

**Optional analytics.** On a verified, frozen cut, compare native
aggregates with a private DuckDB process that attaches a read-only SQLite
snapshot and joins it to the manifest's Parquet segments. Validate
generation and coverage summaries against the same independent oracle.
Keep DuckDB and its SQLite extension outside training, migration, recovery
and evidence verification. Measure setup, query cost, memory and spill.
Decide on this convenience separately from the storage choice.

#### Capacity and time decision

Use [SC-002 accounting](contracts/measurement.md#format-6-comparison) on
the 401,000-event workload and representative held-out format-6 subsets.
Report raw and comparable bytes per occurrence. Only measured additional
scientific facts can adjust the comparison. All bytes count at peak.
Measure the phases of [direct migration](contracts/measurement.md#direct-migration-time)
from opening the source to first verified cold restore. Check a range
of elapsed hours against late rates and real copy, index and seal costs.
Discuss an unsupported or multi-day forecast before booking the workstation.
Never turn the planning estimate into a runtime cutoff.

**Exit** Require SC-001, SC-002, SC-004, SC-011 and the applicable
import and restore performance gates. Qualify the chosen arm on subsets
before requesting a single authorized operator-scale direct migration.
Use its measured time, storage and next save for full-scale sign-off.
If copies dominate, address that cost and recheck the peaks on subsets
first. The production source stays intact throughout.

### Phase 2a — Reduce live writes without slowing discovery

1. Factor successful proposals into one record per cursor plus reusable
   immutable evidence. Preserve explicit searchable fields for support,
   review, withdrawal, donors and first-use queries. Preserve existing
   receipts. Measure compact keys and remove a redundant projection
   only after all its read plans have an equivalent. Share
   binding, origin, prompt and rewrite subfields. Use the
   [new receipt contract](contracts/retention.md#failed-deliveries)
   only for new terminal failures without assignments. Preserve order
   and duplicate detection independently of optional samples.
2. Preserve the sparse visible screen. Try compact survivor pages and a
   bounded completed-screen cache only where profiling shows additional
   cross-restart savings. Require cache eviction, cold restart and new origin
   tests. A cache miss performs real checking.
3. Profile active work objects, leases, pins, spills, request history, learning
   receipts, cache overage, logging and WAL growth. Bound avoidable churn.
   Compare direct indexed reads with batched resolution. Leave unique records
   inline when sharing is more expensive. Bound disposable caches, charge
   recomputation and prove I/O is saved through the next cold start.
   Retire scratch only after settlement or durable transfer of ownership.
4. Test the two [mature-read opportunities](contracts/native.md#bound-the-cost-of-mature-reads)
   independently. Restrict a donor lookup to the requested structure and
   share the snapshot and epoch across a covered learning history. Keep
   individual learning receipts and the original ordered support IDs.
5. Run the fixed and asynchronous comparisons after each change and again
   combined. Preserve independently releasable import changes even if the
   live changes fail.

**Exit** SC-003–005, SC-007–009 and SC-011–012, including real disk saves, deferred
work reconciliation, mature reads and representative workstation validation.

### Phase 2b — Bound variety reporting

1. Keep the existing observer as the control. Freeze exact sample bytes,
   RNG, raw draws and normalization. Compare exact membership on the
   current key layout and a compact single-tree layout with shared periods.
   Separately test [HyperLogLog](contracts/native.md#variety-accounting)
   with a bounded, authenticated state per period. Only the variety
   diagnostic changes. Protect the existing repeat sample version.
2. Add the [approved transition](contracts/storage.md#reporting-transition).
   Verify the original exact commitment while seeding from committed
   keys. Retain the original exact membership once in the archive.
   Bind the result to stage, approval, restore and first summary.
   Avoid new per-key writes and rescanning for estimated periods.
   Preserve exact reopens and storage maintenance on Spec 010. Never
   infer prior membership from the count. Keep the unchanged predecessor
   with its original reader.
3. Independently replace the fitted shape set with a first-publication
   marker on each shared structure per epoch. Reconcile the exact count
   against all published evaluations, including withdrawals. This step
   depends on the compact dictionary. The estimator does not.

**Exit** SC-004, SC-005, SC-007–010. Run the [accuracy matrix](contracts/measurement.md#validate-bounded-reporting)
and real draw path. Compare setup, seeding, steady work and restore.
Withhold adoption of a failing component independently.

### Phase 3 — Separate settled history and validate recovery

The approved restart guarantee covers the two latest usable checkpoints.
Preserve exact historical evidence, replay and scoring across all generations
without retaining each older optimizer bundle. Apply the independent-copy
requirement on the standalone path regardless of optional backup savings.

Verify existing recovery on each compact representation, including
corruption of old learning references and interrupted compaction. Measure
work per image during rotation as prior history grows with fixed new work.
For the split layout, reuse the Phase 1 segment design to test two
independently verified stores for immutable evidence. Keep support indexes, active obligations, recent writes and
references to archived payloads in the working set. Seal settled
qualification, rewrite, required receipt and training detail outside the
frequently copied image. Reuse unchanged segments within each store.
Publish the transitive inventory with the paired marker and protect
readers during compaction. Include reused learner files, recovery
replicas, stages and portable copies in the damage and cost tests.

Benchmark compact standalone images against this split. Only if image
copies still dominate, also test independent range construction. Follow
the [retirement rules](contracts/storage.md#save-and-reclamation-experiments)
on every layout. Verify interrupted cleanup, stale pins and a second
cleanup with nothing left to retire. Keep the current backups active
until a replacement passes SC-006 and every recovery and timing gate.

**Exit** Verify SC-004–006, SC-008 and SC-011 for the replacement.
SC-006 applies only to backup changes. SC-011 applies to every layout.
Record the decision, remaining limits, instructions and retained artifacts.

### Phase 4 — Verify the combined release

Reuse the selected direct-import output for subsequent restore and save
checks. Never repeat full migration for each build or require a full
expanded comparison run. Use separate disposable matched cuts for live
timing, with the [existing HIP evidence and holds](validation.md).
Compare held-out fixed-work and fixed-duration runs on fresh and mature
states. Measure the whole run and final third with identical settings.
Check rates, tails and saved outcomes independently. Use the [decision
rules](contracts/measurement.md#decision-rules) to publish one disposition
per required metric with a reason. A regression or inconclusive result
blocks that deployment. Keep an independently proven diagnostic available.

**Post-design review** The additional checks preserve the constitution's
five principles. Only new, unneeded diagnostic inputs can become unavailable.
The suggested storage experiments retain exact visible
feedback, full original verification and replayable history. Moving work
outside the measurement window or reducing checks would violate these
constraints. An estimated observer has no path into training decisions.
The proposed reporting transition is distinct from search or qualification
policy and leaves the former exact reporting history accessible.

## Complexity Tracking

No constitutional exception is required. The additional format reader,
verified chunk state and optional independent history stores each need an
explicit retirement or fallback test. Reject any component that requires
a second live writer, a dependency on the source after installation, an
unbounded lookup, or a weaker trust or recovery boundary.

## Phase 28 — Periodic capture and verification

The operator approved continued training while one periodic checkpoint
is verified. The [workstation series](checkpoint-investigation.md#workstation-result-and-phase-28-baseline)
establishes the synchronous control. Keep the native freeze authority.
Prepare a private, synced marker during the freeze and require its exact
bytes to match the independently checked result. Only the writer may
publish. Give the background worker immutable files, a separate timing
context and no live connection. Run the learner restore probe at a safe
coordinator boundary because PyTorch's default RNG is process-wide.

Measure capture, concurrent work, finalization, durable completion and
shutdown separately. Include the cost of overlap in the training result.
Keep first publication, explicit saves and clean shutdown synchronous.
On failure stop training and preserve the previous verified pairs.
See the [storage contract](contracts/storage.md#periodic-publication)
and [recovery states](data-model.md#periodic-checkpoint-states).

The [overlap measurements](checkpoint-overlap.md) select SQLite
verification and packing for background work. Keep PyTorch bundle
loading, the independent restore probe and scoring export on the
coordinator. Training may proceed between capture and settlement.

### Phase 29 — Private workstation check

Use the same stopped installation, copied by the approved migration
image, and the same fixed worker counts as the earlier private series.
Exercise five due periodic publications under real training, then the
ordinary shutdown path and an independent restart. Count work on both
sides of each freeze. Separate verifier wall time from the time when
training had to wait. This is a short contention and recovery check.
The short intervals and changed training work prevent a matched rate or
hourly growth claim.

The [reviewed audit](reviewed-audit.json) binds the earlier exhaustive
HIP verification to one installation, starting snapshot and reviewed
reader. Only the repeated logical decoding of those immutable blocks
can be omitted. Check the import seal and shard inventory on the new
copy and again after restart. Verify each new publication normally.
An unrecognized proof stops the short procedure. An explicit full
procedure remains available for different inputs. No approval or
checkpoint rule in the application changes.

### Phase 30 — Cost of periodic and exit saves

Use the [checkpoint cost study](checkpoint-costs.md) to distinguish
changed logical evidence from physically changed SQLite ranges. Preserve
the canonical seal, the original marker protocol, a standalone SQLite
backup, the two independent restart pairs and every historical score.
Reuse a validated proposal projection only for byte-identical selector
inputs. Compare frame widths and backup policies on disposable data
before changing any persistent layout or durability choice.

Run a single short, private three-capture exercise with automatic workers
and the launcher's ordinary batch sizes. Include a synchronous exit
publication, any late receipt, two-generation range comparisons and an
independent restart and update. Reuse the already reviewed immutable
prefix audit for the same stopped installation under the existing
[storage contract](contracts/storage.md#private-audit-reuse). Different
worker loads and forced due times make this a diagnosis of checkpoint
costs. Sustained throughput and hourly growth still need separate evidence.

## Phase 33 — Checkpoint follow-up

[T503 and the implementation studies](checkpoint-followup.md) separate
admission pressure, concurrent verification, synchronous exit and fresh
recovery. A slow capture justifies moving evidence expansion onto the
frozen reader. Keep the live compact input digests and independent
membership and learning roots. Require the verifier to reproduce the
exact private authorization. Under the original writer lock, resolve the
evidence digest and its metadata checksum, sync and recheck the marker
before publication. No worker receives a publication ticket. Keep the
learner restore and PyTorch RNG on the owner. Preserve synchronous paths,
public roots, rollback and the [storage contract](contracts/storage.md#periodic-publication).
Compare changed saves, old archives, reconstruction and damaged images
locally. Keep workstation rates, device peaks and release approval separate.

## Phase 34 — Private verification and independent recovery

The [workstation results](checkpoint-verification.md#workstation-evidence)
support read-ahead on eligible frozen images and bounded module reuse.
Keep all integrity checks and the current backup format. Use the
[recovery evidence](results.md#recovery-and-cleanup-boundary) to separate
successful restarts and smaller fault trials from the optional full-size
loss exercise. Use the [reversible exchange](quickstart.md#use-the-default-state-directory)
for the stopped workstation. Preserve original data and the producer
revision without requiring a format-6 restore trial. Review the system
profile separately.
