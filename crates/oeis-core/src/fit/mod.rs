pub mod affine;
pub(crate) mod dependence;
mod residues;
mod smt;
pub(crate) mod substitute;
mod symbolic;
use crate::{catalog::Terms, language::Program};
use affine::Solution;
use serde::Serialize;
use symbolic::Problem;

#[derive(Clone, PartialEq, Serialize)]
pub struct FitResult {
    pub structure: String,
    pub assignment: Vec<String>,
    pub outcome: String,
    pub ground: Option<String>,
}

pub const CHECK_WORK_LIMIT: u32 = 1_000_000;

pub fn fit(p: &Program, terms: &Terms, allow_smt: bool) -> FitResult {
    fit_with_limit(p, terms, allow_smt, CHECK_WORK_LIMIT).0
}

pub fn fit_with_limit(
    p: &Program,
    terms: &Terms,
    allow_smt: bool,
    work_limit: u32,
) -> (FitResult, Option<String>) {
    let mut f = FitResult {
        structure: p.source.clone(),
        assignment: vec![],
        outcome: "fitted".into(),
        ground: None,
    };
    if p.parameters.is_empty() {
        f.ground = Some(p.source.clone());
        return (f, None);
    }
    let result = (|| {
        let problem = Problem::build(p, terms)?;
        let affine = match &problem.affine_rows {
            Some(rows) => affine::solve(rows, problem.parameters)?,
            None => Solution::RankDeficient,
        };
        let values = match affine {
            Solution::Unique(v) => v,
            Solution::NonIntegral | Solution::Inconsistent => return Err("inconsistent".into()),
            Solution::RankDeficient if !allow_smt => return Err("needs_solver".into()),
            Solution::RankDeficient => smt::search(&problem, work_limit)?
                .ok_or("inconsistent")?,
        };
        f.ground = Some(substitute::substitute(p, &values)?);
        f.assignment = values.iter().map(ToString::to_string).collect();
        Ok::<(), String>(())
    })();
    if let Err(e) = &result {
        f.outcome = match e.as_str() {
            "unsupported:parameter_control" => "unsupported",
            "symbolic_node_limit" | "symbolic_integer_limit" | "symbolic_iteration_limit"
            | "integer_limit" | "smt_work_limit" => "resource_exhausted",
            "control_range" => "invalid_operation",
            "inconsistent" => "inconsistent",
            "needs_solver" => "needs_solver",
            _ => "indeterminate",
        }
        .into();
    }
    (f, result.err())
}

/// A subset is sampled without replacement and stays in original index order.
pub fn subset(length: usize, seed: u64) -> Result<Vec<usize>, String> {
    use rand::{rngs::StdRng, seq::SliceRandom, RngExt, SeedableRng};
    if length == 0 {
        return Err("cannot fit an empty prompt".into());
    }
    let mut rng = StdRng::seed_from_u64(seed);
    let mut indices: Vec<_> = (0..length).collect();
    indices.shuffle(&mut rng);
    indices.truncate(rng.random_range(1..=length));
    indices.sort_unstable();
    Ok(indices)
}

// Only small, straight-line affine expressions enter the fast worker. This is
// a scheduling decision; the solver worker handles the full typed language.
pub fn fast_path(p: &Program) -> bool {
    use crate::language::Expr;
    fn affine(e: &Expr, n: &mut usize) -> Option<bool> {
        *n += 1;
        if *n > 24 {
            return None;
        }
        match e {
            Expr::Param(_) => Some(true),
            Expr::Index | Expr::Int(_) => Some(false),
            Expr::Call(op, args, _) if matches!(op.as_str(), "add" | "sub" | "mul") => {
                let a = affine(&args[0], n)?;
                let b = affine(&args[1], n)?;
                if op == "mul" && a && b {
                    None
                } else {
                    Some(a || b)
                }
            }
            _ => None,
        }
    }
    p.parameters.is_empty() || (p.body.is_empty() && affine(&p.result, &mut 0).is_some())
}

// Comparison-only routing. Workers keep using fit() until paired studies
// establish an improvement in downstream yield at equal cost.
#[derive(Serialize)]
pub struct TrialFit {
    pub fit: FitResult,
    pub solver: &'static str,
    pub trace: Vec<&'static str>,
    pub cause: Option<String>,
}

pub fn trial(p: &Program, terms: &Terms, placement: &str, limit: u32) -> Result<TrialFit, String> {
    let order: &[&str] = match placement {
        "control" => &["fast", "solver"],
        "simple-first" => &["simple", "fast", "solver"],
        "simple-second" => &["fast", "simple", "solver"],
        _ => return Err("invalid fitting trial".into()),
    };
    let mut trace = Vec::new();
    for &solver in order {
        trace.push(solver);
        let (fit, cause) = match solver {
            "simple" => {
                let Some(fit) = simple(p, terms) else { continue };
                (fit, None)
            }
            "fast" if !fast_path(p) => continue,
            _ => fit_with_limit(p, terms, solver == "solver", limit),
        };
        if fit.outcome != "needs_solver" {
            return Ok(TrialFit { fit, solver, trace, cause });
        }
    }
    Err("missing fitting fallback".into())
}

/// Propose small constants or a two-row interpolant. This deliberately
/// incomplete candidate generator can only return a checked solution.
/// Unsupported syntax, overflow or failed checks defer to the normal path.
fn simple(p: &Program, terms: &Terms) -> Option<FitResult> {
    use crate::language::Expr;
    use dashu_int::IBig;
    fn value(e: &Expr, x: i128, a: i128, b: i128) -> Option<i128> {
        match e {
            Expr::Param(0) => Some(a),
            Expr::Param(1) => Some(b),
            Expr::Int(n) => n.parse().ok(),
            Expr::Index => Some(x),
            Expr::Call(op, parts, _) if parts.len() == 2 => {
                let l = value(&parts[0], x, a, b)?;
                let r = value(&parts[1], x, a, b)?;
                match op.as_str() {
                    "add" => l.checked_add(r),
                    "sub" => l.checked_sub(r),
                    "mul" => l.checked_mul(r),
                    _ => None,
                }
            }
            _ => None,
        }
    }

    let n = p.parameters.len();
    if !p.body.is_empty() || !(1..=2).contains(&n) || terms.is_empty() {
        return None;
    }
    let rows = terms.iter().map(|(x, y)| Some((x.parse::<i128>().ok()?, y.parse::<i128>().ok()?)))
        .collect::<Option<Vec<_>>>()?;
    let check = |a: i128, b: i128| -> Option<FitResult> {
        if rows.iter().any(|&(x, y)| value(&p.result, x, a, b) != Some(y)) {
            return None;
        }
        let values = [IBig::from(a), IBig::from(b)];
        Some(FitResult {
            structure: p.source.clone(),
            assignment: values[..n].iter().map(ToString::to_string).collect(),
            outcome: "fitted".into(),
            ground: Some(substitute::substitute(p, &values[..n]).ok()?),
        })
    };
    let row = |(x, y): (i128, i128)| {
        let base = value(&p.result, x, 0, 0)?;
        Some((value(&p.result, x, 1, 0)?.checked_sub(base)?,
              value(&p.result, x, 0, 1)?.checked_sub(base)?, y.checked_sub(base)?))
    };
    for &input in &rows {
        let (a, b, y) = row(input)?;
        if let Some(x) = y.checked_div(a) {
            if let Some(hit) = check(x, 0) {
                return Some(hit);
            }
        }
        if let Some(x) = y.checked_div(b) {
            if let Some(hit) = check(0, x) {
                return Some(hit);
            }
        }
        if n == 2 && (a, b) != (0, 0) {
            for &other in &rows {
                let (c, d, z) = row(other)?;
                let det = a.checked_mul(d)?.checked_sub(c.checked_mul(b)?)?;
                if det != 0 {
                    let u = y.checked_mul(d)?.checked_sub(z.checked_mul(b)?)?.checked_div(det)?;
                    let v = z.checked_mul(a)?.checked_sub(y.checked_mul(c)?)?.checked_div(det)?;
                    return check(u, v);
                }
            }
            break;
        }
        if n == 1 && a != 0 {
            break;
        }
    }
    if n == 1 {
        for k in 0..=9 {
            if let Some(hit) = check(k, 0).or_else(|| check(-k, 0)) {
                return Some(hit);
            }
        }
    }
    None
}
