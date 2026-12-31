"""Bounded private checkpoint observations, independent of a GPU or production save."""

from hashlib import sha256
from types import SimpleNamespace

import pytest

from scripts import checkpoint_overlap as overlap, verify_migrated_run as restart


def test_overlap_requires_separate_candidate_and_explicit_audit_choice(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(restart, "verify", lambda *a, **kw: calls.append(kw))
    args = [str(tmp_path), "--approved-copy", "--device", "cpu"]
    for extra in (["--overlap", "reviewed"], ["--overlap", "skip"]):
        with pytest.raises(SystemExit):
            restart.main(args + extra)
    assert not calls
    candidate = ["1"*40, "2"*64]
    restart.main(args + ["--checkpoint-series", *candidate, "--overlap", "full"])
    assert calls == [dict(candidate=candidate, overlap="full")]


def test_reviewed_audit_is_bound_to_reader_installation_and_initial_snapshot(monkeypatch):
    review = overlap.receipt()
    monkeypatch.setattr(overlap, "native_digest", lambda candidate: review["native"])
    assert review["format"] == "checkpoint-series/v1"
    first = {"marker": "1"*64, "history": "2"*64, "events": 15}
    header = ["f"*40, "e"*64, "hip", first["marker"]]
    with pytest.raises(ValueError, match="reviewed"):
        overlap.approved(*header, "d"*40)
    local = dict(review, installation=restart.digest(header), initial=restart.digest(first),
                 reader=overlap.reader_digest())
    monkeypatch.setattr(overlap, "receipt", lambda: local)
    assert overlap.approved(*header, "d"*40) == local
    for i in range(4):
        changed = header.copy()
        changed[i] = "0"*len(header[i])
        with pytest.raises(ValueError, match="reviewed"):
            overlap.approved(*changed, "d"*40)
    for key in first:
        with pytest.raises(ValueError, match="reviewed"):
            overlap.check_initial(dict(first, **{key: 0}), local)
    monkeypatch.setattr(overlap, "native_digest", lambda candidate: "0"*64)
    with pytest.raises(ValueError, match="reader"):
        overlap.approved(*header, "d"*40)
    monkeypatch.setattr(overlap, "native_digest", lambda candidate: review["native"])
    monkeypatch.setattr(overlap, "reader_digest", lambda: "0"*64)
    with pytest.raises(ValueError, match="reader"):
        overlap.approved(*header, "d"*40)


def test_reuse_recomputes_prefix_and_rechecks_shards(monkeypatch):
    from oeis_learn import evidence_snapshots as snapshots

    seal = dict(domain="installed/immutable/v1", digest="4"*64, bounds=[1, 2, 3, 4])
    report = dict(layout="parquet", imported=seal, events=12)
    first = dict(history=restart.digest(report), events=12)
    reader = SimpleNamespace(db=object(), report=report, verify=lambda: pytest.fail("exhaustive audit"))
    calls = []
    monkeypatch.setattr(snapshots, "imported_seal", lambda db, bounds: calls.append((db, bounds)) or seal)
    monkeypatch.setattr(snapshots, "recheck", lambda obj: calls.append(obj))
    overlap.check_prefix(reader, first)
    assert (reader.db, seal["bounds"]) in calls and reader in calls
    with pytest.raises(ValueError, match="import"):
        overlap.check_prefix(reader, dict(first, history="0"*64))
    monkeypatch.setattr(snapshots, "imported_seal", lambda *_: dict(seal, digest="0"*64))
    with pytest.raises(ValueError, match="import"):
        overlap.check_prefix(reader, first)
    monkeypatch.setattr(snapshots, "imported_seal", lambda *_: seal)
    def reject(_):
        raise ValueError("changed shard")

    monkeypatch.setattr(snapshots, "recheck", reject)
    with pytest.raises(ValueError, match="changed shard"):
        overlap.check_prefix(reader, first)


def test_activity_stops_counting_at_boundary_and_propagates_verification_failure(tmp_path):
    from concurrent.futures import Future

    future = Future()
    run = SimpleNamespace(archive=SimpleNamespace(points=SimpleNamespace(pending=SimpleNamespace(future=future))),
                          workers=SimpleNamespace(stages=("fast", "solver", "evaluation"), flow={
                              stage+".completed": 0 for stage in ("fast", "solver", "evaluation")}),
                          worker_failures=0, source_errors=0, worker_failure_causes={}, execution_full=False,
                          training_metrics=dict(optimizer_steps=0, examples=0, released_pages=0))
    calls = []

    def batch():
        calls.append(1)
        run.training_metrics["optimizer_steps"] += 1
        run.training_metrics["examples"] += 32
        if len(calls) == 2:
            future.set_exception(ValueError("verification failed"))
        if len(calls) > 2:
            pytest.fail("continued after verification completed")

    run.batch = batch
    window = overlap.train(run, tmp_path, 0, pending=future)
    assert len(calls) == 2 and window["optimizer_steps"] == 1
    with pytest.raises(ValueError, match="verification failed"):
        future.result()


def test_missing_optional_telemetry_is_not_a_zero(tmp_path):
    assert overlap.resources(tmp_path) == {}
    (tmp_path/"cpu.stat").write_text("usage_usec 731\n")
    (tmp_path/"io.stat").write_text("8:0 rbytes=100 wbytes=200\n8:1 rbytes=3 wbytes=6\n")
    (tmp_path/"memory.pressure").write_text("some avg10=1.0 total=321\nfull avg10=0.0 total=3\n")
    assert overlap.resources(tmp_path) == dict(cpu_usec=731, read_bytes=103, write_bytes=206,
                                               memory_pressure_usec=321)
    (tmp_path/"io.stat").write_text("incomplete")
    assert "read_bytes" not in overlap.resources(tmp_path)


def fixture_report():
    def point(i):
        hashed = lambda label: sha256((label+str(i)).encode()).hexdigest()
        return dict(generation=i, marker=hashed("marker"), history="e"*64, events=15, slot=(i-1)%2,
                    weights=hashed("weights"), learning_step=i, model_version=i+4, identity="f"*64,
                    optimizer_steps=i, examples=i*32)

    work = dict(fast=1, solver=0, evaluation=0)
    active = dict(**work, optimizer_steps=1, examples=32, pages=1, solver_timeouts=0, wall_ns=56,
                  process_cpu_ns=4, batches=3, max_batch_ns=9)
    empty = dict.fromkeys(active, 0)
    saves = []
    for i in range(2, 7):
        obs = dict(save_ns=20, save_cpu_ns=8, learner_probe_ns=1, settle_ns=4, total_ns=44, checkpoint_background_ns=10,
                   checkpoint_verification_lag_ns=12, checkpoint_queued_bytes=4, checkpoint_wait_ns=1,
                   background_verify_ledger_ns=7, verified_integrity_ns=6, verified_imported_events=15,
                   background_verify_imported_ns=1, background_verify_references_ns=1, publication_inputs_ns=2,
                   new_work_image_bytes=3, evidence_written_bytes=5 if i == 2 else 0,
                   evidence_reused_bytes=0 if i == 2 else 5)
        saves.append(dict(checkpoint=point(i), completed=work.copy(), before=active.copy(), during=empty.copy(),
                          observations=obs, retired=i > 2))
    shutdown = dict(checkpoint=point(7), completed=work.copy(), after=active.copy(), publication_ns=24,
                    drain_ns=3, close_ns=4, late_receipt=False)
    fresh = dict(restarted=point(7), restore_ns=10, audit_ns=100, continued=active.copy(),
                 learner={k: point(8)[k] for k in ("model_version", "optimizer_steps", "examples", "weights")})
    result = dict(initial=point(1), saves=saves, shutdown=shutdown, observations=dict(
        first_open_ns=76, fresh_process_ns=200))
    return result, fresh


def test_no_demonstrated_overlap_is_reported_honestly():
    result, fresh = fixture_report()
    checked = overlap.validate(result, fresh, None)
    assert checked["optimizer_steps"] == 6 and checked["restarted"]["generation"] == 7
    assert checked["during_steps"] == 0 and checked["audit"] == {"kind": "full"}
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, overlap.receipt())


@pytest.mark.parametrize("mutate", [
    lambda r, f: r["saves"].pop(),
    lambda r, f: r["saves"][1]["checkpoint"].update(slot=1),
    lambda r, f: r["saves"][2]["observations"].pop("checkpoint_background_ns"),
    lambda r, f: r["saves"][2]["observations"].update(checkpoint_background_ns=99),
    lambda r, f: r["saves"][3]["before"].update(optimizer_steps=17),
    lambda r, f: r["saves"][4]["during"].update(fast=-1),
    lambda r, f: r["saves"][4]["during"].update(fast=10),
    lambda r, f: r["saves"][2]["observations"].update(verified_imported_events=10),
    lambda r, f: r["saves"][3]["observations"].update(evidence_reused_bytes=2),
    lambda r, f: r["saves"][1].update(retired="yes"),
    lambda r, f: r["shutdown"].update(late_receipt=True),
    lambda r, f: r["shutdown"]["after"].update(optimizer_steps=0),
    lambda r, f: f.update(raw="unreviewed"),
    lambda r, f: f["restarted"].update(weights="0"*64),
    lambda r, f: f["continued"].update(optimizer_steps=0),
    lambda r, f: f["learner"].update(weights=f["restarted"]["weights"]),
    lambda r, f: f["learner"].update(optimizer_steps=42),
    lambda r, f: f.update(audit_ns=0),
])
def test_rejects_inconsistent_overlap_evidence(mutate):
    result, fresh = fixture_report()
    mutate(result, fresh)
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, None)


def test_positive_overlap_is_credited_to_the_following_save_and_not_the_restored_step():
    result, fresh = fixture_report()
    update = dict(optimizer_steps=1, examples=32, batches=2, fast=2, wall_ns=7, max_batch_ns=3)
    result["saves"][0]["during"].update(update)
    result["saves"][1]["completed"]["fast"] += 2
    for point in [*(cut["checkpoint"] for cut in result["saves"][1:]), result["shutdown"]["checkpoint"],
                  fresh["restarted"], fresh["learner"]]:
        for key in ("optimizer_steps", "model_version", "learning_step"):
            if key in point:
                point[key] += 1
        point["examples"] += 32
    proof = dict(initial=restart.digest(result["initial"]), report_sha256="a"*64)
    result["observations"]["initial_prefix_ns"] = 2
    fresh["prefix_ns"] = fresh.pop("audit_ns")
    report = overlap.validate(result, fresh, proof)
    assert report["during_steps"] == 1 and report["optimizer_steps"] == 7
    assert report["audit"] == dict(kind="reviewed", report_sha256="a"*64)
    assert report["fresh"]["learner"]["optimizer_steps"] == report["restarted"]["optimizer_steps"] + 1


def test_late_receipt_can_advance_the_exit_generation_without_an_extra_update():
    result, fresh = fixture_report()
    result["shutdown"]["late_receipt"] = True
    for point in (result["shutdown"]["checkpoint"], fresh["restarted"]):
        point.update(generation=8, slot=1)
    assert overlap.validate(result, fresh, None)["optimizer_steps"] == 6


def test_candidate_alone_sees_read_only_overlap_driver_and_selected_gpu(tmp_path, monkeypatch):
    monkeypatch.setenv("OEIS_RENDER_NODE", "/dev/dri/renderD131")
    args = tmp_path/"trial", tmp_path/"catalog", "1"*40, "c"*64, tmp_path/"verify_migrated_run.py"
    original = restart.container(*args, device="cpu", installed=tmp_path/"new")
    candidate = restart.container(*args, device="hip", overlap=True)
    assert not any("checkpoint_overlap.py" in part for part in original)
    assert not any("dst=/installed" in part for part in candidate)
    assert any(part.endswith("dst=/opt/oeis-learn/checkpoint_overlap.py,readonly") for part in candidate)
    assert "OEIS_RENDER_NODE=/dev/dri/renderD131" in candidate


def test_guest_cannot_downgrade_or_change_reader(monkeypatch):
    assert overlap.audit_mode(dict(overlap="full", review=None)) is None
    for mode, proof in (("reviewed", None), ("full", overlap.receipt()), ("unrecognized", None)):
        with pytest.raises(ValueError, match="audit"):
            overlap.audit_mode(dict(overlap=mode, review=proof))
    monkeypatch.setattr(overlap, "reader_digest", lambda *_: "0"*64)
    with pytest.raises(ValueError, match="installed reader"):
        overlap.audit_mode(dict(overlap="reviewed", review=overlap.receipt()))
