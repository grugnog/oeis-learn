use oeis_core::{
    catalog::Catalog, language::parse, lowering::lower, runtime::Runtime,
    score::{match_band, qualify}, GUEST,
};
use rusqlite::{params, Connection};
use serde_json::json;
use sha2::{Digest, Sha256};
use std::fs;

#[test]
fn bands_are_inclusive() {
    for (count, expected) in [
        (19, None), (20, Some("20-99")), (99, Some("20-99")),
        (100, Some("100-999")), (999, Some("100-999")),
        (1000, Some("1000-10001")), (10001, Some("1000-10001")),
    ] {
        assert_eq!(match_band(count), expected);
    }
}

#[test]
fn equal_match_counts_can_have_different_eligibility() {
    let root = std::env::temp_dir().join(format!("oeis-qualification-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("snapshot.json"), r#"{"commit":"test"}"#).unwrap();
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute_batch("CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
                      CREATE TABLE processed(aid TEXT PRIMARY KEY,result);").unwrap();
    for (aid, count, mismatch) in [
        ("A000001", 100, 100),
        ("A000002", 103, 100),
        ("A000003", 501, 123),
    ] {
        let indices: Vec<_> = (0..count).map(|i| i.to_string()).collect();
        let values: Vec<_> = (0..count).map(|i| if i == mismatch { "-1".into() } else { i.to_string() }).collect();
        let raw: String = indices.iter().zip(&values).map(|(i, v)| format!("{i} {v}\n")).collect();
        let oid: String = Sha256::digest(raw.as_bytes()).iter().map(|b| format!("{b:02x}")).collect();
        let receipt = json!({"aid":aid,"status":"PROCESSED","reasons":["table"],
            "indices":indices,"values":values,"available_terms":count,"raw_path":aid,
            "bfile":{"oid":oid},"projections":{"terms":{"sha256":format!("sha256:{oid}")}}});
        fs::write(root.join(aid), raw).unwrap();
        db.execute("INSERT INTO entries VALUES (?,NULL,?,'[]',NULL)", params![aid,r#"{"offset":0}"#]).unwrap();
        db.execute("INSERT INTO processed VALUES (?,?)", params![aid,receipt.to_string()]).unwrap();
    }
    let catalog = Catalog::open(&root).unwrap();
    let exe = lower(&parse("(program (return $index))", false).unwrap()).unwrap();
    let mut rt = Runtime::new(GUEST).unwrap();
    let complete = qualify(&mut rt, &catalog, "A000001", "test", &exe).unwrap();
    let wrong = qualify(&mut rt, &catalog, "A000002", "test", &exe).unwrap();
    assert_eq!(complete.band, wrong.band);
    assert_eq!((complete.matched, complete.executed), (100, 100));
    assert_eq!((wrong.matched, wrong.executed), (100, 101));
    assert!(complete.eligible && complete.source_end && !wrong.eligible);
    assert_eq!(wrong.first_failure.unwrap().index, "100");
    // The independent comparison continues even after a wrong catalog value.
    let early = qualify(&mut rt, &catalog, "A000003", "test", &exe).unwrap();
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
    assert_eq!(early.checked_indices.last().unwrap(), "123");
    assert_eq!(pair.first_difference.unwrap().0.index, "500");
    fs::remove_dir_all(root).unwrap();
}
