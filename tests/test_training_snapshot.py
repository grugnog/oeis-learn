import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from conftest import admit_identity, training_signature
from oeis_learn import _native, training_snapshot
from oeis_learn.run import Run
from oeis_learn.state import Archive, load_checkpoint


def test_legacy_bootstrap_snapshot_and_rejection(catalog, tmp_path, monkeypatch):
    root = catalog({f"A{i:06}": [(j, j) for j in range(30)] for i in (1, 2)})
    state = tmp_path / "state"
    monkeypatch.setenv("OEIS_TRAINING_SNAPSHOT", "0")
    with closing(Run(root, state, "cpu", seed=42)) as run:
        admit_identity(run, "A000001")
        run.save()
    monkeypatch.delenv("OEIS_TRAINING_SNAPSHOT")
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "direct"
        admit_identity(run, "A000002")
        expected = training_signature(run)
        run.save()
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "snapshot"
        assert run.archive.recovery_index_checks == dict(walked=0, reused=2)
        assert training_signature(run) == expected
        digest, = run.archive.db.execute("SELECT digest FROM generations WHERE id=2").fetchone()
        assert "training_snapshot" not in load_checkpoint(state / "generation-00000002.pt", digest)
        run.save()
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "snapshot"
        assert training_signature(run) == expected
    monkeypatch.setattr(training_snapshot, "VERSION", "next")
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "direct"
        assert training_signature(run) == expected
    # Corrupt the newest checkpoint. Only the independently validated predecessor survives.
    (state / "generation-00000003.pt").write_bytes(b"broken")
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.generation == 2 and training_signature(run) == expected


def test_snapshot_corrupt_block_resets_partial_pool(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(j, j) for j in range(30)]})
    state = tmp_path / "state"
    capture = training_snapshot.capture

    def malformed(archive, generation):
        result = capture(archive, generation)
        result["rows"].append("bad")
        return result

    monkeypatch.setattr(training_snapshot, "capture", malformed)
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
        expected = training_signature(run)
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "direct"
        assert len(run.archive.entry_ids) == run.archive.verified_structures == 1
        assert training_signature(run) == expected


def test_verify_all_rows_and_append_only_digests(catalog, tmp_path):
    root = catalog({"A000001": [(j, j) for j in range(30)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as run:
        db = run.archive.db
        db.executemany("INSERT INTO clean_objects(fingerprint,value) VALUES (?,?)",
                       ((b"f", str(i)) for i in range(16385)))
        db.commit()
        initial = _native.training_seal(db, "{}")
        assert json.loads(initial)["clean_objects"]["through"] == 16384
        admit_identity(run, "A000001")
        run.save()
        extended = _native.training_seal(db, initial)
        assert extended == _native.training_seal(db, "{}") != initial
        for table in json.loads(extended):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        db.execute("UPDATE clean_objects SET value=CAST(value AS BLOB) WHERE id=1")
        db.commit()
        assert extended != _native.training_seal(db, "{}")
    # Changed unreferenced data invalidates the shortcut, full activation is still sound.
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "direct"
        assert run.archive.verified_structures == 1


def test_interrupted_sealing_never_publishes(catalog, tmp_path, monkeypatch):
    root = catalog({"A000001": [(i, i) for i in range(30)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
        with monkeypatch.context() as patch:
            def fail(*args):
                raise OSError("interrupted sealing")
            patch.setattr(_native, "training_seal", fail)
            with pytest.raises(OSError, match="interrupted sealing"):
                run.save()
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.generation == 1 and run.archive.verified_structures == 1
        assert run.archive.db.execute("SELECT max(id) FROM generations").fetchone() == (1,)


def test_safe_parent_graph_preserves_order_aliasing_and_integer_keys(tmp_path):
    parent = dict(structure="x", assignment=["0"], score={"exact": 1, "errors": [0.0, 0.1]})
    search = dict(parents={str(i): (parent, {8: parent, 2: parent.copy()}) for i in range(600)},
                  tied_parents={"2": [parent]})
    with closing(Archive(tmp_path, "revision")) as archive:
        path, digest = archive.write_bundle(1, {"pending_search": search})
    actual = load_checkpoint(tmp_path / path, digest)["pending_search"]
    assert actual == search
    winner, positions = actual["parents"]["2"]
    assert list(positions) == [8, 2]
    assert winner is positions[8] is actual["tied_parents"]["2"][0]
    assert positions[2] is not winner


def test_rehashed_wrong_training_view_cannot_replace_published_winners(catalog, tmp_path):
    root = catalog({"A000001": [(j, j) for j in range(30)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
        expected = training_signature(run)
        name = state / "generation-00000001.pt"
        digest = hashlib.sha256(name.read_bytes()).hexdigest()
        bundle = load_checkpoint(name, digest, include_training=True)
        view = bundle["training_snapshot"]
        winner, = training_snapshot.unpack(view["rows"])
        winner[4][0] += 1  # Wrong target with the same length, rank and counters.
        view["rows"] = list(training_snapshot.pack([winner]))
        _, new_digest = run.archive.write_bundle(1, bundle)
    with closing(sqlite3.connect(state / "archive.sqlite")) as db, db:
        db.execute("UPDATE generations SET digest=? WHERE id=1", (new_digest,))
    with closing(Run(root, state, "cpu")) as run:
        assert run.archive.recovery_path == "direct"
        assert training_signature(run) == expected
