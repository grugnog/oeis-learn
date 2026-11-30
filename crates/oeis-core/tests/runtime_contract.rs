use oeis_core::{
    language::parse,
    lowering::{lower, validate_candidate},
    runtime::{Rules, Runtime},
    GUEST,
};
#[test]
fn literal_binding_and_resource_outcomes() {
    let mut rt = Runtime::new(GUEST).unwrap();
    let add = |n| {
        lower(&parse(&format!("(program (return (add $index (int {n}))))"), false).unwrap())
            .unwrap()
    };
    let mut a = add("-1267650600228229401496703205376");
    let b = add("3");
    assert_eq!(a.wasm, b.wasm);
    let xs = vec!["-2".into(), "0".into(), "3".into()];
    assert_eq!(
        rt.run(&a, &xs).unwrap()[0].value.as_deref(),
        Some("-1267650600228229401496703205378")
    );
    a.literals = b.literals;
    assert_eq!(rt.run(&a, &xs).unwrap()[0].value.as_deref(), Some("1"));
    a.rules.fuel = 2;
    assert_eq!(rt.run(&a, &xs).unwrap()[0].outcome, "fuel_exhausted");
    a.rules = Rules::default();
    a.rules.memory_bytes = 4096;
    assert_eq!(rt.run(&a, &xs).unwrap()[0].outcome, "memory_exhausted");
    let looped=lower(&parse("(program (local $b bigint) (local $c control) (loop $c (to_control $index) (set $b (add (get $b) (int 1)))) (return (get $b)))",false).unwrap()).unwrap();
    let results = rt.run(&looped, &xs).unwrap();
    assert_eq!(results[0].outcome, "invalid_operation");
    assert_eq!(results[2].value.as_deref(), Some("3"));
}
#[test]
fn forbidden_sections_and_imports() {
    for wat in [
        "(module (memory 1))",
        "(module (table 1 funcref))",
        "(module (func $x) (start $x))",
        "(module (import \"oeis.big.v1\" \"host_init\" (func)))",
    ] {
        assert!(validate_candidate(&wat::parse_str(wat).unwrap()).is_err());
    }
}

#[test]
fn signed_wide_product_runs_at_the_original_index() {
    use dashu_int::IBig;
    let wide = -(IBig::ONE << 600usize) + IBig::from(3);
    let p = parse("(program (return (mul $index $index)))", false).unwrap();
    let results = Runtime::new(GUEST)
        .unwrap()
        .run(&lower(&p).unwrap(), &[wide.to_string()])
        .unwrap();
    assert_eq!(results[0].index, wide.to_string());
    assert_eq!(results[0].value, Some((&wide * &wide).to_string()));
}
