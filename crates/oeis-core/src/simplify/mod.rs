//! Deterministic typed rewrites. Frozen slot values are guards, never new writer literals.
mod arithmetic;
mod branches;
mod casts;
mod locals;

use crate::{
    grammar,
    language::{canonical_source, parse, Expr, Program, Statement},
};
use serde::Serialize;
use std::collections::BTreeSet;

pub const VERSION: &str = "typed-rewrite/v3";
pub const RULES: &[&str] = &[
    "compare",
    "branch",
    "select",
    "add-zero",
    "multiply",
    "cancel",
    "commute",
    "cast-round-trip",
    "dead-store",
    "identity-store",
    "dead-loop",
    "compact",
];

#[derive(Serialize)]
pub struct Normalized {
    pub version: &'static str,
    pub rules: Vec<String>,
    pub trace: Vec<String>,
    pub structure: String,
    /// Fitting route of the input before any rewrite.
    pub raw_fast_path: bool,
    /// Original slot ordinal for each surviving canonical slot.
    pub slot_map: Vec<usize>,
    pub assignment: Option<Vec<String>>,
}

pub(super) struct Pass<'a> {
    rules: Vec<String>,
    binding: Option<&'a [String]>,
    slot_ranks: Vec<usize>,
    trace: Vec<String>,
}

impl Pass<'_> {
    fn enabled(&self, name: &str) -> bool {
        self.rules.iter().any(|s| s == name)
    }
    fn record(&mut self, name: &str) {
        self.trace.push(name.to_owned());
    }

    fn integer<'a>(&'a self, expr: &'a Expr) -> Option<&'a str> {
        match expr {
            Expr::Int(n) => Some(n),
            Expr::Param(p) => self.binding?.get(*p).map(String::as_str),
            _ => None,
        }
    }

    fn in_control_range(&self, e: &Expr) -> bool {
        matches!(e, Expr::Call(op, _, _) if op=="to_bigint")
            || self
                .integer(e)
                .is_some_and(|v| v.parse::<i32>().is_ok_and(|n| n >= 0))
    }

    // Resource differences are measured separately in the paired execution.
    // Never statically discard or reorder a possible language error.
    fn total(&self, e: &Expr) -> bool {
        if let Expr::Call(op, args, _) = e {
            args.iter().all(|a| self.total(a))
                && match op.as_str() {
                    "to_control" => self.in_control_range(&args[0]),
                    "increment" => matches!(args[0], Expr::Control(n) if n < i32::MAX as u32),
                    _ => true,
                }
        } else {
            true
        }
    }

    fn expr(&mut self, e: &mut Expr) {
        let Expr::Call(op, args, _) = e else { return };
        for child in args.iter_mut() {
            self.expr(child);
        }
        for family in [
            branches::expression,
            arithmetic::expression,
            casts::expression,
        ] {
            if let Some((rule, replacement)) = family(self, op, args) {
                *e = replacement;
                self.record(rule);
                return;
            }
        }
    }

    fn body(&mut self, body: &mut Vec<Statement>) {
        let mut out = Vec::new();
        for mut stmt in std::mem::take(body) {
            match &mut stmt {
                Statement::Set(_, e) => self.expr(e),
                Statement::Loop(_, e, b) => {
                    self.expr(e);
                    self.body(b);
                }
                Statement::If(c, a, b) => {
                    self.expr(c);
                    self.body(a);
                    self.body(b);
                    if self.enabled("branch") {
                        if let Expr::Bool(choice) = c {
                            out.append(if *choice { a } else { b });
                            self.record("branch");
                            continue;
                        }
                    }
                }
            }
            out.push(stmt);
        }
        *body = out;
    }
}

fn slots(e: &mut Expr, order: &mut Vec<usize>) {
    match e {
        Expr::Param(p) => {
            if !order.contains(p) {
                order.push(*p);
            }
            *p = order.iter().position(|n| n == p).unwrap();
        }
        Expr::Call(_, args, _) => {
            for a in args {
                slots(a, order);
            }
        }
        _ => (),
    }
}

fn body_slots(body: &mut [Statement], order: &mut Vec<usize>) {
    for stmt in body {
        match stmt {
            Statement::Set(_, e) => slots(e, order),
            Statement::Loop(_, e, b) => {
                slots(e, order);
                body_slots(b, order);
            }
            Statement::If(e, a, b) => {
                slots(e, order);
                body_slots(a, order);
                body_slots(b, order);
            }
        }
    }
}

pub fn normalize(
    source: &str,
    selected: Option<&[String]>,
    binding: Option<&[String]>,
) -> Result<Normalized, String> {
    let mut result = normalize_once(source, selected, binding)?;
    let mut renumbered = result.slot_map.windows(2).any(|p| p[0] > p[1]);
    while renumbered {
        let next = normalize_once(&result.structure, selected, result.assignment.as_deref())?;
        if next.structure == result.structure {
            break;
        }
        renumbered = next.slot_map.windows(2).any(|p| p[0] > p[1]);
        result.slot_map = next.slot_map.iter().map(|&i| result.slot_map[i]).collect();
        result.structure = next.structure;
        result.assignment = next.assignment;
        result.trace.extend(next.trace);
    }
    Ok(result)
}

fn normalize_once(
    source: &str,
    selected: Option<&[String]>,
    binding: Option<&[String]>,
) -> Result<Normalized, String> {
    let mut p: Program = parse(source, true)?;
    grammar::encode(&p)?;
    if let Some(values) = binding {
        crate::score::grounded(&p.source, values)?;
    }
    if let Some(names) = selected {
        if let Some(name) = names.iter().find(|s| !RULES.contains(&s.as_str())) {
            return Err(format!("unknown rewrite rule {name}"));
        }
    }
    let rules = RULES
        .iter()
        .filter(|n| selected.is_none_or(|ss| ss.iter().any(|s| s == **n)))
        .map(|n| n.to_string())
        .collect();
    let mut pass = Pass {
        rules,
        binding,
        slot_ranks: Vec::new(),
        trace: Vec::new(),
    };
    let raw_fast_path = crate::fit::fast_path(&p);
    loop {
        if p.parameters.len() > 1 && pass.enabled("commute") {
            pass.slot_ranks = arithmetic::slot_ranks(&p, &pass);
        }
        let before = pass.trace.len();
        pass.body(&mut p.body);
        pass.expr(&mut p.result);
        let mut live = BTreeSet::new();
        locals::reads(&p.result, &mut live);
        locals::prune(&mut p.body, &mut live, &mut pass);
        if pass.trace.len() == before {
            break;
        }
    }
    if pass.enabled("compact") {
        let mut used = BTreeSet::new();
        locals::mentions(&p.body, &mut used);
        locals::reads(&p.result, &mut used);
        let before = p.locals.len();
        p.locals.retain(|n, _| used.contains(n));
        if before != p.locals.len() {
            pass.record("compact");
        }
    }
    let mut slot_map = Vec::new();
    body_slots(&mut p.body, &mut slot_map);
    slots(&mut p.result, &mut slot_map);
    if pass.enabled("compact") && slot_map != p.parameters {
        pass.record("compact");
    }
    let output = parse(&canonical_source(&p), true)?;
    grammar::encode(&output)?;
    let assignment = binding.map(|values| slot_map.iter().map(|i| values[*i].clone()).collect());
    Ok(Normalized {
        version: VERSION,
        rules: pass.rules,
        trace: pass.trace,
        structure: output.source,
        raw_fast_path,
        assignment,
        slot_map,
    })
}
