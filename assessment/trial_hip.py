"""Host orchestration only. The trainer and its dependencies stay inside Podman."""

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from math import ceil
from pathlib import Path
from types import SimpleNamespace

from scripts import profile_capture as host
from scripts import validate_005_hip as hip

from .sampler_files import file_digest, write_json
from .sampler_workstation import image_id
from .trial_records import digest, freeze
from .trial_review import (
    HEX,
    check_brackets,
    check_identity,
    check_metrics,
    read,
    write_archive,
)
from .trial_workstation import (
    ROOT,
    Disrupted,
    Source,
    attempt_path,
    budget,
    execute,
    profile,
    recover_workspace,
    workspace,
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
    with workspace(root, "build") as path:
        with subprocess.Popen(
            ["git", "-C", str(ROOT), "archive", revision], stdout=subprocess.PIPE
        ) as gitproc:
            subprocess.run(["tar", "-x", "-C", str(path)], stdin=gitproc.stdout, check=True)
            if gitproc.wait():
                raise ValueError("missing build object")
        yield path


def estimate(plan, total, tested, catalog=0):
    """Price the read, write and verification of every private copy inside its arm."""
    rate = plan["copy_rate"]
    copies = len(plan["panels"]) * plan["attempts"] + 2 * len(plan["contrasts"]) * (
        len(plan["orders"]) + plan["replacements"]
    )
    # Off, diagnostic and both admission loads start with independent caches.
    extra = (2 + len(plan["audit_loads"])) * tested
    copy = ceil((3 * total + 2 * extra) / rate)
    seal = ceil((total + catalog) / rate)
    closing = max(300, 120 + 2 * seal)
    if copy >= plan["arm_seconds"] or closing + seal > plan["overhead"] or budget(plan) > plan["wall"]:
        raise Disrupted("verified copies or closing verification exceed the frozen schedule")
    return dict(
        copy=copy,
        copies=copies,
        copy_total=copy * copies,
        seal=seal,
        closing=closing,
        scratch=2 * total + extra + (4 << 30),
        reserve=plan["reserve_bytes"],
    )


class Progress:
    def __init__(self, root, plan, start):
        self.root = root
        self.start = start
        self.deadline = self.start + plan["wall"]
        self.last = "none"
        self.note = "initializing"
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self.report, daemon=True)
        self.reserve = 300
        self.free = plan["reserve_bytes"]
        self.scratch = 0

    def left(self):
        return self.deadline - time.monotonic()

    def allow(self, seconds):
        if seconds <= 0 or self.left() < seconds + self.reserve:
            raise Disrupted("insufficient time for arm and closing verification")
        return seconds

    def alarm(self, seconds):
        if seconds <= 0:
            raise hip.ValidationBudget("wall budget elapsed")
        signal.setitimer(signal.ITIMER_REAL, seconds)

    def check_space(self):
        try:
            if hip.output_bytes(self.root) > self.scratch:
                raise Disrupted("scratch limit exceeded")
            host.space(self.root, self.free)
        except FileNotFoundError:
            # A copy was retired during the scan. Recheck on the next tick.
            return
        except OSError as exc:
            raise Disrupted("scratch reserve exhausted") from exc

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
        previous = time.monotonic()
        while not self.stop.wait(1):
            try:
                self.check_space()
            except Disrupted:
                if not self.stop.is_set():
                    os.kill(os.getpid(), signal.SIGUSR1)
                return
            if time.monotonic() - previous >= 30:
                self.show()
                previous = time.monotonic()

    def close(self):
        self.stop.set()
        if self.thread.ident is not None:
            self.thread.join()


def recover_guests(root):
    """Require independent evidence of ownership before stopping a guest."""
    paths = [*root.glob("attempts/*/*/guest.cid"), *root.glob("probe-*.cid")]
    if not paths and not (root / "workspace.json").exists():
        return
    owned = set(
        subprocess.check_output(
            ["podman", "ps", "--no-trunc", "-q", "--filter", f"label={hip.CONTAINER_LABEL}={root}"],
            text=True,
            timeout=20,
        ).split()
    )
    recorded = {path.read_text().strip() for path in paths}
    if not owned <= recorded or any(not HEX.fullmatch(cid) for cid in recorded):
        raise Disrupted("unresolved guest ownership, inspect Podman before resuming")
    for cid in owned:
        subprocess.run(["podman", "stop", "--time", "20", cid], check=True, timeout=45)
    hip.check_containers(paths)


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
        if (
            data["signature"] != digest(data["brackets"])
            or sum(sum(r["idle"]) + r["compute"] + r["copy"] for r in data["brackets"]) > data["ns"]
        ):
            raise ValueError("inconsistent pressure measurement")
    else:
        check_metrics(dict(data, **arm), plan)


def guest(source, seal, render, images, plan, progress, rows, arm, path):
    name = arm["name"]
    progress.show(f"preparing {name} | {arm['build']}")
    bound = plan["panel_seconds" if arm["role"] == "panel" else "arm_seconds"]
    deadline = time.monotonic() + progress.allow(bound)
    progress.check_space()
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
    from .trial_replay import opening

    proof = dict(
        controller=plan["reader"],
        opening=digest(opening(source.state)),
        history=digest(seal["identity"]),
        cases=rows[0]["signature"] if name != "capture" else None,
    )
    write_json(path / "opening.json", proof)
    mounts.extend(["--volume", f"{path}/opening.json:/opening.json:ro"])
    try:
        with source.clone(seal, progress.allow(deadline - time.monotonic())) as clone:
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
                        timeout=progress.allow(deadline - time.monotonic()),
                    )
                except subprocess.TimeoutExpired as e:
                    raise RuntimeError(f"arm {name} exceeded hard limit") from e
                except hip.ValidationBudget as e:
                    raise Disrupted(str(e)) from e
                finally:
                    if cid.exists():
                        if sys.exc_info()[0] is not None:
                            recover_guests(source.root)
                        else:
                            hip.check_containers([cid])
            if result.returncode in (125, 126, 127):
                raise Disrupted(f"Podman failed, inspect {path / 'guest.log'}")
            result.check_returncode()
            data = json.loads((dest / "measurement.json").read_bytes())
    except (OSError, hip.IncompleteEvidence, hip.ValidationBudget) as e:
        raise Disrupted(str(e)) from e
    if any(data["identity"][k] != proof[k] for k in ("opening", "history")):
        raise ValueError("unsealed guest identity")
    validate_measurement(data, arm, plan)
    checked = dict(data, **arm)
    check_identity(checked, checked if name == "capture" else rows[0], plan)
    if name == "capture" and data["signature"] != file_digest(dest / "cases.json"):
        raise ValueError("capture signature mismatch")
    progress.check_space()
    progress.last = name
    return data


def screen(state, catalog, root, plan):
    start = time.monotonic()
    with hip.limits(plan["wall"] - 30):
        revision = pins(plan)
        selected, _ = profile()["source_files"](state)
        catalog = (catalog or selected).expanduser().absolute()
        render = Path(os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve()
        if not hip.device_available(render):
            raise ValueError("selected HIP device is unavailable")
        source = Source(state, catalog, root)
        quota = Path("/sys/fs/cgroup/cpu.max")
        machine = dict(
            node=platform.node(),
            release=platform.release(),
            cpu=os.cpu_count(),
            quota=quota.read_text().strip() if quota.exists() else None,
            render=str(render),
            podman=subprocess.check_output(["podman", "--version"], text=True, timeout=30).strip(),
            runtime=subprocess.check_output(
                ["podman", "info", "--format", "{{json .Host.OCIRuntime}}"], text=True, timeout=30
            ).strip(),
        )
        with hip.device_lock(render), source.lock():
            return locked_screen(source, plan, revision, machine, render, Progress(root, plan, start))


def locked_screen(source, plan, revision, machine, render, progress):
    root = source.root
    if (root / "invalid.json").exists():
        raise ValueError("source changed during an earlier attempt, use a fresh output")
    images = dict(host=digest(machine), controller=plan["reader"])
    rows = []
    seal = identity = reason = None
    verified = False

    def log_failure(exc):
        with (root / "failure.log").open("a") as log:
            traceback.print_exc(file=log)
        print(f"Stopped | {exc} | see {root / 'failure.log'}", flush=True)

    try:
        recover_guests(root)
        recover_workspace(root)
        _, files = profile()["source_files"](source.state)
        total = sum(p.stat().st_size for p in files)
        tested = sum(p.stat().st_size for p in files if p.name.startswith("tested-v2.sqlite"))
        catalog = sum(p.stat().st_size for p in source.catalog.rglob("*") if p.is_file())
        price = estimate(plan, total, tested, catalog)
        progress.reserve = price["closing"]
        progress.scratch = price["scratch"]
        print(f"Read-only source {source.state} | catalog {source.catalog} | output {root}", flush=True)
        print(
            f"Up to {price['copies']} copies at ~{price['copy']}s each inside arm limits | "
            f"seal ~{price['seal']}s | closing reserve >= {price['closing']}s | "
            f"scratch limit {price['scratch'] / 2**30:.1f} GiB plus {progress.free / 2**30:.1f} GiB free",
            flush=True,
        )
        progress.alarm(progress.left() - progress.reserve)
        progress.check_space()
        host.space(root, price["scratch"] + progress.free - hip.output_bytes(root))
        progress.thread.start()
        progress.show("sealing stopped source and catalog")
        began = time.monotonic()
        seal = source.seal()
        progress.reserve = max(progress.reserve, 2 * (time.monotonic() - began) + 120)
        progress.alarm(progress.left() - progress.reserve)
        identity = freeze(
            root / "manifest.json",
            dict(controller=revision, plan=plan, source=digest(seal), host=machine, budget=price),
        )["id"]
        progress.last = "opening seal"
        (root / "pin").mkdir(exist_ok=True)
        images.update(prepare(source, render, plan, progress))

        def collect(arm, path):
            return guest(source, seal, render, images, plan, progress, rows, arm, path)

        execute(root, plan, digest([identity, images]), collect, rows=rows)
        for r in rows:
            if r["status"] == "crash":
                print(f"Failed {r['name']} | inspect {attempt_path(root, r)}", flush=True)
        progress.check_space()
    except BaseException as exc:
        reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "collection"
        log_failure(exc)
        if "fresh output" in str(exc):
            write_json(root / "invalid.json", dict(reason="incompatible or exhausted"))
        if isinstance(exc, KeyboardInterrupt):
            raise
    finally:
        progress.close()
        if seal is not None:
            progress.show("rechecking stopped source")
            try:
                progress.alarm(progress.left() - 30)
                verified = source.seal() == seal and pins(plan) == revision
                if not verified:
                    reason = "drift"
                    write_json(root / "invalid.json", dict(reason=reason))
            except (Exception, KeyboardInterrupt) as exc:
                reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "collection"
                log_failure(exc)
        progress.alarm(progress.left())
        if identity is not None or "pending" in json.loads((root / "manifest.json").read_bytes()):
            write_archive(
                root,
                plan,
                rows,
                verified and reason is None,
                identity or digest(plan),
                builds=images,
                reason=reason,
            )
    if reason == "interrupted":
        raise KeyboardInterrupt
    if reason:
        return False
    progress.show("review written")
    return read(root / "review.zip")["complete"]
