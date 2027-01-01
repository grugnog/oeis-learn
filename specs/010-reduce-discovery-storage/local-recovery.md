# Phase 24 — What can be decided during preparation

> **Current decision.** Installation and first private restart at `fde6f6ad`
> are complete. Keep both saves stopped. T503 needs [three private periodic
> saves with automatic sizing](checkpoint-costs.md#workstation-procedure).
> See [failure guidance](checkpoint-costs.md#diagnosing-a-stopped-trial),
> [evidence still needed](convergence-recovery.md#performance-decisions-and-dependencies)
> and the [PR fast-forward gate](convergence-recovery.md#branch-reconciliation).
> Keep PR #91 pinned pending workstation checkout and rollback checks.

**Keep the migration on `fde6f6ad`.** The protected format-6 save,
catalog, image and working directory must stay available. Development
on `010-phase-24-local` uses disposable CPU copies. This branch changes
the Python build fingerprint. It cannot take over a pending installation.

| Question | Local answer | What would change the decision |
| --- | --- | --- |
| Can we collect one review without starting the importer again? | Yes. [Verify the inactive stage](migration-review.md) once after the operator exits. | Incomplete preparation, different inputs, missing work or conflicting receipts require investigation. Preserve the workspace. |
| Where does the time go on a save? | Calculating publication roots and independently checking the copy dominate the larger fixtures. | Measure an actual mature population before choosing a different recovery protocol. |
| What else has to fit? | [Rebase the remaining disk forecast](migration-review.md#disk-arithmetic) on measured files and current free space per device. | Measured peak through restore, rotation and maintenance, device reserves and actual growth. No finite training horizon follows from one stage. |
| Can the installed learner train and restart? | [A disposable CPU installation did](first-restart.md). The workstation check uses the pinned image on a private copy. | Requires a reviewed installation and separate permission for the copy. |
| Can the implementation be split safely? | Both readers passed the [compatibility checks](#separation-and-compatibility). | Defer the rest of the changes that depend on final format selection and installation. |
| Can we release? | [Decisions remain open](#remaining-decisions). | Require the applicable evidence and explicit operator decisions. |

## Checkpoint scaling

From a separate development checkout with the release wheel, test dependencies
and PyArrow installed, use an idle Linux machine. Run the groups in order,
with only one invocation at a time. The program creates and removes its
own temporary publications. Send progress to the terminal and use a **fresh**
result file for each run.

```bash
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 RAYON_NUM_THREADS=1
export PYTHONHASHSEED=0
export PYTHONPATH="$PWD/tests${PYTHONPATH:+:$PYTHONPATH}"
(
  set -C
  python -m scripts.checkpoint_scale --events 128 1024 4096 --saves 5 > checkpoint-scale.jsonl
)
```

The [driver](../../scripts/checkpoint_scale.py) uses real format-6 input
fixtures, migration, installation, one checker, 128 rows per group and eight
groups per Parquet shard. It drains startup work before measurement. It keeps
six template keys and applies one optimizer update with two size-eight draws
before each of five saves. There are no new proposals. The repeated fixture
has 65 fitted evaluations, 128 verdicts and 16 sampled supports per step.
The distinct fixture has one evaluation and verdict per event and two sampled
supports per step. Compare increasing history **within each fixture**. Neither
fixture simulates the workstation's 34.8 million retained templates.

Each save ran the normal publication checks. After the fifth, we closed the
writer and opened a new `Run`. All six heads restored generation 6 without
fallback. The ordered step chain, learner, optimizer, host RNGs, weights and
one further uncommitted deterministic update matched the live instance. This
tests a new reader with warm filesystem caches. The [first restart](first-restart.md)
also exercises a separate process.

### Measurements

The local run used the release extension built at `7effa30e` with the
Phase 24 Python changes. The order was repeated then distinct at 128,
the reverse at 1,024, then repeated first at 4,096. No test suite or other
timed study ran alongside it. The four-core cgroup recorded zero new
throttled periods during the 201-second panel. This does not rule out host
noise. The five saves in each series share an installation and include
different work on rotation. These are diagnostic observations. They cannot
establish a p95, rate bound or HIP prediction.

Times in milliseconds. Medians are across all five saves including the
first replication. CPU is process CPU. Freeze spans entry into the ledger
check through the end of marker commit and directory sync. The owner thaws
on exit from the enclosing context. This interval excludes earlier root
calculation, final bookkeeping and retirement. Save wall time includes all
of these. Reopen is one observation. MB here means 1,000,000 bytes.

| Input | Events | Last SQLite MB | Five save wall times, in order | Median | CPU | Freeze | Reopen | Read MB |
| --- | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| Repeated | 128 | 1.38 | 367, 312, 261, 243, 296 | 296 | 221 | 240 | 294 | 17.08 |
| Repeated | 1,024 | 1.70 | 231, 357, 365, 475, 439 | 365 | 318 | 311 | 316 | 18.63 |
| Repeated | 4,096 | 2.74 | 423, 682, 522, 557, 530 | 530 | 462 | 389 | 492 | 30.38 |
| Distinct | 128 | 1.27 | 167, 361, 248, 278, 263 | 263 | 202 | 235 | 233 | 16.48 |
| Distinct | 1,024 | 5.25 | 354, 534, 686, 511, 499 | 511 | 452 | 412 | 353 | 60.98 |
| Distinct | 4,096 | 18.92 | 1,243, 1,854, 1,766, 1,528, 1,423 | 1,528 | 1,438 | 1,149 | 853 | 433.04 |

Read MB is median calling-thread `rchar` from `/proc/thread-self/io`.
It counts returned bytes including repeated page-cache reads, verification
of external files and the probe itself. It misses SQLite cache hits, mmap
and other threads. Physical `read_bytes` had a median of zero except
4,096 bytes on the largest distinct input. Disk bandwidth cannot be
inferred from `rchar`. The driver also reports per-phase thread CPU, I/O,
native decodes, file and verification counters, committed counts and
SQLite page allocation. The saved timings include the observation cost.
The raw count and example breakdown was expanded after this timing pass.
The recorded training receipts confirmed both support counts for all 30 steps.

| Input | Events | Live roots | Imported prefix | Ledger + integrity | Transition | Publication check | Training check | Retirement |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Repeated | 128 | 8.3 | 1.1 | 3.3 | 0.5 | 10.5 | 24.4 | 11.6 |
| Repeated | 1,024 | 31.8 | 1.9 | 5.6 | 0.6 | 40.0 | 25.3 | 11.3 |
| Repeated | 4,096 | 117.3 | 6.1 | 12.3 | 0.5 | 122.2 | 23.9 | 12.4 |
| Distinct | 128 | 6.2 | 0.9 | 2.6 | 0.4 | 13.1 | 19.3 | 10.8 |
| Distinct | 1,024 | 78.3 | 5.0 | 12.9 | 0.6 | 106.1 | 20.2 | 14.1 |
| Distinct | 4,096 | 371.7 | 17.8 | 51.9 | 0.7 | 496.1 | 23.5 | 15.8 |

Columns are exclusive phase medians in ms. A missing phase contributes
zero, including the first retirement. Medians do not add. At 4,096 events
the two publication passes together accounted for a median **44.5%**
of the repeated saves and **58.4%** of the distinct saves. On the latter,
their respective read counts were 113.3 and 161.3 MB, with 10.24 and
13.91 MB of expanded payload. The first save wrote 780,442 and 1,229,374
bytes of immutable shards respectively. The next four wrote zero shard
bytes. Verified file reuse is valuable but it cannot bound the SQL work.
The profile review now keeps the root calculation, new-image phases,
file reuse and verification counts on instrumented builds. The pinned
workstation build keeps its original reporting.

### SQLite reads and ordering

We counted successful `read` and `pread64` calls to the exact immutable
generation-six SQLite file in a separate Linux `strace -y` replay. Each
returned 4,096 bytes. The caller used `_native.Store` in read-only,
immutable mode. These are file accesses after SQLite's own caching.
They are independent of OS page-cache hits. They do not measure memory
or disk bandwidth. Do not use the tracing run for wall times.

| Events | Input | Publisher roots | Imported digest | Ledger | Transition | Publisher verification |
| ---: | --- | ---: | ---: | ---: | ---: | ---: |
| 128 | Repeated | 171 | 83 | 263 | 0 | 0 |
| 1,024 | Repeated | 225 | 120 | 303 | 0 | 0 |
| 4,096 | Repeated | 415 | 247 | 1,052 | 2 | 157 |
| 128 | Distinct | 149 | 89 | 230 | 0 | 0 |
| 1,024 | Distinct | 1,563 | 498 | 2,251 | 5 | 2,123 |
| 4,096 | Distinct | 27,684 | 1,911 | 9,205 | 13 | 37,892 |

The first column of measurements calls `Publisher.roots` on a dedicated
reader. The other four operations run sequentially on a second reader
in the order shown, using the full installed dictionary bounds and the
standalone transition digest. The two sets of roots agreed for every
image. A zero means the pages were already present in SQLite. With
4,096 distinct events, calling the evidence seal, verified membership,
learning seal and foreign-key check in order on a third connection took
19,971, 15,358, 5 and 2,052 page reads respectively. Initialization and
other checks differ from the combined path. The totals are separate.

Changing the three [evidence queries](../../crates/oeis-core/src/training_seal.rs)
from ID order to physical row order changed **all 18** ordered results.
On the largest distinct input this cut database reads from 19,419 to
3,451, mostly in offers. Materializing in row order and sorting back into
ID order recovered exact output on all six snapshots. It also increased
other reads from 32.80 to 96.22 MB, almost all of the 65.40 MB saved on
the database. These comparisons use fresh readers per query and return
every projected row. Other reads include the Python cursor's spool and
SQLite temporary files. Production hashes in Rust without that result
spool. The comparison establishes the change in read locality. A production
speed estimate would require timing the native hash path.

The [expansion cache](../../crates/oeis-core/src/discovery/active.rs)
already retains up to 128 entries or 1 MiB per cache and verifies the
payload on hits. The original T394 description of a single-entry cache
is stale. Repeated bindings avoided most decodes. With 4,096 distinct
events all three orders expanded the same 10,237,446 bytes. Keep
canonical order. If mature results justify it, investigate bounded
reuse of authenticated pages across ordered requests before adding
a global sort of expanded rows.

### Experiments on identical images

We used read-only copies of generation 6. Every variant had to reproduce
the control's ordered output. Each series had one warm-up and six retained
trials in alternating order. They are separate from the save timings.

* **Rebuilding membership.** In the independent SQL reconstruction,
  compare the current CTE, materializing eligible records, preventing
  flattening with `LIMIT -1 OFFSET 0`, and projecting the resolved binding
  once before extracting its fields. On 4,096 distinct events, median times
  were 123.8, 124.9, 111.1 and 113.4 ms respectively. All four expanded
  4,096 bindings and 4,095 proofs. At 1,024 distinct events the medians
  were 26.0, 32.5, 26.0 and 24.4 ms. This is a small fraction of the
  full save, sensitive to SQLite's plan. There is no consistent case for
  a query hint or an extra temporary table.
* **Concurrent verification while frozen.** Compare one immutable reader
  against two (prefix, transition and ledger together, publication separate)
  and four (one operation per reader). Include connection setup. Check every
  digest, root and ledger outcome. The transition digest here is a separate
  control without the integrated template census. Separate readers increase
  CPU and duplicate caches. Repeated 1,024 became slower. The larger cases
  have overlapping wall ranges. Keep one reader.

| Input | Events | One reader wall ms | Two readers | Four readers | Process CPU ms, one / two / four |
| --- | ---: | ---: | ---: | ---: | --- |
| Repeated | 1,024 | 45 (41–51) | 54 (44–67) | 58 (47–69) | 45 / 63 / 77 |
| Repeated | 4,096 | 144 (137–152) | 135 (125–198) | 147 (130–238) | 144 / 157 / 183 |
| Distinct | 1,024 | 135 (121–152) | 125 (116–177) | 125 (113–240) | 135 / 158 / 161 |
| Distinct | 4,096 | 570 (540–817) | 542 (466–712) | 558 (487–738) | 570 / 629 / 667 |

### Why keep the writer boundary

The full CPU groups also ran the existing [damage and fallback
tests](../../tests/test_paired_recovery.py), [rotation and template
tests](../../tests/test_rotation_convergence.py) and [publication
boundaries](../../tests/test_checkpoint_boundaries.py). These include
changed imported prefixes, a corrupted tail, rechecking pinned dependencies
during cleanup and verifying the independent recovery pair.

The [concurrent snapshot test](../../tests/test_checkpoint_scale.py)
opened a private immutable image on a second thread, released the live
writer and made a later write. The independent reader verified the original
roots. Preparing a marker with the released ticket failed. A second freeze
left the first ticket stale. No new marker was created and the prior
generation reopened without the later uncommitted change.

A good detached read is insufficient to publish. The [native freeze](../../crates/oeis-core/src/discovery/recovery.rs)
binds a specific live owner, generation and transaction. The writer pins
the fallback and all inputs, verifies the copied bytes and independent
logical projections, rechecks dependencies, then publishes one marker.
A digest cached from the live source cannot detect damage confined to a
new copy. A successful read of a named file cannot certify an unchanged
logical prefix after a later update either. Keep the existing stamp-checked
reuse for immutable files and the exact checks on each new image.

Asynchronous publication would need a durable pending generation with
exclusive ownership of the learner, image and evidence, ordered completion
and rejection, a defined treatment of later training after a failure,
and crash recovery before any storage can be retired. That changes
the recovery contract. Leave this decision and the
[split-layout design](recovery.md#smaller-mutable-checkpoint-decision) for separate review after the protected
migration and mature-save evidence. T375 and T394 stay open.

## Separation and compatibility

[Source reading](../../src/oeis_learn/migration_source.py) owns stopped
format-6 initialization, asset authentication and ordered event reconstruction.
The migration coordinator owns locks, approval, installation and its independent
child. [Checkpoint reports](../../src/oeis_learn/checkpoint_reports.py)
operate on an already selected publication. [Cleanup accounting](../../src/oeis_learn/checkpoint_cleanup.py)
observes allocations, fallback and deferred work. The recovery owner retains
the inventory pin, selection, mutation and all retirement decisions.

For T406, both Python trees used the same release extension from `1500acf7`
to isolate the module change. We exercised compact SQLite and sharded Parquet
in both directions with one-row groups, one group per shard and one checker.
The other reader accepted each sealed receipt with the recorded digest and
refused cross-build installation before creating a destination. The producer
then installed its own stage and reconciled the fresh restore to the preview.
Both readers agreed on retained history, logical archive and continuation,
active events, ordered producer records, cleanup inspection, entry status
and generation-one replay. A further checkpoint written by the other build
reopened as a verified pair in the producer. Source and stage hashes stayed
unchanged. [Focused regression tests](../../tests/test_storage_boundaries.py)
guard these interfaces. The rest of T397, including the comparison harness,
depends on the final installation and cleanup decisions.

## Remaining decisions

Use the [measurement contract](contracts/measurement.md) and
[acceptance criteria](spec.md#acceptance-at-a-glance) for the final record.
This is the order in which evidence becomes useful. No new qualification
run, threshold waiver, production switch or extra conversion is authorized.

1. **T082 and T276, inspect the existing work.** Reuse this one protected
   preparation. The [workstation census](convergence-migration.md#workstation-evidence-and-operator-choice)
   was generation 48 with 29,970,545 admissions, 3,540,593 results, 34,837,741
   template keys, 733,938 winning structures and 7,110 solved entries. Match
   the exact fingerprints, settings and counts. Check all historical
   dispositions and mandatory jobs. The optional retirement decision concerns
   107 waiting probes only and grants no credit. Preserve the unknown proposer
   versions, review all gained or lost support, explain any supplier or
   winner uncertainty and check the learner. A blocked, partial, mixed or
   unreconciled result cannot qualify. Do not retry a successful preparation
   just to obtain a timing sample.
2. **T035, T043, T127 and T275, separate the three choices.** For the
   [18,122-event source sample](results.md#phase-17--layout-selection-from-the-third-workstation-cut),
   hybrid discovery used 29.12 MiB against 54.41 MiB for compact SQLite
   and 117.40 MiB for format 6. The installed totals after another save were
   213.57 and 296.18 MiB. The 401,000-event controlled case had only 64
   results and favored SQLite for discovery alone. Both comparisons used
   two groups per shard. They support choosing the hybrid for preparation.
   The checker study used **128 rows × eight groups**. Four checkers had
   the shortest median preview at 48.23 seconds versus 48.57 for eight,
   with mixed order. Retain four for this workstation and one as the
   portable default and matched control. Do not pool the layouts or use
   worker speed to approve an engine. The engine and any optional analytical
   reader still require their own decisions. Reuse qualified observations
   wherever the exact settings, builds and work match. Outstanding are the
   one-checker, eight-group matched controls on 401,000 events and held-out
   diverse cuts with real templates and continuation. Compare indexed SQLite
   and the pinned importer, raw and adjusted costs, both orders and upper
   bounds through cold restore ≤1.00. A new engine requires a strict win.
   For SC-008 verify exact duplicate and ordered donor results, bounded
   access and at least 100 observations per applicable mature tail. Report
   cold and warm p95, frequency and absolute cost. Historical latency is
   diagnostic. Real training overhead still counts.
3. **T081, T082 and T276, decide separately about installation.**
   Require the outstanding subset and platform checks and review any
   uncertainty in peak and time forecasts with the operator. Apply
   SC-001, SC-002, SC-004, SC-005 and SC-011. Reconcile every byte, full
   ordered export, rollback reader and independent backup. Adjust only
   for independently measured additional scientific facts. Require adjusted
   discovery bytes per event ≤100% of format 6 on each required population.
   Track actual unadjusted peak by device with reserve through restore
   and another save and actual hours through verified installation and cold
   restore. A positive projection or the stage summary alone cannot supply
   those facts. Any approved installation must use the reviewed digest
   and original build. If the operator then authorizes a short check, use
   one [isolated restart](first-restart.md). It deliberately omits the
   rollback tree from its copy. Budget its extra space separately. A private
   save cannot establish the production peak or the 24-hour growth rate.
4. **T022 and T274, retain the reference.** The [same-build review](validation.md#phase-16-reassessment-of-t022)
   had 12 of 24 inconclusive metric records and incomplete original
   preflight evidence. The 102-sample CPU pilot left save and restore tails
   unresolved. The revised lookup rule changes neither. Freeze the build,
   drivers, reference and selected variants. Before candidate release timing
   require authorized same-build controls, both orders, planned samples and
   one-sided 95% bounds. Record each retest and escalate persistent misses.
   A short first restart cannot provide these controls.
5. **T058, T081, T116, T375 and T394, measure actual training if cleared.**
   Reuse one matched set of fresh and mature CPU and HIP workloads where
   possible. Include ordinary, paced, burst, pressure and endurance cases,
   backlog drain, saves, restore and later learning. For SC-003 require
   per-attempt growth ratios ≤0.50 repeated, ≤0.75 mixed and ≤1.05 unique.
   Report whole-state peak and growth per hour. SC-005 limits equal-work
   elapsed time to 1.03 and coordinator CPU per unit, save and restore
   p95 to 1.05 each. SC-007 requires whole and late lower bounds ≥0.97
   for both recipient checks and learning steps. Apply the order requirements
   too. Keep the raw reference, all losses and mixed results. SC-009 withholds
   approval for missing work, omitted saves, changed results or inadequate
   evidence. Require parity and bounded diagnostic costs under SC-010 and
   SC-012. The estimator must stay within 64 KiB per active period,
   reproduce the post-save estimate and stay within 3% on at least 95 of
   100 predetermined trials per nonempty case. Include empty input,
   disabled, changed, exhausted, expired and missing samples. Reuse the
   existing exactness and fault tests. Make the live choice for each
   variant explicit after measurement.
6. **T083, T175, T352 and T397, finalize only after acceptance.** Keep
   two independent resumable points and all required historical scoring
   and replay. Include interrupted cleanup, relocation, readers pinned to
   earlier images, independent damage and repeat cleanup. Keep the current
   backup strategy. Any replacement still needs the SC-006 ≥30% peak
   incremental saving over five saves and all safety and cost checks.
   Retire rejected experimental paths, finish the module split and update
   operational defaults and rollback documentation only when the decisions
   they depend on are settled. Recheck the selected tree and its producer
   reader before cutover. Rollback loses any learning after cutover.

## Local verification

The branch starts at `fde6f6ad` and leaves its four migration drivers
unchanged. The [Phase 24 checklist](tasks.md#phase-24--local-preparation-during-the-protected-migration)
covers only local work. We used the [repository test groups](../../tests/README.md)
with an installed optimized Python 3.12 wheel, optional storage readers
and the offline compiler fixture. The timing panel ran separately.

| Group | Result |
| --- | --- |
| Locked Rust workspace | 136 passed |
| Core library with Python bindings | 27 passed |
| Installed guest, start, restore and scoring outside the tree | Passed |
| CPU with four pytest workers | 1,825 passed |
| Serial CPU including recovery under pressure and five-checkpoint trials | 45 passed |
| Offline Triton compiler | 1 passed, default floating-point fusion warning |
| CPU interpreter | 5 passed |
| Focused final checks of both operators, checkpoint scaling, module interfaces and profile accounting | 59 passed |
| Four scoping probes, script syntax, help, package contents and link checks | Passed |

Counts overlap. The focused rerun includes final reporting changes and
one additional restart observation test after the parallel suite started.
The first temporary loop test driver failed to guard its multiprocessing
entry point. Rerunning with a guarded entry point passed. The restart
pressure refusals and the subsequent success are [recorded separately](first-restart.md#local-cpu-evidence).
The operator checks used CPU containers with local mounts. No HIP,
workstation peak, production installation, duration or deployment
conclusion follows from these checks.
