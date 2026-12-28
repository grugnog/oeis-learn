#!/usr/bin/env bash
# Only --compare-format6 reads operator inputs. All writes go to private diagnostic state.
set -euo pipefail
source "$(dirname -- "$0")/storage-runtime.sh"

mode=pilot
output_root=$HOME
comparison_stage=
comparison=()
target=()
options=()
tags=(oeis-learn:storage-pilot oeis-learn:hip)
if [[ $# == 2 && $1 == --compare-format6 && ( $2 == --held-out || $2 == --rehearse ) ]]; then
    options=("$2")
    set -- "$1"
fi
if [[ $# == 1 && $1 == --compare-format6 ]] ||
   [[ $# == 2 && $1 == --hip-trace && $2 == --compare-format6 ]]; then
    output_root=$(realpath -e -- "$HOME")
    storage_inputs "$output_root"
    comparison_stage=comparison
    comparison=(--mount "type=bind,src=$state,dst=/source,readonly"
                --mount "type=bind,src=$catalog,dst=/catalog,readonly")
    set -- "$1"
fi
runtime=()
devices=()
previous=()
if (( $# == 0 )); then
    repeat=2
elif (( $# >= 2 )) && [[ $1 == --long-positions ]]; then
    mode=long-positions
    comparison_stage=$mode
    repeat=1
    options=("${@:2}")
    output_root=$(realpath -e -- "${OEIS_STORAGE_ROOT:-$HOME}")
    if [[ ! -d $output_root || ! -w $output_root || $output_root == *[,$'\n\r']* ]]; then
        echo "Choose a writable OEIS_STORAGE_ROOT directory without commas or line breaks." >&2
        exit 2
    fi
elif (( $# == 1 )) && [[ $1 == --compare-format6 ]]; then
    mode=compare-format6
    repeat=1
elif (( $# == 1 )) && [[ $1 == --hip-throughput || $1 == --hip-calibrate || $1 == --hip-trace ]]; then
    mode=hip
    if [[ $1 == --hip-calibrate ]]; then mode=hip-calibrate; fi
    if [[ $1 == --hip-trace ]]; then mode=hip-trace; fi
    repeat=1
    runtime=(--runtime=crun)
    devices=(--group-add=keep-groups --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}")
elif (( $# == 1 )) && [[ $1 == --live ]]; then
    mode=live
    repeat=2
elif (( $# == 1 )) && [[ $1 == --latency ]]; then
    repeat=17  # Six pairs give 102 routine saves and restores per arm.
else
    printf 'Usage: %s [--latency | --live | --hip-throughput | --hip-calibrate | --long-positions N [N ...] | --compare-format6 [--held-out | --rehearse] | --hip-trace [--compare-format6]]\n' "$0" >&2
    exit 2
fi

if [[ -n $comparison_stage ]]; then
    tags=(oeis-learn:storage-comparison)
    target=(--target storage-comparison)
fi

if [[ -n ${OEIS_STORAGE_RETRY:-} ]]; then
    if [[ $mode != hip-calibrate ]]; then
        printf 'OEIS_STORAGE_RETRY requires --hip-calibrate.\n' >&2
        exit 2
    fi
    source_dir=$(cd -- "$OEIS_STORAGE_RETRY" && pwd -P)
    for name in design.json raw.jsonl; do
        if [[ ! -f $source_dir/$name || -L $source_dir/$name ]]; then
            printf 'Expected a private interrupted trial with a direct %s.\n' "$name" >&2
            exit 2
        fi
        previous+=(--mount "type=bind,src=$source_dir/$name,dst=/previous/$name,readonly")
    done
    options=(--continue-from /previous)
fi

storage_image

work=$(mktemp -d "$output_root/oeis-storage-$mode.XXXXXXXX")
printf 'Storage %s for %s\nWriting results to %s\n' "$mode" "$revision" "$work"
run_storage_pilot() {
    local stage=$1
    shift
    podman "${runtime[@]}" run --rm --init --network=none --userns=keep-id "$@" \
    --workdir /opt/oeis-learn "${previous[@]}" \
    --mount "type=bind,src=$repo/scripts,dst=/opt/oeis-learn/scripts,readonly" \
    --mount "type=bind,src=$repo/tests,dst=/opt/oeis-learn/tests,readonly" \
    --mount "type=bind,src=$work,dst=/out" \
    -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/opt/oeis-learn/tests \
    -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 \
    -e RAYON_NUM_THREADS=1 -e PYTHONHASHSEED=0 \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=sha256:$image" \
    --entrypoint /bin/bash "$image" -ec '
        if [[ $2 == long-positions ]]; then
            exec python3 -m scripts.storage_workstation /out/comparison --long-positions "${@:3}"
        fi
        if [[ $2 == comparison ]]; then
            exec python3 -m scripts.storage_workstation /out/comparison --compare /source /catalog "${@:3}"
        fi
        if [[ $2 == hip-trace ]]; then
            exec python3 -m scripts.profile_storage /out/trial --trace-groups --accelerator hip --waves 240
        fi
        if [[ $2 == hip-calibrate ]]; then
            exec python3 -m scripts.profile_storage /out/trial --rate-calibration --accelerator hip \
                --seconds 36 --waves 336 --burst-waves 576 "${@:3}"
        fi
        if [[ $2 == hip ]]; then
            exec python3 -m scripts.profile_storage /out/trial --throughput --accelerator hip
        fi
        if [[ $2 == live ]]; then
            exec python3 -m scripts.profile_storage /out/trial --live-trial --repeat "$1"
        fi
        python3 -m scripts.profile_storage /out/paced --repeat "$1"
        python3 -m scripts.compare_storage /out/paced --pilot > /out/summary.json
        cat /out/summary.json
    ' pilot "$repeat" "$stage" "${options[@]}"
}

if [[ -n $comparison_stage ]]; then
    # Each stage has its own container. Never expose the stopped save to training.
    comparison_exit=0
    display=(cat)
    if [[ ${options[0]:-} == --rehearse ]]; then
        display=(python3 -B "$repo/scripts/storage_workstation.py" "$work" --display)
    fi
    run_storage_pilot "$comparison_stage" "${comparison[@]}" 2>&1 | tee "$work/comparison.log" |
        "${display[@]}" || comparison_exit=$?
    if [[ $mode != hip-trace ]]; then
        python3 -B "$repo/scripts/storage_workstation.py" "$work" --pack "$comparison_exit"
        exit "$comparison_exit"
    fi
    if (( comparison_exit >= 128 )); then exit "$comparison_exit"; fi
    trace_exit=0
    run_storage_pilot "$mode" "${devices[@]}" 2>&1 | tee "$work/pilot.log" || trace_exit=$?
    python3 -B "$repo/scripts/storage_workstation.py" "$work" --pack "$comparison_exit" "$trace_exit"
    if (( comparison_exit )); then exit "$comparison_exit"; fi
    exit "$trace_exit"
fi
run_storage_pilot "$mode" "${devices[@]}" 2>&1 | tee "$work/pilot.log"
