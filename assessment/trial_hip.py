"""Host orchestration only. The trainer and its dependencies stay inside Podman."""

import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from scripts import profile_capture as host
from scripts import validate_005_hip as hip

from .sampler_files import write_json
from .sampler_workstation import image_id
from .trial_records import digest, freeze
from .trial_review import HEX, check_brackets, check_metrics, read, write_archive
from .trial_workstation import (
    ROOT,
    Disrupted,
    Source,
    attempt_path,
    budget,
    execute,
    profile,
)


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True).strip()


def pins(plan):
    if git("status", "--porcelain"):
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
    with tempfile.TemporaryDirectory(dir=root, prefix="build-") as folder:
        path = Path(folder)
        with subprocess.Popen(
            ["git", "-C", str(ROOT), "archive", revision], stdout=subprocess.PIPE
        ) as gitproc:
            subprocess.run(["tar", "-x", "-C", str(path)], stdin=gitproc.stdout, check=True)
            if gitproc.wait():
                raise ValueError("missing build object")
        yield path


class Progress:
    def __init__(self, root, plan):
        self.root = root
        self.start = time.monotonic()
        self.deadline = self.start + plan["wall"]
        self.last = "none"
        self.note = "initializing"
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.report, daemon=True)
        self.thread.start()

    def left(self):
        return self.deadline - time.monotonic()

    def show(self, note=None):
        if note:
            self.note = note
        print(
            f"[{time.strftime('%H:%M:%S', time.gmtime())} UTC] {self.note} | last complete {self.last}"
            f" | elapsed {time.monotonic() - self.start:.0f}s, wall left {self.left():.0f}s"
            f" | free {shutil.disk_usage(self.root).free / 2**30:.1f} GiB",
            flush=True,
        )

    def report(self):
        while not self.stop.wait(30):
            self.show()

    def close(self):
        self.stop.set()
        self.thread.join()


def prepare(source, render, plan, progress):
    images = {}
    probe = None
    args = SimpleNamespace(output=source.root, catalog=source.catalog, render=render)
    hip.require_idle(render, source.root)
    for name, rev in plan["builds"].items():
        progress.show(f"checking image {name} {rev[:12]}")
        with checkout(source.root, rev) as build:
            images[name] = image_id(rev, build)
        current = hip.probe_device(args, ROOT, source.root / "pin", images[name], rev)
        if probe is not None and current != probe:
            raise ValueError("installed devices, guest, policy or libraries differ")
        probe = current
        progress.last = "image " + name
    if len(set(images.values())) != len(images):
        raise ValueError("images with distinct revisions share an ID")
    freeze(source.root / "builds.json", dict(images=images, probe=probe))
    return dict({k: v.removeprefix("sha256:") for k, v in images.items()}, probe=digest(probe))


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
    else:
        check_metrics(dict(data, **arm), plan)


def guest(source, seal, render, images, plan, progress, rows, arm, path):
    name = arm["name"]
    progress.show(f"preparing {name} | {arm['build']}")
    bound = plan["panel_seconds" if arm["role"] == "panel" else "arm_seconds"]
    if progress.left() < bound + 1800:
        raise Disrupted("insufficient time for arm and final source verification")
    try:
        hip.require_idle(render, source.root)
        host.space(
            source.root,
            plan["reserve_bytes"] + sum(x["size"] for x in seal["identity"]["files"].values()),
        )
    except Exception as e:
        raise Disrupted(str(e)) from e
    build = arm["build"]
    image = "sha256:" + images[{"allocation": "R", "allocationKB": "KB"}.get(build, build)]
    cid = path / "guest.cid"
    dest = path / "result"
    dest.mkdir()
    mounts = ["--volume", f"{ROOT}/scripts:/trial/scripts:ro", "--volume", f"{dest}:/result:rw"]
    if name != "capture":
        if not rows or rows[0]["status"] != "ok":
            raise Disrupted("missing reference capture")
        inputs = attempt_path(source.root, rows[0]) / "result"
        mounts.extend(["--volume", f"{inputs}:/inputs:ro"])
    try:
        with source.clone(seal) as clone:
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
            progress.show(f"measuring {name} | {build}")
            with (path / "guest.log").open("wb") as log:
                try:
                    result = subprocess.run(
                        cmd,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=min(bound, progress.left() - 1800),
                    )
                except subprocess.TimeoutExpired as e:
                    raise RuntimeError(f"arm {name} exceeded hard limit") from e
                except hip.ValidationBudget as e:
                    raise Disrupted(str(e)) from e
                finally:
                    if cid.exists():
                        # Do not let a killed client orphan a guest on a disposable copy.
                        # Only select containers by the command's private ownership label.
                        if sys.exc_info()[0] is not None:
                            owned = subprocess.check_output(
                                [
                                    "podman",
                                    "ps",
                                    "--no-trunc",
                                    "-q",
                                    "--filter",
                                    f"label={hip.CONTAINER_LABEL}={source.root}",
                                ],
                                text=True,
                                timeout=20,
                            ).split()
                            if cid.read_text().strip() in owned:
                                subprocess.run(
                                    ["podman", "stop", "--time", "20", cid.read_text().strip()],
                                    check=True,
                                    timeout=45,
                                    stdout=log,
                                    stderr=subprocess.STDOUT,
                                )
                        hip.check_containers([cid])
            if result.returncode in (125, 126, 127):
                raise Disrupted(f"Podman failed, inspect {path / 'guest.log'}")
            result.check_returncode()
            data = json.loads((dest / "measurement.json").read_bytes())
    except (OSError, hip.IncompleteEvidence, hip.ValidationBudget) as e:
        raise Disrupted(str(e)) from e
    validate_measurement(data, arm, plan)
    progress.last = name
    return data


def screen(state, catalog, root, plan):
    revision = pins(plan)
    selected, _ = profile()["source_files"](state)
    catalog = (catalog or selected).expanduser().absolute()
    render = Path(os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve()
    if not hip.device_available(render):
        raise ValueError("selected HIP device is unavailable")
    if budget(plan) > plan["wall"]:
        raise ValueError("schedule exceeds hard limit")
    source = Source(state, catalog, root)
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
    with hip.device_lock(render), source.lock():
        progress = Progress(root, plan)
        try:
            progress.show("sealing stopped source and catalog")
            print(f"Read-only source {state} | catalog {catalog} | output {root}", flush=True)
            seal = source.seal()
            identity = freeze(
                root / "manifest.json",
                dict(controller=revision, plan=plan, source=digest(seal), host=machine),
            )
            if (root / "invalid.json").exists():
                raise ValueError("source changed during an earlier attempt, use a fresh output")
            images = dict(host=digest(machine), controller=digest(revision))
            rows = []
            reason = None
            verified = False
            try:
                with hip.limits(max(1, progress.left() - 1800)):
                    total = sum(f["size"] for f in seal["identity"]["files"].values())
                    progress.show(f"checking space for {2 * total / 2**30:.1f} GiB plus reserve")
                    host.space(root, 2 * total + plan["reserve_bytes"])
                    (root / "pin").mkdir(exist_ok=True)
                    images.update(prepare(source, render, plan, progress))

                    def collect(a, path):
                        return guest(source, seal, render, images, plan, progress, rows, a, path)

                    execute(root, plan, digest([identity["id"], images]), collect, rows=rows)
                    for r in rows:
                        if r["status"] == "crash":
                            print(f"Failed {r['name']} | inspect {attempt_path(root, r)}", flush=True)
            except BaseException as exc:
                reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "collection"
                (root / "failure.log").write_text(traceback.format_exc())
                if reason == "interrupted":
                    raise
                print(f"Collection stopped | {exc} | see {root / 'failure.log'}", flush=True)
            finally:
                progress.show("rechecking stopped source")
                try:
                    verified = source.seal() == seal and pins(plan) == revision
                finally:
                    if not verified:
                        reason = "drift"
                        write_json(root / "invalid.json", dict(reason=reason))
                    write_archive(
                        root,
                        plan,
                        rows,
                        verified and reason is None,
                        identity["id"],
                        builds=images,
                        reason=reason,
                    )
            progress.show("review written")
            return read(root / "review.zip")["complete"]
        finally:
            progress.close()
