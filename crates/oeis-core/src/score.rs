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
pub fn admit(
    rt: &mut Runtime,
    c: &Catalog,
    entry: &str,
    revision: &str,
    structure: &str,
    exe: &Lowered,
) -> Result<Option<Discovery>, String> {
    let (v, prompt, reserved_count) = audit(rt, c, entry, revision, exe)?;
    if v.outcome != "pass" {
        return Ok(None);
    }
    let p = crate::language::parse(structure, true)?;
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
