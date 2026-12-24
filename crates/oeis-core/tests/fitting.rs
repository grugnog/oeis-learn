use oeis_core::{fit::fit, language::parse};

#[test]
fn fitting_replays_exact_visible_bindings() {
    use oeis_core::{fit::{fit_with_limit, CHECK_WORK_LIMIT}, lowering::lower, runtime::Runtime, GUEST};
    let data: serde_json::Value = serde_json::from_str(include_str!("../../../tests/fixtures/discovery-yield.json")).unwrap();
    let program = |id: &str| parse(data[id]["structure"].as_str().unwrap(), true).unwrap();
    let visible = |id: &str| -> oeis_core::catalog::Terms {
        serde_json::from_value(data[id]["visible"].clone()).unwrap()
    };
    let terms = visible("A254294");
    let oracle = |m: i32| (0..m.pow(4)).filter(|n| {
        let (a, b, c, d) = (n % m, n / m % m, n / m.pow(2) % m, n / m.pow(3));
        [(-9, 4), (-8, 5), (-7, 0)].into_iter().all(|(x, y)| {
            ((a*x + b)*((1-a)*x - c - 2)*x*x + d - y).rem_euclid(m) == 0
        })
    }).count();
    assert_eq!((oracle(2), oracle(4)), (2, 0));
    let p = program("A254294");
    assert_eq!(fit(&p, &terms, true).outcome, "inconsistent");
    let mut control = terms;
    control[1].1 = "-22".into();
    let mut runtime = Runtime::new(GUEST).unwrap();
    for (p, rows) in [(p, control), (program("A010034"), visible("A010034"))] {
        let fitted = fit(&p, &rows, true);
        if rows[0].0 == "1" {
            assert_eq!(fitted.assignment[0], "8936582237915716659950962253358945635793453256935559");
        }
        let ground = lower(&parse(&fitted.ground.unwrap(), false).unwrap()).unwrap();
        let xs: Vec<_> = rows.iter().map(|row| row.0.clone()).collect();
        let values = runtime.run(&ground, &xs).unwrap();
        assert!(values.iter().zip(rows).all(|(got, (_, want))| got.value.as_ref() == Some(&want)));
    }
    let square = parse("(program (return (mul (param.get p0) (param.get p0))))", true).unwrap();
    let rows = vec![("0".into(), "81".into())];
    let (exhausted, cause) = fit_with_limit(&square, &rows, true, 1);
    assert_eq!(exhausted.outcome, "resource_exhausted");
    assert_eq!(cause.as_deref(), Some("smt_work_limit"));
    assert_eq!(fit_with_limit(&square, &rows, true, CHECK_WORK_LIMIT).0.outcome, "fitted");
}
fn solve(source: &str, pairs: &[(i32, i32)]) -> oeis_core::fit::FitResult {
    fit(
        &parse(source, true).unwrap(),
        &pairs
            .iter()
            .map(|(x, y)| (x.to_string(), y.to_string()))
            .collect(),
        true,
    )
}
#[test]
fn exact_slots_and_unsupported_control() {
    let repeated = "(program (return (add (mul (param.get p42) $index) (param.get p42))))";
    let f = solve(repeated, &[(-2, 7), (0, -7), (2, -21)]);
    assert_eq!(f.assignment, vec!["-7"]);
    assert!(f.ground.is_some());
    assert_eq!(solve(repeated, &[(1, 3)]).outcome, "inconsistent");
    let condition="(program (local $b bigint) (set $b (param.get p9)) (return (select (lt (get $b) $index) (int 1) (int 0))))";
    assert_eq!(solve(condition, &[(0, 1)]).outcome, "unsupported");
    let looped="(program (local $c control) (local $b bigint) (loop $c (to_control $index) (set $b (add (get $b) (param.get p8)))) (return (get $b)))";
    assert_eq!(solve(looped, &[(1, 8), (3, 24)]).assignment, vec!["8"]);
}
#[test]
fn unvisited_branch_and_non_linear_fit() {
    let s = "(program (return (select (lt $index (int 0)) (param.get p2) (param.get p7))))";
    assert_eq!(solve(s, &[(-1, 8)]).assignment[0], "8");
    let squared = "(program (return (mul (param.get p1) (param.get p1))))";
    assert!(["-9", "9"].contains(&solve(squared, &[(0, 81)]).assignment[0].as_str()));
    assert_eq!(solve(squared, &[(0, -1)]).outcome, "inconsistent");
}

#[test]
fn nonlinear_fit_has_no_solution_modulo_three() {
    // At index 3 the output is 3*p0 + p1 + 2*p1^2, whose possible residues are 0 and 1.
    let source = concat!(
        "(program (local $c0 control) (return (add (select (false) (int 0) ",
        "(add (select (true) (mul (param.get p0) $index) $index) (param.get p1))) ",
        "(mul (param.get p1) (add (param.get p1) (param.get p1))))))"
    );
    let rejected = solve(source, &[(3, 2)]);
    assert_eq!(rejected.outcome, "inconsistent");
    assert!(rejected.ground.is_none() && rejected.assignment.is_empty());

    // Same structure with signed targets. This time a single assignment must
    // satisfy both indices, including the repeated uses of p1.
    let fitted = solve(source, &[(3, -5), (4, -7)]);
    assert_eq!(fitted.outcome, "fitted");
    assert_eq!(fitted.assignment, ["-2", "-1"]);
}

#[test]
fn control_reads_the_reaching_assignment() {
    let body = "(local $b bigint) (set $b (param.get p0)) (set $b $index)";
    let branch = "(if (lt (get $b) (int 0)) (then) (else))";
    let source = format!("(program {body} {branch} (set $b (param.get p0)) (return (get $b)))");
    let f = solve(&source, &[(-1, 9), (3, 9)]);
    assert_eq!(f.assignment, ["9"]);
    let ground = oeis_core::lowering::lower(&parse(&f.ground.unwrap(), false).unwrap()).unwrap();
    let answers = oeis_core::runtime::Runtime::new(oeis_core::GUEST).unwrap()
        .run(&ground, &["-1".into(), "3".into()]).unwrap();
    assert!(answers.iter().all(|a| a.value.as_deref() == Some("9")));
    let carried = format!("(program (local $b bigint) (local $c control) (loop $c (to_control $index) {branch} (set $b (param.get p0))) (return (get $b)))");
    assert_eq!(solve(&carried, &[(2, 2)]).outcome, "unsupported");
}

#[test]
fn long_affine_traces_fit_and_execute_at_all_twenty_indices() {
    let s = "(program (local $c control) (local $b bigint) (loop $c (to_control $index) (set $b (add (get $b) (param.get p0)))) (return (get $b)))";
    let pairs: Vec<_> = (3000..3020).map(|i| (i, 2*i)).collect();
    let fit = solve(s, &pairs);
    assert_eq!(fit.assignment, ["2"]);
    let ground = oeis_core::lowering::lower(&parse(&fit.ground.unwrap(), false).unwrap()).unwrap();
    let indices: Vec<_> = pairs.iter().map(|(i,_)| i.to_string()).collect();
    let actual = oeis_core::runtime::Runtime::new(oeis_core::GUEST).unwrap().run(&ground, &indices).unwrap();
    for (a, (_, y)) in actual.iter().zip(pairs) { assert_eq!(a.value.as_ref(), Some(&y.to_string())); }
    assert_eq!(solve(s, &[(-1, 0)]).outcome, "invalid_operation");
    assert_eq!(solve(s, &[(1_000_001, 0)]).outcome, "resource_exhausted");
}


#[test]
fn dead_slot_assignments_do_not_change_reaching_control() {
    let set = "(set $b (param.get p0))";
    for dead in [format!("(if (false) (then {set}) (else))"),
                 format!("(if (true) (then) (else {set}))"),
                 format!("(loop $c (control 0) {set})")] {
        let source = format!("(program (local $c control) (local $b bigint) (set $b $index) {dead} (if (lt (get $b) (int 0)) (then) (else)) (return (add (get $b) (param.get p0))))");
        let fit = solve(&source, &[(0, 3), (1, 4), (2, 5)]);
        assert_eq!(fit.assignment, ["3"], "{source}");
        let exe = oeis_core::lowering::lower(&parse(&fit.ground.unwrap(), false).unwrap()).unwrap();
        let values = oeis_core::runtime::Runtime::new(oeis_core::GUEST).unwrap()
            .run(&exe, &["0".into(), "1".into(), "2".into()]).unwrap();
        assert_eq!(values.iter().map(|v| v.value.as_deref().unwrap()).collect::<Vec<_>>(), ["3","4","5"]);
    }
}

#[test]
fn fast_worker_routing_depends_on_expression_size_even_for_easy_fits() {
    use oeis_core::fit::fast_path;
    let mut expr = String::from("(param.get p0)");
    let rows = vec![("-1".into(), format!("-1{}", "0".repeat(100)))];
    for n in 0..=12 {
        let p = parse(&format!("(program (return {expr}))"), true).unwrap();
        // Each addition adds a call and a literal to the parameter node.
        assert_eq!(fast_path(&p), 1 + 2 * n <= 24);
        assert_eq!(fit(&p, &rows, true).outcome, "fitted");
        expr = format!("(add {expr} (int 0))");
    }
}

#[test]
fn affine_and_quadratic_fits_match_exhaustive_integer_search() {
    use oeis_core::{lowering::lower, runtime::Runtime, GUEST};
    let mut runtime = Runtime::new(GUEST).unwrap();
    for (expression, square) in [
        (
            "(add (mul (int 2) (param.get p0)) (mul (int 4) (param.get p1)))",
            false,
        ),
        ("(mul (param.get p0) (param.get p0))", true),
    ] {
        let p = parse(&format!("(program (return {expression}))"), true).unwrap();
        for z in -8..=9 {
            let term = vec![("-3".to_owned(), z.to_string())];
            let answer = fit(&p, &term, true);
            let witnesses = (-9..=9).any(|x| {
                (-9..=9).any(|y| {
                    if square {
                        x * x == z
                    } else {
                        2 * x + 4 * y == z
                    }
                })
            });
            assert_eq!(
                answer.outcome,
                if witnesses { "fitted" } else { "inconsistent" }
            );
            if witnesses {
                let executable = lower(&parse(&answer.ground.unwrap(), false).unwrap()).unwrap();
                let value = runtime.run(&executable, &["-3".into()]).unwrap();
                assert_eq!(value[0].value.as_ref(), Some(&term[0].1));
            }
        }
    }
}

#[test]
fn alternative_fits_recheck_each_ground_program_and_retry_without_a_partial_binding() {
    use oeis_core::{fit::{fit_with_limit, CHECK_WORK_LIMIT}, lowering::lower, runtime::Runtime, GUEST};

    let p = parse("(program (return (mul (param.get p0) (param.get p0))))", true).unwrap();
    let rows = vec![("0".to_string(), "81".to_string()), ("1".into(), "81".into())];
    let mut runtime = Runtime::new(GUEST).unwrap();
    let mut checked = Vec::new();
    for argument in [-9, 9, 8] {
        let program = format!("(program (return (mul (int {argument}) (int {argument}))))");
        let ground = lower(&parse(&program, false).unwrap()).unwrap();
        let indices: Vec<_> = rows.iter().map(|(x, _)| x.clone()).collect();
        let outputs = runtime.run(&ground, &indices).unwrap();
        if outputs.iter().zip(&rows).all(|(actual, (_, y))| actual.value.as_ref() == Some(y)) {
            checked.push(argument.to_string());
        }
    }
    assert_eq!(checked, ["-9", "9"]);
    let (deferred, _) = fit_with_limit(&p, &rows, true, 1);
    assert_eq!(deferred.outcome, "resource_exhausted");
    assert!(deferred.ground.is_none());
    let (recovered, _) = fit_with_limit(&p, &rows, true, CHECK_WORK_LIMIT);
    assert!(checked.contains(&recovered.assignment[0]));
    let unsupported = "(program (return (select (lt (param.get p0) $index) (int 1) (int 0))))";
    assert_eq!(solve(unsupported, &[(1, 1)]).outcome, "unsupported");
    assert_eq!(solve(&p.source, &[(0, 17)]).outcome, "inconsistent");
}

#[test]
fn trial_simple_fit_checks_all_rows_and_falls_back_on_overflow() {
    use oeis_core::fit::{trial, CHECK_WORK_LIMIT};
    let p = parse("(program (return (add (mul (param.get p0) $index) (param.get p1))))", true).unwrap();
    for placement in ["control", "simple-first", "simple-second"] {
        let mut rows = vec![("1".into(), "6".into()), ("2".into(), "9".into())];
        let result = trial(&p, &rows, placement, CHECK_WORK_LIMIT).unwrap();
        assert_eq!(result.fit.assignment, ["3", "3"]);
        assert_eq!(result.solver, if placement == "simple-first" { "simple" } else { "fast" });
        rows.push(("3".into(), "13".into()));
        assert_eq!(trial(&p, &rows, placement, CHECK_WORK_LIMIT).unwrap().fit.outcome, "inconsistent");
        let huge = "1".to_owned() + &"0".repeat(55);
        let large = vec![("0".into(), huge.clone()), ("1".into(), huge.clone())];
        let result = trial(&p, &large, placement, CHECK_WORK_LIMIT).unwrap();
        assert_ne!(result.solver, "simple");
        assert_eq!(result.fit.assignment, ["0", &huge]);
    }
    let square = parse("(program (return (mul (param.get p0) (param.get p0))))", true).unwrap();
    let rows = vec![("1".into(), "81".into()), ("2".into(), "81".into())];
    let answer = trial(&square, &rows, "simple-second", 1).unwrap();
    assert_eq!(answer.solver, "simple");
    assert_eq!(answer.fit.assignment, ["9"]);
    let deferred = trial(&square, &rows, "control", 1).unwrap();
    assert_eq!(deferred.fit.outcome, "resource_exhausted");
    assert!(deferred.fit.ground.is_none());
}
