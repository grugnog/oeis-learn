# Sourced by HIP launchers after resolving the active state directory.
history=${OEIS_HISTORY_DIR:-$state.history}
mkdir -p -- "$history"
history=$(realpath -e -- "$history")
history_mount=(--mount "type=bind,src=$history,dst=/history" -e OEIS_HISTORY_DIR=/history)
cold=${OEIS_CONVERSION_HISTORY:-$(dirname -- "$state")/history}
if [[ -f $state/conversion.receipt.json && -f $cold/clean-pin.json ]]; then
    history_mount+=(--mount "type=bind,src=$(realpath -e -- "$cold"),dst=/history-origin,readonly" -e OEIS_CONVERSION_HISTORY=/history-origin)
fi


# Colon-separated earlier roots map to distinct read-only container mounts.
if [[ -n ${OEIS_HISTORY_ROOTS:-} ]]; then
    IFS=: read -r -a earlier_roots <<< "$OEIS_HISTORY_ROOTS"
    mapped_roots=()
    for root in "${earlier_roots[@]}"; do
        resolved=$(realpath -e -- "$root") || return 1
        [[ -d $resolved ]] || return 1
        target="/history-earlier-${#mapped_roots[@]}"
        history_mount+=(--mount "type=bind,src=$resolved,dst=$target,readonly")
        mapped_roots+=("$target")
    done
    history_mount+=(-e "OEIS_HISTORY_ROOTS=$(IFS=:; echo "${mapped_roots[*]}")")
fi
