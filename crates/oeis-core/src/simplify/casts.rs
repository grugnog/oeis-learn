use super::Pass;
use crate::language::Expr;

pub(super) fn expression(p: &Pass, op: &str, a: &[Expr]) -> Option<(&'static str, Expr)> {
    if !p.enabled("cast-round-trip") {
        return None;
    }
    let Expr::Call(inner, args, _) = &a[0] else {
        return None;
    };
    if (op == "to_control" && inner == "to_bigint")
        || (op == "to_bigint" && inner == "to_control" && p.in_control_range(&args[0]))
    {
        return Some(("cast-round-trip", args[0].clone()));
    }
    None
}
