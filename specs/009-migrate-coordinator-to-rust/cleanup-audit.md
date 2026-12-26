# Cleanup audit for universal discovery and the Rust coordinator

[Phase 10 checklist](tasks.md#phase-10--remove-superseded-discovery-code-without-changing-behavior) · [Spec 008 decisions](../008-expand-program-discovery/retirement.md) · [Spec 009 decision](results.md#current-selection) · [File inventory](#file-inventory)

**Status** [Phase 10 reconciliation](#phase-10-reconciliation) covers the
implementation and follow-up documentation. The original findings and
inventory describe the tree at
[`a79b97b2`](https://github.com/grugnog/oeis-learn/tree/a79b97b2254d546cd0ae96b9a8d3121388f1fc45).
Read those findings as the pre-cleanup review. The [results](results.md#phase-10-cleanup)
describe the surviving callers, transferred checks and monitor correction.

## Coverage

The review followed the first-parent changes on main and then the open PR
against its updated base. Looking only at the final PR misses the original
evaluator and most of the migration changes.

| Change | Base → head | Files | Added | Changed | Deleted | Lines added / removed |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [#88 · Spec 008](https://github.com/grugnog/oeis-learn/pull/88) | `18b930e4` → `8560932b` | 187 | 64 | 120 | 3 | 38,710 / 11,287 |
| [#90 · Migration](https://github.com/grugnog/oeis-learn/pull/90) | `8560932b` → `4ab6b4bb` | 16 | 4 | 12 | 0 | 1,246 / 118 |
| [#89 · Spec 009](https://github.com/grugnog/oeis-learn/pull/89) | `4ab6b4bb` → `a79b97b2` | 125 | 39 | 86 | 0 | 18,480 / 1,581 |

The three diffs have 328 file changes across 232 paths. Each path has
one row below. The review included deleted code, changed definitions,
test and production references, the installed extension's exports, CLI
entry points and scripts. Static reachability cannot prove that dynamic
calls or old records never reach a branch. The nearby dependencies listed
below extend the review to earlier work where it intersects these changes.

To reproduce a row, use its repository path with each applicable range.
The last command also shows work since this audit.

```bash
git diff --find-renames 18b930e4 8560932b -- src/oeis_learn/evaluation.py
git diff --find-renames 8560932b 4ab6b4bb -- src/oeis_learn/migration.py
git diff --find-renames 4ab6b4bb a79b97b2 -- src/oeis_learn/evaluation.py
git diff --name-status a79b97b2 HEAD
```

## What should disappear

| Finding | Evidence at the audited revision | Required outcome |
| --- | --- | --- |
| Unselected live related search | `Run.edit_proposals` chooses the eligible donor. Only tests call `Run.related_edit`. Its Python dispatch still reaches Rust prefix, feature and visible shortlists. The saved query requests exhaustive ranking. | T137–T139 remove the unused path and index maintenance. Preserve distinct-entry scoring weights, model pins, explanation output, seeded donor choices and original refit receipts. |
| Rejected arithmetic filter | The Rust exclusion test target contains its own producer, checker and timed comparison. Neither matching nor qualification consumes those certificates. | T140 transfers useful cases, archives the original oracle by revision and removes the experiment from normal builds. Preserve the independent end-to-end oracle in `tests/fixtures/evaluation.py`. |
| Private trials inside tests | The long replay reads private exports. The arithmetic panel takes an arm selector. Cache throughput and two fuel traces print results from test processes. | T140–T142 keep portable correctness and endurance cases. Remove the private inputs, selectors and measurements from CI. |
| Retired bit ranking and standalone fitting | The wheel still exports `program_bits` and `COST_VERSION`. Discovery uses token length and supplies the full fit context. The two-field request is used in tests. | T143–T145 remove obsolete interfaces without changing token cost, the visible split, fit keys, fast fitting or Z3. |
| Extra ways to drive the application | `CurrentArchive` inherits `FittedReplay`. The application uses the shared session, worker pool, completion handlers and `Run.drain_step`. Synchronous drivers and eager test group setup are separate. | T146–T152 keep the shared implementation in the wheel. Fixtures may drive it, inject failures and compare against independent expectations. Do not copy the old controller into tests. |
| Old queues and scattered upgrades | Only `visible_order` receives new live deliveries. `Queue::Legacy` is still consulted for receipt, readiness and acknowledgment. Schema repair also runs during ordinary initialization. | T153–T155 isolate older inputs after verification and before serving work. Exercise a mixed queue and interrupted upgrade. No second live queue or writer. |
| Duplicate learner views | `CurrentTraining.training_rows` mirrors `examples`. The live sampler returns entry, structure, verdict and origin. Tests still traverse a separate list or request an unversioned draw. | T156–T157 use one projection and explicit model version, with a separate deterministic test oracle. Keep the Python RNG and tensors. |
| Repeated eligibility decisions | Withdrawal in `compact.py` and admission in native `publication.rs` select and offer winners. Python `linked_proposal` and Rust `linked` both decide recipient scope. | T158–T161 share each live decision. Retain independent proof checks and the full rebuild that detects an incorrect winner. |
| Old connection and import plumbing | Current recovery installs a verified native image. Format-6 checks still authenticate different tables. Migration can reuse a sealed stage, a second catalog and ordered proof workers. | T160–T163 remove unreachable adapters and duplicated live traversal. Preserve the read-only importer and all staged and direct operations. |

## Boundaries to check before deletion

- **Delivery and upgrade.** Fresh work uses `visible_order`. At this
  revision `discovery/delivery.rs` still checks `visible_delivery` first,
  and `migration._pending` counts both. Exercise the mixed queue in
  `tests/test_training_snapshot.py`. Preserve an older pending head ahead
  of a newer ready item, including a crash either side of acknowledgment.
  Resolve historical input on a private, verified copy only. Preserve
  the externally observable order and accounting. If an upgrade needs
  a format change, stop for review.
- **Seals and related search.** `related.saved_search` opens a closed
  current image using `archive_reader.immutable_image` and calls
  `Publisher.verify`. That reaches the Python-connection traversal of
  `current_seal` in `training_seal.rs`. It is still live. Move this caller
  to the same verified read-only native path as other current readers
  before removing the traversal. Preserve sidecar and symbolic link
  refusal. The unscoped format-6 verifier still needs its original table
  order, prefix computation and block digest. All in-tree calls supply
  `"{}"` as the previous seal. Only the unused input for incremental
  continuation is a removal candidate there.
- **Learning.** `_native.TrainingIndex.sample` returns the selected
  structure and origin. Use those keys to check support before dropping
  `_receipts` or `refresh_training`. Tests must still catch stale tickets
  and distinguish sampled, authorized and successfully used draws.
  `training_snapshot.learning_step` is useful for inspecting exact evidence.
  `Publisher.changed_entries` still drives incremental refresh after
  live related search is removed.
- **Transport.** `Endpoint.send_checks` can bypass preparation during
  measurement. A saturated preparation queue can also return the raw
  reply. Keep both inputs to the same consumer, and test the large spill
  path. A local list of frames alone does not prove an adapter is dead.
- **Test-only accessors.** Check `CatalogIndex.residual`,
  `ExecutionPages.resident_bytes`, `PublishedSource.chunk_ranges` and
  `read_chunk`, `ExecutionOwner.demand_verified`, and `Store.commit`,
  `rollback` and `trace`. Move assertions first. Trace is used to prove
  statement order and detect implicit commits. `Store.getlimit` is used
  by migration. `GrammarBatch.minimums` and direct guest execution
  support decoder and installed-wheel checks. Preserve their coverage.
- **Historical spellings.** The novelty key `"trial"`, inactive fields
  of the allocation policy, previous retry receipts, original rule
  identifiers and unknown usage are persisted data. `admit` and
  `cross_admit` still distinguish outcomes in solver profiling.
  `cross_target_mode` in older reports and `trial_allocations` at migration
  are separate from live dispatch. Test the new producer and historical
  readers separately.

## Monitor display finding

The monitor has a stale dependency on the removed cross-target cap.
I passed the installed `Handoffs(detailed=True).snapshot(pool)` to
`worker_lines` in `scripts/monitor-progress.py` with two stand-in pools.
Both an empty pool and one idle worker per lane raised `KeyError: 'cap'`.
The snapshot contains `pools` and `split` without a `cap`. A report with
the historical field and an ordinary row without handoffs both rendered
without an exception. This finding is limited to the monitor reading
detailed reports. It does not establish a training or profiler failure.

Track this as a pre-existing defect during T164. Test a current handoff
report and an older report that carries its own cap. Remove the stale
dependency without inventing a live cap or changing scheduler behavior.
Check the old `worker_comparisons`, `failed_worker_arm` and `question == 8`
display branch for any supported input before retiring study-only parsing.
Keep the monitor's current scaling and worker error summaries. Record any
intentional output correction separately from behavior-preserving cleanup.

## What must keep working

- **Training and operator commands.** Keep `scripts/run-hip.sh`, its
  `--monitor` and detached operation, `scripts/monitor-progress.py`,
  `oeis-learn run` on CPU and HIP, status, list, related, score-model, generation
  benchmarks, catalog construction, review, replay, failure export and
  repair. Fixed and automatic counts, review modes and the explicit
  comparison diagnostic are supported controls on the same system.
- **Device paths.** Keep the Rust reference for CPU and fallback, plus
  `compiled`, `rust-expanded-graph` and `triton-fused-graph`. The unchanged
  modules `writer.py`, `writer_variants.py`, `device_grammar.py`,
  `triton_grammar.py` and `encoder.py` under `src/oeis_learn/` are dependencies.
  Keep the independent Rust grammar checks and offline kernel tests.
- **Profiling.** Keep `scripts/profile-hip.py`, all six `profile_*.py`
  modules, host-only imports, container mounts, capture and copy
  verification, trace and perf collection, resume, review, regroup and
  recovery. `offer_cohort` and `compare_feedback` are documented offline
  tools in the [quickstart](quickstart.md). Preserve old profile input,
  redaction, missing signals and reset handling without restoring old
  matching decisions. Ordinary training must avoid detailed instrumentation.
- **Migration.** The entry point is `oeis-learn migrate` in `cli.py`.
  Preserve `--preview`, `--apply`, `--stage`, `--previous-catalog`,
  progress, worker selection and explicit transfer policy. Follow the
  [activation contract](../008-expand-program-discovery/contracts/operations.md)
  through `format6.py`, source verification, audit links, catalog reader,
  history, learner, inbox, installation and restart. Keep the stopped
  source and approved stage unchanged, including on failure.
- **Recovery.** Keep both standalone and shared-page images. They represent
  different ages of current saves. Preserve paired markers, compressed
  parents, verified fallback, historical scoring and aggregate-only
  histories. Handle older input once at the boundary. Never edit a
  sealed image, regenerate an unknown seed, infer a missing first step,
  promote a capped proof or run a second coordinator to read old state.
- **Build and isolation.** Keep `pyproject.toml`, `Cargo.toml`, `Cargo.lock`,
  `crates/oeis-core/build.rs`, the guest, solver initialization, zlib,
  `configs/catalog.json`, native worker interruption fixtures and the
  CPU and workstation smoke jobs. Check the wheel outside the checkout.
  Temporary files, counters and caches must stay private to each test.

## Larger refactors

These are opportunities to evaluate separately. A cleanup task may use
a small extraction from this list when needed to retire a duplicate.
Avoid coupling a redesign or a new persisted format to Phase 10.

| Area | Opportunity | Main risk and check |
| --- | --- | --- |
| Archive and worker lifetimes | Split `evaluation.py` into the isolated worker, the live archive lifecycle and reply application. Keep the transactional owner explicit. | Interrupt between every write and acknowledgment. Check replay, spool cleanup and parked pins. |
| Training control | Separate the main loop, search and proposal release, and checkpoint capture in `run.py`. Pass one explicit session context to each. | Compare next draws, decoded read-ahead, versions, optimizer acknowledgments and exit saves. |
| Native ledger | Separate durable objects, leases and accounting from PyO3 conversion in `discovery/ledger.rs`. Keep one transaction boundary. | Prove identical pressure, fairness, pin charges and cancellation under faults. |
| SQL and proof rules | Meet the membership, attestation and winner rules at one native write boundary. Use a small typed interface for each operation instead of expanding the SQLite facade. | Keep typed byte fixtures, direct SQL corruption tests and the independent rebuild. |
| Recovery and activation | Share immutable image selection and verification among `state.py`, `migration.py`, review and profile capture. Keep installation and historical reads separate. | Preserve locking, no writes to inspected images, exact rollback and the ability to run the profiler without an installed training package on the host. |
| Review service | Separate inbox and CLI operations from enrollment and completion in `review.py` and `discovery/review.rs`. Give each transition one owner. | Test cancel, restart, re-enrollment, per-recipient links, reservations and ongoing required audits. |
| Monitoring | Define one source of units and counter names for `discovery_windows.py`, `profile_workload.py` and the monitor. Keep strict reader allowlists. | Compare old and current profiles, sparse reports, signed gauges, unavailable intervals and sanitized output. |
| Regression suites | Split the longest recovery and evaluation test files by invariant. Share setup, leaving independent expected results and deliberate corruption local. | Map assertions before and after, compare collection and run isolation-sensitive or timed tests alone. |

## Phase 10 reconciliation

The original audit and the start of cleanup at [`3cccc56f`](https://github.com/grugnog/oeis-learn/tree/3cccc56f936b6553451ab5e524324a1badbf6d08)
differ only in the two task lists and this audit. Each inventory path was
checked against all three original PR ranges and the Phase 10 diff from
`git diff --no-renames --name-status 3cccc56f HEAD`. The inventory keeps
the original line counts for reproduction.

| Original paths | Updated | Unchanged | Removed in Phase 10 | Already absent |
| --- | ---: | ---: | ---: | ---: |
| Root, CI and build inputs | 1 | 6 | 0 | 0 |
| Rust and Rust tests | 32 | 27 | 4 | 2 |
| Python package | 25 | 12 | 0 | 0 |
| Scripts | 2 | 7 | 0 | 0 |
| Python tests and fixtures | 58 | 12 | 1 | 1 |
| Specs | 11 | 31 | 0 | 0 |
| **232 paths** | **129** | **95** | **5** | **3** |

The former arithmetic panel and its three support modules (T140) and
`long_controls.py` (T141) account for the five removals. The retired
`retained_loops.rs`, `shared_execution.rs` and `test_retained_loops.py`
remain absent. The following seven paths complete the diff.

| Additional path | Disposition |
| --- | --- |
| `crates/oeis-core/src/discovery/work.sql` | T154. Embed one current schema in the native library for initialization and verified upgrades. |
| `tests/fixtures/drivers.py` | T147–T149. Drive the real session, dispatch and frozen groups synchronously on disposable inputs. |
| `tests/fixtures/receipts.py` | T146, T156. Inspect persisted events, affected records and use without a live reporting API. |
| `tests/fixtures/seals.py` | T160. Independently encode typed cells, winners, format-6 rows and block hashes. |
| `tests/test_training_seal.py` | T160. Check current and earlier inputs against those encodings. |
| `tests/worker_interrupt.py` | T147, T150. The worker-loss subprocess uses the catalog page fixture. |
| `specs/009-migrate-coordinator-to-rust/cleanup-audit.md` | T135, T169. Preserve the source audit and record the final comparison. |

## File inventory

Paths are relative to the heading. Each PR column gives the Git status
and added/removed lines. A dash means no change in that PR. Task numbers
point to [Phase 10](tasks.md#phase-10--remove-superseded-discovery-code-without-changing-behavior).
A keep decision covers the stated behavior even when a nearby task
simplifies the implementation. Evidence rows preserve historical results.

### Repository root

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `.dockerignore` | M +1 / −0 | — | — | Keep the Docker context exception for the pinned Rust toolchain. |
| `.github/workflows/cpu.yml` | M +2 / −2 | — | — | Keep locked Rust, wheel, CPU, serial and kernel jobs. Check launcher smoke coverage after fixture moves. T167 |
| `.github/workflows/workstation.yml` | M +1 / −0 | — | — | Keep the toolchain trigger and workstation image, trace and worker smoke checks. T168 |
| `.specify/memory/constitution.md` | M +43 / −18 | — | — | Preserve full-source qualification and the search visibility boundary. No constitutional edits. |
| `Dockerfile` | M +4 / −2 | — | M +1 / −1 | Keep Rustup pinning and zlib development headers for the native codec. Check the packaged guest. T167 |
| `README.md` | M +128 / −106 | M +8 / −0 | M +31 / −7 | Reconcile active flags, script names, decoder choices, archived queries and migration examples. T165 |
| `rust-toolchain.toml` | A +6 / −0 | — | — | Keep the pinned compiler and Wasm target. Guest bytes and fuel accounting depend on them. |

### `crates/oeis-core/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `Cargo.toml` | M +1 / −1 | — | M +2 / −2 | Keep SQLite backup, limits, typed conversions, trace, raw JSON, mapping and filesystem features while used. Check each after pruning. T166 |

### `crates/oeis-core/src/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `binding.rs` | M +417 / −299 | — | M +29 / −1 | Remove obsolete cost exports and unscoped fit input. Audit rule exports. Keep grammar, solver, catalog, feature and proof APIs used by shipped paths. T143–T145, T152 |
| `catalog.rs` | M +457 / −306 | — | M +17 / −7 | Keep visible projection, signed sources, cached pages, error isolation and the common digest formatter. |
| `catalog/published.rs` | A +445 / −0 | — | M +2 / −7 | Check `chunk_ranges` and `read_chunk` test access. Preserve authenticated chunks, file identity, seek and exact pair reads. T152 |
| `comparison.rs` | M +468 / −72 | — | M +1 / −2 | Keep shared outcome classification. Frozen witness replay and streaming comparisons have distinct inputs and failure semantics. |
| `discovery/admission.rs` | — | — | A +197 / −0 | Keep proposal deduplication, template promotion and fit decisions. Remove any residual Python reclassification. T146 |
| `discovery/codec.rs` | — | — | A +98 / −0 | Keep bounded zlib and exact historic bytes. A checkpoint page, a parent block and a transport payload have different framing. |
| `discovery/comparison.rs` | — | — | A +54 / −0 | Keep the audit detachment and comparison decisions, including the original-program veto. |
| `discovery/delivery.rs` | — | — | A +132 / −0 | Retire `Queue::Legacy` polling and acknowledgment once verified old deliveries have one safe intake path. T153 |
| `discovery/evidence.rs` | — | — | A +324 / −0 | Check shared evidence fields and policy constants. Preserve native rejection before any write. T161 |
| `discovery/history.rs` | — | — | A +480 / −0 | Keep covered step history, aggregate baseline and origin reconstruction. Use the same link rule as membership. T156, T159 |
| `discovery/learning.rs` | — | — | A +572 / −0 | Remove unused unversioned sampling after fixtures switch. Preserve training permits, reconciliation and failed-update handling. T156–T157 |
| `discovery/ledger.rs` | — | — | A +1176 / −0 | Retire manual test transitions. Keep active reservation, merge on submission, repair and recovery. Isolate older charge backfill. T151, T154 |
| `discovery/membership.rs` | — | — | A +243 / −0 | Share link eligibility and canonical weights without weakening independent support validation. T159, T161 |
| `discovery/mod.rs` | — | — | A +44 / −0 | Prune registrations and visibility after binding removals. Retain all modules with live callers. T166 |
| `discovery/publication.rs` | — | — | A +348 / −0 | Share winner, offer and withdrawal semantics. Preserve re-attestation and ordered prefix updates during import. T158 |
| `discovery/receipt.rs` | — | — | A +76 / −0 | Retain context, checksum and output limits. Check test-only list adapters after replay extraction. T150 |
| `discovery/recovery.rs` | — | — | A +440 / −0 | Preserve native installation, freeze, marker and ledger verification. Move only verified input conversion to one boundary. T154, T160 |
| `discovery/review.rs` | — | — | A +807 / −0 | Confine old scan cursor translation to input. Keep ordering, reservations, bounded pages and cancellation. T163 |
| `discovery/schedule.rs` | — | — | A +130 / −0 | Keep SQL-backed admission pacing, runnable accounting, fairness and refill. No alternate scheduler found. |
| `discovery/session.rs` | — | — | A +226 / −0 | Keep publisher lock, incarnation, event ordering, grouped success and bounded preparation thread. Test saturation. T150 |
| `discovery/store.rs` | — | — | A +553 / −0 | Trim unused connection facade methods after tracing migrations, SQL fault tests, trace and rollback. Keep typed spooling and native backup. T152, T160 |
| `discovery/workers.rs` | — | — | A +101 / −0 | Keep issued contexts, one-time preparation and retirement on worker loss. Check stale and duplicate replies. T150 |
| `donors.rs` | M +357 / −1 | — | M +10 / −0 | Remove `VisibleIndex`, anchors and neighbor lookup used by rejected live ranking. Retain `Donors` and AST features. T139 |
| `fit/mod.rs` | M +6 / −4 | — | — | Formatting changes only. Keep fast fitting followed by the selected solver and bounded retries. |
| `grammar.rs` | M +115 / −75 | — | — | Retire `COST_VERSION`, `encode_bits`, `decode_bits` and stranded cost helpers after porting coverage. Protect edits and token grammar. T143 |
| `identity.rs` | A +206 / −0 | — | M +25 / −9 | Keep domain framing, canonical integer and frozen binding checks. Share production identity recipes. T161 |
| `lib.rs` | M +2 / −4 | — | M +1 / −0 | Keep discovery and related exports. Verify deleted modules stay absent after cleanup. T166 |
| `matching.rs` | M +3 / −405 | — | — | Keep the thin matching module and its shared result type. The old index builder is gone. |
| `matching/evaluation.rs` | A +574 / −0 | — | — | Audit `CatalogIndex.residual` and `ExecutionPages.resident_bytes` test hooks. Retain shared execution, paging, checkpoints and visible probes. T149, T152 |
| `matching/ranges.rs` | A +536 / −0 | — | — | Remove residual inspection only if its invariants move to native tests. Preserve signed ranges, layout order and span safety. T152 |
| `related.rs` | A +461 / −0 | — | — | Retire mutable shortlist postings, reference counts, prefixes, refresh and lookup-only APIs. Preserve immutable scoring, frequencies and explanations. T139 |
| `retained_loops.rs` | D +0 / −160 | — | — | Already deleted. The old loop pool has no live registration. |
| `runtime.rs` | M +194 / −109 | — | M +61 / −3 | Keep pooled Wasmtime, fresh limits per input and exact execution ownership. Check detached test wrappers. T152 |
| `runtime/budget.rs` | A +223 / −0 | — | — | Check the test-only `demand_verified` convenience against the bounded tier engine. Retain exhaustion snapshots and retry limits. T152 |
| `runtime/pages.rs` | A +729 / −0 | — | M +24 / −18 | Keep shared SQLite execution pages, resident cache, pinning and corruption recovery. Protect pressure and storage error checks. |
| `score.rs` | M +38 / −389 | — | — | Keep visible scoring and reporting bands. The old capped qualification path has already been removed. |
| `score/checks.rs` | A +803 / −0 | — | — | Keep exact ordered progress, sparse witnesses, retries and per-recipient gaps. Check independent evidence parity. T161 |
| `shared_execution.rs` | D +0 / −205 | — | — | Already deleted. Shared answers now belong to the execution owner and page store. |
| `simplify/casts.rs` | M +69 / −0 | — | — | Keep bound range proofs and disjoint literal handling. Check load cost, laziness and both bounds. T144 |
| `simplify/locals.rs` | M +97 / −0 | — | — | Keep guarded removal of dominated stores and unused locals. Preserve traps, slot maps and loop-write invalidation. |
| `simplify/mod.rs` | M +54 / −12 | — | — | Fold duplicate policy dispatch into the current engine. Preserve baseline selection and historical rule identities. T144 |
| `tested_cache.rs` | M +3 / −2 | — | — | Preserve checked cache insertion and exact-key equality. No alternative cache introduced here. |
| `training_seal.rs` | M +95 / −2 | — | M +86 / −22 | Retire unused continuation input. Move the saved query before consolidating current traversal. Keep the format-6 verifier. Keep independent `REBUILD`. T160 |
| `workers/binding.rs` | M +222 / −16 | — | M +124 / −103 | Prune adapters made obsolete by the replay move. Keep scheduler, supervisor, bounded receiver and typed failures. T150 |
| `workers/scheduler.rs` | M +41 / −61 | — | M +1 / −1 | Keep batch validation, active handles, fairness and requeue order. Optional cross-target dispatch is already gone. |
| `workers/scheduler/obligation.rs` | A +242 / −0 | — | M +4 / −1 | Prune manual split construction when no longer needed. Keep scope, inclusion, union, encoding and successor validation. T151 |
| `workers/supervisor.rs` | M +50 / −2 | — | M +23 / −1 | Keep deadline supervision, fair chunking and queue-full recovery. Trace both prepared and unprepared replies. T150 |
| `workers/transport.rs` | M +153 / −15 | — | M +196 / −0 | Factor common frame validation only with coverage of malformed headers, fragments, reordering, pressure and spills. T150 |

### `crates/oeis-core/tests/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `catalog.rs` | M +242 / −10 | — | — | Preserve signed indices, full original authentication, source changes and chunk boundary tests. Move internal checks beside the reader if needed. T152 |
| `comparison.rs` | M +170 / −29 | — | — | Preserve already-frozen comparison cases and checks beyond the former cap. Keep expected results independent of production output. |
| `discovery.rs` | — | — | A +40 / −0 | Keep writer reincarnation and reply segmentation regressions. T150 |
| `fitting.rs` | M +126 / −25 | — | — | Keep bounded fitting, wide terms and distinct valid assignments. Recheck any synthetic-only controls after T145. |
| `language.rs` | M +69 / −21 | — | — | Replace old bit round trips with canonical token and malformed input cases. Preserve grammar and edit invariants. T143 |
| `qualification.rs` | M +263 / −40 | — | — | Keep ordered progress, independent eligibility, suspension and retry coverage. Add any useful former proof cases here. T140 |
| `related.rs` | A +158 / −0 | — | — | Remove shortlist index assertions only. Keep collisions, role identities, feature weights, locations needed for witnesses and exact ties. T139 |
| `runtime_contract.rs` | M +362 / −58 | — | — | Preserve fresh-guest equivalence, budget changes, malformed frames and identity tests when narrowing test access. T152, T161 |
| `simplification.rs` | M +353 / −30 | — | — | Remove diagnostic prints and bit-ranking assertions. Retain typed guards, generated programs, fuel shifts and strict token cost. T142–T144 |
| `simplifier-boundaries.jsonl` | M +4 / −0 | — | — | Keep reproducible semantic and resource boundary witnesses used by both Rust suites. Historic IDs identify evidence. |
| `support/exclusion.rs` | A +221 / −0 | — | — | Retire the checker for unselected certificates after extracting any applicable regression. T140 |
| `support/producer.rs` | A +263 / −0 | — | — | Remove the experimental arithmetic producer with its test target. Preserve actual execution counterexamples. T140 |
| `support/proofs.rs` | A +248 / −0 | — | — | Remove arm timing, private panel parsing, signatures and synthetic arm comparison. T140 |
| `support/rewrites.rs` | A +53 / −0 | — | — | Keep seeded rewrite generators. They cover the shipped simplifier independently of the exclusion study. |
| `visible_exclusion.rs` | A +302 / −0 | — | — | Remove the stand-alone exclusion target after transferring unique signed, overflow, cycle and fuel cases. T140 |
| `workers.rs` | M +19 / −20 | — | — | Preserve scheduling, failed sends, unconsumed batch requeue and order checks. |

### `scripts/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `monitor-progress.py` | M +140 / −14 | — | M +10 / −0 | Trace the obsolete cap read and comparison-only branch. Keep streaming, historical reports, resets and terminal behavior. T164 |
| `profile-hip.py` | M +75 / −63 | — | — | Keep all CLI modes, image checks, stopped-source selection, tools and host/container invocation. T164 |
| `profile_capture.py` | M +119 / −8 | — | M +109 / −13 | Preserve file and generation pins, review inbox handling, optional perf and isolated attempt recovery. T164 |
| `profile_recovery.py` | M +15 / −1 | — | M +5 / −0 | Keep restart and evidence compatibility checks, fallback generation and missing-data semantics. T164 |
| `profile_report.py` | M +36 / −14 | — | M +55 / −4 | Keep interval attribution, process coverage, trace reduction and historical field reading. Isolate inactive producer names. T164 |
| `profile_review.py` | M +20 / −7 | — | M +18 / −2 | Preserve archive validation, redaction and independent offline rebuild. Restrict old policy labels to reading evidence. T164 |
| `profile_roofline.py` | M +15 / −0 | — | — | Keep verification payload accounting distinct from hardware bandwidth and existing device measurement controls. T164 |
| `profile_workload.py` | M +363 / −10 | — | M +185 / −21 | Separate historical counter labels from active metrics. Keep offline cohort utilities, solver attribution and verifier summaries. T164 |
| `run-hip.sh` | M +51 / −16 | — | — | Preserve run, monitoring, signals, operator overrides, automatic and fixed worker counts and pinned image checks. T168 |

### `specs/008-expand-program-discovery/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `checklists/requirements.md` | A +58 / −0 | — | — | Keep the original requirements review as evidence of scope. |
| `comparisons.md` | A +217 / −0 | — | — | Keep range and alternative index measurements. Do not restore candidate implementations. |
| `contracts/evaluation.md` | A +190 / −0 | — | — | Keep visible isolation, exact checks, shared work and independent recipient evidence as regression criteria. |
| `contracts/operations.md` | A +234 / −0 | M +30 / −0 | — | Preserve activation, prior-catalog checks, saved queries and staged migration behavior from both PRs. T162 |
| `contracts/validation.md` | A +141 / −0 | — | — | Keep independent oracle, correctness, evidence and isolation requirements. |
| `convergence.md` | A +225 / −0 | — | — | Retain adjudicated convergence findings and examples of false positives. |
| `data-model.md` | A +126 / −0 | — | — | Keep the original state transition and identity model. Use it to verify migrated lineage. T159 |
| `measurements.md` | A +366 / −0 | — | — | Preserve baseline data, inputs and denominators for interpreting historic comparisons. |
| `plan.md` | A +157 / −0 | — | — | Retain the implementation plan as history. Follow the later accepted choices. |
| `policy-evidence.md` | A +451 / −0 | — | — | Retain the solver and proposal allocation evidence. No policy rerun or new default. |
| `proofs.md` | A +161 / −0 | — | — | Point reproduction of the excluded arithmetic design at the archived test target and original implementation. T140 |
| `quickstart.md` | A +176 / −0 | M +51 / −6 | — | Check runnable qualification, replay and migration examples after fixture cleanup. Preserve staged commands. T165 |
| `related-evidence.md` | A +266 / −0 | — | — | Preserve the basis for keeping the incumbent donor while retaining saved related search. T137 |
| `research.md` | A +324 / −0 | — | — | Keep design alternatives and references as history. |
| `results.md` | A +1644 / −0 | — | — | Preserve measured results and distinguish earlier trial commands from current operator instructions. |
| `retirement.md` | A +49 / −0 | — | — | Reconcile the claimed live shortlist retirement, proof oracle location and remaining migration dependencies. T139, T140, T165 |
| `rewrite-freeze.json` | A +94 / −0 | — | — | Preserve the exact rewrite preregistration, including source digests. |
| `rewrite-receipt.json` | A +879 / −0 | — | — | Preserve the original measured rewrite outcomes and registration link. |
| `rewrites.md` | A +487 / −0 | — | — | Keep simplification choices, resource judgments and rule provenance. T144 |
| `scoping.md` | A +398 / −0 | — | — | Keep scope and evidence used to choose the investigation. |
| `spec.md` | A +485 / −0 | — | — | Preserve user stories and accepted requirements, including late checking and background audit semantics. |
| `tasks.md` | A +552 / −0 | — | — | Leave completed phases intact. Point follow-up work to the single open checklist in Spec 009. T165 |

### `specs/009-migrate-coordinator-to-rust/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `checklists/requirements.md` | — | — | A +56 / −0 | Keep scope review and quality record. |
| `components.csv` | — | — | A +211 / −0 | Keep component timings, work counters and roots as evidence. No runtime consumer needed. |
| `contracts/coordination.md` | — | — | A +170 / −0 | Keep the owner, transaction, handoff and exposure rules. Apply them to transport consolidation. T150 |
| `contracts/learner-recovery.md` | — | — | A +166 / −0 | Preserve the learner and recovery contract. Refresh any source line links moved during cleanup. T165 |
| `contracts/validation.md` | — | — | A +166 / −0 | Retain command, historical input, CPU validation and profiling expectations. T136, T168 |
| `data-model.md` | — | — | A +157 / −0 | Keep durable state, ownership, identity and transition definitions as acceptance criteria. |
| `feedback.json` | — | — | A +2320 / −0 | Preserve feedback and adaptive comparison results. Their keys are measurement labels. |
| `learning.json` | — | — | A +242 / −0 | Preserve history and grouping measurements and producing build IDs. |
| `mixed.csv` | — | — | A +73 / −0 | Preserve the initial mixed comparison, including inconclusive and negative evidence. |
| `phase-9-pairs.csv` | — | — | A +45 / −0 | Keep all repeated end-to-end pairs and order controls behind the selected coordinator. |
| `phase-9-replay.csv` | — | — | A +205 / −0 | Keep component replay comparisons and exact-work evidence for the optimized build. |
| `phase-9.md` | — | — | A +435 / −0 | Keep profiling and selection rationale, including unmeasured hardware effects and rejected changes. |
| `plan.md` | — | — | A +231 / −0 | Keep original responsibilities and implementation plan. No change to discovery or training objectives. |
| `quickstart.md` | — | — | A +235 / −0 | Check live test names, launcher examples and offline reader APIs. Preserve pinned historical reproduction links. T164–T165 |
| `research.md` | — | — | A +292 / −0 | Keep research, prior evidence and alternatives. No production selectors needed. |
| `results.md` | — | — | A +740 / −0 | Record final closure against existing selections without rewriting earlier decisions or data. T169 |
| `scoping.md` | — | — | A +70 / −0 | Preserve the decision context for the Rust migration. |
| `spec.md` | — | — | A +411 / −0 | Keep functional and success criteria. Apply FR-022 to the production surface and reproducibility record. |
| `tasks.md` | — | — | A +379 / −0 | Add Phase 10 and its dependencies. Track implementation only after the checks run. T169 |
| `workers.json` | — | — | A +1326 / −0 | Preserve worker balance and scheduling evidence. No study runner in the wheel. |

### `src/oeis_learn/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `__init__.py` | M +1 / −6 | — | — | Keep constants, solver validation and the deliberate Z3 preload. An unused-import scan alone would remove ABI setup. |
| `allocation.py` | A +85 / −0 | — | — | Keep the selected draws. Isolate unused prior streams and fixed policy fields from the active decisions. T155 |
| `archive_reader.py` | M +30 / −82 | — | — | Preserve read-only stopped source access and historical archive rejection on live start. T162 |
| `attribution.py` | M +160 / −186 | — | — | Remove `admission_events` and rejected `related_origin` construction. Keep solver diagnostics, attribution and historical counters. T138, T146 |
| `autoscale.py` | — | — | M +2 / −0 | Preserve settled sizing and pause-safe accounting. Automatic and fixed configuration share the scheduler. |
| `checkpoint_pages.py` | A +102 / −0 | — | M +17 / −4 | Keep authenticated shared ranges, bounded expansion and raw current generations. Neither disk representation is a spare writer. |
| `cli.py` | M +56 / −23 | M +6 / −0 | — | Preserve the public commands, defaults, constraints, migration flags and explicit historical selection. T136, T168 |
| `compact.py` | M +135 / −347 | M +34 / −7 | M +3 / −52 | Share activation and withdrawal preference and offer logic with Rust. Keep atomic publication and verified schema setup. T154, T158 |
| `discovery_windows.py` | M +98 / −9 | — | M +22 / −1 | Keep portable bands, active clocks, signed changes and coordinator gauges. Consolidate field definitions with profile consumers. T164 |
| `evaluation.py` | A +1248 / −0 | — | M +87 / −96 | Extract fixture-only drivers, isolate upgrades and prune unused views. Preserve the worker, live session, review, explicit retry, grouped completion and fallback. T148–T150, T153–T154, T157 |
| `evidence.py` | M +294 / −76 | M +40 / −0 | M +1 / −1 | Share live key construction and policy constants. Keep independent receipt validation, prefix reassessment, model checks and bounded migration reuse. T161–T162 |
| `format6.py` | A +387 / −0 | M +18 / −9 | — | Keep format-6 read-only reconstruction, checked indices, original capped evidence, guest verification and membership proof. T162 |
| `handoffs.py` | M +22 / −20 | — | — | Keep opt-in handoff and queue observations. Check service accounting against profile and ordinary runs. T164 |
| `learning.py` | M +36 / −12 | — | M +59 / −29 | Preserve PyTorch updates, ordered versioned draws, accelerator completion checks and learned retrieval scores. T156–T157 |
| `listing.py` | M +133 / −337 | — | — | Keep saved list and related presentation, generation, tiers, filters and JSON output. Compare pinned examples. T137 |
| `matching.py` | M +374 / −42 | M +3 / −3 | — | Drop eager construction in batch registration. Keep saved identity revalidation, compiled work reopen and converted fits. T149, T155 |
| `migration.py` | A +806 / −0 | M +174 / −89 | M +7 / −4 | Preserve both input readers, approvals, direct and staged installation and reconstruction. Isolate historical-only record shapes such as `trial_allocations`. T153, T162 |
| `migration_checks.py` | — | A +156 / −0 | — | Keep one checker for serial and ordered worker execution. Check bounded batches, stamp changes and failure cancellation. T162 |
| `migration_io.py` | — | A +123 / −0 | — | Keep batching, audit-before-link order and progress. Verify the append shortcut against normal publication. T158, T162 |
| `migration_stage.py` | — | A +219 / −0 | M +5 / −3 | Preserve manifest pinning, stage reuse, private prompt copy and native restore. No second live SQLite connection. T162 |
| `native_workers.py` | M +68 / −46 | — | M +101 / −13 | Prune synchronous-only adapters once proven unused. Keep prepared, inline, measured and large staged messages with the same exact limits. T150 |
| `novelty.py` | M +5 / −3 | — | M +3 / −10 | Keep the frozen `trial` tag in duplicate keys and current template receipts. Separate its persisted spelling from executable policy. T155 |
| `obligations.py` | A +614 / −0 | — | M +106 / −394 | Remove manual ledger mutations from the Python surface. Centralize verified upgrades, preserving reservations, pressure and real repair. T151, T154 |
| `publication.py` | A +399 / −0 | M +10 / −4 | M +75 / −72 | Prune inspection wrappers, share winner and supporter logic, preserve independent reading and verification. T146, T156, T158–T161 |
| `qualification.py` | M +413 / −282 | — | M +1 / −2 | Keep full-source verification, resource tiers and probes required for replay. Check band and coverage parity. T161 |
| `related.py` | A +446 / −0 | — | — | Remove live selection and incremental shortlist state. Keep the exhaustive generation-pinned reader and all score and explanation modes. T138 |
| `retained.py` | M +85 / −27 | — | M +9 / −0 | Keep real donor parents, assignment lineage, original refit validation and compressed checkpoints. Isolate earlier receipt decoding. T137, T155 |
| `review.py` | A +1000 / −0 | — | M +85 / −302 | Keep operator mailbox, follow and finite review. Consolidate legacy scan handling and membership link selection. T159, T163 |
| `rewrite.py` | M +301 / −247 | — | M +1 / −1 | Keep bound selection, comparison, supplemental witnesses and original fallback. Share rule-version resolution with the engine. T144 |
| `rewrite_failures.py` | M +302 / −93 | — | — | Retire test-only `affected_records` inspection. Keep actual revocation, original recheck, export and independent frozen replay. T146, T159 |
| `rewrite_metrics.py` | M +49 / −51 | — | — | Keep rule-level semantic and resource effects separated by training and review. Preserve monitor data. T164 |
| `run.py` | M +419 / −433 | — | M +100 / −69 | Remove `related_edit`, `page` and fixture-only `drain` after caller migration. Preserve every operator loop and RNG transition. T138, T147, T155 |
| `state.py` | M +538 / −1015 | — | M +222 / −120 | Keep paired selection, historical readers, model validation and fallback. Confine input conversion to verified data. T154–T155, T160 |
| `tested.py` | M +137 / −6 | — | — | Retain process-local and durable storage in the same cache hierarchy. Check authenticated reuse, quarantine and eviction. |
| `timing.py` | M +14 / −2 | — | M +3 / −1 | Keep phase and coordinator clocks behind opt-in controls. Preserve sparse normal accounting. T164 |
| `training_snapshot.py` | M +165 / −85 | — | M +102 / −60 | Remove unused training list and convenience methods. Preserve native index, versioned permit, history lookup and `offer_usage`. T156–T157 |
| `workers.py` | M +43 / −276 | — | M +10 / −3 | Keep supervision, fast callbacks, solver isolation, evaluation and recovery worker. Trim fixture-only dispatch around the same real path. T145, T150 |

### `tests/`

| Path | #88 | #90 | #89 | Disposition and task |
| --- | --- | --- | --- | --- |
| `README.md` | M +9 / −1 | M +1 / −0 | M +10 / −0 | Document canonical fixtures, selected commands, retirement of private trials and isolation of long cases. T165, T167 |
| `conftest.py` | M +2 / −40 | — | — | Keep shared host isolation and environment setup. Remove unused setup after test driver extraction. T166 |
| `fixtures/admission.py` | M +30 / −93 | — | — | Use one fitted input builder for current admissions. Open frozen work explicitly for tests that need execution. T149 |
| `fixtures/catalog.py` | M +71 / −24 | — | — | Preserve realistic signed catalog, Git and source controls. Reuse these for long synthetic inputs. T141 |
| `fixtures/decoder.py` | M +20 / −19 | — | — | Replace run conveniences while keeping independent masks, step checks, actual decoder variants and rollback. T147, T152 |
| `fixtures/evaluation.py` | A +231 / −0 | — | M +10 / −0 | Keep the independent exact evaluator, malformed-source handling and shared recipient expectations. Add transferred cases. T140 |
| `fixtures/format6.py` | A +190 / −0 | — | — | Keep the isolated predecessor fixture. It creates migration input only. Keep it out of production and training. T160, T162 |
| `fixtures/learner.py` | M +32 / −11 | — | — | Align the learner fixture with versioned sampling and one frozen group builder. Preserve an independent expected draw order. T149, T156–T157 |
| `fixtures/long_controls.py` | A +96 / −0 | — | — | Remove private export paths, fixed witness digests and custom reader after replacing unique cases. T141 |
| `fixtures/profile.py` | M +23 / −0 | — | — | Keep independent historical and current report fixtures with mixed membership and missing fields. T164 |
| `fixtures/publication.py` | A +45 / −0 | — | M +9 / −0 | Reuse one setup for sealed payloads and evaluation, independent of the winner query. T149, T158 |
| `fixtures/queues.py` | — | — | M +7 / −2 | Keep deterministic queue handles for backpressure, gate and retirement tests. T150 |
| `fixtures/visible.py` | A +19 / −0 | — | — | Preserve visible-only batch inputs and hidden-data separation. Share setup with the selected evaluator. T149 |
| `test_admission_cases.py` | M +221 / −111 | — | — | Migrate replay calls to fixtures. Keep signed admission, cold restore and early and late disagreement cases. T148 |
| `test_archive_transfer.py` | M +99 / −8 | — | — | Replace candidate-only live dispatch tests with steady donor selection, refit, mutation and universal recipient checks. T137 |
| `test_autoscale.py` | M +89 / −4 | — | M +48 / −4 | Replace convenience calls where used. Keep sizing, delayed-completion attribution, pause and worker-loss tests. T147 |
| `test_catalog_offsets.py` | M +49 / −46 | — | M +3 / −0 | Keep offset and signed term alignment, authentic source identity, cached failures and catalog profile tests. |
| `test_checkpoint_timing.py` | M +56 / −29 | — | — | Drive real checkpoint deadlines and final updates without the old page helper. Keep interrupted saves and clock checks. T147 |
| `test_comparison_rates.py` | M +210 / −189 | — | — | Share fitted fixtures. Verify diagnostic opt-in, rewrite policy identity, full audits, pauses and signed rates. T144, T149 |
| `test_cross_target.py` | M +52 / −622 | — | — | Keep universal off-target publication and distinct evidence for equal prompts. Rename around the invariant if clearer. T147, T157 |
| `test_decoder_variants.py` | M +47 / −0 | — | M +4 / −6 | Preserve all variants, CPU resume and writer RNG. Keep model fakes on the production sampling contract. T156, T167 |
| `test_discovery.py` | M +85 / −83 | — | — | Switch standalone fit and run helpers. Retain ordered solver, replay, visible-only refinement and discovery assertions. T145, T147 |
| `test_discovery_review.py` | A +252 / −0 | — | — | Keep enrollment, disabled and offline review, starvation, rotation and per-job budgeting. T163 |
| `test_dispatch_counts.py` | M +29 / −63 | — | M +2 / −0 | Keep actual queue, pause and dispatch accounting. Replace fixture-only driving. T147, T150 |
| `test_evaluation_recovery.py` | A +1213 / −0 | — | M +148 / −13 | Move replay drivers out of production. Split large recovery tests by invariant. Preserve exact interruption, pressure, real-guest oracle, parked repair and history. T148, T153–T157 |
| `test_extended_qualification.py` | A +416 / −0 | — | — | Replace private controls and manual activation. Keep extension, speculative gap, exhaustion, long-source and late-stop regressions. T141, T151 |
| `test_installed_guest.py` | M +1 / −1 | — | — | Keep the out-of-tree installed guest and native export check. Update assertions only for verified internal removals. T166–T167 |
| `test_learning.py` | M +177 / −142 | — | M +112 / −17 | Use versioned sampling, direct observable usage and current projection. Preserve permit timing, failed updates and exact seeded order. T156–T157 |
| `test_list_solutions.py` | M +120 / −427 | — | M +2 / −1 | Keep saved listing, alternatives, tier and keyword filters, generation and damage rejection. T168 |
| `test_migration.py` | A +248 / −0 | — | M +28 / −0 | Preserve format-6, current and relocated source paths, rollback and authenticated read-only behavior. T162 |
| `test_migration_fast.py` | — | A +347 / −0 | M +2 / −3 | Keep ordered serial and parallel proof equivalence, SQL trace, stage tamper, inbox and activation tests. T152, T158, T162 |
| `test_model.py` | M +82 / −10 | — | M +4 / −3 | Keep learner model doubles contract-shaped. Preserve padding, EOS, raw scores, evaluation mode and version pins. T137, T156 |
| `test_obligations.py` | A +366 / −0 | — | M +255 / −18 | Port manual split and merge setup to native tests or production transitions. Keep byte counts, coalescing, stale leases, actual full storage, rollback and older reservations. T151, T154 |
| `test_paired_recovery.py` | A +291 / −0 | — | M +320 / −0 | Preserve image selection, cold digest parity, marker damage, historical scoring, unknown first steps and pre-install rejection. T154–T155, T160 |
| `test_profile_accounting.py` | M +244 / −6 | — | M +39 / −0 | Replace replay setup. Preserve queue balances, signed changes, abandonment, service counts and histogram units. T148, T164 |
| `test_profile_collection.py` | M +117 / −27 | — | M +184 / −0 | Keep stopped state, pinned inputs, resource capture, review dependencies and generation selection. T164 |
| `test_profile_recovery.py` | M +25 / −0 | — | M +46 / −0 | Preserve resumed capture across failures, valid slow and zero-yield attempts and compatibility checks. T164 |
| `test_profile_review.py` | M +76 / −20 | — | M +76 / −1 | Update fixture drivers. Keep historical review, privacy, off-host validation and controlled cohort comparisons. T148, T164 |
| `test_profile_runtime.py` | M +5 / −5 | — | M +65 / −0 | Keep sparse clock gating, worker overlap, training continuation and profile-only wait attribution. T164 |
| `test_progress_monitor.py` | M +130 / −0 | — | M +17 / −0 | Preserve standalone monitor, historical periods, resets, resource alerts, delivery and operator blockers. T164 |
| `test_proposal_receipts.py` | A +310 / −0 | — | M +39 / −0 | Remove experimental retrieval tags and selection tests. Preserve stale versions, parent evidence, original refits, retry provenance and hidden-input isolation. T137, T155 |
| `test_provenance.py` | M +137 / −0 | — | M +6 / −0 | Keep pinned publication, source revision and domain-separated identity bytes independent of the live writer. T161 |
| `test_publication.py` | A +193 / −0 | M +26 / −0 | M +110 / −23 | Replace `Publisher.events` inspection. Preserve SQL trace, rollback, typed rows, membership events, conflict and donor tie checks. T146, T158–T160 |
| `test_qualification_reuse.py` | M +89 / −223 | — | — | Switch eager setup to reopened frozen work. Preserve proven-prefix-only continuation and rejection of stale reuse. T149, T161 |
| `test_random_proposals.py` | M +51 / −6 | — | M +38 / −0 | Keep deterministic visible streams, frozen allocation keys, template promotion, corrupt and unsupported policy rejection. T155 |
| `test_recovery.py` | M +137 / −842 | — | M +49 / −4 | Keep exact next draws, optimizer and usage crash boundaries, transient failure and verified fallback. T155–T157 |
| `test_related.py` | A +240 / −0 | — | M +2 / −2 | Remove live refresh and shortlist-only cases. Retain pinned exhaustive saved queries, duplicate support, model scores, omissions, stable ordering and CLI errors. T137–T139 |
| `test_retained_loops.py` | D +0 / −143 | — | — | Already deleted. Keep retained parent coverage in the active suite. |
| `test_retained_parents.py` | M +15 / −22 | — | — | Preserve compressed parent, original lineage, perfect encoding reuse and trusted restoration. T155 |
| `test_retirement.py` | M +57 / −95 | — | — | Keep public command and archive retirement checks. Test packaging and dependencies through observable invariants. T166 |
| `test_review_recovery.py` | A +960 / −0 | — | M +196 / −0 | Replace `affected_records` and replay helpers. Preserve durable mailbox, canceled or changed work, scopes, original restoration and finite review. T146, T148, T163 |
| `test_rewrite_failures.py` | M +550 / −213 | — | — | Replace inspection helpers. Keep semantic failure versus exhaustion, replay, quarantine, fallback and delayed revocation. T144, T146 |
| `test_search.py` | M +99 / −38 | — | — | Replace standalone fitting and page calls. Preserve capacity, retry seeds, selected edits, RNG order and saved policy. T145, T147 |
| `test_shared_execution.py` | M +96 / −135 | — | — | Keep executable and budget identity, exact cache contents and late comparison differences. The old shared execution module is gone. |
| `test_signature_scaling.py` | M +41 / −50 | — | M +1 / −2 | Remove throughput printing and timing-only repetitions. Assert exact reuse, unrelated row reads and collision behavior under scoped fit input. T142, T145 |
| `test_status.py` | M +104 / −48 | — | — | Retain current status, saved configuration, subprocess launcher, historical command and damaged publication coverage. T168 |
| `test_strategy_attribution.py` | M +55 / −33 | — | M +1 / −2 | Preserve source and recipient attribution, one first credit, repeat and indirect credit. Use the live classifier. T146 |
| `test_tested_cache.py` | M +66 / −90 | — | — | Keep cache scope, invalidation and instrumentation overhead tests. Preserve explicit profile-only timing. T164 |
| `test_tiered_qualification.py` | M +165 / −461 | — | M +1 / −1 | Update replay and projection access. Keep evidence bands, deadlines, legacy input and unlimited source checks. T148, T157 |
| `test_trace_hip.py` | M +13 / −21 | — | — | Keep profiler trace, aggregate and per-role attribution, shared pages and optional HIP observation. T164 |
| `test_training_snapshot.py` | M +104 / −129 | — | M +153 / −4 | Replace shortcut refresh and sampling. Add mixed legacy delivery upgrade tests and preserve changed-entry, FIFO, history and binding checks. T153, T156–T159 |
| `test_universal_evaluation.py` | A +881 / −0 | — | M +104 / −5 | Share frozen group and driver fixtures. Keep independent exhaustive parity, SQL boundaries and full worker drain under interruptions. T148–T150 |
| `test_verification_receipts.py` | A +725 / −0 | — | M +82 / −8 | Preserve source substitution, exact receipts, sparse observations, resident cache pressure and historical origin checks. T152, T159–T161 |
| `test_visible_index.py` | M +131 / −71 | — | — | Move inspection-only residual assertions to native tests if dropping the binding. Preserve layout, complete coverage and corruption checks. T152 |
| `test_worker_observability.py` | M +27 / −53 | — | M +2 / −0 | Replace convenience calls. Preserve real deadlines, wait attribution, handoff, balance and native wake metrics. T147, T164 |
| `test_worker_recovery.py` | M +139 / −14 | — | M +34 / −0 | Preserve child loss, dispatch rejection, cancellation, deadline and durable resume checks. T150 |
| `test_worker_replay.py` | M +31 / −6 | — | M +33 / −0 | Replace local replay driver. Keep large synchronous payload parity where relevant, mixed queues, prefix order and owner close. T148, T150 |
| `test_worker_signature_reuse.py` | M +70 / −199 | — | — | Update training view assertions. Preserve stage-specific identity, independent checks and unfinished-result rejection. T157 |
| `test_worker_transport.py` | M +163 / −58 | — | M +168 / −0 | Preserve framing, forged and oversized replies, spillage, supervisor preparation and real worker replacement tests. T150 |
| `test_writer_replay.py` | M +8 / −3 | — | M +58 / −0 | Replace duplicate list access. Keep pending draw reconciliation, grouped singleton, saved RNG and version replay. T156–T157 |
| `worker_fixture.py` | M +1 / −11 | — | — | Update synthetic worker fitting to scoped requests. Keep the interruption gate, deterministic process faults and subprocess imports. T145, T150 |
| `workstation_smoke.py` | M +6 / −2 | — | — | Keep installed image, guest, trace and profiled save and reopen smoke checks. T168 |
