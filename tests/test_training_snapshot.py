import json
import sqlite3
from contextlib import closing
import pytest

from fixtures.format6 import identity_check
from oeis_learn import _native, format6, retained
from oeis_learn.timing import CoordinatorTiming


def test_inline_parent_rows_preserve_aliases_and_integer_keys():
    parent = dict(structure="x", assignment=["0"], score={"exact": 1, "errors": [0.0, 0.1]})
    search = dict(parents={"a": (parent, {8: parent, 2: parent.copy()})}, tied_parents={"a": [parent]})
    batch = format6.inline_batch(search)
    assert batch == {"a": ([parent, parent], [(8, 0), (2, 1)], [0])}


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
    from oeis_learn import evidence

    for n in (10001, 10002):
        root = catalog({"A000001": [(i, i) for i in range(n)]}, name=str(n))
        reader = _native.CatalogReader(str(root))
        prompt = json.loads(reader.prompt("A000001"))
        guest = _native.guest_bytes()
        binding, history, q = identity_check(prompt, n)
        assert q["matched"] == 10001
        assessment = evidence.reassess(
            reader, "A000001", prompt["terms"], binding, q, previous_prompt=prompt["terms"],
            previous_binding=binding, guest=guest, history=history)
        assert assessment["prefix"] == q["matched"]
        if n == 10001:
            assert q["source_end"] and assessment["status"] == "reusable"
            assert assessment["check"]["coverage"]["count"] == 10001
        else:
            assert q["stop_reason"] == "cap" and assessment["status"] == "pending"
            assert assessment["check"] is None
