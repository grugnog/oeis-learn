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
fn single_interface_changes_are_rejected() {
    use oeis_core::lowering::ABI;
    let mut wat = String::from("(module\n");
    for op in ABI {
        let args = match *op {
            "from_i64" => "i64",
            "constant" | "to_control" => "i32",
            _ => "i32 i32",
        };
        wat.push_str(&format!("(import \"oeis.big.v1\" \"{op}\" (func ${op} (param {args}) (result i32)))\n"));
    }
    wat += "(func (export \"compute\") (param $index i32) (result i32) local.get $index))";
    let valid = lower(&parse("(program (return $index))", false).unwrap()).unwrap();
    assert_eq!(wat::parse_str(&wat).unwrap(), valid.wasm);
    for (old, new) in [
        ("$from_i64 (param i64)", "$from_i64 (param i32)"),
        ("$add (param i32 i32)", "$add (param i32)"),
        ("$constant (param i32) (result i32)", "$constant (param i32) (result i64)"),
        ("$index i32)", "$index i32) (param i64)"),
        ("\"cmp\"", "\"other\""),
        ("(func (export", "(memory 1) (func (export"),
        ("(func (export", "(table 1 funcref) (func (export"),
        ("(func (export", "(global i32 (i32.const 0)) (func (export"),
    ] {
        let changed = wat::parse_str(wat.replace(old, new)).unwrap();
        wasmparser::Validator::new().validate_all(&changed).unwrap();
        assert!(validate_candidate(&changed).is_err(), "{old} -> {new}");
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

#[test]
fn visible_resource_failures_keep_maximum_error_and_separate_counts() {
    use oeis_core::{score::visible, runtime::Execution};
    let outcomes = ["value", "invalid_operation", "fuel_exhausted", "memory_exhausted", "worker_failure"];
    let answers: Vec<_> = outcomes.iter().enumerate().map(|(i, status)| Execution {
        index: i.to_string(), outcome: status.to_string(), value: (*status == "value").then(|| "2".into()),
    }).collect();
    let terms = (0..5).map(|i| (i.to_string(), "1".into())).collect();
    let scores = visible(&answers, &terms);
    assert_eq!(scores.errors, [1.; 5]);
    assert_eq!(scores.failures.len(), 4);
    for outcome in &outcomes[1..] { assert_eq!(scores.failures[*outcome], 1); }
}


#[test]
fn prepared_calls_match_batch_and_reset_per_index() {
    let mut rt = Runtime::new(GUEST).unwrap();
    let exe = lower(&parse("(program (local $a bigint) (local $i control) (loop $i (to_control $index) (set $a (add (get $a) (int 1)))) (return (get $a)))", false).unwrap()).unwrap();
    let inputs = ["-1", "8", "0", "8"].map(str::to_owned);
    let batch = rt.run(&exe, &inputs).unwrap();
    let prepared = rt.prepare(&exe).unwrap();
    let single: Vec<_> = inputs.iter().map(|index| prepared.execute(index)).collect();
    assert_eq!(serde_json::to_value(&batch).unwrap(), serde_json::to_value(&single).unwrap());
    assert_eq!(single[0].outcome, "invalid_operation");
    assert_eq!(single[1].value.as_deref(), Some("8"));
    assert_eq!(single[2].value.as_deref(), Some("0"));
    assert_eq!(single[3].value.as_deref(), Some("8"));
}


#[test]
fn indexed_execution_has_exact_keys_and_fresh_limits() {
    let mut rt = Runtime::new(GUEST).unwrap();
    let mut exe = lower(&parse("(program (return (add $index (int 3))))", false).unwrap()).unwrap();
    for turn in 0..4 {
        match turn {
            1 => exe.literals[0] = "42".into(),
            2 => exe.rules.fuel = 2,
            3 => { exe.rules = Rules::default(); exe.rules.memory_bytes = 4096; }
            _ => (),
        }
        let raw = rt.prepare(&exe).unwrap();
        let indexed = rt.indexed(&exe).unwrap();
        for index in ["-2", "0", "999"] {
            let expect = serde_json::to_value(raw.execute(index)).unwrap();
            assert_eq!(serde_json::to_value(indexed.execute(index)).unwrap(), expect);
            assert_eq!(serde_json::to_value(rt.indexed(&exe).unwrap().execute(index)).unwrap(), expect);
        }
        assert_eq!(indexed.stats(), (3, 3));
    }
}

fn swapped_imports() -> oeis_core::lowering::Lowered {
    let mut exe = lower(&parse("(program (return (sub $index (int 3))))", false).unwrap()).unwrap();
    // Exchange same-signature imports, preserving the bytecode's call index.
    let locate = |name: &[u8]| exe.wasm.windows(3).position(|w| w == name).unwrap();
    let (add, sub) = (locate(b"add"), locate(b"sub"));
    exe.wasm[add..add + 3].copy_from_slice(b"sub");
    exe.wasm[sub..sub + 3].copy_from_slice(b"add");
    exe
}

#[test]
fn import_positions_survive_eviction_and_signed_replay() {
    let mut rt = Runtime::new(GUEST).unwrap();
    let mut exe = swapped_imports();
    let saved = rt.prepare(&exe).unwrap();
    assert_eq!(saved.execute("-10").value.as_deref(), Some("-7"));
    // Custom sections change the module key without changing behavior.
    for tag in 0..129 {
        let mut other = exe.clone();
        other.wasm.extend_from_slice(&[0, 2, 0, tag]);
        rt.prepare(&other).unwrap();
    }
    for p in [saved, rt.prepare(&exe).unwrap()] {
        assert_eq!(p.execute("-4").value.as_deref(), Some("-1"));
    }
    exe.rules.fuel = 0;
    exe.rules.memory_bytes = 0;
    assert_eq!(
        rt.prepare(&exe).unwrap().execute("-4").outcome,
        "memory_exhausted"
    );
}

#[cfg(feature = "cache-trial")]
mod indexed_trial {
    use super::*;
    use oeis_core::runtime::IndexedConfig;

    #[test]
    fn bounded_reuse_tracks_exact_bindings_and_eviction() {
        for n in [0, 1, 5, 65, usize::MAX] {
            assert!(IndexedConfig::new(n, false).is_err());
        }
        for capacity in [4, 16, 32, 64] {
            let config = IndexedConfig::new(capacity, true).unwrap();
            let mut rt = Runtime::new(GUEST).unwrap().with_indexed(config);
            let mut exe = lower(&parse("(program (return (int 0)))", false).unwrap()).unwrap();
            for n in 0..capacity {
                exe.literals[0] = n.to_string();
                let answer = rt.indexed(&exe).unwrap().execute("-9");
                assert_eq!(answer.value, Some(n.to_string()));
            }
            // A second, overlapping window refreshes zero, so one is evicted first.
            exe.literals[0] = "0".into();
            let first = rt.indexed(&exe).unwrap();
            first.execute("-9");
            first.execute("-8");
            for n in [capacity, 0, 1] {
                exe.literals[0] = n.to_string();
                assert_eq!(
                    rt.indexed(&exe).unwrap().execute("-9").value,
                    Some(n.to_string())
                );
            }
            assert_eq!(rt.indexed_work(), (2, capacity as u64 + 3));
            rt.clear_indexed();
            first.execute("-8");
            assert_eq!(rt.indexed_work(), (0, 0));
        }
    }

    #[test]
    fn resolved_imports_preserve_fresh_outcomes_and_never_reuse_transient_failure() {
        let config = IndexedConfig::new(16, true).unwrap();
        let mut reference = Runtime::new(GUEST).unwrap();
        let mut trial = Runtime::new(GUEST).unwrap().with_indexed(config);
        let mut exe = swapped_imports();
        for (fuel, memory_bytes) in [(100_000, 64 << 20), (0, 64 << 20), (0, 0)] {
            exe.rules.fuel = fuel;
            exe.rules.memory_bytes = memory_bytes;
            let expected = reference.prepare(&exe).unwrap();
            let indexed = trial.indexed(&exe).unwrap();
            for input in ["-4", "18446744073709551617", "invalid"] {
                let value = serde_json::to_value(expected.execute(input)).unwrap();
                for _ in 0..2 {
                    assert_eq!(serde_json::to_value(indexed.execute(input)).unwrap(), value);
                }
            }
            assert_eq!(indexed.stats(), (3, 3));
        }
        exe.rules = Rules::default();
        let mut different = Runtime::new(&wat::parse_str("(module)").unwrap())
            .unwrap()
            .with_indexed(config);
        for _ in 0..2 {
            let answer = different.indexed(&exe).unwrap().execute("-4");
            assert_eq!(answer.outcome, "worker_failure");
        }
        assert_eq!(different.indexed_work(), (0, 2));
        assert_eq!(trial.indexed_work(), (9, 9));
        let answer = trial.indexed(&exe).unwrap().execute("-4");
        assert_eq!(answer.value.as_deref(), Some("-1"));
    }
}
