# Discovery trials before workstation screening

[Task ledger](tasks.md) · [Acceptance rules](contracts/trials.md) · [Source measurements and IDs](../006-profile-whole-system/refresh-measurements.md)

## Frozen controls and ownership

The untouched build is `f44cd6b86818a9b5d16122113c5531be424a2a7a`.
There is no runtime diff through `f0b6b5d1`. Follow the [focused commands](quickstart.md#existing-cpu-controls).
The Linux CPU baseline used Python 3.12.14, torch 2.15.0+cpu, Z3 5.4.1.0,
rustc 1.100.1, release PyO3, wasm32-unknown-unknown, one OMP, BLAS and MKL
thread. Guest SHA-256 starts with `df862c3868eb`, extension with `a3e38c32666c`.
Builds, local timing samples, archive contents and copies stay outside Git.

For local cost screens freeze three alternating pairs, equal work and one
numerical thread. Use the [paired guards](contracts/trials.md#timing-and-claims).
A short or noisy run can reject, never qualify an unobserved tail. The
comparison owner keeps fixtures and reusable checks, removes one-use probes
and rejected variants, and lists surviving variants here for the post-screen
audit. Check K with B even on a local tie because fewer CPU cycles in both
could relieve shared-device pressure. Check G with F because upload and
projection can move costs within an update. Keep the simpler eligible option
on a tie. No solver, routing, numeric or default change is authorized.

## Python compatibility inventory

| Boundary and existing defaults | Oracle and failure coverage |
|---|---|
| Installed run, status, list, benchmark, score-model, restore-evidence, export/replay-rewrite-failures and build-catalog. The managed launcher selects catalog, run, history, image and render device. | Installed guest, CLI, status, catalog, launcher and workstation smoke suites. Validate arguments, errors, signals, lock and selected revision. |
| Run.batch, bounded queues, fast refill, check priority, optional fairness, custom handlers, cursor, pending audits, reservations, probes, callbacks, growth and retirement | Dispatch, cross-target, autoscale, worker interruption and recovery tests. Match startup decisions and fixed overrides, preserve pending jobs on stop. |
| Live progress, stdout and optional progress JSONL, terminal and saved reports, settings history, archive lineage, attribution, writer and comparison counters | Progress monitor, status, recovery, benchmark, training snapshot and rewrite tests. Distinguish write failure, reset and unavailable fields. Preserve format 6 and older evidence. |
| OEIS_PHASE_TIMING unset, summary or 1, OEIS_HANDOFF_METRICS, automatic sizing until settled, optional OEIS_RECOVERY_PROGRESS and OEIS_PROFILE_TRACEBACK | Handoffs, service windows, GC, pressure, queue, cache and timeout counters. Profile accounting, collection, recovery and offline reduction tests. |
| OEIS_TIMING_MARKERS, OEIS_ROCTX_WINDOW, py-spy, perf, Kineto and ROCm collectors, optional tools, process birth and native attribution | Profile device and trace suites. Test marker boundaries, teardown and missing sensors. Never impute zero or attribute a native thread to a Python frame. |
| OEIS_CODE_REVISION and OEIS_IMAGE_DIGEST, CPU fallback, model and writer replay, historical 005 and 006 archives | Installed wheel, validate-005, writer replay and profile review. Keep validation tooling out of ordinary imports and production settings. |

## Priorities and disposition register

The [006 register](../006-profile-whole-system/refresh.md#revised-action-register)
gives per-row pass IDs and the individual bounds at 25% lower phase cost.
These bounds overlap. Ratings below are effort, risk and uncertainty.

| Group | Evidence and competing cost | Ratings | Smallest decision |
|---|---|---|---|
| A | 122/124 position pairs, simultaneous queueing | M/L/H | Bracket identical device work under independent compute and copy loads |
| K | Direct and cross comparison over 93% in diagnostic, exposure open | H/H/M | Time entire admission with fresh arenas and validated reuse, require both tails |
| B | Drain and handlers, ≤77.52 and ≤69.40 s separately | H/H/M | Compare native supervision, Python changes and K+B through collection |
| D | 47.9% novelty in sampled release, ≤83.29 s for release | M/H/M | Recheck ordered page cost against 25% exposure |
| L | 189 solver timeouts, binding and queue effects unknown | H/H/H | Separate all requests from assignments, preserve Z3 without agreement |
| C | Four full collections, ≤25.14 s owner exposure | M/M/M | Natural cycles and live graph inventory, keep GC |
| F | 48.94% useful targets, backward ≤78.00 s | H/H/H | Exact update and optimizer before synchronized timings |
| G | Upload overlaps GC, chunk ≤36.33 s | M/M/M | Lifetime and pack-through-consumption cost with F |
| I | Catalog ≤19.86 s, unbounded parallel SQL exposure | M/H/H | Compare misses, hit validation and maintenance under contention |
| H | One G8 publication, ≤25.56 s | H/H/M | Whole save and restart with dirty and shared parents |
| E | Sampling ≤255.15 s, potentially host-bound | H/H/H | Retain writer pending specific evidence and all 005 gates |
| J | Native decode failed, actual memory traffic missing | L/L/M | Keep attribution open unless a targeted observation could change a decision |
| M | Different settled counts across profiles | L/L/H | Keep auto growth, test fixed split only on repeatable interference |

The untouched focused suites passed 22 Rust and 306 Python cases.

## Reproduction of the two controls

Running the offline reader with Python -S on the two original archives
verified the [published manifest hashes](../006-profile-whole-system/refresh.md#evidence-quality)
and source checks. B yielded 935.56 submissions/s over 3,902.727 active s
and 984.13 between pauses at 2/12/14. R yielded 924.04 over 3,903.075 s
and 967.33 between pauses at 2/12/12. These are independent windows with
different capacity. Neither ordering identifies the impact of two check workers.
At R's work level a 25% gain needs 780.6 fewer seconds. Sampling alone even
at half cost covers only 510 s. Service spans slots, waits overlap service,
and observer windows have different clocks. Summing those potential savings
would double count time. With traffic, launch and native site attribution
withheld, the balances and direct bursts still support A, K and B.
There is no measured bandwidth ceiling. Compare synchronized time to bracketed
idle controls, never use utilization as the fraction of removable wall time.

Use the three half-open congestion ranges in trial_replay on the same
catalog, the adjacent ranges as controls and oversampled bursts separately.
Reproduce the 64/32 batches, eight-entry pages, 30 s fit and 100% comparison
rate. Neither compact ZIP contains the required contiguous fitting attempts.
Keep all raw replays and ordered terms private.

### K and I · controlled admission

A signed 120-position identity with a bound add-zero rewrite, one direct
source and eight recipients, cleared the exposure condition. In the
diagnostic, comparison used 0.274 direct and 2.078 cross seconds in 2.590 s
over 208 fresh calls. Reusing indexed answers gave 0.092 comparison seconds
for the same count. Index locality can dominate the decision.

The paired screen used 192 calls per arm after eight warm-ups, clearing
indexed answers on each fresh call. Every changed pair executed all 120
positions or reported exact reuse. K resolves imports in the module's order
and prepares an immutable comparison key. No Store or guest state is reused.

| Order | Fresh R / K seconds | Warm store R / K seconds |
|---|---|---|
| R K | 2.506 / 2.012 | .279 / .332 |
| K R | 2.217 / 2.046 | .271 / .273 |
| R K | 2.389 / 2.190 | .283 / .287 |

Median fresh reduction was about 8.3%, below 12.1% reference spread.
No warm improvement. These short local arms cannot clear a route-tail guard.
Keep full checking, indexed hits and durable validation. Test K under mixed
pressure before deciding. A cheaper fresh evaluation alone cannot justify
a production setting change.

### B and M · supervisor screen

One Rust thread polls the isolated child sockets. A request number is local
to one stream and incarnation. Only the owner dispatches, collects replies
and changes Python state. The existing worker handler, service observations,
failure callbacks, scaling policy, report and save paths remain the oracle.
The new private transport is a candidate only. Keep Python as the default.
The native child process uses Linux pidfds for selector and shutdown tests.

The owner screen used a 1/2/2 split, six interleaved stages, a fixed echo
handler and warm processes. The table gives process CPU in microseconds
per completed job including transport threads. The smaller control
checked an empty queue before attempting a nonblocking read.

| Load and work per arm | Python | Empty check | Native |
|---|---|---|---|
| Sparse 600 | 149.5, 135.2, 134.1 | 134.4, 135.1, 116.2 | 89.0, 94.9, 94.3 |
| Bursts 725 | 215.4, 169.3, 217.9 | 249.6, 141.3, 167.3 | 54.3, 45.5, 52.8 |
| Sustained 2425 | 205.8, 189.9, 181.4 | 207.2, 219.7, 211.4 | 37.8, 51.2, 59.3 |

Sparse fast p99 arrival through owner was 586 versus 591 µs. In the
saturated case direct and cross p99 went from 10.2/18.6 to 4.9/11.0 ms.
These tails include queueing and do not establish the refill guard.
Decline empty checks on the saturation evidence. Combining metric and
terminal payloads would lose an already emitted metric on interrupted
terminal delivery. Preserve their independent framing. Keep the
automatic startup policy, deadlines and recovery limits fixed.

The echo results above screened the first supervisor. Replaying all 26
processes exposed a difference in detailed handoff accounting. Rust selected
an entire round before the first assignment was observed. The other slots
could disappear from the eligible set too early. Now the diagnostic view
exposes the same prefix at every assignment as the reference. On a failed
send the owner now separates definitely unsent work from uncertain delivery.
It restores the former in order and reconciles the latter on retirement. Both regression cases failed before the correction.
Repeat the performance comparison on the corrected pins below. Do not
extrapolate the echo timings to production.

### D, I · proposal and reuse decisions

For 100 warm pages with a stub sink, the diagnostic measured 68.68 ms
of proposal CPU in novelty, 18.39 in draws, 12.84 in submission, 1.09 in
edits and 0.25 in dispatch. Pure normalization in Rust can return the
original fast-path flag with the canonical form before applying history
in order. The prototype is in `1baf0e3a`. Times for 100 pages in ms
were 152.06 / 385.40, 137.12 / 130.68 and 172.04 / 76.21 in alternating
order, reference first in each cell. The median paired reduction of 4.7%
misses the 23.0% spread. Drop the page change. It enables no required
worker change. Retain ownership of history, eviction, source faults and
the visible-only decision order.

A release-build FIFO probe used 50,000 requests, 4,096 entries, 1 MiB and
one expensive request in ten. Medians in ms follow. This is controlled
cache traffic, with synthetic work on misses.

| Workload | Insert all | Expensive only | Bypass |
|---|---:|---:|---:|
| No reuse | 125.09 | 86.17 | 78.56 |
| Repeated expensive work | 60.04 | 7.68 | 84.13 |
| Hits on repeated work | 4,640 | 4,980 | 0 |
| Evictions on repeated work | 42,944 | 0 | 0 |

Selection here effectively knows the cost class. Production lacks that
oracle and pays validation plus maintenance. Preserve transient reuse and
the independent durable evidence rules. Use K to measure prepared keys.
On a separate fixture, eight-row versus 64-row reads returned the
same 1,024 ordered prompts. Cold and warm thread times were 71.51 and
16.30 ms for eight, 68.90 and 13.35 ms for 64. Grouped reads already
exist. Changing the release boundary would require new replay evidence.
Forcing preparation versus keeping prepared features gave 10.87 / 9.39,
11.01 / 9.14 and 9.74 / 8.73 ms of thread time through the CPU encoder
for 32 repeated rows, 150 calls per arm. Outputs matched exactly.
These are diagnostic cost checks during validation. Keep the existing
prepared features, catalog order, read-ahead and failure handling.

### C, H · state, collection and save

On 8,192 parents with aliases across 20 lookup keys apiece, full packing
took 140.94 ms. Checking byte identity before reusing compressed blocks
of 512 took 173.17 ms at zero dirty blocks, 151.87 at one, 148.55 at eight
and 184.40 at all 16, retaining another 2,619,236 bytes for verification.
Drop reuse. Verifying unchanged inputs alone cost more than rebuilding.
The reader, tie identity, probes and publication order stay unchanged.

On 16 allocation cycles, eight natural full collections cost 239.96 ms
for the reference graph versus 183.81 ms for a serialized parent
representation. Peak process RSS reached 53,184 then 55,936 KiB.
This misses the half-pause target before reconstructing lookups.
Keep cyclic collection. A 4,096-row SQLite control took 5.94 ms for
point reads versus 2.65 ms in groups of 128. This isolates query cost.
It cannot establish a 20 s publication saving, validate staged winners
or remove the audit work. Keep the existing precedence and recovery
rules. No large-save or workstation GC improvement is claimed. The
snapshot, old-save continuation, interruption and publication tests
remain the controls. These overlapping bounds receive no speed credit.

### F, G, E · training and writer

The projection prototype evaluated valid positions then scattered before
the original loss. Valid logits and loss (3.509286642) matched on mixed
lengths but two gradients and one updated parameter differed. Reject F
and F+G immediately. There is no precision exception. Keep the original
reductions, writer and sampling policy. No new writer evidence triggers
the independent 005 evaluation.

G makes Rust feature buffers writable so a CPU tensor can own a view
without an extra Python copy. It retains the ordinary copy for immutable
inputs and the original device transfer. There is no pooled storage,
asynchronous reuse, unified-memory assumption or device-specific kernel.

| Pair | Packing through CPU upload, µs R / G | Update with preloaded input, ms R / G |
|---|---|---|
| R G | 57.20 / 49.85 | 41.45 / 66.97 |
| G R | 55.50 / 51.00 | 47.73 / 47.67 |
| R G | 60.90 / 50.22 | 40.44 / 46.26 |

The first column used 1,600 repetitions at 32 rows. Median paired saving
12.9% exceeds the 9.4% reference spread. The second used 15 optimizer
steps and shows no gain. It excludes repacking. Check transfer through
encoder consumption and complete synchronized updates before retaining G.
Repeated-row, variable-width and signed examples, pending 8→16→32 draws,
restored RNG, gradients and optimizer checks cover continuation locally.
The original D/G build passed 74 tests with two skips. The workstation
input comparison removes D entirely.

### L · fitting and selection

The incumbent probe sampled 39 warmed requests per family. Times are
median µs inside a local diagnostic build. Columns have different
boundaries from process and queue latency.

| Family | Symbolic | Affine | Residues | Z3 setup | Check | Extract |
|---|---:|---:|---:|---:|---:|---:|
| Linear | 7.04 | 1.50 | .05 | 825.98 | 3,556.20 | 67.72 |
| Square | 5.13 | .09 | 1.63 | 732.55 | 9,126.90 | 67.08 |
| Negative square | 5.34 | .10 | 1.60 | 0 | 0 | 0 |
| Product | 1.54 | .04 | 1.09 | 709.17 | 4,741.33 | 82.84 |

Engine setup and checking dominate these easy cases. A scratch Rust
build tried a two-parameter extended-GCD solution with at most 20 rows,
30-bit operands and 48 iterations. A separate exact single-slot square
rule used integer square root, at most 64 nodes and 62-bit operands.
Validate against every selected position. A miss falls through to the
original solver, with the existing started-fit deadline. The fixtures
cover the 23/25-node boundary, signs, repeated or unused slots, large
integers and exhaustion. No general-engine chain or new budget.

The [solver survey](research.md#rust-solver-survey) led to one isolated
comparison via the cvc5 0.6.1 Rust binding and native 1.4.0 library on
Linux x86-64. The exact integer DAG and affine rows used QF_NIA and
QF_LIA. The exploratory ceilings were 1,000,000 cvc5 resource units
and 30 s per call. Resource units are engine-specific. A local cached
build needed headers, libclang and a roughly 33 MiB shared library.
The binding's BSD-3-Clause terms do not settle distribution of every
optional linked dependency. Packaging, license review, reproducible
offline availability and equivalent limits on other hosts remain open
before any inclusion. OxiZ lacks the established limiting and extraction
evidence for a second implementation. No trial dependency enters Cargo,
the wheel or the workstation images.

Each development group contained 210 generated requests from seven
families, 30 each. Each path returned 150 fits and 60 inconsistencies.
Every fit was checked by validation and execution of the frozen WASM.
The early path reduced assignments from 180 to 30. Raw group times
in ms were 1,074 / 933 / 887 for the incumbent, 253 / 360 / 135 before
dispatch, 323 / 201 / 219 inside the solver and 5,031 / 1,828 / 1,137
for cvc5. These used changing inputs during concurrent validation.
They are development observations only.

| Real 1/1/1 workers, 100 requests | Assignments | Two outstanding, s | Burst, s | Burst fast / solver near-p99, ms |
|---|---:|---:|---:|---:|
| Incumbent | 80 | .535 | .401 | 13.56 / 383.97 |
| Before dispatch | 20 | .419 | .173 | 32.31 / 136.45 |
| Inside solver | 80 | .391 | .267 | 38.68 / 226.04 |
| cvc5 | 80 | .746 | .637 | 27.70 / 601.54 |

All four returned 80 verified fits. Counts are too small to compare
solver tails. The early rule worsened burst fast latency. Binding choice
also matters. For 2x + 4y = 6 the incumbent selected (1, 1) while the
rule selected (3, 0). For a square equal to one, cvc5 selected −1
instead of +1. Both differences can affect later programs. A change in
assignment eligibility also changes the capacity and novelty comparison.

**Decision for T126 and T129–T135.** Retain Z3 and existing routing.
No agreement on a frozen challenger pilot, population, paired confidence
rule, margins or budgets has been recorded. Do not score held-out data.
There is no eligible behavior change to carry into a matched downstream
selection run. The tests exercise that refusal and the paired decision
rule. The private capture retains request and original assignment IDs,
parents, position, outcome, retries and skips. Actual engine calls remain
unknown where caching or presolve can end an assignment. Do not equate
them with assignments. Neither alternative is selected for T141.
Reconsider a pilot only with sufficient disjoint cases and explicit
agreement. No extra solver-time study or worker setting is authorized.

## Phase 8 correctness and review

The 28 convergence findings at `db6ac8cd` were actionable. The earlier
performance observations above explain which ideas to investigate. Repeat
the K, B, KB, input, pressure and triggered allocation comparisons with
the new pins. No earlier arm or timing is evidence for these builds.

**Maintainer decision for T162.** Both caches could return another
archived prompt's values for the same entry and revision. Commit
`502894ce` keys them by the exact ordered signed pairs as well. The
fixture exercised both orders, duplicate prompts, warm caches, a model
update and a restart. Identical prompts still reuse the entry. For 20
pairs, constructing and hashing the key took 0.74 µs for tuples and
1.15 µs for lists on this CPU, best of five 100,000-iteration loops.
Archives and model formats are unchanged. Training or search that saw
the alias can diverge. This branch and all four candidates include the
correction. The R pin retains the old behavior. A changed result blocks
the paired claim even if the correction explains it. Review the correction
independently under FR-012 before adoption. Keep the existing deployed
build and save as the rollback point. Reverting a cache key cannot undo
later optimizer steps.

**Workers.** Native ownership now extends from queued handles through
collection or ordered requeue. A deterministic external event stream
checks the Python and Rust owners including callbacks, probes, fairness,
reservations, growth, failure and restart. Separate real-child tests
cover a stalled 1 MiB introduction, a queued 40 ms budget, held-open
sockets, malformed and partial frames, tiny positive timeouts, large
limits and buffered completions near cutoff. The dispatch or prior
completion starts the transport wall. Only a started fit gets the fit
clock. Diagnostic collection distinguishes nominal expiry from observed
cutoff. Exact kernel-buffer availability remains unknown.

**T188 decision.** A readiness filter removed unnecessary socket reads.
Three alternating release pairs used 2,880 completions per arm. The table
gives medians, including the poller in owner CPU. At 26 workers the p99
refill regression failed the guard. The revised B build retains the full
scan. The measurement helper remains available for repeat comparisons.

| Split | Reads, full → filtered | CPU µs/job | Refill p99 ms |
|---|---|---|---|
| 1/2/2 | 10,483 → 3,604 | 143.15 → 125.72 | 5.28 → 3.90 |
| 2/12/12 | 18,212 → 3,178 | 201.25 → 192.92 | 13.03 → 15.09 |

**Fitting.** In a controlled five-request fixture with real worker
processes, the incumbent and a first pass inside the solver lane each
assigned four requests and skipped one at capacity. Early placement
assigned two with no skip. All three included one linked subset retry.
The exercise measures failed first passes, fallback, replacement and
reopen with a common two-second fixture limit. It illustrates selection
effects only. Actual dispatches on the capture are observed separately
from submissions. Internal engine calls remain unknown where unobservable.
Fixture scoring now executes the reported bindings independently, keeps
connected clusters together across strata and reports stress separately.
An unresolved contradiction or sensitivity to the most expensive cluster
prevents a positive decision. No nonfixture scores or routing change.

## Phase 9 review and decisions

The 25 items from `7d360e72` led to code, evidence or reporting changes.
No finding was dismissed in full. Three details affect interpretation.

- **T212.** The duplicate reads were real. Reuse the checked generation
  within one private guest and keep opening, private copy, guest and
  closing verification independent. The operator decision in phase 10
  supersedes the requested time-based refusal. A slow run stays visible
  until it finishes or the operator stops it.
- **T197–198 and T207.** A restored page counter can have a legitimate
  starting offset. Verify the offset and subsequent deltas against
  live reports, stage traffic and actual publication intervals. Count
  starvation from eligible requests passed over by the assignment policy.
  A long service after assignment still counts toward the latency guards.
  Require overlap in successive direct bursts and unfinished cross work
  across the boundary. A delayed owner receipt cannot prove overlap.
- **T201 and T203.** Compare KB with R, K and B. Test a slower KB as
  a prerequisite for inputs or allocationKB. Estimate the whole gain
  through the two measured ratios, using the spread of both controls
  and the variation of the repeated KB cost. Require equal work and
  pair order, both timing modes and a win over the simpler alternatives.
  Keep the [direct qualification requirement](contracts/trials.md#timing-and-claims).
  Whole-bundle measurements cannot isolate the prompt fix. Its behavioral
  decision and rollback remain separate under T162.

**Worker recovery and measurements.** Encoding failure before delivery
restores the selected jobs and fairness counter. Uncertain delivery retires
that incarnation after draining complete replies. Replacement failure keeps
the completed prefix, the started failure, untouched siblings and peer
indices. Both managers continued the same controlled event schedule after a
format-6 restart, including pending probes, reservations, callback order,
fresh submissions, optimizer state, random streams and once-only credit.
A new test also rejects duplicated or reordered events. Opt-in diagnostics
track actual wakes, coalescing and the entire send interval including
backpressure. Each pass retains its own failures and replacement counts.
Subtract warm-up frame counters before reporting the diagnostic pass.

B measures the owner's thread CPU during dispatch and collection plus
the relay threads or native supervisor. Total process CPU is reported
separately. Missing per-thread evidence withholds the worker CPU claim.
No study sampler runs during ordinary training.

**T213 local scheduling costs.** Medians across five alternating old and
new runs on one pinned CPU, 14,000 cycles per case with 12 seats. Values
are p50 / p95 coordinator CPU nanoseconds. These measure selection,
assignment and length queries in isolation.

| Active handles | Refill before | Refill after | Length checks before | Length checks after | Peak temporary Python bytes for lengths |
|---|---|---|---|---|---|
| 1 | 2,245 / 2,563 | 1,927 / 2,172 | 2,465 / 2,747 | 1,775 / 1,976 | 56 → 48 |
| 96 | 9,632 / 12,039 | 8,176 / 9,756 | 3,492 / 4,120 | 1,850 / 2,204 | 112 → 48 |

Keep direct active lengths and nonmutating selection. Assignment drains
the queue once. Crossings stayed at 12 for lengths and 2 or 13 for
refill. Temporary byte counts cover the Python side only. The screen
still has to establish the net effect with real traffic.

**Fitting.** Bind each transition to ordered signed terms, revision, entry,
structure, cursor and valid subset. Allow one proper subset retry,
including a solver-only retry. Preserve physical replacement dispatches
in order. The controlled CPU scenario drove the real owner at backlog
depths 96, 97, 97 and 95 with 96 background requests, a started timeout,
an untouched sibling and a save and reopen. For current routing, first
pass inside the solver, and early first pass, respectively, there were
8 / 8 / 7 distinct solver assignments, 10 / 10 / 9 physical dispatches,
1 / 1 / 0 skips and 6 / 6 / 7 verified subset fits. The early fixture
also paid for 102 misses. The controlled handler tests accounting and
capacity decisions. It supplies no population-level solver ranking.
Engine calls remain unknown where unobservable. Keep routing, work
limits and nonfixture scoring policy unchanged.

## Frozen workstation screen

Use the [single command](quickstart.md#screen-finalists-together) on the
reviewed checkout. The controller selects five immutable ancestors. Each
is built from its own tree with the same Dockerfile and dependency pins.
Keep the Git history intact through the screen. A source-only download
cannot reproduce the alternatives.

| Name | Commit | Change under test |
|---|---|---|
| R | `f44cd6b86818a9b5d16122113c5531be424a2a7a` | Untouched execution and Python workers |
| K | `05b45dd88c880af50d4eaca4d79ccc706895390a` | Pre-resolved imports and prepared comparison keys |
| B | `39c99e8c0455a0944ce3adfa0df54b2f307197d4` | Native queue, isolated processes, socket transport and watchdog |
| KB | `78943070b97c7b945b65babf021a2fa9b2e3c524` | Both changes |
| inputs | `d3e4a67a6e8e0c5456398248e5959e0fae8917a6` | KB plus G |

All four candidates also include the T162 prompt-key fix, worker
recovery and associated handoff accounting. Keep the unchanged R control and report whole-bundle effects.
A correction-only image would add an extra set of repeated comparisons
without settling adoption of the correction. The prompt alias test
below isolates that decision. The additional native supervisor dependency
is declared in the B, KB and inputs build recipes.

- **A, J and M.** Repeat the full and singleton reference draws, input
  preparation through encoder consumption and full optimizer steps.
  Synchronize block boundaries and record host issue separately.
  Bracket host compute and 64 MiB copies by two idle observations in
  each order, three repeats. Use the slower idle endpoint. Require a
  median slowdown above 5%, idle variation and median absolute deviation
  in both orders, positive achieved pressure and idle ratios at most
  1.15. Only then run both 2/12/12 versus 2/12/14 contrasts, on R and
  on KB. Leave automatic sizing unchanged. Clocks and available power
  support interpretation. Pressure does not identify actual DRAM traffic.
  There is no decision requiring another general profiler or native trace.
- **K, B and KB.** Compare each with its own contemporary R. Use 1,936
  jobs per pass. Take 968 consecutive jobs from each of two 320-page
  regions starting near usable positions 22,000 and 155,000. Use alternating 48 and 128 job waves
  with a full or singleton draw and one optimizer update per wave.
  Keep 64 other jobs exclusively for warm-up. Respect reservation limits,
  retain work across waves and observe in-flight depths and deferrals.
  Refresh encoder memory at each model version inside timing. Reset model and RNG
  between passes. Compare completions, verification callbacks, failures,
  writer state, parameters and optimizer by digest in summary, off and
  diagnostic modes. The mixed replay controls queue pressure. It does
  not recreate a full catalog traversal or independent learning policy.
- **Route checks.** A short ordinary stream can contain very few direct
  admissions. From the unused suffix of the same 640-page capture, take
  the first up to 160 attempts on each route regardless of outcome.
  Run sparse then burst schedules outside ordinary timing. Preserve
  within-route order, the eight-job cross limit and reserved slots.
  Compare arrival, service, wait and continuous eligibility to refill.
  Repeated warm jobs remain separate from first-use work. Keep each
  distribution separate and start both loads with independent copies of
  the same cache. Match every changed pair by attempt and independently
  repeat comparison and qualification outside the measured clock.
  An arm needs 100 observations for a tail.
  A missing or sparse route, including an absent stateful load, stays
  uncertain. Do not transfer a tail pass across loads.
- **G.** Compare KB to inputs with identical execution, writer and worker
  settings. Isolate 16 input blocks and four complete updates. Seek 10%
  savings through consumption, unchanged exact training and no adverse
  effect in mixed work. A loss here ends the input trial.
- **Other groups.** No projection, proposal, save, GC, extra cache,
  solver alternative, held-out evaluation or writer variant qualifies
  for workstation expense. The private capture is shared by all arms.

Each contrast uses reference-first, candidate-first, reference-first.
Use the [timing rules](contracts/trials.md#timing-and-claims). Require
positive evidence above both 3% and reference spread, comparable work
and no new failure or lost progress. Check the 5% direct-wait guard and
no-regression p99 limits per route. Missing controls, inconsistent results
across timing modes or a failed correctness guard withhold the claim.
Seek at least 10% less coordinator CPU per job for B. Credit a prerequisite
only if its combination also beats the best simpler safe path beyond
variation. No result authorizes deployment.

### Operator-monitored screen

The initial attempt on the phase 8 controller stopped during estimation.
The offline reader verified archive
`71f265b80c98c1b88833af36b0f17a047a6fcdd836e3f23bfe4181dba20ad88d`.
There were zero attempts and zero measured rows. The host log identifies
the combined copy and verification estimate check. The fixed schedule
fit its ceiling. The available record cannot distinguish the two size
checks or establish actual workstation copy speed.

At the maintainer's request, schedule version 3 kept the five build
roles, work, paired order and conditional allocation trigger. Phase 9
then updated the four candidate revisions and evidence checks. The ordinary schedule
has 26 runs and the conditional schedule has 38, before manual resumes.
Elapsed time, logical copy size, scratch use and the number of operator
interruptions do not disqualify a run. Monitor progress and storage as
described in the [quickstart](quickstart.md#monitoring-the-screen).
The previous pending directory can be reused. Never mix sealed attempts
from different controllers.

The learner's execution and solver deadlines still apply. The separate
restart check measures time to new work without a wall cutoff. It requires
both a new submission and a completed job from the verified publication.
A measured crash or failed guard remains on record. No workstation
comparison or adoption decision has been made.

## CPU validation record

### Phase 9 verification on the operator-monitored controller

The clean single-branch checkout of
`0bdea9cd18c8f2e9fd86f1f62e8520093350b18f` resolved all five ancestors.
The controller and reader digest is
`6eb995af4c759cfdbdd69c0a8ab3da7cc3bc60643b16fbae2f1cfdf9676ffcb7`.
Documentation is outside this digest. The actual checkout revision
is also sealed when collection begins.

- All 979 non-HIP Python cases passed across the local runs, including
  265 Spec 007 tests in the clean checkout. The main CPU environment
  skipped five optional cases. They passed in the Triton environment
  using offline AMD compilation and four interpreter tests. One profiler
  resume test correctly refused a change of Git revision during the
  broader run. It passed with the revision held fixed in the clean clone.
- All 87 locked Rust workspace tests passed. The touched Rust files pass
  Rust 2021 formatting. The full workspace formatting check still reports
  differences in 23 untouched files. Changed Python files passed Ruff
  E9 and F checks. The HIP-only compaction test remains outside CPU coverage.
- Built all five release extensions on CPU. Probed the installed
  learner, runtime, dependencies and solver with simulated HIP device
  and image identities. Equal prompts matched fresh features throughout.
  Changing signed terms for the same entry reproduced stale features
  on R. All four candidates matched fresh features on those prompts.
- A 40-page CPU capture yielded 1,887 jobs. With a 1/2/2 split, all five
  builds completed 352 jobs across four waves after 64 warm-up jobs.
  Each produced 2,064 tokens and the same replay signature
  `547d2d843be354c7823054e3f63764e4bb4a69b63ae0810af73d699c593a220a`.
  All passes had zero errors, replacements and pending jobs. Both
  admission loads reconciled 160 direct and 86 cross attempts. The
  mixed stream had six direct, ten cross and zero stateful jobs.
  Overlap was observed, but the small counts cannot support tail claims.
  The reference pressure panel passed unit and work validation on CPU.
- Compared actual legal masks, probabilities, ordered draws, model versions,
  post-draw generator states and the next unseeded draw through updates
  and restore. All five builds agreed. The full and partial panels
  reached a single survivor. The named tail panel ended at four rows.
  Injected probability and RNG differences with identical programs were
  detected. Detailed cases remain private on the host.
- A fresh CPU rehearsal reused all 18 receipts unchanged on resume.
  Standard-library review reconstructed the archive. The grouped screen
  was rehearsed with synthetic measured costs, a real stopped CPU fixture,
  a pending manifest and a simulated 725 GiB cache. Two interruptions of
  the same pair produced 42 calls for 38 scheduled runs. Both panels
  ran once. A further resume made zero calls. The 258,929-byte example
  archive passed offline reconstruction. The actual HIP archive must
  still meet the 30 MiB upload limit.
- With synthetic costs of 100 for R, 104 for KB and 85 for inputs, the
  reader reported an 18.27% marginal gain and 15% estimated whole gain.
  A simpler path at 84 or 85 blocked the combined claim. A diagnostic-only
  replacement withheld the affected contrast and its dependents.
  A confirmed source change required fresh output. An interrupted
  closing check could resume. Measured failures remained on record.

### Phase 10 verification before the phase 9 refresh

The operator-monitored controller at `c5c51466ff21518330252eb1740a78aad3ee61cc`
resolved the earlier five builds before the phase 9 revisions above.
Its historical schedule and reader digest was
`064898c04d5b45dd90b24a01531f0997c64fab17606604a035dd7e81218fe690`.
The validation record itself is outside that digest.

- All 181 affected CPU tests passed, including the shared Spec 005 launcher
  tests. The 103 Spec 007 cases also passed from a clean single-branch
  checkout with the local CPU extension. A CPU rehearsal and resume reused
  all 18 receipt hashes. Offline review ran with only the standard library.
- The tests exercise a 26-run screen with simulated day-long stages, a
  busy device, more than 10,000 polls before a page release, copy failure,
  invalid attempt histories and a manual interrupt. A separate live child
  process produced a 30-second heartbeat. SIGINT reaped the child and left
  a readable interruption receipt.
- A simulation started from a copy of the pending workstation directory's
  manifest, log and failure archive. A synthetic 725 GiB inventory tested
  the old estimate path without allocating that storage. Two interruptions
  of the same candidate repeated its pair twice. All 38 selected runs
  completed in 42 calls. Each panel ran once. Another resume ran no new
  work and the offline reader verified the resulting archive.

These exercises do not measure actual disk capacity, copying speed or HIP
performance. The screen remains open at T139.

### Phase 8 verification

Controller `038dc357854165e12652b7802f93a2af0703268d` resolved the
five ancestors from a clean single-branch checkout. The shared schedule
binds the reader, guest, host, launcher and publication helper to digest
`eeddf0f953898c2f78cd834db63be34a08838689ad2be2d6b271cf9208d28367`.
Keep this history through collection. K was rebuilt with its matching
Cargo lock. The screen verifies the installed revision and HIP device,
the pool split, the read-only catalog, history and the activated generation,
run, weights and version. An ordinary recovery fallback remains available
outside the trial. The trial refuses a different generation.

- `cargo test --locked --workspace` passed 87 tests. All touched Rust
  files pass the workspace edition's formatter. Workspace-wide formatting
  still reports differences in 23 untouched files. Ruff's unused-import
  and undefined-name checks passed on all changed Python files.
- All 805 distinct non-HIP tests passed across runs. The three-worker
  regression passed 796 tests and skipped five optional cases. Its one
  failure was a valid refusal to resume the profiler across a Git commit
  made during the test. With the revision fixed, all 103 tests in the
  profile-resume and trial rerun passed, including three added cases.
  The five optional cases passed separately, one offline gfx1151
  compilation and four interpreted Triton replays. No GPU was used.
- Selecting the native manager and recovery worker in a separate test
  process passed 229 integration cases covering monitoring, automatic
  sizing, cross-target work, recovery, tracing and profile accounting.
  The release wheel passed the installed guest check. In a separate
  CPU container the installed wheel ran native tasks and recovered
  after an injected worker loss.
- Rebuilt each archived release tree and checked the embedded revision.
  A 640-page generated CPU catalog produced 30,206 jobs. Its 13,009
  fitting requests included 2,125 retries and 4,253 solver assignments.
  No capacity skips occurred. Tiny CPU catalogs wrap. Only workstation
  capture tests the registered ordinary and congested positions.
- An initial full replay failed even on R. In one comparison three Z3
  assignments differed between summary and off when solver processes
  received different earlier problems. The controller now releases
  solver work in order to empty solver seats, at most eight jobs per
  seat, separately from stateful probes. Warm-up uses the same rule.
  The waits count toward mixed work. Fast and audit lanes can keep
  work across waves. Exact binding comparison remains mandatory.
  This controls context history for the experiment and constrains
  interpretation of solver queue timing. Production scheduling is unchanged.
- All five builds on 2/12/12 completed the same 1,936 jobs, 7,946 tokens
  and 22 updates in each of three timing modes. Mixed digest
  `2e7b3b1c1c0b…` matched with no pending jobs, errors or replacements.
  All 14 same-device training checks matched across builds, including
  mixed widths, a partial update, delayed use, copied tensors, gradients,
  optimizer, restore and next draws. The 274 admissions included 118
  identical executables, 144 fresh comparisons and 12 reuses. Independent
  comparison and qualification passed. The R observer keys diagnostic
  queue timestamps by attempt to avoid repeated-cursor collisions. The
  pinned learner and submitted cursors are unchanged. Sparse and burst controls agreed
  across builds using 160 requests per route on separate opening caches.
- The mixed prefix had 899 fast, 299 solver, 464 visible, 191 direct,
  83 cross and zero stateful requests. The 100-observation minimum
  leaves K's cross tail and B's cross and stateful refill tails open.
  A grouped dispatch can further reduce the refill count. A busy burst
  cannot substitute for a sparse or mixed observation. Footprints and
  logical input and frame bytes are diagnostics. Actual bus traffic,
  separate-device throughput and TPU performance remain unknown.
- R and KB reopened each other's generation 3 copies. The pending job,
  three buffered pages, training state, evidence and random streams
  matched digest `c7a4937c34d2…`. Both continued to 25 submissions, one
  further page and writer version 3. The independent CPU command also
  compared subsequent proposals against an uninterrupted continuation.
- A network-isolated CPU container with the rebuilt B extension and
  read-only controller completed the 352-job replay and all 24 pressure
  brackets. CPU and simulated results check the procedure only. They
  confer no HIP performance or adoption verdict.
- The CPU command ran twice with 18 identical receipt hashes. The
  extra-work control lost. Review from the ZIP alone using `python -IS`
  reproduced the same summary. Tests exercised 26- and 38-row screens,
  corrupted and regenerated panels, retry exhaustion, damaged crash
  records, failure receipts, time and space pressure, redirects, forged
  totals and missing controls. A failed guard cannot become an
  interruption on resume. Unverified sources withhold dependent claims.

### Historical checks before convergence

The [original CPU validation record](https://github.com/grugnog/oeis-learn/blob/db6ac8cd6c1f0526531f38a7fd8fd49985b78c14/specs/007-optimize-discovery-throughput/results.md#cpu-validation-record)
documents the preceding 747 non-HIP cases, five earlier build comparisons,
the original 30,338-job fixture and the installed-wheel and container
smokes. Its mixed timings and digests used the earlier controller.
Use the latest phase 9 checks for this handoff.

**Local limit on T136.** The pinned ROCm base alone needs about 11.66 GiB
compressed, exceeding the available local space before extraction. The
CPU container used the installed CPU wheel and PyTorch 2.15.0+cpu.
The exact workstation-image smoke and rocprofv3 trace from the hosted
workflow remain unverified here. The screen probes the installed HIP
revision, runtime, architecture, policy and guest in every selected image
before measurement. It does not run a second profiler study.

**Historical cutoff before T139.** T107's optional full-arm schedule requires
a selected implementation and screen digest. The command rejects
`qualify` at this stage. Numerical endpoints and shadow liveness are
tested independently. T126, T129 and T133 require a viable behavior
candidate, a representative population and agreement before scoring.
The closed screen has no challenger or deployment path. Worker policy,
solver, release configuration and the live save are unchanged. The T162
correction on the review branch requires a separate adoption decision.

## Phase 11 — First workstation screen

Recomputed the original round-two ZIP with the isolated standard-library
reader at `329812b35304515d8b370bdcf9f189386cf91b3f`. Its SHA-256 is
`2d10149bd2ba4e649511a2348fc6a169d11ddd7a82a134b167f216d34934e6e8`.
Source and build checks closed. The reader accepted the five bounded
members (2,484,949 bytes packed, 6,157,044 decoded). All 38 stages
completed on attempt one. Ten arms reported guard failures. **Keep the
reference**. Positive numbers below mean lower cost per fixed unit.

| Contrast | Median saving | Timing off | Control spread | Pairs passing execution checks |
|---|---:|---:|---:|---:|
| K vs R | 32.78% | 16.23% | 76.72% | 2/3 |
| B vs R | −82.65% | 10.04% | 72.08% | 2/3 |
| KB vs R | 21.10% | −1.40% | 68.17% | 1/3 |
| Inputs vs KB | −31.06% | 20.40% | 132.09% | 1/3 |
| More checks vs R | 27.27% | 24.23% | 18.18% | 1/3 |
| More checks vs KB | −20.95% | −31.79% | 34.65% | 3/3 |

Each comparison failed. R comparisons include the prompt key correction
and worker recovery. No slower prerequisite earned retention. The 640-page
capture supplied 35,983 jobs. The 1,936-job mixed replay had 22 updates
and 14,063 sampled tokens per arm. The 14 parity fields agreed. Only
eight direct and 60 cross admissions and zero stateful jobs entered mixed
work, insufficient for the 100-observation tail claims. The separate
160-per-route sparse and burst controls agreed across all 72 trials.
The 21,247 fitting requests included 5,896 retries, 9,974 assignments
and 81 skips. No challenger scoring or selection change was approved.

- Six summary, eight timing-off and fifteen detailed errors occurred with
  zero replacements or outstanding jobs. All 32 clean summaries agreed.
  Six direct and nine cross checks were missing in the detailed passes.
  Each affected route exceeded 30 seconds. All four affected summaries
  also crossed 30 seconds in admission, versus zero of 32 clean summaries.
  The archive lacks exception types. The 30-second SQLite wait is a lead,
  separate from the 300-second audit watchdog.
- Median cumulative cache write wall time was 94.808 s sparse versus
  2.325 s burst for the same 309,617 bytes. Write CPU was 57.7 vs
  63.3 ms. Read wall time was 5.88 vs 0.085 s. Sparse always preceded
  burst after cache copying. Worker times overlap and cannot be added
  to elapsed time. K reduced burst direct/cross service by 4.3/8.8%
  but increased sparse service by 13.8/10.6%.
- B cut relay CPU from 80.2 to 35.3 microseconds/job while owner CPU
  rose from 75.6 to 93.7. Notifications rose from 988 to 2,765.
  Refill p99 rose from 4.26 to 5.17 ms for fast, 0.67 to 1.59 for
  solver and 1.14 to 2.32 for visible. Measure actual owner wakeups too.
- Copy pressure slowed update by 38.0/41.3% and sparse sampling by
  6.76/8.14% in the two orders, triggering 2/12/14 versus 2/12/12.
  Neither allocation qualified. Compute pressure did not trigger.
  Faster input preparation coincided with a 4.72% slower full update.

The first 17 timed arms took 37,688 s by the operator log. Summary and
timing-off work accounted for only 917 s of that interval. Copying,
verification, warm-up and diagnosis are outside those timers. Use the
third round for attribution on the same captured jobs. Any further
workstation round, including qualification, needs a separate decision.

### SQLite on CPU (T219)

Used the installed KB pin `78943070b97c7b945b65babf021a2fa9b2e3c524`
and the 40-page CPU capture. On Linux overlay storage with Python
3.12.14 and SQLite 3.53.1, the real tested store used WAL, FULL sync,
4 KiB pages, a 1,000-frame autocheckpoint and a 30-second busy timeout.

Holding BEGIN IMMEDIATE across a direct and a cross admission yielded
SQLITE_BUSY (5) on both comparison inserts after 30.081 and 30.120 s
with under 12 ms thread CPU each. Both managers returned two errors,
zero publications and no replacement. The same live pools succeeded in
20/16 ms after release. Reopening gave six durable hits and the same
evidence allowing fresh/reused status. Failed writes bypass the existing
successful statement timer. Misses can appear in the next successful
worker delta. Preserve failed SQL observations independently.

The first 160 direct and all 86 cross admissions after the 352 mixed
and 64 warm jobs gave 206 distinct cold writes. Replay identical puts
round-robin from a process barrier on two cores, four repeats alternating
order, excluding startup and final checkpoint. Median milliseconds follow.
The gate was an exploratory blocking file lock around each insert.

| Writers | Elapsed | Summed insert wall | Summed insert CPU | Per-write p99 |
|---|---:|---:|---:|---:|
| 1 | 167.6 | 139.4 | 39.7 | 2.22 |
| 2 | 191.8 | 318.3 | 42.2 | 20.22 |
| 12 | 360.1 | 1897.4 | 59.8 | 206.96 |
| 12 with gate | 184.6 | 1799.0 | 57.0 | 18.55 |

The gate raised p50 from 0.68 to 9.41 ms and total writer CPU from
109.3 to 114.6 ms. In full admission work, 12-way elapsed fell from
2,965 to 2,731 ms and insert p99 from 160.53 to 30.66 ms. Twelve busy
jobs oversubscribe two cores. Duplicate misses varied, every reopened
database passed integrity checking with the same 206 rows and all
answers matched. Ordinary contention produced no timeouts.

With 12 writers and 200 ms injected into each insert in one stress
run, three writers reached SQLITE_BUSY after 30.34–30.38 seconds before
entering the insert trigger. Every successful insert took 201–286 ms from
the trigger to return. Replaying just those three after drain took 5.37 ms
and restored the same 206 rows. Successive short writes can starve peers
without any individual 30-second transaction.

A temporary trigger delaying the first writer by 250 ms moved median
elapsed from 314 to 1,107 ms and p99 from 157 to 886 ms at 12 writers.
Tracing separately showed 184 failed lock acquisitions and repeated
100 ms sleeps. Deferring autocheckpoint left p99 nearly unchanged and
grew the WAL. This demonstrates a local backoff effect. The original
workstation cause remains open. A new blocking lock would change timeout
semantics, so neither a writer gate nor a durability change ships here.

### Rust scheduling on CPU (T220)

Use the same KB binary for both managers, one seat per lane and fresh
stores. In six alternating summary pairs of 352 jobs (270 fast, 28
solver, 38 visible, six direct and ten cross), 2,064 tokens and four
updates, all outcomes including optimizer and weights agreed. No pending
jobs, errors or replacements. Median owner CPU rose from 133.66 to
150.49 microseconds/job, relay CPU fell from 138.79 to 47.41 and
combined CPU fell 29.2% by paired median. Selector wakes fell from 323
to 213. Mixed wall time increased in three pairs and fell in three.
The median paired change was +0.4%, with a range of −42.5% to +35.4%.

Isolated native fast fits used the first 64 jobs for warm-up, 128
singletons and 552 saturated requests. Six permutations of Python, Rust
and a scratch hybrid retaining Python assignment ran with timing off,
summary and handoffs. All 36,720 completions matched direct native fits.
Saturated summary throughput rose from 3,948 to 7,157 jobs/s. Sparse
timing-off CPU rose from 233.7 to 284.1 microseconds/job. With handoffs,
saturated notification writes rose from 696.5 to 1,170 while actual
selector wakes fell from 697 to 207.5. The hybrid lost 3.5% saturated
timing-off throughput against Rust by paired median. No consistent win.

An additional 8,160 fits separated the first dispatch (median 6.019
vs 6.600 ms) from 68 later eligible refills per arm (p95 184 vs 234
microseconds). In six synthetic 2/12/12 idle comparisons with sends
stubbed, assignment fell from 14.63 to 4.38 microseconds, but the
handoff-only transition scan rose from 14.45 to 28.35 with 126 native
queries per scan. These isolated timings justify measuring both modes
and separating the first release. They cannot predict production gain.

### Cache reuse and the round-three decision

Use the existing KB image for both managers to hold execution, prompt
keys, policy and recovery code fixed. The [short diagnostic](contracts/workstation.md#short-diagnostic)
uses the original 1,936 mixed jobs plus dedicated admission replays.
It needs one large tested-cache copy for context. The paired controls
use only the measured working set. No production path imports the probes.

On CPU the actual KB wheel completed 21 matched mixed passes at 1/2/2
using the 40-page fixture, 352 jobs and four model updates per pass.
All signatures matched. The following are three repetitions of the
observed Rust cells. The larger regression suite ran concurrently.
These values check the mechanism and measurement coverage. Do not
extrapolate them to the workstation.

| SQLite store | INSERT calls | Durable hits | Worker block reads | Worker block writes | Median summed write wall |
|---|---:|---:|---:|---:|---:|
| Fresh on disk | 28 | 10 | 0 | 604–628 KiB | 62.56 ms |
| Fresh in tmpfs | 28 | 8–10 | 0 | 0 | 2.00 ms |
| Reopened on disk | 0 | 30–34 | 0 | 0 | 0 |
| Reopened in tmpfs | 0 | 30–32 | 0 | 0 | 0 |

A hit can avoid a device read, memory transfer and repeated work. A
file-backed SQLite page can also already be resident. In this fixture
reopening either populated store avoided every write. Neither the size
of the machine's memory nor these block counters establish how much
shared memory bandwidth a GPU update would gain. Look at observed hits,
validation and SQL costs together with host issue, stream intervals,
worker tails and total mixed time. Do not sacrifice persistence on the
basis of tmpfs performance. A real memory tier would also need to charge
population, invalidation, copies and any durable writeback.

### Phase 11 validation

The real CPU guest tests use fresh worker processes, actual SQLite
statements and independent admission verification. A separate simulated
host rehearsal bound to the original archive's opaque attempt IDs
interrupted a block, resumed twice and verified 35 observations across
ten blocks, without rerunning any completed block. This rehearsal checked
bookkeeping with synthetic timings. The isolated reader still accepts
the original unmodified round-two ZIP. The release control remains
unchanged. The actual Podman, HIP event timings and large-cache behavior
await T225 on the workstation.

All 87 Rust cases and 987 distinct non-HIP Python cases passed across
runs. The initial Python run had 977 passes and two failures. One test
had imported the earlier report module before the I/O counters were
added. Two in-process recovery tests also left the CLI signal handler
installed, preventing a later interruption test from receiving Ctrl-C.
Reproduced that ordering failure separately and isolated those handlers
in the tests. Both failures then passed. The combined recovery, trial
and validation rerun passed 389 cases. The remaining new lost-receipt
regression also passed. The five optional cases ran separately with
Triton 3.9.0, four interpreted checks and one offline gfx1151 build.
The HIP-only case is excluded from these counts.

### Round three on HIP (T225)

The offline reader at `6d5e1673` verified the focus ZIP
`10206639ff1eff5e242942b1d8204ad343729cd86f8096981bbef3d4955427b2`
against the round-two digest above. All ten blocks completed on attempt
one using KB at `78943070`. All 35 observations agreed on required work,
including 46,752 completions, 5,248 verified admissions and 484 updates.
No worker errors, replacements or SQL failures in 22,122 observed calls.
The longest observed write took 327 ms. Earlier stalls remain unexplained.
For the same 309,617 encoded sparse bytes the KB median across the old
nine observations was 95.06 cumulative worker write seconds versus 1.92
in the new single snapshot. Copying and conditioning differed. This does
not isolate writeback or prove that contention disappeared.

Seconds below give medians for each arm. Savings use individual pairs
in execution order. Storage and manager order alternated. Population
always preceded reuse, with new workers and identical jobs.

| Fixed work | Control s | Other s | Paired time saved % | Control spread % |
| --- | ---: | ---: | --- | ---: |
| Fresh to populated disk | 3.583 | 2.173 | 40.17, 38.89, 40.58 | 4.03 |
| Fresh to populated tmpfs | 3.540 | 2.165 | 37.77, 39.30, 38.86 | 1.37 |
| Fresh disk to tmpfs | 3.583 | 3.540 | 1.84, −0.28, 4.32 | 4.03 |
| Populated disk to tmpfs | 2.173 | 2.165 | −2.10, 0.39, 1.55 | 2.52 |
| Sparse disk to tmpfs | 39.049 | 37.525 | 3.90, 3.24, 6.53 | 4.34 |
| Burst disk to tmpfs | 10.716 | 10.041 | 4.51, 7.35, 4.83 | 1.99 |
| Python to Rust manager, probes off | 3.495 | 3.488 | −1.06, 0.19, 1.18 | 1.00 |
| Python to Rust manager, detailed | 3.522 | 3.540 | −0.51, −1.03, −0.52 | 0.85 |

The existing snapshot finished the mixed work in 2.259 s, with 103 of
136 durable hits and zero worker hot hits. Perfect reuse is an upper
bound on this replay. It saved 70% worker CPU and 10.4% update stream
time on disk by paired median. Events include host gaps. Neither the
stream nor worker I/O counts measure DRAM bandwidth. Fresh tmpfs cut
summed SQL write time by 98.7% with little mixed benefit. Only the burst
storage comparison cleared the spread and 3% thresholds. Its direct
p99 still exceeded two seconds. Rust saved 27.6% coordination CPU with
probes off, but instrumented fast refill p99 rose from 4.98 to 7.87 ms.
Retain both managers for a combined local retest at the maintainer's
request. Keep the release control. All three rounds are accounted for.
Discuss any additional workstation measurement before launching one.

## Phase 12 — Local cache and execution

### Backend comparison (T226)

The fixed T219 CPU capture produced 206 distinct completed records,
including 111 comparisons and 47 qualifications. Use each 16-byte
BLAKE2b fingerprint as the lookup key. Return a little-endian u32 byte
length, full canonical identity and the existing SHA-256 plus JSON
payload. Prefix each envelope with the 16-byte key and a little-endian
u32 envelope length for the private tape. In original insertion order
the 619,299 bytes have SHA-256
`005e86b491eb8d6ac1c2dc2a0c6f19662cf772ae40902b399812f27609547499`.

Rust 1.100.1 release clients on Linux with four CPUs of quota. Each
reader checked every returned byte, 30 traversals starting at
`(37 * reader + 13 * pass) % 206`. Every arm returned all 6,180 or
24,720 hits. Synchronous requests, simultaneous start after connection,
fresh stores each arm. Run in table order, reverse, table order for each
reader count. Redis represents the requested Redis/Valkey family.
The five-way comparison tests the read layer. Durability was disabled
for every disposable store. Never use these settings on the archive.

| Backend | One reader ms | Four readers ms | Fill ms, median at four | Four-reader process wall ms¹ |
| --- | --- | --- | ---: | ---: |
| SQLite via rusqlite 0.43.0 | 27.354 / 23.685 / 23.345 | 138.495 / 141.453 / 153.724 | 2.043 | 151.80 |
| redb 3.1.3 | 7.681 / 6.361 / 6.259 | 23.401 / 21.893 / 22.462 | 2.299 | 35.97 |
| **LMDB via lmdb 0.8.0** | 2.035 / 2.691 / 1.980 | 4.256 / 3.428 / 3.157 | 3.327 | 16.35 |
| Redis 8.0.2 | 42.193 / 267.802 / 43.861 | 534.620 / 529.392 / 572.305 | 1.526 | 661.57 |
| iceoryx2 0.10.1 | 29.800 / 23.091 / 21.272 | 52.466 / 44.785 / 46.441 | 1.135 | 72.77 |

¹ Median command time includes setup, fill, reads, shutdown and harness
costs, including Redis process cleanup. Component times exclude startup
and shutdown. For SQLite use one prepared query per reader. For redb and
LMDB use one read transaction per lookup. These three use reader threads,
copying returned bytes, and one fill transaction. Redis used a private
Unix socket, pipelined SET and individual GET. Iceoryx2 carried dynamic
requests to a separate Rust hash map server, checked borrowed replies
and acknowledged each fill. Busy polling competes for this CPU quota.
Both server tests include request transport. Redb's in-process shared
database is favorable compared with adding a broker for multiple writers.

**Select LMDB for shared reads.** Its slowest four-reader time beat the
fastest alternative. It can share mapped pages across isolated workers
without a server round trip on hits. The fixture fits comfortably in
memory, contains no eviction or misses and checks equality against known
bytes. It cannot choose a persistence policy or predict a training gain.
Keep the simpler writer-only control in the integrated experiment.
