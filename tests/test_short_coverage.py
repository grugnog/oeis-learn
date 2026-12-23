"""Replay admission under controlled arrivals and both actual schedulers."""

import json
from collections import Counter
from contextlib import closing, nullcontext
from time import monotonic_ns
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from assessment.short import application, coverage, report
from assessment.trial_workers import echo
from oeis_learn.native_workers import NativeWorkers
from oeis_learn.run import Run
from oeis_learn.workers import Workers


def _replay(manager, *, drain, observe=True):
    # Keep the owner and scheduler real. Only the offered matches and the
    # exact points at which the worker replies become visible are scripted.
    with closing(
        manager(None, handler=echo, fast_workers=1, solver_workers=1, check_workers=2)
    ) as pool:
        app = Run.__new__(Run)
        app.workers = pool
        app.timing = SimpleNamespace(enabled=True, counters=Counter(), handoffs=None)
        app.tags = SimpleNamespace(milestones={})
        app.archive = SimpleNamespace(examples={"old": 1})
        app.probed_layouts, app.ordinal, app.match_metrics = {}, 0, Counter()
        app.recipient_audits = {k: Counter() for k in ("reserved", "general")}
        app.record_visible = lambda *args: None
        pool._send = lambda *args: None
        frames = []
        witness = coverage.AuditWindow()

        def finish():
            while pool.depth():
                pool.dispatch()
                for slot in pool.slots:
                    if not slot.active:
                        continue
                    job = slot.active[0]
                    pool.receive(slot, "started", job["cursor"], monotonic_ns())
                    pool.receive(slot, "done", [None], monotonic_ns())
                    frames.append((job["cursor"], pool.depth(), sorted(pool.reserved_recipients)))

        with witness.observe(app) if observe else nullcontext():
            for i, (length, names) in enumerate(
                [
                    (8, list("abcdef")),  # four admitted, two beyond fanout
                    (8, list("abghij")),  # pending duplicates, two general openings
                    (20, ["old", "k", "l", "m"]),  # priority, then a full queue
                    (20, ["n", "k"]),
                ]
            ):
                terms = [(str(i), "0") for i in range(length)]
                probe = dict(hits=[(terms, names)], layouts={})
                job = dict(
                    cursor=i,
                    prompt=dict(entry="src", revision="r"),
                    fit=dict(structure="sample", assignment=[]),
                )
                app.accept_hits(job, "exe", probe, [])
                frames.append((dict(app.match_metrics), pool.depth(), list(pool.pending())))
                if drain:
                    finish()
            finish()
        assert not pool.pending_audits and not pool.reserved_recipients
        assert "receive" not in vars(pool) and "accept_hits" not in vars(app)
        return frames, app.match_metrics, witness


def test_equal_event_admission_and_different_completion_cadence():
    for drain in (False, True):
        reference, _, _ = _replay(Workers, drain=drain, observe=False)
        for manager in (Workers, NativeWorkers):
            frames, counts, window = _replay(manager, drain=drain)
            assert frames == reference
            assert len(window.waits["cross_admit"]) == counts["checks_submitted"]
            assert counts["exact_hits"] == 18
            if drain:
                assert counts["checks_submitted"] == 14
                assert counts["capacity_skips"] == 0
            else:
                assert counts["checks_submitted"] == 8
                assert counts["pending_skips"] == 3
                assert counts["fanout_skips"] == 2
                assert counts["capacity_skips"] == 5
                assert window.blocked == {
                    "general_only": 2,
                    "full": 3,
                    "reserve_eligible": 2,
                }


def test_wait_crosses_warmup_and_requeue_without_resetting_arrival():
    win = coverage.AuditWindow()
    pool = Workers.__new__(Workers)
    pool.pending_audits = Counter()
    pool.reserved_recipients = set()
    job = {"cursor": 5}
    slot = SimpleNamespace(stage="admit", active=[job])
    app = SimpleNamespace(workers=pool, accept_hits=None)
    pool.receive = lambda *args: None
    with win.observe(app), patch.object(coverage, "monotonic_ns", return_value=31):
        pool.track_audit("admit", job, 1)
        win.begin()
        pool.receive(slot, "started", 5, 80)
        pool.track_audit("admit", job, -1)
        pool.track_audit("admit", {"cursor": 8}, -1)  # restored, unknown arrival
        assert win.waits["admit"] == [49] and win.unknown["admit"] == 1
        win.begin()
        assert not win.waits["admit"] and not win.unknown["admit"]


@pytest.mark.parametrize("manager", ["python", "rust"])
def test_live_window_reconciles_opportunities_and_waits(trial_source, manager):
    arm = dict(
        manager=manager,
        runtime="reference",
        split=[1, 1, 2],
        warmup=4,
        pages=20,
        coverage=True,
    )
    metrics = application.run(trial_source.clone(manager), trial_source.catalog, arm, device="cpu")
    report.validate_coverage(metrics)
    data = metrics["coverage"]
    assert sum(data["cross_depth_ns"]) == metrics["ns"]
    for stage in ("admit", "cross_admit"):
        assert data["work"][stage].get("published", 0) == metrics["stages"][stage]["published"]
    assert data["matching"]["checks_submitted"] == metrics["stages"]["cross_admit"]["entered"]
    assert data["wait_ns"]["admit"][0] + data["wait_ns"]["cross_admit"][0] > 0
    assert "A000" not in json.dumps(data)
    data["matching"]["exact_hits"] += 1
    with pytest.raises(ValueError, match="coverage"):
        report.validate_coverage(metrics)


def test_independent_capacity_and_clock_attribution():
    window = coverage.AuditWindow()
    window.begin(20, 6)
    window.advance(25, 1)
    window.advance(28, 1)
    window.advance(40, -1)
    window.advance(45, 0)
    assert window.depth == 7
    assert window.depth_ns == [0] * 6 + [5, 8, 12]


def test_temporary_retry_overflow_uses_full_depth_bucket():
    window = coverage.AuditWindow()
    window.begin(100, 8)
    window.advance(104, 1)
    window.advance(110, -1)
    window.advance(112, -1)
    assert window.depth_ns == [0] * 8 + [12]
    assert window.depth == 7


def _sample():
    stage = dict(
        residual=0,
        entered=1,
        exited=1,
        opening=0,
        closing=0,
        completed=1,
        failed=0,
        lost=0,
        timeout=0,
        published=1,
    )
    audits = ("admit", "cross_admit")
    return dict(
        opening="c" * 64,
        proposals=10,
        completed=2,
        optimizer_steps=4,
        ns=100,
        start_ns=15,
        end_ns=115,
        pages=14,
        page_ns=[14, 1, 2, 3, 4],
        replacements=0,
        worker_failures=0,
        stages={s: stage.copy() for s in audits},
        coverage=dict(
            matching=dict(
                checks_submitted=1,
                checks_completed=1,
                exact_hits=2,
                pending_skips=0,
                fanout_skips=1,
                capacity_skips=0,
            ),
            blocked=dict(general_only=0, full=0, reserve_eligible=0),
            lanes=dict(
                general=dict(submitted=1, completed=1, published=1),
                reserved=dict(published=0),
            ),
            hit_probes=1,
            retries=dict(fast=1, solver=0),
            wait_ns={s: [1, 4, 4, 4, 4] for s in audits},
            unknown_waits={s: 0 for s in audits},
            work={s: dict(published=1) for s in audits},
            cross_depth_ns=[50, 50] + [0] * 7,
        ),
    )


def test_combined_reader_rejects_lost_work_and_different_opening(tmp_path):
    from copy import deepcopy

    plan = report.schedule("combined", pages=14)
    # Reuse counts while varying duration. This must change per-second
    # rates without changing per-page coverage.
    sample = _sample()
    rows = []
    for arm in plan["arms"]:
        m = deepcopy(sample)
        m.update({k: arm[k] for k in ("manager", "runtime", "split", "warmup")})
        rows.append(dict(name=arm["name"], metrics=m, attempt=1, wall_s=4.0))
    path = tmp_path / "review.zip"

    def write():
        return report.write(path, "a" * 64, plan, rows, True, "b" * 40)

    result = write()
    assert report.read(path) == result and result["complete"]
    for pair in ("F/A", "F/E", "F/B", "I/H", "I/F", "I/A"):
        gains = result["comparisons"][pair]
        assert gains["cross_per_page_gain"] == gains["direct_per_s_gain"] == [0, 0]
        assert gains["direct_p95_ns_change"] == [0, 0]
    m = rows[-1]["metrics"]
    m["ns"] *= 2
    m["coverage"]["cross_depth_ns"][0] += 100
    m["end_ns"] = m["start_ns"] + m["ns"]
    gains = write()["comparisons"]["F/A"]
    assert gains["cross_per_s_gain"] == [0, 1]
    assert gains["cross_per_page_gain"] == [0, 0]
    m["coverage"]["wait_ns"]["admit"] = [0] * 5
    m["coverage"]["unknown_waits"]["admit"] = 1
    assert write()["comparisons"]["F/A"]["direct_p95_ns_change"] == [0, None]
    m["opening"] = "0" * 64
    with pytest.raises(ValueError, match="opening"):
        write()
    rows.pop()
    assert not write()["complete"]
    m = rows[-1]["metrics"]
    m["stages"]["cross_admit"]["entered"] += 1
    with pytest.raises(ValueError, match="coverage"):
        write()
    m["stages"]["cross_admit"]["entered"] -= 1
    del m["coverage"]
    with pytest.raises(ValueError, match="coverage"):
        write()


def test_live_solver_rates_use_publications_and_reject_wrong_policy():
    plan = report.schedule("combined", pages=14, compare_solvers=True)
    arms = [a for a in plan["arms"] if a.get("variant") in ("A", "F")]
    results = {}
    for arm in arms:
        m = _sample()
        m.update({k: arm[k] for k in ("manager", "runtime", "split", "warmup", "solver")})
        m["coverage"]["work"]["admit"]["eligible"] = int(arm["variant"] == "F")
        m["coverage"]["work"]["cross_admit"]["eligible"] = 1
        results[arm["name"]] = m
    changes = report.compare(arms, results)["F/A"]
    assert changes["direct_qualified_share_delta"] == [1, 1]
    assert changes["cross_qualified_per_s_gain"] == [0, 0]
    assert changes["direct_qualified_per_s_gain"] == [None, None]
    m["coverage"]["work"]["admit"]["eligible"] = 2
    with pytest.raises(ValueError, match="qualification"):
        report.compare(arms, results)
    m["coverage"]["work"]["admit"]["eligible"] = 0
    m["solver"] = "cv100_z3"
    with pytest.raises(ValueError, match="solver"):
        report.compare(arms, results)


def test_tail_split_uses_the_same_slow_jobs(monkeypatch):
    from assessment.short.latency import validate_delay

    window = coverage.AuditWindow(delay=True)
    pool = SimpleNamespace(track_audit=lambda *a: None, receive=lambda *a: None,
                           publish_audit=lambda *a: None)
    app = SimpleNamespace(workers=pool, accept_hits=lambda *args: None)
    slot = SimpleNamespace(stage="admit", active=[{}])
    monkeypatch.setattr(coverage, "monotonic_ns", lambda: 100)
    with window.observe(app):
        for assigned, started in [(108, 110), (102, 120), (None, 117)]:
            slot.assigned_at = assigned
            pool.track_audit("admit", slot.active[0], 1)
            pool.receive(slot, "started", None, started)
            pool.track_audit("admit", slot.active[0], -1)
    waits = {s: coverage.summary_ns(window.waits[s]) for s in coverage.AUDITS}
    delay = {s: window._delay(s, waits[s]) for s in coverage.AUDITS}
    assert delay["admit"]["tail"] == [1, 2, 18]
    assert delay["admit"]["unknown"] == 1
    validate_delay(dict(wait_ns=waits, delay=delay))
    delay["admit"]["tail"][1] = 8
    with pytest.raises(ValueError):
        validate_delay(dict(wait_ns=waits, delay=delay))
