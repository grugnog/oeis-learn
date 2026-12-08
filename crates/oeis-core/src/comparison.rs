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
    pub first_difference: Option<(Execution, Execution)>,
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
        first_difference: None,
    };
    for index in indices {
        let (a, b) = execute(index);
        r.executed += 1;
        match (a.outcome.as_str(), b.outcome.as_str()) {
            ("value", "value") if a.value == b.value => r.numeric += 1,
            ("invalid_operation", "invalid_operation") => r.equal_errors += 1,
            ("fuel_exhausted" | "memory_exhausted", "value") => r.improvements += 1,
            (x, y) => {
                r.disposition = if x == "worker_failure"
                    || y == "worker_failure"
                    || (matches!(x, "fuel_exhausted" | "memory_exhausted")
                        && matches!(y, "fuel_exhausted" | "memory_exhausted"))
                {
                    "inconclusive"
                } else {
                    "rejected"
                };
                r.first_difference = Some((a, b));
                return r;
            }
        }
    }
    if !indices.is_empty() {
        r.disposition = if r.improvements > 0 {
            "improvement"
        } else {
            "agreement"
        };
    }
    r
}
