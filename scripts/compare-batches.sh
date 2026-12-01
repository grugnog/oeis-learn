#!/usr/bin/env bash
# Run each proposal width from the same completed checkpoint on the HIP workstation.
set -euo pipefail
trap 'exit 130' INT
if (( $# < 2 )); then
    echo "Usage: $0 SECONDS WIDTH [WIDTH ...]" >&2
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

# Hold the training writer's lock only while making the copies. Each trial can
# then update its own SQLite database, bundles and lock file independently.
trials=()
{
    if ! flock --shared --nonblock 9; then
        echo "Stop the writer for $baseline and wait for its checkpoint before copying." >&2
        exit 1
    fi
    output=$(mktemp -d -- "${baseline}-trials.XXXXXX")
    echo "Running image $image. Trial files in $output" >&2
    for width in "${widths[@]}"; do
        trial=$(mktemp -d -- "$output/batch-$width.XXXXXX")
        cp -a --dereference --reflink=auto -- "$baseline" "$trial/state"
        trials+=("$trial")
    done
} 9<"$baseline/writer.lock"

for i in "${!trials[@]}"; do
    trial=${trials[i]}
    width=${widths[i]}
    box=(podman --runtime=crun run --rm --init --userns=keep-id --group-add=keep-groups
         --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}"
         --mount "type=bind,src=$catalog,dst=/catalog,readonly"
         --mount "type=bind,src=$trial/state,dst=/state" "$image")
    "${box[@]}" status --state /state > "$trial/before.json"
    if ! jq -e '.save_generation > 0' "$trial/before.json" >/dev/null; then
        echo "The baseline needs a completed checkpoint." >&2
        exit 1
    fi
    echo "Running batch $width for $seconds seconds. Progress in $trial/progress.jsonl" >&2
    "${box[@]}" run --catalog /catalog --state /state --device hip --solver-workers "$workers" \
        --proposal-batch-size "$width" --run-seconds "$seconds" > "$trial/progress.jsonl"
    "${box[@]}" status --state /state > "$trial/after.json"
    jq -ces --arg seconds "$seconds" --arg width "$width" --arg workers "$workers" \
        -f "$script_dir/compare-status.jq" "$trial/before.json" "$trial/after.json" | tee -a "$output/results.jsonl"
done
