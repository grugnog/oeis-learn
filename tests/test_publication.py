"""A publication and its lease acknowledgment share one SQLite transaction."""

import json
import sqlite3
from contextlib import closing

import pytest

from fixtures.receipts import membership_events
from oeis_learn import _native

from fixtures.publication import IDENTITY, LONG, SHORT, evaluated


@pytest.mark.parametrize("indexed", [False, True])
def test_exact_first_publication_is_epoch_local_and_transactional(catalog, tmp_path, indexed):
    from fixtures.publication import BRANCH
    from oeis_learn import migration, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    plain = evaluate()
    retry = evaluate(2, assignment=["80", "1"])
    retry[0].proposals[0]["solver"] = "reattest"
    alternate = evaluate(3, assignment=["80", "2"])
    for epoch in (1, 2):
        with closing(_native.Store(":memory:")) as db:
            owner = publication.Publisher(db, snapshot, epoch=epoch)
            if indexed:
                from oeis_learn import compact
                db.execute("BEGIN IMMEDIATE")
                _native.create_evidence_store(db)
                db.execute("CREATE TABLE selection_history(proposal TEXT PRIMARY KEY,history TEXT)")
                compact.enable_active(db)
                _native.install_occurrences(db)
                db.execute("COMMIT")
            else:
                migration.create_history(db)
                db.execute("INSERT INTO historical_audits(id,entry,representative,data) VALUES(?,?,?,?)",
                           ("historical", SHORT, 1, json.dumps({"structure": BRANCH})))

            def check(*expected):
                published = {json.loads(value)["structure"]
                             for value, in db.execute("SELECT binding FROM fitted_evaluations")}
                assert published == set(expected)
                assert db.execute("SELECT shapes FROM discovery_totals").fetchone() == (len(published),)

                if indexed:
                    assert {r[0] for r in db.execute(
                        "SELECT structure FROM fitted_evaluations WHERE first_shape=1")} == published

            check()
            batch = publication.prepare(*plain, epoch=epoch)
            db.execute("BEGIN IMMEDIATE")
            receipts = owner.publish(batch)
            check(IDENTITY)
            db.execute("ROLLBACK")
            check()
            assert owner.publish(batch) == receipts
            assert owner.publish(batch) == receipts
            check(IDENTITY)
            reattested = publication.prepare(*retry, epoch=epoch)
            ids = owner.publish(reattested)
            check(IDENTITY, BRANCH)
            alternate_ids = owner.publish(publication.prepare(*alternate, epoch=epoch))
            check(IDENTITY, BRANCH)
            for group in (ids, alternate_ids, receipts):
                owner.publish(withdraw=group.values())
                check(IDENTITY, BRANCH)
            assert not owner.training().entry_ids


@pytest.mark.parametrize("solver", ["reattest", "fast", "review"])
def test_only_new_discoveries_need_a_representative_lookup(catalog, tmp_path, solver):
    from oeis_learn import migration, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    group.proposals[0]["solver"] = solver
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        migration.create_history(db)
        db.executemany("INSERT INTO historical_audits(id,entry,representative) VALUES(?,?,?)",
                       [("old", LONG, 1), ("attempt", SHORT, 0)])
        db.trace(True)
        publisher.publish(publication.prepare(group, checks))
        statements = db.trace(False)
        lookups = [s for s in statements if "FROM historical_audits WHERE entry" in s]
        assert len(lookups) == (0 if solver == "reattest" else 2)
        assert all("entry=?" in query for query in lookups)
        events = {(e["entry"], e["kind"]) for e in membership_events(publisher.db)}
        expected = {(LONG, "first_current"), (SHORT, "first_current")}
        if solver != "reattest":
            expected.add((SHORT, "first_historical"))
        assert events == expected
        publisher.verify()


def test_shared_binding_preserves_all_origins_without_materializing_cross_product(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = publication.Publisher(db, snapshot)
        ordered = []
        for cursor in range(1, 9):
            group, checks = evaluate(cursor, origin=SHORT if cursor % 2 else LONG)
            ordered.extend(group.proposals)
            ids = owner.publish(publication.prepare(group, checks))
        assert len(ids) == 4
        assert db.execute("SELECT count(*) FROM fitted_evaluations").fetchone() == (1,)
        for table, count in (("origin_summary", 8), ("fitted_proposals", 8),
                             ("recipient_verdicts", 4), ("recipient_sources", 4)):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (count,)
        assert db.execute("SELECT proposals,verdicts FROM evaluation_sizes").fetchone() == (8, 4)
        for key in ids.values():
            assert owner.verdict(key)["proposals"] == ordered
        owner.publish(withdraw=[ids[SHORT]])
        assert owner.training().entry_ids == [LONG]
        assert owner.verdict(ids[LONG])["proposals"] == ordered
        owner.verify()


def test_atomic_publication_lineage_and_duplicate_routes(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    pending = publication.prepare(group, checks)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        before = publisher.roots()
        db.execute("BEGIN IMMEDIATE")
        expected = publisher.publish(pending)
        assert db.in_transaction and publisher.training().entry_ids == [SHORT, LONG]
        db.execute("ROLLBACK")  # interrupted before the ledger could acknowledge the work
        assert publisher.verify() == before
        ids = publisher.publish(json.loads(json.dumps(pending)))
        assert ids == expected and set(ids) == {SHORT, LONG, "A000004", "A000005"}
        first = publisher.verify()
        assert publisher.publish(pending) == ids
        assert publisher.roots() == first
        for entry, verdict in ids.items():
            receipt = publisher.verdict(verdict)
            assert receipt["entry"] == entry and receipt["check"] == checks[entry]
            assert receipt["binding"]["structure"] == IDENTITY
            assert receipt["proposals"] == list(group.proposals)
        assert publisher.verdict(ids["A000004"])["check"]["first_failure"]["ordinal"] == 27
        assert publisher.verdict(ids["A000005"])["check"]["stop_reason"] == "source_limited"
        other, checked = evaluate(2, origin=LONG)
        # A worker publishes its visible delta before any verifier-only check.
        assert publisher.publish(publication.prepare(other, {})) == {}
        assert publisher.publish(publication.prepare(other, checked)) == ids
        assert publisher.roots()["membership"] == first["membership"]
        assert publisher.roots()["evidence"] != first["evidence"]
        assert publisher.verdict(ids[LONG])["proposals"] == [*group.proposals, *other.proposals]
        assert publisher.training().generation == 1
        assert any(e["kind"] == "repeat" for e in membership_events(publisher.db))


def test_verified_page_owns_its_exact_rows_and_requires_an_ordered_set(catalog, tmp_path):
    from oeis_learn import publication
    from oeis_learn.tested import encode

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    batch = publication.prepare(group, checks)
    checks = batch["checks"]  # Unresolved recipients have no publishable verdict.
    revision, rules, _ = publication._validate(batch, snapshot["snapshot"], 1)
    inputs = [(e, encode(batch["prompts"][e]).decode(), encode(batch["checks"][e]).decode(), None)
              for e in sorted(checks)]

    def verify(rows):
        return _native.verify_page(batch["evaluation"], encode(rules), batch["policy"],
                                   revision, batch["binding"]["executable"]["rules"]["fuel"], rows)

    for bad in (inputs[::-1], [inputs[0], *inputs]):
        with pytest.raises(ValueError, match="unordered"):
            verify(bad)
    page = verify(inputs)
    inputs.clear()
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        publisher.publish(publication.prepare(group, {}))
        proposal = group.proposals[0]["id"]
        baseline = publisher.verify()
        db.execute("BEGIN")
        with pytest.raises(ValueError, match="only re-attestations"):
            page.publish(db, proposal, 1, append=True)
        assert publisher.verify() == baseline
        ids, conflicts, n, eligible = page.publish(db, proposal, 1)
        assert [entry for entry, _ in ids] == sorted(checks)
        assert (conflicts, n, eligible) == ([], len(checks), 2)
        assert db.execute("SELECT offered FROM learning_state").fetchone() == (2,)
        assert db.execute("SELECT offers FROM discovery_totals").fetchone() == (2,)
        db.execute("ROLLBACK")
        assert publisher.verify() == baseline
        assert publisher.publish(batch) == dict(ids)
        for entry, verdict in ids:
            assert publisher.verdict(verdict)["check"] == checks[entry]


def test_reject_stale_or_forged_inputs_and_quarantine_contradictions(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    pending = publication.prepare(group, checks)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        before = publisher.roots()
        with pytest.raises(ValueError, match="snapshot|epoch"):
            publication.Publisher(db, snapshot, epoch=2)
        with pytest.raises(ValueError, match="snapshot|epoch"):
            publication.Publisher(db, "0" * 64)
        with pytest.raises(ValueError):
            publisher.publish(dict(pending, epoch=2))
        with pytest.raises(ValueError):
            publisher.publish(publication.prepare(group, {"A000001": checks[SHORT]}))
        forged = dict(checks[LONG], held_out=19, weight=19 / 99)
        with pytest.raises(ValueError):
            publisher.publish(publication.prepare(group, {LONG: forged}))
        with pytest.raises(ValueError):
            changed = json.loads(json.dumps(pending))
            changed["binding"]["assignment"] = ["1"]
            publisher.publish(changed)
        assert publisher.roots() == before
        ids = publisher.publish(pending)
        contrary = dict(checks[LONG], source_end=False, eligible=False, weight=0.0, matched=21,
                        held_out=1, executed=22, stop_reason="mismatch",
                        first_failure=dict(ordinal=21, index="21", expected="21", actual="-1", error=None))
        # An altered observation alone fails its ordered coverage seal.
        with pytest.raises(ValueError, match="coverage"):
            publisher.publish(publication.prepare(group, {LONG: contrary}))
        # Inject a second, independently sealed conflicting verifier report.
        from oeis_learn import qualification
        qualification.attest(group, LONG, contrary)
        poisoned = publication.prepare(group, {LONG: contrary})
        publisher.publish(poisoned)
        assert publisher.training().entry_ids == [SHORT]
        saved = publisher.verdict(ids[LONG])
        assert saved["check"] == checks[LONG] and saved["conflicts"] == [contrary]
        quarantined = publisher.verify()
        publisher.publish(poisoned)
        publisher.publish(pending)
        assert publisher.verify() == quarantined


def test_rollback_whole_delta_on_collision_or_misaligned_binding(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(assignment=["80", "1"])
    batch = publication.prepare(group, checks)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        before = publisher.verify()
        # Seed the last member with an existing digest over different bytes.
        # Replaying a whole page must roll back all its earlier members too.
        db.execute("BEGIN")
        publisher.publish(publication.prepare(group, {"A000005": checks["A000005"]}))
        db.execute("UPDATE recipient_verdicts SET result='{}'")
        damaged = publisher.roots()
        with pytest.raises(ValueError, match="conflicting evidence digest"):
            publisher.publish(batch)
        assert publisher.roots() == damaged
        db.execute("ROLLBACK")
        assert publisher.verify() == before
        group.proposals[0]["rewrite"]["preconditions"]["assignment"] = ["80", "2"]
        with pytest.raises(ValueError, match="lineage"):
            publisher.publish(publication.prepare(group, checks))
        assert publisher.verify() == before
        assert publisher.publish(batch)


def test_extended_receipts_bind_source_end_split_and_ordered_ranges(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=True)
    result = checks[LONG]
    source = result["coverage"]
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        assert source["count"] == 40
        for change in [dict(count=41), dict(verified_end=False), dict(visible_count=19),
                       dict(entry=SHORT), dict(revision="other"), dict(prompt_start=3),
                       dict(pair_digest="wrong"), dict(chain=""), dict(source_id="different")]:
            forged = dict(result, coverage={**source, **change})
            with pytest.raises(ValueError, match="coverage"):
                publisher.publish(publication.prepare(group, {LONG: forged}))
        with pytest.raises(ValueError, match="coverage"):
            publisher.publish(publication.prepare(group, {LONG: dict(result, coverage=None)}))
        bad = dict(result, retries=[dict(start=40, end=42, attempts=[[1, "value"]])])
        with pytest.raises(ValueError, match="retry"):
            publisher.publish(publication.prepare(group, {LONG: bad}))
        assert not publisher.training().examples
        ids = publisher.publish(publication.prepare(group, checks))
        assert publisher.verdict(ids[LONG])["check"]["coverage"] == source
        assert publisher.verify() == publisher.roots()


def test_optional_observation_cannot_change_training_or_rebind_a_verdict(catalog, tmp_path):
    from types import SimpleNamespace
    from oeis_learn import publication, qualification
    from oeis_learn.tested import TestedStore

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=True)
    picked = {entry: checks[entry] for entry in (LONG, SHORT)}
    with closing(_native.Store(":memory:")) as db, closing(TestedStore(tmp_path / "cache")) as store:
        publisher = publication.Publisher(db, snapshot)
        ids = publisher.publish(publication.prepare(group, picked))
        before = publisher.verify()
        assert qualification.read_extension(db, ids[LONG]) is None
        calls = json.loads(group.work.stats())
        counts = qualification.observe_extensions(store, group, picked)
        assert counts == dict(extension_calls=1, extension_reused=1, extension_failures=0)
        assert json.loads(group.work.stats())["calls"] == calls["calls"]
        forged = dict(picked[SHORT], extension_observation=picked[LONG]["extension_observation"])
        with pytest.raises(ValueError, match="extension"):
            publisher.publish(publication.prepare(group, {SHORT: forged}))
        assert publisher.verify() == before
        assert publisher.publish(publication.prepare(group, picked)) == ids
        after = publisher.verify()
        assert before["evidence"] != after["evidence"]
        assert {**before, "evidence": after["evidence"]} == after
        assert qualification.read_extension(db, ids[LONG]) == dict(index="40", value="40")
        assert "extension_observation" not in publisher.verdict(ids[LONG])["check"]
        saved = qualification.validation_only(picked[SHORT])
        qualification.restore_extension(group, SHORT, saved, dict(index="21", value="21"))
        assert "extension_observation" not in saved
        qualification.restore_extension(group, SHORT, saved, dict(index="20", value="20"))
        assert saved["extension_observation"] == picked[SHORT]["extension_observation"]
        live = SimpleNamespace()
        assert qualification._extension_total(db, live) == qualification._extension_total(db, None) == 2
        db.trace(True)
        assert qualification._extension_total(db, live) == 2
        sql = db.trace(False)
        assert not any("recipient_verdicts" in query for query in sql)
        publisher.publish(withdraw=[ids[SHORT]])
        assert qualification._extension_total(db, live) == qualification._extension_total(db, None) == 1
        prior = publisher.roots()["evidence"]
        db.execute("UPDATE extension_observations SET observation='{}' WHERE verdict=?", (ids[LONG],))
        assert publisher.roots()["evidence"] != prior
        with pytest.raises(ValueError, match="extension"):
            qualification.read_extension(db, ids[LONG])


def test_resealed_false_coverage_cannot_publish_a_prefix(catalog, tmp_path):
    from oeis_learn import publication, qualification

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(escalating=True)
    with closing(_native.Store(tmp_path / "live")) as db:
        publisher = publication.Publisher(db, snapshot)
        before = publisher.verify()
        bad = dict(checks["A000005"], held_out=1)
        qualification.attest(group, "A000005", bad)
        with pytest.raises(ValueError, match="coverage"):
            publisher.publish(publication.prepare(group, dict(checks, A000005=bad)))
        assert publisher.verify() == before
        publisher.publish(publication.prepare(group, checks))
        assert publisher.verify() == publisher.roots()
        assert publisher.training().entry_ids == [SHORT, LONG]


def test_pinned_bytes_and_typed_order_survive_backup(tmp_path):
    from fixtures.publication import saved_payload
    from oeis_learn.evaluation import address, encode, pack, unpack

    payload = saved_payload()
    raw, packed = encode(payload), pack(payload)
    # Regenerate these on the original installed writer with
    # [address(f(saved_payload())) for f in (encode, pack)].
    assert address(raw) == "c3429ca8c3fb45221e4357cdf8da033f1a3d3b341e2edc6259f93603d8e24b0e"
    assert address(packed) == "d8396908e2a7c49a8dfe9a19bb0b09e81d0839d1b8ce9094dbea92bcb014d3f2"
    assert encode(unpack(packed)) == raw
    columns = "SELECT typeof(value),value FROM saved ORDER BY value"
    expected = [("null", None), ("text", raw.decode()), ("blob", raw), ("blob", packed)]
    expected[2:] = sorted(expected[2:])
    path = tmp_path / "image"
    with closing(_native.Store(tmp_path / "live")) as db:
        db.execute("CREATE TABLE saved(value TEXT)")
        for _, value in reversed(expected):
            db.execute("INSERT INTO saved VALUES (?)", (value,))
        assert db.execute(columns).fetchall() == expected
        db.backup_to(path)
    with closing(sqlite3.connect(path)) as image:
        assert image.execute(columns).fetchall() == expected


def test_only_competing_structures_need_a_winner_search(catalog, tmp_path):
    from fixtures.publication import BRANCH
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        publisher.publish(publication.prepare(*evaluate()))

        def publish(cursor, constant, *, competing):
            batch = publication.prepare(*evaluate(cursor, assignment=["80", constant]))
            db.trace(True)
            receipts = publisher.publish(batch)
            searches = [sql for sql in db.trace(False) if "ORDER BY e.assignment" in sql]
            assert len(searches) == (2 if competing else 0)
            assert all("v.id IN (+?,+?)" in sql for sql in searches)
            return receipts

        first = publish(2, "5", competing=False)
        replacement = publish(3, "2", competing=True)
        for receipts in (replacement, first):
            support = publisher.training().support
            for entry in (SHORT, LONG):
                assert support[entry, BRANCH] == receipts[entry]
                assert (entry, IDENTITY) in support
            publisher.publish(withdraw=receipts.values())
        restored = publish(4, "7", competing=False)
        assert publisher.training().support[LONG, BRANCH] == restored[LONG]
        publisher.verify()


def test_append_and_full_projection_agree_after_every_offer_and_withdrawal(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)

    def projection(db):
        return [
            db.execute(f"SELECT * FROM {table} ORDER BY 1,2").fetchall()
            for table in ("current_examples", "learning_use", "learning_entries",
                          "learning_state", "discovery_totals")
        ]

    with closing(_native.Store(":memory:")) as full, closing(_native.Store(":memory:")) as append:
        ordinary = publication.Publisher(full, snapshot)
        rebuilding = publication.Publisher(append, snapshot)
        ids = []
        for cursor, value in enumerate(["5", "8", "2", "9", "1"], 1):
            group, checks = evaluate(cursor, assignment=["80", value])
            group.proposals[0]["solver"] = "reattest"
            page = publication.prepare(group, checks)
            ids.append(ordinary.publish(page))
            assert rebuilding._publish(page, (), append=True) == ids[-1]
            assert projection(full) == projection(append)
        # Remove winners, including replacements that were previously
        # hidden by a better candidate. Count a verdict's offer only once.
        for index in (4, 2, 0, 1, 3):
            for publisher in (ordinary, rebuilding):
                publisher.publish(withdraw=ids[index].values())
                publisher.publish(withdraw=ids[index].values())
            assert projection(full) == projection(append)
        assert not full.execute("SELECT 1 FROM current_examples").fetchone()
        assert full.execute("SELECT offered FROM learning_state").fetchone() == (10,)
        assert full.execute("SELECT offers FROM discovery_totals").fetchone() == (2,)


@pytest.mark.parametrize("historical", [False, True])
def test_only_the_attested_recipient_can_use_an_imported_origin(catalog, tmp_path, historical):
    from oeis_learn import migration, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        migration.create_history(db)
        group, checks = evaluate()
        origin, = group.proposals
        origin["solver"] = "reattest"
        receipts = publisher.publish(publication.prepare(group, checks))
        db.execute("INSERT INTO historical_audits(id,entry,verdict) VALUES(?,?,?)",
                   (origin["rng_ref"], SHORT, receipts[SHORT]))
        if historical:
            db.execute("DROP TABLE attested_links")
        else:
            db.execute("INSERT INTO attested_links VALUES(?,?,?)",
                       (receipts[SHORT], origin["id"], origin["rng_ref"]))
        fresh, checks = evaluate(2)
        assert publisher.publish(publication.prepare(fresh, checks)) == receipts
        assert publisher.training().origins == {
            (SHORT, IDENTITY): origin["id"], (LONG, IDENTITY): fresh.proposals[0]["id"]}
        for entry in (SHORT, LONG):
            original, = publisher.verdict(receipts[entry], supporting_only=True)["proposals"]
            assert original["id"] == publisher.training().origins[entry, IDENTITY]
        db.execute("CREATE TABLE revoked_proposals(proposal TEXT PRIMARY KEY, witness TEXT)")
        db.execute("INSERT INTO revoked_proposals VALUES(?,'witness')", (origin["id"],))
        assert set(publisher.training().origins.values()) == {fresh.proposals[0]["id"]}
