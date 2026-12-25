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
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect();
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

#[test]
fn visible_split_is_independent_of_hidden_values() {
    use sha2::{Digest, Sha256};

    let root = std::env::temp_dir().join(format!("oeis-split-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("snapshot.json"), r#"{"commit":"test"}"#).unwrap();
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute_batch("CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);CREATE TABLE processed(aid TEXT PRIMARY KEY,result);").unwrap();
    for (aid, count, changed) in [
        ("A000001", 12, false),
        ("A000002", 130, false),
        ("A000003", 130, true),
    ] {
        let start = -5;
        let indices: Vec<_> = (0..count)
            .map(|i| (start + i + i32::from(i >= 2)).to_string())
            .collect();
        let values: Vec<_> = (0..count)
            .map(|i| {
                if changed && i == 20 {
                    "999".into()
                } else {
                    i.to_string()
                }
            })
            .collect();
        let raw: String = indices
            .iter()
            .zip(&values)
            .map(|(i, v)| format!("{i} {v}\n"))
            .collect();
        let oid: String = Sha256::digest(raw.as_bytes())
            .iter()
            .map(|b| format!("{b:02x}"))
            .collect();
        let payload = json!({"aid":aid,"status":"PROCESSED","reasons":["table"],"indices":indices,
            "values":values,"available_terms":count,"raw_path":aid,"bfile":{"oid":oid},
            "projections":{"terms":{"sha256":format!("sha256:{oid}")}}});
        db.execute(
            "INSERT INTO entries VALUES (?,NULL,?,'[]',NULL)",
            params![aid, json!({"offset":start}).to_string()],
        )
        .unwrap();
        db.execute(
            "INSERT INTO processed VALUES (?,?)",
            params![aid, payload.to_string()],
        )
        .unwrap();
        fs::write(root.join(aid), raw).unwrap();
    }
    let catalog = Catalog::open(&root).unwrap();
    let rows = catalog.page("", 3).unwrap();
    let prompts: Vec<_> = rows
        .iter()
        .map(|row| &row.prompt.as_ref().unwrap().terms)
        .collect();
    assert_eq!(prompts[0].len(), 6);
    assert_eq!(prompts[1].len(), 20);
    assert_eq!(
        prompts[0][..3],
        [
            ("-5".into(), "0".into()),
            ("-4".into(), "1".into()),
            ("-2".into(), "2".into())
        ]
    );
    assert_eq!(prompts[1], prompts[2]);
    fs::remove_dir_all(root).unwrap();
}

fn digest_bytes(raw: &str) -> String {
    use sha2::{Digest, Sha256};
    Sha256::digest(raw.as_bytes())
        .iter()
        .map(|b| format!("{b:02x}"))
        .collect()
}

/// Each object, including malformed ones, gets an independent inventory receipt.
fn originals(name: &str, fixtures: &[(&str, usize, &str)]) -> (std::path::PathBuf, Catalog) {
    let root = std::env::temp_dir().join(format!("oeis-{name}-{}", std::process::id()));
    fs::create_dir(&root).unwrap();
    fs::write(root.join("snapshot.json"), r#"{"commit":"snapshot"}"#).unwrap();
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute_batch(
        "CREATE TABLE entries(aid TEXT PRIMARY KEY, entry_oid, metadata, main_terms, error);
         CREATE TABLE processed(aid TEXT PRIMARY KEY,result);
         CREATE TABLE objects(path TEXT PRIMARY KEY,oid,storage,error);",
    )
    .unwrap();
    for (n, &(raw, count, status)) in fixtures.iter().enumerate() {
        let aid = format!("A{n:06}");
        let digest = digest_bytes(raw);
        let mut p = json!({"aid":aid,"entry_oid":"blob","status":"PROCESSED","reasons":["table"],
            "indices":["-2","1"],"values":["4","1"],"available_terms":count,"raw_path":aid,
            "bfile":{"oid":digest,"storage":"git"}});
        let main = if status == "main" || status == "unconfirmed" {
            p["raw_path"] = json!(null);
            p["bfile"] = json!(null);
            p["reasons"] = json!(["no_bfile_main_terms_only"]);
            r#"["4","1","0","1"]"#
        } else if status == "main conflict" {
            r#"["4","1","0","999"]"#
        } else {
            "[]"
        };
        if status != "main" {
            db.execute(
                "INSERT INTO objects VALUES (?,?, 'git', NULL)",
                params![format!("files/A000/b{n:06}.txt"), digest],
            )
            .unwrap();
        }
        if status != "missing" {
            fs::write(root.join(&aid), raw).unwrap();
        }
        db.execute(
            "INSERT INTO entries VALUES (?, 'blob', ?, ?, NULL)",
            params![aid, r#"{"offset":-2}"#, main],
        )
        .unwrap();
        db.execute(
            "INSERT INTO processed VALUES (?, ?)",
            params![aid, p.to_string()],
        )
        .unwrap();
    }
    let catalog = Catalog::open(&root).unwrap();
    (root, catalog)
}

#[test]
fn full_original_binds_signed_ordinals_and_authenticated_seek_ranges() {
    let mut raw = "# notes\n-11 121\r\n -2 +04 # visible\n1 1\n".to_string();
    let mut canonical = "-11 121\n-2 4\n1 1\n".to_string();
    for i in 2..11400_i64 {
        let pair = format!("{} {}\n", 3 * i, i * i);
        raw.push_str(&pair);
        canonical.push_str(&pair);
    }
    raw.push_str("# final\n140000000000000000003 -0000000000000000007");
    canonical.push_str("140000000000000000003 -7\n");
    let (root, catalog) = originals("ordered", &[(&raw, 11402, "ok")]);
    let p = catalog.page("", 1).unwrap().pop().unwrap().prompt.unwrap();
    let mut source = catalog.published_source(&p.entry, &p.terms).unwrap();
    let receipt = source.receipt();
    assert_eq!(receipt.entry, p.entry);
    assert_eq!(receipt.revision, "snapshot");
    assert_eq!(
        (receipt.prompt_start, receipt.visible_count, receipt.count),
        (1, 20, 11402)
    );
    assert!(receipt.verified_end);
    assert_eq!(receipt.source_id, format!("sha256:{}", digest_bytes(&raw)));
    assert_eq!(
        receipt.pair_digest,
        format!("sha256:{}", digest_bytes(&canonical))
    );
    let ranges = source.chunk_ranges();
    assert!(ranges.len() > 2);
    assert_eq!(ranges[0].start, 0);
    assert_eq!(ranges.last().unwrap().end, receipt.count);
    assert_eq!(ranges.last().unwrap().commitment, receipt.chain);
    for pair in ranges.windows(2) {
        assert_eq!(pair[0].end, pair[1].start);
        assert_eq!(pair[0].offset + pair[0].bytes, pair[1].offset);
        assert_eq!(pair[0].commitment, pair[1].previous);
    }
    let mut forged = ranges[1].clone();
    forged.offset += 1;
    assert!(source.read_chunk(&forged).is_err());
    let mut wrong_predecessor = ranges[1].clone();
    wrong_predecessor.previous = ranges[0].previous.clone();
    assert!(source.read_chunk(&wrong_predecessor).is_err());
    let mut missing = ranges[1].clone();
    missing.start += 1;
    assert!(source.read_chunk(&missing).is_err());
    assert_eq!(
        source.pair(11401).unwrap(),
        ("140000000000000000003".into(), "-7".into())
    );
    assert_eq!(source.pair(0).unwrap(), ("-11".into(), "121".into()));
    assert_eq!(source.pair(2).unwrap(), ("1".into(), "1".into()));
    assert!(source.pair(11402).is_err());
    assert!(catalog
        .published_source(&p.entry, &p.terms[1..].to_vec())
        .is_err());
    // A new reader can rebuild the same authenticated directory. The
    // object record is authoritative even when the file stamp is warm.
    let readers: Vec<_> = (0..3)
        .map(|_| {
            let root = root.clone();
            let p = p.clone();
            std::thread::spawn(move || {
                let other = Catalog::open(&root).unwrap();
                let mut instance = other.published_source(&p.entry, &p.terms).unwrap();
                instance.pair(11401).unwrap()
            })
        })
        .collect();
    for reader in readers {
        assert_eq!(reader.join().unwrap(), source.pair(11401).unwrap());
    }
    let db = Connection::open(root.join("inventory.sqlite")).unwrap();
    db.execute("UPDATE objects SET error='absent'", []).unwrap();
    assert!(catalog.published_source(&p.entry, &p.terms).is_err());
    db.execute("UPDATE objects SET error=NULL", []).unwrap();
    fs::write(root.join(&p.entry), &raw[..10]).unwrap();
    assert!(source.pair(8000).is_err());
    assert!(catalog.published_source(&p.entry, &p.terms).is_err());
    fs::remove_dir_all(root).unwrap();
}

#[test]
fn never_promote_malformed_or_missing_b_files_to_partial_or_main_only_ends() {
    let good = "-2 4\n1 1\n7 49\n12 144\n";
    let fixtures = [
        ("-2 4\n1 1\n7 49\n7 49\n", 4, "duplicate"),
        ("-2 4\n1 1\n7 49\n7 99\n", 4, "conflict"),
        ("-2 4\n1 1\n7 49\n4 16\n", 4, "unordered"),
        ("-2 4\n1 1\n7 49\n12\n", 4, "partial"),
        ("-2 4\n1 1\n7 49\n12 ?\n", 4, "malformed"),
        ("-2 4\n1 1\n7 49\n12 144 x\n", 4, "extra"),
        ("-2 4\n1 99\n7 49\n12 144\n", 4, "projection"),
        ("-2 4\n0 0\n7 49\n12 144\n", 4, "absent"),
        (good, 5, "truncated"),
        (good, 4, "main conflict"),
        ("", 4, "unconfirmed"),
        (good, 4, "missing"),
        ("", 4, "main"),
    ];
    let (root, catalog) = originals("integrity", &fixtures);
    let terms = vec![("-2".into(), "4".into()), ("1".into(), "1".into())];
    for (n, (_, _, label)) in fixtures.iter().enumerate().take(fixtures.len() - 1) {
        let (reason, _) = catalog
            .published_source(&format!("A{n:06}"), &terms)
            .err()
            .expect(label);
        assert_eq!(
            reason,
            if *label == "missing" {
                "source_unavailable"
            } else {
                "source_conflict"
            },
            "{label}"
        );
    }
    let main = catalog
        .page("A000011", 1)
        .unwrap()
        .pop()
        .unwrap()
        .prompt
        .unwrap();
    let source = catalog.published_source(&main.entry, &main.terms).unwrap();
    assert_eq!(source.receipt().count, 4);
    assert!(!source.receipt().verified_end);
    fs::remove_dir_all(root).unwrap();
}
