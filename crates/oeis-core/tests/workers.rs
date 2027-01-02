use oeis_core::workers::{
    scheduler::Scheduler,
    transport::{frame, Decoder},
};

#[test]
fn evaluation_batches_requeue_only_unconsumed_handles() {
    let mut s = Scheduler::default();
    for i in 0..19 {
        s.submit("evaluation", i);
    }
    s.submit("solver", 30);
    for (id, lane) in ["check", "check", "solver"].iter().enumerate() {
        assert_eq!(s.open(id as u64, lane.to_string()), id);
    }
    assert!(s.select(Some("fast")).is_empty());
    assert_eq!(s.next_stage("check"), Some("evaluation"));
    assert_eq!(s.next_stage("solver"), Some("solver"));
    assert_eq!(s.next_stage("fast"), None);
    let batch = s.select(None);
    assert_eq!(batch[0].2, (0..8).collect::<Vec<_>>());
    assert_eq!(batch[1].2, (8..16).collect::<Vec<_>>());
    assert_eq!(batch[2].2, [30]);
    assert_eq!(s.select(Some("check")), batch[..2]);
    assert_eq!(s.depth("evaluation"), 19);
    assert!(s.assign(2, 2, "evaluation".into(), vec![0]).is_none());
    for (slot, stage, keys) in batch {
        s.assign(slot, slot as u64, stage, keys).unwrap();
    }
    assert!(s.select(None).is_empty());
    assert_eq!(s.next_stage("check"), Some("evaluation"));
    assert_eq!(s.next_stage("solver"), None);
    assert_eq!(s.complete(0, 0), Some(0));
    s.retire(0, 0).unwrap();
    assert_eq!(
        s.snapshot("evaluation"),
        (1..8).chain(16..19).collect::<Vec<_>>()
    );
    assert_eq!(
        s.active(1, 1).unwrap().iter().copied().collect::<Vec<_>>(),
        (8..16).collect::<Vec<_>>()
    );
}

#[test]
fn bounded_incremental_frames() {
    let data = frame(1, 9, 42, b"reply");
    for split in 0..data.len() {
        let mut d = Decoder::default();
        d.feed(&data[..split]);
        assert!(d.next(9).unwrap().is_none());
        d.feed(&data[split..]);
        d.feed(&data);
        for _ in 0..2 {
            assert_eq!(d.next(9).unwrap().unwrap(), (1, 42, b"reply".to_vec()));
        }
    }
    for pos in [0, 1, 9, 18] {
        let mut bad = data.clone();
        bad[pos] = 255;
        let mut d = Decoder::default();
        d.feed(&bad);
        assert!(d.next(9).is_err());
    }
}

#[test]
fn idle_moves_acknowledge_only_the_current_owner_and_preserve_batch_tails() {
    let mut s = Scheduler::default();
    let i = s.open(11, "solver".into());
    s.open(12, "solver".into());
    s.open(13, "check".into());
    s.open(14, "fast".into());
    assert!(!s.reassign(3, 14, "fast", "check"));
    assert!(!s.reassign(2, 13, "check", "solver"));
    assert!(s.submit("solver", 1));
    assert!(!s.reassign(i, 11, "solver", "check")); // pending work
    s.assign(i, 11, "solver".into(), vec![1]).unwrap();
    assert!(!s.reassign(i, 11, "solver", "check")); // uncollected
    assert_eq!(s.complete(i, 11), Some(1));
    assert!(s.reassign(i, 11, "solver", "check"));
    assert!(!s.reassign(i, 11, "solver", "check")); // duplicate
    assert_eq!(s.complete(i, 11), None);
    s.submit("solver", 2);
    assert!(s.assign(i, 11, "solver".into(), vec![2]).is_none());
    for key in 3..=5 {
        s.submit("evaluation", key);
    }
    s.assign(i, 11, "evaluation".into(), vec![3, 4, 5]).unwrap();
    assert_eq!(s.complete(i, 11), Some(3));
    s.retire(i, 11).unwrap();
    assert_eq!(s.snapshot("evaluation"), [4, 5]);
    assert_eq!(s.open(15, "check".into()), i);
    assert!(!s.reassign(i, 11, "check", "solver"));
    s.assign(i, 15, "evaluation".into(), vec![4, 5]).unwrap();
    assert_eq!(s.complete(i, 11), None);
    assert_eq!(s.complete(i, 15), Some(4));
    assert!(!s.reassign(i, 15, "check", "solver"));
    assert_eq!(s.complete(i, 15), Some(5));
    assert!(s.reassign(i, 15, "check", "solver"));
    s.assign(i, 15, "solver".into(), vec![2]).unwrap();
    assert_eq!(s.complete(i, 15), Some(2));
    assert!(s
        .pending(vec!["solver".into(), "evaluation".into()])
        .is_empty());
}
