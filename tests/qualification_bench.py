"""Isolated CPU study driver. Supply private data on the command line."""
from collections import Counter
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import platform
import random
from resource import RUSAGE_SELF, getrusage
from statistics import median
from tempfile import TemporaryDirectory
import time
from zipfile import ZipFile

from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from fixtures.drivers import FittedReplay, drain_checks
from fixtures.qualification_cases import entries
from oeis_learn import matching, _native
from oeis_learn.evaluation import CurrentArchive


def system():
    cg = Path("/sys/fs/cgroup")
    def read(name):
        return name.read_text().strip() if name.is_file() else None
    stat = read(Path("/proc/stat"))
    return dict(cpu=platform.processor(), system=platform.platform(),
                cores=len(os.sched_getaffinity(0)), quota=read(cg/"cpu.max"),
                throttling=read(cg/"cpu.stat"), ram=read(cg/"memory.max"),
                rss_kb=getrusage(RUSAGE_SELF).ru_maxrss, load=os.getloadavg(),
                io=read(Path("/proc/self/io")), steal=stat.splitlines()[0].split()[8] if stat else None,
                cpu_ns=time.process_time_ns(), wall_ns=time.monotonic_ns())


def paired(rows):
    ratios = [math.log(b/a) for a, b in rows]
    rng = random.Random(511)
    resampled = sorted(math.exp(median(rng.choices(ratios, k=len(ratios)))) for _ in range(2000))
    return dict(ratio=math.exp(median(ratios)), ab=math.exp(median(ratios[::2])),
                ba=math.exp(median(ratios[1::2])), interval=[resampled[49],resampled[1950]])


def heldout(key):
    return int(sha256(("holdout/v1/"+key).encode()).hexdigest(), 16) % 5 == 0


def _emit(**values):
    print(json.dumps(values, sort_keys=True), flush=True)


def _screen(index, cases, ledger):
    results = []
    for family, binding, inputs in cases:
        start = time.perf_counter_ns()
        work = index.start(*binding, inputs, policy="study", probe=False)
        # Prime the identical execution owner outside the paired traversal
        # window. Recompute membership, never transplant one order's ranges.
        key = (family, tuple(binding[1]))
        if key in ledger:
            work.restore(ledger[key])
            start = time.perf_counter_ns()
        report = json.loads(work.advance(100000))
        duration = time.perf_counter_ns() - start
        calls = json.loads(work.stats())
        ledger[key] = work.snapshot(paged=True)
        proof = [report[k] for k in ("origins", "survivors", "unresolved", "excluded")]
        assert report["complete"] or report["unresolved"] or report["missing_origin_positions"]
        results.append(dict(heldout=heldout(family), ns=duration, calls=report["new_calls"],
                            fuel=calls["fuel_used"], hits=len(report["survivors"]),
                            proof=sha256(json.dumps(proof, sort_keys=True).encode()).hexdigest()))
    return results


def screening(panel, visible, previous, runs):
    orders = ["current", "sequential", "split", "collision", "hybrid", "origin"]
    cases = []
    with ZipFile(panel) as archive:
        candidates = json.loads(archive.read("direct/jobs.json"))
        unique = {r["execution"]: r for r in candidates if r.get("selected") and r["origins"]}
        hot = {"977e5a", "3c6c74", "9246b7", "a62c97", "14b7d8", "6d5d64"}
        names = random.Random(511).sample(sorted(unique), min(64,len(unique)))
        for key in sorted(set(names).union(k for k in unique if k[:6] in hot)):
            row = unique[key]
            source, assignment, settings = row["selected"]
            exe = json.loads(_native.frozen_package(source, assignment))
            assert exe["rules"] == settings
            cases.append((source, (source, assignment, json.dumps(exe)),
                          sorted({p[0] for p in row["origins"]})))
    for archive, old in ((visible, False), (previous, True)):
        with TemporaryDirectory() as tmp, ZipFile(archive) as data:
            tmp = Path(tmp)
            path = tmp / "visible"
            with path.open("wb") as stream:
                for name in data.namelist() if old else ["visible.jsonl"]:
                    stream.write(data.read(name))
            projection = matching._digest(path)
            if not old:
                assert json.loads(data.read("projection.json"))["visible"] == projection
            reference = None
            handles = {}
            for order in orders:
                before = time.monotonic_ns()
                out = tmp / order
                _native.build_ranges(str(path), str(out), order)
                elapsed = time.monotonic_ns()-before
                digest = matching._digest(out)
                out.replace(tmp / digest)
                handles[order] = dict(digest=digest,projection=projection)
                _emit(build=order, ns=elapsed, bytes=(tmp/digest).stat().st_size, old=old)
            ledger = {}
            with matching.open_ranges(tmp, handles["current"], indexed=True) as seed:
                valid = [c for c in cases if all(seed.prompt(e) for e in c[2])]
                cold = _screen(seed, valid, ledger)
                reference = [r["proof"] for r in cold]
                _emit(cold=cold, old=old)
            for run in range(runs):
                for order in orders if run%2==0 else reversed(orders):
                    before = time.monotonic_ns()
                    with matching.open_ranges(tmp, handles[order], indexed=True) as index:
                        mapped = time.monotonic_ns()-before
                        valid = [c for c in cases if all(index.prompt(e) for e in c[2])]
                        details = _screen(index, valid, ledger)
                        keys = [r["proof"] for r in details]
                        assert reference == keys, (run, order)
                        warm = _screen(index, valid, ledger)
                        assert [r["proof"] for r in warm] == reference
                        _emit(old=old, order=order, run=run, mapped=mapped, rows=details, warm=warm)


def publication(root, state, shared, regime, size):
    def bytes_used():
        return sum(p.stat().st_size for p in state.glob("current.sqlite*") if p.is_file())
    with CurrentArchive(root, state) as archive:
        archive.share_screens = shared
        archive.guard_rewrites = False
        def trace(begin, count):
            duration = time.monotonic_ns()
            results = []
            for n in range(begin, begin+count):
                form = {"hot":"$index", "empty":"(int 1)", "distinct":"(add $index (param.get p0))"}[regime]
                archive.enqueue([proposal(n, f"(program (return {form}))",
                                           [str(n)] if regime == "distinct" else [])])
                drain_checks(archive)
                for group, delta in archive.deliveries():
                    results.append((group[0]["cursor"],delta["origins"],delta["survivors"]))
            return time.monotonic_ns()-duration, results
        empty = bytes_used()
        first, _ = trace(1, 1)
        start = bytes_used()
        archive.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        prior = Counter(archive.stats())
        wall, steps = trace(2,size)
        peak = bytes_used()
        archive.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        final = bytes_used()
        counters = Counter(archive.stats())-prior
        effects = sorted(archive.db.execute("SELECT entry,evaluation,result FROM recipient_verdicts"))
        proof = sha256(json.dumps([effects,steps],sort_keys=True).encode()).hexdigest()
        begin = time.monotonic_ns()
        archive.publish({}, {}, lambda: 1)
        save = time.monotonic_ns()-begin
    begin = time.monotonic_ns()
    with CurrentArchive(root, state) as archive:
        restore = time.monotonic_ns()-begin
        assert not archive.ledger.pending()
    return dict(first=first, opening=empty, initial=start, peak=peak, final=final, ns=wall,
                save=save, restore=restore, digest=proof, counts={k:counters[k] for k in
                ("new_verdicts","checked","guest_calls","pairs","slices","screen_attachments","origin_jobs")})


def pressure(runs, size):
    """Hold dispatch fixed, vary only prepared-head reuse, then retire all work."""
    with TemporaryDirectory() as folder:
        root = fixture_catalog(Path(folder))({"A000001": [(n, n) for n in range(45)]})
        for aa in (True, False):
            times = []
            for pair in range(runs):
                work = {}
                for variant in ("AB" if pair % 2 == 0 else "BA"):
                    dest = Path(folder) / f"{aa}-{pair}-{variant}"
                    with FittedReplay(root, dest, max_pending=1) as live:
                        live.enqueue([proposal(1)])
                        waiting = [proposal(2, "(program (return (int 1)))")]
                        first = time.monotonic_ns()
                        assert not live.admit_ready(waiting)
                        blocked = time.monotonic_ns()
                        for _ in range(size):
                            if aa or variant == "A":
                                live._blocked_head = None
                            assert not live.admit_ready(waiting)
                        completed = time.monotonic_ns()
                        drain_checks(live)
                        assert not live.admit_ready(waiting)
                        list(live.deliveries())
                        release = time.monotonic_ns()
                        assert live.admit_ready(waiting) == 1
                        admitted = time.monotonic_ns()
                        drain_checks(live)
                        assert [p["cursor"] for rows, _ in live.deliveries() for p in rows] == [2]
                        assert not live.ledger.pending()
                        work[variant] = dict(first=blocked-first, poll=completed-blocked, wake=admitted-release,
                                             head=admitted-first, retries=live.stats()["pressure_events"])
                _emit(aa=aa, pair=pair, work=work)
                times.append([work[v]["poll"] for v in "AB"])
            _emit(aa=aa, paired=paired(times))


def release_cost(catalog, state, size, width):
    """Same claim order, worker replies and receipts, different outer transactions."""
    from qualification_replay import effects

    offers = [proposal(i + 1, "(program (return (add $index (param.get p0))))", [str(i)],
                       entry=f"A{i+1:06}") for i in range(size)]
    with FittedReplay(catalog, state, detailed=True) as live:
        live.guard_rewrites = False
        live.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        worker = 0
        clock = time.monotonic_ns
        cpu = time.thread_time_ns()
        begin = clock()
        assert live.admit_ready(offers) == size
        while live.ledger.pending():
            batch = []
            with live._batch("claim", batch):
                live._claim_into(batch, 4)
            assert batch
            replies = []
            for lease in batch:
                job = live.job(lease)
                start = clock()
                frames = live.worker.advance(lease)
                service = clock() - start
                worker += service
                replies.append((job, (frames, 0, service)))
            for pos in range(0, len(replies), width):
                live.complete_batch(replies[pos:pos+width])
        seen = [(p["cursor"], d["origins"], d["survivors"]) for group, d in live.deliveries() for p in group]
        elapsed = clock() - begin
        cpu = time.thread_time_ns() - cpu
        assert sorted(x[0] for x in seen) == list(range(1, size+1))
        assert not live.feedback_ready()
        verdicts = effects(live)
        assert len(verdicts) == size
        digest = sha256(json.dumps([seen, verdicts], sort_keys=True).encode()).hexdigest()
        return dict(ns=elapsed, thread_ns=cpu, worker_ns=worker, digest=digest,
                    wal=(state / "current.sqlite-wal").stat().st_size, sql=dict(live.sql_profile))


def batch_release(runs, size):
    with TemporaryDirectory() as folder:
        catalog = fixture_catalog(Path(folder))({
            f"A{i+1:06}": [(n, n+i) for n in range(48)] for i in range(size)
        })
        for aa in (True, False):
            times = []
            for pair in range(runs):
                work = {}
                for variant in ("AB" if pair % 2 == 0 else "BA"):
                    with TemporaryDirectory(dir=folder) as state:
                        width = 1 if aa or variant == "A" else 4
                        work[variant] = release_cost(catalog, Path(state), size, width)
                assert work["A"]["digest"] == work["B"]["digest"]
                _emit(aa=aa, pair=pair, work=work)
                times.append([work[v]["ns"] for v in "AB"])
            if runs > 1:
                _emit(aa=aa, paired=paired(times))


def compare(runs, size):
    with TemporaryDirectory() as folder:
        root = fixture_catalog(Path(folder))(entries())
        for scenario in ("hot","empty","distinct"):
            for aa in (True, False):
                times = []
                for pair in range(runs):
                    work = {}
                    for variant in ("AB" if pair%2 == 0 else "BA"):
                        with TemporaryDirectory(dir=folder) as state:
                            work[variant] = publication(root, Path(state), not aa and variant=="B", scenario, size)
                    assert work["A"]["digest"] == work["B"]["digest"]
                    _emit(scenario=scenario, aa=aa, pair=pair, work=work)
                    times.append([work[v]["ns"] for v in "AB"])
                if runs >= 2:
                    _emit(scenario=scenario, aa=aa, paired=paired(times))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("kind", choices=("screen", "publish", "pressure", "release"))
    parser.add_argument("--panel")
    parser.add_argument("--visible")
    parser.add_argument("--previous")
    parser.add_argument("--runs", type=int, default=6)
    parser.add_argument("--size", type=int, default=24)
    args = parser.parse_args()
    _emit(opening=system())
    if args.kind == "screen":
        screening(args.panel,args.visible,args.previous,args.runs)
    elif args.kind == "release":
        batch_release(args.runs, args.size)
    elif args.kind == "pressure":
        pressure(args.runs, args.size)
    else:
        compare(args.runs,args.size)
    _emit(closing=system())
