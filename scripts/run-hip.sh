#!/usr/bin/env bash
# Build this checkout and resume the continuous HIP run on lab.
set -euo pipefail

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
container=${OEIS_CONTAINER:-oeis-discovery}
if [[ $# == 1 && $1 == --monitor ]]; then
    podman logs --follow --tail 1 "$container" | python3 "$repo/scripts/monitor-progress.py"
    exit
fi
if (( $# > 1 )) || [[ $# == 1 && ${1-} != --detach ]]; then
    echo "Usage: $0 [--detach | --monitor]" >&2
    exit 2
fi

automatic=1
if [[ -n ${OEIS_FAST_WORKERS:-}${OEIS_SOLVER_WORKERS:-}${OEIS_CHECK_WORKERS:-} ]]; then
    automatic=0
fi
case ${OEIS_AUTO_WORKERS:-$automatic} in
    0) workers=(--fast-workers "${OEIS_FAST_WORKERS:-2}" --solver-workers "${OEIS_SOLVER_WORKERS:-16}"
                --check-workers "${OEIS_CHECK_WORKERS:-12}") ;;
    1)
        if [[ $automatic == 0 ]]; then
            echo "OEIS_AUTO_WORKERS=1 conflicts with fixed worker counts" >&2
            exit 2
        fi
        workers=(--auto-workers) ;;
    *) echo "OEIS_AUTO_WORKERS must be 0 or 1" >&2; exit 2 ;;
esac

# A maintenance selection supplies every mount and the image as one unit.
# Read data only. Never source shell commands from the launch file.
if [[ -n ${OEIS_LAUNCH_FILE:-} ]]; then
    exec 9>>"$OEIS_LAUNCH_FILE.lock"
    flock -sn 9 || { echo "Launch selection is under maintenance" >&2; exit 1; }
    mapfile -t launch < <(python3 - "$OEIS_LAUNCH_FILE" <<'PY'
import json, pathlib, re, sys
config = json.loads(pathlib.Path(sys.argv[1]).read_bytes())
image = config["image"]
revision = config.get("revision", "")
if not re.fullmatch("[0-9a-f]{40}", revision):
    raise SystemExit("Expected full validated image revision")
if not re.fullmatch("sha256:[0-9a-f]{64}", image):
    raise SystemExit("Expected immutable launch image")
roots = config["history_roots"]
if not isinstance(roots, list):
    raise SystemExit("Invalid retained history roots")
cold = config.get("conversion_history") or config["history"]
paths = [config["catalog"], config["state"], config["history"], cold, *roots]
for path in paths:
    if (not pathlib.Path(path).is_absolute() or not pathlib.Path(path).is_dir()
            or any(c in path for c in "\n\r:,")):
        raise SystemExit("Invalid or unavailable launch directory")
for field in [*paths[:4], ":".join(roots), image, revision]:
    print(field)
PY
    )
    [[ ${#launch[@]} == 7 ]] || exit 1
    OEIS_CATALOG=${launch[0]}
    OEIS_RUN=${launch[1]}
    OEIS_HISTORY_DIR=${launch[2]}
    OEIS_CONVERSION_HISTORY=${launch[3]}
    OEIS_HISTORY_ROOTS=${launch[4]}
    OEIS_HIP_IMAGE=${launch[5]}
    revision=${launch[6]}
    revision_source="validated launch selection"
else
    revision=$(git -C "$repo" rev-parse HEAD)
    revision_source=checkout
fi

catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001/}")
state=${OEIS_RUN:-/home/owen/oeis-state}
mkdir -p -- "$state"
state=$(realpath -e -- "$state")
source "$repo/scripts/hip-history.sh"
image_ref=${OEIS_HIP_IMAGE:-oeis-learn:hip}
if [[ -z ${OEIS_HIP_IMAGE:-} ]]; then
    podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$image_ref" "$repo" >&2
fi
image=$(podman image inspect --format '{{.Id}}' "$image_ref")
if [[ -n ${OEIS_LAUNCH_FILE:-} && $image != "$image_ref" ]]; then
    echo "Image differs from the validated launch selection" >&2
    exit 1
fi
if [[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") != "$revision" ]]; then
    echo "Image revision differs from $revision_source $revision" >&2
    exit 1
fi

run_options=()
if [[ -n ${OEIS_SOLVER_FIT_SECONDS:-} ]]; then
    run_options+=(--solver-fit-seconds "$OEIS_SOLVER_FIT_SECONDS")
fi
if [[ -n ${OEIS_ASSESSMENT_DIR:-} ]]; then
    run_options+=(--assessment-dir "$OEIS_ASSESSMENT_DIR")
fi

command=(podman --runtime=crun run "$@" --rm --init --name "$container" \
    --userns=keep-id --group-add=keep-groups "${history_mount[@]}" \
    --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" --mount "type=bind,src=$state,dst=/state" \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=$image" \
    "$image" run --catalog /catalog --state /state --device hip --log-progress \
    "${workers[@]}" --proposal-batch-size "${OEIS_PROPOSAL_BATCH_SIZE:-64}" \
    --training-batch-size "${OEIS_TRAINING_BATCH_SIZE:-32}" --archive-transfer --cross-target-matching \
    "${run_options[@]}")
if [[ $# == 0 && -t 1 ]]; then
    # Podman forwards Ctrl-C to the learner. Keep draining its output through the final save.
    exec "${command[@]}" > >(trap '' INT; exec python3 "$repo/scripts/monitor-progress.py")
fi
if [[ ${1-} == --detach && -t 2 ]]; then
    "${command[@]}"
    printf 'Watch training with %s --monitor\n' "$0" >&2
else
    exec "${command[@]}"
fi
