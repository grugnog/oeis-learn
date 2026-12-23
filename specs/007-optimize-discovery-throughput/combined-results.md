# Cross-target coverage and the combined screen

**Keep the current training configuration.** The old HIP study measured
faster submissions under Rust but fewer cross-target audits per page.
The same events on CPU led to identical scheduling decisions. Changing
when completions arrived changed who got checked. The [Phase 19 results](finalist.md)
cover both effects and solver choice. The remaining [short comparison](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-20-finalist)
checks automatic sizing and stall attribution.

[Plan](plan.md#phase-18--combined-candidates) · [Previous HIP evidence](short-results.md) · [SQLite study](writer-results.md) · [Solver replay](solver-downstream.md)

## Where the earlier gap arose

We reopened all 17 [application windows](short-results.md#application-ledger).
For each 12,000-page window, cross completions equaled publications. Let
T be measured seconds, N the number published, and S the summed successful
cross service seconds. Then N = T × (S/T) ÷ (S/N). S/T estimates concurrent
service charged to completions, including work started before the window.
It measures neither CPU utilization nor the number of workers reserved
for cross work. The identity separates available time and observed service
cost. It cannot identify why a particular job was expensive.

Each cell is the mean of the two within-order percentage changes. The
columns need not multiply after averaging. The first four rows change
only the manager. The final two compare combinations with the release
control. Visible counts are completed visible checks.

| Comparison | Visible count | Wall time | S/T | S/N | Cross/page | Cross/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| B/A · reference runtime | −0.59% | −10.64% | +0.82% | +10.27% | −18.20% | −8.53% |
| D/C · indexed runtime | +0.02% | −9.25% | +2.17% | +15.18% | −19.47% | −11.28% |
| F/E · pooled runtime | +0.02% | −6.85% | −2.55% | +6.81% | −13.87% | −7.60% |
| H/G · 14 check workers | +0.58% | −14.29% | −5.66% | +1.96% | −19.93% | −6.46% |
| F/A · Rust pooled | −0.18% | −13.51% | −3.70% | −8.71% | −8.75% | +5.50% |
| H/A · Rust with 14 checks | −0.09% | −16.46% | −2.25% | +1.18% | −19.15% | −3.20% |

Rust finished the same pages earlier in every matched pair. That left
less time to check other targets. Service per publication also varied.
F/E changed it by −5.97% and +19.58%, with cross/s changing by +2.11%
and −17.30%. The visible workload alone explains little. At 32 of 34
boundaries all eight optional slots were occupied. Seven were occupied
at the other two. These snapshots do not tell us the occupancy between
boundaries, the number of eligible hits, or the work required per hit.
F is a useful starting point because it raised cross/s over A in both
orders. It still covered fewer targets per page.

## CPU checks of scheduling and coverage

The [controlled replay](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/tests/test_short_coverage.py) feeds the same
18 exact hits across four probes to the real admission code and both
worker managers. It controls message order and compares pending jobs,
reservation state and decisions with an uninstrumented Python run.

| Completion cadence | Submitted | Already pending | Fanout limit | Capacity |
| --- | ---: | ---: | ---: | ---: |
| After all four probes | 8 | 3 | 2 | 5 |
| Drain between probes | 14 | 0 | 4 | 0 |

Both managers agreed. In the clustered case two skips occurred at the
general limit and three with all slots occupied. Two of those three
met the priority criteria. This demonstrates sensitivity to arrival
order even when the rules and offered matches are identical.

A live CPU sensitivity check used 17 short identity sequences and
one fast, two solver and two or three check workers. Two opposite
orders, each with ten warm-up pages and 64 measured pages per variant,
gave the following counts.

| Published cross audits | A | B | E | F | H | I |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Forward | 150 | 151 | 153 | 147 | 156 | 158 |
| Reverse | 148 | 144 | 151 | 151 | 151 | 151 |

Of 84,263 exact hits, 10,536 were already pending, 129 exceeded fanout
and 71,724 encountered the general cap. The remaining 1,874 submissions
balanced 1,811 publications and 63 more pending at closing. There were
5,546 direct publications and 2,271 subset retries. No solver skips,
recoveries or worker failures were observed. These prompts exposed
only 19 visible positions, so they cannot exercise reserved recipients.

A second fixture used 17 sequences with a common 20-position prefix,
different continuations and one archived match. Four pooled windows
in Python, Rust, Rust, Python order with eight warm-up and 40 measured
pages published 60/61/55/60 general and 22/22/20/21 reserved audits.
Full capacity accounted for 52.8–65.1% of measured time. Both lanes
worked under both managers. These small CPU fixtures test accounting
and sensitivity. They cannot reproduce the original workload or isolate
an effect on discovery.

## One HIP comparison

| ID | Manager | Wasmtime | Check workers | What it isolates |
| --- | --- | --- | ---: | --- |
| A | Python | Reference | 12 | Current control with fixed workers |
| B | Rust | Reference | 12 | Manager effect at baseline |
| E | Python | Pooled | 12 | Pooling under Python |
| F | Rust | Pooled | 12 | Joint effect and interaction |
| H | Rust | Reference | 14 | Additional check workers under Rust |
| I | Rust | Pooled | 14 | Whether pooling changes the benefit of extra workers |

In the original Phase 18 schedule the [controller](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/report.py) runs an extra A for
drift, then A B E F H I and I H F E B A. Each uses a fresh copy of the
same stopped save, two fast workers and 12 solver workers. Use the
ordinary model writer, direct SQLite publication and the existing fitter
with Z3. The [dedicated writer](writer-results.md) helped only under
heavy bursts. The [solver alternative](solver-downstream.md) changed
bindings and subsequent decisions. Phase 18 excludes both alternatives,
the component panels, new capture and indexed-only variants. Phase 19
kept these six controls and added a new capture and solver comparison.

Compare each combination with A. B/A and F/E isolate management, E/A,
F/B and I/H isolate pooling, H/B and I/F isolate the allocation. Inspect
the two individual changes, baseline spread and failure counts before
drawing conclusions. Read throughput alongside optimizer steps, work
mix, pending deltas, wait tails and both audit routes. Separate a change
in offered hits per page from a change in check fraction or cost per
publication. A faster candidate with reduced coverage needs review.
Prioritize matched evidence and repeatability over a ranking of averages.

### Evidence per window

The [observer](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/coverage.py) attaches to the
assessment instance only. It uses existing owner events and child
timestamps, with no new worker messages. It adds some owner work to
every combined arm. Compare arms within this screen. Historical timing
without these observations is context only.

- Exact hits split into pending duplicates, fanout, capacity and newly
  submitted checks. Eligible opportunities are submitted plus capacity.
  This denominator follows the actual decision order. It does not
  imply that qualification would succeed. Count probes with hits,
  capacity skips at the general limit versus full occupancy, and the
  subset meeting the 20-position priority criteria.
- Accumulate nanoseconds at each outstanding cross depth, including
  assigned work. The last bin means eight or more, allowing a retry to
  return after an opening was used. Check the duration and closing depth.
  Record general and reserved submissions, completions and publications.
  Stage entries can also include a resubmission after a failure.
- Count direct and cross publications, checked positions, eligible
  qualifications, fresh and reused comparison positions. Compare per
  page and per second. Preserve fast and solver retries, capacity skips,
  recoveries, worker losses, timeouts and replacements in the same row.
- Measure arrival to worker start for audits exiting in this window.
  Preserve starts and arrivals across warm-up. Record unknown waits for
  restored jobs or failures without a start. Withhold paired p95 when
  observations are missing. Report counts, median, p95, p99 and maximum
  in ns. Paired changes use candidate/control minus one. Positive wait
  changes are slower. A missing or zero control denominator has no ratio.
- Reconcile entries, exits and pending work for each stage. Recheck
  window duration, page count, admission totals, waits, lanes, scheduled
  split, opening identity and archive digest offline. Keep only numeric
  aggregates and study metadata in the review. Retain private state locally.

Short comparisons do not exercise routine save stalls or establish
long-run yield. They cannot qualify a change. The [existing acceptance
rules](contracts/trials.md#timing-and-claims) and explicit review of
behavior still apply.
