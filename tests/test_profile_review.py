import json
from zipfile import ZipFile

import pytest

from fixtures.drivers import advance_check, drain_checks


def test_handoff_does_not_leak(profile_cli, tmp_path, monkeypatch):
    import profile_review as review

    secret = "PRIVATE-canary"
    info = dict(modes=["system"], revision="a"*40, device="cpu", results={},
                errors={"system": secret}, source_verified=False, private=secret,
                passes={"system": dict(status="failed", reason=secret, number=1)})
    review.export(tmp_path, info)
    with ZipFile(tmp_path / "review.zip") as z:
        assert set(z.namelist()) == set(review.MEMBERS)
        for name in z.namelist():
            assert secret.encode() not in z.read(name)
        assert json.loads(z.read("manifest.json"))["passes"]["system"]["status"] == "failed"
    monkeypatch.setattr(review, "LIMIT", 100)
    with pytest.raises(ValueError, match="budget"):
        review.export(tmp_path, info)

def synthetic(review, count=3900):
    events = dict(first_ids=0, first_by_source={}, first_by_route={}, first_by_band={})
    a = dict(active_seconds=5, save_stalls=0, generation=1, decoded_tokens=2, optimizer_steps=7,
             submitted={"model":10}, events=events)
    b = dict(a, active_seconds=105, save_stalls=10, decoded_tokens=202, optimizer_steps=57,
             generation=2, submitted={"model":1010})
    data = dict(modes=["system"], revision="a"*40, device="cpu", source_verified=True,
                passes={"system":dict(status="completed", number=1)}, profile_id="b"*64,
                results={"system":dict(start_ns=0, end_ns=100*10**9, representative=False,
                training=dict(active_seconds=100, save_stalls=10, proposals=1000, optimizer_steps=50,
                              decoded_tokens=200, first_ids=0, endpoints=[a,b],
                              phase_ns={"backward":[20*10**9,5], "optimizer":[20*10**9,5]},
                              occupancy={}, timeline=[], balance={"flow":{}, "stages":{}}))})
    m, t = review.portable(data)
    for n in range(count):
        t["timeline"].append({"pass":"system", "kind":"sample", "stage":"measure", "start_ns":n*10**9,
                              "values":dict(cores=n % 4, gpu_busy_percent=n%100, rss_sum_bytes=10**9+n)})
    return m,t


def test_scenarios_and_stable_ranking(profile_cli):
    import profile_review as review
    case = dict(duration=100, cost=20, exposed=20, competing=0, floor=0)
    assert round(review.scenarios(**case)["50"]["factor"], 2) == 1.11
    assert review.scenarios(**dict(case, competing=20))["25"]["saved"] == 0
    assert review.scenarios(**dict(case, competing=17))["50"]["saved"] == 3
    assert review.scenarios(**dict(case, floor=19))["50"]["saved"] == 1
    assert review.scenarios(**dict(case, exposed=None)) is None
    m,t = synthetic(review)
    s = review.summarize(m,t)
    assert not s["ranking"] and len(s["coverage"]) == 10
    m["passes"]["system"]["representative"] = True
    s = review.summarize(m,t)
    assert s["ranking"] == ["system.backward", "system.optimizer"]
    revised = review.summarize(m,t, overrides={"system.backward": {"floor":20}})
    assert revised["ranking"][0] == "system.optimizer"
    assert s == review.summarize(m,t)


def test_archive_offline_recalculation(profile_cli, tmp_path, monkeypatch):
    import profile_review as review
    m,t = synthetic(review)
    review.pack(tmp_path, m, t)
    archive = tmp_path / "review.zip"
    dest = tmp_path / "elsewhere"
    review.rebuild(archive, dest)
    assert (dest / "system.svg").read_text().startswith("<svg")
    summary = json.loads((dest / "summary.json").read_text())
    assert summary["windows"]["system"]["proposals_per_second"] == 10
    assert "10.00 proposals/s" in (dest / "review.md").read_text()
    assert archive.stat().st_size < review.LIMIT
    with pytest.raises(FileExistsError):
        review.rebuild(archive, dest)
    monkeypatch.setattr(review, "EXPANDED", 100)
    with pytest.raises(ValueError):
        review.read(archive)


@pytest.mark.parametrize("damage", ["path", "hash", "units", "reference", "schema", "finite", "duplicate", "counts"])
def test_archive_rejects_damage(profile_cli, tmp_path, damage):
    import profile_review as r
    m,t = synthetic(r, 1)
    r.pack(tmp_path, m,t)
    with ZipFile(tmp_path / "review.zip") as z:
        members = {k:z.read(k) for k in z.namelist()}
    manifest = json.loads(members.pop("manifest.json"))
    if damage == "path":
        members["../outside"] = b""
    if damage == "hash":
        members["review.md"] += b"x"
    if damage == "units":
        manifest["clock"] = "ticks"
    if damage == "schema":
        manifest["schema"] = 2
    if damage in ("reference", "finite", "counts"):
        key = "windows.jsonl"
        row = json.loads(members[key])
        if damage == "reference":
            row["id"] = "unseen"
        if damage == "finite":
            row["proposals"] = float("nan")
        if damage == "counts":
            row["proposals"] += 1
        members[key] = (json.dumps(row)+"\n").encode()
        manifest["members"][key] = dict(sha256=r.sha(members[key]), size=len(members[key]))
    dest = tmp_path/"bad.zip"
    with ZipFile(dest, "w") as z:
        z.writestr("manifest.json", r.encode(manifest))
        for name, data in members.items():
            z.writestr(name,data)
        if damage == "duplicate":
            with pytest.warns(UserWarning):
                z.writestr("review.md", b"extra")
    with pytest.raises(ValueError):
        r.read(dest)


def test_profile_details_roundtrip(profile_cli, tmp_path):
    import profile_review as review
    m, t = synthetic(review, count=0)
    secret = "private"
    window = dict(timeline=[dict(start_ns=0, end_ns=20, pending={}, queued={}, occupancy={},
                                 phase_ns={"optimizer_completion": [7, 3], "private": [1, 1]},
                                 position=dict(usable=20, catalog_pass=1, entry=secret),
                                 flow={"admit.simplification.wall_ns": 10, "secret": 123})],
                  full_gc=dict(collections=1, wall_ns=10, cpu_ns=9, collected=8),
                  gc=[dict(start_ns=1, end_ns=11, generation=2, owner=False, native_tid=500,
                           phase="sample", collected=8, private=secret)],
                  timeouts=[dict(start_ns=7, end_ns=15, worker_peak_bytes=4096, queue_ns=5, subset=1, terms=2,
                                 structure=secret, cause="solver_wall_timeout", replacement_ns=4)])
    window.update(t["windows"].pop())
    window["balance"] = {"stages":{}, "flow":{}}
    review.add_pass(None, "system", m["passes"]["system"], dict(training=window), t)
    review.pack(tmp_path, m, t)
    _, saved = review.read(tmp_path/"review.zip")
    assert secret not in str(saved)
    assert saved["windows"][0]["full_gc"]["collected"] == 8
    work, gc = saved["timeline"]
    assert work["position"] == {"catalog_pass":1,"usable":20}
    assert work["flow"] == {"admit.simplification.wall_ns":10}
    assert work["phase_ns"] == {"optimizer_completion": [7, 3]}
    assert gc["owner"] is False and gc["phase"] == "sample" and gc["collected"] == 8
    timeout, = saved["diagnostics"]
    assert timeout["kind"] == "timeout" and timeout["worker_peak_bytes"] == 4096


def test_between_pauses_requires_complete_accounting(profile_cli):
    import profile_review as review
    m,t = synthetic(review, count=0)
    window, = t["windows"]
    window["counters"] = {"gc_generation_2_collections":1}
    for i,n in enumerate((400, 100, 500)):
        t["timeline"].append({"pass":"system", "kind":"work", "pending":{}, "start_ns":i*10**9,
                              "end_ns":(i+1)*10**9, "submissions":n, "saves_s":int(i==2)})
    assert "between_pauses" not in review.summarize(m,t)["windows"]["system"]
    t["timeline"].append({"pass":"system","kind":"gc","start_ns":10**9,"end_ns":2*10**9,"generation":2})
    w = review.summarize(m,t)["windows"]["system"]
    assert w["proposals_per_second"] == 10
    assert w["between_pauses"] == dict(intervals=1, wall_s=1, submissions=400, proposals_per_second=400)


def test_worker_and_storage_counters_are_portable(profile_cli, tmp_path):
    import profile_review as review

    m, t = synthetic(review, count=0)
    window = t["windows"].pop()
    window.update(timeline=[], cross_target_mode="visible-only", balance={"stages": {}, "flow": {}},
                  occupancy={"check": {"assigned": 0.875, "service": 0.25}, "fast": {"assigned": 0.5}},
                  tested_signatures={"shared.hits": 71, "shared.writes": 5, "shared.bypasses": 2,
                                     "shared.private": 9},
                  counters={"dispatch_slots": 19, "drain_slots": 18, "lane_count_slots": 3, "wakeups": 2,
                            "parent_block_bytes": 120, "parent_private": 1},
                  handoffs={"counts": {"indexed_probes_sampled": 2, "indexed_evaluations_sampled": 63,
                                       "queue_stamps_dropped": 1, "invalid_intervals": 1,
                                       "indexed_private": 2}})
    review.add_pass(None, "system", m["passes"]["system"], dict(training=window), t)
    review.pack(tmp_path, m, t)
    manifest, saved = review.read(tmp_path / "review.zip")
    w, = saved["windows"]
    detail, = saved["diagnostics"]
    assert w["cross_target_mode"] == "visible-only"
    assert manifest["passes"]["system"]["cross_target_mode"] == w["cross_target_mode"]
    assert w["tested_signatures"] == {k: v for k, v in window["tested_signatures"].items() if "private" not in k}
    assert w["counters"] == {k: v for k, v in window["counters"].items() if "private" not in k}
    assert detail["counts"] == {k: v for k, v in window["handoffs"]["counts"].items() if "private" not in k}
    report = (tmp_path / "review.md").read_text()
    assert "visible-only" in report
    assert "| check | 87.5% | 25.0% |" in report
    assert "| fast | 50.0% | — |" in report
    w["cross_target_mode"] = "disabled"
    with pytest.raises(ValueError):
        review.validate(manifest, saved)


def test_solver_deadlines_follow_fits_across_reports(profile_cli, catalog, tmp_path):
    from fixtures.admission import proposal
    from fixtures.profile import NS, live
    from oeis_learn.attribution import SolverProfile
    from fixtures.drivers import FittedReplay
    import profile_review as review

    profile = SolverProfile()
    rows = [live(10 + i, i + 1) for i in range(3)]
    for row in rows:
        row["settings_history"] = [dict(settings={"solver_fit_seconds": 30})]
        row["pending_by_stage"].update(solver=0, evaluation=0)

    # The warm-up program solves only the shorter origin. Its later
    # publication must not count toward the measured solver interval.
    root = catalog({"A000001": [(i, i) for i in range(24)],
                    "A000002": [(i, i) for i in range(25)],
                    "A000003": [(i, i + (i == 24)) for i in range(25)]})
    with FittedReplay(root, tmp_path / "state", slice_limit=7) as run:
        run.solver_profile = profile

        def fit(cursor, elapsed, structure, assignment=()):
            profile.complete(cursor, elapsed, "fitted")
            run.enqueue([proposal(cursor, structure, assignment, solver="solver")])

        fit(101, NS, "(program (return (select (lt $index (param.get p0)) $index (int 0))))", ["24"])
        rows[0]["profile_solver"] = profile.report()
        drain_checks(run)
        fit(102, NS // 10, "(program (return (int 0)))")
        drain_checks(run)
        profile.complete(103, NS // 10 + 1, "inconsistent")
        fit(104, 2 * NS, "(program (return $index))")
        while 104 not in profile.matched:
            assert advance_check(run)
        rows[1]["profile_solver"] = profile.report()
        drain_checks(run)
        rows[2]["profile_solver"] = profile.report()
    assert not profile.pending
    for row in rows[1:]:
        row["profile_flow"].update({"solver.entered": 5, "solver.exited": 5,
            "solver.completed": 3, "solver.service_ns": 2 * NS + NS // 5 + 1,
            "solver.wall_timeouts": 1, "solver.timeout": 2})
    work = profile_cli.report.training(rows)
    m, t = synthetic(review, count=0)
    t["windows"].clear()
    review.add_pass(None, "system", m["passes"]["system"], {"training": work, "recovered_samples": []}, t)
    t["opportunities"] = review.findings(t["windows"])
    review.pack(tmp_path, m, t)
    m, t = review.read(tmp_path / "review.zip")
    w = review.summarize(m, t)["windows"]["system"]
    limits = {r["limit_ms"]: r for r in w["solver_cutoffs"]}
    assert limits[100] == dict(limit_ms=100, later_replies=2, later_fits=1, later_full_visible=1,
                              later_inconsistent=1, later_eligible=dict(admit=1, cross_admit=1),
                              later_first=dict(admit=0, cross_admit=1),
                              reply_seconds=1.900000001, timeout_seconds=29.9)
    assert limits[2000]["later_fits"] == 0
    assert limits[5000]["timeout_seconds"] == 25
    assert 30000 not in limits
    report = (tmp_path / "review.md").read_text()
    assert "Solver deadlines" in report and "2 total · 1 matched all visible terms" in report
    assert "| Direct | 1 | 0 |" in report and "| Cross-target | 1 | 1 |" in report
    from profile_workload import solver_cutoffs, solver_lines
    shorter = solver_cutoffs(dict(w, settings={"solver_fit_seconds": 5}))
    assert shorter[-1]["limit_ms"] == 3000
    assert shorter[-1]["timeout_seconds"] == 2
    minimum = dict(w, settings={"solver_fit_seconds": 0.001})
    minimum["solver_cutoffs"] = solver_cutoffs(minimum)
    assert "Late replies" not in "\n".join(solver_lines(minimum))
    assert profile_cli.report.solver_buckets([rows[0], rows[2]]) is None
    t["windows"][0]["solver_buckets"][0]["inconsistent"] = 1
    with pytest.raises(ValueError, match="Solver buckets|Inconsistent solver duration"):
        review.validate(m, t)


def test_settled_evidence_roundtrip(profile_cli, tmp_path):
    from fixtures.profile import NS, live
    import profile_review as review

    # One report during warm-up, then observations of old and newly installed rows.
    rows = [live(5 + i, i + 1) for i in range(3)]
    for i, row in enumerate(rows):
        row.update(cross_target_mode="full", profile_draws=dict(report=i + 8, admit={}, cross_admit={}),
                   matching_metrics={"exact_hits": 100 + 4*i, "capacity_skips": 10 + 3*i},
                   coordinator_timing=dict(phase_ns={"deserialize_bundle": [NS, 5]}, input_gap_phase_ns={},
                       full_gc={}, input_gaps=0, counters={"recovery_bundle_bytes": 30_000_000,
                        "recovery_parent_entries": 61, "recovery_loop_records": 3,
                        "calls.deserialize_bundle": 1, "recipient.capacity_sample_ns": i * NS,
                        "recipient.capacity_full_ns": i * NS // 2, "recipient.general_full_ns": i * NS,
                        "cross_admit.eligible": i + 1, "cross_admit.alternative": i,
                        "eligible": i + 1, "cross_admit.ineligible": 0}))
        row["training_metrics"].update(examples=i*10, released_pages=i*2)
        row["pending_by_stage"].update(admit=0, cross_admit=0)
        row["profile_flow"].update({"cross_admit.service_ns": i * 50_000_000,
             "cross_admit.entered": i, "cross_admit.exited": i, "cross_admit.completed": i,
             "cross_admit.published": i, "shared.reads": 3*i, "indexed.local_hits": 4*i,
             "indexed.shared_hits": i, "indexed.executions": 0, "shared.read_bytes": 8192*i,
             "shared.write_bytes": 0, "wasm.compilations": i, "wasm.private": i})
    rows[1]["profile_draws"]["admit"] = {"6": 2, "8": 3}
    rows[2]["profile_draws"]["cross_admit"] = {"9": 2, "10": 1}
    rows[2]["coordinator_timing"]["publications"] = [
        dict(generation=8, start_ns=6*NS, end_ns=7*NS, outcome="complete", bundle_bytes=10_000_000,
             parent_block_bytes=135, loop_records=7, loop_text_bytes=190, phases={"serialize_bundle": [NS//2, 6]})]
    work = profile_cli.report.training(rows)
    data = dict(training=work, recovered_samples=[
        dict(kind="sample", start_ns=i*NS, stage=stage,
             values={"private_bytes": i*100, "shared_execution_allocated_bytes": i*10,
                     "executions.sqlite_bytes": i*20, "supervisor.running_ns": 13}) for i, stage in
        [(1,"recovery"), (3,"recovery"), (6,"measure"), (7,"measure")]])
    m, t = synthetic(review, count=0)
    t["windows"].clear()
    review.add_pass(None, "system", m["passes"]["system"], data, t)
    t["opportunities"] = review.findings(t["windows"])
    review.pack(tmp_path, m, t)
    archive = tmp_path / "review.zip"
    m, t = review.read(archive)
    summary = review.summarize(m, t)
    w = summary["windows"]["system"]
    assert w["draws"] == {"admit": 0, "cross_admit": 3, "existing": 17}
    assert w["matching"]["capacity_skips"] == 6
    assert w["qualification"]["capacity_full_fraction"] == .5
    route = w["qualification"]["cross_admit"]
    assert route["eligible_per_page"] == .5 and route["eligible_per_second"] == 1
    assert route["service_ns_per_eligible"] == 50_000_000 and route["alternative"] == 2
    assert w["qualification"]["admit"]["service_ns_per_eligible"] is None
    assert w["flow"]["indexed.executions"] == 0
    assert w["flow"]["shared.read_bytes"] == 16384 and w["flow"]["wasm.compilations"] == 2
    assert "wasm.private" not in w["flow"]
    startup, save = w["checkpoints"]
    assert startup["mb_per_second"] == 30 and startup["parent_entries"] == 61
    assert startup["memory"]["private_bytes"]["change"] == 200
    assert startup["memory"]["executions.sqlite_bytes"]["change"] == 40
    assert save["memory"]["executions.sqlite_bytes"]["peak"] == 140
    assert save["mb_per_second"] == 20 and save["loop_text_bytes"] == 190
    assert save["memory"]["shared_execution_allocated_bytes"]["peak"] == 70
    assert w["supervisor"]["running_ns"] == 26
    review.rebuild(archive, tmp_path / "again")
    assert "Eligible/page" in (tmp_path / "again/review.md").read_text()
    t["windows"][0]["draws"]["cross_admit"] += 1
    with pytest.raises(ValueError):
        review.validate(m, t)
    t["windows"][0]["draws"]["cross_admit"] -= 1
    t["windows"][0]["counters"]["cross_admit.eligible"] += 1
    with pytest.raises(ValueError):
        review.validate(m, t)
    rows[1]["profile_draws"]["report"] += 1
    assert "draws" not in profile_cli.report.training(rows)


def test_rebuild_verification_review_preserves_units_and_redacts_private_data(tmp_path, profile_cli):
    from fixtures.profile import published
    import profile_review as review

    m, tables = synthetic(review, 0)
    end = published(15, 3)
    end["verification"].update(dict(sql_claim_batches=2, sql_claim_items=6, sql_claim_ns=4000000,
                                    sql_claim_commit_ns=1000000, resident_hits=7, page_decodes=3,
                                    page_write_bytes=100, live_spills=1, sql_PRIVATE=9191919191))
    end["verification"].update({"rewrite.training.effects.fuel_triggered": 2,
                                "rewrite.maintenance.windows.invalid_change": 1,
                                "rewrite.training.effects.PRIVATE-canary": 99})
    w = profile_cli.report.training([published(), end])
    tables["windows"] = [review.window_record("system", w)]
    tables["opportunities"] = review.findings(tables["windows"])
    review.pack(tmp_path, m, tables)
    path = tmp_path / "review.zip"
    with ZipFile(path) as archive:
        for name in archive.namelist():
            raw = archive.read(name)
            for secret in (b"PRIVATE-canary", b"private.raw", b"secret_terms", b"9191919191"):
                assert secret not in raw
    summary = review.rebuild(path, tmp_path / "portable")
    report = summary["windows"]["system"]["verification"]
    assert report["net"] == -2 and report["rates"]["calls_per_check"] == 1.5
    assert report["rates"]["sql_claim_commit_ms_per_batch"] == .5
    assert report["rates"]["sql_claim_items_per_batch"] == 3
    assert report["rates"]["resident_hit_share"] == .7
    assert report["traffic"]["page_write_bytes"]["bytes_per_active_second"] == 20
    assert report["counters"]["rewrite.training.effects.fuel_triggered"] == 2
    assert report["counters"]["rewrite.maintenance.windows.invalid_change"] == 1
    assert summary["windows"]["system"]["first_ids"] == 2
    assert report["rates"]["first_current_per_1000_fits"] == 250
    assert report["rates"]["pairs_per_active_second"] == 16 / 5
    assert report["rates"]["sparse_per_check"] is None
    assert report["details"]["rare.reply_bytes"]["total"] == 8
    text = (tmp_path / "portable" / "review.md").read_text()
    assert "Original-source verification" in text and "scheduler ticks" in text
    m, tables = review.read(path)
    tables["windows"][0]["verification"]["changes"]["20-99"] += 1
    with pytest.raises(ValueError):
        review.validate(m, tables)


def test_feedback_keeps_prior_unused_and_withdrawn_offers_in_distinct_groups(profile_cli):
    import profile_workload as workload

    offers = {"old": 1, "PRIVATE-a": 10, "b": 12, "c": 19, "d": 22, "later": 41}
    def window(*events):
        return workload.offer_cohort(offers, [("old", 12), *events], {"b": 20},
                                     start_ns=10, end_ns=40)

    sparse = window(("c", 21), ("c", 25), ("d", 43))
    assert "PRIVATE" not in str(sparse)
    assert sparse["offered"] == 4 and sparse["served"] == sparse["repeated"] == 1
    assert sparse["served_fraction"] == .25
    assert sparse["prior_offers"] == sparse["prior_used"] == 1
    assert sparse["withdrawn"] == 1 and sparse["remaining"] == 3
    assert sparse["oldest_wait_ns"] == 30
    full = window(("PRIVATE-a", 13), ("d", 35), ("c", 23))
    half = window(("c", 21), ("PRIVATE-a", 15))
    assert workload.compare_feedback(half, full)["median_ns"] == [5, 4]
    assert workload.compare_feedback(full, sparse)["median_ns"] is None
    assert workload.compare_feedback(full, window())["median_ns"] is None
    assert workload.compare_feedback(half, dict(full, horizon_ns=100))["comparable"] is False
    other = workload.offer_cohort(dict(offers, e=15), [], {}, start_ns=10, end_ns=40)
    assert not workload.compare_feedback(other, full)["comparable"]
    with pytest.raises(ValueError):
        window(("c", 17))
    with pytest.raises(ValueError):
        window(("unknown", 17))
    empty = workload.offer_cohort({}, [], {}, start_ns=10, end_ns=40)
    assert empty["served_fraction"] is None and empty["oldest_wait_ns"] is None
    with pytest.raises(ValueError):
        workload.offer_cohort({}, [], {}, start_ns=10, end_ns=10)


def test_fresh_resolutions_survive_shared_arithmetic_and_counts_are_separate(profile_cli):
    import profile_workload as workload
    from fixtures.profile import published

    opening, closing = published(), published(15, 2)
    opening["verification"].update(new_verdicts=0, new_eligible=0, service_group=0, retries=0)
    closing["verification"].update(new_verdicts=17, new_eligible=4, service_group=3, retries=5)
    q = workload.verification([opening, closing])
    r = workload.verification_summary(q, 5)["rates"]
    assert r["resolved_per_active_hour"] == 17 * 720
    assert r["pairs_per_resolved"] == 8 / 17
    assert q["counters"]["reused"] == 1 and q["counters"]["retries"] == 5
    assert q["counters"]["service_group"] == 3
    assert workload.verification_summary(q, 0)["rates"]["resolved_per_active_hour"] is None
    q["counters"]["new_verdicts"] = q["counters"]["new_eligible"] = 0
    r = workload.verification_summary(q, 5)["rates"]
    assert r["resolved_per_active_hour"] == 0 and r["pairs_per_resolved"] is None
    legacy = workload.verification([published(), published(15, 2)])
    assert workload.verification_summary(legacy, 5)["rates"]["resolved_per_active_hour"] is None


def test_faster_median_cannot_mask_lost_service_order_reversal_or_growing_backlog(profile_cli):
    import profile_workload as workload

    def cohort(delay, n=4):
        offers = {str(i): 0 for i in range(4)}
        uses = [(str(i), delay) for i in range(n)]
        return workload.offer_cohort(offers, uses, {}, start_ns=0, end_ns=100)
    reference, candidate = cohort(10), cohort(6)
    base = dict(order_changes=[.2, .1], service_rates=[100, 99], backlog_deltas=[0, 0],
                rate_variation=2, served_variation=.02)
    def reasons(current=candidate, **kwargs):
        return workload.compare_feedback(reference, current, **(base | kwargs))["limitations"]
    assert not reasons()
    assert reasons(order_changes=[.1, -.1]) == ["order reversal"]
    assert reasons(cohort(1, 2)) == ["lower served fraction"]
    assert reasons(service_rates=[100, 90]) == ["lower recipient rate"]
    assert reasons(backlog_deltas=[-2, 4]) == ["growing backlog"]
