# Direct migration and recovery review

> See [the Phase 20–21 corrections and open decisions](convergence-followup.md)
> before using these results. Earlier builds and free-space readings are historical.
> No previous timing or rehearsal authorizes full migration or deployment.

## Decision record

Keep the stopped Spec 007 format-6 publication and its producer. Use
**one direct preparation into a private directory**. The selected working
store is SQLite with immutable Parquet history, one checker, 128 events
per group and up to eight groups per shard. A new catalog activation
is a new epoch. Retained generations are independently addressable and
their counters do not add to the current epoch. No intermediate Spec 008
save is required. Follow the [current operator guide](quickstart.md).

### What the evidence shows

* The last stopped workstation scan was at generation 48. It counted
  29,970,545 events, 3,540,593 results and 34,837,741 template keys.
  It ended before preparation after 314 seconds with **107 outstanding
  sampler entries**. The old report cannot separate waiting and dispatched
  entries. Only a fresh authenticated scan can establish the split and
  whether all are eligible for retirement.
* The 401,000-event control was deliberately repetitive. It had just 64
  results, 396,180 reusable events and 4,820 missing histories. Treat
  Phase 15 space comparisons as gross fixture results. The independent
  export, storage allowance, held-out scale, continuation and timing
  requirements of T127 remain open.
* The larger Phase 17 cut had 18,122 events and 5,077 results. Of those
  events 2,305 were reusable, 5,502 pending (5,341 incomplete and 161
  capped) and 10,315 limited. It contained 823 support keys across 611
  entries and no missing histories. The synthetic learner had no pending
  search jobs. Historical reassessment and an actual mixed work queue
  are separate workloads.
* Relative to compact SQLite, the hybrid saved 46.5% of discovery space
  and 27.9% of installed space after two saves on that cut. Installed
  space includes rollback but excludes the retained stage. Sampled peaks
  are lower bounds. Hybrid versus SQLite scattered point p95 was 1.232
  vs 0.899 ms, single refit p95 was 0.628 vs 0.210 ms and full review
  took 15.44 vs 7.19 s. See the [measured workloads](results.md#phase-17--layout-selection-from-the-third-workstation-cut).
  Those runs used two groups per shard and an earlier implementation.
* Full-source reuse of 8.46 events per result is outside the earlier
  1.78–3.57 range. A small sample gives no upper bound for extension
  lengths, fan-out or exact key widths. At eight full groups per shard,
  234,145 groups would occupy 29,269 shards. Byte limits can create
  additional groups and shards. The older 868.81 GiB free and 86.88 GiB
  reserve gave 227.23 GiB of projected stress margin through the next
  save and only 5.15 GiB at subsequent maintenance. **Expire both
  margins**. Prior scoring material, manifests and retirement packs must
  be priced on the destination again. A preparation guard through the
  following save makes no promise about later maintenance.
* Multiplying the two prior preview-through-restore times by event
  count yields roughly 30–32 hours. This ignores different reuse, the
  full catalog and template workload, new validation, changed commit
  size, restarts and human review. There is no defensible completion
  bound. Forty-eight hours calls for review. A forecast never stops a
  run or weakens the live reserve.

### Decisions on disputed findings

* **T229 and T283 describe the same issue.** In the [producer](https://github.com/grugnog/oeis-learn/blob/f722d1cf/src/oeis_learn/state.py)
  an entry with only one solution can retain a waiting sampling probe
  indefinitely. The tuple describes optional future mutation sampling.
  It is distinct from an owned fit, comparison or evaluation. Requiring
  every sampler to drain is unsafe operational advice. Conversely,
  blanket deletion could lose real work. Verify the sealed winner
  snapshot, per-entry ordering and positions, policy, signature, binding,
  eligibility and membership. A later binding can win the same training
  slot, so requiring the winner's audit ID to equal the first admission
  would reject legitimate saves. Require explicit retirement for waiting
  or dispatched probes. Bind that decision, counts and digest through
  approval. Retain all original bytes for rollback. No reward, completion
  or failed attempt is invented.
* **T235** distinguishes an absent field from a damaged seal. Format 6
  existed before ordered training snapshots were introduced in
  `bc93c5e4`. An older producing revision can omit the seal on an
  initial prefix. Require it on the current producer and once present
  on the chain. Verify the head against all typed rows. Compare the
  sealed snapshot with the head counts and reconcile cumulative counts
  to the indexed membership and admission volumes at each generation.
  Historical summaries alone cannot reconstruct missing optimizer state.
* **T236** preserves target-valid draw debt and queue order. Keep solver
  and fast work with its inputs. Resume visible and admission work from
  the fitted proposal under the target checker. Preserve the executable
  and existing attribution when present. Report absent proposing versions
  separately when using the saved ceiling. Reject an unresolved rewrite
  comparison, unsupported stage or changed job prompt. Reuse editor
  state only after proving signed visible inputs. A revision label alone
  cannot prove that. Evidence collection never changes these decisions.
* **T269** stays on the current live receipt policy and standalone
  checkpoints. The failed-fit experiment saved 753 payload bytes and
  no allocated pages. There is no basis for switching terminal formats
  or adopting split saves. Keep growing live receipts, qualification,
  rewrite and training data separate from fixed imported history.
  Require mixed-version point reads, exact delivery and restart,
  measured page savings and rollback before revisiting that policy.
* **T286 and T289** identify real repeated work. Keep one complete
  independent check before approval. Restart authenticates every prior
  shard and range and decodes the direct tail. An approved apply can
  reuse a byte-bound seal and ordering proof. Neither a name nor the
  mere presence of a checkpoint is a proof. Python still reconstructs
  evidence during the independent pass.
* **T291** removes unnecessary donor reads and decouples cache lifetimes.
  A claim that residual scattered reads stall accelerator dispatch is
  unproven. Defer any further projection until a measured workload
  warrants its storage cost.

## Checker count

T295 revisits the checker count. The [previous sweep](import.md#checker-count) measured worker wait and
serialization, including a change of winner with execution order on the
smallest cut. One review premise was incorrect. The 4,096-event
automatic threshold belongs to the expanded comparison control. The
supported staged CLI already defaults to one checker and allows an
explicit override. The operator pins one. We corrected the CLI help.
Multiple workers share neither a
Python interpreter nor all catalog state. They send bounded check batches
back to a single ordered owner. Additional workers cannot parallelize
the whole conversion. The measured choice may change on expensive,
skewed reassessments.

### Isolated two-shard check

On `7a317d01`, run a direct preview of the same stopped 2,048-event
CPU control into a fresh private directory for each trial. Use one or
two checkers, 128 rows per group, eight groups per shard, the same catalog
and progress enabled. Time the complete preview excluding interpreter
startup. Run alone in orders 1/2/2/1 and 2/1/1/2. The second block tests
sensitivity to order because the first was close.

| Checkers | Preview seconds in execution order | Median wall | Median CPU including children | Median preparation | Median verification |
| --- | --- | --- | --- | --- | --- |
| 1 | 28.217, 26.284, 28.633, 24.964 | 27.25 s | 29.33 s | 16.48 s | 7.73 s |
| 2 | 28.256, 26.443, 28.486, 25.597 | 27.35 s | 41.93 s | 17.40 s | 6.95 s |

All eight historical, pending and expected summaries matched. The same
two shard digests covered 350,838 bytes. At least 1.68 GiB remained above
reserve at sampled lows. The parent peaked at 480 MiB with one checker
and 487 MiB with two. The largest child reached 413 MiB. These separate
high-water marks cannot establish concurrent family RSS. Two checkers
added a median 2.76 s of ordered worker wait and used about 43% more CPU
time. Wall time differed by less than 0.4%, well inside the spread. Keep
one checker. This small control cannot resolve full-catalog skew or
predict workstation throughput.

## Catalog activation

An activation can start from a fresh current run or a previously installed
epoch. A fresh origin must be the initial epoch with no imported table,
installation receipt or history. Its checkpoint graph, first-start receipt
and visible projection are rollback assets. The retained chain terminates
there. A missing receipt on an installed epoch cannot turn it into a fresh
origin. Test the public staged path for changed catalog inputs, unfinished
repairs, blocked verification, later activation and relocated inspection.

An internally scheduled original repair can legitimately appear during
fresh restore even with maintenance disabled. Require the approved count
of pending repairs to be nonzero and the sole request to match the system
repair's ID, epoch snapshot, catalog, mode, concurrency and byte budget.
Reject other requests and any external scope.

## Findings and checks

This ledger covers the two review phases together. The task descriptions
preserve what reviewers originally saw. The following describes the
implemented boundaries and the scale questions still open.

### Source and continuation

| Tasks | Change and check |
| --- | --- |
| T223, T236, T237 | Compare signed indices and values, invalidate unproven parents and best-visible scores, preserve eligible draws and explicitly classify queued jobs. Disk-backed reconciliation emits a compressed ordered stream of gains, losses and changed assignments or held-out credit inputs. Test equal totals with swapped winners, unknown snapshots, edited values and offsets. Count eligibility separately from historical optimizer use. |
| T228, T235, T238 | Pin each available generation's model or authenticated learner fallback, lineage, lock and history. Check membership, indexed qualifications, training seal including tags, generation summaries and order. Cross-check producer counters with the sealed snapshot and cumulative receipts. Preserve missing optional exports as gaps. Reject changed old weights, seals, tags, counters, suffixes and lineage. Follow nested history after two activations and relocation. |
| T229, T230, T283 | Return definite blockers before target creation. Test live, consumed, waiting and dispatched states, conflicting positions, changed signatures and IDs, unknown jobs, active comparisons, default refusal, opt-in preflight and an unchanged source. The actual 107 remain subject to that scan. |
| T231–T234, T239, T278 | Public operations require a staged compact build and a compatible operation. Separate estimate, prepare, resume, inspect and approved install. Validate the finished continuation before sealing. Reopen and reconcile a retry against the approved configuration, summary, actual recovery pair, learner and retained assets. Protect control inboxes and recheck inputs under pins through publication. Sync newly created parent links and the final rename. Test changed pins, retries, locks and tampered destinations. |
| T266–T267 | Direct producer-table reconstruction and signed WASM checks cover both layouts. Deliberately perturb the common source helper to prove the independent control can disagree. Interrupt a partial screen and verify ordered redelivery, conflicts, late mismatch, empty delivery, suppliers, repeats, credit, changed diagnostics, next sample, RNG, weights and optimizer. Synthetic checks cannot certify production equivalence. |
| T268 | Exact reports including method, sample and counts agree with the saved state and independently authenticated keys. Support a genuinely absent old report. An estimator remains a separate reporting decision. |

### Durability and capacity

| Tasks | Change and check |
| --- | --- |
| T224–T226, T242 | Distinguish a never-published startup by durable receipt. Reject lost or ambiguous commits. Verify every new SQL work image, external dependency, learner and training relationship before publication. Store independent physical replicas even for equal bytes. Record rejected generations and preserve actual parents through fallback. Damage each slot, restart and save twice. Keep a gap visible until its exact history is repaired. |
| T227, T240, T250 | Bind the empty and inherited cut, SQL schema and typed ranges, pin set, membership, counters, decisions and physical shards. Keep FULL synchronization. Abrupt exits during creation, sync, rename, SQL commit and acknowledgement, short writes, pressure, changed earlier shards and valid-key substitutions exercise the restart boundary. A verified publication and rank index have separate proofs. Transfer exact keys in durable 8,192-row batches. Re-read and verify the completed prefix on resume. Reject replaced keys and summaries, even with an updated outer checksum. |
| T241, T259, T260, T287 | Bind imported columns, proofs and definitions in the frozen working backup. Within one pinned walk, verify immutable bytes by identity and decode each distinct physical replica once. Rebind each SQL image, verify independent copies on relocation and revalidate changes. Only the current writer may reuse recent semantic checks. Five saves reduced logical image checks from 11 to 5. Three-generation tests verify two independent external copies. The new SQL seal and validation cost still matter at scale. |
| T243–T246, T280 | Hold a read pin through scoring, status, review, scope and export. Share the reachability walk across cleanup and repack. Verify nested history and projections, include committed work and exclude disposable files. Restore still requires the matching external catalog. A profile subset cannot authorize full retirement. Inspect with `cleanup` first. Require proven ownership, exact identity, exclusive access, a verified replacement and a directory sync for destructive cleanup. Unavailable ownership attributes defer reclamation. Unknown files and active readers survive. |
| T247–T249, T263, T292 | Group concurrent costs per physical device. Charge SQL images, journal, sort, scratch, converted learner, stage, duplicate manifests, shard copies, rollback and rotation. Count rollback exactly once in the installed estimate. The original reserve can only rise. Sample across the archive and generation edges. See [matched observations](forecasts.md) for growth and time estimates. Stale measurements confer no authority. Use checked byte budgets across small rows and incremental shard totals. The 2,000-charge control uses fewer than 40 space samples, avoids scanning scratch on progress and rejects a large row after a space drop. |
| T251, T279 | Give the two codecs shared field ownership and ordinal, key, proof and reference definitions. Constrain group geometry and independent packed, inflated, guest and export sizes. Check real Arrow metadata and checksums before publication. Bound SQL pages by both items and bytes. Exercise duplicate aliases, missing and null values, large signed terms, repeated objects, compressibility and over-limit geometry. Native inner loops retain typed tuples. |
| T252–T254, T281, T285 | Pin wheel, source, drivers, geometry, codecs and image. The operator uses shared runtime helpers without importing the benchmark controller. Package the pinned Arrow reader for training and expose a storage extra. Check dependencies before classifying recovery damage. Route Python and SQLite scratch onto the monitored volume, including container training and profiling. Preserve preflight information on failure and report the last known cut. Test both cancellation signals in child processes and resume from the committed shard. |
| T284, T293, T297 | Archive a distinct retired standalone image in one compressed pack, direct index and manifest. Reuse unchanged frames without recursive chains. Verify the materialized replacement once before releasing the old image. Five synthetic saves with 4.2 MB of mostly stable content produced three retirements and at most nine archived files. Price the next pack, including inodes. Changed history can still grow. Refresh the working database on repack, report skipped pinned conversions and preserve split addresses. Sweep only identified, still-owned interrupted restores under exclusive lock. |

### Read paths and profiling

These are small local controls. SQL instruction counts exclude non-SQL
work. Debug measurements identify cost sources. Release throughput remains open.

| Tasks | Observation and response |
| --- | --- |
| T255, T257, T290 | Seek 64 metadata rows at a time. Decode executables only after filtering. Status reads a projection. Page both review orientations with an explicit first partial seek and bounded following keys. Avoid producing recipient products for historical-only proposals. A transactional guard invalidates the fast rank cut on underlying table changes. Keep verification for older images. Exercise sparse and single-row pages, re-attestations and tampered sources. |
| T256, T258 | Verify first-owner relationships by primary key and check every linked proof. At 16, 64 and 256 siblings the recovery query used 2,325, 9,190 and 36,766 SQLite VM instructions. With 512 recipients and mixed origins, indexing live work reduced rounded instructions from 1,847,800 to 12,800. Grouping suppliers changed 6,183,100 to 14,800. Compare historical, mixed and withdrawn suppliers including valid-FK substitution. |
| T261, T288 | In 50,000 exact keys the generic digest scan wrote 2,416,640 temporary bytes in 590 calls. The native period-bound commitment wrote none. Commit overflow spools in batches and page their frozen results. Scan membership reports by 256 rowids. The 8,193-admission control needed 33 data pages and one end check. A static inventory of 487 execute sites included 308 SELECT/WITH forms and 22 computed statements. Full distinct-recipient, all-donor, all-origin, outstanding-work and diagnostic projections may still materialize the requested set or spill. Ordered migration and attribution scans no longer depend on unbounded generic result sets. |
| T262, T286, T289 | Native code computes typed seals and admission order and verifies bounded joined ranges. A 17-event interrupted debug cut decoded eight tail events on restart and independently checked all 17 in five group calls including 16 supplying rows. The two calls took 1.57 s and 0.91 s with about 443 MiB peak process RSS. Python still split 17 records and built canonical bytes. Limit cached rules, guest expansion, payload bytes and queued batches. Restart retains a full SQL and file authentication cost. |
| T264, T265, T296 | Share a prompt per entry and merge sorted bulk training changes once. In the 10,000-key control prompt objects fell from 10,000 to one. Check deletion and reversed reinsertion of 5,000 keys. Page affected revocations and verify independent support. A second-page failure rolls back all changes. Only missing repairs need decoding. CLI simplification preview, enrollment and affected-rule blocking took 0.55 s after shared fixture setup. |
| T277 | Authenticate sample contents and file identity through quarantine. Handle restarted UTC minutes, backward clocks, malformed rows and replacement. A disposable 128-failure observation cost a median 6 µs disabled, 1.09 ms at one hour and 1.23 ms at 24 hours. Each enabled case retained 369 B. |
| T291, T294 | Cache selected rows independently of open file handles. Recheck evicted-file identity before reuse. Unchanged imported donors can skip a historical selection. Simplified and review reads retain provenance. Preserve short run bytes and support canonical extended counts within the byte budget. Test 65,535, 65,536 and 100,001 positions and reject overflow and alternate encodings. |

## Local validation

The release wheel and native guest came from `7a317d01`. The additional
test cases in `09ddcc9d` left the implementation unchanged. Run the
[CPU groups](../../tests/README.md#cpu) separately, with no concurrent
performance trials. The local runs used CPython 3.12.14, CPU PyTorch,
PyArrow 27 and four parallel pytest workers.

* All four diagnostic probes passed. The locked Rust workspace passed 136
  tests. The separate PyO3 library run passed 26. CLI help, shell syntax
  and the isolated installed guest also passed.
* The final collection contained 1,535 parallel cases. The parallel
  run passed 1,533 and reported one mismatched error assertion. An
  incomplete saved fit failed the new field check before the identity
  check. Split the fixture to test a missing policy and a foreign run
  separately. All 101 tests in the four affected files passed on rerun,
  including both cases and the strengthened reader checks. The files were
  `test_migration_cut.py`, `test_installed_evidence.py`,
  `test_migration_probes.py` and `test_migrate_storage.py`.
* All 45 serial cases passed, including restart under pressure with 8,193
  parked owners, the five-save control and earlier rejection of an orphaned
  buffered proposal. Offline AMD compilation and five interpreted kernel
  tests passed. This covers the 1,586 non-HIP tests across runs. Two
  hardware tests remain outside this local result.
* A CPU container with the installed wheel ran a read-only preflight,
  guarded preparation, closed-stage inspection, apply and an exact retry
  on 640 disposable events. The retained archive matched the original
  byte for byte. With PyArrow absent in a separate isolated interpreter,
  restart, status and replay all gave the dependency remedy. No file
  size or modification time changed. The real workstation image,
  filesystem and 107 sampler entries require a fresh check.
* The changed Rust files passed rustfmt and the patch passed
  `git diff --check`. Workspace formatting still reports six unrelated
  files in `crates/oeis-core`, namely `build.rs`, `src/features.rs`,
  `src/fit/dependence.rs`, `src/fit/symbolic.rs`, `src/lowering.rs` and
  `src/workers/binding.rs`.

## Release boundary and cleanup

* **T270–T273.** The [receipt contract](contracts/measurement.md#inspectable-private-receipts)
  binds matched empty costs, installed manifest, gap-free shard order,
  exports, independent decisions, peaks, attribution and measured gate
  results. Require portable recovery and parity retention. Unresolved
  findings or unsupported corrections hold. The operator guide, CLI
  and PR describe the same staged path.
* **T274 is open.** Preserve the earlier 12- and 24-pair controls, tail
  losses and coordinator investigation. Resolve T022, including build
  isolation, tensor hashing, borrowing and live policy, before matched
  CPU and HIP calibration or release comparisons. The
  [thresholds and observation requirements](contracts/measurement.md)
  have not changed.
* **T275 is open.** The indexed SQLite control, previous importer and
  selected geometry need matched direct 401,000-event and diverse
  held-out comparisons, both orders, equal continuation, mature read
  distributions, raw and adjusted bytes and actual device peaks.
  Preserve the two-group reproducer. Engine, layout and any analytical
  reader decisions are distinct.
* **T276 is open.** Guarded preparation and approval are different
  actions. Require current source and catalog checks, a blocker-free
  census, eligible subset evidence, reviewed forecast uncertainty and
  reserves, applicable validation and explicit workstation authority.
  Reuse one inactive stage and host record for the single T082 decision.
  Verify the full export, attribution, adjusted ratio, absolute machine
  time, cold restore, next save, continuation and rollback before adoption.
* **T282.** Keep the original reader and rollback dependencies, the
  staged writer, supported range readers and damage fixtures. The
  expanded conversion is a private control. Keep the alternate range
  writers, standalone snapshot writers and live-codec experiments
  isolated for recovery comparisons. Keep measurement probes and
  profiling switches for the open calibration and import questions.
  In T083 and T175 retire unused creation paths, duplicate instrumentation,
  obsolete selectors and unneeded dependencies after the decision.
  Recheck the resulting installed package, operator commands, logical
  parity, performance and recovery before rollout.
