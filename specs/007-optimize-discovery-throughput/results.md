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
