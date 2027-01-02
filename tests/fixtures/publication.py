"""Real visible, original-source and frozen binding inputs for publication tests."""

from contextlib import closing

from .admission import indexed
from .drivers import open_groups
from oeis_learn import _native, attribution, matching, qualification
from oeis_learn.tested import TestedStore

from .catalog import CatalogEntry


IDENTITY = "(program (return $index))"
EXPENSIVE = ("(program (local $b0 bigint) (local $c0 control) "
             "(loop $c0 (to_control (select (lt $index (param.get p0)) (int 0) $index)) "
             "(set $b0 (add (get $b0) (int 1)))) "
             "(return (select (lt $index (param.get p0)) $index (get $b0))))")
BRANCH = "(program (return (select (lt $index (param.get p0)) $index (param.get p1))))"
SHORT, LONG = "A000002", "A000003"


def evaluated(catalog, tmp_path):
    root = catalog({
        "A000001": [(i, -i) for i in range(21)],
        SHORT: [(i, i) for i in range(20)],
        LONG: [(i, i) for i in range(40)],
        "A000004": [(i, 99 if i == 27 else i) for i in range(40)],
        "A000005": CatalogEntry([(i, i) for i in range(20)], source="main"),
        "A000006": CatalogEntry([(i, i) for i in range(20)], source="missing"),
    })
    index, snapshot = indexed(root, tmp_path / "projection")

    def evaluate(cursor=1, *, assignment=None, origin="A000001", escalating=False):
        policy = "prefix-fuel/v1" if escalating else "ordinary/v1"
        batch = matching.FittedBatch(index, snapshot, rules=[], policy=policy)
        batch.register(run="fixture", cursor=cursor, entry=origin, origin=attribution.origin("model"),
                       model_version=4, solver="fast", policy="fixed", rng_ref="rng/0",
                       structure=IDENTITY if assignment is None else BRANCH,
                       assignment=assignment or [])
        group, = open_groups(batch)
        assert group.advance(100)["complete"]
        with closing(TestedStore(tmp_path / "reuse.sqlite")) as cache:
            verifier = qualification.OriginalVerifier(root, snapshot, cache)
            ready = verifier.start(group, escalating=escalating).advance(100)
        assert not ready["pending"]
        return group, ready["checks"]

    return snapshot, evaluate


def saved_payload():
    """Representative saved member. Keep integer, escape and float spelling stable."""
    return {
        "assignment": [-(1 << 280) - 9, 0, (1 << 180) + 7],
        "origin": 'é/"\n\\\t\U0001f701',
        "progress": [None, -0.0, 1e-7, 15 / 95],
    }


def create_history(db):
    db.execute("""CREATE TABLE historical_audits(
        id TEXT PRIMARY KEY, generation INTEGER, entry TEXT, representative INTEGER,
        status TEXT, reason TEXT, prefix INTEGER, matched INTEGER, data TEXT, verdict TEXT)""")
    db.execute("""CREATE TABLE attested_links(
        verdict TEXT REFERENCES recipient_verdicts, proposal TEXT REFERENCES fitted_proposals,
        audit TEXT UNIQUE REFERENCES historical_audits(id), PRIMARY KEY(verdict,proposal)) WITHOUT ROWID""")
    db.execute("CREATE INDEX historical_reps ON historical_audits(entry) WHERE representative")
    db.execute("CREATE INDEX audit_verdict ON historical_audits(verdict)")
    db.execute("CREATE INDEX audit_queue ON historical_audits(status,entry)")


def indexed_publisher(db, snapshot, compacted):
    from oeis_learn import compact, publication

    owner = publication.Publisher(db, snapshot)
    if compacted:
        with compact.publication_transaction(db):
            _native.create_evidence_store(db)
            db.execute("CREATE TABLE selection_history(proposal TEXT PRIMARY KEY,history TEXT)")
            _native.install_occurrences(db)
    db.execute("CREATE TABLE revoked_proposals(proposal TEXT PRIMARY KEY,witness TEXT)")
    return owner


def ranked_history(db):
    """Two immutable occurrences and their guarded review ranks."""
    from oeis_learn import review

    indexed_publisher(db, "a"*64, True)
    db.execute("PRAGMA foreign_keys=OFF")
    db.execute("""INSERT INTO audit_profiles VALUES(1,'legacy_cap','{"coverage":{"count":42}}')""")
    db.executemany("""INSERT INTO audit_events VALUES(?,?,1,?,1,'pending',0,20,1,0,1,1,NULL,NULL,1,1)""",
                   [(1, b"x"*32, SHORT), (2, b"y"*32, LONG)])
    review.index_history(db)
