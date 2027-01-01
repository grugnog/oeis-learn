# Measurement and acceptance contract

> **Current decision.** Installation and first private restart at `fde6f6ad`
> are complete. Keep both saves stopped. T503 needs [three private periodic
> saves with automatic sizing](../checkpoint-costs.md#workstation-procedure).
> See [failure guidance](../checkpoint-costs.md#diagnosing-a-stopped-trial),
> [evidence still needed](../convergence-recovery.md#performance-decisions-and-dependencies)
> and the [PR fast-forward gate](../convergence-recovery.md#branch-reconciliation).
> Keep PR #91 pinned pending workstation checkout and rollback checks.

## Which comparison answers which question?

| Question | Reference |
| --- | --- |
| What must be carried forward, and at what storage cost? | The actual stopped Spec 007 format-6 publication and a matched inventory of its dependencies. |
| Which current decisions must the direct import produce? | Independent reconstruction and Spec 008 verification on the same pinned inputs. Use the Spec 009 coordinator for continuation. |
| How long does the direct import take? | Absolute wall time from format 6. Compare with the pinned importer only on safe matched subsets. There is no production intermediate save. |
| Does the new layout keep pace during training? | Equal work under the target policy on the pinned release and candidate at matching logical starting points. |

Freeze the proposed thresholds before testing. A smaller file, a faster
microbenchmark or a statistically inconclusive run cannot authorize rollout.
Use [main at 14ddde5e](https://github.com/grugnog/oeis-learn/tree/14ddde5e363f8194d209e4d03cd57ccc47c42614)
as the reference for target behavior, comparable subset import timing
and ongoing training. Its expanded output is excluded from the storage
denominator. Freeze exact commits, wheels, compiler, guest,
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

## Retention comparison

Use the [retention policy](retention.md) and the same scientific work
for every arm. Record policy version, settings, source scope and which
old payloads are required. Keep independent full inputs for the test
oracle outside the timed application. Recompute expected receipts from
those inputs. Reject dropped admissions, counters, wrong outcomes or
changed order even if a new representation no longer stores raw failures.

| Question | Isolated comparison and required observations |
| --- | --- |
| Does normalization help the import? | Repeat `balanced`, `skewed` and `reuse` from [the same sources](../capacity.md#sizing-installed-format-6-samples). Compare installed SQLite before and after direct references. Reconcile active tables, immutable data, exceptions and all indexes. Compare total and additional bytes per occurrence. Repeat exact ordered exports, donor, receipt, withdrawal, both review orders, cold reads and the next update. Include a separate non-reusable case. |
| Does separating history improve saves? | Hold logical representation fixed. Compare the compact standalone image and independently replicated append-only segments through the existing five-save and high-churn controls. Charge writes, reads, verification, old and new ranges at once, unlinked files, both stores, portable copies, cold restore and maintenance. Report single-image retention separately from peak space. |
| What does the new receipt save? | Keep schema and input mix fixed. Compare existing full failures with new protected or compact receipts on repeated and unique failures, mixed arrivals, success, retry and fan-out. Include insert, collision, read, seal and restart cost. Report actual failure share. No savings from optional live diagnostics count toward SC-002. |
| What does capture cost? | Repeat the new receipt run with samples disabled, default, changed on restart, expired and at capacity. Test stopped time, backward and forward clock changes, partial writes, permissions, pressure and loss of the whole optional store. Charge its writes and allocation separately. Include a second cleanup at the same cut. |

Check format-5 field coverage in the input oracle. Preserve available
exact template history even when separately testing an estimated observer.
Keep the initial diagnostic budget adjustable on evidence. A missed
sample or estimate cannot stop a run. A lost required record fails
qualification of the build.

Use the [individual operation procedure](../quickstart.md#check-individual-training-operations)
before any larger study. Alternate order, keep the timed process isolated
and repeat close results. Compare medians, tails, work digests and both
orders. At T022 the existing holds still apply. A held release comparison
never blocks collecting these authorized isolated observations.

## Format-6 comparison

SC-002 supersedes the former 75% reduction relative to the expanded
import. Measure the source **before** conversion. At each cut use the
same `N` authenticated original occurrences, shared objects, dependencies,
order and producer generations. Count repeated occurrences already in
the source. Exclude extra rows generated by retry, reassessment or fan-out
from `N`. Pin the same target rules for both candidates. Compare exact-mode
reporting first to isolate any separate savings under SC-010.

1. **Source `D6`.** Measure retained discovery allocation for the format-6
   archive including its indexes, exact templates, referenced lineage
   and any other required evidence files. Inventory each file and its
   purpose. Neither the size of `archive.sqlite` alone nor a whole home
   directory is this denominator. On subsets, preserve the producer's
   sharing and layout, close over all referenced objects and charge
   shared values once. Validate against the source export. Do not
   inflate the source by reconstructing full values per event or by
   including unrelated generations, cold files or free space from
   another workload.
2. **Destination `D10`.** Measure the equivalent installed discovery
   allocation through reconciliation, including new decisions, dictionaries,
   all lookup indexes, links, manifests, sealed payloads, ordinary read
   dependencies and any required residual journal. Use the same retained
   growth convention on each side, subtracting only measured empty-layout
   costs. Also report the absolute totals without subtraction. Charge
   additional recovery-only copies separately to whole-run and peak space
   on both sides. Every required file must appear in the inventory.
3. **Extra facts `E`.** Before comparing layouts, enumerate the facts
   required by target verification that format 6 could not represent or
   did not record. Examples include new coverage beyond an old cap, a
   new first mismatch and an outstanding obligation under a changed rule.
   Bind them to the independent decision export. Use the same compact,
   lossless encoding of those incremental facts once across both arms.
   Cap the allowance by the smaller of that independently measured size
   and the actual incremental allocation attributable to the facts on
   the arm. Demonstrate attribution by object accounting or a paired
   sizing-only build omitting just those fields. Such a build cannot
   pass a scientific or timing check. Allow zero for duplicated evidence,
   indexing, extra copies, padding, any unverified attribution or facts
   already present in the source.
4. Report `D6/N`, `D10/N`, `E/N`, raw `D10/D6` and adjusted
   `(D10 − E)/D6`, with fixed costs, uncertainty and totals. Require
   **adjusted ratio ≤1.00** separately for the 401,000-event fixture,
   held-out representative format-6 subsets and authorized full cut.
   A raw increase needs an itemized explanation. Missing source coverage,
   invalid denominators or an unbounded discrepancy leave the result
   inconclusive. Never apply `E` to free space, next-save or growth
   forecasts. No favorable ratio overrides failure of SC-001 or SC-011.

### Direct migration time

Measure machine wall time from opening the stopped format-6 inputs
through authentication, target checks, publication, template transfer,
indexing, sealing, copying, approval verification, durable installation
and an independent cold restore. Show preflight, approval wait, pauses,
retry work and time until training can start separately. Exclude only
operator wait and explicit operator pauses from machine time. Include
all required preparatory steps in both arms, even when a stage is reused.
Keep uninterrupted, interrupted and exact retry scenarios distinct.

On safe identical format-6 subsets, compare the candidate directly with
the pinned importer using the SC-005 paired method. The control is a
separate disposable run. Never feed its output to the candidate. Use
measured rates across sizes, late publication, high fan-out, long
layouts and every fixed or deferred phase to forecast a range of hours
for 29,970,545 events. Explain non-linear costs and unknowns. A single
early rate and the abandoned preview cannot substantiate the estimate.
Aim for hours. Review a multi-day or unsupported projection with the
operator before launching a full run. Elapsed time alone never discards
useful progress or fails a running import. Preserve the reserve checks.

A single authorized direct workstation conversion supplies actual full
duration, phase peaks, first cold restore and the next-save check.
Record forecast errors. No full expanded reference, duplicate import
per layout or HIP training matrix is required to establish import cost.
The separate training comparison still needs its own applicable evidence.

## Workload matrix

Use disjoint calibration and held-out data. Publish the generator inputs and
reference output roots before measuring a candidate. Run indexed, populated
databases as well as empty starts. Label synthetic distributions.

| Case | Fixed workload and checks |
| --- | --- |
| Direct format 6 | Scale 10,000 → 100,000 → 1,000,000 events where space permits. Repeat the 40,100-event block of 39,618 eligible and 482 pending occurrences with 5,000 signed positions and 64 shared layouts. Use ten blocks for the controlled retention gate. Preserve real producer sharing in the measured source. Keep deliberately unshared stress cases separate. |
| Layout and evidence stress | Include [workstation-like reuse](../capacity.md#checked-positions-in-the-stopped-source), short and long runs, signed starts, all-unique, gapped, extreme and malformed inputs, capped qualifications, revoked witnesses and high fan-out. The sample supplies no joint distribution. Label generated variants. |
| Real archive | Sample early, middle, late, unusual lengths and popular entries in bounded windows of the stopped source. Test the full 29,970,545 only after both a forecast and dry run with reserves pass. Never force a reference run that would fill the disk. Report subset comparisons and the absolute full-scale result separately. |
| Live repeated and unique | 65,536 distinct successful cursors per arm. Reuse one binding across 64 entries for the repeat case. Generate distinct bindings for the unique case. Preserve the same origins, completions and order across arms. Include 40- and 5,000-pair variants, zero-hit and many-hit variants. |
| Live mixed | 65,536 cursors in fixed shuffled blocks of 16. Eight reuse eight common programs, four use distinct programs, two are fitted visible misses, two fail fit. Also run the measured workstation mix separately. Freeze actual counts and semantic roots from reference execution. |
| Screening and repair | Empty complete screen, new origin, changed catalog or allowance, visible partial matches, hidden failure, main-only, unavailable originals, retry, extension, sparse gap, quarantined rewrite and withdrawal with independent support. Test cold caches and full eviction. |
| End to end | Recover the [Spec 009 drivers and controls](../../009-migrate-coordinator-to-rust/phase-9.md) in an isolated test harness for the selected coordinator. The 99-arrival reference had 1,098 resolved recipients, 2,004 reuses, 823 eligible, three updates and zero pending. Verify counts on the pinned build first. Exercise burst and paced replay with identical opportunities and save schedule. |
| Pressure | 1,000+ recipients on one program, 8,193 suspended proposals and a large synthetic backlog scaled toward 459,838 recipients. Measure release tail, memory, active and parked work, overflow, recovery, retries and drain. Compare with the [workstation observation](../../009-migrate-coordinator-to-rust/scoping.md). |
| Recovery | Five matched saves with 95% of logical historical bytes unchanged, then a high-churn control. Include cold restore, damage, repeated and interrupted Spec 010 compaction, later activation and moved copies. Repeat for enough save samples to time tails. |

### Run age, arrival pattern and operation size

- Build both arms from the same logical cut. A **fresh** trial starts
  from a new initialized state. A **mature** trial restores a pinned
  populated state with recorded counts, allocated size, retained saves and
  cache-to-working-set ratio. Use matched logical histories at 1× and
  10× with an identical final workload. For representative workstation
  data use disjoint, bounded copies of format-6 subsets. Prepare matching
  activated states independently under the target rules. Verify them
  before timing. Keep the workstation claim open if they are unavailable.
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
- Run the direct migration from the same format-6 input separately for
  each viable layout on disposable subsets. Retry the approved apply
  before training. Reorganize a Spec 010 copy twice without a policy
  change. Require no multiplication of events, changes in active support
  or lost obligations. Activate a changed catalog separately.

### SQLite and Parquet

Give both writers identical verified records in order. Freeze equivalent
query results, lookup requirements, compression settings, memory limits,
durability, recovery guarantees and cache conditions. Predeclare the
layout-specific parameters. Both arms retain mutable work, active
indexes and the commit ledger in SQLite.

| Arm | Retained cost and required tests |
| --- | --- |
| SQLite | Shared exact objects, typed layouts, compressed bounded blocks of settled detail, ordinal and ID indexes. Charge overflow pages and record-to-block lookup. |
| SQLite with Parquet | Sealed ordered segments of settled detail, SQLite lookup and support indexes, segment manifests, row-group and row locations. Charge footers, small groups, read amplification, independent replicas, temporary sealing files and cleanup. |

Use the same source and policy, with each complete path independent of
the other. Compare full retained and peak bytes, cold random evidence and
ordered replay, metadata scans, donor pages, review, repairs and repeated
save/restore. Include growth at fixed new work, interruption and damage.
Verify output, order, exact decimals and original bytes before comparing
costs. Isolate effects of sharing, layout encoding and compression. An
audit-only export cannot select a winner.

Separately compare aggregate reads by the indexed application reader
and an optional read-only DuckDB process on a frozen, verified copy.
Use the same committed cut for counts by generation and disposition,
coverage totals, outstanding work and multiple origins per recipient.
Test a join from the attached SQLite index to exactly the Parquet files
in the manifest. Check integer precision, nulls, duplicate keys and
missing or stale segments against the independent export. Report startup,
scan and join cost, CPU, memory, spill bytes and any materialization.
An unavailable adapter leaves this optional result unmeasured. Report
aggregate and point costs separately. Recovery must pass independently.

Apply the same storage, performance and recovery gates to both viable
designs. Prefer the simpler SQLite path when no material advantage for
the split is demonstrated. Record independent decisions on the writer,
cold layout and optional analysis tool. Keep the original format-6
source and production build if neither candidate qualifies.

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
| Read, save and restore latency | Record raw monotonic durations per request, save or restore in matched blocks. Compute the nearest-rank p95. Charge application decode and validation to the call that needs them. Keep the clock precision check for all three operations. Only checkpoint pauses and recovery have a 5% latency limit. |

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
  import, and 5% for save, restore and CPU calibration. Require rate ratios between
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
  If order or noise prevents a decision against a limit, mark inconclusive.
  Insufficient samples hold every required tail, including historical reads.
- For SC-008 keep the same paired estimator for A/A and A/B. Report each
  point and donor-page cold and warm p95 in nanoseconds, the ratio, both
  orders and both one-sided bounds. Investigate large absolute costs,
  unstable tails and order effects alongside the frequency of those
  requests in training. A complete read measurement is `diagnostic only`
  regardless of the ratio. A read stratum passes when the ordered
  requests, exact results, bounded access and sample quality checks
  pass. Never treat a read ratio as evidence of a training speedup.
  Keep every live lookup inside its training clock and CPU accounting.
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
| SC-002 | [Matched format-6 accounting](#format-6-comparison) with adjusted bytes/event ≤100% of the source on each required cut, raw totals and verified extra facts. Full unadjusted conversion, install, restore and next save fit with reserve. |
| SC-003 | Retained bytes per attempt ≤50% of reference for repeats, ≤75% mixed and ≤105% unique, including all new lookup structures. Show growth per hour and whole-state peak. |
| SC-004 | Exact deterministic parity of reconstructed evidence, independent comparison, ordered decisions, membership, credit, pending and next learner state. Under asynchronous execution compare equivalent work and order-independent roots, then replay each captured order deterministically. All damage and rollback cases pass. |
| SC-005 | Upper bound and both order medians ≤1.03 for equal-work time, ≤1.05 each for coordinator CPU per unit, p95 save pause and p95 restore. Matched format-6 subset imports through verified install and cold restore ≤1.00. Require a strict improvement to select a new engine. Report [absolute hours](#direct-migration-time) at full scale. Assess explicit load and memory tradeoffs before selection. |
| SC-006 | Optional backup change reduces worst peak additional save allocation by ≥30% over the five matched saves, with no higher whole-run peak, no common new failure and SC-004–005 intact. |
| SC-007 | Lower 95% bound and order medians ≥0.97 for both completed checks/hour and applied steps/hour on whole and late fixed-duration windows. Reconcile the drain. |
| SC-008 | Require exact bounded, ordered results and complete observations. Report absolute p95, both order ratios and confidence bounds separately for mature point and donor-page reads, cold and warm. Record frequency and explain material differences. Lookup latency is diagnostic with no independent ratio limit. Live costs remain subject to SC-005 and SC-007. |
| SC-009 | No approval from a missing save, changed work, altered result, incomplete pair, insufficient samples, uncalibrated host or order disagreement on a required performance limit. |
| SC-010 | Estimator and metadata ≤64 KiB per active period. Exact zero. At least 95 of 100 seeds within 3% relative error in each nonempty cell. Identical results across resumed and uninterrupted processing. All other exact outputs and decisions agree. |
| SC-011 | No lost required records, obligations or reachable dependencies under cleanup, pin races, interrupted retirement and relocation. Damage each recent copy separately and recover the newest intact generation exactly. A second cleanup at the same cut retires nothing. Include high churn and review-only generations with reused learner data. |
| SC-012 | On the retention matrix, zero required records lost, zero counter or outcome discrepancies, zero expired examples returned and zero examples written when off. Verify the configured budget across restarts and unchanged scientific state on diagnostic failure. |

## Decision rules

1. Check correctness and admissibility first. Missing work, changed
   deterministic results or corruption reject the change. Incomplete
   measurements or unsupported target hardware mean **inconclusive**.
   A zero reference rate needs a representative nonzero workload. Zero
   candidate completions against positive demand and reference fail.
2. For costs with limits, the upper confidence bound and each order estimate must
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

Record component and integration reviews independently. The v2 review
requires a pinned format-6 producer, a direct route, matched source and
target counts, the inventory digest, size accounting, phase coverage and
recovery evidence. Historical v1 records and `legacy_slope` decisions
cannot satisfy this check. Preserve the original v1 records for audit.

Use a private `release.json`. The command checks completeness and evidence
bindings for human review.

```bash
python3 -B -m scripts.compare_storage "$review" --release
```

Run this command with the installed release and the repository's
`tests` directory on `PYTHONPATH` for the frozen observer design. Success
means the supplied private evidence passed the checks below. It never
authorizes deployment. An older v2 file with only typed summary fields
cannot clear this review. Preserve it with its original decision.

The v2 host record is separate from the per-accelerator training reports.
The `scope.migration` fields are `producer`, `source`, `inventory`, `catalog`,
`layout`, `policy`, `engine`, `engine_review`, `geometry` and `evidence`.
The last is the SHA-256 of an adjacent JSON record with `version`,
`build`, `combined`, `fixture`, `held_out`, `full`, `proofs`, `duration`,
`engine_review` and `layout_review`. The checks recompute the
source inventory pin, retained ratios and device margins and require a
distinct full cut. The human reviewer still verifies attribution of
extra facts, proof contents and the physical measurements. Never use a
comparison-only store as an installed cut. Use the installed package for
this review, including its geometry limits and import phase definitions.

Keep the three kinds of format-6 publication distinct. For each, bind
the source inventory, catalog, publication including the checkpoint digest,
generator and its full revision in a private `evidence.provenance` receipt.
The installed arm must match its own source, catalog, order and templates.

| Kind | Required provenance |
| --- | --- |
| `fixture` | `scripts.storage_peak.sample`, producer label `02dd7c95` and catalog `pinned-fixture`. Confirm 401,000 events, 64 programs, results and representatives, and 4,820 missing originals. |
| `held_out` | `fixtures.format6_cut.capture`, producer label `diagnostic`. Repeat the full inventory digest in `parent`, its publication in `parent_publication`, and use the parent's catalog and generation. Supply separate `selection` and `calibration` lists of SHA-256 identities by `rows`, `results` and `templates` in the same parent namespace. Check their disjointness and match each selected count. Keep the extraction log and verify the lists against the source privately. |
| `full` | `scripts.profile_storage.format6_inventory`, the actual stopped producer `18b930e4` and its catalog. The current review covers generation 48, 29,970,545 occurrences, 3,540,593 results and 34,837,741 templates. Stop and renew the approved pins and evidence for any different census. |

Review the importer independently of the layout and optional DuckDB
decision. Both host and scope name the same `engine_review` digest.
Record `by`, `rationale`, the selected `layout`, `reference` (Python on
`14ddde5e`), `candidate` (importer build), and the Python `control` on that
same layout. Use full build revisions. Use `engine` for the family
(`python` or `native`). Preserve the stage engine version and worker
settings with the underlying observations. Changing seals, workers or
layout alone does not establish a new family. The reviewed `disposition`
is `retain` or `replace` according to the two families. The compatibility
flag `native_import` must agree with that decision.

All four proofs (`direct`, `recovery`, `order`, `rollback`) must bind the
same installed cut and root, two replicas, layout, policy, order, engine,
row and group geometry, catalog, source inventory, importer and combined
builds, decision digest and timing digest. Include every machine phase
once in `duration.included` and `duration.seconds`. The required names are
`authentication`, `catalog`, `publication`, `templates`, `indexes`,
`reconciliation`, `sealing`, `installation` and `cold_restore`. Positive
durations sum to machine time. The last must equal the separately recorded
first cold restore. Keep approval wait outside the total. Supply the actual
row counts of each group and contiguous record ranges for every shard.

Inventory the two matching empty stores under the same role, device,
inode, hash and physical allocation rules as the measured stores. Distinct
inodes may have equal contents. Charge each physical file once. Preserve
at least 10% of initial free space and twice the largest indivisible write
on each writing device. Subtractions for approved extra facts only affect
the adjusted discovery ratio. They cannot reduce physical peak or reserve.

For physical checks, list each recovery slot's files in `copies`, including
its learner. Record the two ordered, content-addressed `replica` receipts in
`target.replicas`. Each binds its slot number, verified files and target
identity. The first discovery inventory equals `target.files`. It already
counts once in the first slot. The next publication can change mutable
work, learner and marker bytes. Require identical sealed segment lengths
and hashes on separate inodes. Validate each slot independently.

For every device, `peak` must cover the initial installed allocation plus
concurrent `scratch`. Require `next_save` to cover both slots together
plus `save_scratch`. Include all additional concurrent costs in these
scratch fields. The largest write must fit the measured high water
before checking the free-space reserve. A separate input-only device
can report zero writes and zero peaks. Never charge the stopped input
against free space already measured with that input present.

### Frozen studies and outcomes

- Set `version` to 2. Freeze `scope` with the format-6 producer and
  source manifest, layout and target policy, full `reference` revision,
  `builds` mapping each selected component and `combined` to full revisions,
  `native_import` (boolean) and `targets` mapping `cpu` and `hip` to their
  distinct SHA-256 study manifest identifiers. Each adjacent manifest
  maps each component to a complete v4 design from
  [the profiling harness](../../../scripts/profile_storage.py). Validate
  the accelerator, installed arms, settings, drivers, stopped control and
  held-out workloads. Regenerate the strata with `workloads`. Both
  accelerators are required for a workstation training recommendation. A host-only direct conversion has one evidence
  record per actual host and cut. Reference it by digest in applicable
  reviews without repeating it per accelerator. Preserve separate studies
  when scope, builds or conditions change.
- Record `findings` as the list of unresolved cross-cutting issues. For
  every `component/target/gate` put an ordered list in `history`. Each
  entry has `report`, the SHA-256 of an adjacent `<digest>.json`, plus
  `fix` and `response`. Record the investigation and disposition for every
  retest, including any required operator decision. Keep original failures
  and their artifacts. Archive earlier revisions and scope reviews together.
- Each reviewed evidence file repeats `scope`, `component`, `target`,
  `gate`, a four-way `decision` and a nonempty `measurements` object.
  Include workload identities, required results, limits, provenance,
  raw input references, exclusions and remaining uncertainty. In each
  raw evidence file, bind the study, gate, build, combined build, reference
  and work digest. For each observation, name a unique `stratum` and
  repeat the work digest. Supply a positive integer `denominator` for
  paired measurements. Supply SHA-256 roots for the proof gates.
  For a positive decision, `measurements.reviewed` must identify `by`,
  `rationale`, `decision`, the same ordered `raw` digests and `work`.
  Keep every stratum in `outcomes`. The least favorable result governs.
- For timing gates, supply `samples` in collection order. Each row
  contains `pair`, `position`, `arm`, `build` revision, `stratum`, `work`,
  `calibration` and `values` by metric. Use the reconciled scalar or whole
  operation block from that arm of that pair. Use two routine saves and
  one restore per work block, one cold and eight warm observations per
  read block. Keep `reference` and `candidate` statistics and the full
  `paired` result by metric in `bounds`. The reader recomputes all three
  and the outcome ratios using the [paired estimator](#timing-protocol).
  The scalar point can fall outside a bootstrap interval. Preserve full
  work and clock traces for independent verification of the inputs.
- Require six A/A pairs on each calibration cell and the frozen 12, 24
  or 48 A/B pairs per comparison. Use both `paced` and `burst` at ages
  `0`, `1`, `10` and `stopped`. Check `cpu`, `save_restore` and
  `equal_work` on `/work`, `live_rates` on `/time`, and `parity` and
  `peak` on both. `calibration` includes the cost and rate controls
  as well as applicable import controls. A count of pairs or tails
  alone supplies no A/A result.
- For `install_time`, include `import/reference/<inventory>` on every
  matched held-out subset. For a replacement include the separate
  `import/engine/<inventory>` comparison at the same layout. Identify
  A/A subsets by the fingerprint of the calibration selection in place
  of the held-out inventory. Retention allows parity. Replacement needs
  the upper bound and both orders strictly below 1.00.
- For `endurance`, supply positive duration, initial and retained bytes,
  their measured difference in `growth`, at least two saves, positive
  `steps_after` and a `final_stop` proof. Check the separate uninterrupted
  workstation profile against the [timing protocol](#timing-protocol).
  For `live_slopes`, report retained growth and seconds on each of
  `repeated`, `mixed` and `unique` with 65,536 attempts per arm. Check all
  three on the combined build even without a separate live component.
- For `accuracy`, pin `scope.observer` to `method` and `period`. Use
  stratum `observer` and a `matrix` digest for a document with the
  reviewed `build`, method, period and the actual `rows` from
  [the installed observer trial](../../../tests/fixtures/storage_variety.py).
  Each `bytes` measurement includes metadata. Check all 44 size and mix
  cells, 100 seeds per cell, exact zero, the 64 KiB limit and the 95/100
  rule separately. Verify equality across duplicate and reordered inputs.
  Bind the same candidate `state`, `duplicate` and `reopened` state
  digests, and identical reference and candidate `decisions` digests.
  Report `cells`, `seeds` and `largest_bytes`. The
  [earlier study](../validation.md#isolate-proposal-variety-costs)
  supplies local measurements only. Exact reporting remains the default.
- For `mature_reads`, a positive review uses `within margin` for the
  correctness and completeness checks. The four tail metrics stay
  `diagnostic only`. Put the following in `measurements` for that
  component and target.
  - Copy `read/1`, `read/100` and `read/10000` from each matrix's
    `strata` into `calibration` and `comparison` respectively. Retain
    each stratum's `pass`, `work` and `metrics`. Match the work digest
    across the two phases for each fan-out, the frozen pair counts
    within each phase and the same block count throughout. Include
    the A/A paired observation under `control` beside the A/B samples.
  - In `training`, give `reference` and `candidate` separate counts
    of `submissions`, historical `point` and historical `donor` requests
    during representative training. Use positive submission counts.
    A measured zero requests is valid. A missing counter stays unknown.
  - Describe access patterns, costs, uncertainty, investigation and the
    resulting trade-off in `review`. Retain the raw observations privately.
    The tool returns only timing and count summaries for this gate. The
    reviewer checks the traces, explanations and coverage. A placeholder
    from an older ledger cannot establish this evidence.

| Scope | Reviewed gates |
| --- | --- |
| Each deployment component, reusing common evidence for identical builds and cuts | `calibration`, `parity`, `peak`, `equal_work`, `cpu`, `save_restore`, `live_rates`, `mature_reads`, `endurance`, `portable_recovery`, `rollback` |
| `importer` | Shared v2 host review for format-6 storage and direct duration, plus `install_time` on matched subsets and `verified_install` |
| `live` | `live_slopes` for every reuse mix and SC-012 retention evidence within `parity` and `portable_recovery` for the selected receipt policy |
| `backup` | `backup_peak` for an optional replacement |
| `observer` | `live_slopes`, `accuracy`, `reporting_approval` |
| `combined` | All selected gates plus `live_slopes` and SC-012 retention evidence on the actual integration build |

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

## Inspectable private receipts

The direct-cut and release readers in `scripts.compare_storage` check
both the ledger and adjacent documents named `<sha256>.json`. Hash the
file bytes. Use ordinary files without duplicate keys. The executable
examples are `_bind_cut`, `direct_case`, `direct_release` and
`_review_fixture` in [the comparison tests](../../../tests/test_storage_comparison.py).
They use synthetic evidence, including the favorable review. Keep private
files off the branch.

For a direct cut, `target.build` pins the importer. Each accounting
receipt repeats its kind, source inventory, target root, build, catalog,
geometry, policy and engine. Keep the source provenance receipt separate.

| Name | What to reconcile |
| --- | --- |
| `source`, `target` | Zero-event baselines on the corresponding layouts and revisions. File roles, hashes and measured allocations must sum to each fixed cost. |
| `manifest` | Complete installed files and layout. Shards in file order must cover every ordinal exactly once, starting at one. Include hash, first ordinal and positive count. |
| `exports` | Both order digests, event count and independent decision digest. |
| `peaks` | Replica digests and observations on each device through installation, cold restore and next save. |
| `facts` | For extra facts only, provide the complete list, decision digest, encoding and attribution digests, and method `objects` or `paired_sizing`. Zero facts gives zero allowance. |

Bind each direct, recovery, order and rollback proof to its purpose, the
complete inventory, build and verified outcome. Record verified proofs,
uncertainty, findings, review of raw increases and verification of any
nonzero attribution. A changed fixed cost without new evidence cannot
turn a loss into a win.

For every release gate include workload digest `work`, `raw` document
digests and `outcomes` by required cell and metric. Use finite
measurements or proof digests. Each raw document repeats the study,
build, gate and work and includes nonempty observation records covering
the outcomes. Include provenance, limits, uncertainty, exclusions and
unresolved findings. Preserve each order, prior attempts, mature read
samples and the retention checks for parity and portable recovery.
Completeness alone cannot decide attribution, explain a loss or approve
rollout. Review the underlying private material.

### Scope of the checker study

The [disposable checker study](../quickstart.md#workstation-checker-study)
binds its private extract to preflight input identities and a digest of
the publication, optional pool and mandatory queue assessment. T304 counted
107 waiting optional probes and zero dispatched. Their retirement required
specific consent. Mandatory work included 98 fast, six solver, five visible
and eight cross-admit jobs, one transfer and four buffered pages. The 117
unknown proposal versions describe existing jobs. Keep these counts separate.
Simulating retirement grants no consent.
Preserve the original pool and all mandatory work. Stop on ambiguous
ownership or an unresolved mandatory queue. Prompt validation and
ordered export do not demonstrate full queue execution, scheduler
continuation, donor choice or exactly-once feedback.

Review the reserve, stopping phase, exclusions and retained sample
before retry. Preserve ambiguous workspaces, damaged stages, unknown
links and incomplete evidence for inspection. Follow the
[archived instructions](../quickstart.md#workstation-checker-study).
The [archived checker tests](https://github.com/grugnog/oeis-learn/blob/5c8f0265f6bc30efb1ae8725d62730c676fa4dd0/tests/test_storage_checkers.py) cover local
faults. A small sample, file rehash count or SQL visit count cannot
establish full duration, selected-layout viability, training throughput
or approval for a one-time conversion.
