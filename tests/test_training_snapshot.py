import hashlib
import json
import sqlite3
from contextlib import closing

import pytest

from fixtures.learner import admit_identity, training_signature
from oeis_learn import _native, retained, training_snapshot
from oeis_learn.timing import CoordinatorTiming
from oeis_learn.run import Run
from oeis_learn.state import Archive, load_checkpoint


def test_snapshot_policy_change_and_rejection(catalog, tmp_path, monkeypatch):
    root = catalog({f"A{i:06}": [(j, j) for j in range(30)] for i in (1, 2)})
    state = tmp_path / "state"
    monkeypatch.setattr(training_snapshot, "VERSION", "different")
    with closing(Run(root, state, "cpu", seed=42)) as run:
        admit_identity(run, "A000001")
        run.save()
    monkeypatch.undo()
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
        assert "training_snapshot" in load_checkpoint(state / "generation-00000002.pt", digest)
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


def test_inline_parent_rows_preserve_aliases_and_integer_keys(tmp_path):
    parent = dict(structure="x", assignment=["0"], score={"exact": 1, "errors": [0.0, 0.1]})
    search = dict(parents={"a": (parent, {8: parent, 2: parent.copy()})}, tied_parents={"a": [parent]})
    with closing(Archive(tmp_path, "revision")) as archive:
        path, digest = archive.write_bundle(1, {"pending_search": search})
    actual = load_checkpoint(tmp_path / path, digest)["pending_search"]
    batch, = retained.batches(actual, CoordinatorTiming())
    assert batch == {"a": ([parent, parent], [(8, 0), (2, 1)], [0])}


def test_rehashed_wrong_training_view_cannot_replace_published_winners(catalog, tmp_path):
    root = catalog({"A000001": [(j, j) for j in range(30)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as run:
        admit_identity(run, "A000001")
        run.save()
        expected = training_signature(run)
        name = state / "generation-00000001.pt"
        digest = hashlib.sha256(name.read_bytes()).hexdigest()
        bundle = load_checkpoint(name, digest)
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


def test_parent_blocks_track_order_aliases_and_ties():
    winner = {"structure": "(program (return $index))", "assignment": [],
              "score": {"exact": 2, "errors": [0.0, 0.0], "mean_error": 0.0,
                        "match_mask": [True, True], "error_ratio": ["0", "1"]}}
    pool = retained.Parents()
    pool.add(winner)
    pools = dict.fromkeys(map(str, range(1025)), pool)
    timing = CoordinatorTiming()
    prior = retained.capture(pools, timing)
    pools["512"] = retained.Parents.from_checkpoint(2, [winner, dict(winner)], [(0, 0), (1, 1)], [0])
    other = retained.capture(pools, timing)
    a, b = prior["parent_blocks"], other["parent_blocks"]
    assert a[0] == b[0] and a[1] != b[1] and a[2] == b[2]
    batches = list(retained.batches(other, timing))
    assert [len(batch) for batch in batches] == [512, 512, 1]
    assert batches[1]["512"] == ([winner, winner], [[0, 0], [1, 1]], [0])


def test_current_bindings_have_one_target_and_deterministic_fallback(catalog, tmp_path):
    from random import Random

    from fixtures.publication import BRANCH, LONG, SHORT, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    first, better = [publication.prepare(*evaluate(i, assignment=["80", str(i)])) for i in (2, 1)]
    with closing(sqlite3.connect(tmp_path / "current.sqlite")) as db:
        publisher = publication.Publisher(db, snapshot)
        original = publisher.publish(first)
        replacement = publisher.publish(better)
        assert publisher.publish(first) == original
        active = publisher.training()
        assert active.entry_ids == [SHORT, LONG]
        assert active.generation == 2
        for entry in (SHORT, LONG):
            assert list(active.examples[entry]) == [BRANCH]
            assert active.support[entry, BRANCH] == replacement[entry]
            assert active.examples[entry][BRANCH][1] == tuple(json.loads(_native.tokens(BRANCH)))
            assert publisher.verdict(original[entry])["binding"]["assignment"] == ["80", "2"]
        assert publisher.verify() == publisher.roots()
        publisher.publish(withdraw=[replacement[SHORT]])
        active = publisher.training()
        assert active.support[SHORT, BRANCH] == original[SHORT]
        assert active.support[LONG, BRANCH] == replacement[LONG]
        assert {e for e, _ in active.sample_examples(Random(42), 2)} == {SHORT, LONG}
        publisher.publish(withdraw=[original[SHORT]])
        assert publisher.publish(first) == original
        assert publisher.training().entry_ids == [LONG]
        seals = publisher.verify()
    with closing(sqlite3.connect(tmp_path / "current.sqlite")) as db:
        restored = publication.Publisher(db, snapshot)
        assert restored.verify() == seals
        assert restored.training().entry_ids == [LONG]
        restored.publish(publication.prepare(*evaluate(3)))
        assert restored.training().entry_ids == [SHORT, LONG]
        assert {"first_historical", "first_current", "improvement", "alternative",
                "withdrawal", "restoration"} <= {e["kind"] for e in restored.events()}
        db.execute("DELETE FROM current_examples WHERE entry=?", (SHORT,))
        assert restored.roots()["membership"] != seals["membership"]
        with pytest.raises(ValueError, match="membership"):
            restored.verify()


def test_incremental_training_view_tracks_only_changed_entries(catalog, tmp_path):
    from fixtures.publication import LONG, SHORT, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        current = publisher.training()
        group, checks = evaluate()
        publisher.publish(publication.prepare(group, {LONG: checks[LONG]}))
        assert publisher.changed_entries(current.generation) == [LONG]
        assert publisher.refresh_training(current) is current
        previous = current.training_rows[LONG][0]
        entry_ids = current.entry_ids
        ids = publisher.publish(publication.prepare(group, checks))
        assert publisher.changed_entries(current.generation) == [SHORT]
        publisher.refresh_training(current)
        assert current.entry_ids is entry_ids
        assert current.entry_ids == [SHORT, LONG] and current.training_rows[LONG][0] is previous
        assert current.support == publisher.training().support
        new, repeated = evaluate(2)
        publisher.publish(publication.prepare(new, repeated))
        assert not publisher.changed_entries(current.generation)
        publisher.publish(withdraw=[ids[LONG]])
        assert publisher.changed_entries(current.generation) == [LONG]
        publisher.refresh_training(current)
        assert current.entry_ids == [SHORT]
        assert current.examples == publisher.training().examples
        assert LONG not in current.training_rows and not any(k[0] == LONG for k in current.support)
        with pytest.raises(ValueError, match="generation"):
            publisher.changed_entries(publisher.generation + 1)


def test_capped_and_authenticated_ends_need_distinct_reassessment(catalog):
    from oeis_learn import evidence, rewrite

    for n in (10001, 10002):
        root = catalog({"A000001": [(i, i) for i in range(n)]}, name=str(n))
        reader = _native.CatalogReader(str(root))
        prompt = json.loads(reader.prompt("A000001"))
        structure = "(program (return $index))"
        guest = _native.guest_bytes()
        package = json.loads(_native.frozen_package(structure, []))
        prior = rewrite.review(reader, prompt, structure, [], package, guest, rules=[])
        binding = prior["rewrite"]["original"]
        q = prior["qualification"]
        assert q["matched"] == 10001
        assessment = evidence.reassess(
            reader, "A000001", prompt["terms"], binding, q, previous_prompt=prompt["terms"],
            previous_binding=binding, guest=guest, history=prior["rewrite"])
        assert assessment["prefix"] == q["matched"]
        if n == 10001:
            assert q["source_end"] and assessment["status"] == "reusable"
            assert assessment["check"]["coverage"]["count"] == 10001
        else:
            assert q["stop_reason"] == "cap" and assessment["status"] == "pending"
            assert assessment["check"] is None
