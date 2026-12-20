---
description: "Implementation tasks for Spec 006, whole-system profiling for discovery"
---

# Tasks — Whole-system profiling for discovery

**Branch** `006-profile-whole-system`

[Spec 006](spec.md) · [Plan](plan.md) · [Research](research.md) · [Evidence model](data-model.md) · [Collection](contracts/collection.md) · [Review](contracts/review.md) · [Quickstart](quickstart.md)

Each task names a repository-relative file. `[P]` identifies independent work
within a group listed below. Story labels follow the specification. Field links
use the entity and field names in the evidence model, including the singular
names of records described in prose.

Use the existing Linux, Python, PyTorch and Rust project. Keep the default
writer, scheduling, qualification, comparison coverage and durable formats
unchanged. Write each new CPU test first and verify that it detects the
missing behavior before implementing it. **Only Phase 6 uses the workstation.**

## Phase 1 — Setup

**Goal** Establish a reproducible CPU baseline and test inputs.

- [X] T001 Use the CPU setup in `specs/006-profile-whole-system/quickstart.md`. Run `tests/test_trace_hip.py` and `tests/test_dispatch_counts.py` with the existing native extension. Record the checkout, tool versions and baseline outcomes in the local test log.
- [X] T002 [P] Extend the catalog and temporary state fixtures in `tests/conftest.py` with a stopped format-6 save, buffered work, scoring companion, history, index, caches and sidecars. Provide independent before/after file inventories and a fixed sequence of worker completions.
- [X] T003 [P] Add deterministic clock, process, resource and trace builders in `tests/fixtures/profile.py` for the simulated schedule in `specs/006-profile-whole-system/quickstart.md`. Include valid and missing tool outputs and known event order without requiring elevated privileges, a GPU or private data.

**Checkpoint** The baseline and synthetic inputs work without access to a workstation installation.

## Phase 2 — Foundational prerequisites

**Goal** Agree on the identities, time boundaries and evidence shared by
capture, attribution and review. Complete this phase before any user story.

- [X] T004 [P] In `tests/test_profile_collection.py` exercise profile identity, option normalization, attempt numbering, incompatible dependencies and invalid receipt transitions under simulated time.
- [X] T005 [P] In `tests/test_profile_accounting.py` exercise window clipping, mixed clocks, counter resets, zero denominators, missing data, censored delays and known histogram ranks across report boundaries.
- [X] T006 [P] Define the versioned run manifest and pass records in `scripts/profile_capture.py`. Separate stable identity inputs from observation times. [`Profile.schema version`, `Profile.profile ID`, `Profile.source manifest digest`, `Profile.code and image digests`, `Profile.runtime and hardware`, `Profile.normalized options`, `Profile.schedule`, `Profile.creation time`](data-model.md#profile-pass-and-attempt) · [`Pass.kind`, `Pass.requested duration`, `Pass.timing mode`, `Pass.required inputs`](data-model.md#profile-pass-and-attempt)
- [X] T007 [P] Define the shared clock conversion and window validation helpers in `scripts/profile_report.py`. Use them to separate measurement, warm-up and trailing observations. [`Clock.source`, `Clock.unit`, `Clock.resolution`, `Clock.anchor pairs`, `Clock.estimated transformation`, `Clock.residual bounds`](data-model.md#clock-window-and-measurement) · [`Window.bounds`, `Window.pass and attempt ID`, `Window.phase`, `Window.settings period`, `Window.active clock scope`, `Window.endpoint IDs`, `Window.covered subintervals`, `Window.drop counts`, `Window.timing uncertainty`, `Window.active seconds`](data-model.md#clock-window-and-measurement)
- [X] T008 Implement the attempt lifecycle and terminal validation in `scripts/profile_capture.py`, including an explicit outcome for a pass that never started. [`Attempt.pass ID`, `Attempt.attempt number`, `Attempt.current stage`, `Attempt.start and end`, `Attempt.stage intervals`, `Attempt.terminal result`, `Attempt.measurement validity`, `Attempt.capture completion`, `Attempt.source verification`, `Attempt.reusability`](data-model.md#profile-pass-and-attempt)
- [X] T009 Add typed metric records and compatible histogram subtraction and percentile bounds to `scripts/profile_report.py`. Route all later reductions through the same missing-value and unit checks. [`Measurement.metric ID`, `Measurement.dimensions`, `Measurement.unit`, `Measurement.population`, `Measurement.window`, `Measurement.value`, `Measurement.numerator`, `Measurement.denominator`, `Measurement.provenance`, `Measurement.quality`, `Measurement.reason`](data-model.md#clock-window-and-measurement) · [`Measurement.count`, `Measurement.sum`, `Measurement.minimum`, `Measurement.maximum`, `Measurement.fixed histogram edges`, `Measurement.counts`, `Measurement.overflow`, `Measurement.percentile bounds`](data-model.md#clock-window-and-measurement)
- [X] T010 Run the new foundational cases in `tests/test_profile_collection.py` and `tests/test_profile_accounting.py`. Verify the host helpers import from a standard-library-only environment and scripts mounted at `/tools` can load without host-only imports.

**Checkpoint** Capture and reporting agree on valid records and can reject
incompatible evidence before computing a rate.

## Phase 3 — US1 · Collect a representative profile in one visit (P1, MVP)

**Goal** Extend the existing command with a safe, resumable schedule and a
shareable record of what it captured. Covers FR-001, FR-002, FR-003, FR-004
and the export part of FR-015.

**Independent test** Start with a stopped CPU save, simulate the full schedule,
interrupt a diagnostic and resume twice. Check every outcome, source hashes,
reuse counts and the ZIP. Change an input and verify refusal. A failed
publication must never qualify as a successful run (SC-001, SC-002).

### Tests

- [X] T011 [P] [US1] Exercise the [collection contract](contracts/collection.md) in `tests/test_profile_collection.py`. Test default and standalone schedules, actual gates, worker settling, overrides, invalid options, blocked dependents and exit codes. Inject interruption, failed tools, low space, a slow save, damaged raw data and a missing report. Assert exact retry counts and ownership-safe cleanup.
- [X] T012 [P] [US1] Extend `tests/test_trace_hip.py` with source and mount refusals, active locks, symlinks, overlapping roots, SQLite sidecars, changed catalog and image mismatches. Update the stopped CPU test for resume, missing py-spy and ZIP output. Preserve the explicit `--ordinary-timing off` baseline and the internal selected-region interface.
- [X] T013 [P] [US1] In `tests/test_recovery.py` exercise first-live identity mismatch, failed shutdown, missing or stale bundles, shared hourly/exit publication, multiple drain saves and absent post-save training. Check each case against the real saved summary.
- [X] T014 [P] [US1] Test the [portable handoff](contracts/review.md#portable-handoff) in `tests/test_profile_review.py`. Seed sensitive canaries in raw traces and logs, then check every allowed member, digest, status, gap and redaction in complete and partial exports. Force optional compaction and mandatory overflow.

### Implementation

- [X] T015 [US1] Implement disjoint path checks, exclusive output locking and the shared nonblocking writer lock in `scripts/profile_capture.py`. Adapt `source_files` from `scripts/profile-hip.py` with the digest helpers in `assessment/sampler_files.py`. Check the managed selection and full inventory before copying and again under lock on success or failure. [`Source.launch selection`, `Source.catalog revision`, `Source.file inventory`, `Source.state`, `Source.history`, `Source.indexes`, `Source.caches`, `Source.sidecars`, `Source.relative role`, `Source.size`, `Source.SHA-256`](data-model.md#profile-pass-and-attempt)
- [X] T016 [US1] Adapt `prepare`, `invocation` and `checkpoint` in `scripts/profile-hip.py` for isolated sparse copies and per-attempt mounts. Keep the source unmounted and the catalog read-only. Check the copied files before opening SQLite, then use `src/oeis_learn/archive_reader.py` on the copy to verify the exact head, bundle and first live identity. [`Source.run ID`, `Source.archive head`, `Source.bundle hash`](data-model.md#profile-pass-and-attempt)
- [X] T017 [US1] Build the [pass schedule](contracts/collection.md#inputs-and-schedule) in `scripts/profile_capture.py`. Resolve launcher settings, revision and image ID without changing the installed pin. Record scoped capability, permission and interference checks, including instrument versions. [`Pass.capability results`, `Pass.dependency keys`](data-model.md#profile-pass-and-attempt) · [`Attempt.tool versions`](data-model.md#profile-pass-and-attempt)
- [X] T018 [US1] Drive `capture` in `scripts/profile-hip.py` from live reports. Require warm-up, fresh decode and optimizer activity and a settled split. Reuse that split for full-run diagnostics, time each gate separately and check for 65 active minutes, a routine save and a later update. Mark shorter or incomplete windows as interval-only. [`Pass.effective worker counts`](data-model.md#profile-pass-and-attempt) · [`Attempt.coverage`](data-model.md#profile-pass-and-attempt)
- [X] T019 [US1] Separate Python sampling, shape capture, selected ROCm tracing and calibration execution in `scripts/profile-hip.py`. Run each scheduled operation from its own verified inputs, retain shape evidence if attach fails and report unavailable native or training instruments explicitly until wired in Phase 4. Keep the CPU path free of Podman and ROCm.
- [X] T020 [US1] Verify normal stop, drain and profiler flush in `scripts/profile-hip.py`. Match exit status, terminal saved report, last live generation, identity, published head and file digest using the [lifecycle rules](contracts/collection.md#source-and-lifecycle). Preserve shared and multiple publication cases. [`Attempt.exit and save evidence`, `Attempt.failures`](data-model.md#profile-pass-and-attempt)
- [X] T021 [US1] Journal each attempt in `scripts/profile_capture.py` using atomic output and directory sync. Publish a selected receipt only after validating required files and checks. Retain failed attempts and an inventory of local raw evidence. [`Attempt.raw file inventory`](data-model.md#profile-pass-and-attempt) · [`Pass.selected attempt ID`](data-model.md#profile-pass-and-attempt) · [`Artifact.attempt`, `Artifact.logical role`, `Artifact.byte size`, `Artifact.schema or format`, `Artifact.digest`, `Artifact.record ranges`, `Artifact.retention`, `Artifact.sensitivity`](data-model.md#profile-pass-and-attempt)
- [X] T022 [US1] Add independent 30-second progress and transition reports in `scripts/profile_capture.py` with stage, total, last live update, estimates, overruns and free/used storage. Reserve shutdown space, bound settling, gate startup and flush, and handle cancellation or low space through normal stop. Verify ownership before cleanup. [`Attempt.owner identity`](data-model.md#profile-pass-and-attempt)
- [X] T023 [US1] Implement same-command resume in `scripts/profile_capture.py` following [resume and failure](contracts/collection.md#resume-and-failure). Reconcile abandoned starts, rehash source and artifacts, recheck capabilities, invalidate only affected work, restart partial passes on fresh copies and regenerate missing reports from intact captures.
- [X] T024 [US1] Implement the versioned `review.zip` writer in `scripts/profile_review.py`. Export only allowed fields and anonymous evidence references, giving reasons for empty sections. Retain raw evidence locally. Apply the documented reduction order, validate the closed ZIP against 30 MiB and preserve repackaging after export failure.
- [X] T025 [US1] Connect `main` and `collect` in `scripts/profile-hip.py` to the new lifecycle. Validate mode, durations, worker options, timing and counter flags before capture. Preserve `--seconds N -- …` for `tests/workstation_smoke.py`. Report every pass outcome and the required exit code. When evidence is available, write local summaries, the coverage verdict, sharing notice and archive location.
- [X] T026 [US1] Run the CPU collection, recovery and export cases in `tests/test_profile_collection.py`, `tests/test_trace_hip.py`, `tests/test_recovery.py` and `tests/test_profile_review.py`. Run the two short CPU capture commands in `specs/006-profile-whole-system/quickstart.md` and inspect reuse and interval-only coverage.

**Checkpoint** Demonstrate collection and resume on CPU. The compact export
identifies unavailable measurements. Detailed attribution and offline ranking
follow in US2 and US3 before the first full workstation run.

## Phase 4 — US2 · Explain what delayed the next useful result (P1)

**Goal** Connect ordinary throughput to work, waits, host resources, storage
and device activity. Covers FR-005, FR-006, FR-007, FR-008, FR-009, FR-010,
FR-011, FR-012 and FR-013.

**Independent test** Feed known proposals and timed events directly into
the collectors and reducers. Identify assignment, service, receipt, training,
GC and storage delays, reconcile exclusive wall time within 1% and reproduce
the known trace union. Compare the same fixed CPU continuation with timing
off, summary and detailed instrumentation (SC-001, SC-003, SC-004, SC-005).

### Tests

- [X] T027 [P] [US2] Test [ordinary accounting](contracts/review.md#reconstruct-ordinary-progress) in `tests/test_profile_accounting.py`. Require 10 submissions/s for 1,000 submissions in 100 active seconds including a 10-second save. Cover inherited work, every source, recipients, retries, skips, cache hits, first credit, zero activity, late receipts and split settings.
- [X] T028 [P] [US2] Extend `tests/test_search.py` with fixed draws and completion order across a real update, buffered release, save and restart. Compare versions, ordered proposals, model and optimizer state, RNG, training draws, pending work, comparisons, qualification and next release. Check nested timing, GC by thread and generation, censored gaps and transient-only reporting.
- [X] T029 [P] [US2] In `tests/test_recovery.py` inject known selection, restoration, storage, commit, export and rotation delays. Exercise a save spanning reports, resumption, drain and watchdog suspension. Assert each publication's interruption and post-save update are counted correctly.
- [X] T030 [P] [US2] Extend `tests/test_dispatch_counts.py` with controlled eligibility, busy worker, serialization, transport, coalesced wake, late collection and refill delays. Include a batch with a published audit member before timeout, replacement, PID reuse and duplicate or trailing replies. Assert per-stage distributions and unchanged deadlines.
- [X] T031 [P] [US2] Exercise cache and catalog cost attribution in `tests/test_tested_cache.py` and `tests/test_catalog_offsets.py`. Check hot versus durable reads, version changes, validation failure, eviction, lock delay and missing deltas after worker loss without changing results.
- [X] T032 [P] [US2] In `tests/test_learning.py` distinguish page and batch versions, cached input bypasses, encoder stages, target preparation, loss, backward and optimizer events. Assert identical training behavior and detect any added ordinary device synchronization.
- [X] T033 [P] [US2] Extend `tests/test_trace_hip.py` with per-role Python and native samples, namespace mapping, scheduler delays, blocked threads, stale PIDs, missing symbols and device sensors, throttling, shared pages and stacked disks. Assert uncertainty survives reduction.
- [X] T034 [P] [US2] Test [device timelines](contracts/review.md#cross-check-the-critical-path) in `tests/test_profile_device.py` using synthetic RocPD and PyTorch events. Cover drift, dropped markers, empty or truncated gates, missing training, concurrent issuers, zero IDs, early starts, duplicate copies and edge gaps. Require 60 ms busy, 10 concurrent and 40 idle for the SC-005 example.

### Ordinary work and saves

- [X] T035 [US2] Add transient summary timing to `src/oeis_learn/timing.py` and select it for the ordinary profile in `scripts/profile-hip.py`. Extend `CoordinatorTiming` with exclusive wall and thread CPU totals, inclusive call distributions, explicit residuals and bounded pause evidence. Charge nested main-thread GC once and show helper GC separately. Keep token tracing, tensor hooks and the watchdog outside ordinary timing. [`Span.parent`, `Span.thread`, `Span.work reference`, `Span.begin and end`, `Span.thread CPU readings`, `Span.reason`](data-model.md#time-and-resources) · [`GC.generation`, `GC.thread`](data-model.md#time-and-resources)
- [X] T036 [US2] Observe `submit`, `accept_hits` and `verified` in `src/oeis_learn/run.py` and reuse `DiscoveryEvents.record` from `src/oeis_learn/attribution.py`. Connect original and recipient work before dispatch strips context. Read decisions after they occur. [`Proposal.session`, `Proposal.cursor`, `Proposal.source`, `Proposal.route`, `Proposal.originating cursor`, `Proposal.page`, `Proposal.proposal model version`](data-model.md#work-and-outcomes) · [`Outcome.item`, `Outcome.cause`, `Outcome.stage`, `Outcome.cache disposition`, `Outcome.acceptance`, `Outcome.qualification band`, `Outcome.source`, `Outcome.route`](data-model.md#work-and-outcomes)
- [X] T037 [US2] Balance fitting, visible matching, independent checks and acceptance in `src/oeis_learn/workers.py` and `src/oeis_learn/run.py`. Observe dispatch, audit publication, receipt and retry independently. Retain completed members and classify late, duplicate or unresolved replies. [`Job attempt.proposal or recipient`, `Job attempt.stage`, `Job attempt.retry number`, `Job attempt.pool`, `Job attempt.worker incarnation`, `Job attempt.batch`, `Job attempt.member`](data-model.md#work-and-outcomes) · [`Stage.opening outstanding items`, `Stage.new entries`, `Stage.terminal exits`, `Stage.closing outstanding items`, `Stage.residual`](data-model.md#work-and-outcomes)
- [X] T038 [P] [US2] Time archive selection, verification, loading and restoration through first update in `src/oeis_learn/run.py` and `src/oeis_learn/state.py`. Start before `Archive.candidates`. Separate recurring active work from initialization and drain.
- [X] T039 [P] [US2] Expose bounded aggregate catalog and index lookup, read and validation counters in `crates/oeis-core/src/catalog.rs`, `crates/oeis-core/src/matching.rs` and `crates/oeis-core/src/binding.rs`. Reuse native counters where available and preserve the hot path.
- [X] T040 [P] [US2] Observe hot and durable hits, validation, invalidation, eviction, lock waits and write delays at `TestedStore` boundaries in `src/oeis_learn/tested.py`. Keep stage deltas from failed operations identifiable.
- [X] T041 [US2] Follow each save through `src/oeis_learn/run.py`, `src/oeis_learn/state.py`, `src/oeis_learn/compact.py` and `src/oeis_learn/training_snapshot.py`. Associate durability, WAL growth and sampled memory with the interrupted work. Preserve drain and watchdog behavior. [`Publication.generation`, `Publication.trigger`, `Publication.capture`, `Publication.pack`, `Publication.write`, `Publication.sync`, `Publication.commit`, `Publication.verification`, `Publication.export`, `Publication.rotation`, `Publication.bytes`, `Publication.peak sample`, `Publication.last and next useful work`](data-model.md#work-and-outcomes)
- [X] T042 [US2] Emit profile-only counters through `Run.report` in `src/oeis_learn/run.py`. Extend `scripts/profile_report.py` using the shared `benchmark_window`, `occupancy_window` and `failure_window` in `src/oeis_learn/discovery_windows.py`. Report submissions, tokens and updates per active second. Break down first qualifications by band, source and route per active hour and per million submissions. Show service per completion and work per submission. Flag unexplained balances and invalid capacity fractions.
- [X] T043 [US2] Rebuild the native extension from `crates/oeis-core/Cargo.toml`. Run the ordinary cases in `tests/test_profile_accounting.py`, `tests/test_search.py` and `tests/test_recovery.py`. Verify unchanged continuation and the expected phase totals before introducing detailed probes.

### Worker, CPU and training attribution

- [X] T044 [US2] Instrument existing `SolverConnection` frame, relay, wake-lock, poll, owner drain and handler boundaries in `src/oeis_learn/workers.py` for diagnostics. Take bytes from the original serialization and track empty polls, wake reasons, contention and batch membership. [`Frame and wake.direction`, `Frame and wake.connection`, `Frame and wake.frame sequence`, `Frame and wake.bytes`, `Frame and wake.member set`, `Frame and wake.relay and wake IDs`](data-model.md#work-and-outcomes)
- [X] T045 [US2] Extend `src/oeis_learn/handoffs.py` and `src/oeis_learn/workers.py` to separate eligibility, preparation, transfer, batch wait, execution, reply, notification, collection, handling, replacement and refill. Carry CPU and wall intervals, apply the watchdog cutoff and isolate unattributed cache deltas. Leave the scaler's inputs unchanged.
- [X] T046 [P] [US2] Expand `Samples` in `scripts/profile_report.py` for one-second process, thread, pool, cgroup and machine observations including scheduler delay, wait channel, pressure, faults, reclaim, private/shared memory, physical storage, clocks, power and thermal limits. Flag aggregate RSS and competing workloads. [`Resource sample.scope`, `Resource sample.role`, `Resource sample.identity`, `Resource sample.timestamp`, `Resource sample.counters or gauges`, `Resource sample.units`, `Resource sample.sensor cadence`, `Resource sample.coverage`](data-model.md#time-and-resources)
- [X] T047 [P] [US2] Attach host perf to the native pass’s learner process tree in `scripts/profile_capture.py`. Match host and container IDs by namespace, role and start tick. Include existing threads, workers and replacements. Resolve symbols against matching builds and report permission, attachment and loss gaps without broadening privileges.
- [X] T048 [P] [US2] Split training and generation spans in `src/oeis_learn/learning.py`, `src/oeis_learn/encoder.py`, `src/oeis_learn/writer.py` and `src/oeis_learn/run.py`. Separate page release, draw, packing, upload, chunk and sequence encoding, generation, labels, prediction, loss, clearing, backward and AdamW. Link optimizer return to the first transfer attempt in `upload_features`. [`Training batch.session`, `Training batch.update sequence`, `Training batch.page links`, `Training batch.versions consumed and published`, `Training batch.draw and example counts`, `Training batch.shape group IDs`](data-model.md#work-and-outcomes)
- [X] T049 [US2] Enable resource samples during each learner pass in `scripts/profile-hip.py` and retain 20 Hz idle-inclusive Python samples and handoffs in the Python pass. In `scripts/profile_report.py` rank those wall samples separately from native running time by role and site. Distinguish fitting, solving, execution, simplification, qualification, data access and allocation. Reconcile runnable, blocked and unknown time with sampled pressure.
- [X] T050 [US2] In `scripts/profile_report.py` combine stage timings with pool availability, assignment, service, queue depths and deferrals. Report each delay’s interval, count and p50/p95/p99 bounds, plus message and batch sizes. Link delayed proposals and training batches to relevant sites and isolate missing, warm-up and trailing samples.

### Device timeline and integration

- [X] T051 [US2] In `scripts/profile-hip.py` bracket the existing rocprofv3 selected region and an independent PyTorch CPU/CUDA activity gate. Start the latter on a real update via `src/oeis_learn/learning.py` and `CoordinatorTiming.trace` in `src/oeis_learn/timing.py`. Record actual coverage, allocations, padding and partial steps. Bracket start, middle and end markers with monotonic timestamps and capture margins.
- [X] T052 [US2] Stream RocPD and PyTorch records in `scripts/profile_report.py`. Fit and check marker clocks, clip to proven coverage, and link launches, transfers and autograd by scoped IDs, validated issuer/parent fallback and forward-thread sequence. Preserve signed delays, unmatched work and uncertainty. [`Trace activity.clock`, `Trace activity.interval`, `Trace activity.kind`, `Trace activity.device`, `Trace activity.stream`, `Trace activity.issuer`, `Trace activity.correlation and parent keys`, `Trace activity.batch`, `Trace activity.operation`, `Trace activity.optional byte count`](data-model.md#time-and-resources) · [`Dependency.rule`, `Dependency.confidence`](data-model.md#time-and-resources)
- [X] T053 [US2] Replace the longest-gap shortcut in `scripts/profile_report.py` with a clipped interval sweep. Separate union, concurrency, kernel/copy and API/device overlap, deduplicate payloads and reconcile covered time. Retain every idle interval ≥10 ms with host work and the next supported dependency. Aggregate shorter gaps and mark unknown coverage. [`Gap.neighboring activities`, `Gap.outstanding submissions`](data-model.md#time-and-resources)
- [X] T054 [US2] Attach the aligned per-pass work, resource, pause and device records to `scripts/profile_review.py`. Keep same-pass evidence links in both directions, show where observations end and compare independent passes by work mix and rates only.
- [X] T055 [US2] Run the Phase 4 tests, including `tests/test_dispatch_counts.py` and `tests/test_profile_device.py`. Repeat fixed-order CPU replay in `tests/test_search.py` across all observation modes. Record timing distributions with and without summary observation and resolve any unexplained behavior change before progressing.

**Checkpoint** A reviewer can locate a known delay from the ordinary totals
or the underlying site, reproduce the example durations and identify the
unexplained remainder without a GPU.

## Phase 5 — US3 · Decide which improvements merit a trial (P2)

**Goal** Calibrate representative operations and rebuild an evidence-based
ranking offline. Covers FR-014, FR-015, FR-016 and FR-017.

**Independent test** Give the reviewer only a synthetic compact archive
with serial, overlapping and hidden work, contradictory samples and missing
traffic counters. Reproduce rates, ceilings, scenario bounds and ranking.
Revise an assumption offline while preserving the original conclusion and
inputs (SC-003, SC-006, SC-007, SC-008).

### Tests

- [X] T056 [P] [US3] In `tests/test_profile_device.py` test [calibration](contracts/review.md#roofline-and-speed-of-light) on CPU with seeded operator inputs, actual gradients and simulated counter outputs. Check selection, layout, units, contention, timeout and missing dispatches. Require the 200 operations/s ceiling and withhold measured saturation without traffic data.
- [X] T057 [P] [US3] Test the [offline review contract](contracts/review.md) in `tests/test_profile_review.py`. Rebuild from ZIP alone at realistic volume. Exercise exact counts, displayed precision, serial 1.11×, fully hidden zero gain, a changing critical path, stable ties, missing coverage, unsupported extrapolation and preservation of original evidence after revision.
- [X] T058 [P] [US3] Test the review CLI in `tests/test_trace_hip.py` with the standard library alone. Reject capture options, existing destinations, malformed or duplicate members, unsafe paths, altered hashes, excessive expansion, invalid schema, units, references and nonfinite data. Check output files and absence of capture subprocesses.

### Calibration and measured limits

- [X] T059 [US3] Extend diagnostic shape observation and selection in `scripts/profile_roofline.py`. Collect metadata before stack attachment, remove hooks before timed sampling and retain frequent, high-work and tail cases by family with coverage and a digest. [`Calibration group.operator`, `Calibration group.direction`, `Calibration group.dtype`, `Calibration group.dimensions`, `Calibration group.layout`, `Calibration group.padding`, `Calibration group.gradient needs`, `Calibration group.occurrence count`, `Calibration group.selection reason`](data-model.md#time-and-resources)
- [X] T060 [US3] Implement seeded synthetic replays in `scripts/profile_roofline.py` for projections, attention, normalization, embeddings, forward and backward training and optimizer updates. Match strides, precision, padding and gradient paths. Separate dispatch from warmed synchronized service and retain per-trial spread. [`Calibration group.modeled work and bytes`, `Calibration group.repetitions`, `Calibration group.timing domain`](data-model.md#time-and-resources)
- [X] T061 [US3] Extend `bandwidth_test` and `calibrate` in `scripts/profile_roofline.py` with single-core and multicore host copy, bidirectional pinned transfers, device copy and matched compute. Repeat device measurements with controlled CPU traffic. Record actual pressure and distinguish copy bytes from transfer payload. [`Calibration group.pressure`](data-model.md#time-and-resources)
- [X] T062 [US3] Probe supported activity, memory, cache and stall counters in `scripts/profile_roofline.py`. Use an isolated writable directory per replay. Validate dispatch rows, scope and units. Preserve unsupported and truncated observations separately from modeled traffic. [`Calibration group.counter readings`](data-model.md#time-and-resources)
- [X] T063 [US3] Connect calibration to the selected shape digest and environment in `scripts/profile-hip.py` and `scripts/profile_capture.py`. Enforce the five-minute default, memory limits and bounded explicit `--pmc` trials. Reuse verified results on resume and preserve ordinary evidence on replay failure.
- [X] T064 [US3] Compute arithmetic intensity, achieved rate, both Roofline ceilings and resource utilization in `scripts/profile_review.py`. Compare compatible measurements only, use bytes/s for pure movement and flag ratios above reference for investigation. Retain every input needed for offline recalculation.

### Findings and independent review

- [X] T065 [US3] Build the FR-005 through FR-014 coverage table in `scripts/profile_review.py`. Connect measured bottlenecks to ordinary work and distinguish recurring, startup and isolated costs. Preserve conflicting evidence and ineligible or unbounded findings. [`Finding.stable ID`, `Finding.area`, `Finding.evidence references`, `Finding.population`, `Finding.frequency`, `Finding.exposed time`, `Finding.reason unknown`, `Finding.alternatives`, `Finding.limitations`, `Finding.decision`](data-model.md#findings)
- [X] T066 [US3] Implement speed-of-light scenarios in `scripts/profile_review.py`. Recompute the limiting path for 10%, 25% and 50% cost reductions, respecting service floors and simultaneous work. Bound savings by exposed ordinary time, reject unsupported whole-run estimates and rank recurring opportunities by descending upper bound on time saved at 25% reduction, breaking ties by stable ID. Never sum overlapping gains. [`Finding.limiting path`, `Finding.overlap group`, `Finding.capacity assumptions`, `Finding.scenario inputs`, `Finding.bounds`](data-model.md#findings)
- [X] T067 [US3] Complete the portable export in `scripts/profile_review.py` with capacity trials, opportunity inputs and evidence references. Implement the bounded streaming reader for the seven versioned members, enforcing the 256 MiB expanded limit and schema, digest, type, size and cross-record checks before use.
- [X] T068 [US3] Render `summary.json`, `review.md` and per-pass SVGs in `scripts/profile_review.py` from validated inputs. Show aligned lanes, clock errors, missing intervals, top-down time, bottom-up sites and rankings. Identify both revisions and preserve original results when assumptions change. [`Revision.evidence manifest`, `Revision.analysis version`](data-model.md#findings)
- [X] T069 [US3] Add `--review ARCHIVE --output NEW_DIR` to `scripts/profile-hip.py`. Dispatch before capture setup, use the same offline reducer as the local report and keep the reader independent of the installation, Torch, raw files and external tools.
- [X] T070 [US3] Run `tests/test_profile_device.py`, `tests/test_profile_review.py` and `tests/test_trace_hip.py`. Review a synthetic archive from a separate directory with raw data unavailable. Match the original ordering, reproduce the sensitivity examples and document a changed assumption in the test output.

**Checkpoint** From the archive alone, distinguish a useful trial from
a hidden cost or a question requiring better evidence.

## Phase 6 — Polish and cross-cutting validation

**Goal** Validate the integrated workflow on CPU, collect once, then assess
the actual evidence. Only T073 needs HIP.

[Workstation assessment](results.md) · [Measurement tables](measurements.md)

- [X] T071 Update `README.md` and `specs/006-profile-whole-system/quickstart.md` for the implemented defaults, prerequisites, storage and privacy guidance, interruption recovery, limitations and offline review. Preserve the historical Spec 004 and 005 workflows.
- [X] T072 Complete the CPU rehearsal in `specs/006-profile-whole-system/quickstart.md`. Run the four focused modules, the full non-HIP pytest suite and `cargo test --locked -p oeis-core`. Check the real short capture, unchanged resume, simulated failure matrix and offline rebuild. Resolve correctness or packaging failures before scheduling HIP.
- [X] T073 Run the [single HIP profile](quickstart.md#single-hip-profile) through `scripts/profile-hip.py` on the stopped Strix Halo installation. Resume the same command only for unfinished or invalidated work. Verify the source recheck, actual coverage and pass outcomes. Inspect the compact archive's size and sharing notice, keeping raw files on the workstation.
- [X] T074 Run the [offline review](quickstart.md#review-offline) through `scripts/profile-hip.py` on the returned archive. Start `specs/006-profile-whole-system/results.md` with the manifest digest, versions, scope, coverage, observer effects and independently checked headline calculations. State any interval-only or invalid ordinary result.
- [X] T075 Write the [assessment](contracts/review.md#written-assessment) in `specs/006-profile-whole-system/results.md`. Reconcile the pipeline, site rankings, Roofline and scenario bounds for every area. Cite record IDs and explain conflicting observations, unquantified costs, separate complexity, risk and uncertainty ratings, and any departure from impact order. Name the smallest useful test or logging change and the result that would change each recommendation. [`Finding.complexity`, `Finding.risk`, `Finding.uncertainty`, `Finding.smallest distinguishing test`, `Finding.result that would change the decision`](data-model.md#findings)
- [X] T076 Check `specs/006-profile-whole-system/results.md` against SC-001 through SC-008 in `specs/006-profile-whole-system/spec.md`. Preserve limitations, alternatives and any revised inputs alongside the original ordering. Verify that an independent reader can trace each decision. Keep raw captures and local paths out of Git.

**Checkpoint** Finish with the evidence and written assessment, including a
recommendation to leave the system unchanged if warranted. Any new measurement
or proposed fix must follow from a specific open question.

## Phase 7 — Follow up on measurement gaps

**Goal** Resolve open questions in the [assessment](results.md#action-register)
using retained evidence and profile-only probes. Leave discovery settings,
timeouts, sampling and checkpoint formats unchanged. No new HIP run is
required to close these implementation tasks.

- [X] T077 Add profile-only page release, admission and cache breakdowns, anonymous catalog position, solver retry and timeout context and full-collection evidence in the learner. Test continuation, worker replacement and cache attribution in `tests/test_search.py`, `tests/test_dispatch_counts.py` and `tests/test_tested_cache.py`.
- [X] T078 Extend `scripts/profile_report.py` and `scripts/profile_review.py` with scoped launch and gap linkage, synchronization overlap, kernel and operator groups, clipped allocator events, update overlap and separate pause-filtered throughput. Exercise missing and ambiguous records, clock boundaries and redaction.
- [X] T079 Expose scoped perf failure diagnostics in `scripts/profile_capture.py` and add fixed-shape host-load controls to `scripts/profile_roofline.py`. Check sensor gaps, requested recorder stops, order reversal, truncation and unsupported traffic estimates on CPU.
- [X] T080 Add read-only trace regrouping to `scripts/profile-hip.py` and `scripts/profile_recovery.py`. Verify identities, hashes, gate and union invariants, isolated WAL handling and fresh output. Exercise the reader on earlier archives and document what still requires a new measurement in [the guide](quickstart.md#regroup-existing-device-traces).

**Checkpoint** Verify the CPU rehearsal and review the inventory against
[the original assessment](results.md#checks-against-the-spec). Keep the
historical measurement values and their coverage boundaries intact.

## Dependencies and execution order

```text
Setup → Shared records → US1 collection → US2 attribution → US3 review
                                                             ↓
                 Written assessment ← HIP profile ← CPU rehearsal
```

The arrows show integration order. The tests can exercise each story with
Phase 2 records and synthetic inputs. US2 consumes the verified US1 pass
identities. US3 consumes the US1 archive and US2 timing, shape and dependency
evidence. Finish the CPU gates before using the real installation.

| [Plan stage](plan.md#implementation-sequence) | Tasks | Exit evidence |
| --- | --- | --- |
| 1. Preserve and resume | T001–T026 | CPU rehearsal from one save and partial archive |
| 2. Account for ordinary work | T027–T029, T031, T035–T043 | Known counters, phases and restart |
| 3. Locate CPU and pipeline delays | T030, T032–T033, T044–T050 | Attributed delays and resource coverage |
| 4. Explain device service and capacity | T034, T051–T056, T059–T064 | Trace reconciliation and measured ceilings |
| 5. Rebuild the review | T057–T058, T065–T072 | Reproducible offline results and CPU sign-off |
| 6. Profile and assess | T073–T076 | One capture and a review of every finding |
| 7. Fill measurement gaps | T077–T080 | Reusable traces and tested profile-only observations |

### Parallel examples

Run only the tasks within a listed group concurrently. Finish the preceding
work before each group. Other tasks follow checklist order, especially
edits to the shared collector, report and review files.

- **Setup and foundation** — T002 and T003 build separate fixtures. After
  setup, T004 and T005 can run together. Then T006 and T007 implement
  independent record types.
- **US1** — T011–T014 cover scheduling, compatibility, recovery and export
  in four separate test modules before T015.
- **US2** — T027–T034 cover independent test files. After T037, T038–T040
  separate recovery, native counters and cache work. After T045, T046–T048
  separate host samples, perf and training spans.
- **US3** — T056–T058 exercise calibration, review arithmetic and CLI
  rejection independently. Integrate the reductions before wiring the reader.

## Implementation strategy

1. **MVP** — Complete Phases 1–3. Demonstrate that an interrupted CPU profile
   can be resumed and inspected safely. Save the workstation window for the
   complete collector.
2. **Incremental delivery** — Validate ordinary accounting, then worker and
   device attribution. Add capacity measurements and the offline reader.
   Run the existing checks alongside the new tests at each boundary.
3. **Final decision** — Complete Phase 6 with a single HIP invocation and
   offline triage. Stop at the assessment. Optimization trials, changes to
   search policy and writer comparisons belong to later work.
