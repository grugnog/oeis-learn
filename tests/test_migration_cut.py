"""Direct migration invariants independent of the workstation controller."""

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest

from oeis_learn import migration_install
from oeis_learn import migration, migration_source
from fixtures.activation import stopped


def test_requires_stage_before_opening_source(monkeypatch, tmp_path):
    monkeypatch.setattr(migration_source, "read", lambda *a, **kw: pytest.fail("read an unapproved source"))
    for approval in (None, "0"*64):
        with pytest.raises(ValueError, match="stage"):
            migration.migrate(tmp_path/"source", tmp_path/"catalog", tmp_path/"new", approval)


@pytest.mark.parametrize("phase", ["indexed_history", "template_range"])
def test_restart_after_indexes_and_template_range(catalog, tmp_path, monkeypatch, phase):
    from oeis_learn import migration_finish as finish
    old = stopped(catalog, tmp_path, templates=True)
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"
    monkeypatch.setattr(finish, "RANGE", 1)

    def stop(point):
        if phase == point:
            raise InterruptedError(point)

    with pytest.raises(InterruptedError, match=phase):
        migration.migrate(*args, stage=stage, fault=stop)
    assert not stage.exists()
    with monkeypatch.context() as m:
        m.setattr(migration, "_index_history", lambda *_: pytest.fail("repeated completed rank sort"))
        m.setattr(migration, "_write", lambda *_: pytest.fail("new decision during restart"))
        preview = migration.migrate(*args, stage=stage, resume=True)
    baseline = migration.migrate(*args, stage=tmp_path/"separate")
    assert preview["expected"] == baseline["expected"]
    with closing(sqlite3.connect(stage/"work.sqlite")) as db:
        assert db.execute("SELECT count(*) FROM template_keys").fetchone()[0] > 0
        assert not db.execute("SELECT 1 FROM sqlite_schema WHERE name='migration_ranges'").fetchone()


def test_reject_replaced_template_in_late_stage(catalog, tmp_path):
    old = stopped(catalog, tmp_path, templates=True)
    stage = tmp_path/"stage"
    args = old.state, old.catalog, tmp_path/"new"

    def stop(point):
        if point == "template_range":
            raise InterruptedError

    with pytest.raises(InterruptedError):
        migration.migrate(*args, stage=stage, fault=stop)
    with closing(sqlite3.connect(tmp_path/".stage.preparing"/"work.sqlite")) as db, db:
        db.execute("UPDATE template_keys SET source_generation=101")
    with pytest.raises(ValueError, match="template"):
        migration.migrate(*args, stage=stage, resume=True)
    assert not stage.exists()


def test_net_zero_is_not_zero_churn():
    import io
    from oeis_learn.migration_impact import compare
    stream = io.BytesIO()
    rows = [("winner", "A000001", "p", "[1]", 1, 0), ("winner", "A000001", "p", "[2]", 0, 1),
            ("support", "A000001", "p", "[2]", 14, 18)]
    report = compare(rows, stream)
    assert report["membership"]["winner"] == dict(withheld=1, newly_eligible=1)
    assert report["membership"]["credit"] == dict(changed=1)
    assert len(stream.getvalue().splitlines()) == 3


def test_publication_seal_and_epoch_inspection(stopped_publication, tmp_path):
    old = stopped_publication
    first, second = tmp_path/"one", tmp_path/"two"
    for n, (source, dest) in enumerate(((old.state, first), (first, second))):
        stage = tmp_path/f"stage-{n}"
        args = source, old.catalog, dest
        preview = migration.migrate(*args, stage=stage)
        totals = preview["storage_components"]
        assert preview["storage_estimate_bytes"] == totals["stage"] + totals["installed"]
        assert totals["stage"] == sum(p.stat().st_size for p in stage.rglob("*") if p.is_file())
        assert totals["rollback"] == sum((source/name).stat().st_size for name in preview["rollback"]["assets"])
        migration.migrate(*args, preview["digest"], stage=stage)
        marker = dest/"installation.json"
        original = marker.read_bytes()
        marker.write_bytes(b"{}")
        with pytest.raises(ValueError, match="destination pair"):
            migration.migrate(*args, preview["digest"], stage=stage)
        marker.write_bytes(original)
        stage.rename(tmp_path/f"off-{n}")
        source.rename(tmp_path/f"gone-{n}")
    result = migration_source.history(second)
    assert not result["additive"] and [r["epoch"] for r in result["retained"]] == [2, 1]
    old = Path(result["retained"][-1]["path"])
    assert (old/"publisher.lock").is_file()
    (old/"prompts/projection.json").write_bytes(b"lost")
    with pytest.raises(ValueError, match="changed retained"):
        migration_source.history(second)


def test_private_repair_is_distinct_from_an_external_request(tmp_path):
    from oeis_learn import review

    report = dict(expected=dict(original_repairs=1), target=dict(snapshot="epoch"))
    with closing(review.controls(tmp_path)) as db:
        review.request(db, review.REPAIRS, tmp_path, "epoch", "both", "follow", 1, 64 << 20)
    migration_install._installation_mailbox(tmp_path, tmp_path, report)
    for column, changed in (("requested", "paused"), ("workers", 2), ("snapshot", "other")):
        with closing(review.controls(tmp_path)) as db:
            original, = db.execute(f"SELECT {column} FROM requests").fetchone()
            db.execute(f"UPDATE requests SET {column}=?", (changed,))
        with pytest.raises(ValueError, match="inbox changed"):
            migration_install._installation_mailbox(tmp_path, tmp_path, report)
        with closing(review.controls(tmp_path)) as db:
            db.execute(f"UPDATE requests SET {column}=?", (original,))
    report["expected"]["original_repairs"] = 0
    with pytest.raises(ValueError, match="inbox changed"):
        migration_install._installation_mailbox(tmp_path, tmp_path, report)
