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
