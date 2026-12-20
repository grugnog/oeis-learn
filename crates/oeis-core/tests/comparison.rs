use oeis_core::{
    comparison::{compare, select_inputs},
    runtime::Execution,
};

fn outcome(i: &str, kind: &str) -> Execution {
    Execution {
        index: i.into(),
        outcome: kind.into(),
        value: (kind == "value").then(|| i.to_owned()),
    }
}

#[test]
fn compare_is_independent_of_catalog_predictions() {
    let inputs = select_inputs(vec!["-2".into(), "0".into()], "infinite").unwrap();
    assert_eq!(&inputs.indices[..4], &["-2", "0", "1", "2"]);
    assert_eq!(inputs.indices.len(), 10001);
    let r = compare(&inputs.indices, |i| {
        let a = outcome(i, "value");
        let mut b = a.clone();
        if i == "500" {
            b.value = Some("501".into());
        }
        (a, b)
    });
    assert_eq!(r.disposition, "rejected");
    assert_eq!(r.first_difference.unwrap().0.index, "500");
    for domain in ["finite", "unknown"] {
        let short = select_inputs(vec!["-2".into(), "3".into()], domain).unwrap();
        assert_eq!(short.supplemental, 0);
    }
}

#[test]
fn resource_and_language_outcomes_are_distinct() {
    let indices = vec!["0".into()];
    for (a, b, decision, errors, improvements) in [
        ("invalid_operation", "invalid_operation", "agreement", 1, 0),
        ("fuel_exhausted", "memory_exhausted", "inconclusive", 0, 0),
        ("fuel_exhausted", "value", "improvement", 0, 1),
        ("value", "fuel_exhausted", "rejected", 0, 0),
    ] {
        let r = compare(&indices, |i| (outcome(i, a), outcome(i, b)));
        assert_eq!(
            (r.disposition, r.equal_errors, r.improvements, r.numeric),
            (decision, errors, improvements, 0)
        );
    }
}

#[test]
fn recovery_and_shared_errors_do_not_hide_a_later_failure() {
    let inputs = select_inputs(
        vec!["-7".into(), "0".into(), "94".into(), "200".into()],
        "finite",
    ).unwrap();
    for (left, right, expected) in [
        ("value", "memory_exhausted", "rejected"),
        ("fuel_exhausted", "invalid_operation", "rejected"),
        ("memory_exhausted", "memory_exhausted", "inconclusive"),
        ("fuel_exhausted", "fuel_exhausted", "inconclusive"),
        ("worker_failure", "value", "inconclusive"),
    ] {
        let r = compare(&inputs.indices, |i| match i {
            "-7" => (outcome(i, "invalid_operation"), outcome(i, "invalid_operation")),
            "0" => (outcome(i, "memory_exhausted"), outcome(i, "value")),
            "94" => (outcome(i, left), outcome(i, right)),
            _ => panic!("executed beyond the first decisive difference"),
        });
        assert_eq!((r.executed, r.equal_errors, r.improvements), (3, 1, 1));
        assert_eq!(r.recoveries[0].index, "0");
        assert_eq!(r.recoveries[0].value.as_deref(), Some("0"));
        assert_eq!(r.stop_reason == "dual_exhaustion", left == right);
        assert_eq!(r.disposition, expected);
        assert_eq!(r.first_difference.unwrap().0.index, "94");
    }
    assert!(select_inputs(vec!["-7".into(), "-7".into()], "finite").is_err());
}

// Freeze both sides, so fixing a rewrite cannot silently change the regression.
// Each witness has one input, empty bindings and default G52 limits. Preserve the
// loop and literal loads: even removing unused locals changes the fuel boundary.
#[test]
fn g52_resource_boundaries_never_admit_the_proposal() {
    use oeis_core::{language::parse, lowering::lower, runtime::Runtime, GUEST};
    #[derive(serde::Deserialize)]
    struct Witness {
        entry: String,
        history_ref: String,
        index: String,
        original: String,
        proposal: String,
        outcomes: [String; 2],
    }
    let mut rt = Runtime::new(GUEST).unwrap();
    for line in include_str!("g52-boundaries.jsonl").lines() {
        let w: Witness = serde_json::from_str(line).unwrap();
        let source = format!("{} at {} ({})", w.entry, w.index, w.history_ref);
        let indices = [w.index];
        let mut execute = |s| {
            let mut package = lower(&parse(s, false).unwrap()).unwrap();
            package.rules.fuel = 10_000_000; // Historical G52 execution.
            rt.run(&package, &indices).unwrap().pop().unwrap()
        };
        let left = execute(&w.original);
        let right = execute(&w.proposal);
        let result = compare(&indices, |_| (left.clone(), right.clone()));
        assert_eq!(result.disposition, "rejected", "{source}");
        assert_eq!([left.outcome, right.outcome], w.outcomes, "{source}");
    }
}

// Every shorter proposal must still pass the same ordered comparison contract.
#[test]
fn shorter_target_does_not_override_a_late_resource_loss() {
    let window = select_inputs(vec!["-1".into(), "0".into(), "956".into()], "finite").unwrap();
    for error in ["fuel_exhausted", "memory_exhausted"] {
        let r = compare(&window.indices, |i| {
            (
                outcome(i, "value"),
                outcome(i, if i == "956" { error } else { "value" }),
            )
        });
        assert_eq!((r.executed, r.disposition), (3, "rejected"));
        assert_eq!(r.first_difference.unwrap().1.index, "956");
    }
}

// Keep the actual, independently frozen pre-guard failures even if a later
// implementation stops proposing a bad transformation. Arm IDs reference
// specs/004-harden-discovery/experiments/simplifier/frozen-arms.txt.
#[test]
fn phase12_resource_counterexamples_keep_their_originals() {
    use oeis_core::{language::parse, lowering::lower, runtime::Runtime, GUEST};
    #[derive(serde::Deserialize)]
    struct Witness {
        entry: String,
        audit_id: String,
        index: String,
        original: String,
        assignment: Vec<String>,
        proposal: String,
        values: Vec<String>,
        outcomes: [String; 2],
        arms: Vec<usize>,
        #[serde(default)]
        trials: Vec<String>,
        #[serde(default)]
        trace: Vec<String>,
        limits: Option<oeis_core::runtime::Rules>,
    }
    let mut rt = Runtime::new(GUEST).unwrap();
    let mut combined = 0;
    let mut failures = 0;
    let mut portfolio = 0;
    for line in include_str!("phase12-boundaries.jsonl").lines() {
        let w: Witness = serde_json::from_str(line).unwrap();
        let label = format!("{} {} at {}", w.entry, w.audit_id, w.index);
        let indices = [w.index];
        if let Some(first) = w.trials.first() {
            use oeis_core::simplify::{normalize, DEFAULT_RULES, RULES};
            let rules: Vec<_> = RULES
                .iter()
                .copied()
                .filter(|r| {
                    DEFAULT_RULES.contains(r)
                        || (!matches!(*r, "control-literal" | "strict-cost")
                            && (first == "combined"
                                || first == r
                                || first.strip_prefix("without-").is_some_and(|s| s != *r)))
                })
                .map(String::from)
                .collect();
            let proposed = normalize(&w.original, Some(&rules), Some(&w.assignment)).unwrap();
            assert_eq!(proposed.trace, w.trace, "{label}");
            assert_eq!(proposed.structure, w.proposal, "{label}");
            assert_eq!(proposed.assignment.as_ref(), Some(&w.values), "{label}");
            failures += 1;
            portfolio += usize::from(w.trials.iter().any(|s| s == "combined"));
        }
        let mut run = |src: &str, values: &[String]| {
            let mut bound = src.to_owned();
            for (i, v) in values.iter().enumerate() {
                bound = bound.replace(&format!("(param.get p{i})"), &format!("(int {v})"));
            }
            let mut package = lower(&parse(&bound, false).unwrap()).unwrap();
            package.rules.fuel = 10_000_000;
            if let Some(limits) = &w.limits {
                assert_eq!(&package.rules, limits, "{label}");
            }
            rt.run(&package, &indices).unwrap().pop().unwrap()
        };
        let old = run(&w.original, &w.assignment);
        let new = run(&w.proposal, &w.values);
        let result = compare(&indices, |_| (old.clone(), new.clone()));
        assert_eq!(result.disposition, "rejected", "{label}");
        assert_eq!([old.outcome, new.outcome], w.outcomes, "{label}");
        combined += usize::from(w.arms.contains(&37));
    }
    assert_eq!(combined, 16);
    assert_eq!((failures, portfolio), (32, 12));
}

// Full and one-removed portfolios use the same signed input schedule.
// Refit each raw tree and independently execute each distinct bound target.
#[test]
fn seeded_structural_trials_match_signed_executions() {
    use oeis_core::{grammar, language::parse, lowering::lower, runtime::Runtime, simplify, GUEST};
    use std::collections::BTreeSet;
    let mut rt = Runtime::new(GUEST).unwrap();
    let rules: Vec<_> = simplify::RULES
        .iter()
        .filter(|&&r| !matches!(r, "control-literal" | "strict-cost"))
        .map(|s| s.to_string())
        .collect();
    let indices = ["-1", "0", "1", "3", "12"].map(String::from);
    let mut corpus: Vec<_> = (4012..4044)
        .map(|seed| grammar::draw(48, seed).unwrap())
        .collect();
    corpus.extend([
        "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (sub (add (get $b0) $index) (add $index (int 1))))) (return (get $b0)))",
        "(program (return (select (true) (sub (add $index (int 1)) (int 1)) (to_bigint (to_control (param.get p0))))))",
        "(program (local $b0 bigint) (if (lt $index (int 1)) (then (set $b0 (to_bigint (to_control (param.get p0))))) (else (set $b0 (int 0)))) (return (get $b0)))",
    ].map(str::to_string));
    let mut execute = |source: &str, fit: &[String]| {
        let mut bound = source.to_string();
        for (i, v) in fit.iter().enumerate() {
            bound = bound.replace(&format!("(param.get p{i})"), &format!("(int {v})"));
        }
        let code = lower(&parse(&bound, false).unwrap()).unwrap();
        rt.run(&code, &indices).unwrap()
    };
    let mut checked = 0;
    for raw in corpus {
        let width = parse(&raw, true).unwrap().parameters.len();
        for value in ["-1", "1", "2147483648"] {
            let fit = vec![value.to_string(); width];
            let expected = execute(&raw, &fit);
            let mut seen = BTreeSet::from([(raw.clone(), fit.clone())]);
            for drop in simplify::DEFAULT_RULES.len()..=rules.len() {
                let mut active = rules.clone();
                if drop < rules.len() {
                    active.remove(drop);
                }
                let norm = simplify::normalize(&raw, Some(&active), Some(&fit)).unwrap();
                let values = norm.assignment.unwrap();
                if !seen.insert((norm.structure.clone(), values.clone())) {
                    continue;
                }
                let got = execute(&norm.structure, &values);
                let mut paired = expected.iter().cloned().zip(got);
                let verdict = compare(&indices, |_| paired.next().unwrap());
                assert!(
                    matches!(verdict.disposition, "agreement" | "improvement"),
                    "{raw} -> {} {:?} {value}",
                    norm.structure,
                    norm.trace
                );
                checked += 1;
            }
        }
    }
    assert!(checked >= 9);
}

#[test]
fn seeded_mixed_outcomes_keep_first_loss() {
    let inputs = select_inputs(vec!["-37".into(), "-2".into()], "infinite").unwrap();
    for seed in 0..32 {
        let stop = 2 + (seed * 617) % 9999;
        let mut pos = 0;
        let result = compare(&inputs.indices, |index| {
            let p = pos;
            pos += 1;
            let (a,b) = if p == stop { ("value","memory_exhausted") }
                else if p%7 == 0 { ("fuel_exhausted","value") }
                else { ("value","value") };
            (outcome(index,a), outcome(index,b))
        });
        assert_eq!(pos, stop + 1);
        assert_eq!(result.first_difference.unwrap().1.index, inputs.indices[stop]);
    }
}
