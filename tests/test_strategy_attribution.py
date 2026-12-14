import json

from conftest import sample_tokens
from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status

IDENTITY = "(program (return $index))"
ZERO = "(program (return (int 0)))"
ONE = "(program (return (int 1)))"


def test_history_at_decode_parent_handoff_and_duplicate_coverage(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(100)]
    root = catalog({"A000001": terms, "A000002": terms})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=3) as run:
        a, b = run.page()
        run.submit(a, ZERO, source="independent")
        run.submit(b, ZERO, source="independent")
        run.drain(learn=False)
        sample = run.writer.sample
        def known_program(memory, padding, budgets):
            labels = [json.loads(_native.tokens(IDENTITY))] * len(budgets)
            return sample_tokens(sample, memory, padding, [16] * len(budgets), labels)
        monkeypatch.setattr(run.writer, "sample", known_program)
        monkeypatch.setattr(_native, "draws", lambda requests: [ZERO] * len(requests))
        monkeypatch.setattr(_native, "edits", lambda requests: [None] * len(requests))
        run.decode_pages()
        for prompt in (a, b):
            parent = run.parents[prompt["entry"]].winner
            run.submit(prompt, ONE, source="edit",
                       tags=run.child_origin("expression_mutation", prompt["entry"], parent))
        run.drain(learn=False)
        assert run.tags.milestones[a["entry"]]["expression_mutation"]["milestone"] == "new_position"
        assert set(run.decoded_history[a["entry"]]) == {"independent"}
        run.submit(a, ONE, source="model")
        run.drain(learn=False)
        assert "model" not in run.tags.milestones[a["entry"]]
        # A producer that consumes a selected prefix has an actual parent.
        parent = run.parents[b["entry"]].by_position[1]
        produced = parent["structure"].split("(int 1)")[0] + "$index))"
        run.submit(b, produced, source="model", tags=run.child_origin("model", b["entry"], parent))
        run.drain(learn=False)
        run.batch()
        run.drain(learn=False)
        donor_key = b["entry"], next(iter(run.archive.examples[b["entry"]]))
        donor = run.archive.donor_parent(*donor_key)
    first = saved_status(dest, a["entry"])["first_solution"]
    assert first["operation"] == "model" and first["parents"] == [] and first["parent"] is None
    assert set(first["earlier"]) == {"independent"}
    inherited = saved_status(dest, b["entry"])["first_solution"]
    assert inherited["parents"] == ["expression_mutation", "independent"]
    assert set(inherited["earlier"]) == set(inherited["parents"])
    assert inherited["parent"]["entry"] == b["entry"]
    with Run(root, dest, "cpu") as run:
        assert run.archive.donor_parent(*donor_key) == donor
        assert donor["reference"] == inherited["reference"]
        assert donor["origin"]["earlier"] == inherited["earlier"]
        run.submit(b, IDENTITY, source="independent")
        run.submit(b, "(program (return (add $index (int 0))))", source="independent")
        run.drain()
        counts = run.progress()["strategy_metrics"]["by_strategy"]
        assert counts["model"]["first_full"] == 2
        assert counts["expression_mutation"]["parent_full"] == 1
        assert counts["independent"]["contributed_full"] == 1
        assert counts["independent"]["earlier_full"] == 2
        assert counts["independent"]["full_coverage"] >= 1
        assert counts["model"]["hits_20"] >= 2
    assert saved_status(dest, b["entry"])["first_solution"] == inherited
    receipts = replay(root, dest, b["entry"])
    assert all(row["outcome"] == "pass" for row in receipts if row.get("eligible"))
    assert any(row.get("eligible") for row in receipts)


def test_pretag_upgrade_keeps_unknown_receipts_and_excludes_old_exposure(catalog, tmp_path):
    import sqlite3
    from unittest.mock import patch
    from conftest import legacy_archive
    from oeis_learn import state

    root = catalog({"A000001": [(n, n) for n in range(100)], "A000002": [(n, n) for n in range(100)]})
    dest = tmp_path / "state"
    publish = state.Archive.publish

    def old_publish(archive, bundle, progress, elapsed):
        for key in ("strategy_metrics", "transfer_metrics", "matching_metrics", "settings_history"):
            progress.pop(key)
        for key in ("milestones", "coverage", "submitted", "decoded_history", "transfer_ready", "probed_layouts"):
            bundle["pending_search"].pop(key)
        for _, job in bundle["pending_search"]["jobs"]:
            job.pop("origin", None)
        publish(archive, bundle, progress, elapsed)

    with patch.object(state.Archive, "publish", old_publish):
        with Run(root, dest, "cpu") as run:
            a, b = run.page()
            run.submit(a, IDENTITY, source="independent")
            run.drain(learn=False)
            run.submit(b, IDENTITY, source="model")
    with sqlite3.connect(dest / "archive.sqlite") as db:
        legacy_archive(db, version=3)
    assert saved_status(dest, a["entry"])["first_solution"]["operation"] == "unknown"
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        run.drain(learn=False)
        assert run.tags.start == 2
        assert run.tags.rows["unknown"]["first_full"] == 0
        assert run.tags.rows["model"]["first_full"] == 1
        assert run.tags.rows["model"]["submitted_20"] == run.tags.rows["model"]["scored_20"] == 0
        assert a["entry"] not in run.archive.examples
    status = saved_status(dest, a["entry"])
    assert status["first_solution"] is None and status["historical"][0]["operation"] == "unknown"
    assert status["historical"][0]["earlier"] is None
    assert replay(root, dest, a["entry"])[0]["outcome"] == "pass"


def test_first_event_survives_restart_and_requalification(catalog, tmp_path):
    from oeis_learn.attribution import DiscoveryEvents, origin

    events = DiscoveryEvents()
    tags = dict(origin("model"), route="cross_target")
    events.record("A000001", "20-99", tags, "model")
    events.record("A000001", "100-999", tags, "model")
    events.record("A000001", "100-999", tags, "model", retry=True)
    events.record("A000002", "20-99", tags, None, rebuilt=True)
    counts = events.summary()
    assert counts["first_ids"] == 1
    assert counts["first_by_band"] == {"20-99": 1}
    assert counts["first_by_route"] == {"cross_target": 1}
    assert counts["first_by_source"] == {"model": 1}
    assert counts["promotions"] == counts["retries"] == counts["requalified"] == 1

    root = catalog({"A000001": [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    for visit in range(2):
        with Run(root, state, "cpu", seed=3) as run:
            run.submit(run.page()[0], IDENTITY, source="model")
            run.drain(learn=False)
            current = run.progress()["discovery_events"]
            assert current["first_ids"] == 1
            assert current["repeats"] == visit
    assert saved_status(state)["discovery_events"] == current
    from assessment.study import state_windows
    saved = state_windows(state, 1, 2)["saved"]
    assert saved["first_ids"] == 0 and saved["events"]["repeats"] == 1
    assert saved["per_step"] is None


def test_clean_ledger_preserves_inherited_credit_and_repeated_publish(catalog, tmp_path):
    from contextlib import closing
    from oeis_learn.rebuild import rebuild
    root = catalog({"A000001": [(i, i) for i in range(125)]})
    state = tmp_path / "source"
    with Run(root, state, "cpu", seed=7) as run:
        run.submit(run.page()[0], IDENTITY, source="model")
        run.drain(learn=False)
    clean = tmp_path / "clean"
    for dest in (clean, clean, tmp_path / "forensic"):
        opts = dict(clean=True, history=tmp_path / "cold") if dest == clean else {}
        rebuild(root, state, destination=dest, **opts)
        ledger = saved_status(dest)["discovery_events"]
        assert ledger["first_ids"] == ledger["first_by_source"]["model"] == 1
        assert ledger["requalified"] == 1
    with closing(Run(root, clean, "cpu")) as restored:
        assert restored.events.best["A000001"] == "100-999"
        restored.submit(restored.page()[0], IDENTITY, source="model")
        restored.drain(learn=False)
        restored.save()
        assert restored.events.summary()["first_ids"] == 1
