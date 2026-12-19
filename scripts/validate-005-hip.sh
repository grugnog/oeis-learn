#!/usr/bin/env bash
# One Spec 005 replay and paired HIP discovery comparison.
set -euo pipefail
umask 077
script_dir="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
exec python3 "$script_dir/validate_005_hip.py" "$@"
