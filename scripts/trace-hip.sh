#!/usr/bin/env bash
# Trace eight seconds of the continuing HIP run after checkpoint startup.
set -euo pipefail

delay=${1-480}
if (( $# > 1 )) || ! [[ $delay =~ ^[1-9][0-9]*$ ]]; then
    echo "Usage: $0 [START_DELAY_SECONDS, default 480]" >&2
    exit 2
fi

catalog=$(realpath -e -- "${OEIS_CATALOG:-/home/owen/oeis-corpus-001/}")
state=$(realpath -e -- "${OEIS_RUN:-/home/owen/oeis-state}")
source "$(dirname -- "$0")/hip-history.sh"
mkdir -p -- "$state/throughput"
out=$(mktemp -d -- "$state/throughput/trace-$(date +%s)-XXXXXX")
mkdir -- "$out/preflight" "$out/training"

profile() {
    local dest="/state/throughput/${out##*/}/$1"
    shift
    # The profiler buffers records under ROCPROF_TMPDIR before writing its database.
    podman --runtime=crun run --rm --init --name "${OEIS_CONTAINER:-oeis-discovery}" \
        --userns=keep-id --group-add=keep-groups "${history_mount[@]}" \
        --device /dev/kfd --device "${OEIS_RENDER_NODE:-/dev/dri/renderD128}" \
        --mount "type=bind,src=$catalog,dst=/catalog,readonly" \
        --mount "type=bind,src=$state,dst=/state" \
        -e OEIS_CODE_REVISION -e OEIS_IMAGE_DIGEST -e "ROCPROF_TMPDIR=$dest" \
        --entrypoint rocprofv3 "${OEIS_HIP_IMAGE:-oeis-learn:hip}" \
        --output-format rocpd --output-directory "$dest" \
        --hip-trace --kernel-trace --memory-copy-trace "$@"
}

check_kernels() {
    python3 - "$out/$1" <<'PY'
import sqlite3
import sys
from pathlib import Path

directory = Path(sys.argv[1])
databases = sorted(directory.rglob("*_results.db"))
if not databases:
    sys.exit(f"No ROCm trace database was written under {directory}")
total = 0
for path in databases:
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        count, = db.execute("SELECT count(*) FROM rocpd_kernel_dispatch").fetchone()
    if count:
        print(f"{path}  GPU kernel dispatches = {count}")
    total += count
if not total:
    sys.exit(f"No GPU kernel dispatches were recorded under {directory}")
PY
}

echo "Checking GPU trace writes in $out/preflight" >&2
profile preflight -- python3 -c 'import torch
torch.ones(1024, device="cuda").add_(1)
torch.cuda.synchronize()'
check_kernels preflight >/dev/null

echo "Preflight recorded GPU kernels. Starting training with an eight-second trace at ${delay}s." >&2
fast_workers=${OEIS_FAST_WORKERS:-2}
fast_args=()
if [[ $fast_workers != 1 ]]; then fast_args=(--fast-workers "$fast_workers"); fi
profile training --collection-period "${delay}:8:1" -- \
    oeis-learn run --catalog /catalog --state /state --device hip \
    "${fast_args[@]}" --solver-workers "${OEIS_SOLVER_WORKERS:-16}" --check-workers "${OEIS_CHECK_WORKERS:-12}" \
    --proposal-batch-size "${OEIS_PROPOSAL_BATCH_SIZE:-64}" --training-batch-size "${OEIS_TRAINING_BATCH_SIZE:-32}" \
    --archive-transfer --cross-target-matching --run-seconds "$((delay + 120))"
check_kernels training
