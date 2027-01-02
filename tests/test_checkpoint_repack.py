"""Offline repacking, storage census, live locks and physical peak estimates."""

import json
from pathlib import Path

import pytest

from fixtures.recovery_ranges import archived_ranges, verified_history, checkpoint_study
from oeis_learn import cli, state, migration_stage, checkpoint_pages as pages
from oeis_learn.checkpoint_files import file_stamp
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def test_repack_reports_pinned_and_refreshes_current(catalog, tmp_path):
    from contextlib import closing
    import sqlite3
    from oeis_learn import repack
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    for split in (False, True):
        src = tmp_path / f"source-{split}"
        new = tmp_path / f"copy-{split}"
        with CurrentArchive(root, src) as session:
            session.publish({}, {}, lambda: 0)
            session.db.execute("CREATE TABLE unsaved(v)")
        if split:
            archived_ranges(session.points)
        result = repack.repack(src, new, page_size=8192)
        assert result["skipped_pinned"] == int(split)
        assert result["rewritten"] == int(not split)
        with closing(sqlite3.connect(new / "current.sqlite")) as db:
            assert db.execute("PRAGMA page_size").fetchone() == (8192,)
            assert db.execute("SELECT name FROM sqlite_schema WHERE name='unsaved'").fetchone() is None


def test_repack_checks_installation_and_retained_rollback(stopped_publication, tmp_path):
    from oeis_learn import migration, repack, state

    old = stopped_publication
    installed, stage, dest = tmp_path / "installed", tmp_path / "stage", tmp_path / "copy"
    args = old.state, old.catalog, installed
    approved = migration.migrate(*args, stage=stage)
    migration.migrate(*args, approved["digest"], stage=stage)
    report = json.loads((installed / "migration.json").read_bytes())
    previous = installed / "history" / f'epoch-{report["source"]["epoch"]}'
    prior = state.RecoveryPoints(previous)
    retained = prior.work_path(prior.record()[0])
    assert str(retained.relative_to(previous)) in report["rollback"]["assets"]
    for source in (retained, installed / "installation.json"):
        backup = source.rename(tmp_path / "saved")
        with pytest.raises(ValueError, match="portable dependency"):
            repack.repack(installed, dest)
        source.write_bytes(b"changed")
        with pytest.raises(ValueError, match="portable dependency"):
            repack.repack(installed, dest)
        assert not dest.exists()
        backup.replace(source)
    repack.repack(installed, dest, page_size=8192)
    migration_stage.install_seal(dest, report)
    twice = tmp_path / "twice"
    repack.repack(dest, twice, page_size=4096)
    migration_stage.install_seal(twice, report)
    installed.rename(tmp_path / "offline")
    dest.rename(tmp_path / "also-offline")
    with CurrentArchive(old.catalog, twice) as live:
        assert live.generation == 1
        assert verified_history(state.RecoveryPoints(twice))[0]
    assert (twice / retained.relative_to(installed)).is_file()


def test_offline_recovery_commands_report_live_publisher(catalog, tmp_path, capsys):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source, copy = tmp_path / "busy", tmp_path / "refused"
    with CurrentArchive(root, source) as session:
        session.publish({}, {}, lambda: 0)
        before = session.points._records()
        capsys.readouterr()
        for command, flags in (("cleanup", ["--apply"]), ("repack", ["--destination", str(copy)])):
            assert cli.main([command, "--state", str(source), *flags]) == 1
            result = json.loads(capsys.readouterr().out)
            assert result["status"] == "deferred" and "busy" in result["reasons"][0]
            assert not copy.exists() and session.points._records() == before


def test_offline_recovery_commands_return_json_and_defer_pinned_files(catalog, tmp_path, capsys):
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    source, exported = tmp_path / "source", tmp_path / "repacked"
    with CurrentArchive(root, source) as session:
        for i in (1, 2):
            session.publish({"i": i}, {}, lambda: 0)
        with session.points.publication(1):
            session.publish({"i": 3}, {}, lambda: 0)
    capsys.readouterr()

    def command(*args):
        assert cli.main([args[0], "--state", str(source), *args[1:]]) == 0
        return json.loads(capsys.readouterr().out)

    with session.points.publication(1):
        pinned = command("cleanup", "--apply")
        assert pinned["status"] == "deferred" and "pin" in pinned["reasons"][0]
    dry = command("cleanup")
    assert dry["status"] == "inspection" and dry["removed_files"] == 0
    result = command("cleanup", "--apply")
    assert result["removed_allocated_bytes"] == dry["expected_allocated_bytes"] > 0
    assert command("cleanup", "--apply")["removed_files"] == 0
    exported_result = command("repack", "--destination", str(exported), "--page-size", "8192")
    assert exported_result["rewritten"] == 2 and exported_result["current_refreshed"]
    assert exported_result["required_catalog_snapshot"] == session.configuration["snapshot"]
    source.rename(tmp_path / "offline")
    with CurrentArchive(root, exported) as restored:
        assert restored.generation == 3


def test_cold_inventory_validates_pack_bytes_without_restoring_every_generation(catalog, tmp_path, monkeypatch):
    from oeis_learn import repack

    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        points = run.points
        for n in range(6):
            run.publish({"sequence": n}, {}, lambda: n)
        old = points.history()[:4]
    decoded = []
    unroll = pages.materialize

    def count(path, *args, **kwargs):
        decoded.append(path)
        return unroll(path, *args, **kwargs)

    monkeypatch.setattr(pages, "materialize", count)
    assert points.cleanup_report()["status"] == "inspection"
    assert not decoded
    repack.repack(path, tmp_path / "copy")
    assert not decoded
    verified_history(points, deep=True)
    assert len(decoded) == len(old)
    first = points.work_path(old[0][1])
    pack = next(p for p in pages.segments(first) if p.suffix == ".pack")
    raw = pack.read_bytes()
    pack.write_bytes(b"!" + raw[1:])
    assert points.cleanup_report(apply=True)["status"] == "deferred"
    with pytest.raises(ValueError):
        repack.repack(path, tmp_path / "broken")
    assert not (tmp_path / "broken").exists()


def test_repack_budgets_the_largest_history_before_expansion(catalog, tmp_path, monkeypatch):
    from oeis_learn import repack, migration_capacity

    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        for i in range(3):
            run.publish({}, {}, lambda: i)
    oldest = run.points.work_path(archived_ranges(run.points)[0])
    dest = tmp_path / "copy"
    before = {p: file_stamp(p.stat()) for p in path.rglob("*") if p.is_file()}
    size = pages.image_size

    def large_prior(work, *, header=None):
        return 32 << 20 if work == oldest else size(work, header=header)

    with monkeypatch.context() as patch:
        patch.setattr(pages, "image_size", large_prior)
        patch.setattr(migration_capacity, "available", lambda p: 48 << 20)
        patch.setattr(pages, "materialize", lambda *a, **kw: pytest.fail("expanded before guard"))
        with pytest.raises(ValueError, match="insufficient space.*history"):
            repack.repack(path, dest)
    assert not dest.exists()
    assert before == {p: file_stamp(p.stat()) for p in path.rglob("*") if p.is_file()}
    assert repack.repack(path, dest)["generations"] == 3


def test_cleanup_physical_census_counts_every_inode_even_under_a_pin(catalog, tmp_path):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as live:
        points = live.points
        for n in range(4):
            live.publish({}, {}, lambda: n)
    folder = points.root / "pages"
    file = "e" * 64
    for candidate in [*(folder / (file + ext) for ext in (".pack", ".idx", ".json")),
                      points.root / (file + ".0.parquet"), points.root / ("model-100-" + file + ".pt"),
                      points.root / "operator-file"]:
        candidate.write_bytes(b"owned by operator")
    (path / "alias").hardlink_to(candidate)
    observed = {(s.st_dev, s.st_ino): s.st_blocks * 512 for p in path.rglob("*") if p.is_file()
                for s in [p.stat()]}
    with points.publication():
        busy = points.cleanup_report(apply=True)
        assert busy["status"] == "deferred"
    for result in [busy, points.cleanup_report(), points.cleanup_report(apply=True)]:
        assert result["physical_allocated_bytes"] == sum(observed.values())
        assert result["physical_files"] == len(observed)
        assert result["physical_aliases"] == 1
        assert sum(result["allocation_by_role"].values()) == sum(observed.values())
        assert result["sqlite_free_pages"] is None or result["sqlite_free_pages"] >= 0
    assert candidate.read_bytes() == b"owned by operator"


def test_repack_scratch_needs_stay_on_their_actual_devices(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from oeis_learn import migration_capacity, repack

    temp = SimpleNamespace(stat=lambda: SimpleNamespace(st_dev=84))
    disk = SimpleNamespace(stat=lambda: SimpleNamespace(st_dev=85))
    monkeypatch.setattr(migration_capacity, "parent", lambda p: p)
    monkeypatch.setattr(migration_capacity, "available", lambda p: (9 if p is temp else 512) << 20)
    guard = migration_capacity.Guard(dict(work=disk, temp=disk, python_temp=temp))
    points = state.RecoveryPoints(tmp_path)
    monkeypatch.setattr(pages, "image_size", lambda *a, **kw: 8 << 20)
    with pytest.raises(ValueError, match="device 84 during refresh"):
        repack._budget(guard, points, dict(work="a"*64, ranges={}), "refresh", writing=True)


def test_profile_categories_work_with_only_stdlib_and_an_installed_guest(tmp_path):
    import shutil
    import subprocess
    import sys

    root = Path(__file__).resolve().parents[1]
    for script in ("profile_report.py", "profile_workload.py"):
        shutil.copyfile(root / "scripts" / script, tmp_path / script)
    package = tmp_path / "oeis_learn"
    package.mkdir()
    (package / "__init__.py").write_text("raise RuntimeError('learner import')")
    shutil.copyfile(root / "src/oeis_learn/storage_categories.py", package / "storage_categories.py")
    subprocess.run([sys.executable, "-S", "-c",
                    "import profile_report as report; "
                    "assert report.storage_category('state', ('recovery', 'a.parquet')) == 'segments'"],
                   cwd=tmp_path, env={}, check=True)
