#!/usr/bin/env bash
# Conversion and installation are separate operator decisions. Never switch the live run.
set -euo pipefail
umask 077
source "$(dirname -- "$0")/storage-runtime.sh"

args=()
fresh=0
retirement=()
selection=()
for arg in "$@"; do
    if [[ $arg == --retire-loop-probes ]]; then
        (( ${#retirement[@]} == 0 )) || exit 2
        retirement=("$arg")
    else
        selection+=("$arg")
    fi
done
set -- "${selection[@]}"
if [[ $# == 1 && $1 == --preflight ]] || [[ $# == 2 && $1 == --prepare-if-ready && $2 =~ ^[0-9a-f]{64}$ ]]; then
    fresh=1
    action=${1#--}
    [[ ${OEIS_CHECKERS:-1} =~ ^[1-9][0-9]*$ ]] || { echo "Expected a positive OEIS_CHECKERS count." >&2; exit 2; }
    args=("${@:2}" "${retirement[@]}")
    if [[ -n ${OEIS_CHECKERS:-} ]]; then args+=(--workers "$OEIS_CHECKERS"); fi
    root=$(realpath -e -- "${OEIS_STORAGE_ROOT:-$HOME}")
elif [[ $# == 2 && $1 == --prepare ]] || [[ $# == 3 && $1 == --apply && $3 =~ ^[0-9a-f]{64}$ ]]; then
    (( ${#retirement[@]} == 0 )) || exit 2
    action=${1#--}
    args=("${@:3}")
    root=$(realpath -e -- "$2")
    if [[ -L $2 || ! -O $root || ! -f $root/preflight-pins.json || -L $root/preflight-pins.json ||
          ! -f $root/operator.lock || -L $root/operator.lock ]]; then
        echo "Expected the private directory of a completed preflight." >&2
        exit 2
    fi
else
    echo "Usage: $0 [--retire-loop-probes] --preflight | [--retire-loop-probes] --prepare-if-ready REHEARSAL_SHA256 | --prepare DIRECTORY | --apply DIRECTORY REVIEWED_DIGEST" >&2
    exit 2
fi
if [[ ! -d $root || ! -w $root || $root == *[,$'\n\r']* || ! ${OEIS_RESERVE_BYTES:-0} =~ ^[0-9]+$ ]]; then
    echo "Choose a writable directory without commas or line breaks and a nonnegative reserve." >&2
    exit 2
fi
storage_inputs "$root"
if (( fresh )); then
    work=$(mktemp -d "$root/oeis-migration.XXXXXXXX")
    touch "$work/operator.lock"
    mkdir "$work/tmp"
    storage_sync "$work/tmp" "$work" "$root"
else
    work=$root
    if [[ $state/ == "$work/"* || $catalog/ == "$work/"* || ! -d $work/tmp || -L $work/tmp ]]; then
        echo "Expected an isolated workspace separate from the source and catalog." >&2
        exit 2
    fi
fi
exec 8<"$work/operator.lock"
flock -n 8 || { echo "A migration operation is already running in $work" >&2; exit 1; }

driver_digest=$(python3 -B "$(dirname -- "$0")/storage_runtime.py" --digest)
tags=(oeis-learn:storage-comparison)
target=(--target storage-comparison)
storage_image
log=$(mktemp "$work/$action.XXXXXXXX.log")
echo "Migration $action for $revision | workspace $work | log $log"
status=0
podman run --rm --init --network=none --userns=keep-id --workdir /opt/oeis-learn \
    --mount "type=bind,src=$state,dst=/source,readonly" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" \
    -e "OEIS_DRIVER_DIGEST=$driver_digest" \
    --mount "type=bind,src=$work,dst=/out" \
    -e HOME=/tmp -e TMPDIR=/out/tmp -e SQLITE_TMPDIR=/out/tmp -e PYTHONDONTWRITEBYTECODE=1 \
    -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 -e RAYON_NUM_THREADS=1 -e PYTHONHASHSEED=0 \
    -e "OEIS_SOURCE_PATH=$state" -e "OEIS_CATALOG_PATH=$catalog" -e "OEIS_WORK_PATH=$work" \
    -e "OEIS_RESERVE_BYTES=${OEIS_RESERVE_BYTES:-0}" \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=sha256:$image" \
    --entrypoint python3 "$image" -u -m scripts.migrate_storage "$action" "${args[@]}" 2>&1 |
    tee "$log" | python3 -B "$repo/scripts/storage_runtime.py" "$work" "$action" || status=$?
if (( fresh )); then
    if [[ ! -f $work/review.zip ]]; then
        if (( status == 0 )); then status=1; fi
        python3 -B - "$work" "$status" <<'PYTHON'
import json, sys, zipfile
from pathlib import Path
with zipfile.ZipFile(Path(sys.argv[1])/"review.zip", "x") as out:
    out.writestr("status.json", json.dumps({"exit": int(sys.argv[2])}))
PYTHON
    fi
    echo "Review $work/review.zip"
fi
if (( status )); then echo "Migration $action exited $status. See $log" >&2; fi
exit "$status"
