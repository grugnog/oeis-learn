# Offline review and analysis contract

[Plan](../plan.md) · [Evidence model](../data-model.md) · [Collection](collection.md)

## Portable handoff

Keep local `summary.json`, `review.md`, logs, progress, samples, traces
and stack files with the attempts. Replace the default recursive upload
with `review.zip` inside the output directory. Retain local raw files
with their sizes and SHA-256 digests. The new reader accepts the compact
format and requires neither those raw files nor a live installation.

```bash
python3 scripts/profile-hip.py --review "$archive" --output "$new_directory"
```

This mode uses only the standard library and checked-out reporting code.
It verifies the archive, recomputes the tables, scenario ordering and
per-pass charts, and writes `summary.json`, `review.md` and local SVGs to a
new directory. Reject capture flags, writes over prior evidence and
unsupported schemas. Record both capture and analysis revisions.

A recovered system window carries `recovered: true` on the failed or
interrupted pass. Its raw references cover the progress and sample streams
as read during recovery. The manifest retains the original source check
and capture revision. Require one continuous interval, no terminal claim
and `representative: false`, even for an interval longer than 3,900 seconds.
Rebuild its observations and interval scenarios without a whole-run ranking.

| Version 1 member | Required portable content |
| --- | --- |
| `manifest.json` | Schema, pseudonymous profile and attempt IDs, settings, runtime, clocks, dependencies, coverage, limitations, raw references and the size and SHA-256 of each other member |
| `windows.jsonl` | Phase boundaries, compatible counter endpoints, stage flows, queue and occupancy deltas, distributions and unresolved balances |
| `timeline.jsonl` | Aligned resource samples, phase totals, publication, GC and pause events with precision and missing intervals |
| `diagnostics.jsonl` | Aggregated CPU and device sites, delay and transfer distributions, exemplar dependency chains, trace coverage, interval totals and significant gaps |
| `capacity.jsonl` | Representative shapes, frequencies, cost models, trial samples, measured limits, counter units and coverage |
| `opportunities.jsonl` | Stable evidence IDs, area coverage, limiting paths, eligibility, overlap, bounds, uncertainty and sort inputs |
| `review.md` | Human-readable capture status, headline results, limitations, evidence index and sharing notice |

Use typed fields with stable keys. Preserve empty sections with their
coverage reason. Write only allowlisted fields. Exclude raw stacks, absolute
paths, host and user names, free-form log/error text, program examples,
catalog data, saved models and learner files. Use normalized symbol groups
and anonymous links. Identify remaining sensitivity such as revision,
hardware, software, timing and workload fingerprints before sharing.

Measure the final closed ZIP against **30 MiB**. Prefer column dictionaries,
sparse counters and compressed records. If necessary coarsen dense optional
series with recorded bin widths, extrema and coverage, then trim optional
examples. Preserve precise endpoints, all mandatory gap records, totals,
histograms and calculation inputs. Report export failure if the required
records alone exceed budget. Keep raw captures available for repackaging
without retraining. Read only known, unique, bounded regular members with
a total expanded limit of 256 MiB. Validate streamed sizes, hashes, types,
finite values, units, reference integrity and cardinalities. Reject unsafe
names, unexpected members, duplicates, truncation and inconsistent coverage.
Never execute content or extract paths supplied by the archive.

## Reconstruct ordinary progress

1. Use [benchmark_window](../../../src/oeis_learn/discovery_windows.py)
   on compatible live endpoints. Retain clock scope, settings, generations,
   counters and display precision. Split at resets or incompatible settings.
   Never bridge a gap by adding independent passes. Sum all source submissions.
   Divide submissions, decoded tokens and updates by active seconds including
   waits, GC and routine saves. Keep copying, recovery, warm-up, final drain,
   shutdown saves and analysis separate. In 100 active seconds including 10
   saving, 1,000 submissions yield **10/s**.
2. Report new first qualifying IDs by band, source and route, per active
   hour and per million submissions. Retain inherited counts for comparison.
   Show undefined ratios with their cause. Report stage and source balances,
   failures, retries, cache reuse, extra recipients and skips. Give completed
   job service per completion and work per submitted proposal with population
   and attribution coverage.
3. Require exclusive coordinator wall time plus explicit residual to agree
   with the ordinary duration within 1%. Show thread CPU separately. Account
   once for nested main-thread GC, label helper GC concurrent and retain
   unclassified time. Show call counts, update-to-input intervals, censoring
   and pause events. Present each recovery, publication and return to training
   with its own elapsed time, bytes, memory, storage and durability evidence.
4. Derive pool occupancy using available slot time. Separate unassigned,
   assigned outside service, and serving time. Flag impossible fractions
   after late receipts. Show queue depth and distributions for eligibility,
   preparation, transport, execution, notification, collection, handling,
   replacement and refill. Include CPU and wall time, sizes, empty polls,
   contention and wake reasons. Give count, interval and p50/p95/p99 bounds
   for each measured delay, separating warm-up and trailing observations.

## Cross-check the critical path

For each pass draw aligned lanes for work rates, queues, thread activity,
device work, memory, storage, GC and saves. Show coverage holes, sampling
intervals and clock error. Track cgroup limits and pressure, faults, reclaim,
private and shared memory, clocks, power and thermal readings where available.
Distinguish summed RSS and machine-wide GPU and disk activity from attributable
use. Avoid summing stacked block devices.

Rank native CPU sites by sampled running time and Python sites by wall samples
within role. Retain unresolved frames, lost samples, thread lifetimes and
coverage. Use runtime and runnable delay, thread state, wait channel and
corresponding phase evidence to separate scheduling from blocking. Keep
unexplained intervals open. Follow delayed proposals and updates in both
directions between sites and ordinary phase costs.

For device traces, save indexed marker brackets near the start, middle and
end with host monotonic readings. Capture margins around the analyzed gate.
Validate clock units, offset, drift and residual against bracket widths.
Restrict alignment to defensible coverage. Link API, dispatch, copy and
autograd events by scoped identifiers. If unavailable, require an unambiguous
parent and issuer link. Count a payload once per transfer. Show host API
time independently, preserve signed submit-to-start offsets and track
outstanding submissions, fences and the next dependent operation.

Sweep clipped interval endpoints. Busy time is the union of kernels and
copies. Report time with at least two activities, kernel/copy intersection
and API/device intersection separately. Covered time minus busy time yields
idle time only with valid activity coverage. Lost records or uncertain edges
create unknown intervals. Reconcile within clock precision. Include every
idle gap of at least 10 ms, even at the edges, with adjacent work, host
activity, outstanding work and a supported dependency or unknown cause.
Count and sum shorter gaps. In 100 ms with activities at 0–40 and 30–60 ms,
report **60 ms busy, 10 ms concurrent and 40 ms idle**.

## Roofline and speed of light

Select frequent, high-work and tail cases by operator, forward/backward,
dtype, shape, stride, padding and gradient needs. Report selection coverage.
Include projections, attention, normalization, embeddings and optimizer
updates. Measure host dispatch and synchronized service separately. Report
warm-up, repetitions, observed spread and synchronization domain. Measure
single-core and multicore host copy, pinned transfers in both directions,
device copy and comparable compute with idle CPUs and controlled host
memory traffic. Record achieved contention. Count copy reads and writes
and transfer payload once. Check each supported activity, cache, stall or
memory counter for valid dispatches, scope, units and finite values in an
isolated writable replay directory.

For work `W`, bytes `B`, duration `t`, compatible sustained compute rate
`C` and bandwidth `D`, compare `W/t` with both `C` and `D × W/B`.
At 1,000 operations/s, 100 bytes/s and two operations/byte, the lower
ceiling is **200 operations/s**. Retain the formula and traffic level.
Show ideal operand bytes and measured traffic separately. Use bytes/s
for data movement without a defensible operation count. Missing traffic
precludes a measured saturation claim. Explain ratios above a measured
reference before interpreting them.

For each resource show achieved service divided by comparable measured
capacity. For each opportunity reduce the relevant cost by 10%, 25% and
50%, respecting any defensible minimum service time. Recompute the longest
dependent path with competing work held fixed. Bound the time saved by
the exposed ordinary interval. Show the assumptions connecting diagnostic
frequencies to ordinary work. Without comparable evidence leave that bound
open. For elapsed time `T` and saving `ΔT`, the conditional throughput
factor is `T / (T − ΔT)`. Halving a serial 20% share yields at most **1.11×**.
Fully hidden work saves zero directly. Never sum overlapping opportunities.

## Written assessment

Generate a coverage table for FR-005 through FR-014, including unavailable
measurements. In the subsequent written assessment reconcile top-down costs
with bottom-up sites for every area. Link each decision to archive record IDs
and the manifest digest. Distinguish observed dependencies, correlations and
alternative explanations. Report conflicts and instrumentation sensitivity.

Compute the initial scenarios from the measured phase and dependency
records. For an offline revision, publish any changed assumptions and
calculation inputs with their stable IDs in the assessment so a reviewer
can apply them to the original archive. Preserve the original ordering.

Rank quantified recurring opportunities by descending upper bound on
ordinary time saved at 25% cost reduction, breaking ties by stable ID.
Show the other scenarios and separate low, medium or high assessments
of effort, correctness or operational risk and uncertainty with reasons.
Explain any different action priority. List one-time costs in seconds per
restart and isolated pauses separately. Keep low-value, hidden and
unquantified findings visible with the reason to investigate, defer or
leave unchanged. Give the smallest useful test or logging addition and
decision threshold for each open question. A recommendation to keep the
current system is valid.

## Follow-up measurements

These fields extend version 1. They can be absent on earlier captures.
A regrouped device pass has `regrouped: true`. The reader requires a
verified capture, unmodified selected trace files and agreement on the
measurement gate, busy, idle, kernel, copy and unknown unions. The new
report retains the original capture identity.

| Location | Meaning and boundaries |
| --- | --- |
| System `between_pauses` in the rebuilt summary | Submissions divided by pooled monotonic wall seconds of contiguous measured reports after removing reports intersecting full GC or a periodic save. Withhold when the observed full-collection count disagrees with the window total. First-ID yield, scenarios and ranking always use the full active clock. |
| Work `position` and `flow` | End-of-report catalog pass, usable records in that pass, session pages released and cumulative submissions. Flow differences for admission, solver and tested-cache work follow receipt time. No sequence IDs or catalog keys. |
| GC and `full_gc` | Generation, triggering thread, whether that thread owns coordinator timing, coincident phase, collected and uncollectable counts. A separate bounded full-event ring protects against young-generation churn. The owner flag identifies the collecting thread only. The callback cannot count all objects visited or prove how long other threads were blocked. |
| Window `counters` and `flow` | Page draw, edit, novelty, submission and dispatch intervals, admission preparation, simplification, comparison, qualification, evidence assembly and optional witness. Costs include enclosing Python bookkeeping. Submission intervals may contain multiple proposals. Detailed costs use monotonic wall and thread CPU ns during the Python pass. Subset retries, solver capacity skips and recoveries remain separate. |
| Tested cache | Per namespace, SQL reads, version checks, value validation and writes record calls and wall and CPU ns. Bytes are encoded values including their integrity digest, counted on read and on changed writes. They exclude indexes, keys and filesystem amplification. The initialization lock is separately timed. SQLite statement time includes any internal waits and descheduling. Exact SQLite lock wait and counterfactual time saved by hits remain unknown. |
| Solver `timeout` | Bounded samples give selected and available term counts, structure size, batch position, stage arrival to assignment, age at cutoff, cutoff interval and owner retirement through replacement launch. Worker peak RSS is lifetime VmHWM when readable. The work limit is configuration. Native work consumed at termination is unavailable. The estimate of replacement cost excludes first service on the replacement. |
| Native `perf` | Target and attached counts, mapping failures, recorder and decoder exits when available, file size, fixed outcome code and optional permission hint. Scope stays user CPU on verified processes. A recorder interrupted on request still needs nonempty data and decodable samples. |
| Device `gpu` and `gap` | Correlation or unique issuer/parent links supply next API issue and return. Ambiguous simultaneous launches remain unknown. Fence time is a union of synchronization API intervals, also intersected with each long gap. Implicit waits and causal dependencies can remain unknown. Grouped durations by kernel, host operator, issuing phase and fence phase are sums and may overlap. The top 32 kernel labels use the first 16 hex digits of SHA-256 of the UTF-8 trace symbol. Remaining duration is grouped as other. Raw symbols stay local. |
| Training `update` and `autograd` | Temporal overlap integrates the device busy union over the clipped update on the fitted clock. Clock uncertainty applies. Issued work separately requires a linked launch API inside a same-thread phase marked with that batch. Allocator counts and bytes separate positive and negative events within the gate by CPU, GPU and unknown device. Allocation churn cannot measure memory traffic. |
| Capacity `control` | Same synthetic operands for the most frequent completed forward and gradient-enabled projection, ordered idle / compute / copy / copy / compute / idle. One CPU thread repeats cache-sized matrix products or 64 MiB copies. Achieved rates count modeled operations/s or read-plus-write bytes/s over the block. Report repetitions, synchronized service and host issue samples. Zero-only traffic counters retain their raw values but cannot establish measured utilization. |
| Sensor samples | CPU policy kHz min, mean and max describe reported scaling frequencies. Bracketing readings are snapshots. GPU hwmon power and caps are µW, clocks Hz. Package-0 powercap constraints in µW are distinct from GPU caps. Absent sensors stay missing. |
