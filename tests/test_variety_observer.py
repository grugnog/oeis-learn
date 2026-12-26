"""Only disposable experiments can create the candidate observer."""

import pytest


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
        Novelty.experimental_estimate("x"*20000)
    bounded = Novelty.experimental_estimate("trial")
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
    from oeis_learn.novelty import Novelty
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source = tmp_path / "disposable"
    with Run(root, source, "cpu") as run:
        assert "distinct_canonical_submissions" in run.novelty.report()
        run.novelty = Novelty.experimental_estimate("trial")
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
