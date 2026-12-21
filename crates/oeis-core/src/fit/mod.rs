pub mod affine;
pub(crate) mod dependence;
mod residues;
mod smt;
pub(crate) mod substitute;
mod symbolic;
#[cfg(all(feature = "cache-trial", feature = "pyo3"))]
pub(crate) mod trial;
use crate::{catalog::Terms, language::Program};
use affine::Solution;
use dashu_int::IBig;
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
    complete(p, || {
        solve(p, terms, allow_smt, |problem| {
            smt::search(&problem, work_limit, || {})
        })
    })
}

// Keep the same construction, elimination and rejection policy for every integer
// engine. Exporting an affine problem before elimination would inflate the cohort.
fn solve(
    p: &Program,
    terms: &Terms,
    allow_smt: bool,
    engine: impl FnOnce(Problem) -> Result<Option<Vec<IBig>>, String>,
) -> Result<Vec<IBig>, String> {
    let problem = Problem::build(p, terms)?;
    let affine = match &problem.affine_rows {
        Some(rows) => affine::solve(rows, problem.parameters)?,
        None => Solution::RankDeficient,
    };
    match affine {
        Solution::Unique(v) => Ok(v),
        Solution::NonIntegral | Solution::Inconsistent => Err("inconsistent".into()),
        Solution::RankDeficient if !allow_smt => Err("needs_solver".into()),
        Solution::RankDeficient => {
            if problem.affine_rows.is_none() && residues::proves_inconsistent(&problem) {
                return Err("inconsistent".into());
            }
            engine(problem)?.ok_or_else(|| "inconsistent".into())
        }
    }
}

fn complete(
    p: &Program,
    fit_values: impl FnOnce() -> Result<Vec<IBig>, String>,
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
        let values = fit_values()?;
        f.ground = Some(substitute::substitute(p, &values)?);
        f.assignment = values.iter().map(ToString::to_string).collect();
        Ok::<(), String>(())
    })();
    if let Err(e) = &result {
        f.outcome = match e.as_str() {
            "unsupported:parameter_control" => "unsupported",
            "symbolic_node_limit"
            | "symbolic_integer_limit"
            | "symbolic_iteration_limit"
            | "integer_limit"
            | "smt_work_limit" => "resource_exhausted",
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
