#!/usr/bin/env bash
# Only --compare-format6 reads operator inputs. All writes go to private diagnostic state.
set -euo pipefail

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
    state=$(realpath -e -- "${OEIS_RUN:-$HOME/oeis-state}")
    catalog=${OEIS_CATALOG:-}
    if [[ -z $catalog && -f $state/launch.json ]]; then
        catalog=$(python3 -B - "$state" <<'PYTHON'
import json, sys
from pathlib import Path

root = Path(sys.argv[1])
config = root / "launch.json"
if config.is_symlink():
    raise SystemExit("Indirect managed launch selection")
saved = json.loads(config.read_bytes())
catalog = Path(saved["catalog"])
if (saved["state"] != str(root) or saved["history"] != str(root/"history")
        or saved.get("history_roots") or not catalog.is_absolute() or any(c in str(catalog) for c in ",\r\n")):
    raise SystemExit("Invalid managed launch selection. Check OEIS_RUN and OEIS_CATALOG.")
print(catalog)
PYTHON
        )
    fi
    catalog=$(realpath -e -- "${catalog:-$HOME/oeis-corpus-001}")
    output_root=$(realpath -e -- "$HOME")
    for input in "$state" "$catalog"; do
        if [[ ! -d $input || $input == / || $input == *[,$'\n\r']* || $output_root/ == "$input/"* ]]; then
            echo "Use direct input directories that don't contain the output directory" >&2
            exit 2
        fi
    done
    if [[ $state/ == "$catalog/"* || $catalog/ == "$state/"* || -e $state/switch.pending ]]; then
        echo "Expected distinct, settled archive and catalog paths" >&2
        exit 2
    fi
    for file in "$state/archive.sqlite" "$state/writer.lock" "$catalog/inventory.sqlite" "$catalog/snapshot.json"; do
        if [[ ! -f $file || -L $file ]]; then
            echo "Check OEIS_RUN and OEIS_CATALOG. Missing or indirect input $file" >&2
            exit 2
        fi
    done
    exec 9<"$state/writer.lock"
    flock -sn 9 || { echo "Stop training before comparing the archive" >&2; exit 1; }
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

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
revision=$(git -C "$repo" rev-parse HEAD)
label='{{ index .Config.Labels "org.opencontainers.image.revision" }}'
ref=${OEIS_HIP_IMAGE:-}
if [[ -z $ref ]]; then
    for tag in "${tags[@]}"; do
        if [[ $(podman image inspect --format "$label" "$tag" 2>/dev/null) == "$revision" ]]; then
            ref=$tag
            break
        fi
    done
fi
if [[ -z $ref ]]; then
    ref=${tags[0]}
    echo "Building the workstation image for $revision" >&2
    podman build --build-arg "OEIS_CODE_REVISION=$revision" "${target[@]}" -t "$ref" "$repo"
fi
image=$(podman image inspect --format '{{.Id}}' "${ref#sha256:}")
image=${image#sha256:}
if [[ $(podman image inspect --format "$label" "$image") != "$revision" ]]; then
    echo "Image $ref does not match $revision. Unset OEIS_HIP_IMAGE to build this checkout." >&2
    exit 1
fi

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
