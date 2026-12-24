//! Temporary driver. The normal offline test uses just a synthetic recipient.
//! Private inputs and the comparison clocks live outside the installed crate.
use super::*;
use oeis_core::{
    identity,
    language::{Expr, Program, Statement, Type},
    runtime::Execution,
};
use serde::Deserialize;
use sha2::{Digest, Sha256};
use std::collections::BTreeMap;

#[derive(Deserialize)]
struct Case {
    entry: String,
    structure: String,
    assignment: Vec<String>,
    prompt: Vec<(String, String)>,
    exe: Lowered,
}

#[derive(Deserialize)]
struct Panel {
    indices: Vec<String>,
    recipients: BTreeMap<String, Vec<Prompt>>,
    cases: Vec<Case>,
}

// Two cheap abstract properties that are true of the initial bigint zero.
// Check preservation by every store, without reasoning about any loop count.
#[derive(Clone, Copy)]
enum Property {
    Nonnegative,
    Even,
}

impl Property {
    fn holds(self, n: &str) -> bool {
        match self {
            Self::Nonnegative => !n.starts_with('-'),
            Self::Even => n.as_bytes().last().unwrap() % 2 == 0,
        }
    }

    fn preserved(self, e: &Expr, index: &str) -> bool {
        let check = |operand: &Expr| self.preserved(operand, index);
        match e {
            Expr::Index => self.holds(index),
            Expr::Int(n) => self.holds(n),
            Expr::Get(_) => true,
            Expr::Call(op, args, _) => match (self, op.as_str()) {
                (Self::Nonnegative, "to_bigint") => true,
                (Self::Even, "mul") => args.iter().any(check),
                (Self::Even, "sub") | (_, "add" | "mul") => args.iter().all(check),
                (_, "select") => args[1..].iter().all(check),
                _ => false,
            },
            _ => false,
        }
    }

    fn invariant(self, p: &Program, body: &[Statement], index: &str) -> bool {
        body.iter().all(|stmt| match stmt {
            Statement::Set(name, e) => p.locals[name] != Type::Big || self.preserved(e, index),
            Statement::Loop(_, _, inner) => self.invariant(p, inner, index),
            Statement::If(_, a, b) => self.invariant(p, a, index) && self.invariant(p, b, index),
        })
    }
}

type Counts = BTreeMap<String, usize>;
fn add(stats: &mut Counts, name: &str, n: usize) {
    *stats.entry(name.into()).or_default() += n;
}

fn replay(panel: Panel, operation: &str) -> serde_json::Value {
    let validate = operation == "validate";
    let arms = ["direct", "simple", "proof"];
    assert!(validate || arms.contains(&operation));
    let mut runtime = Runtime::new(GUEST).unwrap();
    let mut stats = Counts::new();
    let mut signatures = BTreeMap::<&str, Sha256>::new();
    for (id, row) in panel.cases.iter().enumerate() {
        let Case {
            structure,
            assignment,
            exe,
            ..
        } = row;
        assert_eq!(exe.rules, oeis_core::runtime::Rules::default());
        let binding = identity::binding(structure, assignment, exe, GUEST).unwrap();
        let fields = identity::decode("binding/v1", &binding).unwrap();
        let ast = parse(std::str::from_utf8(fields[3]).unwrap(), false).unwrap();
        let guest = runtime.prepare(exe).unwrap();
        for (i, expected) in &row.prompt {
            assert_eq!(guest.execute(i).value.as_ref(), Some(expected));
            add(&mut stats, "origin_checks", 1);
        }
        let filter = (validate || operation == "proof")
            .then(|| Filter::prepare(structure, assignment, exe, GUEST))
            .flatten();
        let retry = validate.then(|| {
            let mut high = exe.clone();
            high.rules.fuel = 64_000_000;
            runtime.prepare(&high).unwrap()
        });
        let origins = std::slice::from_ref(&row.entry);
        for index in &panel.indices {
            // Compute both interventions before observing any endpoint outcome.
            let mut simple = false;
            let mut witnesses = Vec::new();
            let mut proved = false;
            if let Some(targets) = panel.recipients.get(index) {
                assert!(!targets.is_empty());
                if validate || operation == "simple" {
                    simple = targets.iter().all(|target| {
                        let (_, y) = target.terms.iter().find(|(i, _)| i == index).unwrap();
                        !origins.contains(&target.entry)
                            && [Property::Nonnegative, Property::Even]
                                .into_iter()
                                .any(|prop| {
                                    !prop.holds(y)
                                        && prop.invariant(&ast, &ast.body, index)
                                        && prop.preserved(&ast.result, index)
                                })
                    });
                }
                if let Some(filter) = &filter {
                    for target in targets {
                        if let Some(cert) = [2, 3, 5, 7]
                            .into_iter()
                            .find_map(|m| filter.exclude(origins, target, index, m))
                        {
                            if validate {
                                assert!(checker::verify(
                                    structure, assignment, exe, GUEST, origins, target, index,
                                    &cert
                                ));
                            }
                            add(
                                &mut stats,
                                "witness_bytes",
                                serde_json::to_vec(&cert).unwrap().len(),
                            );
                            add(&mut stats, "witnesses", 1);
                            add(
                                &mut stats,
                                "cycles",
                                cert.loops.iter().filter(|w| w.cycle.is_some()).count(),
                            );
                            witnesses.push(cert);
                        }
                    }
                    proved = witnesses.len() == targets.len();
                }
            }
            let skip = |arm| (arm == "simple" && simple) || (arm == "proof" && proved);
            let answer = (!skip(operation)).then(|| guest.execute(index));
            if validate {
                let direct = answer.as_ref().unwrap();
                add(&mut stats, &direct.outcome, 1);
                let expensive = (direct.outcome == "fuel_exhausted")
                    .then(|| retry.as_ref().unwrap().execute(index));
                if let Some(new) = &expensive {
                    add(&mut stats, &format!("retry_{}", new.outcome), 1);
                }
                for arm in ["simple", "proof"] {
                    if !skip(arm) {
                        continue;
                    }
                    add(&mut stats, &format!("{arm}_avoided_{}", direct.outcome), 1);
                    if let Some(new) = &expensive {
                        add(&mut stats, &format!("{arm}_retry_{}", new.outcome), 1);
                    }
                    if let Some(value) = &expensive.as_ref().unwrap_or(direct).value {
                        for target in &panel.recipients[index] {
                            assert!(!target.terms.contains(&(index.clone(), value.clone())));
                        }
                    }
                }
            }
            for arm in arms {
                if validate || operation == arm {
                    let kept: Option<&Execution> = if skip(arm) { None } else { answer.as_ref() };
                    let signature = signatures.entry(arm).or_default();
                    signature.update(serde_json::to_vec(&(id, index, kept)).unwrap());
                    if !validate {
                        add(
                            &mut stats,
                            if kept.is_some() {
                                "executed"
                            } else {
                                "avoided"
                            },
                            1,
                        );
                    }
                }
            }
        }
    }
    let signatures: BTreeMap<_, _> = signatures
        .into_iter()
        .map(|(k, v)| {
            (
                k,
                v.finalize()
                    .iter()
                    .map(|b| format!("{b:02x}"))
                    .collect::<String>(),
            )
        })
        .collect();
    serde_json::json!({"work":stats, "signatures":signatures})
}

#[test]
fn stress() {
    if let Some(file) = std::env::var_os("OEIS_EXCLUSION_PANEL") {
        let panel: Panel = serde_json::from_slice(&std::fs::read(file).unwrap()).unwrap();
        assert_eq!(
            (
                panel.cases.len(),
                panel.indices.len(),
                panel.recipients.len()
            ),
            (64, 92, 24)
        );
        let result = replay(panel, &std::env::var("OEIS_EXCLUSION_ARM").unwrap());
        println!("PROOF_RESULT={result}");
    } else {
        let structure = parse(SUM, false).unwrap().source;
        let sample = Panel {
            indices: vec!["0".into(), "42".into()],
            recipients: BTreeMap::from([("42".into(), vec![prompt("42", "-2")])]),
            cases: vec![Case {
                exe: freeze(&structure, &[]),
                structure,
                assignment: vec![],
                entry: origins().remove(0),
                prompt: vec![("0".into(), "0".into())],
            }],
        };
        let verified = replay(sample, "validate");
        assert_eq!(verified["work"]["proof_avoided_value"], 1);
        assert_eq!(verified["work"]["simple_avoided_value"], 1);
    }
}
