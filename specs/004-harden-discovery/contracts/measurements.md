# Measurement and study contract — Spec 004

[Plan](../plan.md) · [Study questions](../spec.md#required-studies-and-decision-criteria) · [Operator interfaces](operator.md)

## Inputs and results

Proposed CPU entry point, calling small functions in `assessment/`. Use existing
trainer benchmarks and the workstation wrapper for device and integrated timings.

```text
python scripts/discovery-study.py STUDY --evidence E --output O [--seed K]
    [--guest WASM] [--catalog C] [--state S --generation G] [--history-root H]...
    [--rules RULES] [--panel FILE] [--baseline-model FILE]
```

- Choose `inventory`, `windows`, `replay`, `round`, `rates`, `recipients`, `ranking`
  or `encoder`. Use a separate output directory per comparison. Never write into a
  source. Inventory verifies the [repacked evidence](../research.md#evidence-available-before-implementation)
  and records usable subsets. Check the guest against the archived digest before replay.
  Rebuild frozen packages from verified structures and bindings. Never run uploaded code.
- A panel is a JSONL list of origin or entry IDs with split, family, prompt digest,
  source reference, exposure label, matching stratum and proposal budget where relevant.
  Recipient panels preserve arrival order, visible hits, eligible recipients, pending
  keys and dispatch opportunities. Rate panels preserve the pre-window cache identity.
  Save the ordered selection and seed alongside results. Record missing and conflicting
  inputs explicitly. A selected success export cannot represent a stream of attempts.
- Write one small `result.json` with question number, input identities and scope,
  code and settings, baseline, primary measure and limits, arm and repeat rows, raw
  denominators, validation differences, median and range, missing evidence, trigger
  status, decision and reason. Keep case details locally as needed. Return nonzero for
  invalid evidence, interrupted runs or failed invariants. A documented gap can produce
  a valid limited result. Report each question as keep, change, defer or open, including
  the decision any missing input could change. Never turn unavailable observations into
  zeroes. No study writes training state or grants permission to deploy.

## Timing and acceptance

Freeze the input order, settings, allocations, cache state and stopping rule before
running either arm. Use three paired repeats initially, alternating which arm runs
first. Reset to equivalent copies. Use monotonic wall clocks and report overlapped
worker CPU and device time separately. Retain every repeat, including failures.
Repeat a disrupted pair from the same inputs and record the disruption.

Record the following proposed defaults before measuring a timing trial.

- For higher-is-better primary metrics use `(candidate − base) / base` per pair.
  Reverse the numerator for elapsed time. Require the paired median to exceed **both
  3% and (max base − min base) / median base**. For a zero denominator report raw
  values and withhold relative claims. Predeclare any workload-specific replacement.
- Allow at most a 5% increase in median p95 direct delay, peak resident memory and
  save stall relative to their baselines, subject to stricter device and disk budgets.
  Require no new failures, timeouts, direct starvation, missing work, changed outcomes
  on equivalence trials, lost provenance or duplicate credit. Compare counts on
  identical work. Count additional safe qualifications separately for rule changes.
- Retain the simpler implementation on a tie or a failed guard. Recheck every isolated
  gain in its end-to-end workload. The rule stopping test, absolute turnaround targets
  and statistical tests below have their own criteria. Discovery counts are descriptive.

## Start with study 9 — Throughput and first qualifications

Extend `Run.progress` and save summaries. Tie `Archive.accept` and `Attribution.passed`
to the first eligible event for the ID, preserving a durable seen set through restarts
and rebuilds. Keep the old 100-match marker. Tag promotion, retry, repeat, conversion
and requalification separately. Break down first events by tier, route and proposal
source, including unknown. Reconcile events to a completed publication before using
saved totals. Report unsaved tail and rolling windows separately.

For endpoints in one run and settings period take differences in total submitted
proposals across `proposal_sources`, `training_metrics.optimizer_steps`, first IDs and
active seconds. Verify continuity and membership. Reject counter decreases and split
on resets. Do not substitute the search cursor for proposals. For the G52 extract,
use `random.active_seconds` and cross-check the increase in `sequences_solved` against
the sums of `first_short` and `first_full` in `strategy_metrics.by_strategy`. The
historical active clock can include save stalls.

The current `Novelty.report` omits that clock. Accumulate monotonic time from when
dispatch becomes possible until quiescence across sessions, including in-session saves.
Persist it in the progress summary with a start generation. Exclude startup, downtime
and offline rebuilds. Record elapsed time and save interruption separately. Leave gaps
unknown and keep clocks of different scope in separate windows. Report proposals and
steps per active second, plus first IDs per million proposals, per step and per active
hour. Undefined rates are null with a reason.
The [G34–52 fixture](../spec.md#measurable-outcomes) must yield 706 first IDs,
including ten short solves, 66,490,692 proposals, 702,911 steps and 67,223.8 active
seconds. Reconcile 10.62 per million, 0.001004 per step and 37.8 per active hour.

## Studies 1–4 — Safety, cost and comparison coverage

1. **Replay.** Reconcile events, bound pairs and IDs by era before attributing
   failures. Replay the recorded first index, then the ordered comparison window
   where available. Hold bindings and limits fixed for isolated, all-except-one and
   combined runs. For every enabled family record preconditions, removed evaluation,
   scope, counterexamples, recovered integers, actual coverage and disposition.
   Include the cases in SC-001 and both A000004 bindings. Minimize failures from
   seeded typed programs and new fits into permanent Rust tests.
2. **Rounds.** Freeze representative and held-back sets by canonical structure before
   ranking patterns. Count frequency, guarded or absent rules, age, fallback, removable
   target tokens and execution cost. Test one family per successive baseline. Include
   EOS. Regroup eligible representatives and replay identical draw seeds under
   `Archive.sample_examples`, including its one-in-four stateful choice where available.
   Measure total target tokens per fixed draw budget, distinct merges, eligibility
   changes and time on both sets. Label proxy results when actual pools are absent.
   Reserve fresh held-back groups for any retuning after inspection. Retain only
   safe gains confirmed on untouched structures. Apply the Phase 12 criteria below
   to new expansion rounds. Keep earlier recorded measurements and safety work
   independent of this test.

   **Phase 12 structural acceptance**

   - Pin the guest, execution rules, source revision, ordered index identity,
     binding, baseline rule order/version, split, seed, budget and sampler before
     ranking. Group transitive matches of canonical inputs and baseline outputs
     across fits and origins. Separate original pairs, exported full matches,
     controls and generated challenges. Record rule age, fired, guarded, absent,
     cost-declined and budget-limited proposals with audit references.
   - Require complete FR-010 coverage on every changed bound executable through
     its contract stop. Resolve rejection or inconclusive comparison to the original,
     qualify it independently and score that selected target. Count early stops,
     recoveries, retries, resource outcomes and coverage. Single-index, synthetic,
     missing-source and unverified screens have no adoption weight.
   - Before and after regrouping report shorter/equal/longer event counts, distinct
     merges, gained and lost eligible audits and IDs, winners, missing draws and
     fallback. Use identical budgets and entry schedules. Preserve observed draw
     multiplicity and stateful membership where available. Report paired common-ID
     weights separately from additions. Never discard missing draws or present a
     smaller eligible pool as savings. Proxy draws support prioritization only
     until representative exposure and coverage have been validated.
   - On each set compute `(baseline_tokens - candidate_tokens) / baseline_tokens`
     over all matched draws including writer EOS and the full cost of sharing.
     Zero baseline, incomplete panels, gaps, eligibility losses, or any unexplained
     divergence block adoption. Both results must be strictly positive versus
     the last accepted baseline. Inspect examples for preservation of mathematical
     structure. Time and space constrain feasibility. They cannot earn adoption.
   - Only accepted sequential rounds advance the baseline. Count consecutive
     held-back savings below 1%, reset at or above 1% and stop discretionary
     changes at two. Never count same-baseline probes, speed-only results or
     correctness repairs. Report any earlier stop for lack of supported candidates.
3. **Rebuild.** Start with 100, 300 and 1,000 pinned originals at 1, 2 and 4 workers
   on four fixed CPU cores. Include unchanged, changed, costly, colliding and fallback
   inputs, and reserve disjoint structures. Report sampling and setup separately.
   The 600-second exploratory target includes history reads, normalization, preparation,
   native transfer, comparison, qualification, grouping and writes. Require complete
   authenticated inputs to claim it. Vary batching, execution sharing and prior reuse
   individually. Compare selective, interrupted and repeated runs with exhaustive output.
   Prefer lowest peak extra bytes among equivalent options meeting the target.
   Project bulk time from per-stratum observed work and service rates with the measured
   range. Check a larger held-out run. For catch-up require sustained lower-bound
   service above upper-bound arrival rate in the same work units. Price final backlog,
   sealing, verification, continuation and rollback. Set time, disk and pause budgets
   from those observations before scheduling a switch.
4. **Rates.** Measure optimized full-rate hit and miss costs first. Keep production
   at 100%. On copies run 0, 10, 25, 50 and 100% from the same verified pre-window
   cache with private subsequent writes. Re-run in reverse arm order. Honor exact
   prior verdicts including rejections. Require every mandatory check in FR-013.
   With no trusted versions this can leave zero discretionary cases. Also run a
   labelled hypothetical trial for a reviewed candidate and a separate historical
   risk reconstruction using only knowledge available at each decision.

   For a discretionary pair, hash the domain tag `oeis-comparison-sample/v1` and the
   canonical [comparison identity](../data-model.md#reuse-boundaries) with SHA-256.
   Choose the whole pair if the unsigned big-endian digest times 100 is less than
   `rate × 2^256`. Exclude rate, worker, retry, encounter order and search random state
   from the key. Log fresh, reused and unchecked decisions before joining the full
   reference. Qualify every selection. Report saved time, missed events, distinct
   defects, affected IDs and eligible examples, and work and elapsed time to first
   detection, including never detected. Test reordering with identical prior evidence.
   Inject a faulty rule and exercise withdrawal and repair under FR-014. Neither
   simulation supplies production trust.

## Phase 12 output files

Use the [CPU procedure](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/specs/004-harden-discovery/quickstart.md#compare-shorter-writer-programs-on-cpu).
`typed-rewrite/v4` identifies the defaults and legacy-only trials. Selecting
a new switch or `strict-cost` invokes `typed-rewrite/v5`. The native registry
sets the canonical order. Preserve that order, the version, both exact bound
sides, guest, limits, source identity, ordered indices and comparison policy
on reuse. The trace contains committed transformations. An optional
`declined` field records the last cost, literal-load, invalid or work-limit
decision. `term-limit` skips a local match beyond eight terms. A whole-pass
budget stop restores the preceding legal proposal. Charge the final legal
writer after remapping, including all repeated ordinal tokens and EOS.

- `panel.jsonl` identifies the archived full-match start by audit ID, entry,
  source, recovered assignment, execution rule digest, source ID, matched
  prefix length and index digest. The v4 structure, connected group, form and
  split are fixed before trials. The exclusion manifest and new panel have
  independent SHA-256 pins. A changed panel requires a fresh declaration.
- `history/result.json` records the full historical reproduction counts,
  new rejections, resolutions and per-arm dispositions at the recorded index.
  The optional literal screen counts expansions across nonreserved structures.
  `changes.jsonl` identifies every verdict change against v4. `failures.jsonl`
  preserves each distinct new failing pair per audit with trace, limits and
  originating arms. Remove one switch at a time until no single further
  deletion preserves rejection at that index. The resulting `minimal` list
  is one explanation, potentially among several. This diagnostic cannot
  establish either eligibility or successful equivalence.
- `originals/` rechecks authenticated historical starts on their full input
  windows. Keep its split reports separate from `evaluation/` and `held_back/`
  for the fresh full matches. Each selected JSON line identifies the origin,
  arm, selected structure, fit, writer tokens, slot map, trace, disposition,
  comparison and independent qualification stop. Exact indexed executions may
  be shared within a process. Count logical inputs even on a cache hit.
- In the scores, `wins/ties/losses` compare selected event lengths before
  grouping. `merged` counts excess eligible events. `winners` identifies the
  retained audits. `draw_counts` gives each winning audit's multiplicity.
  `draw_wins/draw_ties/draw_losses` compare paired sampled lengths after
  grouping and are withheld for gaps. Even without a single event expansion,
  regrouping can change the sampled structure for an entry. Report additions
  separately from common-ID savings. `opportunity` lists traces, absent forms,
  guard, decline and fallback IDs. A detected form alone carries no credit.
- The `round --structural` panel uses one JSON object per origin with `origin`
  and `split` (`evaluation` or `held_back`). For observed comparisons supply
  `stateful` as an explicit membership boolean and `draws` as a list of
  zero-based ordinals for that split, including empty lists. Preserve the
  originating audit for each observed draw and charge its selected template
  through the winning binding. Ordinals must cover the entire budget exactly
  once. Missing membership, partial receipts, retries and new failures block
  acceptance. Without receipts the Archive sampler draws once per seed plus
  ordinal on the shared entry set. Proxy totals only rank further research.
- `timing/result.json` keeps the alternating pairs, sampled IDs, selection
  digests, throughput and Linux worker peak RSS in KiB. Warm the normalizer
  once before five passes over the same 489 inputs. Review the same first
  twelve audit IDs per split in fresh processes with empty execution caches.
  Startup is excluded. Never compare arm times from the shared execution
  matrix as independent rates.

See the [algorithm inventory and licenses](../../../THIRD_PARTY_NOTICES.md)
and the [CPU decision table](../results.md#t159t198--native-structural-trials).

## Studies 5–8 — Recovery, storage and workers

5. **Recovery.** Time launch through the first completed optimizer update on intact
   copies. Report independently observed cold, warm and forced exhaustive paths.
   Record how cache state was obtained. A fresh process alone cannot establish cold
   storage. Separate selection and bundle checks, search restore, activation, reads,
   validation, decoding, dispatch and first-use costs. Report capture, serialization,
   hashing, sync, commit, publication, model export and observed interruption of useful
   training on saves. Record intervals and their union. Target under 300 seconds for
   each routine median at G52 scale. Verify next draws, membership and every fault in
   SC-007 before accepting a faster path.
6. **Storage.** Inventory allocated blocks and free space by volume before, during
   and after each stage. Include temporary sorts, SQLite journals and WAL, scratch,
   caches, copies, retained dependencies and rollback. Count shared files once.
   Reconcile to volume deltas and mark interference or uncertain shared extents.
   Report maximum simultaneous extra allocation over the intact installation,
   separating study copies from recurring costs. Record two matched inventories
   of active state, recomputable tests and unique history. Normalize growth per
   million submissions and per retained audit. Compare smaller SQLite indexes,
   compressed values and bounded cache eviction independently, then the best safe
   layout against optional DuckDB reading a fixed Parquet export. Time scans, point
   reads, misses, replay, concurrent training and listing, recovery and migration.
   Include export time and peak bytes. Require replay parity and workload gains
   covering conversion and upkeep.
7. **Recipients.** Record the same ordered visible hits, direct work, eligibility and
   dispatch opportunities for both arms. Compare uncached and shared native execution
   with independent early stopping per recipient. Report fan-out, required, attempted
   and skipped by reason, unique and duplicate executions, hits, coverage, check time,
   recipients and new qualified IDs per busy check worker-second, and p95 direct wait.
   Reconcile all recipients, first failures, predictions and admissions before pricing
   the gain. Require less checking work and material throughput improvement.
8. **Allocation.** After study 7, compare fast/solver/check splits 2/16/12 and 2/12/16,
   cap eight, on matched solver-heavy, check-heavy and mixed streams. Use completed
   proposals per second with all resulting work drained. Record deferrals, queue age,
   service times, busy worker-seconds, CPU and memory headroom, solver timeouts,
   worker losses, handler errors and recoverable pending jobs by pool.
   Keep the original conditional simulation as historical evidence. Its short HIP
   streams yielded zero one-minute windows. Evaluate actual opt-in startup growth
   independently of whether either fixed split won.

   Start at 2/12/12 on the 32-thread workstation. Cap the total at 30 and each
   variable pool at 16. On smaller machines cap total processes at two fast workers
   plus the available whole CPU count, with a minimum usable split of 2/1/1.
   Take six sevenths of the combined solver and checker budget, round down
   once, and start at least two. Divide those evenly with any odd slot going
   to solvers. Four available CPUs therefore start at 2/2/1 with one slot free.
   Discard the first five seconds and one such window after each addition. Require
   two consecutive windows at least 75% busy with p95 pre-dispatch wait above
   both 1 ms and median service time. Also allow pools at least 80% assigned
   and 40% busy when that wait reaches 25 ms, to account for batched transport.
   Require one spare CPU and 1 GiB available.
   Freeze after three quiet windows, budget exhaustion or 90 seconds. Time ramp
   separately and keep cap eight. Restart calibration on a new invocation.

   Use alternating pairs with equivalent settled work and report individual trials.
   Require median paired ratios of at least 0.95 for both proposal and optimizer
   rates. Keep direct admission p95 and peak RSS within 5% of the fixed medians,
   respect the worker budget, and require zero new timeouts, losses or handler
   errors on the controlled stream. Require equivalent outcomes and complete drains.
   Report uncertainty and keep noisy results open. A pass establishes local
   comparability on that workload. HIP evidence is required before changing defaults.

   **Short workstation follow-up.** Measure the controller once during the
   private upgrade. After the verified restart use its frozen counts and the
   fixed reference in the order fixed/auto, auto/fixed, fixed/auto. Keep the
   learner resident. Drain restored jobs before the trials. Warm the first
   split and each changed split for two seconds, then drain. Count work released
   over 15 seconds and include its drain and device fence in the elapsed time.
   Retain baseline-subtracted failures and rates, queue samples, GPU readings
   when available and the individual ratios. Missing rates or resource samples
   leave the corresponding guard unverified. A smaller CPU allocation cannot
   establish parity with 2/16/12.

   Ordinary windows share a starting publication but continue learning.
   Test exact work separately on fresh copies of one small artificial checkpoint.
   Warm up with 192 proposals and run 480 per workload in waves of 96 with
   one optimizer step per wave. Synchronize at stream boundaries. This checks
   the chosen counts, ordering, outcomes and admission latency on a matched
   workload. It cannot measure variability between independent startup decisions
   or prove equivalent discovery rates.

## Studies 10 and 12 — Score and keyword coverage

For a matched audit, define the magnitude proxy **M** as the sum of
`log₂(abs(value) + 2)` over its published matches. Sum stably using integer inputs
without converting unbounded integers to floats first. Preserve unrounded values
for comparison. **B** is the number of bits under `oeis-writer-bits/v1`.

- Share the [37-token grammar](../../../crates/oeis-core/src/grammar.rs) at `20e60d20`,
  integer semantics and index schedule. Encode zero-based token IDs in six bits each
  from the first structure token through EOS. No padding or start marker. Local,
  control and slot references are part of the stream. Append in declaration order
  one sign bit (one for negative) and Elias gamma of `abs(x) + 1` for each new slot.
  Repeated uses pay only for the reference.
- Decode most significant bit first via `Prefix.consume` and `finish`. Read exactly
  the declared values and verify with `_native.validate_assignment`. Reject negative
  zero, invalid tokens, trailing bits and noncanonical reconstructions. Every scored
  structure and ordered assignment must round-trip. Publish B, M, M − B and M / B.
- On pinned data use the authenticated window. For extract-only analysis join
  `entry, matched_target, matched_index_hash` to `entry, matched, index_hash`.
  Label supplied magnitude summaries separately from recomputation. Count 140 aligned
  long IDs among 3,781, with 46 supplied long arrays. The known non-`easy` intersection
  is A184628 and A265081. Keep these denominators separate from broader catalog results.
  Compare exact IDs and supporting audit keys with an independent join of pinned
  keyword records, including absent and conflicting metadata and combined filters.
- Compare equal prefix lengths and stratify by growth and repetition. Price constant,
  affine and finite-difference predictors with model choice, order, coefficients or
  initial values and signed residuals included. Cover A083462, A275611, A004947–A004974
  and long examples. Record missing audits. The brief's 322n divergence at 161 for
  A004947 lies outside the 34 supplied terms.
- The retrospective export contributes zero predictive observations. Use independent
  families with no suffix exposure during training, selection, fitting or ranking,
  or commit forecasts before publication and evaluate only genuinely new terms.
  Perturb hidden terms to verify invariance. Retain failures and abstentions.
  Demand a paired advantage beyond uncertainty over the controls for a lift claim.

## Studies 9 and 11 — Adaptation and present reliance

Load verified CPU weights with [load_weights](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/assessment/collector.py).
Cross-check model publication and tensor digest. Freeze cases, family definitions,
draw budgets and shortened versus comparable unchanged cohorts before evaluation.
Match visible lengths, scale and baseline difficulty without consulting outcomes.
Use training membership through the later checkpoint including pre-conversion history.
Separate retention, acquisition, demonstrably unseen families and unknown exposure.
A missing earlier checkpoint leaves adaptation open.

Evaluate the intact writer and masks with fixed weights. Mask pooled exact chunks for
index, value and delta separately and jointly, signs and sizes, magnitude, numerical
differences, residue phases, valuation embeddings and position. Include combined
related masks. Zero the named representations before fusion, preserve padding and
clear cached features and encoder memories across prompt, model or mask changes.
Keep the fitter's visible values intact. Pair draws by case and draw number with
independent fixed seeds so token length cannot shift later trials. Count only
model-generated candidates that independently qualify. Report attempts, completions,
distinct solved IDs and programs, paired solution rates, prefix and teacher-forced
accuracy separately, cost and uncertainty by family and cohort.

Use paired family resampling for 95% intervals, with a second fixed seed panel for
confirmation. Report insufficient independent families explicitly. Require repeatable
effects beyond uncertainty. Masking supports claims about current reliance. A checkpoint
difference cannot establish causation. Any retraining decision remains separate.

## Loss of random variation

Apply [SC-017](../spec.md#measurable-outcomes) on CPU using fixed seeds,
visible prompts, budgets and representative parent strata. Report counts,
per-seed spread and uncertainty clustered by entry or parent. Keep G52 winners
separate from visible near misses. Never estimate the live mixture from winners alone.

- **Edits.** Partition attempts into invalid, already identical and changed.
  Normalize both parent and changed child using the same 27 rules. Report returns
  to the normalized parent per changed valid edit and per attempt. Verify slot
  mapping, bindings and fitting positions before calling a structural match an
  erased opportunity. Show refits, expression, stateful and transfer work separately.
  Count partially erased changes separately from complete reversions.
- **Draws.** Count pre-existing simple returns, declaration-only removals and
  newly trivial returns separately. Break down constants, index and parameter,
  and distinguish dropping dead statements from simplifying the return expression.
  For each comparable prompt, budget and fitting opportunity, report raw and
  normalized unique counts, top outputs and distinct raw contributors. Incremental
  repeats equal the drop in unique count divided by attempts in that group.
  Report global concentration separately. These measures overlap.
- **Usefulness.** For high concentration, compare the unchanged stream to a
  bounded offline redraw with the same independent opportunity and raw fallback.
  Include simplifier and replacement cost. Check valid fits, divergent bindings,
  failures, distinct verified programs and entries at matched fitting work and
  time. Keep useful trivial solutions visible. Show unknowns and empty denominators
  explicitly. Structural matches alone cannot authorize dropping a proposal.
