"""Exercise exact and estimated reporting across saved learning runs."""

import pytest

from fixtures.storage_variety import estimated_observer


@pytest.mark.serial
def test_reporting_preserves_draws_receipts_and_next_optimizer_update(catalog, tmp_path):
    from contextlib import closing
    from fixtures.drivers import drain_run
    from fixtures.learning_proof import learner_proof
    from fixtures.storage_oracle import digest, observer_cut
    from fixtures.storage_variety import LEGACY
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)],
                    "A000002": [(i, i*i + 11*(i % 3)) for i in range(24)]})
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=1)
    period = "same-period"

    def exercise(method):
        state = tmp_path / method
        keys = []
        with Run(root, state, "cpu", **options) as run:
            run.run_id = f"{options['seed']:032d}"
            if method == "estimated":
                run.novelty = estimated_observer(period)
                run.novelty.attach(run.archive)
            else:
                run.novelty.period = period
            record = run.novelty.record_template
            for key in LEGACY:
                record(key)
            run.save()

            def observe(key):
                keys.append(key)
                record(key)

            # Freeze the companion model submission, keeping the real independent
            # draw, fit, retry and training paths for both reporting methods.
            run.novelty.record_template = observe
            run.edit_proposals = lambda prompts, rows: {}
            run.budget = lambda: 8
            prompt = next(p for p in run.catalog_pages(1)[0] if p["entry"] == "A000002")
            for i in range(1, 9):
                run.decoded_pages.append([(prompt, "(program (return $index))")])
                run.release_page()
                drain_run(run)
                if i in (4, 8):
                    run.update_learner(8, 8)
                if i == 4:
                    run.save()
            assert len(keys) == run.proposal_sources["independent"]["submitted"] == 8
            expected = run.novelty.snapshot()
        with closing(Run(root, state, "cpu", **options)) as resumed:
            archive = resumed.archive
            assert not archive.rejected and archive.generation == 3
            assert resumed.novelty.snapshot() == expected and expected["counts"]["raw_draws"] == 8
            cuts = [observer_cut(archive.points, g, [*LEGACY, *keys[:n]], method=method, period=period)
                    for g, n in ((2, 4), (3, 8))]
            receipts = list(archive.db.execute("SELECT id,digest,failed FROM proposals_seen ORDER BY id"))
            assert any(failed for _, _, failed in receipts)
            steps = resumed.training_metrics["optimizer_steps"]
            assert steps >= 2
            behavior = digest([keys, cuts, receipts, archive.publisher.verify(), resumed.rng.getstate()])
            proof = learner_proof(resumed.learner, resumed.learning_rng, archive.view, 1, steps)
            return behavior, proof

    assert exercise("exact") == exercise("estimated")


def test_bounded_observer_skips_database_and_replays_exact_contexts():
    import hashlib
    from types import SimpleNamespace
    from fixtures.storage_variety import registers, estimate
    from oeis_learn.novelty import Novelty

    archive = SimpleNamespace(generation=1, db=None)
    with pytest.raises(ValueError, match="64 KiB"):
        estimated_observer("x"*20000)
    bounded = estimated_observer("estimated-period")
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


def test_estimator_survives_save_without_promoting_exact_keys(catalog, tmp_path):
    from fixtures.drivers import next_page
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source = tmp_path / "estimated"
    with Run(root, source, "cpu") as run:
        assert "distinct_canonical_submissions" in run.novelty.report()
        run.novelty = estimated_observer("estimated-period")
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
