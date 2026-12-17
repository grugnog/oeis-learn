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


def test_candidate_package_failure_keeps_valid_original(catalog, tmp_path, monkeypatch):
    from oeis_learn.run import Run
    from oeis_learn.rebuild import rebuild
    from oeis_learn.workers import audit_job

    root = catalog({"A000001": [(i, i) for i in range(26)]})
    original = "(program (return (add $index (int 0))))"
    candidate = "(program (return $index))"
    source = tmp_path / "source"
    package = _native.frozen_package
    def lower(structure, assignment):
        if structure == candidate:
            raise ValueError("candidate lowering failed")
        return package(structure, assignment)
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        job = dict(prompt=prompt, fit=dict(structure=original, assignment=[]),
                   executable=json.loads(package(original, [])))
        monkeypatch.setattr(_native, "frozen_package", lower)
        evidence, _ = audit_job(run.reader, job)
        assert evidence["qualification"]["eligible"] and evidence["structure"] == original
        assert "add-zero" in evidence["rewrite"]["trace"]
        run.verified(evidence)
    report = rebuild(root, source)
    row, = report["inputs"]
    assert row["disposition"] == "original_fallback" and row["matched"] == 26
    assert "candidate lowering failed" in row["rewrite_evidence"]["detail"]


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


@pytest.mark.parametrize("initial_workers,resume_workers", [(1, 2), (2, 1)])
def test_resume_matches_clean_after_source_advances(catalog, tmp_path, monkeypatch, initial_workers, resume_workers):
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
            if p.is_file()
        }

    before = source_hashes()
    source.chmod(0o555)
    for path in source.iterdir():
        if path.is_file():
            path.chmod(0o444)
    try:
        report = migration.rebuild(root, source)
        expected = migration.rebuild(root, source, destination=clean)
    finally:
        source.chmod(0o755)
        for path in source.iterdir():
            if path.is_file():
                path.chmod(0o644)
    assert source_hashes() == before
    assert report["original_rows"] == 3 and report["dispositions"] == {"representative": 1, "alias": 2}
    second = migration.rebuild(root, clean)
    assert second["dispositions"] == expected["dispositions"]
    assert {(r["input"], r["representative"]) for r in second["inputs"]} == {
        (r["input"], r["representative"]) for r in expected["inputs"]}

    def interrupt(count):
        assert count == 1
        with pytest.raises(ValueError, match="another rebuild"):
            migration.rebuild(root, source, destination=resumed)
        raise RuntimeError("injected interruption")

    with pytest.raises(RuntimeError, match="injected interruption"):
        migration.rebuild(root, source, destination=resumed, after_batch=interrupt, batch_size=1, workers=initial_workers)
    assert not resumed.exists()
    with sqlite3.connect(tmp_path / ".resumed.requalify" / "journal.sqlite") as db:
        assert db.execute("SELECT count(*) FROM inputs").fetchone() == (1,)
        first, = db.execute("SELECT id FROM inputs").fetchone()
        assert db.execute("SELECT stage,attempts,originals,last_id FROM progress").fetchone() == (
            "evaluating", 1, 1, first)
        db.executescript("""CREATE TABLE old_commits AS SELECT id FROM inputs;
            CREATE TRIGGER keep_committed BEFORE INSERT ON inputs WHEN NEW.id IN (SELECT id FROM old_commits)
            BEGIN SELECT raise(ABORT,'re-evaluated a committed original'); END;""")
    with Run(root, source, "cpu") as run:
        run.save()
        run.save()
    enumerate_inputs = migration.inputs
    monkeypatch.setattr(migration, "inputs", lambda *a: reversed(list(enumerate_inputs(*a))))
    actual = migration.rebuild(root, source, destination=resumed, workers=resume_workers)

    def decisions(path, report):
        from oeis_learn import qualification

        # Verify each journal against its own evidence, including the cache mode.
        with sqlite3.connect(tmp_path / f".{path.name}.requalify" / "journal.sqlite") as db:
            digest = migration.inventory(db, report["receipt"])["journal_digest"]
            assert digest == report["journal_digest"]
        rows = saved_status(path, "A000001")["rebuild_inputs"]
        with sqlite3.connect(path / "archive.sqlite") as db:
            for row in rows:
                field = "active_audit" if row["disposition"] == "representative" else "published_audit"
                audit = db.execute("SELECT * FROM qualification_audits WHERE id=?", (row[field],)).fetchone()
                evidence = row["evidence"]
                payload = qualification.read_record(qualification.AuditRow(*audit), evidence["revision"])
                assert payload["rewrite"] == evidence["rewrite"]
                original = row["incoming_audit"]
                assert original["id"] == row["input"]
                assert "incoming_audit" not in payload["rewrite"]
                assert original["rewrite"]["original"] == evidence["rewrite"]["original"]
                # An interrupted parallel batch may have cached an uncommitted
                # comparison. Its mode changes the verified digest, not the decision.
                coverage = evidence["rewrite"]["coverage"]
                if coverage["mode"] == "reused":
                    assert path == resumed and initial_workers > 1
                    coverage["mode"] = "fresh"
                payload["rewrite"] = evidence["rewrite"]
                row[field] = payload
        return {k: v for k, v in report.items() if k != "journal_digest"}, rows

    assert decisions(clean, expected) == decisions(resumed, actual)
    with sqlite3.connect(resumed / "archive.sqlite") as db:
        db.execute("UPDATE rebuild_inputs SET decision='changed'")
    with pytest.raises(ValueError, match="rebuilt input inventory"):
        Run(root, resumed, "cpu")


def test_read_prior_inline_publication_generations(monkeypatch):
    import sqlite3
    from types import SimpleNamespace
    from oeis_learn import rebuild as migration

    with sqlite3.connect(":memory:") as db:
        db.executescript("""CREATE TABLE rebuild_inputs(generation,id,entry,data,PRIMARY KEY(generation,id));
            INSERT INTO rebuild_inputs VALUES(7,'a','A000001','{"detail":"missing","rule":"one"}'),
                                             (7,'b','A000002','{"detail":"old","rule":"two"}');
            CREATE TABLE rebuild_receipts(generation PRIMARY KEY,report);""")
        rows = [dict(input="b", generation=4), dict(input="a", generation=2)]
        db.execute("INSERT INTO rebuild_receipts VALUES(7,?)", (json.dumps(dict(inputs=rows)),))
        monkeypatch.setattr(migration, "publication", lambda *args: ({}, {"rebuild_inventory":{"generation":7}}, ""))
        evidence = SimpleNamespace(db=db, archive_version=2, has_qualifications=False, records=lambda *args: ())
        selected = list(migration.inputs(evidence, 9, "A000002"))
        assert [row[:4] for row in selected] == [("b","A000002",4,"two")]
        assert {row[:3] for row in migration.inputs(evidence, 9, None)} == {("a","A000001",2),("b","A000002",4)}


def test_compact_publication_and_second_rebuild(catalog, tmp_path, monkeypatch):
    import sqlite3

    from oeis_learn import rebuild as migration, rebuild_inventory
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, dest, second = (tmp_path / name for name in ("source", "dest", "second"))
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        for expr in ("$index", "(add $index (int 0))"):
            run.submit(prompt, f"(program (return {expr}))")
            run.drain(learn=False)
            run.save()
    detailed = migration.rebuild(root, source)
    monkeypatch.setattr(rebuild_inventory, "INLINE_INPUT_LIMIT", 1)
    report = migration.rebuild(root, source, destination=dest, workers=2)
    assert "inputs" not in report and report["original_rows"] == 2
    assert report == migration.rebuild(root, source, destination=dest)
    with sqlite3.connect(dest / "archive.sqlite") as db:
        stored, = db.execute("SELECT report FROM rebuild_receipts").fetchone()
        assert "inputs" not in json.loads(stored)
        assert db.execute("SELECT count(*) FROM rebuild_receipts").fetchone() == (1,)
    source_rows = sorted((r["input"], r["generation"], r["disposition"]) for r in detailed["inputs"])
    details = tmp_path / "second.jsonl"
    again = migration.rebuild(root, dest, workers=2, details_file=details)
    assert "inputs" not in again and again["details"]["count"] == 2
    rows = map(json.loads, details.read_text().splitlines())
    assert sorted((r["input"], r["generation"], r["disposition"]) for r in rows) == source_rows
    assert migration.rebuild(root, dest, destination=second)["dispositions"] == report["dispositions"]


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
    again = rebuild(root, source, destination=dest, workers=2)
    assert again["dispositions"] == {"representative": 1}
    (item,) = saved_status(dest, "A000001")["rebuild_inputs"]
    assert item["prior_attempts"][0]["evidence"]["qualification"]["matched"] == 120
    assert item["evidence"]["qualification"]["matched"] == 131
    rebuilt = tmp_path / "second"
    rebuild(root, dest, destination=rebuilt)
    second, = saved_status(rebuilt, "A000001")["rebuild_inputs"]
    assert second["input"] == item["input"] and second["prior_attempts"] == item["prior_attempts"]
    import sqlite3
    with sqlite3.connect(tmp_path / ".destination.requalify" / "journal.sqlite") as db:
        for n in (250, 1000):
            db.executemany("INSERT INTO retries VALUES(?,?)", [(str(i), "first") for i in range(n)])
            db.execute("INSERT INTO retries VALUES('0','second')")
            plan = db.execute("EXPLAIN QUERY PLAN SELECT data FROM retries WHERE id=? ORDER BY rowid", ("0",))
            assert any("retries_by_input" in row[-1] for row in plan)
            assert db.execute("SELECT data FROM retries WHERE id='0' ORDER BY rowid").fetchall() == [
                ("first",), ("second",)]
            db.rollback()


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
    from oeis_learn.clean_state import clean_state
    clean = tmp_path / "clean"
    history = tmp_path / "cold"
    clean_state(root, dest, clean, history, original_state=source)
    (selected,) = saved_status(clean, "A000001")["qualifications"]
    assert selected["assignment"] == ["2"] and selected["structure"] == structure
    assert selected["rewrite"]["comparison"]["first_difference"] == first
    history.rename(tmp_path / "offline")
    assert replay(root, clean, "A000001")[0]["outcome"] == "pass"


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


def test_rebuild_and_live_choose_the_same_eligible_binding(catalog, tmp_path):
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
    winner, = [key for key, row in originals.items() if row["assignment"] == ["2"]]
    assert [row["assignment"] for row in saved_status(source, "A000001")["qualifications"]
            if row["representative"]] == [["2"]]
    assert {r["representative"] for r in rows["rebuild_inputs"]} == {winner}
    assert [row["rebuild_input"] for row in originals.values() if row["representative"]] == [winner]
    with Run(root, dest, "cpu", archive_transfer=True) as run:
        assert len(run.archive.training_rows["A000001"]) == 1
        assert json.loads(run.archive.representatives["A000001", structure][-2]) == ["2"]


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
    assert interrupted["matched"] == interrupted["executed"] == blocked["matched"] == 120
    assert interrupted["checked_indices"] == [str(i) for i in range(120)]
    assert interrupted["audit_id"] and interrupted["audit_context"]
    assert interrupted["recorded"]["matched"] == blocked["recorded"]["matched"] == 131
    assert interrupted["audit_id"] == blocked["audit_id"]
    import sqlite3
    with sqlite3.connect(root / "inventory.sqlite") as db:
        record, = db.execute("SELECT result FROM processed WHERE aid='A000001'").fetchone()
        db.execute("UPDATE processed SET result=json_remove(result,'$.projections') WHERE aid='A000001'")
    before_execution, = replay(root, source, "A000001")
    assert before_execution["executed"] == 0 and before_execution["checked_indices"] == []
    assert before_execution["audit_id"] == interrupted["audit_id"]
    with sqlite3.connect(root / "inventory.sqlite") as db:
        db.execute("UPDATE processed SET result=? WHERE aid='A000001'", (record,))
    obj.unlink()
    obj.write_bytes(healthy)
    assert replay(root, source, "A000001")[0]["outcome"] == "pass"


def test_comparison_retry_replaces_active_fallback(catalog, tmp_path, monkeypatch):
    from oeis_learn import rebuild as migration
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(28)]})
    source, dest = tmp_path / "source", tmp_path / "destination"
    original = "(program (return (add $index (int 0))))"
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], original)
        run.drain(learn=False)
    def interrupted(*args):
        raise ValueError("comparison deadline")
    with monkeypatch.context() as patch:
        patch.setattr(migration.RebuildReader, "compare_pair", interrupted)
        first = migration.rebuild(root, source, destination=dest)
        assert first["dispositions"] == {"original_fallback": 1}
        assert first["comparison_retries"] == 1
    final = migration.rebuild(root, source, destination=dest)
    assert final["eligible_representatives"] == 1 and final["comparison_retries"] == 0
    info = saved_status(dest, "A000001")
    assert info["first_solution"]["structure"] == "(program (return $index))"
    assert info["rebuild_inputs"][0]["prior_attempts"][0]["evidence"]["rewrite"]["detail"] == "comparison deadline"
    with Run(root, dest, "cpu") as run:
        assert list(run.archive.examples["A000001"]) == ["(program (return $index))"]


def test_rebuilt_edit_pool_is_independent_of_hidden_winner(catalog, tmp_path):
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    structure = "(program (return (select (lt $index (param.get p0)) (int 0) (param.get p1))))"
    restored = []
    for winner in (1, 11):
        root = catalog({"A000001": [(i, 0 if i < 20 else winner) for i in range(40)],
                        "A000002": [(i, 0 if i < 7 else 1) for i in range(40)]},
                       name=f"catalog-{winner}")
        source, dest = tmp_path / f"source-{winner}", tmp_path / f"rebuild-{winner}"
        with Run(root, source, "cpu", seed=7) as run:
            prompt, partial = run.page()
            run.submit(partial, "(program (return (int 0)))")
            run.drain(learn=False)
            assert run.counts.get("A000002") == 7 and "A000002" not in run.archive.examples
            for value in range(1, 12):
                binding = ["20", str(value)]
                package = json.loads(_native.frozen_package(structure, binding))
                run.verified(review(run.reader, prompt, structure, binding, package, _native.guest_bytes()))
        rebuild(root, source, destination=dest)
        run = Run(root, dest, "cpu")
        try:
            assert run.counts.get("A000002") == 7
            assert run.parents["A000002"].winner["score"]["exact"] == 7
            choices = run.parents["A000001"].choices()
            assert len(choices) == 9
            run.rng.seed(7)
            restored.append(([p["assignment"] for p in choices],
                             [_native.edits([run.edit_input(prompt, run.rng.choice(choices))])[0] for _ in range(10)]))
        finally:
            run.close()
    assert restored[0] == restored[1]


@pytest.mark.hip
@pytest.mark.parametrize("source_device", ["hip", "cpu"])
def test_two_hip_arms_restore_same_model_draws(catalog, tmp_path, source_device):
    import torch
    import shutil
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, rebuilt = tmp_path / "source", tmp_path / "rebuilt"
    with Run(root, source, source_device, seed=31) as run:
        prompt, = run.page()
        run.submit(prompt, "(program (return $index))")
        run.drain()
        source_rng = torch.cuda.get_rng_state() if source_device == "hip" else None
    rebuild(root, source, destination=rebuilt)
    draws = []
    for arm in ("first", "second"):
        target = tmp_path / arm
        shutil.copytree(rebuilt, target)
        with Run(root, target, "hip") as run:
            if source_rng is not None:
                assert torch.equal(torch.cuda.get_rng_state(), source_rng)
            memory, padding = run.encode([prompt])
            draws.append(run.writer.sample(memory, padding, [64]))
    assert draws[0] == draws[1]


@pytest.mark.parametrize("version,damage", [(3, None), (4, "missing"), (4, "first")])
def test_tagged_inventory_survives_a_second_conversion(catalog, tmp_path, version, damage):
    import sqlite3
    from conftest import legacy_archive
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(40)]})
    source, target, another = (tmp_path / name for name in ("source", "first", "second"))
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
    with sqlite3.connect(source / "archive.sqlite") as db:
        legacy_archive(db, version=version)
        if damage == "missing":
            db.execute("DELETE FROM solution_tags")
        elif damage == "first":
            db.execute("UPDATE solution_tags SET first_solution=0")
    report = rebuild(root, source)
    first = rebuild(root, source, destination=target)
    second = rebuild(root, target, destination=another)
    for result in (report, first, second):
        row, = result["inputs"]
        assert row["input"] == first["inputs"][0]["input"]
        assert row["disposition"] == ("unresolved" if damage else "representative")
        if damage:
            assert row["detail"] == ("missing saved solution tags" if damage == "missing" else
                                     "inconsistent first solution marker")
    if damage:
        row, = saved_status(another, "A000001")["rebuild_inputs"]
        assert row["input"] == first["inputs"][0]["input"]


def test_later_tiered_binding_with_historical_mirror(catalog, tmp_path):
    import sqlite3
    from conftest import legacy_archive
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.state import replay

    root = catalog({"A000001": [(i, i) for i in range(100)]})
    source = tmp_path / "mixed"
    structure = "(program (return (select (lt $index (int 0)) (param.get p0) $index)))"
    def add(run, value):
        prompt = json.loads(run.reader.prompt("A000001"))
        package = json.loads(_native.frozen_package(structure, [value]))
        run.verified(review(run.reader, prompt, structure, [value], package, _native.guest_bytes()))
    with Run(root, source, "cpu") as run:
        add(run, "3")
    with sqlite3.connect(source / "archive.sqlite") as db:
        legacy_archive(db, version=4)
    with Run(root, source, "cpu") as run:
        add(run, "7")
    report = rebuild(root, source)
    assert report["original_rows"] == 2
    assert report["dispositions"] == {"representative": 1, "alias": 1}
    assert {tuple(r["rewrite_evidence"]["original"]["assignment"]) for r in report["inputs"]} == {("3",), ("7",)}
    assert [r["outcome"] for r in replay(root, source, "A000001", generation=2)] == ["pass", "pass"]


def test_comparison_coverage_at_finite_boundary(catalog):
    for count, end in [(10001, True), (10002, False)]:
        import sqlite3
        path = catalog({"A000001": [(i, i) for i in range(count)]}, name=f"size-{count}")
        with sqlite3.connect(path / "inventory.sqlite") as db:
            db.execute("UPDATE entries SET metadata=json_set(metadata,'$.domain','finite')")
        reader = _native.CatalogReader(str(path))
        inputs = json.loads(reader.comparison_inputs("A000001", reader.revision))
        assert inputs["published"] == 10001
        assert inputs["domain_exhausted"] is end
        assert inputs["published_coverage"] == ("source_end" if end else "cap")


def test_missing_old_mirror_preserves_later_audit(catalog, tmp_path):
    import sqlite3
    from oeis_learn.run import Run
    from oeis_learn.state import replay

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source = tmp_path / "source"
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        run.submit(prompt, "(program (return $index))")
        run.drain(learn=False)
        run.save()
        s = "(program (return (int 0)))"
        run.verified(review(run.reader, prompt, s, [], json.loads(_native.frozen_package(s, [])),
                            _native.guest_bytes()))
    with sqlite3.connect(source / "archive.sqlite") as db:
        from conftest import forensic_tables
        forensic_tables(db)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("DELETE FROM discoveries WHERE generation=1")
    results = replay(root, source, "A000001", generation=2)
    assert sorted(r["outcome"] for r in results) == ["mismatch", "unavailable"]


def test_inventory_probes_scale_with_single_generation_size():
    import sqlite3
    from types import SimpleNamespace
    from oeis_learn.rebuild import inputs
    from oeis_learn import qualification

    def work(size):
        db = sqlite3.connect(":memory:")
        try:
            db.executescript("""
                CREATE TABLE discoveries(revision,entry,structure,generation,PRIMARY KEY(revision,entry,structure));
                CREATE INDEX discovery_generation ON discoveries(generation);
                CREATE TABLE discovery_members(generation,entry,structure);
            """)
            qualification.create(db)
            for i in range(size):
                s = str(i)
                db.execute("INSERT INTO discoveries VALUES('rev','A000001',?,1)", (s,))
                db.execute("INSERT INTO discovery_members VALUES(1,'A000001',?)", (s,))
                db.execute("INSERT INTO qualification_audits VALUES(?,1,'A000001',?,'rule',X'00','{}',1)", (s,s))
            ticks = []
            db.set_progress_handler(lambda: ticks.append(1) or 0, 100)
            source = SimpleNamespace(db=db, reader=SimpleNamespace(revision="rev"), archive_version=5,
                                     has_qualifications=True, records=lambda *_: ())
            assert list(inputs(source, 1, None)) == []
            return len(ticks)
        finally:
            db.close()
    assert work(400) < 3 * work(200)


def test_equal_coverage_distinct_diagnostics_get_published(catalog, tmp_path, monkeypatch):
    from oeis_learn import rebuild as migration
    from oeis_learn.run import Run
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(28)]})
    source, dest = tmp_path / "source", tmp_path / "dest"
    with Run(root, source, "cpu") as run:
        run.submit(run.page()[0], "(program (return $index))")
        run.drain(learn=False)
    qualify = migration.RebuildReader.qualify
    detail = "read interrupted"
    def unavailable(self, *args, **kwargs):
        q = json.loads(qualify(self, *args, **kwargs))
        q.update(stop_reason="source_unavailable", detail=detail, source_end=False, eligible=False)
        return json.dumps(q)
    monkeypatch.setattr(migration.RebuildReader, "qualify", unavailable)
    migration.rebuild(root, source, destination=dest)
    detail = "device offline"
    migration.rebuild(root, source, destination=dest)
    migration.rebuild(root, source, destination=dest)
    status = saved_status(dest, "A000001")
    assert status["save_generation"] == 2
    row, = status["rebuild_inputs"]
    assert row["evidence"]["qualification"]["detail"] == "device offline"
    prior, = row["prior_attempts"]
    assert prior["evidence"]["qualification"]["detail"] == "read interrupted"

def test_commuted_first_use_has_one_qualified_representative(catalog, tmp_path):
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, 1) for i in range(24)]})
    with Run(root, tmp_path / "source", "cpu") as run:
        prompt, = run.page()
        for slot, values in (("p0", ["2", "3"]), ("p1", ["3", "2"])):
            source = f"(program (return (sub (add (param.get p0) (param.get p1)) (mul (param.get {slot}) (param.get {slot})))))"
            package = json.loads(_native.frozen_package(source, values))
            evidence = review(run.reader, prompt, source, values, package, _native.guest_bytes())
            assert evidence["qualification"]["eligible"]
            run.verified(evidence)
        assert len(run.archive.training_rows["A000001"]) == 1


def test_conversion_pins_committed_frames_while_source_advances(catalog, tmp_path):
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, dest = tmp_path / "source", tmp_path / "converted"
    with Run(root, source, "cpu") as writer:
        writer.archive.db.execute("PRAGMA wal_autocheckpoint=0")
        prompt, = writer.page()
        writer.submit(prompt, "(program (return $index))")
        writer.drain(learn=False)
        writer.save()
        assert (source / "archive.sqlite-wal").stat().st_size > 0
        def advance(_):
            writer.submit(prompt, "(program (return (add $index (int 0))))")
            writer.drain(learn=False)
            writer.save()
        report = rebuild(root, source, generation=1, destination=dest, batch_size=1, after_batch=advance)
        assert writer.archive.generation == 2
        assert report["receipt"]["generation"] == 1 and report["original_rows"] == 1
        assert rebuild(root, source, generation=2)["original_rows"] == 2


def test_worker_and_review_keep_dual_exhaustion_distinct_from_interruption(catalog):
    from oeis_learn.workers import audit_job

    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(25)]})))
    prompt = json.loads(reader.prompt("A000001"))
    source = ("(program (local $c0 control) (loop $c0 (to_control (param.get p0)) ) "
              "(return (add (to_bigint (get $c0)) (int 0))))")
    binding = ["10000000"]
    package = json.loads(_native.frozen_package(source, binding))
    job = dict(prompt=prompt, fit=dict(structure=source, assignment=binding), executable=package)
    # v5 removes the empty loop, so pin the historical arm for dual exhaustion.
    assert audit_job(reader, job)[0]["rewrite"]["disposition"] == "improvement"
    job["rewrite_rules"] = list(_native.DEFAULT_REWRITE_RULES)
    offline = review(reader, prompt, source, binding, package, _native.guest_bytes(), rules=job["rewrite_rules"])
    live, _ = audit_job(reader, job)
    assert live["rewrite"] == offline["rewrite"]
    assert live["qualification"] == offline["qualification"]
    assert live["structure"] == source
    pair = live["rewrite"]["comparison"]["first_difference"]
    assert [side["outcome"] for side in pair] == ["fuel_exhausted"] * 2
    interrupted, _ = audit_job(reader, dict(job, rewrite_fallback={"detail": "worker lost"}))
    assert interrupted["structure"] == source
    assert interrupted["rewrite"]["disposition"] == "inconclusive"
    assert "comparison" not in interrupted["rewrite"]


@pytest.mark.parametrize("size,source,stop", [
    (21, "bfile", "source_end"), (10002, "bfile", "cap"),
    (23, "main", "source_limited"), (131, "missing", "source_unavailable"),
])
def test_selected_program_requires_its_own_published_window(catalog, size, source, stop):
    from oeis_learn.workers import audit_job

    root = catalog({"A000001": [(i, i) for i in range(size)]}, source=source)
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    original = "(program (return (add $index (int 0))))"
    package = json.loads(_native.frozen_package(original, []))
    job = dict(prompt=prompt, fit=dict(structure=original, assignment=[]), executable=package)
    live, _ = audit_job(reader, job)
    offline = review(reader, prompt, original, [], package, _native.guest_bytes())
    assert live["qualification"] == offline["qualification"]
    assert live["rewrite"] == offline["rewrite"]
    fallback = source == "missing"
    assert live["rewrite"]["retry"] is fallback
    assert live["structure"] == (original if fallback else "(program (return $index))")
    q = live["qualification"]
    assert q["stop_reason"] == stop
    assert q["eligible"] == (stop in ("cap", "source_end"))
    assert q["matched"] == (120 if fallback else min(size, 10001))
    assert q["held_out"] == q["matched"] - len(prompt["terms"])
    assert q["checked_indices"] == list(map(str, range(q["matched"])))


@pytest.mark.parametrize("expr", ["$index", "(int 0)", "(to_bigint (to_control (sub $index (int 1))))"])
def test_source_change_during_qualification_is_unresolved(catalog, tmp_path, expr):
    from contextlib import closing
    from oeis_learn.tested import TestedStore

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = f"(program (return {expr}))"

    class Moving:
        def __getattr__(self, name):
            return getattr(reader, name)

        def qualify(self, *args, **kwargs):
            q = reader.qualify(*args, **kwargs)
            next((root / "git-bfiles").iterdir()).rename(root / "offline")
            return q

    with closing(TestedStore(tmp_path / "cache")) as cache:
        d = review(Moving(), prompt, source, [], json.loads(_native.frozen_package(source, [])),
                   _native.guest_bytes(), cache=cache)
        assert not d["qualification"]["eligible"]
        assert d["qualification"]["stop_reason"] == "source_conflict"
        assert cache.stats["qualification.transient"] == 1
        assert d["qualification"]["observation"]["stop_reason"] in ("mismatch", "source_end", "invalid_operation")


def test_interrupted_fallback_keeps_prior_comparison():
    from oeis_learn.workers import interrupted_audit

    job = dict(cursor="A000001", prompt=dict(entry="A000001", revision="r", terms=[]),
               fit=dict(structure="(program (return $index))", assignment=[]),
               executable={}, rewrite_fallback=dict(disposition="inconclusive", retry=True,
                                                   detail="comparison worker interrupted"))
    saved = interrupted_audit(job, "admit", "worker lost")
    assert saved["rewrite"] == job["rewrite_fallback"]
    assert saved["qualification"]["stop_reason"] == "worker_interrupted"


def test_changed_domain_during_comparison_cannot_certify_proposal(catalog):
    import sqlite3

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    reader = _native.CatalogReader(str(root))
    prompt = json.loads(reader.prompt("A000001"))
    source = "(program (return (add $index (int 0))))"

    def compare(*args):
        result = _native.compare_frozen(*args)
        with sqlite3.connect(root / "inventory.sqlite") as db:
            db.execute("""UPDATE entries SET metadata=json_set(metadata, '$.domain', 'infinite')""")
        return result

    d = review(reader, prompt, source, [], json.loads(_native.frozen_package(source, [])),
               _native.guest_bytes(), compare_pair=compare)
    assert d["structure"] == source
    assert d["rewrite"]["retry"] and d["rewrite"]["disposition"] == "inconclusive"
    q = d["qualification"]
    assert not q["eligible"] and q["stop_reason"] == "source_conflict"
    assert q["observation"]["eligible"] and q["observation"]["matched"] == 24
    stable = review(reader, prompt, source, [], json.loads(_native.frozen_package(source, [])),
                    _native.guest_bytes())
    assert stable["qualification"]["eligible"] and stable["qualification"]["matched"] == 24


def test_four_origin_repair_and_exhaustive_control(catalog, tmp_path, monkeypatch):
    import sqlite3
    from oeis_learn import rebuild as migration
    from oeis_learn.run import Run

    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in range(1, 5)})
    source, dest = tmp_path / "source", tmp_path / "dest"
    with Run(root, source, "cpu") as run:
        for prompt in run.page():
            source_text = "(program (return (add $index (int 0))))"
            run.verified(review(run.reader, prompt, source_text, [],
                                json.loads(_native.frozen_package(source_text, [])), _native.guest_bytes(),
                                rules=[]))

    real_compare = migration.RebuildReader.compare_pair
    real_check, real_recover = migration.RebuildReader.qualify, migration.recover
    calls = []
    stage = 0
    def compare(self, aid, *args):
        calls.append(aid)
        if aid == "A000001":
            outcome = dict(index="0", outcome="fuel_exhausted", value=None)
            return json.dumps(dict(disposition="inconclusive", executed=1, numeric=0, equal_errors=0,
                                   improvements=0, recoveries=[], stop_reason="dual_exhaustion",
                                   first_difference=[outcome, outcome]))
        if aid == "A000002" and stage < 2:
            raise ValueError("worker lost")
        return real_compare(self, aid, *args)
    def check(self, aid, revision, *args, **kw):
        if aid == "A000003" and not stage:
            from oeis_learn import qualification as q
            return q.encode(q.interrupted(aid, revision, kw["prompt"], q.POLICY, [], "", None, "lost"))
        return real_check(self, aid, revision, *args, **kw)
    def recover(evidence, aid, *args):
        if aid == "A000004" and not stage:
            raise ValueError("missing original")
        return real_recover(evidence, aid, *args)
    monkeypatch.setattr(migration.RebuildReader, "compare_pair", compare)
    monkeypatch.setattr(migration.RebuildReader, "qualify", check)
    monkeypatch.setattr(migration, "recover", recover)
    def resume():
        return migration.rebuild(root, source, destination=dest, selective=True)
    first = resume()
    assert first["dispositions"] == {"original_fallback": 2, "unresolved": 2}
    assert first["comparison_retries"] == 1
    with sqlite3.connect(tmp_path / ".dest.requalify" / "journal.sqlite") as db:
        assert db.execute("SELECT originals,unresolved,pending FROM progress").fetchone() == (4, 2, 1)
    stage = 1
    middle = resume()
    assert middle["comparison_retries"] == 1 and middle["eligible_representatives"] == 4
    stage = 2
    save = migration.save_evaluation
    def full(*args):
        save(*args)
        raise sqlite3.OperationalError("database or disk is full")
    with monkeypatch.context() as mp:
        mp.setattr(migration, "save_evaluation", full)
        with pytest.raises(sqlite3.OperationalError, match="disk is full"):
            resume()
    last = resume()
    assert resume() == last and calls.count("A000001") == 1
    assert last["comparison_retries"] == 0 and last["original_rows"] == 4
    exhaustive = migration.rebuild(root, source, selective=False)
    for k in ("dispositions", "bands", "stop_reasons", "eligible_representatives"):
        assert last[k] == exhaustive[k]


def test_conflicting_reuse_and_new_applicability(catalog, tmp_path):
    from oeis_learn.tested import TestedStore
    from contextlib import closing
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, i) for i in range(24)]})))
    prompt = json.loads(reader.prompt("A000001"))
    with closing(TestedStore(tmp_path/"cache", fingerprint=lambda _: b"x")) as cache:
        def check(expr, rules):
            s = f"(program (return {expr}))"
            return review(reader, prompt, s, [], json.loads(_native.frozen_package(s, [])),
                          _native.guest_bytes(), cache=cache, rules=rules)
        a = check("(add $index (int 0))", [])
        b = check("(add $index (int 0))", ["add-zero"])
        c = check("(mul $index (int 1))", ["multiply"])
        assert not a["rewrite"]["trace"] and b["structure"] == c["structure"] != a["structure"]
        assert b["rewrite"]["coverage"]["mode"] == c["rewrite"]["coverage"]["mode"] == "fresh"
        assert c["qualification"] == b["qualification"]
        cache.put("comparison", ["key"], {"a": 1})
        cache.put("comparison", ["key"], {"a": 2})
        assert cache.get("comparison", ["key"]) is None


def test_reuse_sealed_results_across_rebuild_copies(catalog, tmp_path, monkeypatch):
    from oeis_learn.run import Run
    from oeis_learn import rebuild as migration

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    state = tmp_path / "state"
    with Run(root, state, "cpu") as run:
        run.submit(run.page()[0], "(program (return (add $index (int 0))))")
        run.drain(learn=False)
    migration.rebuild(root, state, destination=tmp_path / "previous", rules=["add-zero"])
    seed = tmp_path / ".previous.requalify" / "tested.sqlite"
    compare = migration.RebuildReader.compare_pair
    calls = []
    def count(*args):
        calls.append(args[1])
        return compare(*args)
    monkeypatch.setattr(migration.RebuildReader, "compare_pair", count)
    reused = migration.rebuild(root, state, rules=["add-zero"], tested_seed=seed)
    assert not calls and reused["inputs"][0]["rewrite_evidence"]["coverage"]["mode"] == "reused"
    changed = migration.rebuild(root, state, rules=["add-zero", "compact"], tested_seed=seed)
    assert calls == ["A000001"]
    full = migration.rebuild(root, state, rules=["add-zero"], selective=False, tested_seed=seed)
    assert calls == ["A000001"] * 2
    assert reused["dispositions"] == full["dispositions"] == changed["dispositions"]
    # Scheduling changes the evidence mode, never the logical inventory.
    def summary(report):
        return {k: v for k, v in report.items() if k not in ("inputs", "journal_digest")}
    assert summary(reused) == summary(full)


def test_shared_alias_cannot_disappear_from_raw_inventory(catalog, tmp_path):
    import sqlite3
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    root = catalog({"A000001": [(n, n) for n in range(24)]})
    source = tmp_path / "state"
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        src = "(program (return $index))"
        result = review(run.reader, prompt, src, [], json.loads(_native.frozen_package(src, [])),
                        _native.guest_bytes())
        for attempt in (1, 2):
            run.verified(dict(result, attempt=attempt))
    with sqlite3.connect(source / "archive.sqlite") as db:
        events = db.execute("SELECT id,result FROM clean_events").fetchall()
        assert len(events) == 2 and events[0][1] == events[1][1]
        before = rebuild(root, source, selective=False)
        saved = db.execute("SELECT * FROM clean_results").fetchone()
        db.execute("DELETE FROM clean_results")
        db.commit()
        with pytest.raises(ValueError, match="compact") as error:
            rebuild(root, source)
        assert all(k in str(error.value) for k, _ in events)
        db.execute("INSERT INTO clean_results VALUES(?,?,?,?,?,?,?,?)", saved)
        db.commit()
        assert rebuild(root, source)["dispositions"] == before["dispositions"]


def test_structural_rebuild_reopens_v4_and_repeats_live_selection(catalog, tmp_path):
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.workers import audit_job
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(25)]})
    source, dest = tmp_path / "old", tmp_path / "new"
    rules = ["add-zero", "strict-cost"]
    src = "(program (return (add $index (param.get p0))))"
    package = json.loads(_native.frozen_package(src, ["0"]))
    with Run(root, source, "cpu") as run:
        prompt, = run.page()
        job = dict(fit=dict(structure=src, assignment=["0"]), prompt=prompt, executable=package)
        old = audit_job(run.reader, dict(job, rewrite_rules=[]))[0]
        run.verified(old)
        run.save()
        live = audit_job(run.reader, dict(job, rewrite_rules=rules))[0]
    report = rebuild(root, source, destination=dest, rules=rules)
    assert report["original_rows"] == 1
    seed = tmp_path / ".new.requalify" / "tested.sqlite"
    warm = rebuild(root, source, rules=rules, tested_seed=seed)
    assert warm["inputs"][0]["rewrite_evidence"]["coverage"]["mode"] == "reused"
    assert warm["dispositions"] == report["dispositions"]
    assert live["structure"] == "(program (return $index))"
    saved, = saved_status(dest, "A000001")["qualifications"]
    assert saved["structure"] == live["structure"] and saved["assignment"] == live["assignment"]
    for k in ("trace", "slot_map", "version", "rules", "disposition"):
        assert saved["rewrite"][k] == live["rewrite"][k]


def test_phase12_every_family_live_offline_and_reopened_cache(catalog, tmp_path):
    from contextlib import closing
    from pathlib import Path

    from oeis_learn import rebuild, workers
    from oeis_learn.tested import TestedStore

    path = Path(__file__).parents[1]/"crates/oeis-core/tests/phase12-writers.jsonl"
    cases = list(map(json.loads, path.read_text().splitlines()))
    # Catalog predictions can deliberately fail before the comparison finishes.
    reader = _native.CatalogReader(str(catalog({"A000001": [(i, 0) for i in range(25)]})))
    prompt = json.loads(reader.prompt("A000001"))
    guest = _native.guest_bytes()
    for case in cases:
        rules = list(_native.DEFAULT_REWRITE_RULES) + ["strict-cost", case["rule"]]
        src, fit = case["before"], case["binding"]
        pkg = json.loads(_native.frozen_package(src, fit))
        job = dict(prompt=prompt, fit=dict(structure=src, assignment=fit),
                   executable=pkg, rewrite_rules=rules)
        live = workers.audit_job(reader, job)[0]
        assert live["structure"] == case["after"], case["entry"]
        assert live["rewrite"]["slot_map"] == case["slots"]
        assert live["rewrite"]["comparison"]["executed"] == 25
        for mode in ("fresh", "reused"):
            with closing(TestedStore(tmp_path/"phase12.sqlite")) as cache:
                offline = rebuild.review(reader, prompt, src, fit, pkg, guest, rules=rules,
                                         cache=cache, reuse_normalization=True)
                assert offline["rewrite"]["coverage"]["mode"] == mode
                for k in ("structure", "assignment", "qualification", "target"):
                    assert offline[k] == live[k]
                for k in ("version", "rules", "trace", "slot_map", "comparison", "disposition"):
                    assert offline["rewrite"][k] == live["rewrite"][k]

def test_combined_structural_rebuild_and_withdrawal(catalog, tmp_path, structural_rules):
    import random
    from pathlib import Path
    from oeis_learn.rebuild import rebuild
    from oeis_learn.run import Run
    from oeis_learn.workers import audit_job
    from oeis_learn.state import saved_status

    root = catalog({"A000001": [(i, i) for i in range(25)]})
    v4, v5, withdrawn = [tmp_path / name for name in ("old", "new", "withdrawn")]
    src = "(program (return (add (param.get p0) (sub $index (param.get p0)))))"
    selected = "(program (return $index))"
    expected = []
    with Run(root, v4, "cpu") as old:
        prompt, = old.page()
        for value in ["-7", "2147483648"]:
            job = dict(prompt=prompt, fit=dict(structure=src, assignment=[value]),
                       executable=json.loads(_native.frozen_package(src, [value])))
            raw = audit_job(old.reader, dict(job, rewrite_rules=list(_native.DEFAULT_REWRITE_RULES)))[0]
            assert raw["structure"] == src and raw["rewrite"]["version"] == "typed-rewrite/v4"
            old.verified(raw)
            live = audit_job(old.reader, dict(job, rewrite_rules=structural_rules))[0]
            assert live["structure"] == selected and not live["assignment"]
            assert live["rewrite"]["comparison"]["numeric"] == 25
            expected.append(live)
        old.save()

    result = rebuild(root, v4, rules=structural_rules, destination=v5, clean=True, history=tmp_path/"h1")
    assert result["receipt"]["rewrite_version"] == "typed-rewrite/v5"
    rows = saved_status(v5, "A000001")["qualifications"]
    assert len(rows) == 2 and sum(r["representative"] for r in rows) == 1
    for row in rows:
        live, = [r for r in expected if r["rewrite"]["original"]["assignment"]
                 == row["rewrite"]["original"]["assignment"]]
        for field in ("assignment", "qualification", "structure"):
            assert row[field] == live[field]
        for field in ("version", "rules", "slot_map", "comparison", "disposition", "trace"):
            assert row["rewrite"][field] == live["rewrite"][field]
    with Run(root, v5, "cpu") as restarted:
        for seed in range(8):
            (entry, draw), = restarted.archive.sample_examples(random.Random(seed), 1)
            assert entry == "A000001" and list(draw[1]) == expected[0]["target"]
    repair = rebuild(root, v5, destination=withdrawn, history=tmp_path/"h2", clean=True,
                     withdraw_rules=["cancel-pair"])
    exposures = [json.loads(line) for line in Path(repair["withdrawal"]["path"]).read_text().splitlines()]
    assert len(exposures) == 2
    for item in exposures:
        assert any(a["version"] == "typed-rewrite/v5" and "cancel-pair" in a["trace"]
                   for a in item["attempts"])
    restored = saved_status(withdrawn, "A000001")["qualifications"]
    assert {tuple(r["assignment"]) for r in restored} == {("-7",), ("2147483648",)}
    assert all(r["structure"] == src and r["rewrite"]["coverage"]["rate"] == 100 for r in restored)
