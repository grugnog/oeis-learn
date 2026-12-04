# Validate maintenance and the combined policy on the workstation

The examples assume the proposed implementation is installed. The build and CPU test commands exist today. The new run options, fit replay script and the two compact-probe modes in the **external** collector are implementation deliverables. Use the existing read-only catalog and a disposable state for forced failures. [Interface contract](contracts/workstation.md) · [CPU setup and Z3 build](../001-discover-oeis-programs/quickstart.md#build-and-exercise-the-cpu-path)

## Exercise the failure and learning boundaries on CPU

Run these checks from the repository root in the project’s Python 3.12 environment with the pinned Z3 library, Rust WASM target and installed native extension.

```bash
cargo test --locked --workspace
OMP_NUM_THREADS=1 python -m pytest -q -m 'not hip'
```

Extend the existing search, recovery, learning and cross-target fixtures for the following outcomes. They run as part of the commands above.

| Exercise | Passing observation |
| --- | --- |
| Stall one solver before a query and during a check. Race a valid completion with expiry. Save and resume during a batch. | One specific timeout for each interrupted started fit, a ready completion counted once, unstarted siblings recovered in order, and the next healthy job finishes. Worker death and exhausted native work have distinct causes. |
| Use the [external fit replay commands](contracts/workstation.md#external-fit-replay) on selected requests. | A254294 at −9, −8, −7 with values 4, 5, 0 is inconsistent by the independent modulo-4 oracle. Replacing 5 with −22 is satisfiable. Any exact binding passes. A010034 gives the 173-bit slope `8936582237915716659950962253358945635793453256935559`. Test work exhaustion separately from wall expiry. |
| Open an older complete save, publish again, simulate an export failure and interrupt an external probe. | The full save resumes with learning and pending work. A successful compact export strictly loads and reproduces all reference CPU scores at the declared precision. The failed export leaves the published generation usable. Completed probe rows survive interruption. |
| Use a seeded production structural edit on a return-only A003462 parent. Exercise two locals, a signed offset and a dead update. | The edited target round-trips, fits on visible terms, changes a returned integer under update ablation and passes the independent check on all 100 original positions. The visible-only A019482 witness fails its reserved check. Only verified examples enter training. |
| Use repeated recipient IDs, different bindings, a full queue and ordinary work waiting. | Two reserved slots cannot hold the same recipient. Ordinary checks and alternative bindings still get service. Resume restores pending jobs and the distinct-ID reservation. Sampling remains uniform across solved IDs with their original full/short weights. |

## Resume with maintenance and take one short capture

Set `OEIS_RUN` and `OEIS_CATALOG` to the host paths used by the workstation wrapper. Calibrate `OEIS_SOLVER_FIT_SECONDS` by timing representative healthy requests, including a slow valid one, with the external replay or existing workstation evidence. Allow headroom and use the same limit for both policies. Preserve the current worker counts, batch sizes, draw rate, transfer and cross-target settings. Set `COLLECTOR` to the supplied assessment script with the compact-probe changes. The commands below use host-side `oeis-learn status` and `replay` from the same build as the container.

```bash
set -euo pipefail
export OEIS_CONTAINER="${OEIS_CONTAINER:-oeis-discovery}"
REPORT=$(mktemp -d "$HOME/oeis-policy-XXXXXX")
: "${OEIS_RUN:?set the state mount}" "${OEIS_CATALOG:?set the catalog mount}"
: "${OEIS_SOLVER_FIT_SECONDS:?set the calibrated deadline}" "${COLLECTOR:?set the collector path}"
export OEIS_RUN OEIS_CATALOG OEIS_SOLVER_FIT_SECONDS

stop_and_save() {
  local cid
  cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER") || return 1
  podman kill --signal INT "$cid" >/dev/null || return 1
  while podman container exists "$cid"; do sleep 2; done
  oeis-learn status --state "$OEIS_RUN" > "$1"
}
```

For the wrapper’s running `--rm` container, request a graceful save. Verify a complete generation and resume that same state. The optional capture runs on the main workstation **before** the measurement windows.

```bash
stop_and_save "$REPORT/before-maintenance.json"
jq -e '.save_generation > 0' "$REPORT/before-maintenance.json"
export OEIS_DISCOVERY_POLICY=baseline
export OEIS_ASSESSMENT_DIR="/state/assessment-$(date -u +%Y%m%dT%H%M%SZ)"
scripts/run-hip.sh --detach
```

Inspect the capture on the host under `$OEIS_RUN/${OEIS_ASSESSMENT_DIR##*/}`. Join at least one complete fast job through its batch’s next dispatch with eligible work waiting. Record the largest wait and accompanying coordinator activity. Compute the three skipped-recipient counts from complete sampled probes. If a speedup is warranted, compare the same queue or recorded token choices before and after, including malformed input and worker loss. Accept it with maintenance only if it improves time, produces the same ordered outcomes and preserves recovery. Exclude profile/capture time from both policy windows.

After the first complete unprofiled publication following the capture and any accepted optimization, take the baseline start. On the G58 lineage A004972 and A003860 provide inexpensive examples of full and short evidence respectively.

```bash
oeis-learn status --state "$OEIS_RUN" > "$REPORT/baseline-start.json"
for entry in A004972 A003860; do
  oeis-learn replay --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --entry "$entry" > "$REPORT/$entry.json"
  jq -e 'length > 0 and all(.[]; .outcome == "pass")' "$REPORT/$entry.json"
done
python "$COLLECTOR" --freeze-panel "$REPORT/panel.json" --out "$REPORT"
```

Record the equal target duration and stopping rule, plus numerical limits for loss of original-route full IDs/hour and increase in average old-target loss, before looking at either window. A roughly seven-active-hour block matches the scale of the historical evidence. Select older targets and fresh IDs by a recorded seed at the baseline-start publication. Use visible prompts and baseline archive membership, exclude the 11 known witnesses and A019482, and retain zero outcomes. Record source revision, run/catalog IDs, start/end generations, model versions, effective settings, active seconds, wall time and interruptions.

## Compare published windows

At the preselected end of the baseline window, save and switch. Preserve this one clean state while the writer is stopped, because ordinary rotation will remove its full recovery bundle during the trial. A filesystem snapshot or reflink is sufficient. Put the copy outside the live state directory. The baseline end is the trial start. Keep the same image revision, deadline, catalog and other settings, and record any material difference before interpreting rates.

```bash
stop_and_save "$REPORT/baseline-end.json"
ANCHOR="$REPORT/pre-trial-state"
mkdir "$ANCHOR"
cp -a --reflink=auto "$OEIS_RUN/." "$ANCHOR/"
unset OEIS_ASSESSMENT_DIR
export OEIS_DISCOVERY_POLICY=trial
scripts/run-hip.sh --detach
```

At the corresponding end of the trial, save its endpoint and calculate the raw counts and rates for both windows.

```bash
stop_and_save "$REPORT/trial-end.json"

window() {
  jq -s -f scripts/compare-status.jq "$1" "$2" |
    jq 'def rate($n;$d;$k): if ($n|type) == "number" and ($d|type) == "number" and $d > 0 then $k*$n/$d else null end;
      ([.proposal_sources[]? | .submitted] | add) as $s | .first_full_by_route.cross_target as $r |
      {start_generation, end_generation, seconds, new_full, new_short, additional_structures,
       first_full_by_route, mixed_settings, submissions:$s, completed_recipient_audits:.matching.checks_completed,
       full_per_hour, full_per_million:rate(.new_full;$s;1000000),
       recipient_full_per_1000_audits:rate($r;.matching.checks_completed;1000),
       recipient_full_per_hour:rate($r;.seconds;3600)}'
}
window "$REPORT/baseline-start.json" "$REPORT/baseline-end.json" > "$REPORT/baseline-rates.json"
window "$REPORT/baseline-end.json" "$REPORT/trial-end.json" > "$REPORT/trial-rates.json"

model_at() { printf '%s/model-%08d.pt' "$OEIS_RUN" "$(jq -er '.save_generation' "$1")"; }
python "$COLLECTOR" --compare-frozen "$REPORT/panel.json" \
  "$(model_at "$REPORT/baseline-end.json")" "$(model_at "$REPORT/trial-end.json")" --out "$REPORT"
```

For the frozen comparison, fit on identical visible prompts with the same draw budgets, freeze candidates, then run independent WASM verification. Report per-ID older-target loss, distinct verified IDs on the fresh panel and draws whose loop update changes a returned value. A syntax count or a match to an existing archived structure cannot establish a new full solution.

Historical status files give a reference calculation for the same `window` function. A read-only check against a database containing these generations is `python scripts/compare-full-solves.py "$OEIS_RUN" 44 58`.

| Publications | New full IDs (original + recipient) | Active seconds | Submissions | Completed recipient audits | Full/hour | Full/million |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 138 (72 + 66) | 25,589.282 | 42,249,009 | 10,754,985 | 19.41 | 3.27 |
| G51–G58 | 74 (48 + 26) | 25,628.463 | 40,798,173 | 10,535,382 | 10.39 | 1.81 |

Keep the trial if overall full IDs/hour improves and both recorded loss limits hold. Revert on a confirmed decline or breached limit. Set `OEIS_DISCOVERY_POLICY` to the decision and run `scripts/run-hip.sh --detach` against the latest complete main state. Retain all discoveries, training and outstanding work under either choice.

If archive growth, an interruption or sparse counts could reverse the decision, use one short matched comparison. The saved pre-trial state is the exact start of the live trial. If the trial window qualifies, run just the baseline arm from an independent writable copy of that state for the same target duration. Otherwise run both arms sequentially from separate writable copies, using `oeis-learn run --run-seconds` and reversing the earlier order where practical. Share only the read-only catalog. Record wall time for copying, builds and warm-up separately. Leave a zero-solve interval in the comparison. If it remains inconclusive, resume baseline. Investigate an individual component only to explain a specific regression.
