# Comparison command, rounds and review

The following contract describes evidence from the study revisions.
[Phase 23](../quickstart.md#historical-studies) retires the one-off runners
and readers. Their acceptance rules still apply to the results they produced.

[Plan](../plan.md) · [Data model](../data-model.md) · [Trial rules](trials.md) · [Validation examples](../quickstart.md)

## Supplemental comparisons

[Phase 20](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-20-finalist) uses
`./scripts/benchmark-007.py finalist` for one U/I comparison on two
disposable copies. Require the same sealed opening and number of
startup releases. Automatic U settles before the common warm-up. Bind
the fixed I attempt key to the observed startup length. Record the
actual split, growth history and settlement reason. Measure without
startup handoff instrumentation. Report gap attribution separately
for each interval and preserve unknown overlap on overflow.

Publish only on the private clone after timing. Continue the learner,
then restore that generation in a fresh, network-disabled guest. Check
run, catalog, generation, bundle, weights and model version before
resuming. The receipt covers the whole stage. Recover only owned
containers, check the stopped source again and omit raw identities,
programs, worker logs and model contents from the review. Completion
means the observations are available for review. Check failure and
replacement counts separately. FR-019 requires a paired comparison to
the unmodified reference for a whole-system performance claim.

[Phase 16](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-16-comparisons) adds an independent
archive solver study and short HIP comparisons outside the original
rounds. The command `./scripts/benchmark-007.py solver` remains available.
The historical `hip` launcher requires `cd7e17d70172`. Review each
aggregate with `./scripts/benchmark-007.py review ARCHIVE`. Keep the
private requests local. These screens cannot qualify a production change.

On explicit request [Phase 17](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-17-cpu-solver-comparison)
projects the archived and captured cases into a visible-only solver input
bundle. This is a separate opt-in export, never part of the review archive.

The [Phase 18 combined screen](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-18-combined-screen)
uses `./scripts/benchmark-007.py combined` with the same source protection,
private copies, resumable attempts and single-member aggregate review as
Phase 16. Validate the fixed [schedule and coverage balances](../combined-results.md#one-hip-comparison)
before interpreting comparisons. Exclude new captures, private cases,
solver variants and isolated panels. The Phase 16 and 18 reviews are
observational and separate from the qualification format below.

The historical [Phase 19 option](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-19-combined-screen-with-solvers)
at `ab1650f4` adds one sealed reference capture, CPU replay with independent catalog
checks and two J windows to the combined screen. Use a separate pinned
image and output directory for this schedule. The replay receives the
catalog and captured cases read-only, with no learner copy or device.
Bind the results to the capture digest, opening and engine versions.
Keep all case material and individual qualification receipts private.
Recompute aggregate rates and paired counts when reviewing the archive.

## Interface

Proposed checkout-only interface. Keep the installed learner and launcher
unchanged. The comparison driver owns experimental selection. It never
writes a production setting, selects a live image or starts normal training.

```text
python scripts/validate-007.py cpu --output DIR
python3 scripts/validate-007.py screen --output DIR [--state DIR] [--catalog DIR]
python3 scripts/diagnose-007.py [--screen DIR] [--output DIR] [--state DIR] [--catalog DIR]
python3 scripts/diagnose-007.py --review ARCHIVE
python3 scripts/validate-007.py qualify --output DIR [--state DIR] [--catalog DIR]
python3 scripts/validate-007.py review ARCHIVE --output DIR
```

- `cpu` runs bounded fixture pairs, deterministic continuation and fault
  checks without ROCm or workstation data. Rehearse the controller and
  archive verifier with simulated processes and clocks. Label synthetic work.
- `screen` was round two. The short diagnostic replaces qualification in round three. Use the
  stopped installation selected by `OEIS_RUN` or the normal `~/oeis-state`
  default. Resolve its recorded catalog, with `OEIS_CATALOG` or `--catalog`
  on unmanaged inputs. Reject disagreement with managed selection.
- Freeze the schedule in the reviewed checkout for each round. Resolve it
  into `manifest.json` before work. Include the full reference and candidate
  revisions, contrasts, thresholds, enabled groups, worker settings, gates,
  workload limits and approved exceptions. Use a closed registry of trial
  builds. Freeze conditional comparisons, their triggers, skip reasons
  and maximum scheduled work as part of this schedule. An uploaded archive
  cannot select commands. Round three binds the screen digest. Any future qualification also
  binds a reviewed combination and requires a new decision.
- Running the same command with the same directory resumes. A separate round
  uses a fresh directory. `review` uses only the archive and standard library,
  writes `summary.json` and `review.md` into a new directory and executes
  no submitted code. A completed negative trial is a valid result.
- Exit 0 for completed evidence, including a measured rejection. Exit 1
  for incomplete or failed validation, 2 for usage or incompatible input,
  130 for interruption. Give a reason, last completed stage, evidence
  location and a safe resume instruction. A successful exit cannot authorize
  a settings change.

## Preconditions and monitoring

1. Require clean pinned checkouts and verified installed revisions. Build
   separate immutable image IDs for different code, with matching base,
   PyTorch, Rust, guest, libraries and build options outside declared factors.
   Record the host, CPU quota, render node, runtime and device. Check idle
   state and exclude foreign competing work. Wait with progress for a busy
   device. Fail on unreadable sensors or ambiguous ownership. Use
   the existing device lock, Podman/crun and a private output lock.
   Pin the controller separately from the runtime commits. Before a handoff
   verify in a fresh checkout that the supplied revision resolves every
   required build, including alternatives no longer in the working tree.
   Check for missing Git objects or mismatched images before spending time
   on any arm. Use the same measurement code with each installed learner.
   Hash the controller helpers, including the sampler and layout code.
   Match the installed Python files to the selected revision. For each
   image compare the extension, dependencies, recipe, solver, writer and
   device from preflight to the actual process. Bind each measurement to
   the checked record and repeat the identity checks offline.
2. Reuse [source validation](../../../scripts/profile_capture.py) and
   [publication receipts](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/sampler_files.py). Hold the
   stopped writer lock, require a complete format-6 publication, verify the
   bundle hash, catalog, selected history and caches including SQLite state.
   Reject active writers, pending switches, redirection, overlap and ambiguous
   recovery. Pin historical dependencies explicitly or refuse the layout.
3. Verify a sparse/reflink or full private copy before each learner arm.
   Start from equivalent tested and visible caches and a fresh process.
   Never share writable databases, solver tables, mutable model state or
   filesystem links to live data. Mount the catalog read-only. Record cache
   warm-up and trial order. Disk cache warmth can vary even for identical files.
4. Print the schedule, run counts, source, output and logical state and
   cache sizes. Keep the workload fixed. The operator monitors duration
   and storage and can interrupt with Ctrl-C. Collection has no elapsed
   time, forecast, scratch or manual resume cutoff. Preserve solver and
   worker deadlines, validation rules and fixed measurement windows.
   Never launch additional rounds or repeat a measurement automatically
   to improve a result.
5. Append progress locally and report to the console at transitions and
   every 30 s through the closing recheck. Include stage, run, contrast,
   pair, role, build, attempt, elapsed time, last completion and free
   space where applicable. Keep guest streams, paths and tracebacks local.
   Report guest milestones outside the timed replay blocks. Recheck
   every input seal on exit, including failure. Verify again before reuse.
   Source mismatch blocks the entire round even if the changed bytes
   are subsequently restored. Interrupted verification alone allows a
   recheck. Reuse each verified opening inside its own private guest
   while checking the host, clone and guest independently.

## Screen

Bundle the smallest unresolved comparisons in one schedule. A CPU decision
with no device or interaction question stays out. No generic profiler pass.
Freeze the shortlist after CPU review. Include these controls as applicable.

1. **Fixed device work.** On one model and identical inputs and RNG states
   replay full and sparse writer draws, packed inputs and complete updates.
   Warm consistently. Restore mutable parameters, optimizer and generators
   outside blocks. Counterbalance idle / compute / copy / idle against
   idle / copy / compute / idle. Use [existing controls](../../../scripts/profile_roofline.py)
   and matched independent-process loads. Report bracket drift, issue time,
   synchronized time, idle endpoints, achieved pressure, clocks and available
   power readings. Predeclare workload, pressure targets, block counts
   in both orders, drift limit and variation estimate. For each load,
   compare synchronized time per unit of work with the slower of the two
   adjacent idle controls. Trigger the allocation test when the median
   relative increase for that load exceeds 5%, relative idle spread
   (range divided by median of idle times) and measured variation in
   each order. Report missing pressure or excessive drift as inconclusive.
   Do not infer a mechanism from host issue time.
2. **Mixed pipeline.** Run fixed real job streams through reference, the
   viable K and B finalists individually and together, with identical training
   and generation work. Include normal and stressed regions. Measure all
   completions and outstanding jobs. Compare other finalists under the same
   pressure only when their earlier result could reverse. Keep detailed
   observer runs separate. If local inputs cannot settle fitting, include
   one private reference capture in this command. Preserve the
   [two original populations](../data-model.md#fitting-populations).
   Keep routing and engine comparisons separate. Score an engine only
   under a pre-agreed protocol, including any pilot-dependent stopping
   rule. Include the [downstream checks](solver.md#downstream-decisions)
   for changes that could be selected. Without agreement, retain
   exploratory evidence and keep Z3.
3. **Allocation.** For the supported contention signal, compare 2/12/12
   with 2/12/14 on the same code and inputs. Fix all three worker counts
   explicitly, disable auto-sizing, confirm actual live workers and report
   changes of incarnation. Include a reference contrast at the selected
   allocation if combined effects are possible. These are trial settings.
   Preserve [automatic startup sizing](trials.md#automatic-sizing) for
   ordinary use. Other solver counts need separate review since skip and
   recovery decisions depend on them.
4. **Attribution.** For hardware-sensitive finalists pair each with a
   contemporary control. Test the strongest compatible combination, keeping
   mutually exclusive alternatives separate. A short simultaneous pipeline
   replay can reject a candidate or qualify its component claim. Avoid six
   long discovery runs per idea. If timing perturbation is plausible,
   repeat matched short windows with summary timing off.

Use the [timing contract](trials.md#timing-and-claims) in each comparison.
Report missing effects as unknown. Preselect the combination after reviewing
the screen. If interactions erase the benefit, keep the supported simpler
case or stop. An optional group failure need not discard independent evidence.
Never remove a failing guard from the declared requirements of a candidate.

## Short diagnostic

Round three addresses the [round-two findings](../results.md#phase-11--first-workstation-screen).
It cannot qualify a change. `assessment/focus/` and `scripts/diagnose-007.py`
have a separate controller digest so the round-two reader remains valid.
The host checks the original ZIP, reader, opening publication, catalog,
history and case digest. Hold the writer and device locks through closing
verification. Bind the controller, source, host and original KB record on
resume. The guest rechecks the installed package, device, solver, trained
weights, case digest and captured admission identities. Only scratch and
result mounts are writable. No new capture, source writes or global
settings are needed.

The restart unit is a block. The first block uses one verified private
copy of the original tested database and sidecars. Observe the mixed
pass after copying and then sparse admissions against that used copy.
This is a contextual observation. Different database sizes, prior hits
and writeback prevent treating it as a controlled comparison.

Repeat each of three other blocks in both orders (AB, BA, AB), swapping
the order of sparse and burst in the middle repetition. Use the original
2/12/12 allocation, 64 separate warm-up jobs, Z3 limits, 1,936 mixed
jobs in 22 waves, full/sparse reference sampling and 22 updates. Reset
the model, optimizer, seeds and worker processes between observations.
Keep the original trained model and comparison engine fixed.

- In mixed work compare Python and native scheduling with fresh tmpfs
  SQLite stores, both with detailed probes and with timing disabled.
  Compare fresh disk-backed and tmpfs stores on Rust, then reopen both
  populated databases with fresh workers and replay identical jobs. Each
  store has the normal warm-up. Fresh means no prior measured pass.
  Reuse is a same-tape upper bound. It always follows population.
- On the two admission blocks compare disk-backed SQLite and tmpfs
  SQLite on the same Rust workers. Start each on an empty store. Use
  the screen's 160 direct and 160 cross jobs per load at widths 1 and 8.
  Width 1 can overlap one direct and one cross job. End at owner
  collection and independently check each result outside the timer.
- Retain exact work, semantic signatures, per-wave token counts, checks,
  failures and route samples. Match the original screen even when both
  members of a pair drift. Separate notifications from selector wakes,
  owner CPU from relay CPU, and first eligibility from subsequent refills
  per worker incarnation and route. Refill counts below 100 cannot
  establish the corresponding tail claim.

Detail mode observes tested-store SQL on disposable worker connections.
A connection-local temporary trigger marks entry into an insert. Time
before the marker includes SQLite setup, scheduling and lock waits.
Time after it includes the statement and commit. Report overlapping
statement calls, thread CPU, wall, busy and locked codes, including
failed calls. Reads cover execute, excluding later fetch and decode.
The trigger and numeric scratch logs in tmpfs add overhead. Keep these
comparisons separate from timing-off observations. Preserve WAL sync,
timeouts and retries.

Record successful cache traffic and hit counters, optional worker
`/proc/PID/io` deltas and host issue and HIP stream intervals alternating
sampling and update. Read events after the existing wave synchronization.
Stream intervals include stalls. Worker block I/O covers all files.
A disk-backed database can hit the OS page cache. Tmpfs still uses
memory bandwidth. Neither observation measures DRAM traffic or proves
a bandwidth bottleneck. Check useful elapsed time and GPU timings
together before recommending a cache.

The `007-focus-v1` ZIP uses the same five bounded member names and
redaction rules. Attempts identify ordered blocks and attempt numbers.
Windows hold their ordered cells. Checks bind opaque job IDs to the
original capture. Comparisons are recomputed from the measured costs
using one minus treatment time divided by control time. A missing or
failed pair earns no saving. The manifest binds the prior ZIP, build,
reader, round identity, verification and member lengths and hashes.
The offline command prints JSON without accessing the original state.
On external interruption retry only the clean incomplete block. Preserve
adverse evidence, reject incompatible resumes and never rerun a failed
cell to improve its result. A missing prerequisite, damaged result or
invalid seal cannot support a claim. Keep the reference in every case.

## Qualification

Compare the cleaned combination without experimental runtime switches
against an unmodified reference. Use the same workstation, opening save,
catalog, histories and fixed allocation.
An allocation change must have its own contrast and approval. Label a
fixed-split result with that split. Never generalize it to automatic sizing.

- Require at least three alternating pairs. Default order is R/C, C/R, R/C.
  Restore each arm independently. Recheck revision, settings, actual split
  and counts throughout. Reject a mixed settings period, counter reset,
  unmatched cache, unplanned fallback, missing report or incompatible scope.
  Check each arm internally before comparing across revisions.
- Predeclare a common catalog gate from the opening position. Specify a
  pass, usable-record boundary, tolerance and required subsequent regions.
  Warm for at least 300 s after first live progress and worker settlement
  with advancing submissions, tokens and updates. Take the first eligible
  live report at the agreed boundary. Include release and submission
  coordinates to check read-ahead. Register a tolerance from baseline report
  spacing before either arm. If either cannot align, invalidate that pair.
  Include both ordinary and congested coverage. For the same catalog the
  [155,000–162,000 region](../../006-profile-whole-system/refresh.md#verification-has-two-distinct-loads)
  is one candidate. Select regions by position, never by realized speed.
- Measure to the first whole report at or beyond **3,900 active seconds**.
  Require a routine publication and a later training update within the gate
  and coverage of the agreed regions. Missing coverage invalidates the arm.
  No post hoc trimming or extending the faster arm. Use the discovery clock,
  excluding restoration, warm-up, final drain, exit saves and review. Keep
  waits, worker replacement, GC and periodic publication. Avoid a process
  runtime limit as a substitute for the measured gate.
- Use the same `OEIS_PHASE_TIMING=summary` on both arms for the primary
  window. Disable detailed handoffs, device traces and per-operation probes.
  Check summary versus off on both builds in short paired controls. Timing
  off lacks full flow and position details. Use common ordinary counters
  for sensitivity and deterministic replay for equivalence. If enabling
  summary changes the conclusion beyond variation, withhold the claim.
- Stop cleanly after the gate. Verify terminal counters against the **last**
  complete exit generation, its bytes, model and run. Require exit zero.
  Reopen a separate shadow of that generation with the same history.
  The 005 reopen helper verifies identity only. Require a new submission
  and a completed unit of work in that invocation. Validate the ordered
  continuation on a controlled replay separately from live completion order.
  Record positive, finite restart time separately for operator review.
  Missing receipt, hash, clean exit or progress invalidates the pair.

Six arms require at least seven hours of warm-up and measurement. Plan for
additional alignment, copies, recovery, saves, shadow opens and verification.
One failed arm cannot be averaged away. A writer change also requires an
independent writer comparison meeting [Spec 005](../../005-device-resident-grammar/spec.md#measurable-outcomes).

## Accounting and release

Use [benchmark_window](../../../src/oeis_learn/discovery_windows.py) and
[work_balance](../../../scripts/profile_report.py) within each arm. Require a
single continuous settings period. Never choose the most favorable segment.

- For fast, solver, visible, direct admission, cross admission and stateful
  work require opening pending + entries − exits = closing pending. Reconcile
  completed, failed, timed-out and other terminal exits. Track reassignments
  separately from new submissions. Inspect trajectories as well as endpoints.
- For fitting trials, reconcile each request across stages and each paired
  assignment across engines. Report actual solver calls separately. Use
  the private replay for details unavailable in ordinary windows. Keep
  the original case mix and disagreements identifiable by opaque IDs.
- Report submissions across all sources per active second, ordered mix and
  variety, tokens, updates, draw counts, visible and fitting work, subset
  retries, solver skips and recoveries, recipients and skip causes, coverage,
  route completions, delay, deferral, failures, pauses, save stalls and
  first IDs by source, band and route per active hour and million submissions.
  Give counts and exposure for each ratio. Compare equivalent work and
  per-submission quantities as well as rates. Zero denominators remain unknown.
- Show the [between-pauses](../../006-profile-whole-system/contracts/review.md#follow-up-measurements)
  sensitivity by excluding entire reports intersecting full GC or periodic
  saves. Withhold it on incomplete event counts. The sustained denominator
  decides. Never splice diagnostics into the ordinary clock.
- Obtain precise per-route p95/p99 delay and fresh/reuse details in matched
  queue replays. Where ordinary endpoints lack a counter, name its separate
  source and never fabricate an ordinary measurement. Investigate lower
  work per submission, divergent backlogs, starvation, lost receipts,
  changing policy or elevated failures. Require matched evidence resolving
  each discrepancy before crediting a speedup. First-ID counts are descriptive.
- Report every paired gain and reference spread. Apply [adoption guards](trials.md#timing-and-claims)
  even below the 25% goal. Always keep a behavior change isolated until
  approval is recorded for its evidence, deployment scope and rollback.

## Resume and portable evidence

Use versioned attempt receipts, dependencies, atomic durable writes and
content hashes. Verify identity, stage order, all outputs and dependencies
before reuse. Never import an unverified partial measurement. Retry damaged
or interrupted collection on a fresh copy and invalidate its dependents. Preserve
independent valid results and earlier failures. A changed round seal requires
a new directory. A measured rejection stays visible on every resume.
Classify failures by cause. On manual resume repeat an externally
disrupted pair in full. Retain a contiguous history of all attempts.
A candidate crash or failed guard
disqualifies that path and cannot be retried as a disruption. Preserve
the failed attempt even if its measurements are unusable. Missing
mandatory evidence blocks a positive result. A skipped conditional
comparison needs its frozen trigger and the observed reason for skipping.

Write one `review.zip` per workstation round, even on a recoverable failure.
Use an allowlist of `manifest.json`, `attempts.jsonl`, `windows.jsonl`,
`comparisons.jsonl` and `checks.jsonl`. The manifest binds schema version,
safe build and workload IDs, schedule, source verification, decisions and
lengths, row counts and digests for the four data members. Record the
ZIP digest separately in the decision record. Include raw **numeric** pair inputs,
units, validity flags, redacted failure categories and gate results. Keep
paths, logs, exact programs, sequences, models, raw traces and saves local.

Cap compressed size at **30 MiB** and decoded members together at 128 MiB.
Validate size, names, uniqueness, schema, IDs and dependencies before use.
Reject redirects, duplicate keys, bad hashes, inconsistent sums, nonfinite
values and excess expansion. Reduce optional histograms first. If core
evidence cannot fit, return a compact failure with the omission reason.
Recompute decisions offline from numeric rows. Match the schedule,
thresholds, expected arms and approved exceptions against the reviewed
controller's frozen definitions before treating results as eligible.
The manifest cannot authorize omitted arms or relax a guard. A compatible
reader without the expected schedule may report observations only.
Verify separate status for collection, each contrast and adoption
eligibility. No partial success, self-reported winner or missing control
can confer approval.

## Phase 22 latency screen and single sustained follow-up

The first command is `./scripts/benchmark-007.py latency`. Use the same
sealed stopped source for all fresh copies. Probe both wheels before
copying. Use fixed 2/12/14, full matching, archive transfer, Z3, the
reference sampler and identical summary observers. After 4,096 releases
measure 20,480 releases in each arm. No deliberate save, restart or
device synchronization inside generation. Report direct and recipient
waits with their denominators, worker losses and deadlines, publications,
reuse, training value, GC coverage and aligned resource readings.
Treat missing sensors as unknown. This is a component screen only.

| Order | Only change from the indicated control |
| --- | --- |
| R | Original Python reference at f44cd6b8 |
| S | Rust workers, pooled runtime, shared execution and native retained state |
| D | S with earlier check dispatch |
| C | D with authenticated recipient reuse |
| P | C with sharing disabled, retaining pooling |

Inspect S/R, D/S, C/D, C/P and C/R. Preserve unfavorable results. Look for
direct p95 within 5% of R, no losses, comparable learning and checks per
page, and lower time per unit of useful work. A single short contrast
cannot establish repeatability. Reconsider the candidate after this screen.

After selection use `./scripts/benchmark-007.py confirm`. For this phase
one new R then C pair supersedes the prior three-pair execution requirement.
Keep the 24,000-release startup, minimum 300 s readiness check, at least
3,900 active seconds including ordinary saves, exit publication and
32-page fresh restart on each side.

Where the stopped training files have not changed, add
`--reference ~/oeis-007-matched` for just one new C arm. Before building,
verify the previous complete three-pair ZIP and controller manifest,
including the full stopped input seal and device. Import the first R
arm in execution order. Retain its original timing, build and restart.
Check the publication and platform against C. Recheck the source after
collection. A mismatch requires an independent fresh A/B. Report the
historical provenance. A publication digest on its own is insufficient.
Do not assign zero variation to one reference or claim a replicated pass. Report the observed 25% target and guard outcomes,
leave repeatability unassessed, and require review before adoption.
Historical ZIPs retain their original schedule and interpretation.
