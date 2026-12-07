#!/usr/bin/env bash
# Build this checkout and resume the continuous HIP run on lab.
set -euo pipefail

if (( $# > 1 )) || [[ $# == 1 && ${1-} != --detach ]]; then
    echo "Usage: $0 [--detach]" >&2
    exit 2
fi

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001/}")
state=${OEIS_RUN:-/home/owen/oeis-state}
mkdir -p -- "$state"
state=$(realpath -e -- "$state")
revision=$(git -C "$repo" rev-parse HEAD)
image_ref=${OEIS_HIP_IMAGE:-oeis-learn:hip}
if [[ -z ${OEIS_HIP_IMAGE:-} ]]; then
    podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$image_ref" "$repo"
fi
image=$(podman image inspect --format '{{.Id}}' "$image_ref")
if [[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") != "$revision" ]]; then
    echo "Image revision differs from checkout $revision" >&2
    exit 1
fi

run_options=(--discovery-policy "${OEIS_DISCOVERY_POLICY:-trial}")
if [[ -n ${OEIS_SOLVER_FIT_SECONDS:-} ]]; then
    run_options+=(--solver-fit-seconds "$OEIS_SOLVER_FIT_SECONDS")
fi
if [[ -n ${OEIS_ASSESSMENT_DIR:-} ]]; then
    run_options+=(--assessment-dir "$OEIS_ASSESSMENT_DIR")
fi

exec podman --runtime=crun run "$@" --rm --init --name "${OEIS_CONTAINER:-oeis-discovery}" \
    --userns=keep-id --group-add=keep-groups \
    --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" --mount "type=bind,src=$state,dst=/state" \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=$image" \
    "$image" run --catalog /catalog --state /state --device hip \
    --fast-workers "${OEIS_FAST_WORKERS:-2}" --solver-workers "${OEIS_SOLVER_WORKERS:-16}" \
    --check-workers "${OEIS_CHECK_WORKERS:-8}" --proposal-batch-size "${OEIS_PROPOSAL_BATCH_SIZE:-64}" \
    --training-batch-size "${OEIS_TRAINING_BATCH_SIZE:-32}" --archive-transfer --cross-target-matching \
    --independent-draw-rate "${OEIS_INDEPENDENT_DRAW_RATE:-1.0}" \
    "${run_options[@]}"
