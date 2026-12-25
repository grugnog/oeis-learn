//! Track slot-dependent values at each use, joining branches and loop back edges.
use crate::language::{Expr, Program, Statement};
use std::collections::BTreeSet;

type Tainted = BTreeSet<String>;

fn expression(e: &Expr, locals: &Tainted) -> Result<bool, String> {
    match e {
        Expr::Param(_) => Ok(true),
        Expr::Get(n) => Ok(locals.contains(n)),
        Expr::Call(op, args, _) => {
            let mut dependent = false;
            for (i, arg) in args.iter().enumerate() {
                let from_slot = expression(arg, locals)?;
                if from_slot
                    && (matches!(
                        op.as_str(),
                        "eq" | "lt" | "le" | "to_control" | "control.lt"
                    ) || (op == "select" && i == 0))
                {
                    return Err("unsupported:parameter_control".into());
                }
                dependent |= from_slot;
            }
            Ok(dependent)
        }
        _ => Ok(false),
    }
}

fn control(e: &Expr, locals: &Tainted) -> Result<(), String> {
    if expression(e, locals)? {
        Err("unsupported:parameter_control".into())
    } else {
        Ok(())
    }
}

fn statements(body: &[Statement], locals: &mut Tainted) -> Result<(), String> {
    for s in body {
        match s {
            Statement::Set(n, e) => {
                if expression(e, locals)? {
                    locals.insert(n.clone());
                } else {
                    locals.remove(n);
                }
            }
            Statement::If(e, yes, no) => {
                control(e, locals)?;
                if let Expr::Bool(taken) = e {
                    statements(if *taken { yes } else { no }, locals)?;
                    continue;
                }
                let mut other = locals.clone();
                statements(yes, locals)?;
                statements(no, &mut other)?;
                locals.extend(other);
            }
            Statement::Loop(counter, bound, body) => {
                control(bound, locals)?;
                locals.remove(counter);
                if matches!(bound, Expr::Control(0)) {
                    continue;
                }
                loop {
                    let mut next = locals.clone();
                    statements(body, &mut next)?;
                    let old = locals.len();
                    locals.extend(next);
                    if locals.len() == old {
                        break;
                    }
                }
            }
        }
    }
    Ok(())
}

pub fn validate(p: &Program) -> Result<(), String> {
    let mut locals = Tainted::new();
    statements(&p.body, &mut locals)?;
    expression(&p.result, &locals)?;
    Ok(())
}
