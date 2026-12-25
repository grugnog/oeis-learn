# Operations and comparison protocol

Use the [current CLI](../../../src/oeis_learn/cli.py) and
[existing profile workflow](../../../scripts/profile-hip.py). All paths for
candidate trials refer to private copies. There is no production selector
between old and new coordinators.

## Operator contract

| Situation | Required behavior |
| --- | --- |
| Start or resume | One `oeis-learn run` invocation, current defaults and saved settings. Report selected generation, actual backend, effective counts and any fallback. |
| Device and workers | CPU and HIP, reference writer and device variants `compiled`, `rust-expanded-graph` and `triton-fused-graph`. Preserve automatic sizing, fixed counts, learner and proposal batch sizes, solver deadline and archive-transfer settings. |
| Supervision | Preserve periodic saves roughly hourly, clean stop, `--log-progress`, monitor, status and worker failure details. Make terminal errors actionable. |
| Catch up | `--drain` stops new pages and saves. Report pending fits, active and parked checks, remaining recipients, deliveries, audit and review debt, oldest age and blockers. Never count a blocked exit as a completed drain. |
| Repair | After restoring storage or the exact source, `--retry-verification` starts one bounded pass. Only an explicit `--extra-fuel-tiers` permits 1–3 further fourfold tiers. Report remaining scope on restart. |
| Review | Preserve `--maintenance off` and `follow`, review limits, enrollment, cancel, historical queries and `--compare-rewrites`. Required audits stay active with review off. |
| Historical use | Preserve listing, related search, scoring, replay, explicit generation comparisons, import and rollback. Read old profiles with missing fields marked unavailable. |

Once per minute by default show totals, changes and rates for distinct
currently eligible entries, counted once in the inclusive bands 20–99,
100–999, 1,000–9,999, 10,000–99,999 and 100,000+. Separate historical
and current gains, new structures, repeats, improvements and withdrawals.
Show pairs checked, admissions, retirements, active and suspended counts,
new suspensions, reactivations, suspended cancellations, per-stage progress,
queued and in-service work, oldest age with units, actual training use,
model version, last save and stop reason. Distinguish no work, computation,
capacity wait, storage failure and a missing source. Keep partial and
below-20 evidence in audit results. Check both [flow balances](../data-model.md#work-and-reservations)
at each compatible interval.

Keep regular counters inexpensive. Detailed traces, storage statement
timing, per-event correlation and device probes are opt-in. Validate the
existing monitor, profile capture, review, offline regroup and recovery
against current and previous reports. A counter reset, missing clock or
unobserved interval must never appear as a measured zero.

## Before comparing candidates

1. Pin [8560932b](../research.md), candidate revision, wheel and guest digests,
   Python, Torch, Wasmtime, SQLite and solver versions, CPU topology and
   quota, worker settings, thread limits, seeds, batch sizes, catalog,
   settings, checkpoint parent, initial pending work, ready times and cache
   condition. Use separate processes, directories, writable caches, logs
   and counter stores for each attempt. Run no builds or parallel tests during
   measurement. Collect process and cgroup CPU, throttling, run queue, host
   load, steal time, storage conditions and available frequency or pressure
   data before and after. Record unavailable signals.
2. Build a deterministic finite input schedule from pinned proposals,
   retries and authenticated fits. Include the [three reference cases](../research.md#fixed-replies),
   a common-prefix group with failure at pair 11,362, shifted sparse and
   negative indices, repeats, audit splits and a mixed backlog. Calibrate
   steady arrivals below observed service, bursts above service with gaps,
   sustained overload, a quiet interval and final drain on the reference.
   Freeze the actual mix, counts, times, worker allocation, periodic save
   point and draw schedule inputs **before** evaluating the candidate.
   Publish the recipe and hashes. Label synthetic reconstructions.
3. Preselect **elapsed wall time from first scheduled release through the
   final durable save after drain** for that mixed schedule as the primary
   integrated outcome. Include pacing, backpressure, ordinary collection,
   mandatory audits, a routine save and completion of all recoverable work.
   Report setup, restore and startup separately. Retain blocked-work cases as
   safety tests. Never compare a complete drain with an early exit.
4. Repeat the same build against itself in balanced order on private copies.
   Begin with three pairs per order, alternating which copy runs first.
   Use the same procedure for reference and candidate. Preserve every raw
   pair and its ordering. For positive lower-is-better measures compute
   log(reference / candidate), and reverse the ratio for higher-is-better
   rates. Report absolute values, paired median, spread, both order strata
   and reference repeat distribution. Require both order medians to favor
   the candidate beyond the larger absolute reference order median and
   typical absolute paired variation (median absolute log change).
   Report 95% paired bootstrap intervals, resampling within order with
   the recorded analysis seed and giving both orders equal weight. If those
   intervals include no improvement, ordering reverses the conclusion,
   noise dominates or coverage differs, mark the result inconclusive.
   Add balanced local repeats to resolve ambiguity. This is an analysis
   rule, never a runtime cutoff. Use absolute differences for zero counts.

## Three levels of evidence

| Level | Hold fixed | Compare and verify |
| --- | --- | --- |
| Replay | Initial work, exact frames, claims, poll groups, random streams and decision events | Compare committed roots and decisions after each boundary. Check all recipient outcomes against independent single-entry WASM evaluation. Repeat with legal reorderings, duplicate and damaged frames, withdrawals and hidden-only perturbations. |
| Component | Same work and inputs on isolated copies | Compare current grouped processing, one-time preparation, prepared writes, retained selection, direct frames, compact payloads, fixed and adaptive slices, synchronous and concurrent preparation. Change one factor at a time. Charge both ends and rebuilds. |
| Integrated | Same released inputs, coverage, workers, learner, save schedule and resources | Run actual subprocesses and PyTorch updates. Include a fixed fit stream through real checks and a separate full proposal-to-fit replay with real fast and solver workers. Compare the retained combination and each safe removal. Measure overlap, backpressure, fairness and end-to-end cost. |

The primary mixed run uses fixed successful fits to keep the work equal
through checking and learning. Use the same logical fit admissions even
if backpressure delays them. Count the external waiting list until intake
finishes. Include actual model work at fixed decision opportunities. Keep
its generated outputs out of the fixed arrival stream. Exercise normal live
feedback and page release separately, including model, independent, edit,
refit and transfer sources. A difference in live order is diagnostic. Replay
the recorded order to test exactness. Timeouts or divergent successful fits
in a live run cannot silently change the primary denominator.

## Measurement definitions

- **Resolved recipient** counts a new definitive binding and entry outcome
  under the pinned policy once, including a decisive failure. Fresh evidence
  from shared arithmetic qualifies. Exclude prior verdict reuse, visible
  exclusions, incomplete sources, suspended checks, retries and audit work.
  Report each separately. Report programs completed, origins, pair counts,
  actual executions, reuse, long checks, audits and service gaps by class.
- **Efficiency** is total coordinator CPU seconds, including native I/O,
  preparation helpers and coordination shifted to worker processes, times
  1,000 divided by resolved recipients. Partition by thread and activity
  once. Report whole-process-tree CPU and wall time, peak memory, bandwidth
  where measurable, reads, writes, WAL, physical and logical storage, bytes
  and copies per reply, save and restart costs. Use counts and elapsed time
  when a denominator is zero.
- **Latency** runs from worker completion to successful outer commit using
  matched monotonic clocks. Report median and p95, group sizes, stage waits,
  transfer, decode, validation, bookkeeping, SQL, release, claim and dispatch.
  Separate service CPU and waiting, queue residence, learner preparation,
  optimizer completion, acknowledgement and save. Keep inclusive spans and
  exclusive components distinct. Measure overlap as interval intersections
  on a shared clock. Do not sum parent and child spans or the same I/O
  thread twice. Report clock gaps, missing IDs and unobserved costs.
- **Feedback** follows a fixed cohort and common horizon from first committed
  offer to first successful use. Report the fraction served and waits for
  remaining offers, including withdrawals. Report median only if at least
  half are served in each arm. Use the entire cohort as denominator. Keep
  prior active offers separate. A lower served fraction or recipient rate
  beyond repeat variation disqualifies a latency gain.
- **Service** reports resolved recipients, distinct newly verified entries,
  new offers, samples, first successful uses, repeated uses and optimizer
  updates per active hour. Include routine pauses. Separate first uses of
  a verdict from first uses of an entry. Report backlog and oldest age at
  start, intermediate boundaries, last intake and drain. Report total drain
  and overlapping work separately. A short run cannot establish model quality.

## Integrity, interruption and decision

Use the [quickstart](../quickstart.md) and the fault and pressure scenarios
in the [plan](../plan.md). Verify profiling on and off against identical
ordered inputs. Reconcile independent evidence and coverage, pending and
parked balances, usage and next RNG choices. Preserve discarded, failed,
slow and zero-yield observations with explicit status. Never abort for an
ETA, assumed copy speed, expected utilization or measured benefit.

Reuse the [profile evidence lifecycle](../../008-expand-program-discovery/contracts/validation.md#evidence-lifecycle-and-hip).
Key each case by input, revision, configuration, hardware and protocol
digests. Write attempts privately, finalize hashes atomically and resume only
missing compatible cases. Quarantine damaged results. Report progress,
elapsed time, last completion, outstanding work and real storage pressure.
Keep a compact allowlisted review archive with counts, sanitized errors,
paired measurements, identities and completeness. Exclude held-out terms,
raw worker frames, database contents, private paths and learner payloads.
Test redaction with planted sentinels.

Plan for **zero** dedicated HIP runs. If the local decision depends on
device-stream completion, host overlap or shared bandwidth, explain the
remaining question and estimated setup, active and save time. Combine the
minimum matched windows into a single resumable invocation of the existing
profile workflow on private copies of one stopped save, with one `review.zip`.
Reuse compatible evidence. Seek agreement before additional runs.

Record retain, replace or defer per move, including reversals, shifted
costs and the effects of safe removals. Promote only after correctness,
recovery, operator compatibility and a primary integrated gain. A slower
enabling change needs evidence of a larger gain in combination. Keep the
reference if inconclusive. Remove superseded paths, temporary switches,
adapters and one-off probes after selection. Keep reusable tests, measurement
definitions, input recipes, comparison results and pinned historical source.
