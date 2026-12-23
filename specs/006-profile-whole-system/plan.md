# Implementation Plan: Whole-system profiling for discovery

**Branch** `006-profile-whole-system` · **Date** 2026-12-19 · **Input** [Spec 006](spec.md)

**Base** `main` at `8f4e1a42`, including Specs 004 and 005.

## Summary

Measure what delays the next useful result across the entire learner.
Extend [profile-hip](../../scripts/profile-hip.py) so **one workstation
invocation** records a 65-minute ordinary window, isolated diagnostic
passes and capacity measurements. Rehearse the collection, failure paths
and analysis on CPU first. Return a compact archive for an offline written
assessment. Preserve enough evidence to challenge a ranking without
repeating the profile.

Start with submissions, tokens, updates and first qualifications. Follow
the elapsed time through queues, fitting, checking, training, storage and
saves. Work back from expensive functions and device operations to the
same dependencies. Estimate what each improvement could save after
allowing for overlap. Leave the learner, writer choice and search policy
unchanged. Any experiment on a proposed fix follows the assessment.

## Technical Context

| Area | Decision |
| --- | --- |
| Language and project | Existing Linux CLI, Python 3.12+, Rust 2021 edition and PyO3. Use the [project build](../../pyproject.toml) with PyTorch 2.15+ and Z3. |
| Platform and dependencies | Linux CPU development and offline review. AMD Strix Halo, Podman/crun and the checkout's revision-verified HIP image for capture. Use procfs, sysfs, cgroups, py-spy, perf where available, rocprofv3 and PyTorch profiler. Standard library for host orchestration and offline reporting. |
| Storage | Read the stopped format-6 installation under lock. Use one private working copy at a time. Keep full local evidence, atomic pass receipts and a versioned ZIP of at most 30 MiB. No migration. |
| Testing | pytest, native cargo tests, fixed completion replay, simulated timers and faults, recorded or synthetic RocPD, PyTorch, scheduler and counter fixtures. Keep the current selected-region smoke interface. |
| Scale | Up to five learner starts from one save. Warm each for at least 300 s after recovery. Sample resources at 1 s and preserve live reports at their normal cadence. Expect hundreds of thousands of device events per short gate. Stream reductions and bound in-process samples. |
| Performance goals | Include routine save time and observe subsequent training. Reconcile ordinary wall time within 1% and valid device time within clock precision. Cover every idle gap ≥10 ms. Quantify observer effects. No speedup threshold. |
| Constraints | No extra HIP validation, benchmark or candidate trial. No added ordinary device fences, token tracing, scheduler decisions, checkpoint fields or use of held-out values in learning decisions. Keep existing qualification and training eligibility. |

## Constitution Check

Before research, the [draft constitution](../../.specify/memory/constitution.md)
permits measurement of the existing learner under the following conditions.

| Principle | Design constraint | Before research |
| --- | --- | --- |
| I. Learn structure | Keep the default writer, independent draws, edits, catalog order, training and fitting rules. | Pass |
| II. Check exact answers | Keep visible inputs separate from independent qualification. Retain source identity, original indices, limits, match bands and stopping reasons. | Pass |
| III. Weight by evidence | Observe qualification and acceptance after decisions. Keep hidden evidence out of scheduling, edits, fitting and example selection. | Pass |
| IV. Spend time on discovery | Preserve native hot paths, batch sizes, asynchronous work and model versioning. Bound observation and isolate expensive probes. | Pass |
| V. Contain failures | Respect deadlines and replacement, distinguish incorrect results from failures, preserve normal saves and restart from a complete copy. | Pass |
| Simplification and policy review | Keep all comparisons, attribution, policy and replay inputs intact. No candidate selection or production changes. | Pass |

**After design — pass.** The [collection contract](contracts/collection.md)
keeps the original read-only and checks each clone's exact publication.
The [evidence model](data-model.md) separates observations from persistent
decisions. Fixed-order replay checks both ordinary timing modes and detailed
diagnostics against the unchanged continuation, including comparison and
discovery credit. Historical records remain usable under their original
rules. The [review contract](contracts/review.md) withholds unsupported
claims. No constitutional exception or policy trial is required.

## Project Structure

### Documentation (this feature)

- [Specification](spec.md) and [quality checklist](checklists/requirements.md)
- [Research and alternatives](research.md) and [evidence model](data-model.md)
- [Collection and resume](contracts/collection.md) and [offline review](contracts/review.md)
- [Validation quickstart](quickstart.md) and this plan

Write `specs/006-profile-whole-system/results.md` after reviewing the actual
profile. Include the manifest digest, methods, evidence references, findings
and open questions. Keep captures and machine-specific logs out of Git.

### Source Code (repository root)

| Location | Planned responsibility |
| --- | --- |
| [scripts/profile-hip.py](../../scripts/profile-hip.py) and a new `scripts/profile_capture.py` | Retain the CLI and in-image entry point. Isolate schedule, source identity, attempt handling, liveness and recovery. |
| [scripts/profile_report.py](../../scripts/profile_report.py), [scripts/profile_roofline.py](../../scripts/profile_roofline.py) and new `scripts/profile_review.py` | Reuse existing readers, sampling and calibration. Separate streaming trace reduction, portable export and deterministic analysis from capture. |
| [assessment/sampler_files.py](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/sampler_files.py), [scripts/validate_005_hip.py](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/scripts/validate_005_hip.py) | Reuse independent file identity and atomic output helpers on the host. Adapt receipt patterns while preserving the earlier validation workflow. |
| [src/oeis_learn/run.py](../../src/oeis_learn/run.py), `timing.py`, `discovery_windows.py`, `attribution.py` | Live summary, clock and phase accounting, work balances and first credit. |
| [src/oeis_learn/workers.py](../../src/oeis_learn/workers.py), `handoffs.py`, `learning.py`, `encoder.py`, `writer.py` | Worker and relay intervals, training and generation stages, diagnostic trace and shape links. |
| [src/oeis_learn/state.py](../../src/oeis_learn/state.py), `compact.py`, `tested.py`, `training_snapshot.py` and [crates/oeis-core/src](../../crates/oeis-core/src) | Recovery and publication, cache and storage boundaries. Expose aggregate counters for gaps at native catalog, matching and binding boundaries. Keep per-item computation native. |
| [tests](../../tests), [README](../../README.md#profiling-a-stopped-run) | Extend existing timing, recovery, dispatch and trace fixtures. Add focused collection, accounting, device and review tests and update operator documentation. |

**Structure decision.** Keep one profiler and one set of rate definitions.
Only the scripts tree is mounted as tooling in the learner image. Keep
image-side modules self-contained and load any host-only helpers lazily.
Offline review needs neither the native learner nor ROCm. Update the
[existing profiler tests](../../tests/test_trace_hip.py) for the new ZIP,
resume and missing-tool behavior. Retain their original assertions about
zero added timing and handoff data under explicit `--ordinary-timing off`.

## Implementation sequence

Write a failing CPU fixture for each boundary before changing collection.
Keep each stage independently testable. The final stage is the first use
of the HIP workstation.

| Stage | Requirements | Independent exit check | Engineer-days |
| --- | --- | --- | ---: |
| 1. Preserve and resume a capture | FR-001, FR-002, FR-003, FR-004 | A short CPU run and simulated full schedule pass source, publication, interruption, resume and missing-capability tests. Demonstrate a failed save cannot certify a capture (SC-001, SC-002). | 2–3 |
| 2. Account for ordinary work | FR-005, FR-006, FR-007, FR-011 | Fixed-order replay agrees through restart. Known submissions, retries, credit, nested GC, recovery and an hourly save reproduce active rates and exclusive time (SC-001, SC-003, SC-004). | 2–3 |
| 3. Locate CPU and pipeline delays | FR-008, FR-009, FR-010, FR-012 | Inject assignment, worker, collection, input, training and storage delays. Identify each from the correct lane and distinguish contention, loss and unknowns (SC-004). | 2–4 |
| 4. Explain device service and capacity | FR-010, FR-013, FR-014 | Synthetic traces and CPU operator replays prove coverage, dependency, overlap, gap and Roofline calculations, including unavailable counters (SC-005, SC-006). | 3–4 |
| 5. Rebuild the review offline | FR-015, FR-016, FR-017 | Rehearse the complete workflow on CPU. With raw files inaccessible, reproduce rates, scenarios and ordering from a size-checked, sanitized archive (SC-003, SC-007, SC-008). | 2–3 |
| 6. Profile once and assess | FR-001, FR-016, FR-017 | Collect the real profile, verify ordinary and diagnostic coverage, then publish the written triage of every area, including negative findings and missing evidence (SC-002 through SC-008). | 1–2 |

## Implementation details and risks

### Ordinary measurement

- Extend `Run.report` without persisting observations through `progress` or
  `capture`. Reuse `benchmark_window`, `occupancy_window`, `failure_window`
  and `DiscoveryEvents.record`. Observe submission, acceptance, recipient
  creation and audit publication where they actually occur. Preserve
  unknown attribution and in-flight balances.
- Separate summary timing from detailed spans, markers and the watchdog.
  Count entries once, charge exclusive wall and thread CPU time at phase
  switches and intersect main-thread GC with its parent. Record optimizer
  return to the first transfer attempt in `upload_features`, immediately
  before `host.to(device)`. Keep censored gaps. Retain existing watchdog
  suspension during publication and drain.
- Measure selection before restoration, first update, hot and durable cache
  hits, validation, invalidation, eviction, lock waits and reads. Follow
  publication through packing, writes, fsync, verification, commit, receipt,
  rotation and return to work. Keep storage and memory sampling independent
  of progress output.

### Detailed attribution

- Retain the scaler's existing handoff inputs. On diagnostic copies only,
  stamp the existing serialization, relay, wake, receive, processing and
  refill boundaries. Count serialized bytes once. Preserve deadlines,
  replacement semantics and successful audit members. Bound observations
  with histograms, selected examples and loss counts.
- Track `SolverConnection` frame lengths, worker start and finish, relay
  dequeue and publication, contention under `_wake_lock`, poll, owner
  drain and next eligibility. Keep batch wait separate from transfer.
  Attribute cache deltas only across known job boundaries. A later
  successful reply can contain metrics from a previous failed job.
- Separate page release, feature packing and upload, chunk and sequence
  encoders, generation, training draws, labels, prediction, loss, gradient
  clearing, backward and AdamW. Use host metadata for shapes, padding,
  sizes and versions. Reserve hooks, stack capture, trace ranges and
  allocation diagnostics for short passes.
- Use disjoint rocprofv3 and PyTorch gates. Validate issuer and dependency
  links even when correlation IDs are zero. Retain unknown gaps when clocks
  or coverage fail. Use `torch.profiler` CPU and CUDA activities on HIP,
  `CoordinatorTiming.trace` and forward-thread and sequence links for
  autograd. Calibrate selected workloads with synthetic operands
  outside the learner. Bound calibration time and memory, use a writable
  directory per counter replay and disclose any omitted cases.

### Evidence gates

Hold inputs, RNG state and reply order fixed in CPU tests. Compare proposals,
model and optimizer state, versions, training draws, qualification, pending
work, duplicate credit and the next release after restart. Compare semantic
continuation independently of timestamped save bytes. Report repeated
off/summary timing distributions. An unexplained behavioral difference
blocks collection. A noisy live rate difference cannot establish overhead.

Only extrapolate from a valid ordinary run with comparable work and an
observed dependency. Rebuild rankings from the archive with no raw data or
hardware access. Keep unresolved items visible. Use another workstation
run only if a specific decision requires new evidence.

## Estimate

Allow **12–19 engineer-days** including the assessment. Full scheduled
warm-up and measurement total **93 minutes 20 seconds** before copies,
recovery, settling, shutdown, calibration and packaging. Reserve roughly
**2½–3 hours** for a first full profile if restores and saves take several
minutes each. This is a scheduling estimate. Slow storage or tool startup
can extend it. The largest uncertainties are native sampling permissions,
trace correlation quality, observer overhead and shared-memory bandwidth.
