pub mod affine;
mod dependence;
mod residues;
mod smt;
pub(crate) mod substitute;
mod symbolic;
use crate::{catalog::Terms, language::Program};
use affine::Solution;
use serde::Serialize;
use symbolic::Problem;

#[derive(Serialize)]
pub struct FitResult {
    pub structure: String,
    pub assignment: Vec<String>,
    pub outcome: String,
    pub ground: Option<String>,
}
pub fn fit(p: &Program, terms: &Terms, allow_smt: bool) -> FitResult {
    let mut f = FitResult {
        structure: p.source.clone(),
        assignment: vec![],
        outcome: "fitted".into(),
        ground: None,
    };
    if p.parameters.is_empty() {
        f.ground = Some(p.source.clone());
        return f;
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
            Solution::RankDeficient => smt::search(&problem)?.ok_or("inconsistent")?,
        };
        f.ground = Some(substitute::substitute(p, &values)?);
        f.assignment = values.iter().map(ToString::to_string).collect();
        Ok::<(), String>(())
    })();
    if let Err(e) = result {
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
    f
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
