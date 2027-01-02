//! Reduce comparison effects in encounter order, including all early
//! witnesses. Resource-only changes never prove a semantic difference.
#[cfg(feature = "pyo3")]
use pyo3::prelude::*;

#[cfg_attr(feature = "pyo3", pyfunction)]
pub fn comparison_outcome(
    current: &str,
    observation: &str,
    difference: bool,
    complete: bool,
) -> &'static str {
    if current == "rejected" || difference || observation == "rejected" {
        "rejected"
    } else if current != "accepted"
        || !complete
        || !matches!(observation, "improvement" | "agreement")
    {
        "inconclusive"
    } else {
        "accepted"
    }
}

#[cfg_attr(feature = "pyo3", pyfunction)]
pub fn detach_audit(
    review: bool,
    comparing: bool,
    audit: bool,
    visible_veto: bool,
    accepted: bool,
) -> bool {
    !review && comparing && !audit && (visible_veto || !accepted)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn residual_audit_and_selection() {
        assert_eq!(
            comparison_outcome("rejected", "agreement", false, true),
            "rejected"
        );
        assert_eq!(
            comparison_outcome("accepted", "agreement", false, false),
            "inconclusive"
        );
        assert_eq!(
            comparison_outcome("inconclusive", "rejected", true, true),
            "rejected"
        );
        for mode in ["unchecked", "pending", "unknown"] {
            assert_eq!(
                comparison_outcome("accepted", mode, false, true),
                "inconclusive"
            );
            assert_eq!(
                comparison_outcome(mode, "agreement", false, true),
                "inconclusive"
            );
        }
        assert_eq!(
            comparison_outcome("accepted", "improvement", false, true),
            "accepted"
        );
        assert!(detach_audit(false, true, false, true, true));
        assert!(!detach_audit(true, true, false, true, true));
        assert!(!detach_audit(false, true, true, true, true));
    }
}
