#!/usr/bin/env bash
# T233 is specific to the approved, stopped T232 review. No build or cleanup.
set -euo pipefail
umask 077
revision=$(git rev-parse --verify "${OEIS_004_REVISION:?supply the pinned switch commit}^{commit}")
code=$(mktemp -d)
trap 'rm -rf -- "$code"' EXIT
git archive "$revision" | tar -x -C "$code"
export OEIS_004_REVISION=$revision
python3 -u "$code/scripts/switch_004.py"
