# Workstation interfaces

These are the proposed implementation interfaces for Spec 002. The existing `run`, `status` and archived-program `replay` commands continue to accept their current arguments. [Existing CLI](../../001-discover-oeis-programs/contracts/cli.md) · [Record definitions](../data-model.md)

## Run configuration

| Addition to `oeis-learn run` | Meaning |
| --- | --- |
| `--solver-fit-seconds N` | Positive finite elapsed seconds per acknowledged solver fit. Ship a finite default chosen from completed healthy fits with headroom. Record the effective value with the run settings and use the same value in both windows. |
| `--discovery-policy baseline\|trial` | Default `baseline` preserves existing choices, including RNG consumption on the baseline path. `trial` enables the three allocations together. Existing archive-transfer and cross-target flags keep their meanings. Use both for the workstation trial. |
| `--assessment-dir DIR` | Opt in to one short capture after ordinary search begins. Use a fresh output directory. Stop selecting work after 30 seconds or 16 MiB of output, whichever comes first. Limit solver requests to four. Flush already complete records and label any incomplete joins or files. Keep diagnostic errors independent of training. |

The workstation wrapper forwards `OEIS_SOLVER_FIT_SECONDS`, `OEIS_DISCOVERY_POLICY` and optionally `OEIS_ASSESSMENT_DIR` to the corresponding arguments. The capture path is inside the container. A path under `/state` is accessible on the host’s existing state mount. Existing invocations can omit all three variables.

Record effective policy, the fixed trial allocations and deadline in settings history on the first affected generation. A clean restart with `baseline` resumes accumulated weights, optimizer state, search, verified archive and already-submitted jobs. Previously published statuses without a policy field are baseline for policy attribution. A missing historical measurement remains unavailable.

## Bounded diagnostic files

- **`trace.jsonl`** records complete sampled fast batches. Select deterministically before seeing outcomes, independently of the search RNG. Each event has a run/capture identity, monotonic nanoseconds, worker incarnation, batch and member/cursor identity where applicable. Capture coordinator enqueue and dispatch, worker batch receipt, native start and finish per member, coordinator receipt, and the next dispatch on that slot. Include ready-work availability and the coordinator’s overlapping decode, training or polling spans.
- **`hits.jsonl`** records the members of sampled whole producer probes. Include source cursor, recipient entry, visible length/exact count, archive membership and the actual disposition. Preserve distinct reasons for archived, pending, fanout and capacity skips. Aggregate only complete probes, and report sampled probe count and any truncation. Count capacity-skip events, distinct IDs among them and distinct unarchived 20/20 IDs among them. The opportunity estimate applies to the sample.
- **`cases/<case-id>/request.json`** contains the visible-only request, cursor and subset identity, run/catalog/source revisions, native/Z3 build, fit settings, timeout and stage. A selected worker atomically stores the complete `query.smt2` in the same directory before its Z3 check. Preserve a complete request even when a later stage fails. A size or I/O failure is an explicit capture failure and the case can be captured again in isolation.

Subtract enqueue from dispatch for queue delay, dispatch from receipt for transport plus scheduling, and start from finish for native service. Receipt-to-start may include earlier batch members. Finish-to-coordinator-receipt measures delivery and collection. Measure refill from collection of the **last** member to next dispatch on the same available worker with eligible work ready. Correlate the largest interval with coordinator spans. Report missing boundaries or an empty queue explicitly. Choose a fixed-workload benchmark from that observation and check choices, order and recovery before adopting a speedup.

## External fit replay

Run the proposed script from the repository root in the production build environment.

```bash
python scripts/replay-fit.py "$CASE/request.json" --wall-seconds 30 --memory-mib 4096
python scripts/replay-fit.py "$CASE/request.json" --wall-seconds 30 --memory-mib 4096 --query
```

The default replays the complete native fit. `--query` submits the captured SMT-LIB directly to the same Z3 build. Use a fresh child with the requested ceilings. For a selected case, expose the native reason for work exhaustion before the production fitter groups it into its aggregate outcome. The parent emits one JSONL result for each invocation, including case identity, mode, build, wall duration, last known stage and outcome. Report a checked binding, proven inconsistency, or an inconclusive cause such as solver work exhaustion, wall expiry, missing query, unsupported control, memory-limit evidence or another solver unknown. Record actual evidence for a memory diagnosis. Re-evaluate bindings on the original visible pairs with exact integers. The caller can redirect both successful and inconclusive case results to its assessment.

## Model snapshot and assessment output

`model-00000058.pt` illustrates generation-based naming in the state directory. Write compact files outside the recovery bundle filename pattern. The reader matches the run ID, generation and checkpoint digest to a completed publication, validates model architecture and vocabulary, and loads both modules strictly on CPU. A stale file, incomplete write or missing legacy export cannot be selected as that publication’s model. [Publication fields](../data-model.md#published-model)

Add two modes to the supplied external collector. `--freeze-panel PANEL --out DIR` selects and records the older targets and fresh panel at a completed baseline publication. `--compare-frozen PANEL BASE_MODEL TRIAL_MODEL --out DIR` compares that fixed panel with the two compact files on CPU using a read-only catalog, even when training is stopped. Keep its case and per-model rows as they finish. It reports per-ID mean older-target loss, distinct freshly verified IDs, draws with a demonstrated update effect, sample sizes and failures. Use identical precision, paired choices and budgets. Archived membership alone cannot credit newly generated programs. The frozen probe and the fitter replay have read-only access to their inputs.

For the rollout, `oeis-learn status` supplies the completed generation. `scripts/compare-status.jq` supplies interval counts. The external summary derives full IDs per active hour and per million submissions, plus cross-target first full IDs per 1,000 completed recipient audits and per active hour. No additional per-submission trainer counters are needed. [Worked comparison](../quickstart.md#compare-published-windows)
