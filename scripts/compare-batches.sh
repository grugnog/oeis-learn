#!/usr/bin/env bash
# Compare widths on copies of one HIP checkpoint, optionally resuming the main run.
set -euo pipefail
podman_pid=
stop_comparison() {
    trap '' INT TERM
    if [[ -n $podman_pid ]]; then
        kill -TERM "$podman_pid" 2>/dev/null || true
        wait "$podman_pid" || true
    fi
    exit "$1"
}
trap 'stop_comparison 130' INT
trap 'stop_comparison 143' TERM
resume=false
if [[ ${1:-} == --resume-training ]]; then
    resume=true
    shift
fi
if (( $# < 2 )); then
    echo "Usage: $0 [--resume-training] SECONDS WIDTH [WIDTH ...]" >&2
    exit 2
fi
workers=${OEIS_SOLVER_WORKERS:-8}
for value in "$@" "$workers"; do
    if ! [[ $value =~ ^0*[1-9][0-9]*$ ]]; then
        echo "Expected a positive whole number, got '$value'" >&2
        exit 2
    fi
done
seconds=$1
shift
widths=("$@")
catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001}")
baseline=$(realpath -e -- "${OEIS_RUN:-/home/owen/oeis-state}")
image=$(podman image inspect --format '{{ .Id }}' oeis-learn:hip)
script_dir=$(dirname -- "$(realpath -- "$0")")
reports=${baseline}-trials
mkdir -p -- "$reports"
exec 8>"$reports/compare.lock"
if ! flock --exclusive --nonblock 8; then
    echo "Another comparison or its resumed trainer owns $reports." >&2
    exit 1
fi

box=(podman --runtime=crun run --rm --init --userns=keep-id --group-add=keep-groups
     --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}"
     --mount "type=bind,src=$catalog,dst=/catalog,readonly"
     -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST)
in_state() {
    local state=$1 rc=0
    shift
    # Waiting on the client this way lets a signal to the overnight launcher
    # reach the running container while its trainer can still checkpoint.
    "${box[@]}" --mount "type=bind,src=$state,dst=/state" "$image" "$@" 8>&- 9>&- &
    podman_pid=$!
    wait "$podman_pid" || rc=$?
    podman_pid=
    return "$rc"
}

# Hold the training writer's lock only while making the copies. Each trial can
# then update its own SQLite database, bundles and lock file independently.
trials=()
{
    if ! flock --shared --nonblock 9; then
        echo "Stop the writer for $baseline and wait for its checkpoint before copying." >&2
        exit 1
    fi
    output=$(mktemp -d -- "$reports/run-XXXXXXXX")
    ln -sfnT -- "${output##*/}" "$reports/latest"
    : > "$output/results.jsonl"
    echo "Running image $image. Results in $reports/latest/results.jsonl ($output)." >&2
    in_state "$baseline" status --state /state > "$output/before.json"
    if ! previous=$(jq -er 'select((.save_generation | type) == "number" and .save_generation > 0)
            | .proposal_batch_size // 8 | select(type == "number" and . >= 1 and floor == .)' "$output/before.json"); then
        echo "The baseline needs a completed checkpoint with a valid proposal width." >&2
        exit 1
    fi
    for width in "${widths[@]}"; do
        trial=$(mktemp -d -- "$output/batch-$width.XXXXXX")
        cp -a --dereference --reflink=auto -- "$baseline" "$trial/state"
        cp -- "$output/before.json" "$trial/before.json"
        trials+=("$trial")
    done
} 9<"$baseline/writer.lock"

training=(run --catalog /catalog --state /state --device hip --solver-workers "$workers")
measure() {
    local trial=$1 width=$2
    in_state "$trial/state" "${training[@]}" --proposal-batch-size "$width" --run-seconds "$seconds" \
        > "$trial/progress.jsonl" || return
    in_state "$trial/state" status --state /state > "$trial/after.json" || return
    jq -ces --arg seconds "$seconds" --arg width "$width" --arg workers "$workers" \
        -f "$script_dir/compare-status.jq" "$trial/before.json" "$trial/after.json"
}

failed=0
for i in "${!trials[@]}"; do
    trial=${trials[i]}
    width=${widths[i]}
    echo "Running batch $width for $seconds seconds. Progress in $trial/progress.jsonl" >&2
    if measure "$trial" "$width" > "$trial/metrics.json" 2> "$trial/stderr.log"; then
        row=$(< "$trial/metrics.json")
        outcome=completed
    else
        rc=$?
        case $rc in 130|143) exit "$rc" ;; esac
        failed=1
        outcome=failed
        row='{}'
        echo "Batch $width failed. See $trial/stderr.log" >&2
    fi
    jq -cn --argjson row "$row" --arg width "$width" --arg outcome "$outcome" --arg trial "${trial##*/}" \
        '$row + {proposal_batch_size: ($width | tonumber), $outcome, $trial}' | tee -a "$output/results.jsonl"
done

if [[ $resume == false ]]; then exit "$failed"; fi
jq -cs --argjson previous "$previous" '
    map(select(.outcome == "completed" and .new_full > 0 and .tokens_per_second > 0))
    | sort_by(-.full_per_hour, (.proposal_batch_size != $previous), .proposal_batch_size) | first
    | if . then {proposal_batch_size, full_per_hour, new_full, reason: "highest_full_per_hour"}
      else {proposal_batch_size: $previous, reason: "keep_checkpoint_width"} end
' "$output/results.jsonl" | tee "$output/selection.json"
width=$(jq -er .proposal_batch_size "$output/selection.json")
box+=(--name "${OEIS_CONTAINER:-oeis-discovery}")
echo "Resuming $baseline at width $width. Progress in $reports/latest/training.jsonl" >&2
in_state "$baseline" "${training[@]}" --proposal-batch-size "$width" \
    > "$output/training.jsonl" 2> "$output/training.stderr.log" || {
    rc=$?
    echo "Training exited with status $rc. See $output/training.stderr.log" >&2
    exit "$rc"
}
