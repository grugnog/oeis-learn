//! Bounded typed logical source. This parser never accepts arbitrary WAT.
use dashu_int::IBig;
use std::collections::{BTreeMap, BTreeSet};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Type {
    Big,
    Control,
    Bool,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Expr {
    Index,
    Int(String),
    Control(u32),
    Param(usize),
    Get(String),
    Bool(bool),
    Call(String, Vec<Expr>, Type),
}
impl Expr {
    pub fn kind(&self, locals: &BTreeMap<String, Type>) -> Type {
        match self {
            Self::Index | Self::Int(_) | Self::Param(_) => Type::Big,
            Self::Control(_) => Type::Control,
            Self::Bool(_) => Type::Bool,
            Self::Get(s) => locals[s],
            Self::Call(_, _, t) => *t,
        }
    }
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Statement {
    Set(String, Expr),
    If(Expr, Vec<Statement>, Vec<Statement>),
    Loop(String, Expr, Vec<Statement>),
}
#[derive(Clone, Debug)]
pub struct Program {
    pub locals: BTreeMap<String, Type>,
    pub body: Vec<Statement>,
    pub result: Expr,
    pub parameters: Vec<usize>,
    pub source: String,
}
#[derive(Clone, Debug)]
enum S {
    Atom(String),
    List(Vec<S>),
}
impl S {
    fn atom(&self) -> Result<&str, String> {
        match self {
            Self::Atom(s) => Ok(s),
            _ => Err("invalid_source".into()),
        }
    }
    fn list(&self) -> Result<&[S], String> {
        match self {
            Self::List(s) => Ok(s),
            _ => Err("invalid_source".into()),
        }
    }
}
fn read(tokens: &[&str], pos: &mut usize, depth: usize) -> Result<S, String> {
    if depth > 256 {
        return Err("invalid_source".into());
    }
    let t = *tokens.get(*pos).ok_or("invalid_source")?;
    *pos += 1;
    if t == ")" {
        return Err("invalid_source".into());
    }
    if t != "(" {
        return Ok(S::Atom(t.into()));
    }
    let mut items = Vec::new();
    while tokens.get(*pos) != Some(&")") {
        items.push(read(tokens, pos, depth + 1)?);
    }
    *pos += 1;
    if items.is_empty() {
        return Err("invalid_source".into());
    }
    Ok(S::List(items))
}
struct Checker {
    names: BTreeMap<String, String>,
    locals: BTreeMap<String, Type>,
    params: Vec<usize>,
    allow_params: bool,
}
impl Checker {
    fn expression(&mut self, node: &S) -> Result<Expr, String> {
        if matches!(node,S::Atom(s) if s=="$index") {
            return Ok(Expr::Index);
        }
        let xs = node.list()?;
        let op = xs[0].atom()?;
        let args = &xs[1..];
        if op == "int" && args.len() == 1 {
            let s = args[0].atom()?;
            let value: IBig = s.parse().map_err(|_| "invalid integer")?;
            if value.to_string() != s {
                return Err("noncanonical integer".into());
            }
            return Ok(Expr::Int(s.into()));
        }
        if op == "control" && args.len() == 1 {
            let s = args[0].atom()?;
            let n = s.parse::<u32>().map_err(|_| "invalid_source")?;
            if n > i32::MAX as u32 {
                return Err("invalid_source".into());
            }
            return Ok(Expr::Control(n));
        }
        if op == "param.get" && args.len() == 1 && self.allow_params {
            let s = args[0].atom()?;
            let p = s
                .strip_prefix('p')
                .ok_or("invalid slot")?
                .parse::<usize>()
                .map_err(|_| "invalid slot")?;
            if !self.params.contains(&p) {
                self.params.push(p);
            }
            let canonical = self.params.iter().position(|id| *id == p).unwrap();
            return Ok(Expr::Param(canonical));
        }
        if op == "get" && args.len() == 1 {
            let name = args[0].atom()?;
            return Ok(Expr::Get(
                self.names.get(name).ok_or("unknown local")?.clone(),
            ));
        }
        if (op == "true" || op == "false") && args.is_empty() {
            return Ok(Expr::Bool(op == "true"));
        }
        let expressions = args
            .iter()
            .map(|a| self.expression(a))
            .collect::<Result<Vec<_>, _>>()?;
        let ts = expressions
            .iter()
            .map(|e| e.kind(&self.locals))
            .collect::<Vec<_>>();
        use Type::*;
        let out = match (op, ts.as_slice()) {
            ("add" | "sub" | "mul", [Big, Big]) => Big,
            ("eq" | "lt" | "le", [Big, Big]) => Bool,
            ("to_control", [Big]) => Control,
            ("to_bigint", [Control]) => Big,
            ("increment", [Control]) => Control,
            ("control.lt", [Control, Control]) => Bool,
            ("select", [Bool, a, b]) if a == b => *a,
            _ => return Err("invalid_source".into()),
        };
        Ok(Expr::Call(op.into(), expressions, out))
    }
    fn statements(
        &mut self,
        nodes: &[S],
        counters: &BTreeSet<String>,
    ) -> Result<Vec<Statement>, String> {
        let mut out = Vec::new();
        for node in nodes {
            let xs = node.list()?;
            let op = xs[0].atom()?;
            let args = &xs[1..];
            out.push(match op {
                "set" if args.len() == 2 => {
                    let name = self
                        .names
                        .get(args[0].atom()?)
                        .ok_or("unknown local")?
                        .clone();
                    let name = name.as_str();
                    let e = self.expression(&args[1])?;
                    if counters.contains(name)
                        || self.locals.get(name) != Some(&e.kind(&self.locals))
                    {
                        return Err("invalid_source".into());
                    }
                    Statement::Set(name.into(), e)
                }
                "if" if args.len() == 3 => {
                    let cond = self.expression(&args[0])?;
                    let a = args[1].list()?;
                    let b = args[2].list()?;
                    if cond.kind(&self.locals) != Type::Bool
                        || a[0].atom()? != "then"
                        || b[0].atom()? != "else"
                    {
                        return Err("invalid_source".into());
                    }
                    Statement::If(
                        cond,
                        self.statements(&a[1..], counters)?,
                        self.statements(&b[1..], counters)?,
                    )
                }
                "loop" if args.len() >= 2 => {
                    let name = self
                        .names
                        .get(args[0].atom()?)
                        .ok_or("unknown counter")?
                        .clone();
                    let name = name.as_str();
                    let bound = self.expression(&args[1])?;
                    if self.locals.get(name) != Some(&Type::Control)
                        || counters.contains(name)
                        || bound.kind(&self.locals) != Type::Control
                    {
                        return Err("invalid_source".into());
                    }
                    let mut nested = counters.clone();
                    nested.insert(name.into());
                    Statement::Loop(name.into(), bound, self.statements(&args[2..], &nested)?)
                }
                _ => return Err("invalid_source".into()),
            });
        }
        Ok(out)
    }
}
pub fn parse(source: &str, allow_parameters: bool) -> Result<Program, String> {
    if !source.is_ascii() {
        return Err("invalid_source".into());
    }
    let expanded = source.replace('(', " ( ").replace(')', " ) ");
    let tokens = expanded.split_whitespace().collect::<Vec<_>>();
    let mut pos = 0;
    let tree = read(&tokens, &mut pos, 0)?;
    let xs = tree.list()?;
    if pos != tokens.len() || xs[0].atom()? != "program" {
        return Err("invalid_source".into());
    }
    let mut c = Checker {
        names: BTreeMap::new(),
        locals: BTreeMap::new(),
        params: Vec::new(),
        allow_params: allow_parameters,
    };
    let mut at = 1;
    while at < xs.len() {
        let item = xs[at].list()?;
        if item[0].atom()? != "local" {
            break;
        }
        if item.len() != 3 {
            return Err("invalid_source".into());
        }
        let name = item[1].atom()?;
        let (typ, prefix) = match item[2].atom()? {
            "bigint" => (Type::Big, "$b"),
            "control" => (Type::Control, "$c"),
            "bool" => (Type::Bool, "$q"),
            _ => return Err("invalid local type".into()),
        };
        if name == "$index"
            || !name.starts_with('$')
            || name.len() < 2
            || !name[1..]
                .bytes()
                .all(|b| b.is_ascii_alphanumeric() || b == b'_')
        {
            return Err("invalid local name".into());
        }
        let canonical = format!(
            "{prefix}{}",
            c.locals.values().filter(|t| **t == typ).count()
        );
        if c.names
            .insert(name.to_string(), canonical.clone())
            .is_some()
        {
            return Err("duplicate local".into());
        }
        c.locals.insert(canonical, typ);
        at += 1;
    }
    if at >= xs.len() {
        return Err("invalid_source".into());
    }
    let last = xs.last().unwrap().list()?;
    if last.len() != 2 || last[0].atom()? != "return" {
        return Err("invalid_source".into());
    }
    let body = c.statements(&xs[at..xs.len() - 1], &BTreeSet::new())?;
    let result = c.expression(&last[1])?;
    if result.kind(&c.locals) != Type::Big {
        return Err("invalid_source".into());
    }
    let mut program = Program {
        locals: c.locals,
        body,
        result,
        parameters: (0..c.params.len()).collect(),
        source: String::new(),
    };
    program.source = canonical_source(&program);
    Ok(program)
}

pub fn expression_source(e: &Expr) -> String {
    match e {
        Expr::Index => "$index".into(),
        Expr::Int(n) => format!("(int {n})"),
        Expr::Control(n) => format!("(control {n})"),
        Expr::Param(p) => format!("(param.get p{p})"),
        Expr::Get(n) => format!("(get {n})"),
        Expr::Bool(b) => (if *b { "(true)" } else { "(false)" }).into(),
        Expr::Call(op, args, _) => format!(
            "({op} {})",
            args.iter()
                .map(expression_source)
                .collect::<Vec<_>>()
                .join(" ")
        ),
    }
}
pub fn statement_source(s: &Statement) -> String {
    let body = |xs: &[Statement]| {
        xs.iter()
            .map(statement_source)
            .collect::<Vec<_>>()
            .join(" ")
    };
    match s {
        Statement::Set(n, e) => format!("(set {n} {})", expression_source(e)),
        Statement::If(e, a, b) => format!(
            "(if {} (then {}) (else {}))",
            expression_source(e),
            body(a),
            body(b)
        ),
        Statement::Loop(n, e, xs) => format!("(loop {n} {} {})", expression_source(e), body(xs)),
    }
}
pub fn canonical_source(p: &Program) -> String {
    let mut items = Vec::new();
    let mut locals: Vec<_> = p.locals.iter().collect();
    locals.sort_by_key(|(name, _)| (name.as_bytes()[1], name[2..].parse::<usize>().unwrap()));
    for (name, typ) in locals {
        let typ = match typ {
            Type::Big => "bigint",
            Type::Control => "control",
            Type::Bool => "bool",
        };
        items.push(format!("(local {name} {typ})"));
    }
    items.extend(p.body.iter().map(statement_source));
    items.push(format!("(return {})", expression_source(&p.result)));
    format!("(program {})", items.join(" "))
}
