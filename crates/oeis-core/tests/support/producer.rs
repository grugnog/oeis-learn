//! Conditional visible disagreement for review. No production caller.
//! See specs/008-expand-program-discovery/proofs.md for the induction and limits.
use oeis_core::{
    catalog::Prompt,
    identity,
    language::{parse, Expr, Program, Statement, Type},
    lowering::Lowered,
    GUEST,
};
use serde::{Deserialize, Serialize};
use std::collections::{BTreeMap, HashMap};

pub const VERSION: &str = "visible-residue/v1";

/// The frozen binding contains the complete program, including ordered stores.
/// Local vectors follow the canonical local name order of Program::locals.
#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Certificate {
    pub version: String,
    pub binding: Vec<u8>,
    pub prompt: Vec<u8>,
    pub revision: String,
    pub index: String,
    pub modulus: u32,
    pub residue: u32,
    pub loops: Vec<LoopWitness>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct LoopWitness {
    pub ordinal: usize,
    pub count: u32,
    pub initial: Vec<u32>,
    /// First equal state and the number of updates between equal states.
    pub cycle: Option<(u32, u32)>,
    pub terminal: Vec<u32>,
}

pub struct Filter {
    binding: Vec<u8>,
    program: Program,
}

impl Filter {
    /// Pin the reviewed semantics and re-lower the exact ordered assignment.
    pub fn prepare(
        structure: &str,
        assignment: &[String],
        exe: &Lowered,
        guest: &[u8],
    ) -> Option<Self> {
        if guest != GUEST {
            return None;
        }
        let binding = identity::binding(structure, assignment, exe, guest).ok()?;
        let fields = identity::decode("binding/v1", &binding).ok()?;
        if fields[4] != b"oeis-wasm-lowering/v1"
            || fields[8] != b"oeis-wasmtime-51/v1"
            || fields[3].len() > 16_384
        {
            return None;
        }
        let program = parse(std::str::from_utf8(fields[3]).ok()?, false).ok()?;
        if program.locals.len() > 64 {
            return None;
        }
        Some(Self { binding, program })
    }

    /// A proof concerns exactly one required visible position of a non-origin.
    /// None always defers to ordinary execution, even on arithmetic agreement.
    pub fn exclude(
        &self,
        origins: &[String],
        target: &Prompt,
        index: &str,
        modulus: u32,
    ) -> Option<Certificate> {
        if origins.is_empty()
            || origins.contains(&target.entry)
            || target.revision.is_empty()
            || target.terms.len() > 20
            || !matches!(modulus, 2 | 3 | 5 | 7)
        {
            return None;
        }
        let (_, expected) = target.terms.iter().find(|(i, _)| i == index)?;
        let prompt = identity::prompt(
            &target.entry,
            "visible-first-half-up-to-20/v1",
            &target.terms,
        )
        .ok()?;
        let mut state = State {
            index,
            reduced: reduce(index, modulus),
            modulus,
            locals: self
                .program
                .locals
                .keys()
                .map(|s| (s.as_str(), 0))
                .collect(),
            remaining: 65_536,
        };
        let mut loops = vec![];
        for (ordinal, stmt) in self.program.body.iter().enumerate() {
            match stmt {
                Statement::Set(name, expr) => {
                    let value = match self.program.locals[name] {
                        Type::Control => state.bound(expr)?,
                        Type::Big => state.arithmetic(expr)?,
                        Type::Bool => return None,
                    };
                    *state.locals.get_mut(name.as_str())? = value;
                }
                Statement::Loop(counter, limit, body) => {
                    // Even a dead body must be in the reviewed fragment.
                    for step in body {
                        let Statement::Set(name, expr) = step else {
                            return None;
                        };
                        if self.program.locals[name] != Type::Big {
                            return None;
                        }
                        state.arithmetic(expr)?;
                    }
                    let count = state.bound(limit)?;
                    loops.push(state.run_loop(ordinal, counter, count, body)?);
                }
                Statement::If(..) => return None,
            }
        }
        let residue = state.arithmetic(&self.program.result)?;
        if reduce(expected, modulus) == residue {
            return None;
        }
        Some(Certificate {
            version: VERSION.into(),
            binding: self.binding.clone(),
            prompt,
            revision: target.revision.clone(),
            index: index.into(),
            modulus,
            residue,
            loops,
        })
    }
}

// Inputs are canonical decimals validated by the prompt codec or typed parser.
// Reduce digits directly so no coefficient or index must fit a machine word.
fn reduce(n: &str, m: u32) -> u32 {
    let magnitude = n
        .trim_start_matches('-')
        .bytes()
        .fold(0, |r, d| (10 * r + u32::from(d - b'0')) % m);
    if n.starts_with('-') {
        (m - magnitude) % m
    } else {
        magnitude
    }
}

struct State<'a> {
    index: &'a str,
    reduced: u32,
    modulus: u32,
    locals: BTreeMap<&'a str, u32>,
    remaining: usize,
}

impl State<'_> {
    // The type checker admits only control reads here. Bounds are evaluated
    // outside a loop body, with all control locals restored to exact values.
    fn bound(&self, e: &Expr) -> Option<u32> {
        let n = match e {
            Expr::Control(n) => *n,
            Expr::Get(name) => *self.locals.get(name.as_str())?,
            Expr::Call(op, args, _) if op == "increment" => self.bound(&args[0])?.checked_add(1)?,
            Expr::Call(op, args, _) if op == "to_control" => match &args[0] {
                Expr::Index => self.index.parse().ok()?,
                Expr::Int(n) => n.parse().ok()?,
                _ => return None,
            },
            _ => return None,
        };
        (n <= i32::MAX as u32).then_some(n)
    }

    fn arithmetic(&self, e: &Expr) -> Option<u32> {
        let m = self.modulus;
        match e {
            Expr::Index => Some(self.reduced),
            Expr::Int(n) => Some(reduce(n, m)),
            Expr::Control(n) => Some(n % m),
            Expr::Get(name) => Some(self.locals.get(name.as_str())? % m),
            Expr::Call(op, args, _) => match (op.as_str(), args.as_slice()) {
                ("to_bigint", [arg]) => self.arithmetic(arg),
                ("add", [a, b]) => Some((self.arithmetic(a)? + self.arithmetic(b)?) % m),
                ("sub", [a, b]) => Some((self.arithmetic(a)? + m - self.arithmetic(b)?) % m),
                ("mul", [a, b]) => Some(self.arithmetic(a)? * self.arithmetic(b)? % m),
                _ => None,
            },
            _ => None,
        }
    }

    fn run_loop(
        &mut self,
        ordinal: usize,
        counter: &str,
        count: u32,
        body: &[Statement],
    ) -> Option<LoopWitness> {
        let initial = self.locals.values().copied().collect();
        let mut seen = HashMap::new();
        let mut cycle = None;
        let mut j = 0;
        while j < count {
            *self.locals.get_mut(counter)? = j % self.modulus;
            if cycle.is_none() {
                // Scope the table to this exact loop invocation. The counter
                // phase is part of the key, even for a seemingly invariant body.
                let key: Vec<_> = self.locals.values().copied().collect();
                if let Some(&start) = seen.get(&key) {
                    let period = j - start;
                    cycle = Some((start, period));
                    j = count - (count - j) % period;
                    if j == count {
                        break;
                    }
                } else {
                    if seen.len() >= 4096 {
                        return None;
                    }
                    seen.try_reserve(1).ok()?;
                    seen.insert(key, j);
                }
            }
            self.remaining = self.remaining.checked_sub(1 + body.len())?;
            for stmt in body {
                let Statement::Set(name, expr) = stmt else {
                    return None;
                };
                let value = self.arithmetic(expr)?;
                *self.locals.get_mut(name.as_str())? = value;
            }
            j += 1;
        }
        *self.locals.get_mut(counter)? = count;
        let terminal = self.locals.values().copied().collect();
        Some(LoopWitness {
            ordinal,
            count,
            initial,
            cycle,
            terminal,
        })
    }
}
