"""Host orchestration only. The trainer and its dependencies stay inside Podman."""

import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from scripts import validate_005_hip as hip

from .sampler_files import file_digest, write_json
from .sampler_workstation import image_id
from .trial_builds import PROBE, check_records, expected_flags, package_id, recipe_id
from .trial_records import digest, freeze, measured_status
from .trial_review import (
    HEX,
    check_brackets,
    check_identity,
    check_metrics,
    read,
    write_archive,
)
from .trial_workstation import (
    MILESTONE,
    ROOT,
    Disrupted,
    Source,
    attempt_path,
    execute,
    profile,
    recover_workspace,
    schedule,
    workspace,
)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def pins(plan):
    if plan != schedule("screen") or git("status", "--porcelain"):
        raise ValueError("screen requires a clean checkout")
    revision = git("rev-parse", "HEAD")
    for rev in plan["builds"].values():
        git("cat-file", "-e", rev + "^{commit}")
        git("merge-base", "--is-ancestor", rev, revision)
        for path in ("Dockerfile", ".dockerignore", "pyproject.toml"):
            if git("rev-parse", rev + ":" + path) != git("rev-parse", revision + ":" + path):
                raise ValueError("inconsistent build inputs")
    return revision


@contextmanager
def checkout(root, revision):
    with workspace(root, "build") as path:
        with subprocess.Popen(
            ["git", "-C", str(ROOT), "archive", revision], stdout=subprocess.PIPE
        ) as gitproc:
            subprocess.run(["tar", "-x", "-C", str(path)], stdin=gitproc.stdout, check=True)
            if gitproc.wait():
                raise ValueError("missing build object")
        yield path


class Progress:
    """Manual monitoring. Keep local paths and guest logs out of the archive."""

    def __init__(self, root, start):
        self.root = root
        self.start = self.since = start
        self.last = "none"
        self.note = "initializing"
        self.phase = "host"
        self.current = ""
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.report, daemon=True)

    def arm(self, arm, index, total, attempt, *, reuse=False):
        role = {"r": "reference", "c": "candidate", "panel": "panel"}[arm["role"]]
        pair = "" if role == "panel" else f" pair {arm['pair'] + 1}/3"
        with self.lock:
            self.current = (
                f"{index}/{total} {arm['contrast']}{pair} {role} | "
                f"build {arm['build']} | attempt {attempt} | "
            )
            self.began = time.monotonic()
            if reuse:
                self.finish(arm["name"], measured_status(arm), reuse=True)
            else:
                self.show("preparing", phase="collection")

    def finish(self, name, outcome, *, reuse=False):
        with self.lock:
            if outcome == "ok":
                self.last = name
            self.show(f"reusing {outcome}" if reuse else outcome, phase="collection")
            self.current = ""

    def show(self, note=None, *, phase=None):
        with self.lock:
            now = time.monotonic()
            if phase:
                self.phase = phase
            if note and note != self.note:
                self.note, self.since = note, now
            arm = f", arm {now - self.began:.0f}s" if self.current else ""
            line = (
                f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {self.current}{self.note}"
                f" | stage {now - self.since:.0f}s{arm}, elapsed {now - self.start:.0f}s"
                f" | last complete {self.last} | free {shutil.disk_usage(self.root).free / 2**30:.1f} GiB"
            )
            print(line, flush=True)
            try:
                with (self.root / "progress.log").open("a") as log:
                    print(line, file=log)
            except OSError as exc:
                print(f"Cannot append progress log | {exc}", file=sys.stderr, flush=True)

    def report(self):
        while not self.stop.wait(30):
            self.show()

    def close(self):
        self.stop.set()
        self.thread.join()


def recover_guests(root):
    """Require independent evidence of ownership before stopping a guest."""
    paths = [
        *root.glob("attempts/*/*/guest.cid"),
        *root.glob("attempts/*/*/restart/guest.cid"),
        *root.glob("probe-*.cid"),
    ]
    if not paths and not (root / "workspace.json").exists():
        return
    owned = set(
        subprocess.check_output(
            ["podman", "ps", "--no-trunc", "-q", "--filter", f"label={hip.CONTAINER_LABEL}={root}"],
            text=True,
        ).split()
    )
    recorded = {path.read_text().strip() for path in paths}
    if not owned <= recorded or any(not HEX.fullmatch(cid) for cid in recorded):
        raise Disrupted("unresolved guest ownership, inspect Podman before resuming")
    for cid in owned:
        subprocess.run(["podman", "stop", "--time", "20", cid], check=True)
    hip.check_containers(paths, timeout=None)


def prepare(source, render, plan, progress, revision):
    images = {}
    records = {}
    args = SimpleNamespace(output=source.root, catalog=source.catalog, render=render)
    progress.show("checking device ownership and idle state", phase="device")
    hip.require_idle(render, source.root, wait=progress.show)
    for name, rev in plan["builds"].items():
        progress.show(f"checking image {name} {rev[:12]}", phase="images")
        with checkout(source.root, rev) as build:
            flags = recipe_id(build)
            if flags != expected_flags(plan, name):
                raise ValueError("changed image recipe, lockfile or writer")
            package = package_id(build / "src/oeis_learn")
            image = image_id(rev, build)
        progress.show(f"probing image {name} {rev[:12]}")
        current = hip.probe_device(
            args, ROOT, source.root / "pin", image, rev, timeout=None, program=PROBE
        )
        if current["runtime"]["package"] != package:
            raise ValueError("installed Python package differs from pinned checkout")
        images[name] = image.removeprefix("sha256:")
        records[name] = dict(current, flags=flags, controller=revision, reader=plan["reader"])
        progress.last = "image " + name
    result = dict(images, records=records, probe=digest(records))
    check_records(plan, result)
    freeze(source.root / "builds.json", result)
    return result


def validate_measurement(data, arm, plan):
    # Reject a malformed guest result while its private traceback can still
    # be attached to this attempt. Never strand other arms during ZIP export.
    if (
        not isinstance(data, dict)
        or not all(type(data.get(k)) is int and 0 < data[k] < 2**63 for k in ("ns", "work"))
        or not HEX.fullmatch(data.get("signature", ""))
    ):
        raise ValueError("invalid measurement header")
    if arm["name"] == "pressure":
        if data["work"] != 24:
            raise ValueError("incomplete pressure brackets")
        check_brackets(data["brackets"])
        if (
            data["signature"] != digest(data["brackets"])
            or sum(sum(r["idle"]) + r["compute"] + r["copy"] for r in data["brackets"]) > data["ns"]
        ):
            raise ValueError("inconsistent pressure measurement")
    else:
        check_metrics(dict(data, **arm), plan)


def run_guest(cmd, path, progress):
    """Stream trial milestones, retaining the full output privately for diagnosis."""
    marker = MILESTONE.encode()
    with (path / "guest.log").open("wb", buffering=0) as log:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            try:
                for line in iter(lambda: proc.stdout.readline(65536), b""):
                    log.write(line)
                    if line.startswith(marker):
                        progress.show(line.removeprefix(marker).decode(errors="replace").strip())
                return subprocess.CompletedProcess(cmd, proc.wait())
            except BaseException:
                proc.kill()
                raise


def guest(source, seal, render, images, plan, progress, rows, arm, path):
    name = arm["name"]
    progress.show("checking device ownership and idle state", phase="device")
    try:
        hip.require_idle(render, source.root, wait=progress.show)
    except Exception as e:
        raise Disrupted(str(e)) from e
    build = arm["build"]
    runtime = {"allocation": "R", "allocationKB": "KB"}.get(build, build)
    image = "sha256:" + images[runtime]
    cid = path / "guest.cid"
    dest = path / "result"
    dest.mkdir()
    mounts = [
        "--volume",
        f"{ROOT}/scripts:/trial/scripts:ro",
        "--volume",
        f"{ROOT}/src/oeis_learn/archive_reader.py:/trial/src/oeis_learn/archive_reader.py:ro",
        "--volume",
        f"{dest}:/result:rw",
    ]
    if name != "capture":
        if not rows or rows[0]["status"] != "ok":
            raise Disrupted("missing reference capture")
        inputs = attempt_path(source.root, rows[0]) / "result"
        mounts.extend(["--volume", f"{inputs}:/inputs:ro"])
    from .trial_replay import publication_identity

    progress.show("binding verified publication to private copy", phase="source")
    proof = dict(
        controller=plan["reader"],
        record=images["records"][runtime],
        opening=digest(publication_identity(seal["publication"])),
        history=digest(seal["identity"]),
        cases=rows[0]["signature"] if name != "capture" else None,
    )
    write_json(path / "opening.json", proof)
    mounts.extend(["--volume", f"{path}/opening.json:/opening.json:ro"])
    try:
        progress.show("copying private state", phase="copy")
        with source.clone(seal, report=progress.show) as clone:
            cmd = [
                *hip.podman(render, image, ROOT, source.root / "pin", source.catalog),
                *mounts,
                "--volume",
                f"{clone}:/clone:rw",
                "--label",
                f"{hip.CONTAINER_LABEL}={source.root}",
                "--cidfile",
                str(cid),
                "-e",
                "PYTHONPATH=/trial:/trial/scripts",
                "-e",
                "MKL_NUM_THREADS=1",
                "-e",
                "OPENBLAS_NUM_THREADS=1",
                "-e",
                "OEIS_PHASE_TIMING=summary",
                "-e",
                "OEIS_PROFILE_TRACEBACK=1",
                "--entrypoint",
                "python3",
                image,
                # Avoid importing Torch in every spawned reference worker.
                "-c",
                "from assessment.trial_device import main; main()",
                name,
                build,
                render.name,
            ]
            progress.show(f"starting guest | {path / 'guest.log'}", phase="guest")
            try:
                result = run_guest(cmd, path, progress)
            finally:
                if cid.exists():
                    if sys.exc_info()[0] is not None:
                        recover_guests(source.root)
                    else:
                        hip.check_containers([cid], timeout=None)
            if result.returncode in (125, 126, 127):
                raise Disrupted(f"Podman failed, inspect {path / 'guest.log'}")
            result.check_returncode()
            progress.show("checking guest result and retiring private copy", phase="collection")
            data = json.loads((dest / "measurement.json").read_bytes())
    except (OSError, hip.IncompleteEvidence) as e:
        raise Disrupted(str(e)) from e
    if any(data["identity"][k] != proof[k] for k in ("opening", "history")) or data["identity"][
        "build"
    ] != digest(proof["record"]):
        raise ValueError("unsealed guest identity")
    validate_measurement(data, arm, plan)
    checked = dict(data, **arm)
    check_identity(checked, checked if name == "capture" else rows[0], plan)
    if name == "capture" and data["signature"] != file_digest(dest / "cases.json"):
        raise ValueError("capture signature mismatch")
    return data


def screen(state, catalog, root, plan):
    start = time.monotonic()
    revision = pins(plan)
    selected, _ = profile()["source_files"](state)
    catalog = (catalog or selected).expanduser().absolute()
    render = Path(os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve()
    if not hip.device_available(render):
        raise ValueError("selected HIP device is unavailable")
    source = Source(state, catalog, root)
    with hip.device_lock(render), source.lock():
        progress = Progress(root, start)
        progress.thread.start()
        try:
            return locked_screen(source, plan, revision, render, progress)
        finally:
            progress.close()


def locked_screen(source, plan, revision, render, progress):
    root = source.root
    if (root / "invalid.json").exists():
        raise ValueError("earlier evidence invalid, use a fresh output")
    images = dict(controller=plan["reader"])
    rows = []
    seal = identity = reason = None
    verified = False

    def log_failure(exc):
        with (root / "failure.log").open("a") as log:
            print(f"{progress.current}{progress.note}", file=log)
            traceback.print_exc(file=log)
        progress.show(f"Stopped | {str(exc) or type(exc).__name__} | see {root / 'failure.log'}")

    try:
        progress.show(
            f"checking host | stopped source {source.state} | catalog {source.catalog} | output {root}"
        )
        quota = Path("/sys/fs/cgroup/cpu.max")
        machine = dict(
            node=platform.node(),
            release=platform.release(),
            cpu=os.cpu_count(),
            quota=quota.read_text().strip() if quota.exists() else None,
            render=str(render),
            podman=subprocess.check_output(["podman", "--version"], text=True).strip(),
            runtime=subprocess.check_output(
                ["podman", "info", "--format", "{{json .Host.OCIRuntime}}"], text=True
            ).strip(),
        )
        images["host"] = digest(machine)
        progress.show("checking prior guests and private workspace", phase="recovery")
        recover_guests(root)
        recover_workspace(root)
        progress.show("sealing stopped source and catalog", phase="source")
        seal = source.seal()
        files = seal["identity"]["files"]
        total = sum(v["size"] for v in files.values())
        tested = sum(v["size"] for k, v in files.items() if Path(k).name.startswith("tested-v2.sqlite"))
        extra = (2 + len(plan["audit_loads"])) * tested
        progress.show(
            f"state {total / 2**30:.2f} GiB including tested cache {tested / 2**30:.2f} GiB"
            f" | extra cache copies per paired arm {extra / 2**30:.2f} GiB before reflinks"
        )
        identity = freeze(
            root / "manifest.json",
            dict(controller=revision, plan=plan, source=digest(seal), host=machine),
        )["id"]
        progress.last = "opening seal"
        (root / "pin").mkdir(exist_ok=True)
        progress.show("preparing pinned images", phase="images")
        images.update(prepare(source, render, plan, progress, revision))
        progress.show("checking reusable measurements", phase="collection")

        def collect(arm, path):
            return guest(source, seal, render, images, plan, progress, rows, arm, path)

        execute(root, plan, digest([identity, images]), collect, rows=rows, progress=progress)
        for r in rows:
            if r["status"] == "crash":
                progress.show(f"Failed {r['name']} | inspect {attempt_path(root, r)}")
    except BaseException as exc:
        reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else progress.phase
        log_failure(exc)
        if "fresh output" in str(exc):
            write_json(root / "invalid.json", dict(reason="incompatible"))
        if isinstance(exc, KeyboardInterrupt):
            raise
    finally:
        progress.current = ""
        if seal is not None:
            progress.show("rechecking stopped source", phase="recheck")
            try:
                verified = source.seal() == seal and pins(plan) == revision
                if not verified:
                    reason = "drift"
            except sqlite3.OperationalError as exc:
                # A temporarily locked database does not establish changed inputs.
                reason = "recheck"
                log_failure(exc)
            except (
                ValueError,
                FileNotFoundError,
                NotADirectoryError,
                KeyError,
                sqlite3.DatabaseError,
                subprocess.CalledProcessError,
            ) as exc:
                reason = "drift"
                log_failure(exc)
            except (Exception, KeyboardInterrupt) as exc:
                reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "recheck"
                log_failure(exc)
            if reason == "drift":
                write_json(root / "invalid.json", dict(reason=reason))
                progress.show("source or checkout changed | fresh output required")
        if identity is not None or "pending" in json.loads((root / "manifest.json").read_bytes()):
            progress.show("writing review archive")
            write_archive(
                root,
                plan,
                rows,
                verified and reason is None,
                identity or digest(plan),
                builds=images,
                reason=reason,
            )
            progress.show(f"review written | {reason or 'collected'} | {root / 'review.zip'}")
    if reason == "interrupted":
        raise KeyboardInterrupt
    if reason:
        return False
    return read(root / "review.zip")["complete"]
