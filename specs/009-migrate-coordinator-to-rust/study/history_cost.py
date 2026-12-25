"""Isolated T059 history component. Run from the candidate checkout with tests on PYTHONPATH."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random
import sqlite3
from struct import Struct
from time import monotonic_ns, process_time_ns
import zlib

from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from oeis_learn import _native
from oeis_learn.evaluation import FittedReplay
from oeis_learn.training_snapshot import learning_step, step_coverage

GROUP = 64
HEADER = Struct(">qqq64sqqBB")
MAX = GROUP * (HEADER.size + 4 + 8 * 32)


@contextmanager
def timed(out, label):
    wall, cpu = monotonic_ns(), process_time_ns()
    yield
    out[label] = dict(wall_ns=monotonic_ns() - wall, cpu_ns=process_time_ns() - cpu)


def wire(row):
    step, consumed, produced, snapshot, epoch, generation, draws, refs = row
    return HEADER.pack(step, consumed, produced, snapshot.encode("ascii"), epoch, generation,
                       len(draws), len(refs) // 8) + draws + refs


def decode(blob):
    stream = zlib.decompressobj()
    raw = stream.decompress(blob, MAX+1)
    assert stream.eof and not stream.unused_data and not stream.unconsumed_tail and len(raw) <= MAX
    pos = 0
    result = []
    while pos < len(raw):
        step, consumed, produced, snapshot, epoch, generation, n, count = HEADER.unpack_from(raw, pos)
        pos += HEADER.size
        draws = raw[pos:pos+n]
        pos += n
        refs = raw[pos:pos+count*8]
        pos += count*8
        assert len(result) < GROUP and n in (1,2,4) and len(draws) == n
        assert all(1 <= w <= 8 for w in draws) and sum(draws) == count and len(refs) == count*8
        result.append((step, consumed, produced, snapshot.decode("ascii"), epoch, generation, draws, refs))
    return result


def fingerprint(rows):
    h = sha256()
    for i, row in enumerate(rows, 1):
        assert row[:3] == (i, i-1, i)
        h.update(wire(row))
    return h.hexdigest()


def measure(root, data, picks, grouped):
    dest = root / ("grouped" if grouped else "packed")
    dest.mkdir()
    out = {}
    expected = fingerprint(data)

    def scan(db):
        if grouped:
            return (row for blob, in db.execute("SELECT payload FROM pages ORDER BY page") for row in decode(blob))
        return db.execute("SELECT * FROM steps ORDER BY step")

    with closing(sqlite3.connect(dest / "work")) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("CREATE TABLE pages(page INTEGER PRIMARY KEY, payload BLOB)" if grouped else
                   """CREATE TABLE steps(step INTEGER PRIMARY KEY, consumed INTEGER, produced INTEGER,
                       snapshot TEXT, epoch INTEGER, generation INTEGER, draws BLOB, refs BLOB)""")
        size = db.execute("PRAGMA page_size").fetchone()[0]
        initial = db.execute("PRAGMA page_count").fetchone()[0] * size
        group = bytearray()
        with timed(out, "append"):
            for row in data:
                with db:
                    if grouped:
                        page, offset = divmod(row[0] - 1, GROUP)
                        if not offset:
                            group.clear()
                        group.extend(wire(row))
                        # Every success must be durable on its own. Charge the
                        # rewrite of the incomplete tail for every append.
                        db.execute("""INSERT INTO pages VALUES(?,?)
                            ON CONFLICT(page) DO UPDATE SET payload=excluded.payload""",
                            (page, zlib.compress(group, 1)))
                    else:
                        db.execute("INSERT INTO steps VALUES(?,?,?,?,?,?,?,?)", row)
        out["wal_bytes"] = (dest / "work-wal").stat().st_size
        out["growth_bytes"] = db.execute("PRAGMA page_count").fetchone()[0] * size - initial
        out["payload_bytes"] = (db.execute("SELECT sum(length(payload)) FROM pages").fetchone()[0]
                                if grouped else sum(len(wire(r)) for r in data))
        with timed(out, "lookup"):
            for step in picks:
                if grouped:
                    page, offset = divmod(step-1, GROUP)
                    got = decode(db.execute("SELECT payload FROM pages WHERE page=?", (page,)).fetchone()[0])[offset]
                else:
                    got = db.execute("SELECT * FROM steps WHERE step=?", (step,)).fetchone()
                assert got == data[step-1]
        with timed(out, "verify"):
            assert fingerprint(scan(db)) == expected
        with timed(out, "backup"):
            with closing(sqlite3.connect(dest / "snapshot")) as image:
                db.backup(image)
                image.execute("PRAGMA journal_mode=DELETE")
            with (dest / "snapshot").open("rb") as f:
                os.fsync(f.fileno())
        assert (dest / "snapshot").stat().st_size == out["growth_bytes"] + initial
    with timed(out,"restore_verify"):
        with closing(sqlite3.connect(dest / "snapshot")) as src, closing(sqlite3.connect(dest / "restored")) as new:
            src.backup(new)
            assert fingerprint(scan(new)) == expected
    out["estimated_bytes_per_million_live_and_two_copies"] = round(out["growth_bytes"] * 3_000_000 / len(data))
    return out


def main(opts):
    root = opts.root
    root.mkdir(mode=0o700)
    rng = Random(opts.seed)
    samples = Random(opts.seed + 1)
    picks = [samples.randrange(1, opts.steps+1) for _ in range(opts.lookups)]
    entries = {f"A{i:06}": [(n, n) for n in range(24)] for i in range(1, opts.entries+1)}
    catalog = fixture_catalog(root)(entries)
    ctrl = {}
    out = dict(native=ctrl, seed=opts.seed, total_steps=opts.steps, entries=opts.entries, lookups=len(picks),
               draws=opts.draws, group=GROUP, sqlite3=sqlite3.sqlite_version, zlib=zlib.ZLIB_RUNTIME_VERSION,
               build=_native.build_revision())
    with FittedReplay(catalog, root / "source", rules=[]) as run:
        run.enqueue([proposal()])
        run.drain()
        view = run.publisher.training()
        assert view.entry_ids == list(entries)
        db = run.db
        db.backup_to(root / "before")
        with timed(ctrl, "sample_authorize_record"):
            for version in range(opts.steps):
                sample, _ = view.sample_batch(rng, (8,) * opts.draws, version)
                # Intentional no-op model, isolating the storage+support protocol.
                assert view.apply(sample, version, lambda: None)
        with timed(ctrl, "verify"):
            coverage = step_coverage(db)
        assert coverage["uses"] == opts.steps * opts.draws * min(opts.entries,8)
        with timed(ctrl, "lookup"):
            for number in picks:
                assert learning_step(db, number)["step"] == number
        with timed(ctrl, "backup"):
            db.backup_to(root / "after")
        ctrl["growth_bytes"] = (root / "after").stat().st_size - (root / "before").stat().st_size
        ctrl["estimated_bytes_per_million_live_and_two_copies"] = round(ctrl["growth_bytes"] * 3_000_000 / opts.steps)
        data = list(db.execute("SELECT * FROM learning_steps ORDER BY step"))
        assert len(data) == opts.steps
    with timed(ctrl, "restore_verify"):
        with closing(_native.Store(root / "after", readonly=True, immutable=True)) as src:
            with closing(_native.Store(root / "restored")) as restored:
                restored.restore_from(src)
                assert step_coverage(restored) == coverage
    out["order"] = ["grouped","packed"] if opts.grouped_first else ["packed","grouped"]
    out["rows"] = fingerprint(data)
    for arm in out["order"]:
        out[arm] = measure(root, data, picks, arm == "grouped")
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="new private directory for this attempt")
    parser.add_argument("--steps", type=int, default=512)
    parser.add_argument("--entries", type=int, default=64)
    parser.add_argument("--lookups", type=int, default=100)
    parser.add_argument("--draws", type=int, choices=(1,2,4), default=2)
    parser.add_argument("--seed", type=int, default=20261225)
    parser.add_argument("--grouped-first", action="store_true")
    print(json.dumps(main(parser.parse_args()), sort_keys=True))

