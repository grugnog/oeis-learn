# What the learner gained from Spec 002

**Keep the combined policy at its tested settings. Leave training stopped at G95.** In two successive seven-hour windows the baseline found **47** new full sequences and the trial found **689**. The trial found more on the sequence it was asked about and more by recognizing that a program worked for a different sequence. On a separate, fixed panel of 64 fresh sequences, neither endpoint model solved one in eight attempts per sequence. Improving that first attempt at the requested sequence is the next learning priority.

## The workstation decision

A full discovery is a previously unsolved OEIS ID whose frozen program passed all 20 visible and 80 independently checked reserved positions. Each ID counts once. Short discoveries have less evidence and are reported separately. The baseline ran from G81 to G88. The trial inherited G88's weights, archive and pending work and continued through G95. The live learner advanced through the catalog. Only the offline panel used the same sequences, draws and budgets for both models.

| Published measure | Baseline | Combined trial |
| --- | ---: | ---: |
| Active time, including recovery and final save | 7 h 1 m 8 s | 7 h 1 m 4 s |
| New full IDs | 47 | **689** |
| Full IDs per active hour | 6.70 | **98.18** |
| Full IDs per million submissions | 1.26 | **19.13** |
| Full IDs on the original sequence | 42 (5.98/hour) | **314 (44.74/hour)** |
| Full IDs found for a different sequence | 5 (0.71/hour) | **375 (53.44/hour)** |
| Completed checks on different sequences | 9,862,875 | 9,166,323 |
| New full IDs per 1,000 such checks | 0.000507 | **0.040911** |
| Total submissions | 37,449,021 | 36,009,908 |
| New short IDs | 12 | 154 |
| Mean prediction loss on 128 older programs, lower is better | 0.43745 | 0.46314 |

The decision rule required more than 2 additional full IDs/hour, at most 1 full ID/hour lost on the original route, and at most 0.10 added loss on older targets. The overall gain was **91.48/hour**, the original route **gained 38.76/hour**, and older-target loss rose **0.02569**. The external collector returned `keep` with both windows comparable, both guardrails complete and no unresolved arm issues. This settles the bundle decision without extra HIP time. G95 holds 2,862 full IDs, 847 short IDs and 2,958,327 verified structures.

![First full solves by publication and route. Baseline had 3–11 per publication. Trial rose from 23 to a peak of 162 and finished at 138.](workstation-yield.svg)

The first three trial publications already beat every baseline publication. The sharp rise in discoveries for different sequences came at G92. Most bars cover about 61 active minutes. The final bar of each arm covers about 55 minutes. The prior published intervals G44–G51, G51–G58 and G58–G80 gave 19.41, 10.39 and 6.85 full IDs/hour. The trial opened a productive set of problems. One run cannot establish how long that set will last, or assign each of the three changes a separate share of the gain.

## What to keep, adjust or remove

| Change | Evidence and action |
| --- | --- |
| Typed accumulator edits, one eighth of eligible local edits | **Keep.** This edit lets a program remember a value from one loop iteration to the next. It directly finished 91 full IDs in 866,597 submissions, about 105 per million. An update changed the returned answer in 89 of the 91. Another 42 first-full records had a typed edit in their parent history. The edit directly produced Fibonacci (A000045) and Pell (A000129) via different-sequence matches. Keep the ordinary expression edits beside it. Those finished 176 trial IDs. |
| Training on verified alternatives that use a loop, one quarter of draws within an eligible ID | **Keep the share. Improve how the writer adapts a program to its input.** The fixed trial model produced 241 proposals with a working loop out of 512, across 46 IDs. Baseline produced zero. The weights also learned the newly verified programs well. More loop examples alone would target a behavior the model already shows. Protect uniform sampling across solved IDs and monitor older-program loss before changing the mix. |
| Two of eight optional checks reserved for distinct unsolved recipients | **Keep two for now. Measure their individual return before expanding or removing them.** The other-sequence route delivered 375 new full IDs from 370 different producers and about 81 times the baseline yield per completed check. Every one of the 375 winning programs contained a loop. The archive records which sequence and program earned a discovery. It has no flag for the slot that admitted the check. Richer programs also changed what was available to check. |
| Whole-fit Z3 deadline, selected-case replay, visible-only fitting, independent WASM checks and compact weights | **Keep.** All 91 reported trial worker failures had a distinct receipt for a solver reaching the wall deadline. Training continued and published cleanly. The replays passed on all 100 saved positions for A004972 and all five for A003860. The compact weights supported the learning analysis below while the workstation stayed stopped. |

The bounded G81 capture saw 1,323 capacity-skip events covering 753 distinct IDs. Of these, 551 distinct, then-unarchived IDs matched all 20 visible terms. **None of those 551 became a first full or short discovery in either window.** Their original candidates' reserved outcomes are unknown. Counting capacity skips as missed discoveries would give the wrong answer. To price the two reserved slots, replay a fixed stream of the same candidates and recipients under six-general/two-reserved and eight-general allocation, with the same check budget. Record distinct new IDs that pass the independent check per lane and the general work displaced. A small lane tag or bounded counter at admission and completion is sufficient.

### Which routes actually produced programs

| Operation on the first verified program | Baseline original / different | Trial original / different |
| --- | ---: | ---: |
| Model proposal | 22 / 4 | 59 / 258 |
| Ordinary expression edit | 8 / 1 | 152 / 24 |
| Constant refit | 0 / 0 | 25 / 1 |
| Refit from another archived program | 11 / 0 | 8 / 6 |
| Edit from another archived program | 1 / 0 | 0 / 65 |
| Typed accumulator edit | 0 / 0 | 70 / 21 |
| Independent grammar draw | 0 / 0 | 0 / 0 |
| **All first full IDs** | **42 / 5** | **314 / 375** |

Neutralizing one loop update changed the answer for **602 of 689** trial winners, including 347 of 375 on different sequences. Baseline had zero loop-bearing first full programs. The trial's 689 IDs had 686 distinct visible prompts and 685 distinct program-and-literal combinations. A simple family check found **330** trial IDs following small integer recurrences across 100 positions (40 geometric, 147 other first-order, 143 second-order), 134 low-degree polynomials and 225 outside those tests. Baseline had one such recurrence, 36 polynomials and ten outside. Powers of two (A000079) came from a refit. Several operations contributed to the wider coverage.

Independent draws finished zero full IDs in 12.0 million trial submissions. Four winning records carried them in their parent history and 337 had an earlier partial-match milestone from them. These credits overlap other strategies and cannot establish necessity. Retain the exploration rate for now. A future reduction should earn its place on total verified IDs, including downstream edits, using the existing matched-pair design. [Independent-draw comparison design](../001-discover-oeis-programs/independent-draw-plan.md)

## What the weights learned

All three encoder/writer snapshots were in the export and matched their published hashes. On CPU we gave each model the visible terms and the preceding correct program tokens, then measured how often it predicted the next token. This isolates recognition of a verified program. Generating an entire program for a fresh sequence is a harder test.

| Target program cohort | Opening G81 | Baseline end G88 | Trial end G95 |
| --- | ---: | ---: | ---: |
| 128 previously archived programs, own sequence | 85.65% | 85.22% | 84.60% |
| 47 first full programs from baseline, own sequence | 58.75% | 97.00% | 96.25% |
| 689 first full programs from trial, own sequence | 34.77% | 35.53% | **95.32%** |
| Same 689 trial programs, another sequence's terms | 34.37% | 35.20% | **73.37%** |

At G95, substituting a different prompt from the same broad mathematical family gave 72.31% accuracy. The right input supplied information beyond recognizing a familiar program shape. The 689 targets were selected after their discovery and could be used in G95 training. Their high accuracy measures acquisition of discovered programs. The 128 older targets show a smaller cost. Loss increased for 79 IDs and improved for 49. The paired per-ID mean increase was 0.02569 nats/token (95% bootstrap interval 0.0119–0.0403). The older loss had also risen slightly during baseline, from 0.42963 at G81 to 0.43745 at G88.

On the fresh panel, each endpoint made 512 seeded draws. **Neither passed the independent check on any of the 64 IDs.** Both completed all draws and all 128 older-target scores. Of the 63 fresh IDs still unarchived at both endpoints, trial produced 233 working-loop draws out of 504. Of all 512, baseline returned 308 fitted programs and trial 348. Only eight per arm matched the entire visible prompt. All eight came from A112614, whose prompt had a single term, and all failed the reserved check. For the 51 fresh IDs with 20 visible terms, the median best of eight was **2/20 for both models**. The mean fell from 2.73 to 2.41. Five baseline IDs reached 10/20, versus one in trial.

**The immediate learning problem is selecting and adapting a program for the requested sequence.** All 59 direct model wins on the original trial sequence used a fitted parameter. Of the 258 direct model wins on another sequence, 257 had no fitted parameter. None of the 241 working-loop draws on the panel had a fitted parameter. The trial writer **did** propose 51 loops with parameters, across 22 fresh IDs. The visible-only fitter found 45 inconsistent, four unsupported and one resource-exhausted. The only fitted instance had a one-term prompt and its loop update had no observed effect. Simply asking the writer to insert more parameters misses the frequent failure to place them where they can fit the data.

In the archive, **167 of the 602** first full programs with a working loop had a fitted parameter. Given the correct program prefix for those 167, the G95 writer predicted the first parameter token correctly for **147**, up from **five** at G88. This gives us verified training examples for targeted edits and a way to check whether they help on fresh prompts. Across the live run, the fraction of completed model scores that matched all 20 terms on the original sequence held at 0.861% in both arms. For example, both frozen models reached only 2/20 on A255047. An ordinary expression edit solved it during live trial, with all 100 checked values equal to `max(1, 2**n - 1)`.

A small CPU experiment tested whether simply scaling and shifting a proposed output would fix this. On the 51 full-length prompts, fit an integer slope and offset on the first ten visible values of each runnable, parameter-free program. Choose among draws on those ten, then count exact matches on the other ten. Trial went from 22 to 37 matches out of 510 later positions, baseline from 33 to 29. **No candidate reached 20/20.** The writer originally saw the whole prompt, so this tests the adjustment only. An unconditional output multiplier or offset gets little return here.

A second visible-only check fitted simple first- or second-order integer recurrences on the first ten terms, allowing up to one initial exception. Of the 51 prompts, only two had even a perfect ten-term prefix fit. A036601 then matched two of the next ten, and A255047 matched all ten. The live search had already solved A255047. Adding a general shortcut for this recurrence family would bring little additional coverage on this panel.

The next candidate worth testing is a **bounded edit to a program's initial value or update** on an existing promising program, including updates that depend on the index or a condition. Reuse the typed editor and visible-only fitter with the current budget, preserve the independent check, and compare against ordinary expression edits on the same prompts and seeds. Count both partial visible progress and verified fresh IDs. Train only on alternatives that pass verification. Treat this panel as development data for that experiment and freeze unused IDs before making a claim about improved generalization.

The follow-up implementation tested this edit on the saved G95 model and a new confirmation panel. [Results and code changes](followup-review.md)

## Where workstation time went

| Observation | What to do about it |
| --- | --- |
| Fast work had a median depth of 95 and a 95th percentile of 109 in **both** arms. Proposal deferrals occupied 22.67% and 22.35% of active time, including result processing. The largest fully joined G81 queue wait was 184.49 ms. A single coordinator training update overlapped 160.71 ms of it. | **Benchmark refilling a newly freed worker before the next training update.** Today the coordinator dispatches, collects finished work, then trains before its next poll. Compare queue-ready delay, completions, total throughput and identical fit results on a fixed workload. Test two versus four fast workers if execution still limits throughput. Queue depth alone does not measure CPU saturation. |
| Decoding held at about 7,033 and 7,037 tokens/s. Optimizer steps fell from 17.83 to 16.78/s. Trial made 3.8% fewer submissions while finding 14.7 times as many full IDs/hour. It archived 264,275 new structures against baseline's 331,943. | Use verified new IDs/hour and IDs per million proposals to judge tuning. Preserve the measured configuration of 2 fast, 16 solver and 8 check workers with proposal/training batches of 64/32 until a fixed-workload benchmark earns a change. |
| Trial had 91 timed-out solver fits across 89 IDs. The receipt times sum to 45.85 worker-minutes spread across 16 solver workers. WASM fuel exhaustion separately rose from 316 to 31,997 execution results. | Keep the 30-second deadline through result extraction and the WASM fuel cap. Surface the cause alongside the generic worker-failure count. Sample and replay costly loop shapes before adding any early rejection or duplicate-work cache. A candidate filter must preserve previously accepted results. |
| Recovery to first progress took 20 m 37 s and 22 m 45 s. Six routine live publication gaps per arm accounted for about 5 m 56 s and 6 m 21 s beyond the normal reporting interval. The full trial-end database is 14.50 GB. | Time archive validation, loading verified examples and rebuilding indices separately on a stopped copy. Look for repeated scans or transient object construction while preserving the seals, exact memberships and fallback recovery. This is a larger known interruption than the isolated fan pause. |
| The reported G83 fan event coincided with a 50.65 s gap between reports within one generation. Training advanced and the operator observed no kernel message. Each arm had five non-publication gaps over 30 s, totaling about 3 m 44 s and 3 m 00 s beyond normal cadence, under 1% of active time. A *different* 44.40 s gap contained 44.06 s of coordinator result-processing CPU time. | The measurements do not identify a cause for the G83 gap. If it recurs, time coordinator stages and garbage collection during a bounded diagnostic run. The later resumed progress, regular saves and complete endpoints are consistent with a temporary pause. |

### Two changes made after the windows

**Share identical visible terms when loading verified alternatives.** A scan of all 2,958,327 G95 rows found one distinct visible prompt per ID, across 3,709 IDs. The busiest 100 accounted for 63.8% of the archive. Within-ID alternatives serve a purpose in training, yet keeping a separate Python copy of the same terms for each one wastes memory. The archive now reuses the first equal prompt in memory and retains a genuinely different prompt separately. Every evidence row still passes its original verification and keeps its own program, target and weight. This applies to both policies entirely in memory. [Archive implementation](../../src/oeis_learn/state.py)

The fixed CPU workload used the first 2,000 archived rows by row ID from each generation G82 through G95, 28,000 records across 2,295 sequences. Five fresh processes per version loaded those rows in publication order. Median example-loading time fell from **0.990 to 0.361 seconds** and median peak process memory from **116.2 to 38.2 MiB**. The two versions produced the same digest over every stored program, target, prompt, weight, loop-candidate order and 10,000 seeded training draws. This measures the example-loading step. End-to-end recovery also reads the checkpoint, validates the archive and restores the search, so its workstation saving remains unmeasured.

**Retain the exact visible score of each stopped probe.** The external collector now saves the number of exact visible matches, the visible total and whether a reserved check was attempted on each completed scored fit. These values were already computed. Future stopped reviews can locate where a proposal failed directly in its row. [Collector and probe contract](contracts/workstation.md)

## Evidence and reproduction

- The trainer was `434c18f353e4c10e3c29e391ef45ac40011e0a8f`, the handoff was `fe46756f7074a118a9a4d16505e7846c1b9b7bbd` and both arms used image `61093dd4e8940f4d8daff59906698509851878349050166f4ed7b1252d991cfc`. Run `675b6cdf05d24ece99805c8a45003da6` used catalog `57bbd254e161585873f56950ff19ba6dc4aeb66c`. Criteria and panel freeze preceded training. Each stopped at the first live report at or above 25,200 active seconds, with 120 seconds of tolerance. Triggers were 25,203.30 and 25,200.29 seconds. Wall times were 25,386 and 25,365 seconds. Both ran unprofiled, had zero interruptions, and exited cleanly. The baseline-end status and trial opening identify the same stopped G88 publication.
- All six manifest/payload checksums and the uncompressed database hash passed. All 95 generation summaries and 2,958,327 structure memberships reconciled. For all 902 new full and short IDs the review matched the first-solution tag, origin, executable evidence seal, stored literal bindings, target tokens and checked indices to SQLite. The raw WASM executable sections matched the reconstructed program in every case. The archive includes checked indices and the original visible values. Production performed the reserved-data verification against the catalog. The CPU review also independently executed four identified formulas at all 100 saved indices.
- The loop-effect check holds the original binding fixed, neutralizes a reaching update, and compares output on up to five visible indices. The same check reproduced all 1,024 returned panel observations. The family test used consecutive indices, finite differences through degree four, then first- or second-order affine integer recurrences with coefficients from −16 to 16. A family fitted on the 20 visible values had to describe the archived program at all 100 indices. These finite checks do not prove a sequence formula for arbitrary indices.
- Weight scoring used the saved float32 tensors and the repository encoder/writer. Every matched/shuffled older-target correct count at G88 and G95 reproduced on CPU, with maximum absolute per-row loss difference below 0.000004. Rates use distinct IDs and active time. Losses are means over IDs and accuracies are weighted by target-token count. The bootstrap resampled the 128 paired IDs 10,000 times. The trial-program shuffled control cycles through sorted IDs. The within-family control cycles through a fixed hash ordering within each family. The ten-term recurrence screen used the same coefficient range, with a free constant and the first one or two values as initial conditions. The output-adjustment probe allowed nonzero integer slopes from −16 to 16 and an integer offset. Ties favor the original, then the coefficients nearest to the original and the earliest draw. All of these diagnostics ran after the trial stopped.

In the [archived policy checkout](workstation-performance-review.md#archived-workstation-trials), with `CORE` pointing at the extracted core directory, the first three commands reproduce the published decision and rates. The last two rescore the 689 verified trial programs on the stopped models in the compatible CPU environment.

```bash
python -m assessment.collector --decide "$CORE" "$CORE/criteria.json" |
  jq '{decision,comparable,arm_issues,overall_gain_full_per_hour,original_route_loss_full_per_hour,old_target_loss}'
python -m assessment.collector --compare-status "$CORE/baseline-start.json" "$CORE/baseline-end.json"
python -m assessment.collector --compare-status "$CORE/anchor-status.json" "$CORE/trial-end.json"
jq -c 'select(.kind=="full" and .generation>88 and .generation<=95) |
  {entry,visible:.visible_pairs,tokens:.target_tokens}' "$CORE/evidence/first-solutions.jsonl" > trial-prompts.jsonl
for g in 00000081 00000088 00000095; do
  python -m assessment.collector --score-compact "$CORE/evidence/models/model-$g.pt" trial-prompts.jsonl > "scores-$g.jsonl"
done
```

T023 and T024 are complete. SC-005 selects the combined trial if training is resumed. T025 stays open because the operator requested a stopped run. The full pre-trial state and the latest complete main save stay on the workstation. No further upload or matched HIP window is needed for this decision.
