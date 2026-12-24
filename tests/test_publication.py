"""A publication and its lease acknowledgment share one SQLite transaction."""

import json
import sqlite3
from contextlib import closing

import pytest

from fixtures.publication import IDENTITY, LONG, SHORT, evaluated


def test_atomic_publication_lineage_and_duplicate_routes(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    pending = publication.prepare(group, checks)
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        before = publisher.roots()
        db.execute("BEGIN IMMEDIATE")
        expected = publisher.publish(pending)
        assert db.in_transaction and publisher.training().entry_ids == [SHORT, LONG]
        db.rollback()  # interrupted before the ledger could acknowledge the work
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
        assert any(e["kind"] == "repeat" for e in publisher.events())


def test_reject_stale_or_forged_inputs_and_quarantine_contradictions(catalog, tmp_path):
    from oeis_learn import publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate()
    pending = publication.prepare(group, checks)
    with closing(sqlite3.connect(":memory:")) as db:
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
        poisoned = publication.prepare(group, {LONG: contrary})
        publisher.publish(poisoned)
        assert publisher.training().entry_ids == [SHORT]
        saved = publisher.verdict(ids[LONG])
        assert saved["check"] == checks[LONG] and saved["conflicts"] == [contrary]
        quarantined = publisher.verify()
        publisher.publish(poisoned)
        publisher.publish(pending)
        assert publisher.verify() == quarantined


def test_rollback_whole_delta_on_collision_or_misaligned_binding(catalog, tmp_path, monkeypatch):
    from oeis_learn import evidence, publication

    snapshot, evaluate = evaluated(catalog, tmp_path)
    group, checks = evaluate(assignment=["80", "1"])
    batch = publication.prepare(group, checks)
    with closing(sqlite3.connect(":memory:")) as db:
        publisher = publication.Publisher(db, snapshot)
        before = publisher.verify()
        receipt = evidence.receipt_key

        def collide(domain, *fields):
            return "0" * 64 if domain == "verdict/v1" else receipt(domain, *fields)

        with monkeypatch.context() as patch:
            patch.setattr(evidence, "receipt_key", collide)
            with pytest.raises(ValueError, match="conflicting verdict"):
                publisher.publish(batch)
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
    with closing(sqlite3.connect(":memory:")) as db:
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
