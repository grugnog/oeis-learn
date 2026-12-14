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

#[derive(Serialize)]
pub struct Query {
    pub smt2: String,
    pub variables: Vec<String>,
    pub rlimit: u32,
}

pub type Observer<'a> = dyn FnMut(&str, Option<Query>) + 'a;

pub fn fit(p: &Program, terms: &Terms, allow_smt: bool) -> FitResult {
    fit_observed(p, terms, allow_smt, CHECK_WORK_LIMIT, None).0
}

pub fn fit_observed(
    p: &Program,
    terms: &Terms,
    allow_smt: bool,
    work_limit: u32,
    mut observe: Option<&mut Observer<'_>>,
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
            Solution::RankDeficient => smt::search(&problem, work_limit, observe.as_deref_mut())?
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

pub fn replay_query(query: &str, variables: &[String], work_limit: u32) -> Result<Option<Vec<String>>, String> {
    smt::replay(query, variables, work_limit)
        .map(|values| values.map(|xs| xs.iter().map(ToString::to_string).collect()))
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
