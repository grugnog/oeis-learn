"""Counterbalanced CPU diagnostics on disposable format-6 cuts. No training or release decisions."""

from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
from random import Random
import resource
import subprocess
import sys
import tempfile
import time

from oeis_learn import _native, evidence_store as store, evidence_snapshots as snapshots
from oeis_learn.tested import encode
from scripts import profile_storage as profile

ARMS = ("sqlite", "parquet")
GROWTH = (261, 271, 281, 291, 301)
REPEATED = 576
SEED = 10073


@contextmanager
def _clock(times, name):
    cpu = time.process_time_ns()
    wall = time.perf_counter_ns()
    yield
    elapsed = time.perf_counter_ns() - wall
    times[name].append([elapsed, time.process_time_ns()-cpu])


def _space(root):
    stats = [p.stat() for p in root.rglob("*") if p.is_file()]
    return dict(length=sum(s.st_size for s in stats), allocated=sum(512*s.st_blocks for s in stats))


def _ordered(records, cuts=()):
    result = hashlib.sha256()
    prefixes = []
    for i, record in enumerate(records, 1):
        result.update(encode(record))
        if i in cuts:
            prefixes.append(result.hexdigest())
    return result.hexdigest(), prefixes


def _aggregate(reader):
    return reader.db.execute("""SELECT generation, status, count(*), sum(matched), sum(prefix),
                              count(proposal), count(DISTINCT evaluation)
                              FROM evidence_occurrences GROUP BY 1,2 ORDER BY 1,2""").fetchall()


def probe(root, digest, seed, *, points=100, pages=8):
    """Time lookup through reconstruction. Compare answers outside request clocks."""
    times = defaultdict(list)
    rng = Random(seed)
    with store.Reader(root, digest) as reader:
        report = reader.report
        n = report["events"]
    indexes = [rng.randrange(1, n+1) for _ in range(points)]
    requests = [[rng.randrange(1, n+1) for _ in range(64)] for _ in range(pages)]
    cold = hashlib.sha256()
    for ordinal in indexes:
        with _clock(times, "point_cold"):
            with store.Reader(root, digest) as reader:
                record, = reader.page([ordinal])
        cold.update(encode(record))
    warm = hashlib.sha256()
    batch = hashlib.sha256()
    with store.Reader(root, digest) as reader:
        reader.page(indexes[:1])
        for ordinal in indexes:
            with _clock(times, "point_warm"):
                record, = reader.page([ordinal])
            warm.update(encode(record))
        for request in requests:
            with _clock(times, "page"):
                page = reader.page(request)
            batch.update(encode(page))
        for _ in range(points):
            with _clock(times, "aggregate"):
                totals = _aggregate(reader)
        with _clock(times, "replay"):
            ordered, _ = _ordered(reader.records())
    if cold.digest() != warm.digest():
        raise ValueError("cold and warm results disagree")
    files = report["files"]
    sizes = dict(_space(root), index=files[store.INDEX][0], seal=(root/store.SEAL).stat().st_size,
                 segments=sum(s for k, (s, _) in files.items() if k.endswith(".parquet")),
                 shards=report["shards"], groups=report["blocks"])
    work = dict(events=n, ordered=ordered, points=cold.hexdigest(), pages=batch.hexdigest(), totals=totals,
                requests=profile.fingerprint([indexes, requests]), classification=report["classification"])
    return dict(timing=times, work=work, files=sizes)


def match(first, second):
    if first["work"] != second["work"]:
        raise ValueError("evidence pilot work mismatch")


def _oracle(root, count):
    from oeis_learn import migration
    from oeis_learn.migration_checks import ordered
    from oeis_learn.migration_io import Progress

    with migration._read(root/"source") as source, migration.CurrentArchive(
            root/"catalog", root/"oracle", epoch=1) as target:
        stream = ordered(migration._tasks(source, target), source, target, target.worker.verifier.reader, 1, Progress())
        return _ordered(stream, GROWTH if count != REPEATED else ())


def _prepare(root, output, arm, settings, **kwargs):
    return store.prepare(root/"source", root/"catalog", output, layout=arm, **settings, **kwargs)


def _setup(root, settings):
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped

    inputs = {}
    for n in (*GROWTH, REPEATED):
        folder = root/str(n)
        folder.mkdir()
        options = dict(shared=n) if n == REPEATED else dict(length=40, additional=n-5)
        stopped(fixture_catalog(folder), folder, **options)
        expected, prefixes = _oracle(folder, n)
        if prefixes and prefixes[:-1] != [inputs[m]["ordered"] for m in GROWTH if m < n]:
            raise ValueError("growth cuts are not exact extensions")
        stages = {}
        for arm in ARMS:
            output = folder/arm
            observed = []
            report = _prepare(folder, output, arm, settings,
                              fault=lambda point: observed.append(dict(at=point, **_space(output))))
            with store.Reader(output, report["digest"]) as reader:
                if report["events"] != n or _ordered(reader.records())[0] != expected:
                    raise ValueError("ordered evidence differs from format-6 checker")
            stages[arm] = dict(digest=report["digest"], boundaries=observed)
        inputs[n] = dict(stages=stages, ordered=expected, source=profile.format6_inventory(folder/"source")["source"])
        print(f"Verified both writers against {n} source events", file=sys.stderr, flush=True)
    return inputs


def _child(request, env=None):
    return json.loads(subprocess.check_output([sys.executable, "-m", "scripts.evidence_pilot"],
                                               text=True, input=json.dumps(request), env=env))


def _restore(root, ordinal):
    times = defaultdict(list)
    with _clock(times, "restore"):
        with snapshots.restore(root) as (generation, reader):
            record, = reader.page([ordinal])
    return dict(timing=times, generation=generation, answer=profile.fingerprint(record))


def process_peak_kib(status=Path("/proc/self/status")):
    """Linux getrusage can retain the fixture builder's high-water mark across exec."""
    try:
        for line in status.read_text().splitlines():
            if line.startswith("VmHWM:"):
                _, count, unit = line.split()
                return int(count) if unit == "kB" else None
    except (OSError, ValueError):
        return None
    return None


def _trial(root, inputs, arm, n, seed, settings):
    times = defaultdict(list)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        output, saves = Path(tmp)/"copy", Path(tmp)/"saves"
        with _clock(times, "import"):
            seal = _prepare(root/str(n), output, arm, settings)
        result = probe(output, seal["digest"], seed)
        if result["work"]["ordered"] != inputs[str(n)]["ordered"]:
            raise ValueError("timed export differs from source")
        history = []
        # Five growing cuts for distinct assignments, identical sealed input
        # for the repetition control. Never reuse another arm's artifacts.
        for count in (GROWTH if n != REPEATED else (n,)*5):
            if count == n:
                path, digest = output, seal["digest"]
            else:
                path, digest = root/str(count)/arm, inputs[str(count)]["stages"][arm]["digest"]
            before = resource.getrusage(resource.RUSAGE_SELF).ru_oublock
            with _clock(times, "save"):
                saved = snapshots.save(path, saves, digest)
            written = resource.getrusage(resource.RUSAGE_SELF).ru_oublock - before
            history.append(dict(saved, events=count, output_blocks=written, **_space(saves)))
        restored = _child(dict(restore=str(saves), ordinal=seed % n + 1))
        with store.Reader(output, seal["digest"]) as reader:
            expected = profile.fingerprint(reader.page([seed % n + 1])[0])
        if restored["generation"] != 5 or restored["answer"] != expected:
            raise ValueError("independent restore failed")
        with snapshots.restore(saves) as (_, reader):
            if _ordered(reader.records())[0] != result["work"]["ordered"]:
                raise ValueError("restored export differs")
        queries = profile.check_evidence_queries(output, seal["digest"])
        result["work"]["queries"] = queries
        result["timing"].update(times, **restored["timing"])
        return dict(result, saves=history, max_rss_kib=process_peak_kib(),
                    revision=_native.build_revision())


def run(output, *, pairs, rows=128, shard_groups=2):
    """Keep complete observations. Never promote this diagnostic to a calibrated campaign."""
    if pairs < 2 or pairs % 2 or rows <= 0 or shard_groups <= 0:
        raise ValueError("expected positive group sizes and an even number of pairs")
    import pyarrow

    env = profile.live_env()
    env.pop("OEIS_PHASE_TIMING", None)
    output = output.absolute()
    output.mkdir(mode=0o700)
    settings = dict(rows=rows, shard_groups=shard_groups)
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        root = Path(tmp)
        inputs = _setup(root, settings)
        plan = dict(scope="CPU evidence diagnostic only", pairs=pairs, seed=SEED, settings=settings,
                    inputs=inputs, environment=profile.environment(root, env), pyarrow=pyarrow.__version__,
                    driver=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(), revision=_native.build_revision())
        (output/"design.json").write_bytes(encode(plan))
        with (output/"raw.jsonl").open("xb") as log:
            for n in (GROWTH[-1], REPEATED):
                for pair in range(pairs):
                    previous = None
                    for position in range(2):
                        arm = ARMS[(pair % 2) ^ position]
                        request = dict(root=str(root), inputs=inputs, arm=arm, n=n, seed=SEED+pair, settings=settings)
                        result = _child(request, env)
                        log.write(encode(dict(result, position=position, pair=pair, arm=arm,
                                              design=profile.fingerprint(plan))) + b"\n")
                        log.flush()
                        os.fsync(log.fileno())
                        if result["revision"] != plan["revision"]:
                            raise ValueError("changed pilot build")
                        if previous is not None:
                            match(previous, result)
                        previous = result
                        print(f"{n} events, pair {pair+1}/{pairs}, {arm} complete", file=sys.stderr, flush=True)
        for n, source in inputs.items():
            if profile.format6_inventory(root/str(n)/"source")["source"] != source["source"]:
                raise ValueError("changed pilot source")
    return dict(scope=plan["scope"], pairs_per_case=pairs, cases=2, matched=True)


if __name__ == "__main__":
    args = json.load(sys.stdin)
    if "restore" in args:
        print(json.dumps(_restore(Path(args["restore"]), args["ordinal"])))
    else:
        args["root"] = Path(args["root"])
        print(json.dumps(_trial(**args)))
