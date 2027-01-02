"""Private shard writes and independent comparisons against a stopped producer."""

from contextlib import closing, contextmanager
import hashlib
import json

import pytest

from oeis_learn import _native, evidence_parquet, evidence_store as store, migration, migration_evidence, migration_source
from oeis_learn.evaluation import CurrentArchive
from oeis_learn.evidence_scratch import Files
from oeis_learn.migration_checks import _admit, _record, _serialized
from oeis_learn.migration_io import Progress


@contextmanager
def staged_reader(old, root, *, rows, shard_groups=2):
    pytest.importorskip("pyarrow.parquet")
    stage = root/"preview"
    report = migration.migrate(old.state, old.catalog, root/"destination", stage=stage,
                               rows=rows, shard_groups=shard_groups)
    with (closing(_native.Store(stage/"work.sqlite")) as db,
          store.Reader.embedded(db, stage/"shards", report["storage"]["inventory"], None) as reader):
        yield reader


def expected_offers(old):
    # Read the producer's own tables before comparing the sealed archive.
    # A shared mistake in the migration writer and reader must still fail.
    with migration_source.read(old.state) as source:
        rows = list(source.db.execute("""SELECT p.data,e.binding,v.entry,v.result,s.prompt
            FROM fitted_proposals p JOIN fitted_evaluations e ON e.id=p.evaluation
            JOIN recipient_verdicts v ON v.evaluation=e.id JOIN recipient_sources s ON v.entry=s.entry
            ORDER BY v.rowid,p.rowid"""))
    return [(json.loads(offer), json.loads(binding), entry, json.loads(check), json.loads(prompt))
            for offer, binding, entry, check, prompt in rows]


def assert_record(record, expected):
    offer, binding, entry, check, prompt = expected
    key, data, decision = record[:3]
    assert key[2] == entry
    assert data["attempt"] == offer, "producer attempt"
    assert data["history"] == offer["rewrite"] and data["binding"] == binding
    assert data["prompt"] == prompt and data["origin"] == offer["origin"]
    assert {k: data["qualification"][k] for k in check} == check
    assert decision["status"] == "reusable" and decision["prefix"] == check["matched"] == 32


def evidence_rows(*guests):
    for i, guest in enumerate(guests, 1):
        data = dict(binding=dict(executable=dict(wasm=[0, 255])), guest_sha256=hashlib.sha256(guest).hexdigest(),
                    history=None, revoked=False, prompt=[], qualification=dict(matched=0))
        yield (((f"{i:064x}", 1, "A", 0), data, dict(status="pending", reason="other", prefix=0, coverage=None), None),
               guest, "{}")


def checked_row(record):
    key, data, decision, prepared = record
    task = _admit((key, data, None), 1)
    return _record(task, decision, prepared, *_serialized(decision, prepared, 1))


@contextmanager
def evidence_writer(root, catalog):
    """Exercise real evidence transactions, including the foreign keys and cut."""
    pytest.importorskip("pyarrow.parquet")
    pins = b"pins"
    start = hashlib.sha256(pins).digest()
    files = Files(root, start.hex(), create=True)
    with CurrentArchive(catalog({"A000001": [(i, i) for i in range(32)]}), root/"target", epoch=2) as target:
        db = target.db
        owner = migration_evidence._initialize(db, pins)
        progress = Progress()
        sink = migration_evidence.Publication(db, target, progress, owner)

        def commit(records, *, rows=16):
            checked = ((checked_row(record), guest, extra) for record, guest, extra in records)
            groups = store._groups(checked, rows, progress, start)
            return store._commit(db, root, 1, 1, groups, lambda _: None, shard=1, sink=sink, files=files)

        with closing(evidence_parquet.Groups(root)) as groups:
            yield db, groups, commit
