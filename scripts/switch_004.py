"""One stopped, approved T233 selection. Standard library only on the host."""
import ctypes
import fcntl
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
import zipfile
from contextlib import ExitStack, closing
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
# These two modules have no native/PyTorch imports. The learner runs only in Podman.
if __package__:
    from oeis_learn.archive_reader import open_reader, publication
    from .maintain_004 import inspect_item
else:
    sys.path.append(str(SCRIPTS.parent / "src/oeis_learn"))
    from archive_reader import open_reader, publication
    from maintain_004 import inspect_item


REVIEW = "959e74e6e5bc579462a75976fe8a12c2ab638c4bbdd82513b876ef477369a011"
WORK = Path.home() / "oeis-004-maintenance-54dec8c45bf0"
START = time.monotonic()
GIB = 1 << 30


def log(message):
    print(time.strftime("[%H:%M:%S UTC]", time.gmtime()), message,
          f"| elapsed {(time.monotonic()-START)/60:.1f} min", flush=True)


def read(path):
    return json.loads(path.read_bytes())


def sync(directory):
    fd = os.open(directory, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write(path, value):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(json.dumps(value, sort_keys=True).encode())
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)
    sync(path.parent)


def lock(stack, path, *, shared=False):
    if path.is_symlink():
        raise ValueError(f"redirected lock {path}")
    handle = stack.enter_context(path.open("rb" if shared else "ab"))
    fcntl.flock(handle, (fcntl.LOCK_SH if shared else fcntl.LOCK_EX) | fcntl.LOCK_NB)
    return handle


def exchange(a, b):
    """Linux RENAME_EXCHANGE keeps the public name bound even on interruption."""
    if ctypes.CDLL(None, use_errno=True).renameat2(-100, os.fsencode(a), -100, os.fsencode(b), 2):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), f"{a} <-> {b}")
    sync(a.parent)
    sync(b.parent)


def embed(path, destination, alias):
    """Relocate one directory, leaving the old pathname as a compatibility link."""
    if path.is_symlink():
        if os.readlink(path) != str(alias) or not destination.is_dir() or destination.is_symlink():
            raise ValueError(f"unexpected link at {path}")
        return
    if not destination.is_symlink():
        destination.symlink_to(alias)
    if os.readlink(destination) != str(alias):
        raise ValueError(f"unexpected destination {destination}")
    exchange(path, destination)


def directory(path, *, owned=True):
    if (not path.is_dir() or path.resolve() != path or (owned and path.stat().st_uid != os.getuid())
            or any(c in str(path) for c in ",:\n\r")):
        raise ValueError(f"unsafe or missing directory {path}")
    return path


def reviewed(work, approval):
    archive = work / "review.zip"
    if not approval or hashlib.sha256(archive.read_bytes()).hexdigest() != approval:
        raise ValueError("T232 review does not match approval")
    with zipfile.ZipFile(archive) as z:
        for name in ("summary.json", "pin.json", "models.json", "inventory.json"):
            if z.read(name) != (work / name).read_bytes():
                raise ValueError(f"changed T232 receipt {name}")
        data = json.loads(z.read("summary.json"))
        data.update(pin=json.loads(z.read("pin.json")), copies=json.loads(z.read("models.json")))
        inventory = json.loads(z.read("inventory.json"))
    train, source, pin = data["training"], data["source"], data["pin"]
    target = train["publication"]
    if (inventory["work"] != str(work) or data["stage"] != "verified" or data.get("error")
            or data["revision"] != (work / ".maintenance").read_text().strip()
            or data["image"] != (work / "image.id").read_text().strip()
            or any(pin[k] != v for k, v in source.items()) or data["conversion"]["unresolved"]
            or pin["inputs"] != data["conversion"]["inputs"] or train != read(work / "training.json")
            or train["steps"] != train["plan"]["steps"] or data["canary"]["replay"] != "pass"
            or source["model_version"] + train["steps"] != target["model_version"]
            or target["run_id"] != source["run_id"] or target["catalog_revision"] != source["catalog_revision"]
            or len(data["copies"]) != data["models"]["verified"]):
        raise ValueError("unverified or inconsistent T232 pins")
    return data, inventory


def head(root):
    archive = root / "archive.sqlite"
    if archive.is_symlink():
        raise ValueError("redirected archive")
    for ext in ("-wal", "-journal"):
        path = root / ("archive.sqlite" + ext)
        if path.exists() and path.stat().st_size:
            raise ValueError(f"checkpoint required before switching {root}")
    with closing(open_reader(root, immutable=True)) as db:
        generation = int(db.execute("SELECT value FROM info WHERE key='head'").fetchone()[0])
        pin, _, filename = publication(db, generation)
        if (generation != db.execute("SELECT MAX(id) FROM generations").fetchone()[0]
                or filename != f"generation-{generation:08d}.pt" or (root / filename).is_symlink()
                or not (root / filename).is_file()):
            raise ValueError(f"incomplete head at {root}")
        return pin


def verify_image(report):
    def inspect(field):
        return subprocess.check_output(["podman", "image", "inspect", "--format", field,
                                        report["image"]], text=True).strip()
    if ("sha256:" + inspect("{{.Id}}").removeprefix("sha256:") != report["image"] or
            inspect('{{ index .Config.Labels "org.opencontainers.image.revision" }}') != report["revision"]):
        raise ValueError("T232 image or revision changed")


def invoke(phase, paths, report):
    """Expose old roots read-only during preflight only. Reopen in a fresh process."""
    out = paths["out"]
    mounts = dict(catalog="/catalog", candidate="/state", history="/history", out="/out")
    if phase == "preflight":
        mounts.update({k: "/" + k for k in ("source", "prior", "original", "old", "models", "cold") if k in paths})
    elif phase == "retained":
        mounts.update(models="/models", cold="/cold")
    write(out / "input.json", dict(paths=mounts, report=report))
    args = ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none",
            "--userns=keep-id", "--group-add=keep-groups", "--device", "/dev/kfd",
            "--device", os.environ.get("OEIS_RENDER_NODE", "/dev/dri/renderD128"), "--entrypoint", "python3",
            "-e", "OMP_NUM_THREADS=1", "-e", "MKL_NUM_THREADS=1", "-e", "OEIS_HISTORY_DIR=/history",
            "-e", "OEIS_CODE_REVISION=" + report["revision"], "-e", "OEIS_IMAGE_DIGEST=" + report["image"],
            "--mount", f"type=bind,src={SCRIPTS}/switch_004_check.py,dst=/check.py,readonly",
            "--mount", f"type=bind,src={SCRIPTS.parent}/assessment,dst=/assessment,readonly"]
    if phase == "retained":
        args += ["--mount", f"type=bind,src={SCRIPTS}/review_004_check.py,dst=/review_004_check.py,readonly"]
    for key, dest in mounts.items():
        writable = key == "out" or (phase == "learn" and key in ("candidate", "history"))
        args += ["--mount", f"type=bind,src={paths[key]},dst={dest}" + ("" if writable else ",readonly")]
    args += [report["image"], "-u", "/check.py", phase]
    began = time.monotonic()
    estimate = dict(preflight=10, retained=12, learn=9, reopen=6)[phase]
    log(f"{phase} starting, allow roughly {estimate} min")
    with (out / f"{phase}.log").open("wb") as stream, subprocess.Popen(
            args, stdout=stream, stderr=subprocess.STDOUT) as process:
        while True:
            try:
                code = process.wait(timeout=30)
                break
            except subprocess.TimeoutExpired:
                with (out / f"{phase}.log").open("rb") as status:
                    status.seek(max(0, stream.tell() - 1000))
                    last = status.read().decode(errors="replace").strip().splitlines()
                log(f"{phase} {(time.monotonic()-began)/60:.1f} min, "
                    f"{shutil.disk_usage(out).free/GIB:.1f} GiB free | {last[-1][:160] if last else 'starting'}")
    if code:
        raise RuntimeError(f"{phase} failed with exit {code}, see {out}/{phase}.log")
    log(f"{phase} passed in {(time.monotonic()-began)/60:.1f} min")
    return read(out / f"{phase}.json")


def prior_roots(inventory, state, stack):
    """Only move unchanged, owned, reviewed installations on this filesystem."""
    roots, skipped = {}, {}
    items = {v["path"]: v for v in inventory["items"]}
    for name in ("oeis-state.old", "oeis-clean-105"):
        path = state.parent / name
        dest = state / "rollback" / name
        if path.is_symlink() and os.readlink(path) == str(dest) and dest.is_dir():
            roots[name] = dest
            continue
        if str(path) not in items or not path.is_dir() or path.is_symlink():
            skipped[name] = "missing, redirected or outside reviewed inventory"
            continue
        try:
            now = inspect_item(path, [])
            unsafe = set(now["protected"]) - {"outside disposable roots", "potential evidence"}
            if (unsafe or now["identity"] != items[str(path)]["identity"]
                    or path.stat().st_dev != state.stat().st_dev):
                skipped[name] = sorted(unsafe) or ["changed identity or filesystem"]
                continue
            for writer in path.rglob("writer.lock"):
                lock(stack, writer, shared=True)
            roots[name] = path
        except OSError as exc:
            skipped[name] = str(exc)
    return roots, skipped


def locations(work, state, candidate, source, catalog, old):
    paths = dict(candidate=candidate, source=source, catalog=catalog, out=work / "switch")
    for key, name in (("history", "active.history"), ("models", "models"), ("cold", "cold")):
        initial, moved = work / name, candidate / key
        if initial.exists() == moved.exists() or initial.is_symlink() or moved.is_symlink():
            raise ValueError(f"ambiguous or missing {name}")
        paths[key] = directory(initial if initial.exists() else moved)
        if paths[key].stat().st_dev != state.stat().st_dev:
            raise ValueError("state and supporting files must share a filesystem")
    prior = state.with_name("oeis-state.history")
    if prior.is_symlink():
        if os.readlink(prior) != str(state / "history"):
            raise ValueError("unexpected history alias")
        prior = source / "history"
    paths["prior"] = directory(prior)
    for key, name in (("old", "oeis-state.old"), ("original", "oeis-clean-105")):
        if name in old:
            root = old[name] if key == "old" else old[name] / "history/original"
            if root.is_dir():
                paths[key] = directory(root)
    return paths


def prepare(work, state, paths, launch):
    candidate = paths["candidate"]
    marker = candidate / "switch.pending"
    if marker.exists() and read(marker) != launch:
        raise ValueError("another selection is pending")
    if not marker.exists() and any((candidate / k).exists() for k in ("launch.json", "records", "operations", "rollback")):
        raise ValueError("unexpected prior installation in candidate")
    write(marker, launch)
    write(candidate / "launch.json", launch)
    records, scripts = candidate / "records", candidate / "operations/scripts"
    records.mkdir(exist_ok=True)
    scripts.mkdir(parents=True, exist_ok=True)
    for name in ("review.zip", "summary.json", "pin.json", "inventory.json", "training.json", "conversion.json"):
        shutil.copyfile(work / name, records / name)
    for name in ("run-hip.sh", "hip-history.sh", "monitor-progress.py"):
        shutil.copy2(SCRIPTS / name, scripts / name)
    modules = candidate / "operations/src/oeis_learn"
    modules.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SCRIPTS.parent / "src/oeis_learn/discovery_windows.py", modules / "discovery_windows.py")
    shutil.copyfile(paths["out"] / "legacy.json", records / "legacy.json")
    shutil.copyfile(work / "models.json", candidate / "models.json")
    for key in ("history", "models", "cold"):
        destination = candidate / key
        if paths[key] != destination:
            paths[key].rename(destination)
            sync(candidate)
            sync(work)
    prior = state.with_name("oeis-state.history")
    embed(prior, state / "history", state / "history")


def confirm(source, candidate, launch):
    if (head(source) != launch["source"] or head(candidate) != launch["target"]
            or read(candidate / "launch.json") != launch or read(candidate / "switch.pending") != launch
            or not (source / "history/lineage.sqlite").is_file()
            or not (candidate / "history/lineage.sqlite").is_file()):
        raise ValueError("publication, launch or history changed")


def identity(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"missing or redirected file {path}")
    st = path.stat()
    return [st.st_dev, st.st_ino, st.st_ctime_ns, st.st_size]


def identities(paths, launch):
    """Catch replacement or writes during the long read-only checks, even at the same head."""
    values = dict(manifest=identity(paths["cold"] / "manifest.json"))
    for key, which, history in (("source", "source", "prior"), ("candidate", "target", "history")):
        root = paths[key]
        files = [root / "writer.lock", root / "archive.sqlite", root / f"generation-{launch[which]['generation']:08d}.pt",
                 paths[history] / "lineage.sqlite"]
        values[key] = [identity(path) for path in files]
    return values


def select(work, state, paths, launch, report):
    candidate = paths["candidate"]
    before = identities(paths, launch)
    checks = invoke("preflight", paths, report)
    write(paths["out"] / "preflight.json", checks)
    verify_image(report)
    if identities(paths, launch) != before:
        raise ValueError("stopped files changed during verification")
    reserve = 16 * GIB if report["canary"]["device"] == "hip" else 0
    if time.monotonic() - START > 3600 or shutil.disk_usage(work).free < report["save_allowance"] + reserve:
        raise ValueError("preflight exceeded one hour or insufficient free space to save")
    prepare(work, state, paths, launch)
    confirm(state, candidate, launch)
    # Exercise the real reverse operation under the same writer and launcher locks.
    # No learner runs until the predecessor has been reselected and checked.
    log("Checking reversible selection under both writer locks")
    exchange(state, candidate)
    try:
        confirm(candidate, state, launch)
    finally:
        exchange(state, candidate)
    confirm(state, candidate, launch)
    paths.update(history=candidate / "history", prior=state / "history", cold=candidate / "cold")
    if identities(paths, launch) != before:
        raise ValueError("stopped files changed during rollback check")
    write(paths["out"] / "rollback.json", dict(launch=launch, restored=True, checked=checks,
                                              source_files=before["source"], candidate_files=before["candidate"]))
    exchange(state, candidate)
    confirm(candidate, state, launch)


def finish(state, source, old, skipped, launch, out, reopened):
    rollback = state / "rollback"
    rollback.mkdir(exist_ok=True)
    directory(rollback)
    if source != rollback / "g84":
        if (rollback / "g84").exists() or (rollback / "g84").is_symlink():
            raise ValueError("occupied rollback destination")
        source.rename(rollback / "g84")
        sync(rollback)
        sync(source.parent)
    moved = {}
    for name, root in old.items():
        dest = rollback / name
        if root != dest:
            embed(root, dest, dest)
        moved[name] = str(dest)
    if (head(rollback / "g84") != launch["source"] or head(state) != reopened["publication"]
            or read(state / "launch.json") != launch or read(state / "switch.pending") != launch):
        raise ValueError("final selection or rollback changed")
    result = dict(stage="verified", launch=launch, rollback=read(out / "rollback.json"),
                  predecessor=str(rollback / "g84"), moved=moved, left_in_place=skipped,
                  reopen=reopened, elapsed_seconds=round(time.monotonic()-START, 2),
                  operator=os.environ.get("OEIS_004_REVISION"), free_bytes=shutil.disk_usage(state).free)
    write(state / "records/switch.json", result)
    (state / "switch.pending").unlink()
    sync(state)
    return result


def switch(work, approval):
    directory(work)
    if work.stat().st_mode & 0o077 or any(p.is_symlink() for p in work.iterdir()):
        raise ValueError("expected a private T232 directory")
    with ExitStack() as stack:
        lock(stack, work / "command.lock")
        out = work / "switch"
        out.mkdir(exist_ok=True)
        directory(out)
        try:
            result = operate(work, approval, out)
        except Exception as exc:
            package(out, dict(stage="stopped", error=str(exc), traceback=traceback.format_exc(),
                              elapsed_seconds=time.monotonic()-START))
            raise
        package(out, result)
        return result


def operate(work, approval, out):
    if os.environ.get("OEIS_LAUNCH_FILE"):
        raise ValueError("this installation did not use a separate launch file")
    with ExitStack() as stack:
        report, inventory = reviewed(work, approval)
        dependencies = list(map(Path, inventory["dependencies"]))
        state = directory(dependencies[0])
        prior = state.with_name("oeis-state.history")
        catalog = directory(next(p for p in dependencies[1:3] if p != prior), owned=False)
        if (state.name != "oeis-state" or prior not in dependencies[1:3] or work.parent != state.parent
                or work.stat().st_dev != state.stat().st_dev):
            raise ValueError("unexpected T232 topology or different filesystems")
        lock(stack, state.with_name("oeis-state.launch.lock"))
        target = report["training"]["publication"]
        launch = dict(state=str(state), catalog=str(catalog), history=str(state / "history"),
                      history_roots=[], revision=report["revision"], image=report["image"],
                      source=report["source"], target=target, approval=approval)
        selected = (state / "launch.json").exists()
        if selected and read(state / "launch.json") != launch:
            raise ValueError("different launch already selected")
        if selected and not (state / "switch.pending").exists():
            prior_result = read(state / "records/switch.json")
            if prior_result["launch"] != launch or prior_result["stage"] != "verified":
                raise ValueError("incomplete previous selection")
            log("Already verified. Leaving subsequent training untouched")
            return prior_result
        if not selected and (state / "switch.pending").exists():
            raise ValueError("unknown pending switch")
        verify_image(report)
        active = work / "active"
        candidate = state if selected else active
        source = state if not selected else (active if active.exists() else state / "rollback/g84")
        directory(source)
        directory(candidate)
        lock(stack, source / "writer.lock", shared=True)
        trainer = lock(stack, candidate / "writer.lock", shared=True)
        if head(source) != report["source"] or (not selected and head(candidate) != target):
            raise ValueError("source or candidate head changed")
        if selected and read(state / "switch.pending") != launch:
            raise ValueError("pending approval changed")
        if selected and not (out / "rollback.json").exists():
            # Interrupted during the reversible check, before any training.
            confirm(source, state, launch)
            exchange(state, source)
            selected, candidate, source = False, active, state
        old, skipped = prior_roots(inventory, state, stack)
        paths = locations(work, state, candidate, source, catalog, old)
        if hashlib.sha256((paths["cold"] / "manifest.json").read_bytes()).hexdigest() != report["history"]["manifest_sha256"]:
            raise ValueError("changed cold history manifest")
        if not selected:
            select(work, state, paths, launch, report)
            source = active
        paths.update(candidate=state, history=state / "history", source=source, prior=source / "history",
                     cold=state / "cold", models=state / "models")
        rollback = read(out / "rollback.json")

        def check_rollback():
            current = identities(paths, launch)
            if rollback["launch"] != launch or current["source"] != rollback["source_files"]:
                raise ValueError("rollback files changed, keeping both installations")
            return current

        current = check_rollback()
        if head(state) == target:
            if current["candidate"] != rollback["candidate_files"] or (out / "learn.json").exists():
                raise ValueError("trained files changed after the locked check")
            confirm(source, state, launch)
            trainer.close()
            try:
                learned = invoke("learn", paths, report)
            except BaseException:
                # Never undo a published update or guess about a dirty or busy archive.
                lock(stack, state / "writer.lock", shared=True)
                if head(state) == target:
                    check_rollback()
                    confirm(source, state, launch)
                    exchange(state, source)
                    confirm(state, source, launch)
                    log("Restored the stopped predecessor before any new publication")
                raise
            lock(stack, state / "writer.lock", shared=True)
            write(out / "learn.json", learned)
        saved = head(state)
        if (out / "learn.json").exists() and read(out / "learn.json")["publication"] != saved:
            raise ValueError("live save changed")
        intent = read(out / "intent.json")
        if (intent["parent"] != target or intent["pages"] < 1
                or saved["generation"] != target["generation"] + 1
                or saved["model_version"] != intent["model_version"]
                or saved["model_version"] <= target["model_version"]
                or any(saved[k] != target[k] for k in ("catalog_revision", "run_id", "source_revision"))):
            raise ValueError("unexpected first live publication, keeping both installations")
        reopened = invoke("reopen", paths, report)
        if reopened["publication"] != saved or reopened["replay"] != "pass":
            raise ValueError("live restart or replay mismatch")
        check_rollback()
        return finish(state, source, old, skipped, launch, out, reopened)


def package(out, result):
    write(out / "summary.json", result)
    pending = out / "review.zip.tmp"
    with zipfile.ZipFile(pending, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("summary", "legacy", "preflight", "rollback", "intent", "learn", "reopen"):
            path = out / f"{name}.json"
            if path.is_file():
                z.write(path, path.name)
        for name in ("preflight", "learn", "reopen"):
            path = out / f"{name}.log"
            if path.is_file():
                with path.open("rb") as f:
                    f.seek(max(0, path.stat().st_size - 65536))
                    z.writestr(path.name, f.read())
    pending.replace(out / "review.zip")


def main():
    out = WORK / "switch"
    log("T233 stopped selection. Allow roughly 20–35 min, depending on disk throughput")
    try:
        result = switch(WORK, REVIEW)
        log("First live update, fresh restart and replay verified")
        print("New publication", result["reopen"]["publication"], flush=True)
        print("Older models", result["rollback"]["checked"]["legacy"], flush=True)
        print("Rollback available at", result["predecessor"], flush=True)
        if result["left_in_place"]:
            print("Left in place", result["left_in_place"], flush=True)
    except Exception:
        traceback.print_exc()
        log("Keep both installations stopped for review")
        if (out / "review.zip").is_file() and (out / "review.zip").stat().st_mtime >= START_WALL:
            print("Upload", out / "review.zip", flush=True)
        return 1
    print("Upload", out / "review.zip", flush=True)
    return 0


if __name__ == "__main__":
    START_WALL = time.time()
    sys.exit(main())
