use crate::{
    catalog::{Catalog, Terms, Window, QUALIFICATION_CAP},
    lowering::Lowered,
    runtime::{Execution, Runtime},
};
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
type Failures = BTreeMap<String, usize>;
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
    pub failures: Failures,
}
pub const QUALIFICATION_POLICY: &str = "oeis-indexed-prefix/v2";
pub const PREVIOUS_POLICY: &str = "oeis-indexed-prefix/v1";

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
pub struct FirstFailure {
    pub index: String,
    pub expected: String,
    pub actual: Option<String>,
    pub error: Option<String>,
}

#[derive(Clone, Debug, Deserialize, PartialEq, Eq, Serialize)]
pub struct Qualification {
    pub policy: String,
    pub entry: String,
    pub revision: String,
    pub source_id: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub projection_receipt: Option<String>,
    pub checked_indices: Vec<String>,
    pub matched: usize,
    pub executed: usize,
    pub held_out: usize,
    pub band: Option<String>,
    pub stop_reason: String,
    pub source_end: bool,
    pub eligible: bool,
    pub first_failure: Option<FirstFailure>,
    pub detail: Option<String>,
}

pub fn match_band(matched: usize) -> Option<&'static str> {
    match matched {
        20..=99 => Some("20-99"),
        100..=999 => Some("100-999"),
        1000..=QUALIFICATION_CAP => Some("1000-10001"),
        _ => None,
    }
}

impl Qualification {
    fn new(entry: &str, revision: &str) -> Self {
        Self {
            policy: QUALIFICATION_POLICY.into(), entry: entry.into(), revision: revision.into(),
            source_id: String::new(), projection_receipt: None, checked_indices: Vec::new(), matched: 0,
            executed: 0, held_out: 0, band: None, stop_reason: String::new(),
            source_end: false, eligible: false, first_failure: None, detail: None,
        }
    }

    /// Returns false immediately after the first wrong answer or execution failure.
    fn check(&mut self, window: &Window, mut execute: impl FnMut(&str) -> Execution,
             report: &mut impl FnMut(&Window, &[String])) -> bool {
        let mut reported = self.checked_indices.len();
        self.source_id.clone_from(&window.source_id);
        self.projection_receipt.clone_from(&window.projection_receipt);
        for (index, expected) in window.terms.iter().skip(self.checked_indices.len()) {
            let answer = execute(index);
            self.checked_indices.push(index.clone());
            self.executed += 1;
            if answer.outcome != "value" || answer.value.as_ref() != Some(expected) {
                let error = (answer.outcome != "value").then_some(answer.outcome);
                self.stop_reason = error.as_deref().unwrap_or("mismatch").into();
                self.first_failure = Some(FirstFailure {
                    index: index.clone(), expected: expected.clone(), actual: answer.value, error,
                });
                return false;
            }
            self.matched += 1;
            if self.matched - reported == 256 || self.matched == window.terms.len() {
                report(window, &self.checked_indices[reported..]);
                reported = self.matched;
            }
        }
        true
    }

    fn finish(&mut self, visible: usize) {
        self.band = match_band(self.matched).map(str::to_owned);
        self.held_out = self.matched.saturating_sub(visible);
        self.eligible = self.band.is_some() && self.held_out > 0
            && matches!(self.stop_reason.as_str(), "cap" | "source_end");
    }
}

pub(crate) fn qualify_reporting(
    catalog: &Catalog, entry: &str, revision: &str, mut execute: impl FnMut(&str) -> Execution,
    previous: bool, prompt: Option<&Terms>, mut report: impl FnMut(&Window, &[String]),
) -> Result<Qualification, String> {
    if revision != catalog.revision { return Err("catalog revision mismatch".into()); }
    let mut q = Qualification::new(entry, revision);
    if previous { q.policy = PREVIOUS_POLICY.into(); }
    let mut visible = 0;
    let mut prefix: Option<std::sync::Arc<Window>> = None;
    // Authenticate the compact projection first. Escalate to the original only
    // after it passes; carry the executed cursor across windows and milestones.
    for original in [false, true] {
        let source = match catalog.audit_window(entry, revision, original, previous, prompt.map(Vec::len)) {
            Ok(source) => source,
            Err((reason, detail)) => {
                q.stop_reason = reason.into();
                q.detail = Some(detail);
                if q.source_id.is_empty() {
                    q.source_id = catalog.source_reference(entry).unwrap_or_default();
                }
                break;
            }
        };
        if let Some(prompt) = prompt {
            if prompt.len() != source.visible_count || prompt.iter().zip(&source.terms).any(|(a,b)| a != b) {
                return Err("incompatible catalog prompt".into());
            }
        }
        if let Some(prior) = &prefix {
            if prior.source_id != source.source_id
                || source.terms.get(..prior.terms.len()) != Some(prior.terms.as_slice()) {
                q.stop_reason = "source_conflict".into();
                q.detail = Some("projected and original qualification windows disagree".into());
                break;
            }
        }
        // The historical visible split is taken before restricting a sparse
        // projection to its provably consecutive portion.
        visible = source.visible_count;
        if !q.check(&source, &mut execute, &mut report) { break; }
        if source.projection_only {
            prefix = Some(source);
            continue;
        }
        q.source_end = source.source_end;
        q.stop_reason = if source.source_limited { "source_limited" }
            else if source.source_end { "source_end" }
            else { "cap" }.into();
        break;
    }
    q.finish(visible);
    Ok(q)
}

fn qualify_with(catalog: &Catalog, entry: &str, revision: &str, execute: impl FnMut(&str) -> Execution)
    -> Result<Qualification, String> {
    qualify_reporting(catalog, entry, revision, execute, false, None, |_, _| {})
}

/// Independent qualification under the supplied runtime's guest and frozen limits.
pub fn qualify(
    rt: &mut Runtime, catalog: &Catalog, entry: &str, revision: &str, exe: &Lowered,
) -> Result<Qualification, String> {
    let prepared = rt.prepare(exe)?;
    qualify_with(catalog, entry, revision, |index| prepared.execute(index))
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
    let mut failures = Failures::new();
    for (at, (i, value)) in pairs.into_iter().enumerate() {
        let a = answers.get(at).filter(|a| a.index == *i);
        let status = a.map_or("worker_failure", |a| a.outcome.as_str());
        if status != "value" {
            *failures.entry(status.to_owned()).or_default() += 1;
            if matches!(outcome, "pass" | "mismatch") { outcome = status; }
        } else if a.and_then(|a| a.value.as_ref()) != Some(value) && outcome == "pass" {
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
            failures,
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
#[derive(Clone, Debug, PartialEq, Eq, Serialize)]
pub struct Threshold {
    operator: String,
    index_on_left: bool,
    threshold: String,
    visible_runs: usize,
}

pub fn thresholds(ground: &str, terms: &Terms) -> Result<Vec<Threshold>, String> {
    use crate::language::{parse, Expr, Statement};

    type Locals = BTreeMap<String, Threshold>;

    fn threshold(expr: &Expr, locals: &Locals, runs: usize) -> Option<Threshold> {
        if let Expr::Get(name) = expr { return locals.get(name).cloned(); }
        let Expr::Call(op, args, _) = expr else { return None; };
        if !matches!(op.as_str(), "lt" | "le" | "eq") { return None; }
        let (threshold, index_on_left) = match args.as_slice() {
            [Expr::Index, Expr::Int(value)] => (value, true),
            [Expr::Int(value), Expr::Index] => (value, false),
            _ => return None,
        };
        Some(Threshold { operator: op.clone(), index_on_left, threshold: threshold.clone(), visible_runs: runs })
    }

    fn decision(expr: &Expr, locals: &Locals, runs: usize, flags: &mut Vec<Threshold>) {
        if let Some(flag) = threshold(expr, locals, runs) {
            if !flags.contains(&flag) { flags.push(flag); }
        }
    }

    fn inspect_expr(expr: &Expr, locals: &Locals, runs: usize, flags: &mut Vec<Threshold>) {
        if let Expr::Call(op, args, _) = expr {
            if op == "select" { decision(&args[0], locals, runs, flags); }
            for arg in args { inspect_expr(arg, locals, runs, flags); }
        }
    }

    fn forget_writes(body: &[Statement], locals: &mut Locals) {
        for stmt in body {
            match stmt {
                Statement::Set(name, _) => { locals.remove(name); }
                Statement::If(_, yes, no) => { forget_writes(yes, locals); forget_writes(no, locals); }
                Statement::Loop(_, _, inner) => forget_writes(inner, locals),
            }
        }
    }

    fn inspect_body(body: &[Statement], locals: &mut Locals, runs: usize, flags: &mut Vec<Threshold>) {
        for stmt in body {
            match stmt {
                Statement::Set(name, expr) => {
                    inspect_expr(expr, locals, runs, flags);
                    if let Some(value) = threshold(expr, locals, runs) {
                        locals.insert(name.clone(), value);
                    } else { locals.remove(name); }
                }
                Statement::If(cond, yes, no) => {
                    decision(cond, locals, runs, flags);
                    inspect_expr(cond, locals, runs, flags);
                    let mut alternate = locals.clone();
                    inspect_body(yes, locals, runs, flags);
                    inspect_body(no, &mut alternate, runs, flags);
                    locals.retain(|name, value| alternate.get(name) == Some(value));
                }
                Statement::Loop(_, stop, body) => {
                    inspect_expr(stop, locals, runs, flags);
                    // Loop-carried writes can invalidate the incoming value on later iterations.
                    forget_writes(body, locals);
                    inspect_body(body, &mut locals.clone(), runs, flags);
                }
            }
        }
    }

    let runs = usize::from(!terms.is_empty()) + terms.windows(2).filter(|pair| pair[0].1 != pair[1].1).count();
    let mut flags = Vec::new();
    if (1..=2).contains(&runs) {
        let p = parse(ground, false)?;
        let mut locals = Locals::new();
        inspect_body(&p.body, &mut locals, runs, &mut flags);
        inspect_expr(&p.result, &locals, runs, &mut flags);
    }
    Ok(flags)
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
) -> Result<(Option<Discovery>, Failures), String> {
    // Bind the proposed training target to exactly the frozen bytes being checked.
    let (p, ground) = grounded(structure, assignment)?;
    let expected = crate::lowering::lower(&crate::language::parse(&ground, false)?)?;
    if expected != *exe {
        return Ok((None, Failures::from([("invalid_source".into(), 1)])));
    }
    let (v, prompt, reserved_count) = audit(rt, c, entry, revision, exe)?;
    if v.outcome != "pass" {
        return Ok((None, v.failures));
    }
    Ok((Some(Discovery {
        entry: entry.into(),
        revision: revision.into(),
        structure: p.source.clone(),
        target: crate::grammar::encode(&p)?,
        executable: exe.clone(),
        checked_indices: v.checked_indices,
        reserved_count,
        kind: v.kind,
        prompt,
    }), v.failures))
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
        while b != UBig::ZERO { let r = a % &b; a = b; b = r; }
        a
    }
    let mut matches = Vec::new();
    let mut errors = Vec::new();
    let mut failures = Failures::new();
    let (mut num, mut den) = (UBig::ZERO, UBig::ONE);
    for (at, (index, target)) in terms.iter().enumerate() {
        let answer = answers.get(at).filter(|a| a.index == *index);
        let status = answer.map_or("worker_failure", |a| a.outcome.as_str());
        if status != "value" { *failures.entry(status.to_owned()).or_default() += 1; }
        let output = answer.filter(|a| a.outcome == "value").and_then(|a| a.value.as_ref());
        let exact = output == Some(target);
        matches.push(exact);
        if exact { errors.push(0.); continue; }
        let fraction = target.parse::<IBig>().ok().zip(output.and_then(|s| s.parse::<IBig>().ok()))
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
        error_ratio: (format!("{:x}", num / &common), format!("{:x}", den / common)),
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

#[cfg(test)]
mod qualification_tests {
    use super::*;
    use rusqlite::{params, Connection};
    use serde_json::json;
    use sha2::{Digest, Sha256};
    use std::{fs, path::PathBuf, sync::atomic::{AtomicUsize, Ordering}};

    struct Fixture {
        root: PathBuf,
        catalog: Catalog,
    }

    impl Fixture {
        fn new(indices: impl IntoIterator<Item=i64>, offset: i64, bfile: bool) -> Self {
            static NEXT: AtomicUsize = AtomicUsize::new(0);
            let root = std::env::temp_dir().join(format!("oeis-qual-{}-{}", std::process::id(),
                NEXT.fetch_add(1, Ordering::Relaxed)));
            fs::create_dir(&root).unwrap();
            fs::write(root.join("snapshot.json"), r#"{"commit":"qual"}"#).unwrap();
            let db = Connection::open(root.join("inventory.sqlite")).unwrap();
            db.execute_batch("CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
                CREATE TABLE processed(aid TEXT PRIMARY KEY,result);").unwrap();
            let numbers: Vec<_> = indices.into_iter().collect();
            let projected: Vec<_> = numbers.iter().filter(|&&i| i >= offset && i < offset + 120)
                .map(i64::to_string).collect();
            let receipt: String = projected.iter().map(|i| format!("{i} {i}\n")).collect();
            let payload: String = numbers.iter().map(|i| format!("{i} {i}\n")).collect();
            let digest = |s: &str| Sha256::digest(s.as_bytes()).iter()
                .map(|byte| format!("{byte:02x}")).collect::<String>();
            let object = digest(&payload);
            let mut short = json!({"aid":"A000001", "status":"PROCESSED", "indices":projected,
                "values":projected, "available_terms":numbers.len(), "reasons":[],
                "projections":{"terms":{"sha256":format!("sha256:{}", digest(&receipt))}}
            });
            let main = if bfile {
                short["raw_path"] = json!("data");
                short["bfile"] = json!({"oid":object});
                fs::write(root.join("data"), payload).unwrap();
                vec![]
            } else {
                numbers.iter().map(i64::to_string).collect::<Vec<_>>()
            };
            db.execute("INSERT INTO entries VALUES ('A000001',NULL,?,?,NULL)", params![
                json!({"offset":offset,"finite":false}).to_string(),
                serde_json::to_string(&main).unwrap()]).unwrap();
            db.execute("INSERT INTO processed VALUES ('A000001',?)", [short.to_string()]).unwrap();
            let catalog = Catalog::open(&root).unwrap();
            Self { root, catalog }
        }
    }

    impl Drop for Fixture {
        fn drop(&mut self) { fs::remove_dir_all(&self.root).unwrap(); }
    }

    fn value(index: &str) -> Execution {
        Execution { index: index.into(), outcome: "value".into(), value: Some(index.into()) }
    }

    #[test]
    fn inclusive_bands_exclude_the_first_failure_and_do_not_repeat_any_index() {
        let data = Fixture::new(0..10_002, 0, true);
        for (matched, band) in [(19, None), (20, Some("20-99")), (99, Some("20-99")),
                              (100, Some("100-999")), (999, Some("100-999")),
                              (1000, Some("1000-10001")), (10_000, Some("1000-10001"))] {
            let mut next = 0;
            let q = qualify_with(&data.catalog,"A000001","qual",|index| {
                assert_eq!(index, next.to_string());
                let mut result = value(index);
                if next == matched { result.value = Some("-1".into()); }
                next += 1;
                result
            }).unwrap();
            assert_eq!(next, matched + 1);
            assert_eq!((q.matched,q.executed,q.band.as_deref()), (matched, next, band));
            assert_eq!(q.checked_indices.len(), q.executed);
            assert_eq!(q.held_out, matched.saturating_sub(20));
            assert_eq!(q.first_failure.unwrap().index, matched.to_string());
            assert_eq!(q.stop_reason, "mismatch");
            assert!(!q.eligible && !q.source_end);
        }
        let q = qualify_with(&data.catalog,"A000001","qual",value).unwrap();
        assert_eq!((q.matched,q.executed), (10_001,10_001));
        assert!(q.eligible && !q.source_end);
        assert_eq!(q.stop_reason, "cap");
    }

    #[test]
    fn source_end_differs_from_cap_and_from_an_ordinary_main_entry() {
        let data = Fixture::new(0..10_001, 0, true);
        let q = qualify_with(&data.catalog,"A000001","qual",value).unwrap();
        assert_eq!(q.stop_reason, "source_end");
        assert!(q.source_end && q.eligible);
        assert_eq!(q.held_out, 9981);
        let main = Fixture::new(0..123, 0, false);
        let q = qualify_with(&main.catalog,"A000001","qual",value).unwrap();
        assert_eq!((q.matched,q.band.as_deref()), (123,Some("100-999")));
        assert!(!q.eligible && !q.source_end);
        assert_eq!(q.stop_reason, "source_limited");
        for (count, eligible) in [(19,false),(20,true),(123,true)] {
            let short = Fixture::new(0..count,0,true);
            let q = qualify_with(&short.catalog,"A000001","qual",value).unwrap();
            assert_eq!(q.stop_reason, "source_end");
            assert_eq!(q.eligible, eligible);
        }
    }

    #[test]
    fn authenticated_projection_survives_source_interruption_and_retry() {
        let data = Fixture::new(0..131,0,true);
        fs::rename(data.root.join("data"),data.root.join("saved")).unwrap();
        let q = qualify_with(&data.catalog,"A000001","qual",value).unwrap();
        assert_eq!((q.matched,q.executed), (120,120));
        assert_eq!(q.stop_reason, "source_unavailable");
        assert!(!q.eligible);
        fs::write(data.root.join("data"), b"# wrong object\n").unwrap();
        let corrupt = qualify_with(&data.catalog,"A000001","qual",value).unwrap();
        assert_eq!(corrupt.stop_reason, "source_conflict");
        assert!(!corrupt.eligible);
        fs::rename(data.root.join("saved"),data.root.join("data")).unwrap();
        let healed = qualify_with(&data.catalog,"A000001","qual",value).unwrap();
        assert_eq!(healed.matched,131);
        assert!(healed.source_end && healed.eligible);
        assert_eq!(q.source_id, healed.source_id);
    }

    #[test]
    fn sparse_indices_use_original_positions_and_resource_failures_stop() {
        let data = Fixture::new([-22,-3,-1,14,260],-3,true);
        let q = qualify_with(&data.catalog,"A000001","qual",|index| {
            if index == "14" {
                Execution { index:index.into(), value:None, outcome:"fuel_exhausted".into() }
            } else { value(index) }
        }).unwrap();
        assert_eq!(q.checked_indices, ["-3","-1","14"]);
        assert_eq!((q.matched,q.executed,q.held_out), (2,3,0));
        assert_eq!(q.stop_reason,"fuel_exhausted");
        assert_eq!(q.first_failure.unwrap().expected, "14");
    }
}
