use oeis_core::{catalog::Catalog, language::parse};
use rusqlite::{params, Connection};
use serde_json::json;
use std::{fs, time::SystemTime};
#[test]
fn inventory_keeps_short_gaps_and_refuses_missing_or_conflicting_originals() {
    let root = std::env::temp_dir().join(format!(
        "oeis-catalog-{:?}",
        SystemTime::now()
            .duration_since(SystemTime::UNIX_EPOCH)
            .unwrap()
            .as_nanos()
    ));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("snapshot.json"), r#"{"commit":"test"}"#).unwrap();
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute_batch("CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);CREATE TABLE processed(aid TEXT PRIMARY KEY,result);").unwrap();
    for (aid, path) in [
        ("A000001", "sound"),
        ("A000002", "missing"),
        ("A000003", "conflicting"),
    ] {
        db.execute(
            "INSERT INTO entries VALUES (?,NULL,?,'[]',NULL)",
            params![aid, r#"{"offset":-2}"#],
        )
        .unwrap();
        use sha2::{Digest, Sha256};
        let digest: String = Sha256::digest(b"-2 -100\n1 0\n130 4\n150 8\n")
            .iter().map(|b| format!("{b:02x}")).collect();
        let value = json!({"aid":aid,"status":"PROCESSED","reasons":["table","finite","incomplete100"],"indices":["-2","1"],"values":["-100","0"],"available_terms":4,"raw_path":path,"bfile":{"oid":digest}});
        db.execute(
            "INSERT INTO processed VALUES (?,?)",
            params![aid, value.to_string()],
        )
        .unwrap();
    }
    fs::write(root.join("sound"), "-2 -100\n1 0\n130 4\n150 8\n").unwrap();
    fs::write(root.join("conflicting"), "-2 99\n1 0\n130 4\n150 8\n").unwrap();
    let catalog = Catalog::open(&root).unwrap();
    let first = catalog.page("", 1).unwrap().pop().unwrap().prompt.unwrap();
    assert_eq!(
        first.terms,
        vec![("-2".into(), "-100".into()), ("1".into(), "0".into())]
    );
    let more = catalog.page(&first.entry, 2).unwrap();
    assert!(more[0].error.as_ref().unwrap().contains("missing"));
    let diagnostic = more[1].error.as_ref().unwrap();
    assert!(diagnostic.contains("conflict") && diagnostic.contains("digest mismatch"));
    fs::copy(root.join("sound"), root.join("conflicting")).unwrap();
    assert!(catalog.page("A000002", 1).unwrap()[0].prompt.is_some());
    fs::remove_dir_all(root).unwrap();
}
#[test]
fn local_names_and_slot_ordinals_are_canonical() {
    let left=parse("(program (local $acc bigint) (set $acc (param.get p536)) (return (add (get $acc) (param.get p536))))",true).unwrap();
    let right=parse("(program (local $b5 bigint) (set $b5 (param.get p9)) (return (add (get $b5) (param.get p9))))",true).unwrap();
    assert_eq!(left.source, right.source);
    assert_eq!(left.parameters, vec![0]);
    assert!(parse("(program (return (get $unknown)))", true).is_err());
}
