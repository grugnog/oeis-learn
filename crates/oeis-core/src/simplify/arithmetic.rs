use super::Pass;
use crate::language::{expression_source, Expr, Type};

// First-use slot ordinals and compacted local names can change after sorting.
// Compare the shape of slots and the numerical ordinal of locals so a second
// normalization sees the same order.
fn order_key(e: &Expr) -> String {
    match e {
        Expr::Param(p) => format!("(param.get {p:020})"),
        Expr::Get(n) => format!("(get {}{:020})", &n[..2], n[2..].parse::<usize>().unwrap()),
        Expr::Call(op, args, _) => format!(
            "({op} {})",
            args.iter().map(order_key).collect::<Vec<_>>().join(" ")
        ),
        _ => expression_source(e),
    }
}

pub(super) fn expression(p: &Pass, op: &str, a: &[Expr]) -> Option<(&'static str, Expr)> {
    if a.len() != 2 {
        return None;
    }
    let (l, r) = (&a[0], &a[1]);
    if p.enabled("add-zero") {
        if matches!(op, "add" | "sub") && p.integer(r) == Some("0") {
            return Some(("add-zero", l.clone()));
        }
        if op == "add" && p.integer(l) == Some("0") {
            return Some(("add-zero", r.clone()));
        }
    }
    if op == "mul" && p.enabled("multiply") {
        for (value, rest) in [(l, r), (r, l)] {
            match p.integer(value) {
                Some("1") => return Some(("multiply", rest.clone())),
                Some("0") if p.total(rest) => return Some(("multiply", Expr::Int("0".into()))),
                _ => (),
            }
        }
    }
    if op == "sub" && p.enabled("cancel") && p.total(r) {
        if l == r {
            return Some(("cancel", Expr::Int("0".into())));
        }
        if let Expr::Call(sum, terms, _) = l {
            if sum == "add" {
                for i in 0..2 {
                    if &terms[i] == r {
                        return Some(("cancel", terms[1 - i].clone()));
                    }
                }
            }
        }
    }
    if p.enabled("commute")
        && matches!(op, "add" | "mul" | "eq")
        && p.total(l)
        && p.total(r)
        && order_key(l) > order_key(r)
    {
        return Some((
            "commute",
            Expr::Call(
                op.into(),
                vec![r.clone(), l.clone()],
                if op == "eq" { Type::Bool } else { Type::Big },
            ),
        ));
    }
    None
}
