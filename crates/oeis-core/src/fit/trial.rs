//! Isolated, uncached replay. The caller supplies only selected visible terms.
//! No selector or mutable per-thread state is added to worker fitting.
mod bounded;

use super::{
    complete, fast_path, smt, solve,
    symbolic::{Node, Problem},
    FitResult, CHECK_WORK_LIMIT,
};
use crate::{catalog::Terms, language::parse};
use serde::{Serialize, Serializer};

#[derive(Serialize)]
pub(crate) struct Trial {
    #[serde(flatten)]
    result: FitResult,
    engine_calls: u32,
    problem: Option<Export>,
}

// Preserve DAG references and exact signed decimals. In the affine case the
// final column is the right-hand side, and no DAG needs to be evaluated.
#[derive(Serialize)]
struct Export {
    parameters: usize,
    affine_rows: Option<Vec<Vec<String>>>,
    nodes: Vec<Operation>,
    outputs: Vec<usize>,
    expected: Vec<String>,
}

struct Operation(Node);
impl Serialize for Operation {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        match &self.0 {
            Node::Constant(n) => ("constant", n.to_string()).serialize(serializer),
            Node::Parameter(i) => ("parameter", i).serialize(serializer),
            Node::Add(a, b) => ("add", a, b).serialize(serializer),
            Node::Sub(a, b) => ("sub", a, b).serialize(serializer),
            Node::Mul(a, b) => ("mul", a, b).serialize(serializer),
        }
    }
}

impl From<Problem> for Export {
    fn from(p: Problem) -> Self {
        let affine_rows = p.affine_rows.map(|rows| {
            rows.iter()
                .map(|row| row.iter().map(ToString::to_string).collect())
                .collect()
        });
        Self {
            parameters: p.parameters,
            outputs: if affine_rows.is_none() {
                p.outputs
            } else {
                vec![]
            },
            affine_rows,
            nodes: p.nodes.into_iter().map(Operation).collect(),
            expected: p.expected.iter().map(ToString::to_string).collect(),
        }
    }
}

pub(crate) fn run(source: &str, terms: &Terms, mode: &str) -> Result<Trial, String> {
    if !matches!(mode, "fast" | "bounded" | "z3" | "presolve" | "problem") {
        return Err("unknown trial fitter".into());
    }
    let mut engine_calls = 0;
    let mut problem = None;
    let result = match parse(source, true) {
        Err(_) => FitResult {
            structure: source.into(),
            assignment: vec![],
            ground: None,
            outcome: "invalid_source".into(),
        },
        Ok(p) => {
            complete(&p, || match mode {
                "fast" if !fast_path(&p) => Err("needs_solver".into()),
                "bounded" => bounded::solve(&p, terms),
                _ => solve(&p, terms, mode != "fast", |integer| {
                    if mode == "z3" {
                        return smt::search(&integer, CHECK_WORK_LIMIT, || engine_calls += 1);
                    }
                    // Measure presolve alone without paying for a DAG transfer.
                    if mode == "problem" {
                        problem = Some(integer.into());
                    }
                    Err("needs_solver".into())
                }),
            })
            .0
        }
    };
    Ok(Trial {
        result,
        engine_calls,
        problem,
    })
}
