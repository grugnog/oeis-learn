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
            let package = lower(&parse(s, false).unwrap()).unwrap();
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
            (outcome(i, "value"), outcome(i, if i == "956" { error } else { "value" }))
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
    }
    let mut rt = Runtime::new(GUEST).unwrap();
    let mut combined = 0;
    for line in include_str!("phase12-boundaries.jsonl").lines() {
        let w: Witness = serde_json::from_str(line).unwrap();
        let label = format!("{} {} at {}", w.entry, w.audit_id, w.index);
        let indices = [w.index];
        let mut run = |src: &str, values: &[String]| {
            let mut bound = src.to_owned();
            for (i, v) in values.iter().enumerate() {
                bound = bound.replace(&format!("(param.get p{i})"), &format!("(int {v})"));
            }
            let package = lower(&parse(&bound, false).unwrap()).unwrap();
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
}
