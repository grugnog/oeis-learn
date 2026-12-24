import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys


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
        prompt = run.page()[0]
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
