//! A second implementation for checking published witnesses. No cycle search.
//! Keep exact control values and arbitrary precision operands. Reduce bigint
//! stores after each assignment. The producer instead reduces every operation.
use super::producer::{Certificate, LoopWitness};
use dashu_int::IBig;
use oeis_core::{
    catalog::Prompt,
    identity,
    language::{parse, Expr, Program, Statement, Type},
    lowering::Lowered,
    GUEST,
};
use std::collections::BTreeMap;

type State = BTreeMap<String, IBig>;

fn residue(n: &IBig, modulus: u32) -> Option<u32> {
    let rem = i32::try_from(n % &IBig::from(modulus)).ok()?;
    Some(rem.rem_euclid(modulus as i32) as u32)
}

fn control(expr: &Expr, state: &State, index: &IBig) -> Option<u32> {
    let n = match expr {
        Expr::Control(n) => *n,
        Expr::Get(name) => u32::try_from(state.get(name)?).ok()?,
        Expr::Call(op, args, _) if op == "to_control" => match &args[0] {
            Expr::Index => u32::try_from(index).ok()?,
            Expr::Int(value) => value.parse().ok()?,
            _ => return None,
        },
        Expr::Call(op, args, _) if op == "increment" => {
            control(&args[0], state, index)?.checked_add(1)?
        }
        _ => return None,
    };
    (n <= i32::MAX as u32).then_some(n)
}

fn integer(expr: &Expr, state: &State, index: &IBig) -> Option<IBig> {
    match expr {
        Expr::Index => Some(index.clone()),
        Expr::Int(n) => n.parse().ok(),
        Expr::Get(name) => state.get(name).cloned(),
        Expr::Call(op, args, _) if op == "to_bigint" => match &args[0] {
            Expr::Control(n) => Some(IBig::from(*n)),
            Expr::Get(name) => state.get(name).cloned(),
            _ => None,
        },
        Expr::Call(op, args, _) if args.len() == 2 => {
            let left = integer(&args[0], state, index)?;
            let right = integer(&args[1], state, index)?;
            match op.as_str() {
                "add" => Some(left + right),
                "mul" => Some(left * right),
                "sub" => Some(left - right),
                _ => None,
            }
        }
        _ => None,
    }
}

struct Replay {
    program: Program,
    index: IBig,
    modulus: u32,
}

fn snapshot(state: &State) -> Option<Vec<u32>> {
    state.values().map(|v| u32::try_from(v).ok()).collect()
}

impl Replay {
    fn step(&self, state: &mut State, body: &[Statement]) -> Option<()> {
        for stmt in body {
            let Statement::Set(name, expr) = stmt else {
                return None;
            };
            if self.program.locals[name] != Type::Big {
                return None;
            }
            let value = integer(expr, state, &self.index)?;
            *state.get_mut(name)? = IBig::from(residue(&value, self.modulus)?);
        }
        Some(())
    }

    fn verify_loop(
        &self,
        state: &mut State,
        counter: &str,
        body: &[Statement],
        witness: &LoopWitness,
    ) -> Option<()> {
        if witness.initial != snapshot(state)? {
            return None;
        }
        let n = witness.count;
        // Validate the allowlist even if the loop does not execute.
        if n == 0 {
            self.step(&mut state.clone(), body)?;
        }
        let run = |s: &mut State, start, stop| {
            for j in start..stop {
                *s.get_mut(counter)? = IBig::from(j);
                self.step(s, body)?;
            }
            *s.get_mut(counter)? = IBig::from(stop);
            Some(())
        };
        match witness.cycle {
            None if n <= 4096 => run(state, 0, n)?,
            Some((start, period)) => {
                let end = start.checked_add(period)?;
                if end > n || end > 4096 || period == 0 || period % self.modulus != 0 {
                    return None;
                }
                run(state, 0, start)?;
                let before = state.clone();
                run(state, start, end)?;
                // Every other component must repeat exactly. The counter
                // differs by a verified multiple of the modulus.
                *state.get_mut(counter)? = IBig::from(start);
                if *state != before {
                    return None;
                }
                run(state, start, start + (n - start) % period)?;
                *state.get_mut(counter)? = IBig::from(n);
            }
            None => return None,
        }
        (witness.terminal == snapshot(state)?).then_some(())
    }

    fn check(self, cert: &Certificate) -> Option<u32> {
        let mut state: State = self
            .program
            .locals
            .keys()
            .map(|name| (name.clone(), IBig::ZERO))
            .collect();
        let mut loops = cert.loops.iter();
        for (ordinal, stmt) in self.program.body.iter().enumerate() {
            match stmt {
                Statement::Set(name, expr) if self.program.locals[name] == Type::Control => {
                    let value = control(expr, &state, &self.index)?;
                    state.insert(name.clone(), IBig::from(value));
                }
                Statement::Set(..) => self.step(&mut state, std::slice::from_ref(stmt))?,
                Statement::Loop(counter, limit, body) => {
                    let witness = loops.next()?;
                    if witness.ordinal != ordinal
                        || witness.count != control(limit, &state, &self.index)?
                    {
                        return None;
                    }
                    self.verify_loop(&mut state, counter, body, witness)?;
                }
                Statement::If(..) => return None,
            }
        }
        if loops.next().is_some() {
            return None;
        }
        residue(
            &integer(&self.program.result, &state, &self.index)?,
            self.modulus,
        )
    }
}

#[allow(clippy::too_many_arguments)]
pub fn verify(
    structure: &str,
    assignment: &[String],
    exe: &Lowered,
    guest: &[u8],
    origins: &[String],
    target: &Prompt,
    index: &str,
    cert: &Certificate,
) -> bool {
    let verify = || {
        if guest != GUEST
            || origins.is_empty()
            || origins.contains(&target.entry)
            || target.revision.is_empty()
            || target.terms.len() > 20
            || cert.version != "visible-residue/v1"
            || !matches!(cert.modulus, 2 | 3 | 5 | 7)
            || cert.revision != target.revision
            || cert.index != index
            || cert.prompt
                != identity::prompt(
                    &target.entry,
                    "visible-first-half-up-to-20/v1",
                    &target.terms,
                )
                .ok()?
            || cert.binding != identity::binding(structure, assignment, exe, guest).ok()?
        {
            return None;
        }
        let (_, expected) = target.terms.iter().find(|(i, _)| i == index)?;
        if residue(&expected.parse().ok()?, cert.modulus)? == cert.residue {
            return None;
        }
        let fields = identity::decode("binding/v1", &cert.binding).ok()?;
        if fields[4] != b"oeis-wasm-lowering/v1" || fields[8] != b"oeis-wasmtime-51/v1" {
            return None;
        }
        let program = parse(std::str::from_utf8(fields[3]).ok()?, false).ok()?;
        let replay = Replay {
            program,
            index: index.parse().ok()?,
            modulus: cert.modulus,
        };
        (replay.check(cert)? == cert.residue).then_some(())
    };
    verify().is_some()
}
