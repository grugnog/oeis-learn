"""Verify a separately approved first installation on a private, short-lived copy."""

import argparse
from contextlib import closing, contextmanager, ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()).hexdigest()


def read(path, limit=64 << 10):
    before = stamp(path)
    if not path.is_file() or before[2] > limit or path.resolve() != path:
        raise ValueError("invalid or oversized restart input")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW), "rb") as stream:
        raw = stream.read(limit+1)
        if len(raw) > limit or not os.path.samestat(path.lstat(), os.fstat(stream.fileno())) or before != stamp(path):
            raise ValueError("changed restart input")
    return raw


def write(path, result):
    with path.open("xb") as stream:
        stream.write(json.dumps(result, allow_nan=False, sort_keys=True).encode())
        stream.flush()
        os.fsync(stream.fileno())


def stamp(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ValueError("indirect dependency")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


@contextmanager
def lock(path, *, shared):
    before = stamp(path)
    if path.name.endswith(".lock") and not path.is_file():
        raise ValueError("invalid writer lock")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        fcntl.flock(fd, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
        if not os.path.samestat(os.fstat(fd), path.lstat()) or stamp(path) != before:
            raise ValueError("lock changed")
        yield fd
        if stamp(path) != before:
            raise ValueError("lock changed")
    finally:
        os.close(fd)


def bindings(work, *, installed=None):
    # Reuse the reader for this pinned format. The image needs no new imports.
    if __package__:
        from . import collect_migration as reader
    else:
        import collect_migration as reader
    pins = reader.load_pins(work)
    marker = reader.validate_marker(reader.read((installed or work/"new")/"migration.json", reader.MARKER_LIMIT), pins)
    floors = reader.load_floors(work, pins, marker)
    return pins["request"], marker, floors


def directory(path):
    if (not path.is_dir() or path.resolve() != path or path == Path("/")
            or any(c in str(path) for c in ',"\n\r')):
        raise ValueError("expected a direct directory suitable for a bind mount")


def inventory(new):
    def walk(folder):
        for path in folder.iterdir():
            yield path, stamp(path)
            if path.is_dir():
                yield from walk(path)
    return dict(walk(new))


def input_files(old, catalog):
    paths = [old/"archive.sqlite", catalog/"inventory.sqlite", catalog/"snapshot.json"]
    if os.path.lexists(catalog/"result.json"):
        paths.append(catalog/"result.json")
    for path in paths:
        if not path.is_file() or path.resolve() != path:
            raise ValueError("missing or indirect input")
        if path.suffix == ".sqlite":
            for suffix in ("-wal", "-journal", "-shm"):
                other = path.with_name(path.name + suffix)
                if os.path.lexists(other) and (not other.is_file() or stamp(other)[2] and suffix != "-shm"):
                    raise ValueError("unsettled source journal")
    return {p: stamp(p) for p in paths}


@contextmanager
def protected(work, parent, *, exchanged=False, retain=None):
    new = Path.home()/"oeis-state" if exchanged else work/"new"

    def bound():
        return bindings(work, installed=new) if exchanged else bindings(work)

    for path in (work, parent, new, new/"recovery"):
        directory(path)
    if work.stat().st_uid != os.getuid() or work.stat().st_mode & 0o077:
        raise ValueError("expected a private operator workspace")
    with ExitStack() as locks:
        def acquire(path, shared):
            fd = locks.enter_context(lock(path, shared=shared))
            if retain is not None:
                # Keep the same flock past the final pathname recheck until
                # the operator's atomic directory exchange has finished.
                retain.callback(os.close, os.dup(fd))

        for path, shared in ((work/"operator.lock", False), (new/"publisher.lock", True),
                             (new, False), (new/"recovery", True)):
            acquire(path, shared)
        install = json.loads(read(new/"installation.json"))
        request, marker, floors = bound()
        # Installation already required operator approval. Bind the private copy
        # to that same migration under lock, including across the container handoff.
        if install.get("approval") != marker["digest"]:
            raise ValueError("installation and migration receipts disagree")
        old, catalog, pinned = map(Path, request["paths"])
        if exchanged:
            if old != new:
                raise ValueError("installation was not exchanged with the default state")
            old = work/"new"
        for source in (work, old, new, catalog):
            directory(source)
            if parent.is_relative_to(source):
                raise ValueError("choose an output volume outside all inputs")
        if (pinned != work or marker["pending"]["blockers"]
                or old.is_relative_to(catalog) or catalog.is_relative_to(old)):
            raise ValueError("wrong workspace or blocked installation")
        acquire(old/"writer.lock", True)
        if (os.path.lexists(old/"switch.pending") or os.path.lexists(work/".new.migrating")
                or any(os.path.lexists(new / name) for name in ("launch.json", "launch.json.lock", "records",
                                                                "switch.pending", "archive.sqlite", "progress",
                                                                ".scratch"))
                or any(new.glob("*.sqlite-wal")) or any(new.glob("*.sqlite-journal"))
                or any(new.glob("*.sqlite-shm"))):
            raise ValueError("expected a stopped, newly installed publication")
        records = list((new/"recovery").glob("*.commit"))
        if (len(records) != 1 or records[0].name != install["marker"]
                or not re.fullmatch(r"0000000000000001-[0-9a-f]{64}\.commit", records[0].name)
                or hashlib.sha256(read(records[0], 8 << 20)).hexdigest() != records[0].stem[17:]
                or read(new/"recovery-generation") != b"published/v1 0000000000000001\n"):
            raise ValueError("missing, changed or advanced installation")
        before = inventory(new), input_files(old, catalog)
        requested = int(os.environ.get("OEIS_RESERVE_BYTES", "0"))
        if requested < 0:
            raise ValueError("negative operator reserve")
        reserve = max(floors.get(str(parent.stat().st_dev), 0), requested)
        yield new, catalog, request, reserve, marker["digest"]
        if before != (inventory(new), input_files(old, catalog)) or bound() != (request, marker, floors):
            raise ValueError("protected inputs changed")


SERIES = 5
OVERLAP_MODES = ("reviewed", "full", "production")


def periodic_saves(mode):
    # Three captures plus the exit save retire both the installed image
    # and an image containing updates made during background verification.
    return 3 if mode == "production" else SERIES


def overlap_tools():
    # This module is mounted only for candidate training. The original
    # migration image and first-restart procedure have no new dependency.
    if __package__:
        from . import checkpoint_overlap
    else:
        import checkpoint_overlap
    return checkpoint_overlap


def budget(root, pair, image, files, floor, *, largest=0, saves=1):
    """Include two independent pairs, live image, restore overlap, journal and temp work."""
    fs = os.statvfs(root)
    free = fs.f_bavail * fs.f_frsize
    reserve = max(floor, (free + 9)//10, 2*image, 2*largest)
    # Cache, verification, growth and scratch allowance for the few new pages.
    additional = 2*pair + 4*image + (768 << 20)
    # Each subsequent save may leave an unretired copy AND a complete
    # archive pack on disk. Allow for both even if no ranges are reused.
    additional += (saves-1) * (2*image + pair)
    inodes = 2*files + 256 + 16*(saves-1)
    print(f"Private copy and restart need an estimated {additional:,} extra bytes plus "
          f"{reserve:,} reserve and {inodes:,} inodes. Free now {free:,} bytes.", flush=True)
    if fs.f_files and fs.f_favail < inodes:
        raise ValueError("insufficient inodes")
    if free < additional + reserve:
        raise ValueError("insufficient space for private restore and save")
    return dict(free_bytes=free, reserve_bytes=reserve, additional_bytes=additional, inodes=inodes)


def check_space(root, remaining, reserve, files=0):
    fs = os.statvfs(root)
    if fs.f_bavail * fs.f_frsize < reserve + remaining or fs.f_files and fs.f_favail < files:
        raise ValueError("insufficient space or inodes during restart")


def before_write(root, space, generation, saves, *, state=None):
    """Re-price future copies from the live file and WAL after each training interval."""
    initial = space["image_bytes"]
    db = (state or root/"state")/"current.sqlite"
    size = sum(p.stat().st_size for p in (db, db.with_name("current.sqlite-wal")) if p.exists())
    image = max(initial, size)
    # Outstanding saves can each retain an original and a pack. The first
    # write also needs a second replica of all immutable evidence.
    extra = (2 + 3*saves)*image
    if generation == 1:
        extra = max(extra, space["after_copy"] - initial + (2 + 3*saves)*(image-initial))
    check_space(root, extra, max(space["reserve_bytes"], 2*image),
                max(256 + 16*saves, space["save_inodes"] if generation == 1 else 0))


def limit(name, default):
    value = int(os.environ.get("OEIS_CHECKPOINT_"+name+"_SECONDS", default))
    if value < 1:
        raise ValueError("checkpoint diagnostic limits must be positive seconds")
    return value


def inspect_image(image, revision):
    if not re.fullmatch("[0-9a-f]{64}", image) or not re.fullmatch("[0-9a-f]{40}", revision):
        raise ValueError("missing immutable image or code revision")
    info, = json.loads(subprocess.check_output(["podman", "image", "inspect", image]))
    if (info["Id"].removeprefix("sha256:") != image or
            info["Config"]["Labels"]["org.opencontainers.image.revision"] != revision):
        raise ValueError("local image differs from pinned migration image")


def container(trial, catalog, revision, image, script, *, device, installed=None, overlap=False, recovery=None):
    cmd = ["podman", "--runtime=crun", "run", "--rm", "--init", "--pull=never", "--network=none",
           "--read-only", "--userns=keep-id", "--workdir", "/opt/oeis-learn"]
    if device == "hip":
        render = os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128")
        if not re.fullmatch("/dev/dri/renderD[0-9]+", render):
            raise ValueError("invalid render node")
        cmd.extend(["--group-add=keep-groups", "--device", "/dev/kfd", "--device", render])
    elif device != "cpu":
        raise ValueError("unknown restart device")
    home = "/trial/home" if recovery in ("survive", "reopen") else "/trial/tmp"
    for setting in ("TMPDIR=/trial/tmp", "SQLITE_TMPDIR=/trial/tmp", f"HOME={home}", "PYTHONHASHSEED=0",
                    "OMP_NUM_THREADS=1", "MKL_NUM_THREADS=1", "OPENBLAS_NUM_THREADS=1", "RAYON_NUM_THREADS=1",
                    "PYTHONDONTWRITEBYTECODE=1", "OEIS_PHASE_TIMING=summary",
                    f"OEIS_CODE_REVISION={revision}", f"OEIS_IMAGE_DIGEST=sha256:{image}"):
        cmd.extend(["-e", setting])
    mounts = [(script, "/opt/oeis-learn/verify_migrated_run.py"), (catalog, "/catalog"), (trial, "/trial")]
    if installed is not None:
        mounts.append((installed, "/installed"))
    if overlap and installed is None:
        cmd.extend(["--timeout", str(limit("MAX", 21600)), "--stop-timeout", "30",
                    "-e", "OEIS_CHECKPOINT_MAX_SECONDS="+str(limit("MAX", 21600)),
                    "-e", "OEIS_CHECKPOINT_IDLE_SECONDS="+str(limit("IDLE", 1800))])
        mounts.append((script.with_name("checkpoint_overlap.py"), "/opt/oeis-learn/checkpoint_overlap.py"))
        if device == "hip":
            cmd.extend(["-e", f"OEIS_RENDER_NODE={render}"])
    if recovery is not None:
        if installed is not None or overlap or recovery not in ("seed", "survive", "reopen"):
            raise ValueError("recovery checks require a detached copy")
        for name in ("checkpoint_recovery.py", "checkpoint_overlap.py"):
            mounts.append((script.with_name(name), "/opt/oeis-learn/"+name))
    for source, dest in mounts:
        if any(ch in str(source) for ch in ',"\n\r'):
            raise ValueError("invalid mount path")
        cmd.extend(["--mount", f"type=bind,src={source},dst={dest}" + ("" if dest == "/trial" else ",readonly")])
    if recovery is not None:
        return [*cmd, "--entrypoint", "python3", image, "-u", "-B", "-c",
                "import checkpoint_recovery as r, sys; r.guest(sys.argv[1])", recovery]
    action = "prepare" if installed is not None else "exercise"
    return [*cmd, "--entrypoint", "python3", image, "-u", "-B", "-c",
            f"import verify_migrated_run as v; v.{action}()"]


@contextmanager
def monitor(root, result):
    """Observe free space on the trial volume. This includes unrelated activity."""
    stopped = threading.Event()
    start = time.monotonic()
    def sample():
        fs = os.statvfs(root)
        free = fs.f_bavail*fs.f_frsize
        result["minimum_free_bytes"] = min(result.get("minimum_free_bytes", free), free)
        return free

    errors = []
    def heartbeat():
        try:
            observe()
        except Exception as error:
            errors.append(error)

    def observe():
        due = start+60
        while not stopped.wait(1):
            free = sample()
            now = time.monotonic()
            if now >= due:
                print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {result['phase']} | "
                      f"elapsed {now-start:.0f}s, free {free/2**30:.1f} GiB", flush=True)
                due = now+60

    sample()
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stopped.set()
        thread.join()
        sample()
        result["elapsed_ns"] = int((time.monotonic()-start)*1e9)
        if errors:
            raise RuntimeError("private trial volume sampler failed") from errors[0]


def verify(work, parent, device, *, candidate=None, overlap=None):
    result = dict(format="checkpoint-series/v2" if candidate else "first-restart/v1", status="failed", device=device)
    if overlap:
        if not candidate or overlap not in OVERLAP_MODES:
            raise ValueError("overlap requires a separate checkpoint build and an audit choice")
        result["format"] = "checkpoint-production/v2" if overlap == "production" else "checkpoint-overlap/v2"
    out = None
    try:
        with protected(work, parent) as (new, catalog, request, reserve, approval):
            build = request["build"]
            image, revision = build["image"].removeprefix("sha256:"), build["build"]["revision"]
            review = None
            if overlap in ("reviewed", "production"):
                marker = json.loads(read(new/"installation.json"))["marker"]
                review = overlap_tools().approved(revision, image, device, Path(marker).stem[17:], candidate[0])
            inspect_image(image, revision)
            if candidate:
                test_revision, test_image = candidate
                if test_revision == revision or test_image == image:
                    raise ValueError("expected a separate candidate build")
                inspect_image(test_image, test_revision)
                result.update(candidate_revision=test_revision, candidate_image=test_image)
            out = Path(tempfile.mkdtemp(prefix="oeis-restart.", dir=parent))
            print(f"Private restart report in {out}", flush=True)
            result["phase"] = "copy"
            with monitor(out, result), tempfile.TemporaryDirectory(dir=out) as scratch:
                trial = Path(scratch)
                (trial/"tmp").mkdir()
                write(trial/"inputs.json", dict(approval=approval, build=build, drivers=request["drivers"],
                                               reserve=reserve, device=device, candidate=candidate,
                                               overlap=overlap, review=review))
                args = trial, catalog, revision, image, Path(__file__).resolve()
                subprocess.run(container(*args, device="cpu", installed=new), check=True)
                if candidate:
                    args = trial, catalog, test_revision, test_image, Path(__file__).resolve()
                result["phase"] = "checkpoint series and restart" if candidate else "restart"
                if overlap:
                    result["phase"] = "periodic saves, shutdown and restart"
                try:
                    command = container(*args, device=device, overlap=bool(overlap))
                    subprocess.run(command, check=True, timeout=limit("MAX", 21600)+90 if overlap else None)
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired, KeyboardInterrupt):
                    if overlap:
                        failure = overlap_tools().read_failure(trial)
                        result["failure_status"] = ("recorded" if failure else
                            "rejected" if os.path.lexists(trial/"failure.json") else "absent")
                        if failure is not None:
                            result["failure"] = failure
                    raise
                result["phase"] = "verify"
                if overlap:
                    summary = overlap_tools().checked_summary(trial, new, review, production=overlap == "production")
                else:
                    summary = checked_summary(trial, new, series=bool(candidate))
            if (summary["space"]["reserve_bytes"] < reserve
                    or result["minimum_free_bytes"] < max(reserve, summary["space"]["reserve_bytes"])):
                raise ValueError("private trial crossed the reserve")
    except BaseException as error:
        if out is not None:
            if isinstance(error, KeyboardInterrupt):
                result["status"] = "interrupted"
            write(out/"restart.json", result)
        raise
    result.update(status="complete", phase="verified", revision=revision, image=image, **summary)
    write(out/"restart.json", result)
    return result


def profile(work, device, candidate, output):
    """Profile fresh copies of the same installed generation, never the advanced trial."""
    revision, image = candidate
    with protected(work, output.parent) as (new, catalog, request, reserve, _):
        if (output.resolve() != output or any(output.is_relative_to(src) or Path(src).is_relative_to(output)
                                              for src in request["paths"])):
            raise ValueError("choose a separate absolute profile directory")
        if output.exists():
            directory(output)
            if output.stat().st_uid != os.getuid() or output.stat().st_mode & 0o077:
                raise ValueError("expected a private profile directory")
        build = request["build"]
        marker = json.loads(read(new/"installation.json"))["marker"]
        overlap_tools().approved(build["build"]["revision"], build["image"].removeprefix("sha256:"),
                                 device, Path(marker).stem[17:], revision)
        if device == "hip":
            inspect_image(image, revision)
        # Use ordinary automatic worker selection even in an operator shell
        # with overrides for a different run. Detailed passes replay its split.
        env = os.environ.copy()
        for key in ("FAST_WORKERS", "SOLVER_WORKERS", "CHECK_WORKERS", "AUTO_WORKERS", "PROPOSAL_BATCH_SIZE",
                    "TRAINING_BATCH_SIZE", "WRITER_BACKEND", "WRITER_VARIANT", "SOLVER_FIT_SECONDS",
                    "REVIEW_WORKERS", "REVIEW_BYTES", "MAINTENANCE", "COMPARE_REWRITES"):
            env.pop("OEIS_" + key, None)
        env.update(OEIS_HIP_IMAGE=image, OEIS_RESERVE_BYTES=str(reserve), OEIS_CATALOG=str(catalog))
        command = [sys.executable, "-B", str(Path(__file__).with_name("profile-hip.py")),
                   "--mode", "full", "--device", device, "--state", str(new),
                   "--catalog", str(catalog), "--output", str(output)]
        print(f"Whole-system profile in {output}", flush=True)
        try:
            subprocess.run(command, env=env, check=True)
        except subprocess.CalledProcessError as exc:
            # Still check the input inventory before reporting a failed pass.
            failure = exc
        else:
            return
    raise failure


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("work", type=Path)
    parser.add_argument("--approved-copy", action="store_true", required=True,
                        help="authorize training and restart on a disposable copy of the installed save")
    parser.add_argument("--device", choices=("cpu", "hip"), required=True)
    parser.add_argument("--checkpoint-series", nargs=2, metavar=("REVISION", "IMAGE"),
                        help="measure consecutive saves with this separate installed build")
    parser.add_argument("--overlap", choices=OVERLAP_MODES,
                        help="five periodic saves with reviewed or full audit, or three with automatic workers and reviewed audit")
    follow = parser.add_mutually_exclusive_group()
    follow.add_argument("--profile", type=Path, help="collect a full profile after successful automatic validation")
    follow.add_argument("--profile-only", type=Path, help="resume the separate full profile without repeating validation")
    args = parser.parse_args(argv)
    output = args.profile or args.profile_only
    if output and (args.overlap != "production" or not output.is_absolute()):
        parser.error("profiling requires --overlap production and an absolute output directory")
    if args.overlap and not args.checkpoint_series:
        parser.error("--overlap requires --checkpoint-series")
    parent = Path(os.environ.get("OEIS_STORAGE_ROOT", args.work.parent))
    options = dict(candidate=args.checkpoint_series) if args.checkpoint_series else {}
    if args.overlap:
        options["overlap"] = args.overlap
    if not args.profile_only:
        result = verify(args.work, parent, args.device, **options)
        print(json.dumps(result, sort_keys=True), flush=True)
    if output:
        profile(args.work, args.device, args.checkpoint_series, output)


# Only preparation requires the original installed wheel. The host imports only the standard library.
TRIAL = Path("/trial")
CATALOG = Path("/catalog")


def prepare(root=TRIAL, catalog=CATALOG, new=Path("/installed")):
    """Authenticate the approved inputs, then copy one complete diagnostic generation."""
    from types import SimpleNamespace
    from oeis_learn import (archive_reader, evidence, migration, migration_io, migration_stage,
                            recovery_inventory, state)
    from oeis_learn.tested import encode
    from scripts.storage_runtime import checked_build, drivers

    pins = json.loads(read(root/"inputs.json", 8 << 20))
    if checked_build() != pins["build"] or drivers() != pins["drivers"]:
        raise ValueError("changed migration runtime")
    raw = read(new/"migration.json", 64 << 20)
    report = json.loads(raw)
    approval = report.pop("digest")
    if (approval != pins["approval"] or evidence.receipt_key(migration_stage.COMPACT_DOMAIN, encode(report)) != approval
            or report["pending"]["blockers"] or report["source"]["archive_format"] != 6):
        raise ValueError("changed reviewed migration")
    report["digest"] = approval
    migration._install_seal(new, report)
    migration._installation_mailbox(new, catalog, report)
    points = state.RecoveryPoints(new)
    marker, = points._records(strict=True)
    first = points._marker(marker)
    history = report["storage"]["inventory"]
    if (first["parent"] is not None or first["evidence"] != dict(digest=digest(history), slot=0, through=history["events"])
            or history["events"] != report["expected"]["audits"] or not history["events"]
            or digest(first["summary"]) != report["installation"]["summary"]
            or first["inputs"]["roots"] != report["expected"]["roots"]
            or points._watermark() != 1 or "ranges" in first):
        raise ValueError("changed installed learner or evidence")

    # The manifest binds every shard. Refuse surprises instead of recursively copying
    # mutable state, unsupported dependencies or another generation.
    files = {points.work_path(first): first["work"], points.learner_path(first): first["learner"],
             marker: marker.stem[17:], points.receipt: None, new/"migration.json": hashlib.sha256(raw).hexdigest(),
             new/"installation.json": None, new/"requests.sqlite": None}
    for path in points.prompt_paths(first):
        files[path] = report["stage"]["files"][str(path.relative_to(new))]
    for _, key in history["files"].values():
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("invalid evidence address")
        files[points.root/f"{key}.0.parquet"] = key
    if (any(set(folder.iterdir()) != {p for p in files if p.parent == folder}
            for folder in (points.root, new/"prompts"))
            or any(path.resolve() != path or not path.is_file() or path.stat().st_nlink != 1 for path in files)):
        raise ValueError("incomplete or indirect installed inventory")
    block = os.statvfs(root).f_frsize
    sizes = {p: ((p.stat().st_size+block-1)//block)*block for p in files}
    image = sizes[points.work_path(first)]
    space = budget(root, sum(sizes.values()), image, len(files), pins["reserve"], largest=max(sizes.values()),
                   saves=periodic_saves(pins["overlap"])+2 if pins.get("overlap") else SERIES if pins.get("candidate") else 1)

    # Reproduce preflight's catalog fingerprint, including original files for
    # the entries from format 6. Its retained archive stays on the input volume.
    print("Authenticating rollback and catalog", flush=True)
    for path, expected in recovery_inventory.rollback(new, report).items():
        if points.digest(path) != expected:
            raise ValueError("changed retained source")
    with closing(archive_reader.immutable_image(new/"history/epoch-0/archive.sqlite")) as db:
        source = SimpleNamespace(db=db, receipt=report["source"], publisher=None, previous_root=None)
        catalogs = migration_stage.pins(source, catalog, migration_io.Progress())
        if catalogs != report["stage"]["catalogs"]:
            raise ValueError("changed catalog or originals")
        remaining = copy_files(root, new, files, space)
        if pins.get("candidate"):
            # Byte copies omit the ownership attributes needed to retire
            # generation one. Reproduce only verified, path-bound receipts.
            from oeis_learn import checkpoint_pages
            for path in (points.work_path(first), points.learner_path(first)):
                dest = root/"state"/path.relative_to(new)
                if checkpoint_pages.owned(path, digest=files[path]):
                    checkpoint_pages.claim(dest, dest, files[path])
        if migration_stage.pins(source, catalog, migration_io.Progress()) != catalogs:
            raise ValueError("changed catalog during copy")
    write(root/"space.json", dict(space, after_copy=remaining, image_bytes=image,
                                  save_inodes=space["inodes"]-len(files)))


def copy_files(root, new, files, space):
    print("Copying the first recovery point", flush=True)
    state_copy = root/"state"
    state_copy.mkdir(mode=0o700)
    remaining = space["additional_bytes"]
    for index, (path, expected) in enumerate(files.items()):
        dest = state_copy/path.relative_to(new)
        dest.parent.mkdir(exist_ok=True)
        hashed = hashlib.sha256()
        with path.open("rb") as src, dest.open("xb") as output:
            while data := src.read(8 << 20):
                check_space(root, remaining, space["reserve_bytes"], space["inodes"]-index)
                output.write(data)
                hashed.update(data)
                remaining -= len(data)
        if expected and hashed.hexdigest() != expected:
            raise ValueError("changed checkpoint dependency")
    return remaining


def learner_snapshot(run):
    from oeis_learn import learning
    model = run.learner.capture()
    return dict(weights=learning.compact_weights_digest(model), model_version=model["version"],
                examples=run.training_metrics["examples"], optimizer_steps=run.training_metrics["optimizer_steps"])


def snapshot(run, *, captured=None):
    points = run.archive.points
    row = points.head
    record = row["summary"]
    # The live learner can be several steps ahead when a periodic save settles.
    learner = learner_snapshot(run) if captured is None else captured
    training = record["training_metrics"]
    generation = row["generation"]
    marker, = [p for p in points._records(strict=True) if p.name.startswith(f"{generation:016d}-")]
    evidence = row["evidence"]
    step = record["verification"]["learning_step"]
    if (run.archive.rejected or run.execution_full or points._marker(marker) != row
            or run.archive.generation != generation or points._watermark() != generation
            or record["save_generation"] != generation or run.run_id != record["run_id"]
            or learner["weights"] != row["compact_weights_sha256"] or learner["model_version"] != record["model_version"]
            or learner["optimizer_steps"] != training["optimizer_steps"]
            or learner["examples"] != training.get("examples", 0)
            or generation >= 2 and row["step_history"]["last"] != step):
        raise ValueError("incomplete checkpoint or fallback")
    identity = [record[k] for k in ("run_id", "catalog_revision", "catalog_snapshot", "policy_epoch",
                                    "qualification_policy", "discovery_policy", "archive_transfer")]
    return dict(identity=digest(identity), marker=marker.stem[17:], generation=generation,
                **learner, learning_step=step, history=evidence["digest"],
                events=evidence["through"], slot=evidence["slot"])


def progress(before, after, reopened, completed, *, generation=1, late_receipt=False):
    hashes = {"identity", "weights", "marker", "history"}
    counts = {"model_version", "optimizer_steps", "learning_step", "examples", "events", "generation", "slot"}
    for row in (before, after, reopened):
        if (set(row) != hashes | counts or any(not re.fullmatch("[0-9a-f]{64}", row[k]) for k in hashes)
                or any(type(row[k]) is not int or not 0 <= row[k] < 2**64 for k in counts)):
            raise ValueError("invalid progress evidence")
    steps = after["optimizer_steps"] - before["optimizer_steps"]
    examples = after["examples"] - before["examples"]
    if (before["generation"] != generation or after["generation"] != generation+1+late_receipt or after != reopened
            or before["slot"] != (generation-1)%2 or after["slot"] != (generation+late_receipt)%2
            or any(before[k] != after[k] for k in ("identity", "history", "events")) or before["events"] <= 0
            or any(before[k] == after[k] for k in ("weights", "marker"))
            or steps <= 0 or examples <= 0
            or any(after[k]-before[k] != steps for k in ("model_version", "learning_step"))
            or set(completed) != {"fast", "evaluation", "solver"}
            or any(type(n) is not int or n < 0 for n in completed.values()) or not sum(completed.values())):
        raise ValueError("missing worker completion, learner update, evidence or exact restart")
    return dict(optimizer_steps=steps, examples=examples, completed=completed, initial=before, restarted=after)


# Missing phases stay unknown. Each measurement is a delta for one save.
DURATIONS = {"first_open_ns", "save_ns", "save_cpu_ns", "fresh_process_ns"}
SAVE_PHASES = ("capture_state", "bundle_hash", "bundle_fsync", "serialize_bundle", "deserialize_bundle",
               "bundle_replica", "compact_weights", "publish", "publication_roots", "publication_inputs", "publication_expand", "publication_membership",
               "verify_references", "verify_prior", "range_sync", "export_model", "evidence_pair", "freeze_ledger", "sqlite_backup", "archive_ranges", "verify_ranges",
               "verify_new", "verify_imported", "prefetch_work", "verify_ledger", "verify_transition", "verify_publication",
               "verify_steps", "verify_training", "verify_projection", "verify_fallback", "commit_generation", "rotate", "retire")
SAVE_COUNTERS = {"verified_imported_events", "verified_imported_blocks", "verified_template_keys",
                 "verified_template_logical_bytes", "verified_file_bytes", "reused_verified_file_bytes",
                 "new_work_image_bytes", "bundle_written_bytes", "verified_integrity_ns",
                 "publication_offer_hits", "publication_offer_misses",
                 "range_index_bytes", "range_frames", "range_changed_bytes",
                 "publication_expansions", "publication_reuses", "publication_rebuilds", "publication_rebuild_reuses",
                 "checkpoint_packing_bytes", "checkpoint_deferred_bytes", "publication_parts_reused", "evidence_files", "evidence_digest_hits", "evidence_digest_misses",
                 "evidence_inventory_ns", "evidence_bounds_ns", "evidence_paths_ns", "evidence_metadata_ns",
                 "evidence_digest_ns", "evidence_copy_ns", "evidence_repairs", "range_written_bytes",
                 "range_reused_bytes", "export_written_bytes", "evidence_written_bytes", "evidence_reused_bytes"}
SAVE_GAUGES = {"checkpoint_outstanding_" + suffix for suffix in ("bytes", "allocated_bytes", "unknown")}
SAVE_COUNTERS.update(SAVE_GAUGES)
SCAN_COUNTERS = {f"checkpoint_{phase}_{unit}" for phase in ("ledger", "references", "pack")
                 for unit in ("cpu_ns", "in_blocks", "out_blocks")}
EXTRA_SCAN_COUNTERS = {f"checkpoint_{phase}_{unit}" for phase in ("prefetch", "expand")
                       for unit in ("cpu_ns", "in_blocks", "out_blocks")} | {"checkpoint_prefetch_bytes"}
SAVE_COUNTERS.update(SCAN_COUNTERS, EXTRA_SCAN_COUNTERS)
SAVE_COUNTERS.update({"checkpoint_" + kind + "_" + suffix for kind in ("packing", "deferred", "reclaimed")
                      for suffix in ("bytes", "allocated_bytes", "unknown")})
SAVE_COUNTERS.update({"checkpoint_defer_" + reason for reason in ("proof", "replacement", "reader", "inventory")})


def save_observations(timing, start, generation=2):
    fields = {k: timing.counters[k] - (0 if k in SAVE_GAUGES else start.get(k, 0))
              for k in SAVE_COUNTERS if k in timing.counters}
    if timing.publications:
        last = timing.publications[-1]
        if last["generation"] == generation and last["outcome"] == "complete":
            fields.update({k+"_ns": last["phases"][k][0] for k in SAVE_PHASES if k in last["phases"]})
    return fields


def check_observations(values, *, required=DURATIONS):
    allowed = DURATIONS | SAVE_COUNTERS | {k+"_ns" for k in SAVE_PHASES}
    if (not isinstance(values, dict) or not required <= set(values) <= allowed
            or any(type(v) is not int or not 0 <= v < 2**64 for v in values.values())):
        raise ValueError("invalid restart observations")


def inventory_facts(points):
    report = points.evidence.report
    return dict(blocks=report["blocks"], shards=len(report["files"]),
                history_bytes=sum(n for n, _ in report["files"].values()),
                image_bytes=points.work_path(points.head).stat().st_size,
                learner_bytes=points.learner_path(points.head).stat().st_size)


def check_facts(facts, new, initial):
    history = json.loads(read(new/"migration.json", 64 << 20))["storage"]["inventory"]
    name = json.loads(read(new/"installation.json"))["marker"]
    first = json.loads(read(new/"recovery"/name, 8 << 20))
    if (digest(history) != initial["history"] or facts["blocks"] != history["blocks"]
            or facts["shards"] != len(history["files"])
            or facts["history_bytes"] != sum(n for n, _ in history["files"].values())
            or any(facts[key+"_bytes"] != (new/"recovery"/first[field]).stat().st_size
                   for key, field in (("image", "work"), ("learner", "learner")))):
        raise ValueError("trial inventory differs from installed checkpoint")


def cut_receipt(run, parent, row, obs, retired):
    """Identify the older image actually rotated, independently of the new image."""
    points = run.archive.points
    pack = None
    if parent["parent"]:
        old, = [p for p in points._records() if int(p.name[:16]) == parent["parent"][0]]
        prior = points._marker(old)
        path = points.work_path(prior)
        manifest = points.root/"pages"/(prior["work"]+".json")
        size = path.stat().st_size if path.exists() else None
        if size is None:
            size = json.loads(read(manifest, 8 << 20))["bytes"]
        complete = all(manifest.with_suffix(ext).is_file() for ext in (".idx", ".pack", ".json"))
        pack = dict(generation=prior["generation"], image_bytes=size,
                    original=path.exists(), learner=points.learner_path(prior).exists(),
                    outcome=("written" if obs.get("range_frames") else "reused") if complete
                            else "partial" if obs.get("range_frames") else "deferred")
    from oeis_learn import _native
    used, limit = points.seals.receipts.capacity()
    # Concurrent training may already have published more offers on the live
    # connection. Count only the keys in this cut, outside the timed pause.
    with closing(_native.Store(points.work_path(row), readonly=True, immutable=True)) as frozen:
        keys, = frozen.execute("SELECT count(*) FROM proposal_keys").fetchone()
    return dict(generation=row["generation"], parent=parent["generation"], slot=row["evidence"]["slot"],
                image_bytes=points.work_path(row).stat().st_size, learner_bytes=points.learner_path(row).stat().st_size,
                offer_keys=keys, offer_receipts=used, offer_limit=limit, pack=pack, retired=retired)


def check_cut(receipt, obs, facts, sizes, *, background, duration):
    """One generation, including a partial last frame. Nested spans are never added."""
    if (set(facts) != {"blocks", "shards", "history_bytes", "image_bytes", "learner_bytes"}
            or any(type(n) is not int or not 0 < n < 2**64 for n in facts.values())):
        raise ValueError("missing immutable inventory")
    n = len(sizes)+1
    fields = {"generation", "parent", "slot", "image_bytes", "learner_bytes",
              "offer_keys", "offer_receipts", "offer_limit"}
    prefix = "background_" if background else ""
    required = {"new_work_image_bytes", "verified_imported_blocks", "evidence_files",
                "evidence_written_bytes", "evidence_reused_bytes", "verified_integrity_ns"}
    if background:
        required.add("checkpoint_queued_bytes")
    verification = obs.get("checkpoint_background_ns", 0) if background else duration
    capture = obs.get("save_ns", 0) if background else duration
    if (not required <= obs.keys() or set(receipt) != fields | {"retired", "pack"} or type(receipt["retired"]) is not bool
            or any(type(receipt[k]) is not int or not 0 <= receipt[k] < 2**64 for k in fields)
            or receipt["generation"] != n or receipt["parent"] != n-1 or receipt["slot"] != (n-1)%2
            or not receipt["offer_limit"] or receipt["offer_receipts"] > receipt["offer_limit"]
            or receipt["image_bytes"] != obs["new_work_image_bytes"] or not receipt["learner_bytes"]
            or not receipt["image_bytes"] or obs["verified_imported_blocks"] != facts["blocks"]
            or obs["evidence_files"] != facts["shards"]
            or obs["evidence_written_bytes"]+obs["evidence_reused_bytes"] != facts["history_bytes"]
            or obs.get("evidence_repairs", 0) > facts["shards"]
            or n == 2 and (obs["evidence_reused_bytes"] or obs.get("evidence_repairs"))
            or background and obs["checkpoint_queued_bytes"] != receipt["learner_bytes"]+receipt["image_bytes"]
            or any(not 0 < obs.get(prefix+phase+"_ns", 0) <= verification <= duration
                   for phase in ("verify_ledger", "verify_imported", "verify_references"))
            or not 0 < obs["verified_integrity_ns"] <= obs[prefix+"verify_ledger_ns"]
            or any(not 0 < obs.get(key, 0) <= capture <= duration for key in ("publication_inputs_ns", "sqlite_backup_ns"))):
        raise ValueError("inconsistent checkpoint inventory or timings")
    pack = receipt["pack"]
    frames = obs.get("range_frames", 0)
    if n == 2:
        if receipt["retired"] or pack is not None:
            raise ValueError("no older generation to retire")
    else:
        size = sizes[-2]
        if (not isinstance(pack, dict) or set(pack) != {"generation", "image_bytes", "outcome", "original", "learner"}
                or type(pack["generation"]) is not int or pack["generation"] != n-2
                or type(pack["image_bytes"]) is not int or pack["image_bytes"] != size
                or any(type(pack[k]) is not bool for k in ("original", "learner"))
                or receipt["retired"] != (not pack["original"] and not pack["learner"])
                or pack["outcome"] not in ("written", "partial", "reused", "deferred")
                or pack["outcome"] in ("partial", "deferred") and not pack["original"]
                or (pack["outcome"] in ("written", "partial")) != bool(frames)):
            raise ValueError("inconsistent retirement")
    if frames:
        if not {"range_changed_bytes", "range_index_bytes", "range_written_bytes", "range_reused_bytes"} <= obs.keys():
            raise ValueError("missing archived frame measurements")
        changed = obs["range_changed_bytes"]
        if (pack is None or frames != (size+65535)//65536 or obs["range_index_bytes"] != 76*frames
                or changed > size or changed%65536 not in (0, size%65536)
                or obs["range_written_bytes"] > changed+1024*frames
                or bool(changed) != bool(obs["range_written_bytes"])
                or obs["range_reused_bytes"] > size+1024*frames):
            raise ValueError("impossible archived frame measurements")
    elif any(obs.get(k) for k in ("range_changed_bytes", "range_written_bytes", "range_index_bytes",
                                   "range_reused_bytes")):
        raise ValueError("unbound archived bytes")
    sizes.append(receipt["image_bytes"])


def series_progress(initial, saves, reopened, *, inventory=None):
    if not isinstance(saves, list) or len(saves) != SERIES:
        raise ValueError("incomplete checkpoint series")
    before = initial
    completed = dict(fast=0, solver=0, evaluation=0)
    required = {"save_ns", "save_cpu_ns", "publication_inputs_ns", "verified_integrity_ns", "verify_ledger_ns",
                "verify_references_ns", "verify_publication_ns", "new_work_image_bytes", "verified_imported_events",
                "evidence_written_bytes", "evidence_reused_bytes"}
    sizes = [inventory["image_bytes"]] if inventory else []
    required_fields = {"checkpoint", "completed", "observations", "retired"}
    if inventory:
        required_fields.add("receipt")
    for generation, item in enumerate(saves, 1):
        if set(item) != required_fields or type(item["retired"]) is not bool:
            raise ValueError("invalid checkpoint record")
        after, counts, obs = item["checkpoint"], item["completed"], item["observations"]
        progress(before, after, reopened if generation == SERIES else after, counts, generation=generation)
        check_observations(obs, required=required)
        if inventory:
            check_cut(item["receipt"], obs, inventory, sizes, background=False, duration=obs["save_ns"])
            if item["receipt"]["retired"] != item["retired"]:
                raise ValueError("conflicting retirement")
        total = obs["evidence_written_bytes"]+obs["evidence_reused_bytes"]
        if generation == 1:
            history_bytes = total
        if (not total or total != history_bytes or not obs["save_ns"] or not obs["new_work_image_bytes"]
                or obs["verified_integrity_ns"] > obs["verify_ledger_ns"]
                or obs["verified_imported_events"] != initial["events"]):
            raise ValueError("inconsistent checkpoint measurements")
        for stage, value in counts.items():
            completed[stage] += value
        before = after
    return dict(**(dict(inventory=inventory) if inventory else {}), initial=initial, restarted=reopened, completed=completed, saves=saves,
                optimizer_steps=reopened["optimizer_steps"]-initial["optimizer_steps"],
                examples=reopened["examples"]-initial["examples"])


def checked_summary(root, new, *, series=False):
    row = json.loads(read(root/"result.json", 64 << 10))
    required = {"initial", "restarted", "completed", "space", "optimizer_steps", "examples", "observations"}
    if not isinstance(row, dict) or set(row) != (required | {"saves", "inventory"} if series else required):
        raise ValueError("missing restart results")
    observations = row.pop("observations")
    space = json.loads(read(root/"space.json"))
    reopened = json.loads(read(root/"reopened.json"))
    if series:
        check_facts(row["inventory"], new, row["initial"])
        checked = series_progress(row["initial"], row["saves"], reopened, inventory=row["inventory"])
        audit = json.loads(read(root/"audit.json"))
        if (set(audit) != {"restore_ns", "audit_ns"} or set(observations) != {"first_open_ns", "fresh_process_ns", *audit}
                or not audit.items() <= observations.items()
                or any(type(n) is not int or not 0 < n < 2**64 for n in observations.values())
                or sum(audit.values()) > observations["fresh_process_ns"]):
            raise ValueError("invalid fresh process measurements")
    else:
        check_observations(observations)
        checked = progress(row["initial"], row["restarted"], reopened, row["completed"])
    check_space_report(space, new, row["initial"])
    if row != dict(checked, space=space):
        raise ValueError("unbound or incomplete restart report")
    return dict(checked, space=space, observations=observations)


def check_space_report(space, new, initial):
    fields = {"free_bytes", "reserve_bytes", "additional_bytes", "image_bytes", "inodes", "after_copy", "save_inodes"}
    marker = json.loads(read(new/"installation.json"))["marker"]
    if (set(space) != fields or any(type(n) is not int or not 0 < n < 2**64 for n in space.values())
            or space["additional_bytes"] + space["reserve_bytes"] > space["free_bytes"]
            or marker != f'0000000000000001-{initial["marker"]}.commit'):
        raise ValueError("unbound or incomplete restart report")


def open_run(root, catalog, device, *, generation, production=False, state=None):
    from oeis_learn import migration
    from oeis_learn.run import Run
    state = state or root/"state"
    report = json.loads(read(state/"migration.json", 64 << 20))

    class CheckedRun(Run):
        def start_workers(self, bundle, summary, pending, stopped, recovered):
            # Compare the actual recovered bundle before handing any pending job to a worker.
            saved = self.archive.points
            if (self.archive.rejected or self.archive.generation != generation
                    or saved.evidence is None or saved.evidence.report != report["storage"]["inventory"]):
                raise ValueError("missing expected installation or evidence")
            if generation == 1 and migration._reconcile(self.archive, bundle) != report["expected"]:
                raise ValueError("initial learner or pending work differs from installation")
            super().start_workers(bundle, summary, pending, stopped, recovered)

    # Match run-hip.sh defaults, including the saved review setting and
    # normal attempt retention. The earlier diagnostic has a single worker per lane.
    options = (dict(auto_workers=True) if production else
               dict(fast_workers=1, solver_workers=1, check_workers=1, maintenance="off", attempt_sample_hours=0))
    return CheckedRun(catalog, state, device, proposal_batch_size=64, training_batch_size=32, **options)


def candidate_build(pins):
    from scripts.storage_runtime import checked_build

    candidate = pins["candidate"]
    actual = checked_build()
    installed = pins["build"]
    if ([actual["build"]["revision"], actual["image"].removeprefix("sha256:")] != candidate
            or actual["pyarrow"] != installed["pyarrow"]
            or any(actual["build"][key] != installed["build"][key] for key in ("guest", "sqlite", "torch", "z3"))):
        raise ValueError("candidate runtime differs from expected build or dependencies")


def reopen(root, catalog, device):
    pins = json.loads(read(root/"inputs.json", 8 << 20))
    series = pins.get("candidate")
    if series:
        candidate_build(pins)
    print("Verifying the new checkpoint in a fresh process", flush=True)
    start = time.monotonic_ns()
    with closing(open_run(root, catalog, device, generation=SERIES+1 if series else 2)) as run:
        restored = time.monotonic_ns()
        print(f"Restored in {(restored-start)/1e9:.1f}s. Auditing all imported evidence.", flush=True)
        run.archive.points.evidence.verify()
        if series:
            write(root/"audit.json", dict(restore_ns=restored-start, audit_ns=time.monotonic_ns()-restored))
        write(root/"reopened.json", snapshot(run))


def completions(run):
    flow = run.workers.flow
    return {s: flow[s+".completed"] for s in run.workers.stages}


def source_faults(run):
    # Compare deltas within this open run. The original installation image
    # predates separate accounting and retains its stricter check.
    return run.source_errors - getattr(run, "short_prompt_skips", 0)


def interval(run, root, space, before, total):
    points = run.archive.points
    previous = points.head
    generation = previous["generation"]
    reserve, image = space["reserve_bytes"], space["image_bytes"]
    # Charge the second slot until first replication, then only the work
    # images still to come, allowing for deferred retirement.
    remaining = space["after_copy"]-image if generation == 1 else (2 + 3*(total-generation+1))*image
    inodes = space["save_inodes"] if generation == 1 else 256
    failures = run.worker_failures, source_faults(run)
    initial = completions(run)
    print(f"Training before save {generation}/{total}", flush=True)
    started = time.monotonic()
    for _ in range(64):
        check_space(root, remaining, reserve, inodes)
        if run.execution_full or time.monotonic()-started >= 60:
            break
        run.batch()
        counts = completions(run)
        # Give later intervals a chance to exercise changed publications.
        # A quiet evaluation queue is useful evidence in its own right.
        if (counts != initial and run.writer.version > before["model_version"]
                and (generation <= 2 or counts["evaluation"] > initial["evaluation"])):
            break
    if (run.execution_full or completions(run) == initial or run.writer.version <= before["model_version"]
            or failures != (run.worker_failures, source_faults(run))):
        raise ValueError("no clean worker and learning interval")
    print(f"Publishing private save {generation}/{total}", flush=True)
    before_write(root, space, generation, total-generation+1)
    counters = run.timing.counters.copy()
    start, cpu = time.monotonic_ns(), time.process_time_ns()
    run.save()
    observations = dict(save_ns=time.monotonic_ns()-start, save_cpu_ns=time.process_time_ns()-cpu)
    observations.update(save_observations(run.timing, counters, generation+1))
    after = snapshot(run)
    if (points.head["parent"] != [generation, previous["work"]]
            or failures != (run.worker_failures, source_faults(run))):
        raise ValueError("failed worker or incorrect recovery parent")
    completed = {k: v-initial[k] for k, v in completions(run).items()}
    progress(before, after, after, completed, generation=generation)
    retired = False
    if generation >= 2:
        parent, = [p for p in points._records(strict=True) if p.name.startswith(f"{generation-1:016d}-")]
        prior = points._marker(parent)
        retired = not points.work_path(prior).exists() and not points.learner_path(prior).exists()
    print(f"Saved generation {generation+1} in {observations['save_ns']/1e9:.1f}s, "
          f"slot {after['slot']}, retired older pair {retired}, completed {completed}", flush=True)
    row = dict(checkpoint=after, completed=completed, observations=observations, retired=retired)
    if total > 1:
        row["receipt"] = cut_receipt(run, previous, points.head, observations, retired)
    return row


def exercise(root=TRIAL, catalog=CATALOG):
    pins = json.loads(read(root/"inputs.json", 8 << 20))
    device = pins["device"]
    series = pins.get("candidate")
    if series:
        candidate_build(pins)
    if pins.get("overlap"):
        return overlap_tools().exercise(root, catalog, pins)
    total = SERIES if series else 1
    space = json.loads(read(root/"space.json"))
    reserve = space["reserve_bytes"]
    check_space(root, space["after_copy"], reserve, space["save_inodes"])
    print("Restoring the private copy", flush=True)
    opened = time.monotonic_ns()
    with closing(open_run(root, catalog, device, generation=1)) as run:
        observations = dict(first_open_ns=time.monotonic_ns()-opened)
        initial = snapshot(run)
        inventory = inventory_facts(run.archive.points) if series else None
        rows = []
        for _ in range(total):
            before = rows[-1]["checkpoint"] if rows else initial
            rows.append(interval(run, root, space, before, total))
    before_write(root, space, total+1, 0)
    command = ("import runpy,sys; from pathlib import Path; "
               "runpy.run_path(sys.argv[1])['reopen'](Path(sys.argv[2]),Path(sys.argv[3]),sys.argv[4])")
    start = time.monotonic_ns()
    subprocess.run([sys.executable, "-B", "-c", command, str(Path(__file__).resolve()), str(root), str(catalog),
                    device], check=True)
    observations["fresh_process_ns"] = time.monotonic_ns()-start
    check_space(root, 0, reserve)
    reopened = json.loads(read(root/"reopened.json"))
    if series:
        observations.update(json.loads(read(root/"audit.json")))
        summary = series_progress(initial, rows, reopened, inventory=inventory)
    else:
        observations.update(rows[0]["observations"])
        summary = progress(initial, rows[0]["checkpoint"], reopened, rows[0]["completed"])
    write(root/"result.json", dict(space=space, observations=observations, **summary))


if __name__ == "__main__":
    def cancel(*_):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, cancel)
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (OSError, KeyError, ValueError, TypeError, subprocess.SubprocessError) as error:
        message = str(error) if isinstance(error, ValueError) else type(error).__name__
        raise SystemExit(f"Restart refused or incomplete. {message}") from None
