# Comparison command, rounds and review

[Plan](../plan.md) · [Data model](../data-model.md) · [Trial rules](trials.md) · [Validation examples](../quickstart.md)

## Interface

Proposed checkout-only interface. Keep the installed learner and launcher
unchanged. The comparison driver owns experimental selection. It never
writes a production setting, selects a live image or starts normal training.

```text
python scripts/validate-007.py cpu --output DIR
python3 scripts/validate-007.py screen --output DIR [--state DIR] [--catalog DIR]
python3 scripts/validate-007.py qualify --output DIR [--state DIR] [--catalog DIR]
python3 scripts/validate-007.py review ARCHIVE --output DIR
```

- `cpu` runs bounded fixture pairs, deterministic continuation and fault
  checks without ROCm or workstation data. Rehearse the controller and
  archive verifier with simulated processes and clocks. Label synthetic work.
- `screen` is round two. `qualify` is the optional third round. Use the
  stopped installation selected by `OEIS_RUN` or the normal `~/oeis-state`
  default. Resolve its recorded catalog, with `OEIS_CATALOG` or `--catalog`
  on unmanaged inputs. Reject disagreement with managed selection.
- Freeze the schedule in the reviewed checkout for each round. Resolve it
  into `manifest.json` before work. Include the full reference and candidate
  revisions, contrasts, thresholds, enabled groups, worker settings, gates,
  workload limits and approved exceptions. Use a closed registry of trial
  builds. Freeze conditional comparisons, their triggers, skip reasons
  and maximum scheduled work as part of this schedule. An uploaded archive
  cannot select commands. The third round binds the selected combination
  and the digest of the screen archive when applicable.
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
   [publication receipts](../../../assessment/sampler_files.py). Hold the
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
