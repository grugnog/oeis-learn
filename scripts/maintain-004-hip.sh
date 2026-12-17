#!/usr/bin/env bash
# A stopped, resumable build. Never select a run, change a tag or delete host data.
set -euo pipefail
umask 077
revision=$(git rev-parse --verify "${OEIS_004_REVISION:-FETCH_HEAD}^{commit}")
state=$(realpath -e -- "${OEIS_RUN:-$HOME/oeis-state}")
catalog=$(realpath -e -- "${OEIS_CATALOG:-$HOME/oeis-corpus-001}")
history=$(realpath -e -- "${OEIS_HISTORY_DIR:-$state.history}")
origin=${OEIS_CONVERSION_HISTORY:-$HOME/oeis-clean-105/history}
work=${OEIS_004_WORK:-$HOME/oeis-004-maintenance-${revision:0:12}}
render=${OEIS_RENDER_NODE:-/dev/dri/renderD128}
exec 8<"$state/writer.lock"
flock -sn 8 || { echo "Stop training cleanly before starting maintenance." >&2; exit 1; }

inputs=(--mount "type=bind,src=$state,dst=/source,readonly"
        --mount "type=bind,src=$history,dst=/source.history,readonly")
histories=("$history")
if [[ -d $origin || -n ${OEIS_CONVERSION_HISTORY:-} ]]; then
    origin=$(realpath -e -- "$origin")
    if [[ $origin != "$history" ]]; then
        inputs+=(--mount "type=bind,src=$origin,dst=/origin,readonly" -e OEIS_CONVERSION_HISTORY=/origin)
        histories+=("$origin")
    fi
fi
IFS=: read -ra earlier <<< "${OEIS_HISTORY_ROOTS:-$HOME/oeis-clean-105/oeis-state.history:$HOME/oeis-state.old.history}"
roots=()
for old in "${earlier[@]}"; do
    if [[ -f $old/lineage.sqlite || -n ${OEIS_HISTORY_ROOTS:-} ]]; then
        old=$(realpath -e -- "$old")
        # A relocated installation can still have both names for the same history.
        for existing in "${histories[@]}"; do
            if [[ $old == "$existing" ]]; then continue 2; fi
        done
        mount=/earlier-${#roots[@]}
        roots+=("$mount")
        inputs+=(--mount "type=bind,src=$old,dst=$mount,readonly")
        histories+=("$old")
    fi
done
if ((${#roots[@]})); then
    inputs+=(-e "OEIS_HISTORY_ROOTS=$(IFS=:; echo "${roots[*]}")")
fi

protected=("$state" "$catalog" "${histories[@]}")
python3 - "$work" "$revision" "${protected[@]}" <<'PY'
import os, pathlib, sys
work = pathlib.Path(sys.argv[1]).absolute()
if work.resolve() != work or "," in str(work):
    raise SystemExit("Use a plain output path without symlinks or commas")
paths = [work]
for raw in sys.argv[3:]:
    path = pathlib.Path(raw)
    if "," in raw or any(p == path or p in path.parents or path in p.parents for p in paths):
        raise SystemExit("Overlapping or unsafe input or destination: " + raw)
    paths.append(path)
owner = work / ".maintenance"
if not work.exists():
    work.mkdir(mode=0o700)
    owner.write_text(sys.argv[2])
if (work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077 or owner.is_symlink()
        or not owner.is_file() or owner.read_text() != sys.argv[2] or any(p.is_symlink() for p in work.iterdir())):
    raise SystemExit("Expected a private maintenance directory for this revision")
PY
work=$(realpath -e -- "$work")
exec 9>>"$work/command.lock"
flock -n 9 || { echo "Maintenance is already running" >&2; exit 1; }
echo "Output $work/review.zip"
echo "Allow hours. The first 1,024 inputs give an initial rate and space estimate. Repeat this command to resume."
code=$(mktemp -d)
trap 'rm -rf -- "$code"' EXIT
git archive "$revision" | tar -x -C "$code"
operator="$code/scripts/maintain_004.py"
on_exit() {
    local status=$?
    trap - EXIT
    if ((status)); then
        echo "Maintenance stopped with exit $status. No launch change. Keep $work for diagnosis and resume." >&2
    fi
    python3 "$operator" package --output "$work"
    echo "Upload $work/review.zip"
    rm -rf -- "$code"
    exit "$status"
}
trap on_exit EXIT
inspect=()
for src in "${protected[@]}"; do inspect+=(--protect "$src"); done
echo "Inventorying separate maintenance, model and test assets"
python3 "$operator" inventory --output "$work" "${inspect[@]}"

image=$(cat "$work/image.id" 2>/dev/null || true)
image_revision() { podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$1"; }
if [[ -z $image || $(image_revision "$image" 2>/dev/null) != "$revision" ]]; then
    echo "Building isolated revision $revision"
    podman build --iidfile "$work/image.id" --build-arg "OEIS_CODE_REVISION=$revision" "$code" 2>&1 | tee "$work/build.log"
    image=$(cat "$work/image.id")
fi
[[ $(image_revision "$image") == "$revision" ]] || { echo "Image revision mismatch" >&2; exit 1; }

shared=(--runtime=crun run --rm --init --network=none --userns=keep-id --group-add=keep-groups
    --device /dev/kfd --device "$render" --entrypoint python3
    --mount "type=bind,src=$catalog,dst=/catalog,readonly"
    --mount "type=bind,src=$operator,dst=/maintain.py,readonly"
    --mount "type=bind,src=$code/assessment,dst=/assessment,readonly"
    --mount "type=bind,src=$work,dst=/out"
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=$image"
    -e OMP_NUM_THREADS=1 -e MKL_NUM_THREADS=1)
settings=(--reserve-gib "${OEIS_004_RESERVE_GIB:-16}")
if [[ -n ${OEIS_004_WORKERS:-} ]]; then settings+=(--workers "$OEIS_004_WORKERS"); fi
if [[ -n ${OEIS_004_DRAWS:-} ]]; then settings+=(--draws "$OEIS_004_DRAWS"); fi
podman "${shared[@]}" "${inputs[@]}" "$image" -u /maintain.py build "${settings[@]}" 2>&1 | tee -a "$work/run.log"
# No mounts for the old state, histories or model files in the second process.
podman "${shared[@]}" "$image" -u /maintain.py verify "${settings[@]}" 2>&1 | tee -a "$work/run.log"
echo "Finished. The existing launch, data and models remain in place."
