use oeis_core::{grammar, language::parse, simplify::normalize};

fn result(expr: &str, rule: &str) -> String {
    normalize(&format!("(program (return {expr}))"), Some(&[rule.to_string()]), None).unwrap().structure
}

#[test]
fn isolated_expressions_and_eager_boundaries() {
    for (rule, expr, reduced) in [
        ("add-zero", "(add $index (int 0))", "$index"),
        ("add-zero", "(sub $index (int 0))", "$index"),
        ("multiply", "(mul (int 1) $index)", "$index"),
        ("multiply", "(mul $index (int 0))", "(int 0)"),
        ("cancel", "(sub $index $index)", "(int 0)"),
        ("cast-round-trip", "(to_bigint (to_control (int 1)))", "(int 1)"),
        ("select", "(select (true) $index (int 0))", "$index"),
    ] {
        assert_eq!(result(expr, rule), format!("(program (return {reduced}))"));
    }
    let bad = "(to_bigint (to_control $index))";
    for (rule, expr) in [("multiply", format!("(mul {bad} (int 0))")),
                         ("cancel", format!("(sub {bad} {bad})")),
                         ("select", format!("(select (true) $index {bad})"))] {
        assert_eq!(result(&expr, rule), format!("(program (return {expr}))"));
    }
    assert_eq!(result("(add $index (int 1))","commute"), result("(add (int 1) $index)","commute"));
}

#[test]
fn compaction_preserves_shared_slots_and_is_idempotent() {
    let original = "(program (local $b0 bigint) (set $b0 (param.get p0)) (return (add (param.get p1) (param.get p1))))";
    let n = normalize(original,None,Some(&["0".into(),"7".into()])).unwrap();
    assert_eq!(n.slot_map, vec![1]);
    assert_eq!(n.assignment.as_ref().unwrap(), &["7"]);
    let again = normalize(&n.structure,None,n.assignment.as_deref()).unwrap();
    assert_eq!(again.structure,n.structure);
    assert!(again.trace.is_empty());
    let p = parse(&n.structure,true).unwrap();
    let mut decoder = grammar::Prefix::new(128);
    for t in grammar::encode(&p).unwrap() { decoder.consume(t).unwrap(); }
    assert_eq!(decoder.finish().unwrap(),n.structure);
    let kept = normalize(original,Some(&[]),None).unwrap();
    assert_eq!(kept.structure,original);
    assert!(kept.trace.is_empty());
}

#[test]
fn guard_dead_stores_and_loop_exit() {
    for source in [
        "(program (local $c0 control) (set $c0 (to_control $index)) (return $index))",
        "(program (local $c0 control) (loop $c0 (control 1) ) (return (to_bigint (get $c0))))",
    ] {
        let out = normalize(source,None,None).unwrap();
        assert_eq!(out.structure,parse(source,true).unwrap().source);
    }
    let source = "(program (if (eq (int 0) (int 1)) (then ) (else )) (return (add $index (int 0))))";
    let n = normalize(source,None,None).unwrap();
    assert_eq!(n.structure,"(program (return $index))");
    assert!(n.trace.len() >= 2);
}
