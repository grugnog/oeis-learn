use oeis_core::{
    catalog::Catalog, language::parse, lowering::lower, runtime::Runtime, score::current_band,
    GUEST,
};
use rusqlite::{params, Connection};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::fs;

#[test]
fn bands_are_inclusive() {
    for (count, expected) in [
        (19, None),
        (20, Some("20-99")),
        (99, Some("20-99")),
        (100, Some("100-999")),
        (999, Some("100-999")),
        (1000, Some("1000-9999")),
        (9999, Some("1000-9999")),
        (10000, Some("10000-99999")),
        (99999, Some("10000-99999")),
        (100000, Some("100000+")),
        (usize::MAX, Some("100000+")),
    ] {
        assert_eq!(current_band(count), expected);
    }
}

#[test]
fn equal_match_counts_can_have_different_eligibility() {
    let (root, catalog, prompts) = streams(
        "equal-matches",
        &[
            (0..100).map(|i| (i, i)).collect(),
            (0..103)
                .map(|i| (i, if i == 100 { -1 } else { i }))
                .collect(),
            (0..501)
                .map(|i| (i, if i == 123 { -1 } else { i }))
                .collect(),
        ],
    );
    let exe = lower(&parse(IDENTITY, false).unwrap()).unwrap();
    let owner = Runtime::new(GUEST)
        .unwrap()
        .owner(IDENTITY, &[], &exe)
        .unwrap();
    let mut checks = Checks::new(owner.clone(), &catalog, prompts);
    let answer = json!(checks.advance(500));
    let complete = &answer["checks"]["A000000"];
    let wrong = &answer["checks"]["A000001"];
    assert_eq!(complete["matched"], 100);
    assert_eq!(complete["executed"], 100);
    assert_eq!(wrong["matched"], 100);
    assert_eq!(wrong["executed"], 101);
    assert_eq!(complete["eligible"], true);
    assert_eq!(wrong["eligible"], false);
    assert_eq!(wrong["first_failure"]["index"], "100");
    assert_eq!(owner.stats().calls, 124);
    // The independent comparison continues even after a wrong catalog value.
    let early = &answer["checks"]["A000002"];
    let indices: Vec<_> = (0..501).map(|i| i.to_string()).collect();
    let pair = oeis_core::comparison::compare(&indices, |index| {
        let a = oeis_core::runtime::Execution {
            index: index.into(),
            outcome: "value".into(),
            value: Some(index.into()),
        };
        let mut b = a.clone();
        if index == "500" {
            b.value = Some("-1".into());
        }
        (a, b)
    });
    assert_eq!(early["first_failure"]["index"], "123");
    assert_eq!(pair.first_difference.unwrap().0.index, "500");
    fs::remove_dir_all(root).unwrap();
}

use oeis_core::{catalog::Terms, score::checks::Checks};
use std::collections::BTreeMap;

const IDENTITY: &str = "(program (return $index))";
const COUNT: &str = "(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) (set $b0 (add (get $b0) (int 1)))) (return (get $b0)))";

fn streams(
    name: &str,
    rows: &[Vec<(i32, i32)>],
) -> (std::path::PathBuf, Catalog, BTreeMap<String, Terms>) {
    let root = std::env::temp_dir().join(format!("oeis-{name}-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("snapshot.json"), r#"{"commit":"fixture"}"#).unwrap();
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute_batch(
        "CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error);
                      CREATE TABLE processed(aid TEXT PRIMARY KEY,result);",
    )
    .unwrap();
    for (n, pairs) in rows.iter().enumerate() {
        let aid = format!("A{n:06}");
        let text: String = pairs.iter().map(|(i, v)| format!("{i} {v}\n")).collect();
        let oid: String = Sha256::digest(text.as_bytes())
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect();
        let p = json!({"aid":aid,"status":"PROCESSED","reasons":["table"], "indices":[],"values":[],
                       "available_terms":pairs.len(),"raw_path":aid,"bfile":{"oid":oid}});
        fs::write(root.join(&aid), text).unwrap();
        db.execute(
            "INSERT INTO entries VALUES (?,NULL,?,'[]',NULL)",
            params![aid, r#"{"offset":0}"#],
        )
        .unwrap();
        db.execute(
            "INSERT INTO processed VALUES (?,?)",
            params![aid, p.to_string()],
        )
        .unwrap();
    }
    let catalog = Catalog::open(&root).unwrap();
    let prompts = catalog
        .page("", rows.len())
        .unwrap()
        .into_iter()
        .map(|r| (r.entry, r.prompt.unwrap().terms))
        .collect();
    (root, catalog, prompts)
}

#[test]
fn ordered_prefix_counts_only_the_recipient_and_releases_drained_work() {
    let (root, catalog, prompts) = streams(
        "ordered-verification",
        &[
            (0..19).map(|i| (i, i)).collect(),
            (0..20).map(|i| (i, i)).collect(),
            (0..200).map(|i| (i, if i == 21 { 0 } else { i })).collect(),
            (-1..20).map(|i| (i, i)).collect(),
        ],
    );
    let mut rt = Runtime::new(GUEST).unwrap();
    let exe = lower(&parse(IDENTITY, false).unwrap()).unwrap();
    let owner = rt.owner(IDENTITY, &[], &exe).unwrap();
    owner.execute("5");
    let mut checks = Checks::new(owner.clone(), &catalog, prompts);
    checks.release_completed = true;
    let answer = json!(checks.advance(500));
    let v = &answer["checks"];
    let short = &v["A000000"];
    assert_eq!(short["stop_reason"], "source_end");
    assert_eq!(short["matched"], 19);
    assert_eq!(short["held_out"], 10);
    assert_eq!(short["eligible"], false);
    let exact = &v["A000001"];
    assert_eq!(exact["weight"], 10.0 / 90.0);
    assert_eq!(exact["matched"], 20);
    assert_eq!(exact["eligible"], true);
    let failed = &v["A000002"];
    assert_eq!(failed["first_failure"]["ordinal"], 21);
    assert_eq!(failed["executed"], 22);
    assert_eq!(failed["held_out"], 1);
    assert_eq!(failed["eligible"], false);
    assert_eq!(failed["weight"], 0.0);
    assert_eq!(answer["receipts"]["A000003"]["prompt_start"], 1);
    assert_eq!(v["A000003"]["held_out"], 11);
    assert_eq!(answer["calls"], 23);
    assert_eq!(answer["pairs"], 82);
    assert_eq!(owner.stats().pinned, 1);
    assert!(owner.known("5").is_some());
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn interrupted_probe_suspends_only_its_stream_and_retries_after_reopen() {
    let rows: Vec<_> = (0..40).map(|n| (n, n)).collect();
    let (root, catalog, mut prompts) = streams("probe-interruption", &[rows.clone(), rows]);
    let exe = lower(&parse(IDENTITY, false).unwrap()).unwrap();
    // Missing host exports interrupt the attempt before returning any answer.
    let guest = wat::parse_str("(module)").unwrap();
    let owner = Runtime::new(&guest)
        .unwrap()
        .owner(IDENTITY, &[], &exe)
        .unwrap();
    let mut checks = Checks::new(owner.clone(), &catalog, prompts.clone());
    checks.probe("A000000", 32).unwrap();
    checks.probe("A000000", 34).unwrap();
    let first = json!(checks.advance(1));
    assert_eq!(first["pending"], json!({"A000001": 0}));
    assert_eq!(first["checks"]["A000000"]["stop_reason"], "worker_failure");
    assert_eq!(first["checks"]["A000000"]["first_unresolved"], 0);
    assert_eq!(first["sparse"], json!({}));
    assert_eq!(first["speculative_calls"], 1);
    assert_eq!(first["observations"], json!({}));
    let saved = first["suspended"]["A000000"].as_str().unwrap();
    assert!(!saved.contains("worker_failure"));
    // The second queued probe must follow its own suspended stream.
    let sibling = checks.checkpoint().unwrap();
    Checks::restore(owner.clone(), &catalog, prompts.clone(), &sibling).unwrap();
    prompts.remove("A000001");
    // Recovered worker has a successful answer for the same exact request.
    let restored = ["32", "34"].map(|i| oeis_core::runtime::Execution {
        index: i.into(),
        value: Some(i.into()),
        outcome: "value".into(),
    });
    owner.restore(owner.identity(), &restored).unwrap();
    let mut resumed = Checks::restore(owner, &catalog, prompts, saved).unwrap();
    let retried = json!(resumed.advance(2));
    assert_eq!(retried["pending"]["A000000"], 0);
    assert_eq!(retried["sparse"]["A000000"][0]["matched"], true);
    assert_eq!(retried["sparse"]["A000000"][1]["matched"], true);
    assert_eq!(retried["observations"], json!({"sparse": 2}));
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn speculation_and_tiers_do_not_turn_unknowns_into_failures_or_credit() {
    fn tail(i: i32) -> Vec<(i32, i32)> {
        (0..32).chain([i]).map(|n| (n, n)).collect()
    }
    let (root, catalog, prompts) = streams(
        "fuel-verification",
        &[
            (-1..32).map(|n| (n, n)).collect(),
            tail(50000),
            tail(100000000),
        ],
    );
    let exe = lower(&parse(COUNT, false).unwrap()).unwrap();
    let mut rt = Runtime::new(GUEST).unwrap();
    let owner = rt.owner(COUNT, &[], &exe).unwrap();
    let mut checks = Checks::new(owner.clone(), &catalog, prompts.clone());
    checks.escalating = true;
    checks.probe("A000001", 32).unwrap();
    let first = json!(checks.advance(1));
    assert_eq!(first["sparse"]["A000001"][0]["error"], "fuel_exhausted");
    assert_eq!(first["pending"]["A000001"], 0);
    let saved = checks.checkpoint().unwrap();
    let mut checks = Checks::restore(owner, &catalog, prompts, &saved).unwrap();
    let answer = json!(checks.advance(500));
    let v = &answer["checks"];
    let trap = &v["A000000"];
    assert_eq!(trap["stop_reason"], "invalid_operation");
    assert_eq!(trap["first_failure"]["index"], "-1");
    assert_eq!(trap["matched"], 0);
    assert_eq!(trap["executed"], 1);
    assert_eq!(trap["eligible"], false);
    let recovered = &v["A000001"];
    assert_eq!(recovered["stop_reason"], "source_end");
    assert_eq!(recovered["matched"], 33);
    assert_eq!(recovered["eligible"], true);
    assert_eq!(recovered["held_out"], 17);
    let parked = &v["A000002"];
    assert_eq!(parked["stop_reason"], "fuel_exhausted");
    assert_eq!(parked["matched"], 32);
    assert_eq!(parked["first_unresolved"], 32);
    assert!(parked["first_failure"].is_null());
    assert_eq!(parked["eligible"], false);
    assert_eq!(parked["weight"], 0.0);
    assert!(answer["calls"].as_u64().unwrap() >= 37);
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn parked_ordinal_reopens_on_an_explicitly_larger_schedule() {
    let rows = (0..32).chain([50000]).map(|n| (n, n)).collect();
    let (root, catalog, prompts) = streams("parked-verification", &[rows]);
    let exe = lower(&parse(COUNT, false).unwrap()).unwrap();
    let owner = Runtime::new(GUEST)
        .unwrap()
        .owner(COUNT, &[], &exe)
        .unwrap();
    let mut checks = Checks::new(owner, &catalog, prompts.clone());
    checks.release_completed = true;
    let first = checks.advance(40);
    let saved = &first.suspended["A000000"];
    assert_eq!(json!(first.checks)["A000000"]["first_unresolved"], 32);
    let fresh = Runtime::new(GUEST)
        .unwrap()
        .owner(COUNT, &[], &exe)
        .unwrap();
    let mut resumed = Checks::restore(fresh, &catalog, prompts, saved).unwrap();
    assert!(resumed.is_suspended());
    resumed.escalating = true;
    let last = json!(resumed.advance(1));
    assert_eq!(last["new_calls"], 1);
    assert_eq!(last["checks"]["A000000"]["matched"], 33);
    assert_eq!(last["checks"]["A000000"]["eligible"], true);
    assert_eq!(last["retries"]["A000000"][0]["start"], 32);
    assert_eq!(
        last["retries"]["A000000"][0]["attempts"][0][1],
        "fuel_exhausted"
    );
    assert_eq!(last["retries"]["A000000"][0]["attempts"][1][1], "value");
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn signed_arithmetic_and_loop_carried_writes_match_integer_recurrences() {
    let mut runtime = Runtime::new(GUEST).unwrap();
    for k in -3_i64..=3 {
        let sources = [
            format!("(program (return (add (int {k}) $index)))"),
            format!("(program (return (sub $index (int {k}))))"),
            format!("(program (return (mul $index (int {k}))))"),
            format!(
                "(program (local $b0 bigint) (local $b1 bigint) (local $c0 control)
                (set $b1 (int {k})) (loop $c0 (to_control $index)
                (set $b0 (add (get $b0) (get $b1)))
                (set $b1 (sub (get $b0) (to_bigint (get $c0))))) (return (get $b1)))"
            ),
        ];
        for (operation, source) in sources.iter().enumerate() {
            let exe = lower(&parse(source, false).unwrap()).unwrap();
            let guest = runtime.prepare(&exe).unwrap();
            for n in -6..=12 {
                let answer = guest.execute(&n.to_string());
                let expected = match operation {
                    0 => k + n,
                    1 => n - k,
                    2 => n * k,
                    _ if n < 0 => {
                        assert_eq!(answer.outcome, "invalid_operation");
                        assert!(answer.value.is_none());
                        continue;
                    }
                    _ => (0..n).fold((0, k), |(a, b), i| (a + b, a + b - i)).1,
                };
                assert_eq!(answer.value, Some(expected.to_string()), "{source} at {n}");
            }
        }
    }
}

#[test]
fn loop_bounds_precede_counter_reset_and_exhaustion_requires_a_real_retry() {
    let mut runtime = Runtime::new(GUEST).unwrap();
    let sum = "(program (local $b0 bigint) (local $c0 control)
        (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (get $c0)))))
        (return (get $b0)))";
    let reused = "(program (local $b0 bigint) (local $c0 control)
        (set $c0 (control 1))
        (loop $c0 (get $c0) (set $b0 (add (get $b0) (int 1))))
        (loop $c0 (to_control $index) (set $b0 (add (get $b0) (to_bigint (get $c0)))))
        (return (add (to_bigint (get $c0)) (get $b0))))";
    for source in [sum, reused] {
        let mut exe = lower(&parse(source, false).unwrap()).unwrap();
        exe.rules.fuel = 20_000;
        let cheap = runtime.prepare(&exe).unwrap();
        for n in ["4096", "2147483647"] {
            assert_eq!(cheap.execute(n).outcome, "fuel_exhausted");
        }
        exe.rules.fuel = 64_000_000;
        let retry = runtime.prepare(&exe).unwrap();
        for n in [0_i64, 1, 2, 7, 1027, 4096] {
            let value = n * (n - 1) / 2 + if source == reused { 1 + n } else { 0 };
            assert_eq!(retry.execute(&n.to_string()).value, Some(value.to_string()));
        }
        for n in ["-1", "2147483648", "18446744073709551616"] {
            assert_eq!(retry.execute(n).outcome, "invalid_operation");
        }
    }
    let increment = "(program (return (to_bigint (increment (to_control $index)))))";
    let exe = lower(&parse(increment, false).unwrap()).unwrap();
    let guest = runtime.prepare(&exe).unwrap();
    assert_eq!(
        guest.execute("2147483646").value.as_deref(),
        Some("2147483647")
    );
    assert_eq!(guest.execute("2147483647").outcome, "invalid_operation");
}

#[test]
fn wide_signed_aliases_observe_every_ordered_write() {
    use dashu_int::IBig;
    let source = "(program (local $b0 bigint) (local $c0 control) (set $b0 (param.get p0))
        (loop $c0 (control 1) (set $b0 (sub (get $b0) $index))
        (set $b0 (mul (get $b0) (param.get p0)))) (return (get $b0)))";
    let coeff = -(IBig::ONE << 1024usize) + IBig::ONE;
    let index = -(IBig::ONE << 768usize) + IBig::from(11);
    let expected = (&coeff - &index) * &coeff;
    let ground = source.replace("(param.get p0)", &format!("(int {coeff})"));
    let exe = lower(&parse(&ground, false).unwrap()).unwrap();
    let owner = Runtime::new(GUEST)
        .unwrap()
        .owner(
            &parse(source, true).unwrap().source,
            &[coeff.to_string()],
            &exe,
        )
        .unwrap();
    assert_eq!(
        owner.execute(&index.to_string()).value,
        Some(expected.to_string())
    );
}

#[path = "support/qualification_oracle.rs"]
mod qualification_oracle;

#[test]
fn independent_signed_ends_and_late_failures() {
    let sources: Vec<Vec<_>> = [None, Some(79), Some(39), Some(1)]
        .into_iter()
        .map(|miss| {
            (0..80)
                .map(|k| (2 * k - 15, 2 * k - 15 + i32::from(miss == Some(k))))
                .collect()
        })
        .collect();
    let (root, catalog, prompts) = streams("independent-ends", &sources);
    let exe = lower(&parse(IDENTITY, false).unwrap()).unwrap();
    let mut runtime = Runtime::new(GUEST).unwrap();
    let mut checks = Checks::new(
        runtime.owner(IDENTITY, &[], &exe).unwrap(),
        &catalog,
        prompts,
    );
    let answer = json!(checks.advance(1000));
    for (i, terms) in sources.iter().enumerate() {
        let (matched, failure) = qualification_oracle::ordered(IDENTITY, terms);
        let actual = &answer["checks"][format!("A{i:06}")];
        assert_eq!(actual["matched"], matched);
        assert_eq!(actual["eligible"], failure.is_none());
    }
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn paid_and_reused_sparse_answers_keep_earlier_signed_failure() {
    use oeis_core::runtime::GrantPolicy;
    let terms: Vec<_> = (0..1000)
        .map(|i| {
            let n = 3 * i - 75;
            (n, n + i32::from(i == 151 || i == 999))
        })
        .collect();
    let (root, catalog, prompts) = streams("protected-sparse", std::slice::from_ref(&terms));
    let exe = lower(&parse(IDENTITY, false).unwrap()).unwrap();
    let owner = Runtime::new(GUEST)
        .unwrap()
        .owner(IDENTITY, &[], &exe)
        .unwrap();
    let mut checks = Checks::new(owner.clone(), &catalog, prompts.clone());
    checks.escalating = true;
    checks
        .direct(GrantPolicy::V1, BTreeMap::new(), None)
        .unwrap();
    assert_eq!(json!(checks.advance(100))["pending"]["A000000"], 100);
    let calls = owner.stats().calls;
    assert!(!checks.probe_compatible("A000000", 999).unwrap());
    assert_eq!(owner.stats().calls, calls);
    owner.execute(&terms[999].0.to_string());
    assert!(checks.probe_compatible("A000000", 999).unwrap());
    assert!(!checks.probe_compatible("A000000", 999).unwrap());
    assert_eq!(owner.stats().calls, calls + 1);
    let saved = checks.checkpoint().unwrap();
    let fresh = Runtime::new(GUEST)
        .unwrap()
        .owner(IDENTITY, &[], &exe)
        .unwrap();
    let mut resumed = Checks::restore(fresh, &catalog, prompts, &saved).unwrap();
    let result = json!(resumed.advance(1000));
    let receipt = &result["sparse"]["A000000"][0];
    assert_eq!(receipt["ordinal"], 999);
    assert_eq!(receipt["index"], terms[999].0.to_string());
    assert_eq!(receipt["issue"]["prefix"], 100);
    assert_eq!(receipt["issue"]["fuel"], 16_000_000);
    assert_eq!(receipt["issue"]["grant"]["limit"], 64_000_000);
    let expected = qualification_oracle::ordered(IDENTITY, &terms);
    assert_eq!(result["checks"]["A000000"]["matched"], expected.0);
    assert_eq!(result["checks"]["A000000"]["first_failure"]["ordinal"], 151);
    assert_eq!(result["new_calls"], 52);
    fs::remove_dir_all(root).unwrap();
}
