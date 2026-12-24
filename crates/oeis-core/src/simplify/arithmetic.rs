use super::Pass;
use crate::language::{expression_source, Expr, Program, Statement, Type};

fn interchangeable(pass: &Pass, op: &str, args: &[Expr]) -> bool {
    // A000004: repeated bigint operations can have asymmetric fuel costs.
    !pass.has_loop && matches!(op, "add" | "mul" | "eq") && args.iter().all(|a| pass.total(a))
}

// A slot's addresses in the complete program distinguish earlier and later uses.
// Interchangeable siblings share an address component. Numbering the input slots
// differently therefore leaves the order of distinguishable variables unchanged.
pub(super) fn slot_ranks(program: &Program, pass: &Pass) -> Vec<usize> {
    type Uses = Vec<Vec<Vec<(String, usize)>>>;
    fn visit(e: &Expr, path: &mut Vec<(String, usize)>, uses: &mut Uses, pass: &Pass) {
        match e {
            Expr::Param(n) => uses[*n].push(path.clone()),
            Expr::Call(op, args, _) => {
                let unordered = interchangeable(pass, op, args);
                for (i, arg) in args.iter().enumerate() {
                    path.push((op.clone(), if unordered { 0 } else { i }));
                    visit(arg, path, uses, pass);
                    path.pop();
                }
            }
            _ => (),
        }
    }
    fn roots<'a>(body: &'a [Statement], out: &mut Vec<&'a Expr>) {
        for statement in body {
            match statement {
                Statement::Set(_, e) => out.push(e),
                Statement::Loop(_, e, body) => {
                    out.push(e);
                    roots(body, out);
                }
                Statement::If(e, a, b) => {
                    out.push(e);
                    roots(a, out);
                    roots(b, out);
                }
            }
        }
    }
    let mut expressions = Vec::new();
    roots(&program.body, &mut expressions);
    expressions.push(&program.result);
    let mut uses = vec![Vec::new(); program.parameters.len()];
    for (i, expr) in expressions.into_iter().enumerate() {
        visit(expr, &mut vec![(String::new(), i)], &mut uses, pass);
    }
    for paths in &mut uses {
        paths.sort_unstable();
    }
    let mut slots: Vec<_> = (0..uses.len()).collect();
    slots.sort_by(|a, b| uses[*a].cmp(&uses[*b]));
    let mut ranks = vec![0; slots.len()];
    for (rank, slot) in slots.into_iter().enumerate() {
        ranks[slot] = rank;
    }
    ranks
}

// Shared slots and compacted local names use numerical ordinal order.
fn order_key(e: &Expr, ranks: &[usize]) -> String {
    match e {
        Expr::Param(p) => format!("(param.get {:020})", ranks.get(*p).unwrap_or(p)),
        Expr::Get(n) => format!("(get {}{:020})", &n[..2], n[2..].parse::<usize>().unwrap()),
        Expr::Call(op, args, _) => format!(
            "({op} {})",
            args.iter()
                .map(|arg| order_key(arg, ranks))
                .collect::<Vec<_>>()
                .join(" ")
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
    if op == "sub" && p.enabled("repeated-term") && p.total(l) {
        // x - (x - y). Keep y in its original evaluation order. Expressions
        // are pure and this tree contains no intervening statement boundary.
        if let Expr::Call(inner, args, Type::Big) = r {
            if inner == "sub" && &args[0] == l {
                return Some(("repeated-term", args[1].clone()));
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
    if matches!(op, "add" | "sub")
        && (p.enabled("cancel-pair") || p.enabled("factor-product"))
        && a.iter().all(Pass::range_total)
    {
        if p.enabled("cancel-pair") {
            if let Some(e) = cancel_pair(op, l, r) {
                return Some(("cancel-pair", e));
            }
        }
        if p.enabled("factor-product") {
            if let Some(e) = factor(op, l, r) {
                return Some(("factor-product", e));
            }
        }
    }
    if p.enabled("commute")
        && interchangeable(p, op, a)
        && order_key(l, &p.slot_ranks) > order_key(r, &p.slot_ranks)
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

// Elementary integer identities selected by our isolated egg (MIT) study.
// See THIRD_PARTY_NOTICES.md for references. No graph or sampled equalities.
// Each invocation sees a single expression, so local reads have one version.
fn pair<'a>(e: &'a Expr, tag: &str) -> Option<&'a [Expr]> {
    match e {
        Expr::Call(op, args, _) if tag == op => Some(args),
        _ => None,
    }
}

fn binary(op: &str, left: Expr, right: Expr) -> Expr {
    Expr::Call(op.into(), vec![left, right], Type::Big)
}

fn common<'a>(op: &str, l: &'a Expr, r: &'a Expr) -> Option<(&'a Expr, &'a Expr, &'a Expr)> {
    let (a, b) = (pair(l, op)?, pair(r, op)?);
    for i in 0..2 {
        for j in 0..2 {
            if a[i] == b[j] {
                return Some((&a[i], &a[1 - i], &b[1 - j]));
            }
        }
    }
    None
}

fn cancel_pair(op: &str, l: &Expr, r: &Expr) -> Option<Expr> {
    if op == "add" {
        for (sub, term) in [(l, r), (r, l)] {
            if let Some(a) = pair(sub, "sub") {
                if &a[1] == term {
                    return Some(a[0].clone());
                }
            }
        }
        return None;
    }
    if let Some((_, x, y)) = common("add", l, r) {
        return Some(binary("sub", x.clone(), y.clone()));
    }
    let b = pair(r, "sub")?;
    if l == &b[0] {
        return Some(b[1].clone());
    }
    let a = pair(l, "sub")?;
    if a[0] == b[0] {
        return Some(binary("sub", b[1].clone(), a[1].clone()));
    }
    (a[1] == b[1]).then(|| binary("sub", a[0].clone(), b[0].clone()))
}

fn factor(op: &str, l: &Expr, r: &Expr) -> Option<Expr> {
    let (k, x, y) = common("mul", l, r)?;
    Some(binary("mul", k.clone(), binary(op, x.clone(), y.clone())))
}

// Subtraction and control operations are indivisible terms. Bounds apply
// across both operands, with no cloning or sorting on a failed match.
fn gather<'a>(e: &'a Expr, out: &mut Vec<&'a Expr>) -> Result<(), ()> {
    if out.len() == 8 {
        return Err(());
    }
    if let Some(a) = pair(e, "add") {
        gather(&a[0], out)?;
        gather(&a[1], out)?;
    } else {
        out.push(e);
    }
    Ok(())
}

fn sum(terms: &[&Expr]) -> Expr {
    terms
        .iter()
        .map(|&x| x.clone())
        .reduce(|x, y| binary("add", x, y))
        .unwrap_or_else(|| Expr::Int("0".into()))
}

pub(super) fn bounded_terms(op: &str, args: &[Expr]) -> Result<Option<Expr>, ()> {
    let mut terms = Vec::with_capacity(8);
    gather(&args[0], &mut terms)?;
    let split = terms.len();
    gather(&args[1], &mut terms)?;
    if !terms.iter().all(|x| Pass::range_total(x)) {
        return Ok(None);
    }
    if op == "sub" {
        for i in 0..split {
            if let Some(j) = (split..terms.len()).find(|&j| terms[i] == terms[j]) {
                terms.remove(j);
                terms.remove(i);
                let (l, r) = terms.split_at(split - 1);
                return Ok(Some(if r.is_empty() {
                    sum(l)
                } else {
                    binary("sub", sum(l), sum(r))
                }));
            }
        }
    } else {
        for i in 0..terms.len() {
            for j in i + 1..terms.len() {
                if let Some(replacement) = cancel_pair("add", terms[i], terms[j])
                    .or_else(|| factor("add", terms[i], terms[j]))
                {
                    terms.remove(j);
                    let mut reduced = terms;
                    reduced[i] = &replacement;
                    return Ok(Some(sum(&reduced)));
                }
            }
        }
    }
    Ok(None)
}
