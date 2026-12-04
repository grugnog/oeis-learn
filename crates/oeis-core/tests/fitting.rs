use oeis_core::{fit::fit, language::parse};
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
fn workstation_nonlinear_fit_has_no_solution_modulo_three() {
    // A219114, cursor 2504184, as saved by the HIP worker. At index 3 the
    // output is 3*p0 + p1 + 2*p1^2, whose possible residues are 0 and 1.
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
