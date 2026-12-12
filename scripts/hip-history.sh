# Sourced by HIP launchers after resolving the active state directory.
history=${OEIS_HISTORY_DIR:-$state.history}
mkdir -p -- "$history"
history=$(realpath -e -- "$history")
history_mount=(--mount "type=bind,src=$history,dst=/history" -e OEIS_HISTORY_DIR=/history)
cold=${OEIS_CONVERSION_HISTORY:-$(dirname -- "$state")/history}
if [[ -f $state/conversion.receipt.json && -f $cold/clean-pin.json ]]; then
    history_mount+=(--mount "type=bind,src=$(realpath -e -- "$cold"),dst=/history-origin,readonly" -e OEIS_CONVERSION_HISTORY=/history-origin)
fi
