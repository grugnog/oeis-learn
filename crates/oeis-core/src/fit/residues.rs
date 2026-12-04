//! An integer solution must satisfy every visible equation modulo every prime.
use super::symbolic::{Node, Problem};
use dashu_int::IBig;

fn residue(n: &IBig, modulus: i32) -> i32 {
    let remainder = i32::try_from(n % &IBig::from(modulus)).expect("remainder fits the modulus");
    remainder.rem_euclid(modulus)
}

fn has_assignment(p: &Problem, modulus: i32, cases: usize) -> bool {
    let targets: Vec<_> = p.expected.iter().map(|n| residue(n, modulus)).collect();
    let mut values: Vec<_> = p
        .nodes
        .iter()
        .map(|n| match n {
            Node::Constant(value) => residue(value, modulus),
            _ => 0,
        })
        .collect();
    let mut slots = vec![0; p.parameters];
    for mut assignment in 0..cases {
        for slot in &mut slots {
            *slot = (assignment % modulus as usize) as i32;
            assignment /= modulus as usize;
        }
        for (id, node) in p.nodes.iter().enumerate() {
            values[id] = match *node {
                Node::Constant(_) => continue,
                Node::Parameter(i) => slots[i],
                Node::Add(a, b) => (values[a] + values[b]) % modulus,
                Node::Sub(a, b) => (values[a] - values[b]).rem_euclid(modulus),
                Node::Mul(a, b) => (values[a] * values[b]) % modulus,
            };
        }
        if p.outputs
            .iter()
            .zip(&targets)
            .all(|(id, target)| values[*id] == *target)
        {
            return true;
        }
    }
    false
}

pub(super) fn proves_inconsistent(p: &Problem) -> bool {
    // Bound the entire presolve before allocating or enumerating a residue space.
    // A skipped modulus leaves the decision to the integer solver.
    let mut remaining_work = 16_384;
    let cost_per_assignment = p.nodes.len() + p.parameters + p.outputs.len();
    let exponent = u32::try_from(p.parameters).unwrap_or(u32::MAX);
    for modulus in [2_usize, 3, 5, 7] {
        let cases = modulus.saturating_pow(exponent);
        let work = cases.saturating_mul(cost_per_assignment);
        if work > remaining_work {
            break;
        }
        if !has_assignment(p, modulus as i32, cases) {
            return true;
        }
        remaining_work -= work;
    }
    false
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::language::parse;

    #[test]
    fn all_indices_share_one_assignment_and_large_spaces_defer() {
        let square = parse(
            "(program (return (mul (param.get p0) (param.get p0))))",
            true,
        )
        .unwrap();
        let terms = vec![("0".into(), "0".into()), ("1".into(), "1".into())];
        let mut p = Problem::build(&square, &terms).unwrap();
        assert!(proves_inconsistent(&p));
        // Extra slots can occur in branches that the fitting indices never take.
        p.parameters = 80;
        assert!(!proves_inconsistent(&p));
    }

    #[test]
    fn signed_bigint_subtraction_preserves_an_integer_solution() {
        let n: IBig = "-10000000000000000000000000000000000000000001"
            .parse()
            .unwrap();
        let source = format!(
            "(program (return (sub (int {n}) (mul (param.get p0) (add (param.get p0) $index)))))"
        );
        let p = parse(&source, true).unwrap();
        // p0 = -2, at indices -1 and 3.
        let terms = vec![
            ("-1".into(), (&n - IBig::from(6)).to_string()),
            ("3".into(), (&n + IBig::from(2)).to_string()),
        ];
        assert!(!proves_inconsistent(&Problem::build(&p, &terms).unwrap()));
    }
}
