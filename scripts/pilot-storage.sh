#!/usr/bin/env bash
# Synthetic storage diagnostics using the installed workstation wheel. No training state.
set -euo pipefail

mode=pilot
runtime=()
devices=()
retry=()
previous=()
if (( $# == 0 )); then
    repeat=2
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
    printf 'Usage: %s [--latency | --live | --hip-throughput | --hip-calibrate | --hip-trace]\n' "$0" >&2
    exit 2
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
    retry=(--continue-from /previous)
fi

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
revision=$(git -C "$repo" rev-parse HEAD)
label='{{ index .Config.Labels "org.opencontainers.image.revision" }}'
ref=${OEIS_HIP_IMAGE:-}
if [[ -z $ref ]]; then
    for tag in oeis-learn:storage-pilot oeis-learn:hip; do
        if [[ $(podman image inspect --format "$label" "$tag" 2>/dev/null) == "$revision" ]]; then
            ref=$tag
            break
        fi
    done
fi
if [[ -z $ref ]]; then
    ref=oeis-learn:storage-pilot
    echo "Building the workstation image for $revision" >&2
    podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$ref" "$repo"
fi
image=$(podman image inspect --format '{{.Id}}' "${ref#sha256:}")
image=${image#sha256:}
if [[ $(podman image inspect --format "$label" "$image") != "$revision" ]]; then
    echo "Image $ref does not match $revision. Unset OEIS_HIP_IMAGE to build this checkout." >&2
    exit 1
fi

work=$(mktemp -d "$HOME/oeis-storage-$mode.XXXXXXXX")
printf 'Storage %s for %s\nWriting results to %s\n' "$mode" "$revision" "$work"
podman "${runtime[@]}" run --rm --init --network=none --userns=keep-id "${devices[@]}" \
    --workdir /opt/oeis-learn "${previous[@]}" \
    --mount "type=bind,src=$repo/scripts,dst=/opt/oeis-learn/scripts,readonly" \
    --mount "type=bind,src=$repo/tests,dst=/opt/oeis-learn/tests,readonly" \
    --mount "type=bind,src=$work,dst=/out" \
    -e HOME=/tmp -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/opt/oeis-learn/tests \
    -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 \
    -e RAYON_NUM_THREADS=1 -e PYTHONHASHSEED=0 \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=sha256:$image" \
    --entrypoint /bin/bash "$image" -ec '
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
    ' pilot "$repeat" "$mode" "${retry[@]}" 2>&1 | tee "$work/pilot.log"
