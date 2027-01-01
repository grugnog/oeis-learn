"""Bounded private checkpoint observations, independent of a GPU or production save."""

from concurrent.futures import Future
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


@pytest.fixture
def run():
    workers = SimpleNamespace(stages=overlap.STAGES, flow={stage+".completed": 0 for stage in overlap.STAGES})
    return SimpleNamespace(archive=SimpleNamespace(generation=1), workers=workers, execution_full=False,
                           worker_failures=9, source_errors=3, short_prompt_skips=0,
                           last_unexpected_source_error=None, worker_failure_causes={"worker_loss": 9},
                           last_worker_failure=None, last_source_error=None,
                           training_metrics=dict(optimizer_steps=0, examples=0, released_pages=0))


def test_checkpoint_continues_past_short_prompts_in_the_pinned_catalog(tmp_path, catalog):
    from contextlib import closing
    from oeis_learn.run import Run

    root = catalog({"A000001": [(0, 7)], "A000002": [(0, 2), (1, 3)], "A000003": [(0, 1)]})
    with closing(Run(root, tmp_path/"state", "cpu")) as trial:
        future = Future()
        seen = []

        def batch():
            if seen:
                future.set_result(None)
                return
            seen.extend(p["entry"] for p in trial.catalog_pages(1)[0])

        trial.batch = batch
        before = overlap.health(trial)
        window = overlap.train(trial, tmp_path, 0, pending=future, phase="verification", generation=2)
        assert seen == ["A000002"] and trial.source_errors == 2
        assert window["short_prompt_skips"] == 2 and overlap.health(trial) == before
        assert not (tmp_path/"failure.json").exists()
        # The skip counter is local to a process. A restored historical total
        # must not count as a new failure or excuse a later one.
        trial.save()
    with closing(Run(root, tmp_path/"state", "cpu")) as restored:
        assert restored.source_errors == 2 and restored.short_prompt_skips == 0
        prior = overlap.health(restored)
        assert [p["entry"] for p in restored.catalog_pages(1)[0]] == seen
        assert restored.source_errors == 4 and overlap.health(restored) == prior


@pytest.mark.parametrize("reason, pinned", [
    ("insufficient terms", None),
    ("insufficient terms", "other"),
    ("missing original b-file", "insufficient terms"),
    ("indexed projection digest mismatch", "indexed projection digest mismatch"),
    ("insufficient terms (unexpected)", "insufficient terms"),
])
def test_short_prompt_cannot_hide_a_source_fault_in_the_same_batch(tmp_path, run, reason, pinned, capsys):
    import json
    from oeis_learn.run import Run

    run.cursor = ""
    run.pass_usable = 0
    unavailable = {"A000002": "insufficient terms"}
    if pinned is not None:
        unavailable["A000001"] = pinned
    run.archive.snapshot = {"coverage": {"unavailable": unavailable}}
    rows = [dict(entry="A000001", prompt=None, error=reason),
            dict(entry="A000002", prompt=None, error="insufficient terms")]
    run.reader = SimpleNamespace(page=lambda *_: json.dumps(rows))
    run.batch = lambda: Run.catalog_pages(run, 1)
    with pytest.raises(ValueError, match="source_errors"):
        overlap.train(run, tmp_path, 0, pending=Future())
    failure = overlap.read_failure(tmp_path)
    assert failure["changes"] == {"source_errors": 1, "short_prompt_skips": 1}
    assert "A000001" in capsys.readouterr().err and "A000001" not in str(failure)


def test_activity_stops_counting_at_boundary_and_propagates_verification_failure(tmp_path, run):
    future = Future()
    calls = []
    run.timing = SimpleNamespace(enabled=True, counters={"deferral_service": 8, "deferral_service_ns": 20})

    def batch():
        calls.append(1)
        run.timing.counters["deferral_service"] += 1
        run.timing.counters["deferral_service_ns"] += 5
        run.training_metrics["optimizer_steps"] += 1
        run.training_metrics["examples"] += 32
        if len(calls) == 2:
            future.set_exception(ValueError("verification failed"))
        if len(calls) > 2:
            pytest.fail("continued after verification completed")

    run.batch = batch
    window = overlap.train(run, tmp_path, 0, pending=future)
    assert len(calls) == 2 and window["optimizer_steps"] == 1
    assert window["deferral_service"] == 1 and window["deferral_service_ns"] == 5
    overlap.window(window, quiet=True)
    with pytest.raises(ValueError):
        overlap.window(dict(window, deferral_fitting=1), quiet=True)
    with pytest.raises(ValueError):
        overlap.window(dict(window, deferral_service_ns=window["wall_ns"]+1), quiet=True)
    with pytest.raises(ValueError, match="verification failed"):
        future.result()


@pytest.mark.parametrize("reason", ["execution_full", "source_errors", "worker_loss",
                                    "transport_timeout", "handler_error"])
def test_training_stop_reports_only_new_faults_and_completed_progress(tmp_path, run, reason, capsys):
    pending = Future()

    def batch():
        run.training_metrics["optimizer_steps"] += 1
        if run.training_metrics["optimizer_steps"] == 1:
            # An ordinary solver timeout is allowed and has its own receipt.
            run.worker_failures += 1
            run.worker_failure_causes["solver_wall_timeout"] = 1
        elif reason == "execution_full":
            run.execution_full = True
        elif reason == "source_errors":
            run.source_errors += 1
            run.last_source_error = "A000123: malformed source"
        else:
            run.worker_failures += 1
            run.worker_failure_causes[reason] = run.worker_failure_causes.get(reason, 0)+1
            run.last_worker_failure = dict(stage="evaluation", cursor=218)
            if reason == "handler_error":
                run.last_worker_failure["detail"] = ('File "/private/oeis_learn/evaluation.py", line 119, in advance\n'
                                                      'sqlite3.OperationalError: A000123')
            elif reason == "transport_timeout":
                run.last_worker_failure.update(cause=reason, elapsed_seconds=300)
            else:
                run.workers.flow["evaluation.lost"] = 1
                run.worker_failures += 1
                run.worker_failure_causes["solver_wall_timeout"] += 1
                run.last_worker_failure = dict(stage="solver_fit", cause="solver_wall_timeout")

    run.batch = batch
    with pytest.raises(ValueError, match=f"health check.*{reason}"):
        overlap.train(run, tmp_path, 0, pending=pending, phase="verification", generation=2, save_ns=71)
    pending.set_result(None)  # Later close/settlement cannot change the observation.
    row = overlap.read_failure(tmp_path)
    assert row["phase"] == "verification" and row["generation"] == 2 and row["verification"] == "pending"
    assert row["progress"]["optimizer_steps"] == row["progress"]["batches"] == 1
    assert row["progress"]["save_ns"] == 71
    assert row["execution_full"] == (reason == "execution_full")
    assert row["changes"].get("source_errors", 0) == (reason == "source_errors")
    assert row["changes"]["solver_wall_timeout"] >= 1
    if reason in overlap.CAUSES:
        assert row["changes"][reason] == row["changes"]["unexpected_worker_failures"] == 1
    if reason == "worker_loss":
        assert row["changes"]["evaluation.lost"] == 1 and "worker_stage" not in row
    if reason == "transport_timeout":
        assert row["worker_stage"] == "evaluation" and row["progress"]["worker_elapsed_ns"] == 300_000_000_000
    if reason == "handler_error":
        assert (row["exception"], row["file"], row["line"]) == ("OperationalError", "evaluation.py", 119)
    if reason in ("handler_error", "source_errors"):
        assert "A000123" in capsys.readouterr().err
    assert "A000123" not in str(row) and "/private" not in str(row)


def test_diagnostics_do_not_mask_the_original_exception(tmp_path, run, monkeypatch, capsys):
    def broken():
        raise RuntimeError("original exception")

    def full(*args):
        raise OSError("disk full")

    run.batch = broken
    monkeypatch.setattr(restart, "write", full)
    with pytest.raises(RuntimeError, match="original exception"):
        overlap.train(run, tmp_path, 0)
    assert "Cannot write checkpoint diagnostics" in capsys.readouterr().err


def test_failed_settlement_keeps_verifier_exception_and_last_window(tmp_path, run, monkeypatch):
    future = Future()
    future.set_exception(ValueError("bad checkpoint data"))
    run.archive.points = SimpleNamespace(head={"generation": 1}, pending=SimpleNamespace(future=future))
    run.clock = lambda: 7200
    run.maybe_save = lambda: True
    run.settle_checkpoint = future.result
    run.timing = SimpleNamespace(counters={})
    space = dict(reserve_bytes=0, image_bytes=1, after_copy=2, save_inodes=1)
    monkeypatch.setattr(overlap, "train", lambda *a, **kw: dict(batches=3, wall_ns=77, optimizer_steps=1))
    monkeypatch.setattr(restart, "learner_snapshot", lambda *_: {})
    with pytest.raises(ValueError, match="bad checkpoint data"):
        overlap.periodic(run, tmp_path, space, 0, 3)
    row = overlap.read_failure(tmp_path)
    assert row["phase"] == "settlement" and row["verification"] == "failed" and not row["changes"]
    assert row["progress"]["batches"] == 3 and row["exception"] == "ValueError"
    assert "bad checkpoint data" not in str(row)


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
    active = dict(**work, optimizer_steps=1, examples=32, pages=1, solver_timeouts=0, short_prompt_skips=0, wall_ns=56,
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


def production_report():
    result, fresh = fixture_report()
    proof = dict(initial=restart.digest(result["initial"]), report_sha256="a"*64)
    result["observations"]["initial_prefix_ns"] = 2
    fresh["prefix_ns"] = fresh.pop("audit_ns")
    result["saves"] = result["saves"][:3]
    settings = dict(fast_workers=2, solver_workers=12, check_workers=14, worker_budget=30, sizing_settled=1,
                    proposal_batch_size=64, training_batch_size=32, fast_depth=3, evaluation_depth=8, solver_depth=9,
                    ready_training=4)
    final = result["shutdown"]
    final["ranges"] = dict(generation=5, source_bytes=65536, target_bytes=65536, frames=1, elapsed_ns=7)
    for size in (4, 8, 16, 32, 64):
        final["ranges"].update({f"changed_{size}": 1024*size, f"compressed_{size}": size, f"index_{size}": 76*64//size})
    final["observations"] = dict(verified_imported_events=15, new_work_image_bytes=65536, sqlite_backup_ns=4,
                                 exit_saves=1, exit_capture_ns=22, verify_ledger_ns=9, verified_integrity_ns=6)
    for cut in result["saves"]:
        cut["before"].update(settings)
        cut["observations"].update(new_work_image_bytes=65536, checkpoint_settle_ns=4, settle_recheck_ns=1, settle_training_ns=1,
                                   settle_export_ns=0, settle_commit_ns=1, settle_retire_ns=0)
    for action in [final["after"], fresh["continued"]]:
        action.update(settings)
    for point in (final["checkpoint"], fresh["restarted"], fresh["learner"]):
        for key in ("learning_step", "model_version", "optimizer_steps", "generation"):
            if key in point:
                point[key] -= 2
        point["examples"] -= 64
    return result, fresh, proof


def test_short_exercise_requires_reviewed_audit_and_three_production_saves(tmp_path, monkeypatch):
    args = [str(tmp_path), "--approved-copy", "--device", "cpu", "--checkpoint-series", "1"*40, "2"*64]
    calls = []
    monkeypatch.setattr(restart, "verify", lambda *a, **kw: calls.append(kw))
    restart.main(args + ["--overlap", "production"])
    assert calls == [dict(candidate=args[-2:], overlap="production")]
    with pytest.raises(ValueError, match="audit"):
        overlap.audit_mode(dict(overlap="production", review=None))
    result, fresh, proof = production_report()
    checked = overlap.validate(result, fresh, proof, production=True)
    assert checked["restarted"]["generation"] == 5 and checked["optimizer_steps"] == 4
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, proof)
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, None, production=True)


@pytest.mark.parametrize("alter", [
    lambda r, f: r["saves"].pop(),
    lambda r, f: r["saves"][0]["before"].pop("worker_budget"),
    lambda r, f: r["saves"][2]["before"].update(fast_workers=1),
    lambda r, f: r["saves"][0]["before"].update(training_batch_size=8),
    lambda r, f: r["saves"][1]["observations"].update(settle_training_ns=55),
    lambda r, f: r["shutdown"]["observations"].update(verified_imported_events=14),
    lambda r, f: r["shutdown"]["observations"].update(exit_capture_ns=25),
    lambda r, f: r["shutdown"]["observations"].update(exit_saves=2),
    lambda r, f: r["shutdown"]["ranges"].update(source_bytes=7),
    lambda r, f: r["shutdown"].pop("observations"),
    lambda r, f: f["continued"].update(check_workers=0),
])
def test_short_exercise_rejects_unaccounted_stalls_or_missing_workload(alter):
    result, fresh, proof = production_report()
    alter(result, fresh)
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, proof, production=True)


def test_exit_spans_cover_both_saves_and_exclude_periodic():
    def save(trigger, generation, start):
        return dict(trigger=trigger, generation=generation, start_ns=start, end_ns=start+30,
                    phases={"sqlite_backup": [7, 1], "verify_ledger": [11, 4]}, outcome="complete")
    timing = SimpleNamespace(publications=[save("periodic", 4, 0), save("exit", 5, 100), save("exit", 6, 160)],
                             counters={"verified_imported_events": 45})
    assert overlap.exit_observations(timing, {"verified_imported_events": 15}, 4, True) == dict(
        exit_saves=2, exit_capture_ns=60, verified_imported_events=30, sqlite_backup_ns=14, verify_ledger_ns=22)
    timing.publications[1]["generation"] = 4
    with pytest.raises(ValueError):
        overlap.exit_observations(timing, {}, 4, True)


def test_frame_sample_distinguishes_sparse_changes_and_appends(tmp_path):
    from random import getstate

    before, after = tmp_path/"before", tmp_path/"after"
    image = bytes(65536*2)
    before.write_bytes(image)
    after.write_bytes(b"x"+image[1:] + bytes(4096))
    state = getstate()
    sizes = overlap.sample_ranges(before, after, 5)
    assert getstate() == state and before.read_bytes() == image
    assert sizes["frames"] == 3 and sizes["generation"] == 5
    assert sizes["changed_64"] == 65536 + 4096 and sizes["changed_4"] == 8192
    assert sizes["compressed_4"] < sizes["compressed_64"]
    assert sizes["index_4"] == 33 * 76 and sizes["index_64"] == 3 * 76
    overlap.check_ranges(sizes, 5)
    for field, value in (("frames", 0), ("generation", 4), ("changed_4", 10**7), ("index_16", 5)):
        with pytest.raises(ValueError):
            overlap.check_ranges(dict(sizes, **{field: value}), 5)
    with pytest.raises(ValueError):
        overlap.sample_ranges(before, before, 6)


def test_production_exit_with_late_receipt_includes_both_verified_images():
    result, fresh, proof = production_report()
    final = result["shutdown"]
    final["late_receipt"] = True
    final["observations"].update(exit_saves=2, verified_imported_events=30, new_work_image_bytes=131072)
    for point in (final["checkpoint"], fresh["restarted"]):
        point.update(generation=6, slot=1)
    final["ranges"]["generation"] = 6
    assert overlap.validate(result, fresh, proof, production=True)["restarted"]["generation"] == 6


def test_no_update_budget_reports_unknown_and_preserves_worker_progress(tmp_path, run, monkeypatch):
    monkeypatch.setenv("OEIS_CHECKPOINT_IDLE_SECONDS", "1")
    now = [0]
    monkeypatch.setattr(overlap.time, "monotonic_ns", lambda: now[0])
    def batch():
        now[0] += 600_000_000
        run.workers.flow["solver.completed"] += 1
    run.batch = batch
    with pytest.raises(TimeoutError, match="learner"):
        overlap.train(run, tmp_path, 0)
    assert overlap.read_failure(tmp_path)["progress"]["solver"] == 2


def test_crossing_batch_timeout_is_accounted_once(tmp_path, run):
    future = Future()
    def batch():
        run.training_metrics["optimizer_steps"] += 1
        run.training_metrics["examples"] += 32
        if run.training_metrics["optimizer_steps"] == 2:
            run.worker_failure_causes["solver_wall_timeout"] = 1
            run.worker_failures += 1
            future.set_result(None)
    run.batch = batch
    extra = {}
    window = overlap.train(run, tmp_path, 0, pending=future, boundary=extra)
    assert window["optimizer_steps"] == 1 and not window["solver_timeouts"]
    assert extra["crossing"]["solver_timeouts"] == extra["crossing"]["optimizer_steps"] == 1


def test_bounded_restore_diagnostics_and_second_failure(tmp_path, run):
    import sqlite3
    overlap.record_failure(tmp_path, None, None, "restore", 5, error=RuntimeError("private"))
    assert overlap.read_failure(tmp_path)["execution_full"] is None
    run.archive.worker = SimpleNamespace(executions=SimpleNamespace(occupancy=lambda: (45, 3, 2)))
    overlap.record_failure(tmp_path, run, overlap.failure_counts(run), "audit", 5,
                           error=sqlite3.OperationalError("database is locked"))
    report = overlap.read_failure(tmp_path)
    assert report["phase"] == "audit" and report["sqlite_error_code"] == "SQLITE_BUSY"
    assert report["execution_occupancy"] == dict(bytes=45, owners=3, idle=2)
    assert "private" not in str(report)


def detailed_report():
    result, fresh, proof = production_report()
    result["inventory"] = dict(blocks=1, shards=1, history_bytes=5, image_bytes=65533, learner_bytes=1)
    zero = dict.fromkeys(overlap.ACTIVITY, 0)
    activity = dict(zero, optimizer_steps=1, examples=32)
    result["opening"] = activity
    final = result["shutdown"]
    for n, cut in enumerate([*result["saves"], final], 2):
        values = cut["observations"]
        before = cut.get("before", cut.get("after"))
        activity = {k: activity[k]+before[k] for k in zero}
        cut.update(at_capture=activity, foreground=zero.copy())
        size = 65533 if n == 3 else 65536
        pack = None
        values.update(verified_imported_blocks=1, evidence_files=1)
        if n > 2:
            pack = dict(generation=n-2, image_bytes=size, original=False, learner=False, outcome="written")
            values.update(range_frames=1, range_changed_bytes=size, range_index_bytes=76,
                          range_written_bytes=100, range_reused_bytes=0)
        receipt = dict(generation=n, parent=n-1, slot=(n-1)%2, retired=n>2, pack=pack,
                       image_bytes=65536, learner_bytes=1, offer_keys=n, offer_receipts=n, offer_limit=10)
        if cut is final:
            values.update(verify_imported_ns=1, verify_references_ns=1, publication_inputs_ns=1,
                          evidence_reused_bytes=5, evidence_written_bytes=0)
            write = dict.fromkeys(restart.SAVE_COUNTERS, 0)
            write.update({k: v for k, v in values.items() if not k.startswith("exit_")})
            final.update(folded_receipt=False, writes=[dict(duration_ns=22, observations=write,
                                                           receipt=receipt, weights=final["checkpoint"]["weights"])])
        else:
            values.update(sqlite_backup_ns=1, checkpoint_queued_bytes=65537)
            cut.update(receipt=receipt, boundary=dict(crossing=zero.copy(), settlement=zero.copy(), observed_ns=0))
    return result, fresh, proof


@pytest.mark.parametrize("earliest", [False, True])
def test_exit_scan_accounting_can_be_absent_only_as_a_group(earliest):
    result, fresh, proof = detailed_report()
    row = result["shutdown"]["writes"][0]["observations"]
    for name in restart.EXTRA_SCAN_COUNTERS | (restart.SCAN_COUNTERS if earliest else set()):
        del row[name]
    overlap.validate(result, fresh, proof, production=True)
    row["checkpoint_pack_cpu_ns" if earliest else "checkpoint_expand_cpu_ns"] = 1
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, proof, production=True)


@pytest.mark.parametrize("change", [
    lambda s, f: s[1]["observations"].update(range_frames=999),
    lambda s, f: s[1]["observations"].update(range_changed_bytes=65536),
    lambda s, f: s[1]["observations"].update(range_index_bytes=1),
    lambda s, f: s[1]["observations"].update(verified_imported_blocks=0),
    lambda s, f: s[1]["observations"].update(background_verify_imported_ns=0),
    lambda s, f: s[1]["receipt"]["pack"].update(generation=2),
    lambda s, f: s[2]["receipt"].update(offer_receipts=11),
    lambda s, f: s[2]["boundary"]["crossing"].update(solver_timeouts=1),
    lambda s, f: s[1]["at_capture"].update(solver=1),
    lambda s, f: s[1]["at_capture"].update(short_prompt_skips=1),
    lambda s, f: s[1]["during"].pop("short_prompt_skips"),
    lambda s, f: f["writes"][0]["observations"].update(verify_ledger_ns=23),
    lambda s, f: f["observations"].update(verify_ledger_ns=23),
    lambda s, f: f["writes"][0]["receipt"].update(parent=1),
])
def test_reconcile_periodic_and_exit_receipts(change):
    result, fresh, proof = detailed_report()
    overlap.validate(result, fresh, proof, production=True)
    change(result["saves"], result["shutdown"])
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, proof, production=True)


@pytest.mark.parametrize("waiting", [True, False])
def test_no_runnable_work_or_stuck_verification(tmp_path, run, monkeypatch, waiting):
    monkeypatch.setenv("OEIS_CHECKPOINT_IDLE_SECONDS", "2")
    monkeypatch.setenv("OEIS_CHECKPOINT_MAX_SECONDS", "3")
    now = [0]
    monkeypatch.setattr(overlap.time, "monotonic_ns", lambda: now[0])
    run.batch = lambda: now.__setitem__(0, now[0]+1_000_000_000)
    with pytest.raises(TimeoutError, match="verification" if waiting else "worker"):
        overlap.train(run, tmp_path, 0, pending=Future() if waiting else None)
    assert overlap.read_failure(tmp_path)["progress"]["batches"] == (3 if waiting else 2)


def test_detailed_exit_can_reconcile_two_distinct_publications():
    from copy import deepcopy
    result, fresh, proof = detailed_report()
    final = result["shutdown"]
    first, = final["writes"]
    second = deepcopy(first)
    final["writes"].append(second)
    second["receipt"].update(generation=6, parent=5, slot=1)
    second["receipt"]["pack"].update(generation=4, outcome="reused")
    for k in second["observations"]:
        if k.startswith("range_"):
            second["observations"][k] = 0
    final.update(late_receipt=True, publication_ns=47)
    for key in final["observations"]:
        if not key.startswith("exit_"):
            final["observations"][key] += second["observations"][key]
    final["observations"].update(exit_saves=2, exit_capture_ns=44)
    for point in (final["checkpoint"], fresh["restarted"]):
        point.update(generation=6, slot=1)
    final["ranges"]["generation"] = 6
    assert overlap.validate(result, fresh, proof, production=True)["restarted"]["generation"] == 6
    second["receipt"]["parent"] = 4
    with pytest.raises(ValueError):
        overlap.validate(result, fresh, proof, production=True)


def test_deferred_pack_never_counts_as_retirement():
    result, fresh, proof = detailed_report()
    cut = result["saves"][2]
    cut["retired"] = cut["receipt"]["retired"] = False
    cut["receipt"]["pack"].update(outcome="deferred", original=True, learner=True)
    for k in cut["observations"]:
        if k.startswith("range_"):
            cut["observations"][k] = 0
    overlap.validate(result, fresh, proof, production=True)
    cut["retired"] = cut["receipt"]["retired"] = True
    with pytest.raises(ValueError, match="retirement"):
        overlap.validate(result, fresh, proof, production=True)


def test_reopen_failure_reports_exact_stage(tmp_path, run, monkeypatch):
    def fail(*a, **kw):
        raise OSError("path and sequence details stay private")
    monkeypatch.setattr(restart, "open_run", fail)
    with pytest.raises(OSError):
        overlap.restore(tmp_path, tmp_path, dict(device="cpu", overlap="production"), 5)
    assert overlap.read_failure(tmp_path)["phase"] == "restore"
    run.archive.points = SimpleNamespace(evidence=SimpleNamespace(verify=fail))
    with pytest.raises(OSError):
        overlap.audit(tmp_path, run, None, {})
    assert overlap.read_failure(tmp_path)["phase"] == "audit"
    assert b"private" not in (tmp_path/"failure.json").read_bytes()
