use oeis_core::{
    grammar::{draw, encode, Prefix},
    language::parse,
};
const CONTROL:&str="(program (local $acc bigint) (local $i control) (if (lt $index (int 0)) (then (set $acc (param.get p33))) (else (loop $i (to_control $index) (set $acc (add (get $acc) (param.get p33)))))) (return (get $acc)))";
#[test]
fn branch_loop_shared_slot_round_trip() {
    let p = parse(CONTROL, true).unwrap();
    let tokens = encode(&p).unwrap();
    let mut prefix = Prefix::new(tokens.len());
    for t in tokens {
        assert!(prefix.allowed().contains(&t));
        prefix.consume(t).unwrap();
    }
    assert_eq!(prefix.finish().unwrap(), p.source);
}
#[test]
fn independent_walks_close() {
    for budget in 4..120 {
        let s = draw(budget, budget as u64).unwrap();
        parse(&s, true).unwrap();
    }
}

#[test]
fn subtree_edits_preserve_scope_and_shared_slot_syntax() {
    let p = parse(CONTROL, true).unwrap();
    let mut changes = 0;
    for seed in 0..64 {
        let edit = oeis_core::grammar::edit(&p, seed, 16).unwrap();
        let q = parse(&edit, true).unwrap();
        assert!(encode(&q).is_ok());
        changes += usize::from(q.source != p.source);
    }
    assert!(changes > 0);
}

#[test]
fn structural_references_have_no_eight_slot_ceiling() {
    let expr = (1..12).fold("(param.get p901)".to_owned(), |acc, i| {
        format!("(add {acc} (param.get p{}))", 901 + i)
    });
    let p = parse(
        &format!("(program (return (sub {expr} (param.get p912))))"),
        true,
    )
    .unwrap();
    assert_eq!(p.parameters.len(), 12);
    let tokens = encode(&p).unwrap();
    let mut state = Prefix::new(tokens.len());
    for t in tokens {
        state.consume(t).unwrap();
    }
    assert_eq!(state.finish().unwrap(), p.source);
}

#[test]
fn accumulator_edits_compose_with_typed_locals_and_reach_signed_indices() {
    use oeis_core::{
        fit::fit, grammar::accumulator_edit, lowering::lower, runtime::Runtime, GUEST,
    };
    let parent = parse("(program (return (int 0)))", true).unwrap();
    let single = parse(&accumulator_edit(&parent, 8, 128).unwrap(), true).unwrap();
    let terms = vec![
        ("-2".into(), "4".into()),
        ("0".into(), "0".into()),
        ("1".into(), "1".into()),
    ];
    assert_eq!(fit(&single, &terms, true).assignment, ["1"]);
    let coupled = parse(&accumulator_edit(&parent, 3, 128).unwrap(), true).unwrap();
    assert_eq!(coupled.locals.len(), 4);
    let mut acc = 0;
    let mut previous = 1;
    let coupled_terms = (0..=3)
        .map(|index| {
            let value = acc;
            (acc, previous) = (3 * acc + previous + 2, acc);
            (index.to_string(), value.to_string())
        })
        .collect::<Vec<_>>();
    assert_eq!(
        coupled_terms
            .iter()
            .map(|(_, y)| y.as_str())
            .collect::<Vec<_>>(),
        ["0", "3", "11", "38"]
    );
    let coupled_fit = fit(&coupled, &coupled_terms, true);
    assert_eq!(coupled_fit.assignment, ["2"]);
    let candidate = lower(&parse(&coupled_fit.ground.unwrap(), false).unwrap()).unwrap();
    let indices = coupled_terms
        .iter()
        .map(|(x, _)| x.clone())
        .collect::<Vec<_>>();
    let executed = Runtime::new(GUEST)
        .unwrap()
        .run(&candidate, &indices)
        .unwrap();
    for (row, (index, value)) in executed.into_iter().zip(coupled_terms) {
        assert_eq!((row.index, row.value), (index, Some(value)));
    }
    let compound = parse(&accumulator_edit(&coupled, 8, 128).unwrap(), true).unwrap();
    assert_eq!(compound.parameters, [0, 1]);
    let mut prefix = Prefix::new(128);
    for t in encode(&compound).unwrap() {
        prefix.consume(t).unwrap();
    }
    assert_eq!(prefix.finish().unwrap(), compound.source);
    assert!(accumulator_edit(&coupled, 8, 16).is_err());
    let grounded = fit(&single, &terms, true).ground.unwrap();
    let mut tiny = lower(&parse(&grounded, false).unwrap()).unwrap();
    tiny.rules.fuel = 1;
    assert_eq!(
        Runtime::new(GUEST)
            .unwrap()
            .run(&tiny, &["-2".into()])
            .unwrap()[0]
            .outcome,
        "fuel_exhausted"
    );
}

#[test]
fn local_recurrence_corrections_fit_visible_terms_and_execute_later_indices() {
    use oeis_core::{
        fit::fit, grammar::refined_accumulator_edit, lowering::lower, runtime::Runtime, GUEST,
    };
    let parent = parse("(program (local $b bigint) (local $c control) (loop $c (to_control $index) (set $b (add (get $b) (int 1)))) (return (get $b)))", true).unwrap();
    let corrections: [fn(i64) -> i64; 4] = [
        |n| n + 3,
        |n| 4 * n,
        |n| n + 3 * n * (n - 1) / 2,
        |n| n + if n > 0 { 3 } else { 0 },
    ];
    let mut runtime = Runtime::new(GUEST).unwrap();
    for expected in corrections {
        let visible = (0..4)
            .map(|n| (n.to_string(), expected(n).to_string()))
            .collect();
        assert!((0..64).any(|seed| {
            let source = refined_accumulator_edit(&parent, seed, 128).unwrap();
            assert_eq!(source.matches("(loop ").count(), 1);
            let program = parse(&source, true).unwrap();
            let Some(ground) = fit(&program, &visible, true).ground else {
                return false;
            };
            let executable = lower(&parse(&ground, false).unwrap()).unwrap();
            let values = runtime
                .run(&executable, &["5".into(), "11".into()])
                .unwrap();
            values
                .iter()
                .zip([5, 11])
                .all(|(row, n)| row.value == Some(expected(n).to_string()))
        }));
    }
    // Changing the first accumulator would put a fitted value in the next loop bound.
    let control = parse("(program (local $b bigint) (local $c control) (loop $c (to_control $index) (set $b (add (get $b) (int 1)))) (loop $c (to_control (get $b)) (set $b (int 1))) (return (get $b)))", true).unwrap();
    for seed in 0..32 {
        let child = parse(
            &refined_accumulator_edit(&control, seed, 128).unwrap(),
            true,
        )
        .unwrap();
        let result = fit(&child, &vec![("1".into(), "1".into())], true);
        assert_ne!(result.outcome, "unsupported");
    }
}

#[test]
fn writer_tokens_require_one_complete_canonical_program() {
    use oeis_core::grammar::VOCAB;

    let program = parse(
        "(program (return (add (param.get p33) (param.get p33))))",
        true,
    )
    .unwrap();
    let tokens = encode(&program).unwrap();
    assert_eq!(
        tokens.iter().map(|&id| VOCAB[id]).collect::<Vec<_>>(),
        ["body", "return", "add", "new_slot", "slot", "use", "eos"]
    );
    let mut state = Prefix::new(tokens.len());
    for &token in &tokens {
        assert!(state.finish().is_err());
        assert!(state.consume(VOCAB.len()).is_err());
        assert!(state.consume(0).is_err());
        state.consume(token).unwrap();
    }
    assert_eq!(state.finish().unwrap(), program.source);
    assert!(state.consume(2).is_err());
    let mut short = Prefix::new(tokens.len() - 1);
    assert!(tokens
        .into_iter()
        .any(|token| short.consume(token).is_err()));
}

#[test]
fn binding_checks_canonical_signed_assignments_and_shared_slots() {
    use oeis_core::{identity, lowering::lower, GUEST};

    let source = parse(CONTROL, true).unwrap().source;
    for value in [
        "0".to_string(),
        "-1".to_string(),
        format!("-{}", "9".repeat(500)),
    ] {
        let ground = source.replace("(param.get p0)", &format!("(int {value})"));
        let exe = lower(&parse(&ground, false).unwrap()).unwrap();
        let binding =
            identity::binding(&source, std::slice::from_ref(&value), &exe, GUEST).unwrap();
        let fields = identity::decode("binding/v1", &binding).unwrap();
        assert_eq!(fields[1], source.as_bytes());
        assert_eq!(fields[3], ground.as_bytes());
        assert_eq!(
            identity::decode("parameters/v1", fields[2]).unwrap(),
            [b"bigint".as_slice(), value.as_bytes()]
        );
        assert!(identity::binding(&source, &[], &exe, GUEST).is_err());
        assert!(identity::binding(&source, &[value.clone(), value], &exe, GUEST).is_err());
        for invalid in ["-0", "00", "+1", "", "invalid", "7"] {
            assert!(identity::binding(&source, &[invalid.into()], &exe, GUEST).is_err());
        }
    }
}
