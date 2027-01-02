use super::Pass;
use crate::language::Expr;
use dashu_int::IBig;
use std::cmp::Ordering;

pub(super) fn expression(p: &Pass, op: &str, a: &[Expr]) -> Option<(&'static str, Expr)> {
    if op == "select" && p.enabled("select") {
        if let Expr::Bool(b) = a[0] {
            let keep = if b { 1 } else { 2 };
            if p.total(&a[3 - keep]) {
                return Some(("select", a[keep].clone()));
            }
        }
        if a[1] == a[2] && p.total(&a[0]) && p.total(&a[1]) {
            return Some(("select", a[1].clone()));
        }
    }
    if p.enabled("range-proof")
        && matches!(op, "lt" | "control.lt" | "le" | "eq")
        && a.iter().all(Pass::range_total)
    {
        if let (Some((l, h)), Some((x, y))) =
            (super::casts::interval(&a[0]), super::casts::interval(&a[1]))
        {
            let result = match op {
                "lt" | "control.lt" if h < x || l >= y => Some(h < x),
                "le" if h <= x || l > y => Some(h <= x),
                "eq" if h < x || y < l => Some(false),
                "eq" if l == h && x == y && l == x => Some(true),
                _ => None,
            };
            if let Some(value) = result {
                return Some(("range-proof", Expr::Bool(value)));
            }
        }
    }
    if !p.enabled("compare") || !matches!(op, "eq" | "lt" | "le" | "control.lt") {
        return None;
    }
    let ord = if a[0] == a[1] && p.total(&a[0]) {
        Ordering::Equal
    } else if let [Expr::Control(x), Expr::Control(y)] = a {
        x.cmp(y)
    } else {
        p.integer(&a[0])?
            .parse::<IBig>()
            .ok()?
            .cmp(&p.integer(&a[1])?.parse().ok()?)
    };
    Some((
        "compare",
        Expr::Bool(match op {
            "eq" => ord.is_eq(),
            "le" => ord.is_le(),
            _ => ord.is_lt(),
        }),
    ))
}

// A000012 (979980303f65) loses the last use of a store here. The test
// is evaluated even if both arms are empty. Never apply this to eager select.
pub(super) fn drop_empty(p: &Pass, condition: &Expr) -> bool {
    // Unlike an unchosen arm, the statement condition is always evaluated.
    p.enabled("empty-branch") && p.total(condition)
}

// Unlike select, a statement discards both blocks once each contains no
// observable operation. Its test still demands a separate totality proof.
pub(super) fn drop_empty_in_loop(
    p: &mut Pass,
    condition: &Expr,
    scope: &super::casts::LoopScope,
) -> bool {
    p.enabled("empty-branch") && scope.discard(p, condition)
}
