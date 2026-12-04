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
| Stall one solver before a query, during a check, and during result extraction with capture off. Race a valid completion with expiry. Save and resume during a batch. | One specific timeout for each interrupted started fit, a ready completion counted once, unstarted siblings recovered in order, and the next healthy job finishes. With capture off, the last confirmed stage is the acknowledged solver fit. Worker death and exhausted native work have distinct causes. |
| Use the [external fit replay commands](contracts/workstation.md#external-fit-replay) on selected requests. | A254294 at −9, −8, −7 with values 4, 5, 0 is inconsistent by the independent modulo-4 oracle. Replacing 5 with −22 is satisfiable. Any exact binding passes. A010034 gives the 173-bit slope `8936582237915716659950962253358945635793453256935559`. Test work exhaustion separately from wall expiry. |
| Open an older complete save, publish again, simulate an export failure and interrupt an external probe. | The full save resumes with learning and pending work. Validate the compact file against its source publication, then reproduce fixed CPU scores in a clean directory containing only the model and prompts. The failed export leaves the published generation usable. Completed probe rows survive interruption. |
| Use a seeded production structural edit on a return-only A003462 parent. Exercise two locals, a signed offset and a dead update. | The edited target round-trips, fits on visible terms, changes a returned integer when an update is neutralized after grounding the original binding and passes the independent check on all 100 original positions. The visible-only A019482 witness fails its reserved check. Only verified examples enter training. |
| Use repeated recipient IDs, different bindings, a full queue and ordinary work waiting. | Two reserved slots cannot hold the same recipient. Ordinary checks and alternative bindings still get service. Eight inherited general jobs drain in place. After one finishes, a reserved job can enter alongside seven general jobs. Resume restores pending jobs and reservations. Sampling remains uniform across solved IDs with their original full/short weights. |

The 30-second default leaves headroom over the CPU checks with the pinned build. The signed A254294 satisfiable control took up to 0.741 seconds, the 20-term loop with bounds 3,000–3,019 took about 0.09 seconds, and the recorded A010034 fit took under 0.004 seconds.

## One workstation handoff

Use the provided commit and [offline collector](../../assessment/collector.py) from the repository root in the matching CPU environment. Set `SPEC002_COMMIT`, `OEIS_RUN` and `OEIS_CATALOG` first. Before freezing the panel, set `OEIS_G58_PANEL` to `assessment/panel-visible.jsonl` from the G58 `core.tar.zst` handoff. The freeze excludes every ID in that historical panel, including the recurrence witnesses and A019482, and records the source file digest. The report and the stopped pre-trial copy need space outside the main state directory. Allow two roughly seven-hour active windows plus maintenance, restarts and CPU scoring.

The sequence pauses after the maintenance capture. Examine the longest joined wait and the recipient counts. If the observed wait warrants a change, benchmark that path on a fixed workload and verify legal choices, order, outputs, malformed inputs, fairness and recovery. Settle the revision and pass the CPU gates before opening the baseline. A failed gate also pauses the sequence. The reference timing on the CPU fixture is a check of the tracing path. Use the workstation capture to choose any performance work.

<!-- workstation-sequence:start -->
```bash
set -euo pipefail
: "${SPEC002_COMMIT:?set the supplied exact commit}"
: "${OEIS_RUN:?set the continuing state mount}" "${OEIS_CATALOG:?set the read-only catalog path}"
test "$(git rev-parse HEAD)" = "$SPEC002_COMMIT"
test "$(python -c 'from oeis_learn import _native; print(_native.build_revision())')" = "$SPEC002_COMMIT"

export OEIS_CONTAINER="${OEIS_CONTAINER:-oeis-discovery}"
export OEIS_SOLVER_FIT_SECONDS="${OEIS_SOLVER_FIT_SECONDS:-30}"
OEIS_RUN=$(realpath -e "$OEIS_RUN")
OEIS_CATALOG=$(realpath -e "$OEIS_CATALOG")
test -f "$OEIS_CATALOG/inventory.sqlite"
export OEIS_RUN OEIS_CATALOG
COLLECTOR=$(realpath -e "${COLLECTOR:-assessment/collector.py}")
LIVE_STATE=$OEIS_RUN
REPORT=$(mktemp -d "$HOME/oeis-policy-XXXXXX")
[[ "$REPORT/" != "$LIVE_STATE/"* ]]
printf '%s\n' "$SPEC002_COMMIT" > "$REPORT/source-revision"
sha256sum "$COLLECTOR" > "$REPORT/collector.sha256"

status() { oeis-learn status --state "$OEIS_RUN"; }
model_at() { printf '%s/model-%08d.pt' "$1" "$(jq -er '.save_generation' "$2")"; }

stop_and_save() (
  local opening=$1 out=$2 cid waiter
  cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
  [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]]
  podman wait "$cid" > "$out.exit" & waiter=$!
  if ! podman kill --signal INT "$cid" >/dev/null; then
    kill "$waiter" 2>/dev/null || true
    wait "$waiter" || true
    exit 1
  fi
  wait "$waiter"
  [[ $(<"$out.exit") == 0 ]]
  status > "$out.pending"
  jq -es '.[0] as $b | .[1] as $a |
    length == 2 and ($b.save_generation // 0) > 0 and
    $a.save_generation > $b.save_generation and $a.elapsed_seconds > $b.elapsed_seconds and
    ($b.run_id | type) == "string" and $a.run_id == $b.run_id and
    ($b.catalog_revision | type) == "string" and $a.catalog_revision == $b.catalog_revision and
    ($a.checkpoint_digest | test("^[0-9a-f]{64}$")) and
    $a.sequences_solved == ($a.solved_full + $a.solved_short) and
    $a.solved_full >= $b.solved_full and $a.verified_structures >= $b.verified_structures' \
    "$opening" "$out.pending" >/dev/null
  while podman container exists "$cid"; do sleep 1; done
  mv -- "$out.pending" "$out"
)

latest_progress() {
  podman logs --tail 40 "$1" 2>&1 |
    jq -Rn '[inputs | fromjson? | select(.run_id != null and (.elapsed_seconds | type) == "number")] | last // empty'
}

status > "$REPORT/prior-status.json"
jq -e '.save_generation > 0 and .run_id != null' "$REPORT/prior-status.json" >/dev/null
if podman container exists "$OEIS_CONTAINER"; then
  stop_and_save "$REPORT/prior-status.json" "$REPORT/before-maintenance.json"
else
  cp "$REPORT/prior-status.json" "$REPORT/before-maintenance.json"
fi
opening="$REPORT/before-maintenance.json"
jq -e '.archive_transfer and .cross_target_matching' "$opening" >/dev/null
export OEIS_FAST_WORKERS="$(jq -er '.fast_workers' "$opening")"
export OEIS_SOLVER_WORKERS="$(jq -er '.solver_workers' "$opening")"
export OEIS_CHECK_WORKERS="$(jq -er '.check_workers' "$opening")"
export OEIS_PROPOSAL_BATCH_SIZE="$(jq -er '.proposal_batch_size' "$opening")"
export OEIS_TRAINING_BATCH_SIZE="$(jq -er '.training_batch_size' "$opening")"
export OEIS_INDEPENDENT_DRAW_RATE="$(jq -er '.independent_draw_rate' "$opening")"

unset OEIS_HIP_IMAGE
export OEIS_DISCOVERY_POLICY=baseline
export OEIS_ASSESSMENT_DIR="/state/assessment-$(date -u +%Y%m%dT%H%M%SZ)"
scripts/run-hip.sh --detach
cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
export OEIS_HIP_IMAGE="$(podman inspect --format '{{.Image}}' "$cid")"
capture="$LIVE_STATE/${OEIS_ASSESSMENT_DIR##*/}"
capture_started=-1
while [[ ! -s "$capture/status.json" ]]; do
  [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]]
  if (( capture_started < 0 )) && [[ -n $(latest_progress "$cid") ]]; then
    capture_started=$SECONDS
  fi
  if (( capture_started >= 0 && SECONDS - capture_started >= 45 )); then
    podman logs --tail 40 "$cid" > "$REPORT/capture-failure.log" 2>&1
    printf 'Missing assessment status at %s. Training is still running. See %s\n' \
      "$capture/status.json" "$REPORT/capture-failure.log" >&2
    exit 1
  fi
  sleep 2
done
latest_progress "$cid" > "$REPORT/maintenance-progress.json"
jq -e '.pending_by_stage and .active_workers' "$REPORT/maintenance-progress.json" >/dev/null
stop_and_save "$opening" "$REPORT/maintenance-end.json"
unset OEIS_ASSESSMENT_DIR
cp -a "$capture" "$REPORT/capture"
python "$COLLECTOR" --summarize-capture "$REPORT/capture" > "$REPORT/capture-summary.json"
python "$COLLECTOR" --compare-status "$opening" "$REPORT/maintenance-end.json" > "$REPORT/maintenance-interval.json"

for entry in A004972 A003860; do
  oeis-learn replay --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --entry "$entry" > "$REPORT/$entry.json"
  jq -e --arg entry "$entry" 'length > 0 and all(.[]; (.checked_indices | length) as $n |
    .outcome == "pass" and (if $entry == "A004972" then .kind == "full" and $n == 100
    else .kind == "short" and $n > 0 and $n < 100 end))' "$REPORT/$entry.json" >/dev/null
done
jq '{handoff:.fast.largest_interval, refill:.fast.largest_ready_refill, recipients}' "$REPORT/capture-summary.json"
jq -e '.fast.complete_batches > 0 and .recipients.complete_probes > 0' "$REPORT/capture-summary.json" >/dev/null
jq '{save_generation,model_version,checkpoint_digest,worker_failures,pending_by_stage}' "$REPORT/maintenance-end.json"
read -r -p "Type proceed after reviewing maintenance and settling the build. " proceed
[[ $proceed == proceed ]]
cp "$REPORT/maintenance-end.json" "$REPORT/baseline-start.json"

# Record the thresholds before opening either window. All three accept decimal values.
read -r -p "Meaningful overall gain or decline, full IDs per hour. " margin
read -r -p "Tolerated original-route loss, full IDs per hour. " original_limit
read -r -p "Tolerated older-target loss increase, nats per token. " retention_limit
active=${OEIS_WINDOW_SECONDS:-25200}
tolerance=${OEIS_WINDOW_TOLERANCE_SECONDS:-120}
panel_size=${OEIS_PANEL_SIZE:-64}
draws=${OEIS_PANEL_DRAWS:-8}
tokens=${OEIS_PANEL_TOKEN_BUDGET:-64}
old_limit=${OEIS_PANEL_OLD_LIMIT:-128}
jq -en --arg rev "$SPEC002_COMMIT" --argjson duration "$active" --argjson tolerance "$tolerance" \
  --argjson gain "$margin" --argjson origin "$original_limit" --argjson retention "$retention_limit" \
  'select([$duration,$tolerance,$gain,$origin,$retention] | all(type == "number" and . >= 0)) |
   select($duration > 0) | {source_revision:$rev, active_seconds:$duration, tolerance_seconds:$tolerance,
   meaningful_full_per_hour:$gain, max_original_full_per_hour_loss:$origin, max_old_target_loss:$retention,
   stopping_rule:"First observed trainer elapsed_seconds at or above opening elapsed_seconds plus target"}' \
  > "$REPORT/criteria.json"
{
  printf '# Discovery policy decision\n\n'
  printf 'Target active duration %s seconds per arm. Timing tolerance %s seconds.\n\n' "$active" "$tolerance"
  printf 'Stop on the first observed live elapsed_seconds at or above opening elapsed_seconds plus the target.\n\n'
  printf 'Meaningful full IDs/hour margin %s. Original-route full IDs/hour loss limit %s. Old-target loss limit %s nats/token.\n\n' \
    "$margin" "$original_limit" "$retention_limit"
  printf 'Freeze %s fresh IDs and up to %s old targets, with %s draws per fresh ID, %s tokens, a %s-second fit and float32 scores.\n' \
    "$panel_size" "$old_limit" "$draws" "$tokens" "$OEIS_SOLVER_FIT_SECONDS"
} > "$REPORT/decision.md"
: "${OEIS_G58_PANEL:?set the G58 handoff panel-visible.jsonl path}"
python "$COLLECTOR" --freeze-panel "$REPORT/panel.json" --state "$LIVE_STATE" --g58-panel "$OEIS_G58_PANEL" \
  --baseline-status "$REPORT/baseline-start.json" --seed "$(python -c 'import secrets; print(secrets.token_hex(16))')" \
  --panel-size "$panel_size" --old-limit "$old_limit" --panel-draws "$draws" --panel-token-budget "$tokens" \
  --panel-fit-seconds "$OEIS_SOLVER_FIT_SECONDS" --out "$REPORT" > "$REPORT/panel-receipt.json"

measure() (
  local arm=$1 state=$2 start=$3 out=$4 cid image log threshold started finished
  export OEIS_RUN="$state" OEIS_DISCOVERY_POLICY="$arm"
  cp "$start" "$out/$arm-opening.json"
  threshold=$(jq -er --argjson seconds "$active" '.elapsed_seconds+$seconds' "$start")
  started=$(date +%s)
  scripts/run-hip.sh --detach
  cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
  image=$(podman inspect --format '{{.Image}}' "$cid")
  [[ "$image" == "$OEIS_HIP_IMAGE" ]]
  while [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]]; do
    log=$(latest_progress "$cid")
    if [[ -n "$log" ]]; then
      [[ -s "$out/$arm-first-live.json" ]] || printf '%s\n' "$log" > "$out/$arm-first-live.json"
      if jq -e --argjson threshold "$threshold" '.elapsed_seconds >= $threshold' <<<"$log" >/dev/null; then
        printf '%s\n' "$log" > "$out/$arm-stop-trigger.json"
        break
      fi
    fi
    sleep 2
  done
  [[ -s "$out/$arm-stop-trigger.json" ]]
  stop_and_save "$start" "$out/$arm-end.json"
  finished=$(date +%s)
  jq -n --arg image "$image" --argjson start "$started" --argjson finish "$finished" \
    --slurpfile opening "$start" --slurpfile live "$out/$arm-first-live.json" \
    '{image:$image, started_unix:$start, finished_unix:$finish, wall_seconds:($finish-$start),
      active_to_first_report:($live[0].elapsed_seconds-$opening[0].elapsed_seconds), unprofiled:true, interruptions:0}' \
    > "$out/$arm-timing.json"
)

rates() {
  local out=$1 arm
  for arm in baseline trial; do
    python "$COLLECTOR" --compare-status "$out/$arm-opening.json" "$out/$arm-end.json" > "$out/$arm-rates.json"
  done
}

score() {
  local out=$1 base=$2 trial=$3
  python "$COLLECTOR" --compare-frozen "$REPORT/panel.json" \
    "$(model_at "$base" "$out/baseline-end.json")" "$(model_at "$trial" "$out/trial-end.json")" \
    --state "$LIVE_STATE" --baseline-state "$base" --trial-state "$trial" \
    --probe-cache "$REPORT/probe-rows" --out "$out"
}

measure baseline "$LIVE_STATE" "$REPORT/baseline-start.json" "$REPORT"
ANCHOR="$REPORT/pre-trial-state"
mkdir "$ANCHOR"
cp -a --reflink=auto "$LIVE_STATE/." "$ANCHOR/"
measure trial "$LIVE_STATE" "$REPORT/baseline-end.json" "$REPORT"

rates "$REPORT"
if ! score "$REPORT" "$ANCHOR" "$LIVE_STATE"; then
  score "$REPORT" "$ANCHOR" "$LIVE_STATE" || true
fi
python "$COLLECTOR" --decide "$REPORT" "$REPORT/criteria.json" > "$REPORT/main-decision.json"
cat "$REPORT/main-decision.json"
selected="$REPORT/main-decision.json"
if [[ $(jq -er '.decision' "$selected") == inconclusive ]]; then
  read -r -p "Press Enter to resume baseline, or type match if one comparison could change the decision and the HIP time is approved. " match
  if [[ $match == match ]]; then
    read -r -p "Record what evidence could change the decision. " reason
    [[ -n "$reason" ]]
    printf '\nMatched comparison rationale. %s\n' "$reason" >> "$REPORT/decision.md"
    matched="$REPORT/matched"
    mkdir "$matched"
    trial_state="$LIVE_STATE"
    if jq -e '.arm_issues.trial | length == 0' "$selected" >/dev/null; then
      cp "$REPORT"/trial-{opening,end,timing,first-live,stop-trigger}.json "$matched/"
    else
      trial_state="$REPORT/matched-trial-state"
      mkdir "$trial_state"
      cp -a --reflink=auto "$ANCHOR/." "$trial_state/"
      measure trial "$trial_state" "$REPORT/baseline-end.json" "$matched"
    fi
    base_state="$REPORT/matched-baseline-state"
    mkdir "$base_state"
    cp -a --reflink=auto "$ANCHOR/." "$base_state/"
    measure baseline "$base_state" "$REPORT/baseline-end.json" "$matched"
    rates "$matched"
    if ! score "$matched" "$base_state" "$trial_state"; then
      score "$matched" "$base_state" "$trial_state" || true
    fi
    python "$COLLECTOR" --decide "$matched" "$REPORT/criteria.json" > "$matched/decision.json"
    selected="$matched/decision.json"
  fi
fi
{
  printf '\n## Decision and resume\n\n'
  jq -r '"Decision **\(.decision)**. Resume in **\(.resume_policy)**.\n\nOverall gain was \(.overall_gain_full_per_hour) full IDs/hour. Original-route loss was \(.original_route_loss_full_per_hour) full IDs/hour. Retention loss was \(.old_target_loss) nats/token."' "$selected"
} >> "$REPORT/decision.md"
cp "$selected" "$REPORT/final-decision.json"
export OEIS_RUN="$LIVE_STATE" OEIS_DISCOVERY_POLICY="$(jq -er '.resume_policy' "$selected")"
status > "$REPORT/resume-from.json"
cmp "$REPORT/resume-from.json" "$REPORT/trial-end.json"
scripts/run-hip.sh --detach
cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
while [[ ! -s "$REPORT/resumed-live.json" ]]; do
  [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]]
  latest_progress "$cid" > "$REPORT/resumed-live.json"
  if [[ ! -s "$REPORT/resumed-live.json" ]]; then sleep 2; fi
done
jq -e --arg policy "$OEIS_DISCOVERY_POLICY" '.discovery_policy == $policy' "$REPORT/resumed-live.json" >/dev/null

return_archive="$REPORT.return.tar.gz.pending"
tar -czf "$return_archive" -C "$REPORT" \
  --exclude='./pre-trial-state' --exclude='./matched-baseline-state' --exclude='./matched-trial-state' .
mv -- "$return_archive" "$REPORT/return.tar.gz"
printf 'Return %s\nKeep the stopped pre-trial state at %s\n' "$REPORT/return.tar.gz" "$ANCHOR"
```
<!-- workstation-sequence:end -->

At the maintenance pause, `maintenance-end.json` must advance from the opening publication and reconcile the outstanding queue and verified counts. Expect `A004972.json` to report full agreement on 100 indices and `A003860.json` to report short agreement on its saved indices. The capture summary must include a complete joined handoff, its longest wait and overlapping coordinator activity, plus distinct-recipient counts from complete probes.

The return archive contains the bounded capture, replay results, exact publication statuses and history, wall and active timing, status-comparer deltas and rates, endpoint probes with completed and missing denominators, and the decision and resume status. Return it once after the chosen policy has resumed. Keep the full stopped pre-trial state on the workstation. If a failed gate or a candidate requiring a build change blocks the next stage, return the evidence available at that stage.

The historical G58 status deltas are the reference for the same collector calculation.

| Publications | New full IDs (original + recipient) | Active seconds | Submissions | Completed recipient audits | Full/hour | Full/million |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| G44–G51 | 138 (72 + 66) | 25,589.282 | 42,249,009 | 10,754,985 | 19.41 | 3.27 |
| G51–G58 | 74 (48 + 26) | 25,628.463 | 40,798,173 | 10,535,382 | 10.39 | 1.81 |

The collector can validate a compact snapshot at its stopped source with `--validate-model MODEL --state STATE`. Save the resulting receipt before distributing the model. `--score-compact MODEL PROMPTS` accepts JSONL rows with `entry`, `visible` and `tokens` and needs only those two files in the compatible CPU runtime. For a legacy publication, `--extract-legacy COPIED_BUNDLE OUTPUT_MODEL --state STATE --baseline-status STATUS` checks the copied full bundle against that publication and extracts one compact model.
