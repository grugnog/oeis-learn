import os

from assessment.storage_study import account, budgets


def test_allocated_high_water_includes_wal_temp_and_rollback(tmp_path):
    root = tmp_path / "active"
    root.mkdir()
    for name in ("archive.sqlite", "archive.sqlite-wal", "checkpoint.pt.pending"):
        (root / name).write_bytes(b"x")
    old = tmp_path / "rollback"
    old.mkdir()
    (old / "prior").write_bytes(b"y")
    os.link(root / "archive.sqlite", old / "same")
    used = account([root, old])
    assert used[str(root.stat().st_dev)] == 4 * (old / "prior").stat().st_blocks * 512


def test_catchup_bounds_require_arrival_and_service_in_same_units():
    rows = [dict(size=100, arm="selective", workers=4, seconds=seconds, peak_bytes=1024,
                 stages={"sealing": 1, "verifying": 1}) for seconds in (2, 3, 4)]
    result = budgets(rows, 1000, 20, 10, 5, 5)
    assert result["can_catch_up"] and result["service_floor"] == 25
    assert result["bulk_seconds"] >= 40 and result["disk_bytes"] >= 10240
    assert result["pause_seconds"] >= 12
    assert not budgets(rows, 1000, 25, 10, 5, 5)["can_catch_up"]
    assert budgets(rows, 1000, None, 10, 5, 5)["can_catch_up"] is None


def test_interval_upper_bound_uses_admissions_including_failures():
    from assessment.storage_study import arrivals
    saved = [dict(save_generation=n, run_id="same", elapsed_seconds=2*n,
                  qualification_stop_reasons=dict(cap=n, mismatch=n**2)) for n in range(1, 4)]
    rate = arrivals(saved)
    assert rate["maximum"] == 3 and rate["intervals"] == 2
    assert rate["originals"] == 12


def test_held_out_and_maintenance_can_widen_budgets():
    rows = [dict(size=n, arm="selective", workers=4, seconds=t, stages={}, peak_bytes=2)
            for n, t in [(1000, 5), (1200, 12)]]
    result = budgets(rows, 1000, 110, 0, None, None,
                     maintenance=[dict(peak=400, clone=1, rollback=2, pause=10)])
    assert result["held_out_checked"] and not result["can_catch_up"]
    assert result["service_floor"] == 100 and result["disk_bytes"] == 500
    assert result["pause_seconds"] == 15


def test_evict_only_writable_tests_and_count_wal_peak(tmp_path, catalog):
    import hashlib
    import json
    import shutil
    import sqlite3
    from contextlib import closing
    import pytest
    from oeis_learn import _native, clean_state
    from oeis_learn.rewrite import review
    from oeis_learn.run import Run
    from oeis_learn.tested import TestedStore

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    source, history, trial = (tmp_path / name for name in ("source", "history", "trial"))
    sealed = history / "original"
    trial.mkdir()
    reader = _native.CatalogReader(str(root))
    program = "(program (return $index))"

    def evaluate(cache):
        return review(reader, json.loads(reader.prompt("A000001")), program, [],
                      json.loads(_native.frozen_package(program, [])), _native.guest_bytes(),
                      cache=cache, reuse_normalization=True)

    with closing(Run(root, source, "cpu", seed=7)) as run:
        with closing(TestedStore(source / "tested-v2.sqlite")) as cache:
            expected = evaluate(cache)
            run.verified(expected)
        run.save()
    conversion = root, source, tmp_path / "converted", history
    receipt = clean_state.clean_state(*conversion)
    assert not (history / "qualified" / "tested.sqlite").exists()  # No duplicate journal cache.
    digest = json.loads((sealed / "snapshot.json").read_text())["sha256"]["tested.sqlite"]
    path = trial / "tested.sqlite"
    shutil.copyfile(sealed / path.name, path)
    os.link(sealed / "generation-00000001.pt", trial / "rollback.pt")
    volume = str(path.stat().st_dev)

    def allocated():
        return account([trial, sealed])[volume]

    with closing(TestedStore(path)) as cache:
        assert evaluate(cache) == expected
        assert cache.stats["normalization.durable_hits"]
        with closing(sqlite3.connect(path)) as maintenance, maintenance:
            maintenance.execute("DELETE FROM completed WHERE json_extract(CAST(identity AS TEXT),'$[1]')='normalization'")
        assert evaluate(cache) == expected
        assert cache.stats["normalization.misses"] == 1
        cache.db.execute("PRAGMA wal_autocheckpoint=0")
        cache.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        before = allocated()
        for i in range(32):
            cache.put("trial", i, "x" * 8192)
        peak = allocated()
        wal = (trial / "tested.sqlite-wal").stat().st_blocks * 512
        assert peak >= before + wal and wal > 0
        cache.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        assert allocated() < peak
    assert hashlib.sha256((sealed / path.name).read_bytes()).hexdigest() == digest
    assert clean_state.clean_state(*conversion, verify_only=True) == receipt
    # A cache covered by the snapshot seal is no longer a disposable file.
    (sealed / path.name).unlink()
    with pytest.raises((FileNotFoundError, ValueError), match="tested.sqlite"):
        clean_state.clean_state(*conversion, verify_only=True)


def test_listing_and_replay_during_publication_and_rollback(tmp_path, catalog):
    from contextlib import closing
    from conftest import admit_identity, command, training_signature
    from oeis_learn.archive_reader import latest, open_reader
    from oeis_learn.run import Run
    from oeis_learn.state import replay

    root = catalog({f"A{i:06}": [(j, j) for j in range(24)] for i in (1, 2)})
    state = tmp_path / "training"

    def listed():
        return command("list", "sequences", "--state", state, "--format", "ids").stdout.splitlines()

    with closing(Run(root, state, "cpu", seed=19)) as run:
        admit_identity(run, "A000001")
        run.save()
        first = training_signature(run)
        with closing(open_reader(state)) as reader:
            reader.execute("BEGIN")
            assert latest(reader)[0] == 1
            admit_identity(run, "A000002")
            run.save()
            assert latest(reader)[0] == 1
            assert sorted(listed()) == ["A000001", "A000002"]
            prior = list(replay(root, state, "A000001", generation=1))
            assert any(row["outcome"] == "pass" for row in prior)
    (state / "generation-00000002.pt").unlink()
    with closing(Run(root, state, "cpu")) as run:
        assert training_signature(run) == first
        assert listed() == ["A000001"]
        assert list(replay(root, state, "A000001", generation=1)) == prior


def test_recovery_study_uses_private_copies_and_checks_parity(catalog, tmp_path):
    import hashlib
    import json
    import subprocess
    import sys
    from contextlib import closing
    from pathlib import Path
    from conftest import admit_identity
    from oeis_learn.run import Run

    root = catalog({"A000001": [(n, n) for n in range(24)]})
    state = tmp_path / "state"
    script = Path(__file__).resolve().parents[1] / "scripts/benchmark-clean-state.py"
    command = [sys.executable, script, "--recovery", "--catalog", root, "--state", state, "--repeats", "1"]
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
        locked = subprocess.run(command, capture_output=True, text=True)
        assert locked.returncode and "another writer" in locked.stderr

    def identity():
        return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
                for p in state.iterdir() if p.is_file()}
    before = identity()
    result = json.loads(subprocess.check_output(command, text=True))
    assert identity() == before
    assert result["publication"]["generation"] == 1
    assert len({row["signature"] for row in result["trials"]}) == 1
    assert {(row["reader"], row["cache"]["requested"]) for row in result["trials"]} == {
        (reader, cache) for reader in ("direct", "exhaustive") for cache in ("cold", "warm")}
    for row in result["trials"]:
        timing = row["timing"]
        assert timing["launch_to_update_ns"] > 0
        assert row["settings"] == dict(fast_workers=2, solver_workers=16, check_workers=12,
                                      proposal_batch_size=64, training_batch_size=32,
                                      archive_transfer=True, cross_target_matching=True)
        assert row["index_reused"] and row["pending_dispatched"]
        assert row["examples"] == 4 and not row["routine"]  # Only one entry per draw.
        assert timing["pause_union_ns"] >= timing["save_union_ns"] > 0
        assert row["cache"]["pages"] > 0
        assert row["index_checks"]["walked"] == 1
        assert timing["saves"][0]["generation"] == 2


def test_matched_inventory_counts_shared_history_once(tmp_path):
    import pytest
    from assessment.storage_study import inventory, growth
    state, history = tmp_path / "state", tmp_path / "history"
    state.mkdir()
    history.mkdir()
    (history / "snapshot.json").touch()
    (history / "tested.sqlite").write_bytes(b"sealed")
    os.link(history / "tested.sqlite", state / "rollback")
    (state / "tested.sqlite-wal").write_bytes(b"cache")
    pin = dict(run_id="one", catalog_revision="r", generation=1, proposals=10, audits=4)
    before = inventory(state, [history], pin)
    assert before["bytes"]["history"] and before["bytes"]["tests"]
    assert before["bytes"]["active"] == 0
    (state / "archive.sqlite").write_bytes(b"data")
    after = inventory(state, [history], dict(pin, generation=2, proposals=20, audits=6))
    change = growth(before, after)
    size = (state / "archive.sqlite").stat().st_blocks * 512
    assert change["active"]["per_million"] == size * 100000
    assert change["active"]["per_audit"] == size / 2
    assert change["history"]["delta"] == 0
    assert change["volumes"][str(state.stat().st_dev)]["allocated_delta"] == size
    with pytest.raises(ValueError):
        growth(before, dict(after, pin=dict(pin, run_id="two")))


def test_layout_trials_replay_misses_and_check_full_keys(tmp_path):
    import sqlite3
    from contextlib import closing
    from oeis_learn.tested import TestedStore, trial_layout

    path = tmp_path / "tested.sqlite"
    with closing(TestedStore(path, fingerprint=lambda _: b"collision")) as cache:
        for i in range(10):
            cache.put("trial", i, ["value", i])
    original = path.read_bytes()
    for mode in ("original", "compact", "compressed", "evicted"):
        destination = tmp_path / mode
        with closing(sqlite3.connect(path)) as db:
            report = trial_layout(db, destination, mode, limit=3)
        assert report["retained"] == (3 if mode == "evicted" else 10)
        assert report["checked"] == 10
        assert report["misses"] == 10 - report["retained"]
        assert path.read_bytes() == original
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE completed SET value=X'0001'")
    import pytest
    with closing(sqlite3.connect(path)) as db, pytest.raises(ValueError, match="checksum"):
        trial_layout(db, tmp_path / "bad", "compact", limit=0)


def test_closed_cache_wal_is_recovered_only_on_the_private_copy(tmp_path):
    from contextlib import closing
    from oeis_learn.tested import TestedStore
    from assessment.storage_study import read_cache

    cache, scratch = tmp_path / "cache", tmp_path / "scratch"
    cache.mkdir()
    scratch.mkdir()
    path = cache / "tested.sqlite"
    with closing(TestedStore(path)) as store:
        store.db.execute("PRAGMA wal_autocheckpoint=0")
        store.put("test", 1, "committed")
        store.db.execute("BEGIN")
        store.put("test", 2, "pending")
        before = {p.name: p.read_bytes() for p in cache.iterdir()}
        with read_cache(path, scratch) as source:
            assert source.execute("SELECT count(*) FROM completed").fetchone() == (1,)
        assert {p.name: p.read_bytes() for p in cache.iterdir()} == before
        store.db.rollback()

def test_storage_sample_measures_legacy_cache_as_opaque_bytes(tmp_path):
    import hashlib
    import sqlite3
    import pytest
    from contextlib import closing
    from oeis_learn.tested import TestedStore, encode, layout_checksum, trial_layout
    from assessment.storage_study import sample_cache

    path = tmp_path / "tested.sqlite"
    with closing(TestedStore(path)) as store:
        for i in range(9):
            key = encode(["tested/v1", "case", i])
            store.db.execute("INSERT INTO completed VALUES(?,?,?)", (store.fingerprint(key), key, encode(i)))
        assert store.get("case", 0) is None
    before = hashlib.sha256(path.read_bytes()).digest()
    with closing(sqlite3.connect(path)) as source, closing(sqlite3.connect(":memory:")) as sample:
        coverage = sample_cache(source, sample, 5)
        assert coverage["sampled"] == coverage["legacy_v1"] == 5
        assert coverage["truncated"]
        fp, key, value = sample.execute("SELECT * FROM completed LIMIT 1").fetchone()
        assert layout_checksum(fp, key, value) == hashlib.sha256(key+value).digest()
        with pytest.raises(ValueError, match="fingerprint"):
            layout_checksum(b"wrong", key, value)
        trial = trial_layout(sample, tmp_path/"layout", "compressed", limit=3)
        assert trial["checked"] == 5 and trial["misses"] == 0
    assert hashlib.sha256(path.read_bytes()).digest() == before


def test_history_space_and_retry_frontier(tmp_path, monkeypatch):
    import shutil
    import pytest
    from oeis_learn.rebuild_inventory import preflight, Progress
    root = tmp_path / "history"
    root.mkdir()
    real = shutil.disk_usage
    monkeypatch.setattr(shutil, "disk_usage", lambda p: real(p)._replace(free=0) if p == root else real(p))
    with pytest.raises(OSError, match="history"):
        preflight({"history": (root, 8192), "cache": (tmp_path, 8192)})
    monitor = Progress()
    monitor("evaluating", total=10, processed=10, repairs=3)
    assert monitor.summary()["remaining"] == 3


def test_sort_high_water_between_progress_events(tmp_path, monkeypatch):
    import sqlite3
    import tempfile
    import pytest
    from oeis_learn.rebuild_inventory import Progress, allocated, sqlite_temp
    monkeypatch.setenv("SQLITE_TMPDIR", str(tmp_path))
    assert sqlite_temp() == tmp_path
    with tempfile.TemporaryFile(dir=tmp_path) as spill:
        spill.write(b"s" * (1<<20))
        spill.flush()
        assert sum(allocated([]).values()) >= 1<<20
    with sqlite3.connect(":memory:") as db:
        db.executescript("PRAGMA temp_store=FILE; PRAGMA cache_size=32; CREATE TABLE inputs(data);")
        db.executemany("INSERT INTO inputs VALUES(?)", (("x"*4096+str(i),) for i in range(4096)))
        monitor = Progress(max_bytes=1<<20)
        monitor("writing")
        with monitor.watch(db):
            for _ in db.execute("SELECT data FROM inputs ORDER BY substr(data,-4)"):
                pass
        assert sum(monitor.peak.values()) > 8<<20
        with pytest.raises(ValueError, match="space"):
            monitor("promoting")


def test_arm_selection_prices_the_selected_nonmaximum_held_out_work():
    def row(arm, n, size, time, peak):
        return dict(arm=arm, workers=n, size=size, seconds=time, peak_bytes=peak, stages={})
    data = [row("selective",4,1000,5,150), row("exhaustive",2,1000,6,100),
            row("selective",1,1000,610,80),row("resumed",1,1000,2,1),
            row("exhaustive",2,2000,40,1500)]
    choice = budgets(data, 2000, 60, 10, 1, 1)
    assert (choice["arm"], choice["workers"]) == ("exhaustive",2)
    assert choice["disk_bytes"] >= 1875 and choice["bulk_seconds"] >= 50
    assert choice["held_out_checked"] and not choice["can_catch_up"]
    assert not budgets(data[:-1], 2000, 60, 10, 1, 1)["held_out_checked"]
