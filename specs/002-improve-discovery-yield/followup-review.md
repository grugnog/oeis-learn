# Stopped G95 follow-up

Keep the combined Spec 002 policy. Within its existing one-in-eight typed-edit allocation, change how the learner edits a partially matching loop. Keep training on independently verified stateful alternatives and keep two of eight recipient checks reserved. Keep refilling fast workers before the coordinator trains. The workstation remains stopped at G95. [Original window decision](workstation-review.md) · [Machine-readable CPU results](followup-results.json)

## Adapting a loop to its own sequence

A program that already gets some terms right is a better starting point than a blank program. The new edit can adjust an existing accumulator's starting value, its per-iteration change, a change proportional to the loop counter, or a change on the first iteration. It edits an assignment that can affect the returned integer. Each change introduces one fitted integer. The fitter checks that this value cannot determine a branch or loop bound. The editor retains the 128-token ceiling and the original insertion for other parents.

The fitter tries all visible terms first. When that fails on an eligible partial parent, it retries once at a visible position the parent missed. It evaluates the resulting program on **every** visible term. Only a subsequent independent WASM check on the catalog's original indices can admit it to training. A regression fits a recurrence on visible terms, verifies it on all 100 indices, and rejects a second sequence that differs only at index 99.

We scored the G95 compact model on the reviewed 64 sequences, a separate 64-ID development panel and a final 64-ID confirmation panel frozen after choosing the retry rule. All 192 IDs had catalog inputs at the pinned revision. Each ID had eight model draws. Across the panels, 118 IDs supplied a loop whose update changed its output and which matched some but not all visible terms. The strongest such parent was selected by visible exact count, then exact error. Each arm got the same parent, eight seeds and one allowed retry per failed full fit. All results are candidate counts unless the table specifies IDs. [Fixed panels](followup-panel.json) · [Stopped edit replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_edits.py)

| Panel | Eligible IDs | Edits per method | Improved by original typed insertion and uniform retry | Improved by refined loop and missed-term retry | Improved by ordinary edit and missed-term retry |
| --- | ---: | ---: | ---: | ---: | ---: |
| Previously reviewed | 39 | 312 | 0 | 41 | 36 |
| Additional development panel | 45 | 360 | 1 | 36 | 38 |
| Confirmation panel | 34 | 272 | 2 | 29 | 34 |
| Total | 118 | 944 | 3 | **106** | 108 |

On the confirmation panel alone, giving both typed methods the missed-term retry produced 10 improving insertions and 29 improving refinements. Giving the refinement the old uniform retry produced three improvements. Both the edit location and the fitting example mattered. Across all panels, refined edits improved at least one candidate for 52 IDs. Ordinary edits with the same retry improved 58. **None of the edited candidates matched the entire visible prompt**, so no real panel candidate reached reserved verification. This supports replacing the old typed edit on partial loops while preserving ordinary edits, the training share and the independent admission rule. A gain in new verified IDs/hour from this refinement remains unmeasured.

The original measured trial produced 689 new full IDs in its window. None of those live successes is attributed to this later refinement. The held-back recurrence control tests the verification path independently of the panel outcome.

## Four fast workers and refilling

The fixed worker test uses real native fast fits and real worker IPC. One workload uses 1,024 frozen endpoint draws. The other uses 1,024 verified structures spread over the returned archive. Only visible pairs enter either workload. Of the 1,024 endpoint jobs, 643 fitted in the fast stage, 255 requested the solver and 126 were inconsistent. The archive sample had 705 fast fits and 319 solver requests. After collecting finished work the coordinator can refill idle fast slots before an optimizer update. The benchmark substitutes G81's recorded training durations and estimates one update per 97 fast completions from the one-in-32 trace sample. It measures collection-to-redispatch delay while queued work is available. Each pool warms up before timing and the starting configuration rotates each round. [Worker replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_fast.py)

### Development host

| Workers and scheduling | Endpoint fits/s | Endpoint 99th-percentile refill | Archive fits/s | Archive 99th-percentile refill |
| --- | ---: | ---: | ---: | ---: |
| Two, original | 4,595 | 11.53 ms | 4,728 | 11.59 ms |
| Two, refill before training | 4,672 | **0.21 ms** | 4,735 | **0.14 ms** |
| Four, original | 4,456 | 11.63 ms | 5,010 | 12.54 ms |
| Four, refill before training | 4,601 | **0.29 ms** | 5,041 | **0.24 ms** |

These are medians across eight rotated rounds of 4,096 fits per arm on a nine-logical-CPU host. Every cursor returned the same full fit result within each workload. Comparing four workers with two within each round, with refill enabled in both, gave a median change of +2.45% on endpoint draws and +5.04% on archived structures. The rates varied across rounds. Workstation discovery yield and GPU training throughput require a running learner.

We repeated all four arms at **16,384 fits per arm**, rotating the order over four rounds. With refilling enabled, two and four workers delivered 4,418 and 4,487 endpoint fits/s, respectively. On archived programs they delivered 4,359 and 4,339 fits/s. Comparing like rounds, four workers gained **1.47%** on endpoint draws and lost **0.18%** on archive programs. At two workers, refilling reduced the 99th-percentile wait from 11.65 to 0.24 ms on endpoint draws and from 11.53 to 0.22 ms on archive programs. Its paired throughput changes in this longer test were −1.23% and −5.24%, respectively. The shorter test gave mixed throughput results as well.

### Stopped workstation result

**Keep two fast workers and refill them before training.** The workstation ran the same four configurations on revision `4dd281586cfb1e3455ad18ad34a5df042a1d3e01`. Every configuration finished four rounds of 16,384 jobs on each workload. All 32 runs reproduced the development host's full ordered fit results for their workload, across 524,288 fit attempts. [Per-round rates and result digests](followup-results.json)

| Workstation workload | Two-worker wait for the next batch, original → early refill (p99) | Fits/s from early refill, two workers | Fits/s from four vs two workers, both with early refill | Rounds faster with four |
| --- | ---: | ---: | ---: | ---: |
| Programs drawn from the endpoint models | 12.03 → 0.17 ms | +0.05% | +0.62% | 3 of 4 |
| Previously verified programs | 12.28 → 0.18 ms | +0.31% | +0.38% | 4 of 4 |

The percentages are medians of comparisons made within each round. The wait is the median of the four round-level 99th percentiles, measured from collection of a completed batch until the coordinator sends that worker another queued batch. Four workers ranged from −2.70% to +1.80% on endpoint draws and +0.31% to +3.56% on verified programs.

Early refill removed most of the long waits. Doubling the workers added little throughput at the recorded update cadence. Each configuration replayed 168 training pauses per round. Their recorded durations accounted for 74–81% of elapsed time with two workers and early refill, which helps explain why the queue can look busy even when spare CPU is available. The test measured fast-stage fits with training stopped. The live HIP windows used the earlier scheduler, so the effect on new verified IDs/hour remains unmeasured. [Workstation replay commands](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#repeat-the-stopped-worker-comparison-on-the-workstation)

## What the two reserved checks bought

We froze 184 ordered probes from 23 source programs derived from real archived structures that passed an independent full check. The workload deliberately includes crowded groups with identical visible terms. The recipient population combines the eight largest repeatedly solved visible-prefix groups with the 64 most frequently capacity-skipped unarchived 20-term recipients from G81. The local generator rotates through each prefix group in catalog order, examining up to 16 members per probe. Its output matched the native indexed replay byte for byte. The replay carried the exact structure, binding, source and ordered recipients into both arms, validated their visible matches, and used the production admission code and independent WASM checker. Four probes arrived per wave with the same eight-check cap. Both arms drained each wave before the next. The stream recorded 216 unexamined group members across its probes. [Local stream generation and replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_recipients.py)

| Opening archive | Eight general checks | Six general and two reserved | Distinct first full IDs |
| --- | ---: | ---: | --- |
| Actual G81 membership for these candidates | 114 completed | 112 completed, including 38 reserved | 0 in either arm |
| Empty archive control | 252 completed | 253 completed, including 64 reserved | The same 77 in both arms |

At G81, reservation displaced five specific baseline checks and added three different checks. In the empty control it displaced 24 and added 25. The reserved lane found 39 full IDs and the general lane found 38, but the eight-general arm eventually found all 77 itself. This sample supplies no evidence for expanding the reservation. It also supplies no full-ID loss that would justify removing the existing allocation. Future publications now save submissions, completions and first full IDs by lane. The status comparer calculates new full IDs per 1,000 completed audits with generation-aware coverage. The old G81 hit log recorded dispositions without frozen bindings, so its 551 skipped recipients cannot be assigned retrospective outcomes.

## Recovery and expensive work

Recovery now reads each archive row together with its seal and solution tag. This lets the archive and its origin lookup share the same program string in memory. The checks for missing or changed seals, incorrect first-solution tags, exact generation membership, and legacy recovery still run. On the same first 16,384 G95 rows, retained lookup-key allocations fell from 9,217,014 to 5,933,566 bytes, a **35.6% reduction**. Both scans produced identical ordered seal and tag digests. Eight warm timing rounds gave median read times of 0.223 seconds for separate scans and 0.230 seconds for the joined scan. The measured benefit here is memory. Future status reports time checkpoint selection, restoring pending work, rebuilding examples, the visible index, the donor index and worker startup separately. Full workstation recovery time for this build remains unmeasured. [Recovery replay](https://github.com/grugnog/oeis-learn/blob/87e6535874ca441386f29ddbca145ab60d3c6f38/assessment/replay_recovery.py)

New statuses separate a solver wall deadline, a statefulness-check deadline, a lost worker and a handler error. Native WASM fuel and fit work limits remain separate. A bounded diagnostic capture can now save up to four distinct costly programs, with at most two per cause, using only visible inputs. We replayed the returned G95 candidate for **A263871**. The solver reached its integer-size limit during problem construction before submitting a Z3 query. Tests separately reproduced ordinary WASM fuel exhaustion and replayed an archived statefulness check with its frozen literals. The original whole-fit deadline continues through extraction of the result.

During a bounded capture the coordinator distinguishes polling from processing returned results and records up to eight garbage collections of at least one millisecond. This makes a future fan pause easier to investigate. The returned G83 evidence still does not identify the cause of that earlier pause. [Stopped workstation commands](https://github.com/grugnog/oeis-learn/blob/222d4c5c79d6fa17ba6a6715aded278abc1dda3d/specs/002-improve-discovery-yield/quickstart.md#repeat-the-stopped-worker-comparison-on-the-workstation)


## Validation

The integrated wheel passed all 276 CPU pytest cases, all 29 Cargo tests and its isolated installed-wheel check. The status comparer reproduced the supplied historical rate reports exactly at 19.4144 and 10.3947 new full IDs/hour. Reapplying SC-005 to the saved windows still selects the combined trial. The full G95 learner and the pre-trial state remain on the workstation. [Task receipts](tasks.md#g95-follow-up-implementation) · [CPU CI for the learner build](https://github.com/grugnog/oeis-learn/actions/runs/47542026113) · [Workstation image CI for the learner build](https://github.com/grugnog/oeis-learn/actions/runs/47542026058)
