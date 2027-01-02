# Evaluation study

This is an investigation on the merged storage implementation. The decision to test is which changes get more sequences to their **first independently qualified program per active hour** while keeping later feedback useful. Also track discoveries of previously unseen IDs separately from first qualifications under the current policy. A faster queue alone cannot answer either question.

## What the live log establishes

The supplied training log spans 1,683 reports on `effbf8da`, catalog commit `57bbd254`, snapshot `ee983060`. Differences below start at the first report. The elapsed clock advanced 8,877 seconds, including 411 seconds of save stalls. The active clock differs slightly during startup.

| Period | Seconds | Submissions | Steps | Checks returned | Additional current IDs |
|---|---:|---:|---:|---:|---:|
| To first observed intake drain | 6,513 | 15,509 | 716 | 2,438,944 | 6 |
| From that report to the end | 2,364 | 187 | 47 | 320,536 | 1 |
| Last ten minutes, included above | 603 | 17 | 9 | 74,295 | 0 |

The monitor went from 7,027 to 7,034 solved IDs and gained 2,084 verified structures. Only one ID was a first historical solve. Maintenance was off. The last ten minutes had no save stall and check slots spent 96% of capacity in service. Two solver wall timeouts and two insufficient-term catalog errors occurred. There were no additional worker losses.

* The first drain coincided with 4,097 runnable items. The admission guard reserves space for successors at 4,096 items or 75% of the 256 MiB active byte budget. The maximum active charge was only 48.3 MiB. The run recorded 256,869 pressure events, with 256,821 after that report. They count attempts, potentially many for the same fit. The observer measures how much time repeated preparation and the exact ready count consume.
* There were 2,837 audit deferrals and 712 audit completions. At the end there were 2,125 pending audits, 4,104 runnable items, 1,259 parked items and 1,515,180 pending recipient checks. The units overlap. Execution storage grew to 9.20 GiB against a 128 MiB retention target with zero idle owners at the last report. This is a separate store from the active queue. There was no execution-full signal.
* Differential execution consumed 139.72 million of 163.35 million guest calls (85.5%) and 41.9% of metered fuel. Fuel, calls and occupied seconds measure different things. Avoid projecting an application speedup from these shares.
* Out of 2,759,480 returned checks, 2,754,218 ended in mismatch. The counters include 1,256,395 reuses. Of 2,151 new eligible events, 2,144 were alternatives. Some alternatives can teach a simpler structure or provide a new parent. The log cannot assign the duration of an individual check or tell us which alternative improved a later proposal.
* Training recorded 215,733 completed windows and 7,808 visible events. There were zero numeric disagreements, zero integer/invalid transitions and no reported proof withdrawal. Fuel effects include 6,668,212 recovered positions, 10,080 newly exhausted positions across 11 windows and one exhaustion-to-invalid observation. The comparisons covered 131,957,456 published positions. A total of 192,355 windows were inconclusive. This includes sources with no verified end, even when every available position agrees. In 711 windows both sides exhausted fuel.
* A separate, slightly later export included 15 affected windows across seven program pairs. Rebuilding from source reproduced the first witness in each case at 16M fuel. At 64M, 14 pairs returned equal integers. Both programs hit an invalid operation for A077896 at index 65,069. The local guest digest differed from the workstation's. The profile repeats this diagnostic only for matching guest bytes on the workstation. These are first witnesses, not a proof for every position.

## Earlier and new probe evidence

[The earlier test](../specs/008-expand-program-discovery/results.md) compared ordered, bounded lookahead and geometric verification on a costly panel. Each used 9,993 calls. Pair comparisons were 13,070, 13,124 and 13,100. This covers later verification. Changing slice size changes how often the worker yields. Changing probe order changes what it asks for. These are independent.

The [visible search](../crates/oeis-core/src/matching/ranges.rs) groups identical index layouts, chooses shared endpoints, sorts rows by the resulting probes and narrows ranges. [Origin scoring](../crates/oeis-core/src/matching/evaluation.rs) requests its full visible prompt before catalog search. Many requests for a position can already use one execution.

I used the earlier 400,794-row visible export from catalog commit `57bbd254`. It has 633 layouts and 1,339 distinct signed indices. For a uniformly drawn target in a layout, expected survivors after one probe are the sum of squared value frequencies divided by the row count. For the 175,037 entries indexed 1 through 20, probing 1, 2 (current) or 20 left 31,264, 11,506 or 1,039 rows on average. Large improvements in that statistic alone do not imply fewer executions.

A second offline test sampled 128 of 9,609 uniform exploration records from the earlier archived successes (reservoir sampling with seed 51). It evaluated their recorded bindings locally under the ordinary base limit, shared answers by actual signed index within a program, included all origin positions, treated invalid operations as exclusions and left resource failures unknown. It checked the same surviving rows by layout for every order. The experiment counts demands with no cross-program cache. It omits wall time, repeated slice visits, larger fuel tiers and catalog I/O.

| Probe order | Layout probes | Distinct program/index requests | Change in requests |
|---|---:|---:|---:|
| Current shared order | 120,675 | 36,404 | — |
| Increasing index | 122,794 | 51,262 | +40.8% |
| Last, then recursive midpoints | 113,171 | 52,663 | +44.7% |
| Smallest collision probability first | 115,158 | 49,132 | +35.0% |
| Shared endpoints first, then collision probability within each tier | 114,889 | 36,449 | +0.12% |
| Current first probe, then collision probability | 118,122 | 36,743 | +0.93% |

Last-first increased requests for all 128 programs. The shared-endpoint variant cut layout probes 4.8% at nearly unchanged call count. Among the 45 programs with loops, 24,528 of 27,889 requests under the current ordering were unresolved at base limits. The sample is skewed toward known successes, so repeat on fresh fits before choosing a strategy. Investigate the cost of sparse pending ranges and large indices first.

Position 100 is normally outside the visible prompt. Keep later observations inside qualification. A mismatch can rule out full agreement early, but equality at two indices says nothing about the values between them. A true first failure or a verified prefix still requires filling the gaps. Probe by published ordinal, resolve each ordinal to the actual input, and treat missing, exhausted and invalid outcomes separately. Maintain the same prefix-dependent fuel rules for comparable results.

## One workstation capture

Stop the writer cleanly and use this checkout. The profiler holds the stopped source under a shared lock, builds one image and runs two sequential copies of the same checkpoint. Only one copy needs disk space at a time. Each gets 90 seconds of warmup plus any worker settling time, 360 active seconds of measurement and a verified final save. The live trainer stays stopped.

```bash
OEIS_COMPARE_REWRITES=0 python3 scripts/profile-hip.py --mode system \
  --evaluation-study --warmup-seconds 90 --system-seconds 360 \
  --output "$HOME/oeis-evaluation-pair-$(git rev-parse --short HEAD)"
```

| Scenario | Work at startup | Treatment of new fits |
|---|---|---|
| `backlog` | Ordinary recovery including queued checks, paired audits and caches | Follows the command above. New fits qualify directly. |
| `direct` | Park inherited evaluations, release unfinished visible reservations and suspend optional maintenance on the clone. Keep earned feedback, model, optimizer, queued fits, archive and result cache. | Qualify the simplified executable independently for every matching recipient. Disable paired checks even if launch settings enable them. |

Paused work still owns its saved execution pages. The earlier training log showed 9.2 GiB retained, enough to throttle intake even with no service for old work. The direct copy starts with an empty disposable `executions.sqlite` and warms it normally. Both scenarios use the same worker policy and settle independently. The difference measures the effect of starting free of the prior workload and its cache pressure. It cannot isolate the cost of a single rule or establish sustained throughput.

The direct pass refuses to override a rewrite quarantine or required repair. It checks for zero paired guest calls, fuel, positions and changes to comparison records across the whole session, including warmup and shutdown. Its pending counts can include parked items. Use runnable counts and the opening snapshot in `scenario.json` when interpreting them.

Repeat the command with the same output path to resume a stopped study. Verified attempts are reused independently. A new source or changed settings need a fresh path. A limited representativeness label is normal for this interval study. A settled window with no new proposals is itself a useful result. To resume production from this checkout afterwards, use `OEIS_COMPARE_REWRITES=0 ./scripts/run-hip.sh --rebuild --detach` for each launch. The managed image pin stays unchanged and production continues its own backlog.

Share the single top-level `evaluation.zip` after inspection. It contains `comparison.json` with per-window metrics and separate `backlog/` and `direct/` folders. Each folder includes a redacted `review.zip` plus programs, constants, OEIS IDs, public sequence samples and measurements. It excludes weights, the state database, raw logs and arbitrary paths.

* `study.json` selects the same monotonic interval as the report. `slices.csv` gives per-reply service time, queue age, work, lane, positions, pairs, fuel, tier events and execution page traffic. The timestamp is at coordinator observation. It can differ slightly from outer transaction completion. A slice can contain several checks or part of one. Missing stamps are counted.
* `jobs.json` separates inherited work from jobs first seen in this process. A newly seen fallback can descend from a guarded request. `new_direct` identifies direct intake. Check its service share before making throughput claims. The code sample mixes the 512 most costly jobs with up to 1,024 per mode in work-hash order. `sampling.json` records the observer cost and projection identity.
* `admission.json` records one-second buckets of ready-query and enqueue calls, attempted item counts, duration and rejection reason. `ready.json` compares exact and capped counts on the stopped private database. The cap of 97 is a diagnostic for the default backlog threshold. Preserve true counts for reporting, larger worker splits and other consumers.
* `opening.json` and `closing.json` give distinct current structures and feedback per entry. `outcomes.csv` links each settled recipient, matched prefix, stop reason and eligibility to a slice by work and observation time. Join to the opening counts to test different coverage priorities without querying SQLite during service. Multiple recipients can share one service interval. Those files span the whole session, including warmup and shutdown. `sources.zip` contains a byte-limited, digest-checked sample of original b-files for offline replay. It favors long slices and includes shallow and deep outcomes. A sample omission never changes training.
* After timing, only the backlog pass checks archived first differences against the pinned guest in `witnesses.json`. In each folder `direct.json` records a small panel of selected programs replayed twice in one owner process without paired comparisons. It measures the first visible slice, immediate repeat reuse and the first independent qualification slice for up to 64 matching recipients. These component measurements omit the durable verdict cache and scheduling. The panel stops admitting examples after about 45 seconds or 48 distinct executions. Capture errors and limited coverage are reported separately.

## What to test next

| Priority | Question and smallest useful test | Keep the change only if |
|---|---|---|
| 1 | Replay the actual sequence of admissions, rejection reasons and capacity releases. Compare capacity notifications, holding prepared fits and a threshold query. | Fewer coordinator seconds under load with identical acceptance order, no blocked successor and exact diagnostics. |
| 1 | Compare current per-work ownership with grouping by binding and input, visible-answer reuse across fits, and sticky Rust workers with a shared durable cursor. Replay the same requests with cache sizes, shard counts and queue order varied separately. | Fewer guest calls and page decodes per useful verdict after charging serialization, page faults and writes. Preserve source versions, budgets, independent attestations, failure recovery and fairness. |
| 1 | Replay recipient service with 0, 1–4, 5–99 and 100+ current structures. Try age-weighted priority and reserved turns for older work. Separate initial matching, a full-proof attempt and training replay. | Earlier first IDs per worker second with bounded starvation, periodic model feedback on the existing archive and no silently dropped checks. Avoid an extra SQL query per recipient. |
| 1 | Measure loop-heavy inputs separately. Compare adaptive time or fuel slices with 64, 256 and 512 positions, retry reuse and resumable fuel. Sample sparse late probes on long common prefixes. | Same outcomes, earliest mismatch, credit and retry rules. Improve tail service and useful throughput without monopolizing a worker or exposing hidden terms to generation. |
| 2 | Replay coordinator commits with different group sizes and coalesced writes. Compare ordinary service, queue delays, publication time, page traffic and save cost. | Net throughput gains after durability, interruption and restart checks. |
| 2 | Replay arrival and service distributions for the observed 2/12/16 split and reallocations toward checkers. Include startup, drain and a recovery in fit demand. | Lower waiting under pressure without starving solving or increasing memory contention. Confirm the strongest combined candidate in one later matched test if necessary. |
| 2 | Compare original and simplified executable cost on the same bindings, including visible misses and fuel transitions. Inspect repeated execution of hot loops, Wasmtime instances and memory faults before considering a native interpreter, vector execution or a different backend. | Reproducible CPU benefit, exact arithmetic and invalid operations, acceptable resource changes, sandbox safety and no dependence on unified GPU memory. |
| 3 | Replay proposal sources and mutation intensity. The log has 7,606 model, 7,606 independent, 418 edit and 66 transfer submissions. First full solves attributed to those sources increased by 6, 0, 1 and 0 respectively. | Evidence beyond seven outcomes. Estimate per-source cost and unique downstream offers first. Keep bootstrapping and distinguish cross-target contributions. |

OEIS coverage is a legitimate primary goal. Specialization to this catalog can be beneficial. Guard against memorizing short prefixes that fail later, leakage from held-back positions, and excessive repetition of easy families. Track verified extensions, distinct IDs and families, new offers actually used, coverage of older entries and later regressions. Treat an offline reordered replay as a scheduling estimate, since it cannot reproduce the model's changed future proposals.
