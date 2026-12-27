"""Counterbalanced CPU diagnostics on disposable format-6 cuts. No release decisions."""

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

    with tempfile.TemporaryDirectory(dir=root) as folder, migration._read(root/"source") as source, \
            migration.CurrentArchive(root/"catalog", Path(folder)/"oracle", epoch=1) as target:
        stream = ordered(migration._tasks(source, target), source, target, target.worker.verifier.reader, 1, Progress())
        return _ordered(stream, GROWTH if count != REPEATED else ())


def _prepare(root, output, arm, settings, **kwargs):
    return store.prepare(root/"source", root/"catalog", output, layout=arm, **settings, **kwargs)


def _setup(root, settings, *, installed=False):
    from fixtures.catalog import fixture_catalog
    from fixtures.format6 import stopped

    inputs = {}
    for n in ((GROWTH[-1], REPEATED) if installed else (*GROWTH, REPEATED)):
        folder = root/str(n)
        folder.mkdir()
        options = dict(shared=n) if n == REPEATED else dict(length=40, additional=n-5)
        stopped(fixture_catalog(folder), folder, **options)
        expected, prefixes = _oracle(folder, n)
        if installed:
            from oeis_learn import migration

            control = migration.migrate(folder/"source", folder/"catalog", folder/"control")
            inputs[n] = dict(ordered=expected, expected=control["expected"], historical=control["historical"],
                             source=profile.format6_inventory(folder/"source")["source"], old=_space(folder/"source"))
            continue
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


def _checkpoint_bytes(destination, stage, head):
    """Count each resident file. Attribute pages only when dbstat is available."""
    from contextlib import closing
    import sqlite3

    work = destination / "recovery" / head["work"]
    with closing(sqlite3.connect(work.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        pages = None
        if db.execute("SELECT 1 FROM pragma_module_list WHERE name='dbstat'").fetchone():
            pages = dict(db.execute("""SELECT coalesce(s.tbl_name,d.name),sum(d.pgsize)
                FROM dbstat d LEFT JOIN sqlite_schema s ON s.name=d.name GROUP BY 1"""))
        objects = {k: [n, size] for k, n, size in db.execute(
            "SELECT kind,count(*),sum(length(payload)) FROM evidence_objects GROUP BY kind")}
    recovery = destination / "recovery"
    segments = [p.stat() for p in recovery.glob("*.parquet")]
    # First image has one commit and one set of shards. At the next cut
    # commits and shards include both generations. Keep the work file separate.
    blocks = dict(image=work.stat().st_blocks, segments=sum(s.st_blocks for s in segments),
                  commits=sum(p.stat().st_blocks for p in recovery.glob("*.commit")))
    return dict(objects=objects, installed=_space(destination), stage=_space(stage), rollback=_space(destination/"history"),
                recovery=_space(recovery), tables=pages, image=work.stat().st_size,
                segments=sum(s.st_size for s in segments), segment_count=len(segments),
                allocated={name: n*512 for name, n in blocks.items()})


def _installed(root, inputs, arm, n, seed, settings, *, mark=lambda phase: None):
    """Time the real stopped-state importer. Use the trained fixture only for an unsaved next step."""
    from contextlib import closing
    from fixtures.storage_replay import learner_proof
    from oeis_learn import migration, review, state
    from oeis_learn.run import Run

    old = root/str(n)
    catalog = old/"catalog"
    times = defaultdict(list)
    rng = Random(seed)
    indexes = [rng.randrange(1, n+1) for _ in range(50)]
    requests = [[rng.randrange(1, n+1) for _ in range(64)] for _ in range(8)]
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        stage, destination = Path(tmp)/"stage", Path(tmp)/"installed"
        args = old/"source", catalog, destination
        mark("preview")
        with _clock(times, "preview"):
            report = migration.migrate(*args, stage=stage, layout=arm, **settings)
        mark("install")
        with _clock(times, "install"):
            saved = migration.migrate(*args, report["digest"], stage=stage)
        if saved["reconciled"] != inputs[str(n)]["expected"] or report["historical"] != inputs[str(n)]["historical"]:
            raise ValueError("installed publication differs from the independent importer")
        mark("restore")
        with _clock(times, "restore"):
            session = migration.CurrentArchive(catalog, destination)
        with closing(session):
            reader = session.points.evidence
            first = _checkpoint_bytes(destination, stage, session.points.head)
            mark("reads")
            points, pages = hashlib.sha256(), hashlib.sha256()
            for ordinal in indexes:
                with _clock(times, "point"):
                    record, = reader.page([ordinal])
                points.update(encode(record))
            for request in requests:
                with _clock(times, "page"):
                    page = reader.page(request)
                pages.update(encode(page))
            with _clock(times, "export"):
                ordered, _ = _ordered(reader.records())
            if ordered != inputs[str(n)]["ordered"]:
                raise ValueError("changed installed ordered export")
            service = review.Service(session)
            with _clock(times, "review"):
                reviews = _ordered((key, service._input(key)) for key, *_ in review.sources(session.db, "both"))[0]
            # Sample the same ordered support in each arm. A donor resolves
            # selection lineage, a receipt needs only the active publication.
            keys = sorted(session.view.support)
            donors, receipts = hashlib.sha256(), hashlib.sha256()
            for _ in range(50):
                key = rng.choice(keys)
                with _clock(times, "receipt"):
                    receipt = session.publisher.verdict(session.view.support[key], supporting_only=True)
                receipts.update(encode(receipt))
                with _clock(times, "donor"):
                    parent = session.donor_parent(*key)
                donors.update(encode(parent))
            summary = session.saved["summary"]
            mark("save")
            with _clock(times, "save"):
                session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"])
            second = _checkpoint_bytes(destination, stage, session.points.head)
        mark("replay")
        with _clock(times, "replay"):
            replay = state.replay(catalog, destination, keys[0][0])
        if not replay or any(row["outcome"] != "pass" for row in replay):
            raise ValueError("installed executable replay differs from verified results")
        # No active workers in any timed interval. Check the actual optimizer,
        # selected examples and RNG at the same boundary before admitting work.
        with closing(Run(catalog, destination, "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
            last, = run.archive.db.execute("SELECT step FROM learning_state").fetchone()
            proof = learner_proof(run.learner, run.learning_rng, run.archive.view, last+1, last)
        work = dict(events=n, ordered=ordered, points=points.hexdigest(), pages=pages.hexdigest(),
                    requests=profile.fingerprint([indexes, requests]), reviews=reviews, learner=proof,
                    donors=donors.hexdigest(), receipts=receipts.hexdigest(), replay=profile.fingerprint(replay),
                    replayed=len(replay),
                    classification=report["historical"]["classification"], roots=report["expected"]["roots"])
        return dict(timing=times, work=work, first=first, second=second, max_rss_kib=process_peak_kib(),
                    revision=_native.build_revision())


def run(output, *, pairs, rows=128, shard_groups=2, installed=False):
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
        inputs = _setup(root, settings, installed=installed)
        scope = "CPU installed evidence diagnostic" if installed else "CPU evidence diagnostic only"
        plan = dict(scope=scope, pairs=pairs, seed=SEED, settings=settings,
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
                        if installed:
                            request["installed"] = True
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
        trial = _installed if args.pop("installed", False) else _trial
        print(json.dumps(trial(**args)))
