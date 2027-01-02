use oeis_core::{
    grammar,
    language::parse,
    simplify::{self, normalize},
};
use std::sync::LazyLock;

// The structural cost guard compares against exactly the selected v4 core rules.
static BASELINE: LazyLock<Vec<String>> = LazyLock::new(|| {
    simplify::COST_BASELINE
        .iter()
        .map(|s| s.to_string())
        .collect()
});

#[test]
fn active_rules_have_ordered_guards_and_replayable_versions() {
    let active = simplify::discovery_rules();
    assert_eq!(active.len(), simplify::GUARDS.len());
    for ((name, guard), actual) in simplify::GUARDS.iter().zip(&active) {
        assert_eq!(*name, actual);
        assert!(!guard.is_empty());
    }
    let source = "(program (return (to_bigint (control 1))))";
    let mut reverse = active.clone();
    reverse.reverse();
    let current = normalize(source, &reverse, Some(&[])).unwrap();
    assert_eq!(current.version, "typed-rewrite/v6");
    assert_eq!(current.rules, active);
    assert_eq!(current.structure, "(program (return (int 1)))");
    let baseline = normalize(source, &BASELINE, Some(&[])).unwrap();
    assert_eq!(baseline.version, "typed-rewrite/v4");
    assert_eq!(baseline.rules, *BASELINE);
    assert_eq!(baseline.structure, source);
}

fn result(expr: &str, rule: &str) -> String {
    normalize(
        &format!("(program (return {expr}))"),
        &[rule.to_string()],
        None,
    )
    .unwrap()
    .structure
}

#[test]
fn isolated_expressions_and_eager_boundaries() {
    for (rule, expr, reduced) in [
        ("add-zero", "(add $index (int 0))", "$index"),
        ("add-zero", "(sub $index (int 0))", "$index"),
        ("multiply", "(mul (int 1) $index)", "$index"),
        ("multiply", "(mul $index (int 0))", "(int 0)"),
        ("cancel", "(sub $index $index)", "(int 0)"),
        (
            "cast-round-trip",
            "(to_bigint (to_control (int 1)))",
            "(int 1)",
        ),
        ("select", "(select (true) $index (int 0))", "$index"),
    ] {
        assert_eq!(result(expr, rule), format!("(program (return {reduced}))"));
    }
    let bad = "(to_bigint (to_control $index))";
    for (rule, expr) in [
        ("multiply", format!("(mul {bad} (int 0))")),
        ("cancel", format!("(sub {bad} {bad})")),
        ("select", format!("(select (true) $index {bad})")),
    ] {
        assert_eq!(result(&expr, rule), format!("(program (return {expr}))"));
    }
    assert_eq!(
        result("(add $index (int 1))", "commute"),
        result("(add (int 1) $index)", "commute")
    );
}

#[test]
fn compaction_preserves_shared_slots_and_is_idempotent() {
    let original = "(program (local $b0 bigint) (set $b0 (param.get p0)) (return (add (param.get p1) (param.get p1))))";
    let n = normalize(original, &BASELINE, Some(&["0".into(), "7".into()])).unwrap();
    assert_eq!(n.slot_map, vec![1]);
    assert_eq!(n.assignment.as_ref().unwrap(), &["7"]);
    let again = normalize(&n.structure, &BASELINE, n.assignment.as_deref()).unwrap();
    assert_eq!(again.structure, n.structure);
    assert!(again.trace.is_empty());
    let p = parse(&n.structure, true).unwrap();
    let mut decoder = grammar::Prefix::new(128);
    for t in grammar::encode(&p).unwrap() {
        decoder.consume(t).unwrap();
    }
    assert_eq!(decoder.finish().unwrap(), n.structure);
    let kept = normalize(original, &[], None).unwrap();
    assert_eq!(kept.structure, original);
    assert!(kept.trace.is_empty());
}

#[test]
fn guard_dead_stores_and_loop_exit() {
    for source in [
        "(program (local $c0 control) (set $c0 (to_control $index)) (return $index))",
        "(program (local $c0 control) (loop $c0 (control 1) ) (return (to_bigint (get $c0))))",
    ] {
        let out = normalize(source, &BASELINE, None).unwrap();
        assert_eq!(out.structure, parse(source, true).unwrap().source);
    }
    let source =
        "(program (if (eq (int 0) (int 1)) (then ) (else )) (return (add $index (int 0))))";
    let n = normalize(source, &BASELINE, None).unwrap();
    assert_eq!(n.structure, "(program (return $index))");
    assert!(n.trace.len() >= 2);
}

#[test]
fn casts_at_both_control_bounds_and_frozen_bindings() {
    let source = "(program (return (to_bigint (to_control (param.get p0)))))";
    let rules = ["cast-round-trip".to_string()];
    for (value, folded) in [
        ("0", true),
        ("2147483647", true),
        ("2147483648", false),
        ("-1", false),
    ] {
        let n = normalize(source, &rules, Some(&[value.to_string()])).unwrap();
        assert_eq!(n.structure == "(program (return (param.get p0)))", folded);
        assert_eq!(n.assignment.unwrap(), [value]);
    }
}

#[test]
fn isolate_each_statement_rule_and_keep_loop_carried_reads() {
    let cases = [
        ("branch", "(if (true) (then ) (else ))"),
        ("identity-store", "(set $b0 (get $b0))"),
        ("dead-store", "(set $b0 $index)"),
        ("dead-loop", "(loop $c0 (control 1) )"),
    ];
    for (rule, stmt) in cases {
        let s = format!("(program (local $b0 bigint) (local $c0 control) {stmt} (return $index))");
        let n = normalize(&s, &[rule.into()], None).unwrap();
        assert_eq!(n.trace, [rule]);
        assert!(!n.structure.contains(stmt));
    }
    let looped="(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (get $b1)) (set $b1 (add (get $b0) (int 1)))) (return (get $b0)))";
    assert_eq!(
        normalize(looped, &["dead-store".into()], None)
            .unwrap()
            .structure,
        looped
    );
    let guarded="(program (return (select (eq (to_bigint (to_control $index)) (to_bigint (to_control $index))) (int 1) (int 0))))";
    assert_eq!(
        normalize(guarded, &["compare".into()], None)
            .unwrap()
            .structure,
        guarded
    );
}

#[test]
fn generated_normal_forms_are_stable() {
    for seed in 0..150 {
        let Ok(source) = grammar::draw(64, seed) else {
            continue;
        };
        let n = normalize(&source, &BASELINE, None).unwrap();
        let again = normalize(&n.structure, &BASELINE, None).unwrap();
        assert_eq!(n.structure, again.structure, "{source}");
        assert!(again.trace.is_empty(), "{source}");
    }
}

#[test]
fn shared_slots_survive_commutative_ordering() {
    let a = "(program (return (sub (param.get p0) (add (param.get p0) (param.get p1)))))";
    let b = "(program (return (sub (param.get p0) (add (param.get p1) (param.get p0)))))";
    let reordered = "(program (local $b0 bigint) (set $b0 (param.get p0)) (return (sub (param.get p1) (add (param.get p0) (param.get p1)))))";
    let compacted = normalize(reordered, &BASELINE, Some(&["2".into(), "3".into()])).unwrap();
    assert_eq!(compacted.slot_map, [1, 0]);
    assert_eq!(
        normalize(
            &compacted.structure,
            &BASELINE,
            compacted.assignment.as_deref()
        )
        .unwrap()
        .structure,
        compacted.structure
    );
    for binding in [["2".into(), "3".into()], ["5".into(), "7".into()]] {
        let left = normalize(a, &BASELINE, Some(&binding)).unwrap();
        let right = normalize(b, &BASELINE, Some(&binding)).unwrap();
        assert_eq!(
            (left.structure, left.assignment),
            (right.structure, right.assignment)
        );
    }
}

#[test]
fn first_commutative_use_is_ordered_by_later_occurrences() {
    let expr = |name| {
        format!("(program (return (sub (add (param.get p0) (param.get p1)) (mul (param.get {name}) (param.get {name})))))")
    };
    let left = normalize(&expr("p0"), &BASELINE, Some(&["2".into(), "3".into()])).unwrap();
    let right = normalize(&expr("p1"), &BASELINE, Some(&["3".into(), "2".into()])).unwrap();
    assert_eq!(
        (&left.structure, &left.assignment),
        (&right.structure, &right.assignment)
    );
    let again = normalize(&left.structure, &BASELINE, left.assignment.as_deref()).unwrap();
    assert_eq!(
        (left.structure, left.assignment),
        (again.structure, again.assignment)
    );
}

#[test]
fn isolated_compare_compact_and_fallible_commute() {
    let s = "(program (return (select (eq (int 0) (int 1)) $index (int 0))))";
    let n = normalize(s, &["compare".into()], None).unwrap();
    assert_eq!(n.trace, ["compare"]);
    assert!(n.structure.contains("(false)"));
    let s = "(program (local $b0 bigint) (return (add (param.get p0) (param.get p0))))";
    let n = normalize(s, &["compact".into()], Some(&["5".into()])).unwrap();
    assert_eq!(n.trace, ["compact"]);
    assert_eq!(n.slot_map, [0]);
    let s = "(add (to_bigint (to_control $index)) (int 1))";
    assert_eq!(result(s, "commute"), format!("(program (return {s}))"));
}

#[test]
fn seeded_switches_preserve_grammar_and_binding_provenance() {
    let active = oeis_core::simplify::discovery_rules();
    // Check every guard in isolation and under revocation from the active policy.
    let mut sets = vec![active.clone()];
    for name in &active {
        sets.push(vec![name.clone()]);
        sets.push(active.iter().filter(|s| *s != name).cloned().collect());
    }
    let mut checked = 0;
    for seed in 0..48 {
        let source = grammar::draw(48, seed).unwrap_or_else(|e| panic!("seed {seed}: {e}"));
        let width = parse(&source, true).unwrap().parameters.len();
        for start in [0, 2] {
            let values = [
                "0",
                "1",
                "-1",
                "2147483648",
                "123456789012345678901234567890",
            ];
            let binding: Vec<String> = (0..width)
                .map(|i| values[(i + start) % values.len()].to_owned())
                .collect();
            for rules in &sets {
                let n = normalize(&source, rules, Some(&binding)).unwrap();
                let mapped: Vec<_> = n.slot_map.iter().map(|&i| binding[i].clone()).collect();
                assert_eq!(n.assignment.as_ref().unwrap(), &mapped);
                let again = normalize(&n.structure, rules, Some(&mapped)).unwrap();
                assert_eq!(
                    again.structure, n.structure,
                    "seed {seed} {rules:?}: {source}"
                );
                assert!(again.trace.is_empty(), "seed {seed} {rules:?}: {source}");
                assert_eq!(again.slot_map, (0..mapped.len()).collect::<Vec<_>>());
                let mut writer = grammar::Prefix::new(128);
                for token in grammar::encode(&parse(&n.structure, true).unwrap()).unwrap() {
                    writer.consume(token).unwrap();
                }
                assert_eq!(writer.finish().unwrap(), n.structure);
                checked += 1;
            }
        }
    }
    assert_eq!(checked, 48 * 2 * sets.len());
}

#[test]
fn fail_closed_on_fallible_bounds_and_eager_arms() {
    for program in [
        "(program (local $c0 control) (loop $c0 (to_control $index) ) (return $index))",
        "(program (local $c0 control) (set $c0 (increment (to_control $index))) (return $index))",
        "(program (return (select (false) (to_bigint (increment (to_control $index))) $index)))",
    ] {
        let n = normalize(program, &BASELINE, None).unwrap();
        assert!(n.structure.contains("to_control"), "{program}");
    }
    let lazy = "(program (local $c0 control) (if (false) (then (set $c0 (to_control $index))) (else )) (return $index))";
    assert_eq!(
        normalize(lazy, &BASELINE, None).unwrap().structure,
        "(program (return $index))"
    );
}

#[test]
fn stateful_programs_keep_operand_order_and_local_layout() {
    for line in include_str!("g52-boundaries.jsonl").lines() {
        let w: serde_json::Value = serde_json::from_str(line).unwrap();
        let source = w["original"].as_str().unwrap();
        let out = normalize(source, &BASELINE, Some(&[])).unwrap();
        assert!(
            out.trace
                .iter()
                .all(|name| name != "commute" && name != "compact"),
            "{}",
            w["history_ref"]
        );
        if w["entry"] == "A000004" || w["entry"] == "A096053" {
            assert_eq!(out.structure, source);
        }
    }
    let nested = "(program (local $b0 bigint) (local $c0 control) (if (lt $index (int 1)) (then (loop $c0 (to_control $index) )) (else )) (return (add (int 1) $index)))";
    assert_eq!(
        normalize(nested, &BASELINE, None).unwrap().structure,
        nested
    );
    // If all loops are safely removed the remaining straight-line program
    // still gets the usual deterministic layout on the first normalization.
    let straight =
        "(program (local $c0 control) (loop $c0 (control 0) ) (return (add (int 1) $index)))";
    let n = normalize(straight, &BASELINE, None).unwrap();
    assert_eq!(n.structure, "(program (return (add $index (int 1))))");
    assert!(normalize(&n.structure, &BASELINE, None)
        .unwrap()
        .trace
        .is_empty());
}

#[test]
fn loop_liveness_reaches_a_fixed_point_before_pruning() {
    let rules = ["loop-liveness".to_owned()];
    let reduce = |s| normalize(s, &rules, None).unwrap();
    let dead = "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) (return $index))";
    assert_eq!(normalize(dead, &BASELINE, None).unwrap().structure, dead);
    let out = reduce(dead);
    assert_eq!(out.trace, ["loop-liveness"]);
    assert!(!out.structure.contains("(set "));
    assert!(out.structure.contains("(loop $c0 (to_control $index)"));
    // The last definition reaches the result only after two back edges.
    let chain = "(program (local $b0 bigint) (local $b1 bigint) (local $b2 bigint) (local $c0 control) (set $b0 (int 1)) (loop $c0 (to_control $index) (set $b0 (get $b1)) (set $b1 (get $b2)) (set $b2 $index)) (return (get $b0)))";
    assert_eq!(reduce(chain).structure, chain);
    // A zero-trip loop still evaluates its bound and resets the counter.
    let zero = "(program (local $b0 bigint) (local $c0 control) (set $b0 $index) (set $c0 (control 1)) (loop $c0 (control 0) (set $b0 (int 1))) (return (add (get $b0) (to_bigint (get $c0)))))";
    let out = reduce(zero);
    assert!(out.structure.contains("(set $b0 $index)"));
    assert!(out.structure.contains("(loop $c0 (control 0)"));
    assert!(!out.structure.contains("(set $c0"));
    let bound = "(program (local $c0 control) (set $c0 (control 1)) (loop $c0 (get $c0) ) (return (to_bigint (get $c0))))";
    assert_eq!(reduce(bound).structure, bound);
    let failing = "(program (local $c0 control) (local $c1 control) (loop $c0 (control 1) (set $c1 (to_control $index))) (return $index))";
    assert_eq!(reduce(failing).structure, failing);
}

#[test]
fn nested_loop_back_edges_include_both_branches() {
    let source = concat!(
        "(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (local $c1 control) ",
        "(set $b0 (int 1)) (loop $c0 (to_control $index) ",
        "(loop $c1 (get $c0) (set $b1 (get $b0))) ",
        "(if (eq $index (int 1)) (then (set $b0 $index)) (else (set $b0 (int 1))))) ",
        "(return (get $b1)))"
    );
    let result = normalize(source, &["loop-liveness".into()], None).unwrap();
    assert_eq!(result.structure, source);
    let overwrite = "(program (local $b0 bigint) (local $c0 control) (set $b0 $index) (loop $c0 (control 1) (set $b0 (int 1))) (return (get $b0)))";
    let result = normalize(overwrite, &["loop-liveness".into()], None).unwrap();
    assert!(!result.structure.contains("(set $b0 $index)"));
    assert!(result.structure.contains("(set $b0 (int 1))"));
}

#[test]
fn empty_control_flow_preserves_conditions_bounds_and_counter_exit() {
    let branch = |s| normalize(s, &["empty-branch".into()], None).unwrap();
    let good = "(program (if (lt $index (int 0)) (then ) (else )) (return $index))";
    assert_eq!(branch(good).structure, "(program (return $index))");
    let bad = "(program (if (control.lt (to_control $index) (control 0)) (then ) (else )) (return $index))";
    assert_eq!(branch(bad).structure, bad);

    let empty = |s| normalize(s, &["empty-loop".into()], None).unwrap();
    let unused = "(program (local $c0 control) (loop $c0 (control 1) ) (return $index))";
    assert!(!empty(unused).structure.contains("(loop "));
    let fallible = "(program (local $c0 control) (loop $c0 (to_control $index) ) (return $index))";
    assert!(empty(fallible)
        .structure
        .contains("(set $c0 (to_control $index))"));
    let observed = "(program (local $c0 control) (set $c0 (control 1)) (loop $c0 (increment (get $c0)) ) (return (to_bigint (get $c0))))";
    assert!(empty(observed)
        .structure
        .contains("(set $c0 (increment (get $c0)))"));
    let zero = "(program (local $c0 control) (local $c1 control) (set $c0 (control 1)) (loop $c0 (control 0) (set $c1 (to_control $index))) (return (to_bigint (get $c0))))";
    let out = empty(zero);
    assert!(out.structure.contains("(set $c0 (control 0))"));
    assert!(!out.structure.contains("to_control"));
}

#[test]
fn default_reads_require_proof_on_all_paths() {
    let defaults = |s| normalize(s, &["typed-default".into()], None).unwrap();
    let initial = "(program (local $b0 bigint) (local $c0 control) (local $q0 bool) (return (select (get $q0) (get $b0) (to_bigint (get $c0)))))";
    let out = defaults(initial);
    assert_eq!(out.trace, ["typed-default"; 3]);
    assert!(out
        .structure
        .contains("(select (false) (int 0) (to_bigint (control 0)))"));
    let join = "(program (local $b0 bigint) (if (lt $index (int 1)) (then (set $b0 $index)) (else )) (return (get $b0)))";
    assert_eq!(defaults(join).structure, join);
    let both = join.replace("(set $b0 $index)", "(set $b0 (int 0))");
    assert!(defaults(&both).structure.ends_with("(return (int 0)))"));
    let carried = "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (get $c0))))) (return (get $b0)))";
    assert_eq!(defaults(carried).structure, carried);
    let nested = "(program (local $c0 control) (local $c1 control) (loop $c0 (to_control $index) (loop $c1 (control 1) )) (return (to_bigint (get $c1))))";
    assert_eq!(defaults(nested).structure, nested);
    let bound = "(program (local $c0 control) (loop $c0 (increment (get $c0)) ) (return (to_bigint (get $c0))))";
    let out = defaults(bound);
    assert!(out.structure.contains("(increment (control 0))"));
    assert!(out.structure.ends_with("(return (to_bigint (get $c0))))"));
    assert!(!normalize(initial, &BASELINE, None)
        .unwrap()
        .trace
        .contains(&"typed-default".into()));
}

#[test]
fn control_flow_rewrites_match_runtime_on_signed_indices() {
    use oeis_core::{lowering::lower, runtime::Runtime, GUEST};
    let mut rt = Runtime::new(GUEST).unwrap();
    let rules = [
        "loop-liveness",
        "empty-loop",
        "empty-branch",
        "typed-default",
    ]
    .map(String::from);
    let indices = ["-1", "0", "1", "3", "2147483647"].map(String::from);
    for source in [
        "(program (local $c0 control) (loop $c0 (increment (to_control $index)) ) (return (to_bigint (get $c0))))",
        "(program (local $b0 bigint) (local $c0 control) (loop $c0 (control 1) ) (loop $c0 (control 0) (set $b0 $index)) (return (to_bigint (get $c0))))",
        "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) (return (get $b0)))",
        "(program (local $b0 bigint) (if (eq (get $b0) $index) (then ) (else )) (return (get $b0)))",
        "(program (local $b0 bigint) (if (control.lt (to_control $index) (control 1)) (then ) (else )) (return (get $b0)))",
    ] {
        let n = normalize(source, &rules, None).unwrap();
        let mut run = |s| {
            let program = lower(&parse(s, false).unwrap()).unwrap();
            serde_json::to_value(rt.run(&program, &indices).unwrap()).unwrap()
        };
        assert_eq!(run(source), run(&n.structure), "{source} -> {}", n.structure);
    }
}

#[test]
fn control_literal_fold_accepts_only_writer_zero_and_one() {
    for v in ["0", "1"] {
        let expr = format!("(to_bigint (control {v}))");
        assert_eq!(
            result(&expr, "control-literal"),
            format!("(program (return (int {v})))")
        );
        let source = format!("(program (return {expr}))");
        assert_eq!(
            normalize(&source, &BASELINE, None).unwrap().structure,
            source
        );
    }
    for e in [
        "(to_bigint (increment (control 1)))",
        "(to_bigint (to_control $index))",
    ] {
        assert_eq!(
            result(e, "control-literal"),
            format!("(program (return {e}))")
        );
    }
    let conditional = "(select (true) (to_bigint (control 1)) (to_bigint (to_control $index)))";
    let reduced = result(conditional, "control-literal");
    assert!(reduced.contains("(select (true) (int 1) (to_bigint (to_control $index)))"));
    let source =
        "(program (return (mul (to_bigint (control 0)) (to_bigint (to_control (param.get p0))))))";
    let rules = ["control-literal".into(), "multiply".into()];
    for (n, folded) in [("1", true), ("-1", false), ("2147483648", false)] {
        let out = normalize(source, &rules, Some(&[n.into()])).unwrap();
        assert_eq!(out.slot_map.is_empty(), folded);
        assert_eq!(out.structure == "(program (return (int 0)))", folded);
    }
}

// Check the full writer cost including EOS after first-use renumbering.

fn checked_target(source: &str, switches: &[&str], values: &[&str]) -> (String, usize, Vec<usize>) {
    let rules: Vec<String> = switches.iter().map(|s| s.to_string()).collect();
    let binding: Vec<String> = values.iter().map(|s| s.to_string()).collect();
    let run = |s: &str, b: &[String]| normalize(s, &rules, Some(b)).unwrap();
    let n = run(source, &binding);
    assert_eq!(
        serde_json::to_value(&n).unwrap(),
        serde_json::to_value(run(source, &binding)).unwrap()
    );
    let mapped: Vec<_> = n.slot_map.iter().map(|&i| binding[i].clone()).collect();
    assert_eq!(n.assignment.as_ref().unwrap(), &mapped);
    let again = run(&n.structure, &mapped);
    assert_eq!(again.structure, n.structure);
    assert!(again.trace.is_empty());
    assert_eq!(again.slot_map, (0..mapped.len()).collect::<Vec<_>>());
    let target = parse(&n.structure, true).unwrap();
    assert_eq!(target.parameters.len(), mapped.len());
    let t = grammar::encode(&target).unwrap();
    assert_eq!(grammar::VOCAB[*t.last().unwrap()], "eos");
    let mut writer = grammar::Prefix::new(t.len());
    for &token in &t {
        writer.consume(token).unwrap();
    }
    assert_eq!(writer.finish().unwrap(), n.structure);
    (n.structure, t.len(), n.slot_map)
}

#[test]
fn multiply_by_zero_preserves_parameter_origins() {
    let src = "(program (return (add (param.get p0) (add (mul (int 0) (to_bigint (to_control (param.get p1)))) (param.get p2)))))";
    let switches = ["multiply", "add-zero"];
    assert_eq!(checked_target(src, &switches, &["7", "1", "7"]).2, [0, 2]);
    assert_eq!(
        checked_target(src, &switches, &["7", "-1", "7"]).2,
        [0, 1, 2]
    );
}

#[test]
fn strict_cost_preserves_the_v4_baseline_on_expansion() {
    // A016813 audit 905e4dedb6ac. Folding a literal can expose a longer form.
    let s = "(program (return (to_bigint (to_control (to_bigint (increment (to_control (mul (add $index $index) (to_bigint (increment (to_control (to_bigint (control 1)))))))))))))";
    let mut names: Vec<_> = oeis_core::simplify::COST_BASELINE.to_vec();
    let old = checked_target(s, &names, &[]);
    names.push("control-literal");
    assert!(checked_target(s, &names, &[]).1 > old.1);
    names.push("strict-cost");
    assert_eq!(checked_target(s, &names, &[]), old);
    let short = "(program (return (to_bigint (control 1))))";
    assert_eq!(checked_target(short, &names, &[]).1, 4);
}

#[test]
fn archived_rewrites_reduce_writer_costs() {
    #[derive(serde::Deserialize)]
    struct Case {
        rule: String,
        entry: String,
        before: String,
        binding: Vec<String>,
        after: String,
        slots: Vec<usize>,
    }
    for line in include_str!("simplifier-writers.jsonl").lines() {
        let case: Case = serde_json::from_str(line).unwrap();
        let mut names = oeis_core::simplify::COST_BASELINE.to_vec();
        names.extend(["strict-cost", &case.rule]);
        let values: Vec<_> = case.binding.iter().map(String::as_str).collect();
        let (target, tokens, slots) = checked_target(&case.before, &names, &values);
        assert_eq!(target, case.after, "{}", case.entry);
        assert_eq!(slots, case.slots, "{}", case.entry);
        assert!(
            tokens
                < grammar::encode(&parse(&case.before, true).unwrap())
                    .unwrap()
                    .len()
        );
    }
}

#[test]
fn loop_rewrites_preserve_live_accumulator_and_observed_bounds() {
    let src = "(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b1 $index) (set $b0 (sub (add (get $b0) (int 1)) (sub (int 1) $index)))) (return (get $b0)))";
    let rules = [
        "strict-cost",
        "loop-liveness",
        "empty-loop",
        "empty-branch",
        "typed-default",
        "compact",
    ];
    let (target, tokens, _) = checked_target(src, &rules, &[]);
    assert_eq!(tokens, 23);
    assert!(target.contains("(loop ") && target.contains("(set $b0"));
    assert!(!target.contains("(set $b1"));
    let failing = src.replace(
        "(set $b1 $index)",
        "(set $b1 (to_bigint (to_control $index)))",
    );
    assert!(checked_target(&failing, &rules, &[]).0.contains("(set $b1"));
    let exit = "(program (local $c0 control) (set $c0 (control 1)) (loop $c0 (increment (get $c0)) ) (return (to_bigint (get $c0))))";
    assert!(checked_target(exit, &rules, &[])
        .0
        .contains("(set $c0 (increment (get $c0)))"));
    let write = "(program (local $b0 bigint) (if (lt $index (int 1)) (then (set $b0 $index)) (else )) (return (get $b0)))";
    assert_eq!(checked_target(write, &rules, &[]).0, write);
    let test = "(program (if (control.lt (to_control $index) (control 0)) (then ) (else )) (return $index))";
    assert_eq!(checked_target(test, &rules, &[]).0, test);
}

#[test]
fn small_controls_require_syntax_and_legal_results() {
    for (e, answer) in [
        ("(increment (control 0))", "(control 1)"),
        ("(to_control (int 0))", "(control 0)"),
        ("(to_control (int 1))", "(control 1)"),
    ] {
        assert_eq!(
            result(&format!("(to_bigint {e})"), "control-small"),
            format!("(program (return (to_bigint {answer})))")
        );
    }
    let inc = "(program (return (to_bigint (increment (to_control (param.get p0))))))";
    for value in ["0", "1", "-1", "2147483647", "2147483648"] {
        assert_eq!(checked_target(inc, &["control-small"], &[value]).0, inc);
    }
    let two = "(to_bigint (increment (control 1)))";
    assert_eq!(
        result(two, "control-small"),
        format!("(program (return {two}))")
    );
}

#[test]
fn interval_proofs_preserve_potential_errors() {
    let guarded = ["range-proof", "select"];
    let safe = "(program (return (to_bigint (to_control (add (int 1) (int 1))))))";
    assert_eq!(
        checked_target(safe, &guarded, &[]).0,
        "(program (return (add (int 1) (int 1))))"
    );
    let unknown = "(program (return (sub (int 1) (to_bigint (to_control $index)))))";
    let eager =
        "(program (return (select (lt (int 0) (int 1)) $index (to_bigint (to_control $index)))))";
    let negative =
        "(program (return (to_bigint (to_control (mul (sub (int 0) (int 1)) (int 1))))))";
    let refit = "(program (return (to_bigint (to_control (param.get p0)))))";
    let overflow = "(program (return (select (eq (to_bigint (increment (to_control (param.get p0)))) (int 0)) (int 0) (int 1))))";
    for value in [
        "0",
        "1",
        "-1",
        "2147483647",
        "2147483648",
        "123456789012345678901234567890",
    ] {
        assert_eq!(checked_target(refit, &guarded, &[value]).0, refit);
        assert_eq!(checked_target(overflow, &guarded, &[value]).0, overflow);
    }
    assert_eq!(checked_target(unknown, &guarded, &[]).0, unknown);
    assert_eq!(checked_target(negative, &guarded, &[]).0, negative);
    assert!(checked_target(eager, &guarded, &[])
        .0
        .contains("to_control"));
    let overlap = "(program (local $c0 control) (return (select (control.lt (get $c0) (control 1)) (int 0) (int 1))))";
    assert_eq!(checked_target(overlap, &guarded, &[]).0, overlap);
}

#[test]
fn every_literal_occurrence_costs_setup_even_in_a_lazy_arm() {
    let names = ["literal-neutral"];
    for s in [
        "(program (return (to_bigint (control 0))))",
        "(program (return (add (int 1) (to_bigint (control 1)))))",
        "(program (local $b0 bigint) (if (lt $index (int 0)) (then (set $b0 (to_bigint (control 1)))) (else )) (return (get $b0)))",
        "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (control 0))))) (return (get $b0)))",
    ] {
        assert_eq!(checked_target(s,&names,&[]).0,s);
        let result = normalize(s, &["literal-neutral".into()], None).unwrap();
        assert_eq!(result.declined, Some("literal-load"));
        assert!(result.trace.is_empty());
    }
    let s = "(program (return (to_bigint (increment (control 0)))))";
    assert_eq!(
        checked_target(s, &["control-small", "literal-neutral"], &[]).0,
        "(program (return (to_bigint (control 1))))"
    );
}

#[test]
fn cancel_pairs_match_structure_and_sign_at_one_read_version() {
    for (a, b) in [
        (
            "(sub (add $index (int 1)) (add (int 0) $index))",
            "(sub (int 1) (int 0))",
        ),
        (
            "(sub (sub $index (int 0)) (sub $index (int 1)))",
            "(sub (int 1) (int 0))",
        ),
        (
            "(sub (sub (int 1) $index) (sub (int 0) $index))",
            "(sub (int 1) (int 0))",
        ),
        ("(sub $index (sub $index (int 1)))", "(int 1)"),
        ("(add (sub $index (int 1)) (int 1))", "$index"),
    ] {
        assert_eq!(result(a, "cancel-pair"), format!("(program (return {b}))"));
    }
    let s = "(program (local $b0 bigint) (local $b1 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (sub (add (get $b0) $index) (add $index (int 1))))) (return (get $b0)))";
    let (out, n, _) = checked_target(s, &["cancel-pair"], &[]);
    assert_eq!((checked_target(s, &[], &[]).1, n), (23, 19));
    assert!(out.contains("(set $b0 (sub (get $b0) (int 1)))"));
}

#[test]
fn factor_uses_either_side_without_changing_subtraction_order() {
    for e in [
        "(sub (mul $index (int 1)) (mul (int 0) $index))",
        "(sub (mul (int 1) $index) (mul (int 0) $index))",
    ] {
        assert_eq!(
            result(e, "factor-product"),
            "(program (return (mul $index (sub (int 1) (int 0)))))"
        );
    }
    let rhs = "(sub (mul (get $b0) $index) (mul (int 1) $index))";
    let src = format!("(program (local $b0 bigint) (local $c0 control) (loop $c0 (control 1) (set $b0 {rhs})) (return (get $b0)))");
    assert!(checked_target(&src, &["factor-product"], &[])
        .0
        .contains("(set $b0 (mul $index (sub (get $b0) (int 1))))"));
}

#[test]
fn matching_only_removes_total_structural_duplicates() {
    let rules = ["cancel-pair", "factor-product", "bounded-terms"];
    for op in ["add", "mul"] {
        let src = format!(
            "(program (return (sub ({op} (param.get p0) $index) ({op} (param.get p1) (int 1)))))"
        );
        for b in ["0", "-19492313712489791734"] {
            assert_eq!(checked_target(&src, &rules, &[b, b]).0, src);
        }
        let failing = src
            .replace("(param.get p0)", "(to_bigint (to_control $index))")
            .replace("(param.get p1)", "(to_bigint (to_control $index))");
        assert_eq!(checked_target(&failing, &rules, &[]).0, failing);
    }
}

#[test]
fn bounded_terms_preserve_provenance_and_stop_at_the_ninth_term() {
    let s = "(program (return (sub (add (add (param.get p0) (param.get p1)) $index) (add (param.get p0) (param.get p2)))))";
    let values = ["5", "4", "2"];
    let base = oeis_core::simplify::COST_BASELINE;
    let mut rules = base.to_vec();
    rules.push("bounded-terms");
    let (_, n, map) = checked_target(s, &rules, &values);
    assert_eq!(
        (checked_target(s, base, &values).1, n, map),
        (14, 8, vec![1, 2])
    );
    let rules = ["bounded-terms"];
    for n in [8, 9, 32] {
        let mut e = "(sub $index (int 1))".to_string();
        for _ in 2..n {
            e = format!("(add {e} $index)");
        }
        let src = format!("(program (return (add {e} (int 1))))");
        assert_eq!(checked_target(&src, &rules, &[]).0 == src, n > 8);
        let run = normalize(&src, &["bounded-terms".into()], None).unwrap();
        assert_eq!(run.declined, (n > 8).then_some("term-limit"));
    }
}

#[test]
fn copy_leaf_meets_typed_facts_and_kills_mutable_aliases() {
    let rules = ["copy-leaf", "dead-store", "compact"];
    let src = "(program (local $b0 bigint) (if (lt $index (int 0)) (then (set $b0 (int 1))) (else (set $b0 (int 1)))) (return (get $b0)))";
    assert!(checked_target(src, &rules, &[])
        .0
        .ends_with("(return (int 1)))"));
    let disagree = src.replace("(else (set $b0 (int 1)))", "(else (set $b0 (int 0)))");
    assert_eq!(checked_target(&disagree, &rules, &[]).0, disagree);
    let distinct = src
        .replacen("(set $b0 (int 1))", "(set $b0 (param.get p0))", 1)
        .replace("(set $b0 (int 1))", "(set $b0 (param.get p1))");
    for v in ["23", "-1"] {
        assert_eq!(checked_target(&distinct, &rules, &["23", v]).0, distinct);
    }
    for s in [
        "(program (local $b0 bigint) (local $b1 bigint) (set $b1 (get $b0)) (set $b0 (int 1)) (return (get $b1)))",
        "(program (local $b0 bigint) (local $c0 control) (set $b0 $index) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) (return (get $b0)))",
        "(program (local $c0 control) (local $c1 control) (set $c1 (get $c0)) (loop $c0 (control 1) ) (return (to_bigint (get $c1))))",
        "(program (local $c0 control) (set $c0 (control 1)) (loop $c0 (control 0) ) (return (to_bigint (get $c0))))",
    ] { assert_eq!(checked_target(s,&["copy-leaf"],&[]).0,s); }
}

#[test]
fn rse_needs_a_previous_value_on_every_path_and_a_total_leaf() {
    let rules = ["redundant-set"];
    let src = "(program (local $b0 bigint) (if (lt $index (int 0)) (then (set $b0 (int 1))) (else (set $b0 (int 1)))) (set $b0 (int 1)) (return (get $b0)))";
    assert_eq!(
        checked_target(src, &rules, &[]).0.matches("(set ").count(),
        2
    );
    for s in [
        "(program (local $b0 bigint) (local $b1 bigint) (set $b1 (get $b0)) (set $b0 (int 1)) (set $b1 (get $b0)) (return (get $b1)))",
        "(program (local $c0 control) (set $c0 (to_control $index)) (set $c0 (to_control $index)) (return (to_bigint (get $c0))))",
        "(program (local $b0 bigint) (if (lt $index (int 0)) (then (set $b0 $index)) (else )) (set $b0 $index) (return (get $b0)))",
        "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (int 0)) (set $b0 $index)) (return (get $b0)))",
    ] { assert_eq!(checked_target(s,&rules,&[]).0,s); }
}

#[test]
fn sinking_needs_one_immediate_unconditional_use() {
    let rules = ["sink-once", "compact"];
    for s in [
        "(program (local $b0 bigint) (set $b0 (get $b0)) (return (get $b0)))",
        "(program (local $b0 bigint) (set $b0 (to_bigint (to_control $index))) (return (get $b0)))",
        "(program (local $b0 bigint) (local $b1 bigint) (set $b1 (get $b0)) (set $b0 (int 1)) (return (add (get $b0) (add (get $b1) (get $b0)))))",
        "(program (local $b0 bigint) (set $b0 $index) (if (lt $index (int 0)) (then (set $b0 (get $b0))) (else )) (return $index))",
        "(program (local $b0 bigint) (local $c0 control) (set $b0 $index) (loop $c0 (control 1) (set $b0 (add (get $b0) $index))) (return (get $b0)))",
    ] { assert_eq!(checked_target(s,&rules,&[]).0,s); }
    for (term, inline, shared) in [
        ("(mul $index $index)", 10, 14),
        (
            "(mul (add $index $index) (mul (add $index (int 1)) (add $index $index)))",
            26,
            22,
        ),
    ] {
        let s = format!(
            "(program (local $b0 bigint) (set $b0 {term}) (return (add (get $b0) (get $b0))))"
        );
        let t = format!("(program (return (add {term} {term})))");
        assert_eq!(checked_target(&s, &rules, &[]).1, shared);
        assert_eq!(checked_target(&t, &rules, &[]).1, inline);
    }
}

#[test]
fn sinking_charges_every_use_of_a_renumbered_slot() {
    // Moving p0 behind p1 costs one additional "next" token on every reuse.
    for n in [4, 5, 6] {
        let mut e = "(get $b0)".to_owned();
        for _ in 0..n {
            e = format!("(add {e} (param.get p0))");
        }
        let src = format!("(program (local $b0 bigint) (set $b0 (param.get p0)) (return (add (param.get p1) {e})))");
        let (target, len, slots) = checked_target(&src, &["compact", "sink-once"], &["3", "4"]);
        if n == 4 {
            assert_eq!((len, slots), (22, vec![1, 0]));
        } else {
            assert_eq!((target, slots), (src, vec![0, 1]));
        }
    }
}

#[test]
fn repeated_stores_need_an_unchanged_dominator_on_every_path() {
    let rules = ["dominated-store"];
    let convert = "(to_control $index)";
    let store = format!("(set $c0 {convert})");
    let make = |body: &str| format!("(program (local $c0 control) {body} (return $index))");
    for proof in [
        store.clone(),
        format!("(loop $c0 {convert} )"),
        format!("(if (lt $index (int 0)) (then {store}) (else {store}))"),
    ] {
        let src = make(&format!("{proof} {store}"));
        assert_eq!(checked_target(&src, &rules, &[]).0, make(&proof));
        assert_eq!(checked_target(&src, &[], &[]).0, src);
    }
    for conditionally in [
        format!("(if (lt $index (int 0)) (then {store}) (else ))"),
        format!("(loop $c1 (control 0) {store})"),
        format!("(loop $c1 (to_control (int 0)) (loop $c2 (control 1) {store}))"),
    ] {
        let mut src = make(&format!("{conditionally} {store}"));
        if src.contains("$c1") {
            let extra = if src.contains("$c2") {
                " (local $c2 control)"
            } else {
                ""
            };
            src = src.replace(
                "(local $c0 control)",
                &format!("(local $c0 control) (local $c1 control){extra}"),
            );
        }
        assert_eq!(checked_target(&src, &rules, &[]).0, src);
    }
    for source in [
        "(program (local $b0 bigint) (local $c0 control) (set $c0 (to_control (get $b0))) (set $b0 $index) (set $c0 (to_control (get $b0))) (return $index))",
        "(program (local $c0 control) (set $c0 (to_control $index)) (set $c0 (control 1)) (set $c0 (to_control $index)) (return (to_bigint (get $c0))))",
        "(program (local $b0 bigint) (local $c0 control) (local $c1 control) (set $c0 (to_control (get $b0))) (loop $c1 (control 1) (set $b0 $index)) (set $c0 (to_control (get $b0))) (return $index))",
    ] {
        assert_eq!(checked_target(source, &rules, &[]).0, source);
    }
}

#[test]
fn bound_absolute_conversion_requires_both_bounds_on_each_refit() {
    let expression = |x: &str| format!("(select (lt {x} (int 0)) (sub (int 0) {x}) {x})");
    let make = |x: &str| {
        format!(
            "(program (return (to_bigint (to_control {}))))",
            expression(x)
        )
    };
    let source = make("(param.get p0)");
    let rules = ["bound-conversion"];
    let reduced = format!("(program (return {}))", expression("(param.get p0)"));
    for (value, safe) in [
        ("-2147483648", false),
        ("-2147483647", true),
        ("0", true),
        ("2147483647", true),
        ("2147483648", false),
    ] {
        let out = checked_target(&source, &rules, &[value]);
        assert_eq!(out.0, if safe { &reduced } else { &source }.as_str());
        assert_eq!(out.2, [0]);
    }
    for unchanged in [make("$index"), make("(to_bigint (to_control $index))")] {
        assert_eq!(checked_target(&unchanged, &rules, &[]).0, unchanged);
    }
    let add = "(program (return (to_bigint (to_control (add (param.get p0) (int 1))))))";
    assert_eq!(checked_target(add, &rules, &["2147483647"]).0, add);
    assert_ne!(checked_target(add, &rules, &["2147483646"]).0, add);
}

#[test]
fn eager_equal_arms_keep_test_traps_and_first_evaluation() {
    let bad = "(to_bigint (to_control $index))";
    let original = format!("(select (eq {bad} (int 0)) $index $index)");
    assert_eq!(
        result(&original, "select"),
        format!("(program (return {original}))")
    );
    let redundant = format!("(select (lt $index (int 0)) {bad} {bad})");
    assert_eq!(
        result(&redundant, "select"),
        format!("(program (return {redundant}))")
    );
    let repeated = format!("(sub {bad} {bad})");
    assert_eq!(
        result(&repeated, "cancel"),
        format!("(program (return {repeated}))")
    );
}

#[test]
fn unused_native_locals_preserve_bigint_initialization_and_final_counter() {
    let unused = "(program (local $b0 bigint) (local $c0 control) (local $c1 control) (loop $c0 (control 1) ) (return (to_bigint (get $c0))))";
    let out = checked_target(unused, &["unused-local"], &[]).0;
    assert!(!out.contains("$c1") && out.contains("$b0"));
}

#[path = "support/rewrites.rs"]
mod rewrites;

#[test]
fn seeded_typed_rewrites_respect_limits_slots_and_lazy_paths() {
    use oeis_core::{comparison::compare, lowering::lower, runtime::Runtime, GUEST};
    let mut rt = Runtime::new(GUEST).unwrap();
    let isolated = ["dominated-store", "bound-conversion", "unused-local"];
    let current = oeis_core::simplify::discovery_rules();
    let enabled = current.iter().map(String::as_str).collect::<Vec<_>>();
    let inputs = ["-2147483648", "-1", "0", "1", "2147483647", "2147483648"].map(String::from);
    for (seed, rules) in (1..=32).flat_map(|i| [(i, isolated.as_slice()), (i, enabled.as_slice())])
    {
        let source = rewrites::program(seed);
        for value in ["-1", "2147483647", "2147483648"] {
            let (target, _, _) = checked_target(&source, rules, &[value]);
            if source == target {
                continue;
            }
            let package = |s: &str| {
                let ground = s.replace("(param.get p0)", &format!("(int {value})"));
                lower(&parse(&ground, false).unwrap()).unwrap()
            };
            let (mut a, mut b) = (package(&source), package(&target));
            for (fuel, memory) in [(16_000_000, 64 << 20), (500, 64 << 20), (16_000_000, 4096)] {
                for program in [&mut a, &mut b] {
                    program.rules.fuel = fuel;
                    program.rules.memory_bytes = memory;
                }
                let left = rt.run(&a, &inputs).unwrap();
                let right = rt.run(&b, &inputs).unwrap();
                for (i, (x, y)) in inputs.iter().zip(left.into_iter().zip(right)) {
                    let result = compare(std::slice::from_ref(i), |_| (x.clone(), y.clone()));
                    assert_ne!(result.disposition, "rejected",
                        "seed={seed}, value={value}, index={i}, fuel={fuel}, memory={memory}, {source} -> {target}");
                    if fuel == 16_000_000 && memory == 64 << 20 {
                        assert_eq!(x, y);
                    }
                }
            }
        }
    }
}

#[test]
fn reduced_control_witnesses_preserve_both_invalid_boundaries() {
    use oeis_core::{lowering::lower, runtime::Runtime, GUEST};
    let mut rt = Runtime::new(GUEST).unwrap();
    for line in include_str!("simplifier-boundaries.jsonl").lines() {
        let witness: serde_json::Value = serde_json::from_str(line).unwrap();
        if witness["entry"] != "synthetic" {
            continue;
        }
        let source = witness["original"].as_str().unwrap();
        let index = witness["index"].as_str().unwrap().to_string();
        let names = oeis_core::simplify::discovery_rules();
        let rules: Vec<_> = names.iter().map(String::as_str).collect();
        let (rewritten, _, _) = checked_target(source, &rules, &[]);
        for side in [source, &rewritten] {
            let lowered = lower(&parse(side, false).unwrap()).unwrap();
            let actual = rt.run(&lowered, std::slice::from_ref(&index)).unwrap();
            assert_eq!(actual[0].outcome, witness["outcomes"][0], "{line}");
        }
    }
}

#[test]
fn disjoint_literal_dispatch_retains_old_policy_and_guard() {
    use oeis_core::simplify::{DISCOVERY_ADDITIONS, DISCOVERY_VERSION, V5_RULES};
    let source = "(program (return (add (param.get p0) (to_bigint (control 1)))))";
    let binding = ["7".to_string()];
    let run = |names: &[&str]| {
        let names: Vec<_> = names.iter().map(|n| n.to_string()).collect();
        normalize(source, &names, Some(&binding)).unwrap()
    };
    let baseline = run(&["control-literal", "literal-neutral"]);
    let active = run(&["control-literal", "literal-neutral", "disjoint-literals"]);
    assert_eq!(baseline.structure, active.structure);
    assert_eq!(baseline.assignment, active.assignment);
    assert_eq!(baseline.slot_map, active.slot_map);
    assert_eq!(baseline.trace, active.trace);
    assert_eq!(active.version, DISCOVERY_VERSION);
    assert_eq!(active.trace, ["control-literal"]);
    assert_eq!(
        run(&["literal-neutral", "disjoint-literals"]).structure,
        source
    );
    assert_eq!(run(&["disjoint-literals"]).structure, source);
    assert!(DISCOVERY_ADDITIONS.iter().all(|r| !V5_RULES.contains(r)));
}

#[test]
fn literal_dispatch_and_native_locals_use_real_lowering_and_guest_fuel() {
    use oeis_core::{lowering::lower, runtime::Runtime, GUEST};
    let mut rt = Runtime::new(GUEST).unwrap();
    let mut run = |s: &str, n: &str| {
        let mut exe = lower(&parse(s, false).unwrap()).unwrap();
        exe.rules.fuel = 10_000_000;
        let owner = rt.owner(s, &[], &exe).unwrap();
        let answer = owner.execute(n);
        (answer, owner.stats().fuel_used, exe.literals.len())
    };
    let source = "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (control 1))))) (return (get $b0)))";
    let (literal, _, _) = checked_target(source, &["control-literal"], &[]);
    let mut deltas = Vec::new();
    for i in ["0", "1", "32"] {
        let (left, before, constants) = run(source, i);
        let (right, after, count) = run(&literal, i);
        assert_eq!(left, right);
        assert_eq!(count, constants + 1);
        deltas.push(i128::from(after) - i128::from(before));
    }
    assert!(deltas[0] > 0 && deltas[1] > 0 && deltas[2] < 0);
    let archived = include_str!("g52-boundaries.jsonl")
        .lines()
        .map(|line| serde_json::from_str::<serde_json::Value>(line).unwrap())
        .find(|row| row["entry"] == "A096053")
        .unwrap();
    let original = archived["original"].as_str().unwrap();
    let rejected = archived["proposal"].as_str().unwrap();
    let (guarded, _, _) = checked_target(original, &["unused-local"], &[]);
    assert!(guarded.contains("$b1") && !guarded.contains("$c1"));
    for i in ["0", "844"] {
        let (old, _, _) = run(original, i);
        let (active, _, _) = run(&guarded, i);
        let (bad, _, _) = run(rejected, i);
        assert_eq!(old.outcome, "value");
        assert_eq!(old, active);
        if i == "844" {
            assert_eq!(bad.outcome, "fuel_exhausted");
        } else {
            assert_eq!(bad, old);
        }
    }
}

#[test]
fn discovery_rules_preserve_previous_selection_and_apply_proven_reductions() {
    use oeis_core::simplify::{discovery_rules, normalize, DISCOVERY_VERSION};
    let rules = discovery_rules();
    let src = "(program (local $b0 bigint) (local $c0 control) (local $c1 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) $index))) (set $c1 (to_control $index)) (return (get $b0)))";
    let target = normalize(src, &rules, Some(&[])).unwrap();
    assert_eq!(target.version, DISCOVERY_VERSION);
    assert_eq!(target.rules, rules);
    assert!(target.trace.iter().any(|s| s == "dominated-store"));
    assert!(target.trace.iter().any(|s| s == "unused-local"));
    assert!(!target.structure.contains("$c1"));
    assert!(target.structure.contains("(to_control $index)"));
    assert_eq!(
        normalize(&target.structure, &rules, Some(&[]))
            .unwrap()
            .structure,
        target.structure
    );
    assert!(!rules
        .iter()
        .any(|s| matches!(s.as_str(), "same-arm" | "repeated-term" | "invariant-store")));
}

fn loop_trial(source: &str, values: &[&str], names: &[&str]) -> simplify::Normalized {
    let mut rules = simplify::discovery_rules();
    rules.extend(names.iter().map(|s| s.to_string()));
    let bound: Vec<_> = values.iter().map(|s| s.to_string()).collect();
    normalize(source, &rules, Some(&bound)).unwrap()
}

const LOOP_TRIALS: [&str; 3] = ["loop-counter", "loop-range", "loop-bound"];

#[test]
fn loop_trials_preserve_order_and_existing_selection() {
    let source = "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (increment (get $c0)))))) (return $index))";
    let control = loop_trial(source, &[], &[]);
    assert_eq!(control.version, "typed-rewrite/v6");
    assert!(control.structure.contains("(loop "));
    let result = loop_trial(source, &[], &["loop-counter"]);
    assert_eq!(result.version, "typed-rewrite/v7");
    assert!(result.trace.iter().any(|s| s == "loop-counter"));
    assert_eq!(
        result.structure,
        "(program (local $c0 control) (set $c0 (to_control $index)) (return $index))"
    );
    let both = loop_trial(source, &[], &LOOP_TRIALS);
    let mut reversed = both.rules.clone();
    reversed.reverse();
    let again = normalize(source, &reversed, Some(&[])).unwrap();
    assert_eq!(both.version, again.version);
    assert_eq!(both.rules, again.rules);
    assert_eq!(both.trace, again.trace);
    assert_eq!(result.structure, both.structure);
    assert_eq!(
        loop_trial(&result.structure, &[], &LOOP_TRIALS).structure,
        result.structure
    );
}

#[test]
fn loop_trials_recheck_nested_increments_and_eager_arms_per_binding() {
    let source = "(program (local $c0 control) (local $c1 control) (loop $c0 (to_control $index) (set $c1 (select (true) (control 0) (increment (increment (to_control (param.get p0))))))) (return $index))";
    for value in ["0", "2147483645"] {
        let out = loop_trial(source, &[value], &["loop-range"]);
        assert!(!out.structure.contains("(loop "));
        assert!(out.trace.iter().any(|s| s == "loop-range"));
        assert!(out.slot_map.is_empty());
    }
    for value in [
        "-1",
        "2147483646",
        "2147483647",
        "2147483648",
        "99999999999999999999999999",
    ] {
        let out = loop_trial(source, &[value], &LOOP_TRIALS);
        assert!(out.structure.contains("(loop "), "{value}");
        assert_eq!(out.assignment.unwrap(), [value]);
    }
    let repeated = "(program (local $c0 control) (local $b0 bigint) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (to_control $index))))) (return $index))";
    assert!(!loop_trial(repeated, &[], &["loop-bound"])
        .structure
        .contains("(loop "));
    // The same syntax may read a changed local. The first iteration below
    // changes the value before the discarded conversion. It must still trap.
    let changed = "(program (local $b0 bigint) (local $c0 control) (local $c1 control) (set $b0 $index) (loop $c0 (to_control (get $b0)) (set $b0 (sub (int 0) $index)) (set $c1 (to_control (get $b0)))) (return $index))";
    assert!(loop_trial(changed, &[], &LOOP_TRIALS)
        .structure
        .contains("(loop "));
}

#[test]
fn loop_trials_keep_live_exits_back_edges_and_overwritten_traps() {
    use oeis_core::{lowering::lower, runtime::Runtime, GUEST};
    let mut rt = Runtime::new(GUEST).unwrap();
    let inputs = ["-2147483649", "-1", "0", "1", "2", "4", "2147483648"].map(String::from);
    let cases = [
        // The bound consumes the old counter before reset. The body sees
        // only the active counter, including inside a nested loop.
        ("(set $c0 (to_control $index)) (loop $c0 (get $c0) (loop $c1 (increment (get $c0)) (set $b0 (to_bigint (increment (get $c1))))))", "(to_bigint (get $c0))", false),
        ("(set $c0 (control 1)) (loop $c0 (control 0) (set $b0 (to_bigint (to_control $index))))", "(to_bigint (get $c0))", false),
        // A lazy arm must not turn a conditional conversion into an eager one.
        ("(loop $c0 (control 1) (if (lt $index (int 0)) (then (set $c1 (increment (get $c0)))) (else (set $c1 (to_control $index)))))", "$index", true),
        ("(loop $c0 (control 1) (set $c1 (to_control $index)) (set $c1 (control 1)))", "$index", true),
        ("(loop $c0 (control 1) (set $c1 (increment (to_control $index))))", "$index", true),
        // Both a loop-carried and a nested live-out use.
        ("(loop $c0 (to_control $index) (loop $c1 (increment (get $c0)) (set $b0 (add (get $b0) (to_bigint (increment (get $c1)))))))", "(get $b0)", true),
        ("(loop $c0 (to_control $index) (loop $c1 (increment (get $c0)) (set $b0 (to_bigint (increment (get $c1))))))", "(to_bigint (get $c1))", true),
    ];
    for (body, result, kept) in cases {
        let source = format!("(program (local $b0 bigint) (local $c0 control) (local $c1 control) {body} (return {result}))");
        let target = loop_trial(&source, &[], &LOOP_TRIALS);
        assert_eq!(
            target.structure.contains("(loop "),
            kept,
            "{}",
            target.structure
        );
        let mut execute = |src: &str| {
            rt.run(&lower(&parse(src, false).unwrap()).unwrap(), &inputs)
                .unwrap()
        };
        assert_eq!(execute(&source), execute(&target.structure), "{source}");
    }
    // A second increment is unsafe for a MAX-trip loop, and a read after
    // that loop sees MAX, not MAX-1. Check statically without running MAX trips.
    let twice = "(program (local $c0 control) (local $c1 control) (loop $c0 (to_control (param.get p0)) (set $c1 (increment (increment (get $c0))))) (return $index))";
    assert!(loop_trial(twice, &["2147483647"], &LOOP_TRIALS)
        .structure
        .contains("(loop "));
    assert!(!loop_trial(twice, &["2147483646"], &LOOP_TRIALS)
        .structure
        .contains("(loop "));
    let after = "(program (local $c0 control) (local $c1 control) (loop $c0 (to_control $index) (set $c1 (increment (get $c0)))) (set $c1 (increment (get $c0))) (return $index))";
    assert!(loop_trial(after, &[], &LOOP_TRIALS)
        .structure
        .contains("(increment "));
}

#[test]
fn seeded_counted_loops_preserve_each_definitive_answer() {
    use oeis_core::{
        comparison::{impact, Impact},
        lowering::lower,
        runtime::Runtime,
        GUEST,
    };
    use std::collections::BTreeSet;
    let inputs = ["-2147483648", "-1", "0", "1", "3", "12", "2147483648"].map(String::from);
    let mut runtime = Runtime::new(GUEST).unwrap();
    let mut exercised = BTreeSet::new();
    for seed in 511..543 {
        let source = rewrites::counted(seed);
        for value in ["-1", "2147483646", "2147483647"] {
            let mut observed = BTreeSet::new();
            let package = |src: &str| {
                let bound = src.replace("(param.get p0)", &format!("(int {value})"));
                lower(&parse(&bound, false).unwrap()).unwrap()
            };
            let original = package(&source);
            for arm in [
                &LOOP_TRIALS[..1],
                &LOOP_TRIALS[1..2],
                &LOOP_TRIALS[2..],
                &LOOP_TRIALS[..],
            ] {
                let result = loop_trial(&source, &[value], arm);
                let used = result
                    .trace
                    .iter()
                    .filter(|rule| LOOP_TRIALS.contains(&rule.as_str()))
                    .cloned()
                    .collect::<Vec<_>>();
                if used.is_empty() || !observed.insert(result.structure.clone()) {
                    continue;
                }
                exercised.extend(used);
                let mut before = original.clone();
                let mut after = package(&result.structure);
                for fuel in [16_000_000, 500] {
                    before.rules.fuel = fuel;
                    after.rules.fuel = fuel;
                    let left = runtime.run(&before, &inputs).unwrap();
                    let right = runtime.run(&after, &inputs).unwrap();
                    for (a, b) in left.iter().zip(&right) {
                        let effect = impact(a, b);
                        assert!(matches!(effect, Impact::Equal | Impact::SameInvalid)
                            || fuel == 500 && matches!(effect, Impact::DualExhaustion | Impact::Recovered | Impact::Hidden),
                            "seed={seed} parameter={value} input={} fuel={fuel} {effect:?}: {source} -> {}",a.index,result.structure);
                    }
                }
            }
        }
    }
    assert_eq!(exercised, BTreeSet::from(LOOP_TRIALS.map(String::from)));
}
