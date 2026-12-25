//! The proof route is opt-in here. Production matching must not depend on it.
#[path = "support/exclusion.rs"]
mod checker;
#[path = "support/producer.rs"]
mod producer;
use producer::{Certificate, Filter};

use oeis_core::{
    catalog::Prompt,
    language::parse,
    lowering::{lower, Lowered},
    runtime::Runtime,
    GUEST,
};

const SUM: &str = "(program (local $b0 bigint) (local $c0 control)
    (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (get $c0)))))
    (return (get $b0)))";
const OTHER: &str = "A000002";

fn freeze(structure: &str, arguments: &[String]) -> Lowered {
    let mut ground = structure.to_owned();
    for (slot, value) in arguments.iter().enumerate() {
        ground = ground.replace(&format!("(param.get p{slot})"), &format!("(int {value})"));
    }
    lower(&parse(&ground, false).unwrap()).unwrap()
}

fn prompt(index: &str, expected: &str) -> Prompt {
    Prompt {
        revision: "test".into(),
        entry: OTHER.into(),
        terms: vec![(index.into(), expected.into())],
    }
}

fn origins() -> Vec<String> {
    vec!["A000001".into()]
}

#[test]
fn signed_small_domains_agree_with_every_return_and_never_prove_equality() {
    let mut runtime = Runtime::new(GUEST).unwrap();
    let sources = [
        "(program (return (add (param.get p0) $index)))",
        "(program (return (sub $index (param.get p0))))",
        "(program (return (mul $index (param.get p0))))",
        "(program (local $b0 bigint) (local $b1 bigint) (local $c0 control)
         (set $b1 (param.get p0)) (loop $c0 (to_control $index)
         (set $b0 (add (get $b0) (get $b1)))
         (set $b1 (sub (get $b0) (to_bigint (get $c0))))) (return (get $b1)))",
    ];
    for source in sources {
        let structure = parse(source, true).unwrap().source;
        for constant in -3..=3 {
            let assignment = [constant.to_string()];
            let exe = freeze(&structure, &assignment);
            let filter = Filter::prepare(&structure, &assignment, &exe, GUEST).unwrap();
            let guest = runtime.prepare(&exe).unwrap();
            for n in -6..=12 {
                let index = n.to_string();
                let answer = guest.execute(&index);
                for expected in -7..=7 {
                    let target = prompt(&index, &expected.to_string());
                    for modulus in [2, 3, 5, 7] {
                        let proof = filter.exclude(&origins(), &target, &index, modulus);
                        let Some(value) = &answer.value else {
                            assert_eq!(answer.outcome, "invalid_operation");
                            assert!(proof.is_none());
                            continue;
                        };
                        let actual: i32 = value.parse().unwrap();
                        assert_eq!(proof.is_some(), (actual - expected) % modulus as i32 != 0);
                        if let Some(cert) = proof {
                            assert_eq!(cert.residue, actual.rem_euclid(modulus as i32) as u32);
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn zero_trips_phase_and_final_counter_survive_a_cycle_jump() {
    for source in [
        SUM,
        "(program (local $b0 bigint) (local $c0 control)
        (set $c0 (control 1))
        (loop $c0 (get $c0) (set $b0 (add (get $b0) (int 1))))
        (loop $c0 (to_control $index)
            (set $b0 (add (get $b0) (to_bigint (get $c0)))))
        (return (add (to_bigint (get $c0)) (get $b0))))",
    ] {
        let structure = parse(source, true).unwrap().source;
        let exe = freeze(&structure, &[]);
        let filter = Filter::prepare(&structure, &[], &exe, GUEST).unwrap();
        for count in [0_i64, 1, 2, 7, 1027, i64::from(i32::MAX)] {
            let value = count * (count - 1) / 2 + if source == SUM { 0 } else { 1 + count };
            let index = count.to_string();
            let wrong = prompt(&index, &(value + 1).to_string());
            let indistinguishable = prompt(&index, &(value + 210).to_string());
            for modulus in [2, 3, 5, 7] {
                assert!(filter
                    .exclude(&origins(), &indistinguishable, &index, modulus)
                    .is_none());
                let cert = filter.exclude(&origins(), &wrong, &index, modulus).unwrap();
                assert_eq!(i64::from(cert.residue), value % i64::from(modulus));
                if count > 1024 {
                    assert!(cert.loops.last().unwrap().cycle.is_some());
                }
                assert!(checker::verify(
                    &structure,
                    &[],
                    &exe,
                    GUEST,
                    &origins(),
                    &wrong,
                    &index,
                    &cert
                ));
            }
        }
        for n in ["-1", "2147483648", "18446744073709551616"] {
            assert!(filter.exclude(&origins(), &prompt(n, "1"), n, 2).is_none());
        }
    }
}

#[test]
fn unsupported_control_and_ambiguous_bounds_defer_even_on_dead_paths() {
    let unsupported = [
        "(program (return (select (eq $index (int 0)) (int 1) (int 0))))",
        "(program (local $c0 control) (local $c1 control)
         (loop $c0 (control 0) (loop $c1 (control 1))) (return (int 1)))",
        "(program (local $c0 control) (local $c1 control)
         (loop $c0 (control 1) (set $c1 (control 1))) (return (int 1)))",
        "(program (local $b0 bigint) (local $c0 control)
         (set $b0 $index) (loop $c0 (to_control (get $b0))) (return (int 1)))",
        "(program (local $c0 control) (loop $c0 (increment (to_control $index))) (return (int 1)))",
        "(program (local $b0 bigint) (local $c0 control)
         (loop $c0 (control 1) (set $b0 (to_bigint (to_control (sub (int 0) (int 1))))))
         (return (int 1)))",
        "(program (local $b0 bigint) (if (true) (then (set $b0 (int 1))) (else ))
         (return (get $b0)))",
    ];
    for source in unsupported {
        let structure = parse(source, true).unwrap().source;
        let exe = freeze(&structure, &[]);
        let n = "2147483647";
        let proof = Filter::prepare(&structure, &[], &exe, GUEST)
            .and_then(|f| f.exclude(&origins(), &prompt(n, "0"), n, 2));
        assert!(proof.is_none(), "{structure}");
    }
}

#[test]
fn stale_lowering_wrong_binding_unrequested_inputs_and_forged_cycles_are_rejected() {
    let structure = parse(SUM, false).unwrap().source;
    let exe = freeze(&structure, &[]);
    let filter = Filter::prepare(&structure, &[], &exe, GUEST).unwrap();
    let n = "1000000";
    let target = prompt(n, "1");
    assert!(filter.exclude(&[OTHER.into()], &target, n, 2).is_none());
    assert!(filter.exclude(&origins(), &target, "1", 2).is_none());
    assert!(filter.exclude(&origins(), &target, n, 0).is_none());
    let mut stale = exe.clone();
    stale.wasm.extend([0, 2, 0, 0]);
    assert!(Filter::prepare(&structure, &[], &stale, GUEST).is_none());
    assert!(Filter::prepare(&structure, &[], &exe, b"other guest").is_none());
    let slot = "(program (return (param.get p0)))";
    let bound = freeze(slot, &["1".into()]);
    assert!(Filter::prepare(slot, &["3".into()], &bound, GUEST).is_none());

    let proof = filter.exclude(&origins(), &target, n, 2).unwrap();
    let verify =
        |p: &Certificate| checker::verify(&structure, &[], &exe, GUEST, &origins(), &target, n, p);
    let bytes = serde_json::to_vec(&proof).unwrap();
    assert!(verify(&serde_json::from_slice(&bytes).unwrap()));
    assert!(serde_json::from_slice::<Certificate>(&bytes[..bytes.len() - 1]).is_err());
    assert!(!checker::verify(
        &structure,
        &[],
        &stale,
        GUEST,
        &origins(),
        &target,
        n,
        &proof
    ));
    assert!(!checker::verify(
        &structure,
        &[],
        &exe,
        GUEST,
        &origins(),
        &prompt(n, "3"),
        n,
        &proof
    ));
    let damage: &[fn(&mut Certificate)] = &[
        |p| p.version.clear(),
        |p| p.binding[0] ^= 1,
        |p| p.index.push('0'),
        |p| p.modulus = 1,
        |p| p.residue ^= 1,
        |p| p.loops[0].count -= 1,
        |p| p.loops[0].initial[0] ^= 1,
        |p| p.loops[0].terminal[0] ^= 1,
        |p| p.loops[0].cycle = Some((0, 0)),
        |p| p.loops[0].cycle = Some((0, 1)), // same accumulator, wrong counter phase
        |p| p.loops[0].cycle = Some((0, 2)), // same phase, different accumulator
        |p| p.loops[0].cycle = Some((u32::MAX, 2)),
        |p| p.loops.clear(),
    ];
    for mutate in damage {
        let mut forged = proof.clone();
        mutate(&mut forged);
        assert!(!verify(&forged));
    }
}

#[test]
fn a_witness_neither_predicts_exhaustion_nor_substitutes_for_a_retry() {
    let s = parse(SUM, false).unwrap().source;
    let mut cheap = freeze(&s, &[]);
    cheap.rules.fuel = 20_000;
    let mut high = cheap.clone();
    high.rules.fuel = 64_000_000;
    let n = "4096";
    let target = prompt(n, "1");
    let proof = Filter::prepare(&s, &[], &cheap, GUEST)
        .unwrap()
        .exclude(&origins(), &target, n, 2)
        .unwrap();
    assert!(checker::verify(
        &s,
        &[],
        &cheap,
        GUEST,
        &origins(),
        &target,
        n,
        &proof
    ));
    assert!(!checker::verify(
        &s,
        &[],
        &high,
        GUEST,
        &origins(),
        &target,
        n,
        &proof
    ));
    let mut runtime = Runtime::new(GUEST).unwrap();
    assert_eq!(
        runtime.prepare(&cheap).unwrap().execute(n).outcome,
        "fuel_exhausted"
    );
    assert_eq!(
        runtime.prepare(&high).unwrap().execute(n).value.as_deref(),
        Some("8386560")
    );
}

#[test]
fn signed_wide_aliases_preserve_every_ordered_write() {
    use dashu_int::IBig;
    let source = "(program (local $b0 bigint) (local $c0 control) (set $b0 (param.get p0))
        (loop $c0 (control 1) (set $b0 (sub (get $b0) $index))
        (set $b0 (mul (get $b0) (param.get p0)))) (return (get $b0)))";
    let s = parse(source, true).unwrap().source;
    let coeff = -(IBig::ONE << 1024usize) + IBig::ONE;
    let index = -(IBig::ONE << 768usize) + IBig::from(11);
    let n = index.to_string();
    let expected = (&coeff - &index) * &coeff;
    let args = [coeff.to_string()];
    let exe = freeze(&s, &args);
    let answer = Runtime::new(GUEST)
        .unwrap()
        .prepare(&exe)
        .unwrap()
        .execute(&n);
    assert_eq!(answer.value, Some(expected.to_string()));
    let filter = Filter::prepare(&s, &args, &exe, GUEST).unwrap();
    let target = prompt(&n, &(expected + IBig::ONE).to_string());
    let proof = filter.exclude(&origins(), &target, &n, 7).unwrap();
    assert!(checker::verify(
        &s,
        &args,
        &exe,
        GUEST,
        &origins(),
        &target,
        &n,
        &proof
    ));
}

#[path = "support/proofs.rs"]
mod study;
