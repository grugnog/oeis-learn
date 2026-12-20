import pytest


def test_window_and_metrics(profile_cli):
    r = profile_cli.report
    assert r.clip((-1, 10), (0, 5)) == (0, 5)
    assert r.clip((0, 5), (5, 10)) is None
    assert r.clock_fit([(100, 0, 2), (110, 10, 12), (120, 20, 22)])["offset_ns"] == -99
    with pytest.raises(ValueError):
        r.clock_fit([(100, 0, 1), (110, 100, 101), (120, 20, 21)])
    assert r.ratio(0, 2, "jobs/s")["value"] == 0
    assert r.ratio(1, 0, "jobs/s")["reason"]
    with pytest.raises(ValueError):
        r.histogram_delta([1, 0], [0, 1])
    d = r.histogram_delta([2, 1, 0], [52, 49, 2], censored=1)
    assert d["n"] == 100 and d["p50_ns"] == [0, 1] and d["p95_ns"] == [2, 2]
    assert d["p99_ns"] == [3, None] and d["censored"] == 1


def test_flows_and_active_denominator(profile_cli):
    from fixtures.profile import replies
    from collections import Counter
    flow = Counter()
    for lane, _, status in replies():
        flow[lane+".entered"] += 1
        flow[lane+".exited"] += 1
        flow[lane+"."+status] += 1
    left = dict(pending_by_stage={"solver": 1}, profile_flow={}, proposal_sources={"model":{"submitted": 101}})
    right = dict(left, profile_flow=dict(flow), proposal_sources={"model":{"submitted": 1001},
                                                                "independent":{"submitted": 100}})
    got = profile_cli.report.work_balance(left, right)
    assert got["stages"]["solver"]["residual"] == 0
    assert got["stages"]["solver"]["entered"] == 2
    assert got["submitted"] == {"model": 900, "independent": 100}
    from oeis_learn.discovery_windows import benchmark_window
    def row(n, active, saves):
        events = dict(first_ids=1, first_by_band={"20-99":1}, first_by_source={"model":1},
                      first_by_route={"original":1})
        return dict(run_id="same", save_generation=2, proposal_sources={"model":{"submitted":n}},
                    training_metrics={"optimizer_steps":n}, decoded_tokens=n, elapsed_seconds=active,
                    discovery_clock=dict(active_seconds=active, save_stalls=saves, scope="active", from_generation=1),
                    discovery_events=events, worker_failures=0, proposal_deferral_seconds=0)
    a, b = row(20, 70, 0), row(1020, 170, 10)
    result = benchmark_window(a, b)
    assert result["proposals_per_second"] == 10 and result["first_ids"] == 0
    assert benchmark_window(a, a)["per_million"] is None
    for invalid in [dict(b, run_id="different"), dict(b, decoded_tokens=0)]:
        with pytest.raises(ValueError):
            benchmark_window(a, invalid)
        assert profile_cli.report.segment([a, invalid, invalid]) == [[a], [invalid, invalid]]

def test_known_handoff_bounds_and_service(profile_cli):
    r = profile_cli.report
    left = dict(histograms={"fast.batch_items":{"1":8}, "fast.reply_send_ns":{"4":1}})
    right = dict(histograms={"fast.batch_items":{"1":8,"3":4}, "fast.reply_send_ns":{"4":1,"7":12}})
    result = r.delays(left, right)
    assert result["fast.reply_send_ns"]["p95"] == [64, 127]
    assert result["fast.batch_items"]["p99"] == [3, 3]
    a = dict(pending_by_stage={"fast":2}, profile_flow={}, proposal_sources={})
    b = dict(a, pending_by_stage={"fast":1}, profile_flow={"fast.entered":1, "fast.exited":2,
             "fast.attempts":3, "fast.service_ns":900, "fast.completed":1, "fast.timeout":1})
    fast = r.work_balance(a, b)["stages"]["fast"]
    assert fast["residual"] == 0 and fast["ns_per_completion"] == 900


def test_trial_allocation_and_region_are_controls():
    from assessment.trial_replay import matched
    a = dict(requested="auto", split=[2,12,12], region=[610,14000], elapsed=10, wait=6, service=40)
    assert matched(a, dict(a, service=20, wait=4))
    assert not matched(a, dict(a, split=[2,12,14]))
    assert not matched(a, dict(a, region=[611,14000]))
    assert not matched(a, dict(a, split=None))
