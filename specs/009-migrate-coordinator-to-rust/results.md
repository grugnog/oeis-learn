# Discovery coordinator study

[Protocol](contracts/validation.md) · [Scope](spec.md) · [Decision inputs](research.md)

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
#### Live-file access and retained readers (T005)

| Caller | Authoritative effect | Candidate owner |
| --- | --- | --- |
| `evaluation.FittedReplay`, `CurrentArchive` | Open live work under `publisher.lock`, WAL/NORMAL, configuration, proposals, counters, comparisons, decisions, source stamps, templates, training summary and ordered deliveries. The reserve, update and release triggers maintain `visible_load`. | Bundled SQLite through `Store` |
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
