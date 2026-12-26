pub mod checks;

use crate::{catalog::Terms, runtime::Execution};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
type Failures = BTreeMap<String, usize>;

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
pub struct FirstFailure {
    pub index: String,
    pub expected: String,
    pub actual: Option<String>,
    pub error: Option<String>,
}

/// Reporting bands for authenticated, current-policy evidence. These
/// thresholds never end a check or establish eligibility.
#[cfg_attr(feature = "pyo3", pyo3::pyfunction)]
pub fn current_band(matched: usize) -> Option<&'static str> {
    match matched {
        0..=19 => None,
        20..=99 => Some("20-99"),
        100..=999 => Some("100-999"),
        1_000..=9_999 => Some("1000-9999"),
        10_000..=99_999 => Some("10000-99999"),
        _ => Some("100000+"),
    }
}

/// Weight of an eligible receipt. Both validators check the signed SQLite
/// range first and convert the integer denominator only after adding 80.
#[cfg(feature = "pyo3")]
pub(crate) fn evidence_weight(held_out: u64) -> f64 {
    held_out as f64 / (held_out + 80) as f64
}

pub(crate) fn grounded(
    structure: &str,
    assignment: &[String],
) -> Result<(crate::language::Program, String), String> {
    let p = crate::language::parse(structure, true)?;
    let values = assignment
        .iter()
        .map(|s| {
            s.parse::<dashu_int::IBig>()
                .map_err(|_| "invalid slot assignment")
        })
        .collect::<Result<Vec<_>, _>>()?;
    let ground = crate::fit::substitute::substitute(&p, &values)?;
    Ok((p, ground))
}

#[derive(Clone, Debug, Serialize)]
pub struct VisibleScore {
    pub match_mask: Vec<bool>,
    pub errors: Vec<f64>,
    pub exact: usize,
    pub mean_error: f64,
    pub error_ratio: (String, String),
    pub failures: Failures,
}
pub fn visible(answers: &[Execution], terms: &Terms) -> VisibleScore {
    use dashu_base::BitTest;
    use dashu_int::{IBig, UBig};
    fn scaled(n: &UBig) -> (f64, i32) {
        let shift = n.bit_len().saturating_sub(53);
        (
            u64::try_from(n >> shift).unwrap() as f64,
            shift.min(i32::MAX as usize) as i32,
        )
    }
    fn gcd(mut a: UBig, mut b: UBig) -> UBig {
        while b != UBig::ZERO {
            let r = a % &b;
            a = b;
            b = r;
        }
        a
    }
    let mut matches = Vec::new();
    let mut errors = Vec::new();
    let mut failures = Failures::new();
    let (mut num, mut den) = (UBig::ZERO, UBig::ONE);
    for (at, (index, target)) in terms.iter().enumerate() {
        let answer = answers.get(at).filter(|a| a.index == *index);
        let status = answer.map_or("worker_failure", |a| a.outcome.as_str());
        if status != "value" {
            *failures.entry(status.to_owned()).or_default() += 1;
        }
        let output = answer
            .filter(|a| a.outcome == "value")
            .and_then(|a| a.value.as_ref());
        let exact = output == Some(target);
        matches.push(exact);
        if exact {
            errors.push(0.);
            continue;
        }
        let fraction = target
            .parse::<IBig>()
            .ok()
            .zip(output.and_then(|s| s.parse::<IBig>().ok()))
            .and_then(|(y, p)| {
                let d = (&p - &y).into_parts().1;
                let q = y.into_parts().1.max(UBig::ONE);
                (d < q).then_some((d, q))
            });
        if let Some((d, q)) = fraction {
            let (a, x) = scaled(&d);
            let (b, y) = scaled(&q);
            errors.push((a / b) * 2f64.powi(x - y));
            let common = gcd(den.clone(), q.clone());
            let factor = &q / &common;
            num = num * &factor + d * (&den / common);
            den *= factor;
        } else {
            errors.push(1.);
            num += &den;
        }
    }
    den *= UBig::from(terms.len().max(1));
    let common = gcd(num.clone(), den.clone());
    VisibleScore {
        error_ratio: (
            format!("{:x}", num / &common),
            format!("{:x}", den / common),
        ),
        failures,
        exact: matches.iter().filter(|m| **m).count(),
        mean_error: errors.iter().sum::<f64>() / (errors.len().max(1) as f64),
        match_mask: matches,
        errors,
    }
}

/// Best single-program visible count for each entry. The total changes only
/// by an improvement, including when an old entry is visited on another pass.
#[derive(Default)]
pub struct BestVisible {
    pub counts: std::collections::BTreeMap<String, usize>,
    pub total: usize,
}
impl BestVisible {
    pub fn update(&mut self, counts: Vec<(String, usize)>) -> Result<(), String> {
        if counts.iter().any(|(_, n)| *n > 20) {
            return Err("invalid visible count".into());
        }
        for (entry, n) in counts {
            let previous = self.counts.get(&entry).copied().unwrap_or(0);
            if n > previous {
                self.counts.insert(entry, n);
                self.total += n - previous;
            }
        }
        Ok(())
    }
}
