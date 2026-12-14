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
                Statement::Loop(_, e, body) => { out.push(e); roots(body, out); }
                Statement::If(e, a, b) => { out.push(e); roots(a, out); roots(b, out); }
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
    for paths in &mut uses { paths.sort_unstable(); }
    let mut slots: Vec<_> = (0..uses.len()).collect();
    slots.sort_by(|a, b| uses[*a].cmp(&uses[*b]));
    let mut ranks = vec![0; slots.len()];
    for (rank, slot) in slots.into_iter().enumerate() { ranks[slot] = rank; }
    ranks
}

// Shared slots and compacted local names use numerical ordinal order.
fn order_key(e: &Expr, ranks: &[usize]) -> String {
    match e {
        Expr::Param(p) => format!("(param.get {:020})", ranks.get(*p).unwrap_or(p)),
        Expr::Get(n) => format!("(get {}{:020})", &n[..2], n[2..].parse::<usize>().unwrap()),
        Expr::Call(op, args, _) => format!(
            "({op} {})",
            args.iter().map(|arg| order_key(arg, ranks)).collect::<Vec<_>>().join(" ")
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
