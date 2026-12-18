#!/usr/bin/env bash
# Resume a managed installation, or build this checkout for a new run.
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

state=$(realpath -m -- "${OEIS_RUN:-$HOME/oeis-state}")
mkdir -p -- "$state"
if [[ -e $state/switch.pending || -L $state/launch.json || -L $state/history ]]; then
    echo "Incomplete or redirected state directory" >&2
    exit 1
fi

# A managed installation pins its catalog and immutable image together.
# The installed engine also needs the in-tree history location explicitly.
options=()
if [[ -f $state/launch.json ]]; then
    exec 9>>"$state/launch.json.lock"
    flock -sn 9 || { echo "Launch selection is under maintenance" >&2; exit 1; }
    mapfile -t launch < <(python3 - "$state" <<'PYTHON'
import json, re, sys
from pathlib import Path

root = Path(sys.argv[1])
config = json.loads((root / "launch.json").read_bytes())
catalog = Path(config["catalog"])
if (config["state"] != str(root) or config["history"] != str(root / "history")
        or config.get("history_roots") or not catalog.is_absolute() or not catalog.is_dir()
        or any(ch in str(catalog) for ch in ",\r\n")
        or not (root / "archive.sqlite").is_file() or not (root / "history/lineage.sqlite").is_file()):
    raise SystemExit("Incomplete managed installation or invalid launch paths")
if not re.fullmatch("sha256:[0-9a-f]{64}", config["image"]) or not re.fullmatch("[0-9a-f]{40}", config["revision"]):
    raise SystemExit("Expected immutable image and revision")
print(catalog, config["image"], config["revision"], sep="\n")
PYTHON
    )
    [[ ${#launch[@]} == 3 ]] || exit 1
    catalog=${launch[0]}
    image_ref=${launch[1]}
    revision=${launch[2]}
    revision_source="validated launch selection"
    options+=(-e OEIS_HISTORY_DIR=/state/history)
elif [[ -e $state/records/switch.json ]]; then
    echo "Missing managed launch selection" >&2
    exit 1
else
    catalog=$(realpath -e -- "${OEIS_CATALOG:-$HOME/oeis-corpus-001}")
    revision=$(git -C "$repo" rev-parse HEAD)
    revision_source=checkout
    image_ref=${OEIS_HIP_IMAGE:-oeis-learn:hip}
    if [[ -z ${OEIS_HIP_IMAGE:-} ]]; then
        podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$image_ref" "$repo" >&2
    fi
fi
image=$(podman image inspect --format '{{.Id}}' "$image_ref")
if [[ -f $state/launch.json ]]; then
    if [[ sha256:${image#sha256:} != "$image_ref" ]]; then
        echo "Image differs from the validated launch selection" >&2
        exit 1
    fi
    image=$image_ref
fi
if [[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") != "$revision" ]]; then
    echo "Image revision differs from $revision_source $revision" >&2
    exit 1
fi

run_options=()
if [[ -n ${OEIS_SOLVER_FIT_SECONDS:-} ]]; then
    run_options+=(--solver-fit-seconds "$OEIS_SOLVER_FIT_SECONDS")
fi
command=(podman --runtime=crun run "$@" --rm --init --name "$container" \
    --userns=keep-id --group-add=keep-groups \
    --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" --mount "type=bind,src=$state,dst=/state" \
    "${options[@]}" \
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
