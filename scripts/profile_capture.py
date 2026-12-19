"""Host-only ownership and restart protocol for isolated profile attempts."""
from contextlib import contextmanager, suppress
from functools import cache
import fcntl
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import signal
import subprocess
import tempfile
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("prepare", "restore", "warmup", "measure", "save", "validate", "seal")
TERMINAL = ("completed", "limited", "failed", "interrupted")
LANES = ("fast", "solver", "check")


@cache
def helpers():
    return runpy.run_path(str(ROOT / "assessment/sampler_files.py"))


def write(path, data):
    helpers()["write_json"](path, data)


def digest(value):
    return hashlib.sha256(json.dumps(value, allow_nan=False, sort_keys=True,
                                     separators=(",", ":")).encode()).hexdigest()


def manifest(identity):
    return dict(schema=1, id=digest(identity), inputs=identity, created_ns=time.time_ns())


def attempt_key(profile_id, kind, tool=None, split=None, shapes=None):
    return digest([profile_id, kind, tool, split, shapes])


def inventory(directory, *, flush=False):
    records = {}
    folders = [directory]
    for path in sorted(directory.rglob("*")):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("Redirected attempt artifact")
        if path.is_dir():
            folders.append(path)
        if path.is_file() and path != directory / "receipt.json":
            if flush:
                with path.open("rb") as stream:
                    os.fsync(stream.fileno())
            records[path.relative_to(directory).as_posix()] = dict(
                size=path.stat().st_size, sha256=helpers()["file_digest"](path))
    if flush:
        for folder in reversed(folders):
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    return records


class Attempt:
    def __init__(self, root, kind, key):
        self.base = root / "attempts" / kind
        self.base.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.number = 1 + max((int(p.name) for p in self.base.iterdir() if p.name.isdecimal()), default=0)
        self.path = self.base / f"{self.number:04}"
        self.path.mkdir(mode=0o700)
        self.record = dict(kind=kind, key=key, number=self.number, owner=os.getpid(),
                           start_ns=time.monotonic_ns(), stages={})
        self.stage("prepare")

    def stage(self, name):
        stages = self.record["stages"]
        if stages and STAGES.index(name) <= STAGES.index(next(reversed(stages))):
            raise ValueError("Attempt stage did not advance")
        stages[name] = time.monotonic_ns()
        write(self.path / "started.json", self.record)

    def finish(self, status, result, reason=None):
        if status not in TERMINAL or (status == "completed" and not result):
            raise ValueError("Invalid pass outcome")
        if status == "limited" and not (reason or result.get("limitations")):
            raise ValueError("Missing coverage reason")
        reusable = status in ("completed", "limited")
        if reusable:
            self.stage("seal")
        receipt = dict(self.record, status=status, reason=reason, end_ns=time.monotonic_ns(),
                       result=result, artifacts=inventory(self.path, flush=True) if reusable else {})
        write(self.path / "receipt.json", receipt)
        write(self.base / "selected.json", dict(number=self.number, sha256=digest(receipt)))
        return receipt


def reusable(root, kind, key):
    base = root / "attempts" / kind
    try:
        selected = json.loads((base / "selected.json").read_text())
        path = base / f"{int(selected['number']):04}"
        receipt = json.loads((path / "receipt.json").read_text())
        if (receipt["status"] in ("completed", "limited") and receipt["key"] == key
                and receipt["kind"] == kind and selected["sha256"] == digest(receipt)
                and receipt["artifacts"] == inventory(path)):
            return receipt
    except (OSError, TypeError, KeyError, ValueError):
        pass
    return None


def schedule(mode, device):
    if mode == "full":
        return ["system", "python", "native", *(["rocm", "training"] if device == "hip" else []), "calibration"]
    return {"rocm": ["rocm", "training"], "python": ["python", "calibration"]}.get(mode, [mode])


def space(directory, required=0):
    free = shutil.disk_usage(directory).free
    if free < required + 256 * 1024**2:
        raise OSError("Insufficient free space for copy, save and receipts")
    return free


@contextmanager
def locked(state, catalog, out):
    roots = (state, catalog, out)
    if (not catalog.is_dir() or any(p.is_symlink() or p.resolve() != p.absolute() for p in roots)
            or any(x.is_relative_to(y) for i, x in enumerate(roots) for j, y in enumerate(roots) if i != j)
            or (state / "writer.lock").is_symlink()):
        raise ValueError("Expected disjoint, unredirected output, state and catalog")
    with (state / "writer.lock").open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Stop training before benchmarking this checkpoint") from exc
        if out.exists() and not (out / "manifest.json").is_file():
            raise ValueError("Unrelated or incomplete output directory")
        out.mkdir(parents=True, mode=0o700, exist_ok=True)
        fd = os.open(out, os.O_DIRECTORY | os.O_RDONLY)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("Profile already running") from exc
            if any(p.is_symlink() for p in out.rglob("*")):
                raise ValueError("Redirected output")
            yield
        finally:
            os.close(fd)


def files_digest(state, files):
    return {p.relative_to(state).as_posix(): dict(size=p.stat().st_size, sha256=helpers()["file_digest"](p))
            for p in files}


def source_identity(state, catalog, files):
    launch = state / "launch.json"
    return dict(state=str(state), root=str(catalog), catalog=helpers()["catalog_identity"](catalog),
                launch=helpers()["file_digest"](launch) if launch.exists() else None,
                files=files_digest(state, files))


def history(root, kind):
    records = []
    for path in sorted((root / "attempts" / kind).glob("[0-9]*")):
        try:
            receipt = json.loads((path / "receipt.json").read_text())
            status = receipt["status"]
        except (OSError, ValueError, KeyError, TypeError):
            status = "interrupted"
        records.append(dict(attempt=path.name, status=status))
    return records


def execute(root, profile, tools, run):
    """A pass never consumes another pass's mutated learner state."""
    manifest_path = root / "manifest.json"
    if manifest_path.exists():
        existing = json.loads(manifest_path.read_text())
        if existing.get("id") != profile["id"] or existing.get("inputs") != profile["inputs"]:
            raise ValueError("Output belongs to a different profile. Choose a new directory.")
    else:
        write(manifest_path, profile)
    kinds = profile["inputs"]["schedule"]
    results = {}
    summary = dict(profile_id=profile["id"], modes=kinds, passes={}, history={}, results=results,
                   errors={}, cancelled=False, source_verified=False)
    for kind in kinds:
        split = results.get("system", {}).get("split")
        blocked = (kind != "system" and "system" in kinds and not split)
        if kind == "calibration":
            blocked |= not results.get("python")
        if summary["cancelled"] or blocked:
            summary["passes"][kind] = dict(status="interrupted" if summary["cancelled"] else "limited",
                                           reason="cancelled" if summary["cancelled"] else "dependency unavailable")
        else:
            shapes = results.get("python", {}).get("shape_digest") if kind == "calibration" else None
            key = attempt_key(profile["id"], kind, tools.get(kind), split, shapes)
            receipt = reusable(root, kind, key)
            if receipt:
                print(f"{kind} | reusing verified attempt {receipt['number']}", flush=True)
            else:
                attempt = Attempt(root, kind, key)
                try:
                    result = run(attempt, split, results)
                    if not result:
                        raise ValueError("Missing result")
                    if kind != "calibration" and result.get("before"):
                        if results.get("system") and results["system"]["before"] != result["before"]:
                            raise ValueError("Passes recovered different checkpoints")
                        if split and result["split"] != split:
                            raise ValueError("Worker split changed")
                    status = "limited" if result.get("limitations") else "completed"
                    receipt = attempt.finish(status, result)
                except KeyboardInterrupt:
                    summary["cancelled"] = True
                    receipt = attempt.finish("interrupted", {}, "cancelled")
                except (ValueError, OSError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
                    # Keep local tracebacks out of receipts and the portable archive.
                    with suppress(OSError):
                        with (attempt.path / "supervisor.log").open("a") as log:
                            traceback.print_exc(file=log)
                    print(f"{kind} failed | {error}", flush=True)
                    learner_log = attempt.path / kind / "stderr.log"
                    if learner_log.is_file():
                        print(f"{kind} learner log | {learner_log}", flush=True)
                    receipt = attempt.finish("failed", {}, str(error))
            summary["passes"][kind] = {k: v for k, v in receipt.items() if k != "result"}
            if receipt["status"] == "failed":
                summary["errors"][kind] = receipt["reason"]
            elif receipt["result"]:
                results[kind] = receipt["result"]
        summary["history"][kind] = history(root, kind)
        write(root / "summary.json", summary)
    return summary


def supervise(cmd, env, attempt, start, reserve, note):
    """The in-image supervisor observes STOP even while progress is quiet."""
    folder = attempt.path
    kind = attempt.record["kind"]
    attempt.stage("restore" if kind != "calibration" else "measure")
    last = 0
    with (folder / "supervisor.log").open("w") as log:
        perf = Perf(folder, log) if kind == "native" else None
        proc = subprocess.Popen(cmd, env=env, stderr=log, start_new_session=True)
        write(folder / "owner.json", dict(pid=proc.pid, kind=kind))
        try:
            while proc.poll() is None:
                now = time.monotonic()
                if now-last >= 30:
                    free = space(folder, reserve)
                    stamp = folder / kind / "progress.jsonl"
                    age = f"{time.time()-stamp.stat().st_mtime:.0f}s" if stamp.exists() else "pending"
                    stage = next(reversed(attempt.record["stages"]))
                    elapsed = now-attempt.record["stages"][stage]/1e9
                    note(f"{kind} | {stage} {elapsed:.0f}s, total {now-start:.0f}s, "
                         f"last report {age}, free {free/2**30:.1f} GiB")
                    if kind != "calibration" and stamp.exists() and time.time()-stamp.stat().st_mtime > 1900:
                        raise TimeoutError(f"{kind} no live report for over 30 minutes")
                    last = now
                stage_file = folder / kind / "stage"
                if stage_file.exists():
                    stage = stage_file.read_text().strip()
                    if perf:
                        perf.update(stage)
                    if stage in STAGES and stage not in attempt.record["stages"]:
                        attempt.stage(stage)
                with suppress(subprocess.TimeoutExpired):
                    proc.wait(timeout=1)
        except BaseException:
            with suppress(OSError):
                (folder / "STOP").touch()
            with suppress(subprocess.TimeoutExpired):
                proc.wait(timeout=600)
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=30)
            raise
        finally:
            if perf:
                perf.stop()
        if proc.returncode:
            raise ValueError(f"{kind} exit {proc.returncode}. See {folder}/supervisor.log")
        attempt.stage("validate")
        result = json.loads((folder / kind / "result.json").read_text())
        if perf:
            perf.reduce(result)
        return result

def host_roles(targets, candidates, proc=Path("/proc")):
    """Require namespace, inner PID and process birth to agree before attaching."""
    result = {}
    for host in candidates:
        root = proc / str(host)
        with suppress(OSError, ValueError, KeyError, IndexError):
            fields = (root / "stat").read_text().rsplit(")", 1)[1].split()
            ns = (root / "ns/pid").stat().st_ino
            for key in (root / "status").read_text().splitlines():
                if key.startswith("NSpid:"):
                    target = targets[key.split()[-1]]
                    if target["namespace"] == ns and target["start"] == fields[19]:
                        result[str(host)] = target["role"]
    return result


class Perf:
    """Optional host user-time profiling with no system-wide fallback."""
    def __init__(self, folder, log):
        self.folder, self.log = folder, log
        self.data = folder / "perf.data"
        self.proc = None
        self.start = None
        self.roles = {}
        self.failed = False
        self.end = None
        self.symbol_root = None
        self.samples = None

    def update(self, stage):
        if self.failed or self.end:
            return
        if stage == "save":
            self.stop()
            self.symbolize()
            return
        if stage != "measure":
            return
        try:
            targets = json.loads((self.folder / "native/targets.json").read_text())
            cid = self.folder / "container.id"
            candidates = targets.keys()
            if cid.exists():
                rows = subprocess.check_output(["podman", "top", cid.read_text().strip(), "hpid"],
                                               text=True, timeout=5).splitlines()[1:]
                candidates = [str(int(s)) for s in rows]
            roles = host_roles(targets, candidates)
            for pid, role in roles.items():
                if pid in self.roles and self.roles[pid] != role:
                    self.roles[pid] = "unresolved"
                else:
                    self.roles[pid] = role
            if self.proc is None:
                if "coordinator" not in roles.values():
                    raise ValueError("namespace mismatch")
                if cid.exists():
                    pid = next(pid for pid, role in roles.items() if role == "coordinator")
                    self.symbol_root = f"/proc/{pid}/root"
                self.start = time.monotonic_ns()
                self.proc = subprocess.Popen(["perf", "record", "-o", str(self.data), "-e", "cpu-clock:u",
                    "-F", "99", "-g", "-p", ",".join(roles)], stdout=self.log, stderr=self.log, start_new_session=True)
            elif self.proc.poll() is not None:
                self.failed = True
        except (OSError, ValueError, subprocess.SubprocessError):
            self.failed = True

    def stop(self):
        if self.proc is None or self.end:
            return
        self.end = time.monotonic_ns()
        if self.proc.poll() is None:
            with suppress(ProcessLookupError):
                self.proc.send_signal(signal.SIGINT)
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
                self.failed = True

    def symbolize(self):
        """Use the live container's filesystem before the disposable image exits."""
        if self.samples is not None:
            return
        import profile_report
        try:
            if self.failed or not self.proc or self.proc.returncode:
                raise ValueError("perf unavailable")
            path = self.folder / "perf.txt"
            with path.open("w") as out:
                root = ["--symfs", self.symbol_root] if self.symbol_root else []
                subprocess.run(["perf", "script", "--no-call-graph", "--show-lost-events", *root,
                                "-i", str(self.data), "-F", "pid,period,sym"],
                               stdout=out, stderr=self.log, check=True, timeout=90)
            with path.open(errors="replace") as rows:
                self.samples = profile_report.native_sites(rows, self.roles)
        except (OSError, ValueError, subprocess.SubprocessError):
            self.failed = True

    def reduce(self, result):
        self.symbolize()
        if self.samples:
            evidence = self.samples
            result["native"] = dict(evidence, start_ns=self.start, end_ns=self.end,
                                    mapped_processes=len(self.roles))
            if not evidence["sampled_ns"] or evidence["lost_records"]:
                result["limitations"].append("limited perf coverage")
        else:
            result["limitations"].append("perf unavailable")
