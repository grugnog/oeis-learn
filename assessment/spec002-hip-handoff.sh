#!/usr/bin/env bash
# Run from the reviewed checkout on the HIP workstation. See the Spec 002 quickstart.
set -euo pipefail
die() { printf '%s\n' "$*" >&2; exit 1; }
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
cd -- "$repo"
: "${SPEC002_COMMIT:?set the reviewed 40-character commit from the handoff}"
[[ $(git rev-parse HEAD) == "$SPEC002_COMMIT" ]] || die "Checkout differs from $SPEC002_COMMIT."
[[ -z $(git status --porcelain --untracked-files=normal) ]] || die "Use a clean checkout for the handoff."
resume_report=
stop_after_trial=false
if [[ ${1:-} == --stop-after-trial ]]; then stop_after_trial=true; shift; fi
if (( $# )); then
  [[ $# == 2 && $1 == --continue-from ]] || die "Usage: $0 [--stop-after-trial] [--continue-from MAINTENANCE_REPORT_DIRECTORY]"
  resume_report=$(realpath -e -- "$2")
fi
if $stop_after_trial; then command -v zstd >/dev/null || die "Install zstd for the stopped evidence export."; fi

export OEIS_CONTAINER="${OEIS_CONTAINER:-oeis-discovery}"
previous=${OEIS_PREVIOUS_CONTAINER:-$OEIS_CONTAINER}
export OEIS_SOLVER_FIT_SECONDS="${OEIS_SOLVER_FIT_SECONDS:-30}"
OEIS_RUN=$(realpath -e -- "${OEIS_RUN:-/home/owen/oeis-state}")
OEIS_CATALOG=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001}")
[[ -s "$OEIS_RUN/archive.sqlite" && -f "$OEIS_RUN/writer.lock" ]] || die "Select the existing main state directory."
[[ -s "$OEIS_CATALOG/inventory.sqlite" && -r "$OEIS_CATALOG/snapshot.json" ]] || die "Select the existing catalog."
export OEIS_RUN OEIS_CATALOG
COLLECTOR=assessment/collector.py
LIVE_STATE=$OEIS_RUN
trainer_revision=$SPEC002_COMMIT
trainer_repo=$repo
if [[ -n $resume_report ]]; then
  REPORT=$resume_report
  [[ "$REPORT/" != "$LIVE_STATE/"* && "$REPORT/" != "$OEIS_CATALOG/"* ]] || die "Select the original external maintenance report."
else
  report_parent=$(realpath -e -- "${OEIS_REPORT_PARENT:-$HOME}")
  [[ "$report_parent/" != "$LIVE_STATE/"* && "$report_parent/" != "$OEIS_CATALOG/"* ]] || die "Put the report outside the state and catalog."
  REPORT=$(mktemp -d "$report_parent/oeis-policy-XXXXXX")
fi
if $stop_after_trial; then
  evidence_parent=$(realpath -e -- "${OEIS_EVIDENCE_PARENT:-$REPORT}")
  [[ -d $evidence_parent && -w $evidence_parent && "$evidence_parent/" != "$LIVE_STATE/"* &&
     "$evidence_parent/" != "$OEIS_CATALOG/"* && "$evidence_parent/" != "$REPORT/pre-trial-state/"* ]] ||
     die "Select a writable evidence destination outside the source state and catalog."
fi
exec 8<"$REPORT"
flock -nx 8 || die "Another handoff owns $REPORT."
printf 'Report directory: %s\n' "$REPORT"
pack_return() {
  local pending="$REPORT.return.tar.gz.pending"
  tar -czf "$pending" -C "$REPORT" --exclude='./return.tar.gz' --exclude='oeis-evidence-*' --exclude='./trainer-checkout' --exclude='./pre-trial-state' \
    --exclude='./matched-baseline-state' --exclude='./matched-trial-state' . && mv -- "$pending" "$REPORT/return.tar.gz"
}
on_exit() {
  local rc=$?
  if ((rc)); then
    printf 'Handoff stopped. Review the last output and %s before continuing.\n' "$REPORT" >&2
    if [[ -s "$REPORT/prior-status.json" ]] && pack_return; then printf 'Partial evidence: %s/return.tar.gz\n' "$REPORT" >&2; fi
  fi
}

g58_source() {
  python3 -c 'from assessment.collector import excluded_entries; from pathlib import Path; import sys
ids, digest = excluded_entries(Path(sys.argv[1])); print(digest, len(ids))' "$REPORT/g58-panel-visible.jsonl"
}

prepare_image() {
  local g58=${OEIS_G58_PANEL:-}
  printf '%s\n' "$SPEC002_COMMIT" > "$REPORT/source-revision"
  sha256sum "$COLLECTOR" > "$REPORT/collector.sha256"

  if [[ -z $g58 ]]; then read -r -p 'G58 panel-visible.jsonl or core.tar.zst path: ' g58; fi
  if [[ $g58 == *.tar.zst ]]; then
    tar --zstd -xOf "$g58" --no-anchored --wildcards 'assessment/panel-visible.jsonl' > "$REPORT/g58-panel-visible.jsonl"
  else
    cp -- "$g58" "$REPORT/g58-panel-visible.jsonl"
  fi
  g58_source > "$REPORT/g58-panel-source"

  # Build while the old writer continues. Reuse this image by ID for CPU tools and every HIP start.
  podman build --build-arg "OEIS_CODE_REVISION=$SPEC002_COMMIT" --iidfile "$REPORT/build.iid" \
    -t "localhost/oeis-learn:spec002-${SPEC002_COMMIT:0:12}" "$repo"
}
if [[ -n $resume_report ]]; then
  for marker in baseline-opening.json trial-opening.json pre-trial-state decision.md panel.json; do
    [[ ! -e "$REPORT/$marker" ]] || die "The report already contains $marker. Refusing to repeat a prepared or measured comparison."
  done
  trainer_revision=$(<"$REPORT/source-revision")
  [[ $trainer_revision =~ ^[0-9a-f]{40}$ && $(<"$REPORT/build.iid") =~ ^(sha256:)?[0-9a-f]{64}$ ]] || die "Missing immutable trainer revision or image ID."
  git merge-base --is-ancestor "$trainer_revision" "$SPEC002_COMMIT" || die "The current handoff does not include the recorded trainer revision."
  [[ $(<"$REPORT/maintenance-end.json.exit") == 0 ]] || die "Maintenance did not exit cleanly."
  jq -e --arg rev "$trainer_revision" --slurpfile catalog "$OEIS_CATALOG/snapshot.json" '
    .source_revision == $rev and .discovery_policy == "baseline" and .catalog_revision == $catalog[0].commit' \
    "$REPORT/maintenance-end.json" >/dev/null || die "The recorded trainer, policy or catalog does not match the maintenance stop."
  jq -e --arg state "$LIVE_STATE" --arg catalog "$OEIS_CATALOG" '
    any(.Mounts[]; .Source == $state and .Destination == "/state" and .RW == true) and
    any(.Mounts[]; .Source == $catalog and .Destination == "/catalog" and .RW == false)' "$REPORT/maintenance-end.json.container" >/dev/null ||
    die "The main state or catalog differs from the recorded maintenance mount."
  if podman container exists "$OEIS_CONTAINER"; then die "Trainer container $OEIS_CONTAINER already exists. Inspect its status before continuing."
  else rc=$?; (( rc == 1 )) || die "Could not inspect the trainer container."; fi
  flock -sn "$LIVE_STATE/writer.lock" true || die "A writer owns the main state. Continuation requires the stopped maintenance publication."
else
  trap on_exit EXIT
  prepare_image
fi
recorded_image=$(<"$REPORT/build.iid")
OEIS_HIP_IMAGE=$(podman image inspect --format '{{.Id}}' "$recorded_image")
export OEIS_HIP_IMAGE
[[ ${OEIS_HIP_IMAGE#sha256:} == "${recorded_image#sha256:}" ]] || die "The installed image differs from the recorded build ID."
[[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$OEIS_HIP_IMAGE") == "$trainer_revision" ]] || die "Image label differs from the trainer revision."
cpu() {
  local entry=$1
  shift
  # SQLite's mode=ro readers can create WAL sidecars on the state mount.
  podman --runtime=crun run --rm --init --userns=keep-id \
    --mount "type=bind,src=$repo,dst=/handoff,readonly" --workdir /handoff \
    --mount "type=bind,src=$LIVE_STATE,dst=$LIVE_STATE" --mount "type=bind,src=$REPORT,dst=$REPORT" \
    --mount "type=bind,src=$OEIS_CATALOG,dst=$OEIS_CATALOG,readonly" \
    -e OEIS_CATALOG -e OMP_NUM_THREADS=1 --entrypoint "$entry" "$OEIS_HIP_IMAGE" "$@"
}
[[ $(cpu python3 -c 'from oeis_learn import _native; print(_native.build_revision())') == "$trainer_revision" ]] || die "Installed wheel differs from the trainer revision."
podman --runtime=crun run --rm --userns=keep-id --group-add=keep-groups \
  --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" --entrypoint python3 "$OEIS_HIP_IMAGE" \
  -c 'import torch; assert torch.version.hip and torch.cuda.is_available(), "HIP is unavailable"'
status() { cpu oeis-learn status --state "${1:-$OEIS_RUN}"; }
same_json() { jq -es 'length == 2 and .[0] == .[1]' "$1" "$2" >/dev/null; }
model_at() { printf '%s/model-%08d.pt' "$1" "$(jq -er '.save_generation' "$2")"; }
start_trainer() { "$trainer_repo/scripts/run-hip.sh" --detach 8<&-; }

stop_and_save() (
  local opening=$1 out=$2 name=${3:-$OEIS_CONTAINER} allow_same=${4:-false} cid waiter autoremove
  podman container inspect "$name" | jq -e --arg state "$OEIS_RUN" --arg catalog "$OEIS_CATALOG" '
    .[0] | select(.State.Running == true
      and any(.Mounts[]; .Destination == "/state" and .Source == $state and .RW)
      and any(.Mounts[]; .Destination == "/catalog" and .Source == $catalog and .RW == false))
    | {Id, AutoRemove:.HostConfig.AutoRemove, Mounts:[.Mounts[] |
      select(.Destination == "/state" or .Destination == "/catalog") | {Source,Destination,RW}]}' \
    > "$out.container" || die "Running container $name does not match the state and read-only catalog."
  cid=$(jq -er .Id "$out.container")
  autoremove=$(jq -r .AutoRemove "$out.container")
  [[ $autoremove == true || $name != "$OEIS_CONTAINER" ]] || die "This container retains its name after exit. Set OEIS_PREVIOUS_CONTAINER=$name and choose a free OEIS_CONTAINER for the new trainer."
  printf 'Sending SIGINT to %s and waiting for its final publication.\n' "$name" >&2
  podman wait "$cid" > "$out.exit" & waiter=$!
  if ! podman kill --signal INT "$cid" >/dev/null; then
    kill "$waiter" 2>/dev/null || true
    wait "$waiter" || true
    exit 1
  fi
  wait "$waiter"
  [[ $(<"$out.exit") == 0 ]] || die "Trainer did not exit cleanly. See $out.exit."
  date +%s > "$out.finished-unix"
  status > "$out.pending"
  jq -es --argjson allow_same "$allow_same" '.[0] as $b | .[1] as $a |
    length == 2 and ($b.save_generation // 0) > 0 and
    (($a.save_generation > $b.save_generation and $a.elapsed_seconds > $b.elapsed_seconds) or
      ($allow_same and $a == $b)) and
    ($b.run_id | type) == "string" and $a.run_id == $b.run_id and
    ($b.catalog_revision | type) == "string" and $a.catalog_revision == $b.catalog_revision and
    ($a.checkpoint_digest | test("^[0-9a-f]{64}$")) and
    $a.sequences_solved == ($a.solved_full + $a.solved_short) and
    all(["solved_full","solved_short","verified_structures","model_version"][]; . as $k |
      ($b[$k] | type) == "number" and ($a[$k] | type) == "number" and $a[$k] >= $b[$k])' \
    "$opening" "$out.pending" >/dev/null || die "The final publication did not advance cleanly. Inspect $out.pending."
  if [[ $autoremove == true ]]; then
    while podman container exists "$cid"; do sleep 1; done
  fi
  flock -sn "$OEIS_RUN/writer.lock" true || die "Another writer still owns $OEIS_RUN."
  mv -- "$out.pending" "$out"
)

latest_progress() {
  podman logs --tail 40 "$1" 2>&1 |
    jq -Rn '[inputs | fromjson? | select(.run_id != null and (.elapsed_seconds | type) == "number")] | last // empty'
}

first_progress() {
  local cid=$1 opening=$2 policy=$3 out=$4
  while [[ ! -s $out ]]; do
    [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]] || die "Trainer exited before reporting progress."
    latest_progress "$cid" > "$out"
    if [[ ! -s $out ]]; then sleep 2; fi
  done
  jq -es --arg policy "$policy" --arg revision "$trainer_revision" '.[0] as $b | .[1] as $a |
    $a.run_id == $b.run_id and $a.catalog_revision == $b.catalog_revision and
    $a.save_generation == $b.save_generation and $a.model_version >= $b.model_version and
    $a.source_revision == $revision and $a.discovery_policy == $policy and
    ($a.pending_by_stage | type) == "object" and ($a.active_workers | type) == "array"' \
    "$opening" "$out" >/dev/null || die "Live progress does not match the requested restart. Inspect $out."
}

validate_compact() {
  local state=$1 ending=$2 receipt=$3
  cpu python3 "$COLLECTOR" --validate-model "$(model_at "$state" "$ending")" --state "$state" > "$receipt" || return 1
  jq -es '.[0] as $e | .[1] as $r | $r.generation == $e.save_generation and
    all(["run_id","catalog_revision","model_version","checkpoint_digest","source_revision"][]; . as $k | $r[$k] == $e[$k])' \
    "$ending" "$receipt" >/dev/null
}

published_statuses() {
  # The completed SQLite rows survive checkpoint-file rotation. Read them in one transaction.
  cpu python3 -c 'from pathlib import Path
import sys
from assessment.collector import pinned_archive, save
from oeis_learn.state import publication
state, report = map(Path, sys.argv[1:3])
with pinned_archive(state) as db:
    for generation in map(int, sys.argv[3:]):
        receipt, counts, _ = publication(db, generation)
        save(report / f"G{generation}.json", dict(counts, checkpoint_digest=receipt["checkpoint_digest"]))' "$LIVE_STATE" "$@"
}
use_settings() {
  local saved=$1
  jq -e '.archive_transfer and .cross_target_matching' "$saved" >/dev/null
  OEIS_FAST_WORKERS=$(jq -er '.fast_workers' "$saved")
  OEIS_SOLVER_WORKERS=$(jq -er '.solver_workers' "$saved")
  OEIS_CHECK_WORKERS=$(jq -er '.check_workers' "$saved")
  OEIS_PROPOSAL_BATCH_SIZE=$(jq -er '.proposal_batch_size' "$saved")
  OEIS_TRAINING_BATCH_SIZE=$(jq -er '.training_batch_size' "$saved")
  OEIS_INDEPENDENT_DRAW_RATE=$(jq -er '.independent_draw_rate' "$saved")
  export OEIS_FAST_WORKERS OEIS_SOLVER_WORKERS OEIS_CHECK_WORKERS OEIS_PROPOSAL_BATCH_SIZE OEIS_TRAINING_BATCH_SIZE OEIS_INDEPENDENT_DRAW_RATE
}

take_maintenance() {
  local opening cid capture capture_started pair
  local -a generations
  published_statuses "$REPORT" 44 51 58
  for pair in 44-51 51-58; do
    python3 "$COLLECTOR" --compare-status "$REPORT/G${pair%-*}.json" "$REPORT/G${pair#*-}.json" > "$REPORT/G$pair-rates.json"
  done
  jq -es 'map([(.full_per_hour*100 | round), (.full_per_million_submissions*100 | round),
    .first_full_by_route.original, .first_full_by_route.cross_target]) == [[1941,327,72,66],[1039,181,48,26]]' \
    "$REPORT/G44-51-rates.json" "$REPORT/G51-58-rates.json" >/dev/null || die "G58 reference windows did not reconcile."

  status > "$REPORT/prior-status.json"
  jq -es --slurpfile catalog "$OEIS_CATALOG/snapshot.json" 'length == 1 and (.[0] |
    .save_generation > 0 and .run_id != null and .catalog_revision == $catalog[0].commit and
    .archive_transfer and .cross_target_matching and
    ([.fast_workers,.solver_workers,.check_workers,.proposal_batch_size,.training_batch_size,.independent_draw_rate] |
     all(type == "number")))' "$REPORT/prior-status.json" >/dev/null || die "Catalog or saved training settings do not match the continuing run."
  if [[ $previous != "$OEIS_CONTAINER" ]] && podman container exists "$OEIS_CONTAINER"; then die "New trainer name is already in use."; fi
  if podman container exists "$previous"; then
    stop_and_save "$REPORT/prior-status.json" "$REPORT/before-maintenance.json" "$previous" true
  else
    rc=$?; (( rc == 1 )) || die "Could not check Podman container $previous."
    flock -sn "$LIVE_STATE/writer.lock" true || die "The state still has a writer. Select its container name."
    cp "$REPORT/prior-status.json" "$REPORT/before-maintenance.json"
  fi
  opening="$REPORT/before-maintenance.json"
  use_settings "$opening"
  export OEIS_DISCOVERY_POLICY=baseline
  export OEIS_ASSESSMENT_DIR="/state/assessment-$(date -u +%Y%m%dT%H%M%SZ)"
  start_trainer
  cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
  capture="$LIVE_STATE/${OEIS_ASSESSMENT_DIR##*/}"
  first_progress "$cid" "$opening" baseline "$REPORT/maintenance-progress.json"
  capture_started=$SECONDS
  while [[ ! -s "$capture/status.json" ]]; do
    [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]]
    if (( SECONDS - capture_started >= 45 )); then
      podman logs --tail 40 "$cid" > "$REPORT/capture-failure.log" 2>&1
      printf 'Missing assessment status at %s. Training is still running. See %s\n' \
        "$capture/status.json" "$REPORT/capture-failure.log" >&2
      exit 1
    fi
    sleep 2
  done
  cp -a "$capture" "$REPORT/capture"
  stop_and_save "$opening" "$REPORT/maintenance-end.json"
  unset OEIS_ASSESSMENT_DIR
  mapfile -t generations < <(seq "$(jq -er '.save_generation' "$opening")" "$(jq -er '.save_generation' "$REPORT/maintenance-end.json")")
  published_statuses "$REPORT/publications" "${generations[@]}"
  python3 "$COLLECTOR" --compare-status "$opening" "$REPORT/maintenance-end.json" > "$REPORT/maintenance-interval.json"
}

capture_summary="$REPORT/capture-summary.json"
if [[ -n $resume_report ]]; then
  ending="$REPORT/maintenance-end.json"
  status > "$REPORT/continuation-status.json"
  same_json "$ending" "$REPORT/continuation-status.json" ||
    die "The latest complete main publication differs from the maintenance endpoint. Inspect continuation-status.json before launching."
  cmp "$REPORT/g58-panel-source" <(g58_source) ||
    die "The G58 exclusion panel differs from the maintenance source."
  validate_compact "$LIVE_STATE" "$ending" "$REPORT/continuation-model.json" || die "The stopped endpoint model failed source validation."
  same_json "$REPORT/maintenance-model.json" "$REPORT/continuation-model.json" ||
    die "Compact model receipt differs from the maintenance return."
  if [[ $trainer_revision != "$SPEC002_COMMIT" ]]; then
    # run-hip.sh verifies its own checkout against the OCI label on every launch.
    trainer_repo="$REPORT/trainer-checkout"
    if [[ ! -e $trainer_repo ]]; then git worktree add --detach "$trainer_repo" "$trainer_revision"; fi
    [[ $(git -C "$trainer_repo" rev-parse HEAD) == "$trainer_revision" ]] &&
      git -C "$trainer_repo" diff --quiet "$trainer_revision" -- scripts/run-hip.sh || die "Trainer launcher differs from its recorded revision."
  fi
  use_settings "$ending"
  OEIS_SOLVER_FIT_SECONDS=$(jq -er '.solver_fit_seconds' "$ending")
  printf '%s\n' "$SPEC002_COMMIT" > "$REPORT/measurement-tools-revision"
  sha256sum "$COLLECTOR" > "$REPORT/measurement-collector.sha256"
  capture_summary="$REPORT/capture-summary-reviewed.json"
  trap on_exit EXIT
else
  take_maintenance
  validate_compact "$LIVE_STATE" "$REPORT/maintenance-end.json" "$REPORT/maintenance-model.json" || die "Maintenance compact model failed source validation."
fi
unset OEIS_ASSESSMENT_DIR
python3 "$COLLECTOR" --summarize-capture "$REPORT/capture" > "$capture_summary"

for entry in A004972 A003860; do
  if [[ -z $resume_report ]]; then
    cpu oeis-learn replay --catalog "$OEIS_CATALOG" --state "$OEIS_RUN" --entry "$entry" > "$REPORT/$entry.json"
  fi
  jq -e --arg entry "$entry" 'length > 0 and all(.[]; (.checked_indices | length) as $n |
    .outcome == "pass" and (if $entry == "A004972" then .kind == "full" and $n == 100
    else .kind == "short" and $n > 0 and $n < 100 end))' "$REPORT/$entry.json" >/dev/null
done
jq '{largest_observed:.fast.largest_interval, joined_handoff:.fast.largest_complete_interval,
  refill:.fast.largest_ready_refill, recipients}' "$capture_summary"
jq -e --slurpfile end "$REPORT/maintenance-end.json" '.status as $s |
  (.invalid_trace_records == 0 and ($s.coordinator_spans_enqueued | type) == "number" and
   $s.coordinator_spans_enqueued >= .fast.coordinator_spans_recorded and
   ([$s.started_ns,$s.stopped_ns] | all(type == "number"))) as $accounted |
  .status_available and .status.run_id == $end[0].run_id and
  (.status.reason == "time_limit" or .status.reason == "byte_limit") and
  (.status.cases | length) <= 4 and .fast.complete_batches > 0 and
  .recipients.complete_probes > 0 and
  ([.fast.largest_interval,.fast.largest_complete_interval] | all(
    .coordinator_activity_complete or ($accounted and $s.started_ns <= .start_ns and
      .ns <= $s.stopped_ns and .coordinator_majority_span != null)))' \
  "$capture_summary" >/dev/null || die "The bounded capture did not establish the handoff and recipient evidence. Review the report before opening a window."
jq '{save_generation,model_version,checkpoint_digest,worker_failures,pending_by_stage}' "$REPORT/maintenance-end.json"
if [[ -z $resume_report ]]; then
  read -r -p "Type proceed to measure this build, or hold for a fixed-workload benchmark or failed gate. " proceed
  [[ $proceed == proceed ]] || die "Maintenance is stopped at the verified save. Return the maintenance evidence before either window."
fi
cp "$REPORT/maintenance-end.json" "$REPORT/baseline-start.json"

active=${OEIS_WINDOW_SECONDS:-25200}
tolerance=${OEIS_WINDOW_TOLERANCE_SECONDS:-120}
panel_size=${OEIS_PANEL_SIZE:-64}
draws=${OEIS_PANEL_DRAWS:-8}
tokens=${OEIS_PANEL_TOKEN_BUDGET:-64}
old_limit=${OEIS_PANEL_OLD_LIMIT:-128}
if $stop_after_trial; then
  margin=${OEIS_GAIN_MARGIN:-2}
  original_limit=${OEIS_ORIGINAL_LOSS_LIMIT:-1}
  retention_limit=${OEIS_RETENTION_LOSS_LIMIT:-0.10}
  after_trial=stop_and_export
else
  read -r -p "Meaningful overall gain or decline, full IDs per hour. " margin
  read -r -p "Tolerated original-route loss, full IDs per hour. " original_limit
  read -r -p "Tolerated older-target loss increase, nats per token. " retention_limit
  after_trial=decide_and_resume
fi
jq -en --arg rev "$trainer_revision" --arg tools "$SPEC002_COMMIT" --argjson duration "$active" --argjson tolerance "$tolerance" \
  --arg action "$after_trial" --argjson gain "$margin" --argjson origin "$original_limit" --argjson retention "$retention_limit" \
  'select([$duration,$tolerance,$gain,$origin,$retention] | all(type == "number" and isfinite and . >= 0)) |
   select($duration > 0) | {source_revision:$rev, handoff_revision:$tools, active_seconds:$duration, tolerance_seconds:$tolerance,
   after_trial:$action, meaningful_full_per_hour:$gain, max_original_full_per_hour_loss:$origin, max_old_target_loss:$retention,
   stopping_rule:"First observed trainer elapsed_seconds at or above opening elapsed_seconds plus target"}' \
  > "$REPORT/criteria.json"
{
  printf '# Discovery policy decision\n\n'
  printf 'Target active duration %s seconds per arm. Timing tolerance %s seconds.\n\n' "$active" "$tolerance"
  printf 'Stop on the first observed live elapsed_seconds at or above opening elapsed_seconds plus the target.\n\n'
  if $stop_after_trial; then
    printf 'The run stops at the trial endpoint. Review the raw evidence before choosing any policy or code change.\n\n'
  fi
  printf 'Meaningful full IDs/hour margin %s. Original-route full IDs/hour loss limit %s. Old-target loss limit %s nats/token.\n\n' \
    "$margin" "$original_limit" "$retention_limit"
  printf 'Freeze %s fresh IDs and up to %s old targets, with %s draws per fresh ID, %s tokens, a %s-second fit and float32 scores.\n' \
    "$panel_size" "$old_limit" "$draws" "$tokens" "$OEIS_SOLVER_FIT_SECONDS"
} > "$REPORT/decision.md"
cpu python3 "$COLLECTOR" --freeze-panel "$REPORT/panel.json" --state "$LIVE_STATE" --g58-panel "$REPORT/g58-panel-visible.jsonl" \
  --baseline-status "$REPORT/baseline-start.json" --seed "$(python3 -c 'import secrets; print(secrets.token_hex(16))')" \
  --panel-size "$panel_size" --old-limit "$old_limit" --panel-draws "$draws" --panel-token-budget "$tokens" \
  --panel-fit-seconds "$OEIS_SOLVER_FIT_SECONDS" --out "$REPORT" > "$REPORT/panel-receipt.json"

measure() (
  local arm=$1 state=$2 start=$3 out=$4 cid image log threshold started finished follower log_exit tick
  export OEIS_RUN="$state" OEIS_DISCOVERY_POLICY="$arm"
  status > "$out/$arm-opening.json"
  same_json "$start" "$out/$arm-opening.json" || die "The $arm state differs from its selected opening publication."
  threshold=$(jq -er --argjson seconds "$active" '.elapsed_seconds+$seconds' "$start")
  started=$(date +%s)
  start_trainer
  cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
  if $stop_after_trial; then
    # Follow the trainer's ordinary console output before Podman removes the stopped container.
    podman logs --follow "$cid" > "$out/$arm.log" 2>&1 8<&- & follower=$!
    trap 'kill "$follower" 2>/dev/null || true; wait "$follower" 2>/dev/null || true' EXIT
  fi
  image=$(podman image inspect --format '{{.Id}}' "$(podman inspect --format '{{.Image}}' "$cid")")
  [[ "$image" == "$OEIS_HIP_IMAGE" ]]
  first_progress "$cid" "$start" "$arm" "$out/$arm-first-live.json"
  while [[ $(podman inspect --format '{{.State.Running}}' "$cid") == true ]]; do
    log=$(latest_progress "$cid")
    if [[ -n "$log" ]]; then
      if jq -e --argjson threshold "$threshold" '.elapsed_seconds >= $threshold' <<<"$log" >/dev/null; then
        printf '%s\n' "$log" > "$out/$arm-stop-trigger.json"
        break
      fi
    fi
    sleep 2
  done
  [[ -s "$out/$arm-stop-trigger.json" ]]
  stop_and_save "$start" "$out/$arm-end.json"
  if $stop_after_trial; then
    # The training container has gone. A stuck logging client must not delay the other arm or the export.
    for ((tick=0; tick<20; tick++)); do kill -0 "$follower" 2>/dev/null || break; sleep 0.25; done
    kill -KILL "$follower" 2>/dev/null || true
    log_exit=0
    wait "$follower" || log_exit=$?
    trap - EXIT
    printf '%s\n' "$log_exit" > "$out/$arm.log-exit"
  fi
  finished=$(<"$out/$arm-end.json.finished-unix")
  jq -n --arg image "$image" --argjson start "$started" --argjson finish "$finished" \
    --slurpfile opening "$start" --slurpfile live "$out/$arm-first-live.json" \
    '{image:$image, started_unix:$start, finished_unix:$finish, wall_seconds:($finish-$start),
      active_to_first_report:($live[0].elapsed_seconds-$opening[0].elapsed_seconds), unprofiled:true, interruptions:0}' \
    > "$out/$arm-timing.json"
)

copy_stopped() (
  local source=$1 destination=$2
  # Hold the production writer lock for the whole copy, including SQLite and its sidecars.
  exec 9<"$source/writer.lock"
  flock --shared --nonblock 9 || die "A writer owns $source. A stopped copy is required."
  mkdir -- "$destination"
  cp -a --dereference --reflink=auto -- "$source/." "$destination/"
)

rates() {
  local out=$1 arm
  for arm in baseline trial; do
    python3 "$COLLECTOR" --compare-status "$out/$arm-opening.json" "$out/$arm-end.json" > "$out/$arm-rates.json"
  done
}

probe() {
  local out=$1 base=$2 trial=$3
  cpu python3 "$COLLECTOR" --compare-frozen "$REPORT/panel.json" \
    "$(model_at "$base" "$out/baseline-end.json")" "$(model_at "$trial" "$out/trial-end.json")" \
    --state "$LIVE_STATE" --baseline-state "$base" --trial-state "$trial" \
    --probe-cache "$REPORT/probe-rows" --out "$out" > /dev/null
}

score() {
  local out=$1 base=$2 trial=$3 validated=true
  validate_compact "$base" "$out/baseline-end.json" "$out/baseline-model.json" || validated=false
  validate_compact "$trial" "$out/trial-end.json" "$out/trial-model.json" || validated=false
  if ! "$validated"; then
    printf 'Missing a validated endpoint model. Retention is unavailable.\n' | tee "$out/probe-error.txt" >&2
    return
  fi
  if ! probe "$out" "$base" "$trial" 2> "$out/probe.log"; then
    if [[ -s "$out/frozen.json" ]]; then cp "$out/frozen.json" "$out/frozen-first-attempt.json"; fi
    # The collector reuses complete rows and retries missing stages under the same endpoint/panel key.
    probe "$out" "$base" "$trial" 2>> "$out/probe.log" || printf 'CPU probe still incomplete. See %s\n' "$out/probe.log" >&2
  fi
}

measure baseline "$LIVE_STATE" "$REPORT/baseline-start.json" "$REPORT"
ANCHOR="$REPORT/pre-trial-state"
copy_stopped "$LIVE_STATE" "$ANCHOR"
status "$ANCHOR" > "$REPORT/anchor-status.json"
same_json "$REPORT/baseline-end.json" "$REPORT/anchor-status.json" || die "The stopped copy differs from the baseline endpoint."
measure trial "$LIVE_STATE" "$REPORT/baseline-end.json" "$REPORT"

mapfile -t generations < <(seq "$(jq -er '.save_generation + 1' "$REPORT/baseline-start.json")" "$(jq -er '.save_generation' "$REPORT/trial-end.json")")
published_statuses "$REPORT/publications" "${generations[@]}"
rates "$REPORT"
score "$REPORT" "$ANCHOR" "$LIVE_STATE"
if $stop_after_trial; then
  for arm in baseline trial; do
    source_state=$LIVE_STATE
    if [[ $arm == baseline ]]; then source_state=$ANCHOR; fi
    if [[ -s "$REPORT/$arm-model.json" ]] && cpu python3 "$COLLECTOR" \
        --score-conditioning "$(model_at "$source_state" "$REPORT/$arm-end.json")" "$REPORT/panel.json" \
        > "$REPORT/$arm-conditioning.pending" 2> "$REPORT/$arm-conditioning.log"; then
      mv -- "$REPORT/$arm-conditioning.pending" "$REPORT/$arm-conditioning.json"
    else
      printf '%s conditioning scores unavailable. The endpoint files can be scored offline.\n' "$arm" >&2
    fi
  done
  printf 'Training stopped at G%s. Exporting the two windows.\n' "$(jq -er .save_generation "$REPORT/trial-end.json")"
  python3 -m assessment.export_stopped --report "$REPORT" --state "$LIVE_STATE" --out "$evidence_parent"
  exit 0
fi
python3 "$COLLECTOR" --decide "$REPORT" "$REPORT/criteria.json" > "$REPORT/main-decision.json"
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
      copy_stopped "$ANCHOR" "$trial_state"
      measure trial "$trial_state" "$REPORT/baseline-end.json" "$matched"
    fi
    base_state="$REPORT/matched-baseline-state"
    copy_stopped "$ANCHOR" "$base_state"
    measure baseline "$base_state" "$REPORT/baseline-end.json" "$matched"
    rates "$matched"
    score "$matched" "$base_state" "$trial_state"
    python3 "$COLLECTOR" --decide "$matched" "$REPORT/criteria.json" > "$matched/decision.json"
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
same_json "$REPORT/resume-from.json" "$REPORT/trial-end.json" || die "The latest main save differs from the trial endpoint."
start_trainer
cid=$(podman inspect --format '{{.Id}}' "$OEIS_CONTAINER")
first_progress "$cid" "$REPORT/resume-from.json" "$OEIS_DISCOVERY_POLICY" "$REPORT/resumed-live.json"

pack_return
printf 'Return %s\nKeep the stopped pre-trial state at %s\n' "$REPORT/return.tar.gz" "$ANCHOR"
