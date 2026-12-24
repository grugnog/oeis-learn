//! A predictive typed stack shared by independent sampling, the writer and training targets.
use crate::language::{canonical_source, parse, Expr, Program, Statement, Type};
use rand::{rngs::StdRng, RngExt, SeedableRng};
use std::collections::BTreeSet;
use Type::{Big, Bool, Control};
pub const VOCAB: &[&str] = &[
    "pad",
    "bos",
    "eos",
    "body",
    "big_local",
    "ctrl_local",
    "bool_local",
    "return",
    "end",
    "set_big",
    "set_ctrl",
    "set_bool",
    "if",
    "loop",
    "index",
    "zero",
    "one",
    "ctrl0",
    "ctrl1",
    "true",
    "false",
    "new_slot",
    "slot",
    "get",
    "use",
    "next",
    "add",
    "sub",
    "mul",
    "eq",
    "lt",
    "le",
    "control.lt",
    "to_control",
    "to_bigint",
    "increment",
    "select",
];
fn id(t: &str) -> usize {
    VOCAB.iter().position(|&s| s == t).unwrap()
}
fn prefix(t: Type) -> &'static str {
    match t {
        Big => "$b",
        Control => "$c",
        Bool => "$q",
    }
}
fn type_name(t: Type) -> &'static str {
    match t {
        Big => "bigint",
        Control => "control",
        Bool => "bool",
    }
}
fn sorted_names(p: &Program, t: Type) -> Vec<String> {
    let mut names: Vec<_> = p
        .locals
        .iter()
        .filter(|(_, x)| **x == t)
        .map(|(n, _)| n.clone())
        .collect();
    names.sort_by_key(|n| n[2..].parse::<usize>().unwrap());
    names
}
#[derive(Clone)]
enum Reference {
    Get(Type),
    Set(Type),
    Loop,
    Slot,
}
#[derive(Clone)]
enum Frame {
    Declarations,
    Body(bool),
    Expression(Type),
    Ref(Reference, usize),
    Text(String),
    Leave,
    Eos,
}
#[derive(Clone)]
pub struct Prefix {
    stack: Vec<Frame>,
    names: Vec<(String, Type)>,
    counters: Vec<String>,
    slots: usize,
    remaining: usize,
    source: String,
}
impl Prefix {
    pub fn done(&self) -> bool {
        self.stack.is_empty()
    }
    pub fn new(budget: usize) -> Self {
        Self {
            stack: vec![Frame::Eos, Frame::Declarations],
            names: vec![],
            counters: vec![],
            slots: 0,
            remaining: budget.max(4),
            source: "(program ".into(),
        }
    }
    fn push(&mut self, frames: Vec<Frame>) {
        self.stack.extend(frames.into_iter().rev());
    }
    fn settle(&mut self) {
        loop {
            match self.stack.last() {
                Some(Frame::Text(_)) => {
                    let Some(Frame::Text(s)) = self.stack.pop() else {
                        unreachable!()
                    };
                    self.source.push_str(&s)
                }
                Some(Frame::Leave) => {
                    self.counters.pop();
                    self.stack.pop();
                }
                _ => break,
            }
        }
    }
    fn names_for<'a>(&'a self, r: &'a Reference) -> impl Iterator<Item = &'a str> {
        let kind = match r {
            Reference::Get(t) | Reference::Set(t) => *t,
            Reference::Loop => Control,
            Reference::Slot => unreachable!(),
        };
        self.names.iter().filter(move |(n, t)| {
            *t == kind && (matches!(r, Reference::Get(_)) || !self.counters.contains(n))
        }).map(|(n, _)| n.as_str())
    }
    fn reference_count(&self, r: &Reference) -> usize {
        if matches!(r, Reference::Slot) { self.slots } else { self.names_for(r).count() }
    }
    fn choices(&self) -> Vec<&'static str> {
        match self.stack.last() {
            None => vec![],
            Some(Frame::Eos) => vec!["eos"],
            Some(Frame::Declarations) => vec!["big_local", "ctrl_local", "bool_local", "body"],
            Some(Frame::Body(root)) => {
                let mut v = vec![if *root { "return" } else { "end" }, "if"];
                for (kind, t) in [("set_big", Big), ("set_ctrl", Control), ("set_bool", Bool)] {
                    if self.reference_count(&Reference::Set(t)) != 0 {
                        v.push(kind);
                        if t == Control {
                            v.push("loop")
                        }
                    }
                }
                v
            }
            Some(Frame::Expression(t)) => {
                let mut v = match t {
                    Big => vec![
                        "index",
                        "zero",
                        "one",
                        "new_slot",
                        "add",
                        "sub",
                        "mul",
                        "to_bigint",
                    ],
                    Control => vec!["ctrl0", "ctrl1", "to_control", "increment"],
                    Bool => vec!["true", "false", "eq", "lt", "le", "control.lt"],
                };
                if *t == Big && self.slots > 0 {
                    v.push("slot");
                }
                if self.reference_count(&Reference::Get(*t)) != 0 {
                    v.push("get");
                }
                v.push("select");
                v
            }
            Some(Frame::Ref(r, i)) => {
                let mut v = vec!["use"];
                if i + 1 < self.reference_count(r) {
                    v.push("next");
                }
                v
            }
            _ => unreachable!(),
        }
    }
    pub(crate) fn min_tokens(&self) -> usize {
        self.stack
            .iter()
            .map(|f| match f {
                Frame::Text(_) | Frame::Leave => 0,
                Frame::Declarations => 3,
                Frame::Body(true) => 2,
                Frame::Ref(Reference::Set(_), _) => 2,
                Frame::Ref(Reference::Loop, _) => 3,
                _ => 1,
            })
            .sum()
    }
    // Extra tokens above the current stack's shortest completion. Text and
    // scope markers consume no tokens. Each expression operand adds one.
    fn extra(token: &str) -> usize {
        match token {
            "if" | "loop" => 4,
            "set_big" | "set_ctrl" | "set_bool" | "select" => 3,
            "add" | "sub" | "mul" | "eq" | "lt" | "le" | "control.lt" => 2,
            "big_local" | "ctrl_local" | "bool_local" | "next" | "slot" | "get"
            | "to_control" | "to_bigint" | "increment" => 1,
            _ => 0,
        }
    }
    pub fn allowed(&self) -> Vec<usize> {
        let minimum = self.min_tokens();
        self.choices().into_iter()
            .filter(|s| minimum + Self::extra(s) <= self.remaining)
            .map(id).collect()
    }
    pub fn consume(&mut self, token: usize) -> Result<(), String> {
        let s = *VOCAB.get(token).ok_or("illegal structure token")?;
        if !self.choices().contains(&s) || self.min_tokens() + Self::extra(s) > self.remaining {
            return Err("illegal structure token".into());
        }
        self.advance(s);
        Ok(())
    }
    fn advance(&mut self, s: &str) {
        use Frame::*;
        self.remaining -= 1;
        let text = |s: &str| Text(s.to_owned());
        match self.stack.pop().unwrap() {
            Eos => (),
            Declarations if s == "body" => self.stack.push(Body(true)),
            Declarations => {
                let t = match s {
                    "big_local" => Big,
                    "ctrl_local" => Control,
                    _ => Bool,
                };
                let n = format!(
                    "{}{}",
                    prefix(t),
                    self.names.iter().filter(|(_, x)| *x == t).count()
                );
                self.source += &format!("(local {n} {}) ", type_name(t));
                self.names.push((n, t));
                self.stack.push(Declarations);
            }
            Body(root) => match s {
                "end" => (),
                "return" => {
                    self.source += "(return ";
                    self.push(vec![Expression(Big), text("))")]);
                }
                _ => {
                    self.stack.push(Body(root));
                    match s {
                        "if" => {
                            self.source += "(if ";
                            self.push(vec![
                                Expression(Bool),
                                text("(then "),
                                Body(false),
                                text(") (else "),
                                Body(false),
                                text(")) "),
                            ]);
                        }
                        "loop" => {
                            self.source += "(loop ";
                            self.stack.push(Ref(Reference::Loop, 0));
                        }
                        _ => {
                            let t = match s {
                                "set_big" => Big,
                                "set_ctrl" => Control,
                                _ => Bool,
                            };
                            self.source += "(set ";
                            self.stack.push(Ref(Reference::Set(t), 0));
                        }
                    }
                }
            },
            Ref(r, i) => {
                if s == "next" {
                    self.stack.push(Ref(r, i + 1));
                } else {
                    let n = if matches!(r, Reference::Slot) { format!("p{i}") }
                            else { self.names_for(&r).nth(i).unwrap().to_owned() };
                    self.source += &n;
                    match r {
                        Reference::Get(_) | Reference::Slot => self.source += ") ",
                        Reference::Set(t) => {
                            self.source += " ";
                            self.push(vec![Expression(t), text(") ")]);
                        }
                        Reference::Loop => {
                            self.counters.push(n);
                            self.source += " ";
                            self.push(vec![Expression(Control), Body(false), Leave, text(") ")]);
                        }
                    }
                }
            }
            Expression(t) => match s {
                "index" => self.source += "$index ",
                "zero" => self.source += "(int 0) ",
                "one" => self.source += "(int 1) ",
                "ctrl0" => self.source += "(control 0) ",
                "ctrl1" => self.source += "(control 1) ",
                "true" | "false" => self.source += &format!("({s}) "),
                "new_slot" => {
                    self.source += &format!("(param.get p{}) ", self.slots);
                    self.slots += 1;
                }
                "slot" => {
                    self.source += "(param.get ";
                    self.stack.push(Ref(Reference::Slot, 0));
                }
                "get" => {
                    self.source += "(get ";
                    self.stack.push(Ref(Reference::Get(t), 0));
                }
                op => {
                    self.source += &format!("({op} ");
                    let args = match op {
                        "control.lt" => vec![Control, Control],
                        "select" => vec![Bool, t, t],
                        "to_bigint" | "increment" => vec![Control],
                        "to_control" => vec![Big],
                        _ => vec![Big, Big],
                    };
                    self.stack.push(text(") "));
                    self.stack.extend(args.into_iter().rev().map(Expression));
                }
            },
            _ => unreachable!(),
        }
        self.settle()
    }
    pub fn finish(&self) -> Result<String, String> {
        if !self.stack.is_empty() {
            return Err("incomplete structure".into());
        }
        Ok(parse(&self.source, true)?.source)
    }
}
pub fn draw(budget: usize, seed: u64) -> Result<String, String> {
    let mut rng = StdRng::seed_from_u64(seed);
    let mut state = Prefix::new(budget);
    while !state.stack.is_empty() {
        let allowed = state.allowed();
        let token = allowed[rng.random_range(0..allowed.len())];
        state.advance(VOCAB[token]);
    }
    state.finish()
}
struct Encoder<'a> {
    p: &'a Program,
    tokens: Vec<usize>,
    slots: usize,
    counters: Vec<String>,
}
impl Encoder<'_> {
    fn token(&mut self, s: &str) {
        self.tokens.push(id(s));
    }
    fn ordinal(&mut self, n: usize) {
        for _ in 0..n {
            self.token("next");
        }
        self.token("use");
    }
    fn local(&mut self, name: &str, write: bool) -> Result<(), String> {
        let at = sorted_names(self.p, self.p.locals[name])
            .into_iter()
            .filter(|n| !write || !self.counters.contains(n))
            .position(|n| n == name)
            .ok_or("unbound local")?;
        self.ordinal(at);
        Ok(())
    }
    fn expr(&mut self, e: &Expr) -> Result<(), String> {
        match e {
            Expr::Index => self.token("index"),
            Expr::Int(n) if n == "0" => self.token("zero"),
            Expr::Int(n) if n == "1" => self.token("one"),
            Expr::Control(0) => self.token("ctrl0"),
            Expr::Control(1) => self.token("ctrl1"),
            Expr::Int(_) | Expr::Control(_) => {
                return Err("nonstructural literal in writer target".into())
            }
            Expr::Param(p) if *p == self.slots => {
                self.token("new_slot");
                self.slots += 1;
            }
            Expr::Param(p) => {
                self.token("slot");
                self.ordinal(*p);
            }
            Expr::Bool(b) => self.token(if *b { "true" } else { "false" }),
            Expr::Get(n) => {
                self.token("get");
                self.local(n, false)?;
            }
            Expr::Call(op, args, _) => {
                self.token(op);
                for a in args {
                    self.expr(a)?;
                }
            }
        }
        Ok(())
    }
    fn body(&mut self, body: &[Statement]) -> Result<(), String> {
        for s in body {
            match s {
                Statement::Set(n, e) => {
                    self.token(match self.p.locals[n] {
                        Big => "set_big",
                        Control => "set_ctrl",
                        Bool => "set_bool",
                    });
                    self.local(n, true)?;
                    self.expr(e)?;
                }
                Statement::If(c, a, b) => {
                    self.token("if");
                    self.expr(c)?;
                    self.body(a)?;
                    self.token("end");
                    self.body(b)?;
                    self.token("end");
                }
                Statement::Loop(n, e, b) => {
                    self.token("loop");
                    self.local(n, true)?;
                    self.expr(e)?;
                    self.counters.push(n.clone());
                    self.body(b)?;
                    self.counters.pop();
                    self.token("end");
                }
            }
        }
        Ok(())
    }
}
pub fn encode(p: &Program) -> Result<Vec<usize>, String> {
    let mut e = Encoder {
        p,
        tokens: vec![],
        slots: 0,
        counters: vec![],
    };
    for (t, token) in [
        (Big, "big_local"),
        (Control, "ctrl_local"),
        (Bool, "bool_local"),
    ] {
        for _ in sorted_names(p, t) {
            e.token(token);
        }
    }
    e.token("body");
    e.body(&p.body)?;
    e.token("return");
    e.expr(&p.result)?;
    e.token("eos");
    Ok(e.tokens)
}

/// Replace one expression in its typed local environment. References to old slots
/// preserve sharing. The independent parser canonicalizes newly introduced slots.
pub fn edit(p: &Program, seed: u64, budget: usize) -> Result<String, String> {
    fn expressions<'a>(
        e: &'a mut Expr,
        out: &mut Vec<&'a mut Expr>,
        at: &mut usize,
        target: usize,
    ) {
        if *at == target {
            out.push(e);
            *at += 1;
            return;
        }
        *at += 1;
        if let Expr::Call(_, args, _) = e {
            for x in args {
                expressions(x, out, at, target);
            }
        }
    }
    fn statements<'a>(
        items: &'a mut [Statement],
        out: &mut Vec<&'a mut Expr>,
        at: &mut usize,
        target: usize,
    ) {
        for s in items {
            match s {
                Statement::Set(_, e) => expressions(e, out, at, target),
                Statement::Loop(_, e, b) => {
                    expressions(e, out, at, target);
                    statements(b, out, at, target);
                }
                Statement::If(e, a, b) => {
                    expressions(e, out, at, target);
                    statements(a, out, at, target);
                    statements(b, out, at, target);
                }
            }
        }
    }
    let mut rng = StdRng::seed_from_u64(seed);
    let mut q = p.clone();
    let mut n = 0;
    statements(&mut q.body, &mut vec![], &mut n, usize::MAX);
    expressions(&mut q.result, &mut vec![], &mut n, usize::MAX);
    let index = rng.random_range(0..n);
    let mut at = 0;
    let mut chosen = Vec::new();
    statements(&mut q.body, &mut chosen, &mut at, index);
    expressions(&mut q.result, &mut chosen, &mut at, index);
    let e = chosen.pop().ok_or("missing edit location")?;
    let kind = e.kind(&p.locals);
    let mut prefix = Prefix::new(budget);
    prefix.stack = vec![Frame::Expression(kind)];
    prefix.source.clear();
    prefix.slots = p.parameters.len();
    prefix.names = p.locals.iter().map(|(n, t)| (n.clone(), *t)).collect();
    while !prefix.done() {
        let allowed = prefix.allowed();
        prefix.advance(VOCAB[allowed[rng.random_range(0..allowed.len())]]);
    }
    // Parse the replacement in the same declarations, then parse the whole edited
    // tree once. Parsing the expression alone would renumber its slot references.
    let marker = "$EDIT_EXPRESSION";
    *e = Expr::Get(marker.into());
    let source = canonical_source(&q).replacen(&format!("(get {marker})"), prefix.source.trim(), 1);
    Ok(parse(&source, true)?.source)
}

/// Seed an accumulator with the parent's result and keep fitted slots out of
/// the new loop bound. A second state variable can use the previous iteration's
/// values without overwriting either input before the two updates are computed.
pub fn accumulator_edit(p: &Program, seed: u64, budget: usize) -> Result<String, String> {
    fn local(p: &mut Program, kind: Type) -> String {
        let n = p.locals.values().filter(|t| **t == kind).count();
        let name = format!("{}{n}", prefix(kind));
        p.locals.insert(name.clone(), kind);
        name
    }
    let bigint = |n: &str| Expr::Int(n.into());
    let binary = |op: &str, a, b| Expr::Call(op.into(), vec![a, b], Big);
    let mut rng = StdRng::seed_from_u64(seed);
    let mut edited = p.clone();
    let acc = local(&mut edited, Big);
    let counter = local(&mut edited, Control);
    edited.body.push(Statement::Set(acc.clone(), p.result.clone()));
    let read = Expr::Get(acc.clone());
    let sum = (1..rng.random_range(1..=4)).fold(read.clone(), |sum, _| binary("add", sum, read.clone()));
    let addend = Expr::Param(p.parameters.len());
    let update = binary("add", sum, addend);
    let mut body = Vec::new();
    if rng.random_range(0..4) == 0 {
        let other = local(&mut edited, Big);
        let next = local(&mut edited, Big);
        edited.body.push(Statement::Set(other.clone(), bigint("1")));
        body.push(Statement::Set(next.clone(), binary("add", update, Expr::Get(other.clone()))));
        body.push(Statement::Set(other, read.clone()));
        body.push(Statement::Set(acc, Expr::Get(next)));
    } else {
        body.push(Statement::Set(acc, update));
    }
    let index = if rng.random_range(0..4) == 0 { binary("sub", Expr::Index, bigint("1")) } else { Expr::Index };
    let negative = Expr::Call("lt".into(), vec![index.clone(), bigint("0")], Bool);
    let absolute = Expr::Call("select".into(), vec![negative, binary("sub", bigint("0"), index.clone()), index], Big);
    let bound = Expr::Call("to_control".into(), vec![absolute], Control);
    edited.body.push(Statement::Loop(counter, bound, body));
    edited.result = read;

    checked_edit(&edited, budget)
}

/// Build a complete proposal before asking for any constants or visible scores.
/// Inputs contain only typed syntax and independent per-step seeds. A failed
/// final edit must never fall back to fitting an intermediate structure.
pub fn edit_chain(parent: &Program, steps: &[(&str, u64)], budget: usize) -> Result<Vec<String>, String> {
    if !(2..=3).contains(&steps.len()) || budget > 128 {
        return Err("invalid coordinated edit depth or budget".into());
    }
    let mut program = parent.clone();
    let mut path = Vec::with_capacity(steps.len());
    for &(kind, seed) in steps {
        let source = match kind {
            "expression" => edit(&program, seed, 16)?,
            "insert" => accumulator_edit(&program, seed, budget)?,
            "refine" => refined_accumulator_edit(&program, seed, budget)?,
            _ => return Err("unknown coordinated edit".into()),
        };
        if source == program.source {
            return Err("unchanged edit".into());
        }
        if source == parent.source || path.contains(&source) {
            return Err("duplicate edit".into());
        }
        program = parse(&source, true)?;
        checked_edit(&program, budget)?;
        path.push(source);
    }
    crate::fit::dependence::validate(&program)?;
    Ok(path)
}

fn checked_edit(edited: &Program, budget: usize) -> Result<String, String> {
    let program = parse(&canonical_source(edited), true)?;
    let tokens = encode(&program)?;
    if tokens.len() > budget {
        return Err("accumulator edit exceeds token budget".into());
    }
    let mut round_trip = Prefix::new(tokens.len());
    for token in tokens {
        round_trip.consume(token)?;
    }
    round_trip.finish()
}

fn reads(expr: &Expr, live: &mut BTreeSet<String>) {
    match expr {
        Expr::Get(name) => { live.insert(name.clone()); }
        Expr::Call(_, args, _) => args.iter().for_each(|e| reads(e, live)),
        _ => {}
    }
}

fn reaching_updates(body: &[Statement], live: &mut BTreeSet<String>, in_loop: bool,
                    path: &mut Vec<usize>, updates: &mut BTreeSet<Vec<usize>>) {
    for (i, s) in body.iter().enumerate().rev() {
        path.push(i);
        match s {
            Statement::Set(name, expr) if live.remove(name) => {
                if in_loop {
                    updates.insert(path.clone());
                }
                reads(expr, live);
            }
            Statement::If(condition, then, otherwise) => {
                let mut branch = live.clone();
                path.push(0);
                reaching_updates(then, live, in_loop, path, updates);
                path.pop();
                path.push(1);
                reaching_updates(otherwise, &mut branch, in_loop, path, updates);
                path.pop();
                live.extend(branch);
                reads(condition, live);
            }
            Statement::Loop(counter, bound, nested) => {
                live.remove(counter); // Updated by the loop itself, also on zero iterations.
                loop {
                    let mut before = live.clone();
                    reaching_updates(nested, &mut before, true, path, updates);
                    before.remove(counter);
                    let len = live.len();
                    live.extend(before); // Zero iterations and the back edge both reach the exit.
                    if len == live.len() {
                        break;
                    }
                }
                reads(bound, live);
            }
            _ => {}
        }
        path.pop();
    }
}

fn output_updates(p: &Program) -> BTreeSet<Vec<usize>> {
    let mut live = BTreeSet::new();
    reads(&p.result, &mut live);
    let mut updates = BTreeSet::new();
    reaching_updates(&p.body, &mut live, false, &mut Vec::new(), &mut updates);
    updates
}

// The path comes from reaching_updates. Return the enclosing loop counter too.
fn assignment_at<'a>(body: &'a mut [Statement], path: &[usize], counter: &'a str)
    -> (&'a str, &'a mut Expr, &'a str) {
    match &mut body[path[0]] {
        Statement::Set(name, expr) => (name, expr, counter),
        Statement::Loop(name, _, nested) => assignment_at(nested, &path[1..], name),
        Statement::If(_, then, otherwise) =>
            assignment_at(if path[1] == 0 { then } else { otherwise }, &path[2..], counter),
    }
}

/// Refine an existing output-reaching loop, retaining the established insertion as a fallback.
pub fn refined_accumulator_edit(p: &Program, seed: u64, budget: usize) -> Result<String, String> {
    let mut rng = StdRng::seed_from_u64(seed);
    if let Some(edited) = adapt_accumulator(p, &mut rng) {
        if let Ok(source) = checked_edit(&edited, budget) {
            return Ok(source);
        }
    }
    accumulator_edit(p, seed, budget)
}

fn adapt_accumulator(p: &Program, rng: &mut StdRng) -> Option<Program> {
    let updates = output_updates(p);
    if updates.is_empty() { return None; }
    let path = updates.iter().nth(rng.random_range(0..updates.len().min(8)))?;
    let mut edited = p.clone();
    let (name, expr, counter) = assignment_at(&mut edited.body, path, "");
    if p.locals[name] != Big { return None; }
    let slot = Expr::Param(p.parameters.len());
    let add = |left, right| Expr::Call("add".into(), vec![left, right], Big);
    match rng.random_range(0..4) {
        0 => {
            let name = name.to_owned();
            let initial = add(Expr::Get(name.clone()), slot);
            edited.body.insert(path[0], Statement::Set(name, initial));
        }
        1 => *expr = add(expr.clone(), slot),
        2 => {
            let index = Expr::Call("to_bigint".into(), vec![Expr::Get(counter.into())], Big);
            *expr = add(expr.clone(), Expr::Call("mul".into(), vec![slot, index], Big));
        }
        _ => {
            let first = Expr::Call("control.lt".into(), vec![Expr::Get(counter.into()), Expr::Control(1)], Bool);
            let delta = Expr::Call("select".into(), vec![first, slot, Expr::Int("0".into())], Big);
            *expr = add(expr.clone(), delta);
        }
    }
    // A local can later feed a condition or loop bound, including via a back edge.
    crate::fit::dependence::validate(&edited).ok()?;
    Some(edited)
}

/// Both executions use the same frozen binding, original visible indices and
/// ordinary rules. An unreachable assignment or a trap supplies no witness.
pub fn stateful_witness(p: &Program, indices: &[String], runtime: &mut crate::runtime::Runtime, rules: &crate::runtime::Rules)
    -> Result<Option<(String, String, String)>, String> {
    let updates = output_updates(p);
    if updates.is_empty() || indices.is_empty() {
        return Ok(None);
    }
    let indices: Vec<_> = indices.iter().step_by(indices.len().div_ceil(5)).cloned().collect();
    let mut execute = |program: &Program| {
        let mut exe = crate::lowering::lower(program)?;
        exe.rules = rules.clone();
        let answers = runtime.run(&exe, &indices)?;
        if answers.iter().any(|answer| answer.outcome == "worker_failure") {
            return Err("loop witness worker interrupted".to_owned());
        }
        Ok(answers)
    };
    let original = execute(p)?;
    for path in updates.iter().take(8) {
        let mut neutral = p.clone();
        let (name, expr, _) = assignment_at(&mut neutral.body, path, "");
        *expr = Expr::Get(name.into());
        let changed = execute(&neutral)?;
        for (a, b) in original.iter().zip(changed) {
            if let (Some(x), Some(y)) = (&a.value, b.value) {
                if *x != y {
                    return Ok(Some((a.index.clone(), x.clone(), y)));
                }
            }
        }
    }
    Ok(None)
}

#[cfg(test)]
mod mask_tests {
    use super::*;
    #[test]
    fn masks_match_advancing_the_reference_stack() {
        fn compare(state: &Prefix) {
            let expected: Vec<_> = state.choices().into_iter().filter(|s| {
                let mut next = state.clone();
                next.advance(s);
                assert_eq!(next.min_tokens() + 1, state.min_tokens() + Prefix::extra(s), "{s}");
                assert_eq!(next.min_tokens() == 0, *s == "eos", "{s}");
                next.min_tokens() <= next.remaining
            }).map(id).collect();
            assert_eq!(state.allowed(), expected);
        }
        for seed in 0..125 {
            let mut rng = StdRng::seed_from_u64(seed);
            let mut state = Prefix::new(4 + seed as usize);
            while !state.done() {
                compare(&state);
                let allowed = state.allowed();
                state.consume(allowed[rng.random_range(0..allowed.len())]).unwrap();
            }
            compare(&state);
            assert!(state.finish().is_ok());
        }
        let p = parse("(program (local $b bigint) (local $c control) (loop $c (to_control $index) (set $b (add (param.get p0) (param.get p0)))) (return (get $b)))", true).unwrap();
        let tokens = encode(&p).unwrap();
        let mut state = Prefix::new(tokens.len());
        for token in tokens { compare(&state); state.consume(token).unwrap(); }
        assert_eq!(state.finish().unwrap(), p.source);
    }
}


pub const COST_VERSION: &str = "oeis-writer-bits/v1";

/// Text bits keep the exact bit length, including the final non-byte-aligned gamma code.
pub fn encode_bits(source: &str, assignment: &[String]) -> Result<String, String> {
    use std::fmt::Write;
    let (program, _) = crate::score::grounded(source, assignment)?;
    if program.source != source || program.parameters.len() != assignment.len() {
        return Err("noncanonical structure or assignment length".into());
    }
    let mut bits = String::new();
    for token in encode(&program)? {
        write!(bits, "{token:06b}").unwrap();
    }
    for literal in assignment {
        let negative = literal.starts_with('-');
        let magnitude = literal.strip_prefix('-').unwrap_or(literal);
        let n = magnitude.parse::<dashu_int::UBig>().map_err(|_| "invalid integer")?;
        if n.to_string() != magnitude || (negative && magnitude == "0") {
            return Err("noncanonical integer".into());
        }
        let binary = format!("{:b}", n + 1u8);
        bits.push(if negative { '1' } else { '0' });
        bits.extend(std::iter::repeat_n('0', binary.len() - 1));
        bits.push_str(&binary);
    }
    Ok(bits)
}

pub fn decode_bits(mut bits: &str) -> Result<(String, Vec<String>), String> {
    use dashu_int::UBig;
    if !bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
        return Err("invalid bit".into());
    }
    let mut prefix = Prefix::new(bits.len() / 6);
    while !prefix.done() {
        let token = bits.get(..6).ok_or("truncated token")?;
        prefix.consume(usize::from_str_radix(token, 2).unwrap())?;
        bits = &bits[6..];
    }
    let source = prefix.finish()?;
    let mut values = Vec::new();
    for _ in 0..prefix.slots {
        let negative = bits.as_bytes().first().ok_or("missing sign")? == &b'1';
        bits = &bits[1..];
        let zeros = bits.find('1').ok_or("missing gamma")?;
        let end = 2 * zeros + 1;
        let code = bits.get(zeros..end).ok_or("truncated gamma")?;
        let n = UBig::from_str_radix(code, 2).map_err(|_| "invalid gamma")? - 1u8;
        if negative && n == UBig::ZERO {
            return Err("negative zero".into());
        }
        values.push(if negative { format!("-{n}") } else { n.to_string() });
        bits = &bits[end..];
    }
    if !bits.is_empty() {
        return Err("trailing bits".into());
    }
    crate::score::grounded(&source, &values)?;
    Ok((source, values))
}
