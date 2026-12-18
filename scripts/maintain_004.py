"""One-time Spec 004 operator helpers. Inventory is read-only by default."""
import fcntl
import hashlib
import json
import os
import shutil
import stat
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path


def inventory(paths, protected):
    """Only standalone, quiescent rehearsal output can be reclaimed early."""
    return [inspect_item(Path(path).absolute(), [Path(p).resolve() for p in protected]) for path in paths]


def inspect_item(path, protected, *, members=None, exclusive=False, nodes=None, locked=()):
    reasons = set()
    digest = hashlib.sha256()
    size = 0
    shared = 0
    if path != path.resolve() or not path.name.startswith(("oeis-004-rehearsal-", "oeis-004-review-")):
        reasons.add("outside disposable roots")
    if any(p == path or p in path.parents or path in p.parents for p in protected):
        reasons.add("required dependency")
    files = [path]
    while files:
        item = files.pop()
        try:
            st = item.lstat()
            identity = (str(item), st.st_dev, st.st_ino, st.st_mode, st.st_size, st.st_ctime_ns, st.st_nlink)
            digest.update(json.dumps(identity).encode())
            if nodes is not None:
                nodes[item.relative_to(path)] = identity[1:]
            if st.st_uid != os.getuid() or st.st_dev != path.lstat().st_dev:
                reasons.add("different owner or mount")
                continue
            if stat.S_ISDIR(st.st_mode):
                files.extend(sorted(item.iterdir()))
                continue
            if not stat.S_ISREG(st.st_mode):
                reasons.add("link or special file")
                continue
            if members is not None:
                members.append(dict(name=str(item.relative_to(path)), size=st.st_size,
                                    allocated=st.st_blocks * 512, links=st.st_nlink))
            if item.name == "writer.lock" and (st.st_dev, st.st_ino) not in locked:
                try:
                    with item.open("rb") as handle:
                        mode = fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH
                        fcntl.flock(handle, mode | fcntl.LOCK_NB)
                except BlockingIOError:
                    reasons.add("busy")
            if item.suffix in (".sqlite", ".pt", ".zip", ".db") or item.name == "writer.lock":
                reasons.add("potential evidence")
            if st.st_nlink > 1:
                shared += st.st_blocks * 512
                reasons.add("shared inode")
            else:
                size += st.st_blocks * 512
        except OSError:
            reasons.add("inaccessible")
    return dict(path=str(path), identity=digest.hexdigest(), protected=sorted(reasons),
                allocated=size, shared=shared, reclaimable=0 if reasons else size)


def checked_tree(path, row, *, nodes=None):
    """Recompute the reviewed identity. Only T234 can resolve potential evidence."""
    if str(path) != row["path"] or not path.is_dir() or path.resolve() != path or path.is_mount():
        raise ValueError(f"missing, redirected or mounted directory {path}")
    item = inspect_item(path, [], exclusive=True, nodes=nodes)
    unsafe = set(item["protected"]) - {"potential evidence", "outside disposable roots"}
    if unsafe or item["shared"] or any(item[k] != row[k] for k in ("identity", "allocated", "shared")):
        raise ValueError(f"changed or protected directory {path} {sorted(unsafe)}")


def retire_tree(path, row, *, guard=lambda path: None):
    """Called only for a verified data directory from the pinned T234 list."""
    if not shutil.rmtree.avoids_symlink_attacks:
        raise ValueError("safe directory traversal unavailable")
    with ExitStack() as stack:
        nodes, locked = {}, set()
        checked_tree(path, row, nodes=nodes)
        for name, identity in nodes.items():
            if name.suffix == ".lock":
                fd = os.open(path / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                stack.callback(os.close, fd)
                st = os.fstat(fd)
                if (st.st_dev, st.st_ino) != identity[:2]:
                    raise ValueError(f"changed lock {name}")
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked.add(identity[:2])
        guard(path)
        # Never use TemporaryDirectory here. A failed recheck must leave data in place.
        stage = Path(tempfile.mkdtemp(prefix=".retiring-004-", dir=path.parent))
        moved = path.rename(stage / path.name)
        try:
            if moved.is_symlink() or moved.resolve() != moved or not moved.is_dir():
                raise ValueError("directory replaced")
            guard(moved)
            after = {}
            now = inspect_item(moved, [], nodes=after, locked=locked)
            unsafe = set(now["protected"]) - {"outside disposable roots", "potential evidence"}
            # The rename changes ctime only on the root directory.
            root = Path(".")
            left, right = nodes.pop(root), after.pop(root)
            if (unsafe or left[:4] != right[:4] or left[5:] != right[5:] or nodes != after
                    or os.path.lexists(path)):
                raise ValueError("changed during quarantine")
            shutil.rmtree(moved)
            stage.rmdir()
        except Exception as exc:
            raise RuntimeError(f"inspect quarantine {moved}: {exc}") from exc


def remove_reviewed(item, protected):
    """Only called for an individually approved disposable item, never during a build."""
    path = Path(item["path"])
    if not path.exists() and not path.is_symlink():
        return 0
    if item != inventory([path], protected)[0] or item["protected"] or not path.is_dir():
        raise ValueError("changed or protected retirement item")
    if not shutil.rmtree.avoids_symlink_attacks:
        raise ValueError("safe directory traversal unavailable")
    # Verify the directory identity again after quarantine.
    before = path.stat()
    destination = path.with_name(f".retire-{item['identity']}")
    if destination.exists() or destination.is_symlink():
        raise ValueError("retirement staging path exists")
    path.rename(destination)
    if not os.path.samestat(before, destination.lstat()):
        raise ValueError(f"changed retirement path, inspect {destination}")
    free = shutil.disk_usage(destination.parent).free
    shutil.rmtree(destination)
    return max(0, shutil.disk_usage(destination.parent).free - free)


def resources():
    """Report immutable IDs for review. No automatic image or container removal."""
    data = {}
    for command in ("ps", "images"):
        output = subprocess.run(["podman", command, "--all", "--no-trunc", "--format", "json"],
                                capture_output=True, check=True, text=True)
        fields = {"Id", "ID", "Image", "ImageID", "Names", "Size", "State", "Status", "Containers"}
        data[command] = [{k: v for k, v in row.items() if k in fields} for row in json.loads(output.stdout)
                         if "oeis" in json.dumps(row).lower()]
    return data


GIB = 1 << 30


def measure(root):
    """Physical allocation, counting hard links in this tree once."""
    seen = set()
    total = 0
    for base, dirs, files in os.walk(root):
        for name in files:
            try:
                st = (Path(base) / name).lstat()
            except FileNotFoundError:
                continue  # WAL, temporary publication or disposable copy
            identity = st.st_dev, st.st_ino
            if identity not in seen:
                total += st.st_blocks * 512
                seen.add(identity)
    return total


class Progress:
    def __init__(self, work, report, reserve):
        import threading
        import time
        self.work, self.report, self.reserve = work, report, reserve
        self.stop = threading.Event()
        self.guard = threading.Lock()
        self.began = self.since = time.monotonic()
        self.prior = report.get("elapsed_seconds", 0.)
        self.phase = None
        self.values = {}
        self.timer = threading.Thread(target=self.heartbeat, daemon=True)
        self.timer.start()

    def __call__(self, phase, **values):
        import time
        with self.guard:
            changed = phase != self.phase
            if changed:
                if self.phase:
                    costs = self.report.setdefault("stage_seconds", {})
                    costs[self.phase] = round(costs.get(self.phase, 0) + time.monotonic() - self.since, 2)
                self.phase, self.since = phase, time.monotonic()
            self.values = values
            done = values.get("completed")
            if changed or (done and (done == values.get("total") or phase == "converting" and done == 1024)):
                self.record()
            if self.report.get("free_bytes", 0) < self.reserve:
                raise OSError(28, "free space reserve reached")

    def heartbeat(self):
        while not self.stop.wait(30):
            with self.guard:
                if self.phase:
                    self.record()

    def record(self):
        import resource
        import time
        from oeis_learn.clean_state import write_json
        values, data = self.values, self.report
        now = time.monotonic()
        elapsed = self.prior + now - self.began
        used = measure(self.work)
        free = shutil.disk_usage(self.work).free
        peak = max(used, data.get("peak_extra_bytes", 0))
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        io = {k: int(v) for k, v in (line.split(":") for line in Path("/proc/self/io").read_text().splitlines())}
        data.update(phase=self.phase, elapsed_seconds=round(elapsed, 2), free_bytes=free,
                    peak_extra_bytes=peak, peak_total_bytes=peak + data.get("retained_bytes", 0),
                    peak_coordinator_rss=max(rss, data.get("peak_coordinator_rss", 0)), process_io=io)
        done = values.get("completed", values.get("processed", 0))
        total, rate = values.get("total", 0), values.get("rate")
        if done and not rate and self.phase == "sealing":
            rate = done / max(0.01, now - self.since)
        detail = f" {done:,}/{total:,}" if total else ""
        if rate:
            eta = (total - done) / rate
            detail += f" {rate:.2f}/s, stage ETA {eta / 60:.1f} min"
        if self.phase == "converting" and done:
            active = measure(self.work / "active")
            history = measure(self.work / "active.history")
            # Add a temporary database copy, saved bundles, model exports and reserve for WAL growth.
            estimate = used - active - history + (2 * active + history) * total / done + data.get("save_allowance", 0)
            data["projected_extra_bytes"] = round(estimate)
            detail += f", retries {values.get('retries', 0)}, projected peak ~{estimate/GIB:.1f} GiB"
            if done >= min(total, 1024) and "pilot" not in data:
                data["pilot"] = dict(values, projected_extra_bytes=round(estimate))
        data["progress"] = values
        text = (f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {self.phase}{detail}"
                f" | elapsed {elapsed / 60:.1f} min, stage {(now-self.since)/60:.1f} min"
                f", free {free/GIB:.1f} GiB, peak extra {peak/GIB:.1f} GiB")
        print(text, flush=True)
        with (self.work / "progress.log").open("a") as log:
            print(text, file=log)
        write_json(self.work / "summary.json", data)

    def close(self):
        self.stop.set()
        self.timer.join()


def build(args, data, progress):
    from contextlib import closing
    from assessment.collector import preserve_models
    from oeis_learn import clean_state, compact, maintenance, _native
    from oeis_learn.archive_reader import open_reader, latest, publication

    source, work = args.source, args.output
    roots = {"source": source, "source.history": compact.history_directory(source)}
    if origin := os.environ.get("OEIS_CONVERSION_HISTORY"):
        roots["origin"] = Path(origin)
    for i, path in enumerate(filter(None, os.environ.get("OEIS_HISTORY_ROOTS", "").split(os.pathsep))):
        roots[f"earlier-{i}"] = Path(path)
    clean_state.disjoint(work, args.catalog, *roots.values())
    with clean_state.lock(source / "writer.lock", shared=True):
        progress("checking stopped publication")
        compact.require_checkpointed(source / "archive.sqlite")
        with closing(open_reader(source, immutable=True)) as db:
            head, = db.execute("SELECT value FROM info WHERE key='head'").fetchone()
            if latest(db)[0] != int(head):
                raise ValueError("incomplete last publication")
            pin, summary, name = publication(db, int(head))
            if name != f"generation-{int(head):08d}.pt" or db.execute("PRAGMA user_version").fetchone()[0] != compact.VERSION:
                raise ValueError("expected current compact archive and bundle")
        if pin["catalog_revision"] != _native.CatalogReader(str(args.catalog)).revision:
            raise ValueError("different catalog")
        request = dict(source=pin, device=args.device, draws=args.draws, revision=data["revision"])
        path = work / "requested.json"
        if path.exists() and clean_state.read_json(path) != request:
            raise ValueError("source publication, code or training plan changed. Use a fresh output directory")
        clean_state.write_json(path, request)
        data.update(source=pin, initial_inputs=summary["verified_structures"],
                    save_allowance=6 * (source / name).stat().st_size,
                    retained_bytes=sum(measure(root) for root in roots.values()))
        if shutil.disk_usage(work).free < progress.reserve + data["save_allowance"]:
            raise OSError(28, "insufficient free space for saves and reserve")
        progress("preserving models")
        gaps, copies = [], []
        for root in roots.values():
            for published in (root, root / "qualified", root / "original"):
                if not (published / "archive.sqlite").is_file():
                    continue
                compact.require_checkpointed(published / "archive.sqlite")
                missing = []
                try:
                    rows = preserve_models(published, work / "models", gaps=missing)
                    copies.extend(rows)
                except (ValueError, TypeError) as exc:
                    if published == source:
                        raise
                    missing.append(str(exc))
                gaps.extend(f"{published}: {msg}" for msg in missing)
                progress("preserving models", copied=len(copies), gaps=len(gaps))
        clean_state.write_json(work / "models.json", copies)
        data["models"] = dict(exports=len(copies), gaps=gaps)
        progress("packing history")
        records = maintenance.pack_evidence(roots, work / "cold", progress=progress, reserve=progress.reserve)
        data["history"] = dict(files=list(records), bytes=measure(work / "cold"),
                               manifest_sha256=hashlib.sha256((work / "cold/manifest.json").read_bytes()).hexdigest())
        data["conversion"] = maintenance.convert(args.catalog, source, work, workers=args.workers,
                                                  batch=64, progress=progress, reserve=progress.reserve)
        import gc
        gc.collect()  # Release the source training pool before restoring the new one.
        data["training"] = maintenance.train(args.catalog, work, device=args.device, draws=args.draws, progress=progress)
        data["stage"] = "trained"
        progress("prepared candidate in separate directory")


def verify(args, data, progress):
    from assessment.collector import verify_preserved
    from oeis_learn import clean_state, maintenance
    work = args.output
    if data["stage"] not in ("trained", "verified"):
        raise ValueError("complete the stopped build first")
    progress("scoring independent model copies")
    copies = clean_state.read_json(work / "models.json")
    if len(copies) != data["models"]["exports"]:
        raise ValueError("incomplete model collection")
    verify_preserved(work / "models", copies)
    data["models"]["verified"] = len(copies)
    with clean_state.lock(work / "writer.lock"):
        data["canary"] = maintenance.canary(args.catalog, work, device=args.device,
                                             progress=progress, reserve=progress.reserve)
    data["stage"] = "verified"
    progress("candidate verified, live selection unchanged")



def package(work):
    import zipfile
    pending = work / "review.zip.tmp"
    with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as archive:
        for name in ("summary.json", "inventory.json", "pin.json", "models.json"):
            if (work / name).is_file():
                archive.write(work / name, name)
        for name in ("progress.log", "run.log", "build.log"):
            path = work / name
            if path.is_file():
                with path.open("rb") as stream:
                    stream.seek(max(0, path.stat().st_size - 65536))
                    archive.writestr(name, stream.read(65536))
    pending.replace(work / "review.zip")


def main(argv=None):
    import argparse
    import traceback
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=("build", "verify", "inventory", "package"))
    parser.add_argument("--source", type=Path, default=Path("/source"))
    parser.add_argument("--catalog", type=Path, default=Path("/catalog"))
    parser.add_argument("--output", type=Path, default=Path("/out"))
    parser.add_argument("--device", choices=("hip", "cpu"), default="hip")
    parser.add_argument("--workers", type=int, default=min(12, max(1, (os.cpu_count() or 1) - 2)))
    parser.add_argument("--reserve-gib", type=int, default=16)
    parser.add_argument("--draws", type=int)
    parser.add_argument("--protect", type=Path, action="append", default=[])
    args = parser.parse_args(argv)
    work = args.output
    if args.action == "package":
        package(work)
        return 0
    if args.action == "inventory":
        paths = sorted(p for p in Path.home().glob("oeis-*") if p.is_dir() and
                       p != work and p.name.startswith(("oeis-004-", "oeis-state", "oeis-clean-")))
        listing = dict(items=inventory(paths, args.protect + [work]), dependencies=list(map(str, args.protect)),
                       work=str(work), free=shutil.disk_usage(work).free)
        try:
            listing["containers"] = resources()
        except (OSError, subprocess.CalledProcessError, ValueError) as exc:
            listing["inventory_error"] = str(exc)
        (work / "inventory.json").write_text(json.dumps(listing, sort_keys=True))
        return 0

    from oeis_learn import clean_state, _native
    if args.reserve_gib < 0 or args.draws is not None and args.draws <= 0 or not 1 <= args.workers <= 32:
        parser.error("invalid reserve, draw budget or worker count")
    if args.action == "build":
        clean_state.disjoint(work, args.source, args.catalog)
    work.mkdir(exist_ok=True)
    summary = work / "summary.json"
    data = clean_state.read_json(summary) if summary.exists() else {}
    revision = os.environ.get("OEIS_CODE_REVISION", _native.build_revision())
    data.pop("error", None)
    progress = Progress(work, data, args.reserve_gib * GIB)
    try:
        if data.get("revision", revision) != revision:
            raise ValueError("output owned by another revision")
        data.update(revision=revision, image=os.environ.get("OEIS_IMAGE_DIGEST"))
        if args.device == "hip":
            import torch
            if not torch.version.hip or not torch.cuda.is_available() or _native.build_revision() != revision:
                raise ValueError("HIP or installed revision check failed")
        if _native.DEFAULT_FUEL != 16_000_000 or len(_native.REWRITE_RULES) != 27:
            raise ValueError("expected 27 rules and 16M fuel")
        if args.action == "build":
            data["stage"] = "building"
            build(args, data, progress)
        else:
            verify(args, data, progress)
        return 0
    except Exception as exc:
        data["error"] = f"{type(exc).__name__}: {exc}"
        traceback.print_exc()
        return 1
    finally:
        progress.close()
        clean_state.write_json(summary, data)
        package(work)


if __name__ == "__main__":
    raise SystemExit(main())
