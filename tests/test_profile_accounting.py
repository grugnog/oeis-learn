import pytest

from fixtures.drivers import advance_check, drain_checks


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
        handoffs.observe("fast", "wait_ns", 100_000_000)
    left = snapshot()
    for stage, ns in [("fast", 26_140_000), ("evaluation", 26_860_000)]:
        handoffs.observe(stage, "wait_ns", ns)
        handoffs.observe(stage, "queue_ns", 1)
    handoffs.observe("solver", "replacement_ns", 0)
    handoffs.observe("solver", "replacement_ns", 7_000_000_000)
    handoffs.observe("check", "delivery_ns", -2)
    right = snapshot()
    assert right["counts"]["invalid_intervals"] == 1
    delays = profile_cli.report.delays(left, right)
    assert delays["fast.wait_ns"]["n"] == 1
    assert delays["fast.wait_ns"]["p95"][0] <= 26_140_000 <= delays["fast.wait_ns"]["p95"][1]
    assert delays["fast.wait_ns"]["p95"][1] < delays["evaluation.wait_ns"]["p95"][0]
    assert delays["evaluation.queue_ns"]["p50"] == [1, 1]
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
    a["verification"].update(extension_calls=1, extension_failures=0, extension_reused=0,
                             pending_fuel_exhausted=2, used_entries=1)
    b["verification"].update(extension_calls=4, extension_failures=1, extension_reused=3,
                             pending_fuel_exhausted=0, used_entries=3)
    for snapshot, pages in [(a, 2), (b, 5)]:
        snapshot["verification"].update(recipient_pages=pages, recipient_page_bytes=pages * 100,
                                        recipient_opens=pages * 5, pending_visible=pages, execution_bytes=pages * 60)
        snapshot["verification"].update(sql_claim_batches=pages, sql_claim_items=pages * 2,
                                        sql_claim_ns=pages * 3000, sql_claim_commit_ns=pages * 250,
                                        execution_overage_bytes=pages * 10, execution_owners=pages * 2,
                                        pending_execution_full=0, reclaim_passes=pages, live_spills=pages,
                                        resident_hits=pages, page_decodes=pages, page_write_bytes=pages * 400,
                                        comparison_guest_calls=pages, comparison_fuel=pages * 3)
        snapshot["evaluation_profile"]["check.recipient_pages"] = snapshot["evaluation_profile"]["check.worker_ns"]
    b["verification"]["rewrite.training.selection_inconclusive"] = 4
    report = profile_cli.report
    w = report.training([a, b])
    q = w["verification"]
    assert q["net"] == -2 and q["changes"]["20-99"] == -4
    assert q["counters"]["guest_calls"] == 6 and q["counters"]["pairs"] == 16
    assert q["counters"]["extension_calls"] == 3
    assert q["counters"]["extension_failures"] == 1 and q["counters"]["extension_reused"] == 3
    assert q["gauges"]["possible_extensions"] == [2, 1]
    assert q["gauges"]["pending_fuel_exhausted"] == [2, 0]
    assert q["counters"]["used_entries"] == 2
    assert q["counters"]["rewrite.training.selection_inconclusive"] == 4
    assert q["counters"]["tier_64000000"] == 2 and q["counters"]["stop_mismatch"] == 2
    assert q["gauges"]["pending"] == [9, 7] and "pending" not in q["counters"]
    assert q["details"]["check.worker_ns"]["total"] == 16
    assert q["details"]["check.recipient_pages"]["total"] == 16
    assert q["counters"]["recipient_page_bytes"] == 300 and q["counters"]["recipient_opens"] == 15
    assert q["counters"]["sql_claim_commit_ns"] == 750 and q["counters"]["sql_claim_items"] == 6
    assert q["counters"]["resident_hits"] == q["counters"]["comparison_guest_calls"] == 3
    assert q["counters"]["live_spills"] == 3 and q["counters"]["page_write_bytes"] == 1200
    assert q["gauges"]["execution_overage_bytes"] == [20, 50]
    assert q["gauges"]["pending_execution_full"] == [0, 0]
    assert q["gauges"]["pending_visible"] == [2, 5] and q["gauges"]["execution_bytes"] == [120, 300]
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


def test_portable_current_allocation_and_sparse_rates(profile_cli):
    import json
    from fixtures.profile import published

    left, right = published(), published(15, 3)
    counters = dict(fast_calls=10, solver_calls=4, fitted=5, fit_failures=1, timeouts=2, solver_deferrals=3,
                    subset_retries=2, chain_unchanged=4, chain_duplicate=3, chain_invalid=2)
    right["allocation"]["counts"].update(counters, private_settings=55)
    right["verification"]["sparse"] = 3
    left["verification"]["sparse"] = 1
    right["tested_signatures"].update({"recipient.hot_hits": 8, "recipient.misses": 5})
    right["profile_flow"].update({"evaluation.entered": 8, "evaluation.completed": 7})
    left["pending_by_stage"]["evaluation"], right["pending_by_stage"]["evaluation"] = 0, 1
    window = profile_cli.report.training([left, right])
    import profile_review as review
    portable = json.loads(json.dumps(review.window_record("current", window)))
    verification = portable["verification"]
    assert verification["discovery"]["counts"] == dict(counters, fit_attempts=8)
    assert review.workload.verification_summary(verification, 5)["rates"]["sparse_per_check"] == 0.5
    assert portable["tested_signatures"]["recipient.hot_hits"] == 8
    assert portable["flow"]["evaluation.completed"] == 7


def test_universal_solver_profile_tracks_direct_and_cross_publications(catalog, tmp_path):
    from oeis_learn import attribution
    from fixtures.drivers import FittedReplay

    root = catalog({f"A{n:06}": [(i, i) for i in range(24 if n == 1 else 135)] for n in (1, 2)})
    with FittedReplay(root, tmp_path / "profile", slice_limit=7) as run:
        profile = run.solver_profile = attribution.SolverProfile()
        profile.complete(17, 1_000_000, "fitted")
        assert dict(run.stats())["sparse"] == 0
        run.enqueue([dict(run="p", cursor=17, entry="A000001", origin=attribution.origin("model"),
                          model_version=0, solver="solver", policy="fit", rng_ref="p/17",
                          structure="(program (return $index))", assignment=[])],
                    probes=[("A000002", 123)])
        while not run.stats()["checked"]:
            assert advance_check(run)
        assert 17 in profile.pending
        drain_checks(run)
        assert not profile.pending and run.stats()["sparse"] == 1
        _, _, counts = profile.report()["rows"][0]
        assert counts["full_visible"] == 1
        for stage in ("admit", "cross_admit"):
            assert counts[stage + ".published"] == counts[stage + ".eligible"] == counts[stage + ".first"] == 1
        for cursor in range(100):
            profile.complete(cursor, 1, "fitted")
        assert len(profile.pending) == 100
        profile.limit = 100
        profile.complete(200, 1, "fitted")
        assert len(profile.pending) == 100 and 0 not in profile.pending
        assert profile.report()["rows"][0][2]["censored"] == 1


@pytest.mark.parametrize("enabled", [True, False])
def test_worker_evaluation_cache_is_profiled_only_on_request(catalog, tmp_path, monkeypatch, enabled):
    from contextlib import closing
    from oeis_learn import attribution
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.timing import CoordinatorTiming
    from oeis_learn.workers import Workers

    if enabled:
        monkeypatch.setenv("OEIS_PHASE_TIMING", "summary")
    else:
        monkeypatch.delenv("OEIS_PHASE_TIMING", raising=False)
    root = catalog({"A000001": [(i, i) for i in range(25)]})
    with CurrentArchive(root, tmp_path / "state") as run, closing(Workers(
            str(root), fast_workers=1, solver_workers=1, check_workers=1,
            timing=CoordinatorTiming("summary" if enabled else False))) as pool:
        run.enqueue([dict(run="p", cursor=6, entry="A000001", origin=attribution.origin("model"),
                          model_version=1, solver="fast", policy="fit", rng_ref="p/6",
                          structure="(program (return $index))", assignment=[])])
        while run.ledger.pending():
            run.dispatch(pool, 1)
            pool.dispatch_checks()
            for stage, job, result, error in pool.poll(0.1):
                assert stage == "evaluation" and not error
                run.complete(job, result, error)
        assert run.publisher.training().entry_ids == ["A000001"]
        if enabled:
            assert pool.tested_metrics["recipient.misses"] == 1
            assert pool.flow["cache.read_ns"] > 0 and pool.flow["cache.write_ns"] > 0
        else:
            assert "recipient.misses" not in pool.tested_metrics
            assert "cache.read_ns" not in pool.flow and "cache.write_ns" not in pool.flow


def test_solver_tracking_retires_failed_worker_after_retry_across_reports(catalog, tmp_path):
    from oeis_learn import attribution
    from fixtures.drivers import FittedReplay

    root = catalog({"A000001": [(i, i) for i in range(33)]})
    with FittedReplay(root, tmp_path / "profile", slice_limit=1) as run:
        profile = run.solver_profile = attribution.SolverProfile()
        profile.complete(8, 2, "fitted")
        run.enqueue([dict(run="p", cursor=8, entry="A000001", origin=attribution.origin("model"),
                          model_version=1, solver="solver", policy="fit", rng_ref="p/8",
                          structure="(program (return $index))", assignment=[])])
        run.complete(run.job(run.claim()), None, "worker_failure")
        assert 8 in profile.pending and profile.report()["rows"][0][2]["fitted"] == 1
        run.complete(run.job(run.claim()), None, {"cause": "transport_timeout"})
        assert not profile.pending
        report = profile.report()
        assert report["report"] == 1 and report["rows"] == [[0, 0, {"censored": 1}]]


def test_current_checkpoint_timing_and_recursive_storage(profile_cli, catalog, tmp_path):
    from oeis_learn.evaluation import CurrentArchive
    from oeis_learn.timing import CoordinatorTiming

    root = catalog({"A000001": [(i, i) for i in range(22)]})
    path = tmp_path / "state"
    for enabled in (True, False):
        timing = CoordinatorTiming(enabled)
        with CurrentArchive(root, path, timing=timing) as archive:
            with timing.checkpoint(archive.generation + 1):
                archive.publish({}, {}, lambda: 1)
        recovered = CoordinatorTiming(enabled)
        with CurrentArchive(root, path, timing=recovered) as archive:
            record = archive.points.record(require_learner=False)[0]
            size = (archive.points.root / record["learner"]).stat().st_size
        if enabled:
            event, = timing.publications
            assert event["bundle_bytes"] == size
            for phase in ("serialize_bundle", "bundle_fsync", "bundle_hash"):
                assert event["phases"][phase][0] > 0
            assert recovered.counters["recovery_bundle_bytes"] == size
            assert recovered.counters["calls.deserialize_bundle"] == 1
            assert recovered.totals["deserialize_bundle"][0] > 0
        else:
            assert not timing.publications and not recovered.counters
    path = tmp_path / "footprint"
    (path / "recovery").mkdir(parents=True)
    (path / "recovery/seed").write_bytes(b"1")
    before = profile_cli.report.footprint(path)
    pages = path / "recovery/pages"
    pages.mkdir()
    (pages / "block").write_bytes(b"123")
    old = path / "history/epoch-0/history"
    old.mkdir(parents=True)
    (old / "lineage.sqlite").write_bytes(b"12345")
    (old / "loop").symlink_to(path)
    (pages / "indirect").symlink_to(old / "lineage.sqlite")
    (path / "executions.sqlite").write_bytes(b"1234567")
    after = profile_cli.report.footprint(path)
    assert after["recovery_bytes"] - before["recovery_bytes"] == 3
    assert after["state_bytes"] - before["state_bytes"] == 15
    assert after["executions.sqlite_bytes"] == 7


def test_portable_verification_service_rates_and_balance(profile_cli):
    from fixtures.profile import published
    import profile_review as review

    left, right = published(), published(15, 3)
    before = dict(work_added=10, work_removed=5, work_parked=2, work_reactivated=0, work_discarded_parked=0,
                  pending=5, parked=2, active_bytes=123, pending_repairs=1, programs=2)
    after = dict(work_added=16, work_removed=10, work_parked=5, work_reactivated=1, work_discarded_parked=1,
                 pending=6, parked=3, active_bytes=64, pending_repairs=0, programs=5)
    left["verification"].update(before)
    right["verification"].update(after)
    q = profile_cli.report.training([left, right])["verification"]
    rates = review.workload.verification_summary(q, 5)["rates"]
    assert rates["work_added_per_active_second"] == 1.2
    assert rates["work_removed_per_active_second"] == 1
    assert rates["work_parked_per_active_second"] == rates["programs_per_active_second"] == 0.6
    assert rates["work_reactivated_per_active_second"] == 0.2
    assert q["gauges"]["active_bytes"] == [123, 64]
    assert q["gauges"]["pending_repairs"] == [1, 0]
    q["gauges"]["parked"][1] += 1
    with pytest.raises(ValueError, match="balance"):
        review.workload.validate_verification(q)


def test_coordinator_histograms_allowlist_units_and_do_not_fill_gaps(profile_cli):
    from fixtures.profile import published
    import profile_workload as workload

    rows = [published(10, 1), published(15, 2), published(20, 3)]
    measures = ("transfer_ns preparation_ns mutable_ns bookkeeping_ns evidence_ns release_ns refill_ns "
                "completion_to_commit_ns completion_to_observe_ns owner_cpu_ns preparation_cpu_ns "
                "delivery_ns permit_ns").split()
    for row in rows:
        for field in [*measures, "private_sentinel"]:
            row["evaluation_profile"]["fresh." + field] = row["evaluation_profile"]["check.worker_ns"]
    q = workload.verification(rows)
    for field in measures:
        assert q["details"]["fresh." + field] == q["details"]["check.worker_ns"]
    assert "fresh.private_sentinel" not in q["details"]
    del rows[1]["evaluation_profile"]
    assert workload.verification(rows)["details"] is None
    rows[1]["verification"]["fuel"] = 0
    with pytest.raises(ValueError, match="reset"):
        workload.verification(rows)


def test_intermediate_active_and_suspended_balances_are_checked(profile_cli):
    from fixtures.profile import published
    import profile_workload as workload

    rows = [published(10, 1), published(15, 2), published(20, 3)]
    for i, row in enumerate(rows):
        row["verification"].update(work_added=i, work_removed=2*i, work_parked=2*i,
                                   work_reactivated=i, work_discarded_parked=0, parked=i)
    q = workload.verification(rows)
    assert q["backlog"][1] == dict(offset_ns=5*10**9, pending=8, parked=1, oldest_age=2)
    for key in ("pending", "parked"):
        rows[1]["verification"][key] += 1
        with pytest.raises(ValueError, match="balance"):
            workload.verification(rows)
        rows[1]["verification"][key] -= 1


def test_storage_cut_deduplicates_allocation_and_keeps_residuals(tmp_path):
    import os
    from scripts.profile_report import storage_cut

    state = tmp_path / "state"
    state.mkdir()
    data = state / "current.sqlite"
    with data.open("wb") as output:
        output.seek(8 << 20)
        output.write(b"x")
    (state / "current.sqlite-wal").write_bytes(b"journal")
    (state / "current.sqlite-shm").write_bytes(b"mapped")
    (state / "other").write_bytes(b"?")
    (state / "pointer").symlink_to(data)
    stage = tmp_path / "stage"
    stage.mkdir()
    os.link(data, stage / "work.sqlite")
    (stage / "bundle.pt").write_bytes(b"hi")
    cut = storage_cut({"state": state, "stage": stage}, {"attempts": 2, "resolved": 0})
    assert cut["logical"] == (8 << 20) + 17
    assert cut["aliases"] == 1 and cut["symlinks"] == 1
    assert cut["allocated"] == sum(file.stat().st_blocks * 512 for file in [
        data, state / "current.sqlite-wal", state / "current.sqlite-shm", state / "other", stage / "bundle.pt"])
    volume, = cut["volumes"].values()
    assert volume["categories"]["sidecars"]["logical"] == 13
    assert volume["categories"]["residual"]["logical"] == 1
    assert cut["per_unit"] == {"attempts": cut["allocated"]/2, "resolved": None}


def test_storage_cut_uses_device_and_inode(tmp_path, monkeypatch):
    from pathlib import Path
    from types import SimpleNamespace
    from scripts.profile_report import storage_cut

    for filename in ("left", "right"):
        (tmp_path / filename).write_bytes(b"data")
    original = Path.lstat

    def split(path):
        info = original(path)
        if path.name in ("left", "right"):
            return SimpleNamespace(st_mode=info.st_mode, st_dev=int(path.name == "right"),
                                   st_ino=11, st_size=4, st_blocks=1)
        return info

    monkeypatch.setattr(Path, "lstat", split)
    result = storage_cut({"state": tmp_path})
    assert result["allocated"] == 1024 and len(result["volumes"]) == 2


def test_table_budget_without_dbstat(tmp_path):
    import sqlite3
    from contextlib import closing
    from scripts.profile_storage import database_cut

    path = tmp_path / "copy.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE evidence(id INTEGER PRIMARY KEY, data BLOB)")
        db.execute("CREATE INDEX by_data ON evidence(data)")
        db.executemany("INSERT INTO evidence(data) VALUES(?)", [(b"bytes",)] * 20)
    before = path.read_bytes()
    for fallback in (True, False):
        cut = database_cut(path, fallback=fallback)
        field = cut["tables"]["evidence"]["fields"]["data"]
        assert field == dict(values=20, unique=1, bytes=100, largest=5, max_fanout=20)
        assert cut["page_count"] * cut["page_size"] == len(before)
        if cut["pages"] is not None:
            assert cut["pages"]["by_data"] > 0
        else:
            assert cut["tables"]["evidence"]["rebuilt_bytes"] > 0
    assert path.read_bytes() == before


def test_database_cut_stopped_inventory_and_source_guard(tmp_path):
    from contextlib import closing
    import sqlite3
    import unittest
    from unittest.mock import patch
    from scripts import profile_storage

    check = unittest.TestCase()
    for name in ("archive.sqlite", "visible-index.sqlite", "current.sqlite", "unrelated.sqlite"):
        with closing(sqlite3.connect(tmp_path / name)) as db, db:
            db.execute("CREATE TABLE counts(value TEXT)")
            db.execute("INSERT INTO counts VALUES('leave this private')")
    def inventory():
        return {p.name: (p.read_bytes(), p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    before = inventory()
    result = profile_storage.stopped_databases(tmp_path)
    assert set(result) == set(before) - {"unrelated.sqlite"}
    assert "leave this private" not in str(result) and inventory() == before
    source = tmp_path / "archive.sqlite"
    for suffix in ("-wal", "-journal"):
        side = tmp_path / ("archive.sqlite"+suffix)
        side.write_bytes(b"pending")
        with check.assertRaisesRegex(ValueError, "standalone"):
            profile_storage.stopped_databases(tmp_path)
        assert side.read_bytes() == b"pending"
        side.unlink()
    with patch.object(profile_storage, "database_cut", side_effect=lambda p: p.touch()):
        with check.assertRaisesRegex(ValueError, "changed"):
            profile_storage.stopped_databases(tmp_path)
    source.unlink()
    source.symlink_to(tmp_path / "current.sqlite")
    with check.assertRaisesRegex(ValueError, "standalone"):
        profile_storage.stopped_databases(tmp_path)


def test_database_cut_samples_generations_entries_and_periods(tmp_path):
    import json
    import sqlite3
    from contextlib import closing
    from scripts.profile_storage import database_cut

    path = tmp_path / "legacy.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE clean_events(generation,entry,result,extra);
            CREATE INDEX by_entry ON clean_events(entry);
            CREATE INDEX by_generation ON clean_events(generation);
            CREATE TABLE proposal_templates(period,digest,generation,
                PRIMARY KEY(period,digest)) WITHOUT ROWID;
        """)
        for i in range(1000):
            # A prefix has no coverage of the other entries or late history.
            entry = "early" if i < 600 else "rare" if i == 613 else "late"
            extra = json.dumps({"origin": {"private": "same"}, "rewrite":
                                "last" * 1000 if i == 999 else str(i), "untrusted-key": i})
            db.execute("INSERT INTO clean_events(rowid,generation,entry,result,extra) VALUES(?,?,?,?,?)",
                       (2*i-500, i//200, entry, i%2, extra))
            db.execute("INSERT INTO proposal_templates VALUES(?,?,?)", (f"private-{i//250}", i, 1))
    before = path.read_bytes()
    for fallback in (False, True):
        out = database_cut(path, limit=64, fallback=fallback)
        events = out["tables"]["clean_events"]
        assert events["rows"] == 1000 and 5 <= events["sampled"] <= 64
        assert events["fields"]["entry"]["unique"] == 3
        assert events["fields"]["generation"]["unique"] == 5
        assert events["fields"]["result"]["max_fanout"] > 1
        assert events["nested"]["extra.origin"]["max_fanout"] == events["sampled"]
        assert events["nested"]["extra.rewrite"]["largest"] >= 4000
        assert out["tables"]["proposal_templates"]["fields"]["period"]["unique"] == 4
        assert out["index_owners"]["by_entry"] == "clean_events"
        assert events["sampling"]["basis"] == "stratified sample"
        assert "private" not in json.dumps(out) and "untrusted-key" not in json.dumps(out)
        if out["pages"] is None:
            assert "sample only" in events["estimate_basis"]
        else:
            assert out["page_count"] * out["page_size"] == sum(out["pages"].values()) + out["unassigned"]
    assert path.read_bytes() == before


def test_database_cut_handles_sparse_rows_and_large_fields(tmp_path):
    import sqlite3
    from contextlib import closing
    from scripts.profile_storage import database_cut

    path = tmp_path / "copy.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE "odd""name"(id INTEGER PRIMARY KEY, data)')
        db.executemany('INSERT INTO "odd""name" VALUES(?,?)',
                       [(-19, None), (5, b"{invalid"), (2**62, b"x" * (2 << 20))])
        db.execute("CREATE TABLE empty(x)")
    snap = database_cut(path, fallback=True)
    cut = snap["tables"]['odd"name']
    assert cut["sampled"] == 3
    assert cut["sampling"]["omitted"] == {"data": 1}
    assert cut["sampling"]["invalid_json"] == {"data": 1}
    assert snap["tables"]["empty"]["sampled"] == 0
    assert database_cut(path, limit=1)["tables"]['odd"name']["sampled"] == 1


def test_interval_growth_uses_deltas_and_one_reserve():
    from scripts.profile_report import storage_interval, growth_forecast

    def cut(n, free):
        categories = {"discovery": {"allocated": n*90}, "tested": {"allocated": 10*n}}
        return dict(run="r", policy="p", build="a", catalog="c", layout="migration/v1", mix="m",
                    phase="retired", vanished=0, end_ns=n*10**9,
                    volumes={"disk": dict(allocated=n*100, categories=categories, free=free)},
                    work=dict(attempts=n*10, resolved=n*5, saves=n, active_seconds=n*3600))

    a, b, c = cut(1, 1000), cut(2, 900), cut(3, 800)
    first = storage_interval(a, b, {"disk": 260})
    second = storage_interval(b, c, {"disk": 320})
    data = first["volumes"]["disk"]
    assert data["per_unit"] == dict(attempts=10, resolved=20, saves=100, active_hours=100)
    assert data["cache_growth"] == 10 and data["reclaimable"] is None
    assert data["retained"] == 100 and data["transient"] == 60
    report = growth_forecast([first, second], {"disk": 100}, hours=12)
    assert report["crossing_hours"] == 6.4 and report["limiting"] == "disk"
    assert report["status"] == "insufficient"
    assert growth_forecast([second], {"disk": 100})["status"] == "unknown"
    from scripts.profile_report import stopped_growth
    estimate = dict(source=dict(run_id="r"), build="a", policy="p", layout="migration/v1", target_revision="c",
                    volumes={"disk": dict(roles=["work"], reserve=100)})
    observations = dict(mix="m", cuts=[a, b, c], peaks=[{"disk": 260}, {"disk": 320}], hours=1)
    assert stopped_growth(estimate, observations)["status"] == "fit"
    for field in ("catalog", "mix", "run", "layout", "policy", "build", "phase"):
        changed = dict(b, **{field: "wrong"})
        assert stopped_growth(estimate, dict(observations, cuts=[a, changed, c]))["status"] == "unknown"
    for segment in (first, second):
        row = segment["volumes"]["disk"]
        segment["volumes"]["other"] = dict(row, per_unit=dict(active_hours=None))
    short = growth_forecast([first, second], {"disk": 700, "other": 0}, hours=.1)
    assert short["status"] == "insufficient" and short["limiting"] == "disk"
    assert short["volumes"]["disk"]["next_save_margin"] == -60
    assert short["volumes"]["other"]["status"] == "unknown"
    with pytest.raises(ValueError, match="cut"):
        storage_interval(b, a, {"disk": 320})


def test_storage_work_matches_through_final_cleanup():
    from scripts.profile_report import storage_mismatches

    row = dict(start="empty", schedule="pinned", demand=[1, 2], offered_ids=[1, 2],
               work_added=2, work_removed=2, pending=0, parked=0, pending_visible=0, failed=0,
               checked=4, reused=1, resolved=3, steps=2, backlog=0,
               save_ids=[1, 2], saves=[1., 2.], verdicts="v", roots={"membership": "m", "learning": "a"},
               replay={"membership": "m", "learning": "a"}, wall=2., cpu=.5, children=.1, process=.8,
               tree_cpu=.9, cleanup=1., restore=.2, duration=None, maint_done=True)
    assert not storage_mismatches(row, row)
    for key, value, expected in (
        ("work_removed", 1, "release"), ("verdicts", "changed", "verdicts"), ("save_ids", [1], "save"),
        ("saves", [1], "save"), ("tree_cpu", .7, "cpu"), ("cpu", 1.2, "cpu"), ("parked", 1, "parked"),
        ("cleanup", 3., "cleanup"), ("wall", -1, "clock"), ("demand", [1], "demand"), ("maint_done", False, "maintenance"),
        ("replay", {"learning": "b"}, "replay"), ("offered_ids", [2, 1], "offered_ids"),
    ):
        assert expected in " ".join(storage_mismatches(row, dict(row, **{key: value})))


def test_database_cut_interior_keys_omissions_and_sparse_strata(tmp_path):
    import sqlite3
    from contextlib import closing
    from scripts.profile_storage import database_cut

    path = tmp_path / "fields.db"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE snapshots(period TEXT, key INTEGER, value,
                PRIMARY KEY(period, key DESC)) WITHOUT ROWID;
            CREATE TABLE sparse(period INTEGER, part INTEGER, value,
                PRIMARY KEY(period DESC, part)) WITHOUT ROWID;
            CREATE TABLE big_keys(id BLOB PRIMARY KEY, payload) WITHOUT ROWID;
            CREATE TABLE text_ids(id TEXT PRIMARY KEY, payload) WITHOUT ROWID;
        """)
        db.executemany("INSERT INTO snapshots VALUES('private',?,?)", (
            (i, b'i'*4000 if 125 <= i <= 374 else b'e'*2000 if i == 0 else None) for i in range(500)))
        db.executemany("INSERT INTO sparse VALUES(9,?,?)", (
            (i*10**9, b'x'*300 if 2200 <= i <= 2800 else b'e') for i in range(5001)))
        db.execute("INSERT INTO big_keys VALUES(zeroblob(2000000),1),(X'AA', NULL),(X'BB',zeroblob(2000000))")
        db.executemany("INSERT INTO text_ids VALUES(?,0)", ((str(i),) for i in range(5001)))
    for fallback in (False, True):
        tables = database_cut(path, limit=64, fallback=fallback)["tables"]
        indexed = tables["snapshots"]
        assert indexed["fields"]["value"]["largest"] == 4000
        assert indexed["fields"]["value"]["unique"] == 2
        assert indexed["sampling"]["interior"] == "rank windows"
        assert indexed["sampling"]["unsampled_rows"] == 500-indexed["sampled"]
        assert tables["sparse"]["fields"]["value"]["largest"] == 300
        assert tables["sparse"]["sampling"]["interior"] == "numeric key ranges"
        cut = tables["big_keys"]
        assert cut["sampled"] == 2 and cut["sampling"]["oversized_key_seeks"] == 1
        assert cut["sampling"]["omitted"] == {"payload": 1}
        assert cut["sampling"]["nulls"] == {"payload": 1}
        assert "rebuilt_bytes" not in cut
        assert tables["text_ids"]["sampling"]["interior"] == "unverified"
        assert "private" not in repr(tables)


def test_checked_layout_sample_follows_results_and_reports_only_counts(tmp_path):
    import json
    import sqlite3
    from contextlib import closing
    from scripts import profile_storage

    path = tmp_path / "archive.sqlite"
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE clean_events(generation,entry,result);
            CREATE TABLE clean_results(id INTEGER PRIMARY KEY,verdict);
            CREATE TABLE clean_objects(id INTEGER PRIMARY KEY,value);
        """)
        values = [["-2", "-1", "0"], ["-2", "0"], ["1", "10000000"], ["00"], ["-2", "-1", "0"]]
        blobs = [json.dumps(dict(checked_indices=v)) for v in values] + ["invalid", "x"*(1 << 21)]
        for n, blob in enumerate(blobs, 1):
            db.execute("INSERT INTO clean_objects VALUES (?,?)", (n, blob))
            db.execute("INSERT INTO clean_results VALUES (?,?)", (10*n, n))
            db.execute("INSERT INTO clean_events(rowid,generation,entry,result) VALUES(?,?,?,?)",
                       (n*n, 1+n%2, "private", 10*n))
    before = path.read_bytes()
    result = profile_storage.stopped_databases(tmp_path, layouts=True)["archive.sqlite"]
    assert result["entries"] == 1 and result["generations"] == 2 and result["sampled"] == 7
    assert result["events"] == dict(contiguous=2, gapped=1, wide=1, other=1,
                                    missing_or_oversized=1, unreadable=1)
    assert result["distinct_layouts"] == 4
    assert result["position_json_bytes"]["all"] - result["position_json_bytes"]["distinct"] == len(
        json.dumps(values[0], separators=(",", ":")))
    assert "private" not in str(result) and path.read_bytes() == before
    (tmp_path / "archive.sqlite-wal").write_bytes(b"pending")
    with pytest.raises(ValueError, match="standalone"):
        profile_storage.stopped_databases(tmp_path, layouts=True)


def test_retention_charges_pins_once_even_across_roles(tmp_path):
    from scripts.profile_report import storage_cut, storage_interval

    state, stage = tmp_path/"state", tmp_path/"stage"
    for directory in (stage, state/"recovery"/"pages"/"replica-0", state/"attempt-samples", state/"history"):
        directory.mkdir(parents=True)
    files = [state/"current.sqlite", state/"current.sqlite-wal", state/"history"/"old",
             state/"attempt-samples"/"example", state/"recovery"/"pages"/"replica-0"/"part",
             stage/"retained"]
    for i, path in enumerate(files, 1):
        path.write_bytes(b"x" * (i*4096))
    alias = stage/"shared"
    alias.hardlink_to(files[4])
    cost = [path.stat().st_blocks*512 for path in files]

    def cut(n):
        row = storage_cut(dict(state=state, stage=stage), pins=[files[4], alias, files[5]])
        return dict(row, run="r", build="b", policy="p", catalog="c", layout="sqlite", mix="m",
                    phase="retired", end_ns=n, work=dict(saves=n, active_seconds=n))

    first = cut(1)
    device, = first["volumes"]
    volume = first["volumes"][device]
    assert volume["allocated"] == sum(cost)
    assert volume["pinned"] == cost[4] + cost[5] and first["aliases"] == 1
    assert volume["categories"]["attempt-samples"]["allocated"] == cost[3]
    assert volume["categories"]["replica-0"]["allocated"] == cost[4]
    files[0].rename(state/"attempt-samples"/"relabeled")
    second = cut(2)
    interval = storage_interval(first, second, {device: sum(cost) + 100})["volumes"][device]
    assert interval["growth"] == 0 and interval["reclaimable"] is None
    assert interval["classes"]["discovery"]["after"] == 0
    assert interval["pinned"] == cost[4] + cost[5]
    second["volumes"][device]["categories"]["stage"]["allocated"] += cost[4]
    with pytest.raises(ValueError, match="inventory"):
        storage_interval(first, second, {device: sum(cost) + 100})
    with pytest.raises(ValueError, match="pin"):
        storage_cut(dict(state=state), pins=[files[5]])
    files[4].unlink()
    with pytest.raises(ValueError, match="pin"):
        cut(3)


def test_peak_reports_a_denied_poll_even_when_the_peak_was_readable(monkeypatch):
    from unittest.mock import Mock
    from scripts import storage_peak

    # The middle install poll is neither a boundary nor a high water mark.
    pipe = Mock()
    pipe.recv.side_effect = ["preview", "install", "save", "replay", None]
    pipe.poll.side_effect = [True, False, True, True, True]
    snapshots = [
        {"disk": dict(allocated=value, free=1000-value, deleted=0,
                      proc_gaps=["fd_denied"] if value == 30 else [])}
        for value in (10, 20, 30, 40, 25, 25)
    ]
    monkeypatch.setattr(storage_peak, "capture", Mock(side_effect=snapshots))
    monkeypatch.setattr(storage_peak, "process", Mock(side_effect=PermissionError))
    storage_peak._sample({}, 1, pipe)
    rows = pipe.send.call_args.args[0]
    assert rows["install"]["disk"]["samples"] == 3
    assert rows["install"]["disk"]["process_written_bytes"] is None
    result = storage_peak.peak_summary(rows)["disk"]
    assert result["proc_gaps"] == {"install": {"fd_denied": 1}}
    assert result["through_replay"] == 30


def test_observed_peak_preserves_baseline_through_retirement():
    from scripts.storage_peak import peak_summary

    def reading(start, peak, end, deleted):
        return {"d": dict(first=dict(allocated=start, free=900), last=dict(allocated=end),
                          peak=dict(allocated=peak), max_deleted=deleted, max_gap_s=.2, min_free=500)}

    phases = dict(preview=reading(100, 270, 160, 0), install=reading(160, 300, 260, 22),
                  save=reading(260, 420, 350, 10), replay=reading(350, 470, 340, 5))
    result = peak_summary(phases)["d"]
    assert result["conversion"] == 200 and result["next_save"] == 320
    assert result["through_replay"] == 370 and result["max_deleted"] == 22
    assert result["phases"]["save"] == 320 and result["peak_device_delta"] == 400
    phases["save"]["d"]["peak"]["allocated"] = 270
    with pytest.raises(ValueError, match="peak"):
        peak_summary(phases)


def test_installed_sizing_reduces_legacy_and_current_cuts(tmp_path):
    import json
    from scripts.profile_storage import fingerprint
    from scripts.storage_peak import SAMPLES, summarize

    for case in SAMPLES:
        n = 30 if case == "reuse" else 10
        files = [dict(device=1, inode=2, role="archive", allocated=n*100),
                 dict(device=1, inode=3, role="lineage", allocated=100)]
        graph = dict(events=n, missing=0, unreferenced={}, history=1)
        source = dict(format=6, graph=graph, files=files)
        source["inventory"] = fingerprint(source)
        arms = {}
        for layout in ("sqlite", "parquet"):
            amount = 500 if layout == "parquet" else 0
            allocation = dict(image=n*75, segments=amount, commits=100)
            first = dict(allocated=allocation, recovery=dict(allocated=4000), segment_count=amount//500,
                         stage=dict(allocated=2100), installed=dict(allocated=5000))
            if case == "reuse":
                first["discovery_bytes"] = sum(allocation.values())
            second = dict(stage=first["stage"], recovery=dict(allocated=8000),
                          rollback=dict(allocated=1000), installed=dict(allocated=9100))
            sample = {"disk": dict(first=dict(allocated=100, free=20000), last=dict(allocated=5000),
                                   peak=dict(allocated=12000), max_deleted=300, min_free=5000, max_gap_s=.1)}
            arms[layout] = dict(work=dict(events=n, ordered="verified"), first=first, second=second,
                                readings=dict(preview=sample, save=sample))
        path = tmp_path/f"{case}.json"
        report = dict(case=case, source=source, events=n, oracle=dict(ordered="verified"), arms=arms)
        path.write_text(json.dumps(report))
    result = summarize(tmp_path)
    assert result["marginal_per_event"]["sqlite"]["d10"] == 75
    assert result["marginal_per_event"]["parquet"]["d6"] == 100
    assert result["cases"]["balanced"]["parquet"]["d10"] == 1350
    assert result["cases"]["reuse"]["sqlite"]["d6"] == 3100
    assert result["cases"]["reuse"]["sqlite"]["peaks"]["disk"]["through_replay"] == 11900
    arms["parquet"]["first"]["segment_count"] = 0
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="allocation"):
        summarize(tmp_path)


def _long_position_cut(n, image=900):
    from scripts.profile_storage import fingerprint

    case = f"long-{n}"
    missing = {40100: 482, 401000: 4820}.get(n, 0)
    files = [dict(device=1, inode=2, role="archive", allocated=n*10),
             dict(device=1, inode=3, role="lineage", allocated=100)]
    graph = dict(events=n, missing=missing, unreferenced={}, history=64, representatives=64, results=64, programs=64)
    source = dict(format=6, graph=graph, files=files, producer="original", catalog="catalog")
    source["inventory"] = fingerprint(source)
    counts = dict(reusable=n-missing, pending=missing)
    oracle = dict(ordered="export", ranked="rank", expected=dict(roots="roots"),
                  historical=dict(events=n, missing_originals=missing, classification=counts))
    work = dict(events=n, ordered="export", ranked="rank", roots="roots", classification=counts,
                replayed=1, learner=dict(next_step="next"))
    sample = {"disk": dict(first=dict(allocated=100, free=20000), last=dict(allocated=5000),
                           peak=dict(allocated=12000), max_deleted=300, min_free=5000, max_gap_s=.1)}
    arms = {}
    for layout in ("sqlite", "parquet"):
        amount = 500 if layout == "parquet" else 0
        discovery = image+100+amount
        copies = [dict(discovery=discovery, additional=4000, generation=i, shared=0) for i in (2, 1)]
        first = dict(allocated=dict(image=image, segments=amount, commits=100), segment_count=amount//500,
                     stage=dict(allocated=2100), installed=dict(allocated=5000), recovery=dict(allocated=4000),
                     unreferenced_recovery_bytes=0, copies=copies[1:], discovery_bytes=discovery)
        second = dict(stage=first["stage"], installed=dict(allocated=9100), rollback=dict(allocated=1000),
                      recovery=dict(allocated=8000), copies=copies, discovery_bytes=discovery,
                      unreferenced_recovery_bytes=0)
        arms[layout] = dict(work=work, revision="same", first=first, second=second,
                            readings=dict(preview=sample, save=sample))
    return dict(case=case, source=source, events=n, oracle=oracle, arms=arms,
                settings=dict(rows=128, shard_groups=2, workers=1), seed=42)


def test_long_position_sizing_requires_exact_work_and_two_independent_saves(tmp_path):
    import json
    from scripts.storage_peak import summarize

    report = _long_position_cut(401000)
    case, arms, oracle = report["case"], report["arms"], report["oracle"]
    work = arms["sqlite"]["work"]
    copies = arms["parquet"]["second"]["copies"]

    def measure():
        (tmp_path/f"{case}.json").write_text(json.dumps(report))
        return summarize(tmp_path, (case,))

    assert measure()["cases"][case]["parquet"]["second_discovery"] == 1500
    for record, key, value, error in (
        (oracle["historical"], "missing_originals", 0, "control"),
        (oracle["historical"]["classification"], "pending", 0, "control"),
        (oracle["historical"]["classification"], "reusable", 401000, "control"),
        (work, "ranked", "changed", "proof"),
        (work, "learner", None, "proof"),
        (arms["sqlite"], "revision", "other", "proof"),
        (copies[0], "shared", 100, "recovery pair"),
        (copies[1], "additional", 0, "recovery pair"),
    ):
        previous = record[key]
        record[key] = value
        with pytest.raises(ValueError, match=error):
            measure()
        record[key] = previous


def test_long_position_growth_keeps_adjacent_costs_and_separates_changed_inputs(tmp_path):
    import json
    from scripts.storage_peak import summarize

    small = _long_position_cut(64, 400)
    medium = _long_position_cut(640, 976)
    large = _long_position_cut(2048, 1680)

    def measure():
        for cut in (large, small, medium):
            (tmp_path/f"{cut['case']}.json").write_text(json.dumps(cut))
        return summarize(tmp_path, (large["case"], small["case"], medium["case"]))

    report = measure()
    first, last = report["intervals"]
    assert (first["from"], first["to"], last["to"]) == ("long-64", "long-640", "long-2048")
    for arm in ("sqlite", "parquet"):
        assert first["marginal_per_event"][arm]["d10"] == 1
        assert last["marginal_per_event"][arm]["d10"] == .5
        assert report["marginal_per_event"][arm]["d10"] == pytest.approx(1280/1984)
        assert report["marginal_per_event"][arm]["d6"] == 10

    # Regenerating the catalog with a different SQLite build can change its file digest.
    large["fixture"] = {"sqlite": "other", "inventory_sha256": "different"}
    assert measure()["intervals"][1]["changed"] == ["fixture"]
    del large["fixture"]
    # A complete case remains useful even if it was measured with another wheel.
    for arm in large["arms"].values():
        arm["revision"] = "different"
    large["settings"]["rows"] = 256
    report = measure()
    assert report["cases"]["long-2048"]["sqlite"]["d10"] == 1780
    assert report["intervals"][0] == first
    assert report["intervals"][1]["changed"] == ["revision", "settings"]
    assert report["intervals"][1]["marginal_per_event"] == {}
    assert report["marginal_per_event"] == {}


def test_immutable_image_pages_charge_indexes_once(profile_cli, tmp_path):
    import sqlite3
    from contextlib import closing

    path = tmp_path / "work.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE items(value TEXT);
            CREATE INDEX by_value ON items(value);
            INSERT INTO items VALUES ('one'), ('two');
        """)
        size = db.execute("PRAGMA page_size").fetchone()[0]
        available = db.execute("SELECT 1 FROM pragma_module_list WHERE name='dbstat'").fetchone()
    before = path.read_bytes()
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
        pages, indexes = profile_cli.report.table_pages(db)
        if available:
            assert pages["items"] == 2 * size and indexes == {"by_value": size}
            assert sum(pages.values()) == len(before)
        else:
            assert pages is indexes is None

        # Exercise the fallback even when this SQLite build includes dbstat.
        class WithoutStats:
            def execute(self, sql):
                assert "pragma_module_list" in sql
                return db.execute("SELECT 1 WHERE 0")

        assert profile_cli.report.table_pages(WithoutStats()) == (None, None)
    assert path.read_bytes() == before and list(tmp_path.iterdir()) == [path]
