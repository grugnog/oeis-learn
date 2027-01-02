use oeis_core::discovery::session::{segments, Writer};

#[test]
fn restart_reuses_saved_ticks_but_never_a_live_incarnation() {
    let path = std::env::temp_dir().join(format!("oeis-writer-{:032x}", rand::random::<u128>()));
    std::fs::create_dir(&path).unwrap();
    let mut first = Writer::open(&path).unwrap();
    assert_eq!(
        Writer::open(&path).err().unwrap().kind(),
        std::io::ErrorKind::WouldBlock
    );
    assert_eq!(first.next_event().unwrap(), 1);
    let id = first.incarnation;
    first.close();
    assert!(first.next_event().is_err());
    let mut second = Writer::open(&path).unwrap();
    assert_ne!(second.incarnation, id);
    assert_eq!(second.next_event().unwrap(), 1);
    drop(second);
    std::fs::remove_file(path.join("publisher.lock")).unwrap();
    std::fs::remove_file(path.join("publisher.guard")).unwrap();
    std::fs::remove_dir(path).unwrap();
}

#[test]
fn success_groups_do_not_cross_decisions() {
    let ordered = [false, true, true, false, false, true];
    assert_eq!(
        segments(&ordered, false),
        vec![
            (false, 0, 1, false),
            (true, 1, 3, false),
            (false, 3, 5, false),
            (true, 5, 6, false)
        ]
    );
    assert_eq!(segments(&[true; 4], true), vec![(true, 0, 4, true)]);
    assert_eq!(segments(&[true; 4], false), vec![(true, 0, 4, false)]);
    assert_eq!(segments(&ordered, true), segments(&ordered, false));
    assert!(segments(&[], true).is_empty());
}

#[test]
fn priority_tracks_the_best_independent_compatible_contributor() {
    use oeis_core::discovery::schedule::{priority, History};
    use rusqlite::{params, Connection};
    let db = Connection::open_in_memory().unwrap();
    db.execute_batch(r#"
        CREATE TABLE fitted_evaluations(id TEXT PRIMARY KEY, binding TEXT, revision TEXT, policy TEXT,
            structure TEXT, assignment TEXT, rules TEXT);
        CREATE TABLE recipient_verdicts(id TEXT PRIMARY KEY,entry TEXT,evaluation TEXT,result TEXT);
        CREATE TABLE current_examples(entry TEXT,structure TEXT,verdict TEXT);
        CREATE TABLE recipient_sources(entry TEXT PRIMARY KEY,source TEXT);
        CREATE TABLE discovery_epoch(generation INTEGER);
        INSERT INTO discovery_epoch VALUES(8);
        CREATE TABLE membership_events(verdict TEXT,kind TEXT);
        CREATE TABLE verdict_conflicts(verdict TEXT);
        INSERT INTO fitted_evaluations VALUES('mine','binding','v','["pin","fit",[],"split"]','s','[1]','[]');
    "#).unwrap();
    let at = |entry, depth, extent| priority(&db, "mine", entry, depth, extent).unwrap();
    assert_eq!(at("never", 0, None).prior, History::Absent);
    // Aliases, conflicting stamps, changed projection, withdrawal and a
    // quarantined claim cannot contribute, even with a longer match.
    let observations = [
        ("mine", "binding", "v", "pin", "src", 99, true),
        ("alias", "binding", "v", "pin", "src", 98, true),
        ("old", "d", "old", "pin", "src", 97, true),
        ("other", "e", "v", "other", "src", 96, true),
        ("moved", "f", "v", "pin", "old", 95, true),
        ("conflict", "g", "v", "pin", "src", 94, false),
        ("long", "h", "v", "pin", "src", 78, true),
        ("short", "i", "v", "pin", "src", 27, true),
        ("zero", "j", "v", "pin", "src", 0, true),
    ];
    db.execute("INSERT INTO verdict_conflicts VALUES('conflict')", [])
        .unwrap();
    db.execute("INSERT INTO recipient_sources VALUES('entry','src')", [])
        .unwrap();
    for (name, binding, revision, snapshot, source, depth, _) in observations {
        let policy = format!(r#"["{snapshot}","fit",[],"split"]"#);
        db.execute(
            "INSERT OR IGNORE INTO fitted_evaluations VALUES(?,?,?,?,'s','[2]','[]')",
            params![name, binding, revision, policy],
        )
        .unwrap();
        let result = format!(
            r#"{{"source_id":"{source}","matched":{depth},"coverage":{{"count":100,"verified_end":true}}}}"#
        );
        db.execute(
            "INSERT INTO recipient_verdicts VALUES(?1,'entry',?1,?2)",
            params![name, result],
        )
        .unwrap();
    }
    let mut removed = Vec::new();
    let mut ranks = Vec::new();
    while let Some((name, _, _, _, _, depth, _)) = observations
        .iter()
        .filter(|o| {
            o.1 != "binding"
                && o.2 == "v"
                && o.3 == "pin"
                && o.4 == "src"
                && o.6
                && !removed.contains(&o.0)
        })
        .max_by_key(|o| o.5)
    {
        let priority = at("entry", 12, Some(100));
        assert_eq!(
            priority.prior,
            History::Known {
                matched: *depth,
                extent: Some(100),
                contributor: (*name).to_owned()
            }
        );
        ranks.push(priority.rank());
        db.execute(
            "INSERT INTO membership_events VALUES(?,'withdrawal')",
            [name],
        )
        .unwrap();
        removed.push(*name);
    }
    assert_eq!(ranks.len(), 3);
    assert!(ranks.windows(2).all(|p| p[0] > p[1]));
    assert_eq!(at("entry", 0, None).prior, History::Unknown);
    let weak = at("never", 1, None);
    assert!(at("never", 90, Some(100)).rank() < weak.rank());
    assert!(at("never", 90, Some(100)).rank() < at("never", 90, None).rank());
    db.execute(
        "INSERT INTO current_examples VALUES('never','s','long')",
        [],
    )
    .unwrap();
    assert!(at("never", 1, None).improvement);
    db.execute(
        "UPDATE fitted_evaluations SET assignment='[0]' WHERE id='long'",
        [],
    )
    .unwrap();
    assert!(!at("never", 1, None).improvement);
    assert!(at("never", 1, None).rank() > weak.rank());
}
