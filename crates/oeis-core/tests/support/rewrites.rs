//! Seeded, typed expression mutations with explicit control-flow scaffolds.
//! Each read has a declaration. Preserve the seed before reducing a witness.
use oeis_core::{grammar, language::parse};

fn next(seed: &mut u64, count: usize) -> usize {
    *seed = seed
        .wrapping_mul(6364136223846793005)
        .wrapping_add(1442695040888963407);
    (*seed >> 32) as usize % count
}

fn big(seed: &mut u64, depth: usize) -> String {
    if depth == 0 {
        return [
            "$index",
            "(param.get p0)",
            "(get $b0)",
            "(int 0)",
            "(int 1)",
        ][next(seed, 5)]
        .into();
    }
    let a = big(seed, depth - 1);
    let b = big(seed, depth - 1);
    match next(seed, 5) {
        0 => format!("(add {a} {b})"),
        1 => format!("(sub {a} (sub {a} {b}))"),
        2 => format!("(mul {a} {b})"),
        3 => format!("(to_bigint (to_control {a}))"),
        _ => format!("(select (lt {a} (int 0)) {b} {b})"),
    }
}

pub fn program(mut seed: u64) -> String {
    let depth = 1 + (seed & 1) as usize;
    let expr = big(&mut seed, depth);
    let stmt = match next(&mut seed, 5) {
        0 => format!("(set $b1 {expr}) (set $b1 {expr})"),
        1 => format!("(if (false) (then (set $c0 (to_control $index))) (else (set $b1 {expr})))"),
        2 => format!("(set $b1 {expr}) (loop $c0 (control 1) (set $b1 {expr}))"),
        3 => format!("(set $b1 {expr}) (set $b0 $index) (set $b1 {expr})"),
        _ => format!("(loop $c0 (control 0) (loop $c1 (control 1) (set $b1 {expr})))"),
    };
    let source = format!("(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (local $c1 control) (set $b0 (param.get p0)) {stmt} (return (get $b1)))");
    let writer = parse(&source, true).unwrap();
    let encoded = grammar::encode(&writer).unwrap();
    let mut prefix = grammar::Prefix::new(encoded.len());
    for t in encoded {
        prefix.consume(t).unwrap();
    }
    assert_eq!(prefix.finish().unwrap(), writer.source);
    writer.source
}

/// Every scaffold includes a genuine loop proof opportunity and an
/// independent live or fallible expression that must remain observable.
pub fn counted(mut seed: u64) -> String {
    let term = big(&mut seed, 1);
    let extra = match next(&mut seed, 4) {
        0 => "(increment (get $c0))",
        1 => "(increment (increment (control 1)))",
        2 => "(to_control $index)",
        _ => "(increment (to_control (param.get p0)))",
    };
    let update = ["(get $b1)", "$index"][next(&mut seed, 2)];
    let body =
        format!("(set $b0 (add (get $b0) (to_bigint {extra}))) (set $b1 (add {term} (get $b1)))");
    format!("(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (set $b0 (param.get p0)) (loop $c0 (to_control $index) {body}) (return {update}))")
}
