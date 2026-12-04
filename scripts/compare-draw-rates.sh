#!/usr/bin/env bash
# Run full/half and half/full from paired checkpoints, then resume the main trainer.
set -euo pipefail
seconds=${1-3600}
if (( $# > 1 )) || ! [[ $seconds =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: $0 [positive whole seconds per interval, default 3600]" >&2
    exit 2
fi
catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001}")
main=$(realpath -e -- "${OEIS_RUN:-/home/owen/oeis-state}")
scripts=$(dirname -- "$(realpath -- "$0")")
image=$(podman image inspect --format '{{ .Id }}' oeis-learn:hip)
revision=$(jq -er '.commit | strings | select(length > 0)' "$catalog/snapshot.json")
render_node=${OEIS_RENDER_NODE:-/dev/dri/renderD128}
reports=${main}-draw-rate-trials
mkdir -p -- "$reports"
exec 8>"$reports/compare.lock"
if ! flock --exclusive --nonblock 8; then
    echo "Another comparison or its resumed trainer owns $reports." >&2
    exit 1
fi
output=$(mktemp -d -- "$reports/run-XXXXXXXX")
echo "Comparing independent draws on $image. Files in $output." >&2
jq -cn --arg image "$image" --arg catalog "$revision" --arg node "$render_node" --argjson seconds "$seconds" \
    '{image_id:$image, catalog_revision:$catalog, device:"hip", render_node:$node,
      requested_seconds:$seconds, proposal_batch_size:64, solver_workers:8}' \
    > "$output/settings.json"
results=$output/results.jsonl
: > "$results"

podman_pid=
launching=false
stop_code=0
stop() {
    # A signal can arrive between starting the Podman client and recording its PID.
    if [[ $launching == true ]]; then
        stop_code=$1
        return
    fi
    trap '' INT TERM
    if [[ -n $podman_pid ]]; then
        kill -TERM "$podman_pid" 2>/dev/null || true
        wait "$podman_pid" || true
    fi
    exit "$1"
}
trap 'stop 130' INT
trap 'stop 143' TERM
in_state() {
    local state=$1 rc=0
    local name=()
    shift
    if ! jq -e --arg revision "$revision" '.commit == $revision' "$catalog/snapshot.json" >/dev/null; then
        echo "Catalog revision changed during the comparison." >&2
        return 1
    fi
    if [[ $state == "$main" && $1 == run ]]; then name=(--name "${OEIS_CONTAINER:-oeis-discovery}"); fi
    launching=true
    podman --runtime=crun run --rm --init --userns=keep-id --group-add=keep-groups "${name[@]}" \
        --device /dev/kfd --device "$render_node" \
        --mount "type=bind,src=$catalog,dst=/catalog,readonly" --mount "type=bind,src=$state,dst=/state" \
        -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST "$image" "$@" 8>&- 9>&- &
    podman_pid=$!
    launching=false
    if (( stop_code )); then stop "$stop_code"; fi
    wait "$podman_pid" || rc=$?
    podman_pid=
    return "$rc"
}
training=(run --catalog /catalog --state /state --device hip --proposal-batch-size 64 --solver-workers 8)

snapshot_pair() {
    local dir=$output/$1 rate
    mkdir -p -- "$dir" || return
    {
        if ! flock --shared --nonblock 9; then
            echo "Stop the writer for $main and wait for its checkpoint." >&2
            return 1
        fi
        in_state "$main" status --state /state > "$dir/before.json" || return
        if ! jq -e '(.save_generation | type) == "number" and .save_generation > 0' "$dir/before.json" >/dev/null; then
            echo "The main state needs a completed checkpoint." >&2
            return 1
        fi
        if [[ $1 == B ]] && ! cmp -s -- "$dir/before.json" "$output/bridge/after.json"; then
            echo "Checkpoint B differs from the completed production interval." >&2
            return 1
        fi
        for rate in 1.0 0.5; do
            mkdir -- "$dir/$rate" || return
            cp -a --dereference --reflink=auto -- "$main" "$dir/$rate/state" || return
            cp -- "$dir/before.json" "$dir/$rate/before.json" || return
        done
    } 9<"$main/writer.lock"
}

interval() {
    local state=$1 dir=$2 rate=$3 rc=0
    in_state "$state" "${training[@]}" --independent-draw-rate "$rate" --run-seconds "$seconds" \
        > "$dir/progress.jsonl" || rc=$?
    case $rc in 130|143) return "$rc" ;; esac
    in_state "$state" status --state /state > "$dir/after.json" || return
    if (( rc )); then
        echo "The trainer exited with status $rc." >&2
        return "$rc"
    fi
    jq -ces --arg seconds "$seconds" --arg width 64 --arg workers 8 --arg rate "$rate" \
        -f "$scripts/compare-status.jq" "$dir/before.json" "$dir/after.json" > "$dir/metrics.json"
}

record() {
    local pair=$1 rate=$2 outcome=$3 metrics=$4 generation=$5
    jq -cn --slurpfile settings "$output/settings.json" --arg pair "$pair" --argjson rate "$rate" \
        --arg outcome "$outcome" --argjson metrics "$metrics" --argjson generation "$generation" \
        '$settings[0] + {pair:$pair, independent_draw_rate:$rate, start_generation:$generation, outcome:$outcome} + $metrics' \
        | tee -a "$results"
}
measure_pair() {
    local pair=$1 rate dir generation rc
    shift
    generation=$(jq -er .save_generation "$output/$pair/before.json")
    for rate in "$@"; do
        dir=$output/$pair/$rate
        echo "Pair $pair, draw rate $rate, checkpoint $generation. Progress in $dir/progress.jsonl" >&2
        if interval "$dir/state" "$dir" "$rate" 2> "$dir/stderr.log"; then
            record "$pair" "$rate" completed "$(< "$dir/metrics.json")" "$generation"
        else
            rc=$?
            case $rc in 130|143) exit "$rc" ;; esac
            echo "Pair $pair at rate $rate failed (exit $rc). See $dir/stderr.log" >&2
            record "$pair" "$rate" failed '{}' "$generation"
        fi
    done
}

snapshot_pair A
ln -sfnT -- "${output##*/}" "$reports/latest"
measure_pair A 1.0 0.5

bridge=$output/bridge
mkdir -- "$bridge"
echo "Advancing the original main state at full rate. Progress in $bridge/progress.jsonl" >&2
advance_main() {
    in_state "$main" status --state /state > "$bridge/before.json" || return
    if ! cmp -s -- "$output/A/before.json" "$bridge/before.json"; then
        echo "The main checkpoint changed after pair A was copied." >&2
        return 1
    fi
    interval "$main" "$bridge" 1.0
}
if advance_main 2> "$bridge/stderr.log" && snapshot_pair B 2>> "$bridge/stderr.log"; then
    measure_pair B 0.5 1.0
else
    rc=$?
    case $rc in 130|143) exit "$rc" ;; esac
    echo "Pair B has no validated later checkpoint. See $bridge/stderr.log" >&2
    record B 0.5 skipped '{}' null
    record B 1.0 skipped '{}' null
fi

jq -cesf "$scripts/select-draw-rate.jq" "$results" | tee "$output/selection.json"
rate=$(jq -er .independent_draw_rate "$output/selection.json")
echo "Resuming $main at draw rate $rate. Progress in $reports/latest/training.jsonl" >&2
in_state "$main" "${training[@]}" --independent-draw-rate "$rate" \
    > "$output/training.jsonl" 2> "$output/training.stderr.log" || {
    rc=$?
    echo "Training exited with status $rc. See $output/training.stderr.log" >&2
    exit "$rc"
}
