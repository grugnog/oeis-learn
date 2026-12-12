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
