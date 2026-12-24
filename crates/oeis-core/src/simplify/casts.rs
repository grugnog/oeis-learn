use super::Pass;
use crate::language::Expr;

pub(super) fn expression(p: &Pass, op: &str, a: &[Expr]) -> Option<(&'static str, Expr)> {
    if p.enabled("control-small") {
        match (op, &a[0]) {
            ("increment", Expr::Control(0)) => return Some(("control-small", Expr::Control(1))),
            ("to_control", Expr::Int(s)) if s == "0" || s == "1" => {
                return Some(("control-small", Expr::Control(u32::from(s == "1"))));
            }
            _ => {}
        }
    }
    // Only 0 and 1 are legal integer writer literals. Loading a constant is
    // charged at initialization even when control never reaches this expression.
    if op == "to_bigint" {
        if let [Expr::Control(n @ (0 | 1))] = a {
            for rule in ["control-literal", "literal-neutral"] {
                if p.enabled(rule) {
                    return Some((rule, Expr::Int(n.to_string())));
                }
            }
        }
    }
    if p.enabled("bound-conversion") && op == "to_bigint" {
        if let Expr::Call(inner, args, _) = &a[0] {
            if inner == "to_control"
                && proven_range(p, &args[0]).is_some_and(|(lo, hi)| lo >= 0 && hi <= MAX)
            {
                return Some(("bound-conversion", args[0].clone()));
            }
        }
    }
    if p.enabled("range-proof") && op == "to_bigint" {
        if let Expr::Call(inner, args, _) = &a[0] {
            if inner == "to_control"
                && Pass::range_total(&args[0])
                && interval(&args[0]).is_some_and(|(lo, hi)| lo >= 0 && hi <= MAX)
            {
                return Some(("range-proof", args[0].clone()));
            }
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

// Independent interval analysis inspired by Binaryen Precompute (Apache-2.0).
// Source and attribution in THIRD_PARTY_NOTICES.md. These are conditional
// bounds on successful results. Callers separately prove total evaluation.
// Keep both endpoints in [-MAX,MAX] so even a product fits in i64.
pub(super) const MAX: i64 = i32::MAX as i64;

pub(super) fn interval(e: &Expr) -> Option<(i64, i64)> {
    let (lo, hi) = match e {
        Expr::Control(n) => (i64::from(*n), i64::from(*n)),
        Expr::Int(s) => {
            let n = s.parse().ok()?;
            (n, n)
        }
        // The parser canonicalizes the typed name before normalization.
        Expr::Get(n) if n.starts_with("$c") => (0, MAX),
        Expr::Call(op, a, _) => match op.as_str() {
            "to_control" | "to_bigint" => interval(&a[0]).unwrap_or((0, MAX)),
            "increment" => {
                let (l, h) = interval(&a[0])?;
                (l + 1, h + 1)
            }
            "select" => {
                let (l, h) = interval(&a[1])?;
                let (x, y) = interval(&a[2])?;
                (l.min(x), h.max(y))
            }
            "add" | "sub" | "mul" => {
                let (l, h) = interval(&a[0])?;
                let (x, y) = interval(&a[1])?;
                match op.as_str() {
                    "add" => (l + x, h + y),
                    "sub" => (l - y, h - x),
                    _ => {
                        let products = [l * x, l * y, h * x, h * y];
                        (*products.iter().min()?, *products.iter().max()?)
                    }
                }
            }
            _ => return None,
        },
        _ => return None,
    };
    (lo >= -MAX && hi <= MAX).then_some((lo, hi))
}

// The writer has exactly two integer terminals. Lowering allocates one entry
// per occurrence, including in unexecuted arms. Count complete tokens in
// canonical sources and charge each original parameter separately, even
// when a binding currently happens to be zero or one.
pub(super) fn neutral_loads(before: &str, after: &str, slots: &[usize]) -> bool {
    ["(int 0)", "(int 1)"]
        .iter()
        .all(|&token| after.matches(token).count() <= before.matches(token).count())
        && slots.iter().enumerate().all(|(new, old)| {
            after.matches(&format!("(param.get p{new})")).count()
                <= before.matches(&format!("(param.get p{old})")).count()
        })
}

/// Unlike the v5 conditional interval, every intermediate conversion must
/// already be safe, including both eager arms. In particular a nonnegative
/// result alone cannot certify abs(index) at either signed control boundary.
fn proven_range(pass: &Pass, e: &Expr) -> Option<(i64, i64)> {
    if let Some(s) = pass.integer(e) {
        let v = s.parse::<i64>().ok()?;
        return (-MAX..=MAX).contains(&v).then_some((v, v));
    }
    let Expr::Call(op, a, _) = e else {
        return interval(e);
    };
    let bounds = |e: &Expr| proven_range(pass, e);
    let (lo, hi) = match op.as_str() {
        "to_control" | "to_bigint" => {
            let (l, h) = bounds(&a[0])?;
            if l < 0 {
                return None;
            }
            (l, h)
        }
        "increment" => {
            let (l, h) = bounds(&a[0])?;
            (l + 1, h + 1)
        }
        "select" => {
            let (l, h) = bounds(&a[1])?;
            let (x, y) = bounds(&a[2])?;
            if let (Expr::Call(test, cmp, _), Expr::Call(neg, args, _)) = (&a[0], &a[1]) {
                if matches!(test.as_str(), "lt" | "le")
                    && neg == "sub"
                    && cmp[0] == a[2]
                    && args[1] == a[2]
                    && pass.integer(&cmp[1]) == Some("0")
                    && pass.integer(&args[0]) == Some("0")
                {
                    return Some((0, h.max(y)));
                }
            }
            if !pass.total(&a[0]) {
                return None;
            }
            (l.min(x), h.max(y))
        }
        "add" | "sub" | "mul" => {
            let (l, h) = bounds(&a[0])?;
            let (x, y) = bounds(&a[1])?;
            match op.as_str() {
                "add" => (l + x, h + y),
                "sub" => (l - y, h - x),
                _ => {
                    let products = [l * x, l * y, h * x, h * y];
                    (*products.iter().min()?, *products.iter().max()?)
                }
            }
        }
        _ => return None,
    };
    (lo >= -MAX && hi <= MAX).then_some((lo, hi))
}
