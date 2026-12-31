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
