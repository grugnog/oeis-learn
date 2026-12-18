#!/usr/bin/env bash
# Apply only the list approved at 976bf8d2. The pinned return is mandatory.
set -euo pipefail
umask 077
revision=$(git rev-parse --verify "${OEIS_004_REVISION:?supply the pinned retirement commit}^{commit}")
code=$(mktemp -d)
trap 'rm -rf -- "$code"' EXIT
git archive "$revision" | tar -x -C "$code"
export OEIS_004_REVISION=$revision
python3 -u "$code/scripts/retire_004.py"
