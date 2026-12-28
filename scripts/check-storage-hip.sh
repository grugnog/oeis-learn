#!/usr/bin/env bash
# CPU migration checks on the HIP host. Only the private sample gets installed.
set -euo pipefail
umask 077
source "$(dirname -- "$0")/storage-runtime.sh"
case "$# ${1:-}" in
    "1 --retire-loop-probes") root=$(realpath -e -- "${OEIS_STORAGE_ROOT:-$HOME}"); mode=fresh ;;
    "2 --resume") root=$(realpath -e -- "$2"); mode=resume ;;
    *) echo "Usage: $0 --retire-loop-probes | --resume DIRECTORY" >&2; exit 2 ;;
esac
[[ -d $root && -w $root && $root != *[,$'\n\r']* && ${OEIS_RESERVE_BYTES:-0} =~ ^[0-9]+$ ]] || exit 2
storage_inputs "$root"
if [[ $mode == fresh ]]; then
    work=$(mktemp -d "$root/oeis-checkers.XXXXXXXX")
    touch "$work/checkers.lock"
    mkdir "$work/tmp"
    storage_sync "$work/tmp" "$work" "$root"
else
    work=$root
    [[ ! -L $2 && -O $work && -d $work/tmp && ! -L $work/tmp &&
       -f $work/checkers.lock && ! -L $work/checkers.lock && $state/ != "$work/"* && $catalog/ != "$work/"* ]] || exit 2
fi
exec 8<"$work/checkers.lock"
flock -n 8 || { echo "Study already running in $work" >&2; exit 1; }
echo "Private study $work"
repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
if [[ -n $(git -C "$repo" status --porcelain --untracked-files=normal -- scripts tests src crates Dockerfile .dockerignore Cargo.lock Cargo.toml pyproject.toml) ]]; then
    echo "Use a clean checkout for the pinned study." >&2
    exit 2
fi
tags=(oeis-learn:storage-comparison)
target=(--target storage-comparison)
storage_image
log=$(mktemp "$work/checkers.XXXXXXXX.log")
echo "Revision $revision | log $log"
status=0
podman run --rm --init --network=none --userns=keep-id --workdir /opt/oeis-learn \
    --mount "type=bind,src=$state,dst=/source,readonly" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" \
    --mount "type=bind,src=$repo/scripts,dst=/opt/oeis-learn/scripts,readonly" \
    --mount "type=bind,src=$repo/tests,dst=/opt/oeis-learn/tests,readonly" \
    --mount "type=bind,src=$work,dst=/out" \
    -e "OEIS_DRIVER_DIGEST=$(python3 -B "$repo/scripts/storage_runtime.py" --digest)" \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=sha256:$image" \
    -e "OEIS_RESERVE_BYTES=${OEIS_RESERVE_BYTES:-0}" \
    -e PYTHONDONTWRITEBYTECODE=1 -e PYTHONPATH=/opt/oeis-learn/tests \
    -e TMPDIR=/out/tmp -e SQLITE_TMPDIR=/out/tmp -e HOME=/tmp \
    -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 -e OPENBLAS_NUM_THREADS=1 -e RAYON_NUM_THREADS=1 -e PYTHONHASHSEED=0 \
    --entrypoint python3 "$image" -u -m scripts.storage_checkers "$mode" 2>&1 |
    tee "$log" | python3 -B "$repo/scripts/storage_runtime.py" "$work" checkers || status=$?
if [[ -f $work/review.zip ]]; then echo "Review $work/review.zip"; fi
if (( status )); then
    echo "Stopped with status $status. See $log" >&2
    printf 'Retry with %q --resume %q\n' "$0" "$work"
fi
exit "$status"
