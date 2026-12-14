#!/usr/bin/env bash
# One unattended Spec 004 validation from an existing oeis-learn checkout.
# Keep the training checkout, launch selection, source and histories intact.
set -euo pipefail
umask 077
revision=fe2badf876d7f2903ff7601c377dfcbf56164055
code="$HOME/oeis-004-code-${revision:0:12}"
output=${OEIS_004_OUTPUT:-"$HOME/oeis-004-review-${revision:0:12}"}
state=${OEIS_RUN:-"$HOME/oeis-state"}
catalog=${OEIS_CATALOG:-"$HOME/oeis-corpus-001"}
export OEIS_HISTORY_DIR=${OEIS_HISTORY_DIR:-"$state.history"}
export OEIS_CONVERSION_HISTORY=${OEIS_CONVERSION_HISTORY:-"$HOME/oeis-clean-105/history"}
export OEIS_RENDER_NODE=${OEIS_RENDER_NODE:-/dev/dri/renderD128}
unset OEIS_HIP_IMAGE  # Resolve/build the revision-specific image, never retag the training image.

if (( $# )); then
    echo "Run without arguments from the oeis-learn repository. See the Spec 004 quickstart." >&2
    exit 2
fi
git rev-parse --git-dir >/dev/null
if ! git cat-file -e "$revision^{commit}" 2>/dev/null; then
    echo "Fetching the Spec 004 validation revision" >&2
    git fetch origin 004-harden-discovery
fi
if [[ ! -e $code ]]; then
    git worktree add --detach "$code" "$revision"
fi
cd -- "$code"
if [[ $(git rev-parse HEAD) != "$revision" || -n $(git status --porcelain) ]]; then
    echo "Expected a clean validation checkout at $code for $revision. Preserve any local changes." >&2
    exit 1
fi

# The five early records were found in one of these two locations.
# Mount every available root and let the digest of each record decide.
roots=(--history-root "$OEIS_HISTORY_DIR" --history-root "$OEIS_CONVERSION_HISTORY")
for earlier in "$HOME/oeis-clean-105/oeis-state.history" "$HOME/oeis-state.old.history"; do
    if [[ -f $earlier/lineage.sqlite ]]; then
        roots+=(--history-root "$earlier")
    fi
done

echo "Validating $revision on disposable copies of $state. Output in $output." >&2
echo "Allow hours for the full archive. Limits are 36 hours and 256 GiB of additional files, plus the Podman image." >&2
echo "The idle writer lock stays shared during validation. Interrupt with Ctrl-C and repeat this command to resume." >&2
exec scripts/validate-requalification-hip.sh --candidate \
    --source "$state" --catalog "$catalog" "${roots[@]}" --output "$output" \
    --run-seconds 240 --max-seconds 129600 --max-extra-bytes 274877906944 >/dev/null
