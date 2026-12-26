# Second coordinator investigation

**Use the optimized Rust coordinator with normal release settings.**
It finished the same work sooner in all ten paired comparisons with
the merged release and all six with earlier Rust. The [integrated
result](#end-to-end-decision) includes routine and final saving.
Cold restore is slower than the merged release. The [operator
instructions](quickstart.md) cover the selected path and rollback.

## Decision rule recorded before testing

The baseline remains `8560932b`. The preserved Rust implementation at
`c1a8efa5` has the training code in the installed `01e783ab` release.
The first selection at `85828af6` retained the Python coordinator.
Use the [archived replay and mixed drivers](results.md#reproduction-and-reversal)
at `b16194b3`. Keep the fixed 99 arrivals, resource limits, releases,
learner opportunities, drain, saves, verdict and membership checks and
[paired method](contracts/validation.md#before-comparing-candidates).

Before testing any proposed replacement, calibrate the reference against
itself with six fresh alternating pairs. Use the larger of the new order
and typical absolute changes and the earlier 4.39 log points as a noise
floor. Compare the optimized build with the merged reference in ten
alternating pairs. Extend to fourteen pairs if either order median is
within one log point of the floor or the interval spans zero. Require
both orders to clear the floor and a positive lower interval bound.
Report the improvement over the preserved Rust code separately. Do not
pool revisions, discard inconvenient observations or treat a missed
estimate as a reason to stop. Confirm any material post-selection change.

Run instrumented diagnostics separately from all selection timings. Compare
the clean installed builds on the same machine with private temporary
directories, fixed settings and seeds, one timed process tree at a time.
Record process and child CPU, load, steal, throttling, sizes and startup
separately from the primary elapsed time. Keep raw data local. No HIP
resources are part of this phase.

## Baseline and noise

The CPU host exposed four CPU equivalents. I used the same installed
Python 3.12, single-threaded BLAS, OpenMP and Rayon, hash seed zero and
private memory-backed scratch storage for each arm. The experiment measures
the software path on this host. Neither these save times nor memory
bandwidth estimates should be extrapolated to the workstation's disk or
shared-memory GPU. Native builds and correctness tests could run alongside
one another. No other local study, build or test ran alongside a timed pair.

The six new control pairs took 10.64–16.06 seconds per arm. The two
order medians were −3.48 and −9.99 log points, with a typical absolute
difference of 8.84 points. The resulting floor was **9.99 log points**,
about a 9.5% reduction in elapsed time. The first arm took 16.06 s and
recorded 897 aggregate host steal ticks. We include it and every other
observation. Steal ticks measure the host across processors and cannot
be subtracted from program time.

## Where the time went

The system profiler could not sample hardware counters in this VM. A
local CPU timer sampled the current thread of the symbol-bearing release
extension at a requested interval of 550 µs. Each sample stored the
interrupted instruction and up to 39 callers, resolved offline against
the loaded objects and native symbol offsets. Kernel delivery was coarser
than requested. The replay windows were `FittedReplay.complete_batch`
only, across three small, four wide and eight continuation replays.
An additional in-process check worker processed the fixed mixed inputs
in three groups ending at 32, 88 and 99. A separate instrumented mixed
run used real workers, including the periodic save, final save and cold
restore. All checks ran against private inputs and required the expected
verdict or evidence digest.

| Earlier Rust window | Samples | With caller | SQLite leaf / any frame | SHA-256 leaf | JSON in Rust, any frame | Activation, any frame |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 96 small programs | 365 | 365 | 11.8% / 27.1% | 3.8% | 1.6% | 5.2% |
| 1,000 recipients | 355 | 354 | 19.4% / 54.4% | 2.5% | 3.7% | 34.1% |
| 8 continuations | 140 | 140 | 7.9% / 17.1% | 5.0% | 0.7% | 2.9% |
| Final mixed drain | 661 | 660 | 12.3% / 32.7% | 2.1% | 3.3% | 7.3% |
| Check worker | 1,313 | 1,310 | 3.7% / 10.5% | 0.8% | 5.3% | — |

The SQLite group includes symbols containing `sqlite`, including
rusqlite. The JSON group covers `serde_json`. A leaf is the interrupted
instruction. Any-frame groups overlap, can miss inlined frames and do
not sum to 100%. The wide profile also placed 5.6% of samples under
evidence preparation. Small-program binding construction appeared in
11.5%. In the worker run, Python call profiling counted 1,110 paired
window openings and advances and 416 evaluations. New checks still have
to execute the programs. Eliminating coordinator work alone has limited
influence on the serial tail of a long audit.

### Changes under test

- Hash framed receipts directly, using the same framing code as stored
  bytes. Format two hex digits per byte in one allocation. The stored
  representation, field order and floating-point spelling stay unchanged.
- Check the stamps from each worker reply in one call. Reuse the SQL
  statement for a catalog row while reading the inventory and checking
  the object on every request. Use the built-in guest digest for lineage.
- Reuse the last two validated program bindings within one Rust runtime
  for alternating original and simplified checks. A hit requires the
  entire structure, assignment, executable and limits. The runtime pins
  the guest. The cache cannot keep an owner or any answers alive.
  Publication separately checks each distinct frozen input.
- For a newly inserted recipient source, the foreign key from every
  verdict rules out an existing winner. Check historical imports
  independently. Use the full tie-break for a known source and update
  offer totals once per transaction page. Keep per-recipient receipts,
  proposal order, collisions, withdrawals and first-use accounting.
  Reuse prepared statements and validated byte lengths for claims,
  pending inputs and execution pages. Keep dependent claims and release
  in the same outer transaction.
- Verify origin and generation together for each support, count pins
  once per manifest, and keep a verified immutable image open through
  use. A consumer or installation error cannot cause implicit fallback.
  An old-generation read used to materialize and verify the same image
  twice. Normal training restore already selected a verified image once.
  It still performs cold verification.

## Replay and comparison method

Use the [complete scripts and fixtures at b16194b3](https://github.com/grugnog/oeis-learn/tree/b16194b3139a22e64af2e2d8f91ec440da4e59fa/specs/009-migrate-coordinator-to-rust/study).
Build separate release wheels for `8560932b`, `01e783ab` and
[the optimized candidate](https://github.com/grugnog/oeis-learn/tree/f44ce75914c618a1c0f4333cc46b1706e513de83).
Use the archived driver's checkout for every comparison. Put its `tests`
on the Python module path without putting `src` ahead of the installed
package. Reuse the [earlier input preparation](results.md#reproduction-and-reversal).

1. For each of `wide`, `small` and `tail`, replay the saved 256-position
   frames with the optimized wheel and `replay.py` in `oracle` mode.
   Check every claim and boundary, then compare with independent execution.
   Repeat `tail` in `check` mode at 64 and 512 positions. Use
   `learner_replay.py` with the reference, then use `--expect` with that
   event stream for both quiet and `--observe` runs of the optimized wheel.
2. Use `components.py child` with JSON rows of the form
   `["wide",256,8,"off"]`. In each process run all three cases without
   instrumentation, then again with `sample` for SQL timing. Alternate case
   order each round. Use all six permutations of the three wheels, in
   adjacent reverse-order pairs. Compare the same case within each round.
   Keep each process tree and temporary directory private. Exclude startup,
   fixture setup and verification from the timed reply commits.
3. Use `runner.py` in `mixed` mode, followed by `measure.py` and
   `summarize.py`. Start with six balanced pairs against the earlier Rust
   code, extending to ten when either order is within one point of the
   noise floor or below it, or the interval includes zero. Use the primary
   comparison rule above against the merged release. Preserve the same
   schedule, hashes and completed work before interpreting ratios.
4. Compare toolchains on `01e783ab` so a different source change cannot
   explain a win. Use the standard release, pass `-Ccodegen-units=1`
   to the final crate, build a separate profile inheriting release with
   `lto="thin"`, or preload the host's `libjemalloc.so.2` for the
   standard release process. Leave the guest build at normal release
   settings. Use eight rounds of the uninstrumented component inputs.
   The order of the four variants, numbered from zero, was 0132, 1203,
   2310, 3021, 2310, 3021, 0132, 1203. Reverse case order every round.
   All four variants occur twice in each position. The preload affects
   the entire interpreter and linked libraries.

Instrumented diagnostics were separate. To reproduce the attribution,
sample the main thread only inside the windows above. In another pass,
use `cProfile` to count calls to extension functions and methods on native
classes. Exclude Python methods, built-in iterators and operations inside
the extension. In a third pass count glibc `malloc`, `calloc` and
`realloc` requests by return address while the current thread is inside
`complete_batch`. This counts requested bytes including reallocations.
Peak live memory and physical bandwidth require other measurements.
Python arena suballocations and memory mappings are outside this count. No sampling, allocator hook
or alternate build setting is present in training.

## Follow-up profile

The same fixed reply windows show how much work disappeared. Each cell
compares earlier Rust with the optimized build. MB are decimal.

| Window | Calls into the extension | Catalog reader calls | Allocation requests | MB requested |
| --- | ---: | ---: | ---: | ---: |
| Small | 8,233 → 7,393 | 96 → 96 | 410,421 → 253,807 | 355.93 → 331.91 |
| Wide | 3,218 → 1,416 | 1,000 → 16 | 717,260 → 320,541 | 226.11 → 104.81 |
| Continuations | 909 → 839 | 8 → 8 | 46,880 → 33,422 | 53.21 → 50.88 |

The wide case now crosses into the catalog once per nonempty page.
It still checks every stamp. Allocation requests fell by 55.3%.
Calls from SQLite alone requested 151.74 MB before and 41.24 MB after.
The fraction of stacks under recipient activation fell from 121/355
to 15/194. SQLite appeared in 36.1% of the new samples, down from
54.4%. Smaller cases still pay for fixed per-program operations. The
small replay made 3,769 store calls in both builds.

The optimized small, wide and continuation profiles captured 290, 194
and 107 samples, of which 289, 194 and 107 had callers. For the worker,
extension calls fell from 43,106 to 36,572. Paired window evaluation
still accounted for 313/1,150 stacks and page decommit for 62/1,150
leaves. The final mixed drain had 57 catalog reader calls versus 3,014
earlier, subject to live scheduling. The save and restore windows had
only 35 and 63 samples respectively, compared with 40 and 85 earlier.
That is too little evidence to attribute the restore regression to a
particular subroutine. The [recovery tests](#correctness-and-local-validation)
check the number of verified image reads directly.

## Correctness and local validation

The optimized wheel from `f44ce759` passed the installed guest test
outside the checkout. It matched every ordered claim and checkpoint
on the three primary replays and both alternate slice sizes. Independent
execution agreed on all 1,104 recipients in the primary cases. The
reference and both learner replays produced the same 16-event digest
`fb70b634c9902b87f25824bc85e7a40673ee5fdbc2fcba57cd82286dddc07178`.
They covered 27 proposals, 26 applied occurrences, one unused occurrence,
version 3, restoration and the next draw. The candidate also verified the
step history.

| Check | Result |
| --- | --- |
| Locked workspace Rust tests | 132 passed in the clean rerun |
| Parallel CPU Python partition | 924 passed with up to four processes |
| Isolated serial CPU partition | 35 passed, including the 8,193-owner repair, two-checker overload, process loss, decoder replay and CPU profile capture |
| Offline AMD compilation and interpreter | 1 and 5 passed respectively. Two physical HIP tests excluded |
| Focused integration tests | 26 passed, overlapping the full suite |
| Operator and rollback | Preview, start, cancel, status, drain and rollback on separate copies passed |

Every attempt had private state, worker metrics and caches. An early
extra subset was interrupted after 163 passes when it reached the long
repair during a build. The complete serial run above was isolated.
The endurance case took 216.8 seconds and checked the [full reference
receipts](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279)
including 8,202 admissions and retirements, 16,388 checks, 16,384 reuses,
two offers, and no residual active charge, deliveries or pins.

The five-second CLI example initially reached its deadline during startup
under build load, leaving zero proposal counters absent. The example used
to index those keys unconditionally. The [revised example](quickstart.md)
reports an idle check separately. On the idle host it recorded 104 model
opportunities both before and after drain, a newer generation, no recovery
warnings and no outstanding deliveries. No training deadline changed.

## Fixed reply results

The table gives medians over six rounds with optional timers disabled.
CPU includes processing and committing replies. The last two columns
are medians of each round's per-reply p50 and p95 batch times for the
optimized build. A reply in a larger batch shares that batch's latency.
These are distinct from the completion-to-commit observations during
live work.

| Input | Reference ms CPU | Earlier Rust ms CPU | Optimized ms CPU | Optimized ms / program | Optimized s / 1,000 recipients | p50 ms | p95 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Wide | 488.00 | 272.25 | 177.43 | 177.43 | 0.177 | 10.51 | 13.39 |
| Small | 467.90 | 455.88 | 398.61 | 4.15 | 4.152 | 15.98 | 20.01 |
| Continuations | 61.58 | 56.11 | 48.94 | 6.12 | 6.118 | 6.52 | 17.33 |

The paired median CPU reductions against earlier Rust were 32.8%, 13.1%
and 12.8% respectively. The six rounds with SQL instrumentation also
favored the optimized build at the median. Small-program differences
were noisy with instrumentation. The equivalent wire totals were 336,164
bytes in 17 replies, 738,421 in 192, and 139,368 in 40. All arms had the
same work, claim order and final evidence roots on each input. These
fixed replays exclude the subprocesses and learner. They cannot settle
adoption.

## End-to-end decision

**Select the optimized Rust implementation.** All ten primary pairs
favored it. The median paired log ratio was 16.63 points, with 16.63
reference-first and 16.64 optimized-first. Both exceeded 9.99. The
order-stratified 95% bootstrap interval was [12.38, 20.73] log points.
The extension condition did not trigger. Converting the paired ratios
back to elapsed time gives a **15.32% reduction** [11.6%, 18.7%].
The equivalent improvement in work per elapsed second is about 18.1%.
The interval describes this schedule on this host.

| Primary comparison | Merged reference | Optimized Rust | Paired median change |
| --- | ---: | ---: | ---: |
| Elapsed through final save | 10.303 s | 8.803 s | −15.32% |
| Final drain within elapsed | 7.564 s | 6.103 s | −20.56% |
| Parent process CPU | 3.401 s | 2.644 s | −23.90% |
| Child process CPU | 10.616 s | 9.861 s | −6.70% |
| Combined CPU | 13.918 s | 12.503 s | −9.50% |
| Routine save | 40.4 ms | 43.0 ms | +5.87% |
| Finalization | 157.3 ms | 164.5 ms | +2.61% |
| Startup, separate | 1.198 s | 1.176 s | −5.08% |
| Restore, separate | 322.1 ms | 409.2 ms | +25.29% |
| Parent peak RSS | 307,872 KiB | 314,102 KiB | +1.98% |
| State files after restore | 48.71 MB | 41.19 MB | −15.46% |

Columns show arm medians. Compute changes within each pair before
taking the median. The parent CPU window includes training and helper
threads. Child CPU includes worker lifetimes through restore. Neither
is an exclusive coordinator clock. Parent CPU per 1,000 recipients
fell from 3.10 to 2.41 s and the corresponding combined cost from
12.68 to 11.39 s. There was no aggregate shift of CPU to children.
The absolute difference in median startup or save costs on this small,
memory-backed fixture is a poor predictor of archive-scale cost.

The measured work comprised 99 admitted and retired programs,
1,098 distinct resolved recipients, 45,716 checked pairs, 33,061 guest
calls, 3,102 checks including 2,004 reuses, 823 eligible entries and
offers, 24 sampled and applied occurrences and three updates. All 44
control and comparison runs ended on generation 88 with zero pending work,
undelivered visible results or failed workers. All had the same verdict
digest and membership root. Evidence and learning digests varied with
live arrival order in both arms. The fixed-order tests above check
exact replay separately. No long-term learning or yield improvement
is inferred from this short schedule.

The primary series recorded host load of 1.12–1.49, 114–277 host
steal ticks per arm and 0–16.33 ms of CPU throttling with a zero
median. The host did not expose CPU pressure for these attempts.
The paired controls and reversed order help with changing host load.
They cannot exclude shared resource contention.

The median rates computed within each arm were 383,646 vs 449,028
resolved recipients, 287,560 vs 336,566 new eligible entries and
offers, and 1,048 vs 1,227 model updates per hour. These are hourly
equivalents of short, fixed workloads. The receipts count occurrences
and cannot distinguish first use on their own.

### Service and learning diagnostics

In a separate optimized run with `diagnostics.py --measure --detail`,
450 replies committed in 337 batches. Estimated completion to publication
was 6.97 ms at the median and 38.02 ms at p95. The estimate subtracts
worker queue and service intervals from send to outer commit. There
were 99 fresh, 139 group and 212 check replies with 11,379 comparison
calls. The longest intervals between services, including scheduled
holds, were 322, 178 and 1,154 ms respectively. Peak pending work was
56, peak age was 528 ledger ticks and peak outstanding recipients were
2,949. No maintenance audits arrived. The separate continuation and
interrupted recovery checks cover long work.

During ten seconds from first reply, 23 of 823 offered entries reached
first use (2.79%, equivalent to 8,280 first uses per hour) and one
entry was reused. The remaining 800 had waited 8.23 s on average,
9.83 s at most. A median time to first use cannot be inferred. This
matches the [earlier plain observations](results.md#service-and-observation-cost)
on distinct uses. The decision relies on time through drain and save.
A separate `--live` check including proposal generation and fitting
admitted and retired 112 programs, resolved 2,100 recipients, made
three updates and ended with no failed workers or pending work.
Neither diagnostic entered the paired estimates.

### Cost of recovery

Restoration is the main regression. Retain cold ledger and history
verification for correctness. The measured integrated improvement
includes both saves. It does not depend on weakening recovery, omitting
a late check or dropping slow controls.

### Earlier Rust comparison

All six additional pairs favored the optimized build over `01e783ab`.
Elapsed medians were 11.092 and 9.417 s. The paired reduction was
15.91% [7.6%, 28.2%]. Order medians were 16.38 and 18.28 log points.
A 15.033 s earlier-build observation is included. Process-tree CPU
fell 11.70%. Restore medians were 428.1 and 428.6 ms and the paired
interval included zero. Removing a duplicate read demonstrably helps
a historical reader. The integrated results do **not** establish faster
training restore than earlier Rust. Different host conditions across
the two series preclude subtracting their gains.

The [44 individual arm records](phase-9-pairs.csv) are grouped by
`reference` (six reference/reference pairs), `optimized` (ten merged
reference/optimized pairs) and `prior` (six earlier Rust/optimized
pairs). Position zero ran first. Arm zero is the left side of each
comparison. Times are seconds except for throttling in microseconds.
The queue field follows the nine scheduled releases. The common input
schedule and verdict hashes are
`47581328197cf89c0e87a9d02ecab3a6dcdda45e48d49fd15f4108f8fc4963a7`
and `07717af34f37f899785d4cb96513cd2905bd59f92a80bc527aa9b56e6cc11573`.

### Build identity

All installed wheels used Python 3.12.14 and guest SHA-256
`df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
The optimized implementation used normal release settings throughout
the integrated comparisons.

| Installed wheel | SHA-256 |
| --- | --- |
| Merged `8560932b` | `b70ca12462ede1aa64e6bcf9b226d490f5420ef009df09c4c0da7e18b6ff9433` |
| Earlier Rust `01e783ab` | `ab9edecc4b2d11b5a8eb4479ca31f33662c865d7e19c07f4f46b5c8f803fdfa7` |
| Optimized `f44ce759` | `586de535b14df3e6041dc1de94b8c2608015101e0c1f1459f00fabd9f6d0d22a` |
| Single codegen unit `01e783ab` | `0b79af3b2325fd3034dce7b74f15251cfac7e217d6fc8e01ee707a99c4c036c8` |
| ThinLTO `01e783ab` | `623d391e2d2e16192a5dd65e2095ed69361ff46c93a96ef14c11d672e66c5323` |

## Compiler and allocator

The [replay records](phase-9-replay.csv) contain 108 component windows
and 96 build windows. Each entry records the process position, case,
instrumentation, timings in nanoseconds, transfer bytes, work and
root digest. Empty SQL timing cells mean collection was off.

| Earlier Rust variant | Wide ms CPU | Small ms CPU | Continuations ms CPU | Native extension bytes |
| --- | ---: | ---: | ---: | ---: |
| Release | 267.80 | 469.96 | 60.52 | 26,493,792 |
| Single codegen unit | 271.50 | 455.64 | 56.09 | 25,449,192 |
| ThinLTO | 274.13 | 466.27 | 57.35 | 26,492,616 |
| jemalloc preload | 301.60 | 459.65 | 56.58 | 26,493,792 |

Keep the standard release profile and system allocator. No variant
reduced the median in all three cases. The smaller extension with one
codegen unit has mixed runtime results. ThinLTO adds work across the
dependency graph. The jemalloc experiment changes allocation for
Python, PyTorch and SQLite too, and would introduce a platform-specific
runtime requirement. None warrants an integrated retest on this evidence.

Observed wheel build, install and smoke times were 3m58 for the
optimized standard release, 8m37 for the one-unit build and 17m48
for ThinLTO. The first two used existing dependency outputs, ThinLTO
started with a new target, and the builds overlapped validation.
These are resource costs of this investigation. They cannot establish
a controlled build-time ratio.

## Remaining hardware question

CPU validation settles the local selection. No HIP run was made.
A GPU optimizer submits work asynchronously. Before committing usage
the learner records an event on its PyTorch stream and waits for it.
The CPU timings cannot show how much CPU/GPU overlap that costs, or
how the coordinator competes for memory bandwidth with a busy GPU.

When the archive rebuild is finished and a stopped save is available,
one short [system profile](../../README.md#profiling-a-stopped-run)
on a private copy can show the magnitude of the wait. Use a fresh
output directory.

```bash
python3 scripts/profile-hip.py --mode system --ordinary-timing summary \
  --warmup-seconds 120 --system-seconds 600 \
  --output "$HOME/oeis-profile-coordinator"
```

Allow for additional setup, settling, save and recovery time. Inspect
`optimizer_completion`, model update rate, slow checks, oldest work,
unserved offers, CPU and GPU activity together. The wait includes any
earlier unfinished work on that stream. A short window can miss rare
saves. It can identify a bottleneck but cannot establish a paired HIP
speedup. Compare matched builds only if those observations would
change the decision.
