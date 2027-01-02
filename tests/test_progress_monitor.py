import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys

from fixtures.drivers import next_page


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"


def sample(elapsed, long, medium, short, submissions, run_id="one", *, matches=0, extensions=0):
    return dict(elapsed_seconds=elapsed, run_id=run_id, save_generation=95, model_version=100,
                qualified_entries_by_band={"20-99": short, "100-999": medium, "1000-10001": long},
                qualification_bands={"20-99": 9000, "100-999": 8000, "1000-10001": 7000, "below-20": 5000},
                sequences_solved=long + medium + short, full_matches=matches, possible_extensions=extensions,
                visible_terms_matched=submissions,
                training_metrics={"optimizer_steps": submissions // 10},
                verified_structures=333, pending_by_stage={"fast": 9}, active_workers=[{}],
                proposal_sources={"model": {"submitted": submissions}, "unattributed": {"submitted": 1}})


def test_attach_uses_existing_container_and_reports_interval_rates(tmp_path):
    podman = tmp_path / "podman"
    podman.write_text('#!/bin/sh\n[ "$*" = "logs --follow --tail 1 custom-name" ] || exit 52\ncat\n')
    podman.chmod(0o755)
    reports = [sample(300, 1000, 200, 10, 1500, matches=307), sample(330, 1001, 200, 10, 1550, matches=307),
               sample(375, 1002, 201, 11, 1650, matches=309, extensions=1),
               sample(390, 1002, 201, 11, 1665, matches=309, extensions=1)]
    reports[1]["extra"] = "x" * 90000  # A single full diagnostic report can span several pipe reads.
    env = dict(os.environ, PATH=str(tmp_path) + ":" + os.environ["PATH"], OEIS_CONTAINER="custom-name",
               OEIS_CATALOG=str(tmp_path / "does-not-exist"))
    result = subprocess.run([SCRIPTS / "run-hip.sh", "--monitor"], env=env, text=True, capture_output=True,
                            input="\n".join(map(json.dumps, reports)), check=True)
    assert "\033" not in result.stdout
    frames = result.stdout.split("OEIS discovery")[1:]
    assert len(frames) == 3  # First, first report past a minute, final partial window.
    def row(frame, label):
        return next(line for line in frame.splitlines() if line.startswith(label))[len(label):].split()
    assert row(frames[0], "Qualified 1,000–10,001 terms") == ["1,000", "—", "—", "—"]
    assert row(frames[1], "Qualified 1,000–10,001 terms") == ["1,002", "+2", "96.0/h", "96.0/h"]
    assert row(frames[1], "Qualified 100–999 terms") == ["201", "+1", "48.0/h", "48.0/h"]
    assert row(frames[1], "Qualified 20–99 terms") == ["11", "+1", "48.0/h", "48.0/h"]
    assert row(frames[1], "Full matches") == ["309", "+2", "96.0/h", "96.0/h"]
    assert row(frames[1], "Possible extensions") == ["1", "+1", "48.0/h", "48.0/h"]
    assert row(frames[1], "Sequences solved") == ["1,214", "+4", "192.0/h", "192.0/h"]
    assert row(frames[1], "Sequence visits") == ["1,650", "+150", "2.0/s", "2.0/s"]
    assert row(frames[1], "Proposals submitted") == ["1,651", "+150", "2.0/s", "2.0/s"]
    assert row(frames[2], "Qualified 1,000–10,001 terms") == ["1,002", "+0", "0.0/h", "80.0/h"]
    assert row(frames[2], "Optimizer steps") == ["166", "+1", "0.1/s", "0.2/s"]


def test_silent_stream_and_reset_do_not_invent_rates(monkeypatch):
    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["monitor"]
    tick = [0]
    def events(stream, timeout):
        old = sample(100, 2839, 584, 25, 480794768)
        del old["full_matches"], old["possible_extensions"]
        yield json.dumps(old).encode()
        tick[0] += 65
        assert timeout() <= 0
        yield None
        yield json.dumps(sample(10, 1, 0, 0, 2, "restored")).encode()
    monkeypatch.setitem(monitor.__globals__, "read_stream", events)
    monkeypatch.setattr(monitor.__globals__["time"], "monotonic", lambda: tick[0])
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("COLUMNS", "46")
    monkeypatch.delenv("NO_COLOR", raising=False)

    class Terminal(io.StringIO):
        def isatty(self):
            return True

    for no_color in (False, True):
        if no_color:
            monkeypatch.setenv("NO_COLOR", "1")
        out = Terminal()
        monitor(None, out)
        view = out.getvalue()
        assert ("\033[1;32m" in view) != no_color
        assert "Watch avg" not in view and "Rate" in view
        assert "No new report received for 65s" in view
        if no_color:
            tier = next(line for line in view.splitlines() if line.startswith("Qualified 1,000–10,001 terms"))
            assert len(tier) <= 46 and tier.split()[-2:] == ["2,839", "—"]
            for label in ("Full matches", "Possible extensions"):
                assert next(line for line in view.splitlines() if line.startswith(label)).split()[-2:] == ["—", "—"]
        last = view.split("OEIS discovery")[-1]
        assert "Window 0s" in last and "0.0/h" not in last


def test_active_window_uses_first_events_only():
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    def row(n):
        return dict(sample(n*10, 0, 0, n, n*100),
                    discovery_clock=dict(active_seconds=n*5, save_stalls=n,
                                         scope="incl saves", from_generation=1),
                    discovery_events=dict(first_ids=n, first_by_band={"20-99": n},
                                          first_by_source={"model": n},
                                          first_by_route={"original": n}))
    lines = frame(row(1), row(2), row(3), 0, False)
    assert "First IDs 1" in lines and "IDs/active h 720" in lines
    assert "Proposals/active s 20" in lines


def test_terminal_redraw_counts_wrapped_lines_without_color_codes(monkeypatch):
    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["monitor"]
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("COLUMNS", "80")
    monkeypatch.setenv("LINES", "50")
    monkeypatch.setitem(monitor.__globals__, "read_stream",
                        lambda *_: (json.dumps(sample(n, 0, 0, 0, 0)) for n in (0, 60)))
    monkeypatch.setitem(monitor.__globals__, "frame",
                        lambda *_: ["\033[1;31m" + "a"*78 + "\033[0m", "b"*170])
    out = io.StringIO()
    out.isatty = lambda: True
    monitor(None, out)
    assert "\033[4F\033[J" in out.getvalue()


def test_queue_samples_include_batches_and_reset_between_runs(monkeypatch):
    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["monitor"]

    def report(seconds, waiting=2, busy=1, run="a"):
        return dict(sample(seconds, 1, 2, 3, 4, run), fast_workers=2, solver_workers=4, check_workers=3,
                    pending_by_stage=dict(fast=waiting+busy*8, solver=5, stateful=1, visible=12, admit=5, cross_admit=3),
                    queued_by_stage=dict(fast=waiting, solver=2, stateful=0, visible=4, admit=5, cross_admit=0),
                    active_workers=[dict(stage="fast")]*busy + [dict(stage=s) for s in
                                    ("solver", "stateful", "visible", "cross_admit")],
                    proposal_deferrals=seconds*2, proposal_deferral_seconds=seconds*.25)

    reports = [report(0), report(30, 14, 2), report(60), report(62, 10, 2), report(0, 0, 0, "b")]
    monkeypatch.setitem(monitor.__globals__, "read_stream", lambda *_: map(json.dumps, reports))
    out = io.StringIO()
    monitor(None, out)
    start, window, reset = out.getvalue().split("OEIS discovery")[1:]
    assert "Proposal waits" not in start and "Proposal waits" not in reset
    assert "Proposal waits   120   15.0s (25%)" in window
    assert "Score 12  Direct 5  Cross 3  Loop 1" in window
    assert "Sampled" in window and "Service" not in window
    assert "Fast 1/2 2 8 10 75% 14" in " ".join(window.split())
    assert "Solver 2/4 2 4 6 50% 2" in " ".join(window.split())
    assert "Check 2/3 9 11 20 67% 9" in " ".join(window.split())
    assert "Fast 0/2 0 0 0 — —" in " ".join(reset.split())


def test_idle_snapshot_can_follow_busy_slot_time():
    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))

    def row(seconds, capacity, assigned, service, session=10):
        counters = dict(capacity_ns=capacity, assigned_ns=assigned, service_ns=service)
        return dict(sample(seconds, 1, 2, 3, 4), fast_workers=2, active_workers=[],
                    queued_by_stage={"fast": 9}, worker_occupancy=dict(session_start_ns=session,
                                                                      pools={"fast": counters}))

    first = row(10, 30, 20, 10)
    last = row(70, 150, 110, 70)
    for width in (80, 46):
        lines = monitor["frame"](first, first, last, 0, False, width=width,
                                 samples=[monitor["queue_snapshot"](last)])
        fast = next(line for line in lines if line.startswith("Fast"))
        assert len(fast) <= width
        assert fast.split() == ["Fast", "0/2", "9", "0", "9", "75.0%", "50.0%"] + (["9"] if width == 80 else [])
    for updated in (first, row(70, 150, 110, 70, session=11), row(70, 150, 10, 10)):
        assert monitor["occupancy_window"](first, updated) == {}
    for service in (5, 101):
        assert monitor["occupancy_window"](first, row(70, 150, 110, service)) == {
            "fast": dict(assigned=.75, service=None)}


def test_older_reports_never_infer_queue_depth_from_slot_counts():
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    old = dict(sample(10, 1, 2, 3, 4), fast_workers=2, active_workers=[dict(stage="fast")])
    lines = frame(old, old, old, 0, False, width=46)
    fast = next(line for line in lines if line.startswith("Fast"))
    assert fast.split() == ["Fast", "1/2", "—", "—", "9", "—"] and len(fast) <= 46


def test_live_progress_exposes_waiting_work_without_diagnostic_timing(catalog, tmp_path, capsys):
    from contextlib import closing
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(30)]})
    with closing(Run(root, tmp_path / "state", "cpu", fast_workers=1)) as run:
        prompt = next_page(run)[0]
        for _ in range(10):
            run.submit(prompt, "(program (return $index))")
        run.workers.dispatch()
        run.report()
        row = json.loads(capsys.readouterr().out.splitlines()[-1])
        assert row["queued_by_stage"]["fast"] == 2 and row["pending_by_stage"]["fast"] == 10
        assert len(row["active_workers"]) == 1 and "worker_handoffs" not in row
        fast = row["worker_occupancy"]["pools"]["fast"]
        assert fast["capacity_ns"] >= fast["assigned_ns"] > 0
        assert 0 <= fast["service_ns"] <= fast["assigned_ns"]
        assert row["worker_pools"] == {str(s.process.pid): s.lane for s in run.workers.slots}
        assert row["monotonic_ns"] > 0 and row["unix_ns"] > 0
        run.report(run.progress())
        final = json.loads(capsys.readouterr().out.splitlines()[-1])
        assert not {"queued_by_stage", "worker_pools", "worker_occupancy"}.intersection(final)
        assert final["monotonic_ns"] >= row["monotonic_ns"]


def test_monitor_distinguishes_historical_failures():
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    first = dict(sample(10, 1, 2, 3, 4), worker_failures=5562)
    end = dict(first, elapsed_seconds=20, worker_failures=5571,
               worker_failure_causes=dict(from_generation=1, solver_wall_timeout=5571))
    report = "\n".join(frame(first, first, end, 0, False, width=160))
    assert "5,571 (+9 this window)" in report
    assert "solver_wall_timeout=5571" in report and "from_generation" not in report


def test_worker_deadlines_and_errors_show_only_new_incidents_in_rates():
    worker_lines = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["worker_lines"]
    counters = dict(from_generation=1, solver_wall_timeout=5513, handler_error=44, worker_loss=5)
    first = dict(sample(10, 1, 2, 3, 4), worker_failures=5562, worker_failure_causes=counters)
    end = dict(first, elapsed_seconds=70, worker_failures=5571,
               worker_failure_causes=dict(counters, solver_wall_timeout=5522))
    lines = [" ".join(line.split()) for line in worker_lines(end, first)]
    assert lines[:2] == ["Worker failures to date 5,571 (+9 this window)",
                         "Deadline solver_wall_timeout=5522 +9 this window 540.0/h"]
    assert "Error handler_error=44 +0 this window 0.0/h" in lines
    assert "Error worker_loss=5 +0 this window 0.0/h" in lines
    assert all(len(line) <= 46 for line in worker_lines(end, first, compact=True))
    for baseline in (None, end, dict(first, worker_failure_causes=dict(counters, from_generation=2)),
                     dict(first, worker_failure_causes=dict(counters, worker_loss=6))):
        assert all("/h" not in line for line in worker_lines(end, baseline))


def test_pool_windows_and_failures():
    scripts = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))
    scale = dict(split=[2, 13, 14], budget=30, settled=True, elapsed_s=42., reason="stable")
    assert "2/13/14   ·   budget 30   ·   stable after 42.0s" in scripts["worker_lines"]({"worker_scaling": scale})[0]
    row = sample(20, 1, 2, 3, 4)
    report = dict(split=[2, 16, 12], cap=8,
                  pools=dict(solver=dict(queue_end=3, pending=5, busy_worker_s=8, p95_wait_ms=9.1,
                                         failures=dict(solver_wall_timeout=2, worker_loss=1)),
                             check=dict(queue_end=1, pending=2, busy_worker_s=4, p95_wait_ms=None,
                                        failures=dict(handler_error=3))))
    row["worker_handoffs"] = report
    lines = "\n".join(scripts["frame"](row, row, row, 0, False))
    for part in ("2/16/12", "cap 8", "solver_wall_timeout=2", "worker_loss=1", "handler_error=3",
                 "9.1 ms", "5 pending"):
        assert part in lines


def test_monitor_reports_offsetting_counter_reset():
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    def endpoint(n, model, other):
        r = sample(n*10, 0, 0, n, model)
        r["proposal_sources"]["unattributed"]["submitted"] = other
        return dict(r, discovery_clock=dict(active_seconds=n*5, save_stalls=n, scope="incl saves", from_generation=1),
                    discovery_events=dict(first_ids=n, first_by_band={"20-99": n},
                    first_by_source={"model": n}, first_by_route={"original": n}))
    a, b = endpoint(1, 20, 2), endpoint(2, 0, 24)
    assert "Discovery window reset" in frame(a, a, b, 0, False)


def test_rewrite_alerts_distinguish_numeric_from_resource_failures():
    before = sys.path.copy()
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    assert sys.path == before
    row = sample(20, 1, 2, 3, 4)
    saved = dict(generation=3, attempts=10, comparisons=10, rejected=2, inconclusive=0,
                 alerts=dict(numeric_disagreement=0, resource_exhaustion=2),
                 by_reason=dict(value_to_fuel_exhausted=2), by_rule=dict(select=dict(rejected=2, inconclusive=0)))
    row["rewrite_metrics"] = saved
    lines = "\n".join(frame(row, row, row, 0, False))
    assert "G3 (saved)   10 compared" in lines and "ALERT  Resource exhaustion   2" in lines
    assert "Numeric disagreement" not in lines and "select=2" in lines
    row["pending_rewrite_metrics"] = dict(saved, generation=4, attempts=11, inconclusive=1, unchecked=57,
                                          alerts=dict(numeric_disagreement=1, resource_exhaustion=0))
    lines = "\n".join(frame(row, row, row, 0, False))
    assert "G4 (in progress)" in lines and "ALERT  Numeric disagreement   1" in lines
    assert "Attempts without comparison evidence   1" in lines
    assert "57 skipped" in lines


def test_current_rewrite_alerts_separate_rule_failures_and_fuel_effects():
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    row = sample(20, 1, 2, 3, 4)
    counters = dict(comparisons=4, reused=1, unavailable=0, visible_events=0,
                    effects=dict(fuel_triggered=2, fuel_resolved=3),
                    by_rule={"unused-local": dict(effects=dict(fuel_triggered=2))})
    row["rewrite_checks"] = {"training": counters}
    lines = "\n".join(frame(row, row, row, 0, False))
    assert "Rewrites (training)" in lines and "fuel_triggered=2" in lines and "fuel_resolved=3" in lines
    assert "unused-local" in lines and "ALERT" not in lines
    row["rewrite_checks"]["maintenance"] = dict(counters, effects={"invalid_change": 1})
    lines = "\n".join(frame(row, row, row, 0, False))
    assert "Rewrites (maintenance)" in lines and "ALERT" in lines and "invalid_change=1" in lines


def test_original_bands_measure_complete_sources_across_all_boundaries():
    from oeis_learn import qualification

    points = [19, 20, 99, 100, 999, 1000, 9999, 10000, 10001, 99999, 100000, 1578727]
    assert [qualification.current_band(n) for n in points] == [
        None, "20-99", "20-99", "100-999", "100-999", "1000-9999", "1000-9999",
        "10000-99999", "10000-99999", "10000-99999", "100000+", "100000+"]


def test_track_actual_entry_transitions_once_even_with_alternatives():
    from contextlib import closing
    from oeis_learn import _native, compact, qualification

    with closing(_native.Store(":memory:")) as db:
        db.executescript(compact.CURRENT_SCHEMA)
        db.executescript("""
            INSERT INTO recipient_sources VALUES('A','[]','{}'),('B','[]','{}');
            INSERT INTO fitted_evaluations VALUES('a','v','p','r','{}','t'),('b','v','p','r','{}','t'),
                                                  ('c','v','p','r','{}','t');
            INSERT INTO fitted_proposals SELECT id,id,'{}' FROM fitted_evaluations;
            INSERT INTO recipient_verdicts VALUES
                ('a','a','A','a','{"matched":10000,"held_out":1,"eligible":true}','d'),
                ('b','b','A','b','{"matched":99,"held_out":1,"eligible":true}','d'),
                ('c','c','B','c','{"matched":100000,"held_out":1,"eligible":true}','d');
            INSERT INTO current_examples VALUES('A','s','b'),('B','s','c');
        """)
        with compact.publication_transaction(db), qualification.track_bands(db, ["A", "A", "B"]):
            db.execute("INSERT INTO membership_events VALUES('a','withdrawal','a',1),('c','withdrawal','c',1)")
            db.execute("DELETE FROM current_examples WHERE entry='B'")
        assert dict(db.execute("SELECT * FROM qualification_changes")) == dict(losses=1, reclassifications=1)
        with compact.publication_transaction(db), qualification.track_bands(db, ["A"]):
            db.execute("INSERT OR IGNORE INTO recipient_verdicts SELECT * FROM recipient_verdicts WHERE id='b'")
        assert dict(db.execute("SELECT * FROM qualification_changes")) == dict(losses=1, reclassifications=1)


def original_sample(elapsed, books=(5, 4, 3, 2, 1), *, pairs=20, losses=1, moves=0):
    bands = dict(zip(("20-99", "100-999", "1000-9999", "10000-99999", "100000+"), books, strict=True))
    return dict(elapsed_seconds=elapsed, qualified_entries_by_band=bands, sequences_solved=sum(books),
                qualification_policy="oeis-original-pairs/v4", run_id="one", policy_epoch=3, catalog_snapshot="abc",
                membership_generation=7, verification=dict(pairs=pairs, positions=10, pending=4, parked=2,
                    oldest_age=23, pending_checks=33, first_current=16, losses=losses, reclassifications=moves))


def test_current_intervals_use_signed_counts_and_actual_pair_rates(monkeypatch):
    from oeis_learn.discovery_windows import verification_window

    old = original_sample(4)
    newer = original_sample(79, (4, 4, 2, 3, 1), pairs=320, losses=2, moves=1)
    old["possible_extensions"], newer["possible_extensions"] = 5, 4
    newer["verification"].update(pending_audits=3, extension_calls=8, extension_reused=4, extension_failures=1)
    delta = verification_window(old, newer)
    assert delta["seconds"] == 75 and delta["pairs"] == 300 and delta["pairs_per_second"] == 4
    assert delta["changes"] == {"20-99": -1, "100-999": 0, "1000-9999": -1, "10000-99999": 1, "100000+": 0}
    assert delta["losses"] == 1 and delta["reclassifications"] == 1 and delta["first_current"] == 0
    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["monitor"]
    monkeypatch.setitem(monitor.__globals__, "read_stream", lambda *_: map(json.dumps, [old, newer]))
    out = io.StringIO()
    monitor(None, out)
    _, start, end = out.getvalue().split("OEIS discovery")
    assert "1,000–10,001" not in start and "Window 75s" in end

    def row(label):
        return next(line[len(label):].split() for line in end.splitlines() if line.startswith(label))

    assert row("Qualified 100,000+ terms") == ["1", "+0", "0.0/h", "0.0/h"]
    assert row("Qualified 10,000–99,999 terms") == ["3", "+1", "48.0/h", "48.0/h"]
    assert row("Qualified 1,000–9,999 terms") == ["2", "-1", "-48.0/h", "-48.0/h"]
    assert row("Sequences solved") == ["14", "-1", "-48.0/h", "-48.0/h"]
    assert row("Possible extensions") == ["4", "-1", "-48.0/h", "-48.0/h"]
    assert "Extension calls 8   ·   reused 4   ·   failed 1" in end
    assert row("Pairs checked") == ["320", "+300", "4.0/s", "4.0/s"]
    assert row("Reclassified IDs")[1] == "+1" and row("Lost IDs")[1] == "+1"
    assert "Pending checks 33" in end and "parked 2" in end and "23 ticks" in end
    assert "background audits 3" in end and "background audits" not in start


def test_reporting_epochs_and_resets_cannot_mix_v4_and_capped_samples(monkeypatch):
    import pytest
    from oeis_learn.discovery_windows import verification_window

    monitor = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["monitor"]
    old = original_sample(10)
    for end in (dict(original_sample(80), policy_epoch=4),
                dict(original_sample(80), catalog_snapshot="def"),
                dict(original_sample(80), membership_generation=6),
                original_sample(80, pairs=2), original_sample(80, losses=0),
                sample(80, 9, 8, 7, 6)):
        with pytest.raises(ValueError):
            verification_window(old, end)
        monkeypatch.setitem(monitor.__globals__, "read_stream", lambda *_: map(json.dumps, [old, end]))
        out = io.StringIO()
        monitor(None, out)
        _, first, second = out.getvalue().split("OEIS discovery")
        assert "Window 0s" in second and "0.0/h" not in second
        assert "100,000+ terms" in first and ("1,000–10,001" in second) == ("verification" not in end)
    assert verification_window(old, old)["pairs_per_second"] is None


def test_service_window_rates_omit_missing_periods_and_reject_reset():
    import pytest
    from oeis_learn.discovery_windows import verification_window

    old, new = original_sample(2), original_sample(12)
    fields = dict(work_added=10, work_removed=5, work_parked=3, work_reactivated=1, programs=4)
    for row in (old, new):
        row["verification"].update(active_bytes=128, bytes=512, runnable=2)
    new["verification"].update(fields, pending_repairs=2)
    assert "work_parked" not in verification_window(old, new)
    old["verification"].update({k: 1 for k in fields}, pending_repairs=3)
    window = verification_window(old, new)
    assert window["work_parked"] == 2 and window["pending_repairs"] == -1
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    rendered = str(frame(old, old, new, False, False))
    assert "parked 0.20/s" in rendered and "reactivated 0.00/s" in rendered
    new["verification"]["work_reactivated"] = 0
    with pytest.raises(ValueError, match="reset"):
        verification_window(old, new)


def test_coordinator_state_reports_blockers_and_delivery_without_tracing():
    from oeis_learn.discovery_windows import coordinator_state

    backlog = dict(parked=2, pending=4, leased=1, pending_checks=16, pending_visible=1, pending_repairs=1)
    assert coordinator_state(backlog, {}, False, False) == "repairing"
    assert coordinator_state(backlog, {}, True, False) == "draining"
    assert coordinator_state(backlog, {}, False, True) == "storage full"
    backlog.update(pending=2, leased=0, pending_visible=0, pending_repairs=0)
    assert coordinator_state(backlog, {}, True, False) == "suspended"
    backlog.update(parked=0, pending=0)
    assert coordinator_state(backlog, {}, True, False) == "drained"
    assert coordinator_state(backlog, {}, False, False) == "idle"
    assert coordinator_state(backlog, {"fast": 1}, False, False) == "working"
    backlog.update(pending=1)
    assert coordinator_state(backlog, {}, False, False) == "waiting for capacity"


def test_detailed_worker_display_reads_current_and_historical_reports():
    from types import SimpleNamespace

    from oeis_learn.handoffs import Handoffs

    render = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["worker_lines"]
    pool = SimpleNamespace(slots=[], queue_depths=lambda: {})
    report = Handoffs(detailed=True).snapshot(pool)
    lines = render({"worker_handoffs": report})
    assert lines[0] == "Workers 0/0/0"
    for lane in report["pools"]:
        assert any(line.startswith(f"{lane}   0 pending") for line in lines)
    old = render({"worker_handoffs": dict(report, cap=4)})
    assert old == [lines[0] + "   ·   cross cap 4", *lines[1:]]
    assert not render({})


def test_live_service_moves_and_waiters_use_comparable_observations():
    from oeis_learn.discovery_windows import verification_window

    old = original_sample(1)
    new = original_sample(61)
    for row, increase in ((old, 0), (new, 2)):
        row["worker_scaling"] = dict(policy="continuing/v1", split=[2, 5 - increase, 2 + increase],
                                     budget=9, ceiling=16, windows=[dict(reason="transfer")],
                                     events={"transfer": increase})
        row["verification"].update(screen_owners=1+increase, screen_attachments=7+increase, origin_jobs=1,
                                    check_claims=2+increase, oldest_claims=2, charged_ns=increase*10**9,
                                    claims=15+increase, claim_session=1, empty_claims=increase,
                                    empty_claim_ns=increase*10**6,
                                    pending_screen_waiters=3-increase, pending_recipients=5,
                                    assigned_recipients=2, leased_peers=1, recipient_wait_ticks=17)
        row["training_metrics"] = dict(optimizer_steps=3+increase, rotation_opportunities=1+increase)
    new["learning_exposure"] = {"opening": dict(offered=3, sampled=2, used=2, recurrent=1)}
    frame = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    result = "\n".join(frame(old, old, new, 0, False))
    for text in ("2/3/4", "2 transfers", "Screen owners +2", "attachments +2", "extra origin jobs +0",
                 "Visible waiters 1", "charged 2.00 worker-s", "recipient 17 ticks", "Learning updates 2",
                 "backlog opportunities 2", "Learning opening", "1 recurrent", "2 empty polls in 0.002s"):
        assert text in result
    assert verification_window(old, new)["pending_screen_waiters"] == -2
    new["verification"]["claim_session"] = 2
    assert "empty_claims" not in verification_window(old, new)
    earlier = original_sample(1)
    legacy = "\n".join(frame(earlier, earlier, new, 0, False))
    assert "Screen owners +" not in legacy and "charged " not in legacy


def test_actions_follow_live_pressure_and_do_not_infer_blockers_from_old_totals():
    from oeis_learn.discovery_windows import next_actions

    row = original_sample(80)
    row["verification"].update(fuel_exhausted=20, pressure_events=70, worker_failure=8, stale=12)
    assert not list(next_actions(row))
    row["verification"].update(pending_unavailable=2, pending_stale=1, pending_fuel_exhausted=5,
                               pending_memory_exhausted=2, pending_worker_failure=4, pending_interrupted=1,
                               pending_storage_pressure=1, pending_screen_waiters=5)
    row.update(waiting_fits=4, intake_wait="solver", reviews=[{"state": "paused"}])
    notes = list(next_actions(row))
    assert len(notes) == 7
    assert any("pinned source" in s and "--retry-verification" in s for s in notes)
    for action in ("--extra-fuel-tiers", "Check failures", "Free disk", "owning screen",
                   "solver", "Resume the review"):
        assert any(action in s for s in notes)
    row["next_actions"] = notes
    screen = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))["frame"]
    narrow = screen(row, row, row, 0, False, width=46)
    assert all(len(s) <= 46 for s in narrow)
    assert "--retry-verification" in " ".join(narrow)


def test_five_band_minute_reports_keep_grants_and_spend_separate_across_recovery(monkeypatch):
    script = runpy.run_path(str(SCRIPTS / "monitor-progress.py"))
    reports = []
    for elapsed, session, spend in ((0, 1, 1), (59, 1, 80), (60, 1, 81), (100, 2, 300), (160, 2, 350)):
        sample = original_sample(elapsed)
        sample["verification"].update(fuel=spend, tier_64000000=spend // 10, first_historical=2,
                                      pending_executions=7, ready_executions=1, improvement=5, repeat=20)
        sample["worker_occupancy"] = dict(session_start_ns=session, pools={})
        sample.update(model_version=11, save_generation=session, fast_workers=2, solver_workers=2, check_workers=1)
        reports.append(sample)
    monitor = script["monitor"]
    monkeypatch.setitem(monitor.__globals__, "read_stream", lambda *_: map(json.dumps, reports))
    out = io.StringIO()
    monitor(None, out)
    first, minute, restart, end = out.getvalue().split("OEIS discovery")[1:]
    assert "Fuel spent" not in first and "Fuel spent" not in restart
    assert "Fuel spent 80 this window" in minute and "8 at 64,000,000" in minute
    assert "Fuel spent 50 this window" in end and "350 total" in end
    for key in ("20–99 terms", "100–999 terms", "1,000–9,999 terms", "10,000–99,999 terms",
                "100,000+ terms", "First current IDs", "First historical IDs", "Improvements",
                "Repeat links", "G2", "model 11", "Active executions 7", "Fixed workers 2/2/1"):
        assert key in end
