use oeis_core::{comparison::compare, runtime::Execution};

fn outcome(i: &str, kind: &str) -> Execution {
    Execution {
        index: i.into(),
        outcome: kind.into(),
        value: (kind == "value").then(|| i.to_owned()),
    }
}

#[test]
fn compare_is_independent_of_catalog_predictions() {
    let inputs = [-2]
        .into_iter()
        .chain(0..=512)
        .map(|i| i.to_string())
        .collect::<Vec<_>>();
    let r = compare(&inputs, |i| {
        let a = outcome(i, "value");
        let mut b = a.clone();
        if i == "500" {
            b.value = Some("501".into());
        }
        (a, b)
    });
    assert_eq!(r.disposition, "rejected");
    assert_eq!(r.first_difference.unwrap().0.index, "500");
}

#[test]
fn resource_and_language_outcomes_are_distinct() {
    let indices = vec!["0".into()];
    for (a, b, decision, errors, improvements) in [
        ("invalid_operation", "invalid_operation", "agreement", 1, 0),
        ("invalid_operation", "value", "rejected", 0, 0),
        ("value", "invalid_operation", "rejected", 0, 0),
        ("worker_failure", "invalid_operation", "inconclusive", 0, 0),
        ("fuel_exhausted", "memory_exhausted", "inconclusive", 0, 0),
        ("fuel_exhausted", "value", "improvement", 0, 1),
        ("value", "fuel_exhausted", "rejected", 0, 0),
    ] {
        let r = compare(&indices, |i| (outcome(i, a), outcome(i, b)));
        assert_eq!(
            (r.disposition, r.equal_errors, r.improvements, r.numeric),
            (decision, errors, improvements, 0)
        );
    }
}

#[test]
fn recovery_and_shared_errors_do_not_hide_a_later_failure() {
    let inputs = ["-7", "0", "94", "200"].map(String::from);
    for (left, right, expected) in [
        ("value", "memory_exhausted", "rejected"),
        ("fuel_exhausted", "invalid_operation", "rejected"),
        ("memory_exhausted", "memory_exhausted", "inconclusive"),
        ("fuel_exhausted", "fuel_exhausted", "inconclusive"),
        ("worker_failure", "value", "inconclusive"),
    ] {
        let r = compare(&inputs, |i| match i {
            "-7" => (
                outcome(i, "invalid_operation"),
                outcome(i, "invalid_operation"),
            ),
            "0" => (outcome(i, "memory_exhausted"), outcome(i, "value")),
            "94" => (outcome(i, left), outcome(i, right)),
            _ => panic!("executed beyond the first decisive difference"),
        });
        assert_eq!((r.executed, r.equal_errors, r.improvements), (3, 1, 1));
        assert_eq!(r.recoveries[0].index, "0");
        assert_eq!(r.recoveries[0].value.as_deref(), Some("0"));
        assert_eq!(r.stop_reason == "dual_exhaustion", left == right);
        assert_eq!(r.disposition, expected);
        assert_eq!(r.first_difference.unwrap().0.index, "94");
    }
}

// Freeze both sides, so fixing a rewrite cannot silently change the regression.
// Preserve loops and literal loads. Even removing unused locals changes the fuel boundary.
#[test]
fn ground_rewrites_must_preserve_resource_outcomes() {
    use oeis_core::{language::parse, lowering::lower, runtime::Runtime, GUEST};
    #[derive(serde::Deserialize)]
    struct Witness {
        entry: String,
        history_ref: String,
        index: String,
        original: String,
        proposal: String,
        outcomes: [String; 2],
    }
    let mut rt = Runtime::new(GUEST).unwrap();
    for line in include_str!("g52-boundaries.jsonl").lines() {
        let w: Witness = serde_json::from_str(line).unwrap();
        let source = format!("{} at {} ({})", w.entry, w.index, w.history_ref);
        let indices = [w.index];
        let mut execute = |s| {
            let mut package = lower(&parse(s, false).unwrap()).unwrap();
            package.rules.fuel = 10_000_000; // Match the fuel budget of the recorded failure.
            rt.run(&package, &indices).unwrap().pop().unwrap()
        };
        let left = execute(&w.original);
        let right = execute(&w.proposal);
        let result = compare(&indices, |_| (left.clone(), right.clone()));
        assert_eq!(result.disposition, "rejected", "{source}");
        assert_eq!([left.outcome, right.outcome], w.outcomes, "{source}");
    }
}

// Every shorter proposal must still pass the same ordered comparison contract.
#[test]
fn shorter_target_does_not_override_a_late_resource_loss() {
    let window = ["-1", "0", "956"].map(String::from);
    for error in ["fuel_exhausted", "memory_exhausted"] {
        let r = compare(&window, |i| {
            (
                outcome(i, "value"),
                outcome(i, if i == "956" { error } else { "value" }),
            )
        });
        assert_eq!((r.executed, r.disposition), (3, "rejected"));
        assert_eq!(r.first_difference.unwrap().1.index, "956");
    }
}

fn bind(source: &str, values: &[String]) -> String {
    let mut bound = source.to_owned();
    for (i, value) in values.iter().enumerate() {
        bound = bound.replace(&format!("(param.get p{i})"), &format!("(int {value})"));
    }
    bound
}

// Replay both programs even when the simplifier no longer proposes the rewrite.
#[test]
fn resource_regressions_keep_the_original_program() {
    use oeis_core::{language::parse, lowering::lower, runtime::Runtime, GUEST};
    #[derive(serde::Deserialize)]
    struct Witness {
        entry: String,
        audit_id: String,
        index: String,
        original: String,
        assignment: Vec<String>,
        proposal: String,
        values: Vec<String>,
        outcomes: [String; 2],
        #[serde(default, rename = "trials")]
        rule_sets: Vec<String>,
        #[serde(default)]
        trace: Vec<String>,
        limits: Option<oeis_core::runtime::Rules>,
    }
    let mut rt = Runtime::new(GUEST).unwrap();
    let mut checked = 0;
    let mut reproduced = 0;
    for line in include_str!("simplifier-boundaries.jsonl").lines() {
        let w: Witness = serde_json::from_str(line).unwrap();
        let label = format!("{} {} at {}", w.entry, w.audit_id, w.index);
        let indices = [w.index];
        if let Some(first) = w.rule_sets.first() {
            use oeis_core::simplify::{normalize, COST_BASELINE, V5_RULES};
            let rules: Vec<_> = V5_RULES
                .iter()
                .copied()
                .filter(|r| {
                    COST_BASELINE.contains(r)
                        || (!matches!(*r, "control-literal" | "strict-cost")
                            && (first == "combined"
                                || first == r
                                || first.strip_prefix("without-").is_some_and(|s| s != *r)))
                })
                .map(String::from)
                .collect();
            let proposed = normalize(&w.original, &rules, Some(&w.assignment)).unwrap();
            assert_eq!(proposed.trace, w.trace, "{label}");
            assert_eq!(proposed.structure, w.proposal, "{label}");
            assert_eq!(proposed.assignment.as_ref(), Some(&w.values), "{label}");
            reproduced += 1;
        }
        let mut run = |src: &str, values: &[String]| {
            let bound = bind(src, values);
            let mut package = lower(&parse(&bound, false).unwrap()).unwrap();
            package.rules.fuel = 10_000_000;
            if let Some(limits) = &w.limits {
                assert_eq!(&package.rules, limits, "{label}");
            }
            rt.run(&package, &indices).unwrap().pop().unwrap()
        };
        let old = run(&w.original, &w.assignment);
        let new = run(&w.proposal, &w.values);
        let result = compare(&indices, |_| (old.clone(), new.clone()));
        assert_eq!(result.disposition, "rejected", "{label}");
        assert_eq!([old.outcome, new.outcome], w.outcomes, "{label}");
        checked += 1;
    }
    assert_eq!((checked, reproduced), (51, 32));
}

// Check all rules together and with each optional rule omitted in turn.
#[test]
fn structural_rewrites_preserve_signed_executions() {
    use oeis_core::{grammar, language::parse, lowering::lower, runtime::Runtime, simplify, GUEST};
    use std::collections::BTreeSet;
    let mut rt = Runtime::new(GUEST).unwrap();
    let rules: Vec<_> = simplify::V5_RULES
        .iter()
        .filter(|&&r| !matches!(r, "control-literal" | "strict-cost"))
        .map(|s| s.to_string())
        .collect();
    let indices = ["-1", "0", "1", "3", "12"].map(String::from);
    let mut corpus: Vec<_> = (4012..4044)
        .map(|seed| grammar::draw(48, seed).unwrap())
        .collect();
    corpus.extend([
        "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (sub (add (get $b0) $index) (add $index (int 1))))) (return (get $b0)))",
        "(program (return (select (true) (sub (add $index (int 1)) (int 1)) (to_bigint (to_control (param.get p0))))))",
        "(program (local $b0 bigint) (if (lt $index (int 1)) (then (set $b0 (to_bigint (to_control (param.get p0))))) (else (set $b0 (int 0)))) (return (get $b0)))",
    ].map(str::to_string));
    let mut execute = |source: &str, fit: &[String]| {
        let bound = bind(source, fit);
        let code = lower(&parse(&bound, false).unwrap()).unwrap();
        rt.run(&code, &indices).unwrap()
    };
    let mut checked = 0;
    for raw in corpus {
        let width = parse(&raw, true).unwrap().parameters.len();
        for value in ["-1", "1", "2147483648"] {
            let fit = vec![value.to_string(); width];
            let expected = execute(&raw, &fit);
            let mut seen = BTreeSet::from([(raw.clone(), fit.clone())]);
            for drop in simplify::COST_BASELINE.len()..=rules.len() {
                let mut active = rules.clone();
                if drop < rules.len() {
                    active.remove(drop);
                }
                let norm = simplify::normalize(&raw, &active, Some(&fit)).unwrap();
                let values = norm.assignment.unwrap();
                if !seen.insert((norm.structure.clone(), values.clone())) {
                    continue;
                }
                let got = execute(&norm.structure, &values);
                let mut paired = expected.iter().cloned().zip(got);
                let verdict = compare(&indices, |_| paired.next().unwrap());
                assert!(
                    matches!(verdict.disposition, "agreement" | "improvement"),
                    "{raw} -> {} {:?} {value}",
                    norm.structure,
                    norm.trace
                );
                checked += 1;
            }
        }
    }
    assert!(checked >= 9);
}

#[test]
fn a_late_resource_loss_stops_comparison_after_earlier_recoveries() {
    let inputs = [-37, -2]
        .into_iter()
        .chain(0..=12000)
        .map(|i| i.to_string())
        .collect::<Vec<_>>();
    for seed in 0..32 {
        let stop = 2 + (seed * 617) % 12000;
        let mut pos = 0;
        let result = compare(&inputs, |index| {
            let p = pos;
            pos += 1;
            let (a, b) = if p == stop {
                ("value", "memory_exhausted")
            } else if p % 7 == 0 {
                ("fuel_exhausted", "value")
            } else {
                ("value", "value")
            };
            (outcome(index, a), outcome(index, b))
        });
        assert_eq!(pos, stop + 1);
        assert_eq!(result.first_difference.unwrap().1.index, inputs[stop]);
    }
}

#[test]
fn compare_all_original_pairs_beyond_qualification_and_the_old_cap() {
    use oeis_core::{
        catalog::Catalog,
        comparison::{BoundProgram, FullWindow},
        language::parse,
        lowering::lower,
        runtime::Runtime,
        GUEST,
    };
    use rusqlite::Connection;
    use serde_json::json;
    use sha2::{Digest, Sha256};
    use std::fs;

    let root = std::env::temp_dir().join(format!("oeis-pair-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("snapshot.json"), r#"{"commit":"fixed"}"#).unwrap();
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute_batch(
        "CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
         CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
         INSERT INTO entries VALUES ('A000001','blob','{\"offset\":0}','[]',NULL);",
    )
    .unwrap();
    // Both programs already miss the expected value at 21. Only the two
    // executables are being compared, including the pre-offset pair and gap.
    let raw: String = [-9]
        .into_iter()
        .chain(0..10002)
        .chain([11362, 11365])
        .map(|i| format!("{i} {}\n", if i == 21 { 0 } else { i }))
        .collect();
    let digest: String = Sha256::digest(raw.as_bytes())
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect();
    fs::write(root.join("original"), raw).unwrap();
    let values: Vec<_> = (0..20).map(|i| i.to_string()).collect();
    let row = json!({"aid":"A000001","status":"PROCESSED","indices":values,"values":values,
        "available_terms":10005,"reasons":["table"],"bfile":{"oid":digest},"raw_path":"original"});
    db.execute(
        "INSERT INTO processed VALUES('A000001',?)",
        [row.to_string()],
    )
    .unwrap();
    let catalog = Catalog::open(&root).unwrap();
    let prompt = catalog.page("", 1).unwrap().pop().unwrap().prompt.unwrap();
    let mut rt = Runtime::new(GUEST).unwrap();
    let branch = "(program (return (select (eq $index (param.get p0)) (param.get p1) $index)))";
    let candidate = "(program (return $index))";
    let build = |src: &str, assignment: Vec<String>| BoundProgram {
        structure: src.to_owned(),
        executable: lower(&parse(&bind(src, &assignment), false).unwrap()).unwrap(),
        assignment,
    };
    let mut pair = |at: &str, extra: Vec<String>| {
        let source = catalog
            .published_source(&prompt.entry, &prompt.terms)
            .unwrap();
        FullWindow::new(
            &mut rt,
            source,
            &build(branch, vec![at.into(), "-7".into()]),
            &build(candidate, vec![]),
            "test-rules",
            extra,
        )
        .unwrap()
    };
    let mut work = pair("11362", vec!["11370".into()]);
    assert!(work.advance(0).is_err());
    let head = work.advance(10002).unwrap();
    assert!(!head.complete && head.first_difference.is_none());
    assert_eq!(head.original.matched, 22);
    assert_eq!(head.replacement.matched, 22);
    assert_eq!(head.disposition, "inconclusive");
    let saved = work.checkpoint().unwrap();
    assert!(saved.len() < 8192);
    let expected = work.advance(100).unwrap().clone();
    assert!(expected.complete);
    assert_eq!(expected.disposition, "rejected");
    assert_eq!((expected.published, expected.supplemental), (10005, 1));
    let first = expected.first_difference.as_ref().unwrap();
    assert_eq!(expected.effects["numeric_disagreement"].count, 1);
    assert_eq!(expected.effects["numeric_disagreement"].first, *first);
    assert_eq!(first.original.index, "11362");
    assert_eq!(first.original.value.as_deref(), Some("-7"));
    assert_eq!(first.replacement.value.as_deref(), Some("11362"));
    assert!(!first.supplemental);
    assert_ne!(expected.original.digest, expected.replacement.digest);
    assert_eq!(work.advance(1).unwrap(), &expected);

    let mut resumed = pair("11362", vec!["11370".into()]);
    assert!(resumed
        .restore(&saved.replace("\"published\":10002", "\"published\":10003"))
        .is_err());
    resumed.restore(&saved).unwrap();
    assert_eq!(resumed.advance(4).unwrap(), &expected);
    assert!(pair("11362", vec![]).restore(&saved).is_err());
    let mut probe = pair("11370", vec!["11370".into()]);
    assert!(probe.restore(&saved).is_err());
    let published = probe.advance(10005).unwrap().clone();
    assert!(!published.complete && published.first_difference.is_none());
    let result = probe.advance(1).unwrap();
    assert_eq!(result.published, published.published);
    assert_eq!(result.original, published.original);
    assert_eq!(result.replacement, published.replacement);
    assert!(result.first_difference.as_ref().unwrap().supplemental);
    assert_eq!(result.disposition, "rejected");
    let sealed = work.checkpoint().unwrap();
    for (policy, fuel, reusable) in [
        ("test-rules", 0, true),
        ("test-rules/changed-split", 0, false),
        ("different-rules", 0, false),
        ("test-rules", 1, false),
    ] {
        let source = catalog
            .published_source(&prompt.entry, &prompt.terms)
            .unwrap();
        let mut a = build(branch, vec!["11362".into(), "-7".into()]);
        let mut b = build(candidate, vec![]);
        a.executable.rules.fuel += fuel;
        b.executable.rules.fuel += fuel;
        let mut attempt =
            FullWindow::new(&mut rt, source, &a, &b, policy, vec!["11370".into()]).unwrap();
        assert_eq!(attempt.restore(&sealed).is_ok(), reusable);
        if reusable {
            assert_eq!(attempt.advance(1).unwrap(), &expected);
        }
    }
    let source = catalog
        .published_source(&prompt.entry, &prompt.terms)
        .unwrap();
    let mut mismatch = build(candidate, vec![]);
    mismatch.executable.rules.fuel += 1;
    let original = build(candidate, vec![]);
    assert!(FullWindow::new(&mut rt, source, &original, &mismatch, "same", vec![]).is_err());
    // A paired higher allowance is an independent diagnostic. It cannot
    // complete the smaller window or replace its first observation.
    let mut budgeted = |fuel| {
        let source = catalog
            .published_source(&prompt.entry, &prompt.terms)
            .unwrap();
        let mut a = build(branch, vec!["0".into(), "-7".into()]);
        let mut b = build(candidate, vec![]);
        for side in [&mut a, &mut b] {
            side.executable.rules.fuel = fuel;
        }
        FullWindow::new(&mut rt, source, &a, &b, "paired", vec![]).unwrap()
    };
    let mut low = budgeted(1);
    let off = low.advance(3).unwrap();
    assert_eq!(
        (off.complete, off.disposition.as_str()),
        (false, "inconclusive")
    );
    assert_eq!(off.effects["dual_fuel"].count, 3);
    let cursor = low.checkpoint().unwrap();
    let mut high = budgeted(16_000_000);
    assert!(high.restore(&cursor).is_err());
    let early = high.advance(3).unwrap();
    assert_eq!(early.first_difference.as_ref().unwrap().ordinal, 1);
    assert!(!early.complete);
    let completed = high.advance(10005).unwrap();
    assert_eq!(
        (completed.published, completed.disposition.as_str()),
        (10005, "rejected")
    );
    assert_eq!(completed.effects["numeric_disagreement"].count, 1);
    assert_eq!(low.checkpoint().unwrap(), cursor);
    let exhausted = low.advance(10005).unwrap();
    assert_eq!(exhausted.effects["dual_fuel"].count, 10005);
    assert_eq!(exhausted.disposition, "inconclusive");
    fs::write(root.join("original"), b"0 1\n").unwrap();
    assert!(work.advance(100).is_err());
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn pair_effects_separate_hidden_results_from_invalid_changes_and_lost_returns() {
    use oeis_core::comparison::{impact, Impact::*};
    for (a, b, kind) in [
        ("fuel_exhausted", "value", Recovered),
        ("value", "memory_exhausted", Lost),
        ("fuel_exhausted", "memory_exhausted", DualExhaustion),
        ("invalid_operation", "memory_exhausted", Hidden),
        ("fuel_exhausted", "invalid_operation", Hidden),
        ("invalid_operation", "value", Semantic),
        ("worker_failure", "value", Interrupted),
    ] {
        assert_eq!(impact(&outcome("0", a), &outcome("0", b)), kind);
    }
    assert_eq!(
        impact(&outcome("0", "value"), &outcome("0", "value")),
        Equal
    );
}
