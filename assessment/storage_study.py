"""Studies 3 and 6. Measure disposable requalifications and cache layouts."""

import hashlib
import json
import math
import os
import resource
import sqlite3
import statistics
import tempfile
import time
from collections import Counter
from contextlib import ExitStack, closing, contextmanager
from pathlib import Path

from oeis_learn.rebuild_inventory import Progress, allocated


def account(roots):
    return dict(allocated(roots))


def budgets(rows, originals, arrival, backlog, continuation, rollback, *, maintenance=()):
    """Choose on the main panel, then widen bounds with the same held-out arm."""
    size = max(r["size"] for r in rows if r["size"] <= 1000)
    groups = {}
    for row in rows:
        if row["size"] == size and row["arm"] in ("selective", "exhaustive"):
            groups.setdefault((row["arm"], row["workers"]), []).append(row)

    def price(key):
        runs = groups[key]
        seconds = max(r["seconds"] for r in runs)
        return seconds > 600, max(r["peak_bytes"] for r in runs), seconds, key

    arm, workers = min(groups, key=price)
    chosen = groups[arm, workers]
    missed, _, _, _ = price((arm, workers))
    held = [r for r in rows if r["size"] > size and (r["arm"], r["workers"]) == (arm, workers)]
    measured = chosen + held
    rate = min(r["size"] / r["seconds"] for r in measured)
    def scale(row):
        return max(1, originals / row.get("size", size))
    space = max(r["peak_bytes"] * scale(r) for r in measured)
    if maintenance:
        space = max(space, max(r["peak"] * scale(r) for r in maintenance))
        continuation = max([r["clone"] for r in maintenance] + [continuation or 0])
        rollback = max([r["rollback"] for r in maintenance] + [rollback or 0])
    pause = None
    if None not in (backlog, continuation, rollback):
        fixed = max([sum(r["stages"].get(k, 0) for k in ("sealing", "verifying", "promoting"))
                     * scale(r) + continuation for r in measured] +
                    [r["pause"] * scale(r) for r in maintenance])
        pause = math.ceil(1.25 * (backlog / rate + fixed + rollback))
    supported = bool(held and not missed and maintenance and arrival is not None and rate > arrival and pause)
    return dict(arm=arm, workers=workers, service_floor=rate, arrival_ceiling=arrival, originals=originals,
                can_catch_up=None if arrival is None else rate > arrival,
                held_out_checked=bool(held), projection="bounded" if supported else "open",
                turnaround_met=not missed,
                bulk_seconds=math.ceil(1.25 * originals / rate), disk_bytes=math.ceil(1.25 * space),
                pause_seconds=pause, backlog=backlog, safety_factor=1.25,
                continuation_seconds=continuation, rollback_seconds=rollback)


def fixture(catalog, state, size, *, held_out=False, seed=37):
    """Real authenticated indexed reads and executions over artificial sequences."""
    from oeis_learn import _native
    from oeis_learn.rewrite import review
    from oeis_learn.run import Run

    if not catalog.exists():
        catalog.mkdir()
        (catalog / "snapshot.json").write_text(json.dumps({"commit": "study-3-fixture-v1"}))
        with closing(sqlite3.connect(catalog / "inventory.sqlite")) as db, db:
            db.executescript("""
                CREATE TABLE entries(aid TEXT PRIMARY KEY,entry_oid,metadata,main_terms,error);
                CREATE TABLE processed(aid TEXT PRIMARY KEY,signature,result);
            """)
            for entry, length in (("A000001", 24), ("A000002", 128)):
                raw = "".join(f"{i} {i}\n" for i in range(length)).encode()
                oid = hashlib.sha256(raw).hexdigest()
                (catalog / oid).write_bytes(raw)
                projection = b"".join(raw.splitlines(True)[:120])
                terms = list(map(str, range(min(120, length))))
                data = dict(aid=entry, status="PROCESSED", indices=terms, values=terms, available_terms=length,
                    projections={"terms": {"sha256": "sha256:" + hashlib.sha256(projection).hexdigest()}},
                    bfile={"storage": "git", "oid": oid}, raw_path=oid, reasons=["table"])
                db.execute("INSERT INTO entries VALUES(?,?,?,?,NULL)", (entry, "blob", '{"offset":0}', "[]"))
                db.execute("INSERT INTO processed VALUES(?,?,?)", (entry, "", json.dumps(data)))
    with closing(Run(catalog, state, "cpu", seed=seed)) as run:
        prompts = run.page()
        cache = {}
        for i in range(size):
            prompt = prompts[int(i % 10 == 9)]
            n = i % 5
            expr = ["$index", "(add $index (int 0))", "(mul (int 1) $index)",
                    "(select (lt $index (param.get p0)) $index (int 0))", "(add $index (int 0))"][n]
            if held_out:
                expr = f"(sub {expr} (int 0))"
            source = f"(program (return {expr}))"
            binding = [str(200 + i)] if n == 3 else []
            key = prompt["entry"], n, tuple(binding)
            if key not in cache:
                package = json.loads(_native.frozen_package(source, binding))
                if n == 4:
                    package["rules"]["fuel"] = 1
                cache[key] = review(run.reader, prompt, source, binding, package, _native.guest_bytes(), rules=[])
            run.verified(dict(cache[key], attempt={"cursor": i + 1, "stage": "admit"}))
        run.save()


def logical(journal):
    """Cache provenance and diagnostic timing are outside logical equality."""
    digest = hashlib.sha256()
    strata = Counter()
    structures = set()
    with closing(sqlite3.connect(journal.as_uri() + "?mode=ro", uri=True)) as db:
        for identity, decision, link, raw in db.execute("SELECT id,decision,representative,data FROM inputs ORDER BY id"):
            evidence = json.loads(raw)["evidence"]
            rewrite = evidence["rewrite"]
            structures.add(hashlib.sha256(rewrite["original"]["structure"].encode()).hexdigest())
            rewrite["coverage"].pop("mode", None)
            strata[rewrite["disposition"]] += 1
            digest.update(json.dumps([identity, decision, link, evidence], sort_keys=True).encode())
    return digest.hexdigest(), dict(strata), structures


def trial(base, catalog, source, size, workers, arm, batch, seed=None):
    from oeis_learn.rebuild import rebuild
    from oeis_learn.state import saved_status

    class Pause(Exception):
        pass

    target = base / "candidate"
    history = base / "cold"
    work = base / ".candidate.requalify"
    monitor = Progress()
    rollback = allocated([source, source.with_name(source.name + ".history")])
    initial = saved_status(source)
    def interrupt(count):
        if count >= size // 2:
            raise Pause

    def run(callback):
        return rebuild(catalog, source, destination=target, history=history, clean=True, workers=workers,
                       selective=arm not in ("exhaustive", "shared"), share_execution=arm == "shared",
                       tested_seed=seed, progress=monitor, batch_size=batch, after_batch=callback)

    start = time.monotonic()
    if arm == "resumed":
        try:
            run(interrupt)
        except Pause:
            if target.exists():
                raise ValueError("interrupted trial published incomplete destination")
        else:
            raise ValueError("trial did not interrupt")
    report = run(None)
    elapsed = time.monotonic() - start
    if not report["published"] or report["unresolved"] or report["original_rows"] != size:
        raise ValueError(f"wrong or incomplete panel of {size} originals")
    digest, strata, structures = logical(work / "journal.sqlite")
    if saved_status(source)["checkpoint_digest"] != initial["checkpoint_digest"]:
        raise ValueError("panel moved during trial")
    rollback_start = time.monotonic()
    with closing(sqlite3.connect((source / "archive.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
        from oeis_learn.archive_reader import publication
        if publication(db, initial["save_generation"])[0]["checkpoint_digest"] != initial["checkpoint_digest"]:
            raise ValueError("rollback unavailable")
    rollback_probe = time.monotonic() - rollback_start
    peak = Counter(report["peak_extra_bytes"])
    return dict(size=size, arm=arm, workers=workers, batch=batch, structures=structures, seconds=elapsed, strata=strata,
                stages=report["stage_seconds"], evaluator_seconds=report["evaluator_seconds"],
                cache=report["cache"], source=initial["checkpoint_digest"], logical_digest=digest,
                extra_by_device=dict(peak), retained_by_device=dict(rollback), peak_bytes=sum(peak.values()),
                with_rollback_by_device=dict(peak + rollback), rollback_probe_seconds=rollback_probe,
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)


def run_study(args):
    import shutil
    from oeis_learn.assessment import build_identity
    from oeis_learn.clean_state import write_json

    cores = sorted(os.sched_getaffinity(0))[:4]
    if len(cores) != 4:
        raise ValueError("study 3 requires four available CPU cores")
    os.sched_setaffinity(0, cores)
    root = args.study.resolve()
    root.mkdir(parents=True, exist_ok=False)
    panels = {}
    for raw in args.panel:
        size, path = raw.split("=", 1)
        panels[int(size)] = Path(path).resolve(strict=True)
    if args.fixture == bool(panels) or (panels and not args.catalog):
        raise ValueError("use --fixture or --catalog and --panel N=state for each size")
    if any(os.getenv(name) for name in ("OEIS_HISTORY_DIR", "OEIS_CONVERSION_HISTORY", "OEIS_TESTED_SEED")):
        raise ValueError("run with private histories and caches, without live path overrides")
    if min([args.repeats, *args.sizes, *args.workers]) <= 0:
        raise ValueError("invalid study sizes")
    result = dict(question=3, fixture=args.fixture, cores=cores, sizes=args.sizes, workers=args.workers,
                  repeats=args.repeats, evaluator=build_identity(), setup_seconds={}, trials=[],
                  limits=["native round trips overlap evaluator stages", "allocated peaks sampled at stages, commits and during SQLite operations",
                          "fixture rates cannot authorize a live switch"] if args.fixture else
                         ["native round trips overlap evaluator stages", "allocated peaks sampled at stages, commits and during SQLite operations"])
    trials = result["trials"]
    with tempfile.TemporaryDirectory(dir=root) as temp:
        work = Path(temp)
        catalog = work / "catalog" if args.fixture else args.catalog.resolve(strict=True)
        for size in args.sizes:
            start = time.monotonic()
            if args.fixture:
                panels[size] = work / f"source-{size}"
                fixture(catalog, panels[size], size, held_out=size > 1000)
            result["setup_seconds"][size] = time.monotonic() - start
        baseline = {}
        main_structures = set()
        if not any(n <= 1000 for n in args.sizes):
            raise ValueError("supply a primary panel of at most 1000 originals")
        for size in sorted(args.sizes):
            selected = budgets(trials, size, None, None, None, None) if size > 1000 else None
            for repeat in range(args.repeats):
                for workers in args.workers:
                    if selected and workers != selected["workers"]:
                        continue
                    arms = ["exhaustive", "selective", "resumed"]
                    if repeat % 2:
                        arms.reverse()
                    controls = workers == max(args.workers) and size == 1000
                    if controls:
                        arms.extend(("small_batch", "shared", "prior"))
                    with tempfile.TemporaryDirectory(dir=work) as trial_root:
                        seed = Path(trial_root) / "seed.sqlite"
                        for arm in arms:
                            with tempfile.TemporaryDirectory(dir=trial_root) as private:
                                base = Path(private)
                                batch = 8 if arm == "small_batch" else args.batch
                                row = trial(base, catalog, panels[size], size, workers, arm, batch,
                                            seed if arm == "prior" else None)
                                if controls and arm == "selective":
                                    shutil.copyfile(base / ".candidate.requalify" / "tested.sqlite", seed)
                                structures = row.pop("structures")
                                if size <= 1000:
                                    main_structures.update(structures)
                                elif main_structures & structures:
                                    raise ValueError("held-out panel repeats a primary original structure")
                                row.update(repeat=repeat, order=arms.index(arm))
                                trials.append(row)
                                print(json.dumps({k: row[k] for k in ("repeat","size","workers","arm","seconds","peak_bytes")}), flush=True)
                                write_json(root / "result.json", result)
                                identity = row["source"], row["logical_digest"]
                                if baseline.setdefault(size, identity) != identity:
                                    raise ValueError(f"logical selection changed in {size}/{workers}/{arm}")
    main = [r for r in trials if r["size"] <= 1000]
    result["budgets"] = budgets(trials, args.originals or max(r["size"] for r in main),
                                args.arrival, args.backlog, args.continuation, args.rollback)
    result["medians"] = {}
    for row in trials:
        key = row["size"], row["workers"], row["arm"]
        samples = [r["seconds"] for r in trials if (r["size"], r["workers"], r["arm"]) == key]
        result["medians"]["/".join(map(str, key))] = dict(seconds=statistics.median(samples),
                                                           minimum=min(samples), maximum=max(samples))
    choice = result["budgets"]
    reference = [r["seconds"] for r in trials if r["size"] == 1000 and
                 (r["arm"], r["workers"]) == (choice["arm"], choice["workers"])]
    result["scope"] = "artificial indexed CPU panel" if args.fixture else "supplied stopped panels"
    result.update(complete_round_under_600_seconds=max(reference) <= 600 if reference else None,
                  decision="open" if args.fixture or not reference or not choice["held_out_checked"] else "measured",
                  differences=0)
    write_json(root / "result.json", result)
    print(json.dumps(result["budgets"]))


def arrivals(saved):
    """Use completed qualification events including failures, never solves/hour."""
    saved = sorted(saved, key=lambda row: row["save_generation"])
    def count(row):
        return sum(row["qualification_stop_reasons"].values())
    rates = []
    for a, b in zip(saved, saved[1:]):
        seconds = b["elapsed_seconds"] - a["elapsed_seconds"]
        delta = count(b) - count(a)
        if (a["run_id"] != b["run_id"] or b["save_generation"] != a["save_generation"] + 1
                or seconds <= 0 or delta < 0):
            raise ValueError("incompatible arrival window")
        rates.append(delta / seconds)
    if not rates:
        raise ValueError("arrival estimates require at least two saved generations")
    return dict(run_id=saved[-1]["run_id"], generation=saved[-1]["save_generation"],
                originals=count(saved[-1]), intervals=len(rates), minimum=min(rates),
                maximum=max(rates), median=statistics.median(rates))


def inventory(state, histories, pin, *, scratch=()):
    """Count immutable roots first, including tested caches covered by seals."""
    tests = [p for p in state.iterdir() if p.name.startswith(("tested.sqlite", "tested-v2.sqlite"))]
    retained = []
    for root in histories:
        if (root / "snapshot.json").exists():
            retained.append(root)
            continue
        for path in root.iterdir():
            (tests if path.name.startswith(("tested.sqlite", "tested-v2.sqlite")) else retained).append(path)
    groups = dict(history=retained, tests=tests, active=[state], scratch=list(scratch))
    roots, totals, sizes, volumes = [], {}, {}, {}
    for name, paths in groups.items():
        for path in paths:
            stat = path.stat()
            device = str(stat.st_dev)
            if device not in volumes:
                fs = os.statvfs(path)
                volumes[device] = dict(free=fs.f_bfree * fs.f_frsize, available=fs.f_bavail * fs.f_frsize)
        roots.extend(paths)
        current = account(roots)
        sizes[name] = sum(current.values()) - sum(totals.values())
        totals = current
    for dev, info in volumes.items():
        info["allocated"] = totals.get(dev, 0)
    return dict(pin=pin, bytes=sizes, volumes=volumes,
                extents="hard links counted once, shared physical extents uncertain")


def growth(before, after):
    a, b = before["pin"], after["pin"]
    submissions, audits = b["proposals"] - a["proposals"], b["audits"] - a["audits"]
    if (any(a[k] != b[k] for k in ("run_id", "catalog_revision"))
            or b["generation"] <= a["generation"] or min(submissions, audits) < 0
            or before["volumes"].keys() != after["volumes"].keys()):
        raise ValueError("unmatched storage interval")
    result = dict(proposals=submissions, audits=audits, volumes={})
    for group, size in before["bytes"].items():
        delta = after["bytes"][group] - size
        result[group] = dict(delta=delta, per_million=delta * 1e6 / submissions if submissions else None,
                             per_audit=delta / audits if audits else None)
    for dev, start in before["volumes"].items():
        end = after["volumes"][dev]
        delta = end["allocated"] - start["allocated"]
        used = start["free"] - end["free"]
        result["volumes"][dev] = dict(allocated_delta=delta, used_delta=used,
                                     unexplained=used-delta, interference_possible=used != delta)
    return result


def saved_inventory(state, histories, **kwargs):
    from oeis_learn.archive_reader import latest, publication
    from oeis_learn.state import source_snapshot

    with source_snapshot(state) as db:
        generation, _ = latest(db)
        pin, summary, _ = publication(db, generation)
        pin["proposals"] = sum(v["submitted"] for v in summary["proposal_sources"].values())
        pin["audits"], = db.execute("SELECT count(*) FROM clean_events WHERE generation<=?", (generation,)).fetchone()
    return inventory(state, histories, pin, **kwargs)


def measure_interval(catalog, state, histories, proposals):
    """Advance a disposable copy through a fixed stream, draining all replies."""
    from oeis_learn.run import Run

    before = saved_inventory(state, histories)
    with closing(Run(catalog, state, "cpu")) as run:
        prompts = run.page()
        if not prompts:
            raise ValueError("no prompts for storage interval")
        for i in range(proposals):
            expr = "$index"
            for bit in bin(i + 1)[2:]:
                expr = f"(add {expr} (int 0))" if bit == "0" else f"(mul {expr} (int 1))"
            run.submit(prompts[i % len(prompts)], f"(program (return {expr}))")
            if i % 32 == 31:
                run.drain()
        run.drain()
        run.save()
    after = saved_inventory(state, histories)
    return dict(before=before, after=after, growth=growth(before, after))


def cache_workload(path, layout, probes, catalog, state, sample):
    """A fixed read panel alongside an actual update and an indexed listing."""
    import zlib
    from concurrent.futures import ThreadPoolExecutor
    from operator import itemgetter
    from oeis_learn.archive_reader import open_reader
    from oeis_learn.listing import matching_groups, sequence_rows
    from oeis_learn.run import Run
    from oeis_learn.state import replay
    from oeis_learn.tested import layout_checksum

    def reads():
        start = time.monotonic()
        if layout == "parquet":
            import duckdb
            db = duckdb.connect(config={"threads": 1})
            db.read_parquet(str(path)).create_view("completed")
        else:
            db = sqlite3.connect(path)
        with closing(db):
            opened = time.monotonic()
            digest = hashlib.sha256()
            cursor = db.execute("SELECT * FROM completed ORDER BY fingerprint,identity")
            while rows := cursor.fetchmany(64):
                for fp, key, data in rows:
                    if layout == "compressed":
                        data = zlib.decompress(data)
                    digest.update(layout_checksum(fp, key, data))
            scan = time.monotonic()
            query = "SELECT value FROM completed WHERE fingerprint=? AND identity=?"
            hits = 0
            for fp, key, value in probes:
                row = db.execute(query, (fp, key)).fetchone()
                if row:
                    hits += 1
                    if (zlib.decompress(row[0]) if layout == "compressed" else row[0]) != value:
                        raise ValueError("wrong exact cache hit")
            point = time.monotonic()
            for fp, key, _ in probes:
                if db.execute(query, (fp, key + b"!")).fetchone():
                    raise ValueError("false cache hit")
            return dict(open_s=opened-start, scan_s=scan-opened, point_s=point-scan,
                        miss_s=time.monotonic()-point, hits=hits, probes=len(probes), scan=digest.hexdigest())

    def listing(generation):
        with closing(open_reader(state, immutable=True)) as db:
            groups = matching_groups(db, generation, "qualified", None, [], itemgetter(0))
            return list(sequence_rows(groups, generation))

    start = time.monotonic()
    with closing(Run(catalog, state, "cpu", inspect_only=True)) as run:
        ready = time.monotonic()
        with ThreadPoolExecutor(2) as pool:
            pending = pool.submit(reads)
            listed = pool.submit(listing, run.archive.generation)
            run.update_learner(2)
            result = pending.result()
            entries = listed.result()
        done = time.monotonic()
        # Replay retains every audit of an ID. Avoid picking a very frequent
        # first entry when a small, equally valid training example is available.
        with closing(open_reader(state, immutable=True)) as db:
            probe = next((entry for entry in sorted(run.archive.entry_ids) if not db.execute(
                "SELECT 1 FROM clean_events WHERE entry=? LIMIT 1 OFFSET 32", (entry,)
            ).fetchone()), run.archive.entry_ids[0])
        replayed = list(replay(catalog, state, probe))
        if not any(row["outcome"] == "pass" for row in replayed) or any(row.get("replay_changed") for row in replayed):
            raise ValueError("storage trial failed replay")
        sample()
        return dict(result, replay_entry=probe, recovery_s=ready-start, concurrent_s=done-ready, replay_s=time.monotonic()-done,
                    evidence=hashlib.sha256(json.dumps([entries, replayed], sort_keys=True).encode()).hexdigest())


def export_cache(source, path, sample):
    import duckdb
    start = time.monotonic()
    with closing(duckdb.connect(str(path.with_suffix(".duckdb")), config={"threads": 1})) as out:
        out.execute("CREATE TABLE cache(fingerprint BLOB, identity BLOB, value BLOB)")
        cursor = source.execute("SELECT * FROM completed ORDER BY fingerprint,identity")
        while batch := cursor.fetchmany(128):
            out.executemany("INSERT INTO cache VALUES(?,?,?)", batch)
            sample()
        out.table("cache").write_parquet(str(path))
        sample()
    return dict(layout="parquet", migration_s=time.monotonic()-start, retained=source.execute(
        "SELECT count(*) FROM completed").fetchone()[0])


@contextmanager
def read_cache(path, scratch):
    """Use committed frames without touching the source shared-memory index."""
    import shutil

    wal = Path(str(path) + "-wal")
    if Path(str(path) + "-journal").exists():
        raise ValueError("tested cache has a rollback journal")
    if wal.exists() and wal.stat().st_size:
        with tempfile.TemporaryDirectory(dir=scratch) as directory:
            private = Path(directory) / path.name
            for item in (path, wal):
                shutil.copyfile(item, private.parent / item.name)
            with closing(sqlite3.connect(private)) as db:
                yield db
    else:
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            yield db


@contextmanager
def closed_archive(state):
    from oeis_learn.clean_state import lock
    with lock(state / "writer.lock", shared=True):
        for suffix in ("-wal", "-journal"):
            path = state / ("archive.sqlite" + suffix)
            if path.exists() and path.stat().st_size:
                raise ValueError("use a checkpointed archive")
        previous = os.environ.get("OEIS_IMMUTABLE_SOURCE")
        os.environ["OEIS_IMMUTABLE_SOURCE"] = str(state)
        try:
            yield
        finally:
            if previous is None:
                os.environ.pop("OEIS_IMMUTABLE_SOURCE", None)
            else:
                os.environ["OEIS_IMMUTABLE_SOURCE"] = previous


def sample_cache(source, sample, limit):
    """Take a deterministic, bounded slice without counting or sorting the whole cache."""
    count = legacy = 0
    truncated = False
    sample.execute("""CREATE TABLE completed(fingerprint BLOB, identity BLOB, value BLOB,
                      PRIMARY KEY(fingerprint,identity)) WITHOUT ROWID""")
    cursor = source.execute("SELECT * FROM completed ORDER BY fingerprint,identity LIMIT ?", (limit+1,))
    with sample:
        for fp, key, value in cursor:
            if count == limit:
                truncated = True
                break
            sample.execute("INSERT INTO completed VALUES(?,?,?)", (fp, key, value))
            legacy += key.startswith(b'["tested/v1",')
            count += 1
    return dict(sampled=count, legacy_v1=legacy, truncated=truncated,
                selection="fingerprint,identity order, v1 opaque byte parity only")


def run_storage(args):
    from .validation_progress import report
    import importlib.util
    from oeis_learn.clean_state import private_history
    from oeis_learn.tested import trial_layout

    interval, trials = None, []
    modes = ["original", "compact", "compressed", "evicted"]
    if importlib.util.find_spec("duckdb"):
        modes.append("parquet")
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        if args.fixture:
            catalog, state, history = root / "catalog", root / "state", root / "history"
            with private_history(history, history):
                fixture(catalog, state, args.events)
                interval = measure_interval(catalog, state, [history], args.events)
            cache = history / "tested-v2.sqlite"
            with closing(sqlite3.connect(cache)) as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        else:
            catalog, state, cache = args.catalog.resolve(), args.state.resolve(), args.cache.resolve()
        cache_scratch = root / "read"
        cache_scratch.mkdir()
        coverage = None
        with closed_archive(state), read_cache(cache, cache_scratch) as source, ExitStack() as stack:
            if limit := getattr(args, "cache_sample", None):
                report(f"Sampling up to {limit:,} cache records by fingerprint")
                sample_db = stack.enter_context(closing(sqlite3.connect(cache_scratch / "sample.sqlite")))
                coverage = sample_cache(source, sample_db, limit)
                source = sample_db
            count = source.execute("SELECT count(*) FROM completed").fetchone()[0]
            if not count:
                raise ValueError("empty tested cache")
            probes = list(source.execute("SELECT * FROM completed ORDER BY fingerprint,identity LIMIT 16"))
            probes += list(source.execute("SELECT * FROM completed ORDER BY fingerprint DESC,identity DESC LIMIT 16"))
            clock = time.monotonic()
            for repeat in range(args.repeats):
                for mode in (modes if repeat % 2 == 0 else reversed(modes)):
                    report(f"Measuring {mode} layout, repeat {repeat+1}/{args.repeats}",
                           started=clock, done=len(trials), total=len(modes)*args.repeats)
                    with tempfile.TemporaryDirectory(dir=root) as scratch:
                        path = Path(scratch) / ("fixed.parquet" if mode == "parquet" else "copy.sqlite")
                        peak = 0
                        free = os.statvfs(scratch)
                        minimum = free.f_bfree

                        def sample():
                            nonlocal peak, minimum
                            minimum = min(minimum, os.statvfs(scratch).f_bfree)
                            peak = max(peak, sum(account([Path(scratch), cache_scratch]).values()))
                        row = (export_cache(source, path, sample) if mode == "parquet" else
                               trial_layout(source, path, mode, limit=count//2, sample=sample))
                        sample()
                        row.update(cache_workload(path, mode, probes, catalog, state, sample))
                        delta = (free.f_bfree - os.statvfs(scratch).f_bfree) * free.f_frsize
                        trials.append(dict(row, repeat=repeat+1, peak_extra=peak, volume_delta=delta,
                                           free_before=free.f_bfree*free.f_frsize, free_min=minimum*free.f_frsize,
                                           free_after=free.f_bfree*free.f_frsize-delta,
                                           allocated=path.stat().st_blocks*512))
    if len({r["evidence"] for r in trials}) != 1 or len({r["scan"] for r in trials if r["layout"] != "evicted"}) != 1:
        raise ValueError("storage trial changed replay, listing or retained data")
    return dict(interval=interval, trials=trials, cache_sample=coverage, parquet="measured" if "parquet" in modes else "duckdb unavailable",
                decision="keep current writer pending sustained gains and measured cost of replacing misses")
