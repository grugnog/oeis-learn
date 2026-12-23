# Spec 007 short HIP results

**Keep the current defaults.** The next worker comparison should include pooled
Wasmtime with Python and Rust management. The fastest submission rate came
from Rust with 14 check workers. It also delivered fewer cross-target
checks per page. Improving that trade-off matters more than a further
increase in submissions.

[Design](short-comparisons.md) · [Acceptance rules](contracts/trials.md#timing-and-claims) · [CPU solver study](solver-results.md)

## Reliability and scope

The [review reader](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/report.py) reproduced the schedule,
digest and derived comparisons for all 26 stages at
`cd7e17d70172b94a7e31b41434f7adbcc1dc2aab`. Each completed on attempt 1.
The review SHA-256 was `d99756aff38a58482879dfbd2924320187d3c7082d2bb66210c3a362802e8ec2`.
All applications and the 256-page capture had the same opening. Both load
conditions had matching signatures in each of four component studies.
Platform reporting was consistent across stages, with 32 logical CPUs,
gfx1151, HIP 7.17.26434 and PyTorch 2.15.0+rocm10.2.0.

Seventeen application windows each followed 1,200 warm-up pages on an
independent copy. Each released 12,000 measured pages. The [timers](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/application.py)
covered 4,973 seconds of steady state. Stage receipts sum to 20,060
seconds, of which application stages account for 18,636. Private copies,
opening, warm-up, shutdown and other setup are outside the steady-state
rate. The receipts do not separate these costs. Reduce repeated setup
before asking for more application variants.

The 204,000 pages yielded 4,893,468 proposals, 11,205,069 successful
stage completions and 51,952 updates. Every stage balanced opening
plus arrivals against exits plus closing. Outstanding jobs changed by
−34 to +12 per window. No growing backlog explains the leading rates.
All 217 reported worker failures were solver timeouts, out of 3,023,402
solver exits. There were 64 requeues, no lost jobs and no other failed
exits. The 144 slots with changed PIDs count each slot once per window,
including warm-up. Zero warm-up failures were reported. A timeout still
costs a fitting opportunity. Queue balance alone cannot establish parity.

## Application throughput

A is the reference for this screen on the review branch. All runs used
2 fast and 12 solver workers, a 30-second fit limit, the reference model
writer and fixed worker counts. Indexed execution uses 32 programs and
resolved imports. Pooled also uses the Wasmtime pooling allocator for
the current guest. The historical guest path is unchanged.

The first A ran alone. Blocks 1 and 2 ran A through H and H through A,
respectively. Each gain compares with A in its own block. Paired averages
below are the mean of the two relative changes. The three reference rates
were 940.9, 906.9 and 907.3 submissions/s, giving a range divided by
median of **3.75%**. Keep the faster initial reference in that estimate.

| Manager | Runtime | Checks | Submissions/s 1 / 2 | Gain 1 / 2 | Completions/s | Updates/s | Direct audits/s | Cross audits/s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A · Python | reference | 12 | 906.9 / 907.3 | control | control | control | control | control |
| B · Rust | reference | 12 | 1047.0 / 985.0 | +15.45% / +8.57% | +12.1% | +11.9% | +7.1% | -8.5% |
| C · Python | indexed | 12 | 940.6 / 922.8 | +3.72% / +1.71% | +2.5% | +2.7% | -0.4% | +13.5% |
| D · Rust | indexed | 12 | 1015.4 / 1038.4 | +11.96% / +14.45% | +13.9% | +13.0% | +11.3% | +0.7% |
| E · Python | pooled | 12 | 976.2 / 977.8 | +7.64% / +7.77% | +8.0% | +7.4% | +5.3% | +15.4% |
| F · Rust | pooled | 12 | 1041.5 / 1056.1 | +14.85% / +16.40% | +16.2% | +15.4% | +14.0% | +5.5% |
| G · Python | reference | 14 | 940.5 / 920.8 | +3.71% / +1.49% | +2.0% | +2.4% | -1.0% | +4.0% |
| H · Rust | reference | 14 | 1082.4 / 1089.4 | +19.35% / +20.08% | +19.7% | +19.3% | +17.0% | -3.2% |

### Timing and load

Mean of the two window summaries per configuration. Page intervals include
deferrals. The maximum column averages the two maxima. GPU busy and power
are sensor means. Cores are cgroup CPU seconds per sampled second.

| Arm | Page p50 / p95 / p99 ms | Max s | Deferral p95 ms | Time in deferrals s | GPU busy % | Cores | Sensor W |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| A | 12.0 / 85.7 / 115.6 | 19.90 | 1.77 | 84.72 | 33.48 | 11.81 | 117.12 |
| B | 8.7 / 81.6 / 122.0 | 19.94 | 3.05 | 56.73 | 38.24 | 12.29 | 117.62 |
| C | 11.8 / 84.1 / 111.2 | 20.51 | 1.80 | 79.62 | 32.95 | 11.43 | 116.95 |
| D | 9.0 / 82.2 / 113.3 | 19.93 | 2.69 | 54.34 | 40.30 | 12.31 | 118.48 |
| E | 11.1 / 79.6 / 105.6 | 19.94 | 1.66 | 74.39 | 33.17 | 11.12 | 116.44 |
| F | 8.2 / 80.3 / 111.8 | 20.92 | 2.89 | 49.12 | 41.42 | 12.57 | 118.02 |
| G | 11.9 / 86.2 / 114.3 | 20.15 | 1.91 | 73.47 | 37.30 | 12.08 | 117.45 |
| H | 7.4 / 79.9 / 110.4 | 20.39 | 3.99 | 45.88 | 44.13 | 12.61 | 118.64 |

### Interpretation

- **E is the strongest isolated runtime candidate.** It raised direct and
  cross-target audits per second in both orders. It did 3.6% fewer cross
  checks per fixed window in the first order and 17.8% more in the second.
  Direct counts fell 2–3%. The move from indexed to pooled with Python
  gained 3.78% and 5.96% on submissions. With Rust the same increment
  gained only 2.58% and 1.70%, within the reference spread. Execution
  and management effects do not add independently.
- **F is the balanced Rust candidate.** It gained 15.63% on submissions,
  15.38% on updates and 7.75% on total audits per second over A. Cross
  checks per second rose 5.97% and 5.03%, even though counts per window
  fell 7.73% and 9.77%. It recorded 15 and 19 timeouts versus 14 and 11
  for A. Adding Rust to E gained 6.70% and 8.01% on submissions but
  changed cross checks/s by +2.11% and −17.30%. F beat B on cross checks/s
  by 18.82% and 12.04%, while the submission gains over B were −0.52%
  and +7.22%. Keep E as a simpler control.
- **H led on speed.** At 1,082 and 1,089 submissions/s, H saved an average
  52.2 s per window against A. H averaged 9,273 cross checks versus
  11,484 for A. Total audit throughput changed by −1.77% and +6.03%.
  The gain over F on submissions was just 3.92% and 3.16%, averaging
  below 3.75%. H did fewer cross checks/s than F in both orders. The
  experiment omitted Rust pooling with 14 check workers. Inferring
  a gain by combining F and H would double-count shared improvements.
- **The split depends on the manager.** Raising the check count alone
  (G/A) gained 3.71% and 1.49%. With Rust (H/B) it gained 3.38% and
  10.60%. The fixed split cannot validate automatic sizing. Keep the
  current startup policy and test its decisions if the manager changes.

### How much work changed?

At equal runtime and split the Rust manager raised submission rates in
all eight pairs. It lowered cross checks per window in all eight, and
cross checks/s in six. The average changes in cross checks/s were −8.53%
(B/A), −11.28% (D/C), −7.60% (F/E) and −6.46% (H/G). Direct checks/s
increased in all eight. Each window submitted exactly 95,994 model
and 95,994 independent proposals. Edits varied from 83,731 to 84,035,
archive transfers from 11,842 to 12,136 and decoded tokens from
1,619,987 to 1,634,735. Matching source totals cannot guarantee the
same candidates, recipients or qualification difficulty.

The [admission logic](https://github.com/grugnog/oeis-learn/blob/f44cd6b86818a9b5d16122113c5531be424a2a7a/src/oeis_learn/run.py#L1010-L1063) tests
outstanding work, pending duplicates, per-proposal fanout and reserved
capacity. Eight optional slots limit cross-target work. A faster owner
can reach that cap more often. The review lacks recipient opportunities,
skip reasons and their reserved/general split. Different opportunities,
different capacity decisions and a change in job cost all remain possible.
There were 46 first-ID events across repeated copies of the same save,
40 direct and six cross-target. Of those events, 30 came from edits,
11 from the model and five from archive transfer. Seven were in the
100–999 band and 39 in 1000–10001. The same ID can recur across arms.
No estimate of distinct discoveries per hour follows from these counts.

A sensitivity check separates counts from mean service within three
routes. For each order multiply A's completed visible, direct and cross
counts by each arm's corresponding service per completion. Sum, then
compare with A's service. This holds route counts fixed but leaves
different inputs, contention and timing in each route.

| Arm | Observed check worker-s | Worker-s at A counts | Reduction at A counts, 1 / 2 |
|---|---:|---:|---:|
| A | 2,684 | 2,684 | control |
| B | 2,468 | 2,893 | −8.26% / −7.27% |
| C | 2,580 | 2,417 | +9.41% / +10.49% |
| D | 2,453 | 2,680 | +1.45% / −1.19% |
| E | 2,439 | 2,348 | +5.99% / +19.14% |
| F | 2,320 | 2,487 | +8.10% / +6.61% |
| G | 2,704 | 2,702 | +5.31% / −6.75% |
| H | 2,352 | 2,753 | −5.59% / +0.53% |

Columns in worker-seconds average the two blocks. H's apparent reduction
in total check service disappears at A's counts. E and F retain a
reduction in each order. At most this suggests where to seek a matched
improvement. Worker service overlaps other workers and the accelerator.
It cannot be subtracted from application wall time.

### Coordination, stalls and resource pressure

- **Coordinator cost fell.** For B/A, D/C, F/E and H/G, total owner
  process CPU per completed stage fell by about 13.8%, 12.5%, 10.2%
  and 15.8% respectively. This includes helper threads. The main thread
  alone varied from a 4.5% reduction to a 3.9% increase. B versus A
  cut non-main process CPU from 91.2 to 52.8 s, and measured worker
  polling wall time from 22.3 to 2.9 s. Dispatch rose from 4.2 to
  7.3 s. Replacements changed Python relay thread IDs, so the relay
  subtotal is unavailable there. The Rust supervisor used 23.5–24.2
  CPU seconds per run, already included in process CPU.
- **Less frequent, longer waits.** A averaged 127,977 deferrals, H
  28,805. Total time spent in deferral polls fell by 38.8 s, while
  p95 per deferral more than doubled. Deferral time includes processing
  replies. It overlaps phase times. A to H moved check-worker assigned
  occupancy from 93.0% to 88.9% and successful service from 70.5% to
  63.5%. Fast service used under 2% of capacity. Solver recoveries
  when the backlog was high fell from 33,475 to 6,214. Each recovery
  represents available capacity at that decision, so fewer recoveries
  can reflect less backlog. Skips, submissions and retries matter too.
- **Long stalls persisted.** Every maximum page interval was between
  19.73 and 21.27 s. Each window had one conspicuously high main-thread
  CPU phase. Relative to the median across windows the excess exceeded
  12 s in catalog read (7 windows), input preparation (4), sampling (2),
  worker drain (2), result handling (1) or release (1). A full Python
  collection is plausible given [earlier profiling](../006-profile-whole-system/refresh-measurements.md#collections-and-saves).
  There is no event alignment or GC attribution here. Retain all elapsed
  time and avoid attributing the excess to each named operation. Include
  summary GC time, phase and the longest release gap in the next screen.
- **Hardware.** Cgroup samples spanned at least 99.3% of each measured
  interval. The mean GPU busy reading rose from 33.5% for A to 44.1%
  for H. Sampled power changed little. Mean power times window duration
  gives approximately 37.2 versus 31.5 kJ at the reported sensor, with
  no whole-machine energy claim. Cgroup peaks ranged from 23.3 to 40.0
  GiB, including setup. Host available memory stayed above 97 GiB.
  No swap use or CPU throttling was recorded. CPU, I/O and memory
  pressure stall fractions were below 0.67%, 0.51% and 0.002%.
  The maximum reported temperature was 55 °C. Shared DRAM traffic
  was unmeasured. These counters cannot rule out bandwidth contention.

## Component experiments

The same 14,188-job capture covers two regions. Each component privately
selects its own work. Idle had no GPU load. Busy ran a separate sampler
and optimizer. These are panel-level controls, without per-variant GPU
timing. They distinguish transfer to this machine from a guaranteed
end-to-end improvement.

### Allocation and manager on identical jobs

All 16 repetitions agreed on warm-up and measured signatures. Every
arm completed 880 jobs after 64 warm-ups, with zero errors or PID
changes. There were 520 fast jobs, 193 solver jobs, 114 visible checks,
52 cross audits and **one** direct audit. This cannot establish a direct
wait tail or represent the longer live application.

| Checks and manager | Idle elapsed s, 1 / 2 | Busy elapsed s, 1 / 2 | Busy relay CPU ms | Busy process CPU ms | Busy visible p99 ms | Busy cross p99 s |
|---|---:|---:|---:|---:|---:|---:|
| 12 Python | 65.777 / 5.549 | 5.373 / 5.546 | 76.4 | 137.3 | 112.2 | 4.77 |
| 12 Rust | 5.896 / 5.326 | 5.775 / 5.732 | 34.3 | 128.9 | 111.5 | 4.93 |
| 14 Python | 10.105 / 5.658 | 5.870 / 5.720 | 84.7 | 149.6 | 109.5 | 4.90 |
| 14 Rust | 5.649 / 5.687 | 5.885 / 5.624 | 31.8 | 125.2 | 109.1 | 4.83 |

CPU and latency columns average both busy runs. Latencies include queueing
through delivery. Relay CPU is part of process CPU. The first two idle
runs were both Python and incurred setup of 6.46 and 7.70 s *outside*
the reported times. The first run spent 21.64 worker CPU seconds but
took 65.78 s, with a 39.70 s cross maximum. The whole idle panel
recorded 14.86 s of I/O pressure versus 0.53 s busy. Cold inputs or
contention could explain the stall. The archive does not localize it.
Keep both outliers. Across the busy controls Rust reduced relay work
but did not consistently improve elapsed time. This is evidence for a
coordination saving, with limited influence on an audit-heavy replay.

### Execution and compilation

All 6,847 positions from 368 requests across 233 modules returned
identical values under every configuration. The trial used 12 processes
and fresh calls without answer reuse. The table gives medians of three
runs per mode. Setup includes any preload. Totals include setup, cold
and warm passes and worker exit. The common launcher is outside timing.

| Mode | Idle total ms | Busy total ms | Busy setup ms | Busy cold ms | Busy warm ms | Busy total CPU ms |
|---|---:|---:|---:|---:|---:|---:|
| Reference | 195.54 | 183.56 | 5.67 | 158.67 | 18.94 | 1,914 |
| Resolved imports | 186.77 | 189.28 | 5.88 | 165.89 | 16.85 | 1,908 |
| Pooled | 180.42 | 179.55 | 5.91 | 160.45 | 12.32 | 1,818 |
| Share guest | 155.15 | 154.55 | 95.55 | 41.26 | 17.39 | 689 |
| Share guest and 128 modules | 217.02 | 218.51 | 170.36 | 29.74 | 17.34 | 656 |

Pooling reduced warm wall time by 38% idle and 35% busy. The busy
two-pass total fell only 2.2%. Sharing the compiled guest saved 29 ms
and about 1.22 CPU seconds on the busy total. Preloading candidates
spent more time than it saved. Shared guest startup is a lower priority
for long-lived workers. The experiment forked from a single-threaded
CPU launcher. Do not fork a process with live device or thread state.

### SQLite and local cache capacity

Twelve workers exercised 384 distinct settled records (8.46 MiB) with
disjoint cold publications and two subsequent reads each. The warm test
rotated three passes over every record per worker, or 13,824 reads.
Reopening, integrity and exact-content checks ran after every arm.
The dedicated writer acknowledged only after commit. Synchronous mode
was FULL throughout. Table cells are medians over three runs.

| Entries per worker | Writer | Mixed ms idle / busy | Busy write p50 / p95 / p99 ms | Busy mixed CPU ms | Warm ms idle / busy | Busy warm local hits |
|---|---|---:|---:|---:|---:|---:|
| 0 | Direct | 1,445 / 1,315 | 2.50 / 80.87 / 834.12 | 311 | 211 / 232 | 0 |
| 0 | Dedicated | 168 / 169 | 3.85 / 9.75 / 11.75 | 373 | 221 / 230 | 0 |
| 256, 8 MiB | Direct | 1,443 / 1,246 | 2.60 / 80.84 / 732.20 | 282 | 232 / 227 | 22 |
| 256, 8 MiB | Dedicated | 168 / 170 | 3.84 / 10.87 / 12.18 | 368 | 222 / 215 | 4 |
| 1,024, 32 MiB | Direct | 1,749 / 1,228 | 2.48 / 55.75 / 834.50 | 282 | 187 / 197 | 8,585 |
| 1,024, 32 MiB | Dedicated | 170 / 167 | 3.77 / 9.79 / 11.77 | 364 | 180 / 207 | 7,235 |

At current capacity the busy writer used 65 transactions instead of
384, cut mixed elapsed time by 86.4% and reduced p99 write latency by
98.3%. The costs were a 48% higher median write and 31% more mixed CPU.
Mixed read p99 rose from 639 to 963 µs. The dedicated path batches ready
inserts without an artificial wait. It tests first publications only.
Before considering a switch, exercise conflicting values, corruption
repair, crash after commit before acknowledgement, startup, shutdown
and low arrival rates. Keep reads local and preserve durable validation.

The small local cache cannot fit this cyclic scan. At 1,024 entries it
holds the working set and busy direct warm time falls 13%. Live results
show a different problem. Across all 17 windows there were only 84 local
hits and 304,229 durable hits. The [current version check](../../src/oeis_learn/tested.py)
discarded 488,156 cached entries after database changes, compared with
3,798 capacity evictions. Extra RAM alone does little for invalidation.
Test a narrower invalidation rule only if it still detects removals,
corruption and competing repairs. No DRAM byte counter distinguishes
cached reads from disk-backed refills in this review.

Averaged over A the observed database writes took 38.5 worker-seconds,
about 1.43% of 2,684 successful check worker-seconds. The counter times
the SQL operation, whereas the component test includes the whole put.
The dedicated writer looks valuable for rare contention and resilience.
Its isolated speedup cannot be projected onto training. The data give
no reason to replace the whole storage or queue backend.

### Admission and one-way visible reuse

The two loads reproduced the same 183 visible jobs, two direct and
71 cross admissions. Fifty-nine comparisons covered 192,098 positions.
Qualification covered 13,498 positions. The uncached control used
27.42 / 28.20 CPU seconds and 27.79 / 28.64 summed worker-seconds
idle / busy. In the separate CPU profile, native frozen comparison
accounted for 84.0 / 84.3%, catalog access for 15.8 / 15.5% and JSON
for about 0.05%. Most of this work already runs in Rust.

The scoped prefix cache reused **zero** positions in either load.
Each original-side replay executed 195,562 positions with or without
it. Median summed service changed from 19.66 to 19.52 s idle and
20.03 to 19.91 s busy, with identical work. The independent indexed
counters showed 5,595 hits and 392,099 executions on the admission
control. Drop further work on this prefix policy. Focus comparison
effort on lowering the cost of fresh execution with unchanged stopping
and verification rules.

### Concurrent device work

| Component | GPU busy % | Median sample ms, before / during / after | Median update ms, before / during / after |
|---|---:|---:|---:|
| Allocation | 56.2 | 38.8 / 45.5 / 43.0 | 10.4 / 11.2 / 10.5 |
| Compilation | 24.8 | 40.8 / 44.5 / 44.4 | 10.8 / 11.5 / 10.7 |
| Cache | 59.9 | 39.0 / 43.6 / 37.2 | 10.6 / 10.8 / 10.5 |
| Admission | 56.7 | 39.5 / 46.5 / 36.3 | 10.4 / 11.9 / 14.4 |

Each bracket had just three cycles. During counts were 879, 66, 1,277
and 950. Sampling slowed during CPU work relative to all four opening
brackets. Frequency, bandwidth and scheduling effects are confounded.
Keep a loaded control for interacting changes. A component-level result
is sufficient to reject the prefix cache or candidate preloading.

## What to validate next

1. Prioritize E and F. Keep H as a throughput ceiling while testing
   whether Rust can preserve recipient opportunities. Compare eligible
   hits, fanout, pending duplicates, general and reserved capacity skips,
   published audits and solver retries on matched inputs. Include H
   with pooling only if that distinguishes a worker-count interaction.
   Require both the direct and cross tails and report per-page coverage
   as well as rates. Preserve all admission, scheduling and sizing rules.
2. Test the writer separately on CPU with realistic arrivals and failure
   injection. Do not bundle it into the worker result until measured
   independently. No extra HIP run is needed for that work.
3. Before adoption require three alternating pairs with median gain
   above both thresholds, unchanged fixed replay, acceptable waits and
   save stalls, verified restart and explicit review of behavior. The
   short screen has only two pairs, no routine save, no direct-wait
   histogram and no control over downstream candidate divergence.
   It cannot establish the 25% whole-system goal or qualify a release.

## Application ledger

Each row counts the same 12,000 released pages. Direct and cross count
published audits. Skips and recoveries are solver capacity decisions.
Timeouts count failed solver jobs. Slots count changed worker PIDs.
Pending is closing minus opening including assigned jobs.

| Run | s | Stage completions/s | Updates | Direct | Cross | Skips | Recoveries | Timeouts | Requeued | Slots | Pending |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0-A | 305.9 | 2128.5 | 3051 | 3963 | 11574 | 8653 | 31398 | 12 | 8 | 9 | -5 |
| 1-A | 317.4 | 2077.3 | 3063 | 4144 | 11829 | 3999 | 32725 | 14 | 2 | 9 | 0 |
| 1-B | 274.9 | 2402.7 | 3056 | 3957 | 9138 | 1313 | 1640 | 13 | 8 | 10 | 7 |
| 1-C | 306.0 | 2162.6 | 3063 | 4026 | 12970 | 2778 | 31834 | 8 | 0 | 6 | 12 |
| 1-D | 283.5 | 2339.0 | 3056 | 4052 | 10717 | 994 | 1837 | 13 | 3 | 9 | -3 |
| 1-E | 294.9 | 2238.4 | 3057 | 4058 | 11406 | 3012 | 32326 | 9 | 3 | 8 | 9 |
| 1-F | 276.4 | 2395.8 | 3056 | 4066 | 10915 | 1776 | 2414 | 15 | 4 | 10 | 3 |
| 1-G | 306.1 | 2149.0 | 3054 | 3965 | 12432 | 5468 | 52019 | 14 | 1 | 7 | -11 |
| 1-H | 266.0 | 2482.9 | 3052 | 4001 | 9146 | 1673 | 6698 | 13 | 1 | 9 | 5 |
| 2-H | 264.2 | 2488.6 | 3049 | 4042 | 9400 | 3335 | 5729 | 11 | 6 | 7 | 6 |
| 2-G | 312.6 | 2086.2 | 3055 | 3976 | 10858 | 7454 | 49869 | 14 | 4 | 10 | -2 |
| 2-F | 272.6 | 2430.6 | 3054 | 4044 | 10051 | 1078 | 2381 | 19 | 4 | 10 | 5 |
| 2-E | 294.4 | 2247.9 | 3049 | 3983 | 13127 | 3052 | 34815 | 7 | 0 | 5 | 1 |
| 2-D | 277.2 | 2390.9 | 3054 | 4034 | 9727 | 571 | 1759 | 15 | 0 | 9 | 3 |
| 2-C | 311.9 | 2096.8 | 3059 | 3952 | 12403 | 7261 | 30792 | 14 | 10 | 9 | -10 |
| 2-B | 292.2 | 2255.6 | 3064 | 3909 | 9619 | 3110 | 1409 | 15 | 10 | 11 | -34 |
| 2-A | 317.3 | 2076.8 | 3060 | 4083 | 11139 | 3338 | 34225 | 11 | 0 | 6 | 0 |
