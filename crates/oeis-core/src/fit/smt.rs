use super::symbolic::{Node, Problem};
use dashu_int::IBig;
use z3::{ast::Int, SatResult, Solver};

/// Runs inside a replaceable solver process. An unknown result has no assignment.
pub fn search(p: &Problem) -> Result<Option<Vec<IBig>>, String> {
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
                let c = coefficient.to_string().parse::<Int>().map_err(|_| "invalid numeral")?;
                sum = sum + c * var;
            }
            let rhs = row[p.parameters].to_string().parse::<Int>().map_err(|_| "invalid target")?;
            solver.assert(sum.eq(rhs));
        }
    } else {
        for (&output, target) in p.outputs.iter().zip(&p.expected) {
            let expected = target.to_string().parse::<Int>().map_err(|_| "invalid target")?;
            solver.assert(exprs[output].eq(expected));
        }
    }
    match solver.check() {
        SatResult::Unsat => Ok(None),
        SatResult::Unknown => Err("indeterminate".into()),
        SatResult::Sat => {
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
                .collect::<Result<Vec<_>, _>>()
                .map(Some)
        }
    }
}
