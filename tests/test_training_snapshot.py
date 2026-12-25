import json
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
    with closing(_native.Store(tmp_path / "current.sqlite")) as db:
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
    with closing(_native.Store(tmp_path / "current.sqlite")) as db:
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
    with closing(_native.Store(":memory:")) as db:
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


def test_native_training_keeps_one_eligible_representative_and_tracks_surviving_origin(catalog, tmp_path):
    from random import Random

    from fixtures.publication import IDENTITY, LONG, SHORT, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(str(tmp_path / "live"))) as db:
        db.execute("CREATE TABLE revoked_proposals(proposal TEXT PRIMARY KEY, witness TEXT)")
        publisher = publication.Publisher(db, snapshot)
        first = publication.prepare(*evaluate())
        ids = publisher.publish(first)
        assert publisher.publish(first) == ids
        second = publication.prepare(*evaluate(2, origin=SHORT))
        assert publisher.publish(second) == ids
        view = publisher.training()
        # A limited file, a missing file and a late mismatch are never donors.
        assert view.entry_ids == [SHORT, LONG]
        assert [view.examples[e][IDENTITY][-1] for e in view.entry_ids] == [10 / 90, 20 / 100]
        assert db.execute("SELECT offered FROM learning_state").fetchone() == (2,)
        before = publisher.generation
        original, replacement = (b["proposals"][0]["id"] for b in (first, second))
        assert view.origins[SHORT, IDENTITY] == original
        sampled, _ = view.sample_batch(Random(11), (2,), 0)
        db.execute("INSERT INTO revoked_proposals VALUES(?,'witness')", (original,))
        assert publisher.generation == before
        assert not view.apply(sampled, 0, lambda: pytest.fail("revoked origin"))
        assert publisher.refresh_training(view) is view
        assert view.origins[SHORT, IDENTITY] == replacement
        assert view.support[SHORT, IDENTITY] == ids[SHORT]
        assert db.execute("SELECT offered,sampled,used FROM learning_state").fetchone() == (2, 2, 0)
        publisher.publish(withdraw=[ids[SHORT]])
        assert publisher.refresh_training(view).entry_ids == [LONG]
        publisher.publish(publication.prepare(*evaluate(3, assignment=["80", "0"])))
        assert publisher.refresh_training(view).entry_ids == [SHORT, LONG]
        assert "restoration" in {event["kind"] for event in publisher.events()}
        assert db.execute("SELECT offered FROM learning_state").fetchone() == (4,)


@pytest.mark.parametrize("field,value", [
    ("coverage.verified_end", False), ("matched", 19), ("held_out", 0), ("weight", .7),
])
def test_native_training_rejects_incomplete_or_inconsistent_support(catalog, tmp_path, field, value):
    from fixtures.publication import SHORT, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(str(tmp_path / "live"))) as db:
        publisher = publication.Publisher(db, snapshot)
        publisher.publish(publication.prepare(*evaluate()))
        db.execute("UPDATE recipient_verdicts SET result=json_set(result,?,json(?)) WHERE entry=?",
                   ("$." + field, json.dumps(value), SHORT))
        with pytest.raises(ValueError, match="support"):
            publisher.training()


def test_native_delivery_acks_only_the_consumed_prefix(tmp_path):
    with closing(_native.Store(str(tmp_path / "store"))) as db:
        db.executescript("""
          CREATE TABLE visible_delivery(seq INTEGER PRIMARY KEY,request BLOB,delta BLOB);
          CREATE TABLE visible_order(seq INTEGER PRIMARY KEY,slot INTEGER,request BLOB,delta BLOB);
          INSERT INTO visible_delivery VALUES(42,x'ff',x'00');
          INSERT INTO visible_order VALUES(2,1,x'01',NULL),(1,2,x'02',x'04');
        """)
        pending = _native.delivery_page(db, 64)
        assert pending.next(db) == (b"\xff", b"\0")
        assert _native.feedback_ready(db)
        replay = _native.delivery_page(db, 64)
        assert replay.next(db) == (b"\xff", b"\0")
        assert replay.next(db) is None
        with pytest.raises(ValueError, match="delivery"):
            pending.next(db)
        assert not _native.feedback_ready(db)
        db.execute("UPDATE visible_order SET delta=x'03' WHERE slot=1")
        page = _native.delivery_page(db, 1)
        assert page.next(db) == (b"\x01", b"\x03") and page.next(db) is None
        assert _native.feedback_ready(db)
        page = _native.delivery_page(db, 64)
        assert page.next(db) == (b"\x02", b"\x04") and page.next(db) is None
        assert not _native.feedback_ready(db)


def test_native_donor_delta_matches_sorted_rebuild_after_withdrawal(catalog, tmp_path):
    from fixtures.publication import IDENTITY, LONG, SHORT, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(tmp_path / "live")) as db:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(*evaluate()))
        view = publisher.training()
        donors = _native.DonorIndex()
        view.refresh_donors(donors)
        terms = view.examples[SHORT][IDENTITY][0]
        assert donors.choose(SHORT, terms, 17) == LONG
        publisher.publish(withdraw=[ids[LONG]])
        publisher.refresh_training(view).refresh_donors(donors, [LONG])
        assert donors.choose(SHORT, terms, 17) is None
        publisher.publish(publication.prepare(*evaluate(2, assignment=["80", "0"])))
        publisher.refresh_training(view).refresh_donors(donors, [SHORT, LONG])
        rebuilt = _native.DonorIndex()
        publisher.training().refresh_donors(rebuilt)
        for seed in range(12):
            assert donors.choose("A000007", terms, seed) == rebuilt.choose("A000007", terms, seed)


def test_sampling_and_history_preserve_exact_weight_bits_on_decimal_roundtrip(catalog, tmp_path):
    from random import Random

    from fixtures.admission import proposal
    from oeis_learn.evaluation import FittedReplay
    from oeis_learn.training_snapshot import learning_step

    # These two lengths have different visible splits but the same 15
    # held-out pairs. Decoding the serialized decimal must recover the exact
    # binary64 value used by the Python qualification policy.
    root = catalog({"A000001": [(n, n) for n in range(29)],
                    "A000002": [(n, n) for n in range(30)]})
    with FittedReplay(root, tmp_path / "live") as run:
        run.enqueue([proposal()])
        run.drain()
        view = run.publisher.training()
        ticket, draws = view.sample_batch(Random(1), (2,), 0)
        assert [row[-1].hex() for _, row in draws] == [(15 / 95).hex()] * 2
        assert view.apply(ticket, 0, lambda: None)
        step = learning_step(run.db, 1)
        assert [s["weight"].hex() for s in step["supports"]] == [(15 / 95).hex()] * 2


def test_archive_refresh_queries_changed_entries_once(catalog, tmp_path, monkeypatch):
    from fixtures.admission import proposal
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path / "live") as archive:
        archive.enqueue([proposal()])
        archive.drain()
        seen = []
        changes = archive.publisher.changed_entries

        def observed(generation):
            seen.append(generation)
            return changes(generation)

        monkeypatch.setattr(archive.publisher, "changed_entries", observed)
        assert archive.refresh() == (["A000001"], set())
        assert archive.refresh() == ((), ())
        assert seen == [0]
