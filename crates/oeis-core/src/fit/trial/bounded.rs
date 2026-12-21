//! Exact small integer polynomials in at most two slots. A miss (None)
//! always defers, including ambiguous roots and exhausted size limits.
use crate::{
    catalog::Terms,
    language::{Expr, Program},
};
use dashu_int::IBig;

const LIMIT: i128 = 1 << 27;
// Coefficients of 1, x, y, xx, xy and yy. Each expression node stays
// below LIMIT in absolute value, so products fit comfortably in i128.
type Row = [i128; 6];

fn number(s: &str) -> Option<i128> {
    if s.len() > 10 {
        return None;
    }
    let n: i128 = s.parse().ok()?;
    (n.abs() < LIMIT).then_some(n)
}

fn multiply(a: Row, b: Row) -> Option<Row> {
    let quadratic = |row: Row| row[3..].iter().any(|&x| x != 0);
    let variable = |row: Row| row[1..].iter().any(|&x| x != 0);
    if (quadratic(a) && variable(b)) || (quadratic(b) && variable(a)) {
        return None;
    }
    let mut row = std::array::from_fn(|i| a[i] * b[0] + a[0] * b[i]);
    row[0] = a[0] * b[0];
    row[3] += a[1] * b[1];
    row[4] += a[1] * b[2] + a[2] * b[1];
    row[5] += a[2] * b[2];
    Some(row)
}

fn polynomial(expr: &Expr, index: i128, left: &mut usize) -> Option<Row> {
    *left = left.checked_sub(1)?;
    let row = match expr {
        Expr::Index => [index, 0, 0, 0, 0, 0],
        Expr::Int(n) => [number(n)?, 0, 0, 0, 0, 0],
        Expr::Param(0) => [0, 1, 0, 0, 0, 0],
        Expr::Param(1) => [0, 0, 1, 0, 0, 0],
        Expr::Call(op, args, _) if args.len() == 2 => {
            let a = polynomial(&args[0], index, left)?;
            let b = polynomial(&args[1], index, left)?;
            match op.as_str() {
                "add" => std::array::from_fn(|i| a[i] + b[i]),
                "sub" => std::array::from_fn(|i| a[i] - b[i]),
                "mul" => multiply(a, b)?,
                _ => return None,
            }
        }
        _ => return None,
    };
    row.iter().all(|n| n.abs() < LIMIT).then_some(row)
}

fn integer_roots(a: i128, b: i128, c: i128) -> Vec<i128> {
    if a == 0 {
        return if c % b == 0 { vec![-c / b] } else { vec![] };
    }
    let d = b * b - 4 * a * c;
    let Some(s) = d.checked_isqrt() else {
        return vec![];
    };
    if s * s != d {
        return vec![];
    }
    let mut roots = Vec::new();
    for n in [-b - s, -b + s] {
        if n % (2 * a) == 0 && !roots.contains(&(n / (2 * a))) {
            roots.push(n / (2 * a));
        }
    }
    roots
}

enum Decision {
    Unique(Vec<IBig>),
    Impossible,
}

fn decide(p: &Program, terms: &Terms) -> Option<Decision> {
    let slots = p.parameters.len();
    if !(1..=2).contains(&slots)
        || !p.body.is_empty()
        || p.source.len() > 4096
        || !(1..=20).contains(&terms.len())
    {
        return None;
    }
    let mut rows = Vec::with_capacity(terms.len());
    let mut last = i128::MIN;
    for (index, target) in terms {
        let i = number(index)?;
        if i <= last {
            return None;
        }
        last = i;
        let mut row = polynomial(&p.result, i, &mut 63)?;
        row[0] -= number(target)?;
        rows.push(row);
    }

    // Identical variable parts with different constants cannot both vanish.
    // This proof also works on products where elimination below is unavailable.
    for (i, a) in rows.iter().enumerate() {
        if (a[0] != 0 && a[1..].iter().all(|&n| n == 0))
            || rows[..i].iter().any(|b| a[1..] == b[1..] && a[0] != b[0])
        {
            return Some(Decision::Impossible);
        }
    }

    // Require y to be linear. If needed, exchange the two slots first.
    if rows.iter().any(|r| r[4] != 0) {
        return None;
    }
    let swap = rows.iter().any(|r| r[5] != 0);
    if swap {
        for row in &mut rows {
            row.swap(1, 2);
            row.swap(3, 5);
            if row[5] != 0 {
                return None;
            }
        }
    }
    let pivot = if slots == 2 {
        Some(*rows.iter().find(|r| r[2] != 0)?)
    } else {
        None
    };
    // Eliminate y without division. Each resulting coefficient is below
    // 2^56, including the adjusted constant, so the discriminant fits i128.
    let (a, b, c) = rows.iter().find_map(|row| {
        let eliminate = |j: usize| match pivot {
            None => row[j],
            Some(t) => row[j] * t[2] - t[j] * row[2],
        };
        let (a, b, c) = (eliminate(3), eliminate(1), eliminate(0));
        (a != 0 || b != 0).then_some((a, b, c))
    })?;

    let mut decision = Decision::Impossible;
    for x in integer_roots(a, b, c) {
        // Losing even one root here would invalidate a uniqueness claim.
        if x.abs() >= LIMIT {
            return None;
        }
        let value = |row: &Row| (row[3] * x + row[1]) * x + row[0];
        let mut assignment = vec![IBig::from(x)];
        let mut y = 0;
        if let Some(t) = pivot {
            let n = -value(&t);
            if n % t[2] != 0 {
                continue;
            }
            y = n / t[2];
            if y.abs() >= LIMIT {
                return None;
            }
            assignment.push(IBig::from(y));
            if swap {
                assignment.reverse();
            }
        }
        if rows.iter().all(|r| value(r) + r[2] * y == 0) {
            if matches!(decision, Decision::Unique(_)) {
                return None;
            }
            decision = Decision::Unique(assignment);
        }
    }
    Some(decision)
}

pub(super) fn solve(p: &Program, terms: &Terms) -> Result<Vec<IBig>, String> {
    match decide(p, terms) {
        Some(Decision::Unique(values)) => Ok(values),
        Some(Decision::Impossible) => Err("inconsistent".into()),
        None => Err("needs_solver".into()),
    }
}
