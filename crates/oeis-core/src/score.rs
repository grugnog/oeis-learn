use crate::{
    catalog::{Catalog, Terms},
    lowering::Lowered,
    runtime::{Execution, Runtime},
};
use serde::{Deserialize, Serialize};
#[derive(Clone, Serialize, Deserialize, Debug)]
pub struct Discovery {
    pub entry: String,
    pub revision: String,
    pub structure: String,
    pub target: Vec<usize>,
    pub executable: Lowered,
    pub checked_indices: Vec<String>,
    pub reserved_count: usize,
    pub kind: String,
    pub prompt: Terms,
}
#[derive(Serialize)]
pub struct Verdict {
    pub outcome: String,
    pub checked_indices: Vec<String>,
    pub kind: String,
}
fn audit(
    rt: &mut Runtime,
    catalog: &Catalog,
    entry: &str,
    revision: &str,
    exe: &Lowered,
) -> Result<(Verdict, Terms, usize), String> {
    let split = catalog.resolve(entry, revision)?;
    let pairs: Vec<_> = split.prompt.terms.iter().chain(&split.reserved).collect();
    let indices: Vec<_> = pairs.iter().map(|(i, _)| i.clone()).collect();
    let answers = rt.run(exe, &indices)?;
    let mut outcome = "pass";
    if answers.len() != pairs.len() {
        outcome = "worker_failure";
    }
    for (a, (i, value)) in answers.iter().zip(pairs) {
        if a.outcome != "value" {
            outcome = &a.outcome;
            break;
        }
        if a.index != *i || a.value.as_ref() != Some(value) {
            outcome = "mismatch";
        }
    }
    let n = split.reserved.len();
    let kind = if n == 80 { "full" } else { "short" }.into();
    Ok((
        Verdict {
            outcome: outcome.into(),
            checked_indices: indices,
            kind,
        },
        split.prompt.terms,
        n,
    ))
}
pub fn replay(
    rt: &mut Runtime,
    c: &Catalog,
    entry: &str,
    revision: &str,
    exe: &Lowered,
) -> Result<Verdict, String> {
    audit(rt, c, entry, revision, exe).map(|a| a.0)
}
pub(crate) fn grounded(structure: &str, assignment: &[String]) -> Result<(crate::language::Program, String), String> {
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

pub fn admit(
    rt: &mut Runtime,
    c: &Catalog,
    entry: &str,
    revision: &str,
    structure: &str,
    assignment: &[String],
    exe: &Lowered,
) -> Result<Option<Discovery>, String> {
    // Bind the proposed training target to exactly the frozen bytes being checked.
    let (p, ground) = grounded(structure, assignment)?;
    let expected = crate::lowering::lower(&crate::language::parse(&ground, false)?)?;
    if expected.wasm != exe.wasm || expected.literals != exe.literals || expected.rules != exe.rules {
        return Ok(None);
    }
    let (v, prompt, reserved_count) = audit(rt, c, entry, revision, exe)?;
    if v.outcome != "pass" {
        return Ok(None);
    }
    Ok(Some(Discovery {
        entry: entry.into(),
        revision: revision.into(),
        structure: p.source.clone(),
        target: crate::grammar::encode(&p)?,
        executable: exe.clone(),
        checked_indices: v.checked_indices,
        reserved_count,
        kind: v.kind,
        prompt,
    }))
}

#[derive(Clone, Debug, Serialize)]
pub struct VisibleScore {
    pub match_mask: Vec<bool>,
    pub errors: Vec<f64>,
    pub exact: usize,
    pub mean_error: f64,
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
    let mut matches = Vec::new();
    let mut errors = Vec::new();
    for (at, (index, target)) in terms.iter().enumerate() {
        let output = answers
            .get(at)
            .filter(|a| a.index == *index && a.outcome == "value")
            .and_then(|a| a.value.as_ref());
        let exact = output == Some(target);
        matches.push(exact);
        let error = if exact {
            0.
        } else if let Some((y, p)) = target
            .parse::<IBig>()
            .ok()
            .zip(output.and_then(|n| n.parse::<IBig>().ok()))
        {
            let delta = (&p - &y).into_parts().1;
            let denominator = y.into_parts().1.max(UBig::ONE);
            if delta >= denominator {
                1.
            } else {
                let (a, x) = scaled(&delta);
                let (b, y) = scaled(&denominator);
                (a / b) * 2f64.powi(x - y)
            }
        } else {
            1.
        };
        errors.push(error);
    }
    VisibleScore {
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
