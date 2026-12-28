"""Durably finish ranks and exact template ranges after the independent evidence pass."""

from contextlib import closing
from hashlib import sha256
import json

from . import _native, compact, migration_capacity as space, novelty
from .tested import encode

RANGE = 8192


def _sum(rows):
    # The typed compact index sorts BLOBs before text, unlike format 6.
    # Include the source generation, even for prior periods outside the
    # current learner counter. Primary keys prohibit duplicate identities.
    return sum(int.from_bytes(sha256(encode(r)).digest(), "big") for r in rows)


def _verify(db, expected):
    from .migration import _key_pages
    actual = count = 0
    for rows in _key_pages(db, 1):
        count += len(rows)
        actual += _sum(rows)
    if ((count, actual) != expected or db.execute("SELECT 1 FROM template_keys WHERE generation<>1 LIMIT 1").fetchone()
            or db.execute("""SELECT 1 FROM template_periods p WHERE NOT EXISTS(
                SELECT 1 FROM template_keys WHERE period=p.id) LIMIT 1""").fetchone()):
        raise ValueError("changed imported template range")


def _root(db, ready):
    return sha256(ready + bytes(_native.import_index_digest(db))).hexdigest()


def _commit(db, rows):
    size = len(rows)
    with compact.publication_transaction(db):
        novelty.import_templates(db, rows)
        db.execute("UPDATE migration_ranges SET n=n+?", (size,))


def finish(source, target, root, report, progress, fault):
    """Keep the verified scratch image until sealing. No third full image."""
    from .migration import _has, _index_history, _template_pages

    raw = (root/"ready").read_bytes()
    ready = json.loads(raw)["payload"]
    with closing(_native.Store(root/"work.sqlite")) as db:
        db.execute("PRAGMA synchronous=FULL")
        if not _has(db, "migration_ranges"):
            if bytes(_native.maintenance_digest(db)).hex() != ready["image"]:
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
        count = total = 0
        buffer = []
        for page in _template_pages(source):
            if count < high:
                prefix = page[:high-count]
                total += _sum(prefix)
                count += len(prefix)
                page = page[len(prefix):]
                if count == high:
                    _verify(db, (count, total))
            total += _sum(page)
            buffer.extend(page)
            while len(buffer) >= RANGE:
                rows, buffer = buffer[:RANGE], buffer[RANGE:]
                progress.check("proposal_templates", space.write_budget(sum(len(encode(r)) for r in rows), len(rows)))
                _commit(db, rows)
                count += len(rows)
                progress.update(count, None, unit="templates", last_committed_templates=count)
                fault("template_range")
        if count < high:
            raise ValueError("missing source template prefix")
        if buffer:
            progress.check("proposal_templates", space.write_budget(sum(len(encode(r)) for r in buffer), len(buffer)))
            _commit(db, buffer)
            count += len(buffer)
            fault("template_range")
        progress.update(count, count, final=True, unit="templates", last_committed_templates=count)
        progress.begin("final_copy", last_committed_templates=count)
        progress.check("final_copy", 2*space.image_size(db)+2*len(encode(report)))
        target.db.restore_from(db)

    if _root(target.db, raw) != digest:
        raise ValueError("changed rank or publication during final copy")
    _verify(target.db, (count, total))
    with compact.publication_transaction(target.db):
        target.db.execute("DROP TABLE migration_cut")
        target.db.execute("DROP TABLE migration_ranges")
        target.db.execute("CREATE TABLE evidence_inventory(id INTEGER PRIMARY KEY CHECK(id=1), data BLOB)")
        target.db.execute("INSERT INTO evidence_inventory VALUES(1,?)", (encode(report),))
