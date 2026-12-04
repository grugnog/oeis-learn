# Strategic assessment of OEIS discovery

December 3, 2026 · Published generation 58 · AMD Ryzen AI MAX+ 395 with Radeon 8060S

The [T038 workstation evidence](tasks.md#t038-workstation-evidence) records the production run, saved counts and CPU replay. This assessment preserves the findings and recommendations made at G58. The subsequent [improvement plan](improvement-plan.md) groups maintenance work into one release and tests the search-policy changes together. It keeps the existing presolver and Z3, adds a supervisor-enforced deadline and external Z3 replay, and uses the modulo-4 proof below as a regression case.

## The search is learning, but discovery is slowing

The writer uses the sequence prompt and recovers verified programs. The most recent decline is in the chance that a proposal reaches a new full solution.

| Verified full IDs | Verified short IDs | Verified structures |
| ---: | ---: | ---: |
| 1,978 | 625 | 1,250,993 |

### New full IDs per active training hour

| Interval ending | New full IDs | Full IDs/h | Interval ending | New full IDs | Full IDs/h |
| --- | ---: | ---: | --- | ---: | ---: |
| G45 | 19 | 18.76 | G52 | 10 | 9.84 |
| G46 | 28 | 27.46 | G53 | 6 | 5.90 |
| G47 | 33 | 32.54 | G54 | 18 | 17.71 |
| G48 | 15 | 14.78 | G55 | 16 | 15.73 |
| G49 | 14 | 13.79 | G56 | 10 | 9.83 |
| G50 | 14 | 13.79 | G57 | 5 | 4.91 |
| G51 | 15 | 14.77 | G58 | 9 | 8.84 |

Each interval ends at the generation shown. The two column groups cover G44 to G51 and G51 to G58. Source settings were constant across the 14 intervals.

| Production measure | G44 → G51 | G51 → G58 | Change |
| --- | ---: | ---: | ---: |
| New full IDs | 138 | 74 | −46.4% |
| New full IDs / hour | 19.41 | 10.39 | −46.5% |
| New full IDs / million submissions | 3.27 | 1.81 | −44.5% |
| Model proposals / second | 550.3 | 530.6 | −3.6% |
| Training examples / second | 643.6 | 617.6 | −4.0% |

A full solution passes 20 visible and 80 reserved indexed terms. Short solutions use fewer terms. The two windows span 7.11 and 7.12 active hours. Over both, 212 new full IDs and 79 new short IDs accounted for 291 of 791,123 new structures. The other 790,832 were additional solutions for already-solved IDs.

At publication the run had used 51.58 active hours. The retained 12-hour log also shows the slowdown, with 135 new full IDs, or 11.25/hour. Search order and the remaining catalog change over time, so a causal comparison requires matched restarts.

**Sources.** Published generations, settings history, archive counts and retained live reports.

## The prompt changes what the writer produces

Three frozen checkpoints and a seeded fresh control were compared on the same targets. The test separates next-token prediction from generating a complete program.

### Archived targets with age and full/short cohorts balanced

| Weights | Loss, correct prompt | Loss, shuffled prompt | Verified draws correct / shuffled | IDs reached correct / shuffled |
| --- | ---: | ---: | ---: | ---: |
| Fresh | 3.732 | 3.733 | 3 / 4 | 3 / 3 |
| G19 | 2.777 | 3.465 | 290 / 103 | 65 / 28 |
| G57 | 0.593 | 1.552 | 149 / 41 | 71 / 22 |
| G58 | 0.430 | 1.542 | 159 / 35 | 73 / 20 |

Loss is mean per-ID negative log likelihood in nats/token. Lower is better. Each generation test used 143 IDs × eight draws per pairing. A verified draw reproduces a canonical structure independently archived for that same ID by G58. Previously unseen valid draws can be missed.

At G58, the correct prompt raises token accuracy from 55.5% to 85.0% on the balanced sample. G19 repeatedly retrieves programs for older IDs. The later models reach a wider set of IDs, even though G19 produces the most verified draws in this sample.

### Before and after the first verified program enters the archive

| Full-ID cohort | IDs | G19 loss | G57 loss | G58 loss |
| --- | ---: | ---: | ---: | ---: |
| First verified by G19 | 1,424 | 0.078 | 0.320 | 0.319 |
| First verified in G20–G57 | 545 | 4.994 | 0.460 | 0.469 |
| First verified in G58 | 9 | 6.715 | 1.968 | 0.131 |

For the nine newest full IDs, G57 loss was 1.968 with correct prompts and 2.066 after shuffling. G57 reproduced 0 of 72 archived structures for these targets. After publication, G58 reproduced 2 of 72 and predicted the target tokens much better. The nine IDs were selected by later success and may have been searched earlier.

Across all 2,603 archived IDs, G58 loss was 0.388 with matched prompts and 1.297 with shuffled prompts. The G19-known full cohort lost accuracy on these particular targets over time. Each ID may have many other valid solutions, so this indicates a retention tradeoff on the measured target.

The balanced sample caps each age-by-length cohort at 32 IDs. The population comparison includes all archived IDs, with one target per ID.

**Sources.** Checkpoints G19, G57 and G58, host fresh-control output, verified archive and CPU reconstruction.

## Stateful programs are missing from recent discoveries

The grammar can express locals, assignments, branches and loops. The training distribution, the frozen model and the production first solutions all point to the same gap.

| Eight draws on each of 255 unarchived full IDs | Fresh | G58 |
| --- | ---: | ---: |
| Programs sampled | 2,040 | 2,040 |
| At least one set, if statement or loop | 761 (37.3%) | 0 |
| Contained a loop | 87 (4.3%) | 0 |
| Distinct canonical structures | 1,220 | 1,273 |

The two models received identical per-entry token budgets and random uniforms. G58 still produced 1,273 distinct structures. Its diversity is concentrated in return expressions. In production, none of the 212 new first full programs in G45–G58 had an executable statement. Four declared unused locals. Only one of 1,978 historical first full programs contains a loop.

The archive contains 56,325 structures with loops. The training sampler first chooses an ID uniformly, then one of its structures uniformly. Under that sampler, only 0.365% of G58 examples would contain a loop. Expression mutation can replace an expression in an existing statement or loop, but it cannot introduce a declaration or statement into a return-only parent.

### A visible-only reference found reachable targets

In the hash-selected catalog panel, 259 IDs had 20 visible and 80 reserved terms. A small exact reference froze one candidate per fitting ID using only the 20 visible values. Four polynomial fits were already archived. Twelve unarchived IDs fit a small integer recurrence, and 11 predicted all 80 reserved terms. A019482 failed on reserved data.

| Entry | Visible-only recurrence | Run best / 20 | Reserved |
| --- | --- | ---: | ---: |
| A003462 | `a[n] = 3a[n−1] + 1` | 3 | 80 / 80 |
| A036999 | `a[n] = a[n−1] + a[n−2] − 3` | 3 | 80 / 80 |
| A072265 | `a[n] = a[n−1] + 4a[n−2]` | 2 | 80 / 80 |

The production best was 2 or 3 visible positions for each of these 11 IDs. The mathematical recurrences are diagnostic witnesses. Production admission still requires a frozen WASM executable, valid execution under its resource limits and the normal independent audit. Use a new blind panel to measure an intervention.

**Sources.** Frozen grammar draws, database first-solution tags, verified alternatives and fixed catalog panel.

## Expression edits finished 102 of 212 new full IDs

First-finisher attribution identifies which route completed a discovery. An earlier partial match, a parent and a finisher may come from different sources.

| Proposal source | Submitted millions | Original first full | Cross-ID first full | All first full | First / M submitted |
| --- | ---: | ---: | ---: | ---: | ---: |
| Learned model | 27.68 | 25 | 55 | 80 | 2.89 |
| Independent grammar | 27.68 | 0 | 0 | 0 | 0.00 |
| Expression mutation | 15.80 | 84 | 18 | 102 | 6.45 |
| Constant refit | 8.42 | 1 | 0 | 1 | 0.12 |
| Transfer refit | 1.74 | 10 | 3 | 13 | 7.47 |
| Transfer mutation | 1.72 | 0 | 16 | 16 | 9.31 |

G44 publication to G58 publication, 14.23 active hours. Transfer proposals have selected donors and different admission opportunities. These are observed yields. Per-source CPU cost and marginal benefit were unmeasured.

The model reached 20 visible matches on 102,504 of 20.21 million original 20-term submissions (0.507%). The independent grammar did so on 15,769 of the same denominator (0.078%). That is a 6.5× advantage. Independent proposals still held earlier partial credit on 32 new full IDs. The model was the finisher on 80 and had parent credit on 119. Credits can overlap.

### Recipient audit capacity is a discovery decision

Cross-target matching finished 92 of 212 new full IDs. Its first solves fell from 66 in the first half to 26 in the second. The machine saw 6,807 exact visible recipient hits/s, recorded 5,716 capacity skips/s, and completed 416 recipient audits/s. The code allows eight outstanding optional audits and at most four new recipients per source.

One recipient may recur across many hit events. The current archive check excludes a known structure for the same ID, so an already-solved ID can still consume an audit slot for a different structure. Record distinct skipped IDs and their eligibility. Test whether reserving slots for unsolved full IDs raises new discoveries per audit while preserving access for alternatives.

### Archive growth and catalog coverage

The top 100 IDs own 67.9% of verified structures. A007395 has 51,280 and the median solved ID has 38. Only 2,603 of 399,183 indexed IDs have an archived program (0.652%, full and short combined). The full panel’s median best visible score improved from 2/20 at G19 to 3/20 at G58. Four of 259 full panel IDs and zero of 251 short IDs were archived. Eighteen short IDs had a perfect visible best.

**Sources.** Strategy deltas, database tags, matching counters, sampler and coordinator admission logic.

## The workstation has headroom between pipeline stages

The unprofiled 300-second baseline and a separate 30-second coordinator stack sample locate the first measurements to make before adding workers or changing batch sizes.

| Workstation measure | Observed during ordinary training |
| --- | --- |
| CPU and GPU | 32 logical CPUs, 81.5% host idle. Radeon 8060S averaged 33.1% GPU busy, range 30–35%. |
| Memory and storage | 96.7 GiB memory available on average, coordinator RSS 21.2 GiB. NVMe averaged 0.115 MiB/s writes, 0.34% busy. |
| Worker CPU | Two fast fitters used 0.034 core each. Eight checkers used 3.22 cores total. One solver used 0.997 core, the other 15 used 0.42 combined. |
| Coordinator CPU | 1.08 cores across threads. The main thread ran 72.5% of wall time and spent 0.51% waiting runnable. |

### Coordinator main thread · 1,499 wall-clock stack samples

| Main-thread activity | Stack samples | Share |
| --- | ---: | ---: |
| Decoding | 599 | 40.0% |
| Training | 404 | 27.0% |
| Polling / results | 379 | 25.3% |
| Proposal edits | 59 | 3.9% |
| Other | 58 | 3.9% |

Both fast workers were marked assigned in 96.7% of the five-minute reports and 88.9% over the prior 12 hours. Their measured CPU use is far below two busy cores. During proposal deferrals the average fast queue plus assignments was 95.3, versus 13.1 visible and 0.15 ordinary admission. Deferral intervals accounted for 23.8% of the stable period and include result processing.

Trace enqueue, worker receipt, fit start/end, coordinator receipt and the next dispatch for the same cursor. A queue can be deep while an assigned task is in transit or waiting for collection. The current measurements cannot apportion that time among IPC, polling, batched coordinator work or another wait.

The writer builds an active-row grammar mask, samples on the GPU and copies selected tokens back to Python at each step. Native grammar updates and the next device step depend on that result. Kernel and transfer timing would quantify this path. The 40.0% decode share includes these activities. Compare packed masks and batched grammar updates at fixed program budgets, then verify the sampling distribution and decoded tokens/s.

**Sources.** 300 host samples, 60 live reports, process start/tick counters, py-spy stacks and writer source.

## One solver is wedged and checkpoints carry growing search state

These are two independently actionable engineering issues. The five-minute storage readings cover ordinary training, while publication and offline loading have different costs.

### A254294 occupies one solver for at least 11 hours 30 minutes

Cursor 195440939 appeared in 8,011 consecutive retained reports through the end of the capture. Its solver used 99.66% of one logical core during the baseline. Other work continued, and the previous 12 hours averaged only 3.53 assigned solver jobs out of 16. Worker failure counters did not advance.

For the handoff expression, at index x the output reduces to `(a·x + b)·((1 − a)·x − c − 2)·x² + d`. Testing the observations (−9, 4), (−8, 5), (−7, 0) leaves two parameter tuples modulo 2. None of their 32 lifts modulo 4 satisfy all three. That proves integer infeasibility for this input. The captured stacks cover the coordinator, so the specific native call holding the worker is unresolved.

**Original presolver proposal (superseded).** The assessment proposed a bounded parity-to-modulo-4 filter that would return “unknown” and fall back on budget exhaustion. Changing the middle value from 5 to −22 gives a satisfiable control with (a, b, c, d) = (1, 12, 0, 490). The proposed rollout preserved the weights and archive at a saved generation and measured warm-training changes separately.

The [agreed Z3 operational limits and external replay](improvement-plan.md#z3-operational-limits-and-external-replay) use the same infeasible and satisfiable inputs to check the operational fix.

### Separate model evaluation from full recovery state

The uncompressed generation bundles grew from 0.983 GB at G19 to 2.321 GB at G57 and 2.344 GB at G58. At G58, 2.340 GB is the checkpoint’s serialized metadata and object graph. The actual encoder and writer arrays occupy 1,130,900 bytes. The capture routine embeds pending jobs and per-ID parent pools alongside the model, optimizer, RNG and scores.

The original CPU probe completed the fresh control before exit 137 under a 6 GB container cap. The exit code alone does not establish who sent the kill. An offline model-only export, keyed to the run, generation, model version and checkpoint digest, would let future comparisons run without deserializing the search state. Keep the full atomic checkpoint for resumption.

The 5.88 GB SQLite snapshot reconciles with the published counts. Twelve publication-crossing report gaps were 54.8–67.5 seconds versus a normal 5.0 seconds, roughly 11.4 excess minutes in 12 hours. This brackets end-to-end publication overhead. Optimize save internals after phase timing. The gap accounts for much less than the fall in discovery yield.

**Sources.** Active worker cursors, checkpoint layout, capture code, report cadence and archive snapshot.

## What to change first

Use independent branches from one saved generation, fixed prompts and paired seeds. Keep generation 58 as the reference for both learning quality and system throughput.

### 1. Make stateful programs reachable

Add typed edits that insert declarations, initialize accumulators, introduce bounded loops and connect updates to the return value. Keep new programs subject to the existing visible fit and WASM reserved-term audit. Test within-ID sampling of verified alternatives with meaningful dataflow.

**Decision measure.** New full IDs per million proposals and per active hour on an untouched panel. Also count draws with a live state update. The 11 recurrence witnesses can serve as regression cases.

### 2. Spend more recipient audits on distinct unsolved IDs

Track unique full-eligible recipients, duplicate hit events and verified yield by admission reason. Try a reserved fraction of optional audit slots for distinct unsolved IDs and keep some slots available for alternative programs.

**Decision measure.** New full recipient IDs per thousand audits and per hour. Compare with identical hit streams where possible and count displaced first solves on original targets.

### 3. Measure assignment latency, then batch the expensive handoff

Add monotonic stage timestamps for a sampled set of cursors. If receipt or refill dominates, try batched completions or eager refill. Measure mask construction, GPU sampling and token readback separately before changing the writer.

**Decision measure.** Per-stage median and p95 latency, queue depth, decoded tokens/s and full IDs/hour. Check resume, failure handling and result completeness under each scheduler change.

### 4. Fix the known stall and make evaluation inexpensive

The assessment originally proposed shipping a bounded presolver change. The [agreed plan](improvement-plan.md#z3-operational-limits-and-external-replay) uses a solver-worker deadline and external replay for this stall. Add a compact model-only export and repeat the paired frozen tests on each published model. A warm-training-only branch can measure incremental benefit if it is still of interest.

**Decision measure.** Time spent on the known infeasible cursor, satisfiable-control outcomes, restored model scores and future-cohort solve yield.

### Evidence and limits

All eight compressed parts passed SHA-256 checks. The archive and three reconstructed checkpoint digests matched the manifest. All 10,483 saved A000012 structures passed production replay on 100 distinct indices. The CPU reconstruction matched correct-token counts on all 286 host fresh-control rows, with maximum absolute total-loss difference below 0.000022 nats/program. No native trained-model reference rows survived the probe.

The panel uses the lowest hash ranks among 401,255 inventory IDs. Two of 512 had source errors. The reference tried finite differences of degree 0–3, then unique exact integer recurrences of orders 1–3 with |coefficient| ≤ 16 and |intercept| ≤ 1,024. It froze candidates before reading reserved terms. Eight draws per ID constrain rare-event inference. The companion evidence archive contains run and source identifiers, method code and row-level results.

**Reproduction.** See `README.md`, `tables/` and `reproduce/` in the separately supplied `oeis-assessment-evidence.zip`. Its SHA-256 is `9642b82553f0d6766a3f3c827b8b18af2b4f75b323a237810b53b24f0a442081`.
