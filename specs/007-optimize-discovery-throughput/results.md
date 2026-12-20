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
send the active slot retains its batch and all unsent handles return to
their queues in order. Both regression cases failed before the correction.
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

## Frozen workstation screen

Use the [single command](quickstart.md#screen-finalists-together) on the
reviewed checkout. The controller selects five immutable ancestors. Each
is built from its own tree with the same Dockerfile and dependency pins.
Keep the Git history intact through the screen. A source-only download
cannot reproduce the alternatives.

| Name | Commit | Change under test |
|---|---|---|
| R | `f44cd6b86818a9b5d16122113c5531be424a2a7a` | Untouched execution and Python workers |
| K | `5071c2570742d9fc2ae1f52d8c3388d5e9d98817` | Pre-resolved imports and prepared comparison keys |
| B | `c021ff30bd6605d28cc01781b75348048d66d064` | Native queue, isolated processes, socket transport and watchdog |
| KB | `04c7c9ba2eb777fd373968e50bf78c3aa122b8f2` | Both changes |
| inputs | `48a32f5e91a9c3d8407d472e036600806fd7a08b` | KB plus G |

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
  contiguous captured jobs per pass in alternating 48 and 128 job waves
  with a full or singleton draw and one optimizer update per wave.
  Respect the original reservation limits. Reset the model and RNG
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
  distribution separate. An arm needs 100 observations for a tail.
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

The worst schedule budgets 3,600 s of overhead, five image allowances of
1,500 s, two panels with up to two 1,500 s attempts each and six contrasts
with up to four pairs of 540 s arms. Total 43,020 s versus the 43,200 s
ceiling. The conditional schedule has 38 rows before replacements, the
ordinary schedule 26. An external interruption replaces the whole affected
pair at most once per contrast. A measured failure remains on record.
Final verification reserves 1,800 s inside the ceiling. The controller
never extends the bound automatically.

## CPU validation record

The reference was checked before changing the worker boundary. The
additional CPU checks below test correctness and collection. They ran
alongside other checks, so their wall times carry no speed claim.

- `cargo test --locked --workspace` passed 86 tests. The final full CPU
  regression (`python -m pytest -q -rs -n 3 --dist=loadfile -m 'not hip'`)
  passed 742 in 409 s. The five optional kernel tests skipped in that
  environment all passed separately with Triton and NumPy. One compiled
  both gfx1151 kernels offline and four ran with `TRITON_INTERPRET=1`.
  This accounts for all 747 non-HIP tests. No physical GPU was used.
- Rebuilt the native extension using each of the five archived Git trees,
  verified the embedded revision and replayed 352 jobs per timing mode
  through 1/2/2 real children. All five gave the same mixed digest
  `2d05388f8a77…`, sparse admission digest `97c6888fd205…` and burst
  digest `d27e53b25ae0…`. No errors, replacements or pending work.
- A separate 640-page **fixture** on the reference produced 30,338 jobs.
  Fast, solver, visible, direct, cross and stateful counts were 11,914,
  4,320, 7,715, 4,863, 1,526 and zero. The 12,928 fitting requests included
  2,041 retries, 4,320 assignments and no capacity skips. This is a small
  generated catalog. Its frequency distribution cannot stand in for the
  workstation. In particular it supplies no stateful tail.
- With the full 2/12/12 split, R and KB each replayed 1,936 jobs, 8,295
  tokens and 22 updates per pass. Digest `a9c83384a666…` matched across
  both builds and all three modes. The 160-job-per-route controls gave
  equal sparse and burst evidence. Sparse refill counts were 160 and
  160, burst counts 160 and 120. Counts are per assignment, so grouped
  work can yield fewer refills than completions.
- Opened independent format-6 copies at generation 2 with one pending job
  and three buffered pages. Saved generation 3 with R and reopened it
  with KB, then reversed the builds on another copy. The signature of
  pending work, buffered pages, training draws, evidence seals, RNG,
  model and optimizer stayed `c7a4937c34d2…` in both directions. Both
  resumed to 25 submissions, one further page and writer version 3.
  The small-fixture saves took 0.52 and 0.57 s. These do not estimate
  a workstation save. The independent shadow test requires a new
  completion and verifies the original head remains unchanged.
- Both scheduler implementations now run the same one- and four-checker
  fairness fixture. With the native manager and recovery worker selected
  only in the test process, 229 tests passed across recovery, cross-target
  matching, progress, status, automatic sizing, profile accounting,
  tracing and detailed transport. The focused trial, transport, replay,
  solver and observability run passed 76 tests.
- The CPU command ran twice. All 18 receipt hashes were unchanged.
  The extra-work control was rejected. Reconstructing from just the ZIP
  with Python isolated and site packages disabled gave identical JSON.
  Separate fault tests exercised disruption, two successive resumes,
  damaged output, candidate crash, stale controls and edited evidence.
  The fresh single-branch clone resolved and archived every build.
  The verification exercises both allocation branches on simulated data.
- Checked the installed release wheel outside the checkout with library
  overrides removed. A network-isolated Python 3.12 CPU container verified
  the installed guest, exercised the private worker entry, killed one
  worker and passed recovery. A separate container run mounted the
  controller, scripts, catalog and private cases read-only. It matched
  the host's mixed digest and completed all 24 compute/copy brackets
  on CPU. The ordinary launcher and installed command, monitor and
  profiling help checks passed. The unselected candidate adds no timers
  or collectors to normal training.

**Local limit on T136.** The pinned ROCm base alone needs about 11.66 GiB
compressed, exceeding the available local space before extraction. The
CPU container used the installed CPU wheel and PyTorch 2.15.0+cpu.
The exact workstation-image smoke and rocprofv3 trace from the hosted
workflow remain unverified here. The screen probes the installed HIP
revision, runtime, architecture, policy and guest in every selected image
before measurement. It does not run a second profiler study.

**Cutoff.** Stop before T139. T107's optional full-arm schedule requires
a selected implementation and screen digest. The command rejects
`qualify` at this stage. Numerical endpoints and shadow liveness are
tested independently. T126, T129 and T133 require a viable behavior
candidate, a representative population and agreement before scoring.
The closed screen has no challenger or deployment path. No worker policy,
solver, production defaults, release configuration or live save changed.
