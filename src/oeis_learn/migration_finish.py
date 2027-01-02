"""Durably finish ranks and exact template ranges after the independent evidence pass."""

from contextlib import closing
from hashlib import sha256
import json

from . import _native, compact, migration_capacity as space, novelty
from .tested import encode

RANGE = 8192


def _root(db, ready):
    return sha256(ready + bytes(_native.import_index_digest(db))).hexdigest()


def finish(source, target, root, report, progress, fault, verified_image_stamp=None):
    """Keep the verified scratch image until sealing. No third full image."""
    from .evidence_parquet import stamp
    from .evidence_scratch import private_journal
    from .migration_source import has
    from .migration import _historical_firsts, _index_history
    from .migration_stage import copy_image

    raw = (root/"ready").read_bytes()
    ready = json.loads(raw)["payload"]
    image = root/"work.sqlite"
    if verified_image_stamp and verified_image_stamp != stamp(image.lstat()):
        raise ValueError("changed verified publication image")
    with closing(_native.Store(image)) as db:
        private_journal(db, root)
        db.execute("PRAGMA synchronous=FULL")
        if not has(db, "migration_ranges"):
            if not verified_image_stamp and bytes(_native.maintenance_digest(db)).hex() != ready["image"]:
                raise ValueError("changed verified publication image")
            with compact.publication_transaction(db):
                _index_history(db, progress)
                novelty.install_index(db)
                db.execute("""CREATE TABLE migration_ranges(
                    id INTEGER PRIMARY KEY CHECK(id=1), n INTEGER NOT NULL CHECK(n>=0), root TEXT NOT NULL) STRICT""")
                digest = _root(db, raw)
                db.execute("INSERT INTO migration_ranges VALUES(1,0,?)", (digest,))
            fault("indexed_history")
        else:
            progress.begin("verify_completed_indexes")
            digest = _root(db, raw)
        saved = db.execute("SELECT n,root FROM migration_ranges WHERE id=1").fetchone()
        if not saved or saved[1] != digest:
            raise ValueError("changed completed rank index")
        high = saved[0]
        progress.begin("proposal_templates", last_committed_templates=high, maximum_redo_keys=RANGE,
                       last_committed_ordinal=report["events"])
        progress.check("proposal_templates")
        # Read at most RANGE keys or 8 MiB. The resumed prefix must match
        # all typed rows already committed before writing even one suffix.
        pages = _native.TemplateRanges(source.db, source.receipt["generation"])
        count = 0
        while count < high:
            n, _ = pages.read(min(high-count, RANGE))
            if not n:
                raise ValueError("missing source template prefix")
            count += n
        if high:
            _native.verify_template_ranges(db, pages.summary())
        while True:
            n, size = pages.read(RANGE)
            if not n:
                break
            progress.check("proposal_templates", space.write_budget(size, n))
            with compact.publication_transaction(db):
                pages.write(db)
                db.execute("UPDATE migration_ranges SET n=n+?", (n,))
            count += n
            progress.update(count, None, unit="templates", last_committed_templates=count)
            fault("template_range")
        progress.update(count, count, final=True, unit="templates", last_committed_templates=count)
        progress.begin("final_copy", last_committed_templates=count)
        copy_image(target, db, progress, "final_copy", pending=len(encode(report)))

    if _root(target.db, raw) != digest:
        raise ValueError("changed rank or publication during final copy")
    with compact.publication_transaction(target.db):
        target.db.execute("DROP TABLE migration_cut")
        target.db.execute("DROP TABLE migration_ranges")
        _historical_firsts(source, target.db)
        # Compute the independently read destination commitment once, then
        # bind ranks, first membership and exact keys to the installation.
        report["transition"] = _native.transition_digest(target.db, pages.summary())
        target.db.execute("CREATE TABLE evidence_inventory(id INTEGER PRIMARY KEY CHECK(id=1), data BLOB)")
        target.db.execute("INSERT INTO evidence_inventory VALUES(1,?)", (encode(report),))
