"""Host-only ownership and restart protocol for isolated profile attempts."""
from contextlib import closing, contextmanager, suppress
import fcntl
import hashlib
import json
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
from tempfile import NamedTemporaryFile
import time
import traceback

ROOT = Path(__file__).resolve().parents[1]
STAGES = ("prepare", "restore", "warmup", "measure", "save", "validate", "seal")
TERMINAL = ("completed", "limited", "failed", "interrupted")


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write(path, data):
    """Publish a complete JSON record durably before the next stage can start."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=path.name + ".", suffix=".pending", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(json.dumps(data, sort_keys=True, indent=2, allow_nan=False).encode() + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def catalog_identity(root):
    """Seal every mounted object and committed index page, including WAL contents."""
    if not (root / "inventory.sqlite").is_file():
        raise ValueError("catalog inventory.sqlite is missing")
    seal = hashlib.sha256()
    objects = 0

    def unreadable(error):
        raise error

    for base, dirs, files in os.walk(root, onerror=unreadable):
        dirs.sort()
        if any((Path(base) / name).is_symlink() for name in dirs):
            raise ValueError("unexpected directory link in catalog")
        for name in sorted(files):
            path = Path(base) / name
            relative = path.relative_to(root).as_posix()
            if relative == "inventory.sqlite-shm":
                continue  # SQLite shared memory contains transient index and lock state.
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"unexpected catalog object {relative}")
            seal.update(json.dumps([relative, file_digest(path)]).encode())
            objects += 1
    return dict(objects=objects, sha256=seal.hexdigest())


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
                size=path.stat().st_size, sha256=file_digest(path))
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
    if (state / "archive.sqlite").exists() or not (state / "recovery").is_dir():
        raise ValueError("Expected a stopped publication. Use migrate --preview on a format-6 save first")
    guard = state / "publisher.lock"
    if (not catalog.is_dir() or any(p.is_symlink() or p.resolve() != p.absolute() for p in roots)
            or any(x.is_relative_to(y) for i, x in enumerate(roots) for j, y in enumerate(roots) if i != j)
            or guard.is_symlink()):
        raise ValueError("Expected disjoint, unredirected output, state and catalog")
    with guard.open("rb") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ValueError("Stop training before benchmarking this checkpoint") from exc
        # An interrupt while sealing a large catalog can leave just the
        # empty directory. It contains no attempts or evidence to mix.
        if out.exists() and not (out / "manifest.json").is_file() and any(out.iterdir()):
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
            # The host can hold the same inventory lock as the learner
            # without importing its native extension or torch.
            inventory = os.open(state / "recovery", os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(inventory, fcntl.LOCK_SH)
                yield
            finally:
                os.close(inventory)
        finally:
            os.close(fd)


def files_digest(state, files):
    return {p.relative_to(state).as_posix(): dict(size=p.stat().st_size, sha256=file_digest(p))
            for p in files}


def source_identity(state, catalog, files, *, current=None):
    launch = state / "launch.json"
    source = dict(state=str(state), root=str(catalog), catalog=catalog_identity(catalog),
                  launch=file_digest(launch) if launch.exists() else None,
                  files=files_digest(state, files))
    identity, required = current or current_inputs(state)
    if not set(required).issubset(files):
        raise ValueError("Current generation changed before profile lock")
    # Record skipped generations separately from the accepted pair's identity.
    if "recovery_warnings" in identity:
        identity = dict(identity)
        source["recovery_warnings"] = identity.pop("recovery_warnings")
    source["publication"] = identity
    return source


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


RECOVERY_REASONS = ("ambiguous", "parent", "optimizer", "step history", "membership", "learner",
                    "pin", "work segment", "recovery range", "catalog cursor", "summary", "digest")


def selection(source):
    """Preserve the selected generation and allowlisted rejection categories only."""
    if "publication" not in source:
        return None
    selected = source["publication"]["generation"]
    skipped = [dict(generation=row["generation"],
                    reason=row["reason"] if row.get("reason") in RECOVERY_REASONS else "inconsistent checkpoint")
               for row in source.get("recovery_warnings", ())]
    if (type(selected) is not int or selected < 0 or any(
            type(row["generation"]) is not int or row["generation"] <= selected for row in skipped)):
        raise ValueError("Invalid generation decision")
    return dict(selected=selected, skipped=skipped)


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
    if decision := selection(profile["inputs"].get("source", {})):
        summary["generation_decision"] = decision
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
        self.info = {"reason": "targets", "mapping_failures": 0}
        self.failed = False
        self.requested_stop = False
        self.end = None
        self.symbol_root = None
        self.samples = None

    def failure(self, reason, error=None):
        self.failed = True
        self.info["reason"] = reason
        print("perf", reason, error or "", file=self.log, flush=True)

    def update(self, stage):
        if self.failed or self.end:
            return
        if stage == "save":
            self.stop()
            self.symbolize()
            return
        if stage != "measure":
            return
        if self.proc is not None and self.proc.poll() is not None:
            self.failure("record_exit", self.proc.returncode)
            return
        step = "targets"
        try:
            targets = json.loads((self.folder / "native/targets.json").read_text())
            cid = self.folder / "container.id"
            candidates = targets.keys()
            if cid.exists():
                step = "container"
                rows = subprocess.check_output(["podman", "top", cid.read_text().strip(), "hpid"],
                                               text=True, timeout=5).splitlines()[1:]
                candidates = [str(int(s)) for s in rows]
            step = "mapping"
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
                step = "record_start"
                self.info.update(targets=len(targets), attached=len(roles))
                self.start = time.monotonic_ns()
                self.proc = subprocess.Popen(["perf", "record", "-o", str(self.data), "-e", "cpu-clock:u",
                    "-F", "99", "-g", "-p", ",".join(roles)], stdout=self.log, stderr=self.log, start_new_session=True)
                self.info["reason"] = "recording"
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if step == "record_start":
                self.failure(step, error)
            else:
                # A target snapshot or container listing can race a restart.
                # Retry verified mappings without losing an existing recording.
                if not self.proc:
                    self.info["reason"] = step
                self.info["mapping_failures"] += 1
                if self.info["mapping_failures"] == 1:
                    print("perf", step, error, file=self.log, flush=True)

    def stop(self):
        if self.proc is None or self.end:
            return
        self.end = time.monotonic_ns()
        if self.proc.poll() is None:
            with suppress(ProcessLookupError):
                self.proc.send_signal(signal.SIGINT)
                self.requested_stop = True
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait()
                self.failure("record_timeout")
        elif not self.failed:
            self.failure("record_exit", self.proc.returncode)
        self.info["record_exit"] = self.proc.returncode

    def symbolize(self):
        """Use the live container's filesystem before the disposable image exits."""
        if self.samples is not None or self.failed or not self.proc:
            return
        code = self.proc.returncode
        if code and not (self.requested_stop and code in (-signal.SIGINT, 128+signal.SIGINT)):
            self.failure("record_exit", code)
            return
        import profile_report
        try:
            if not self.data.is_file() or not self.data.stat().st_size:
                self.failure("empty_recording")
                return
            self.info["record_bytes"] = self.data.stat().st_size
            path = self.folder / "perf.txt"
            with path.open("w") as out:
                root = ["--symfs", self.symbol_root] if self.symbol_root else []
                # perf script emits symbol and DSO fields only alongside the IP.
                subprocess.run(["perf", "script", "-G", "--show-lost-events", *root,
                                "-i", str(self.data), "-F", "pid,period,ip,sym,dso"],
                               stdout=out, stderr=self.log, check=True, timeout=90)
            with path.open(errors="replace") as rows:
                self.samples = profile_report.native_sites(rows, self.roles)
            self.info["reason"] = "sampled" if self.samples["sampled_ns"] else "no_samples"
        except subprocess.TimeoutExpired as error:
            self.failure("script_timeout", error)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            if isinstance(error, subprocess.CalledProcessError):
                self.info["script_exit"] = error.returncode
            self.failure("script", error)

    def reduce(self, result):
        self.symbolize()
        if self.failed:
            # Only export a fixed diagnostic code. Raw perf output stays local.
            with suppress(OSError):
                with (self.folder / "supervisor.log").open("rb") as stream:
                    stream.seek(max(0, os.fstat(stream.fileno()).st_size-65536))
                    tail = stream.read(65536).lower()
                if any(hint in tail for hint in (b"perf_event_paranoid", b"permission denied",
                                                  b"operation not permitted", b"no permission")):
                    self.info["permission_hint"] = 1
        result["perf"] = self.info
        if self.samples:
            evidence = self.samples
            result["native"] = dict(evidence, start_ns=self.start, end_ns=self.end,
                                    mapped_processes=len(self.roles))
            if (not evidence["sampled_ns"] or evidence["lost_records"] or
                    self.info.get("attached") != self.info.get("targets")):
                result["limitations"].append("limited perf coverage")
        else:
            result["limitations"].append("perf unavailable")


def current_inputs(state, image=None):
    """Use the learner's selector. A HIP host need only have the standard library."""
    if image is None:
        warnings = []
        record, files = committed_files(state, warnings=warnings)
        identity = current_identity(state, record)
        if warnings:
            identity["recovery_warnings"] = warnings
        return identity, files
    tools = Path(__file__).parent.resolve()
    if any(c in str(path) for path in (state, tools) for c in ",\r\n"):
        raise ValueError("Unsupported profile mount")
    # The image already contains torch and the matching recovery implementation.
    # Check the stopped state read-only without exposing any accelerator.
    script = """
import json, sys
from pathlib import Path
sys.path.insert(0, '/tools')
from profile_capture import current_inputs
state = Path('/state')
identity, files = current_inputs(state)
print(json.dumps([identity, [str(p.relative_to(state)) for p in files]]))
"""
    raw = subprocess.check_output([
        "podman", "--runtime=crun", "run", "--rm", "--userns=keep-id", "--network=none",
        "--mount", f"type=bind,src={tools},dst=/tools,readonly",
        "--mount", f"type=bind,src={state},dst=/state,readonly",
        "--entrypoint", "python3", image, "-c", script])
    identity, names = json.loads(raw)
    files = [state / name for name in names]
    if any(not p.is_relative_to(state) or p.is_symlink() or p.resolve() != p.absolute() or not p.is_file()
           for p in files):
        raise ValueError("Indirect profile input")
    return identity, files


def _review_pins(points, head):
    """Find older work images that a pending operator request must authenticate on restart."""
    import sqlite3
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from oeis_learn import archive_reader, checkpoint_pages, review

    state = points.root.parent
    config = head["inputs"]["configuration"]
    # Read a private mailbox copy so SQLite can replay a journal or rebuild
    # shared memory without writing anything in the stopped source.
    with TemporaryDirectory() as scratch:
        for suffix in ("", "-wal", "-journal"):
            source = state / ("requests.sqlite" + suffix)
            if source.is_symlink() or source.exists() and not source.is_file():
                raise ValueError("Indirect review mailbox")
            if source.is_file():
                shutil.copyfile(source, Path(scratch) / source.name)
            elif not suffix:
                return set()
        with closing(sqlite3.connect(Path(scratch) / "requests.sqlite")) as inbox:
            if not review.exists(inbox, "request_scope"):
                return set()
            pending = inbox.execute("""SELECT id,operation,scope,generation,digest,through
                FROM requests JOIN request_scope USING(id)
                WHERE requested='running' AND snapshot=? AND generation < ?""",
                (config["snapshot"], head["generation"])).fetchall()
    if not pending:
        return set()

    points.head = head
    session = SimpleNamespace(points=points, generation=head["generation"])
    pins = set()
    with (checkpoint_pages.readable(points.root / head["work"], header=head.get("ranges")) as image,
          closing(archive_reader.immutable_image(image)) as db):
        epoch, = db.execute("SELECT epoch FROM discovery_epoch").fetchone()
        jobs, scans = review.exists(db, "review_jobs"), review.exists(db, "review_scans")
        for job, operation, scope, generation, digest, through in pending:
            if jobs and db.execute("SELECT 1 FROM review_jobs WHERE id=? AND state='complete'", (job,)).fetchone():
                continue
            scan = scans and db.execute("SELECT generation,digest,through FROM review_scans WHERE id=?",
                                        (job,)).fetchone()
            if scan and (scope != "once" or scan != (generation, digest, through)):
                continue
            identity = review.review_identity(config, epoch, operation)
            if review._scope_available(session, identity, generation, digest, json.loads(through)):
                pins.add(generation)
    return pins


def committed_files(state, *, warnings=None):
    """Copy the selected pair and the work and ancestry needed by pending reviews."""
    from oeis_learn.state import RecoveryPoints

    directory, prompts = state / "recovery", state / "prompts"
    if directory.is_symlink() or prompts.is_symlink():
        raise ValueError("Redirected recovery or prompt directory")
    points = RecoveryPoints(state)
    record, rejected = points.record()
    if warnings is not None:
        # Never export exception text, local paths or tensor contents.
        for generation, detail in rejected:
            reason = next((s for s in RECOVERY_REASONS if s in detail.lower()), "inconsistent checkpoint")
            warnings.append(dict(generation=generation, reason=reason))
    markers = {}
    for marker in points._records():
        markers.setdefault(int(marker.name[:16]), []).append(marker)
    pins = _review_pins(points, record)
    files = [points.learner_path(record)]
    row = record
    while True:
        generation = row["generation"]
        marker, = markers[generation]
        files.append(marker)
        if row is record or generation in pins:
            files.extend(points.work_paths(row))
            files.extend(points.evidence_paths(row))
            pins.discard(generation)
        if not pins:
            break
        parent = row.get("parent")
        row = points._parent(row, markers.get(parent[0], ())) if parent else None
        if row is None:
            raise ValueError("Changed review ancestry")
    configuration = record["inputs"]["configuration"]
    for folder, key in ((prompts, configuration["visible"]["projection"]),
                        (prompts, configuration["visible"]["digest"])):
        if not re.fullmatch("[0-9a-f]{64}", key):
            raise ValueError("Invalid current segment address")
        path = folder / key
        if path.is_symlink() or not path.is_file() or file_digest(path) != key:
            raise ValueError("Missing or corrupt current segment")
        files.append(path)
    projection, ranges = prompts / "projection.json", prompts / "ranges.json"
    if any(p.is_symlink() or not p.is_file() for p in (projection, ranges)):
        raise ValueError("Missing or redirected projection")
    manifest = json.loads(projection.read_bytes())
    snapshot = manifest.pop("snapshot")
    raw = json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()
    if (snapshot != configuration["snapshot"]
            or hashlib.sha256(b"visible-projection/v1\0" + raw).hexdigest() != snapshot
            or manifest["visible"] != configuration["visible"]["projection"]
            or json.loads(ranges.read_bytes()) != configuration["visible"]):
        raise ValueError("Incomplete or incompatible visible projection")
    return record, list(dict.fromkeys([*files, projection, ranges]))


def current_identity(state, record, *, verification=None):
    """Work and learner digests are both bound by the verified commit marker."""
    from oeis_learn import checkpoint_pages, archive_reader

    work = state / "recovery" / record["work"]
    with (checkpoint_pages.readable(work, header=record.get("ranges")) as path,
          closing(archive_reader.immutable_image(path)) as db):
        work_bytes = path.stat().st_size
        snapshot, epoch, generation = db.execute(
            "SELECT snapshot,epoch,generation FROM discovery_epoch").fetchone()
        status = db.execute("SELECT summary FROM training_status").fetchone()
        if not status:
            raise ValueError("No completed training summary")
        summary = json.loads(status[0])
        if verification and "learning_step" in verification["gauges"]:
            from oeis_learn.training_snapshot import offer_usage
            verification["counters"].update(offer_usage(db, verification))
    if (record["inputs"]["configuration"]["snapshot"] != snapshot
            or summary["save_generation"] != record["generation"]
            or summary["catalog_snapshot"] != snapshot or summary["policy_epoch"] != epoch
            or record["inputs"]["roots"]["generation"] != generation
            or summary["membership_generation"] != generation):
        raise ValueError("Current training publication has stale receipts")
    return dict(generation=record["generation"], checkpoint_digest=record["work"],
                work_bytes=work_bytes, learner_digest=record["learner"], **{k: summary[k] for k in (
                    "catalog_snapshot", "catalog_revision", "policy_epoch", "qualification_policy",
                    "membership_generation", "run_id", "model_version")})


def storage_snapshot(roots, work, *, phase, build, policy, run, catalog, layout, mix):
    """Full independent cut outside timed training. Do not walk cold storage per tick."""
    if __package__:
        from .profile_report import storage_cut
    else:
        from profile_report import storage_cut
    started = time.monotonic_ns()
    cut = storage_cut(roots, work)
    return dict(run=run, build=build, phase=phase, policy=policy, catalog=catalog, layout=layout,
                mix=mix, start_ns=started,
                end_ns=time.monotonic_ns(), **cut)
