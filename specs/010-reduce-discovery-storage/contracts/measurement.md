# Measurement and acceptance contract

Treat all thresholds as proposed before testing. A smaller file, a faster
microbenchmark or a statistically inconclusive run cannot authorize rollout.
Use [main at 14ddde5e](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614)
as the initial reference. Freeze exact commits, wheels, compiler, guest,
SQLite options, catalog, seeds, source manifests and machine configuration
before collecting comparison data. Keep raw private inputs off the branch.

## Define the denominator

- At each matched cut record every file's logical length and allocated bytes.
  Group by device and inode to avoid double counting hard links. Document
  extent sharing, sparse files, filesystem compression and unlinked open
  files. Use device free-space deltas on a dedicated volume to verify peaks.
  Label discrepancies and unavailable metrics explicitly.
- Include work and WAL/SHM, temporary sorts, free pages, active and parked
  obligations, immutable objects, execution and tested caches, prompts,
  requests, progress logs, models and optimizer, recovery, history, rollback,
  stage, installation and independent restore scratch. Report writes and
  reads separately from retained space. Record minimum free space.
- On stopped disposable copies inspect page size/count, freelist and table
  and index page usage with `dbstat` where supported. Otherwise report totals,
  payload lengths and separately rebuilt table estimates. Do not load a
  second SQLite library into the live process. Record sample cardinality,
  duplication, bytes per column, largest values, hot reads and fan-out.
  Report the prefix sample as such. For decisions use reproducible early,
  interior and late windows by generation and entry. Separate committed
  membership, event payload subfields, table and index pages, failed fits
  and already-shared objects. Show joint reuse across windows. Publish no
  keys, prompts, source paths or private workstation counts.
- **Retained discovery growth** is final allocated bytes minus an identical
  empty schema cut for the active database and all necessary evidence,
  dictionaries, indexes and persistent side files, after the same drain and
  checkpoint protocol. Include remaining WAL and free pages. Report recovery,
  models, logs and disposable stores separately and also total them into
  whole-run storage. Candidate-specific dependencies count even off-device.
  Compare multiple sizes to distinguish fixed overhead from the slope.
- **Peak additional save space** is maximum allocated bytes during a save
  minus bytes present immediately before it on that arm, through verified
  retirement. Report absolute peak as well. Compare identical save generations
  and also the whole five-save window. Sample file open, truncate, sort,
  checkpoint, copy, rename, sync and unlink boundaries plus time series.
- Report bytes per attempted cursor, successful fit, distinct evaluation,
  settled recipient, imported event, applied update and active hour. Report
  new and reused work separately. A zero denominator is unavailable.
  Show both fixed-work growth and fixed-time growth at achieved throughput.

## Workload matrix

Use disjoint calibration and held-out data. Publish the generator inputs and
reference output roots before measuring a candidate. Run indexed, populated
databases as well as empty starts. Label synthetic distributions.

| Case | Fixed workload and checks |
| --- | --- |
| Legacy | Scale 10,000 → 100,000 → 1,000,000 events where space permits. The capacity fixture repeats a 40,100-event block with 39,618 eligible and 482 pending, independent occurrences, 5,000 signed positions and 64 shared layouts. Use 10 blocks for the retained-bytes gate. Include separate all-unique, capped, gapped, revoked and high-fan-out controls. This models the observed mix only. |
| Real archive | Sample early, middle, late, unusual lengths and popular entries in bounded windows of the stopped source. Test the full 29,970,545 only after both a forecast and dry run with reserves pass. Never force a reference run that would fill the disk. Report subset comparisons and the absolute full-scale result separately. |
| Live repeated and unique | 65,536 distinct successful cursors per arm. Reuse one binding across 64 entries for the repeat case. Generate distinct bindings for the unique case. Preserve the same origins, completions and order across arms. Include 40- and 5,000-pair variants, zero-hit and many-hit variants. |
| Live mixed | 65,536 cursors in fixed shuffled blocks of 16. Eight reuse eight common programs, four use distinct programs, two are fitted visible misses, two fail fit. Also run the measured workstation mix separately. Freeze actual counts and semantic roots from reference execution. |
| Screening and repair | Empty complete screen, new origin, changed catalog or allowance, visible partial matches, hidden failure, main-only, unavailable originals, retry, extension, sparse gap, quarantined rewrite and withdrawal with independent support. Test cold caches and full eviction. |
| End to end | Recover the [Spec 009 drivers and controls](../../009-migrate-coordinator-to-rust/phase-9.md) in an isolated test harness for the selected coordinator. The 99-arrival reference had 1,098 resolved recipients, 2,004 reuses, 823 eligible, three updates and zero pending. Verify counts on the pinned build first. Exercise burst and paced replay with identical opportunities and save schedule. |
| Pressure | 1,000+ recipients on one program, 8,193 suspended proposals and a large synthetic backlog scaled toward 459,838 recipients. Measure release tail, memory, active and parked work, overflow, recovery, retries and drain. Compare with the [workstation observation](../../009-migrate-coordinator-to-rust/scoping.md). |
| Recovery | Five matched saves with 95% of logical historical bytes unchanged, then a high-churn control. Include cold restore, damage, interrupted compaction, repack, later activation and moved copies. Repeat for enough save samples to time tails. |

### Run age, arrival pattern and operation size

- Build both arms from the same logical cut. A **fresh** trial starts
  from a new initialized state. A **mature** trial restores a pinned
  populated state with recorded counts, allocated size, retained saves and
  cache-to-working-set ratio. Use matched logical histories at 1× and
  10× with an identical final workload and, separately, a stopped
  workstation copy. Verify the cut after conversion, before timing.
- Run ordinary paced arrivals and a saturated burst separately. Use the
  same ordered offered trace, deadlines, resources and learner opportunities.
  Run a fixed-work trial through full drain and an independent fixed-duration
  trial under continuing demand. Lock window lengths using reference runs.
  Record first, middle and final thirds by elapsed time for rate trials
  and by completed work for fixed-work trials. Select the whole interval
  and final third in advance for gates. Report all thirds.
- On the same entry, grow unrelated structures from 1 to 100 to 10,000.
  Reuse identical ordered requests with repetitions, a single result and
  64-item donor pages. Test 1, 10 and 100 review pages on full and partial
  rank ranges. Measure cold open including required verification separately
  from warm requests. Define a cold process as a fresh reader with empty
  application caches. Report OS page cache conditions explicitly.
- Run conversion twice without a policy change and activate a new catalog
  separately. Record work and bytes at each step, including earlier retained
  artifacts. Count distinct objects and logical occurrences independently.
  Require no multiplication of prior logical events on repack.

## Isolate costs

1. Test the unchanged reference against itself. Compare compact references
   alone, raw vs shared binary, compact layouts, optional cold compression,
   narrow keys and indexed projections one at a time. Include all-unique
   data and random single-record loads. Measure requests, decoded bytes,
   cache hit rate, median and p95 load latency and CPU.
2. Compare Python and Rust using equivalent outputs and comparable SQL,
   then the combined native and compact design. Time authentication,
   ordered scan, canonical verification, checks, proof preparation, waits,
   duplicate lookup, encoding, hashing, support and band changes, insert,
   commit, WAL, indexes, seal, copy, activation and independent restore.
   Report events/s at early, middle and late cuts plus seconds per million.
3. Sweep 1, 64, 256 and 1,024 rows under the same byte cap with prepared
   inserts, multi-row statements and ordered staging joins. Vary prior
   supports per hot entry from 1 to 100 to 10,000. Compare query plans
   and visited rows. Check whether per-event time grows with prior fan-out.
   Compare 1, 2 and 4 workers if read or proof CPU warrants it. Count IPC,
   synchronization and backlog. Bound resident and temporary bytes.
4. Benchmark metadata scans, point replay, ordered page loads, donor batches,
   review, withdrawal, repair, resume and subsequent activation. Require
   zero unrelated WASM reads for metadata-only queries and page-bounded
   distinct object retrieval for batch reads. Verify index use with queries
   over large histories. Run diagnostics separately from selection timings.
5. Compare ordinary saves, immutable history replicas and optional image
   range reuse separately on real storage. Include learner, fsync, rotation,
   GC and eventual restore. Repeat the selected combination against the
   original pinned reference to catch cumulative regressions.
6. Isolate observer cost on actual independent draws. Compare exact
   membership, compact exact storage and bounded estimates with identical
   inputs. Include admission, promotion, old verification, seeding, save,
   reopen and summary time. Time template transfer separately from audit
   rebuild. A replay injecting ready fits skips observation and cannot
   establish this gain. Include new, repeated and failed draws.
7. Separate borrowed SQLite reads and direct tensor hashing by build.
   Repeat the [five-save arms](../live.md) against the same build and
   compare serial and parallel range writing at fixed layout. Vary archive
   age at constant new work. Measure verification per image, transient and
   retained copies on both stores, cleanup, cold misses and later replay.
   Charge all required replicas in whole-run and peak space. Include any
   copy needed for ordinary operation in retained discovery bytes too.

## Validate bounded reporting

Use exact sets only in the oracle or the exact control. Freeze 100 fresh
seeds per cell before confirmation, disjoint from [calibration](../research.md#estimator-calibration).
Test distinct counts 0, 1, 32, 100, 1,000, 10,000, 80,000, 110,000,
113,500, 120,000 and 1,000,000. Use unique draws, four copies per key
and a skewed stream with nine repeats of a hot key per new key. Include
shuffled order, duplicates spanning transition, new periods, old escaped
keys, interruption and recovery. Use the same distinct set across mixes
within a seed. Count each seed once in its cell. Record absolute and
relative errors, worst case, pass fraction and serialized size. Report
zero separately. The observed fraction is a test criterion, never a
per-run guarantee. Include a deliberately biased control and an over-budget
state. Confirm separately on a held-out recorded stream of actual draws.

In the [oracle](../../../tests/fixtures/storage_oracle.py), compare the
exact historical commitment first. Compare exact-mode bundles as before.
For an explicitly authorized method difference, compare the changed
diagnostic against its independent expected state and report, then
compare every other field exactly. Never mask the whole observer,
continuation or summary. Check sample bytes, counters, draw order, fit
inputs, fitted structures, evidence, delivery outcomes, RNG, learner
and subsequent applied steps. Alter one unrelated field to prove rejection.

## Validate the work before timing a winner

Use a locked run manifest and the [comparison record](../data-model.md#comparison).
Check one A and B in each pair, opposite positions, consistent build per arm,
unchanged settings, pins, inputs and exact logical starting cut. Reject
duplicate, truncated, mismatched or non-finite observations. Verify each
trial independently against the oracle before comparing performance.

| Quantity | Measurement and guard |
| --- | --- |
| Equal-work time | Use a monotonic clock around identical arrivals through final sync, backlog drain and mandatory cleanup. Require matched offered IDs, completed recipients, attempts, reuses, releases, updates, save schedule, remaining obligations and semantic outcome. Include maintenance on both arms. |
| Completed checks/hour | Use `3600 × Δverification.new_verdicts / Δdiscovery_clock.active_seconds`. This is `verification.counters.new_verdicts` after normalization. Count fresh settled verdicts including failures. Report reuses, attempts, checked pairs, distinct eligible discoveries and pending counts separately. |
| Learning steps/hour | Use `3600 × Δtraining_metrics.optimizer_steps / Δdiscovery_clock.active_seconds`. Verify against applied step receipts. The discovery clock already includes routine save stalls. Keep the external wall clock to detect hidden pauses. |
| CPU | Use `coordination.charged_cpu_ns` from [profile_workload.py](../../../scripts/profile_workload.py), which combines process and shifted CPU. Avoid adding nested owner time. Report per 1,000 admissions and per 1,000 resolved recipients, plus the entire process tree. Missing clocks stay unknown. |
| Outstanding work | Use `verification_period`, `verification`, `check_balances` and [work_balance](../../../scripts/profile_report.py). Reconcile opening + entered − exited = closing by stage. Verify parked, visible, repairs, unresolved recipients and pending offers separately. Report oldest work in its original units. |
| Read and save latency | Record raw monotonic durations per request or save in matched blocks. Compute the nearest-rank p95. A coarse histogram alone cannot resolve a 5% margin. Charge application decode and validation to the call that needs them. |

In a fixed-time trial the work completed by the cutoff can differ.
Stop admissions at the agreed deadline. Record both endpoints and record
drain separately. Reconcile every offered ID to a completed, deferred or
still-owned state. Then finish the common trace, service all runnable work,
verify the durable end and compare total elapsed time. Keep the paired
fixed-work trial for the primary timing gate. Never pad a faster arm with
idle time or credit outstanding checks. A timed trial with mismatched demand
or unexplained missing work cannot support a claim.

## Timing protocol

Use the same host, local device, thread and CPU limits, release builds,
seeds, cache state, learner opportunities and arrival trace. Run one
process tree at a time. Keep warm and cold runs separate. Include real
filesystem and workstation CPU/HIP measurements before recommending that
deployment. A memory-backed CPU fixture supports development decisions only.

- Primary window runs from first identical offered work through all replies,
  releases, updates, backlog drain, scheduled saves and final durable save.
  Charge any subsequent mandatory maintenance to its arm. Separately
  measure cold startup, restore and time to first update.
- Collect six balanced reference/reference pairs for sizing before locking
  any confirmation count. Freeze the host-specific 12, 24 or 48 pairs
  from the measured noise **before** examining candidate timings. A sizing
  run which lacks the complete pinned design cannot double as formal
  calibration. In that case run six fresh balanced reference/reference
  pairs on the frozen design before allowing any comparison. See the
  [budget and stopping rules](../validation.md#sizing-a-new-study).
  Require the same-build order medians and both
  one-sided bounds inside the applicable tolerance in both directions
  before candidate timing. Use 3% for elapsed-time calibration, including
  import, and 5% for tail and CPU calibration. Require rate ratios between
  0.97 and its reciprocal in calibration. For excessive noise, lengthen
  the fixed workload or isolate the host and repeat calibration.
  Pair adjacent runs, alternating AB and BA. Record every observation, order, build, throttle, device and
  exclusion reason. Replace an invalid pair as a pair and report both.
- For each primary metric compute paired log ratios of candidate to reference.
  Average the two order-specific means with equal weight. Resample whole
  pairs within order 10,000 times with a recorded fixed seed. Exponentiate
  the 95th percentile of resampled means for the one-sided upper bound.
  Use the 5th percentile for lower bounds on rates. Use nearest rank and
  seed 10. Require both order medians of log ratios to pass as well.
  For p95 pause, restore and read metrics collect at least 100 observations
  per operation per arm on matched dedicated replay blocks, then resample
  entire paired runs within order, recomputing each arm's p95 and their
  ratio on every draw. Check the ratio within each order too. Keep the
  number of operations per pair identical. Publish sample counts.
  If order, noise or sample size prevents a decision, mark inconclusive.
- Report coordinator CPU per 1,000 resolved recipients and per 1,000
  attempts, child and whole-process CPU, peak RSS, allocations, queue
  depth, release latency, learner steps, save stalls and device utilization.
  SC-005 charges coordinator process CPU plus measured coordination
  delegated to helpers. Report the full process plus worker upper bound
  separately, including normal evaluation. An unattributed transfer blocks
  a claim. Exclude parent observation and post-stop verification from
  both replay intervals. Reconcile the full tree including startup and exit.
- Require two actual routine saves, a later applied optimizer step and a
  final durable stop on each paced endurance arm. Count published generations
  and versions. Separately confirm [system profile](../../../scripts/profile-hip.py)
  representativeness on the workstation with at least 3,900 active seconds
  in one uninterrupted segment, decoded tokens, proposals and optimizer
  steps. An hourly schedule may yield only one routine save in that time.
  Keep the normal schedule. A single capture can cover both exercises
  when it meets both sets of conditions. Otherwise reuse the completed
  exercise and collect only the missing evidence. Count a shared observation
  once. Use repeated matched trials for confidence bounds.

## Release gates

Apply the [operator decision procedure](#unresolved-thresholds) to any
applicable threshold that remains unmet after normal troubleshooting.

| Gate | Required result |
| --- | --- |
| SC-001 | Every measured byte categorized or explicitly residual. Actual held-out peaks including the next save fit the forecast upper bounds. Test measured and unknown training horizons. Forced pressure and interruption preserve usable state. |
| SC-002 | Legacy retained discovery bytes per event ≤25% of reference on the positive-heavy fixture. Separately show the full import, installation, restore and next save fit actual devices with reserve. |
| SC-003 | Retained bytes per attempt ≤50% of reference for repeats, ≤75% mixed and ≤105% unique, including all new lookup structures. Show growth per hour and whole-state peak. |
| SC-004 | Exact deterministic parity of reconstructed evidence, independent comparison, ordered decisions, membership, credit, pending and next learner state. Under asynchronous execution compare equivalent work and order-independent roots, then replay each captured order deterministically. All damage and rollback cases pass. |
| SC-005 | Upper bound and both order medians ≤1.03 for equal-work time, ≤1.05 each for coordinator CPU per unit, p95 save pause and p95 restore. Comparable import through verified install ≤1.00. Require a strict improvement for selecting a new migration engine. Assess explicit load and memory tradeoffs before selection. |
| SC-006 | Optional backup change reduces worst peak additional save allocation by ≥30% over the five matched saves, with no higher whole-run peak, no common new failure and SC-004–005 intact. |
| SC-007 | Lower 95% bound and order medians ≥0.97 for both completed checks/hour and applied steps/hour on whole and late fixed-duration windows. Reconcile the drain. |
| SC-008 | Upper 95% bound and both order ratios ≤1.05 for p95 point and donor-page latency separately on mature saves, cold and warm, with exact outputs. |
| SC-009 | No approval from a missing save, changed work, altered result, incomplete pair, insufficient samples, uncalibrated host or order disagreement. |
| SC-010 | Estimator and metadata ≤64 KiB per active period. Exact zero. At least 95 of 100 seeds within 3% relative error in each nonempty cell. Identical results across resumed and uninterrupted processing. All other exact outputs and decisions agree. |
| SC-011 | No lost records, obligations or reachable dependencies under cleanup, pin races, interrupted retirement and relocation. Damage each recent copy separately and recover the newest intact generation exactly. A second cleanup at the same cut retires nothing. Include high churn and review-only generations with reused learner data. |

## Decision rules

1. Check correctness and admissibility first. Missing work, changed
   deterministic results or corruption reject the change. Incomplete
   measurements or unsupported target hardware mean **inconclusive**.
   A zero reference rate needs a representative nonzero workload. Zero
   candidate completions against positive demand and reference fail.
2. For costs, the upper confidence bound and each order estimate must
   be at or below the margin. For throughput the lower bound and each
   order estimate must be at or above the floor. Label **within margin**
   when that rule holds. Label a particular metric **improved** only if
   its bound and both orders also strictly beat 1.00 in the favorable
   direction. A general speedup claim requires the preselected primary
   elapsed metric to improve and every required guard to pass.
3. A confidence interval wholly beyond the allowed margin in the wrong
   direction with both orders agreeing is a **regression**. Use the
   opposite one-sided bound for this test. A crossing interval or
   conflicting orders that prevent acceptance mean **inconclusive**.
   Either blocks adoption. Never widen a margin after viewing results.
4. Decide each required age, arrival pattern, hardware and cache condition
   separately. A fast fresh run cannot compensate for a mature regression.
   Evaluate the final combined build on held-out inputs after selecting
   components. Preserve all failures, exclusions and retest reasons.

## Release decision record

Record component and integration reviews independently. Use a private
`release.json` and `python3 -B -m scripts.compare_storage "$review" --release`.
The command checks completeness and evidence bindings for human review.
A successful timing matrix alone is insufficient. This inventory check
cannot authorize deployment or validate the scientific content of a
reviewer's conclusions.

- Set `version` to 1. Freeze `scope` with the full `reference` revision,
  `builds` mapping each selected component and `combined` to full revisions,
  `native_import` (boolean) and `targets` mapping `cpu` and `hip` to their
  distinct SHA-256 study manifest identifiers. The workstation recommendation
  needs both. Preserve separate studies when scope, builds or conditions change.
- Record `findings` as the list of unresolved cross-cutting issues. For
  every `component/target/gate` put an ordered list in `history`. Each
  entry has `report`, the SHA-256 of an adjacent `<digest>.json`, plus
  `fix` and `response`. Record the investigation and disposition for every
  retest, including any required operator decision. Keep original failures
  and their artifacts. Archive earlier revisions and scope reviews together.
- Each reviewed evidence file repeats `scope`, `component`, `target`,
  `gate`, a four-way `decision` and a nonempty `measurements` object.
  Include workload identities, required results, limits, provenance,
  raw input references, exclusions and remaining uncertainty. The reviewer
  is responsible for checking the underlying per-stratum evidence. For
  `install_time`, supply the paired import result as `measurements`.
  The tool recomputes its classification from the interval and both orders.
  A new native engine must strictly improve on 1.00. Keeping an existing
  engine permits parity under the same import limit.

| Scope | Reviewed gates |
| --- | --- |
| Every component | `calibration`, `parity`, `peak`, `equal_work`, `cpu`, `save_restore`, `live_rates`, `mature_reads`, `endurance`, `portable_recovery`, `rollback` |
| `importer` | `legacy_slope`, `install_time`, `verified_install` |
| `live` | `live_slopes` for every reuse mix |
| `backup` | `backup_peak` for an optional replacement |
| `observer` | `live_slopes`, `accuracy`, `reporting_approval` |
| `combined` | Union of all selected gates on the actual integration build |

The report lists independent issues and retains the reference if any
required result is missing, mismatched, inconclusive or regressed, or
a finding is open. A policy approval, reader check or rollback proof for
one component cannot stand in for another.

## Unresolved thresholds

Apply this procedure to actual acceptance results. A deliberately failing
test case that behaves as expected passes its control check.

1. **Investigate first.** Check the inputs, instrumentation and run
   conditions. Address likely causes and retest under the same acceptance
   rules. Keep all results. A resolved miss needs no escalation. Avoid
   repeated runs solely to obtain a passing sample.
2. **Pause and ask the operator** if a threshold still fails or the
   evidence remains inconclusive after reasonable attempts. Report the
   workload, target, baseline, observed value and uncertainty, fixes tried,
   retest results and practical impact. Recommend a next step and ask
   whether to investigate further, retain the baseline, or revise the
   proposed target or scope.
3. **Wait for explicit direction.** Keep the baseline active and the
   affected work open. Record the operator's decision before proceeding.
   Preserve the original result. Evaluate any revised target prospectively
   with fresh evidence. This decision does not authorize migration or
   bypass correctness, recovery or disk safety checks.

Report the outcome separately for diagnostics, conversion, live writes,
caches and recovery. Include remaining growth from unique evidence and
a measured disk horizon at observed throughput.
