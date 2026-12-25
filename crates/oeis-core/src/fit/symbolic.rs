//! Keep affine rows directly. Materialize a bounded DAG only for nonlinear output.
use super::dependence;
use crate::{
    catalog::Terms,
    language::{Expr, Program, Statement, Type},
};
use dashu_base::BitTest;
use dashu_int::IBig;
use std::collections::BTreeMap;
#[derive(Clone, Debug)]
pub enum Node {
    Constant(IBig),
    Parameter(usize),
    Add(usize, usize),
    Sub(usize, usize),
    Mul(usize, usize),
}
#[derive(Clone, Debug)]
struct Big {
    id: usize,
    affine: Option<Vec<IBig>>,
    dependent: bool,
}
#[derive(Clone, Debug)]
enum Value {
    Big(Big),
    Control(u32),
    Bool(bool),
}
#[derive(Debug)]
pub struct Problem {
    pub nodes: Vec<Node>,
    pub outputs: Vec<usize>,
    pub expected: Vec<IBig>,
    pub affine_rows: Option<Vec<Vec<IBig>>>,
    pub parameters: usize,
}
struct Builder {
    problem: Problem,
    env: BTreeMap<String, Value>,
    index: IBig,
    build_dag: bool,
    iterations_left: usize,
}
impl Builder {
    fn node(
        &mut self,
        node: Node,
        affine: Option<Vec<IBig>>,
        dependent: bool,
    ) -> Result<Big, String> {
        if self.build_dag && self.problem.nodes.len() >= 100_000 {
            return Err("symbolic_node_limit".into());
        }
        if affine
            .as_ref()
            .is_some_and(|xs| xs.iter().any(|x| x.bit_len() > 1_048_576))
        {
            return Err("symbolic_integer_limit".into());
        }
        let id = self.problem.nodes.len();
        if self.build_dag {
            self.problem.nodes.push(node);
        }
        Ok(Big {
            id,
            affine,
            dependent,
        })
    }
    fn constant(&mut self, n: IBig) -> Result<Big, String> {
        let mut a = vec![IBig::ZERO; self.problem.parameters + 1];
        a[0] = n.clone();
        self.node(Node::Constant(n), Some(a), false)
    }
    fn concrete(&self, b: &Big) -> Result<IBig, String> {
        if b.dependent {
            return Err("unsupported:parameter_control".into());
        }
        b.affine
            .as_ref()
            .map(|a| a[0].clone())
            .ok_or("unsupported:parameter_control".into())
    }
    fn expression(&mut self, e: &Expr) -> Result<Value, String> {
        Ok(match e {
            Expr::Index => Value::Big(self.constant(self.index.clone())?),
            Expr::Int(n) => {
                Value::Big(self.constant(n.parse::<IBig>().map_err(|_| "invalid integer")?)?)
            }
            Expr::Param(p) => {
                let mut a = vec![IBig::ZERO; self.problem.parameters + 1];
                a[*p as usize + 1] = IBig::ONE;
                Value::Big(self.node(Node::Parameter(*p), Some(a), true)?)
            }
            Expr::Control(n) => Value::Control(*n),
            Expr::Bool(b) => Value::Bool(*b),
            Expr::Get(n) => self.env[n].clone(),
            Expr::Call(op, args, _) => {
                let xs = args
                    .iter()
                    .map(|a| self.expression(a))
                    .collect::<Result<Vec<_>, _>>()?;
                match (op.as_str(), xs.as_slice()) {
                    ("add" | "sub" | "mul", [Value::Big(a), Value::Big(b)]) => {
                        let affine: Option<Vec<IBig>> = match (&a.affine, &b.affine) {
                            (Some(x), Some(y)) => match op.as_str() {
                                "add" => Some(x.iter().zip(y).map(|(a, b)| a + b).collect()),
                                "sub" => Some(x.iter().zip(y).map(|(a, b)| a - b).collect()),
                                "mul" if !a.dependent => {
                                    Some(y.iter().map(|v| v * &x[0]).collect())
                                }
                                "mul" if !b.dependent => {
                                    Some(x.iter().map(|v| v * &y[0]).collect())
                                }
                                _ => None,
                            },
                            _ => None,
                        };
                        if !a.dependent
                            && !b.dependent
                            && affine.as_ref().is_some_and(|v| v[0].bit_len() > 1_048_576)
                        {
                            return Err("integer_limit".into());
                        }
                        let node = match op.as_str() {
                            "add" => Node::Add(a.id, b.id),
                            "sub" => Node::Sub(a.id, b.id),
                            _ => Node::Mul(a.id, b.id),
                        };
                        Value::Big(self.node(node, affine, a.dependent || b.dependent)?)
                    }
                    ("eq" | "lt" | "le", [Value::Big(a), Value::Big(b)]) => {
                        let a = self.concrete(a)?;
                        let b = self.concrete(b)?;
                        Value::Bool(match op.as_str() {
                            "eq" => a == b,
                            "lt" => a < b,
                            _ => a <= b,
                        })
                    }
                    ("to_control", [Value::Big(a)]) => {
                        let n = self
                            .concrete(a)?
                            .to_string()
                            .parse::<u32>()
                            .map_err(|_| "control_range")?;
                        if n > i32::MAX as u32 {
                            return Err("control_range".into());
                        }
                        Value::Control(n)
                    }
                    ("to_bigint", [Value::Control(n)]) => {
                        Value::Big(self.constant(IBig::from(*n))?)
                    }
                    ("increment", [Value::Control(n)]) if *n < i32::MAX as u32 => {
                        Value::Control(n + 1)
                    }
                    ("control.lt", [Value::Control(a), Value::Control(b)]) => Value::Bool(a < b),
                    ("select", [Value::Bool(cond), a, b]) => {
                        if *cond {
                            a.clone()
                        } else {
                            b.clone()
                        }
                    }
                    _ => return Err("control_range".into()),
                }
            }
        })
    }
    fn statements(&mut self, body: &[Statement]) -> Result<(), String> {
        for s in body {
            match s {
                Statement::Set(n, e) => {
                    let v = self.expression(e)?;
                    self.env.insert(n.clone(), v);
                }
                Statement::If(e, a, b) => {
                    let Value::Bool(cond) = self.expression(e)? else {
                        return Err("invalid_source".into());
                    };
                    self.statements(if cond { a } else { b })?;
                }
                Statement::Loop(n, e, body) => {
                    let Value::Control(count) = self.expression(e)? else {
                        return Err("invalid_source".into());
                    };
                    self.iterations_left = self
                        .iterations_left
                        .checked_sub(count as usize)
                        .ok_or("symbolic_iteration_limit")?;
                    for i in 0..count {
                        self.env.insert(n.clone(), Value::Control(i));
                        self.statements(body)?;
                    }
                    self.env.insert(n.clone(), Value::Control(count));
                }
            }
        }
        Ok(())
    }
}
impl Problem {
    pub fn build(p: &Program, terms: &Terms) -> Result<Self, String> {
        dependence::validate(p)?;
        if terms.is_empty() || terms.len() > 20 {
            return Err("invalid visible prompt".into());
        }
        let exact = terms
            .iter()
            .map(|(n, _)| n.parse::<IBig>().map_err(|_| "invalid index"))
            .collect::<Result<Vec<_>, _>>()?;
        if !exact.windows(2).all(|w| w[0] < w[1]) {
            return Err("unordered visible indices".into());
        }
        let expected = terms
            .iter()
            .map(|(_, n)| n.parse::<IBig>().map_err(|_| "invalid value"))
            .collect::<Result<Vec<_>, _>>()?;
        let affine = Self::evaluate(p, &exact, &expected, false)?;
        if affine.affine_rows.is_some() {
            return Ok(affine);
        }
        Self::evaluate(p, &exact, &expected, true)
    }

    fn evaluate(
        p: &Program,
        exact: &[IBig],
        expected: &[IBig],
        build_dag: bool,
    ) -> Result<Self, String> {
        let mut b = Builder {
            problem: Self {
                nodes: vec![],
                outputs: vec![],
                expected: expected.to_vec(),
                affine_rows: Some(vec![]),
                parameters: p.parameters.len(),
            },
            env: BTreeMap::new(),
            index: IBig::ZERO,
            build_dag,
            iterations_left: 0,
        };
        for (i, index) in exact.iter().enumerate() {
            // Bound work for huge or nested loops, including bodies with no bigint nodes.
            b.iterations_left = 1_000_000;
            b.env.clear();
            b.index = index.clone();
            for (n, t) in &p.locals {
                let v = match t {
                    Type::Big => Value::Big(b.constant(IBig::ZERO)?),
                    Type::Control => Value::Control(0),
                    Type::Bool => Value::Bool(false),
                };
                b.env.insert(n.clone(), v);
            }
            b.statements(&p.body)?;
            let Value::Big(out) = b.expression(&p.result)? else {
                return Err("invalid_source".into());
            };
            b.problem.outputs.push(out.id);
            match (b.problem.affine_rows.as_mut(), out.affine) {
                (Some(rows), Some(a)) => {
                    let mut row = a[1..].to_vec();
                    row.push(&b.problem.expected[i] - &a[0]);
                    rows.push(row);
                }
                _ if !build_dag => {
                    b.problem.affine_rows = None;
                    break;
                }
                _ => b.problem.affine_rows = None,
            }
        }
        Ok(b.problem)
    }
}
