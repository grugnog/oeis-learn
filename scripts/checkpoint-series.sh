#!/usr/bin/env bash
# Build a separate comparison image. The approved migration still owns the copy.
set -euo pipefail
umask 077
here=$(cd -- "$(dirname -- "$0")" && pwd -P)
options=()
if [[ $# == 6 && $1 == --approved-copy && $3 == --overlap && $4 == production &&
      ($5 == --profile || $5 == --profile-only) && $6 == /* ]]; then
    options=("${@:3}")
elif [[ $# == 4 && $1 == --approved-copy && $3 == --overlap && ($4 == reviewed || $4 == full || $4 == production) ]]; then
    options=("$3" "$4")
elif [[ $# != 2 || $1 != --approved-copy ]]; then
    echo "Usage: $0 --approved-copy /absolute/migration-workspace [--overlap reviewed|full|production] [--profile|--profile-only /absolute/output]" >&2
    exit 2
fi
if [[ -n $(git -C "$here/.." status --porcelain --untracked-files=normal) ]]; then
    echo "Use a clean checkout for the checkpoint trial" >&2
    exit 2
fi
# shellcheck source=storage-runtime.sh
source "$here/storage-runtime.sh"
tags=("localhost/oeis-learn:checkpoint-$(git -C "$here" rev-parse --short=12 HEAD)")
target=(--target storage-comparison)
unset OEIS_HIP_IMAGE
storage_image
exec python3 -B "$here/verify_migrated_run.py" "$2" --approved-copy --device hip --checkpoint-series "$revision" "$image" "${options[@]}"
