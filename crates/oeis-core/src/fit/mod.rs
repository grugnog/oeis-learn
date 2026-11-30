pub mod affine;
mod dependence;
mod smt;
mod substitute;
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
            "inconsistent" => "inconsistent",
            "needs_solver" => "needs_solver",
            _ => "indeterminate",
        }
        .into();
    }
    f
}
