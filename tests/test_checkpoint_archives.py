"""Archived page manifests, packing, retry and historical range integrity."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from fixtures.drivers import reclaimed_bytes
from fixtures.publication import IDENTITY
from fixtures.recovery_ranges import archived_ranges, checkpoint_study
from oeis_learn import attribution, checkpoint_files, checkpoint_rotation, state, checkpoint_pages as pages
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def test_page_retirement_orders_manifest_and_directory_sync(tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages, state

    data = b"historical work" * 9000
    sync, replace, unlink = state.fsync_directory, os.replace, Path.unlink
    for stop in ("before_directory", "after_directory", "before_manifest", "after_manifest",
                 "before_unlink", "after_unlink"):
        folder = tmp_path / stop
        folder.mkdir()
        image = folder / hashlib.sha256(data).hexdigest()
        image.write_bytes(data)
        checkpoint_pages.claim(image, image, image.name)
        events = []

        def synced(path):
            if path == folder:
                boundary("before_directory")
            sync(path)
            events.append(path)
            if path == folder:
                boundary("after_directory")

        def boundary(tag):
            events.append(tag)
            if stop == tag:
                raise OSError(stop)

        def swapped(src, dst):
            if dst.suffix == ".json":
                boundary("before_manifest")
                replace(src, dst)
                boundary("after_manifest")
            else:
                replace(src, dst)

        def removed(path, *args, **kwargs):
            if path == image:
                assert folder in events
                # The first sync preserves the resumable transaction. A
                # separate directory barrier must follow its final rename.
                assert folder / "pages" in events[events.index("after_manifest")+1:]
                boundary("before_unlink")
                unlink(path, *args, **kwargs)
                boundary("after_unlink")
            else:
                unlink(path, *args, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(checkpoint_pages, "fsync_directory", synced)
            patch.setattr(checkpoint_files, "fsync_directory", synced)
            patch.setattr(os, "replace", swapped)
            patch.setattr(Path, "unlink", removed)
            with pytest.raises(OSError, match=stop):
                checkpoint_pages.archive(image)
        assert image.exists() == (stop != "after_unlink")
        with checkpoint_pages.readable(image) as verified:
            assert verified.read_bytes() == data


def test_pack_failure_retains_source_and_retry_is_identical(tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages as pages

    blocks = [bytes([n]) * pages.PAGE_BYTES for n in range(10)]
    data = b"".join([blocks[0], *blocks, blocks[0], b"tail"])
    digest = hashlib.sha256(data).hexdigest()
    for name in ("reference", "trial"):
        directory = tmp_path / name
        directory.mkdir()
        (directory / digest).write_bytes(data)
        pages.claim(directory / digest, directory / digest, digest)
    assert pages.archive(tmp_path / "reference" / digest)
    image = tmp_path / "trial" / digest
    folder = image.parent / "pages"
    stage = pages._compress

    def interrupt(block):
        if block == blocks[5]:
            raise OSError("range failure")
        return stage(block)

    with monkeypatch.context() as patch:
        patch.setattr(pages, "_compress", interrupt)
        with pytest.raises(OSError, match="range failure"):
            pages.archive(image)
    assert image.read_bytes() == data
    assert not (folder / (digest + ".json")).exists()
    assert all(p.is_file() for p in folder.iterdir())
    assert pages.archive(image, retire=False)
    assert image.read_bytes() == data
    assert {p.name: p.read_bytes() for p in folder.iterdir()} == {
        p.name: p.read_bytes() for p in (tmp_path / "reference" / "pages").iterdir()}
    # A previously shared range must still be read and verified before unlink.
    (folder / (digest + ".pack")).write_bytes(b"damaged")
    with pytest.raises(ValueError, match="recovery range"):
        pages.archive(image)
    assert image.read_bytes() == data


def test_range_pointer_is_durable_before_use_and_repairable(catalog, tmp_path, monkeypatch):
    root = catalog({ENTRY: [(i, i) for i in range(40)]})
    target = tmp_path / "state"
    pointer = target / "prompts" / "ranges.json"
    sync = os.fsync

    def fail_pending(fd):
        if Path(f"/proc/self/fd/{fd}").resolve() == pointer.with_name("pending"):
            raise OSError("range sync interrupted")
        sync(fd)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", fail_pending)
        with pytest.raises(OSError, match="range sync interrupted"):
            CurrentArchive(root, target)
    assert not pointer.exists()
    with CurrentArchive(root, target) as arc:
        arc.publish({}, {}, lambda: 0)
    prior = pointer.read_bytes()
    pointer.write_bytes(b"{")
    with CurrentArchive(root, target) as resumed:
        assert resumed.generation == 1 and pointer.read_bytes() == prior


def test_recovery_charges_a_repeated_pin_once_per_manifest(catalog, tmp_path):
    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "shared"
    results = (b"shared", b"peer", b"shared")
    with CurrentArchive(root, path) as run:
        for name in ("first", "second"):
            run.ledger.submit(name, b"versions", [(0, 1)], results=results)
        run.publish({}, {}, lambda: 0)
    with CurrentArchive(root, path) as resumed:
        for name in ("first", "second"):
            assert resumed.ledger.get(name).results == results
        assert resumed.db.execute("SELECT pins FROM work_objects WHERE payload=?", (b"shared",)).fetchone() == (2,)
        resumed.db.execute("UPDATE work_objects SET pins=1 WHERE payload=?", (b"shared",))
        with pytest.raises(ValueError, match="pin count"):
            resumed.publish({}, {}, lambda: 0)


def test_recovery_rejects_hash_valid_pin_damage(catalog, tmp_path):
    import sqlite3
    from contextlib import closing
    from oeis_learn.state import saved_status

    root = catalog({ENTRY: [(n, n) for n in range(32)]})
    path = tmp_path / "pins"
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 0)
        run.enqueue([dict(run="pin", cursor=1, entry=ENTRY, solver="fast", model_version=0,
                          policy="fit", origin=attribution.origin("model"), rng_ref="r1",
                          structure=IDENTITY, assignment=[])])
        run.publish({}, {}, lambda: 0)
        marker = run.points._records()[0]
    row = json.loads(marker.read_bytes())
    image = marker.parent / row["work"]
    with closing(sqlite3.connect(image)) as db, db:
        assert db.execute("UPDATE work_objects SET pins=pins+1").rowcount > 0
    row["work"] = hashlib.sha256(image.read_bytes()).hexdigest()
    image.rename(image.parent / row["work"])
    data = json.dumps(row).encode()
    marker.unlink()
    (marker.parent / f"{2:016}-{hashlib.sha256(data).hexdigest()}.commit").write_bytes(data)
    status = saved_status(path)
    assert status["save_generation"] == 1
    assert "pin" in status["recovery_warnings"][0][1]
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1 and not restored.ledger.pending()
        assert restored.rejected == status["recovery_warnings"]


def test_recovery_pages_reject_trailing_bytes_and_overlong_output(tmp_path):
    import zlib
    from oeis_learn import checkpoint_pages

    original = b"page" * 16384
    image = tmp_path / hashlib.sha256(original).hexdigest()
    image.write_bytes(original)
    with pytest.raises(ValueError, match="unowned"):
        checkpoint_pages.archive(image)
    checkpoint_pages.claim(image, image, image.name)
    checkpoint_pages.archive(image)
    _, _, chunk = checkpoint_pages.segments(image)
    for block in (zlib.compress(original) + b"trailing", zlib.compress(original * 2)):
        chunk.write_bytes(block)
        with pytest.raises(ValueError, match="recovery range"):
            checkpoint_pages.materialize(image)


def test_historical_ranges_have_independent_manifests(catalog, tmp_path):
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path/"history") as session:
        points = session.points
        for _ in range(3):
            session.save({})
    first, second, third = archived_ranges(points)
    assert first["work"] == second["work"] == third["work"]
    a, b, c = map(points.work_paths, (first, second, third))
    assert a == c and set(a).isdisjoint(b)
    assert reclaimed_bytes(points) == 0
    b[0].write_bytes(b"{}")
    assert points.record()[0] == third
    with pytest.raises(ValueError, match="manifest"):
        checkpoint_pages.verify_cut(points.root/second["work"], second["ranges"])
    assert points.cleanup_report(apply=True)["status"] == "deferred"


def test_standalone_pack_cannot_substitute_for_historical_ranges(catalog, tmp_path):
    from shutil import copyfile
    from oeis_learn import checkpoint_pages, recovery_inventory

    root = catalog({ENTRY: [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path / "history") as session:
        points = session.points
        for _ in range(3):
            session.save({})
    first, _, _ = archived_ranges(points)
    path = points.work_path(first)
    with checkpoint_pages.pin(points.root, exclusive=True):
        with checkpoint_pages.readable(path, header=first["ranges"]) as image:
            copyfile(image, path)
        pending = {path: checkpoint_pages.archive(path, retire=False)}
        deps = {}
        recovery_inventory.pin_history(points, points.history(), pending, deps)
        assets = points.work_paths(first)
        assert set(assets) <= deps.keys()
        assets[0].write_bytes(b"{}")
        with pytest.raises(ValueError, match="manifest"):
            recovery_inventory.pin_history(points, points.history(), pending, {})


def test_interrupted_range_cleanup_and_first_standalone_save(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages

    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    directory = tmp_path / "history"
    with CurrentArchive(root, directory) as session:
        for _ in range(2):
            session.publish({}, {}, lambda: 0)
    first, second = archived_ranges(session.points)
    with CurrentArchive(root, directory) as session:
        points = session.points
        assert points.head == second
        assert not hasattr(points, "split") and not hasattr(checkpoint_pages, "freeze")
        # A torn old range never grants ownership. An authenticated orphan
        # can be reclaimed on a retry even after the previous unlink failed.
        folder = points.work_paths(first)[0].parent
        torn = folder / ("c" * 64)
        torn.write_bytes(b"partial")
        for key in ("d", "e"):
            orphan = folder / (key * 64)
            orphan.write_bytes(b"unused")
            checkpoint_pages.claim(orphan, orphan, points.digest(orphan))
        unlink = Path.unlink

        def interrupted(path, *args, **kwargs):
            unlink(path, *args, **kwargs)
            if path.parent == folder:
                raise InterruptedError("after unlink")

        with monkeypatch.context() as patch:
            patch.setattr(Path, "unlink", interrupted)
            assert points.cleanup_report(apply=True)["status"] == "deferred"
        assert reclaimed_bytes(points) == len(b"unused") and reclaimed_bytes(points) == 0
        assert torn.read_bytes() == b"partial"
        assert points.record()[0] == second and points.record(1)[0] == first
        session.publish({}, {}, lambda: 0)
        latest = points.head
        assert latest["parent"] == [2, second["work"]]
        assert "ranges" not in latest and "tail" not in latest
        assert points.work_path(latest).is_file()
        assert points.record(2)[0] == second
    with CurrentArchive(root, directory) as session:
        assert session.points.head == latest
    points.work_path(latest).write_bytes(b"lost")
    with CurrentArchive(root, directory) as session:
        assert session.points.head == second


def test_working_copy_cannot_change_imported_prefix(stopped_publication, tmp_path):
    from oeis_learn import migration, review
    old = stopped_publication
    path, stage = tmp_path / "installed", tmp_path / "stage"
    args = old.state, old.catalog, path
    approved = migration.migrate(*args, stage=stage)
    migration.migrate(*args, approved["digest"], stage=stage)
    for sql in ("UPDATE audit_events SET matched=matched+1 WHERE ordinal=1",
                "UPDATE audit_events SET slot=slot+1 WHERE ordinal=1",
                "UPDATE audit_profiles SET data='{}' WHERE id=1",
                "UPDATE proposal_profiles SET selection='{}' WHERE id=1",
                "UPDATE evidence_objects SET payload=x'11' WHERE id=1",
                "UPDATE evidence_blocks SET chain=zeroblob(32) WHERE id=1"):
        with CurrentArchive(old.catalog, path) as run:
            head = run.points.head
            assert run.db.execute(sql).rowcount > 0
            with pytest.raises(ValueError, match="imported|invalid active publication reference"):
                review.checkpoint(run)
            assert run.points.record()[0] == head and len(run.points._records()) == 1


def test_standalone_rotation_packs_immutable_pages_once(catalog, tmp_path, monkeypatch):
    from oeis_learn import checkpoint_pages as pages
    root = catalog({ENTRY: [(i, i) for i in range(30)]})
    path = tmp_path / "history-packed"
    materialize = pages.materialize
    reads = []

    def observe(work, *args, **kwargs):
        reads.append(work)
        return materialize(work, *args, **kwargs)

    monkeypatch.setattr(pages, "materialize", observe)
    with CurrentArchive(root, path) as session:
        session.db.execute("CREATE TABLE corpus(v BLOB)")
        session.db.execute("INSERT INTO corpus VALUES(randomblob(4200000))")
        points = session.points
        originals = []
        for generation in range(1, 6):
            session.publish({"generation": generation}, {}, lambda: 0)
            originals.append(points.work_path(points.head))
        assert reads == originals[:-2]
        folder = points.root / "pages"
        assert len(list(folder.iterdir())) <= pages.ARCHIVE_FILES * 3
        assert sum(p.stat().st_size for p in folder.iterdir()) < 2 * originals[-1].stat().st_size
        for n in range(1, 6):
            assert points.record(n)[0]["generation"] == n


def test_historical_pack_measures_changed_offsets_and_full_index(tmp_path):
    from oeis_learn import checkpoint_pages as pages
    from oeis_learn.timing import CoordinatorTiming

    def image(raw):
        path = tmp_path / hashlib.sha256(raw).hexdigest()
        path.write_bytes(raw)
        pages.claim(path, path, path.name)
        return path

    data = b"b" * (2 * pages.PAGE_BYTES)
    first = image(data)
    second = image(b"a" + data[1:] + b"tail")
    pages.archive(first)
    timing = CoordinatorTiming("summary")
    pages.archive(second, timing=timing, base=first)
    folder = tmp_path/"pages"
    measured = timing.counters
    assert measured["range_written_bytes"] == (folder/(second.name+".pack")).stat().st_size
    assert measured["range_index_bytes"] == (folder/(second.name+".idx")).stat().st_size
    assert measured["range_changed_bytes"] == pages.PAGE_BYTES + 4
    assert measured["range_frames"] == 3 and measured["range_reused_bytes"] > 0
    with pages.readable(second) as restored:
        assert restored.read_bytes() == b"a" + data[1:] + b"tail"


@pytest.mark.parametrize("stop", [".pack", ".idx", ".json", "sync"])
def test_interrupted_pack_retries_with_changed_base(tmp_path, monkeypatch, stop):
    def store(raw):
        path = tmp_path / hashlib.sha256(raw).hexdigest()
        path.write_bytes(raw)
        pages.claim(path, path, path.name)
        return path

    shared = b"x" * pages.PAGE_BYTES
    base = store(shared + b"base")
    raw = shared + b"changed"
    image = store(raw)
    replace, sync = os.replace, state.fsync_directory

    def interrupt(src, dst):
        replace(src, dst)
        if dst.suffix == stop:
            raise OSError("archive interrupted")

    def interrupted_sync(path):
        sync(path)
        if stop == "sync" and path == tmp_path / "pages":
            raise OSError("archive interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", interrupt)
        patch.setattr(pages, "fsync_directory", interrupted_sync)
        with pytest.raises(OSError, match="archive interrupted"):
            pages.archive(image, base=base)
    assert image.read_bytes() == raw
    pages.archive(base)
    pages.archive(image, base=base)
    assert not image.exists()
    with pages.readable(image) as restored:
        assert restored.read_bytes() == raw


@pytest.mark.parametrize("automatic", [True, False])
def test_retry_rotation_after_partially_published_pack(catalog, tmp_path, monkeypatch, automatic):
    root, path = checkpoint_study(catalog, tmp_path)
    with CurrentArchive(root, path) as live:
        points = live.points
        live.publish({}, {}, lambda: 1)
        first = points.work_path(points.head)
        live.publish({}, {}, lambda: 2)
        second = points.work_path(points.head)
        # The first base is still unarchived at the next save.
        with monkeypatch.context() as patch:
            patch.setattr(pages, "archive", lambda *a, **kw: (_ for _ in ()).throw(OSError("deferred")))
            live.publish({}, {}, lambda: 3)
        rename = os.replace

        def interrupt(src, dst):
            rename(src, dst)
            if dst.name == second.name + ".idx":
                raise OSError("after index rename")

        def abort(point):
            if point == "before_marker":
                raise OSError("restart before marker")

        with monkeypatch.context() as patch:
            patch.setattr(os, "replace", interrupt)
            if automatic:
                patch.setattr(points, "checkpoint_fault", abort)
                with pytest.raises(OSError, match="restart before marker"):
                    live.publish({}, {}, lambda: 4)
            else:
                # Defer preparation as well as retirement. A pin alone
                # permits preparation, which would consume this fault early.
                with monkeypatch.context() as hold:
                    hold.setattr(checkpoint_rotation, "prepare", lambda *args: ({}, None))
                    live.publish({}, {}, lambda: 4)
                report = points.cleanup_report(apply=True)
                assert report["status"] == "deferred"
                assert report["physical_allocated_bytes"] == sum(
                    p.stat().st_blocks * 512 for p in path.rglob("*") if p.is_file())
                assert report["staged_allocated_bytes"] > 0
        assert first.exists() and second.exists()
        # Regeneration against this newly available base would differ.
        pages.archive(first, retire=False)
        if automatic:
            live.publish({}, {}, lambda: 4)
        else:
            assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not second.exists()
        assert [points.record(n)[0]["generation"] for n in range(1, 5)] == [1, 2, 3, 4]
