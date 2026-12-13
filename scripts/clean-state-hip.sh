#!/usr/bin/env bash
# Pack a stopped requalification output with its revision-matched installed wheel.
set -euo pipefail
case "${1:-}" in
    ""|--dry-run|--verify-only|--canary) ;;
    *) echo "Usage: $0 [--dry-run | --verify-only | --canary]" >&2; exit 2 ;;
esac
(( $# <= 1 ))
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
catalog=$(realpath -e -- "${OEIS_CATALOG:-$HOME/oeis-corpus-001}")
out=${OEIS_CLEAN_ROOT:?Set OEIS_CLEAN_ROOT to the output directory}
out=$(realpath -m -- "$out")
inputs=("$catalog")
source_mounts=()
original_option=()
if [[ ${1-} != --canary ]]; then
    rebuild=$(realpath -e -- "${OEIS_REQUALIFICATION:?Set OEIS_REQUALIFICATION to the handoff containing rebuilt/}")
    inputs+=("$rebuild")
    source_mounts+=(--mount "type=bind,src=$rebuild,dst=/rebuild,readonly")
    if [[ -n ${OEIS_ORIGINAL:-} ]]; then
        original=$(realpath -e -- "$OEIS_ORIGINAL")
        inputs+=("$original")
        source_mounts+=(--mount "type=bind,src=$original,dst=/original,readonly")
        original_option=(--original-state /original)
    fi
    for variable in OEIS_HISTORY_DIR OEIS_CONVERSION_HISTORY; do
        if [[ -n ${!variable:-} ]]; then
            history=$(realpath -e -- "${!variable}")
            inputs+=("$history")
            source_mounts+=(--mount "type=bind,src=$history,dst=/source-$variable,readonly"
                            -e "$variable=/source-$variable")
        fi
    done
fi
# Reject overlapping inputs and outputs before creating the destination.
python3 - "$out" "${inputs[@]}" <<'CHECK'
from pathlib import Path
import sys
out, *inputs = map(Path, sys.argv[1:])
if any(out == p or out in p.parents or p in out.parents for p in inputs):
    raise SystemExit("Clean output overlaps an input directory")
CHECK
mkdir -p -- "$out"
revision=$(git -C "$repo" rev-parse HEAD)
ref=${OEIS_HIP_IMAGE:-oeis-learn:clean-${revision:0:12}}
if [[ -z ${OEIS_HIP_IMAGE:-} ]] && ! podman image exists "$ref"; then
    podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$ref" "$repo" >&2
fi
image=$(podman image inspect --format '{{.Id}}' "$ref")
[[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") == "$revision" ]] || {
    echo "Image revision differs from checkout $revision" >&2; exit 1;
}
pod=(podman --runtime=crun run --rm --init --userns=keep-id --group-add=keep-groups
     --mount "type=bind,src=$catalog,dst=/catalog,readonly"
     "${source_mounts[@]}"
     --mount "type=bind,src=$out,dst=/clean"
     -e TMPDIR=/clean -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=$image")
if [[ -n ${OEIS_CANARY_MANIFEST:-} ]]; then
    pod+=(--mount "type=bind,src=$(realpath -e -- "$OEIS_CANARY_MANIFEST"),dst=/canary.json,readonly")
fi
if [[ ${1-} == --canary ]]; then
    exec "${pod[@]}" --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
         --mount "type=bind,src=$repo/scripts,dst=/validation,readonly" --entrypoint python3 \
         "$image" /validation/clean-state-canary.py
fi
selection=()
if [[ -n ${OEIS_REBUILD_GENERATION:-} ]]; then selection+=(--generation "$OEIS_REBUILD_GENERATION"); fi
if [[ -v OEIS_REWRITE_RULES ]]; then selection+=(--rules "$OEIS_REWRITE_RULES"); fi
exec "${pod[@]}" "$image" clean-state --catalog /catalog --state /rebuild/rebuilt \
     "${original_option[@]}" "${selection[@]}" --destination /clean/oeis-state --history /clean/history "$@"
