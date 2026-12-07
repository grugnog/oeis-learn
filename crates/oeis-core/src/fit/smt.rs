use super::{symbolic::{Node, Problem}, Observer, Query};
use dashu_int::IBig;
use z3::{ast::Int, Params, SatResult, Solver, StatisticsValue};

fn resource_count(solver: &Solver) -> Option<u32> {
    match solver.get_statistics().value("rlimit count") {
        Some(StatisticsValue::UInt(n)) => Some(n),
        _ => None,
    }
}

fn has_model(solver: &Solver, work_limit: u32) -> Result<bool, String> {
    let mut params = Params::new();
    params.set_u32("rlimit", work_limit);
    solver.set_params(&params).map_err(|e| e.to_string())?;
    // Z3's work counter is cumulative in the worker's context. A fresh solver
    // gets its own per-check limit even after earlier queries used that much work.
    let before = resource_count(solver);
    match solver.check() {
        SatResult::Sat => Ok(true),
        SatResult::Unsat => Ok(false),
        SatResult::Unknown => {
            let limit_hit = before
                .zip(resource_count(solver))
                .is_some_and(|(a, b)| b.wrapping_sub(a) >= work_limit);
            if limit_hit
                || solver.get_reason_unknown().as_deref() == Some("max. resource limit exceeded")
            {
                Err("smt_work_limit".into())
            } else {
                Err("indeterminate".into())
            }
        }
    }
}

/// Runs inside a replaceable solver process. An unknown result has no assignment.
pub fn search(p: &Problem, work_limit: u32, mut observe: Option<&mut Observer<'_>>) -> Result<Option<Vec<IBig>>, String> {
    if p.affine_rows.is_none() && super::residues::proves_inconsistent(p) {
        return Ok(None);
    }
    let vars: Vec<_> = (0..p.parameters)
        .map(|i| Int::new_const(format!("p{i}")))
        .collect();
    let solver = Solver::new();
    let mut exprs: Vec<Int> = Vec::with_capacity(p.nodes.len());
    for node in &p.nodes {
        let value = match node {
            Node::Constant(n) => n.to_string().parse().map_err(|_| "invalid numeral")?,
            Node::Parameter(i) => vars[*i].clone(),
            Node::Add(a, b) => &exprs[*a] + &exprs[*b],
            Node::Sub(a, b) => &exprs[*a] - &exprs[*b],
            Node::Mul(a, b) => &exprs[*a] * &exprs[*b],
        };
        exprs.push(value);
    }
    if let Some(rows) = &p.affine_rows {
        for row in rows {
            let mut sum = Int::from_i64(0);
            for (coefficient, var) in row.iter().zip(&vars) {
                let c = coefficient
                    .to_string()
                    .parse::<Int>()
                    .map_err(|_| "invalid numeral")?;
                sum = sum + c * var;
            }
            let rhs = row[p.parameters]
                .to_string()
                .parse::<Int>()
                .map_err(|_| "invalid target")?;
            solver.assert(sum.eq(rhs));
        }
    } else {
        for (&output, target) in p.outputs.iter().zip(&p.expected) {
            let expected = target
                .to_string()
                .parse::<Int>()
                .map_err(|_| "invalid target")?;
            solver.assert(exprs[output].eq(expected));
        }
    }
    if let Some(report) = &mut observe {
        report("query_ready", Some(Query {
            smt2: solver.to_string(),
            variables: (0..p.parameters).map(|i| format!("p{i}")).collect(),
            rlimit: work_limit,
        }));
        report("solver_check", None);
    }
    if !has_model(&solver, work_limit)? {
        return Ok(None);
    }
    if let Some(report) = observe {
        report("result_extraction", None);
    }
    extract(&solver, &vars).map(Some)
}

pub fn replay(query: &str, variables: &[String], work_limit: u32) -> Result<Option<Vec<IBig>>, String> {
    let solver = Solver::new();
    solver.load_smtlib2(query).map_err(|e| e.to_string())?;
    if !has_model(&solver, work_limit)? {
        return Ok(None);
    }
    let vars: Vec<_> = variables.iter().map(|v| Int::new_const(v.as_str())).collect();
    extract(&solver, &vars).map(Some)
}

fn extract(solver: &Solver, vars: &[Int]) -> Result<Vec<IBig>, String> {
    let model = solver.get_model().ok_or("missing model")?;
    vars.iter()
        .map(|v| {
            let s = model.eval(v, true).ok_or("missing assignment")?.to_string();
            let decimal = match s.strip_prefix("(- ").and_then(|x| x.strip_suffix(')')) {
                Some(n) => format!("-{n}"),
                None => s,
            };
            decimal.parse().map_err(|_| "invalid assignment".into())
        })
        .collect()
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_check_can_exhaust_its_work_and_the_next_one_can_solve() {
        let x = Int::new_const("x");
        let solver = Solver::new();
        solver.assert((&x * &x).eq(Int::from_i64(81)));
        assert_eq!(has_model(&solver, 1), Err("smt_work_limit".into()));
        let next = Solver::new();
        next.assert((&x * &x).eq(Int::from_i64(81)));
        assert_eq!(has_model(&next, super::super::CHECK_WORK_LIMIT), Ok(true));
    }
}
