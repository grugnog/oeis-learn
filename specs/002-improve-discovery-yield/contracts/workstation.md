# Workstation interfaces

These are the proposed implementation interfaces for Spec 002. The existing `run`, `status` and archived-program `replay` commands continue to accept their current arguments. [Existing CLI](../../001-discover-oeis-programs/contracts/cli.md) · [Record definitions](../data-model.md)

## Run configuration

| Addition to `oeis-learn run` | Meaning |
| --- | --- |
| `--solver-fit-seconds N` | Positive finite elapsed seconds per acknowledged solver fit. Ship a finite default chosen from completed healthy fits with headroom. Record the effective value with the run settings and use the same value in both windows. |
| `--discovery-policy baseline\|trial` | Default `baseline` preserves existing choices, including RNG consumption on the baseline path. `trial` enables the three allocations together. Existing archive-transfer and cross-target flags keep their meanings. Use both for the workstation trial. |
| `--assessment-dir DIR` | Opt in to one short capture after ordinary search begins. Use a fresh output directory. Close capture at the earlier of 30 seconds and 16 MiB across all streams, including bytes staged by concurrent writers. Select at most four solver requests. Budget space for status and bound in-flight writes by the same cutoff. Retain complete records, discard partial files and identify incomplete captures. Keep diagnostic errors independent of training. |

The workstation wrapper forwards `OEIS_SOLVER_FIT_SECONDS`, `OEIS_DISCOVERY_POLICY` and optionally `OEIS_ASSESSMENT_DIR` to the corresponding arguments. The capture path is inside the container. A path under `/state` is accessible on the host’s existing state mount. Existing invocations can omit all three variables.

Record effective policy, the fixed trial allocations and deadline in settings history on the first affected generation. A clean restart with `baseline` resumes accumulated weights, optimizer state, search, verified archive and already-submitted jobs. Previously published statuses without a policy field are baseline for policy attribution. A missing historical measurement remains unavailable.

## Bounded diagnostic files

- **`trace.jsonl`** records events for sampled fast batches. Select whole batches at dispatch before outcomes, independently of search RNG. While capture is open, retain bounded transient enqueue times at submission. At selection keep only enrolled members’ times and discard the rest. Mark members already queued at capture start or beyond the buffer incomplete. Each event has a run/capture identity, monotonic nanoseconds, worker incarnation, batch and member/cursor identity where applicable. Capture coordinator enqueue and dispatch, worker batch receipt, native start and finish per member, coordinator receipt, and the next dispatch on that slot. Include ready-work availability and the coordinator’s overlapping decode, training or polling spans.
- **`hits.jsonl`** records the members of sampled whole producer probes. Include source cursor, recipient entry, visible length/exact count, archive membership and the actual disposition. Preserve distinct reasons for archived, pending, fanout and capacity skips. Aggregate only complete probes, and report sampled probe count and any truncation. Count capacity-skip events, distinct IDs among them and distinct unarchived 20/20 IDs among them. The opportunity estimate applies to the sample.
- **`cases/<case-id>/request.json`** contains the visible-only request, cursor and subset identity, run/catalog/source revisions, native/Z3 build, fit settings, timeout and stage. Enroll a solver case only after its full visible request fits and is committed before dispatch. A selected worker saves the complete `query.smt2` atomically immediately before the live check if time and remaining shared capacity permit. Retain the request if the time/byte limit or I/O prevents saving the query, and indicate the reason using the reserved status space or collector evidence. The fit continues under its ordinary deadline. A known pre-query exit, a failed or unobserved capture, and an original query are distinct outcomes.

Compute queue delay as dispatch minus enqueue, delivery as worker receipt minus dispatch, and native service as finish minus start. Receipt-to-start can include earlier siblings. Finish-to-coordinator-receipt measures return and collection. After collection of the **last** sibling, start refill timing when that worker is free and eligible work is waiting. Observe the next dispatch on the same incarnation even if its new batch is unsampled. Count only continuously ready time. Report empty-queue time separately, and mark missing events, an interrupted ready interval or worker replacement incomplete. Correlate the largest observed interval with coordinator spans. Choose a fixed-workload benchmark from that observation and check choices, order and recovery before adopting a speedup.

The capture status counts recipient probes at selection, including probes whose records could not be committed. It also records coordinator spans clipped at the cutoff. The summary identifies gaps in coordinator activity coverage.

## External fit replay

Run the proposed script from the repository root in the production build environment.

```bash
python scripts/replay-fit.py "$CASE/request.json" --wall-seconds 30 --memory-mib 4096
python scripts/replay-fit.py "$CASE/request.json" --wall-seconds 30 --memory-mib 4096 --query
```

For newly captured queries, keep the capture root's `status.json` with the case. Direct replay also accepts that receipt copied beside `request.json`. The receipt confirms that the exact query file committed before the live check. Full-request replay needs only the request.

The default replays the complete native fit. `--query` submits only an original complete SMT-LIB from the live check to the same Z3 build. If it is missing, return an inconclusive direct replay. A full-request replay may regenerate a query offline under the limits, labeling its origin as reconstructed. Use a fresh child with the requested ceilings. For a selected case, expose the native reason for work exhaustion before the production fitter groups it into its aggregate outcome. The parent emits one JSONL result for each invocation, including case identity, mode, build, wall duration, last known stage and outcome. Report a checked binding, proven inconsistency, or an inconclusive cause such as solver work exhaustion, wall expiry, missing query, unsupported control, memory-limit evidence or another solver unknown. Record actual evidence for a memory diagnosis. Re-evaluate bindings on the original visible pairs with exact integers. The caller can redirect both successful and inconclusive case results to its assessment.

## Model snapshot and assessment output

`model-00000058.pt` illustrates generation-based naming in the state directory. Write compact files outside the recovery bundle filename pattern. At the source, match run, catalog, generation, model version and checkpoint digest to the exact completed SQLite publication and retain that small receipt with the report. Validate architecture and vocabulary and load both modules strictly on CPU. A clean compatible runtime can then reproduce the scores from the validated compact file and saved prompts alone. A stale file, incomplete write or missing legacy export cannot be selected as that publication’s model. [Publication fields](../data-model.md#published-model)

Add two modes to the supplied external collector. Both enter before live-container inspection, using explicit host paths, a compatible CPU build and read-only inputs. `--freeze-panel PANEL --state STATE --baseline-status FILE --seed SEED --out DIR` resolves that exact completed publication, verifies its identity, and selects older targets and fresh IDs from membership as of that generation. A stopped snapshot at that generation also suffices. Fail the selection on a mismatch. Record the seed, exclusions, prompts, per-ID budgets and publication receipt before either window. The historical assessment seed is reserved for reproducing G58.

`--compare-frozen PANEL BASE_MODEL TRIAL_MODEL --state STATE --out DIR` uses `OEIS_CATALOG` and checks each model against its own completed publication. A common `--state` supplies both sources. Override either source with `--baseline-state` or `--trial-state` for a preserved boundary or matched fork. Use each arm’s as-of membership to report IDs eligible for training by that endpoint and the subset unarchived at both. Verification always requires a newly generated, frozen candidate to pass the independent checker. Report per-ID older-target loss, distinct verified IDs and draws with a demonstrated update effect. Pair prompts, precision, random choices and budgets. Persist case results and attempted/completed denominators for each model. On interruption keep completed zero outcomes and mark missing rows unavailable. Reuse only rows with the same endpoint digest, panel, build, budgets and choices.

For the rollout, `oeis-learn status` supplies the completed generation. `scripts/compare-status.jq` supplies interval counts. The external summary derives full IDs per active hour and per million submissions, original-route first full IDs per active hour, and cross-target first full IDs per 1,000 completed recipient audits and per active hour. Validate raw counter presence at both endpoints. A missing count makes only dependent rates unavailable. No additional per-submission trainer counters are needed. [Worked comparison](../quickstart.md#compare-published-windows)
