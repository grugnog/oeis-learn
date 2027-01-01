"""Check estimated reporting on disposable runs and approved transitions."""

import pytest

from fixtures.storage_variety import estimated_observer


@pytest.mark.serial
def test_disposable_observer_arms_drive_real_draws_and_checkpoint(tmp_path):
    from scripts.profile_storage import variety_trials
    results = variety_trials(tmp_path / "arms", 1, 8, 32)
    assert {row["variant"] for row in results} == {"exact", "compact", "estimated"}
    for row in results:
        assert row["failures"] and row["submitted"] == 8 and row["steps"] >= 2
        assert row["probe_ns"] > 0 and row["training_ns"] > row["probe_ns"]
        assert row["checkpoint_ns"] > 0 and row["restore_ns"] > 0
        assert row["training_ns"] + row["checkpoint_ns"] == row["elapsed_ns"]
        assert row["space"]["allocated"]["images"] > 0
        if row["variant"] == "estimated":
            assert row["promotion_ns"] == row["retained_keys"] == 0
            assert 32768 < row["observer_bytes"] <= 65536
        else:
            assert row["promotion_ns"] > 0 and row["retained_keys"] >= 32


def test_bounded_observer_skips_database_and_replays_exact_contexts():
    import hashlib
    from types import SimpleNamespace
    from fixtures.storage_variety import registers, estimate
    from oeis_learn.novelty import Novelty

    archive = SimpleNamespace(generation=1, db=None)
    with pytest.raises(ValueError, match="64 KiB"):
        estimated_observer("x"*20000)
    bounded = estimated_observer("trial")
    history = Novelty()
    keys = []
    history.record_template = keys.append
    prompt = {"entry": "A000001", "terms": [["1", "1"]]}
    allocation = SimpleNamespace(identity="test")
    for raw in ["(program (return $index))", "(program (return (add $index (int 0))))",
                "failed input", "(program (return (int 1)))", "(program (return $index))"]:
        for observer in (history, bounded):
            observer.record(prompt, 32, raw, (5., 1000, False), allocation=allocation)
        saved = bounded.snapshot()
        assert saved["history"] == history.snapshot()["history"]
        assert saved["counts"] == history.snapshot()["counts"]
        assert "template_count" not in saved and "template_digest" not in saved
        report = bounded.report()
        assert "distinct_canonical_submissions" not in report
        assert report["estimated_canonical_submissions"] == estimate(registers(keys))
        assert report["variety"]["method"] == "hll-v1"
        bounded = Novelty.restore(saved, report)
        bounded.attach(archive)  # no usable database for probes or scans
        assert bounded.snapshot() == saved
    assert len(keys) == 5 and hashlib.sha256(b"failed input").hexdigest() in keys
    assert bounded.report()["exact_repeats"] == 2
    corrupt = saved["template_variety"][:-1] + bytes([saved["template_variety"][-1] ^ 1])
    for change in (dict(template_variety=corrupt), dict(template_period="wrong"),
                   dict(template_method="unrecognized"), dict(template_count=3)):
        with pytest.raises(ValueError):
            Novelty.restore(dict(saved, **change), report)
    with pytest.raises(ValueError):
        Novelty.restore(saved, dict(report, estimated_canonical_submissions=0))
    with pytest.raises(ValueError):
        Novelty.restore(history.snapshot(), report)


def test_disposable_estimator_survives_save_without_promoting_exact_keys(catalog, tmp_path):
    from fixtures.drivers import next_page
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source = tmp_path / "disposable"
    with Run(root, source, "cpu") as run:
        assert "distinct_canonical_submissions" in run.novelty.report()
        run.novelty = estimated_observer("trial")
        run.novelty.attach(run.archive)
        prompt, = next_page(run)
        db = run.archive.db
        db.trace(True)
        run.novelty.record(prompt, 32, "(program (return $index))", (5., 1000, False), allocation=run.allocation)
        run.save()
        queries = db.trace(False)
        assert not any("proposal_templates" in q or "INTO templates" in q for q in queries)
        saved = run.novelty.snapshot()
    with Run(root, source, "cpu") as run:
        assert run.novelty.snapshot() == saved
        assert run.novelty.report()["estimated_canonical_submissions"] == 1
        for table in ("templates", "proposal_templates"):
            assert run.archive.db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)


def test_exact_generation_to_disposable_observer_is_bound_to_approved_cut(catalog, tmp_path):
    """Exercise the authenticated period boundary on a private copy."""
    from contextlib import closing
    from hashlib import sha256
    import shutil
    from fixtures.storage_oracle import observer_cut
    from fixtures.storage_variety import LEGACY
    from oeis_learn.evidence import score_model
    from oeis_learn.novelty import verify_templates
    from oeis_learn.run import Run
    from oeis_learn.tested import encode

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, stage = tmp_path/"exact", tmp_path/"stage"
    keys = [*LEGACY, sha256(b"valid").hexdigest()]
    with Run(root, source, "cpu") as writer:
        for key in keys:
            writer.novelty.record_template(key)
        exact = writer.novelty.snapshot()
    period = exact["template_period"]
    marker = dict(generation=1, period=period, method="hll-v1", count=len(keys), digest=exact["template_digest"])
    approval = sha256(encode(marker)).digest()
    original_score = score_model(source, 1)
    shutil.copytree(source, stage)

    def transition(run, decision):
        if decision != approval:
            raise ValueError("unapproved transition")
        archive = run.archive
        assert archive.generation == marker["generation"]
        current = run.novelty.snapshot()
        assert current == exact
        verify_templates(current, archive.db, archive.generation)
        observer = estimated_observer(period)
        for key, in archive.db.execute("SELECT digest FROM proposal_templates WHERE period=? AND generation<=?",
                                       (period, archive.generation)):
            observer.record_template(key)
        size = len(observer.snapshot()["template_variety"]) + len(encode(marker)) + len(encode(observer.report()))
        assert size <= 65536
        run.novelty = observer
        observer.attach(archive)

    with Run(root, stage, "cpu") as run:
        with pytest.raises(ValueError, match="unapproved"):
            transition(run, None)
        assert run.novelty.snapshot() == exact
        transition(run, approval)
        run.novelty.record_template(keys[0])
    with Run(root, stage, "cpu") as resumed:
        observer_cut(resumed.archive.points, 2, keys, method="estimated", period=period)
        resumed.novelty.record_template(keys[-1])
        resumed.novelty.record_template("2"*64)
    with closing(Run(root, stage, "cpu")) as resumed:
        observer_cut(resumed.archive.points, 3, [*keys, "2"*64], method="estimated", period=period)
    assert score_model(stage, 1)["score"] == original_score["score"]
    assert score_model(source, 1) == original_score
    with closing(Run(root, source, "cpu")) as rollback:
        assert rollback.archive.generation == 1 and rollback.novelty.snapshot() == exact
        observer_cut(rollback.archive.points, 1, keys, method="exact", period=period)
