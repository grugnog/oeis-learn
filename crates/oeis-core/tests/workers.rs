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
    let lanes = ["check", "check", "solver"].map(String::from);
    assert!(s.dispatch(&lanes, &[false; 3], true).is_empty());
    let batch = s.dispatch(&lanes, &[false; 3], false);
    assert_eq!(batch[0].2, (0..8).collect::<Vec<_>>());
    assert_eq!(batch[1].2, [20]);
    assert_eq!(batch[2].2, [29]);
    s.requeue("admit", vec![1, 2, 3]);
    assert_eq!(&s.snapshot("admit")[..4], &[1, 2, 3, 8]);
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
