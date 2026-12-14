// Uses egg 0.11.0 (MIT), Copyright 2019 Max Willsey. See THIRD_PARTY_NOTICES.md.
// One equality graph per pure bigint expression. No values cross statement
// boundaries. Even equal frozen values are different symbols for distinct slots.
use super::*;
use egg::{
    rewrite as rw, Analysis, CostFunction, DidMerge, EGraph, Extractor, Id, RecExpr, Rewrite,
    Runner, StopReason, Subst, SymbolLang as L, Var,
};
use std::time::{Duration, Instant};

#[derive(Default)]
pub struct Work {
    pub limited: bool,
    pub nodes: usize,
    pub iters: usize,
    pub graphs: usize,
    start: Option<Instant>,
}
type Range = Option<(i64, i64)>;
#[derive(Default)]
struct Facts {
    leaves: Vec<E>,
}
type Graph = EGraph<L, Facts>;
impl Analysis<L> for Facts {
    // A single sort. The admission test rejects potentially failing subtrees.
    type Data = Range;
    fn make(g: &mut Graph, n: &L, _: Id) -> Range {
        match n.op.as_str() {
            "zero" => Some((0, 0)),
            "one" => Some((1, 1)),
            "wrap" => Some((0, MAX)),
            op if op.starts_with('v') => {
                bounds(&g.analysis.leaves[op[1..].parse::<usize>().unwrap()])
            }
            op => {
                let (l, h) = g[n.children[0]].data?;
                let (x, y) = g[n.children[1]].data?;
                let (a, b) = match op {
                    "+" => (l + x, h + y),
                    "-" => (l - y, h - x),
                    "*" => {
                        let z = [l * x, l * y, h * x, h * y];
                        (*z.iter().min()?, *z.iter().max()?)
                    }
                    _ => unreachable!(),
                };
                (a >= -MAX && b <= MAX).then_some((a, b))
            }
        }
    }
    fn merge(&mut self, a: &mut Range, b: Range) -> DidMerge {
        let old = *a;
        *a = match (*a, b) {
            (Some((l, h)), Some((x, y))) => {
                assert!(l <= y && x <= h);
                Some((l.max(x), h.min(y)))
            }
            _ => a.or(b),
        };
        DidMerge(*a != old, *a != b)
    }
}
fn safe(var: &str) -> impl Fn(&mut Graph, Id, &Subst) -> bool {
    let a: Var = var.parse().unwrap();
    move |g, _, s| g[s[a]].data.is_some_and(|(l, h)| l >= 0 && h <= MAX)
}
thread_local! {
    static RULES:Vec<Rewrite<L,Facts>>=vec![
        rw!("add-sym";"(+ ?x ?y)"=>"(+ ?y ?x)"),
        rw!("mul-sym";"(* ?x ?y)"=>"(* ?y ?x)"),
        rw!("associate";"(+ (+ ?x ?y) ?z)"=>"(+ ?x (+ ?y ?z))"),
        rw!("self";"(- ?x ?x)"=>"zero"),
        rw!("zero";"(+ ?x zero)"=>"?x"),
        rw!("unit";"(* ?x one)"=>"?x"),
        rw!("drop";"(- ?x zero)"=>"?x"),
        rw!("addsub";"(- (+ ?x ?y) ?x)"=>"?y"),
        rw!("subadd";"(+ (- ?x ?y) ?y)"=>"?x"),
        rw!("minus";"(- ?x (- ?x ?y))"=>"?y"),
        rw!("difference";"(- (+ ?x ?y) (+ ?x ?z))"=>"(- ?y ?z)"),
        rw!("subtraction";"(- (- ?x ?y) (- ?x ?z))"=>"(- ?z ?y)"),
        rw!("subtraction2";"(- (- ?x ?y) (- ?z ?y))"=>"(- ?x ?z)"),
        rw!("sum-products";"(+ (* ?x ?y) (* ?x ?z))"=>"(* ?x (+ ?y ?z))"),
        rw!("diff-products";"(- (* ?x ?y) (* ?x ?z))"=>"(* ?x (- ?y ?z))"),
        rw!("bounded";"(wrap ?x)"=>"?x" if safe("?x")),
    ];
}
fn encode(e: &E, out: &mut RecExpr<L>, f: &mut Facts) -> Id {
    for (tag, op) in [("add", "+"), ("mul", "*"), ("sub", "-")] {
        if let Some(a) = pair(e, tag) {
            let kids = a.iter().map(|c| encode(c, out, f)).collect();
            return out.add(L::new(op, kids));
        }
    }
    if let Some(c) = pair(e, "to_bigint") {
        if let Some(a) = pair(&c[0], "to_control") {
            let id = encode(&a[0], out, f);
            return out.add(L::new("wrap", vec![id]));
        }
    }
    if e == &zero() {
        return out.add(L::leaf("zero"));
    }
    if e == &one() {
        return out.add(L::leaf("one"));
    }
    let i = f.leaves.iter().position(|x| x == e).unwrap_or_else(|| {
        f.leaves.push(e.clone());
        f.leaves.len() - 1
    });
    out.add(L::leaf(format!("v{i}")))
}
fn decode(expr: &RecExpr<L>, f: &Facts) -> E {
    let mut defs: Vec<E> = vec![];
    for n in expr.as_ref() {
        let arg = |i: usize| defs[usize::from(n.children[i])].clone();
        defs.push(match n.op.as_str() {
            "zero" => zero(),
            "one" => one(),
            "wrap" => E::Call(
                "to_bigint".into(),
                vec![E::Call("to_control".into(), vec![arg(0)], T::Control)],
                T::Big,
            ),
            "+" => binary("add", arg(0), arg(1)),
            "-" => binary("sub", arg(0), arg(1)),
            "*" => binary("mul", arg(0), arg(1)),
            op => f.leaves[op[1..].parse::<usize>().unwrap()].clone(),
        })
    }
    defs.pop().unwrap()
}
fn estimate(e: &E) -> usize {
    match e {
        E::Param(i) => 2 + i,
        E::Get(n) => 2 + n[2..].parse::<usize>().unwrap(),
        E::Call(_, a, _) => 1 + a.iter().map(estimate).sum::<usize>(),
        _ => 1,
    }
}
struct Cost<'a>(&'a Facts);
impl CostFunction<L> for Cost<'_> {
    type Cost = usize;
    fn cost<C: FnMut(Id) -> usize>(&mut self, n: &L, mut cost: C) -> usize {
        let own = match n.op.as_str() {
            "wrap" => 2,
            op if op.starts_with('v') => {
                estimate(&self.0.leaves[op[1..].parse::<usize>().unwrap()])
            }
            _ => 1,
        };
        n.children
            .iter()
            .fold(own, |v, c| v.saturating_add(cost(*c)))
    }
}
pub fn simplify(e: &E, types: &Types, w: &mut Work) -> Option<E> {
    assert!(total(e) && e.kind(types) == T::Big);
    let start = *w.start.get_or_insert_with(Instant::now);
    let mut expr = RecExpr::default();
    let mut f = Facts::default();
    encode(e, &mut expr, &mut f);
    if expr.as_ref().len() < 2 {
        return None;
    }
    let limit = std::env::var("PROBE_NODES").map_or(192, |s| s.parse().unwrap());
    if w.graphs >= 48 || expr.as_ref().len() >= limit {
        w.limited = true;
        return None;
    }
    let budget = Duration::from_millis(100);
    let runner = RULES.with(|rules| {
        Runner::<L, Facts, ()>::new(f)
            .with_iter_limit(6)
            .with_node_limit(limit)
            .with_time_limit(budget.saturating_sub(start.elapsed()))
            .with_expr(&expr)
            .run(rules)
    });
    w.graphs += 1;
    w.nodes += runner.egraph.total_size();
    w.iters += runner.iterations.len();
    if !matches!(runner.stop_reason, Some(StopReason::Saturated))
        || runner.egraph.total_size() > limit
        || start.elapsed() >= budget
    {
        w.limited = true;
        return None;
    }
    let g = &runner.egraph;
    let ext = Extractor::new(g, Cost(&g.analysis));
    let (c, best) = ext.find_best(runner.roots[0]);
    if start.elapsed() >= budget {
        w.limited = true;
        return None;
    }
    (c < estimate(e)).then(|| decode(&best, &g.analysis))
}
