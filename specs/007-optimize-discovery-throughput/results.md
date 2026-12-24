# Discovery throughput trials and decisions

[Task ledger](tasks.md) · [Acceptance rules](contracts/trials.md) · [Source measurements and IDs](../006-profile-whole-system/refresh-measurements.md)

**Current status.** The maintainer selected D after the
[sustained comparison](#sustained-comparison-and-selection). Keep all
three matching policies. Read recipient inputs on demand and retain
the shared execution and verdict caches. The measured 25.54% gain belongs
to C on the workstation, with one fresh reference and one candidate
observation. The [consolidated implementation](#phase-23-consolidation)
has local validation and a [short solver profile](#short-solver-profile).
The combined effect of the current defaults on sustained throughput
and discovery yield remains open.

## Study history

The [third round](#round-three-on-hip-t225) informed the
[storage comparison](#phase-12--local-cache-and-execution) and
[nine CPU experiments](#phases-1315--nine-local-experiments). The
[short HIP results](short-results.md) led to testing pooled execution
with both worker managers. The [solver results](solver-results.md)
motivated testing cvc5 before Z3 on incoming work.

[Phase 18](combined-results.md) combined pooled Rust execution with 14
check workers. All arms used [direct SQLite writes](writer-results.md).
The [downstream replay](solver-downstream.md) found seven changed
bindings among 51 direct audit requests. [Phase 19](solver-screen.md)
tested that option on the same workstation. Both routes qualified the
same 19 assignments. The cvc5-first path lowered live qualifications
per second in both orders and has been retired.

## Frozen controls and ownership

The untouched build is `f44cd6b86818a9b5d16122113c5531be424a2a7a`.
There is no runtime diff through `f0b6b5d1`. Follow the [focused commands](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#existing-cpu-controls).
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

Use the [single command](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#screen-finalists-together) on the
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
described in the [quickstart](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#monitoring-the-screen).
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
unchanged. T225 below records the subsequent Podman run,
HIP events and observations on the workstation cache.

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
reader count. The first
comparison used Redis for the Redis/Valkey family.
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

A separate check added Valkey 8.1.1 and repeated both Redis and LMDB
on the same tape. Same client binary for both servers, same Unix socket
options, order below then reverse then forward. All replies passed. Keep
these repetitions separate from the original decision. The two servers
overlap at four readers and both incur a round trip per individual hit.

| Backend | One reader ms | Four readers ms | Fill ms, median at four | Four-reader process wall ms |
| --- | --- | --- | ---: | ---: |
| LMDB | 2.555 / 2.819 / 3.780 | 3.419 / 3.512 / 3.815 | 5.191 | 22.92 |
| Redis | 270.206 / 254.361 / 267.505 | 517.483 / 489.263 / 421.483 | 2.365 | 566.96 |
| Valkey | 234.789 / 419.594 / 432.348 | 436.645 / 477.897 / 520.775 | 1.769 | 565.33 |

**Select LMDB for shared reads.** Its slowest four-reader time beat the
fastest alternative. It can share mapped pages across isolated workers
without a server round trip on hits. The fixture fits comfortably in
memory, contains no eviction or misses and checks equality against known
bytes. It cannot choose a persistence policy or predict a training gain.
Keep the simpler writer-only control in the integrated experiment.

### Reuse and Wasmtime (T227–T228)

The [architecture and implementation order](cache-architecture.md)
follow the comparison. On the T219 admission capture, replay all 160
direct and 86 cross jobs on one worker. Start each arm in a fresh
process and include opening, execution and SQLite close. Ascend the table,
reverse, then ascend. Compare full ordered answers after normalizing only
fresh versus exact reuse and independently reopen each database. All
5,904 outcomes and all 24 sets of 206 durable records matched. Resolved
imports use the validated module's actual order. Every miss still uses a
fresh Wasmtime Store, guest, limits and literal bindings.

| Programs | Resolve exports | Elapsed ms in order | Median paired saving | Median CPU ms | Executed / 10,222 | Direct / cross service p99 ms |
| ---: | --- | --- | ---: | ---: | ---: | ---: |
| 4 | No | 1290 / 996 / 956 | Control | 880 | 4,142 | 16.44 / 8.99 |
| 4 | Yes | 1074 / 977 / 1046 | 1.90% | 921 | 4,142 | 28.35 / 9.26 |
| 16 | No | 1035 / 932 / 980 | 6.44% | 858 | 3,268 | 14.11 / 7.06 |
| 16 | Yes | 1076 / 1038 / 917 | 4.10% | 909 | 3,268 | 30.46 / 7.52 |
| 32 | No | 1054 / 925 / 993 | 7.08% | 870 | 2,964 | 20.10 / 8.54 |
| 32 | Yes | 1166 / 905 / 927 | 9.14% | 835 | 2,964 | 13.66 / 7.31 |
| 64 | No | 958 / 963 / 992 | 3.33% | 856 | 2,698 | 17.47 / 8.55 |
| 64 | Yes | 939 / 899 / 1019 | 9.77% | 825 | 2,698 | 13.55 / 16.66 |

32 with resolution avoided 28.4% of fresh executions. Use this for
integration. The 64-entry variant bought only 0.7% paired time versus
32 with more capacity and a worse cross tail. No timing win exceeded
the 33.58% reference range divided by its median. Median peak RSS by arm
was 63,500–64,564 KiB. The limit charges up to 1 MiB of key data and
4 MiB of answers per retained program in each runtime, excluding allocator
and compiled-module overhead. Track the worst case separately from this
small capture. Keep the original execution arena. Pooling adds a per-process
reservation and possible incompatibility with existing memory rules.
The pre-resolution results give little reason to introduce those risks.

A locality model replayed fresh keys on twelve slots with 16 programs
each. Round-robin would need 5,396 executions. Hashing the incoming
executable cut that to 3,230 but put 139 of 246 jobs on one slot.
Preferring a slot holding that program only within one assignment
of the minimum gave 4,408 executions, at most 22 jobs on any slot,
and 31 changed assignments. These are counts with fixed durable hits.
Dispatch, order, completion times and capacity skips affect discovery.
No routing change was made.

### Persistence and complete hit costs (T229–T232)

Twelve clients wrote the same 206 unique records round-robin. Use a
barrier after connection. Measure first call to final return. One WAL
database per shard, FULL synchronous commits throughout. The sharded
control maps the low two bits of the first fingerprint byte to four files
and pays for routing. The native owner acknowledges a group of ready
requests only after its transaction. All twelve arms passed integrity,
identity, value and aggregate digest checks on independent reopen.
Table order, reverse, table order. Individual latency columns use the
median of each arm's per-call percentile. The CPU sum includes workers,
parent and writer, with the writer sampled at scheduler tick resolution.

| Store | Write phase ms | Paired saving | p50 / p99 ms | CPU ms | Setup / shutdown ms | Block writes MiB |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Reference | 449.73 / 544.80 / 347.59 | Control | 0.76 / 231.59 | 68.86 | 426 / 87 | 4.38 |
| Four shards | 123.97 / 104.39 / 117.67 | 72.43% | 1.43 / 55.40 | 99.29 | 464 / 88 | 4.01 |
| One writer | 179.47 / 61.77 / 77.83 | 77.61% | 4.38 / 6.07 | 80.43 | 742 / 144 | 2.55 |
| Writer and LMDB | 77.69 / 93.08 / 60.86 | 82.73% | 3.91 / 7.29 | 91.33 | 682 / 134 | 3.67 |

All three beat the 43.85% control spread during concurrent writes.
Single-owner persistence reduces severe contention at the cost of slower
median writes and another process. Launch and close can consume the gain
in a short-lived pool. Sharding adds files, routing and recovery work and
had a higher p99. Drop the sharding prototype. The block counters cover
the timed interval and exclude final close. They do not measure DRAM traffic.

Repeated the 6,180 single-reader hits with the real Python identities,
checksum policy and independent mutable answers. The reference's small
hot cache could hold this entire tape. Measured 317 / 277 / 266 ms for
the reference and 303 / 368 / 313 ms for LMDB. A disposable experiment
reused decoded objects after key, payload and checksum checks and made
a deep copy for each caller. It took 358 / 449 / 347 ms even without
charging cache construction. Keep immutable packed bytes. The shared
tier is useful to test cross-worker reuse under writes. It has no proven
advantage over a fully warm worker-local cache.

Only two waiters were observed across the detailed mixed and admission
comparisons below. A deterministic overlap test proves that a live
producer can settle a follower. Further tests cover owner death,
exceptional release, competing repairs, collision, eviction and
interrupted replies. Coalescing benefits this capture little. Keep the
comparison separate from the general search queues.

### Combined replay (T233)

The 40-page CPU fixture is the same capture as T219. Use one fast
worker, one solver and four check workers on this four-CPU quota. Replay
64 warm-up jobs in fresh processes for each arm. Reset the model and
optimizer for a mixed pass of 48, 128, 48 and 128 jobs, totaling 270 fast,
28 solver, 38 visible, six direct and ten cross. Require the same 2,064
drawn tokens and four updates. Then run 160 direct and 86 cross admissions
with width 12 on that cache. Repeat the same admissions on the populated
store. Separately observe width one on a new copy after warm-up.
The detailed runs include counters and independent checks after collection.
The controls below exclude the oracle from route timing.

P denotes the Python manager and N the Rust manager. R uses the reference
cache and runtime, I the 32-program runtime with resolved imports, W the
single writer with prepared comparison keys, L adds LMDB to W, F also
coalesces concurrent misses and C combines F with I. All arms use the
same release extension. The detailed matrix ran in table order, reverse,
then table order. Times in milliseconds are shown in pair order. The
last column is the median of per-arm setup including warm-up plus all
three timed stages and shutdown. No backing file or hot page set is
assumed to be free.

| Arm | Mixed | Burst | Repeat | Setup through shutdown ms |
| --- | --- | --- | --- | ---: |
| P-R | 704 / 708 / 656 | 627 / 540 / 586 | 295 / 279 / 306 | 2,204 |
| P-I | 721 / 667 / 672 | 529 / 674 / 627 | 307 / 291 / 293 | 2,292 |
| P-W | 662 / 775 / 660 | 691 / 632 / 598 | 333 / 330 / 334 | 2,682 |
| P-L | 721 / 647 / 615 | 656 / 631 / 582 | 289 / 587 / 297 | 2,723 |
| P-F | 643 / 672 / 641 | 625 / 591 / 579 | 317 / 347 / 530 | 2,623 |
| P-C | 689 / 656 / 631 | 567 / 502 / 597 | 313 / 287 / 247 | 2,436 |
| N-R | 643 / 629 / 582 | 507 / 512 / 530 | 222 / 195 / 244 | 1,858 |
| N-I | 613 / 675 / 629 | 523 / 565 / 770 | 231 / 262 / 201 | 2,293 |
| N-C | 602 / 643 / 597 | 538 / 785 / 501 | 246 / 213 / 219 | 2,306 |

The separate sparse and timing-off controls ran in the order below,
then reversed and repeated. p99 is the median of the per-run arrival
through owner collection statistic. The two routes are not pooled.

| Arm | Sparse ms | Sparse direct / cross p99 ms | Burst direct / cross p99 ms | Mixed, timing off ms | Off coordination CPU ms |
| --- | --- | --- | --- | --- | ---: |
| P-R | 989 / 1122 / 1023 | 16.82 / 14.68 | 81.12 / 65.84 | 735 / 640 / 576 | 65.37 |
| P-C | 978 / 1084 / 989 | 17.89 / 14.55 | 70.06 / 72.67 | 625 / 627 / 559 | 62.39 |
| N-R | 1153 / 1098 / 1626 | 31.56 / 82.70 | 67.57 / 66.36 | 565 / 644 / 624 | 46.12 |
| N-C | 1325 / 974 / 1159 | 25.50 / 20.12 | 69.24 / 72.25 | 541 / 586 / 658 | 45.69 |

- All 51 process groups agreed within schedule on work and terminal
  signatures, including mixed optimizer and model state. No outstanding
  work, replacement or job error. The 16,668 independently checked
  admission results count repeated jobs. The original store reopened
  every database. Sorted fingerprints, full keys and values agreed for
  each schedule, with 220, 214 and 44 rows respectively.
- P-C versus P-R saved 3.81%, 7.12% and −2.65% on the three detailed
  stages. Reference spreads were 7.34%, 14.85% and 9.14%. Sparse saved
  3.32% versus 12.99% spread. P-C routed 437 hits through LMDB in the
  first burst and 613 in its repeat. The writer handled a median of
  440 requests in 388 transactions including loads. Its burst CPU was
  97 ms. Combined worker and helper burst CPU fell from 1,227 to 1,158 ms.
  End-of-repeat summed process RSS rose from 268 to 304 MiB. Shared
  pages may count more than once. The short stream cannot price growth
  over a whole archive.
- N-C versus P-C saved 6.40% with timing off and 34.38% coordinator
  CPU before helper costs. N-C versus P-R saved 8.42% against 24.84%
  reference spread. N-C used a median 294 worker and 16 helper CPU ms
  against 264 and zero for P-R. Detailed solver refill p99 grew from
  0.170 to 0.419 ms comparing P-C to N-C. The N-R repeat was attractive
  but its sparse tails deteriorated. A mixed arm has too few admissions
  to establish tails, and cross count 86 falls below the 100-case guard
  even in the admission workload.
- The comparison isolates a real concurrent write benefit. It does
  not qualify an architecture for ordinary training. Keep both managers
  available for the agreed retest. No new default, dispatch, lease on
  search work, catalog, checkpoint or accelerator path. Changes to the
  single-flight wait and socket disconnect check after this matrix
  require a fresh measurement before attributing a speedup to final code.

### Final wheel checks and decision (T233–T234)

Built both wheels at `16c7fe003df8f8bfcf46a9a0b9351cc8357857f1`.
Repeated the mixed control with phase timing and handoff probes off on
the installed trial wheel. The follower now checks SQLite again after
250 ms and may duplicate the calculation. Clients check for a broken
connection before serving mapped answers. Use table order, reverse, then
table order with the same capture and thread counts as T233.

| Arm | Mixed ms | Paired time saved vs P-R % | Median coordinator / worker / helper CPU ms |
| --- | --- | --- | --- |
| P-R | 737 / 598 / 605 | Control | 65 / 246 / 0 |
| P-C | 698 / 668 / 655 | 5.24 / −11.77 / −8.35 | 65 / 235 / 20 |
| N-R | 601 / 561 / 567 | 18.42 / 6.21 / 6.28 | 51 / 231 / 0 |
| N-C | 581 / 566 / 607 | 21.08 / 5.31 / −0.30 | 46 / 235 / 19 |

N-C saved 5.31% by paired median against a 22.93% reference spread.
N-R saved 6.28% and avoided the helper. Adding the combined trial to
N-R cost a paired median of 0.96%. The earlier mixed improvement remains
inconclusive. These are short fixed-work comparisons on CPU.

To isolate LMDB, also repeated the detailed schedule with **N-WI**, the
same Rust manager, writer, duplicate suppression and indexed execution
as N-C with the map disabled. In this control every hit goes through the
owner. Same alternating order as above, following the rows in this table.

| Arm | Mixed ms | Burst ms | Repeat ms | Setup through shutdown ms, median |
| --- | --- | --- | --- | ---: |
| P-R | 817 / 710 / 729 | 634 / 660 / 723 | 409 / 420 / 692 | 2,822 |
| N-R | 842 / 646 / 704 | 591 / 820 / 574 | 209 / 237 / 296 | 2,245 |
| N-WI | 868 / 649 / 735 | 589 / 598 / 678 | 317 / 323 / 344 | 2,760 |
| N-C | 734 / 658 / 799 | 616 / 560 / 728 | 432 / 248 / 228 | 2,801 |

- Adding LMDB to N-WI cost 1.37% mixed and 4.53% burst by paired median.
  On the populated repeat it saved −36.06%, 23.28% and 33.70%
  against 8.31% control spread. Worker plus helper CPU on this repeat
  fell from 731 to 570 ms. This isolates the cost of returning to the
  owner on every hit. N-R still finished the repeat in a median 237 ms
  using ordinary worker-local caching. Burst direct p99 rose from 74 to
  90 ms with the map. The mixed workload and tail guards matter more
  than the populated repeat for adoption.
- Both additional schedules matched the earlier signatures and reopened
  record digests. These 24 process groups added 6,096 independent admission
  checks in the detailed runs. The controls with timing off compare
  signatures without the extra checks. Across both sets of experiments
  this gives 75 groups and 22,764 checks, including repeated work.
- Keep **LMDB** as the shared read implementation for private comparison
  and **SQLite** as the sole durable store. Retain the Rust worker manager.
  The strongest supported improvement concerns forced concurrent writes.
  On mixed work the plain Rust manager remains competitive with the full
  combination. Neither meets the adoption criteria. Keep the reference
  for training. No scheduler, cache backend or worker-count change is
  approved for deployment.

### Local validation and cleanup (T234)

- Rust passed 87 tests in the normal workspace and 95 with the optional
  feature. The Python suite passed 982 tests with two pytest workers.
  The nine new cache cases passed separately, including both managers.
  The five optional tests skipped in the main suite passed separately
  under the Triton interpreter and offline gfx1151 compiler, giving
  996 distinct non-HIP Python passes across runs. The 26 focused tests
  against the installed trial wheel overlap those totals. After formatting
  the new module declaration and call, 20 library and nine runtime tests
  passed again. Ruff and rustfmt passed on the new files. Existing files
  still have pre-existing import, style and formatting findings.
- The isolated ordinary wheel passed the installed guest, training,
  save, resume and replay check. It exposes none of the three trial
  entry points. The existing T225 ZIP still verified offline. Linux CPU
  tests cannot cover HIP runtime, workstation contention or DRAM traffic.
- The comparison drivers, server binaries, sharding, decoded object cache
  and routing model stayed outside the repository. The assessment adapters,
  native feature and regression tests remain for independent comparison.
  CI exercises the feature explicitly and checks a separate ordinary wheel.
  [Repeatable checks](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-12-cpu-checks) need no archive.
- A new workstation run would need a decision on the cost of keeping a
  helper process, the lifetime over which it can amortize startup, and
  whether stalls recur on the real cache. A longer private CPU replay
  would need fresh cases beyond these 40 pages. Repeating the same keys
  measures a warm cache. Keep worker management separate from storage and
  leave dispatch alone.

## Phases 13–15 — Nine local experiments

**Keep the training defaults.** Reusing Wasmtime's allocation space for
fresh instances earned a place in the optional CPU trial. It reduced time
by 15.7% across five warmed passes through 19,741 positions. On long,
uncached generated admissions it saved 12.0% including publication. On
mixed CPU work its incremental saving was 0.7% with the Python manager
and a 1.7% loss with the Rust manager. Both fall within control variation.
The [measurements and methods](cpu-experiments.md) separate component
cost, sensitivity to synthetic cases and the complete worker replay.

| Experiment | What determined the decision | Disposition |
| --- | --- | --- |
| 1. Share visible results | Assuming immediate access, comparison executions fell from 3,002 to 1,691. The scheduling model placed matching work together in only 24 of 111 cases. The integrated local version raised sparse cross-route latency. | Remove both transfer and same-worker prototypes. Preserve the separation of visible scoring and qualification. |
| 2. Fresh Wasmtime execution | Allocation pooling helped long fresh execution. Preloading literal bytes and resolving more exports added no reliable benefit. | Keep the allocator behind explicit opt-in for a serialized trial worker. Keep fresh stores, original fuel and memory limits. |
| 3. Compilation | Inheriting a compiled guest saved 20.6% on a cold split. Repeats took only a few milliseconds. A larger module cache helped a forced eviction case. | Keep 128 modules and isolated processes. No new launcher or native-code storage. |
| 4. Typed Rust admission | Warm captured calls saved 19.2%. Empty and reopened stores cost 7.0% and 6.6% more. With the Rust manager, enabling this path cost 12.9% more in mixed work with detailed timing disabled. | Remove the alternate path. Keep the established Rust execution and Python callbacks. |
| 5. Compact identities | Interned keys and decoded results saved 54.8% in a hot Rust lookup, about 4.8 µs per hit. Full handle construction and publication did not clear control variation. | Retain only the existing Phase 12 prepared handle. Preserve every durable byte. |
| 6. Native cache service | Twelve-client write time fell 52–61% depending on the map. Direct WAL readers saved 7.3% on mixed work but cost 49.2% more on already populated work. | Keep worker-local SQLite for training. Retain the previous private broker for comparisons. |
| 7. Specialized fitting | Avoided zero of 25 Z3 checks on the 822-request fixture. Saved 61–62% in favorable synthetic cases, changing four of eight ambiguous bindings even when those cases still went to Z3. | Keep the original solver, budgets and assignment order. Any proposal to tolerate binding changes requires review. |
| 8. Worker traffic | Compression cut long-message wire bytes by 65% but increased elapsed time by 53% and total CPU by 55%. | Keep the existing transport. Logical byte counts cannot establish DRAM or GPU bandwidth. |
| 9. Worker scheduling | Buffer reuse and readiness filtering helped an echo workload. They increased total CPU for real fits and worsened seven and eight of fifteen refill tails respectively. | Drop both changes. Preserve the existing Rust worker manager for retesting. |

### Combined result and limits

All 117 process groups in the two [integration matrices](cpu-experiments.md#integration)
matched the Phase 12 signatures, including 29,406 admission checks in
the detailed schedules. The plain Rust manager saved 16.8% of mixed
wall time with probes off in the first matrix. Its burst p99 rose from
93 to 156 ms for direct admissions and from 62 to 112 ms for cross-target
admissions. Combining typed admission with the indexed runtime, the
shared cache or pooling did not resolve the trade-off. No option met
the requirements for a training change.

The 40-page CPU fixture has a single common 38-position vector. The
generated panel extends through 10,001 terms, signed and sparse inputs,
wide integers, loops and late loss. Neither estimates real workstation
frequencies. The repeated inputs favor caching. There are only 86
cross-target jobs per burst. Completion times include queueing and
execution. A decision to adopt would also require the specified service
start waits, save stalls, recovery and adequate tail counts on the
relevant workload. These screens make no workstation or bandwidth claim.

### Workstation decision

At the end of Phase 15 we stopped. The [three planned rounds](contracts/workstation.md) are
complete. The CPU findings alone do not justify another long run.
Reconsider if a representative, ordered private capture shows that
long uncached comparisons consume enough steady-state service to matter.
At a 15.7% component reduction, even a purely serial workload would need
over 19% of its elapsed time in that component to save 3% overall before
overheads. Concurrent workers and the device share resources, so that
calculation is a sensitivity check.

If another round is agreed, use one resumable command and one compact
review archive. Pair the same stopped input, cache population, pages
and fixed split in alternating order. Compare indexed workers with and
without pooling under each manager, plus the ordinary reference, without
changing dispatch. Separate sparse and burst tails, CPU per completed
check, accelerator step time, completed work per second and routine save
stalls. Keep detailed diagnostics off the timed path and verify signatures
and restart from independent copies. The existing pinned workstation
commands cover earlier builds. They cannot test the new allocator.

### Local validation and cleanup (T246)

- The ordinary Rust workspace passed 87 tests. The optional workspace
  passed 96, including explicit checks of allocator selection, guest
  isolation, wide values, fuel, memory precedence and stopping at the
  first difference. The optimized build passed the allocator test too.
- The installed trial and three pytest workers passed 995 non-HIP tests.
  The five optional skips passed separately under the Triton interpreter
  (four) and the offline gfx1151 compiler (one). This covers **1,000
  distinct non-HIP Python cases**. The installed release exercised the
  guest, training, checkpoint, resume and replay without any trial API.
  Launchers passed syntax and help checks. The CPU-only container ran
  20 native jobs, checked the pinned Git source and recovered after a
  deliberate worker kill. The [T136 image limitation](#cpu-validation-record)
  still applies to the ROCm image and rocprofv3.
- After testing the initial wheels at `dbf60332`, the historical focus
  ZIP rejected the reader stamp. Its only difference on reconstruction
  was that stamp. The reader covers every top-level assessment module,
  including the new fixture at its first location. Moving that fixture
  under `assessment/cache_trial/` restored the original fingerprint.
  No reader or verification rule was relaxed. The rehearsal started with
  the old location also rejected the changed inputs. On a new private
  path the CPU controller completed all 18 arms, reused all 18 on
  repeat and passed independent offline review. The original round-two
  reader and current round-three reader reproduced both archived
  decisions, including the original ten unsuccessful screen arms.
- Rebuilt both wheels at `4061fa0a`. The ordinary installed-wheel check,
  13 targeted trial cases, the [direct control](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-15-cpu-checks)
  and the pooled interruption and guest-switch checks all passed. A
  separate run enabled the allocator in both managers on the generated
  panel. All 56 admissions agreed with the direct control and the full
  databases matched its 30 records. These reruns overlap earlier totals.
- Ruff passed for the changed Python files. The unchanged catalog
  warnings and existing Rust formatting differences outside the new
  changes remain. No production configuration, monitoring, dependency
  default, database, queue policy or solve behavior changed in these
  phases. No HIP job was started.

## Phase 16 — Short comparisons

The [26-stage workstation comparison](short-results.md) completed at
`cd7e17d7`. Each application released 12,000 measured pages after
1,200 warm-up pages. Rust management with 14 check workers led on
submissions at +19.35% and +20.08% but performed 19% fewer cross-target
checks per window on average. With 12 check workers the pooled runtime
gained 7.64% and 7.77% with Python, 14.85% and 16.40% with Rust. Both
pooled configurations raised direct and cross checks per second in
both orders. Keep these for further comparison. No arm met the full
adoption protocol.

The [component results](short-results.md#component-experiments) support
testing a dedicated batched SQLite writer on CPU for contention and
recovery. They do not justify changing storage backends, queue policy
or local cache capacity. [Run instructions](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-16-comparisons)
cover the application and separate archive screen.

### Can another fitter recover the same successes?

The preliminary 40-page CPU capture contained 822 requests. We excluded
380 programs without parameters. The remaining 442 requests covered 235
distinct templates. This tests the replay and supplies a small comparison
with the original visible subsets. The [workstation archive control](solver-results.md#prior-workstation-archive-control)
subsequently measured 606 parameterized successes.

On all 822 requests, the trial reference reproduced the prior uncached
outcomes, assignments and ground programs. The current first pass solved
10 parameterized requests. Another 38 verified fits came from presolve.
Of 312 requests routed to fallback, just 25 actually invoked Z3. All 25
succeeded. Counting every fallback as a Z3 solution would obscure the
part of the pipeline a replacement needs to cover.

| Strategy | Verified fits | Retained Z3 wins | General calls | Median ms per verified fit |
| --- | ---: | ---: | ---: | ---: |
| Current fast pass and Z3 | 73 | 25/25 | 25 | 2.58 |
| Bounded Rust instead of fast, then Z3 | 73 | 25/25 | 25 | 3.22 |
| Fast then bounded Rust, then Z3 | 73 | 25/25 | 25 | 2.65 |
| Both first passes and presolve alone | 48 | 0/25 | 0 | 3.53 |
| Current fast pass and cvc5 | 73 | 25/25 | 25 | 2.74 |

These are medians over three runs, reversing the strategy order for the
middle run. Each value charges service time across **all 442 attempts**
divided by verified solutions. Verification and cold worker setup are
separate. Counts repeated exactly. The bounded pass found the same 10
first-pass fits and four additional early contradictions. It avoided no
Z3 calls. On a separate 1,024 generated signed-polynomial check it
returned 588 independently verified fits, 211 contradictions and 225
deferrals. A bounded witness search found no counterexample among the
211 rejections.

cvc5 matched all 25 Z3 wins. Two bindings differed, leaving the same
aggregate 66 of 73 fits matching all visible terms. Across the three
runs the cvc5/Z3 service ratios on the 25 shared wins were 0.43, 1.24
and 1.22. The first Z3 call in the first run took 75 ms. At this sample
size first-use costs can reverse the timing result.

We replayed just those 25 input/template pairs (20 distinct templates)
in six pairs of fresh workers, alternating which engine went first. Each
worker saw the same list once for warm-up and five more times for timing.
Every repeated fit verified. The median paired cvc5/Z3 service ratio was
1.44, ranging from 0.78 to 2.67. Repeating the experiment on the same
logical CPU for both strategies gave a median ratio of **1.71** (1.54 to
2.18), with cvc5 slower in all six pairs. The median ratio for fit CPU
time alone was 1.69. Pinning reduced one source of noise. Repeating these
cases did not add independent examples.

The standalone command now pins the disposable guest and its children
to one allowed logical CPU where supported. It reports any fallback to
unrestricted scheduling. No live worker configuration changes. The
archived study keeps first-use costs, includes the Python bridge to
cvc5, and measures all sampled cases once per strategy. The local sample
supports keeping Z3. A larger independent set of known successes can
show whether other kinds of programs favor cvc5 or the bounded pass.

### What the workstation screen still needs to test

- Six live CPU configurations used eight warm-up and 40 measured pages
  apiece with one fast, two solver and two check workers. All balanced
  stage totals without worker failures or replacements. Proposals ranged
  from 623 to 657. Even the same opening and page count allow different
  amounts of asynchronous work. Check the queue and training counters
  before interpreting throughput.
- The isolated allocation checks ran 2,816 measured jobs across both
  managers, two small splits and both orders. Four-worker compilation
  tests agreed on 374 requests, 88 modules and 7,106 positions across
  five modes, three orders and cold and warm passes. Sharing the guest
  reduced CPU cost on this fixture. Preloading all modules had variable
  wall time even with setup charged.
- All 18 twelve-client cache measurements reopened with the same 275
  records. At 256 local entries the dedicated writer cut 275 transactions
  to 53, 48 and 51. Neither the number of commits nor the memory capacity
  predicts the effect on the device. The admission diagnostic counted
  57 potentially reusable positions out of 1,102 at twelve lanes, down
  from 323 at two. This is a local reuse opportunity estimate.
- The controller completed and resumed all 26 HIP stages and both solver
  stages with simulated launches and CPU receipts. A separate CPU smoke
  check exercised the background sampler, optimizer and telemetry. An
  offline Python 3.12 container with the trial extension, Z3 and cvc5
  ran and resumed the solver guest on a synthetic published database
  without Torch. The standard-library reader reopened its aggregate
  review. This environment lacks Podman and a HIP device. At the time
  of this rehearsal, the workstation images and performance were untested.

### Local validation

At `bd9f72e7` the trial CPU suite passed 1,052 tests on three pytest
workers. The five skipped kernel tests passed separately with the
Triton interpreter (four) and offline gfx1151 compiler (one). Rust
passed 87 ordinary and 96 trial tests. Installed wheel checks passed
for both builds. The ordinary build passed 45 focused checks with ten
optional skips. Only the trial build exposed `trial_fit` and
`configure_indexed`. Ruff and whitespace checks passed for the new
files. After adding CPU affinity to the independent solver guest, 26
focused controller and solver checks passed. The container rehearsal
reported the same logical CPU on initial execution and resume. No
workstation study ran during that rehearsal and no production default changed.

## Phase 17 — CPU solver replay

**Keep the current fast fitter and Z3 for training.** The [CPU replay](solver-results.md)
used the [visible export](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-17-cpu-solver-comparison)
from the same stopped publication and the HIP capture. With Z3 fallback,
cvc5 verified all 606 archived successes and recovered one additional
subset fit on the 4,076 incoming assignments. Starting with 100 ms
for cvc5 was cheaper on incoming work, while 250 ms was cheaper on the
archive. Four expensive assignments dominated the reference cost.
There were 83 alternative bindings on incoming work and no extra fully
matched visible prompt. Require review of changes to fitting, scoring
and downstream behavior before considering adoption.

### CPU rehearsal

We tested all six [policies](solver-policies.md#matched-policies) in
opposite orders on one logical CPU. The local publication yielded 185
parameterized successes. A 40-page CPU capture had 822 requests, of
which 442 had parameters and 312 of those were originally assigned to
the solver. The pilot contained 20 disjoint older examples and only
six Z3 calls. It selected 10,000 cvc5 units and routed templates with
fewer than two multiplications to cvc5. Calibration runs afresh on
the workstation export before either panel is timed.

All six strategies verified 185/185 published problems, 73/442 incoming
requests and 63/312 assigned requests in both passes. Of the incoming
fits, 66 matched every visible term, including 58 in the assigned subset.
cvc5 returned two different valid bindings in each of the two populations.
No engine needed a second attempt on these fixtures.

| Total solver service in ms, first / reverse pass | Local successes | CPU requests | Assigned subset |
|---|---:|---:|---:|
| Current fast pass and Z3 | 355 / 342 | 127 / 136 | 112 / 123 |
| cvc5 100 ms then Z3 | 191 / 186 | 152 / 164 | 139 / 147 |
| cvc5 250 ms then Z3 | 183 / 215 | 150 / 152 | 137 / 138 |
| Z3 then cvc5 on exhaustion | 330 / 407 | 139 / 125 | 125 / 112 |
| Calibrated cvc5 | 185 / 183 | 150 / 171 | 135 / 156 |
| Structural split | 250 / 212 | 172 / 180 | 159 / 164 |

Service includes unsuccessful requests and transport, excluding initial
worker startup and independent verification. Only 31 archived and 25
incoming cases reached a general engine. cvc5 saved time on local
successes and cost time on incoming work. These small samples illustrate
why the populations must be reported separately. The assigned subset
is already included in the incoming column.

### What a timeout costs

A separate functional check reused 21 older successes, including cases
used to test calibration. With the default 50,000 units, cvc5 alone
recovered 20. Both cvc5-first policies recovered all 21 with one Z3
rescue. In one pass the requested 250 ms cooperative limit took 771 ms
to return. The replay charges that time and rejects late answers.

We isolated that one slow case for four alternating pairs per limit.
The independent cutoff used the existing parent watchdog from the
start of the fit, retired the worker and started a fresh Z3 worker.
Each run recovered the same visible terms. Median service included
retirement (about 3 ms), fresh startup (about 137 ms) and the retry
when needed, excluding the initial worker launch and oracle.

| Requested cvc5 limit | Cooperative then Z3 | Parent cutoff then fresh Z3 |
|---|---:|---:|
| 100 ms | 126 ms | 256 ms |
| 250 ms | 440 ms | 403 ms |

Worker startup outweighed the time saved at 100 ms. The larger overshoot
at 250 ms reversed that result. Keep this single-case check separate
from the six policies. All six retain the independent 30-second deadline.

### Validation

An offline container read the two local databases through read-only
mounts and verified both archive draws. Replaying the completed study
preserved the summary byte for byte. The trial CPU suite passed 1,074
tests. The five optional kernel tests passed separately with the Triton
interpreter and offline gfx1151 compiler. The ordinary installed wheel
passed 29 solver checks with 12 optional skips and exposed no trial
fitter. Ruff and whitespace checks passed. Training and its dependencies
are unchanged.

## Phase 18 — Combined candidates

[Coverage and design](combined-results.md) · [SQLite and VM controls](writer-results.md) · [Downstream effects](solver-downstream.md) · [Workstation handoff](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-18-combined-screen)

**Continue measuring the two managers and pooled execution.** Both
managers made the same decisions on identical events. In the old HIP
data Rust finished fixed work sooner, with fewer cross-target checks
per page. We need to distinguish fewer opportunities, capacity limits
and more expensive checks. Keep direct SQLite writes and the current
solver in every arm. The separate CPU studies found a benefit from
batching forced bursts and lower aggregate service with a cvc5 first
pass. Neither established a benefit to ordinary training.

### Local validation

We exercised the 13-window controller with real private CPU copies and
real workers at both prescribed splits. We substituted CPU execution for
image and device dispatch and used a stopped 17-entry fixture. Each arm
warmed up for six pages and measured 64. Interrupting the third attempt
preserved two completions. Resume reran only the interrupted and
outstanding work. Reopening the completed screen launched no more arms.
Changing the page count was rejected. The original opening was unchanged.

Across 832 measured pages and 13,860 proposals, 84,645 exact hits split
into 16,783 pending duplicates, 1,398 fanout skips, 64,660 capacity skips
and 1,804 submissions. There were 1,740 cross publications with 4 open
at entry and 68 at exit across all windows. Direct publications totaled
5,473. There were 2,392 subset retries, no worker failures, no replacements
and no missing audit waits. The repeated reference spread was 38.34%
during concurrent regression testing. Discard these timings for selection.

The final 22,119-byte archive produced identical reports in a standalone
network-disabled Python 3.12 container and on the host. The same reader
recognized partial results and returned an incomplete exit status.
Both earlier Phase 16 workstation archives still verify. The original
18-arm CPU rehearsal passed collection, reuse and offline review. Two
independent downstream replays produced byte-identical aggregates and
preserved the original solver summary.

The two Rust workspace suites passed 87 ordinary and 96 trial tests.
Both release wheels passed installed guest execution, startup and resume
outside the checkout with the loader override removed. Only the trial
wheel exposed the candidate APIs. The ordinary wheel passed 102 focused
checks with 13 optional skips. The trial wheel passed 1,106 CPU tests.
The five optional tests skipped there passed separately, four in the
Triton interpreter and one in the offline gfx1151 compiler. Launcher,
Ruff, documentation and whitespace checks passed.

The first full run combined an already loaded parent with a newer
worker startup message after the addition of scheduling counters.
The full rerun in fresh processes passed. The release-only symbol
check rejected the trial wheel as expected. We verified that the
candidate APIs were present in that build and used the common guest
checks on both. These checks used base revision `c9df54e0` and
the new checkout-only tools. No installed source or dependency changed.

**Stop before HIP.** The host has no HIP device or Podman. CPU rehearsal
cannot test the ROCm image, hardware-specific timing or throughput on
the stopped workstation state. [One command](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-18-combined-screen)
collects the outstanding evidence. No further historical upload is
needed for this phase.

## Phase 19 — Independent solver qualification and throughput

[Design and interpretation](solver-screen.md) · [Run once on HIP](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-19-combined-screen-with-solvers) · [Approval boundary](contracts/solver.md#phase-19-private-application-experiment)

**Ready for the workstation.** Keep the training configuration. The
maintainer requested a same-run comparison of cvc5 followed by Z3
against the existing fitter. The new option keeps all Phase 18 controls
and adds two live J windows, one reference capture and one paired CPU
replay. No HIP result is available yet.

### CPU checks on the comparison

We rehearsed all 17 stages with real CPU learners, Rust and Python
managers, the existing small test catalog and both solver libraries.
The rehearsal substituted CPU execution for the device, build and
Podman calls. It used the 256-page capture and the prescribed worker
splits, with six warm-up and 64 measured pages per window. In the
final rehearsal, 395 of 1,614 assignments were retries.

| Matched population in the final fixture | Both eligible | Z3 only | cvc5-first only | Neither |
| --- | ---: | ---: | ---: | ---: |
| All 1,614 assignments | 305 | 0 | 0 | 1,309 |
| 159 confirmed reference Z3 calls | 144 | 0 | 0 | 15 |
| One full match with different constants | 1 | 0 | 0 | 0 |

These populations overlap. All 305 full visible fits per arm qualified.
The fixture had no paired fallback or timeout. An earlier capture had
376 shared qualifications on 1,697 assignments and two different
bindings that both passed. Fresh live captures can differ. A separate
test constructed two bindings that agree on every visible term and
diverge on the next one. The audit accepted only the matching answer.
These are checks of the counters and independent verification. They
give no estimate of relative solver performance on the workstation.

To exercise costly cases, we sent the previous visible export's 4,076
assigned requests through three real Rust-managed candidate workers.
We observed 4,074 replies and two 30-second watchdog timeouts with two
changed slots. No request went missing or appeared twice. Among replies
we saw 279 actual cvc5 calls, 16 fallbacks and three fits after fallback.
All 262 returned fits passed independent execution on their requested
subsets and 51 fit the full visible prompt. The upload contains no
held-out terms. VM load can change the cooperative timeout counts.

### Recovery and isolation

We interrupted the CPU rehearsal before paired replay and before the
first live J window. The controller reused one and seven completed
stages respectively, then reused all 17 on an unchanged restart. A
different schedule was rejected. The stopped inputs remained unchanged.

The final 39,509-byte review reproduced the same complete report on the
host and in a network-disabled Python 3.12 container. Both readers also
agreed on an incomplete archive and its nonzero exit. Changed counts,
missing activity, incorrect solver or version, and a mismatched opening
were rejected. The earlier Phase 16 HIP and solver archives and Phase 18
CPU archive still verify.

We tested the pinned cvc5 wheel installation and the isolated CPU
qualification guest without a network. With the capture and catalog
read-only and no device or learner state, two runs returned identical
measurements from saved work. The ordinary wheel without cvc5 passed
111 short-screen and solver tests, with 19 optional skips. Both wheels
reuse the unchanged production sources from `c9df54e0`. The new code is
confined to checkout assessment tools and tests.

The full trial CPU suite passed 1,123 tests. The five optional skips
passed separately, four in the Triton interpreter and one with offline
gfx1151 compilation. With the trial extension but no cvc5 installed,
20 focused checks passed and four engine-dependent tests skipped.
PyTorch warned that NumPy was absent in the CPU environment. Ruff,
document links, tables and whitespace checks passed.

Stop before the workstation run. This host lacks the HIP device and
Podman. The CPU checks cannot validate the full ROCm image or measure
the live workstation effect.

## Phase 20 — Finalist and recovery

[Workstation evidence and decision](finalist.md) · [SQL and reuse](qualification-reuse.md) · [Stalls](stalls.md) · [Worker loss](solver-loss.md) · [Next run](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-20-finalist)

**T271–T274.** We checked the original 17-stage archive, retained the
fastest Rust configuration with Z3 as the fixed control and investigated
three possible sources of lost work. The production diff consolidates
adjacent catalog identity reads and a duplicate index-order validation
inside `rewrite.review` and `qualification.check_selected`. No new
queries, cache entries, runtime dependencies or monitoring. Leave the
existing source rechecks after blocking writes, mandatory qualification,
failure handling and ordinary GC policy in place. Revert those two Python
files to `ab1650f4` to undo the simplification. No cache migration is needed.

**T275–T276.** A controlled 32-thread observation sequence reached
2/12/14 and settled for limited headroom. With real Rust workers and
controlled pressure, the pool grew from 2/1/1 to 2/1/2, retained its
original slots, settled at budget and restarted from the initial split.
Missing resources, separated pressure bursts, budget limits, deadlines,
startup failure and fixed overrides have separate policy tests.

We also exercised the whole controller with actual CPU learners and the
trial wheel. We replaced image construction, container launch and device
checks locally. Each guest body ran in a separate Python process. With
the unmodified scaler on a four-CPU quota, U settled at 2/2/1 for
headroom after 94 releases and about 20 seconds. Both copies excluded
100 pages and measured 64. The fixed copy used the full 2/12/14 split.
Releases after publication and again after restoring the private generation
advanced the model in both arms. U continued from version 65 to 75 in
both paths and I from 51 to 60. No worker failures occurred. In I a
2.834 s full collection overlapped the longest 3.203 s startup gap.
The longest measured gap in each window had no full collection overlap.
This small 17-entry fixture under concurrent validation load tests the
mechanism. It cannot predict workstation sizing, GC cost or throughput.

Interrupting I at restart produced a readable one-stage review.
The controller reused U, reran the entire I stage from a clean copy
and rejected a changed page count. A completed resume launched no
guests. The stopped source was unchanged. The 9,386-byte archive contained
only `measurements.json`. We checked for fixture identities, source
paths, programs and log names. The standard-library CLI and an isolated
network-disabled Python 3.12 container printed identical results.

**T277.** Consolidation removed the Phase 16 supplemental panel launcher,
the isolated component and writer harnesses and the live J path.
Historical schedules remain in the review reader. We checked the Phase
16 HIP and CPU solver uploads, the 13-window Phase 18 CPU rehearsal
and the Phase 19 HIP upload offline. The combined control and CPU solver
commands remain available. There is no change to installed options.

**T278.** The regular and cache-trial Rust suites passed 87 and 96 tests
respectively. The trial linker initially ran out of local space. We cleared
generated debug output and repeated the locked trial suite with test debug
symbols disabled. Both release wheels were built from the working tree at
parent `ab1650f4` and passed installed guest, start, resume and feature
visibility checks. The ordinary wheel passed 138 focused tests without
cvc5 or the trial extension features. Fifteen optional tests skipped
in that environment.

The first full run exposed an invalid test assumption about VM timings.
The CPU rehearsal measured the scalar control as 8.12% faster at the
median with 188.54% reference spread, correctly classified as inconclusive.
The [test](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/tests/test_validate_007.py) now checks real pair order,
equal work, guards and the recorded decision against the measured samples.
It checks rejection of a slower control and withholding a combination
with a failed prerequisite using deterministic prices. The acceptance
rules and production code for these decisions are unchanged.

The reader rejected 14 independently rehashed variants of the new archive
with inconsistencies in timing, growth, release counts, coverage, private
fields, solver, opening, flow or restart evidence. All relative document
paths and the links to retired implementations at the historical revision
resolved. No HIP or Podman run was performed.

A second regression run exposed a boundary error in the earlier
[focused diagnostic](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/focus/guest.py). It stopped the
clock at the last poll return, before the owner timestamped all the
replies. In the retained CPU test workload, injecting a five-second
clock step just before that last timestamp reproduced the impossible
latency on both disk and memory. The old disk interval was 0.967 s
for a 5.966 s latency. The memory interval was 0.729 s for a 5.728 s
latency. With the same intervention, both intervals bounded the last
arrival after the fix. The [new regression](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/tests/test_trial_overlap.py)
ensures that [collection](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/trial_device.py) finishes
inside the interval and the independent oracle stays outside it.
The timing change applies only to this supplemental diagnostic. It
does not change training, the reader's bounds or the Phase 19 rates.

The final trial CPU run passed **1,105 tests** in 403.53 s with three
xdist workers. All five optional skips passed separately, four under
the Triton interpreter and one compiling for gfx1151 offline. PyTorch
warned that NumPy was absent. Ruff and whitespace checks passed.
The workstation comparison is still pending. Local tests cannot establish
the cause of the 20-second HIP pause or authorize deployment.

## Phase 21 — Retained state and shared execution

**Keep automatic sizing and Z3. Test the Rust worker manager, pooled
runtime, native parent state and shared indexed execution together.**
Keep full cross-target qualification and full simplification comparison.
One [matched workstation command](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-21-matched-comparison)
is needed to decide whether the combined changes pay for their overhead.

### What the Phase 20 archive establishes

The offline reviewer accepted both first attempts from a common stopped
save at `24b99d129db9dac69a0fe527b317220cad7681d6`. The uploaded ZIP had
SHA-256 `68f168c938210515025874343f965f0590e5ea15fcc5bb1f4091f11e51acde91`.
The two stages took about 49 minutes. Each excluded 3,569 startup releases
and measured the following 12,000.

| Measurement | Automatic | Fixed |
|---|---:|---:|
| Fast / solver / check workers at measurement | 2 / 12 / 14 | 2 / 12 / 14 |
| Submissions/s | 1,170.6 | 1,236.3 |
| Updates/s | 12.41 | 13.07 |
| Eligible/s | 5.73 | 5.52 |
| Eligible/page | 0.117 | 0.107 |
| First IDs within the arm | 6 | 4 |
| Solver deadlines / unexpected losses during measurement | 13 / 0 | 13 / 0 |
| Longest startup gap, full GC overlap in seconds | 19.636 / 19.503 | 20.036 / 19.978 |
| Private periodic save / restart in seconds | 103.0 / 397.3 | 90.0 / 353.4 |

The collector ran on the owner thread and reclaimed zero objects both
times. Neither measured interval had a full collection. Both continuations
and fresh restores advanced the model eight versions. The fixed arm
reported an additional failure during save and continuation. Its cause is
unknown. The new study carries separate deltas by cause through startup,
measurement, exit and fresh restart, including transport and solver deadlines.

Automatic startup added one check worker at 15.1 and 30.1 seconds and
settled after 72.2 seconds. The measured configurations were identical.
The rate difference is workload variation. A late burst of receipts
reported 193.3% utilization. [Service accounting](../../src/oeis_learn/handoffs.py)
now attributes delayed starts and finishes to the actual windows, including
interrupted work and the split in force at each boundary. The scaler
uses corrected observations going forward and updates the recorded
utilization. Historical growth decisions stay intact. The [pause test](../../tests/test_dispatch_counts.py)
checks service conservation without clipping to 100%.

The two windows published 28,117 qualifications. Of 22,088 cache hits
only six were process-local. Durability and source validation remain
valuable. The [route analysis](repeat-value.md) finds 19,989 cross
publications and one first ID. Recomputing from the three check-stage
service counters gives **68.1% and 71.9%** cross-target service,
correcting the earlier 61–67% estimate. Service is summed across workers.
It does not represent recoverable wall time. The small CPU replay also
showed 229 of 633 training draws using examples installed by cross checks.
This tests bootstrapping on a deliberately favorable fixture. It does
not establish benefit for a mature archive.

### Decisions and trade-offs

| Area | Evidence and decision |
|---|---|
| [Native retained state](retained-state.md) | On 32,768 pools, growth above baseline fell from 177 to 71–72 MiB. After restore it fell from 195 to 81 MiB. Thread CPU for repacking changed rows fell 91.7%. Restore cost rose in every pair, with median +30.6% inside a wide spread. Full-tie draws slowed. Keep the trial switch private and measure the combined effect. |
| [Shared execution](shared-execution.md) | Use only the indices actually needed. The overlap panel used 2,000 guest executions instead of 4,280, with the same 28 SQL statements. Whole-audit timing was inconclusive. Keep the experiment private. |
| [Visible matching](visible-index.md) | Repeated probes cost 53.75% less wall time at the median with 14.65% control spread. Misses were 9.09% slower within spread. Retain bounded positive groups and exact signed-prompt checks in both builds of the current tree. The pinned control preserves the former path. |
| [Comparison policy](deferred-comparison.md) | Reject early cancellation. It can miss a fuel recovery or a late regression. Both sides still receive full comparison. |
| Matching modes | Keep the launcher's full default and legacy CLI flag. Visible-only and disabled are explicit operator choices. No automatic switch, queue change, solver change or adoption follows from this phase. |

### Collector policy control

A separate CPython 3.12 replay grew 16,384 pools with two complementary
20-position parents each and created 32,000 short-lived cycles. Compare
default thresholds with a temporary generation-2 threshold of 10,000.
Restore the thresholds and force full cleanup in every arm. Three rounds
reversed order in the middle. The cells report thread CPU milliseconds
for growth including cleanup. The last column is the median count of
automatic full collections during growth.

| State / policy | Round 1 | Round 2 | Round 3 | Automatic full GCs |
|---|---:|---:|---:|---:|
| Python, default | 2,798 | 1,399 | 1,319 | 3 |
| Python, deferred | 1,284 | 742 | 779 | 0 |
| Rust, default | 755 | 801 | 918 | 0 |
| Rust, deferred | 664 | 797 | 1,343 | 0 |

Median forced cleanup took 238, 293, 227 and 130 ms respectively.
The collector still has to reclaim cycles. Delaying the scan changes when
they are reclaimed and leaves the retained graph intact. It removed no
additional automatic full collection in the native replay. Leave Python
GC enabled at its normal thresholds. Host contention makes absolute
times unsuitable for workstation projections.

### Matched comparison protocol

The launcher uses one plan and one private manifest binding both images,
the opening and the observer revision. The control is the ordinary wheel
at `f44cd6b8`. The host builds it from its own source tree with the current
observer outside the wheel. The candidate uses the trial build. Z3, the
writer, workload, qualification rules and the 2/12/14 allocation are fixed.
The fixed split controls for sizing. These results cannot determine the
effect of automatic sizing.

The [schedule](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/short/matched.py) excludes exactly 24,000
releases in each arm. Require identical starting pass and usable position,
with zero tolerance for read-ahead differences, at least 300 seconds of
warm-up and advancing submissions, tokens and updates. Record coordinates
at the gate, then at the first batch boundary after each five-second
sampling interval. Columns are active nanoseconds, pass, usable, pages,
submissions, model version, pending work, generation, worker failures,
decoded tokens and optimizer updates. Stop at the first observation at
or beyond 3,900 active seconds. Keep waits, GC, replacements, the ordinary
hourly save and its subsequent updates in the denominator. Verify exit,
the last complete generation and restored model, then 32 resumed releases
with new submissions and completed work in a fresh process. Keep startup,
exit and restart times separate. The source is sealed and rechecked.

Review each paired rate and the median relative gain against the 3% floor,
reference spread and 25% target. Flag misalignment, lost work, incomplete
GC history, absent progress and save or direct p95 increases over 5%.
Inspect the same ordinary and congested regions, including a traversal of
usable positions 155,000–162,000, in every arm before attributing an effect.
Check changes in backlog, worker timeouts, route-specific throughput, CPU,
GPU and memory alongside the new exposure counts. The offline review
also reports a sensitivity rate from whole sampling intervals clear of
periodic saves and full collections. It excludes ambiguous overlaps at
snapshot boundaries and withholds the estimate with missing GC history.
Only the sustained rate decides. Do not average away a failed arm.
The trial includes shared execution and diagnostic observers
and still needs a reviewed selection, cleanup and timing-off sensitivity
before [production qualification](contracts/workstation.md#qualification).
Rollback is the ordinary build. It needs neither a new persistent cache nor
a checkpoint conversion.

### Local validation

The controller ran all six arms against a private copy of the 17-entry
generation-2 fixture. Separate Python guests used the actual `f44cd6b8`
reference and the working tree's installed trial wheel built with parent
revision `24b99d12`. We substituted local CPU processes for HIP containers
and exercised both build contexts separately, including the unchanged
control sources and the same observer in each. This does not test the
ROCm images or shared memory pressure on the workstation.

For this rehearsal only, use 2/1/2 workers, 12 warm-up releases, a
seven-second gate, five-second sampling and a forced first hourly deadline.
Each arm crossed the gate at its second observation, saved generation 3,
continued training, published generation 4 and restored it in another
process. All six resumed for 32 releases, submitted 537 proposals each,
completed 1,466–1,568 stage jobs and advanced the model 9–16 versions.
There were no worker failures. The three candidate windows recorded 662,
836 and 456 hits on shared execution pages. The short, contended VM
rehearsal tests accounting and recovery only.

Interrupting the first C at restart left a readable partial review. The
controller reused the first R, retried C from the original opening and
launched no guests on a completed resume. The source was unchanged.
The 24,838-byte ZIP contained only aggregate measurements. The host and
a network-disabled Python 3.12 container agreed on the review and rejected
22 separately rehashed corruptions including build identity, sampled
coordinates, credit, failure accounting, private fields, save and restart.
The standard-library CLI also reproduced four original uploads covering
the CPU solver, short HIP screen, combined study and Phase 20 finalist.

Both locked Rust suites passed, with 87 tests in the ordinary build and
96 with `cache-trial`. Both release wheels passed isolated install,
start, resume and feature visibility checks. The ordinary wheel passed
253 focused tests with 24 optional skips.

The three-worker trial suite initially passed 1,128 tests. One pre-existing
profiler calibration test obtained 11 of 12 samples before its 30-second
deadline under concurrent load. The unchanged test passed on its own in
24.51 s. The five optional skips passed separately, four under the Triton
CPU interpreter and one compiling for gfx1151 offline. A final focused run
passed all five shared-execution and matched tests, including the new
pause sensitivity test added after collection. Comparing final collection
with the test receipts accounts for all **1,135 non-HIP cases**. PyTorch
warned about the missing optional NumPy package. No timing limits were
changed. Offline kernel checks do not execute on HIP.

The build rehearsal checked both Git archives against their intended
source and observer trees. Shell syntax, CLI parsing, Python syntax and
undefined names, Rust formatting for new modules, ignore rules, links,
table structure and whitespace checks passed. No temporary drivers,
trial inputs or measurement archives are included. The workstation run
and the subsequent adoption decisions remain open.

## Phase 21 sustained HIP observations and Phase 22 priorities

The offline reader verified all six first attempts at 9e4fd1ac, archive
SHA-256 `5f04c2b86791fe67a8393c9a0a229b3216f00088b6da79361e7265cb9a7654f3`.
The arms took 34,104 s in total. All used the same stopped publication,
2 fast, 12 solver and 14 check workers, a 24,000-page prefix and at least
3,900 active seconds including routine saves. Paired gains use the ratio
within each block before taking the median.

| Block | Reference submissions/s | Candidate submissions/s | Gain |
| --- | ---: | ---: | ---: |
| R then C | 944.4 | 1,164.6 | 23.31% |
| C then R | 944.4 | 1,171.6 | 24.06% |
| R then C | 940.5 | 1,169.0 | 24.29% |

The 25% target was missed in every pair. Training updates/s gained
23.76%, eligible publications/s 18.31%. Eligibility per page fell 4.62%.
Median direct arrival-to-start p95 rose from 32.94 to 61.62 ms, well
over the 34.58 ms guard, even though p99 fell from 318.91 to 237.59 ms.
Cross-target p95 rose from 26.69 to 56.76 ms. No loss or abnormal failure
was observed. The 548 and 649 measured failure events were solver
deadlines (about 49.6 and 47.4 per million proposals). All six resumed,
advancing 8–9 versions in the fresh processes. Keep the reference.

* The largest savings came from polling and selection. Sampling rose from
  about 6.59 to 7.05 ms/page at almost identical tokens/page. Median CPU
  frequency fell from 4.09 to 3.67 GHz near 115 W while GPU busy rose
  from 32 to 40%. These observations motivate aligned load and sampler
  measurements. They cannot distinguish power, CPU scheduling and bandwidth.
* Cross-target work took about three quarters of check service. Among
  492,261 candidate audits, 19,318 were eligible, including 13 first IDs,
  4,328 alternatives and 14,977 unchanged results. Installed cross-target
  examples supplied 10,805 of 4,609,696 draws. Preserve that opportunity.
  Investigate repeated validation, queueing and SQLite separately.
  Aggregate SQLite time grew from 3.15 to 4.12 ms/publication. Shared
  execution recorded 103,151,838 hits, which alone cannot establish a
  speedup.
* Median save time fell from 125.07 to 120.70 s. Loop capture still
  took about 48 s despite faster parent handling. Restore rose from
  358.53 to 372.93 s. Candidate windows with 38–39 full collections
  retained only 16 records each, preventing reliable interval exclusion.
  The primary rates above include every pause.

## Phase 22 local evidence

The [short screen](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-22-short-latency-study) tests
three changes separately on a common retained-state implementation.
They remain private to the trial. Use the [study
contract](contracts/workstation.md#phase-22-latency-screen-and-single-sustained-follow-up)
for selection. Check throughput and p95 together. Earlier dispatch can
change live discovery order even with the same policy and random stream
on fixed input. No adoption or behavior change is authorized by a timing
result.

| Question | Local result | Next evidence |
| --- | --- | --- |
| Can checks start sooner? | [Mixed demand](dispatch-latency.md) saw direct p95 fall from 74.0 to 32.8 ms. Direct bursts alone did not clear the observed variation. | D/S and the delay split for actual slow checks. Inspect overhead and both routes. |
| Can we skip repeated work safely? | [Immutable input reuse](qualification-costs.md) skipped 196 of 252 native input reads, preserving evidence, SQL and publications. A speedup remains uncertain. | C/D. Check real input hit rates, costs and training exposure. |
| Are writers contending? | Concurrent SQLite writes encountered WAL lock conflicts locally. Mapping the file did not establish a win. Keep the durable writer. | The private screen records per-stage SQL call counts, bytes, CPU and elapsed times. A wall/CPU gap includes scheduling and I/O as well as possible lock waits. |
| Why is sampling slower? | At almost identical tokens per page, the extra wall time also appears in coordinator CPU. | Compare equal page intervals, decoder steps, tokens and clocks, including the shared execution contrast. |
| Can Rust reduce save costs? | [Native loop checkpoints](loop-checkpoints.md) cut unchanged capture CPU by 74.2% and changed capture by 70.8%. All-loop draws cost an extra 1.1 µs each. No reliable restore improvement. | Check the combined change with ordinary save, restart and training in the sustained run. |
| Can we attribute pauses? | Forty synthetic full collections survive the private observer. The existing 16-event default remains in ordinary training. | Verify the missing-event counts. Exclude entire affected intervals only as sensitivity analysis. |
| Does shared execution pay? | A high hit count alone cannot establish net benefit. | C/P holds pooling, dispatch, input reuse, retained state and Z3 fixed. Compare useful throughput, tail delays, page writes and sampler cost. |

### Measuring resource pressure

Across all Phase 21 R and C active windows, respectively, the sampler
spent 48.43 and 51.80 µs of coordinator wall time per token. Its thread
used 47.49 and 51.29 µs per token. Work was 136.02 and 136.07 tokens
per page. The extra elapsed time was accompanied by more CPU time per
unit of work. A longer descheduled wait alone would not explain that.
Busy waiting in the runtime, CPU frequency, memory traffic and work per
decoder step remain possible contributors.

The short run records an opening, every 256 releases, and the drained
closing boundary. Each coordinate contains elapsed ns, catalog pass,
usable position, pages, decoded tokens, sampler wall ns, thread CPU ns
and decoder steps. All except the catalog coordinates are deltas from
the opening. The existing one-second CPU, GPU, power and pressure reads
are grouped into these disjoint intervals. Cgroup cores require at
least two readings. Missing values stay unknown. These are owner spans
and sampled system counters. They do not measure GPU instruction cycles
or bandwidth directly. Match catalog regions and compare time per step
and tokens per step before attributing any change to contention.

The split uses the actual arrival, final batch assignment and child
start on one monotonic clock. Assignment to start includes transport
and earlier work in the same batch. The tail contains the same jobs
at or above the full arrival-to-start p95. Its two sums can be added.
Independent component percentiles cannot. A missing timestamp stays
unknown, including a restored job without a recorded arrival. No new
worker messages or device reads are needed.

### Matched CPU sampler controls

Replay the ordinary reference sampler with one Torch thread on virtual
CPU 4 in a five-vCPU Xeon 8573C KVM guest with a four-CPU quota. The first
six balanced triplets shared the machine with builds and tests. The
no-added-load control alone hit throttling in 408 of 525 periods and
its elapsed range was 112% of its median. Treat that run as evidence
of noise only.

Stop the other validation jobs and repeat in two blocks. Use Torch seed
24 for an untrained default-width writer and a fixed 64 × 40 × 64
memory input without padding. Draw five batches of 64 ordinary capped
exponential budgets with seed 552. Reset the Torch random state to
seed 124 before every replay. Warm once. Time only the five calls. Run
four balanced orders within each block, rotating the arms through each
position. The competitor copies between two prefilled buffers in its own
process. Wait for initialization before timing. Each replay produced the
same ordered programs, 5,910 decoded tokens and identical final Torch
random state. The cgroup reported zero throttled periods in all 32 timed
windows.

| Competing copy | Block 1 wall / CPU µs per token | Block 2 wall / CPU µs per token |
| --- | ---: | ---: |
| None | 98.20 / 97.95 | 105.36 / 105.34 |
| Same vCPU, 64 KiB | 243.93 / 117.89 | 247.64 / 119.99 |
| Other vCPU, 64 KiB | 260.51 / 259.44 | 142.59 / 140.24 |
| Other vCPU, 192 MiB | 348.45 / 345.28 | 134.61 / 134.59 |

Values are medians. The other vCPU was 3 in block 1 and 0 in block 2.
Sharing the sampler's vCPU produced a large wall versus thread gap.
A competitor elsewhere could increase thread time itself. The large
copy was slower than the small copy only in the first block. Background
load, host placement and clock behavior remain uncontrolled, even with
no observed quota throttling. The CPU test supports separating these
clocks. It cannot establish a memory-bandwidth bottleneck on Strix Halo
or justify changing affinity, batching or generator behavior.

### Controller rehearsal and rollback

Rehearsals used a disposable 17-entry CPU save, the real f44cd6b8
reference extension and the installed 95d7f3a6 trial wheel. The host
substituted local guest processes for Podman and HIP. Only the rehearsal
shortened work, used 2/1/2 workers, and made the first ordinary save due
immediately in each sustained arm. These tests check behavior, never
workstation speed.

* Interrupt S after R, resume all five arms and repeat the completed
  command. With nine startup pages and 28 measured releases, every arm
  crossed the same catalog positions. Shared hits were 0, 836, 570, 722
  and 0 in R/S/D/C/P. Recipient input hits were 0, 0, 0, 258 and 274.
  No measured wait lacked a split. The short review occupied 17,998 bytes.
* For the fresh A/B, interrupt C at restart. Preserve R, rerun C from
  a new copy and check both saved weights and 32 pages after each restart.
  For the reuse path, load the earlier complete CPU controller manifest
  and review from the same stopped fixture. Only C and its fresh restart
  launched. The two review files occupied 10,068 and 10,434 bytes.
* All three final archives recomputed offline with their rehearsal
  schedules. The unchanged commands reused the completed results.
  Opening identity, input inventory and private workspace cleanup passed.
  The ordinary reader also verified five historical ZIPs, including the
  six sustained observations above. Tests cover changed source, missing
  stages, wrong build, device mismatch, altered timings and invalid counts.

Use the [short command](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/specs/007-optimize-discovery-throughput/quickstart.md#phase-22-short-latency-study)
first. At this revision the proposed sustained arm is C. Review results
before proceeding and remove the losing settings before adopting anything.
For a historical comparison the fixed first reference measured 944.44
submissions/s, with direct wait p95 of 31.81 ms. Keep the other controls
for context. An old control can carry a different background workload.
A verified input seal does not measure changes in system load.

To roll back, stop the private study. Ordinary training continues to use
the original worker selection, SQLite, Python loop handling and normal
collector settings. No migration or copy back is required. Keep the
stopped source intact. The experiment adds no service, accelerator
dependency or permanent cache to that source. Discard incomplete trial
outputs only after deciding they are no longer needed for resume.

### Local validation

* Both locked Rust workspace suites passed, 87 tests normally and 96
  with the cache trial. Both installed release wheels identified the
  runtime commit, exposed the expected features, started and resumed
  outside the checkout. The ordinary wheel passed 299 applicable tests
  in the focused regression suite, with 29 trial-specific skips.
* All 1,173 non-HIP Python cases passed across the runs. The three-worker
  run passed 1,166. One existing pressure test had an incomplete reading
  at 30.42 s under parallel load. It passed alone in 18.25 s with its
  same 30 s deadline. The five optional kernel cases passed separately,
  four through the Triton CPU interpreter and one through offline gfx1151
  compilation. The additional runtime mismatch preflight test passed
  separately after initial collection. The final collection was reconciled
  against the test records.
* Shell syntax, launcher help, the changed assessment modules, Rust
  formatting for the loop and seal code, relative links, archive checks
  and patch whitespace passed. The following sections record the
  subsequent workstation comparisons.

## Phase 22 short HIP comparison

All five arms completed on their first attempt on the same stopped
publication. The controller at `c97b217d` used 4,096 startup pages and
20,480 measured pages per arm with fixed 2/12/14 workers, Z3, full
cross-target matching and the Rust reference writer. The review ZIP
SHA-256 was `0397070b44fef441e71f0be3114451a34fbe1c2af7e124126f4f89d57dc9f0fa`.
The [workstation contract](contracts/workstation.md#phase-22-latency-screen-and-single-sustained-follow-up)
defines the comparisons and the separate sustained follow-up.

| Arm in order | Submissions/s | vs R | Direct check p95, ms | Eligible/s | Eligible/page | Direct / cross audits | Solver deadlines |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| R, original | 955.0 | — | 82.81 | 5.21 | 0.13076 | 7,167 / 22,170 | 25 |
| S, native workers and state with pooled, shared execution | 1,213.7 | +27.1% | 78.76 | 6.74 | 0.13320 | 7,452 / 19,391 | 21 |
| D, S plus earlier dispatch | 1,232.8 | +29.1% | 62.07 | 6.45 | 0.12554 | 7,251 / 18,804 | 21 |
| C, D plus recipient input reuse | 1,220.4 | +27.8% | 58.82 | 6.69 | 0.13149 | 7,461 / 18,661 | 19 |
| P, C without shared execution | 1,231.8 | +29.0% | 54.67 | 6.31 | 0.12290 | 7,345 / 17,836 | 21 |

No worker was lost during measurement. The p95 covers arrival through
worker start. S improved the overall rate substantially. D cut direct
wait p95 by another 21% relative to S while its throughput gain over S
was only 1.6%. C reused 10.17% of comparison inputs and 11.20% of
qualification inputs. It was 1.0% slower than D on submissions and 3.7%
faster on eligibility per second. P delivered 0.9% more submissions per
second than C, while C delivered 6.0% more eligible results per second
than P. The small speed differences cannot establish a cache benefit.

C completed 15.8% fewer cross-target audits per page than R. Its overall
eligible rate per page was within 1% of R. These counts include repeated
eligibility. First IDs ranged from 6 to 13. The screen gives little
evidence on sustained discovery yield or on changing matching policy.

All four candidates cleared 25% in this screen. Each had just one short
window without a routine save or restart.

## Sustained comparison and selection

Both arms ran fresh, R followed by C. The prior reference failed the reuse
check. The controller on `c97b217d` recorded `reuse_reference=false` and
verified both first attempts against the same stopped generation 18 and
catalog. Each arm used 2 fast, 12 solver and 14 check workers, full
matching, Z3 and 24,000 startup pages. The measured intervals include
periodic saves and garbage collection. The [historical reader](quickstart.md#historical-studies)
verified the archive with SHA-256
`0a234cb2593159becff64333557974447ba4e7e3e56a354dea42c02c2d3bd3ae`.

| Measure | R | C |
| --- | ---: | ---: |
| Active seconds | 3,900.11 | 3,900.58 |
| Submissions/s | 944.94 | 1,186.28 |
| Training updates/s | 9.97 | 12.49 |
| Eligible publications/s, including repeats | 3.600 | 4.199 |
| Eligible publications/page | 0.0914 | 0.0849 |
| First solutions | 20 | 34 |
| Direct / cross-target wait p95, ms | 34.76 / 26.14 | 26.42 / 26.86 |
| Direct / cross-target checks published | 47,337 / 150,633 | 58,241 / 168,153 |
| Solver wall timeouts during measurement | 187 | 205 |
| Longest measured full collection, s | 18.67 | 0.88 |
| Periodic save, s | 126.19 | 92.11 |
| Restore, s | 348.32 | 359.68 |

C reached the 25% throughput target once (+25.54%). Direct wait p95
fell 24% and cross-target wait rose 2.76%. Eligible publications rose
16.65% per second and fell 7.08% per page. These are independent
qualification outcomes, including repeats. The counts of new solutions
are too small to infer a change in discovery yield. Both arms resumed
for 32 pages and advanced eight model versions. C had one additional
solver timeout during shutdown. Neither arm lost a worker unexpectedly.

**Keep D.** C added an input cache to D. It hit on 9.85% of comparison
lookups and 10.93% of qualification lookups in the sustained window.
The [short comparison](#phase-22-short-hip-comparison) showed no clear
speed benefit over D. The sustained pair cannot separate that cache's
effect or establish repeatability. D retains early dispatch, the shared
execution pages and the durable verdict store. It reads recipient inputs
on demand. There is no sustained measurement of the cleaned D build.

C's 168,153 cross-target checks yielded 6,399 eligible publications,
including two first solutions, 1,358 alternatives and 5,039 unchanged
results. Rows installed through that route supplied 3,497 training
draws. Keep full matching as the HIP default, plus visible-only and
disabled. Continue checking each recipient separately. Joint
qualification belongs in a future spec.

## Phase 23 consolidation

| Area | Implementation retained | Removed |
| --- | --- | --- |
| Coordination | Rust scheduling, process supervision, fit deadlines, early check dispatch, Python job handlers and publication | Python worker manager, relay and switchable transports |
| Execution | Fast fitter and Z3, pooled Wasmtime for the bundled guest, per-run anonymous shared execution pages, durable SQLite verdicts | Alternative fitting policies, external and embedded store experiments, build flags |
| Search and recovery | Native visible parents and loop records, ordered format-6 checkpoint blocks, existing inline format-6 inputs | Parallel Python ranking, loop indexing and save algorithms |
| Operations | CPU and HIP, automatic and fixed sizing, all three matching policies, reference writer and three device variants, monitor, detailed profile and recovery | Spec 005 and 007 study drivers and archive readers, one-off probes, tests and dependencies |

A managed installation continues using its pinned image unless a different
build is deliberately launched. Use the
[historical checkout](quickstart.md#historical-studies)
for offline review. The main differences from the measured build are
per-run anonymous memory for shared execution, permanent native state and
dispatch, direct integration in the packaged worker and removal of private
observers. No throughput number above measures this cleaned build.

### Phase 23 local validation

#### Initial consolidation

The release wheel was built from [29687f74](https://github.com/grugnog/oeis-learn/commit/29687f74d5a861fa2319bf044056b52110191afb).
The following checks describe that revision.

* **Runtime and search.** All 90 locked Rust tests passed. The Rust-only
  build reports three dead-code warnings for catalog members used by the
  Python bindings. The release extension built without them. The CPU
  suite passed 669 cases with three parallel workers in 301 seconds.
  The five optional cases passed separately, four with the Triton
  interpreter and one compiling both kernels offline for gfx1151.
* **Packaging and interruption.** The installed wheel passed the
  standalone guest, discovery, replay, score and resume checks and 116
  focused CLI, sizing, evidence, monitoring and recovery tests. This
  subset overlaps the CPU suite. Its package sources match the checkout.
  The same wheel ran in an unprivileged Linux CPU container. Killing
  the worker on the second fit preserved the first completion, recorded
  one failure and finished the two untouched siblings on restart.
* **State.** The ordinary `95d7f3a6` wheel created a format-6 save at
  model version 2 with pending work. The new wheel resumed, drained,
  trained to version 4 and reopened. The older wheel then continued
  from that save to version 5. A separate 1,537-parent fixture produced
  four byte-identical compressed blocks, the same edit choices and the
  same next random draw.
* **Profiling and controls.** A CPU profile exercised a stopped save,
  the review and recovery tests passed, and the standard-library
  reader rebuilt two existing Spec 006 workstation reports offline.
  Detailed transport timers require explicit profiling. Startup sizing
  still uses operational handoff counts. Tests cover all three matching
  modes, automatic and fixed sizing, and decoder switching across saves.
* **Scope.** No HIP device or ROCm image ran locally. Offline compilation
  and the CPU container cannot validate device timing, driver behavior
  or production-scale restart. The remaining adoption review must
  account for differences from the measured revision.

#### Final cleanup audit

[The cleaned code](https://github.com/grugnog/oeis-learn/commit/cee97ac53508b042b1f7606f1d7f152fa665a11c)
was reviewed against `a7d03d9f` as a whole and file by file. The
[retained components](#phase-23-consolidation) cover the production
paths in the [inventory](#python-compatibility-inventory). The final
selection excludes the recipient input cache, its selector and its
diagnostics. The durable SQLite store and per-run execution pages have
different keys and remain active. This cleanup added no dependencies.
Generated workstation data stayed outside the tree.

* **Workers and scheduling.** Training now reads waiting counts from
  the Rust scheduler. The Python queue adapter and native queue mutation
  shortcut are gone. A completion advances one job. Tests exercise
  ordinary and early dispatch, queue order, partial replies, fairness,
  timeouts, replacement, sizing and interrupted saves.
* **Matching and replay.** The CLI resolves both full matching
  spellings to one mode before starting the learner. All three modes,
  direct checks and pending jobs survive. Existing settings keys and
  the policy identifier stay stable for progress, recovery and novelty
  accounting. Parent inspection helpers live in test fixtures. Decoder
  tests retain exact draw, fallback and resume checks without private
  benchmark metadata.
* **Packaging and operations.** All 32 installed Python sources matched
  the checkout. An unprivileged CPU container ran the installed guest,
  trained, replaced a killed worker and resumed. Two previous workstation
  profile archives regenerated byte-identical reports, data and figures.
  Normal training still leaves detailed profiling off.
* **Persistence.** The `95d7f3a6` wheel wrote a save with pending work at
  version 2. The cleaned wheel resumed, trained to version 4 and reopened.
  The older wheel continued to version 5. A separate 1,537-parent replay
  matched all four compressed blocks, selected edits and next RNG draw.

The locked workspace passed 90 Rust tests. The CPU suite passed 668
Python tests. Five optional tests ran separately with the Triton
interpreter and offline AMD compilation. The 116 installed-wheel tests
overlap the CPU suite. Three Rust-only warnings concern catalog members
used by the Python extension. The release extension built cleanly.

No HIP run or ROCm image build was part of this pass. The worker
dispatch, diagnostic accounting and input paths above differ from the
timed build. The sustained result describes the historical R/C pair.
The cleaned build has no measured speed claim or release approval.

## Phase 24 — Profile the consolidated learner

The [implementation](https://github.com/grugnog/oeis-learn/commit/0f83a7a1aaac7b4653a5891b8ce789443f86c3e3)
uses the existing [stopped-save procedure](quickstart.md#run-on-hip-or-profile-a-stopped-save).
The command and upload count stay at one each. The default matching
policy is full. The manifest binds the chosen policy and each pass checks
the learner's actual setting. The trace passes reuse the settled allocation.
The primary rate includes normal pauses. No new profiler runs in ordinary
training.

### Interpreting the evidence

* Compare checks published and eligibility per active second and per
  released page. A publication may install a first solution, reactivate
  an entry, add a structure, replace a binding or leave the row unchanged.
  Each route gets credit for later draws of the exact rows it installed
  after the opening report. Pre-existing rows stay separate. Gaps in
  the report sequence make attribution unavailable. General and total
  recipient saturation overlap.
* Indexed hits distinguish local answers from shared values. Shared page
  counters measure logical transfers and allocated file blocks. The
  profiler cannot infer DRAM bandwidth from these figures. SQLite
  off-CPU estimates include scheduling and storage delays as well as
  possible lock waits. The detailed pass measures candidate compilation,
  prepared program reuse, execution and instance creation. Each input
  still gets fresh instances. Wasmtime can reuse pooled memory.
* The Python pass splits each power-of-two latency range into 32 bins.
  Compare observed queue, dispatch-to-start, total wait, service and
  collection distributions directly. Percentiles cannot be added.
  Eligible idle slots can compete for the same job. Supervisor CPU
  and runnable times are a subset of coordinator process time. Native
  samples are grouped by leaf symbol and missing symbols stay unresolved.
* Save and restore rates use bundle bytes divided by serialization or
  deserialization wall time. Publication also includes capture, durability
  and export. Parent block bytes measure encoded data. Loop text bytes
  omit framing and flags. Neither estimates the native allocator's
  footprint. Process memory changes need at least two samples.

### Local evidence

The stopped CPU profile resumed without a second attempt. On a synthetic
16-entry fixture with overlapping visible terms, 3,525 exact matches
reconciled to 82 cross-target submissions, 215 pending skips and 3,228
capacity skips. The selected window published 235 direct and 82
cross-target checks. Of 352 draws, 72 used new direct rows, 17 used new
cross-target rows and 263 used pre-existing rows.
All stage balances closed. These are accounting checks on a small fixture.
They carry no throughput or discovery claim.

A separate capture retained visible-only matching with ordinary timing
off. Direct in-image arguments inherited the learner's disabled default.
All five available historical profile ZIPs rebuilt offline. Failed and
recovered evidence remained ineligible for ranking. The two previously
analyzed profiles reproduced their windows, diagnostics, rankings, figures
and reports apart from the analysis code digest.

The locked workspace passed 90 Rust tests. The non-HIP suite passed
680 Python tests. Its five optional skips passed separately as four
Triton interpreter tests and one offline AMD compilation test. Two
overlapping installed-wheel selections passed 116 and 98 tests. An
unprivileged CPU container trained, replaced a killed worker and resumed.
A save from `95d7f3a6` reopened at model version 2 and reached version 4
on `0f83a7a1`. The older wheel continued from that save to version 5.

Native attribution used symbol fixtures locally. These checks did not
measure host perf, ROCm activity, hardware counters or sustained behavior
on the workstation.

## Short solver profile

The [system-only command](../../README.md#profiling-a-stopped-run) used
revision `fb57407c` and a **30-second override** to observe the tail
beyond the five-second default. The source verified and all six queue
balances closed. The profile ID was
`fc15ca7c30618ada2faf66407052cf6a812c42c6b06bf12e3ece4caa3b85c527`.

After 120.6 seconds of warm-up the learner used 2 fast fitters, 12
solvers and 12 checkers. Full cross-target matching was on. Rewrite
comparisons were off. Each selected program still needed independent
qualification. Over 602.609 active seconds, the learner submitted 797,023
programs (1,322.62/s), made 8,443 updates (14.01/s) and solved five new
entries. No periodic save occurred. This interval cannot establish a
sustained rate or isolate the effect of the [rewrite policy](deferred-comparison.md#post-profile-policy).

Of 471,398 solver replies, 33,847 returned assignments and 5,575 matched
all visible terms. Checks attributed to these replies yielded 831 direct
and 38 cross-target eligible publications, including repeats. One of the
five first solutions traced to these replies. Its fit took at most 1 ms.

| Proposed deadline | Later replies | Later fits | Eligible publications from later fits | First solutions from later fits | Estimated worker time above limit |
|---|---:|---:|---:|---:|---:|
| 1 s | 122 | 66 | 15 | 0 | 63.59% |
| 2 s | 78 | 52 | 11 | 0 | 57.63% |
| 3 s | 19 | 6 | 3 | 0 | 54.45% |
| 5 s | 13 | 2 | 2 | 0 | 49.29% |
| 10 s | 3 | 0 | 0 | 0 | 38.36% |

Completed replies used 1,019.128 worker seconds. Charging 44 fit timeouts
at 30 seconds each adds 1,320 seconds. With the same requests, a five-second
limit would remove 52.895 seconds from late replies and 1,100 seconds
from timeouts. Both later eligible publications were on previously solved
entries. This supports keeping five seconds as the default. Workers overlap,
and different deadlines can change retries, scheduling and future proposals.
The 49.29% estimate applies only to this solver work. A live five-second
run would be needed to measure the effect on throughput and yield.
