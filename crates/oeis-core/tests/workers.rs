use oeis_core::workers::{
    scheduler::Scheduler,
    transport::{frame, Decoder},
};

#[test]
fn direct_priority_fairness_requeue_and_fast_refill() {
    let mut s = Scheduler::default();
    for i in 0..19 {
        s.submit("admit", i);
    }
    for i in 20..28 {
        s.submit("cross_admit", i);
    }
    s.submit("stateful", 29);
    s.submit("solver", 30);
    for (id, lane) in ["check", "check", "solver"].iter().enumerate() {
        assert_eq!(s.open(id as u64, lane.to_string()), id);
    }
    assert!(s.select(Some("fast")).is_empty());
    assert_eq!(s.next_stage("check"), Some("admit"));
    assert_eq!(s.next_stage("solver"), Some("stateful"));
    assert_eq!(s.next_stage("fast"), None);
    let batch = s.select(None);
    assert_eq!(batch[0].2, (0..8).collect::<Vec<_>>());
    assert_eq!(batch[1].2, [20]);
    assert_eq!(batch[2].2, [29]);
    assert_eq!(s.select(Some("check")), batch[..2]);
    assert_eq!(s.depth("admit"), 19);
    for (slot, stage, keys) in batch {
        let id = slot as u64;
        assert_eq!(
            s.next_stage(if slot == 2 { "solver" } else { "check" }),
            Some(stage.as_str())
        );
        s.assign(slot, id, stage, keys).unwrap();
    }
    assert!(s.select(None).is_empty());
    assert_eq!(s.next_stage("check"), Some("admit"));
    assert_eq!(s.next_stage("solver"), Some("solver"));
    assert_eq!(s.complete(0, 0), Some(0));
    s.retire(0, 0).unwrap();
    assert_eq!(s.snapshot("admit"), (1..19).collect::<Vec<_>>());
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
