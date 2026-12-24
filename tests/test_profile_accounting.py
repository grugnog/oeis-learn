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


def test_latency_resolution_and_coverage(profile_cli):
    import json
    from types import SimpleNamespace
    from oeis_learn.handoffs import Handoffs

    pool = SimpleNamespace(slots=[], queue_depths=dict)
    handoffs = Handoffs(detailed=True)

    def snapshot():
        return json.loads(json.dumps(handoffs.snapshot(pool)))

    for _ in range(20):
        handoffs.observe("admit", "wait_ns", 100_000_000)
    left = snapshot()
    for stage, ns in [("admit", 26_140_000), ("cross_admit", 26_860_000)]:
        handoffs.observe(stage, "wait_ns", ns)
        handoffs.observe(stage, "queue_ns", 1)
    handoffs.observe("solver", "replacement_ns", 0)
    handoffs.observe("solver", "replacement_ns", 7_000_000_000)
    handoffs.observe("check", "delivery_ns", -2)
    right = snapshot()
    assert right["counts"]["invalid_intervals"] == 1
    delays = profile_cli.report.delays(left, right)
    assert delays["admit.wait_ns"]["n"] == 1
    assert delays["admit.wait_ns"]["p95"][0] <= 26_140_000 <= delays["admit.wait_ns"]["p95"][1]
    assert delays["admit.wait_ns"]["p95"][1] < delays["cross_admit.wait_ns"]["p95"][0]
    assert delays["cross_admit.queue_ns"]["p50"] == [1, 1]
    lo, hi = delays["solver.replacement_ns"]["p99"]
    assert lo <= 7_000_000_000 <= hi and hi / lo < 1.04
    with pytest.raises(ValueError):
        profile_cli.report.delays(right, left)
    assert "latency_bits" not in Handoffs().snapshot(pool)


def test_native_work_is_attributed_once(profile_cli):
    symbols = {"workers::supervisor::reactor": "supervision",
               "_RNvNtNtCsabc_9oeis_core7workers10supervisor4read": "supervision",
               "_RNvNtNtCsabc_9oeis_core7workers9scheduler6select": "scheduling",
               "_RNvNtCsabc_9oeis_core16shared_execution4read": "shared_execution",
               "_RNvNtCsabc_9oeis_core14retained_loops7capture": "retained",
               "<oeis_core::runtime::Prepared>::run_input": "execution",
               "workers::scheduler::select": "scheduling",
               "shared_execution::Stream::read": "shared_execution",
               "sqlite3_step": "sqlite",
               "oeis_core::retained_loops::LoopPool": "retained",
               "oeis_core::retained::ParentPool": "retained",
               "wasmtime::runtime::instance::Instance": "execution",
               "oeis_core::qualification": "qualification",
               "unknown+0x12": "unresolved"}
    report = profile_cli.report.native_sites(
        [f" 11/13 100 7f000abc {symbol} (/lib/module.so)" for symbol in symbols], {"11": "coordinator"})
    from collections import Counter
    assert report["by_role_ns"]["coordinator"] == {
        k: v * 100 for k, v in Counter(symbols.values()).items()}
    assert report["sampled_ns"] == len(symbols) * 100


def test_verification_window_signed_changes_gauges_and_unavailable_counters(profile_cli):
    from fixtures.profile import published

    a, b = published(), published(15, 3)
    a["possible_extensions"], b["possible_extensions"] = 2, 1
    a["verification"].update(extension_calls=1, extension_failures=0, extension_reused=0)
    b["verification"].update(extension_calls=4, extension_failures=1, extension_reused=3)
    report = profile_cli.report
    w = report.training([a, b])
    q = w["verification"]
    assert q["net"] == -2 and q["changes"]["20-99"] == -4
    assert q["counters"]["guest_calls"] == 6 and q["counters"]["pairs"] == 16
    assert q["counters"]["extension_calls"] == 3
    assert q["counters"]["extension_failures"] == 1 and q["counters"]["extension_reused"] == 3
    assert q["gauges"]["possible_extensions"] == [2, 1]
    assert q["counters"]["tier_64000000"] == 2 and q["counters"]["stop_mismatch"] == 2
    assert q["gauges"]["pending"] == [9, 7] and "pending" not in q["counters"]
    assert q["details"]["check.worker_ns"]["total"] == 16
    assert q["details"]["rare.reply_bytes"]["count"] == 2
    assert "private.raw" not in q["details"]
    assert "stop_private" not in q["counters"]
    del b["evaluation_profile"]
    missing = report.training([a, b])["verification"]
    assert missing["details"] is None and "sparse" not in missing["counters"]


def test_profile_detects_stale_epoch_resets_and_invalid_histograms(profile_cli):
    from fixtures.profile import published

    a, b = published(), published(15, 3)
    r = profile_cli.report
    for invalid in (dict(b, policy_epoch=9), dict(b, catalog_snapshot="b"*64),
                    dict(b, membership_generation=0), dict(b, verification=dict(b["verification"], fuel=0))):
        assert len(r.segment([a, invalid])) == 2
    b["evaluation_profile"]["check.worker_ns"]["count"] += 1
    with pytest.raises(ValueError, match="histogram"):
        r.training([a, b])
