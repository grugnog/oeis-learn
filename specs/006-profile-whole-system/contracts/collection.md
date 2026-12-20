# Collection contract

[Plan](../plan.md) · [Evidence model](../data-model.md) · [Review](review.md)

This describes the proposed extension of `scripts/profile-hip.py`. Use one
full invocation on the stopped workstation. Every capability probe, warm-up,
learner, trace, replay and packaging step belongs to this command.

```bash
python3 scripts/profile-hip.py --output "$HOME/oeis-006-profile"
```

## Inputs and schedule

Retain `--state`, `--catalog`, `--device hip|cpu`, `--render-node`, the
[launcher defaults](../../../scripts/run-hip.sh) and the managed catalog
selection. Record effective defaults and overrides including solver timeout,
worker sizing, batch sizes, writer, discovery policy and thread limits. Keep
the installed image pin intact. Verify the revision and image ID of the
checkout build or supplied image. Record runtime, kernel, driver, CPU limits,
GPU identity, tool versions and availability. Probe device access and
competing workloads within the command. Record interference and its scope.

`--mode full` is the default. Retain individual modes for focused work.
The schedule below applies to a full HIP profile.

| Pass | Scheduled measurement | Evidence and controls |
| --- | --- | --- |
| `system` | `--system-seconds 3900` active | Ordinary throughput, accounting and resources. `--ordinary-timing summary` adds lightweight phase timing. `off` restores the existing ordinary path. |
| `python` | `--python-seconds 120` | Idle-inclusive py-spy at 20 Hz including threads and children, handoff detail and workload shapes. Keep shape and handoff collection usable if attach fails. |
| `native` | `--native-seconds 60` | Target user CPU time with perf when permitted. Include existing workers and threads, follow descendants and report losses and symbol coverage. |
| `rocm` | `--rocm-seconds 10` | rocprofv3 selected region with HIP APIs, kernels, copies, markers and dispatch check. Preserve original RocPD locally. |
| `training` | Same 10 s target, independent gate | PyTorch CPU and GPU activity starting at the next update. Stop at a safe boundary. Record actual length, partial iterations, allocation data and forward/backward links. |
| Calibration | Bounded shape replays and resource probes | Run once after shape collection and outside learner windows. Include supported counter probes. Retain repeatable `--pmc NAME` on HIP full or Python mode. |

Budget five minutes for default calibration. Prioritize resource references
and operator coverage over optional repeated counters. Record any truncation
and actual trial counts. Permit explicit counter requests to extend that
budget with a reported time limit per trial.

Standalone `rocm` schedules both device windows. Standalone `python`
includes calibration. CPU mode omits real HIP work and Podman. Preserve
the internal `--seconds N -- ...` selected-region interface used by
[workstation CI](../../../.github/workflows/workstation.yml). Reject invalid
durations, conflicting worker settings, incompatible modes and unknown options
before capture. Optional instruments use existing permissions, with the
collector's existing ptrace grant scoped to the Python pass.

## Source and lifecycle

1. Require disjoint state, catalog, output and temporary paths, checking
   both containment directions, aliases and redirected inputs. Refuse
   unrelated existing outputs. Lock the output exclusively and hold the
   source writer lock shared and nonblocking. Reject active writers,
   pending switches, invalid selections and incomplete archives.
2. Hash the selection and exact input inventory, including additions and
   removals. Include current checkpoint bundles, corresponding scoring
   companions, archive, visible index, lineage and tested cache with SQLite
   sidecars. Hash the mounted catalog following the existing catalog identity
   rules. Keep transient inventory shared-memory exclusions explicit. Never
   open source databases with SQLite. Verify the selected format-6 head
   and bundle digest on a private copy before learning.
3. Prepare one private copy at a time with the current sparse/reflink path.
   Verify its starting files before opening it. Mount only the copy writable
   as state, the catalog and tooling read-only, and the attempt output
   separately. Match the first live identity to the requested head.
4. Use `--warmup-seconds 300` after first live progress. Require new decoding,
   optimizer activity and settled workers. Freeze the ordinary fast, solver
   and check counts for later passes. If the ordinary split is unavailable,
   mark dependent passes limited and blocked. Never silently resize them.
   Standalone runs report their own split. Keep the current ten-minute
   settling allowance. Bound gate startup and profiler flush separately.
5. Use live report boundaries for ordinary rates. Distinguish the final
   saved report by its lack of live queues. Check the ordinary window for
   at least 3,900 active seconds, a routine publication and a later training
   update. Shorter or incomplete coverage supports only interval claims.
   Confirm diagnostic start and stop from the instrument itself.
6. Request normal shutdown, allow drain, publication and tool flush, then
   require exit zero and a verified terminal report. Match the copy's
   published head, run, catalog and model version to that report. Verify
   the named bundle and SHA-256. The generation must exceed the starting
   head and reach at least the last live generation. Allow an hourly save
   to serve both purposes and allow multiple closing publications.
7. Recheck the original inputs under lock before accepting the profile.
   On error, attempt the same check and preserve its outcome. A changed or
   unverifiable source prevents acceptance. Never combine profiles across
   a changed workload.

## Resume and failure

Write an atomic start record before launch. Flush files and directory
metadata before publishing a terminal receipt and selecting the attempt.
Store raw hashes, validated dependencies and verification outcomes. Keep
the originals on interrupted writes. A result JSON alone is insufficient.

Repeat the exact command and output location to resume. Under lock, compare
the manifest and requested schedule, repeat relevant capability checks,
rehash the source and verify each selected receipt and retained artifact.
Require a fresh destination on an incompatible profile. A changed tool or
damaged capture invalidates only dependent work. Rebuild missing derived
reports from intact raw evidence. A missing capability can be recorded once
while it remains absent. A verified capture with partial coverage can be
reused with the same limitation. Retry failed or interrupted attempts from
the original source. Never adopt an interrupted clone. Preserve attempt
history even when the replacement succeeds.

Report pass, stage, elapsed and total time, last live progress, space used
and free, and any estimate or overrun at transitions and every 30 seconds.
Monitor storage and liveness independently of the learner log. Reserve
space for publication and a failure receipt before starting more work.
On interruption or low space stop scheduling, request a clean stop and
record the stage. Distinguish long saves from lost progress. Stop or clean
up only identified owned processes, containers and temporary copies.
Preserve uncertain ownership for inspection. Account for unstarted passes.

| Status | Meaning |
| --- | --- |
| `completed` | Requested capture and required checks succeeded. |
| `limited` | A capability or coverage is missing. Give a reason, usable evidence and conclusions withheld. |
| `failed` | Invalid source, learner exit, publication, required evidence or integrity check. Retain diagnostic context. |
| `interrupted` | Unfinished attempt or cancellation. Record the last durable stage. |

Keep valid independent evidence after a failure. Exit 0 for a verified
review including documented limitations, 1 for a failed run or invalid
review, 2 for bad arguments and 130 for cancellation. Print the coverage
verdict and archive location when available. An exit code alone never
certifies ordinary coverage.

Profile launches opt in to learner exception tracebacks in the local
pass `stderr.log`. The supervising processes retain separate tracebacks in
`supervisor.log`. Neither log belongs in portable evidence. Ordinary CLI
errors keep their concise form.

An offline `--recover PROFILE --output NEW` can read the selected failed
or interrupted system attempt after source verification succeeds. Hold
a shared lock on the profile directory. Match the manifest, summary and
selected receipt. Use the live report that triggered the first measured
sample and subsequent complete live reports before shutdown. Require at
least two compatible endpoints from one session. Exclude terminal reports,
flag an incomplete trailing line and reject malformed interior records.
Hash the two streams while reading them. Never rewrite the selection,
change the pass status, reuse a failed attempt or launch another learner.
