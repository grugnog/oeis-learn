#!/usr/bin/env bash
# Resume a managed installation, or build this checkout for a new run or --rebuild.
set -euo pipefail

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
container=${OEIS_CONTAINER:-oeis-discovery}
if [[ $# == 1 && $1 == --monitor ]]; then
    podman logs --follow --tail 1 "$container" | python3 "$repo/scripts/monitor-progress.py"
    exit
fi
rebuild=0
detach=()
run_options=()
sample_hours=${OEIS_ATTEMPT_SAMPLE_HOURS-24}
while (( $# )); do
    case "$1" in
        --rebuild) rebuild=1 ;;
        --detach) detach=(--detach) ;;
        --drain|--retry-verification) run_options+=("$1") ;;
        --attempt-sample-hours)
            [[ ${2:-} =~ ^[0-9]+$ ]] || { echo "Expected nonnegative --attempt-sample-hours H" >&2; exit 2; }
            sample_hours=$2
            shift ;;
        --extra-fuel-tiers)
            [[ ${2:-} =~ ^[0-3]$ ]] || { echo "Expected --extra-fuel-tiers 0 through 3" >&2; exit 2; }
            run_options+=("$1" "$2")
            shift ;;
        *) echo "Usage: $0 [--rebuild] [--detach] [--drain] [--retry-verification] [--extra-fuel-tiers N] [--attempt-sample-hours H] | --monitor" >&2
           exit 2 ;;
    esac
    shift
done
if [[ ! $sample_hours =~ ^[0-9]+$ ]]; then
    echo "OEIS_ATTEMPT_SAMPLE_HOURS must be nonnegative whole hours" >&2
    exit 2
fi
run_options+=(--attempt-sample-hours "$sample_hours")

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

case ${OEIS_WRITER_BACKEND:-reference} in
    reference)
        if [[ -n ${OEIS_WRITER_VARIANT:-} ]]; then
            echo "OEIS_WRITER_VARIANT requires OEIS_WRITER_BACKEND=device" >&2
            exit 2
        fi ;;
    device)
        run_options+=(--writer-backend device)
        case ${OEIS_WRITER_VARIANT:-} in
            "") ;;
            compiled|rust-expanded-graph|triton-fused-graph)
                run_options+=(--writer-variant "$OEIS_WRITER_VARIANT") ;;
            *) echo "Unsupported OEIS_WRITER_VARIANT" >&2; exit 2 ;;
        esac ;;
    *) echo "OEIS_WRITER_BACKEND must be reference or device" >&2; exit 2 ;;
esac
case ${OEIS_COMPARE_REWRITES:-0} in
    0) ;;
    matches) run_options+=(--guard-rewrites) ;;
    1) run_options+=(--compare-rewrites) ;;
    *) echo "OEIS_COMPARE_REWRITES must be 0, matches or 1" >&2; exit 2 ;;
esac
state=$(realpath -m -- "${OEIS_RUN:-$HOME/oeis-state}")
mkdir -p -- "$state"
if [[ -e $state/archive.sqlite || -L $state/archive.sqlite ]]; then
    echo "Historical archive. Use its producing revision for replay." >&2
    exit 1
fi
if [[ -e $state/switch.pending || -L $state/launch.json || -L $state/history ]]; then
    echo "Incomplete or redirected state directory" >&2
    exit 1
fi

# Always validate the managed mounts, even when building a different image.
pinned=
if [[ -f $state/launch.json ]]; then
    exec 9>>"$state/launch.json.lock"
    flock -sn 9 || { echo "Launch selection is under maintenance" >&2; exit 1; }
    mapfile -t launch < <(python3 - "$state" <<'PYTHON'
import json, re, sys
from pathlib import Path

root = Path(sys.argv[1])
config = json.loads((root / "launch.json").read_bytes())
catalog = Path(config["catalog"])
recovery = root / "recovery"
current = (not recovery.is_symlink()
           and any(re.fullmatch(r"[0-9]{16}-[0-9a-f]{64}\.commit", p.name)
                   and not p.is_symlink() and p.is_file() for p in recovery.glob("*.commit")))
if (config["state"] != str(root) or config["history"] != str(root / "history")
        or config.get("history_roots") or not catalog.is_absolute() or not catalog.is_dir()
        or any(ch in str(catalog) for ch in ",\r\n")
        or not current):
    raise SystemExit("Incomplete managed installation or invalid launch paths")
if not re.fullmatch("sha256:[0-9a-f]{64}", config["image"]) or not re.fullmatch("[0-9a-f]{40}", config["revision"]):
    raise SystemExit("Expected immutable image and revision")
print(catalog, config["image"], config["revision"], sep="\n")
PYTHON
    )
    [[ ${#launch[@]} == 3 ]] || exit 1
    catalog=${launch[0]}
    if (( !rebuild )); then
        pinned=${launch[1]}
        revision=${launch[2]}
    fi
elif [[ -e $state/records/switch.json ]]; then
    echo "Missing managed launch selection" >&2
    exit 1
else
    catalog=$(realpath -e -- "${OEIS_CATALOG:-$HOME/oeis-corpus-001}")
fi

if [[ -n $pinned ]]; then
    # Podman looks up local image IDs by their bare hexadecimal value.
    image_ref=${pinned#sha256:}
    revision_source="validated launch selection"
else
    revision=$(git -C "$repo" rev-parse HEAD)
    revision_source=checkout
    if (( rebuild )) || [[ -z ${OEIS_HIP_IMAGE:-} ]]; then
        image_ref=oeis-learn:hip
        if (( rebuild )); then
            echo "Building checkout $revision for $state (this launch only)" >&2
        fi
        podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$image_ref" "$repo" >&2
    else
        image_ref=$OEIS_HIP_IMAGE
    fi
fi
if ! image=$(podman image inspect --format '{{.Id}}' "$image_ref"); then
    if [[ -n $pinned ]]; then
        echo "Pinned image $pinned unavailable. To run the current checkout, use scripts/run-hip.sh --rebuild from the repository." >&2
    fi
    exit 1
fi
image=${image#sha256:}
if [[ -n $pinned && sha256:$image != "$pinned" ]]; then
    echo "Image differs from the validated launch selection" >&2
    exit 1
fi
if [[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") != "$revision" ]]; then
    echo "Image revision differs from $revision_source $revision" >&2
    exit 1
fi

# Current checkpoints carry their own versioned proposal policy.
if [[ ! -d "$state/recovery" ]]; then
    run_options+=(--archive-transfer)
    : "${OEIS_MAINTENANCE:=off}"
fi
if [[ -n ${OEIS_MAINTENANCE:-} ]]; then
    run_options+=(--maintenance "$OEIS_MAINTENANCE")
fi
if [[ -n ${OEIS_REVIEW_WORKERS:-} ]]; then
    run_options+=(--review-workers "$OEIS_REVIEW_WORKERS")
fi
if [[ -n ${OEIS_REVIEW_BYTES:-} ]]; then
    run_options+=(--review-bytes "$OEIS_REVIEW_BYTES")
fi
if [[ -n ${OEIS_SOLVER_FIT_SECONDS:-} ]]; then
    run_options+=(--solver-fit-seconds "$OEIS_SOLVER_FIT_SECONDS")
fi
[[ ! -L $state/.scratch ]] || { echo "Indirect training scratch" >&2; exit 1; }
mkdir -m 700 -p -- "$state/.scratch"
command=(podman --runtime=crun run "${detach[@]}" --rm --init --name "$container" \
    --userns=keep-id --group-add=keep-groups \
    --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" --mount "type=bind,src=$state,dst=/state" \
    -e TMPDIR=/state/.scratch -e SQLITE_TMPDIR=/state/.scratch \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=sha256:$image" \
    "$image" run --catalog /catalog --state /state --device hip --log-progress \
    "${workers[@]}" --proposal-batch-size "${OEIS_PROPOSAL_BATCH_SIZE:-64}" \
    --training-batch-size "${OEIS_TRAINING_BATCH_SIZE:-32}" \
    "${run_options[@]}")
if [[ ${#detach[@]} == 0 && -t 1 ]]; then
    # Podman forwards Ctrl-C to the learner. Keep draining its output through the final save.
    exec "${command[@]}" > >(trap '' INT; exec python3 "$repo/scripts/monitor-progress.py")
fi
if [[ ${#detach[@]} == 1 && -t 2 ]]; then
    "${command[@]}"
    printf 'Watch training with %s --monitor\n' "$0" >&2
else
    exec "${command[@]}"
fi
