//! Compare frozen behaviors on published indices plus explicitly supported domain inputs.
use crate::{catalog::QUALIFICATION_CAP, runtime::Execution};
use dashu_int::IBig;
use serde::Serialize;
use sha2::{Digest, Sha256};

#[derive(Serialize)]
pub struct Inputs {
    pub indices: Vec<String>,
    pub published: usize,
    pub supplemental: usize,
    pub domain: String,
    pub source_id: String,
    pub source_context: String,
    pub published_coverage: &'static str,
    pub domain_exhausted: bool,
    pub identity: String,
}
pub fn select_inputs(mut indices: Vec<String>, domain: &str) -> Result<Inputs, String> {
    if !matches!(domain, "finite" | "infinite" | "unknown") {
        return Err("unknown comparison domain".into());
    }
    indices.truncate(QUALIFICATION_CAP);
    let published = indices.len();
    let mut last = None;
    for s in &indices {
        let n: IBig = s.parse().map_err(|_| "invalid comparison index")?;
        if last.as_ref().is_some_and(|p| p >= &n) || n.to_string() != *s {
            return Err("invalid comparison order".into());
        }
        last = Some(n);
    }
    if domain == "infinite" {
        if let Some(mut next) = last {
            while indices.len() < QUALIFICATION_CAP {
                next += IBig::ONE;
                indices.push(next.to_string());
            }
        }
    }
    let bytes = serde_json::to_vec(&("ordered-inputs/v1", domain, published, &indices))
        .map_err(|e| e.to_string())?;
    Ok(Inputs {
        supplemental: indices.len() - published,
        published,
        indices,
        domain: domain.into(),
        source_id: String::new(),
        source_context: String::new(),
        published_coverage: "unknown",
        domain_exhausted: false,
        identity: crate::catalog::hex_digest(&Sha256::digest(bytes)),
    })
}

#[derive(Serialize)]
pub struct Comparison {
    pub disposition: &'static str,
    pub executed: usize,
    pub numeric: usize,
    pub equal_errors: usize,
    pub improvements: usize,
    /// Recovery is provisional until the last input. Preserve it even on a later loss.
    pub recoveries: Vec<Execution>,
    pub stop_reason: &'static str,
    pub first_difference: Option<(Execution, Execution)>,
}

pub fn frozen(rt: &mut crate::runtime::Runtime, a: &crate::lowering::Lowered,
              b: &crate::lowering::Lowered, indices: &[String]) -> Result<Comparison, String> {
    if a.rules != b.rules {
        return Err("different comparison limits".into());
    }
    if !rt.share {
        let (a, b) = (rt.uncached(a)?, rt.uncached(b)?);
        return Ok(compare(indices, |i| (a(i), b(i))));
    }
    let (a, b) = (rt.indexed(a)?, rt.indexed(b)?);
    Ok(compare(indices, |i| (a.execute(i), b.execute(i))))
}

pub fn compare(
    indices: &[String],
    mut execute: impl FnMut(&str) -> (Execution, Execution),
) -> Comparison {
    let mut r = Comparison {
        disposition: "inconclusive",
        executed: 0,
        numeric: 0,
        equal_errors: 0,
        improvements: 0,
        recoveries: Vec::new(),
        stop_reason: "missing_inputs",
        first_difference: None,
    };
    for index in indices {
        let (a, b) = execute(index);
        r.executed += 1;
        match (a.outcome.as_str(), b.outcome.as_str()) {
            ("value", "value") if a.value == b.value => r.numeric += 1,
            ("invalid_operation", "invalid_operation") => r.equal_errors += 1,
            ("fuel_exhausted" | "memory_exhausted", "value") => {
                r.improvements += 1;
                r.recoveries.push(b);
            }
            (x, y) => {
                r.stop_reason = match (x, y) {
                    ("worker_failure", _) | (_, "worker_failure") => "worker_failure",
                    ("fuel_exhausted" | "memory_exhausted", "fuel_exhausted" | "memory_exhausted") => {
                        "dual_exhaustion"
                    }
                    _ => {
                        r.disposition = "rejected";
                        "difference"
                    }
                };
                r.first_difference = Some((a, b));
                return r;
            }
        }
    }
    if !indices.is_empty() {
        r.stop_reason = "complete";
        r.disposition = if r.improvements > 0 {
            "improvement"
        } else {
            "agreement"
        };
    }
    r
}
