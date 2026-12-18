#!/usr/bin/env bash
# T234 verifies disposable copies and creates an inventory. No cleanup action.
set -euo pipefail
umask 077
revision=$(git rev-parse --verify "${OEIS_004_REVISION:?supply the pinned review commit}^{commit}")
code=$(mktemp -d)
trap 'rm -rf -- "$code"' EXIT
git archive "$revision" | tar -x -C "$code"
export OEIS_004_REVISION=$revision
python3 -u "$code/scripts/review_004.py"
