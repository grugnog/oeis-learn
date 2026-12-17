#!/usr/bin/env bash
# From the repository: git fetch origin 004-harden-discovery && git show FETCH_HEAD:scripts/rehearse-004-hip.sh | bash
set -euo pipefail
umask 077
revision=$(git rev-parse --verify "${OEIS_004_REVISION:-FETCH_HEAD}^{commit}")
source_state=$(realpath -e -- "${OEIS_RUN:-$HOME/oeis-state}")
catalog=$(realpath -e -- "${OEIS_CATALOG:-$HOME/oeis-corpus-001}")
render=${OEIS_RENDER_NODE:-/dev/dri/renderD128}
output=$(mktemp -d "$HOME/oeis-004-rehearsal-${revision:0:12}-XXXXXX")
code=$(mktemp -d)
trap 'rm -rf -- "$code"' EXIT
echo "Report location: $output/review.zip"
echo "Building isolated revision $revision. Allow roughly 40–55 min after the build for a G84-sized input."
echo "One private upgrade, one save, one restart, three settled worker pairs and a short controlled replay."
git archive "$revision" | tar -x -C "$code"
# No training checkout, image tag, launch file or writable source mount is used.
podman build --iidfile "$output/image.id" --build-arg "OEIS_CODE_REVISION=$revision" "$code" 2>&1 | tee "$output/build.log"
image=$(cat "$output/image.id")
if [[ $(podman image inspect --format '{{ index .Config.Labels "org.opencontainers.image.revision" }}' "$image") != "$revision" ]]; then
    echo "Image revision mismatch" >&2
    exit 1
fi

result=0
podman --runtime=crun run --rm --init --network=none --userns=keep-id --group-add=keep-groups \
    --device /dev/kfd --device "$render" --entrypoint python3 \
    --mount "type=bind,src=$source_state,dst=/source,readonly" \
    --mount "type=bind,src=$catalog,dst=/catalog,readonly" \
    --mount "type=bind,src=$code/scripts/rehearse_004.py,dst=/rehearse.py,readonly" \
    --mount "type=bind,src=$code/assessment,dst=/assessment,readonly" \
    --mount "type=bind,src=$output,dst=/out" \
    -e "OEIS_CODE_REVISION=$revision" -e "OEIS_IMAGE_DIGEST=$image" -e "OEIS_RENDER_NAME=${render##*/}" \
    "$image" -u /rehearse.py --combined --source /source --catalog /catalog --output /out 2>&1 |
    tee "$output/run.log" | grep --line-buffered -v '^{"active_workers":' || result=$?

if [[ -s "$output/review.zip" ]]; then
    echo "Upload $output/review.zip"
else
    echo "Rehearsal exited before packaging. Logs are in $output" >&2
    exit 1
fi
exit "$result"
