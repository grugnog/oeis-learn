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
    use oeis_core::{fit::fit, grammar::accumulator_edit, lowering::lower, runtime::Runtime, GUEST};
    let parent = parse("(program (return (int 0)))", true).unwrap();
    let single = parse(&accumulator_edit(&parent, 8, 128).unwrap(), true).unwrap();
    let terms = vec![("-2".into(), "4".into()), ("0".into(), "0".into()), ("1".into(), "1".into())];
    assert_eq!(fit(&single, &terms, true).assignment, ["1"]);
    let coupled = parse(&accumulator_edit(&parent, 3, 128).unwrap(), true).unwrap();
    assert_eq!(coupled.locals.len(), 4);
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
    assert_eq!(Runtime::new(GUEST).unwrap().run(&tiny, &["-2".into()]).unwrap()[0].outcome, "fuel_exhausted");
}
