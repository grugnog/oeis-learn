# Workstation interfaces

The workstation uses the installed `run`, `status` and archived-program `replay` commands. [Start training](../../001-discover-oeis-programs/quickstart.md#build-and-start-training-on-lab) · [Benchmark a stopped save](../quickstart.md#run-the-full-benchmark-before-a-long-training-run)

## Run configuration

| Addition to `oeis-learn run` | Meaning |
| --- | --- |
| `--solver-fit-seconds N` | Positive finite elapsed seconds per acknowledged solver fit. Ship a finite default chosen from completed healthy fits with headroom. Record the effective value with the run settings and use the same value in both windows. |
| `--discovery-policy baseline\|trial` | Default `baseline` preserves existing choices, including RNG consumption on the baseline path. `trial` enables the three allocations together. Existing archive-transfer and cross-target flags keep their meanings. Use both for the workstation trial. |
| `--assessment-dir DIR` | Opt in to one short capture after ordinary search begins. Use a fresh output directory. Close capture at the earlier of 30 seconds and 16 MiB across all streams, including bytes staged by concurrent writers. Select at most four solver requests. Budget space for status and bound in-flight writes by the same cutoff. Retain complete records, discard partial files and identify incomplete captures. Keep diagnostic errors independent of training. |

The workstation wrapper forwards `OEIS_SOLVER_FIT_SECONDS`, `OEIS_DISCOVERY_POLICY` and optionally `OEIS_ASSESSMENT_DIR` to the corresponding arguments. The capture path is inside the container. A path under `/state` is accessible on the host’s existing state mount. When these variables are unset, `scripts/run-hip.sh` selects the G95 combined policy (`trial`), uses the 30-second solver deadline and leaves assessment off. The bare CLI defaults to `baseline`.

Record effective policy, the fixed trial allocations and deadline in settings history on the first affected generation. A clean restart with `baseline` resumes accumulated weights, optimizer state, search, verified archive and already-submitted jobs. Previously published statuses without a policy field are baseline for policy attribution. A missing historical measurement remains unavailable.

## Bounded diagnostic files

- **`trace.jsonl`** records events for sampled fast batches. Select whole batches at dispatch before outcomes, independently of search RNG. While capture is open, retain bounded transient enqueue times at submission. At selection keep only enrolled members’ times and discard the rest. Mark members already queued at capture start or beyond the buffer incomplete. Each event has a run/capture identity, monotonic nanoseconds, worker incarnation, batch and member/cursor identity where applicable. Capture coordinator enqueue and dispatch, worker batch receipt, native start and finish per member, coordinator receipt, and the next dispatch on that slot. Include ready-work availability and the coordinator’s overlapping decode, training or polling spans.
- **`hits.jsonl`** records the members of sampled whole producer probes. Include source cursor, recipient entry, visible length/exact count, archive membership and the actual disposition. Preserve distinct reasons for archived, pending, fanout and capacity skips. Aggregate only complete probes, and report sampled probe count and any truncation. Count capacity-skip events, distinct IDs among them and distinct unarchived 20/20 IDs among them. The opportunity estimate applies to the sample.
- **`cases/<case-id>/request.json`** contains the visible-only request, cursor and subset identity, run/catalog/source revisions, native/Z3 build, fit settings, timeout and stage. Enroll a solver case only after its full visible request fits and is committed before dispatch. A selected worker saves the complete `query.smt2` atomically immediately before the live check if time and remaining shared capacity permit. Retain the request if the time/byte limit or I/O prevents saving the query, and indicate the reason using the reserved status space or collector evidence. The fit continues under its ordinary deadline. A known pre-query exit, a failed or unobserved capture, and an original query are distinct outcomes.

Compute queue delay as dispatch minus enqueue, delivery as worker receipt minus dispatch, and native service as finish minus start. Receipt-to-start can include earlier siblings. Finish-to-coordinator-receipt measures return and collection. After collection of the **last** sibling, start refill timing when that worker is free and eligible work is waiting. Observe the next dispatch on the same incarnation even if its new batch is unsampled. Count only continuously ready time. Report empty-queue time separately, and mark missing events, an interrupted ready interval or worker replacement incomplete. Correlate the largest observed interval with coordinator spans. Choose a fixed-workload benchmark from that observation and check choices, order and recovery before adopting a speedup.

The capture status counts recipient probes at selection, including probes whose records could not be committed. It also records coordinator spans clipped at the cutoff. The summary reports the largest measured interval and the largest interval on a cursor joined through refill. Each includes its measured coordinator overlap and whether activity coverage was complete. `coordinator_spans_recorded` counts committed trace spans before adding clipped spans from the status receipt. When a single recorded span covers strictly more than half a wait, `coordinator_majority_span` gives its activity and measured overlap. Conflicting majority activities leave that field null. Missing records keep the completeness flag false.

## External fit replay

Run the script from the repository root in the production build environment.

```bash
python scripts/replay-fit.py "$CASE/request.json" --wall-seconds 30 --memory-mib 4096
python scripts/replay-fit.py "$CASE/request.json" --wall-seconds 30 --memory-mib 4096 --query
```

For newly captured queries, keep the capture root's `status.json` with the case. Direct replay also accepts that receipt copied beside `request.json`. The receipt confirms that the exact query file committed before the live check. Full-request replay needs only the request.

The default replays the complete native fit. `--query` submits only an original complete SMT-LIB from the live check to the same Z3 build. If it is missing, return an inconclusive direct replay. A full-request replay may regenerate a query offline under the limits, labeling its origin as reconstructed. Use a fresh child with the requested ceilings. For a selected case, expose the native reason for work exhaustion before the production fitter groups it into its aggregate outcome. The parent emits one JSONL result for each invocation, including case identity, mode, build, wall duration, last known stage and outcome. Report a checked binding, proven inconsistency, or an inconclusive cause such as solver work exhaustion, wall expiry, missing query, unsupported control, memory-limit evidence or another solver unknown. Record actual evidence for a memory diagnosis. Re-evaluate bindings on the original visible pairs with exact integers. The caller can redirect both successful and inconclusive case results to its assessment.

## Model snapshot and assessment output

`model-00000058.pt` illustrates generation-based naming in the state directory. Write compact files outside the recovery bundle filename pattern. At the source, match run, catalog, generation, model version and checkpoint digest to the exact completed SQLite publication and retain that small receipt with the report. Validate architecture and vocabulary and load both modules strictly on CPU. A clean compatible runtime can then reproduce the scores from the validated compact file and saved prompts alone. A stale file, incomplete write or missing legacy export cannot be selected as that publication’s model. [Publication fields](../data-model.md#published-model)

The [offline collector](https://github.com/grugnog/oeis-learn/blob/535462c40f059e4bcb909ed024a6566128c2fdbf/assessment/collector.py) validates compact snapshots, verifies and extracts older bundles, scores target panels on CPU, and summarizes captures and status intervals. The full benchmark uses the same publication checks for its opening and ending retention scores. The rollout panel, decision rule and two-endpoint export are documented with the [archived policy trial](../workstation-performance-review.md#archived-workstation-trials).

`--score-conditioning MODEL PANEL` uses the frozen older targets in panel order. Both endpoint models see the identical pairing. Each target is scored with its own visible prompt and the next target’s prompt, wrapping at the end. A one-ID panel supplies only the matched observation. Each row identifies both IDs, the number of tokens, correct predictions and mean loss in nats/token. These rows supplement the independent frozen-program audits. Live host sampling and profiling are outside this comparison.
