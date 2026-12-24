# Research for whole-system discovery profiling

[Spec 006](spec.md) · [Plan](plan.md)

These are design decisions from the merged collector, learner and previous
workstation evidence. Historical timings motivate the design. The new
workload still has to be measured.

## 1. One invocation with isolated passes

**Decision.** Extend [profile-hip.py](../../scripts/profile-hip.py). Keep
its ordinary, Python and rocprofv3 passes. Add an optional native CPU sample
and an independent PyTorch training trace. Use the ordinary pass to settle
the worker split, start each learner from the same save and run calibration
separately inside this invocation. Keep the CPU marker path used by
[workstation smoke tests](../../tests/workstation_smoke.py).

**Rationale.** The [current workflow](../004-harden-discovery/profiling.md)
already isolates passes, warms up after recovery and stops normally. Its
20-minute ordinary default can miss an hourly save. The 65-minute target
allows a publication and observation of the next update. Ten seconds of
device activity can miss training. Arm the second gate at an update and
use the [replay tracer](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/replay_sampler.py) as a precedent
for HIP activity under PyTorch. Capture shape summaries independently of
whether py-spy attaches.

**Alternatives considered.** Tracing the ordinary pass distorts the rates.
Stacking device profilers can contend for the same callbacks. A second
workstation visit solely for calibration would lose the common environment.

## 2. Trust verified inputs and exits

**Decision.** Keep the collector's format-6 file selection and verify the
exact publication on a private copy. Borrow digest, atomic output and
receipt patterns from [sampler_files.py](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/assessment/sampler_files.py)
and [Spec 005 validation](https://github.com/grugnog/oeis-learn/blob/c97b217d4a63740413dafceacc7ffae907b3f7df/scripts/validate_005_hip.py). Bind each
pass to its source, runtime, schedule and actual dependencies. Rehash
artifacts on resume. Keep immutable attempts and separate the expensive
capture from repeatable reduction.

**Rationale.** The collector can write a result before stack collection
and calibration succeed. Its state can include SQLite sidecars. Opening
the source database or ignoring a WAL risks changing it or choosing a
different generation. [Run.finish](../../src/oeis_learn/run.py) can reuse
a recent hourly save or publish again after draining. Check the final
head against the exit report and verify its bundle. Counting save events
cannot establish success.

**Alternatives considered.** A directory or result file alone proves too
little. Importing the complete Spec 005 trial protocol would impose
different source, replay and adoption rules. Only the scripts directory
is mounted as tooling inside the profiler container. Keep host-only
imports out of the in-image path.

## 3. Measure useful work and exposed wall time separately

**Decision.** Extend [discovery windows](../../src/oeis_learn/discovery_windows.py)
and [first qualification accounting](../../src/oeis_learn/attribution.py).
Use cumulative deltas between compatible live reports. Add a summary mode
to [CoordinatorTiming](../../src/oeis_learn/timing.py) for ordinary copies.
Collect exclusive phase wall and thread CPU deltas, call distributions,
update-to-input gaps and GC intersections. Preserve the instrumentation-off
baseline. Report transient fields via the live reporter only.

**Rationale.** The [last comparison](../005-device-resident-grammar/decoder-results.md#where-the-time-went)
shifted time between generation, coordination and training. Summing local
costs would overstate savings. In the [G95 GC investigation](../002-improve-discovery-yield/workstation-performance-review.md#full-garbage-collection-on-g95)
almost an entire long call was collection. Record nested time once, and
keep helper-thread collections concurrent unless blockage is evidenced.
Track save selection before the recovery timer, durability and export
after publication, and when training actually resumes.

**Alternatives considered.** Turning on all existing diagnostic spans
adds hot-path work and watchdog overhead. Subtracting diagnostic throughput
from ordinary throughput confounds instrumentation with different jobs.
Measure sensitivity with repeated fixed-work CPU replays and report mix
differences on live passes.

## 4. Follow both the worker and the proposal

**Decision.** Pair [Slot occupancy](../../src/oeis_learn/workers.py)
with bounded diagnostic [handoff](../../src/oeis_learn/handoffs.py)
samples. Match request, worker and coordinator clocks by attempt and batch
member. Take the size at the existing frame boundary. Observe the relay,
wake coalescing, receipt, dispatch and service cutoff separately. Record
the source and original model version before dispatch loses that context.

**Rationale.** Assigned time includes transfer and waiting for collection.
Worker start to finish includes setup and notification. Later members'
delivery time can include earlier members' execution. A retry can reuse
a cursor. Audit work can be published during receipt before a later
failure. Reconcile jobs, messages, accepted events and discoveries on
their own units. The [dispatch tests](../../tests/test_dispatch_counts.py)
exercise shared wakes, timeouts and late results.

**Alternatives considered.** Queue snapshots cannot distinguish starvation
from late collection. Re-serializing requests, acknowledging each member
or resetting deadlines changes the system under study.

## 5. Explain CPU, storage and training costs

**Decision.** Preserve idle-inclusive Python stacks for wall-time context.
Probe bounded user-space CPU sampling with Linux perf in a separate pass,
using existing permissions. Check thread and child coverage, loss, symbols
and build identity. The [HIP image](../../Dockerfile) does not install a
kernel-matched perf tool. Prefer host perf on the owned learner process
tree. Resolve host and container IDs by namespace, start tick and role,
then symbolize against matching image binaries while available. Combine
per-thread scheduler deltas, cgroup and machine
samples with in-process phase and storage counters. Split the combined
loss span in [Learner.update](../../src/oeis_learn/learning.py) and follow
[encoder](../../src/oeis_learn/encoder.py) work through backward and update.

**Rationale.** A Python frame can wait on a solver, the GPU or another
thread. Native samples can distinguish fitting, catalog lookup, execution,
allocation and qualification. Hardware access and symbol quality vary.
Keep unresolved samples and unclassified off-CPU time visible. Use explicit
lock and I/O intervals where available. A rise in machine writes alone
does not identify a blocked learner.

**Alternatives considered.** System-wide call stacks risk capturing other
users' work. Forced synchronization after each training stage destroys
overlap. Use existing host metadata, trace links and sampled memory peaks.

## 6. Prove device coverage before attributing delays

**Decision.** Extend [profile_report.py](../../scripts/profile_report.py)
to validate marker clocks and trace completeness, clip interval unions
to proven coverage and retain every significant gap. Scope launch links
by process, thread and trace identity. Use verified issuer and parent
links when ordinary correlation IDs fail. Follow autograd sequence and
forward-thread links in the independent training trace.

**Rationale.** In the [earlier ROCm capture](../002-improve-discovery-yield/workstation-performance-review.md#ten-seconds-of-gpu-and-hip-activity)
all 281,824 kernels had zero conventional correlation IDs. Some device work
began before API return. Preserve signed offsets, ambiguous matches, both
window edges and time uncertainty. A longest-20 list loses other gaps.

**Alternatives considered.** Nearest timestamps and coincident activity
across different passes cannot establish a dependency. Silent or lossy
regions remain unknown.

## 7. Calibrate the observed workload and preserve review evidence

**Decision.** Expand [profile_roofline.py](../../scripts/profile_roofline.py)
from linear forwards to representative operator families and real gradient
paths. Use synthetic operands and repeatable seeds outside the learner.
Measure sustained rates with and without CPU memory pressure. Probe
supported counters on bounded replays. Package allowlisted aggregates,
references and calculation inputs for a deterministic offline review.

**Rationale.** The [earlier calibration](../002-improve-discovery-yield/workstation-performance-review.md#remaining-g95-opportunities-on-one-workstation)
needed writable counter workspaces and lacked DRAM counters. Shared memory
on Strix Halo makes isolated peaks optimistic. Rank by conditional savings
on the ordinary critical path. Keep unbounded hypotheses and restart costs
visible in separate groups.

**Alternatives considered.** Peak specifications and modeled tensor bytes
cannot demonstrate saturation. Summing local speedups double counts overlap.
The current recursive raw archive contains private logs and potentially
large traces. Keep those locally and validate the compact export separately.
