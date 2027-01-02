use oeis_core::{
    language::parse,
    lowering::{lower, validate_candidate, Lowered},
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
        wat.push_str(&format!(
            "(import \"oeis.big.v1\" \"{op}\" (func ${op} (param {args}) (result i32)))\n"
        ));
    }
    wat += "(func (export \"compute\") (param $index i32) (result i32) local.get $index))";
    let valid = lower(&parse("(program (return $index))", false).unwrap()).unwrap();
    assert_eq!(wat::parse_str(&wat).unwrap(), valid.wasm);
    for (old, new) in [
        ("$from_i64 (param i64)", "$from_i64 (param i32)"),
        ("$add (param i32 i32)", "$add (param i32)"),
        (
            "$constant (param i32) (result i32)",
            "$constant (param i32) (result i64)",
        ),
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
    use oeis_core::{runtime::Execution, score::visible};
    let outcomes = [
        "value",
        "invalid_operation",
        "fuel_exhausted",
        "memory_exhausted",
        "worker_failure",
    ];
    let answers: Vec<_> = outcomes
        .iter()
        .enumerate()
        .map(|(i, status)| Execution {
            index: i.to_string(),
            outcome: status.to_string(),
            value: (*status == "value").then(|| "2".into()),
        })
        .collect();
    let terms = (0..5).map(|i| (i.to_string(), "1".into())).collect();
    let scores = visible(&answers, &terms);
    assert_eq!(scores.errors, [1.; 5]);
    assert_eq!(scores.failures.len(), 4);
    for outcome in &outcomes[1..] {
        assert_eq!(scores.failures[*outcome], 1);
    }
}

#[test]
fn prepared_calls_match_batch_and_reset_per_index() {
    let mut rt = Runtime::new(GUEST).unwrap();
    let exe = lower(&parse("(program (local $a bigint) (local $i control) (loop $i (to_control $index) (set $a (add (get $a) (int 1)))) (return (get $a)))", false).unwrap()).unwrap();
    let inputs = ["-1", "8", "0", "8"].map(str::to_owned);
    let batch = rt.run(&exe, &inputs).unwrap();
    let prepared = rt.prepare(&exe).unwrap();
    let single: Vec<_> = inputs.iter().map(|index| prepared.execute(index)).collect();
    assert_eq!(batch, single);
    assert_eq!(single[0].outcome, "invalid_operation");
    assert_eq!(single[1].value.as_deref(), Some("8"));
    assert_eq!(single[2].value.as_deref(), Some("0"));
    assert_eq!(single[3].value.as_deref(), Some("8"));
}

#[test]
fn shared_execution_matches_fresh_guest_across_literal_and_budget_changes() {
    let mut rt = Runtime::new(GUEST).unwrap();
    let source = "(program (return (add $index (param.get p0))))";
    let mut exe = lower(&parse("(program (return (add $index (int 3))))", false).unwrap()).unwrap();
    let mut retained = Vec::new();
    for turn in 0..4 {
        match turn {
            1 => exe.literals[0] = "42".into(),
            2 => exe.rules.fuel = 2,
            3 => {
                exe.rules = Rules::default();
                exe.rules.memory_bytes = 4096;
            }
            _ => (),
        }
        let raw = rt.prepare(&exe).unwrap();
        let owner = rt.owner(source, &exe.literals, &exe).unwrap();
        for index in ["-2", "0", "999"] {
            let expected = raw.execute(index);
            assert_eq!(owner.execute(index), expected);
            assert_eq!(
                rt.owner(source, &exe.literals, &exe)
                    .unwrap()
                    .execute(index),
                expected
            );
        }
        assert_eq!((owner.stats().hits, owner.stats().calls), (3, 3));
        retained.push(owner);
    }
}

fn swapped_imports() -> Lowered {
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

#[test]
fn resolved_imports_preserve_fresh_outcomes_and_never_reuse_transient_failure() {
    let mut runtime = Runtime::new(GUEST).unwrap();
    let mut exe = swapped_imports();
    for (fuel, memory_bytes) in [(100_000, 64 << 20), (0, 64 << 20), (0, 0)] {
        exe.rules.fuel = fuel;
        exe.rules.memory_bytes = memory_bytes;
        let indices = ["-4", "18446744073709551617", "invalid"].map(String::from);
        let raw = runtime.prepare(&exe).unwrap();
        let expected = runtime.run(&exe, &indices).unwrap();
        for (i, value) in indices.iter().zip(expected) {
            assert_eq!(raw.execute(i), value);
        }
    }
    exe.rules = Rules::default();
    let mut different = Runtime::new(&wat::parse_str("(module)").unwrap()).unwrap();
    for _ in 0..2 {
        let answer = different.prepare(&exe).unwrap().execute("-4");
        assert_eq!(answer.outcome, "worker_failure");
    }
    let answer = runtime.prepare(&exe).unwrap().execute("-4");
    assert_eq!(answer.value.as_deref(), Some("-1"));
}

#[test]
fn identity_frames_reject_wrong_domains_versions_and_lengths() {
    use oeis_core::identity::{decode, encode};
    let fields: &[&[u8]] = &[b"-24", b"", b"\0\xff"];
    let key = encode("test/v1", fields).unwrap();
    assert_eq!(decode("test/v1", &key).unwrap(), fields);
    assert_ne!(key, encode("test/v1", &[b"-2", b"4", b"\0\xff"]).unwrap());
    assert_ne!(key, encode("test/v2", fields).unwrap());
    assert!(decode("test/v2", &key).is_err());
    assert!(encode("", fields).is_err());
    for end in 0..key.len() {
        assert!(decode("test/v1", &key[..end]).is_err());
    }
    let mut extra = key.clone();
    extra.push(0);
    assert!(decode("test/v1", &extra).is_err());
    let mut version = key.clone();
    version[7] += 1;
    assert!(decode("test/v1", &version).is_err());
    // Domain size, field count and first field size must be checked before allocation.
    for offset in [8, 16 + "test/v1".len(), 24 + "test/v1".len()] {
        let mut broken = key.clone();
        broken[offset..offset + 8].fill(255);
        assert!(decode("test/v1", &broken).is_err());
    }
}

#[test]
fn prompt_identities_preserve_exact_order_and_detect_collisions() {
    use oeis_core::identity::{digest, prompt};
    let wide = format!("-1{}", "0".repeat(512));
    let terms = [("-3".to_owned(), wide), ("17".to_owned(), "0".into())];
    let a = prompt("A000001", "s1", &terms).unwrap();
    let b = prompt("A000002", "s1", &terms).unwrap();
    assert_ne!(a, b);
    assert_ne!(a, prompt("A000001", "s2", &terms).unwrap());
    let mut changed = terms.clone();
    changed.reverse();
    assert_ne!(a, prompt("A000001", "s1", &changed).unwrap());
    changed.reverse();
    changed[1].1 = "-1".into();
    assert_ne!(a, prompt("A000001", "s1", &changed).unwrap());
    changed[1].0 = "-3".into();
    assert!(prompt("A000001", "s1", &changed).is_err());
    assert!(prompt("A000001", "s1", &[]).is_err());
    // Force a colliding digest lookup. Only the bytes can establish equality.
    let address = |_: &[u8]| [0u8; 32];
    let objects = std::collections::HashMap::from([(address(&a), a.as_slice())]);
    let resolve = |bytes: &[u8]| digest(bytes, objects.get(&address(bytes)).copied());
    assert_eq!(resolve(&a), digest(&a, None));
    assert!(resolve(&b).is_err());
}

#[test]
fn integer_aliases_never_enter_prompt_or_binding_identities() {
    use oeis_core::identity::{binding, prompt};
    let source = "(program (return (param.get p0)))";
    let exe = lower(&parse("(program (return (int 0)))", false).unwrap()).unwrap();
    for alias in ["", "+0", "-0", "00", " 0", "0 ", "0_0", "٠"] {
        assert!(binding(source, &[alias.into()], &exe, GUEST).is_err());
        assert!(prompt("A000001", "s", &[(alias.into(), "0".into())]).is_err());
        assert!(prompt("A000001", "s", &[("0".into(), alias.into())]).is_err());
    }
    assert!(binding(source, &[], &exe, GUEST).is_err());
    assert!(binding(source, &["0".into(), "0".into()], &exe, GUEST).is_err());
    assert!(binding(
        "(program (return (param.get p9)))",
        &["0".into()],
        &exe,
        GUEST
    )
    .is_err());
    let non_writer = "(program (return (int 9)))";
    let exe = lower(&parse(non_writer, false).unwrap()).unwrap();
    assert!(binding(non_writer, &[], &exe, GUEST).is_err());
}

#[test]
fn binding_identity_checks_artifacts_slots_limits_and_guest() {
    use oeis_core::identity::{binding, decode, evaluation};
    let distinct = "(program (return (sub (param.get p0) (param.get p1))))";
    let shared = "(program (return (sub (param.get p0) (param.get p0))))";
    let ground = "(program (return (sub (int 3) (int 3))))";
    let mut exe = lower(&parse(ground, false).unwrap()).unwrap();
    let pair = ["3".to_owned(), "3".to_owned()];
    let a = binding(distinct, &pair, &exe, GUEST).unwrap();
    let b = binding(shared, &pair[..1], &exe, GUEST).unwrap();
    assert_ne!(
        a, b,
        "one shared slot and two slots give the same WASM and literals"
    );
    let fields = decode("binding/v1", &a).unwrap();
    assert_eq!(fields[1], distinct.as_bytes());
    assert_eq!(
        decode("parameters/v1", fields[2]).unwrap(),
        [b"bigint".as_slice(), b"3", b"bigint", b"3"]
    );
    assert_eq!(fields[3], ground.as_bytes());
    assert_eq!(fields[5], exe.wasm.as_slice());
    let evaluation_a = evaluation(&a, "visible", "policy").unwrap();
    assert_ne!(evaluation_a, evaluation(&b, "visible", "policy").unwrap());
    assert_ne!(evaluation_a, evaluation(&a, "revised", "policy").unwrap());
    assert_ne!(evaluation_a, evaluation(&a, "visible", "v2").unwrap());
    assert!(evaluation(&evaluation_a, "visible", "policy").is_err());
    assert_ne!(
        a,
        binding(distinct, &pair, &exe, b"different guest").unwrap()
    );
    exe.rules.fuel -= 1;
    assert_ne!(a, binding(distinct, &pair, &exe, GUEST).unwrap());
    exe.rules = Rules::default();
    exe.rules.memory_bytes /= 2;
    assert_ne!(a, binding(distinct, &pair, &exe, GUEST).unwrap());
    exe.rules.abi = "unrecognized".into();
    assert!(binding(distinct, &pair, &exe, GUEST).is_err());
    exe.rules = Rules::default();
    exe.literals[1] = "-4".into();
    assert!(binding(distinct, &pair, &exe, GUEST).is_err());
    assert!(binding(distinct, &["-4".into(), "3".into()], &exe, GUEST).is_err());
    assert_ne!(a, binding(distinct, &exe.literals, &exe, GUEST).unwrap());
    exe.wasm[0] ^= 1;
    assert!(binding(distinct, &exe.literals, &exe, GUEST).is_err());
}

#[test]
fn execution_owner_coalesces_live_consumers_across_bindings() {
    use std::sync::{Arc, Barrier};
    let mut runtime = Runtime::new(GUEST).unwrap();
    let source = "(program (return (add $index (param.get p0))))";
    let mut exe = lower(&parse("(program (return (add $index (int 3))))", false).unwrap()).unwrap();
    let owner = runtime.owner(source, &exe.literals, &exe).unwrap();
    let barrier = Barrier::new(12);
    std::thread::scope(|threads| {
        for _ in 0..12 {
            let same = runtime.owner(source, &exe.literals, &exe).unwrap();
            assert!(Arc::ptr_eq(&same, &owner));
            let barrier = &barrier;
            threads.spawn(move || {
                barrier.wait();
                assert_eq!(same.execute("-17").value.as_deref(), Some("-14"));
            });
        }
    });
    assert_eq!(owner.stats().calls, 1);
    assert_eq!(owner.stats().hits, 11);
    assert_eq!(owner.history("-17").len(), 1);
    assert!(owner.known("-16").is_none());
    for k in 100..140 {
        exe.literals[0] = k.to_string();
        let changed = runtime.owner(source, &exe.literals, &exe).unwrap();
        assert!(changed.known("-17").is_none());
        assert_ne!(changed.identity(), owner.identity());
    }
    assert_eq!(owner.execute("-17").value.as_deref(), Some("-14"));
    assert_eq!(owner.stats().calls, 1);
    owner.release("-17");
    assert!(owner.known("-17").is_none());
    assert_eq!(owner.stats().pinned, 0);
    assert_eq!(owner.stats().calls, 1);
    let weak = Arc::downgrade(&owner);
    drop(owner);
    assert!(weak.upgrade().is_none());
}

#[test]
fn execution_owner_separates_budgets_guests_and_interruptions() {
    let source = "(program (return (to_bigint (to_control $index))))";
    let mut exe = lower(&parse(source, false).unwrap()).unwrap();
    let mut runtime = Runtime::new(GUEST).unwrap();
    let ordinary = runtime.owner(source, &[], &exe).unwrap();
    for _ in 0..4 {
        assert_eq!(ordinary.execute("-1").outcome, "invalid_operation");
    }
    assert_eq!(ordinary.stats().calls, 1);
    assert_eq!(ordinary.stats().hits, 3);
    exe.rules.fuel = 1;
    let limited = runtime.owner(source, &[], &exe).unwrap();
    for _ in 0..2 {
        assert_eq!(limited.execute("8").outcome, "fuel_exhausted");
    }
    assert_eq!(limited.stats().calls, 1);
    assert_ne!(limited.identity(), ordinary.identity());
    assert_eq!(ordinary.execute("8").value.as_deref(), Some("8"));
    exe.rules = Rules::default();
    exe.rules.memory_bytes = 4096;
    let small = runtime.owner(source, &[], &exe).unwrap();
    assert_eq!(small.execute("8").outcome, "memory_exhausted");
    exe.rules = Rules::default();
    exe.rules.abi = "other".into();
    assert!(runtime.owner(source, &[], &exe).is_err());
    exe.rules = Rules::default();
    let mut external = Runtime::new(&wat::parse_str("(module)").unwrap()).unwrap();
    let missing_exports = external.owner(source, &[], &exe).unwrap();
    assert_ne!(ordinary.identity(), missing_exports.identity());
    for _ in 0..2 {
        assert_eq!(missing_exports.execute("8").outcome, "worker_failure");
        assert!(missing_exports.known("8").is_none());
    }
    assert_eq!(missing_exports.history("8").len(), 2);
    assert_eq!(missing_exports.stats().interrupted, 2);
    assert_eq!(missing_exports.stats().calls, 2);
}

#[test]
fn execution_owner_restores_one_exact_batch_or_nothing() {
    let mut runtime = Runtime::new(GUEST).unwrap();
    let source = "(program (return $index))";
    let exe = lower(&parse(source, false).unwrap()).unwrap();
    let owner = runtime.owner(source, &[], &exe).unwrap();
    let wide = format!("-9{}", "0".repeat(512));
    let first = owner.execute(&wide);
    let other = owner.execute("22");
    let fresh = Runtime::new(GUEST)
        .unwrap()
        .owner(source, &[], &exe)
        .unwrap();
    assert!(fresh
        .restore(b"wrong binding", std::slice::from_ref(&first))
        .is_err());
    assert_eq!(fresh.stats().pinned, 0);
    for _ in 0..2 {
        fresh
            .restore(owner.identity(), std::slice::from_ref(&first))
            .unwrap();
    }
    assert_eq!(fresh.stats().restored, 1);
    assert_eq!(fresh.execute(&wide), first);
    assert_eq!(fresh.stats().calls, 0);
    let mut conflict = first.clone();
    conflict.value = Some("9".into());
    assert!(fresh
        .restore(owner.identity(), &[other.clone(), conflict])
        .is_err());
    assert!(fresh.known("22").is_none());
    assert_eq!(fresh.known(&wide), Some(first));
    let mut alias = other.clone();
    alias.index = "+22".into();
    assert!(fresh.restore(owner.identity(), &[alias]).is_err());
    let mut interrupted = other.clone();
    interrupted.outcome = "worker_failure".into();
    interrupted.value = None;
    assert!(fresh.restore(owner.identity(), &[interrupted]).is_err());
    let mut bad = other.clone();
    bad.value = Some("21".into());
    assert!(fresh.restore(owner.identity(), &[other, bad]).is_err());
    assert_eq!(fresh.stats().pinned, 1);
    assert_eq!(fresh.stats().calls, 0);
}

#[test]
fn checked_grants_cover_all_thresholds_and_exact_tenth() {
    use oeis_core::runtime::{Grant, GrantPolicy};
    for prefix in (0..30)
        .chain(990..1010)
        .chain(9990..10010)
        .chain([usize::MAX])
    {
        let ordinary: u64 = match prefix {
            0..20 => 1,
            20..1000 => 4,
            1000..10000 => 16,
            _ => 64,
        };
        for extra in 0..=3 {
            let manual = ordinary * 4u64.pow(extra as u32);
            let old = Grant::new(1, GrantPolicy::V1, prefix, None, extra, None).unwrap();
            assert_eq!(old.limit, manual);
            for (count, improvement, extent) in [
                (0, false, None),
                (1, true, None),
                (4, false, None),
                (4, false, Some(1100)),
                (4, false, Some(1111)),
                (4, false, Some(1112)),
            ] {
                if extent.is_some_and(|n| n <= prefix) {
                    continue;
                }
                let priority =
                    count == 0 || improvement || extent.is_some_and(|n| (n - prefix) * 10 <= n);
                let automatic = match prefix {
                    0..1000 => ordinary,
                    1000..10000 if priority => 64,
                    1000..10000 => 16,
                    _ => 128,
                };
                let grant = Grant::new(
                    1,
                    GrantPolicy::V2,
                    prefix,
                    extent,
                    extra,
                    Some((count, improvement, 11)),
                )
                .unwrap();
                assert_eq!(grant.limit, manual.max(automatic));
            }
        }
    }
    for (p, expected) in [(1799, 16), (1800, 64), (1801, 64)] {
        assert_eq!(
            Grant::new(1, GrantPolicy::V2, p, Some(2000), 0, Some((2, false, 3)))
                .unwrap()
                .limit,
            expected
        );
    }
    assert!(Grant::new(u64::MAX, GrantPolicy::V1, 20, None, 0, None).is_err());
    assert!(Grant::new(1, GrantPolicy::V2, 1000, None, 0, None).is_err());
    assert!(Grant::new(1, GrantPolicy::V1, 20, None, 4, None).is_err());
}

#[test]
fn direct_ceiling_is_not_an_attempt_at_every_lower_limit() {
    let source = "(program (return $index))";
    let mut exe = lower(&parse(source, false).unwrap()).unwrap();
    let mut rt = Runtime::new(GUEST).unwrap();
    let ordinary = rt.owner(source, &[], &exe).unwrap();
    ordinary.execute("-17");
    exe.rules.fuel = ordinary.stats().fuel_used.div_ceil(8);
    let owner = rt.owner(source, &[], &exe).unwrap();
    let base = exe.rules.fuel;
    let high = owner.verify_at("-17", base * 16, true).unwrap();
    assert_eq!(high.answer.value.as_deref(), Some("-17"));
    assert_eq!(owner.attempts("-17").len(), 1);
    assert_eq!(owner.attempts("-17")[0].0, base * 16);
    assert!(owner.verify_at("-17", base * 4, false).is_none());
    assert_eq!(owner.stats().calls, 1);
    let saved = owner.snapshot().unwrap();
    let fresh = Runtime::new(GUEST)
        .unwrap()
        .owner(source, &[], &exe)
        .unwrap();
    fresh.import(&saved).unwrap();
    assert_eq!(
        fresh.verify_at("-17", base * 128, false).unwrap().fuel,
        base * 16
    );
    assert_eq!(fresh.execute("-17").outcome, "fuel_exhausted");
    assert_eq!(
        fresh
            .verify_at("-17", base * 4, true)
            .unwrap()
            .answer
            .outcome,
        "fuel_exhausted"
    );
    assert_eq!(fresh.stats().calls, 2);
    assert_eq!(
        fresh
            .attempts("-17")
            .iter()
            .map(|a| a.0)
            .collect::<Vec<_>>(),
        [base, base * 4, base * 16]
    );

    // Build the predecessor's payload independently of the new writer.
    let old = |calls: &[(u64, oeis_core::runtime::Execution)]| {
        let data =
            serde_json::to_vec(&(vec![fresh.known("-17").unwrap()], vec![("-17", calls)])).unwrap();
        oeis_core::identity::encode(
            "execution-ledger/prefix-fuel-v1",
            &[owner.identity(), &data],
        )
        .unwrap()
    };
    let attempts = fresh.attempts("-17");
    let historical = Runtime::new(GUEST)
        .unwrap()
        .owner(source, &[], &exe)
        .unwrap();
    assert!(historical.import(&old(&attempts[2..])).is_err());
    assert!(historical.attempts("-17").is_empty());
    historical.import(&old(&attempts[1..])).unwrap();
    assert_eq!(historical.attempts("-17"), attempts);
    assert_eq!(historical.stats().calls, 0);
    assert_eq!(historical.stats().restored, 3);
}
