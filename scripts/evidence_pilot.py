"""Counterbalanced CPU diagnostics on disposable format-6 cuts. No release decisions."""

from collections import Counter, defaultdict
from contextlib import closing, contextmanager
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
from oeis_learn.migration_io import Progress
from oeis_learn.tested import encode
from scripts import profile_storage as profile
from scripts.profile_report import storage_cut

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
    cut = storage_cut({"work": root})
    if cut["symlinks"] or cut["vanished"]:
        raise ValueError("incomplete evidence inventory")
    return dict(length=cut["logical"], allocated=cut["allocated"])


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

    with tempfile.TemporaryDirectory(dir=root) as folder, migration._read(root/"source") as source, \
            migration.CurrentArchive(root/"catalog", Path(folder)/"oracle", epoch=1) as target:
        migration._predecessor(source, None, target.root, catalog=root/"catalog")
        stream = ordered(migration._tasks(source, target), source, target, target.worker.verifier.reader, 1, Progress())
        return _ordered(stream, GROWTH if count != REPEATED else ())


def streamed_control(root, count, *, show_progress=False, reserve_bytes=0):
    """Compute comparison pins on a disposable format-6 fixture. Never create a save."""
    from oeis_learn import compact, evidence, migration, migration_capacity, review
    from oeis_learn.migration_checks import ordered
    from oeis_learn.migration_io import AuditWriter

    class RankingWriter(AuditWriter):
        def add(self, fields, link):
            # The ordinary importer hashes the original fields, including
            # every checked index. Only its temporary SQL ranking projection
            # can omit the long array. Keep coverage and selection intact.
            data = json.loads(fields[8])
            data["qualification"].pop("checked_indices", None)
            super().add((*fields[:8], encode(data).decode(), fields[9]), link)

    digest = hashlib.sha256()

    def observed(records):
        for record in records:
            digest.update(encode(record))
            yield record

    progress = Progress(show_progress)
    with (tempfile.TemporaryDirectory(dir=root) as scratch, migration._read(root/"source") as source,
          migration.CurrentArchive(root/"catalog", Path(scratch)/"oracle", epoch=1) as target):
        migration._predecessor(source, None, target.root, catalog=root/"catalog")
        if source.publisher or source.db.execute("SELECT count(*) FROM clean_events").fetchone() != (count,):
            raise ValueError("wrong format or control event count")
        if show_progress or reserve_bytes:
            # The temporary ranking database can be larger than either installation.
            progress.root = target.root
            progress.guard = migration_capacity.Guard(dict(work=target.root, temp=Path(tempfile.gettempdir())),
                                                      reserve=reserve_bytes)
            progress.check("control")
            progress.begin("control", total_events=count)
        with compact.publication_transaction(target.db), evidence.binding_cache():
            migration.create_history(target.db, defer=True)
            writer = RankingWriter(target.db, append=True, progress=progress)
            records = ordered(migration._tasks(source, target), source, target, target.worker.verifier.reader,
                              1, progress)
            with closing(records):
                history = migration._write(observed(records), target.publisher, writer, progress, count)
            writer.flush()
            if history["events"] != count:
                raise ValueError("unreconciled control event count")
        report, _ = migration._prepare(source, target, target.root, None, workers=1, progress=progress,
                                       history=history)
        ranked, _ = _ordered(review.sources(target.db, "both"))
        return dict(ordered=digest.hexdigest(), expected=report["expected"], historical=report["historical"],
                    ranked=ranked)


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

            control = migration._convert(folder/"source", folder/"catalog", folder/"control")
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


def _recovery_copies(points, head):
    """Walk newest first. Shared references in older generations cost nothing twice."""
    copies, pins, seen = [], set(), set()
    for marker, row in reversed(points.history()):
        if not copies and any(row.get(k) != head.get(k) for k in ("generation", "work", "ranges", "evidence")):
            raise ValueError("changed inventory head")
        work = set(points.work_paths(row))
        assets = set(points.evidence_paths(row))
        learner = points.learner_path(row) if len(copies) < 2 else points.scoring_path(row)
        classes = dict(image=work, segments=assets, commits={marker}, learner={learner})
        amounts = Counter()
        shared = 0
        current = set()
        for name, paths in classes.items():
            for path in paths:
                if path.is_symlink() or not path.is_file():
                    raise ValueError("missing recovery dependency")
                info = path.stat()
                identity = info.st_dev, info.st_ino
                if identity in current or (len(copies) == 1 and identity in seen):
                    raise ValueError("duplicated charge or dependent recovery pair")
                current.add(identity)
                pins.add(path)
                size = info.st_blocks * 512
                amounts[name] += size
                if identity in seen:
                    shared += size
        seen.update(current)
        copies.append(dict(generation=row["generation"], slot=row.get("ranges", {}).get("slot"),
                           evidence_slot=row.get("evidence", {}).get("slot"),
                           discovery=amounts.total()-amounts["learner"], allocated=dict(amounts),
                           shared=shared, additional=amounts.total()-shared))
    return copies, pins


def _checkpoint_bytes(destination, stage, head):
    """Reconcile the decoded image, each independently readable copy and the entire cut."""
    from oeis_learn import checkpoint_pages, state

    points = state.RecoveryPoints(destination)
    with checkpoint_pages.pin(points.root):
        copies, pins = _recovery_copies(points, head) if "generation" in head else ([], set())
        with checkpoint_pages.readable(points.work_path(head), header=head.get("ranges")) as work:
            pages, indexes, objects, reusable = _image_pages(work)
            length = work.stat().st_size
            stored = copies[0]["allocated"]["image"] if copies else work.stat().st_blocks*512
        roots = {"state": destination}
        if stage is not None and (copies or stage.exists()):
            roots["stage"] = stage
        cut = storage_cut(roots, pins=pins)
        if cut["symlinks"] or cut["vanished"]:
            raise ValueError("incomplete installed inventory")

    def subtotal(*names):
        rows = [group for v in cut["volumes"].values() for k, group in v["categories"].items() if k in names]
        return dict(length=sum(v["logical"] for v in rows), allocated=sum(v["allocated"] for v in rows))

    staged = subtotal("stage")
    installed = dict(length=cut["logical"]-staged["length"], allocated=cut["allocated"]-staged["allocated"])
    recovery = subtotal("recovery", "segments", "commits", "ranges", "manifests", "replica-0", "replica-1")
    residual = recovery["allocated"]-sum(row["additional"] for row in copies)
    if residual < 0:
        raise ValueError("recovery inventory overlaps other files")
    segments = subtotal("segments")
    # Preserve the historical fields. These count ALL resident shards and
    # markers, so only the first cut can use their sum as a single image.
    blocks = dict(image=stored, segments=segments["allocated"], commits=subtotal("commits")["allocated"])
    return dict(objects=objects, installed=installed, stage=staged, rollback=subtotal("history", "rollback"),
                recovery=recovery, tables=pages, indexes=indexes, image=length, reusable=reusable,
                segments=segments["length"], segment_count=sum(
                    v["categories"].get("segments", {}).get("files", 0) for v in cut["volumes"].values()),
                allocated=blocks, copies=copies, discovery_bytes=copies[0]["discovery"] if copies else None,
                working=subtotal("discovery", "sidecars"), diagnostics=subtotal("attempt-samples"),
                unreferenced_recovery_bytes=residual if copies else None,
                volumes=cut["volumes"])


def _image_pages(work):
    import sqlite3

    with closing(sqlite3.connect(work.absolute().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
        pages = indexes = None
        if db.execute("SELECT 1 FROM pragma_module_list WHERE name='dbstat'").fetchone():
            pages, indexes = Counter(), {}
            for name, table, kind, size in db.execute("""SELECT d.name,coalesce(s.tbl_name,d.name),s.type,sum(d.pgsize)
                    FROM dbstat d LEFT JOIN sqlite_schema s ON s.name=d.name GROUP BY d.name"""):
                pages[table] += size
                if kind == "index":
                    indexes[name] = size  # Included in the owning table's total.
        objects = {}
        if db.execute("SELECT 1 FROM sqlite_schema WHERE name='evidence_objects'").fetchone():
            objects = {k: [n, size] for k, n, size in db.execute(
                "SELECT kind,count(*),sum(length(payload)) FROM evidence_objects GROUP BY kind")}
        reusable = db.execute("PRAGMA freelist_count").fetchone()[0] * db.execute("PRAGMA page_size").fetchone()[0]
    return pages, indexes, objects, reusable


class _ImportClock(Progress):
    """Record exclusive wall intervals, independent of the console heartbeat."""

    def __init__(self, enabled):
        super().__init__(enabled)
        self.seconds = Counter()
        self.commits = []
        self.current = "open"
        self.changed = time.monotonic()

    def begin(self, phase, **fields):
        now = time.monotonic()
        self.seconds[self.current] += now-self.changed
        self.changed, self.current = now, phase
        if phase == "preparing_evidence":
            self.previous = (fields["events"], now)
        super().begin(phase, **fields)

    def update(self, completed, total, **fields):
        if self.current == "preparing_evidence" and "last_committed_ordinal" in fields:
            before, start = self.previous
            now = time.monotonic()
            self.commits.append(dict(events=completed-before, seconds=now-start))
            self.previous = completed, now
        super().update(completed, total, **fields)

    def finish(self):
        self.seconds[self.current] += time.monotonic()-self.changed
        return self.seconds


def _installed(root, inputs, arm, n, seed, settings, *, mark=lambda phase: None, execute_program=True,
               show_progress=False, measure_phases=False, read_probe=None, space=None):
    """Use the trained fixture only for an unsaved next step. Execute known fixture programs only."""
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
            preview = _ImportClock(show_progress) if measure_phases else show_progress
            report = migration.migrate(*args, stage=stage, layout=arm, progress=preview,
                                       reserve_bytes=space.reserve if space else 0, **settings)
            if measure_phases:
                observation = dict(preview=preview.finish(), commits=preview.commits)
        mark("install")
        with _clock(times, "install"):
            install = _ImportClock(show_progress) if measure_phases else show_progress
            saved = migration.migrate(*args, report["digest"], stage=stage, progress=install,
                                      reserve_bytes=space.reserve if space else 0)
            if measure_phases:
                observation["install"] = install.finish()
        if saved["reconciled"] != inputs[str(n)]["expected"] or report["historical"] != inputs[str(n)]["historical"]:
            raise ValueError("installed publication differs from the independent importer")
        if space:
            space.checkpoint("sample restore", stage)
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
            if show_progress:
                mark("export")
            with _clock(times, "export"):
                ordered, _ = _ordered(reader.records())
            if ordered != inputs[str(n)]["ordered"]:
                raise ValueError("changed installed ordered export")
            with _clock(times, "aggregate"):
                totals = _aggregate(reader)
            service = review.Service(session)
            if show_progress:
                mark("review")
            with _clock(times, "review"):
                reviews = _ordered((key, service._input(key)) for key, *_ in review.sources(session.db, "both"))[0]
            if "ranked" in inputs[str(n)]:
                ranked, _ = _ordered(review.sources(session.db, "both"))
                if ranked != inputs[str(n)]["ranked"]:
                    raise ValueError("changed installed review order or eligibility")
            # Sample the same ordered support in each arm. A donor resolves
            # selection lineage, a receipt needs only the active publication.
            keys = sorted(session.view.support)
            donors, receipts = hashlib.sha256(), hashlib.sha256()
            for _ in range(50 if keys else 0):
                key = rng.choice(keys)
                with _clock(times, "receipt"):
                    receipt = session.publisher.verdict(session.view.support[key], supporting_only=True)
                receipts.update(encode(receipt))
                with _clock(times, "donor"):
                    parent = session.donor_parent(*key)
                donors.update(encode(parent))
            summary = session.saved["summary"]
            if space:
                space.checkpoint("sample next save", stage)
            mark("save")
            with _clock(times, "save"):
                session.publish(session.saved["bundle"], summary, lambda: summary["elapsed_seconds"])
            second = _checkpoint_bytes(destination, stage, session.points.head)
        if space:
            space.checkpoint("sample replay", stage)
        mark("replay")
        replay = []
        if execute_program:
            with _clock(times, "replay"):
                replay = state.replay(catalog, destination, keys[0][0])
            if not replay or any(row["outcome"] != "pass" for row in replay):
                raise ValueError("installed executable replay differs from verified results")
        else:
            # A real program may have an arbitrarily expensive verification
            # horizon. Check the entire saved stream on a new reader instead.
            with _clock(times, "restore_export"), closing(migration.CurrentArchive(catalog, destination)) as restored:
                if _ordered(restored.points.evidence.records())[0] != ordered:
                    raise ValueError("changed export after second checkpoint")
        # No active workers in any timed interval. Check the actual optimizer,
        # selected examples and RNG at the same boundary before admitting work.
        proof = None
        if keys:
            if space:
                space.checkpoint("sample learner", stage)
            with closing(Run(catalog, destination, "cpu", fast_workers=1, solver_workers=1, check_workers=1)) as run:
                last, = run.archive.db.execute("SELECT step FROM learning_state").fetchone()
                with _clock(times, "next_step_proof"):
                    proof = learner_proof(run.learner, run.learning_rng, run.archive.view, last+1, last)
        work = dict(events=n, ordered=ordered, points=points.hexdigest(), pages=pages.hexdigest(),
                    requests=profile.fingerprint([indexes, requests]), reviews=reviews, learner=proof,
                    donors=donors.hexdigest(), receipts=receipts.hexdigest(), replay=profile.fingerprint(replay),
                    replayed=len(replay), support_keys=len(keys), aggregate=profile.fingerprint(totals),
                    classification=report["historical"]["classification"], roots=report["expected"]["roots"])
        if "ranked" in inputs[str(n)]:
            work["ranked"] = ranked
        result = dict(timing=times, work=work, first=first, second=second, max_rss_kib=process_peak_kib(),
                      revision=_native.build_revision())
        if measure_phases:
            result["migration"] = observation
        if read_probe is not None:
            if space:
                space.checkpoint("sample scattered reads", stage)
            mark("scattered")
            with closing(migration.CurrentArchive(catalog, destination)) as restored:
                result["reads"], work["scattered"] = read_probe(restored, seed)
        return result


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
