use super::Pass;
use crate::language::{Expr, Program, Statement, Type};
use std::collections::{BTreeMap, BTreeSet};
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

// One demand set per loop in reverse traversal order. Sweep the whole tree
// until no back edge adds a read. This avoids recursively re-solving nested
// loops on every iteration, and no store is deleted on a provisional result.
#[derive(Default)]
struct LoopFacts {
    exits: Vec<Names>,
    cursor: usize,
    changed: bool,
}

impl LoopFacts {
    fn scan(&mut self, body: &[Statement], live: &mut Names, pass: &Pass) {
        for stmt in body.iter().rev() {
            match stmt {
                Statement::Set(n, e) => {
                    if live.remove(n) || !pass.total(e) {
                        reads(e, live);
                    }
                }
                Statement::If(e, a, b) => {
                    let mut other = live.clone();
                    self.scan(a, live, pass);
                    self.scan(b, &mut other, pass);
                    live.extend(other);
                    reads(e, live);
                }
                Statement::Loop(n, e, b) => {
                    let slot = self.cursor;
                    self.cursor += 1;
                    if self.exits.len() == slot {
                        self.exits.push(Names::new());
                    }
                    let mut tail = live.clone();
                    if !matches!(e, Expr::Control(0 | 1)) {
                        tail.extend(self.exits[slot].iter().cloned());
                    }
                    let mut entry = tail;
                    self.scan(b, &mut entry, pass);
                    match e {
                        Expr::Control(0) => (),
                        Expr::Control(1) => *live = entry,
                        _ => live.extend(entry), // May exit before the first trip.
                    }
                    if self.exits[slot] != *live {
                        self.exits[slot].clone_from(live);
                        self.changed = true;
                    }
                    // The bound sees the old counter, the body sees a reset.
                    live.remove(n);
                    reads(e, live);
                }
            }
        }
    }
}

pub(super) fn prune(body: &mut Vec<Statement>, live: &mut Names, pass: &mut Pass) {
    let mut facts = LoopFacts::default();
    if pass.enabled("loop-liveness") && pass.has_loop {
        loop {
            facts.cursor = 0;
            facts.changed = false;
            facts.scan(body, &mut live.clone(), pass);
            if !facts.changed {
                break;
            }
        }
    }
    prune_block(body, live, pass, &mut facts.exits.into_iter());
}

fn prune_block(
    body: &mut Vec<Statement>,
    live: &mut Names,
    pass: &mut Pass,
    exits: &mut std::vec::IntoIter<Names>,
) {
    let mut kept = Vec::new();
    for mut stmt in std::mem::take(body).into_iter().rev() {
        match &mut stmt {
            Statement::Set(n, e) => {
                if pass.enabled("identity-store") && matches!(e,Expr::Get(x) if x==n) {
                    pass.record("identity-store");
                    continue;
                }
                let rule = if pass.enabled("loop-liveness") { "loop-liveness" } else { "dead-store" };
                if !live.remove(n) && pass.enabled(rule) && pass.total(e) {
                    pass.record(rule);
                    continue;
                }
                reads(e, live);
            }
            Statement::If(e, a, b) => {
                let mut other = live.clone();
                prune_block(a, live, pass, exits);
                prune_block(b, &mut other, pass, exits);
                live.extend(other);
                reads(e, live);
            }
            Statement::Loop(n, e, b) => {
                let precise = pass.enabled("loop-liveness");
                let mut carried = live.clone();
                if precise {
                    let head = exits.next().expect("one fact per loop");
                    if !matches!(e, Expr::Control(0 | 1)) {
                        carried.extend(head);
                    }
                } else {
                    loop_reads(b, &mut carried);
                }
                prune_block(b, &mut carried, pass, exits);
                if pass.enabled("empty-loop") && (b.is_empty() || matches!(e, Expr::Control(0))) {
                    // Lowering evaluates the bound before resetting the counter.
                    // On normal exit the counter equals that bound, even at zero.
                    pass.record("empty-loop");
                    if live.remove(n) || !pass.total(e) {
                        reads(e, live);
                        kept.push(Statement::Set(n.clone(), e.clone()));
                    }
                    continue;
                }
                if pass.enabled("dead-loop")
                    && !live.contains(n)
                    && pass.total(e)
                    && (b.is_empty() || matches!(e, Expr::Control(0)))
                {
                    pass.record("dead-loop");
                    continue;
                }
                match e {
                    Expr::Control(0) if precise => (),
                    Expr::Control(1) if precise => *live = carried,
                    _ => live.extend(carried),
                }
                live.remove(n);
                reads(e, live);
            }
        }
        kept.push(stmt);
    }
    kept.reverse();
    *body = kept;
}


fn invalidate_writes(body: &[Statement], known: &mut Names) {
    for stmt in body {
        match stmt {
            Statement::Set(n, _) => { known.remove(n); }
            Statement::If(_, a, b) => {
                invalidate_writes(a, known);
                invalidate_writes(b, known);
            }
            Statement::Loop(n, _, b) => {
                known.remove(n);
                invalidate_writes(b, known);
            }
        }
    }
}

// A144972 (861) and A032548 (3371) show why even proved substitutions
// still require full frozen comparison. Never use fitted values as local facts.
pub(super) fn substitute_defaults(program: &mut Program, pass: &mut Pass) {
    type Types = BTreeMap<String, Type>;

    fn expr(e: &mut Expr, known: &Names, types: &Types, pass: &mut Pass) {
        match e {
            Expr::Get(n) if known.contains(n) => {
                *e = match types[n] {
                    Type::Big => Expr::Int("0".into()),
                    Type::Control => Expr::Control(0),
                    Type::Bool => Expr::Bool(false),
                };
                pass.record("typed-default");
            }
            Expr::Call(_, args, _) => {
                for arg in args {
                    expr(arg, known, types, pass);
                }
            }
            _ => (),
        }
    }

    fn block(body: &mut [Statement], known: &mut Names, types: &Types, pass: &mut Pass) {
        for stmt in body {
            match stmt {
                Statement::Set(n, e) => {
                    expr(e, known, types, pass);
                    if matches!(e, Expr::Control(0) | Expr::Bool(false))
                        || matches!(e, Expr::Int(s) if s == "0")
                    {
                        known.insert(n.clone());
                    } else {
                        known.remove(n);
                    }
                }
                Statement::If(e, a, b) => {
                    expr(e, known, types, pass);
                    let mut other = known.clone();
                    block(a, known, types, pass);
                    block(b, &mut other, types, pass);
                    known.retain(|n| other.contains(n));
                }
                Statement::Loop(n, e, b) => {
                    expr(e, known, types, pass);
                    if matches!(e, Expr::Control(0)) {
                        known.insert(n.clone());
                        continue;
                    }
                    // A read may see any previous iteration. Only unchanged
                    // facts survive both the back edge and a possible zero trip.
                    known.remove(n);
                    invalidate_writes(b, known);
                    block(b, &mut known.clone(), types, pass);
                }
            }
        }
    }

    let mut known = program.locals.keys().cloned().collect();
    block(&mut program.body, &mut known, &program.locals, pass);
    expr(&mut program.result, &known, &program.locals, pass);
}
