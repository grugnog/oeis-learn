// Algorithm sources and licenses for the isolated probes are in THIRD_PARTY_NOTICES.md.
// Isolated CPU experiment. Programs come only from the repository's typed parser.
// Output is a proposal, never an executable or a verification result.
mod equal;
#[allow(dead_code)]
#[path = "../../../../../crates/oeis-core/src/language.rs"]
mod language;
use language::{Expr as E, Program, Statement as S, Type as T};
use serde_json::json;
use std::{
    collections::{BTreeMap as Map, BTreeSet as Set},
    io::BufRead,
};
type Env = Map<String, E>;
type Types = Map<String, T>;

fn binary(op: &str, l: E, r: E) -> E {
    E::Call(op.into(), vec![l, r], T::Big)
}
fn one() -> E {
    E::Int("1".into())
}
fn zero() -> E {
    E::Int("0".into())
}
fn default_for(t: T) -> E {
    match t {
        T::Big => zero(),
        T::Control => E::Control(0),
        T::Bool => E::Bool(false),
    }
}

// Bounds for evaluation only. No range or value assumption for parameters or $index.
const MAX: i64 = i32::MAX as i64;
fn bounds(e: &E) -> Option<(i64, i64)> {
    let (lo, hi) = match e {
        E::Control(n) => (*n as i64, *n as i64),
        E::Int(s) => {
            let n = s.parse().ok()?;
            (n, n)
        }
        E::Get(n) if n.starts_with("$c") => (0, MAX),
        E::Call(op, a, _) => match op.as_str() {
            "to_bigint" | "to_control" => bounds(&a[0]).unwrap_or((0, MAX)),
            "increment" => {
                let (l, h) = bounds(&a[0])?;
                (l + 1, h + 1)
            }
            "select" => {
                let (l, h) = bounds(&a[1])?;
                let (x, y) = bounds(&a[2])?;
                (l.min(x), h.max(y))
            }
            "add" | "sub" | "mul" => {
                let (l, h) = bounds(&a[0])?;
                let (x, y) = bounds(&a[1])?;
                match op.as_str() {
                    "add" => (l + x, h + y),
                    "sub" => (l - y, h - x),
                    _ => {
                        let v = [l * x, l * y, h * x, h * y];
                        (*v.iter().min()?, *v.iter().max()?)
                    }
                }
            }
            _ => return None,
        },
        _ => return None,
    };
    (lo >= -MAX && hi <= MAX).then_some((lo, hi))
}
fn in_range(e: &E) -> bool {
    bounds(e).is_some_and(|(l, h)| l >= 0 && h <= MAX)
}
fn total(e: &E) -> bool {
    if let E::Call(op, a, _) = e {
        a.iter().all(total)
            && match op.as_str() {
                "to_control" => in_range(&a[0]),
                "increment" => bounds(&a[0]).is_some_and(|(_, h)| h < MAX),
                _ => true,
            }
    } else {
        true
    }
}
fn pair<'a>(e: &'a E, tag: &str) -> Option<&'a [E]> {
    match e {
        E::Call(op, args, _) if tag == op => Some(args),
        _ => None,
    }
}
fn direct(op: &str, a: &[E], rule: &str) -> Option<E> {
    match rule {
        "terms" => terms(op, a),
        "ctrl" => match (op, &a[0]) {
            ("increment", E::Control(0)) => Some(E::Control(1)),
            ("to_control", E::Int(x)) if x == "0" || x == "1" => Some(E::Control(x.parse().ok()?)),
            _ => None,
        },
        "range" => {
            if op == "to_bigint" {
                let x = &pair(&a[0], "to_control")?[0];
                return in_range(x).then(|| x.clone());
            }
            if !matches!(op, "lt" | "le" | "eq" | "control.lt") {
                return None;
            }
            let (l, h) = bounds(&a[0])?;
            let (x, y) = bounds(&a[1])?;
            let v = match op {
                "lt" | "control.lt" if h < x => true,
                "lt" | "control.lt" if l >= y => false,
                "le" if h <= x => true,
                "le" if l > y => false,
                "eq" if h < x || y < l => false,
                "eq" if l == h && x == y && l == x => true,
                _ => return None,
            };
            Some(E::Bool(v))
        }
        "cancel" if op == "add" => {
            for i in 0..2 {
                if let Some(b) = pair(&a[i], "sub") {
                    if b[1] == a[1 - i] {
                        return Some(b[0].clone());
                    }
                }
            }
            None
        }
        "cancel" if op == "sub" => {
            if let Some(b) = pair(&a[1], "sub") {
                if a[0] == b[0] {
                    return Some(b[1].clone());
                }
            }
            if let (Some(l), Some(r)) = (pair(&a[0], "add"), pair(&a[1], "add")) {
                for i in 0..2 {
                    for j in 0..2 {
                        if l[i] == r[j] {
                            return Some(binary("sub", l[1 - i].clone(), r[1 - j].clone()));
                        }
                    }
                }
            }
            if let (Some(l), Some(r)) = (pair(&a[0], "sub"), pair(&a[1], "sub")) {
                if l[0] == r[0] {
                    return Some(binary("sub", r[1].clone(), l[1].clone()));
                }
                if l[1] == r[1] {
                    return Some(binary("sub", l[0].clone(), r[0].clone()));
                }
            }
            None
        }
        "factor" if op == "add" || op == "sub" => {
            let l = pair(&a[0], "mul")?;
            let r = pair(&a[1], "mul")?;
            for i in 0..2 {
                for j in 0..2 {
                    if l[i] == r[j] {
                        return Some(binary(
                            "mul",
                            l[i].clone(),
                            binary(op, l[1 - i].clone(), r[1 - j].clone()),
                        ));
                    }
                }
            }
            None
        }
        _ => None,
    }
}

// Only reassociate in order to eliminate a pair. Bound the additive frontier.
// This never reorders across an assignment, condition or control conversion.
fn gather(e: &E, terms: &mut Vec<E>) {
    if let Some(a) = pair(e, "add") {
        for t in a {
            gather(t, terms)
        }
    } else {
        terms.push(e.clone())
    }
}
fn sum(v: Vec<E>) -> E {
    v.into_iter()
        .reduce(|x, y| binary("add", x, y))
        .unwrap_or_else(zero)
}
fn terms(op: &str, a: &[E]) -> Option<E> {
    if !matches!(op, "add" | "sub") {
        return None;
    }
    let mut l = vec![];
    let mut r = vec![];
    gather(&a[0], &mut l);
    gather(&a[1], &mut r);
    if l.len() + r.len() > 8 {
        return None;
    }
    if op == "sub" {
        for i in 0..l.len() {
            if let Some(j) = r.iter().position(|x| *x == l[i]) {
                l.remove(i);
                r.remove(j);
                return Some(if r.is_empty() {
                    sum(l)
                } else {
                    binary("sub", sum(l), sum(r))
                });
            }
        }
    } else {
        l.extend(r);
        for i in 0..l.len() {
            for j in 0..l.len() {
                if i == j {
                    continue;
                }
                if let Some(z) = direct("add", &[l[i].clone(), l[j].clone()], "cancel")
                    .or_else(|| direct("add", &[l[i].clone(), l[j].clone()], "factor"))
                {
                    l[i] = z;
                    l.remove(j);
                    return Some(sum(l));
                }
            }
        }
    }
    None
}

fn writes(stmts: &[S], names: &mut Set<String>) {
    for st in stmts {
        match st {
            S::Set(x, _) => {
                names.insert(x.clone());
            }
            S::If(_, a, b) => {
                writes(a, names);
                writes(b, names);
            }
            S::Loop(x, _, a) => {
                names.insert(x.clone());
                writes(a, names);
            }
        }
    }
}
fn invalidate(env: &mut Env, x: &str) {
    env.retain(|k, v| k != x && !matches!(v,E::Get(n) if n==x))
}
fn replace(e: &mut E, env: &Env) -> usize {
    match e {
        E::Get(n) => {
            if let Some(v) = env.get(n) {
                *e = v.clone();
                1
            } else {
                0
            }
        }
        E::Call(_, a, _) => a.iter_mut().map(|c| replace(c, env)).sum(),
        _ => 0,
    }
}
type Trace = Vec<&'static str>;
fn flow(stmts: &mut Vec<S>, env: &mut Env, mode: &str, tr: &mut Trace) {
    let mut out = vec![];
    for mut s in std::mem::take(stmts) {
        let e = match &mut s {
            S::Set(_, e) | S::If(e, ..) | S::Loop(_, e, _) => e,
        };
        if mode == "copy" && replace(e, env) > 0 {
            tr.push("copy")
        }
        match &mut s {
            S::Set(n, v) => {
                if mode == "rse" && env.get(n) == Some(v) && total(v) {
                    tr.push("rse");
                    continue;
                }
                invalidate(env, n);
                if !matches!(v, E::Call(..)) && !matches!(v,E::Get(x) if x==n) {
                    env.insert(n.clone(), v.clone());
                }
            }
            S::If(_, a, b) => {
                let mut other = env.clone();
                flow(a, env, mode, tr);
                flow(b, &mut other, mode, tr);
                env.retain(|n, v| other.get(n) == Some(v));
            }
            S::Loop(n, _, body) => {
                let mut changed = Set::from([n.clone()]);
                writes(body, &mut changed);
                for x in changed {
                    invalidate(env, &x)
                }
                flow(body, &mut env.clone(), mode, tr);
            }
        }
        out.push(s);
    }
    *stmts = out;
}
fn tails(block: &mut Vec<S>, tr: &mut Trace) {
    let mut out = vec![];
    for mut s in std::mem::take(block) {
        let mut tail = vec![];
        match &mut s {
            S::If(_, a, b) => {
                tails(a, tr);
                tails(b, tr);
                while matches!(a.last(), Some(S::Set(..))) && a.last() == b.last() {
                    tail.push(a.pop().unwrap());
                    b.pop();
                    tr.push("tail");
                }
            }
            S::Loop(_, _, body) => tails(body, tr),
            _ => (),
        }
        out.push(s);
        out.extend(tail.into_iter().rev());
    }
    *block = out;
}
fn reads(e: &E, x: &str) -> usize {
    match e {
        E::Get(v) => usize::from(x == v),
        E::Call(_, a, _) => a.iter().map(|c| reads(c, x)).sum(),
        _ => 0,
    }
}
// Restrict sinking to one immediately consumed definition outside control flow.
fn sink(p: &mut Program, tr: &mut Trace) {
    if !p.body.iter().all(|s| matches!(s, S::Set(..))) {
        return;
    }
    for i in (0..p.body.len()).rev() {
        let S::Set(x, v) = p.body[i].clone() else {
            unreachable!()
        };
        if !total(&v)
            || p.body
                .iter()
                .filter(|s| matches!(s,S::Set(y,_) if *y==x))
                .count()
                != 1
        {
            continue;
        }
        let count = reads(&p.result, &x)
            + p.body
                .iter()
                .map(|s| {
                    if let S::Set(_, e) = s {
                        reads(e, &x)
                    } else {
                        0
                    }
                })
                .sum::<usize>();
        if count != 1 {
            continue;
        }
        let consumer = if let Some(S::Set(_, e)) = p.body.get_mut(i + 1) {
            e
        } else {
            &mut p.result
        };
        if replace(consumer, &Map::from([(x, v)])) == 1 {
            p.body.remove(i);
            tr.push("sink")
        }
    }
}
fn roots(stmts: &mut [S], f: &mut impl FnMut(&mut E)) {
    for s in stmts {
        match s {
            S::Set(_, e) => f(e),
            S::If(e, a, b) => {
                f(e);
                roots(a, f);
                roots(b, f)
            }
            S::Loop(_, e, b) => {
                f(e);
                roots(b, f)
            }
        }
    }
}
fn slots(e: &mut E, map: &mut Vec<usize>) {
    match e {
        E::Param(p) => {
            if !map.contains(p) {
                map.push(*p)
            }
            *p = map.iter().position(|x| x == p).unwrap()
        }
        E::Call(_, args, _) => {
            for x in args {
                slots(x, map)
            }
        }
        _ => (),
    }
}
fn expr(e: &mut E, types: &Types, modes: &[&str], tr: &mut Trace, work: &mut equal::Work) {
    if let E::Call(op, a, t) = e {
        for sub in a.iter_mut() {
            expr(sub, types, modes, tr, work)
        }
        if a.iter().all(total) {
            for rule in ["ctrl", "range", "cancel", "factor", "terms"] {
                if modes.contains(&rule) {
                    if let Some(x) = direct(op, a, rule) {
                        *e = x;
                        tr.push(rule);
                        return;
                    }
                }
            }
            if modes.contains(&"egg")
                && *t == T::Big
                && matches!(op.as_str(), "add" | "sub" | "mul" | "to_bigint")
                && total(e)
                && !work.limited
            {
                if let Some(x) = equal::simplify(e, types, work) {
                    *e = x;
                    tr.push("egg");
                }
            }
        }
    }
}
fn main() {
    for line in std::io::stdin().lock().lines() {
        let [modes, src]: [String; 2] = serde_json::from_str(&line.unwrap()).unwrap();
        let mut p = language::parse(&src, true).unwrap();
        let m: Vec<_> = modes.split('+').collect();
        let mut trace = vec![];
        let mut work = equal::Work::default();
        for rule in ["tail", "rse", "copy", "sink"] {
            if !m.contains(&rule) {
                continue;
            }
            match rule {
                "tail" => tails(&mut p.body, &mut trace),
                "sink" => sink(&mut p, &mut trace),
                _ => {
                    let mut env = Env::new();
                    if rule == "rse" {
                        env.extend(p.locals.iter().map(|(n, t)| (n.clone(), default_for(*t))))
                    }
                    flow(&mut p.body, &mut env, rule, &mut trace);
                    if rule == "copy" && replace(&mut p.result, &env) > 0 {
                        trace.push("copy")
                    }
                }
            }
        }
        let mut f = |e: &mut E| expr(e, &p.locals, &m, &mut trace, &mut work);
        roots(&mut p.body, &mut f);
        f(&mut p.result);
        let mut map = vec![];
        roots(&mut p.body, &mut |e| slots(e, &mut map));
        slots(&mut p.result, &mut map);
        let result = language::parse(&language::canonical_source(&p), true).unwrap();
        println!(
            "{}",
            json!({"source":result.source,"slots":map,"trace":trace,
            "work":{"limited":work.limited,"nodes":work.nodes,"iters":work.iters,"graphs":work.graphs}})
        );
    }
}
