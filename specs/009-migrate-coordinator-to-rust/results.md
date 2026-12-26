# Discovery coordinator study

[Protocol](contracts/validation.md) · [Scope](spec.md) · [Decision inputs](research.md)

**Outcome** — Select the [optimized Rust coordinator](phase-9.md).
It finished first in ten of ten end-to-end pairs against the merged
reference, cutting paired elapsed time by 15.3% with unchanged verdicts
and completed work. Both orders passed the repeatability rule. The
earlier 4.23% result and the choice to retain Python applied to a
different build. The new result is local to the CPU workload.

## Current selection

| Responsibility | Decision after optimization |
| --- | --- |
| Ownership and evidence (FR-001–006, SC-001) | Use the Rust writer, durable leases, grouped reply publication and ordered membership changes. Keep the existing policies and independent verification. |
| Learning (FR-007–010, SC-002) | Use native support selection and per-step usage records. Retain Python random streams and PyTorch. New updates wait for successful completion before credit. Older histories retain their actual precision. |
| Dispatch and pressure (FR-011–012, SC-004) | Use the Rust worker pool, direct reply handling and SQL reservations with the original 256-position slice. Keep startup sizing and fixed counts. Omit the memory scheduler, alternate wire codec and adaptive slices. |
| Recovery (FR-013–015, SC-003) | Use the verified immutable work image for both reading and installation. Keep compatible saves and historical access. Accept the measured restore cost for the gain through final save. Roll back only on a separate pre-upgrade copy. |
| Operation (FR-016, FR-020–021, SC-007) | Keep CPU and the three accelerator variants, operator commands, sparse ordinary counters, detailed opt-in profiling and review recovery. Physical HIP performance remains unknown. |
| Measurement and cleanup (FR-017–019, FR-022, SC-005–006, SC-008) | The [new evidence](phase-9.md) supports the combined change. Keep one production path. The study drivers remain in history. No new allocator, profiling hook or alternative compiler profile is required to train. |

The Phase 9 measurements apply to
[`f44ce759`](https://github.com/grugnog/oeis-learn/tree/f44ce75914c618a1c0f4333cc46b1706e513de83).
For the shipped commands see the [current operator checks](quickstart.md).

## Phase 10 cleanup

Compared the [starting tree](https://github.com/grugnog/oeis-learn/tree/3cccc56f936b6553451ab5e524324a1badbf6d08)
with the [cleaned implementation](https://github.com/grugnog/oeis-learn/tree/91d323c5025b21071e6be82a926e919df5a1565c).
The [audit](cleanup-audit.md#phase-10-reconciliation) covers the 232 original
paths and seven additional paths. The [checklist](tasks.md#phase-10--remove-superseded-discovery-code-without-changing-behavior)
traces each change to its checks. This phase makes no new speed or yield claim.

### What changed

| Area | Removal or consolidation | Surviving contract and checks |
| --- | --- | --- |
| Retrieval | Retired the live shortlist, its mutable indexes and the alternate edit dispatch. | Saved `related` queries rank exhaustively with all four modes, ties, explanations and pins. Live transfer still selects an eligible donor, checks support and refits constants for the new target. |
| Evaluation | Removed the rejected arithmetic filter, private panels, obsolete bit codec, timing prints and unscoped fitter. | Signed, loop, trap, alias and fuel cases exercise the selected evaluator. Generated cases cover the mismatch at index 11,362 and long sources. The decoder checks canonical tokens and costs. Scoped fitting retains fast fitting and Z3. |
| Test boundary | Moved synchronous driving, frozen-group setup and queries used only for assertions into [fixtures](../../tests/fixtures/). Removed manual queue surgery and redundant inspection bindings. | Fixtures call the real worker and transaction owner. Native tests check chunk reads, demand and repair. Production still handles measured, inline, saturated and spilled replies, interruption and stale acknowledgments. |
| Persistence | Fresh work uses [one schema](../../crates/oeis-core/src/discovery/work.sql). Native recovery upgrades a verified private copy before installation. Only one ordered delivery queue is live. | Earlier deliveries retain their precedence, including blocked heads and repeated payloads. The tests check byte charges, partial consumption, rollback, restart and the original image. Migration inventories pending input before conversion. |
| Learning and evidence | Removed the second training list, row-identity map, unversioned sampling and duplicate winner, offer and recipient-link decisions. Native code owns current seals. | Versioned draws retain the same RNG, support, origin and update permit. Admission and withdrawal agree with full recomputation after each operation. Independent typed encodings check missing and empty tables, block boundaries and every digest byte. |
| Operation | Shared migration locks and durable marker writes. Confined older scan, parent, seed, summary and policy inputs to their readers. Removed study output selectors and reused the profile band definitions. | Direct and staged migration, proof scope, cancellation, follow, required audits, replay, ordinary metrics and opt-in profiling keep their existing boundaries. |

**Monitor correction.** The new test reproduced `KeyError: 'cap'` against
the original monitor using a real detailed handoff snapshot. Current reports
now show the worker split without requiring that retired field. A report that
supplies the historical cap still shows it. Scheduling, limits and the
producer are unchanged.

### Why some boundaries remain

- The format-6 verifier authenticates a different table order and block
  layout. Earlier attestation links, saved policy bytes, aggregate-only
  histories and missing first-use data are needed for migration, historical
  queries and replay. Inputs with unknown history stay unknown.
- Independent projection and evidence checks still detect damaged input.
  The decoder oracle uses `GrammarBatch.minimums`, page pressure tests use
  `ExecutionPages.resident_bytes`, and visible-span checks use
  `CatalogIndex.residual`. SQL tracing verifies transaction order.
  Migration queries `Store.getlimit`. The standalone guest check and replay
  still need direct execution. Offline feedback analysis uses `offer_cohort`
  and `compare_feedback`.
- The [larger refactors](cleanup-audit.md#larger-refactors) remain separate.
  Splitting session lifetimes, training control, the ledger and review
  service would touch recovery and scheduling. Further work on typed SQL,
  shared inspection, reporting and test layout needs its own review.

### Local controls

Used separate installed release wheels, private catalogs and save directories.
The deterministic replay submitted three fitted programs for four entries,
interrupted the second claim, restored, finished the queue, applied one
three-draw update, then saved and restored again. With a fixed event order,
all 19 comparisons agreed, including 48 claims, two visible delivery groups,
proposals, verdicts, offers, training support and origins, RNG state, guest
bytes and all three logical roots. Independent live worker completion order
can vary.

The two wheels agreed on 1,350 normalization results (75 inputs, nine
rule selections, with and without bindings), 64 novelty keys and 36 fitted
requests, including 12 reuses. The release distribution contained all
44 Python modules byte-for-byte, the native extension and distribution
metadata including license notices. No fixture, study or test was installed.
The standalone check ran outside the checkout with the loader override
unset. The SQL schema is embedded at build time. No new package, Cargo
feature, command or runtime selector was needed.

Seven saved `related` queries over the same three generations agreed across
the two wheels, including structure, encoder, writer and combined scores.
In a 513-entry donor bucket, all 512 seeded choices matched, including
self-exclusion and repeated insertions. They selected 153 distinct entries.
The compared CLI and launcher help output matched byte-for-byte. The
focused control set passed 26 cases on each build. The broader checks
for proposals, learning, reporting, retrieval and migration passed 118
before cleanup and 124 after the added coverage.

The first parallel pass caught a test that inferred guest compilation
from a retired argument. The [corrected check](https://github.com/grugnog/oeis-learn/commit/65be44f6a9c630b38f8a59442cdece4724e45255)
fails on an actual `CatalogIndex.start` call during either activation.
It passed in isolation and in the full parallel rerun. The repair tests
also distinguish resuming at the recorded limit from granting a higher
tier. These fixture changes leave the production limits in place.

The final local runs passed all 133 locked Rust tests and all 1,004
CPU pytest cases. The installed wheel ran 962 cases with four workers,
36 serially, one offline AMD compilation check and five interpreted
kernel cases. The focused controls above overlap these groups. Subsequent
edits affected tests and documentation only.

The serial group included 8,193 parked jobs under pressure with interrupted
recovery (242 seconds) and generated sources totaling 2,078,728 terms
with bounded reads and restores (64 seconds). The CPU operator rehearsal
covered startup, save, restart, drain, verification retry, review preview,
follow, cancellation and status. It ended with no pending work or worker
failures. CPU tests also covered direct and staged migration, profile
capture, interrupted collection, offline review, regrouping and redaction.
Both host scripts and every profile module loaded without an installed
training package. Launcher checks used simulated devices.

The changed Rust sources passed formatting checks. Workspace-wide
`cargo fmt --all -- --check` reports six untouched files that also fail
on the starting revision. Physical HIP, container deployment and ROCm
trace capture were outside this local check. The two hardware-only
tests remain for a workstation.

## Earlier measurements

The rest of this file records Phases 1–8 as measured, including the
superseded selection and the reasons for reopening it.

## Before candidate measurements

The reference is merged `8560932bcab895313e4ca36937fcb3b566aa7378`. The
earlier HIP profile and planning microbenchmarks select workloads only.
The primary outcome is elapsed time from first scheduled release of a
fixed stream of successful fits through drain and the final durable save,
including routine save and learner work. Compare the same verified work
and resources in both run orders. Establish variation with reference pairs
first. Distinguish replay equivalence from independent live completion order.
Preserve negative, interrupted and zero-yield observations. Stop on an
integrity or safety problem. Never stop solely for an estimated duration.

## Ownership inventory

| State | Live authority and clients | Restoration |
| --- | --- | --- |
| `current.sqlite` | One publisher under `publisher.lock`. Admission and novelty use `proposals_seen` and `proposal_templates`. Publication owns fitted identities, links, verdicts, comparisons and membership. Review and migration share the writer. | Standalone work backup, cold typed scans, compatible manifest and training bundle. No second SQLite build opens this file in the same process. |
| Outstanding work | `work_items`, pages, gaps, manifests, pins, clock, intake, repair and flow share the publication transaction. Ownership and queue indexes, load and charge triggers, and `review_runnable` participate in claims. | Rebuild from the last committed cursor and invalidate prior leases. |
| Learning | Membership, current examples, training rows, donors and visible FIFO depend on the same accepted prefix. Sampling and applied-use aggregates, versions and receipts must agree with the learner. | Preserve prior precision. Validate the step coverage extension for new updates. |
| Workers and commands | Evaluation workers read committed inputs. Tested fits and arithmetic pages use separate rebuildable `cache.sqlite` and `executions.sqlite`. `requests.sqlite` holds operator intent. | Recover missing work from authoritative pins. Replay operator actions under their recorded watermarks. |
| Historical consumers | Status, review selection, profile capture, scoring, listing, related search, replay and import use verified closed images. | Explicit generation queries cannot silently select a different one. |

### Live-file access and retained readers (T005)

| Caller | Authoritative effect | Candidate owner |
| --- | --- | --- |
| `evaluation._ArchiveSession`, `CurrentArchive` | Open live work under `publisher.lock`, WAL/NORMAL, configuration, proposals, counters, comparisons, decisions, source stamps, templates, training summary and ordered deliveries. The reserve, update and release triggers maintain `visible_load`. | Bundled SQLite through `Store` |
| `EvaluationWorker._reader` | Same-process replay and child workers read committed pages, gaps, pins, live cache owners, verdicts, withdrawal and source stamps. | Read-only `Store`, including children |
| `obligations.WorkLedger` | Claims, clock, repair, items, pinned objects, load, pages and gaps. Forget, admit, retire, suspend, open, resize and page/gap charge triggers maintain active load and durable bytes. | Same writer transaction |
| `publication`, `compact`, `qualification`, `rewrite_metrics`, `rewrite_failures` | Bindings, provenance, results, conflicts, extensions, withdrawals, support, rewrite review, fallback and mandatory rechecks. | Same writer transaction |
| `training_snapshot`, `retained`, `attribution`, `novelty`, `run` | Training projection, draw and usage counters, donors, parent references, novelty and monitor reads. | Same writer including typed `training_seal` scans |
| `review.Service`, `migration` | Enrollment, advancement, latest-review triggers, subscription work, accounting and import destination. | Same writer. Operator requests, request scope, cancel, reports and settings in `requests.sqlite` remain separate. |
| `state.RecoveryPoints` | Freeze, standalone DELETE-mode backup, verified restore. | Bundled backup API. CPU learner stays in Python. |
| Status, listing, related, replay, interval comparison, historical rewrite, profile and stopped import | Verify and read digest-addressed images or immutable page ranges. Old format-6 and predecessor images stay pinned to their policy. | Read-only images, never the live WAL. A private migration scratch image is independent. |
| `tested`, execution pages, catalog readers, profiler | `cache.sqlite`, `executions.sqlite`, source inventory and profiler databases have distinct paths. | Existing owners. Disposable caches confer no recovery authority. |

## Reference and frozen comparison

Installed isolated release wheels with the locked Rust 1.100.1 toolchain and
Python 3.12.14. The reference wheel SHA-256 is
`b70ca12462ede1aa64e6bcf9b226d490f5420ef009df09c4c0da7e18b6ff9433`.
Guest `df862c3868eb725274ce93dbd1773649574559502b0c0f7aa509c1920bc10bf2`.
Wasmtime 51, Torch 2.15.0+cpu, Z3 5.4.1.0. Python SQLite 3.53.1 and bundled
3.54.1 require separate live files. Xeon Platinum 8573C, five virtual CPUs,
four CPU quota, one thread per OMP, BLAS and Rayon pool, Python hash seed
zero. Roughly 1 GiB of disk free at baseline, per-attempt temporary copies.
CPU pressure and frequency unavailable. No simultaneous builds or test suites
during timing. Used process and children CPU, host load, steal and cgroup
throttling as interference indicators. The child total includes shutdown.

26 focused reference checks passed. Five-second command smoke saved generation
1 with 24 fast, five solver and one evaluation assignment in flight.
A separate draining process saved generation 2 with none left, same run and
proposal counts, no fallback, model version zero throughout. The separate
learner exercise used three real optimizer updates, 24 applied examples.

### Reference repeat floor

Synthetic cold mixed stream from `coordinator_inputs`, one initial submission,
then cumulative 8, 16, 24, 32, 64, 88, 97, 98, 99 at offsets 0, 0.5, 1, 1.5,
2, 2, 2.01, 2.02, 2.03 seconds. Honor intake pressure even if overdue. Drain at
32 and 88 and after all arrivals, routine save after 32. One fast, one solver,
two checks, eight-example batches, run and bootstrap seed 8181, 20,000
within-order resamples. Input SHA-256
`47581328197cf89c0e87a9d02ecab3a6dcdda45e48d49fd15f4108f8fc4963a7`.
Across 12 reference attempts, 1,098 verdicts, 823 eligible entries,
45,716 checked pairs, 33,061 guest calls, no failed workers or pending work.
Ordered verdict SHA-256
`07717af34f37f899785d4cb96513cd2905bd59f92a80bc527aa9b56e6cc11573`.
Both R and B below use the reference wheel. The last two columns use R/B
order regardless of execution order. CPU, child and restore figures in seconds.

| Order | R s | B s | R CPU | B CPU | R child | B child | R restore | B restore | Throttled ms | Steal ticks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| RB | 12.894 | 12.488 | 4.036 | 3.894 | 13.118 | 12.246 | 0.451 | 0.333 | 3.6/0.0 | 331.0/311.0 |
| BR | 11.469 | 11.983 | 3.609 | 3.940 | 11.292 | 11.833 | 0.406 | 0.334 | 0.0/0.0 | 259.0/354.0 |
| RB | 11.731 | 11.453 | 3.994 | 3.994 | 11.441 | 10.598 | 0.354 | 0.366 | 3.0/9.5 | 246.0/205.0 |
| BR | 11.492 | 12.427 | 4.053 | 4.025 | 10.804 | 11.821 | 0.346 | 0.391 | 0.0/14.5 | 231.0/292.0 |
| RB | 11.827 | 12.144 | 3.808 | 3.755 | 11.345 | 11.577 | 0.308 | 0.471 | 4.8/0.0 | 223.0/256.0 |
| BR | 11.663 | 11.575 | 3.643 | 3.641 | 11.007 | 11.661 | 0.406 | 0.322 | 0.0/0.0 | 220.0/172.0 |

Log ratios × 100, median -0.94, orders 2.39 and -4.39, typical absolute 2.92, stratified 95% interval [-5.23, 1.98].

## Candidate and isolation

The first complete experiment was built at
`c5c421cde7b4bc224b83a09c61ed8d222497c3aa`. Wheel SHA-256
`8dd4a70dec22947aeffd58fbfada5b5ce7b9df8c18fc4914a2444ca4a65434ad`.
The same guest, source and hardware controls apply. The candidate held the
exclusive lock through the life of a Rust writer with a fresh incarnation.
It used a bundled SQLite connection per owner, ordered work transitions,
prepared inserts and membership changes, and single-use model permissions.
An I/O thread could queue bounded, immutable frame checks independently of
model work. Python still orchestrated the training loop, checked proposal
lineage and adjudicated disputes. There was no second publication writer or
independent model mutation on another thread.

### First mixed comparison

Initial six pairs gave log changes of +11.09 and −1.50 by order. Four more
pairs were added in balanced order. The [raw records](mixed.csv) give the
ordinal, order, revision, separate wall and CPU clocks, load, steal,
throttling, memory and logical roots. Group `aa` uses two reference installs
of the same wheel. In `ab`, arm 0 is the reference and arm 1 is the candidate.
All times are seconds unless the column names a different unit.

| Order | R s | B s | R CPU | B CPU | R child | B child | R restore | B restore | Throttled ms | Steal ticks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| RB | 11.824 | 10.583 | 3.682 | 3.161 | 11.173 | 10.739 | 0.308 | 0.405 | 0.0/0.0 | 224.0/149.0 |
| BR | 11.397 | 11.366 | 3.822 | 3.074 | 10.768 | 11.840 | 0.361 | 0.469 | 2.8/0.0 | 156.0/247.0 |
| RB | 11.920 | 10.857 | 3.618 | 3.375 | 11.575 | 10.915 | 0.343 | 0.450 | 0.0/0.8 | 228.0/184.0 |
| BR | 11.032 | 11.199 | 3.397 | 3.482 | 11.129 | 11.000 | 0.312 | 0.431 | 0.0/0.0 | 176.0/164.0 |
| RB | 11.926 | 10.652 | 3.505 | 3.463 | 11.478 | 10.833 | 0.313 | 0.530 | 3.0/0.0 | 220.0/121.0 |
| BR | 10.823 | 11.025 | 3.249 | 3.310 | 10.340 | 10.952 | 0.308 | 0.420 | 0.0/0.0 | 95.0/122.0 |
| RB | 11.296 | 10.582 | 3.558 | 3.154 | 11.163 | 10.631 | 0.329 | 0.366 | 0.0/7.1 | 157.0/126.0 |
| BR | 11.502 | 10.801 | 3.584 | 3.397 | 11.275 | 10.447 | 0.391 | 0.479 | 0.0/125.4 | 183.0/162.0 |
| RB | 11.577 | 10.421 | 3.628 | 3.088 | 11.074 | 10.420 | 0.292 | 0.497 | 16.3/0.0 | 168.0/102.0 |
| BR | 10.913 | 10.585 | 3.331 | 3.068 | 10.692 | 10.714 | 0.300 | 0.385 | 0.0/0.0 | 106.0/108.0 |

Log ratios × 100, median 6.41, orders 10.52 and 0.27, typical absolute 6.41, stratified 95% interval [3.40, 8.41].

| Median per attempt | Reference | Candidate |
| --- | ---: | ---: |
| Wall through last save | 11.450 | 10.727 |
| Parent process CPU | 3.571 | 3.236 |
| Child CPU including shutdown | 11.146 | 10.786 |
| Process tree CPU | 14.711 | 14.081 |
| Final drain | 8.537 | 7.788 |
| Routine save | 0.0615 | 0.0659 |
| Final save and close | 0.1825 | 0.1807 |
| Reopen | 0.313 | 0.441 |
| State bytes, including disposable caches | 48,680,533 | 41,195,188 |
| Parent peak KiB | 308,148 | 314,000 |

Across all twenty attempts each arm accepted and retired 99 programs, with
1,098 definitive new outcomes, 2,004 prior verdict reuses, 823 eligible
entries and offers, 24 samples and successful uses, three optimizer steps,
45,716 pairs, 33,061 actual executions, zero failures and zero pending items.
Every attempt reproduced the frozen verdict digest and membership root.
Live completion order varied even between reference copies. Evidence and
learning roots include order-dependent records and differ across live runs.
The fixed replay below tests equality for identical inputs **and order**.

The pooled median change corresponds to 6.2% less elapsed time. When the
candidate ran first the median advantage was just 0.27 log points, under
the 4.39-point reference floor. The first combination is inconclusive for
SC-006. Parent CPU fell in both orders. The time in child processes and
the longer restore argue against projecting this directly to a workstation.

## Evidence for the individual moves

### Learner and step support

From identical visible inputs and explicit decision order, reference and
candidate agreed through 16 events, 27 proposals, 27 sampled examples,
26 successful uses and three real AdamW steps. A deliberate withdrawal after
backward cancelled the remaining use. Event digest
`fb70b634c9902b87f25824bc85e7a40673ee5fdbc2fcba57cd82286dddc07178`
covers proposals, draws, membership, usage, model and optimizer, and the
next random choices. Across 1,920 additional list versus range subdraws,
the selected items and CPython RNG states matched, digest
`6c449d7a9d7eab0ace1ccd5b034e674da4c965a021e247e9800c852318d95e87`.
The existing proposals took 3.55 ms of CPU for two page releases and the
trial took 3.02 ms, of which edits took 1.94 and 1.36 ms respectively.
The calls already delegate edits and draws to Rust. This small replay
provides no case to translate the remaining Python policy or RNG (T104).

With 512 identical two-draw steps, 64 entries and 100 checked lookups,
grouping 64 receipts per zlib block grew a separate table by 32,768 bytes
against 110,592 for individual packed references. Rewriting the open group
after **each** durable append cost 31.0 and 33.6 ms of CPU, against 6.1 and
5.0 ms in the two orders. Lookups cost 8.6 and 9.4 ms, against 0.52 and
0.38 ms. WAL bytes were 2.20 and 2.34 MB respectively. Keep individual
references in the assembled candidate. In the actual work store the combined
change grew the image by 159,744 bytes. Extrapolating that short test gives
936 MB per million updates for live plus two complete copies before page
sharing. This includes other tables and page effects. It is a sensitivity
estimate, not a storage limit. See [history and draw receipts](learning.json).

### Ordered replay and isolated publication

The uncached direct WASM oracle in `tests/fixtures/evaluation.py` predates
this study. It independently reads the original pairs, prompt positions,
visible hit mask and failure or source end for each recipient. We reused
that oracle, the concurrent execution and rewrite fault suites and the
historical byte and model checks. Added coverage includes reordered,
oversized and forged replies, first-start and stale incarnation faults,
a resealed impossible held-out count, collision rollback and disagreement
after a previously valid answer. A valid 15/95 weight exposed a float
rounding mismatch in an early candidate. Reading the original decimal
spelling before comparison fixed it without a tolerance.

[Fixed observations](components.csv) use nanoseconds for CPU, wall, median,
p95 and releases. Six pairs expanded to ten in both orders combined. Each
row below reports medians across attempts. The paired intervals are log
changes × 100. Times in the last column start when the saved replies are
available, and include the outer commit for every member of the group.
Worker execution and socket transfer are outside this replay. The diagnostic
pass below measures actual completion through commit.

| Programs × recipients | Pairs / executions | Replies / bytes | CPU ms R → B | CPU s per 1,000 R → B | CPU change [95%] | Wall ms R → B | Median / p95 ms R → B |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 × 1,000 | 24,000 / 24 | 17 / 336,164 | 557.3 → 273.8 | 0.557 → 0.274 | 66.31 [58.45, 71.28] | 571.3 → 281.2 | 29.58 / 79.64 → 16.00 / 27.37 |
| 96 × 1 | 2,304 / 2,304 | 192 / 738,421 | 472.1 → 442.7 | 4.92 → 4.61 | 5.65 [−2.12, 21.01] | 481.0 → 452.3 | 18.87 / 25.68 → 18.10 / 24.28 |
| 8 × 1 | 8,192 / 8,192 | 40 / 139,368 | 56.4 → 54.0 | 7.05 → 6.75 | 0.92 [0.18, 12.07] | 56.4 → 54.0 | 6.60 / 21.42 → 6.58 / 20.01 |

The large group improved in both orders (44.06 and 82.79). Small programs
and longer continuations gave 3.46 / 11.74 and 4.10 / 0.14. The existing
grouped publication is a strong control. Publishing the small case one
member at a time took 514 and 502 ms. Substituting Python validation and
individual writes in the candidate cost 558, 472 and 58 ms respectively.
This bundles two dependent changes. The prepared insert consumes native
verified rows, so bypassing verification for a timing would be unsafe.
With SQL observation disabled, large group CPU was still 469 → 260 ms,
whereas the small case reversed to 444 → 490 ms. No broad efficiency claim
follows from the large group. A short summary calculation overlapped the
start of the first component set. All samples are retained. The effect on
the main comparison was avoided by running it separately.

### Live proposals

The separate live feedback exercise added real proposals after the shared
burst. It included independent, model, expression edit, stateful edit and
constant refit. Transfer is exercised independently by the seeded
all-source and transfer recovery tests. There were 21 successful fast fits,
17 inconsistent, five escalations, six inconsistent solver returns and two
unsupported returns across initial and retry attempts in each run. No worker
losses or timeouts. Both completed 2,100 outcomes, 81,102 pairs, 90,059
guest calls, 1,574 offers and 24 uses with the same final verdict digest
`4d8cced7f9cabf5addfc6cad2c6b25a1011e22751abed1c60e97ba67355a1592`.
This is a feedback and fit integration check, outside the primary comparison.

### Confirmation plan

The original comparison and recipes are at
`f690375d4080e95e51759cd749891576f5ac21fa`.
Confirm the proposed single-path build after removing alternate frame,
slice and index code and duplicate checks on the learner path. Use ten
new, alternating pairs against the same reference, with the same 4.39
noise floor and the same interval rule. If an order median is within
one log point of the floor, extend to fourteen pairs, without excluding
any pair. Do not pool the revisions. A fast group check is insufficient
to select a new live owner if integrated confirmation fails.

## Scheduling, transport and integration controls

[Worker trials](workers.json) include both ends and cutoffs. The SQL
and memory-index runs on 2,048 owners made the same 1,024 claims across
five lanes, committed 988 and rolled back 36. At the cutoff seven were
leased and 1,965 ready. SQL cost 118.57 and 130.58 ms CPU. Memory selection
cost 37.75 and 41.27 ms plus 3.44 / 3.29 ms build, 27.64 / 32.91 ms
refresh and 3.14 / 4.24 ms rebuild. This saves about 0.05 ms per claim
before accounting for refill inside the transaction. The projection
only sees committed boundaries. Retain SQL to avoid an extra mutable
view and invalidation protocol on every path including repair.

Six permutations of wrapper, direct frames and binary transport each
delivered 113 replies including a spill. Median interval wall times were
286, 235 and 188 ms. Receiver process CPU was 157, 114 and 106 ms.
Sender preparation alone varied from 103 to 70 ms even though the
input was unchanged. Direct frames removed the wrapper, binary added
88 bytes (10,528,170 to 10,528,258) and required another codec.
The wrapper control took 11.55 and 12.17 s integrated. Favor direct
delivery in the candidate. No reliable system benefit for binary.

| Slice | Repeats | Drain s | Short result s | Longest gap ms | Owner / child CPU s |
| --- | ---: | ---: | ---: | ---: | ---: |
| 64 | 2 | 3.949 | 1.839 | 83 | 0.602 / 3.554 |
| 256 | 4 | 3.006 | 1.588 | 167 | 0.242 / 2.847 |
| 512 | 4 | 2.718 | 1.726 | 200 | 0.160 / 2.781 |
| adaptive | 4 | 2.901 | 1.816 | 180 | 0.178 / 2.965 |

All reached the same first mismatch at 11,362 with 18,554 pairs
and 18,537 executions. Interrupted 256 and adaptive both recovered
(4.46 and 4.43 s). The larger fixed size can double the lost work on
interruption. In the integrated controls, 256 and adaptive traded places
(11.63 vs 12.46 s and 13.20 vs 12.65 s). At 512 the reference took
11.94 / 13.38 s and candidate 10.54 / 12.94 s. Keep fixed 256 for
short work responsiveness and bounded retries. No change to fuel.

[Diagnostic repetitions](feedback.json) are separate from selection.
Without concurrent preparation the candidate took 11.02 / 10.42 s.
Neither this nor the wrapper comparison isolates a reliable throughput
effect. Keep one bounded channel in the candidate to allow immutable
work to progress during model calls. Only the owner can revalidate,
apply or publish. No speculative update, independent release, or waiting
for an extra frame to fill a group. Completion of a model step is a
dependency, so its commit cannot safely overlap the next step.

### Service and observation cost

Plain R/B took 11.40 / 10.72 and 10.99 / 11.65 s, with detail
12.31 / 11.10 and 12.09 / 11.51 s. Observation overhead varied by
order. Detailed completion to outer commit (450 replies per attempt,
median / p95 ms) was 6.09 / 35.24 and 8.12 / 57.94 on R, 8.36 / 38.23
and 7.72 / 34.60 on B. Use the worker's queue and service intervals
from send to estimate completion. This includes the wait for the
owner to return. No claim of lower integrated latency.

All four pairs completed 99 fresh, 139 group and 212 check replies,
including 11,379 comparison calls. Worst observed inter-service gaps
including scheduled holds were 352, 210 and 1,648 ms respectively.
Neither rare work nor maintenance arrived here. Peak pending was 56,
peak age 528 ledger ticks, up to 3,014 outstanding recipients. No
unresolved audits or residual work. At ten seconds from first commit,
both plain pairs served 23 of the same 823 new entries (2.79%) with
one repeat and no withdrawal or prior offers. Detailed R served 15,
B 23. Mean wait among unserved entries was 7.74–8.10 s and the oldest
9.97 s. These are censored. No median time to first use is identifiable.
The comparison does not establish long-term learning quality.

## Reproduction and reversal

Keep a detached checkout of `b16194b3` (same frozen inputs as `f690375d`,
plus the independent overlap check). Run its drivers there with
the checkout's tests on the import path, with **no** editable install.
Build separate locked release wheels and use the [quickstart](quickstart.md)
dependencies, CPU limits and environment for each arm. Set `W` to an
empty private working directory with the two installed environments
under `ref/env` and `cand/env`. The reference is `8560932b` and the
first full experimental build is `c5c421cd`. Leave the driver, test
fixtures and compiler unchanged between runs.

```bash
export W PYTHONPATH="$PWD/tests:$PWD"
d=specs/009-migrate-coordinator-to-rust/study
a="$W/ref/env/bin/python"
b="$W/cand/env/bin/python"
for row in wide:256 small:256 tail:256 tail:64 tail:512; do
    case_name="${row%:*}"
    size="${row#*:}"
    "$a" "$d/replay.py" "$W/fixed/$case_name$size" "$case_name" capture "$size"
done
"$a" "$d/runner.py" "$W/aa" "$a" "$a" 6 mixed
"$a" "$d/components.py" "$W/fixed" "$W/oracles" "$a" "$b" --oracle
"$a" "$d/components.py" "$W/fixed" "$W/comp" "$a" "$b" --n 10
"$a" "$d/runner.py" "$W/ab" "$a" "$b" 10 mixed
"$a" "$d/integrity.py" "$W/ab" "$a" "$b"
"$a" "$d/measure.py" "$W/ab"
"$a" "$d/summarize.py" "$W" aa ab
"$a" "$d/summarize.py" "$W" fixed
"$a" "$d/options.py" workers learn diag1
"$a" "$d/options.py" more diag2 policy
"$a" "$d/supplement.py" "$W/extras"
```

The [learning](learning.json), [worker](workers.json) and
[diagnostic](feedback.json) records exclude examples and source terms.
Keep `frames`, proposals, work files, logs and learner bundles private.
For confirmation put the clean wheel in its own environment, use its
interpreter as the second arm of `runner.py`, a fresh `"$W/clean"`
and append `clean` to the mixed summary command. Trial selectors only
exist at the historical comparison commit. Resume only in the same
environment. The integrity check resumed the intact pair without a
write and rejected both a different input key and a damaged digest.

For rollback, stop the candidate, preserve its entire branch separately
and return to the **untouched** pre-upgrade state and matching catalog.
Use the reference wheel and original settings. Never overlay the two
archives or resume reference training on a candidate's new saves. For
the rehearsal use `"$a" "$d/rollback.py" "$case_root" "${b%/*}/oeis-learn" "${a%/*}/oeis-learn"`
with the stopped [smoke case](quickstart.md). Both independent copies
advanced generation 2 to 3, retained the run, model version and proposal
counts, with no warnings or remaining work. The source fingerprint stayed
unchanged. No interaction with any workstation state.

## Installed candidate verification

The cleaned release is `01e783abb1f7903cfeaf67a391adda516f455f29`,
wheel SHA-256 `ab9edecc4b2d11b5a8eb4479ca31f33662c865d7e19c07f4f46b5c8f803fdfa7`.
Profile copy handling and its tests are at `18a8b628`. The wheel has no
alternate frames, adaptive slicing, shadow index or concurrency flag.
A preliminary build overlapped edits to novelty staging. The isolated
installed-guest check detected missing `promote_templates` before it could
be used for a comparison. The clean rebuild from the committed source
passed that check including the first real update, cold restart, evidence
replay, scoring and distribution ownership. It matched all 16 model
events with observation on against the reference with observation off.
The same three fixed streams matched at every checked boundary and
against independent single-recipient execution.

### Checkpoints and operation

For 512 steps, native selection through recording cost 482 / 502 ms CPU
across the two storage trials. Verified lookup of 100 steps cost 147 /
145 ms. These include checks absent from the standalone encoding controls.
Wall costs were 8.66 / 6.76 ms for the work backup, 10.27 / 11.10 ms
for verification and 16.48 / 14.93 ms for restore with verification.
They are components of a complete checkpoint. The mixed times include
the model and other discovery state. History validation reads the covered
prefix and holds per-support and verdict counts. At large model versions
this remains a scaling risk independent of the short-run byte savings.
For a predecessor with only aggregate counts, verification preserves the
known prefix length and version. The first new step starts exact support
coverage. No prior draw or attribution is inferred.

A controlled damaged generation 2 had valid file hashes but no complete
search state. Startup, status and capture selected generation 1 on
semantic damage. Pinned scoring can still read a valid generation 2
model. The fallback is inapplicable to a transient allocation, permission
or storage error. Review clones include the required work images and
intervening parent markers for a pending pinned review, with no historical
learner copies. A stopped-source CLI rehearsal previewed and started
a following review, canceled it and checked its committed status. Explicit
`--drain --retry-verification` reached generation 5 with zero pending fits,
checks and parked jobs, confirmed by the monitor and the saved report.
The separate rollback rehearsal also passed with the cleaned release.

### Interruption and load

The serialized endurance regression reproduced the [previous
receipts](../008-expand-program-discovery/results.md#cpu-endurance-and-recovery-t279).
With 128 KiB of active budget it parked 8,193 owners, interleaved
eight short constants and saved with the identity lease outstanding.
A fresh owner drained the identity, reopened only the original suspended
set with one extra tier and saved after 4,096 steps. The second reopen
finished all 8,202 admissions and retirements, 16,388 checks, 16,384
reuses and two offers. The active load agreed with a row scan at every
sample. Zero remaining work, staged deliveries or pinned objects,
SQLite integrity OK and identical feedback, evidence, membership and
learning digests. The separate two-checker overload replay filled eight
slots repeatedly with 48 mixed-duration inputs. It retried the refused
intake and released every reservation with 48 eligible entries.

The controlled periodic save and process-loss tests distinguish a
published step from a changed tensor in memory. Killing the process
immediately after AdamW and before its use commit selected exactly
the prior generation and version 1, recovered the buffered pages,
search state and next draw, then advanced to version 2. A live
session with an uncertain update cannot save, submit or poll. Failure
injection covers writer release, file sync, marker publication, range
retirement, interrupted repair and cancellation of shared review work.
Admission, parking, reactivation and retirement count separate events.
The tests reconcile both pending and suspended balances including
cancellation, and reject a damaged intermediate interval even when the
endpoints agree.

### CPU validation matrix

- Locked Rust workspace including the guest and the deterministic
  full-channel test, 131 passed. With the receiver blocked, the ninth
  reply was still available for ordered synchronous processing. The first
  eight drained in FIFO order.
- The fresh installed distribution passed isolated guest, model, resume,
  replay and license checks. All 26 focused checks passed. The installed
  `run`, `status`, `review` and `--drain` commands, both script help pages
  and shell syntax passed. A separate 174-case run included the five
  profile copy scenarios and guards after uncertain optimization.
- Offline compilation of both HIP kernels for gfx1151 passed. All five
  Triton CPU interpreter cases passed. Reference, compiled, expanded Rust
  and fused decoder configuration, replay and device failure emulation
  passed. No physical device, live graph capture or stream synchronization
  was measured.
- 915 tests passed on four pytest workers. All three sibling cases passed
  separately after replacing the temporary workload generator with a
  shared regression fixture. They cover a short eligible match while the
  first mismatch on another sequence remains pending until pair 11,362.
- 34 of 35 serial tests initially passed, including the 248.55 s endurance
  case and an ordinary CPU profile. The new pressure test assumed the active
  ledger alone governed admission. An ordered visible delivery can still
  be full after a later check retires. The application already handles
  both refusals. Corrected the test to require a saturated queue and
  unchanged admission count, retry the same input and show rejection at
  distinct arrival positions. All 168 serial follow-up cases for pressure,
  review, startup sizing, status and monitoring passed.
  The corrected case passed six consecutive runs alone, each with fresh
  state and real subprocesses. The fix changed only the test. No timed
  comparison ran alongside the validation suite.

### Same-order overlap check

The last archived driver (`b16194b3`) adds `overlap.py`. Start a new
directory per wheel. Give it the directory, `serial` or `overlap`, and
`0` or `1` for detail. The first case uses the experimental wheel,
`serial 0`. Pass that run's `serial0` directory as the final argument to
the other five cases. Use the experimental wheel for all four modes
and the clean wheel for both overlapping modes. Run from the same
checkout as the comparison, with `tests` on the module path.

Warm one real checker first. A cold exploratory pass spent about three
seconds waiting for the first assignment and had no observable shared
service. For the steady check, dispatch the next eight inputs together
and either collect before decoding or collect afterwards. Commit after
the same decode in both cases. Only the instrumented payload can put
worker service and the decode on a common clock. It uses the timestamped
transport. Ordinary replies exercise the direct path.

| Wheel | Collection | Detail | Decode ms | Collect ms | Worker ms inside decode |
| --- | --- | --- | ---: | ---: | ---: |
| `c5c421cd` | before | off | 49.58 | 16.11 | unavailable |
| `c5c421cd` | after | on | 64.58 | 1.42 | 32.77 |
| `c5c421cd` | before | on | 38.80 | 25.35 | 0 of 21.76 |
| `c5c421cd` | after | off | 37.42 | 0.27 | unavailable |
| `01e783ab` | after | off | 38.35 | 0.32 | unavailable |
| `01e783ab` | after | on | 48.46 | 1.48 | 20.58 |

In both instrumented overlapping runs all observed service fit inside
decoding. These are individual observations of concurrency, unsuitable
for a speedup estimate. Each of the six replays required the same work
IDs in the same order, zero remaining obligations, identical 16 events
including roots and next draws, 26 examples applied, one rejected and
model version 3. Event digest
`e894fc73b4daa3ee6857d895596ea2593696a339eaed5ca50cca6da4126c47a6`.

## Clean comparison and decision

The final confirmation used the archived driver at
`b16194b3139a22e64af2e2d8f91ec440da4e59fa` and the installed
`01e783ab` wheel. The later changes through `c1a8efa5` cover profile
capture, tests and study archiving. They do not change the training
code. See group `clean` in [the paired records](mixed.csv). All
tests, builds and other timed trials were stopped for this comparison.

The reference check gave a threshold of 4.39 log points, the larger
of the absolute order medians and the typical absolute paired change.
Require **both** order medians above it and the stratified 95% lower
bound above zero. Use ten fresh alternating pairs for the cleaned
candidate, extending once to fourteen if either order is within one
point of the threshold. Report the extension together with the first
ten, without removing slow or noisy runs. The first candidate served
to choose components and stays separate.

| Order | R s | B s | R CPU | B CPU | R child | B child | R restore | B restore | Throttled ms | Steal ticks |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| RB | 12.486 | 11.005 | 3.938 | 3.132 | 12.518 | 10.980 | 0.359 | 0.424 | 0.0/0.0 | 246.0/200.0 |
| BR | 12.209 | 11.172 | 3.605 | 3.224 | 12.476 | 11.249 | 0.334 | 0.507 | 0.0/0.0 | 260.0/186.0 |
| RB | 12.683 | 12.415 | 3.867 | 3.388 | 12.547 | 13.323 | 0.455 | 0.569 | 0.0/0.0 | 265.0/386.0 |
| BR | 12.434 | 11.382 | 3.826 | 3.433 | 12.175 | 11.401 | 0.369 | 0.436 | 17.2/6.2 | 260.0/286.0 |
| RB | 11.779 | 11.420 | 3.564 | 3.043 | 11.819 | 11.546 | 0.375 | 0.412 | 0.0/0.0 | 247.0/215.0 |
| BR | 12.675 | 12.180 | 3.891 | 3.591 | 12.360 | 12.170 | 0.362 | 0.452 | 0.0/6.2 | 336.0/306.0 |
| RB | 12.266 | 11.946 | 3.856 | 3.393 | 11.754 | 12.075 | 0.384 | 0.428 | 0.0/0.0 | 322.0/303.0 |
| BR | 13.332 | 12.144 | 4.118 | 3.857 | 12.760 | 11.984 | 0.357 | 0.407 | 7.0/0.0 | 322.0/345.0 |
| RB | 12.234 | 11.677 | 3.901 | 3.713 | 11.828 | 11.190 | 0.347 | 0.453 | 6.2/0.0 | 250.0/255.0 |
| BR | 11.861 | 11.444 | 3.584 | 3.346 | 11.926 | 11.585 | 0.340 | 0.463 | 0.0/0.0 | 207.0/266.0 |

Log ratios × 100, median 4.33, orders 3.09 and 8.84, typical absolute 4.33, stratified 95% interval [3.34, 9.09].

| Median per attempt | Reference | Clean candidate |
| --- | ---: | ---: |
| Startup, separate | 1.364 s | 1.325 s |
| Scheduled arrival through final save | 12.350 s | 11.560 s |
| Coordinator process including helper threads | 3.862 s | 3.391 s |
| Coordinator CPU per 1,000 resolved | 3.517 s | 3.088 s |
| Children including shutdown | 12.267 s | 11.566 s |
| Whole tree CPU | 16.041 s | 14.917 s |
| Drain | 9.137 s | 8.581 s |
| Routine save | 73.0 ms | 75.4 ms |
| Final save and close | 185.8 ms | 205.2 ms |
| Restore | 360.6 ms | 443.9 ms |
| State including caches | 48.69 MB | 41.18 MB |
| Parent peak | 307,944 KiB | 313,900 KiB |

All 52 attempts across the three selection groups agreed on scheduled inputs,
99 admissions and retirements, 1,098 new verdicts with the pinned digest,
2,004 reuses, 45,716 pairs, 33,061 executions, 823 eligible entries and
offers, 24 sampled and applied examples and three updates. No failed
workers or undelivered work. The clean groups had one membership root
and all twenty live completion histories differed. Queue samples matched,
peaking at 56. Host load was 1.08–1.31, steal 186–386 ticks per attempt
and throttling 0–17.2 ms. These indicators cannot isolate shared memory
bandwidth, processor frequency or all effects of neighboring VMs.

Scaling the counts by the separate median wall times gives 320,072 vs
341,931 resolved recipients, 239,908 vs 256,293 new eligible entries
and offers, 6,996 vs 7,474 draws and uses and 875 vs 934 steps per
hour. The primary receipts count total uses only. In the separate
ten-second diagnostic window the plain pairs each had 23 first entry
uses and one repeat. These correspond to 8,280 and 360 per hour at that
horizon. In the detailed windows the respective first-use rates were
5,400 and 8,280 per hour. All eight diagnostics had used 23 distinct
entries by drain. Short synthetic rates cannot predict an hour of
training or changes in learning quality.

**Decision for SC-006**. Every clean pair favored the candidate. Median
paired elapsed time fell 4.23% and parent CPU fell 10.43%. Comparing the
two separate wall medians would give a different estimate. The wall
interval excluded zero but reference-first improved by only 3.09 log
points, below 4.39. Neither order met the [extension rule](#confirmation-plan).
In the earlier build it was candidate-first that missed. Whole-tree CPU
improved by 5.35 log points [3.06, 8.43] while restore cost rose by
19.45 log points and the last save by 10.08. These measurements make
the CPU saving credible. The preselected wall outcome remains
**inconclusive** under the agreed order test.

### Selection by responsibility

This is the phase 8 decision, superseded by the [current selection](#current-selection).

| Responsibility | Decision for the branch | Evidence and cost |
| --- | --- | --- |
| Single live owner, admission, claims, validation, publication and retained state | Retain the existing Python owner and SQLite transaction, including the existing Rust primitives. Defer the bundled Rust writer and prepared publication. | Strong CPU reduction for a thousand recipients. The small cases and integrated time did not clear the same test. Do not keep two live SQLite providers. |
| Scheduling and dispatch | Retain durable SQL queues and fixed 256 comparisons. Defer the memory projection and adaptive or wider slices. | Refresh, repair and rebuild absorb part of the claim saving. Wider slices delay short work and increase potential replay. |
| Worker frames and overlap | Retain current Rust-managed worker processes and transport. Defer direct and binary exchanges and the preparation thread. | Direct and binary exchange helped in isolation. Concurrent service is real, but removals did not show a reliable net gain. |
| Draws, sampling, support and optimizer | Retain existing selection, attribution, Python RNG and PyTorch ownership. Defer permits and new per-step storage. | Ordered replay agreed. Additional receipts incur verification, storage, and a device completion wait. Block compression made writes and queries slower. No retrospective attribution. |
| Checkpoint and history | Retain the compatible paired publication, readers and existing restore path. Reject incomplete training bundles. | New validation and history raised restore and final save time. Missing search state must not silently restart a different trajectory. |
| Operator, worker accounting and profile | Keep independent corrections and regression coverage. Keep optional clocks separate from ordinary progress. | Preserve review inputs on profile copies and identify fallback. Avoid double counting disconnected or vacant workers. No claimed speedup. |

**No HIP run is needed for this decision.** A new optimizer event wait,
shared bandwidth on Strix Halo and overlap during device work could
change the candidate's absolute cost. They cannot establish the missing
repeatability of the selected CPU comparison. The retained code introduces
no such wait or device dependency. The workstation, long-run state growth
and learning yield remain unmeasured. A future trial can start from
`c1a8efa5` in this branch's history on separate copies with the
[archived driver and rollback procedure](#reproduction-and-reversal).

## Coverage and limitations

The task checklist tracks work performed, including rejected experiments.
The candidate is retrievable from history. Only the selected path runs in
the final tree. No feature flag switches between owners.

| Requirements | What the checks establish | What survives selection |
| --- | --- | --- |
| FR-001 to FR-003, SC-001 | The candidate ordered claims, evidence, ledger changes and releases under one writer. Faults included duplicate replies, obsolete leases, invalid bounds, failed release and collision. | Current publisher lock, ordered poll groups and transactional replacement claims. The tested native session and its additional incarnation checks are deferred. |
| FR-004 to FR-006, SC-001 | Independent evaluation covered shared work, signed indices, exact failure position, source exhaustion, retries, rewrites and veto. A short solution was available before the other recipient failed at 11,362. | Existing universal evaluation, fallback and background audit. The 1,000-recipient and late-failure cases are permanent regressions. |
| FR-007 to FR-010, SC-002 | Visible-only inputs, hidden changes, donor and support order, cancellation and ordered AdamW replay agreed. Interrupted work had no unearned step. | Existing draw and membership rules and existing historical precision. No new step-history format. The process-loss test checks the next decision and version after recovery. |
| FR-011, FR-012, SC-004 | Actual worker overlap on CPU, fixed and alternate slice costs, blocked queues, replacement, delayed completions and bounded repair were exercised separately. | Existing supervision, startup sizing and admission. Worker occupancy freezes on disconnection or retirement. Settled sizing ignores later windows. |
| FR-013 to FR-015, SC-003, SC-004 | Save, crash, explicit retry, withdrawal, paused work, review, import, historical access and reversal were exercised on private copies. The endurance test checks charges, roots and suspended work across both restarts. | No new file format or migration. Detect partial search bundles and retain pending review ancestry during copying. Scoring stays pinned even if a training resume must fall back. |
| FR-016, SC-007 | CPU, decoder settings, progress and saved-state repair, portable review, historical reads and offline kernel tests were exercised. | Keep all existing device choices. Physical HIP execution, stream completion and memory traffic were not measured. |
| FR-017 to FR-019, SC-005, SC-006 | CPU improved clearly in the shared case and in the mixed process. The small and long fixed cases were uncertain. The clean integrated comparison missed one order threshold. | **No adoption** on CPU savings alone. Publication latency and a median feedback gain are unproven. The live proposal run is a correctness check. |
| FR-020, FR-021, SC-007 | Interruption, digest mismatch, resuming compatible results, redaction, sparse observations, missing clocks, serving prior offers and non-closing queue balances are covered. | Keep optional profile and recovery diagnostics. The portable review excludes individual offers and program data. No claim of universal timing coverage. |
| FR-022, SC-008 | The [decision matrix](#selection-by-responsibility) identifies selected and removed components. Reproduction and rollback use separate directories. | Removed the second SQLite owner, new optimizer wait, alternative protocols, trial controls and drivers. No added Rust exports, CLI modes, dependencies or guest changes. |

Detailed timing observes completion relative to the worker handoff,
including the wait for the next poll. The estimate depends on consistent
monotonic clocks. Only the first queue of a group is charged its shared
release time. The profiling session reads new committed verdict rows
incrementally at observations. It never derives new verdict counts from
guest calls or from the number of distinct sequences. Missing measurements
of work shifted to workers leave the combined CPU charge unavailable.
Neither profile mode nor the archived replay is required to train.

## Selected tree verification

This section verifies the earlier Python selection. The [phase 9
validation](phase-9.md#correctness-and-local-validation) covers the
optimized build now on the branch.

Training and profile code at `ffd91ad9ae561d72ba78f9ed9719dd84188972bc`,
installed release wheel SHA-256
`1385610e38346ff2efd861a64468a62e03de22fd5a94f5e29a16943b929517cd`.
Same guest and toolchain. Source review compared all changes with
`8560932b`, including exports, CLI, ownership inventory, profile consumers,
scripts and tests. The active crate, lockfile, image definition and CLI
match the reference. The production archive continues to own `current.sqlite`
in the Python process under `publisher.lock`. The Rust worker supervisor,
native evaluator, solver, training seal and decoders retain their existing
roles. Temporary inputs, benchmark switches and private logs are absent.

The first post-selection wheel revealed that a damaged generation
could be identified by marker filename in status and number at restart.
Both selected the same usable predecessor. The corrected selector derives
the generation from the validated marker name, including when its contents
are unreadable. Review exports contain only the number and a bounded reason.
The command rehearsal, pinned scoring, fallback and recovery checks were
repeated on the corrected wheel.

- Locked workspace on the selected Rust source, 124 passed. The additional
  candidate-only tests are in the historical implementation.
- Fresh installed-guest and learner check, 26 focused checks and a separate
  set of 150 diagnostics and recovery tests passed. The ordinary environment
  reported the optional NumPy import warning. The kernel environment has
  NumPy and Triton.
- Private stop, status, review preview, start, cancel, drain, retry and
  rollback passed. Each copy advanced from generation 2 to 3 on rollback
  with unchanged starting files and no outstanding work.
- All 864 local pytest cases passed on the corrected installed wheel.
  The four-worker group passed 824 and the serial group passed 34.
  One offline AMD compiler check and five Triton interpreter cases passed
  in their separate environments. The two physical HIP cases were excluded.
  The focused and diagnostic counts above are subsets of this suite.
  The ordinary CPU profile, direct reply and grouped commit clocks,
  unchanged state across ordinary, summary and detailed replay, monitor,
  process death and saturated dispatch passed. The 8,193-owner recovery
  case finished in 261.94 seconds, with the expected counters, receipts,
  database integrity and zero residual reservations. The workstation
  container build and real ROCm traces belong to device validation.

### Cost of the retained changes

The [archived runner](#reproduction-and-reversal) was also used after
the last tests exited, with the reference as arm 0 and the selected
wheel as arm 1. Reproduce by calling `runner.py` with a new private
`"$W/check-retained-wall"` directory, the two interpreters, `6 mixed`
then `10 mixed` for four more alternating pairs. Append
`check-retained-wall` to the list of groups for `summarize.py`.
This checks the overhead of the retained changes on the ordinary
path. It cannot change the separate Rust comparison.

All twenty selected-path attempts matched the same schedule, work,
verdicts, final membership, draws counted, uses, updates and empty
queues as the 52 selection attempts. As before, actual independent
completion order varied. [Individual records](mixed.csv) retain all
observations. Host load was 1.09–1.28, steal 173–455 ticks and throttling
0–49.2 ms per attempt.

| Measure | Reference median | Selected median | Paired log points [95%] | Reference first / selected first |
| --- | ---: | ---: | ---: | ---: |
| Scheduled arrivals through save | 12.144 s | 12.150 s | 1.79 [−2.34, 4.83] | 6.80 / −0.31 |
| Parent CPU | 3.683 s | 3.713 s | 0.59 [−3.75, 5.39] | −2.50 / 3.17 |
| Whole tree CPU | 15.627 s | 15.483 s | 2.66 [−0.27, 4.97] | 5.87 / −0.51 |
| Final drain | 9.092 s | 9.082 s | 3.40 [−3.14, 9.49] | 5.68 / −1.45 |
| Final save and close | 188 ms | 184 ms | −1.31 [−6.27, 10.74] | −1.36 / −1.27 |
| Restore | 360 ms | 344 ms | 4.37 [−1.42, 7.94] | 10.12 / 1.53 |

The apparent 4.83-point advantage over six pairs dropped to 1.79
over ten, with opposite signs by order. Neither an ordinary overhead
nor a speedup was distinguishable. Both state directories were about
48.7 MB. Median parent peak rose by 916 KiB (0.3%). This check does
not constrain overhead with optional collection enabled. It leaves
the selection unchanged.
