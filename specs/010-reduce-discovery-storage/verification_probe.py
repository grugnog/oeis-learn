"""Compare ordered, bounded history reads with the full recovery verifier.

Only the verifier checks withdrawal times, membership and accumulated use.
The independent reader checks the step chain of the zero-baseline fixture.
"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from struct import iter_unpack, pack
import sys
from tempfile import TemporaryDirectory
from time import process_time_ns

from fixtures.catalog import fixture_catalog
from fixtures.publication import evaluated
from oeis_learn import _native, compact, publication, training_snapshot


def read_chain(db, shared, page, expected, prior):
    snapshot, epoch = db.execute("SELECT snapshot,epoch FROM discovery_epoch").fetchone()
    support = {key: (v, p, w) for key, v, p, w in db.execute(
        "SELECT id,verdict,proposal,weight FROM learning_supports").fetchall()}
    table = ("learning_boundary_v1 CROSS JOIN learning_steps" if shared else "learning_steps")
    cursor = db.execute(f"""SELECT step,consumed,produced,snapshot,epoch,generation,draws,refs
                          FROM {table} ORDER BY step""")
    digest = sha256(b"learning-baseline/v1\0" + bytes(16)).hexdigest()
    used = n = 0
    while rows := cursor.fetchmany(page):
        for step, before, after, revision, policy, generation, draws, refs in rows:
            if ((before, step, after) != (n, n + 1, n + 1) or (revision, policy) != (snapshot, epoch)
                    or len(refs) != sum(draws) * 8):
                raise ValueError("changed learning history")
            h = sha256(b"learning-step/v1\0" + digest.encode() + revision.encode())
            h.update(pack(">5qB", step, before, after, policy, generation, len(draws)) + draws + refs)
            for key, in iter_unpack(">q", refs):
                verdict, proposal, weight = support[key]
                for item in (verdict.encode(), proposal.encode()):
                    h.update(pack(">Q", len(item)) + item)
                h.update(pack(">q", weight))
                used += 1
            digest = h.hexdigest()
            n += 1
            if n == prior["last"] and digest != prior["digest"]:
                raise ValueError("changed parent prefix")
    if (n, used, digest) != (expected["last"], expected["uses"], expected["digest"]):
        raise ValueError("changed learning chain")


def exercise(directory):
    directory.mkdir(mode=0o700)
    with TemporaryDirectory(dir=directory) as tmp, (directory / "history.jsonl").open("x") as out:
        snapshot, evaluate = evaluated(fixture_catalog(Path(tmp)), Path(tmp))
        batch = publication.prepare(*evaluate())
        controls = {}
        for shared in (False, True):
            with closing(_native.Store(Path(tmp) / str(shared))) as db:
                owner = publication.Publisher(db, snapshot)
                owner.publish(batch)
                view = owner.training()
                if shared:
                    compact.enable_live_trial(db, steps=True)
                cuts = (64, 512, 4096)
                for version in range(cuts[-1]):
                    if version + 1 in cuts:
                        prior = training_snapshot.step_coverage(db)
                    ticket, _ = view.sample_batch(Random(version), (2,), version)
                    if not view.apply(ticket, version, lambda: None):
                        raise ValueError("missing step")
                    if version + 1 not in cuts:
                        continue
                    current = training_snapshot.step_coverage(db)
                    if controls.setdefault(version, current) != current:
                        raise ValueError("different history across layouts")
                    def verify(page):
                        if page:
                            read_chain(db, shared, page, current, prior)
                        else:
                            training_snapshot.verify_steps(db, {"step_history": current}, {"step_history": prior})

                    for i in range(9):
                        pages = (0, 1, 128)
                        for page in (reversed(pages) if i % 2 else pages):
                            start = process_time_ns()
                            verify(page)
                            if i:
                                print(json.dumps(dict(shared=shared, steps=version+1, pair=i, batch=page,
                                                      cpu_ns=process_time_ns()-start,
                                                      revision=_native.build_revision())), file=out)
                    db.execute("SAVEPOINT damage")
                    db.execute("UPDATE learning_steps SET consumed=1 WHERE step=1")
                    for page in pages:
                        try:
                            verify(page)
                        except ValueError:
                            continue
                        raise ValueError("old damage accepted")
                    db.execute("ROLLBACK TO damage")
                    db.execute("RELEASE damage")
                    verify(0)


if __name__ == "__main__":
    exercise(Path(sys.argv[1]))
