# Phase 0 — Evidence and decisions for Spec 004

[Specification](spec.md) · [Implementation plan](plan.md)

The application baseline is `20e60d20`, the reviewed requirements are `ece111d8`, and
the G52 trainer ran `45ec8bf9`. Keep the later repeated-conversion and pending-work
fixes. This review resolves how to start each study. Only measured results can decide
which optimizations to ship.

## Evidence available before implementation

The following are external inputs to local development. Keep the raw data outside Git.
The repacked summary identifies the exact parts even where an earlier upload used the
same file name. Use the existing receipts as the inventory. Do not rescan the HIP host
to recreate them.

| Artifact | Identity and scope | Use and limitation |
| --- | --- | --- |
| Repacked `00-summary.json` | SHA-256 `ca8d9621824fa9c70c6ba668b4a104158ebc5e9aab89d5519369b72acfd9736c` | Pin rechecked, complete scan, 19 matching archives totalling 461,607,922 bytes. Use the listed SHA-256 for each part. |
| Groups 01 and 02 | 3,774 context records and 1,335 sampled audits | Separate saved windows within one run and setting from the overlapping live log. Use scan counts for prevalence. Failures are oversampled. |
| Group 03 and 15 parts of 04 | 7,029 selected IDs and 3,122,178 full-match events from 12,128,610 audits | Supports listing and token analysis. Omits partials, many original terms, live sampling pools and unselected attempts. |
| Group 05 | `model-00000052.pt`, SHA-256 `22e63ed9c9657ea2c34a8c4fcd6f726ba84dab0ddcb25a15f51028cea6543265` | CPU scoring with model 11,770,606. The optimizer, pending queue and random streams need a full checkpoint. |
| `OEIS-004-evidence-review-v4.zip` | SHA-256 `1156714fa063370e2a9b8e5a9c71ac6b02c2c6ec6f4cf6e006510fd57e61463e` | The nested `OEIS-004-sample-history.zip` contains the canonical records and audit map. Includes digest-verified reconstructions. Analysis only. |
| G52 guest | SHA-256 `dde6818c7583bf75e0508c6c43327c37e98da1b1f8d1acf80db34d9ede6cadc6` | Locked Rust 1.100.1 build with the Cargo path remapped to `/opt/cargo`. ABI `oeis.big.v1`, 10,000,000 fuel, 64 MiB. |

The [quickstart](quickstart.md) gives the checks. In planning, all 19 part hashes
matched. The compact file passed the safe loader, publication identity and weight digest
checks. The 1,327 referenced events resolve to 1,266 distinct SHA-256 keys, including
five recovered through earlier history. Eight interruptions have no key. A default local
guest build produced a different hash because dependency paths appear in the binary.
The single Cargo path remap reproduced the historical bytes. Regenerating both bound
programs from source and replaying each recorded first difference with that guest
reproduced all 574 rejections. This check covers one input per event.

**Evidence still needed for later decisions.** Authenticated source pairs are necessary
for independent qualification and complete score coverage. A full saved state and
reachable history are necessary for a release rebuild. Real save stalls, cold and warm
recovery, device throughput and peak allocated storage belong in the combined workstation
validation. The second checkpoint, exposure records and unused suffixes affect only
learning or predictive claims. No HIP request is necessary for planning.

## Decisions and alternatives

### 1. Keep one correctness path and separate the two checks

**Decision.** Extend [the Rust simplifier](../../crates/oeis-core/src/simplify/mod.rs)
and [rewrite.review](../../src/oeis_learn/rewrite.py), shared by live admission and
requalification. Replay the old pair first. Then regenerate from the original with
the proposed rules and compare under the same limits. Qualify the selected program
against the catalog separately. Preserve the old trace, slot map and both outcomes.

**Rationale.** The 114 G1 and 460 later rejections reduce to 494 distinct bound pairs
across 277 IDs. Of 574 recorded differences, 571 lost a returned integer and three
turned exhaustion into an invalid operation. Extra fuel resolves those single-index
differences but changes the question. Removing `commute` still left 168 failures,
including 47 with compaction alone. Even deleting a local changes guest initialization.

**Alternative considered.** Blanket suppression of reordering leaves other failures
exposed. Retain per-rule switches. Extend backward liveness through both loop edges
until stable, preserve counter reset and bound evaluation, and intersect proven
defaults at joins. Check eager `select`, lazy branches and literal loading costs.
Test a literal control 0/1 fold separately. Its pilot saved 2.85% under proxy weights,
versus 0.179% for default substitution and 0.005% for empty branches. These three
comparisons shared a baseline and cannot establish two consecutive low-gain rounds.

### 2. Optimize full comparisons before considering a lower rate

**Decision.** Measure cold work, hits and remaining misses. Start with exact result
reuse and bounded native sharing between comparison and qualification. Run lower
rates only as isolated offline experiments. Keep production at 100%.

**Rationale.** G34–52 had 1,320,256 misses in 2,949,978 comparison lookups. Call
counts cannot price the misses. A simulated 10% threshold without known-case overrides
missed both eligible A000004 fallbacks. Repeating the same missed context gives no
independent chance of detection.

**Alternative considered.** Random per-index checks weaken a selected comparison,
consume randomness and can hide late failures. Sample whole contexts only in the
experiment. Require exact prior verdicts, mandatory classes, isolated caches and the
[constitution's explicit authorization](../../.specify/memory/constitution.md#evidence-for-a-simplified-program)
before any later live exception.

### 3. Separate an original's disposition from its retry state

**Decision.** Keep the [rebuild journal](../../src/oeis_learn/rebuild.py). Replace
the blanket retry on every inconclusive comparison with a reason recorded alongside
the selected original. Require both exact resource outcomes at the same input to
settle deterministic exhaustion. Keep worker interruption retryable. Only complete
independent qualification can settle an input.

**Rationale.** The G105 conversion had 11,687 retryable comparisons and zero unresolved
originals. The sampled dual exhaustions justify a new distinction. Leave older flags
untouched unless the underlying evidence warrants a new decision.

**Alternative considered.** Treating all inconclusive records as terminal loses repairable
work. Retrying all of them with unchanged limits wastes executions. Treating all retries
as blockers would reject a valid independently checked fallback.

### 4. Reconcile a moving source without advancing the learner

**Decision.** Use one pinned, WAL-aware backup and a verified bundle for bulk work.
Keep a compact destination, a resumable per-origin ledger and the existing sealed
history. Follow later completed generations explicitly. Perform final reconciliation
under the writer lock after a clean stop. Build the candidate from the last saved
bundle without running the scheduler. Prove equivalence on the advancing fixture.

**Rationale.** [Existing resume tests](../../tests/test_requalification.py) correctly
keep the original pin. A separate explicit advance is essential. Bundle rotation deletes
the file two saves back. Open the selected bundle while selecting the SQLite snapshot
and verify the held bytes. The existing forensic writer can collect worker replies,
rebuild parents and clamp pending training draws. The old conversion drops novelty
state. Those behaviors cannot preserve an advancing learner exactly.

**Alternative considered.** Repeating the whole export, forensic archive and clean
conversion on every rule change duplicates evidence and leaves a large final pause.
Retain verified histories by reference and stream compact results. Never rely solely
on old rewrite traces to identify affected originals. Test remounts and dependency
loss before switching.

### 5. Make routine startup proportional to the training evidence it consumes

**Decision.** First time and remove repeated joins, decoding and serialization.
Verify each interned value once per consistent read. If routine startup still misses
the target, trial a compact ordered training view sealed by the generation bundle.
Use the exhaustive path for bootstrap, integrity fallback and the comparison oracle.

**Rationale.** One 1,626-second startup spent 321 seconds on selection, 173 on search
restore and 1,130 on archive activation. Removing the three largest activation costs
would still leave roughly 601 seconds. [Archive.select and activate_compact](../../src/oeis_learn/state.py)
inspect overlapping data. Later eligible admissions can replace the preferred binding
without changing the first discovery marker. Loading marked rows alone can silently
alter training. The observed 188–208 second progress gaps leave save duration unknown.

**Alternative considered.** Trusting dates or skipping digest checks fails the
unchanged-date corruption test. A validated view must protect its own bytes, preserve
sampling order and authenticate archive data on later use. Reject the extra view if
its maintenance erases the measured benefit.

### 6. Separate durable evidence from replaceable tests

**Decision.** Keep transactional state and provenance in SQLite. Measure two inventory
snapshots. Compare smaller indexes, compression and byte-bounded eviction of writable
test results first. Evaluate DuckDB over Parquet only as an optional analytical reader
of a fixed export, outside the trainer dependency set.

**Rationale.** The 84.45 GB writable test cache accounted for 83.7% of the observed
100.92 GB history directory. A lossless sample compressed well, but neither growth nor
the effect on misses and throughput follows from this snapshot. The 362 GB clean peak
and 862 GB workspace with experimental copies have different boundaries.

**Alternative considered.** Moving live writes to a column store adds migration and
concurrency risks before a point-lookup or recovery benefit has been shown. Deleting
a sealed archive's test file would also invalidate its existing receipt. Separate
optional caches prospectively.

### 7. Share results within a worker before changing worker counts

**Decision.** Try a bounded worker-local cache of exact indexed outcomes. Keep the
current job policy. Use [Handoffs](../../src/oeis_learn/handoffs.py) for waiting,
service and busy time. After measuring duplication compare fixed splits under the
same workload. The original conditional simulation produced no usable windows on
HIP. The startup follow-up measures whether automatic selection can preserve settled
throughput and avoid retuning after code changes.

**Rationale.** Mean cross-admission depth was 7.91 of eight, assigned work 6.04
and visible depth 54.03. These snapshots combine running and waiting work. Busy
worker-seconds and delays distinguish contention from a long tail. The current worker
can dispatch a single recipient when ordinary work waits, limiting opportunities
inside one batch.

**Alternative considered.** A global result service adds contention and another failure
mode. If local sharing lacks useful overlap, measure a bounded group of already eligible
recipients with the existing scheduler. Drop the optimization if direct wait, coverage
or end-to-end throughput fails its comparison.

### 8. Preserve the evidence boundary in reports and model studies

**Decision.** Keep the [unenriched listing](../../src/oeis_learn/listing.py) path.
Join metadata and magnitude to the same witnessed audit, then reduce and rank.
Use the reversible fixed vocabulary code from the pilot with explicit decoding tests.
Use fixed-weight CPU studies with fresh encoder caches and identical fitting inputs.

**Rationale.** Only 140 long-qualified IDs have aligned magnitudes in the extract.
Revealing their suffixes again would measure selection. The [previous evaluation](../002-improve-discovery-yield/workstation-review.md#what-the-weights-learned)
found 95.32% teacher-forced token accuracy on acquired examples and zero solutions
on the fresh panel. Both [Learner](../../src/oeis_learn/learning.py) feature and
memory caches can conflate different masks or prefixes of one ID.

**Alternative considered.** A magnitude ranking alone rewards growth. Require
constant, affine and difference controls and genuinely withheld outcomes for claims.
Keep ablations separate from retraining. Report exposure gaps instead of assuming
unseen families.

### 9. Consolidate host work and release by evidence

**Decision.** Extend the [existing workstation handoff](../../scripts/validate_requalification_hip.py)
with a separate validation mode. Prepare inputs, run compatible checks on disposable
copies, repeat timings and package a single bounded summary unattended. Keep the
live switch a distinct authorized operation. Use the measurement and release rules
in the plan for decisions.

**Rationale.** One operator handles each command and upload. Existing stage receipts,
image checks and the CPU handoff shim cover much of the work. Earlier apparent
packing gains failed [repeat measurement](../002-improve-discovery-yield/workstation-performance-review.md).
A single aggregate speed or an unclassified pause is insufficient.

**Alternative considered.** Separate uploads per study and a new experiment service
both introduce avoidable overhead. An unavailable second checkpoint leaves the
adaptation comparison open. It does not prevent shipping an independently verified
recovery improvement.
