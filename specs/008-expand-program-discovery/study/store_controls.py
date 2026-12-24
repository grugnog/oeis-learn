"""Equal-input CPU controls for execution ownership, learner sampling and checkpoint cost."""

from collections import Counter
from contextlib import closing
import gc
import hashlib
import json
from pathlib import Path
from random import Random
import sqlite3
import sys
import tempfile
import time

import torch

from oeis_learn import _native, attribution, evaluation, learning, retained
from oeis_learn.timing import CoordinatorTiming
from replay import Result, capture, run
from workloads import paired

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tests"))
from fixtures.catalog import fixture_catalog
from fixtures.evaluation import evaluate

SOURCE = "(program (return (add $index (param.get p0))))"
TREE = ("$index", "(add $index (param.get p0))", "(mul $index (param.get p0))",
        "(sub (param.get p0) $index)")
SEEDS = (8, 19, 31, 53)


def fit(index, program, assignment, entry="A000001"):
    return dict(run="control", cursor=index, entry=entry, solver="fast", model_version=3,
                policy="correctness", origin=attribution.origin("model"), rng_ref=f"seed/{index}",
                structure=program, assignment=assignment)


def inventory(size=24):
    rows = {}
    for k in range(size):
        family = k % 4
        f = lambda n: (n, n + 3, 3 * n, 3 - n)[family]
        start = k // 4
        rows[f"A{k+1:06}"] = [(n, f(n)) for n in range(start, start + 32 + k)]
    fits = [fit(i, f"(program (return {x}))", ["3"] if i else []) for i, x in enumerate(TREE)]
    return rows, fits


class Cycle(Random):
    """Balance across consecutive draws as well as within an individual draw."""
    def __init__(self, seed):
        super().__init__(seed)
        self.deck = []

    def sample(self, population, k):
        if not self.deck:
            self.deck = super().sample(population, len(population))
        assert len(self.deck) >= k
        result, self.deck = self.deck[:k], self.deck[k:]
        return result


def train(root, unit, arm):
    rows, inputs = inventory()
    catalog = fixture_catalog(root)(rows)
    torch.manual_seed(unit.seed)
    model = learning.Learner("cpu")
    draws = Cycle(unit.seed) if arm == "cycle" else Random(unit.seed)
    with evaluation.FittedReplay(catalog, root / "state", rules=[]) as session:
        session.enqueue(inputs)
        session.drain()
        snapshot = session.publisher.training()
        expected = dict(offers=sorted(rows), uses=48, steps=6)
        for _ in range(6):
            model.update(snapshot, draws, (8,))
        used = session.publisher.learning()
        mass, family = Counter(), Counter()
        for verdict, receipt in used["by_verdict"].items():
            weight = receipt["used"] * receipt["weight"]
            mass[receipt["entry"]] += weight
            family[(int(receipt["entry"][1:])-1) % 4] += weight
        held = []
        for i, proposal in enumerate(inputs):
            prompt = dict(entry=f"A{700000+i}", revision="fresh-offsets",
                          terms=[(str(n), str((n, n+3, 3*n, 3-n)[i])) for n in range(130, 150)])
            target = json.loads(_native.tokens(proposal["structure"]))
            held.extend(learning.related_log_probabilities(model, prompt, [target]))
        return Result(dict(entries=len(used["used"]), sampled=len(used["sampled"]),
                           mass=sum(mass.values()), peak=max(mass.values()) / sum(mass.values()),
                           family=list(sorted(family.items())), held_logp=sum(held)/len(held)),
                      dict(offers=used["offered"], uses=session.stats()["used"], steps=used["step"]), expected)


def ownership(root, unit, arm):
    rows, inputs = inventory(32)
    catalog = fixture_catalog(root)(rows)
    # The restricted control gets real origin scores and up to four additional
    # hits in prompt order. Ignore resource contention in its favor.
    order = inputs.copy()
    Random(unit.seed).shuffle(order)
    count = 0
    learned = set()
    times = []
    start = time.perf_counter()
    with evaluation.FittedReplay(catalog, root / "work", rules=[], slice_limit=64) as session:
        for offset, proposal in enumerate(order):
            if arm == "joint":
                session.enqueue([proposal])
                session.drain()
                count = session.stats()["guest_calls"]
                learned.update(session.publisher.training().entry_ids)
            else:
                package = _native.frozen_package(proposal["structure"], proposal["assignment"])
                if arm == "independent":
                    answer = evaluate(catalog, package, [proposal["entry"]])
                    checks = answer["checks"]
                    count += len(rows) * 20 + sum(c["executed"] for c in checks.values())
                    learned.update(k for k, c in checks.items() if c["eligible"])
                else:
                    from oeis_learn import matching
                    batch = matching.FittedBatch(session.index, session.snapshot, rules=[])
                    batch.register(**proposal)
                    group, = batch.start()
                    visible = group.advance(1024)
                    assert visible["complete"]
                    hits = visible["survivors"]
                    chosen = [e for e in hits if e != proposal["entry"]][:4]
                    if proposal["entry"] in hits:
                        chosen.append(proposal["entry"])
                    group.recipients = tuple(chosen)
                    checks = session.worker.verifier.start(group, escalating=True).advance(2048)
                    learned.update(k for k, c in checks["checks"].items() if c["eligible"])
                    count += json.loads(group.work.stats())["calls"]
            times.append(time.perf_counter() - start)
        required = len(rows) if arm != "four-extra" else 17
        return Result(dict(calls=count, completed=len(learned), elapsed_by_completion=times,
                           pending=session.ledger.pending(), arrivals=len(inputs)),
                      dict(current=len(learned)), dict(current=required))


def normalize(unit, arm):
    rng = Random(unit.seed)
    jobs = [(min(128, 4 + int(rng.expovariate(1/16))), rng.getrandbits(64)) for _ in range(1024)]
    sources = _native.draws(jobs)
    rows = []
    started = time.perf_counter()
    for start in range(0, len(sources), 64):
        chunk = sources[start:start+64]
        if arm == "batch":
            keys = _native.normalize_draws(chunk)
        else:
            keys = []
            for raw in chunk:
                try:
                    result = json.loads(_native.normalize(raw, ["compact", "commute"] +
                                                          ([] if "(loop " in raw else ["add-zero"])))
                    keys.append((result["structure"], result["raw_fast_path"]))
                except ValueError:
                    keys.append(None)
        rows.extend(zip(chunk, keys, strict=True))
    duration = time.perf_counter() - started
    return Result(dict(prep_s=duration, source_bytes=sum(map(len, sources))),
                  dict(proposals=len(rows), receipt=capture.digest([rows, jobs, rng.getstate()])),
                  dict(proposals=len(sources)))


def storage(root, unit, arm):
    """Change 1/32 of a small parent store. Verify all restored bytes."""
    baseline = arm == "inline"
    pools, native = {}, {}
    rng = Random(unit.seed)
    for n in range(4096):
        entry = f"A{n+1:06}"
        row = dict(structure=SOURCE, assignment=[str(n)], score=retained.perfect_score(20),
                   origin=attribution.origin("model"))
        if baseline:
            pools[entry] = row
        else:
            retained.remember(native, entry, row, row["score"], row["origin"])
    pause = time.perf_counter()
    gc.collect()
    gc_s = time.perf_counter() - pause
    payloads = (list((e, json.dumps(row)) for e, row in pools.items()) if baseline else
                [(e, pool.row(e)) for e, pool in native.items()])
    path = root / "parents"
    first = root / "first"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE parents(id TEXT PRIMARY KEY, value TEXT)")
        db.executemany("INSERT INTO parents VALUES(?,?)", payloads)
        db.commit()
        first.write_bytes(path.read_bytes())
        began = time.perf_counter()
        lock = 0.
        for n in rng.sample(range(len(payloads)), 128):
            before = time.perf_counter()
            if not db.in_transaction:
                db.execute("BEGIN IMMEDIATE")
            lock += time.perf_counter()-before
            db.execute("UPDATE parents SET value=value||' ' WHERE id=?", (payloads[n][0],))
            if arm == "each":
                db.commit()
        db.commit()
        update = time.perf_counter() - began
    before = time.perf_counter()
    with path.open("rb") as updated, first.open("rb") as original:
        pages = []
        while chunk := updated.read(4096):
            if arm != "delta" or chunk != original.read(4096):
                pages.append((updated.tell()-len(chunk), chunk))
    with (root / "next").open("wb") as f:
        for offset, block in pages:
            f.write(offset.to_bytes(8,"big") + block)
    size = (root / "next").stat().st_size
    saved = time.perf_counter()-before
    before = time.perf_counter()
    restored = bytearray(first.read_bytes()) if arm == "delta" else bytearray()
    with (root / "next").open("rb") as f:
        while header := f.read(8):
            offset = int.from_bytes(header,"big")
            restored[offset:offset+4096] = f.read(4096)
    recover = time.perf_counter()-before
    return Result(dict(gc_s=gc_s, save_s=saved, restore_s=recover, update_s=update, bytes=size,
                       transactions=128 if arm == "each" else 1, begin_s=lock, parent_bytes=path.stat().st_size),
                  dict(restored=restored == path.read_bytes()), dict(restored=True))


def lineage(root, unit, arm, total=1024):
    """Preserve exact origin and revocation data at one fixed rewrite overlap."""
    from oeis_learn import matching

    catalog = fixture_catalog(root)(inventory()[0])
    random = Random(unit.seed)
    with evaluation.FittedReplay(catalog, root / "selection") as session:
        fits = matching.FittedBatch(session.index, session.snapshot)
        for i in range(total):
            # Half the stream draws from a pool of eight recurring executables.
            slot = random.randrange(8) if i % 2 else i + 100
            fits.register(**fit(i, SOURCE, [str(slot)], entry=f"A{random.randint(1,24):06}"))
        rows = [proposal for group in fits.start() for proposal in group.proposals]
    expected = capture.digest(sorted(rows, key=lambda p: p["id"]))
    path = root / "origins"
    encode = evaluation.encode
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE proposals(id TEXT PRIMARY KEY, data BLOB, history BLOB);
            CREATE TABLE selections(id BLOB PRIMARY KEY, data BLOB) WITHOUT ROWID;
        """)
        started = time.perf_counter()
        for row in rows:
            key = None
            if arm == "intern":
                row = row.copy()
                history = encode(row.pop("rewrite"))
                key = hashlib.sha256(history).digest()
                db.execute("INSERT OR IGNORE INTO selections VALUES(?,?)", (key, history))
            db.execute("INSERT INTO proposals VALUES(?,?,?)",
                       (row["id"], evaluation.pack(row) if arm == "packed" else encode(row), key))
        db.commit()
        write_s = time.perf_counter() - started
        started = time.perf_counter()
        restored = []
        for raw, history in db.execute("""SELECT p.data,h.data FROM proposals p LEFT JOIN selections h
                                          ON p.history=h.id ORDER BY p.id"""):
            row = evaluation.unpack(raw) if arm == "packed" else json.loads(raw)
            if history:
                row["rewrite"] = json.loads(history)
            restored.append(row)
        read_s = time.perf_counter() - started
    return Result(dict(write_s=write_s, read_s=read_s, bytes=path.stat().st_size, origins=len(rows)),
                  dict(receipt=capture.digest(restored), count=len(rows)), dict(receipt=expected, count=total))


def execute(unit, arm):
    if unit.name == "normalize":
        return normalize(unit, arm)
    with tempfile.TemporaryDirectory() as tmp:
        return {"train": train, "ownership": ownership, "storage": storage, "lineage": lineage}[unit.name](Path(tmp), unit, arm)


def controls(seeds):
    for name, arms in [("train", ("entry", "cycle")), ("normalize", ("single", "batch")),
                       ("ownership", ("four-extra", "independent", "joint")),
                       ("storage", ("inline", "each", "native", "delta")),
                       ("lineage", ("json", "packed", "intern"))]:
        yield from paired([name], arms, seeds=seeds)


if __name__ == "__main__":
    torch.set_num_threads(1)
    if sys.argv[1:] == ["check"]:
        for unit in controls([8]):
            answers = {}
            for arm in unit.order:
                record = execute(unit, arm)
                assert record.expected.items() <= record.outcomes.items(), (unit, arm, record)
                answers[arm] = record.outcomes
            if unit.name == "normalize":
                assert answers["single"] == answers["batch"]
            print(unit.name, "checked", flush=True)
    else:
        pins = dict(code={p.name: capture.file_digest(p) for p in
                          [Path(__file__), Path(_native.__file__), Path(evaluation.__file__), Path(learning.__file__),
                           ROOT/"tests/fixtures/evaluation.py", ROOT/"tests/fixtures/catalog.py"]},
                    catalog=capture.digest(inventory()), panel=capture.digest([TREE,SEEDS]),
                    model="fresh CPU model per seed", guest=evaluation.address(_native.guest_bytes()),
                    split="visible, verified synthetic originals", features="release CPU")
        result = run(Path(sys.argv[1]), pins, dict(processes=1, cold=True), list(controls(SEEDS)), execute)
        print(json.dumps({k: result[k] for k in ("unsafe", "pending", "timing_pairs", "retry_timing")}))
