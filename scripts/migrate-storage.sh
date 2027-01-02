#!/usr/bin/env bash
# Activate a stopped current publication into a separate directory.
set -euo pipefail
umask 077

fail() { echo "$*" >&2; exit 2; }
usage() { fail "Usage: $0 --estimate|--preview|--resume WORKSPACE or --apply WORKSPACE REVIEWED_DIGEST"; }
case "${1:-}" in
    --estimate|--preview) [[ $# == 2 ]] || usage; mode=("$1") ;;
    --resume) [[ $# == 2 ]] || usage; mode=(--preview --resume) ;;
    --apply) [[ $# == 3 && $3 =~ ^[0-9a-f]{64}$ ]] || usage; mode=(--apply "$3") ;;
    *) usage ;;
esac

directory() {
    local root
    [[ -d $1 && ! -L $1 && $1 != *[,$'\r\n']* ]] || fail "Expected a direct directory."
    root=$(realpath -e -- "$1")
    [[ $root != / && $root != *[,$'\r\n']* && $root == "$(realpath -ms -- "$1")" ]] ||
        fail "Indirect or unsupported mount path."
    echo "$root"
}

work=$(directory "$2")
state=$(directory "${OEIS_RUN:-$HOME/oeis-state}")
catalog=$(directory "${OEIS_CATALOG:-$HOME/oeis-corpus-001}")
[[ -O $work && -w $work && $(stat -c %a -- "$work") == 700 ]] ||
    fail "Choose a private workspace created with mktemp -d."
[[ -f $state/publisher.lock && -d $state/recovery && ! -e $state/archive.sqlite && ! -L $state/archive.sqlite ]] ||
    fail "Expected a stopped current publication."
inputs=("$state" "$catalog")
args=(migrate --state "$state" --catalog "$catalog" --stage "$work/stage" --destination "$work/new")
if [[ -n ${OEIS_PREVIOUS_CATALOG:-} ]]; then
    prior=$(directory "$OEIS_PREVIOUS_CATALOG")
    [[ $prior == "$catalog" ]] || inputs+=("$prior")
    args+=(--previous-catalog "$prior")
fi
mounts=()
for input in "${inputs[@]}"; do
    [[ $work/ != "$input/"* && $input/ != "$work/"* ]] || fail "Workspace overlaps an input."
    mounts+=(--mount "type=bind,src=$input,dst=$input,readonly")
done
if [[ -n ${OEIS_CHECKERS:-} ]]; then
    [[ $OEIS_CHECKERS =~ ^[1-9][0-9]*$ ]] || fail "Expected a positive checker count."
    args+=(--workers "$OEIS_CHECKERS")
fi
if [[ ${OEIS_RESERVE_BYTES:-0} != 0 ]]; then
    [[ $OEIS_RESERVE_BYTES =~ ^[1-9][0-9]*$ ]] || fail "Expected a nonnegative reserve."
    args+=(--reserve-bytes "$OEIS_RESERVE_BYTES")
fi

repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
revision=$(git -C "$repo" rev-parse HEAD)
image_ref=${OEIS_HIP_IMAGE:-oeis-learn:activation-${revision:0:12}}
if [[ -z ${OEIS_HIP_IMAGE:-} ]] && ! podman image exists "$image_ref"; then
    podman build --build-arg "OEIS_CODE_REVISION=$revision" -t "$image_ref" "$repo" >&2
fi
image=$(podman image inspect --format '{{.Id}}' "$image_ref")
image=${image#sha256:}
[[ $image =~ ^[0-9a-f]{64}$ &&
    $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") == "$revision" ]] ||
    fail "Image revision differs from the checkout."

# Keep the same absolute paths inside the container throughout the approval.
[[ ! -L $work/tmp ]] || fail "Indirect scratch directory."
mkdir -p -- "$work/tmp"
exec podman run --rm --init --network=none --userns=keep-id "${mounts[@]}" \
    --mount "type=bind,src=$work,dst=$work" -e "TMPDIR=$work/tmp" -e "SQLITE_TMPDIR=$work/tmp" \
    -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1 "$image" "${args[@]}" "${mode[@]}"
