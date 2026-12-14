use super::Pass;
use crate::language::Expr;

pub(super) fn expression(p: &Pass, op: &str, a: &[Expr]) -> Option<(&'static str, Expr)> {
    // Only 0 and 1 are legal integer writer literals. Loading a constant is
    // charged at initialization even when control never reaches this expression.
    if op == "to_bigint" && p.enabled("control-literal") {
        if let [Expr::Control(n @ (0 | 1))] = a {
            return Some(("control-literal", Expr::Int(n.to_string())));
        }
    }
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
