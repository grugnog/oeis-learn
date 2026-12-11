#!/usr/bin/env bash
# Measure one interval on the continuing lab run. All training stays in its main state.
set -euo pipefail
if (( $# < 2 || $# > 3 )) || ! [[ $1 =~ ^[1-9][0-9]*$ && $2 =~ ^[1-9][0-9]*$ && ${3:-3600} =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: $0 PROPOSAL_WIDTH CHECK_WORKERS [SECONDS, default 3600]" >&2
    exit 2
fi
width=$1 checkers=$2 seconds=${3:-3600}
fast=${OEIS_FAST_WORKERS:-1} solvers=${OEIS_SOLVER_WORKERS:-8} training=${OEIS_TRAINING_BATCH_SIZE:-16}
if ! [[ $fast =~ ^[1-9][0-9]*$ && $solvers =~ ^[1-9][0-9]*$ && $training =~ ^(8|16|32)$ ]]; then
    echo "OEIS_FAST_WORKERS and OEIS_SOLVER_WORKERS must be positive and OEIS_TRAINING_BATCH_SIZE must be 8, 16 or 32" >&2
    exit 2
fi
catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001/}")
state=$(realpath -e -- "${OEIS_RUN:-/home/owen/oeis-state}")
history=${OEIS_HISTORY_DIR:-$state.history}
mkdir -p -- "$history"
history=$(realpath -e -- "$history")
history_mount=(--mount "type=bind,src=$history,dst=/history" -e OEIS_HISTORY_DIR=/history)
cold=${OEIS_CONVERSION_HISTORY:-$(dirname -- "$state")/history}
if [[ -f $state/conversion.receipt.json && -f $cold/clean-pin.json ]]; then
    history_mount+=(--mount "type=bind,src=$(realpath -e -- "$cold"),dst=/history-origin,readonly" -e OEIS_CONVERSION_HISTORY=/history-origin)
fi
render=$(realpath -e -- "${OEIS_RENDER_NODE:-/dev/dri/renderD128}")
image=$(podman image inspect --format '{{.Id}}' "${OEIS_HIP_IMAGE:-oeis-learn:hip}")
scripts=$(dirname -- "$(realpath -- "$0")")
mkdir -p -- "$state/throughput"
out=$(mktemp -d -- "$state/throughput/w$width-c$checkers-t$training-XXXXXXXX")
echo "Recording $image in $out" >&2

container=(podman --runtime=crun run --rm --init --userns=keep-id --group-add=keep-groups "${history_mount[@]}"
    --device /dev/kfd --device "$render"
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" --mount "type=bind,src=$state,dst=/state"
    -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST)
train=("${container[@]}" --name "${OEIS_CONTAINER:-oeis-discovery}" "$image" run --catalog /catalog --state /state
    --device hip --solver-workers "$solvers" --check-workers "$checkers" --proposal-batch-size "$width"
    --training-batch-size "$training"
    --archive-transfer --cross-target-matching --independent-draw-rate 1)
# Historical comparison images always used one fast fitter.
if [[ $fast != 1 ]]; then train+=(--fast-workers "$fast"); fi
status() { "${container[@]}" "$image" status --state /state; }
status > "$out/before.json"
measured='.proposal_deferrals_from_generation != null and .training_metrics.feature_prep_cpu_seconds != null'
if ! jq -e "$measured" "$out/before.json" >/dev/null; then
    # Publish a measured baseline once when upgrading an older checkpoint.
    "${train[@]}" --run-seconds 1 > "$out/baseline.jsonl"
    status > "$out/before.json"
    jq -e "$measured" "$out/before.json" >/dev/null
fi

gpu=/sys/class/drm/${render##*/}/device
vram_total=null
if [[ -r $gpu/mem_info_vram_total ]]; then read -r vram_total < "$gpu/mem_info_vram_total" || vram_total=null; fi
sample_gpu() {
    local busy used
    while read -r busy < "$gpu/gpu_busy_percent"; do
        used=null
        if [[ -r $gpu/mem_info_vram_used ]]; then read -r used < "$gpu/mem_info_vram_used" || used=null; fi
        printf '{"unix_s":%s,"busy_pct":%s,"vram_used_bytes":%s}\n' "$EPOCHSECONDS" "$busy" "$used"
        sleep 1
    done
}
sampler=
stop_sampler() {
    if [[ -n $sampler ]]; then
        kill "$sampler" 2>/dev/null || true
        wait "$sampler" 2>/dev/null || true
        sampler=
    fi
}
: > "$out/gpu.jsonl"
if [[ -r $gpu/gpu_busy_percent ]]; then
    sample_gpu > "$out/gpu.jsonl" &
    sampler=$!
    trap stop_sampler EXIT
fi
"${train[@]}" --run-seconds "$seconds" > "$out/progress.jsonl"
stop_sampler
status > "$out/after.json"
jq -ces --arg seconds "$seconds" --arg width "$width" --arg fast "$fast" --arg workers "$solvers" --arg checkers "$checkers" --arg training "$training" \
    -f "$scripts/compare-status.jq" "$out/before.json" "$out/after.json" |
    jq --arg image "$image" --argjson total "$vram_total" --slurpfile gpu "$out/gpu.jsonl" '. + {image_id: $image,
        gpu_samples: ($gpu | length), mean_gpu_busy_pct: ($gpu | map(.busy_pct) | if length > 0 then add / length else null end),
        peak_vram_used_bytes: ($gpu | map(.vram_used_bytes) | max), total_vram_bytes: $total}' > "$out/metrics.json.pending"
mv -- "$out/metrics.json.pending" "$out/metrics.json"
cat -- "$out/metrics.json"
