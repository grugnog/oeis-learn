//! One-way reuse of exact visible execution in the private admission trial.
//! Both calls use GUEST. No comparison or qualification result enters VISIBLE.

use super::VISIBLE;
use crate::{catalog::Terms, comparison, lowering::Lowered, runtime::Runtime};

pub(super) fn compare(
    rt: &mut Runtime,
    original: &Lowered,
    proposal: &Lowered,
    indices: &[String],
    ground: &str,
    terms: &Terms,
) -> Result<comparison::Comparison, String> {
    // The caller still checks the source, policy and ordered comparison
    // identity. This hint can only save arithmetic on a matching prefix.
    if (1..=20).contains(&terms.len())
        && terms
            .iter()
            .map(|t| &t.0)
            .eq(indices.iter().take(terms.len()))
        && original.rules == proposal.rules
    {
        let key = serde_json::to_vec(&(ground, terms)).map_err(|e| e.to_string())?;
        VISIBLE.with(|slot| -> Result<(), String> {
            let cache = slot.borrow();
            if let Some((exe, answers, score)) = cache.peek(&key) {
                if exe == original && score.exact == terms.len() {
                    rt.indexed(original)?.seed_visible(answers);
                }
            }
            Ok(())
        })?;
    }
    comparison::frozen(rt, original, proposal, indices)
}
