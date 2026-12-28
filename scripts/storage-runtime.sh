#!/usr/bin/env bash
# Shared by the stopped-save diagnostics and the private migration launcher.

# Set state and catalog, and retain the producer's shared lock until exit.
storage_inputs() {
    local output_root=$1 input file
    state=$(realpath -e -- "${OEIS_RUN:-$HOME/oeis-state}")
    catalog=${OEIS_CATALOG:-}
    if [[ -z $catalog && -f $state/launch.json ]]; then
        catalog=$(python3 -B - "$state" <<'PYTHON'
import json, sys
from pathlib import Path

root = Path(sys.argv[1])
config = root / "launch.json"
if config.is_symlink():
    raise SystemExit("Indirect managed launch selection")
saved = json.loads(config.read_bytes())
catalog = Path(saved["catalog"])
if (saved["state"] != str(root) or saved["history"] != str(root/"history")
        or saved.get("history_roots") or not catalog.is_absolute() or any(c in str(catalog) for c in ",\r\n")):
    raise SystemExit("Invalid managed launch selection. Check OEIS_RUN and OEIS_CATALOG.")
print(catalog)
PYTHON
        )
    fi
    catalog=$(realpath -e -- "${catalog:-$HOME/oeis-corpus-001}")
    for input in "$state" "$catalog"; do
        if [[ ! -d $input || $input == / || $input == *[,$'\n\r']* || $output_root/ == "$input/"* ]]; then
            echo "Use direct input directories that don't contain the output directory" >&2
            exit 2
        fi
    done
    if [[ $state/ == "$catalog/"* || $catalog/ == "$state/"* || -e $state/switch.pending || -L $state/switch.pending ]]; then
        echo "Expected distinct, settled archive and catalog paths" >&2
        exit 2
    fi
    for file in "$state/archive.sqlite" "$state/writer.lock" "$catalog/inventory.sqlite" "$catalog/snapshot.json"; do
        if [[ ! -f $file || -L $file ]]; then
            echo "Check OEIS_RUN and OEIS_CATALOG. Missing or indirect input $file" >&2
            exit 2
        fi
    done
    exec 9<"$state/writer.lock"
    flock -sn 9 || { echo "Stop training before reading the archive" >&2; exit 1; }
}

# The caller selects acceptable image tags and optional build target.
storage_image() {
    local ref label tag
    repo=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
    revision=$(git -C "$repo" rev-parse HEAD)
    label='{{ index .Config.Labels "org.opencontainers.image.revision" }}'
    ref=${OEIS_HIP_IMAGE:-}
    if [[ -z $ref ]]; then
        for tag in "${tags[@]}"; do
            if [[ $(podman image inspect --format "$label" "$tag" 2>/dev/null) == "$revision" ]]; then
                ref=$tag
                break
            fi
        done
    fi
    if [[ -z $ref ]]; then
        ref=${tags[0]}
        echo "Building the workstation image for $revision" >&2
        podman build --build-arg "OEIS_CODE_REVISION=$revision" "${target[@]}" -t "$ref" "$repo"
    fi
    image=$(podman image inspect --format '{{.Id}}' "${ref#sha256:}")
    image=${image#sha256:}
    if [[ $(podman image inspect --format "$label" "$image") != "$revision" ]]; then
        echo "Image $ref does not match $revision. Unset OEIS_HIP_IMAGE to build this checkout." >&2
        exit 1
    fi
}

# Persist host-side directory entries before the guest can issue receipts.
storage_sync() {
    python3 -B - "$@" <<'PYTHON'
import os, sys
for path in sys.argv[1:]:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
PYTHON
}
