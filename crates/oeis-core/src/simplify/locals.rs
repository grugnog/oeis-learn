use super::Pass;
use crate::language::{Expr, Statement};
use std::collections::BTreeSet;
type Names = BTreeSet<String>;

pub(super) fn reads(e: &Expr, out: &mut Names) {
    match e {
        Expr::Get(n) => {
            out.insert(n.clone());
        }
        Expr::Call(_, a, _) => {
            for e in a {
                reads(e, out);
            }
        }
        _ => (),
    }
}
pub(super) fn mentions(body: &[Statement], out: &mut Names) {
    for stmt in body {
        match stmt {
            Statement::Set(n, e) => {
                out.insert(n.clone());
                reads(e, out);
            }
            Statement::Loop(n, e, b) => {
                out.insert(n.clone());
                reads(e, out);
                mentions(b, out);
            }
            Statement::If(e, a, b) => {
                reads(e, out);
                mentions(a, out);
                mentions(b, out);
            }
        }
    }
}

pub(super) fn has_loop(body: &[Statement]) -> bool {
    body.iter().any(|stmt| match stmt {
        Statement::Loop(..) => true,
        Statement::If(_, a, b) => has_loop(a) || has_loop(b),
        Statement::Set(..) => false,
    })
}

fn loop_reads(body: &[Statement], out: &mut Names) {
    for stmt in body {
        match stmt {
            Statement::Set(_, e) => reads(e, out),
            Statement::Loop(_, e, b) => {
                reads(e, out);
                loop_reads(b, out);
            }
            Statement::If(e, a, b) => {
                reads(e, out);
                loop_reads(a, out);
                loop_reads(b, out);
            }
        }
    }
}

pub(super) fn prune(body: &mut Vec<Statement>, live: &mut Names, pass: &mut Pass) {
    let mut kept = Vec::new();
    for mut stmt in std::mem::take(body).into_iter().rev() {
        match &mut stmt {
            Statement::Set(n, e) => {
                if pass.enabled("identity-store") && matches!(e,Expr::Get(x) if x==n) {
                    pass.record("identity-store");
                    continue;
                }
                if !live.remove(n) && pass.enabled("dead-store") && pass.total(e) {
                    pass.record("dead-store");
                    continue;
                }
                reads(e, live);
            }
            Statement::If(e, a, b) => {
                let mut other = live.clone();
                prune(a, live, pass);
                prune(b, &mut other, pass);
                live.extend(other);
                reads(e, live);
            }
            Statement::Loop(n, e, b) => {
                // Include reads on the next iteration and the zero-iteration exit.
                let mut carried = live.clone();
                // Any local read in the body can be a loop-carried input.
                // Collecting those reads once avoids recursively replaying nested loops.
                loop_reads(b, &mut carried);
                prune(b, &mut carried, pass);
                if pass.enabled("dead-loop")
                    && !live.contains(n)
                    && pass.total(e)
                    && (b.is_empty() || matches!(e, Expr::Control(0)))
                {
                    pass.record("dead-loop");
                    continue;
                }
                live.extend(carried);
                live.remove(n);
                reads(e, live);
            }
        }
        kept.push(stmt);
    }
    kept.reverse();
    *body = kept;
}
