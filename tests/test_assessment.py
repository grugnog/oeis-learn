import json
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
