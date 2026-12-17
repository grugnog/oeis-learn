"""Independent checks for the stopped conversion and training period."""
from contextlib import closing

from oeis_learn.run import Run


def test_stopped_input(stopped_publication):
    case = stopped_publication
    with closing(Run(case.catalog, case.state, "cpu", inspect_only=True)) as run:
        assert run.archive.generation == 2
        assert run.archive.verified_structures == len(case.expected)
        assert run.events.snapshot() == case.credit
        assert run.writer.version == case.version
        assert run.archive.db.execute("SELECT count(*) FROM clean_events").fetchone()[0] == 5
    assert len(list(case.state.glob("model-*.pt"))) == 2


def test_serial_and_parallel_conversion(stopped_publication, tmp_path):
    import json
    import pytest
    from oeis_learn import _native, compact, maintenance, qualification
    from oeis_learn.rewrite import review

    c = stopped_publication
    work = tmp_path / "trial"
    serial = []
    reader = _native.CatalogReader(str(c.catalog))
    for source, binding in c.expected:
        result = review(reader, c.prompt, source, binding,
                        json.loads(_native.frozen_package(source, binding)), _native.guest_bytes())
        serial.append((result["structure"], result["assignment"], result["qualification"]))

    def stop(n):
        if n == 2:
            raise OSError(28, "out of space")

    with pytest.raises(OSError, match="out of space"):
        maintenance.convert(c.catalog, c.state, work, workers=2, batch=1, after_batch=stop)
    assert not (work / "conversion.json").exists()
    commits = []
    info = maintenance.convert(c.catalog, c.state, work, workers=2, batch=2, after_batch=commits.append)
    assert commits == [3]
    assert info["inputs"] == 3 and info["winners"] == c.targets
    assert info["comparisons"] == 1 and info["merged"] == 1
    assert maintenance.convert(c.catalog, c.state, work)["winners"] == 2
    old = tmp_path / "detached"
    c.state.rename(old)
    (tmp_path / "source.history").rename(tmp_path / "detached.history")
    with closing(Run(c.catalog, work / "active", "cpu", inspect_only=True)) as run:
        db = run.archive.db
        assert run.archive.verified_structures == c.targets
        assert run.events.events["first_ids"] == c.entries
        actual = []
        for row in qualification.rows(db, 1):
            payload = qualification.read_record(row, run.archive.revision)
            evidence = compact.expand(payload["rewrite"], [work / "active.history"])
            assert evidence["original"]["executable"]["rules"]["fuel"] == 16_000_000
            assert evidence["proposed"]["executable"]["rules"]["fuel"] == 16_000_000
            assert evidence["coverage"]["rate"] == 100
            actual.append((row.structure, payload["assignment"], payload["qualification"]))
        assert actual == serial


def test_refuse_wrong_source_and_corrupt_prefix(stopped_publication, tmp_path):
    import pytest
    import sqlite3
    from oeis_learn import maintenance

    c = stopped_publication
    work = tmp_path / "trial"
    with closing(Run(c.catalog, c.state, "cpu")):
        with pytest.raises(ValueError, match="writer"):
            maintenance.convert(c.catalog, c.state, work)
    with pytest.raises(ValueError, match="overlap"):
        maintenance.convert(c.catalog, c.state, c.state / "nested")

    def stop(_):
        raise InterruptedError
    with pytest.raises(InterruptedError):
        maintenance.convert(c.catalog, c.state, work, batch=1, after_batch=stop)
    with sqlite3.connect(work / "active/archive.sqlite") as db:
        db.execute("UPDATE clean_events SET extra='{}'")
    with pytest.raises(ValueError, match="corrupt rebuilt origin|digest|prefix"):
        maintenance.convert(c.catalog, c.state, work)
    with Run(c.catalog, c.state, "cpu"):
        pass
    with pytest.raises(ValueError, match="pin"):
        maintenance.convert(c.catalog, c.state, work)


def test_training_can_resume_without_replaying_discovery(stopped_publication, tmp_path):
    import shutil
    import pytest
    from oeis_learn import maintenance
    from oeis_learn.clean_state import same_checkpoint_value

    c = stopped_publication
    a, b = tmp_path / "straight", tmp_path / "paused"
    maintenance.convert(c.catalog, c.state, a)
    shutil.copytree(a, b)

    def fail(n):
        if n == 2:
            raise InterruptedError("halt after durable step")

    normal = maintenance.train(c.catalog, a, draws=4, batch=8)
    assert normal["steps"] == 4 and normal["draws"] == 4
    with pytest.raises(InterruptedError):
        maintenance.train(c.catalog, b, draws=4, batch=8, save_steps=2, after_step=fail)
    with pytest.raises(ValueError, match="budget"):
        maintenance.train(c.catalog, b, draws=5, batch=8)
    resumed = maintenance.train(c.catalog, b, draws=4, batch=8)
    assert resumed["resumed"] == 2 and resumed["steps"] == 4
    assert maintenance.train(c.catalog, b, draws=4, batch=8)["resumed"] == 4
    values = []
    for work in [a, b]:
        with closing(Run(c.catalog, work / "active", "cpu", inspect_only=True)) as run:
            saved = run.inspected_bundle
            assert saved["pending_search"]["jobs"]
            assert run.writer.version == c.version + 4
            assert run.events.events["first_ids"] == 1
            assert saved["pending_search"]["pending_training_examples"] == 1
            values.append([saved[key] for key in ("learner", "rng", "pending_search", "catalog_order_cursor")])
    assert same_checkpoint_value(*values)
    with closing(Run(c.catalog, b / "active", "cpu")) as run:
        run.drain(learn=False)
        run.update_learner(1)
        run.save()
    with closing(Run(c.catalog, b / "active", "cpu", inspect_only=True)) as run:
        assert run.writer.version == c.version + 5


def test_history_required_for_input_and_replay_independent(stopped_publication, tmp_path):
    import pytest
    from oeis_learn import maintenance
    from oeis_learn.cli import main
    from oeis_learn.rebuild import rebuild
    from oeis_learn.state import replay

    c = stopped_publication
    history = tmp_path / "source.history"
    hidden = tmp_path / "hidden"
    history.rename(hidden)
    trial = tmp_path / "trial"
    with pytest.raises(ValueError, match="missing key"):
        maintenance.convert(c.catalog, c.state, trial)
    hidden.rename(history)
    maintenance.convert(c.catalog, c.state, trial)
    history.rename(hidden)
    c.state.rename(tmp_path / "moved")
    active = trial / "active"
    assert main(["list", "programs", "--state", str(active), "--format", "jsonl"]) == 0
    rows = replay(c.catalog, active, "A000001")
    assert rows and all(r["outcome"] == "pass" for r in rows)
    report = rebuild(c.catalog, active, destination=tmp_path / "repaired", history=tmp_path / "repaired.history",
                     clean=True, withdraw_rules=["add-zero"])
    assert report["original_rows"] == 3 and report["eligible_representatives"] == 3


def test_native_batch_parity(stopped_publication):
    import json
    from oeis_learn import _native
    jobs = stopped_publication.expected
    for job, pair in zip(jobs, json.loads(_native.freeze_batch(jobs)), strict=True):
        assert pair == [_native.validate_assignment(*job), json.loads(_native.frozen_package(*job))]


def test_operator_resume_and_isolated_restart(stopped_publication, tmp_path):
    import json
    import zipfile
    from scripts import maintain_004 as operator
    from oeis_learn.clean_state import selected

    c = stopped_publication
    work = tmp_path / "operation"
    args = ["--device", "cpu", "--catalog", str(c.catalog), "--output", str(work), "--workers", "1"]
    build = ["build", "--source", str(c.state), *args]
    before = selected(c.state, None)[0]
    assert operator.main([*build, "--reserve-gib", "100000000"]) == 1
    assert not (work / "active").exists()
    assert "reserve" in json.loads((work / "summary.json").read_bytes())["error"]
    with closing(Run(c.catalog, c.state, "cpu")):
        assert operator.main([*build, "--reserve-gib", "0"]) == 1
        assert "writer" in json.loads((work / "summary.json").read_bytes())["error"]
    assert operator.main([*build, "--reserve-gib", "0"]) == 0
    candidate = selected(work / "active", None)[0]
    (work / "conversion.json").unlink()
    assert operator.main([*build, "--reserve-gib", "0"]) == 0
    assert selected(c.state, None)[0] == before
    c.state.rename(tmp_path / "away")
    (tmp_path / "source.history").rename(tmp_path / "old")
    assert operator.main(["verify", *args, "--reserve-gib", "0"]) == 0
    assert selected(work / "active", None)[0] == candidate
    with zipfile.ZipFile(work / "review.zip") as archive:
        assert not archive.testzip()
        result = json.loads(archive.read("summary.json"))
        assert result["stage"] == "verified" and not result.get("error")
        assert result["canary"]["model_version"] > candidate["model_version"]
        assert result["canary"]["replay"] == "pass" and result["canary"]["pages"] >= 1
        assert result["source"] == before
        assert result["models"]["verified"] == 2
        assert result["conversion"]["inputs"] == 3
        assert result["conversion"]["retries_needed"] == result["conversion"]["unresolved"] == 0
        assert result["conversion"]["qualification_indices"] > 0
        assert result["training"]["draws"] >= 3
