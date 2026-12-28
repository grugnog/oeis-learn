"""Shared installed-build checks and progress display. Host imports are stdlib only."""

from collections import deque
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time


def installed_build(accelerator):
    """Observe the installed modules inside the actual training or reader interpreter."""
    import base64
    import csv
    import io
    from contextlib import closing
    from importlib.metadata import distribution, version
    from oeis_learn import _native
    import torch

    def sha(path):
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    package = Path(_native.__file__).parent
    dist = distribution("oeis-learn")
    record = dist.read_text("RECORD")
    members = {name: h for name, h, _ in csv.reader(io.StringIO(record))}
    modules = {str(p.relative_to(package)): sha(p) for p in package.rglob("*.py")}
    native = sha(Path(_native.__file__))
    present = dict(modules, **{Path(_native.__file__).name: native})
    if (package.resolve() != Path(dist.locate_file("oeis_learn")).resolve()
            or any(name.startswith("oeis_learn/") and name.endswith(".py")
                   and name.split("/", 1)[1] not in present for name in members)):
        raise ValueError("missing or shadowed wheel module")
    for name, checksum in present.items():
        encoded = base64.urlsafe_b64encode(bytes.fromhex(checksum)).rstrip(b"=").decode()
        if members.get("oeis_learn/"+name) != "sha256="+encoded:
            raise ValueError("installed bytes differ from wheel record")
    hardware = {"accelerator": accelerator}
    if accelerator == "hip":
        if not torch.version.hip or not torch.cuda.is_available():
            raise ValueError("HIP requested but unavailable")
        device = torch.cuda.get_device_properties(0)
        hardware.update(hip=torch.version.hip, name=device.name, architecture=getattr(device, "gcnArchName", None),
                        memory=device.total_memory)
    with closing(_native.Store("")) as db:
        options = sorted(r[0] for r in db.execute("PRAGMA compile_options"))
        sqlite = db.execute("SELECT sqlite_version()").fetchone()[0]
    return dict(revision=_native.build_revision(), native=native, record=hashlib.sha256(record.encode()).hexdigest(),
                modules=modules, sqlite=sqlite, options=options, guest=hashlib.sha256(bytes(_native.guest_bytes())).hexdigest(),
                python=sys.version, torch=torch.__version__, z3=version("z3-solver"), hardware=hardware)


def checked_build():
    from oeis_learn.evidence_parquet import backend
    pyarrow = backend()

    build = installed_build("cpu")
    if os.getenv("OEIS_CODE_REVISION", build["revision"]) != build["revision"]:
        raise ValueError("installed comparison wheel differs from checkout")
    return dict(build=build, pyarrow=pyarrow.__version__, image=os.environ.get("OEIS_IMAGE_DIGEST"))


def drivers():
    root = Path(__file__).resolve().parent
    names = ("migrate_storage.py", "storage_runtime.py", "migrate-storage.sh", "storage-runtime.sh")
    files = {name: hashlib.sha256((root/name).read_bytes()).hexdigest() for name in names}
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    if os.environ.get("OEIS_DRIVER_DIGEST", digest) != digest:
        raise ValueError("migration drivers differ from the selected image")
    return files


def monitor(output, case=None, command=None, env=None, *, migration=None):
    """Show liveness for a local child or a container log piped through the host."""
    started = time.monotonic()
    stage = f"{case} | building fixture" if case else "Opening stopped format-6 comparison"
    if migration:
        stage = f"{migration} | opening stopped format-6 publication"
    labels = (case+" ",) if case else ("Sampling ", "spread ", "reuse ")
    stopped = threading.Event()
    tail = deque(maxlen=12)

    def status(detail=""):
        elapsed = time.monotonic()-started
        free = shutil.disk_usage(output).free/2**30
        print(f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {stage}{detail} | "
              f"elapsed {elapsed:.0f}s, free {free:.1f} GiB", flush=True)

    def heartbeat():
        while not stopped.wait(60):
            if child is None:
                status()
                continue
            try:
                cpu = process(child.pid)[-1]["cpu_s"]
                status(f" | CPU {cpu:.0f}s")
            except OSError:
                status()

    status()
    with ExitStack() as stack:
        child = log = None
        stream = sys.stdin
        if command is not None:
            from scripts.profile_report import process
            log = stack.enter_context((output/"progress.jsonl").open("a"))
            child = stack.enter_context(subprocess.Popen(command, env=env, text=True,
                                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT))
            stream = child.stdout
        timer = threading.Thread(target=heartbeat)
        timer.start()
        try:
            for line in stream:
                if line.startswith(labels):
                    stage = line.strip()
                    status()
                    row = {}
                else:
                    try:
                        row = json.loads(line)
                    except ValueError:
                        row = None
                    if not isinstance(row, dict) or "phase" not in row:
                        tail.append(line)
                        print(line, end="", flush=True)
                        continue
                    if migration:
                        stage = f"{migration} | {row['phase']}"
                        for unit in ("events", "bytes", "entries", "templates"):
                            if type(row.get(unit)) is int:
                                stage += f" {row[unit]:,}"
                                if row.get("total_" + unit):
                                    stage += f"/{row['total_' + unit]:,}"
                                stage += " " + unit
                                if unit + "_per_s" in row:
                                    stage += f", {row[unit + '_per_s']:,} {unit}/s"
                                break
                        if "phase_eta_s" in row:
                            stage += f", ~{row['phase_eta_s']}s left in phase"
                        if "last_committed_ordinal" in row:
                            stage += f" | committed {row['last_committed_ordinal']:,}"
                        status()
                    elif type(row.get("events")) is int:
                        detail = f" | {row['phase']} {row['events']:,}"
                        if row.get("total_events"):
                            detail += f"/{row['total_events']:,}"
                        if "events_per_s" in row:
                            detail += f", {row['events_per_s']} events/s"
                        if "phase_eta_s" in row:
                            detail += f", ~{row['phase_eta_s']}s left in phase"
                        status(detail)
                if log is not None:
                    print(json.dumps(dict(case=case, stage=stage, seconds=time.monotonic()-started,
                                          progress=row)), file=log, flush=True)
            if child is not None and child.wait():
                raise RuntimeError(f"{stage} exited {child.returncode}\n{''.join(tail)}")
        finally:
            stopped.set()
            timer.join()


if __name__ == "__main__":
    if sys.argv[1:] == ["--digest"]:
        print(hashlib.sha256(json.dumps(drivers(), sort_keys=True).encode()).hexdigest())
    else:
        monitor(Path(sys.argv[1]), migration=sys.argv[2])
