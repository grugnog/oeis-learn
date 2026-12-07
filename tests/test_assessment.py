import json
import os
import runpy
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import torch

from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.state import saved_status
from oeis_learn.writer import VOCAB

COLLECTOR = Path(__file__).resolve().parents[1] / "assessment/collector.py"
IDENTITY = "(program (return $index))"


def json_file(path, value):
    path.write_text(json.dumps(value) + "\n")
    return path


def jsonl(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    return path


def collect(*args, env=None, cwd=None, check=True):
    result = subprocess.run([sys.executable, str(COLLECTOR), *map(str, args)], env=env, cwd=cwd,
                            text=True, capture_output=True, timeout=90)
    if check:
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    assert result.returncode != 0
    return result


def test_offline_capture_summarizes_recipients_and_last_sibling(tmp_path):
    tags = dict(run_id="run", capture_id="capture")
    json_file(tmp_path / "status.json", dict(tags, reason="time_limit"))
    batch = dict(tags, worker="worker", batch=1)

    def event(kind, ns, **fields):
        return dict(batch, event=kind, ns=ns, **fields)

    traces = [
        event("dispatch", 10, members=[dict(cursor=1, enqueued_ns=None), dict(cursor=2, enqueued_ns=5)]),
        event("worker_received", 11),
        event("native_start", 12, cursor=1), event("native_finish", 14, cursor=1),
        event("native_start", 15, cursor=2), event("native_finish", 20, cursor=2),
        event("collected", 35, cursor=1, success=True), event("collected", 36, cursor=2, success=True),
        event("free", 36, eligible=False), event("ready", 46), event("next_dispatch", 63),
        dict(tags, event="coordinator", activity="decoding", start_ns=50, ns=61),
    ]
    jsonl(tmp_path / "trace.jsonl", traces)
    hit = dict(disposition="capacity_skips", entry="A000001", archived=False, visible=20, exact=20)
    other = dict(hit, entry="A000002", archived=True)
    probes = [
        dict(tags, complete=True, unexamined=48, matches=[hit, other]),
        dict(tags, complete=True, alternate_probes=1, matches=[hit]),
        dict(tags, complete=False, matches=[dict(hit, entry="A000003")]),
    ]
    path = jsonl(tmp_path / "hits.jsonl", probes)
    with path.open("a") as stream:
        stream.write('{"partial":')
    summary = collect("--summarize-capture", tmp_path)
    fast = summary["fast"]
    assert summary["status_available"] and fast["complete_batches"] == fast["complete_members"] == 1
    assert fast["batches"][0]["empty_queue_ns"] == 10 and not fast["batches"][0]["members"][0]["complete"]
    # The longer collection wait belongs to a sibling with no recorded enqueue.
    assert (fast["largest_interval"]["cursor"], fast["largest_interval"]["elapsed_ns"]) == (1, 21)
    assert fast["largest_complete_interval"] == fast["largest_ready_refill"]
    assert fast["largest_ready_refill"]["elapsed_ns"] == 17
    assert fast["largest_ready_refill"]["coordinator_overlap_ns"] == {"decoding": 11}
    assert fast["largest_interval"]["coordinator_majority_span"] is None
    assert fast["largest_complete_interval"]["coordinator_majority_span"] == {"activity": "decoding", "overlap_ns": 11}
    counts = summary["recipients"]
    assert (counts["complete_probes"], counts["incomplete_probes"], counts["unexamined_members"]) == (2, 2, 48)
    assert (counts["capacity_skip_events"], counts["distinct_capacity_skipped_ids"],
            counts["distinct_unarchived_20_of_20_ids"], counts["alternate_layout_probes"]) == (3, 2, 1, 1)

    traces.insert(-2, event("empty", 60))
    jsonl(tmp_path / "trace.jsonl", traces)
    (tmp_path / "status.json").unlink()
    interrupted = collect("--summarize-capture", tmp_path)
    assert not interrupted["status_available"] and interrupted["fast"]["complete_batches"] == 0
    assert interrupted["fast"]["largest_complete_interval"] is None
    assert interrupted["fast"]["largest_ready_refill"] is None


def test_one_measured_span_can_identify_the_activity_with_an_incomplete_capture(tmp_path):
    tags = dict(run_id="run", capture_id="capture")
    json_file(tmp_path / "status.json", dict(tags, reason="time_limit", started_ns=0, stopped_ns=100,
                                              coordinator_spans_enqueued=4))
    trace = [dict(tags, worker="slot", batch=1, event=event, ns=ns, **fields) for event, ns, fields in (
        ("dispatch", 60, {"members": [{"cursor": 1, "enqueued_ns": 10}]}), ("worker_received", 61, {}),
        ("native_start", 62, {"cursor": 1}), ("native_finish", 63, {"cursor": 1}),
        ("collected", 64, {"cursor": 1, "success": True}), ("free", 64, {"eligible": True}),
        ("next_dispatch", 65, {}),
    )]
    span = dict(tags, event="coordinator", activity="training", start_ns=20, ns=55)
    jsonl(tmp_path / "trace.jsonl", trace + [span])
    fast = collect("--summarize-capture", tmp_path)["fast"]
    joined = fast["largest_complete_interval"]
    assert fast["coordinator_spans_recorded"] == 1
    assert not fast["coordinator_activity_complete"] and not joined["coordinator_activity_complete"]
    assert joined["coordinator_majority_span"] == {"activity": "training", "overlap_ns": 35}
    assert fast["largest_ready_refill"]["coordinator_majority_span"] is None

    # Half the interval, even if a record is duplicated, cannot establish a majority.
    half = dict(span, ns=45)
    jsonl(tmp_path / "trace.jsonl", trace + [half, half])
    assert collect("--summarize-capture", tmp_path)["fast"]["largest_complete_interval"]["coordinator_majority_span"] is None
    jsonl(tmp_path / "trace.jsonl", trace + [span, dict(span, activity="decoding")])
    assert collect("--summarize-capture", tmp_path)["fast"]["largest_complete_interval"]["coordinator_majority_span"] is None


def test_capture_summary_counts_selected_probes_that_never_commit(tmp_path, monkeypatch):
    import time
    from threading import Event

    from assessment import collector
    from oeis_learn import assessment

    committed, release = Event(), Event()
    write = assessment.append_record

    def blocked(path, data, deadline):
        result = write(path, data, deadline)
        committed.set()
        assert release.wait(8)
        return result

    monkeypatch.setattr(assessment, "append_record", blocked)
    capture = assessment.Capture(tmp_path / "capture", "run", "revision", seconds=1)
    try:
        assert capture.ready.wait(5)
        for cursor in (1, 2):
            assert capture.select_recipient_probe()
            hit = dict(entry=f"A{cursor:06d}", archived=False, visible=20, exact=20, disposition="capacity_skips")
            assert capture.stream("hits.jsonl", dict(cursor=cursor, complete=True, matches=[hit]))
        assert committed.wait(5)
        time.sleep(assessment.before(capture.deadline_ns))
    finally:
        release.set()
        capture.close()

    counts = collector.summarize_capture(capture.path)["recipients"]
    assert (counts["sampled_probes"], counts["complete_probes"], counts["incomplete_probes"]) == (2, 1, 1)
    assert (counts["capacity_skip_events"], counts["distinct_capacity_skipped_ids"],
            counts["distinct_unarchived_20_of_20_ids"]) == (1, 1, 1)


def test_capture_keeps_a_polling_span_crossing_its_cutoff(tmp_path):
    import time

    from assessment import collector
    from oeis_learn.assessment import Capture
    from oeis_learn.workers import Workers

    capture = Capture(tmp_path / "capture", "run", "revision", seconds=1)
    try:
        assert capture.ready.wait(5)

        def trace(event, **fields):
            assert capture.stream("trace.jsonl", dict(event=event, ns=time.monotonic_ns(),
                                                     worker="worker", batch=1, **fields))

        with Workers.span(SimpleNamespace(capture=capture), "polling"):
            trace("dispatch", members=[dict(cursor=1, enqueued_ns=time.monotonic_ns())])
            trace("worker_received")
            trace("native_start", cursor=1)
            trace("native_finish", cursor=1)
            time.sleep(0.02)
            trace("collected", cursor=1, success=True)
            trace("free", eligible=True)
            trace("next_dispatch")
            capture.writer.join(5)
            assert not capture.writer.is_alive()
    finally:
        capture.close()

    report = collector.summarize_capture(capture.path)["fast"]
    assert report["complete_batches"] == 1
    largest = report["largest_interval"]
    assert largest["coordinator_activity_complete"]
    assert largest["coordinator_overlap_ns"] == {"polling": largest["elapsed_ns"]}

    (capture.path / "status.json").unlink()
    largest = collector.summarize_capture(capture.path)["fast"]["largest_interval"]
    assert not largest["coordinator_activity_complete"] and not largest["coordinator_overlap_ns"]


def test_external_status_comparison_keeps_independent_observations(tmp_path):
    def status(gen, seconds, first_full, completed):
        return dict(save_generation=gen, elapsed_seconds=seconds, solved_full=first_full,
                    run_id="run", catalog_revision="catalog", matching_metrics=completed,
                    strategy_metrics=dict(start_generation=1, first_full_by_route=dict(
                        original=0, cross_target=first_full, unknown=0)))

    opening = json_file(tmp_path / "before.json", status(44, 1, 0, {}))
    ending = json_file(tmp_path / "after.json", status(51, 101, 2, dict(checks_completed=110)))
    report = collect("--compare-status", opening, ending)
    assert report["full_per_hour"] == report["recipient_full_per_hour"] == 72
    assert report["full_per_million_submissions"] is report["recipient_full_per_1000_audits"] is None
    json_file(opening, status(44, 1, 0, dict(checks_completed=100)))
    assert collect("--compare-status", opening, ending)["recipient_full_per_1000_audits"] == 200


def test_rollout_decision_requires_the_measured_loss_limits(tmp_path):
    criteria = json_file(tmp_path / "criteria.json", dict(
        active_seconds=100, tolerance_seconds=2, meaningful_full_per_hour=1,
        max_original_full_per_hour_loss=2, max_old_target_loss=0.25, source_revision="revision",
    ))
    publications = [dict(generation=i, checkpoint_digest=f"digest-{i}", catalog_revision="catalog",
                         run_id="run", source_revision="revision") for i in range(1, 4)]
    windows = {}
    for i, arm in enumerate(("baseline", "trial")):
        windows[arm] = dict(seconds=100, mixed_settings=False, settings=[
            dict(settings=dict(discovery_policy=arm, solver_fit_seconds=30))],
            opening=publications[i], ending=publications[i+1], full_per_hour=10 + 3*i,
            original_full_per_hour=6 - i)
        json_file(tmp_path / f"{arm}-rates.json", windows[arm])
        json_file(tmp_path / f"{arm}-timing.json", dict(unprofiled=True, interruptions=0, image="image"))
    assert collect("--decide", tmp_path, criteria)["decision"] == "inconclusive"
    probe = dict(panel_publication=publications[0], arms=dict(
        baseline=dict(publication=publications[1], older=dict(mean_loss=2.0)),
        trial=dict(publication=publications[2], older=dict(mean_loss=2.25))))
    json_file(tmp_path / "frozen.json", probe)
    assert collect("--decide", tmp_path, criteria)["decision"] == "keep"
    probe["arms"]["trial"]["older"]["mean_loss"] = 2.26
    json_file(tmp_path / "frozen.json", probe)
    assert collect("--decide", tmp_path, criteria)["decision"] == "revert"
    probe["arms"]["trial"]["publication"] = publications[1]
    json_file(tmp_path / "frozen.json", probe)
    assert collect("--decide", tmp_path, criteria)["decision"] == "inconclusive"


def test_abnormal_frozen_arm_exit_stops_its_acknowledged_worker(tmp_path, monkeypatch):
    import signal
    import time

    module = runpy.run_path(str(COLLECTOR))
    run_arm = module["run_arm"]
    script = tmp_path / "scoring_arm.py"
    script.write_text("""
import json
import os
import signal
import sys
import time
from pathlib import Path
from oeis_learn.workers import start_slot

def block(reader, stage, jobs):
    time.sleep(30)
    return [None]

if __name__ == "__main__":
    _, _, _, model, directory, *_ = sys.argv
    cache = Path(directory)
    cache.mkdir()
    older = dict(group="older", entry="A000001", attempted=True, complete=True, loss=1.0)
    (cache / "older-A000001.json").write_text(json.dumps(older))
    fresh = dict(group="fresh", entry="A000002", draw=0, attempted=True, complete=False)
    row = cache / "fresh-A000002-0.json"
    row.write_text(json.dumps(fresh))
    if model == "killed":
        slot = start_slot("solver", None, block, lambda: None, 10)
        slot.requests.put(("solver", [{"cursor": 1}], None, {}))
        assert slot.replies.get(timeout=15)[0] == "started"
        (cache / "worker-pid").write_text(str(slot.process.pid))
        os.kill(os.getpid(), signal.SIGKILL)
    row.write_text(json.dumps(dict(fresh, complete=True, verified=False, live_state=False)))
""")
    monkeypatch.setitem(run_arm.__globals__, "__file__", str(script))
    first = tmp_path / "first"
    result = run_arm("panel", "killed", first, "snapshot", "panel")
    assert result["exit_code"] == -signal.SIGKILL and not result["interrupted"]
    pid = int((first / "worker-pid").read_text())

    def running():
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            return False

    try:
        limit = time.monotonic() + 3
        while running() and time.monotonic() < limit:
            time.sleep(0.01)
        assert not running()
    finally:
        if running():
            os.kill(pid, signal.SIGKILL)

    panel = dict(older=[dict(entry="A000001")], fresh=[dict(entry="A000002", draw_seeds=["0"])])
    summarize = module["arm_rows"]
    rows = summarize(panel, first, set(), {"A000002"})
    assert rows["older"]["completed"] == 1
    assert rows["fresh"]["all"]["attempted"] == 1 and rows["fresh"]["all"]["completed"] == 0
    second = tmp_path / "second"
    assert run_arm("panel", "healthy", second, "snapshot", "panel")["exit_code"] == 0
    assert summarize(panel, second, set(), {"A000002"})["fresh"]["all"]["verified_ids"] == 0


@pytest.mark.parametrize("stalled", ["audit", "witness"])
def test_frozen_draw_retries_only_the_unfinished_observation(catalog, tmp_path, monkeypatch, stalled):
    from assessment import collector
    from worker_fixture import stalled_frozen_stage

    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(100)]})
    prompt = json.loads(_native.CatalogReader(str(root)).prompt(entry))
    source = ("(program (local $b0 bigint) (local $c0 control) (loop $c0 (to_control $index) "
              "(set $b0 (add (get $b0) (int 1)))) (return (get $b0)))")
    cache, log = tmp_path / "cache", tmp_path / "stages"
    panel = dict(older=[], fresh=[dict(entry=entry, draw_seeds=["0"])])
    path = collector.case_path(cache, "fresh", panel["fresh"][0], 0)
    attempt = dict(group="fresh", entry=entry, draw=0, structure=source, attempted=True, complete=False)
    monkeypatch.setattr(collector, "candidate_stage", stalled_frozen_stage)
    monkeypatch.setenv("OEIS_TEST_FROZEN_STAGES", str(log))
    monkeypatch.setenv("OEIS_TEST_FROZEN_STALL", stalled)
    with collector.candidate_worker(root, 8) as check:
        collector.score_candidate(path, attempt, prompt, check)

    interrupted = collector.read(path)
    report = collector.arm_rows(panel, cache, set(), {entry})["fresh"]["all"]
    assert not interrupted["complete"] and interrupted["fit_outcome"] == "fitted"
    assert interrupted[f"{stalled}_cause"] == "solver_wall_timeout"
    assert report["attempted"] == 1 and report["completed"] == 0
    if stalled == "witness":
        assert interrupted["verified"] and interrupted["solution_kind"] == "full"
        assert report["verified_ids"] == report["full_verified_ids"] == 1
        assert report["live_state_draws"] is None
    else:
        assert interrupted["verified"] is None and report["verified_ids"] is None
        assert interrupted["live_state"] and report["live_state_draws"] == 1

    log.write_text("")
    monkeypatch.delenv("OEIS_TEST_FROZEN_STALL")
    with collector.candidate_worker(root, 8) as check:
        collector.score_candidate(path, interrupted, prompt, check)
    assert log.read_text().splitlines() == [stalled]
    report = collector.arm_rows(panel, cache, set(), {entry})["fresh"]["all"]
    assert report["completed"] == report["verified_ids"] == report["live_state_draws"] == 1


def test_offline_compact_validation_standalone_scoring_and_legacy_extraction(catalog, tmp_path):
    entry = "A000001"
    root = catalog({entry: [(i, i) for i in range(100)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu", seed=11, solver_workers=1, check_workers=1) as run:
        prompt, = run.page()
        run.submit(prompt, IDENTITY)
        run.drain()
        run.save()
        opening = saved_status(state)
    assert saved_status(state)["save_generation"] == 2
    status = json_file(tmp_path / "status.json", opening)
    compact = state / "model-00000001.pt"
    receipt = collect("--validate-model", compact, "--state", state)
    assert receipt["checkpoint_digest"] == opening["checkpoint_digest"]
    clean = tmp_path / "clean"
    clean.mkdir()
    shutil.copyfile(compact, clean / "model.pt")
    jsonl(clean / "prompts", [dict(entry=entry, visible=prompt["terms"], tokens=json.loads(_native.tokens(IDENTITY)))])
    expected = collect("--score-compact", "model.pt", "prompts", cwd=clean)
    assert expected["tokens"] > 0 and expected["loss"] > 0
    target = json.loads((clean / "prompts").read_text())
    from assessment.collector import publication_key
    from assessment.workstation_retention import compare, older_panel

    expected_panel = dict(publication=publication_key(opening), older=[target])
    assert older_panel(state, status) == expected_panel
    fixed_panel = json_file(clean / "retention.json", expected_panel)
    both = compare(fixed_panel, [(label, state, status) for label in ("opening", "ending")])
    assert both["change"]["older"] == {"token_accuracy": 0, "mean_token_loss": 0}
    fixed_panel.write_text(json.dumps(dict(publication=publication_key(opening), held_out=[target])))
    with pytest.raises(ValueError, match="held-out target"):
        compare(fixed_panel, [("opening", state, status)])
    alternate = dict(target, entry="A999999", visible=[[idx, str(int(value) + 1)] for idx, value in target["visible"]])
    panel = json_file(clean / "panel.json", dict(publication=receipt, older=[target, alternate]))
    paired = collect("--score-conditioning", "model.pt", "panel.json", cwd=clean)
    assert paired["snapshot_sha256"] == receipt["snapshot_sha256"]
    rows = paired["rows"]
    assert [(r["target_entry"], r["prompt_entry"], r["pairing"]) for r in rows] == [
        (entry, entry, "matched"), (entry, "A999999", "shuffled"),
        ("A999999", "A999999", "matched"), ("A999999", entry, "shuffled")]
    assert rows[0]["loss"] == expected["loss"] and rows[0]["correct"] == expected["correct"]
    json_file(panel, dict(publication=dict(receipt, run_id="other"), older=[target, alternate]))
    assert "different runs" in collect("--score-conditioning", "model.pt", "panel.json", cwd=clean, check=False).stderr

    data = torch.load(compact, weights_only=True)
    tensor = next(t for t in data["encoder"].values() if t.is_floating_point())
    tensor.view(torch.uint8).reshape(-1)[3].bitwise_xor_(0x80)
    torch.save(data, clean / "altered.pt")
    invalid = collect("--validate-model", clean / "altered.pt", "--state", state, check=False)
    assert "matching publication digest" in invalid.stderr

    with sqlite3.connect(state / "archive.sqlite") as db:
        db.execute("""UPDATE generations SET
            counts=json_remove(counts,'$.compact_weights_sha256'),
            summary=json_remove(summary,'$.compact_weights_sha256')""")
    copied = shutil.copyfile(state / "generation-00000001.pt", tmp_path / "legacy.pt")
    legacy = dict(opening)
    del legacy["checkpoint_digest"]
    status = json_file(status, legacy)
    extracted = collect("--extract-legacy", copied, clean / "extracted.pt", "--state", state,
                        "--baseline-status", status)
    assert extracted["extracted_from_checked_bundle"] and extracted["checkpoint_digest"] == receipt["checkpoint_digest"]
    reconstructed = collect("--score-compact", "extracted.pt", "prompts", cwd=clean)
    assert reconstructed["loss"] == expected["loss"] and reconstructed["correct"] == expected["correct"]
    conflict = json_file(tmp_path / "conflict.json", dict(legacy, checkpoint_digest="0" * 64))
    assert "status disagrees" in collect("--extract-legacy", copied, clean / "rejected.pt", "--state", state,
                                         "--baseline-status", conflict, check=False).stderr
    with Path(copied).open("ab") as stream:
        stream.write(b"changed")
    assert "digest differs" in collect("--extract-legacy", copied, clean / "rejected.pt", "--state", state,
                                     "--baseline-status", status, check=False).stderr


def test_stopped_export_accepts_real_sequential_saves_and_collector_receipts(catalog, tmp_path, monkeypatch):
    from assessment import collector
    from assessment.export_stopped import export

    old, fresh = "A000001", "A000002"
    root = catalog({old: [(i, i) for i in range(100)], fresh: [(i, i*i) for i in range(100)]})
    monkeypatch.setenv("OEIS_CATALOG", str(root))
    report, state = tmp_path / "report", tmp_path / "main"
    report.mkdir()
    anchor = report / "pre-trial-state"
    panel = report / "panel.json"
    endpoints = []
    models = []
    for label in ("maintenance", "baseline", "trial"):
        policy = "trial" if label == "trial" else "baseline"
        with Run(root, state, "cpu", discovery_policy=policy, fast_workers=1, solver_workers=1, check_workers=1) as run:
            if label == "maintenance":
                run.submit(json.loads(run.reader.prompt(old)), IDENTITY)
                run.drain(learn=False)
        status = saved_status(state)
        model = state / f"model-{status['save_generation']:08d}.pt"
        json_file(report / f"{label}-model.json", collector.validate_model(model, state))
        if label == "maintenance":
            opening = json_file(report / "baseline-start.json", status)
            excluded = jsonl(report / "g58.jsonl", [dict(entry=e) for e in sorted(collector.KNOWN_WITNESSES)])
            receipt = collector.freeze_panel(SimpleNamespace(seed="export-test", g58_panel=excluded, state=state,
                baseline_status=opening, old_limit=1, panel_size=1, panel_draws=1, panel_token_budget=4,
                panel_fit_seconds=1, freeze_panel=panel))
            json_file(report / "panel-receipt.json", receipt)
        else:
            start = json_file(report / f"{label}-opening.json", endpoints[-1])
            end = json_file(report / f"{label}-end.json", status)
            json_file(report / f"{label}-rates.json", collector.compare_status(start, end))
            json_file(report / f"{label}-timing.json", dict(unprofiled=True, image="test", interruptions=0))
            for suffix in ("first-live.json", "stop-trigger.json"):
                json_file(report / f"{label}-{suffix}", status)
            json_file(report / f"{label}.log", status)
            (report / f"{label}.log-exit").write_text("0")
            json_file(report / f"{label}-conditioning.json", collector.score_conditioning(model, panel))
            if label == "baseline":
                shutil.copytree(state, anchor)
                model = anchor / model.name
            models.append(model)
        endpoints.append(status)
    collector.compare_frozen(SimpleNamespace(compare_frozen=[panel, *models], baseline_state=anchor, trial_state=state,
                                             state=state, out=report, probe_cache=report / "probe-rows"))
    json_file(report / "trial-end.json.container", dict(Mounts=[dict(Destination="/catalog", Source=str(root))]))
    json_file(report / "criteria.json", dict(after_trial="stop_and_export", active_seconds=1, tolerance_seconds=60,
                                             source_revision=status["source_revision"], handoff_revision="test"))
    manifest = collector.read(export(report, state, report, 1_000_000) / "manifest.json")
    assert manifest["status"] == "complete" and not manifest["issues"]
    assert set(manifest["models"]) == {"opening", "baseline", "trial"}
    assert manifest["archive_counts"]["solved_full"] == 1


def test_stopped_frozen_forks_pair_draws_and_keep_completed_and_missing_rows(catalog, tmp_path, monkeypatch):
    from assessment.collector import candidate_stage

    old, miss, recipient, other = ("A000001", "A000002", "A000003", "A000004")
    historical = [
        "A003462", "A015528", "A019482", "A036999", "A047345", "A072265",
        "A168648", "A176737", "A198850", "A257113", "A288176", "A347478", "A099999",
    ]
    root = catalog({entry: [(i, i + int(entry == miss and i == 99)) for i in range(100)]
                    for entry in (old, miss, recipient, other, *historical)})
    baseline, trial = tmp_path / "baseline", tmp_path / "trial"
    with Run(root, baseline, "cpu", seed=19, solver_workers=1, check_workers=1) as run:
        prompt = json.loads(run.reader.prompt(old))
        run.submit(prompt, IDENTITY)
        run.drain(learn=False)
        with torch.no_grad():
            projection = run.writer.output[-1]
            projection.weight.zero_()
            projection.bias.fill_(-1000)
            for token in ("body", "return", "index", "eos"):
                projection.bias[VOCAB.index(token)] = 1000
    opening = json_file(tmp_path / "opening.json", saved_status(baseline))
    shutil.copytree(baseline, trial)
    for state, entry in ((baseline, recipient), (trial, other)):
        with Run(root, state, "cpu", solver_workers=1, check_workers=1) as run:
            run.submit(json.loads(run.reader.prompt(entry)), IDENTITY)
            run.drain(learn=False)
    env = dict(os.environ, OEIS_CATALOG=str(root))
    historical_panel = jsonl(tmp_path / "historical.jsonl", [dict(entry=entry) for entry in historical])
    panel = tmp_path / "panel.json"
    freeze_args = ("--freeze-panel", panel, "--state", baseline, "--baseline-status", opening, "--seed", "fresh-seed",
                   "--g58-panel", historical_panel, "--panel-size", 3, "--panel-draws", 1, "--old-limit", 2,
                   "--panel-token-budget", 4)
    receipt = collect(*freeze_args, env=env)
    frozen = json.loads(panel.read_text())
    assert receipt["generation"] == 1 and [r["entry"] for r in frozen["older"]] == [old]
    assert set(r["entry"] for r in frozen["fresh"]) == {miss, recipient, other}
    assert set(frozen["exclusions"]) == set(historical)

    missing_witness = jsonl(tmp_path / "partial-panel.jsonl",
                            [dict(entry=entry) for entry in historical if entry != "A015528"])
    rejected = collect(*freeze_args, "--g58-panel", missing_witness, env=env, check=False)
    assert "missing known witness IDs" in rejected.stderr

    newer = saved_status(baseline)
    spoof = json_file(tmp_path / "spoof.json", dict(newer, save_generation=1))
    rejected = collect(*freeze_args, "--baseline-status", spoof, env=env, check=False)
    assert "status disagrees" in rejected.stderr
    models = [s / "model-00000002.pt" for s in (baseline, trial)]
    out = tmp_path / "report"
    compare_args = ("--compare-frozen", panel, *models, "--baseline-state", baseline, "--trial-state", trial,
                    "--out", out)
    result = collect(*compare_args, env=env)
    left, right = (result["arms"][arm] for arm in ("baseline", "trial"))
    for row in left["fresh"]["rows"]:
        assert (row["visible_exact"], row["visible_total"], row["reserved_audit_attempted"]) == (20, 20, True)
    partial, = candidate_stage(None, "candidate", [dict(phase="audit",
        prompt=dict(terms=[["0", "0"], ["1", "2"]]), fit=dict(ground=IDENTITY))])
    assert partial == dict(visible_exact=1, visible_total=2, reserved_audit_attempted=False,
                           verified=False, solution_kind=None)
    assert left["older"]["mean_loss"] == right["older"]["mean_loss"]
    assert left["fresh"]["rows"] == right["fresh"]["rows"]
    assert result["ids_unarchived_at_both"] == [miss]
    for arm, discovered in ((left, recipient), (right, other)):
        assert arm["fresh"]["all"]["full_verified_ids"] == 2
        assert arm["fresh"]["archived"]["confirmed_verified_ids"] == [discovered]
        assert arm["fresh"]["archived_at_endpoint"] == [discovered]
        assert arm["fresh"]["unarchived_at_both"]["verified_ids"] == 0
        assert arm["fresh"]["unarchived_at_both"]["completed"] == 1

    left_cache = out / "probe-rows" / left["probe_cache_key"]
    collected = left_cache / f"fresh-{miss}-0.json"
    mtime = collected.stat().st_mtime_ns
    (left_cache / f"fresh-{recipient}-0.json").unlink()
    module = runpy.run_path(str(COLLECTOR))
    compare = module["compare_frozen"]
    monkeypatch.setenv("OEIS_CATALOG", str(root))
    monkeypatch.setitem(compare.__globals__, "run_arm", lambda *_: dict(exit_code=-9, interrupted=False))
    partial = compare(SimpleNamespace(compare_frozen=(panel, *models), baseline_state=baseline, trial_state=trial,
                                      state=None, out=out, probe_cache=None))
    partial_left = partial["arms"]["baseline"]["fresh"]
    assert partial_left["all"]["completed"] == partial_left["all"]["attempted"] == 2
    assert partial_left["all"]["verified_ids"] is None
    assert partial_left["unarchived_at_both"]["verified_ids"] == 0
    assert not next(r for r in partial_left["rows"] if r["entry"] == recipient)["attempted"]
    assert collect(*compare_args, env=env)["arms"]["baseline"]["fresh"]["all"]["verified_ids"] == 2
    assert collected.stat().st_mtime_ns == mtime
