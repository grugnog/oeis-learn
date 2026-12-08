import json

import pytest

from oeis_learn import _native
from oeis_learn.rewrite import review


def test_binding_scoped_rewrite_and_finite_comparison(catalog):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(30)]})))
    prompt = json.loads(reader.prompt("A000001"))
    structure = "(program (return (add $index (param.get p0))))"
    for value in ("0", "1"):
        package = json.loads(_native.frozen_package(structure, [value]))
        d = review(reader, prompt, structure, [value], package, _native.guest_bytes(), rules=["add-zero"])
        if value == "0":
            assert d["structure"] == "(program (return $index))" and d["assignment"] == []
            assert d["rewrite"]["comparison"]["numeric"] == 30
            assert d["qualification"]["eligible"]
        else:
            assert d["structure"] == structure and d["rewrite"]["disposition"] == "identical"
    with pytest.raises(ValueError, match="unknown rewrite rule"):
        _native.normalize(structure, ["absent"])


def test_counterexample_selects_original_after_independent_comparison(catalog, monkeypatch):
    reader = _native.CatalogReader(
        str(catalog({"A000001": [(i, i if i != 123 else -1) for i in range(510)]}))
    )
    prompt = json.loads(reader.prompt("A000001"))
    original = "(program (return $index))"
    candidate = "(program (return (select (eq $index (param.get p0)) (int 0) $index)))"
    propose = _native.normalize

    def substitute(structure, rules, assignment):
        n = json.loads(propose(structure, rules, assignment))
        n.update(structure=candidate, assignment=["500"])
        return json.dumps(n)

    monkeypatch.setattr(_native, "normalize", substitute)
    for source, binding, disposition in [(original, [], "rejected"), (candidate, ["500"], "identical")]:
        package = json.loads(_native.frozen_package(source, binding))
        d = review(reader, prompt, source, binding, package, _native.guest_bytes())
        assert d["rewrite"]["disposition"] == disposition
        assert d["qualification"]["matched"] == 123
        if disposition == "rejected":
            assert d["structure"] == original
            assert d["rewrite"]["comparison"]["first_difference"][0]["index"] == "500"


def test_resource_improvement_earns_independent_qualification(catalog):
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (local $c0 control) (loop $c0 (to_control (param.get p0)) ) (return $index))"
    assignment = ["1000000"]
    package = json.loads(_native.frozen_package(source, assignment))
    package["rules"]["fuel"] = 100000
    d = review(reader, prompt, source, assignment, package, _native.guest_bytes())
    assert d["rewrite"]["disposition"] == "improvement"
    assert d["rewrite"]["comparison"]["improvements"] == 24
    assert d["qualification"]["matched"] == 24 and d["qualification"]["eligible"]


def test_resume_matches_clean_after_source_advances(catalog, tmp_path, monkeypatch):
    import hashlib
    import sqlite3

    from oeis_learn import rebuild as migration
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, clean, resumed = (tmp_path / name for name in ("source", "clean", "resumed"))
    with Run(root, source, "cpu") as run:
        (prompt,) = run.page()
        for expr in ("$index", "(add $index (int 0))", "(mul (int 1) $index)"):
            run.submit(prompt, f"(program (return {expr}))")
        run.drain(learn=False)

    def source_hashes():
        return {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in source.iterdir()
            if p.is_file() and not p.name.endswith(("-shm", "-wal"))
        }

    before = source_hashes()
    report = migration.rebuild(root, source)
    assert source_hashes() == before
    assert report["original_rows"] == 3 and report["dispositions"] == {"representative": 1, "alias": 2}
    expected = migration.rebuild(root, source, destination=clean)

    def interrupt(count):
        assert count == 1
        with pytest.raises(ValueError, match="another rebuild"):
            migration.rebuild(root, source, destination=resumed)
        raise RuntimeError("injected interruption")

    with pytest.raises(RuntimeError, match="injected interruption"):
        migration.rebuild(root, source, destination=resumed, after_batch=interrupt, batch_size=1)
    assert not resumed.exists()
    with Run(root, source, "cpu") as run:
        run.save()
        run.save()
    enumerate_inputs = migration.inputs
    monkeypatch.setattr(migration, "inputs", lambda *a: reversed(list(enumerate_inputs(*a))))
    actual = migration.rebuild(root, source, destination=resumed)
    assert expected == actual
    assert (
        saved_status(clean, "A000001")["rebuild_inputs"] == saved_status(resumed, "A000001")["rebuild_inputs"]
    )
    with sqlite3.connect(resumed / "archive.sqlite") as db:
        db.execute("UPDATE rebuild_inputs SET decision='changed'")
    with pytest.raises(ValueError, match="rebuilt input inventory"):
        Run(root, resumed, "cpu")


def test_rebuild_retries_source_failure_and_keeps_first_attempt(catalog, tmp_path):
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(131)]})
    source, dest = tmp_path / "source", tmp_path / "destination"
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
    (original,) = (root / "git-bfiles").iterdir()
    original.rename(root / "absent")
    first = rebuild(root, source, destination=dest)
    assert first["dispositions"] == {"unresolved": 1}
    (root / "absent").rename(original)
    again = rebuild(root, source, destination=dest)
    assert again["dispositions"] == {"representative": 1}
    (item,) = saved_status(dest, "A000001")["rebuild_inputs"]
    assert item["prior_attempts"][0]["evidence"]["qualification"]["matched"] == 120
    assert item["evidence"]["qualification"]["matched"] == 131


def test_legacy_frozen_bindings_and_rejected_rewrite_survive_rebuild(catalog, tmp_path, monkeypatch):
    import sqlite3

    from conftest import legacy_archive

    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import replay, saved_status

    root = catalog({"A000001": [(i, i + 2) for i in range(24)]})
    source, dest = tmp_path / "source", tmp_path / "dest"
    structure = "(program (return (add $index (param.get p0))))"
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], structure)
        run.drain()
    with sqlite3.connect(source / "archive.sqlite") as db:
        legacy_archive(db, version=2)
    (old,) = replay(root, source, "A000001")
    assert old["kind"] == "short" and old["outcome"] == "pass"
    normalize = _native.normalize

    def propose(s, rules=None, assignment=None):
        n = json.loads(normalize(s, rules, assignment))
        if assignment == ["2"]:
            n.update(structure="(program (return $index))", assignment=[], slot_map=[])
        return json.dumps(n)

    monkeypatch.setattr(_native, "normalize", propose)
    report = rebuild(root, source, destination=dest)
    assert report["dispositions"] == {"original_fallback": 1}
    (row,) = saved_status(dest, "A000001")["qualifications"]
    assert row["assignment"] == ["2"] and row["qualification"]["eligible"]
    first = row["rewrite"]["comparison"]["first_difference"]
    assert [outcome["value"] for outcome in first] == ["2", "0"]
    assert replay(root, dest, "A000001")[0]["outcome"] == "pass"


def test_interruption_rolls_back_uncommitted_batch(catalog, tmp_path, monkeypatch):
    import sqlite3

    from oeis_learn import rebuild as migration
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, dest = tmp_path / "source", tmp_path / "dest"
    with Run(root, source, "cpu") as run:
        (prompt,) = run.page()
        run.submit(prompt, "(program (return $index))")
        run.submit(prompt, "(program (return (add $index (int 0))))")
        run.drain(learn=False)
    review_one = migration.review
    count = 0

    def interrupt(*args, **kwargs):
        nonlocal count
        count += 1
        if count == 2:
            raise RuntimeError("before commit")
        return review_one(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(migration, "review", interrupt)
        with pytest.raises(RuntimeError, match="before commit"):
            migration.rebuild(root, source, destination=dest)
    with sqlite3.connect(tmp_path / ".dest.requalify" / "journal.sqlite") as db:
        assert db.execute("SELECT count(*) FROM inputs").fetchone() == (0,)
    assert migration.rebuild(root, source, destination=dest)["original_rows"] == 2


def test_rebuild_ranks_distinct_eligible_bindings_by_source_identity(catalog, tmp_path):
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    source, dest = tmp_path / "source", tmp_path / "dest"
    structure = "(program (return (select (lt $index (int 0)) (param.get p0) $index)))"
    with Run(root, source, "cpu") as run:
        (prompt,) = run.page()
        for value in ["9", "2"]:
            d = review(
                run.reader,
                prompt,
                structure,
                [value],
                json.loads(_native.frozen_package(structure, [value])),
                _native.guest_bytes(),
            )
            run.verified(d)
            run.save()
    report = rebuild(root, source, destination=dest)
    assert (report["original_rows"], report["canonical_templates"], report["distinct_fitted_programs"]) == (
        2,
        1,
        2,
    )
    rows = saved_status(dest, "A000001")
    originals = {row["rebuild_input"]: row for row in rows["qualifications"]}
    winner = min(originals)
    assert {r["representative"] for r in rows["rebuild_inputs"]} == {winner}
    assert [row["rebuild_input"] for row in originals.values() if row["representative"]] == [winner]
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        assert len(run.archive.training_rows["A000001"]) == 1
        assert run.archive.has_binding("A000001", structure, originals[winner]["assignment"])


def test_rebuild_recovers_a_blocked_read_and_finishes_the_next_input(catalog, tmp_path, monkeypatch):
    import os

    from oeis_learn import workers
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(131)], "A000002": [(i, i) for i in range(30)]})
    source = tmp_path / "source"
    with Run(root, source, "cpu") as run:
        for prompt in run.page():
            run.submit(prompt, "(program (return $index))")
        run.drain(learn=False)
    obj = next(p for p in (root / "git-bfiles").iterdir() if len(p.read_text().splitlines()) == 131)
    healthy = obj.read_bytes()
    obj.unlink()
    os.mkfifo(obj)
    monkeypatch.setattr(workers, "AUDIT_WALL_SECONDS", 5.0)
    report = rebuild(root, source)
    assert report["dispositions"] == {"unresolved": 1, "representative": 1}
    (blocked,) = [r for r in report["inputs"] if r["entry"] == "A000001"]
    assert "wall deadline" in blocked["detail"]
    from oeis_learn.state import replay
    interrupted, = replay(root, source, "A000001")
    assert interrupted["outcome"] == "worker_interrupted"
    assert interrupted["recorded"]["matched"] == 131
    obj.unlink()
    obj.write_bytes(healthy)
    assert replay(root, source, "A000001")[0]["outcome"] == "pass"
