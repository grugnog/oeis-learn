"""A fresh epoch must validate every owner before the checker receives it."""

from contextlib import closing
from hashlib import sha256
from types import SimpleNamespace

import pytest

from fixtures.receipts import comparisons
from fixtures.admission import proposal
from fixtures.drivers import drain_checks
from fixtures.publication import LONG, evaluated
from oeis_learn import _native, evidence, evidence_store, migration, publication, qualification
from oeis_learn import migration_evidence
from oeis_learn.evaluation import CurrentArchive, pack
from oeis_learn.evidence_scratch import Files
from oeis_learn.migration_io import Progress
from oeis_learn.tested import encode


def test_comparison_budget_stops_at_exact_owner_and_resumes_committed_prefix(catalog, tmp_path, monkeypatch):
    root = catalog({f"A{n:06d}": [(i, i) for i in range(24)] for n in range(1, 4)})
    stage = tmp_path/"stage"
    stage.mkdir()
    files = Files(stage, sha256(b"pins").hexdigest(), create=True)
    with CurrentArchive(root, tmp_path/"old") as old, CurrentArchive(root, tmp_path/"new", epoch=2) as target:
        db = target.db
        owner = migration_evidence._initialize(db, b"pins")
        for cursor in (1, 2):
            old.enqueue([proposal(cursor)])
            drain_checks(old)
        list(old.deliveries())
        source = SimpleNamespace(db=old.db, publisher=old.publisher,
                                 receipt={"model_version": 1, "generation": 1}, evidence=None)
        first, second = [p for p, in old.db.execute("SELECT id FROM fitted_proposals ORDER BY rowid")]
        decisions = []
        for i in reversed(range(7)):
            row = dict(key=f"{i:064x}", proposal=second, entry=f"A{i%3+1:06d}", evidence="x"*32768)
            old.db.execute("INSERT INTO comparison_log VALUES(?,?)", (row["key"], pack(row)))
            old.db.execute("INSERT INTO comparison_links VALUES(?,?,?,?)",
                           (row["key"], second, row["entry"], evidence.identity_digest(encode(row))))
            decisions.append(row)
        decisions.sort(key=lambda d: (d["entry"], d["key"]))
        verdict, = old.db.execute("SELECT id FROM recipient_verdicts ORDER BY rowid LIMIT 1").fetchone()
        assert comparisons(old.publisher, verdict) == decisions

        def build(resume):
            progress = Progress()
            sink = migration_evidence.Publication(db, target, progress, owner)
            return evidence_store._build(db, stage, source, target, b"pins", 1, 1, lambda _: None,
                                         resume, progress, sink=sink, workers=1, files=files)

        limit = 128 << 10
        expand = _native.expand_reply
        reads = []
        def counted(data, remaining):
            raw = expand(data, remaining)
            reads.append((remaining, len(raw)))
            return raw

        with monkeypatch.context() as patch:
            patch.setattr(_native, "expand_reply", counted)
            # Bound the eager SQL cursor too, even when the payloads are
            # compressible. Neither oversized metadata nor a single large
            # packed record may reach the decoder.
            patch.setattr(_native, "EVIDENCE_BYTES", 128)
            with pytest.raises(ValueError, match="occurrence 2.*comparison"):
                list(migration._active_events(source))
            patch.setattr(_native, "EVIDENCE_BYTES", limit)
            old.db.execute("SAVEPOINT oversize")
            old.db.execute("UPDATE comparison_log SET data=zeroblob(?) WHERE key=?",
                           (2*limit+1, decisions[0]["key"]))
            with pytest.raises(ValueError, match="occurrence 2.*comparison"):
                list(migration._active_events(source))
            assert not reads
            old.db.execute("ROLLBACK TO oversize")
            old.db.execute("RELEASE oversize")
            with pytest.raises(ValueError, match="occurrence 2.*comparison") as exc:
                build(False)
            assert exc.value.ordinal == 2
            assert reads and sum(n for _, n in reads) <= limit
            assert all(b <= a - n for (a, n), (b, _) in zip(reads, reads[1:]))
            assert comparisons(old.publisher, verdict) == decisions
        previous = db.execute("SELECT chain FROM evidence_blocks WHERE id=1").fetchone()
        assert previous and db.execute("SELECT count(*) FROM evidence_blocks").fetchone() == (1,)
        assert build(True)["events"] == 6
        assert db.execute("SELECT chain FROM evidence_blocks WHERE id=1").fetchone() == previous
        events = list(migration._active_events(source))
        assert [data["attempt"]["id"] for _, data, *_ in events] == [first, second]*3
        assert [data["comparisons"] for _, data, *_ in events if data["comparisons"]] == [decisions]
        assert {data["comparison_owner"] for _, data, *_ in events} == {event[0][0] for event in events[:2]}


def test_supplement_probe_consistency_and_extra_receipt_limits(catalog, tmp_path, monkeypatch):
    snapshot, evaluate = evaluated(catalog, tmp_path)
    with closing(_native.Store(":memory:")) as db:
        owner = publication.Publisher(db, snapshot)
        group, checks = evaluate()
        original = checks[LONG]
        identity = owner.publish(publication.prepare(group, {LONG: original}))[LONG]
        record, _ = owner.verified_receipt(identity)
        source = SimpleNamespace(db=db, publisher=owner)
        db.execute("""CREATE TABLE verdict_supplements(verdict TEXT NOT NULL, digest TEXT NOT NULL,
                      result TEXT NOT NULL, PRIMARY KEY(verdict,digest))""")

        def insert(position, value=None):
            probe = dict(ordinal=position, index=str(position), expected=str(value or position),
                         actual=str(value or position), error=None, matched=True)
            extra = dict(original, sparse=[probe])
            qualification.attest(group, LONG, extra)
            extra = qualification.validation_only(extra)
            key, seal = evidence.verdict_receipt(record["evaluation"], record["rules"], LONG,
                                                 record["prompt"], extra, policy=record["policy"],
                                                 revision=record["revision"],
                                                 fuel=record["binding"]["executable"]["rules"]["fuel"])
            assert key == identity
            db.execute("INSERT INTO verdict_supplements VALUES(?,?,?)", (key, seal, encode(extra).decode()))

        for position in range(21, 36):
            insert(position)
        assert len(owner.verdict(identity)["supplements"]) == 15
        with monkeypatch.context() as patch:
            ordered = publication._ordered_check
            calls = []
            def once(check):
                calls.append(check["coverage_seal"])
                return ordered(check)
            patch.setattr(publication, "_ordered_check", once)
            assert len(list(migration._active_events(source))) == 1
            assert len(calls) == len(set(calls)) == 16
        with monkeypatch.context() as patch:
            patch.setattr(_native, "EVIDENCE_BYTES", len(encode(original))*3)
            with pytest.raises(ValueError, match="occurrence 1.*supplement"):
                list(migration._active_events(source))
            assert len(owner.verdict(identity)["supplements"]) == 15
        insert(35, 71)
        with pytest.raises(ValueError, match="supplementary"):
            list(migration._active_events(source))
        db.execute("DELETE FROM verdict_supplements")
        db.execute("INSERT INTO verdict_conflicts VALUES(?,?,?)", (identity, "z"*64, encode("x"*4096).decode()))
        monkeypatch.setattr(_native, "EVIDENCE_BYTES", 2048)
        with pytest.raises(ValueError, match="occurrence 1.*conflict"):
            list(migration._active_events(source))
        assert owner.verdict(identity)["conflicts"] == ["x"*4096]
