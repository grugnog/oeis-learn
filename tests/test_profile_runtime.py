"""Coordinator measurements must leave live work and saved continuation unchanged."""

import json

import pytest

from fixtures.drivers import drain_run, next_page
from oeis_learn.run import Run


@pytest.fixture
def stopped_profile(tmp_path, catalog):
    """An actual publication, including a buffered page and a qualified item."""
    root = catalog({f"A{i:06}": [(j, j) for j in range(100)] for i in range(1, 10)})
    state = tmp_path / "state"
    with Run(root, state, "cpu", seed=11, archive_transfer=True) as run:
        run.submit(next_page(run)[0], "(program (return $index))")
        drain_run(run)
        run.decode_pages()
    return state, root


def test_coordinator_times_nested_work_and_the_next_input(monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import timing

    clock = [100, 10]
    monkeypatch.setattr(timing, "time", SimpleNamespace(
        monotonic_ns=lambda: clock[0], thread_time_ns=lambda: clock[1]))
    times = timing.CoordinatorTiming(True)
    markers = []
    times.mark = markers.append
    with times.span("optimizer"):
        clock[:] = [110, 13]
        times.optimizer_returned()
    with times.span("worker_poll"):
        clock[:] = [113, 15]
        with times.span("worker_select"):
            clock[:] = [123, 16]
            interim = times.snapshot()
            assert interim["input_gaps"] == 0
            clock[:] = [128, 17]
    with times.span("upload_input"):
        clock[:] = [131, 19]
        times.first_input()
        times.first_input()  # Only the first transfer closes the gap.
        clock[:] = [134, 20]
    result = times.snapshot()
    assert result["phase_ns"]["worker_poll"] == [3, 2]
    assert result["phase_ns"]["worker_select"] == [15, 2]
    gap = result["longest_input_gap"]
    assert (gap["start_ns"], gap["end_ns"], gap["wall_ns"], gap["cpu_ns"]) == (110, 131, 21, 6)
    assert sum(v[0] for v in gap["phases"].values()) == 21
    assert gap["phases"] == result["input_gap_phase_ns"]
    assert markers == [b"oeis.optimizer_return", b"oeis.first_input"]
    assert times.snapshot()["longest_input_gap"] is None
    with times.span("catalog_read"):
        clock[:] = [1_000_000_136, 40]
    assert times.snapshot()["slow"][-1] == dict(phase="catalog_read", start_ns=134, end_ns=clock[0], cpu_ns=20)


def test_live_timing_covers_update_to_next_batch_without_persisting(catalog, tmp_path, monkeypatch, capsys):
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    monkeypatch.setenv("OEIS_PHASE_TIMING", "1")
    with Run(root, tmp_path / "timed", "cpu", seed=7) as run:
        prompt = next_page(run)[0]
        run.submit(prompt, "(program (return $index))")
        drain_run(run)
        run.update_learner(1)
        run.decode_pages()
        run.save()
        run.report()
        progress = json.loads(capsys.readouterr().out.splitlines()[-1])
        times = progress["coordinator_timing"]
        assert times["counters"]["measured_sample_batches"] >= 1
        assert times["counters"]["decode_finished_rows"] > 0
        assert times["sampled_shapes"]["inference_memory"]["version"] == run.writer.version
        assert times["counters"]["bundle_written_bytes"] > 0
        assert times["input_gaps"] > 0
        assert times["input_gap_phase_ns"]["catalog_read"][0] > 0
        assert times["phase_ns"]["prepare_input"][0] > 0
        for phase in ("encode", "sample", "serialize_bundle", "bundle_hash", "compact_weights", "commit_generation"):
            assert times["phase_ns"][phase][0] > 0
        assert times["longest_input_gap"]["end_ns"] <= times["monotonic_ns"]
    assert "coordinator_timing" not in saved_status(tmp_path / "timed")


def test_coordinator_watchdog_and_slow_gc_are_scoped(monkeypatch):
    from threading import Thread
    from types import SimpleNamespace
    from oeis_learn import timing

    now = [10, 1]
    calls = []
    callbacks = []
    monkeypatch.setattr(timing, "gc", SimpleNamespace(callbacks=callbacks))
    monkeypatch.setattr(timing, "time", SimpleNamespace(
        monotonic_ns=lambda: now[0], thread_time_ns=lambda: now[1]))
    monkeypatch.setattr(timing.faulthandler, "dump_traceback_later", lambda timeout: calls.append(timeout))
    monkeypatch.setattr(timing.faulthandler, "cancel_dump_traceback_later", lambda: calls.append("cancel"))
    times = timing.CoordinatorTiming(True)

    def collect():
        observe = callbacks[-1]
        observe("start", {"generation": 2})
        now[:] = [1_000_000_011, 8]
        observe("stop", {"generation": 2, "collected": 3, "uncollectable": 0})

    with pytest.raises(RuntimeError), times.watch_stalls(), times.span("catalog_read"):
        helper = Thread(target=collect)
        helper.start()
        helper.join()
        short_start, _ = now
        callbacks[-1]("start", {"generation": 2})
        now[:] = [short_start + 10, 16]
        callbacks[-1]("stop", {"generation": 2, "collected": 1, "uncollectable": 0})
        times.heartbeat()
        raise RuntimeError("stop capture")
    assert callbacks == [] and calls == [10, 10, "cancel"]
    slow = [span for span in times.slow if span["phase"] == "gc"]
    assert slow == [dict(phase="gc", during="catalog_read", generation=2,
                         start_ns=10, end_ns=short_start, cpu_ns=7, native_tid=helper.native_id,
                         collected=3, uncollectable=0)]
    assert times.snapshot()["full_gc"] == dict(collections=2, wall_ns=now[0] - 10, cpu_ns=15,
                                              collected=4, uncollectable=0)


def test_profile_fixed_continuation(stopped_profile, tmp_path, monkeypatch):
    import random
    import shutil
    from contextlib import closing
    from unittest.mock import patch
    from fixtures.decoder import run_state, evidence_seals

    state, root = stopped_profile
    receipts = []
    original = random.getstate()
    for mode in ("0", "summary", "1"):
        monkeypatch.setenv("OEIS_PHASE_TIMING", mode)
        monkeypatch.setenv("OEIS_HANDOFF_METRICS", str(int(mode == "1")))
        dest = shutil.copytree(state, tmp_path / mode)
        def open_run():
            return Run(root, dest, "cpu", fast_workers=1, solver_workers=1, check_workers=1,
                       archive_transfer=True)
        random.setstate(original)
        rows = []
        def record(prompt, structure, *args, source, **kw):
            rows.append((source, prompt["entry"], structure, args, run.proposal_version))
        with closing(open_run()) as run:
            assert run.timing.enabled == (mode != "0")
            with patch.object(run, "propose", record):
                run.release_page()
                drain_run(run)
            for component in ("draws", "edits", "novelty", "submit"):
                assert (run.timing.counters["proposal." + component + ".wall_ns"] > 0) == (mode == "1")
            run.update_learner(1)
            receipt = [run_state(run), list(run.decoded_pages), run.workers.pending(), run.current_discovery.report()]
            assert "coordinator_timing" not in run.progress()
            run.save()
        with closing(open_run()) as run:
            assert run_state(run) == receipt[0]
            with patch.object(run, "propose", record):
                while run.decoded_pages:
                    run.release_page()
                run.decode_pages()
                run.release_page()
            receipts.append((receipt, rows, run_state(run), evidence_seals(run), run.current_discovery.report()))
    assert receipts[0] == receipts[1] == receipts[2]


def test_profile_summary_gc_and_intervals():
    import gc
    from oeis_learn.timing import CoordinatorTiming
    timer = CoordinatorTiming("summary")
    with timer.watch_stalls():
        assert not timer.watchdog
        with timer.span("parent"):
            with timer.span("child"):
                gc.collect()
        timer.optimizer_returned()
        row = timer.snapshot()
    assert sum(row["calls"]["parent"]["bins"]) == 1
    assert row["gc_main_ns"]["child"][0] > 0
    full = next(g for g in row["recent_gc"] if g["generation"] == 2)
    assert full["owner"] and full["collected"] >= 0 and full["phase"] == "child"
    assert row["gap_open"]
    assert sum(n[0] for n in row["phase_ns"].values()) == row["monotonic_ns"]-row["session_start_ns"]


def test_profile_snapshot_during_first_collection_in_phase():
    import gc
    from oeis_learn.timing import CoordinatorTiming

    class CollectOnCopy(list):
        def copy(self):
            gc.collect(0)
            return super().copy()

    timer = CoordinatorTiming("summary")
    timer.gc_main["decode"] = CollectOnCopy([3, 2])
    # Force the first collection in "other" to happen inside the snapshot.
    enabled = gc.isenabled()
    gc.disable()
    try:
        with timer.watch_stalls():
            first = timer.snapshot()
            second = timer.snapshot()
    finally:
        if enabled:
            gc.enable()
    assert first["gc_main_ns"] == {"decode": [3, 2]}
    assert "other" in second["gc_main_ns"]
    timer.gc_main["decode"][0] += 1
    assert second["gc_main_ns"]["decode"] == [3, 2]


def test_profile_publication_after_return():
    from oeis_learn.timing import CoordinatorTiming
    t = CoordinatorTiming("summary")
    with t.checkpoint(7):
        with t.span("commit_generation"):
            pass
    snap = t.snapshot()["publications"][0]
    assert snap["generation"] == 7 and snap["next_update_ns"] is None
    assert snap["phases"]["commit_generation"][0] > 0
    t.optimizer_returned()
    assert t.snapshot()["publications"][0]["next_update_ns"] >= snap["end_ns"]


def test_only_profile_snapshots_read_process_clock(monkeypatch):
    from oeis_learn import timing

    calls = []
    monkeypatch.setattr(timing.time, "process_time_ns", lambda: calls.append(1) or 77)
    default = timing.CoordinatorTiming()
    with default.span("evaluation"):
        assert not default.details and default.solver is None
    assert not calls and not default.calls and not default.totals
    measured = timing.CoordinatorTiming("summary")
    assert not measured.details and measured.snapshot()["process_cpu_ns"] == 77


def test_coordinator_clock_includes_helpers_once_and_does_not_invent_worker_zero(profile_cli):
    from fixtures.profile import NS, published
    import profile_review as review
    import profile_workload as workload

    rows = [published(10, 1), published(15, 2)]
    for i, row in enumerate(rows):
        row["verification"].update(new_verdicts=i*10, service_group=i*2)
        row["coordinator_timing"] = dict(
            session_start_ns=NS, monotonic_ns=row["monotonic_ns"], process_cpu_ns=(i+1)*4*NS,
            phase_ns={"worker_poll": [i*NS, i*NS//2], "publish": [i*NS, i*NS//2],
                      "backward": [i*3*NS, i*NS]},
            counters={}, input_gap_phase_ns={}, full_gc={}, input_gaps=0,
            publications=[dict(generation=8, start_ns=11*NS, end_ns=12*NS)] if i else [])
    rows[1]["evaluation_profile"]["group.completion_to_commit_ns"] = dict(
        count=1, max=8, total=8, bins={"4": 1})
    timing = rows[1]["coordinator_timing"]
    def summarize():
        w = review.window_record("system", profile_cli.report.training(rows))
        workload.describe(w, {"supervisor": {"running_ns": NS}, "helper": {"running_ns": NS}},
                          {"diagnostics": [], "timeline": []})
        return w["coordination"]
    observed = summarize()
    assert observed["process_cpu_ns"] == 4*NS and observed["owner_cpu_ns"] == 2*NS
    assert observed["cpu_seconds_per_1000_resolved"] is None
    assert observed["missing_completion_stamps"] == 1
    for i, row in enumerate(rows):
        row["coordinator_timing"]["shifted_cpu_ns"] = i*NS
    observed = summarize()
    assert observed["cpu_seconds_per_1000_resolved"] == 500
    assert observed["charged_cpu_ns"] == 5*NS
    timing["monotonic_ns"] = 10*NS
    with pytest.raises(ValueError, match="clock"):
        summarize()
    timing["monotonic_ns"] = 15*NS
    timing["phase_ns"]["worker_poll"][0] += 1
    with pytest.raises(ValueError, match="phase"):
        summarize()


def test_model_and_worker_intersection_count_each_interval_once(profile_cli):
    overlap = profile_cli.report.intersection_ns
    model = [(1, 10), (4, 7), (12, 20)]
    service = [(0, 5), (8, 14), (16, 17)]
    assert overlap(model, service, (2, 16)) == 7
    assert overlap(model, [(10, 12)], (2, 16)) == 0
    assert overlap([], service, (2, 16)) is None
    with pytest.raises(ValueError):
        overlap([(2, 1)], service, (2, 16))
    assert profile_cli.report.scheduler(dict(start=2), dict(start=3), 100) is None


def test_qualification_trial_is_private_reusable_and_sealed(tmp_path, stopped_profile, profile_cli):
    from argparse import Namespace
    from zipfile import ZipFile
    import profile_qualification as trial
    import profile_capture as host
    from profile_recovery import read

    state, catalog = stopped_profile
    with Run(catalog, state, "cpu") as run:
        run.decode_pages()
    args = Namespace(state=state, catalog=catalog, device="cpu", output=tmp_path/"study",
                     render_node=None, seconds=2, warmup_seconds=0)
    original = host.files_digest(state, [p for p in state.rglob("*") if p.is_file()])
    trial.collect(profile_cli, args)
    with ZipFile(args.output/"review.zip") as z:
        assert z.namelist() == ["study.json"]
        raw = z.read("study.json")
        assert str(tmp_path).encode() not in raw
        report = json.loads(raw)
    assert len(report["inventory"]["generations"]) == 2
    assert [r["arm"] for r in report["completed"]] == ["direct", "integrated"]
    assert all(r["after"] > r["before"] and r["window"]["active_seconds"] > 0
               for r in report["completed"])
    assert report["completed"][0]["before"] == report["completed"][1]["before"]
    for row in report["completed"]:
        assert row["state_bytes"][0] > 0 and row["state_bytes"][1] > 0
        assert "measure" in row["storage"] and "python" in row["versions"]
        assert "by_need" in row["window"]["qualification_service"]
        assert "eligible_seconds" in row["window"]["learning_exposure"][-1]["opening"]
    assert original == host.files_digest(state, [p for p in state.rglob("*") if p.is_file()])
    manifest = read(args.output/"manifest.json")
    trial.collect(profile_cli, args)
    assert read(args.output/"manifest.json") == manifest
    args.seconds += 1
    with pytest.raises(ValueError, match="changed"):
        trial.collect(profile_cli, args)
    args.seconds -= 1
    (args.output / manifest["completed"]["integrated"]["path"] / "result.json").write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        trial.collect(profile_cli, args)


def test_qualification_clone_preserves_transition_receipts(tmp_path, stopped_profile, profile_cli):
    from oeis_learn import consolidate
    from profile_capture import committed_files
    state, _ = stopped_profile
    receipts = {state / name for name in (consolidate.MAP, consolidate.RECEIPT)}
    for path in receipts:
        path.write_text("placeholder")
    _, paths = committed_files(state)
    assert receipts <= set(paths)
