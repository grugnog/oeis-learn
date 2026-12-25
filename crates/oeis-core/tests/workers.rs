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
