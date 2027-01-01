import json
from contextlib import closing
import pytest

from fixtures.drivers import drain_checks
from fixtures.receipts import membership_events
from fixtures.activation import identity_check
from oeis_learn import _native, retained
from oeis_learn import migration_source
from oeis_learn.timing import CoordinatorTiming


def test_step_history_matches_every_prefix_and_point(catalog, tmp_path):
    from hashlib import sha256
    from random import Random
    from struct import pack

    from fixtures.publication import IDENTITY, SHORT, evaluated
    from oeis_learn import publication, training_snapshot as history

    snapshot, evaluate = evaluated(catalog, tmp_path)
    path = tmp_path / "steps"
    markers, points, support_ids = [], {}, {}
    with closing(_native.Store(path)) as db:
        owner = publication.Publisher(db, snapshot)
        ids = owner.publish(publication.prepare(*evaluate()))
        view = owner.training()
        # An aggregate-only predecessor can have no known first-use step.
        view.sample_batch(Random(1), (2,), 0)
        db.execute("UPDATE learning_state SET step=1,version=1,used=2")
        db.execute("UPDATE learning_entries SET used=1")
        db.execute("UPDATE discovery_totals SET uses=2")
        db.execute("UPDATE learning_use SET used=1,applied_generation=?,step=1,model_version=1",
                   (view.generation,))
        chain = sha256(b"learning-baseline/v1\0" + pack(">qq", 1, 1))
        for verdict in sorted(view.support.values()):
            use = dict(used=1, generation=view.generation, first=None, step=1, version=1)
            chain.update(json.dumps([verdict, use], separators=(",", ":")).encode())
        for version in range(1, 6):
            if version == 4:
                owner.publish(withdraw=[ids[SHORT]])
                view = owner.training()
            sizes = (2, 2) if version < 4 else (1,)
            ticket, draws = view.sample_batch(Random(version), sizes, version)
            assert view.apply(ticket, version, lambda: None)
            # Bind v1 bytes independently from the actual ordered draws,
            # including the eight-byte references and exact binary64 weights.
            supports = []
            for entry, (_, _, weight) in draws:
                verdict = ids[entry]
                proposal = view.origins[entry, IDENTITY]
                key = support_ids.setdefault((verdict, proposal, weight), len(support_ids) + 1)
                supports.append(dict(id=key, entry=entry, verdict=verdict, proposal=proposal, weight=weight))
            step = version + 1
            points[step] = dict(step=step, consumed=version, produced=step, snapshot=owner.snapshot,
                                epoch=owner.epoch, generation=view.generation, draws=list(sizes), supports=supports)
            chain = sha256(b"learning-step/v1\0" + chain.hexdigest().encode() + owner.snapshot.encode())
            chain.update(pack(">qqqqqB", step, version, step, owner.epoch, view.generation, len(sizes)))
            chain.update(bytes(sizes))
            for support in supports:
                chain.update(pack(">q", support["id"]))
            for support in supports:
                for field in ("verdict", "proposal"):
                    raw = support[field].encode()
                    chain.update(pack(">Q", len(raw)) + raw)
                chain.update(pack(">d", support["weight"]))
            marker = history.step_coverage(db)
            assert marker["first"] == 2 and marker["digest"] == chain.hexdigest()
            markers.append(marker)
    with closing(_native.Store(path)) as db:
        for marker in markers[:-1]:
            history.verify_steps(db, {"step_history": markers[-1]}, {"step_history": marker})
        for i in (1, 6, 3, 5, 2, 4, 7):
            assert history.learning_step(db, i) == points.get(i)
        for damage in ("epoch=epoch+1", "snapshot='other'"):
            db.execute("SAVEPOINT damage")
            db.execute(f"UPDATE learning_steps SET {damage} WHERE step=2")
            with pytest.raises(ValueError, match="history"):
                history.step_coverage(db)
            with pytest.raises(ValueError, match="history"):
                history.learning_step(db, 2)
            db.execute("ROLLBACK TO damage")
            db.execute("RELEASE damage")
        # Renumber both the support and its uses. Logical verdicts
        # still resolve, but the ordered bytes in the old chain differ.
        db.execute("UPDATE learning_supports SET id=id+100")
        for number, refs in db.execute("SELECT step,refs FROM learning_steps").fetchall():
            shifted = b"".join((int.from_bytes(refs[i:i+8], "big")+100).to_bytes(8, "big")
                               for i in range(0, len(refs), 8))
            db.execute("UPDATE learning_steps SET refs=? WHERE step=?", (shifted, number))
        with pytest.raises(ValueError, match="history"):
            history.verify_steps(db, {"step_history": markers[-1]}, {"step_history": markers[0]})


def test_verifying_next_step_checks_the_whole_saved_prefix(catalog, tmp_path):
    from random import Random
    from fixtures.publication import evaluated
    from oeis_learn import publication, training_snapshot as history

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(tmp_path / "steps")) as db:
        owner = publication.Publisher(db, snapshot)
        owner.publish(publication.prepare(*evaluate()))
        view = owner.training()
        # Start at zero and add one step beyond the original 128-row read page.
        rng = Random(1)
        for version in range(129):
            if version == 128:
                previous = {"step_history": history.step_coverage(db)}
            ticket, _ = view.sample_batch(rng, (2,), version)
            assert view.apply(ticket, version, lambda: None)
        current = {"step_history": history.step_coverage(db)}
        history.verify_steps(db, current, previous)
        db.execute("UPDATE learning_steps SET consumed=1 WHERE step=1")
        with pytest.raises(ValueError, match="history"):
            history.verify_steps(db, current, previous)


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
        assert {e for e, _ in active.sample_batch(Random(42), (2,), 0)[1]} == {SHORT, LONG}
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
                "withdrawal", "restoration"} <= {e["kind"] for e in membership_events(restored.db)}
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
        changed, _ = publisher.advance_training(current)
        assert changed == [LONG]
        previous = next(iter(current.examples[LONG].values()))
        entry_ids = current.entry_ids
        ids = publisher.publish(publication.prepare(group, checks))
        assert publisher.changed_entries(current.generation) == [SHORT]
        publisher.advance_training(current)
        assert current.entry_ids is entry_ids
        assert current.entry_ids == [SHORT, LONG] and next(iter(current.examples[LONG].values())) is previous
        assert current.support == publisher.training().support
        new, repeated = evaluate(2)
        publisher.publish(publication.prepare(new, repeated))
        assert not publisher.changed_entries(current.generation)
        publisher.publish(withdraw=[ids[LONG]])
        assert publisher.changed_entries(current.generation) == [LONG]
        publisher.advance_training(current)
        assert current.entry_ids == [SHORT]
        assert current.examples == publisher.training().examples
        assert LONG not in current.examples and not any(k[0] == LONG for k in current.support)
        with pytest.raises(ValueError, match="generation"):
            publisher.changed_entries(publisher.generation + 1)


@pytest.mark.parametrize("indexed", [False, True])
def test_training_delta_keeps_other_structures_and_matches_rebuilt_draws(catalog, tmp_path, indexed):
    from random import Random

    from fixtures.publication import BRANCH, IDENTITY, LONG, SHORT, evaluated
    from oeis_learn import compact, publication, training_snapshot

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        if indexed:
            with compact.publication_transaction(db):
                _native.create_evidence_store(db)
                db.execute("CREATE TABLE selection_history(proposal TEXT PRIMARY KEY,history TEXT)")
                compact.enable_active(db)
                _native.install_occurrences(db)
        db.execute("CREATE TABLE revoked_proposals(proposal TEXT PRIMARY KEY,witness TEXT)")
        first = publication.prepare(*evaluate())
        original = publisher.publish(first)
        view = publisher.training()
        entries = view.entry_ids
        untouched = view.examples[SHORT][IDENTITY]

        # Coalesce several events for the same key, including a winner change.
        candidate = publication.prepare(*evaluate(2, assignment=["80", "2"]))
        db.execute("BEGIN")
        publisher.publish(candidate)
        db.execute("ROLLBACK")
        assert publisher.advance_training(view) == ((), ())
        assert view.support == publisher.training().support
        fallback = publisher.publish(candidate)
        winner = publisher.publish(publication.prepare(*evaluate(3, assignment=["80", "1"])))
        assert publisher.advance_training(view) == ([SHORT, LONG], {SHORT, LONG})
        assert view.examples[SHORT][IDENTITY] is untouched
        assert view.support[SHORT, BRANCH] == winner[SHORT]
        assert list(view.examples[SHORT]) == sorted([IDENTITY, BRANCH])

        # A withdrawal can either reveal another support or remove just one choice.
        publisher.publish(withdraw=[winner[SHORT], winner[LONG], fallback[LONG]])
        assert publisher.advance_training(view) == ([SHORT, LONG], {SHORT, LONG})
        assert view.support[SHORT, BRANCH] == fallback[SHORT]
        assert list(view.examples[LONG]) == [IDENTITY]
        assert view.examples[SHORT][IDENTITY] is untouched
        branch = view.examples[SHORT][BRANCH]

        # Replacing an origin alone grants no new training opportunity.
        other = publication.prepare(*evaluate(4, origin=LONG))
        assert publisher.publish(other) == original
        db.execute("INSERT INTO revoked_proposals VALUES(?,'revoked')", (first["proposals"][0]["id"],))
        assert publisher.advance_training(view) == ((), set())
        assert view.examples[SHORT][BRANCH] is branch
        assert view.origins[SHORT, IDENTITY] == other["proposals"][0]["id"]
        rebuilt = publisher.training()
        assert view.entry_ids is entries and entries == rebuilt.entry_ids
        assert view.generation == rebuilt.generation
        assert view.examples == rebuilt.examples
        assert view.support == rebuilt.support and view.origins == rebuilt.origins

        rng, control = Random(7), Random(7)
        sizes = (8, 8, 8, 8)
        _, expected = rebuilt.sample_batch(control, sizes, 0)
        ticket, rows = view.sample_batch(rng, sizes, 0)
        assert rows == expected and rng.getstate() == control.getstate()
        assert view.apply(ticket, 0, lambda: None)
        receipt = training_snapshot.learning_step(db, 1)
        keys = [(entry, next(k for k, v in rebuilt.examples[entry].items() if v is row))
                for entry, row in expected]
        assert [(s["verdict"], s["proposal"]) for s in receipt["supports"]] == [
            (rebuilt.support[k], rebuilt.origins[k]) for k in keys]

        publisher.publish(withdraw=view.support.values())
        assert publisher.advance_training(view) == ([SHORT, LONG], {SHORT, LONG})
        assert not entries and not view.support and not view.examples and not view.origins
        publisher.publish(publication.prepare(*evaluate(5, assignment=["80", "0"])))
        assert publisher.advance_training(view) == ([SHORT, LONG], set())
        assert entries == [SHORT, LONG] and view.support == publisher.training().support


def test_training_delta_reads_only_changed_proofs_and_rejects_damage(catalog, tmp_path):
    from random import Random

    from fixtures.publication import BRANCH, IDENTITY, LONG, SHORT, evaluated
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        original = publisher.publish(publication.prepare(*evaluate(1, assignment=["80", "2"])))
        view = publisher.training()
        cursor = view.generation
        ids = publisher.publish(publication.prepare(*evaluate(2)))
        # Fail the last changed row. No earlier replacement may become visible.
        db.execute("SAVEPOINT damage")
        db.execute("UPDATE recipient_verdicts SET result='{}' WHERE id=?", (ids[LONG],))
        with pytest.raises(ValueError, match="support"):
            publisher.advance_training(view)
        assert view.generation == cursor and (SHORT, IDENTITY) not in view.support
        db.execute("ROLLBACK TO damage")
        db.execute("RELEASE damage")

        # An unrelated proof is read only at its own check or a full rebuild.
        db.execute("UPDATE recipient_verdicts SET result='{}' WHERE id=?", (original[LONG],))
        assert publisher.advance_training(view) == ([SHORT, LONG], {SHORT, LONG})
        assert view.support[LONG, IDENTITY] == ids[LONG]
        assert list(view.examples[LONG]) == [IDENTITY, BRANCH]
        rng = Random(7)  # The first draw selects LONG's branch.
        before = rng.getstate()
        with pytest.raises(ValueError, match="support"):
            view.sample_batch(rng, (2,), 0)
        assert rng.getstate() == before
        assert db.execute("SELECT sampled FROM learning_state").fetchone() == (0,)
        with pytest.raises(ValueError, match="support"):
            view.donor(LONG, BRANCH)
        with pytest.raises(ValueError, match="support"):
            publisher.training()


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
        assert not publisher.advance_training(view)[0]
        assert view.origins[SHORT, IDENTITY] == replacement
        assert view.support[SHORT, IDENTITY] == ids[SHORT]
        assert db.execute("SELECT offered,sampled,used FROM learning_state").fetchone() == (2, 2, 0)
        publisher.publish(withdraw=[ids[SHORT]])
        publisher.advance_training(view)
        assert view.entry_ids == [LONG]
        publisher.publish(publication.prepare(*evaluate(3, assignment=["80", "0"])))
        publisher.advance_training(view)
        assert view.entry_ids == [SHORT, LONG]
        assert "restoration" in {event["kind"] for event in membership_events(publisher.db)}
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


def test_native_delivery_acks_only_the_consumed_prefix(catalog, tmp_path):
    from contextlib import ExitStack
    from types import SimpleNamespace

    from oeis_learn import migration
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "state"
    with CurrentArchive(root, path) as session:
        db, snapshot = session.db, session.snapshot
        db.executescript("""
          CREATE TABLE IF NOT EXISTS visible_delivery(seq INTEGER PRIMARY KEY,request BLOB,delta BLOB);
          INSERT INTO visible_delivery VALUES(42,x'ff',x'00'),(2,x'ff',x'00'),(1,x'aa',NULL);
          INSERT INTO visible_order(seq,work,slot,request,delta) VALUES
              (2,'head',-5,x'01',NULL),(1,'tail',NULL,x'02',x'04');
        """)
        session.publish({}, dict(catalog_revision=snapshot["revision"]), lambda: 0)
        image = session.points.root / session.points.head["work"]
        original = image.read_bytes()

    # The migration source is still an exact, unmodified inventory of both queues.
    with ExitStack() as stack:
        source = migration_source.current(path, stack)
        source.bundle.update(pending_search=dict(jobs=[]), catalog_order_cursor=("", 0, 0))
        pending = migration._pending(source, SimpleNamespace(snapshot=snapshot))
        assert pending["blockers"] == dict(drain_visible_delivery=3, drain_visible_order=2)

    with CurrentArchive(root, path) as session:
        db = session.db
        assert db.execute("SELECT count(*) FROM visible_order").fetchone() == (5,)
        assert not session.feedback_ready() and _native.delivery_page(db, 64).next(db) is None
        # Only owners with a reservation contribute to intake pressure and age.
        assert session._visible_usage() == (2, 3, 0)
        db.execute("UPDATE visible_order SET delta=x'0a' WHERE request=x'aa'")
        assert session.feedback_ready()
        pending = _native.delivery_page(db, 64)
        assert pending.next(db) == (b"\xaa", b"\x0a")
        session.publish({}, {}, lambda: 0)  # Stop before acknowledging the first row.
    assert image.read_bytes() == original

    with CurrentArchive(root, path) as session:
        db = session.db
        with pytest.raises(ValueError, match="wrong writer"):
            pending.next(db)
        replay = _native.delivery_page(db, 64)
        assert replay.next(db) == (b"\xaa", b"\x0a")
        assert replay.next(db) == (b"\xff", b"\0")
        stale = _native.delivery_page(db, 1)
        assert stale.next(db) == (b"\xff", b"\0")
        assert replay.next(db) == (b"\xff", b"\0")
        with pytest.raises(ValueError, match="delivery"):
            stale.next(db)  # Identical payload, different sequence.
        session.publish({}, {}, lambda: 0)

    with CurrentArchive(root, path) as session:
        db = session.db
        page = _native.delivery_page(db, 64)
        assert page.next(db) == (b"\xff", b"\0") and page.next(db) is None
        assert not session.feedback_ready() and session._visible_usage() == (2, 3, 0)
        db.execute("UPDATE visible_order SET delta=x'03' WHERE work='head'")
        assert session._visible_usage() == (2, 4, 0)
        page = _native.delivery_page(db, 1)
        assert page.next(db) == (b"\x01", b"\x03") and page.next(db) is None
        assert session.feedback_ready() and session._visible_usage() == (1, 2, 0)
        page = _native.delivery_page(db, 64)
        assert page.next(db) == (b"\x02", b"\x04") and page.next(db) is None
        assert not session.feedback_ready() and session._visible_usage() == (0, 0, 0)
        db.verify_ledger()


def test_delivery_upgrade_failure_cannot_replace_working_copy(catalog, tmp_path):
    import sqlite3
    from hashlib import sha256
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(i, i) for i in range(24)]})
    path = tmp_path / "interrupted"
    with CurrentArchive(root, path) as session:
        session.db.executescript("""
          CREATE TABLE IF NOT EXISTS visible_delivery(seq INTEGER PRIMARY KEY,request BLOB,delta BLOB);
          INSERT INTO visible_delivery VALUES(1,x'01',x'00'),(2,x'02',x'ff');
        """)
        session.publish({}, {}, lambda: 0)
        image = session.points.root / session.points.head["work"]
        marker, = session.points._records()
    # Reproduce an authenticated predecessor. A modern live writer refuses
    # a changed trigger set before publishing the image.
    with closing(sqlite3.connect(image)) as db, db:
        db.executescript("""
          PRAGMA user_version=0;
          DELETE FROM continuation_checks WHERE kind>5;
          CREATE TRIGGER interrupt_upgrade BEFORE INSERT ON visible_order WHEN new.delta=x'ff'
            BEGIN SELECT RAISE(ABORT, 'interrupted upgrade'); END;
        """)
    original = image.read_bytes()
    row = dict(json.loads(marker.read_bytes()), work=sha256(original).hexdigest())
    image = image.rename(image.parent / row["work"])
    raw = json.dumps(row).encode()
    marker.write_bytes(raw)
    marker.rename(marker.parent / f"{1:016}-{sha256(raw).hexdigest()}.commit")
    tail = path / "current.sqlite"
    tail.write_bytes(b"uncommitted tail")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted upgrade"):
        CurrentArchive(root, path)
    assert image.read_bytes() == original and tail.read_bytes() == b"uncommitted tail"
    assert not list(path.glob(".restoring-*"))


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
        publisher.advance_training(view)
        view.refresh_donors(donors, [LONG])
        assert donors.choose(SHORT, terms, 17) is None
        publisher.publish(publication.prepare(*evaluate(2, assignment=["80", "0"])))
        publisher.advance_training(view)
        view.refresh_donors(donors, [SHORT, LONG])
        rebuilt = _native.DonorIndex()
        publisher.training().refresh_donors(rebuilt)
        for seed in range(12):
            assert donors.choose("A000007", terms, seed) == rebuilt.choose("A000007", terms, seed)


def test_sampling_and_history_preserve_exact_weight_bits_on_decimal_roundtrip(catalog, tmp_path):
    from random import Random

    from fixtures.admission import proposal
    from fixtures.drivers import FittedReplay
    from oeis_learn.training_snapshot import learning_step

    # These two lengths have different visible splits but the same 15
    # held-out pairs. Decoding the serialized decimal must recover the exact
    # binary64 value used by the Python qualification policy.
    root = catalog({"A000001": [(n, n) for n in range(29)],
                    "A000002": [(n, n) for n in range(30)]})
    with FittedReplay(root, tmp_path / "live") as run:
        run.enqueue([proposal()])
        drain_checks(run)
        view = run.publisher.training()
        ticket, draws = view.sample_batch(Random(1), (2,), 0)
        assert [row[-1].hex() for _, row in draws] == [(15 / 95).hex()] * 2
        assert view.apply(ticket, 0, lambda: None)
        step = learning_step(run.db, 1)
        assert [s["weight"].hex() for s in step["supports"]] == [(15 / 95).hex()] * 2


def test_archive_refresh_queries_changed_entries_once(catalog, tmp_path):
    from fixtures.admission import proposal
    from oeis_learn.evaluation import CurrentArchive

    root = catalog({"A000001": [(n, n) for n in range(30)]})
    with CurrentArchive(root, tmp_path / "live") as archive:
        archive.enqueue([proposal()])
        drain_checks(archive)
        archive.db.trace(True)
        assert archive.refresh() == (["A000001"], set())
        assert archive.refresh() == ((), ())
        queries = ["".join(sql.lower().split()) for sql in archive.db.trace(False)]
        assert sum("frommembership_eventsm" in sql and "m.generation>" in sql for sql in queries) == 1
