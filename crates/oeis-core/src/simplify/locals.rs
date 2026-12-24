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
                let rule = if pass.enabled("loop-liveness") {
                    "loop-liveness"
                } else {
                    "dead-store"
                };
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

fn visit_writes(body: &[Statement], write: &mut impl FnMut(&str)) {
    for stmt in body {
        match stmt {
            Statement::Set(n, _) => write(n),
            Statement::If(_, a, b) => {
                visit_writes(a, write);
                visit_writes(b, write);
            }
            Statement::Loop(n, _, b) => {
                write(n);
                visit_writes(b, write);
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
                *e = initial(&types[n]);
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
                    visit_writes(b, &mut |name| {
                        known.remove(name);
                    });
                    block(b, &mut known.clone(), types, pass);
                }
            }
        }
    }

    let mut known = program.locals.keys().cloned().collect();
    block(&mut program.body, &mut known, &program.locals, pass);
    expr(&mut program.result, &known, &program.locals, pass);
}

// Independent typed adaptations of Binaryen SimplifyLocals (2015),
// Precompute (2016) and RedundantSetElimination (2017), Apache-2.0.
// See THIRD_PARTY_NOTICES.md for source links and copyright notices.
type Facts = BTreeMap<String, Expr>;

fn initial(ty: &Type) -> Expr {
    match ty {
        Type::Big => Expr::Int("0".into()),
        Type::Control => Expr::Control(0),
        Type::Bool => Expr::Bool(false),
    }
}

fn kill(facts: &mut Facts, name: &str) {
    facts.retain(|k, v| k != name && !matches!(v,Expr::Get(n) if n == name));
}

fn replace(e: &mut Expr, facts: &Facts) -> usize {
    match e {
        Expr::Get(n) if facts.contains_key(n) => {
            *e = facts[n].clone();
            1
        }
        Expr::Call(_, args, _) => args.iter_mut().map(|a| replace(a, facts)).sum(),
        _ => 0,
    }
}

// Run separately so that enabling copies never silently enables defaults.
// A leaf is total, but duplicating a literal or changing setup can shift fuel.
// Even a proved assignment removal still goes through the pair comparison.
pub(super) fn leaf_flow(program: &mut Program, pass: &mut Pass, redundant: bool) {
    fn block(stmts: &mut Vec<Statement>, facts: &mut Facts, pass: &mut Pass, redundant: bool) {
        stmts.retain_mut(|s| {
            let e = match s {
                Statement::Set(_, e) | Statement::If(e, ..) | Statement::Loop(_, e, _) => e,
            };
            if !redundant && replace(e, facts) != 0 {
                pass.record("copy-leaf");
            }
            match s {
                Statement::Set(n, v) => {
                    if redundant && facts.get(n) == Some(v) {
                        pass.record("redundant-set");
                        return false;
                    }
                    kill(facts, n);
                    if !matches!(v, Expr::Call(..)) && !matches!(v,Expr::Get(x) if x==n) {
                        facts.insert(n.clone(), v.clone());
                    }
                }
                Statement::If(_, a, b) => {
                    let mut other = facts.clone();
                    block(a, facts, pass, redundant);
                    block(b, &mut other, pass, redundant);
                    facts.retain(|n, v| other.get(n) == Some(v));
                }
                Statement::Loop(n, _, body) => {
                    // The bound sees the old counter. Invalidate before the
                    // back edge and keep only facts valid even at zero trips.
                    kill(facts, n);
                    visit_writes(body, &mut |x| kill(facts, x));
                    block(body, &mut facts.clone(), pass, redundant);
                }
            }
            true
        });
    }
    let mut facts = Facts::new();
    if redundant {
        facts.extend(program.locals.iter().map(|(n, t)| (n.clone(), initial(t))));
    }
    block(&mut program.body, &mut facts, pass, redundant);
    if !redundant && replace(&mut program.result, &facts) != 0 {
        pass.record("copy-leaf");
    }
}

fn uses(e: &Expr, name: &str) -> usize {
    match e {
        Expr::Get(x) => usize::from(x == name),
        Expr::Call(_, a, _) => a.iter().map(|x| uses(x, name)).sum(),
        _ => 0,
    }
}

// Restrict the entire region to straight-line code. A single static read
// inside a loop need not be a single execution.
pub(super) fn sink_once(program: &mut Program, pass: &mut Pass) {
    if !program.body.iter().all(|s| matches!(s, Statement::Set(..))) {
        return;
    }
    for i in (0..program.body.len()).rev() {
        let Statement::Set(name, value) = &program.body[i] else {
            unreachable!()
        };
        if !Pass::range_total(value) || uses(value, name) != 0 {
            continue;
        }
        let mut count = uses(&program.result, name);
        let mut defs = 0;
        for s in &program.body {
            let Statement::Set(dest, rhs) = s else {
                unreachable!()
            };
            defs += usize::from(dest == name);
            count += uses(rhs, name);
        }
        if count != 1 || defs != 1 {
            continue;
        }
        let mapping = Facts::from([(name.clone(), value.clone())]);
        let next = match program.body.get_mut(i + 1) {
            Some(Statement::Set(_, rhs)) => rhs,
            None => &mut program.result,
            _ => unreachable!(),
        };
        if replace(next, &mapping) == 1 {
            program.body.remove(i);
            pass.record("sink-once");
        }
    }
}

/// Facts hold only after normal completion. Failed paths cannot reach the later
/// expression. A write invalidates both the old target and all dependent reads.
#[derive(Clone, Default)]
struct Available {
    computed: Vec<Expr>,
    values: Facts,
}

impl Available {
    fn observe(&mut self, expr: &Expr) {
        if !self.computed.contains(expr) {
            self.computed.push(expr.clone());
        }
    }

    fn write(&mut self, name: &str) {
        self.computed.retain(|expr| uses(expr, name) == 0);
        self.values
            .retain(|n, expr| n != name && uses(expr, name) == 0);
    }

    fn intersect(&mut self, other: &Self) {
        self.computed.retain(|expr| other.computed.contains(expr));
        self.values.retain(|n, e| other.values.get(n) == Some(e));
    }
}

/// The backward pass over-approximates branch and loop demands. The forward
/// pass intersects facts at joins and forgets all possible loop writes before
/// entry, including the reset counter. No body evaluation proves an exit fact.
fn remove_repeated(
    body: &mut Vec<Statement>,
    live: &Names,
    facts: &mut Available,
    pass: &mut Pass,
) {
    let mut live = live.clone();
    let mut exits = Vec::with_capacity(body.len());
    for stmt in body.iter().rev() {
        exits.push(live.clone());
        match stmt {
            Statement::Set(n, e) => {
                live.remove(n);
                reads(e, &mut live);
            }
            Statement::If(..) | Statement::Loop(..) => {
                loop_reads(std::slice::from_ref(stmt), &mut live);
            }
        }
    }
    body.retain_mut(|stmt| {
        let mut after = exits.pop().unwrap();
        match stmt {
            Statement::Set(n, e) => {
                if pass.enabled("dominated-store")
                    && !after.contains(n)
                    && facts.computed.contains(e)
                {
                    pass.record("dominated-store");
                    return false;
                }
                if pass.enabled("invariant-store") && facts.values.get(n) == Some(e) {
                    pass.record("invariant-store");
                    return false;
                }
                facts.observe(e);
                facts.write(n);
                if uses(e, n) == 0 {
                    facts.values.insert(n.clone(), e.clone());
                }
            }
            Statement::If(test, yes, no) => {
                facts.observe(test);
                let mut other = facts.clone();
                remove_repeated(yes, &after, facts, pass);
                remove_repeated(no, &after, &mut other, pass);
                facts.intersect(&other);
            }
            Statement::Loop(counter, bound, inner) => {
                facts.observe(bound);
                facts.write(counter);
                if pass.enabled("invariant-store") {
                    if let [Statement::Set(n, e)] = inner.as_slice() {
                        if facts.values.get(n) == Some(e) {
                            inner.clear();
                            pass.record("invariant-store");
                        }
                    }
                }
                visit_writes(inner, &mut |n| facts.write(n));
                loop_reads(inner, &mut after);
                remove_repeated(inner, &after, &mut facts.clone(), pass);
            }
        }
        true
    });
}

pub(super) fn dominated(program: &mut Program, pass: &mut Pass) {
    let mut live = Names::new();
    reads(&program.result, &mut live);
    remove_repeated(&mut program.body, &live, &mut Available::default(), pass);
}

/// Bigint locals execute from_i64 at entry even when no explicit use survives.
/// Do not drop that allocation. Native controls and booleans start at zero.
pub(super) fn unused_native(program: &mut Program, pass: &mut Pass) {
    let mut used = Names::new();
    mentions(&program.body, &mut used);
    reads(&program.result, &mut used);
    program.locals.retain(|n, ty| {
        if *ty == Type::Big || used.contains(n) {
            return true;
        }
        pass.record("unused-local");
        false
    });
}
