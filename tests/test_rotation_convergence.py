"""Physical recovery proofs and narrow reads across the publication boundary."""

from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3

import pytest

from fixtures.admission import proposal
from fixtures.drivers import drain_checks
from fixtures.recovery_ranges import archived_ranges, verified_history
from oeis_learn import _native, checkpoint_pages as pages, checkpoint_reports, checkpoint_rotation, cli, review, state
from oeis_learn.checkpoint_files import file_stamp
from oeis_learn.evaluation import CurrentArchive

ENTRY = "A000001"


def _study(catalog, tmp_path):
    return catalog({ENTRY: [(i, i) for i in range(30)]}), tmp_path / "study"


@pytest.mark.parametrize("split,at", [(False, "before_marker"), (True, "before_marker"),
                                       (False, "before_unlink"), (False, "sidecar"),
                                       (False, "marker_before_unlink")])
def test_final_save_pins_exact_prompts_and_absences(catalog, tmp_path, split, at):
    root, path = _study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 1)
        run.publish({}, {}, lambda: 2)
    if split:
        archived_ranges(run.points)
    with CurrentArchive(root, path) as run:
        points = run.points
        old = points.work_paths(points.record(1)[0])
        prompt = points.prompt_paths(points.head)[1]
        prior = points.work_path(points.head)
        sidecar = prior.with_name(prior.name + "-wal")
        held = tmp_path / "held"

        def replace_prompt(phase):
            if phase == "before_unlink" and at == "marker_before_unlink":
                marker = points._records()[0]
                marker.rename(held)
                marker.write_bytes(b"!" * held.stat().st_size)
            elif phase == at:
                prompt.rename(held)
                prompt.write_bytes(b"!" * held.stat().st_size)
            elif phase == "before_marker" and at == "sidecar":
                sidecar.write_bytes(b"late journal")

        points.checkpoint_fault = replace_prompt
        if at.endswith("before_unlink"):
            run.publish({}, {}, lambda: 3)
            assert len(points._records()) == 3
        else:
            with pytest.raises(ValueError, match="before publication"):
                run.publish({}, {}, lambda: 3)
            assert len(points._records()) == 2
        assert all(p.exists() for p in old)
        if at == "sidecar":
            sidecar.unlink()
        elif at == "marker_before_unlink":
            held.replace(points._records()[0])
        else:
            held.replace(prompt)
    with CurrentArchive(root, path) as resumed:
        assert resumed.generation == (3 if at.endswith("before_unlink") else 2)
        assert points.record(1)[0]["generation"] == 1


def test_list_and_filtered_status_do_not_reexpand_history(catalog, tmp_path, monkeypatch, capsys):
    root, path = _study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.enqueue([proposal()])
        drain_checks(run)
        run.publish({}, {}, lambda: 1)
        run.publish({}, {}, lambda: 2)
        points = run.points
        latest = points.work_path(points.head)
    original = _native.training_seal
    visits = []

    def counted(db, *, scope):
        visits.append(scope)
        return original(db, scope=scope)

    monkeypatch.setattr(_native, "training_seal", counted)
    for kind, flags in [("sequences", ["--format", "ids"]), ("programs", ["--limit", "1"]),
                        ("programs", ["--entry", "A999999", "--format", "jsonl"])]:
        assert cli.main(["list", kind, "--state", str(path), *flags]) == 0
        assert (ENTRY in capsys.readouterr().out) == ("--entry" not in flags)
    assert state.saved_status(path, ENTRY)["first_solution"]["representative"]
    assert not visits
    # A narrow read still hashes every byte of the selected backup.
    latest.write_bytes(b"!" * latest.stat().st_size)
    assert state.saved_status(path, ENTRY)["save_generation"] == 1
    assert not visits
    with CurrentArchive(root, path) as restored:
        assert restored.generation == 1
    assert "evidence" in visits


@pytest.mark.parametrize("serialize", [False, True])
def test_equal_alternate_repair_after_fallback(catalog, tmp_path, monkeypatch, serialize):
    root, path = _study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 1)
        points = run.points
        parent = points.learner_path(points.head)
        run.publish({}, {}, lambda: 2, reuse_learner=True)
        target = points.learner_path(points.head)
    assert not parent.samefile(target)
    original = parent.read_bytes()
    target.write_bytes(b"damaged alternate")
    with CurrentArchive(root, path) as run:
        assert run.generation == 1

        def save():
            if serialize:
                run.publish({}, {}, lambda: 3)
            else:
                review.checkpoint(run)

        with monkeypatch.context() as patch:
            rename = os.replace

            def stop(src, dst):
                if dst == target:
                    assert src.read_bytes() == original
                    raise OSError("after copying learner")
                rename(src, dst)

            patch.setattr(os, "replace", stop)
            with pytest.raises(OSError, match="after copying learner"):
                save()
        assert parent.read_bytes() == original and target.read_bytes() == b"damaged alternate"
        with points.publication(1):
            save()
        save()
        assert run.generation == 4
    for lost, expected in ((target, 4), (parent, 3)):
        held = lost.rename(tmp_path / "held")
        with CurrentArchive(root, path) as resumed:
            assert resumed.generation == expected
        held.rename(lost)
    assert target.read_bytes() == parent.read_bytes() == original


@pytest.mark.parametrize("link", [True, False])
def test_equal_alternate_does_not_overwrite_foreign_learner(catalog, tmp_path, link):
    root, path = _study(catalog, tmp_path)
    with CurrentArchive(root, path) as run:
        run.publish({}, {}, lambda: 1)
        points = run.points
        parent = points.learner_path(points.head)
        target = parent.with_name(parent.name + ".replica")
        if link:
            target.hardlink_to(parent)
        else:
            target.write_bytes(b"unowned")
        before = target.read_bytes()
        with pytest.raises(ValueError):
            run.publish({}, {}, lambda: 2, reuse_learner=True)
        assert target.read_bytes() == before and len(points._records()) == 1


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


def test_entry_receipts_are_one_ordered_scan_with_interleaved_entries(tmp_path):
    from oeis_learn import publication

    def vm_steps():
        # Count VDBE instructions using the Python SQLite progress hook
        # against the exact same schema and rows as the native query.
        steps = 0

        def count():
            nonlocal steps
            steps += 1
            return 0

        with closing(sqlite3.connect(path)) as probe:
            probe.execute("SELECT * FROM recipient_verdicts LIMIT 0")
            probe.set_progress_handler(count, 1)
            assert list(checkpoint_reports._entry_receipts(probe, ENTRY)) == expected
            return steps

    path = tmp_path / "entry.sqlite"
    with closing(_native.Store(path)) as db:
        publication.Publisher(db, "d" * 64)
        db.execute("PRAGMA foreign_keys=OFF")
        expected, steps = [], []
        for start in (0, 410):
            db.execute("BEGIN")
            for i in range(start, start + 410):
                entry = ENTRY if i % 2 else "A000002"
                key = str(1000 - i)
                db.execute("INSERT INTO recipient_verdicts VALUES(?,?,?,0,?,0)",
                           (key, key, entry, '{"eligible":true}'))
                membership = ("active", "support", "withdrawn")[i % 3]
                if membership == "active":
                    db.execute("INSERT INTO current_examples VALUES(?,?,?)", (entry, key, key))
                elif membership == "withdrawn":
                    for duplicate in range(2):
                        db.execute("INSERT INTO membership_events VALUES(?,'withdrawal',?,1)", (key, duplicate))
                if entry == ENTRY:
                    expected.append((key, membership))
            db.execute("COMMIT")
            db.trace(True)
            assert list(checkpoint_reports._entry_receipts(db, ENTRY)) == expected
            queries = db.trace(False)
            assert len(queries) == 1
            plan = [r[-1] for r in db.execute("EXPLAIN QUERY PLAN " + queries[0], (ENTRY,))]
            assert any("entry=?" in row for row in plan)
            assert sum("TEMP B-TREE" in row for row in plan) <= 1
            steps.append(vm_steps())
        assert 0 < steps[0] < steps[1] < 2.1 * steps[0]


def test_cold_inventory_validates_pack_bytes_without_restoring_every_generation(catalog, tmp_path, monkeypatch):
    from oeis_learn import repack

    root, path = _study(catalog, tmp_path)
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

    root, path = _study(catalog, tmp_path)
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
    root, path = _study(catalog, tmp_path)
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


def test_save_reuses_only_unchanged_pinned_work(catalog, tmp_path, monkeypatch):
    root, path = _study(catalog, tmp_path)
    reads = []
    real = hashlib.file_digest

    def count(stream, *args, **kwargs):
        reads.append(Path(stream.name))
        return real(stream, *args, **kwargs)

    with CurrentArchive(root, path) as live:
        live.publish({}, {}, lambda: 1)
        points = live.points
        work = points.work_path(points.head)
        monkeypatch.setattr(hashlib, "file_digest", count)
        live.publish({}, {}, lambda: 2)
        assert work not in reads
        current = points.work_path(points.head)
        current.write_bytes(b"!" * current.stat().st_size)
        with pytest.raises(ValueError, match="fallback work"):
            live.publish({}, {}, lambda: 3)
        assert current in reads and len(points._records()) == 2


def test_exact_template_proof_is_consumed_once_on_the_same_restored_cut(catalog, tmp_path, monkeypatch):
    from oeis_learn import novelty
    from oeis_learn.run import Run

    root, path = _study(catalog, tmp_path)
    options = dict(fast_workers=1, solver_workers=1, check_workers=1)
    with closing(Run(root, path, "cpu", **options)) as live:
        live.novelty.record_template("a" * 64)
        live.save()
        saved = live.novelty.snapshot()
    verify = novelty.verify_templates
    visits = []

    def counted(*args, **kwargs):
        visits.append(args[2])
        return verify(*args, **kwargs)

    monkeypatch.setattr(novelty, "verify_templates", counted)
    with closing(Run(root, path, "cpu", **options)) as restored:
        assert restored.novelty.snapshot() == saved
        assert visits == [1]
        restored.archive.db.execute("UPDATE proposal_templates SET digest=?", ("b" * 64,))
        with pytest.raises(ValueError, match="membership"):
            novelty.Novelty(saved).attach(restored.archive)


def test_installed_metadata_and_hourly_save_work(stopped_publication, tmp_path, monkeypatch, capsys):
    """Count visits, independent of machine speed or the learner's size."""
    from oeis_learn import evidence_snapshots, migration
    from oeis_learn.recovery_inventory import Purpose, walk
    from oeis_learn.timing import CoordinatorTiming
    from scripts.profile_report import storage_cut

    old = stopped_publication
    path, stage = tmp_path / "installed", tmp_path / "stage"
    args = old.state, old.catalog, path
    report = migration.migrate(*args, stage=stage, rows=1, shard_groups=1)
    migration.migrate(*args, report["digest"], stage=stage)
    capsys.readouterr()
    for command in (["list", "sequences", "--format", "ids"], ["list", "programs", "--limit", "1"],
                    ["status", "--entry", ENTRY], ["list", "programs", "--entry", "A999999", "--format", "jsonl"]):
        _native.active_decodes(True)
        try:
            assert cli.main([*command, "--state", str(path)]) == 0
        finally:
            wasm, offers, _, _ = _native.active_decodes(False)
        assert (wasm, offers) == (0, 0)
        assert bool(capsys.readouterr().out) == ("A999999" not in command)
    timing = CoordinatorTiming("summary")
    hashed = []
    def track(stream, *args, **kwargs):
        if isinstance(getattr(stream, "name", None), (str, Path)):
            hashed.append(Path(stream.name))
        return digest(stream, *args, **kwargs)

    digest = hashlib.file_digest
    monkeypatch.setattr(hashlib, "file_digest", track)
    with CurrentArchive(old.catalog, path, timing=timing) as live:
        points = live.points
        expected = len(points.evidence.groups.files)
        assert expected > 1
        assert sum(p.suffix == ".parquet" for p in hashed) == expected
        verify_image = points._verify_image
        observed = []
        def trace_verification(db, *args):
            db.trace(True)
            try:
                return verify_image(db, *args)
            finally:
                observed.extend(db.trace(False))

        monkeypatch.setattr(points, "_verify_image", trace_verification)
        for n in range(2, 6):
            prior = points.work_path(points.head)
            hashed.clear()
            observed.clear()
            walks = timing.counters["recovery_directory_walks"]
            live.db.trace(True)
            with timing.checkpoint(n):
                review.checkpoint(live)
            observed.extend(live.db.trace(False))
            assert sum("pragma integrity_check" in q.lower() for q in observed) == 1
            assert sum("pragma foreign_key_check" in q.lower() for q in observed) == 1
            assert sum("FROM template_keys" in q for q in observed) == 1
            assert not any("FROM proposal_templates" in q for q in observed)
            assert timing.counters["verified_imported_events"] == (n-1) * points.evidence.report["events"]
            assert timing.counters["verified_imported_blocks"] == (n-1) * points.evidence.report["blocks"]
            assert timing.counters["evidence_files"] == (n-1) * expected
            for counter in ("evidence_bounds_ns", "evidence_inventory_ns", "evidence_paths_ns"):
                assert timing.counters[counter] > 0
            assert prior not in hashed
            assert sum(p.suffix == ".parquet" for p in hashed) == (expected if n == 2 else 0)
            # A fresh cut before capture and another at rename are
            # mandatory even on a filesystem with coarse directory stamps.
            assert timing.counters["recovery_directory_walks"] - walks <= 4
        # Replacing a same-sized shard must invalidate the warm writer's
        # receipt even if the attacker restores its original mtime.
        paths = evidence_snapshots._paths(points.root, points.evidence.report, points.head["evidence"]["slot"])
        shard = next(iter(paths.values()))
        initial = shard.stat()
        original = shard.read_bytes()
        shard.write_bytes(b"!" * len(original))
        os.utime(shard, ns=(initial.st_atime_ns, initial.st_mtime_ns))
        with pytest.raises(ValueError, match="inventory"):
            review.checkpoint(live)
        assert len(points._records()) == 5 and shard in hashed
        shard.write_bytes(original)
    with pages.pin(points.root):
        inventory = walk(points, Purpose.PORTABLE)
        installation = walk(points, Purpose.INSTALL)
        cost = walk(points, Purpose.COST)
        selected = walk(points, Purpose.DIAGNOSIS)
    assert cost.paths == installation.paths == inventory.paths - {path / "requests.sqlite"}
    assert selected.paths < installation.paths
    assert any(p.is_relative_to(path / "history") for p in cost.paths)
    original, alias = path / "report.log", path / "report-alias"
    original.write_bytes(b"one inode")
    alias.hardlink_to(original)
    profile = storage_cut(dict(state=path))
    cleanup = points.cleanup_report()
    assert cleanup["status"] == "inspection", cleanup["reasons"]
    assert cleanup["physical_allocated_bytes"] == profile["allocated"]
    assert cleanup["physical_logical_bytes"] == profile["logical"]
    assert cleanup["physical_aliases"] == profile["aliases"] == 1
    volume, = profile["volumes"].values()
    assert cleanup["allocation_by_category"] == {k: v["allocated"] for k, v in volume["categories"].items()}
    (path / ".profile-clone").touch()
    assert points.cleanup_report(apply=True)["status"] == "deferred"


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


@pytest.mark.parametrize("automatic", [True, False])
def test_retry_rotation_after_partially_published_pack(catalog, tmp_path, monkeypatch, automatic):
    root, path = _study(catalog, tmp_path)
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
                    hold.setattr(checkpoint_rotation, "prepare", lambda *args: {})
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


def test_automatic_rotation_preserves_all_historical_scores(catalog, tmp_path):
    root, path = _study(catalog, tmp_path)
    with CurrentArchive(root, path) as live:
        points = live.points
        live.publish(dict(counter=1), {}, lambda: 1)
        score = points.learner_path(points.head)
        live.publish(dict(counter=2), {}, lambda: 2)
        live.publish(dict(counter=3), {}, lambda: 3)
        eligible = points.work_path(points.head)
        live.publish(dict(counter=4), {}, lambda: 4)
        raw = score.read_bytes()
        score.write_bytes(b"!" * len(raw))
        live.publish(dict(counter=5), {}, lambda: 5)
        assert eligible.exists() and points.record()[0]["generation"] == 5
        score.write_bytes(raw)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not eligible.exists()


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


def test_periodic_pack_is_bounded_and_precedes_retirement(catalog, tmp_path, monkeypatch):
    from threading import Event, get_ident
    from oeis_learn.run import Run

    root, path = _study(catalog, tmp_path)
    owner, packing, resume = get_ident(), Event(), Event()
    archive = pages.archive

    def pause(*args, **kw):
        assert get_ident() != owner
        packing.set()
        assert resume.wait(30)
        return archive(*args, **kw)

    with closing(Run(root, path, "cpu")) as run:
        run.save()
        previous = run.archive.points.work_path(run.archive.points.head)
        run.save()
        run.last_save -= 3601
        with monkeypatch.context() as patch:
            patch.setattr(pages, "archive", pause)
            try:
                assert run.maybe_save() and packing.wait(20)
                assert previous.exists()
                assert state.saved_status(path)["save_generation"] == 2
            finally:
                resume.set()
            run.settle_checkpoint()
        assert run.archive.generation == 3
        assert not previous.exists()
        assert run.archive.points.record(1, require_learner=False)[0]["generation"] == 1
        run.last_save -= 3601
        assert run.maybe_save()
        run.save()
        assert run.archive.generation == 5
        assert run.archive.points.pending is None


def test_reader_pin_defers_retirement_after_background_pack(catalog, tmp_path):
    from oeis_learn.timing import CoordinatorTiming

    root, path = _study(catalog, tmp_path)
    timer = CoordinatorTiming("summary")
    with CurrentArchive(root, path, timing=timer) as session:
        session.publish({}, {}, lambda: 0)
        first = session.points.work_path(session.points.head)
        session.publish({}, {}, lambda: 0)
        with pages.pin(session.points.root):
            session.publish({}, {}, lambda: 0, background=True)
            assert session.settle_checkpoint(wait=True)["generation"] == 3
            assert first.exists()
    points = state.RecoveryPoints(path)
    assert points.record()[0]["generation"] == 3
    assert points.record(1)[0]["generation"] == 1
    assert timer.counters["checkpoint_deferred_bytes"] >= first.stat().st_size
    assert timer.counters["checkpoint_packing_bytes"] == timer.counters["checkpoint_deferred_bytes"]
    assert points.cleanup_report(apply=True)["status"] == "complete"
    assert not first.exists()
    assert points.record(1, require_learner=False)[0]["generation"] == 1


@pytest.mark.parametrize("periodic", [False, True])
def test_invalid_unrelated_pack_blocks_automatic_retirement(catalog, tmp_path, periodic):
    source, path = _study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        points = live.points
        for n in range(4):
            live.publish(dict(n=n), {}, lambda: n)
        first, _, third, _ = points.history()
        old = points.work_path(third[1])
        index = points.root/"pages"/(first[1]["work"]+".idx")
        raw = index.read_bytes()
        index.write_bytes(bytes(len(raw)))
        live.publish(dict(n=4), {}, lambda: 4, background=periodic)
        if periodic:
            live.settle_checkpoint(wait=True)
        assert old.is_file() and points.head["generation"] == 5
        index.write_bytes(raw)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not old.exists()
        assert points.cleanup_report(apply=True)["removed_files"] == 0


@pytest.mark.parametrize("missing", ["json", "idx", "pack"])
def test_interrupted_cleanup_repairs_owned_pack(catalog, tmp_path, missing, monkeypatch):
    source, path = _study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        points = live.points
        live.publish({}, {}, lambda: 1)
        old = points.work_path(points.head)
        live.publish({}, {}, lambda: 2)
        pages.archive(old, retire=False)
        (points.root/"pages"/(old.name+"."+missing)).unlink()
        with monkeypatch.context() as patch:
            patch.setattr(checkpoint_rotation, "prepare", lambda *args: {})
            live.publish({}, {}, lambda: 3)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not old.exists() and points.record(1, require_learner=False)[0]["generation"] == 1


def test_orphan_shards_are_reclaimed_without_rewalking_all_shards(catalog, tmp_path):
    source, path = _study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        live.publish({}, {}, lambda: 1)
        for i in range(2048):
            p = live.points.root/f"{i:064x}.1.parquet"
            p.write_bytes(b"orphan")
            pages.claim(p, p, hashlib.sha256(b"orphan").hexdigest())
        report = live.points.cleanup_report(apply=True)
        assert report["removed_files"] == 2048 and report["status"] == "complete"


def test_early_failure_charges_outstanding_original_once(catalog, tmp_path):
    from oeis_learn.timing import CoordinatorTiming
    root, path = _study(catalog, tmp_path)
    timer = CoordinatorTiming("summary")
    with CurrentArchive(root, path, timing=timer) as session:
        session.publish({}, {}, lambda: 0)
        points = session.points
        work = points.work_path(points.head)
        session.publish({}, {}, lambda: 0)
        raw = work.read_bytes()
        work.write_bytes(bytes(len(raw)))
        session.publish({}, {}, lambda: 0)
        assert timer.counters["checkpoint_deferred_bytes"] == len(raw)
        assert timer.counters["checkpoint_outstanding_allocated_bytes"] == work.stat().st_blocks * 512
        checkpoint_rotation.defer(points, [work], "proof")
        assert timer.counters["checkpoint_deferred_bytes"] == len(raw)
        work.write_bytes(raw)
        assert points.cleanup_report(apply=True)["status"] == "complete"
        assert not timer.counters["checkpoint_outstanding_bytes"]


def test_unowned_historical_original_and_replacement_are_reserved(catalog, tmp_path):
    source, path = _study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        points = live.points
        live.publish({}, {}, lambda: 1)
        old = points.work_path(points.head)
        live.publish({}, {}, lambda: 2)
        pages.archive(old, retire=False)
        pack = set((points.root/"pages").glob(old.name+".*"))
        assert len(pack) == 3
        os.removexattr(old, pages.OWNER)
        live.publish({}, {}, lambda: 3)
        report = points.cleanup_report(apply=True)
        assert report["status"] == "deferred" and "missing retirement ownership" in report["retained"]
        assert all(p.is_file() for p in [*pack, old])
        assert points.record(1, require_learner=False)[0]["generation"] == 1


@pytest.mark.parametrize("periodic", [False, True])
def test_unexpected_generation_before_capture_needs_recovery(catalog, tmp_path, periodic):
    source, path = _study(catalog, tmp_path)
    with CurrentArchive(source, path) as live:
        live.publish({}, {}, lambda: 1)
        points = live.points
        other = points.root / ("0000000000000002-" + "0"*64 + ".commit")
        other.write_bytes(b"unverified")
        with pytest.raises(ValueError, match="changed generation"):
            live.publish({}, {}, lambda: 2, background=periodic)
        assert points.head["generation"] == 1 and other.read_bytes() == b"unverified"
