//! Slice length controls the amount of ordered checking per reply. Fuel,
//! terminal coverage and the retry limit belong to the lease transition.

/// The private adaptive comparison starts at the fixed 256-unit baseline.
/// A worker may consume less at end of input. Only a full continuation earns
/// growth. Shrink at the existing active-byte watermark even for shared pins.
pub fn continuation_limit(previous: u64, positions: u64, active: u64, budget: u64) -> u64 {
    // A failed handoff can already have reduced the limit below 64. Never
    // undo its smaller retry in response to pressure.
    if previous < 64 {
        return previous;
    }
    if 4 * u128::from(active) >= 3 * u128::from(budget) {
        (previous / 2).clamp(64, 512)
    } else if positions == previous {
        previous.saturating_mul(2).min(512)
    } else {
        previous.min(512)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn pressure_is_independent_of_execution_allowance() {
        assert_eq!(continuation_limit(256, 255, 74, 100), 256);
        assert_eq!(continuation_limit(256, 256, 74, 100), 512);
        assert_eq!(continuation_limit(512, 512, 0, 100), 512);
        assert_eq!(continuation_limit(512, 512, 75, 100), 256);
        assert_eq!(continuation_limit(64, 64, u64::MAX, u64::MAX), 64);
        assert_eq!(continuation_limit(1, 1, 75, 100), 1);
    }
}
