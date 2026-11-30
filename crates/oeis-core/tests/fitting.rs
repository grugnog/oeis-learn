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
