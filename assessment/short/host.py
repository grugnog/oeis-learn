"""Standard-library controller for independent workstation screens."""

import json
import os
import subprocess
import sys
import time
import traceback
from contextlib import ExitStack, contextmanager, nullcontext
from pathlib import Path

from scripts import profile_capture as captures
from scripts import validate_005_hip as hip

from ..sampler_files import checkpoint, file_digest, write_json
from ..sampler_workstation import inspect_image, mount
from ..trial_hip import Progress, checkout, git, recover_guests, run_guest
from ..trial_records import digest, freeze
from ..trial_replay import publication_identity
from ..trial_workstation import (
    ROOT,
    Source,
    bootstrap,
    check_paths,
    profile,
    recover_workspace,
    workspace,
)
from . import report

# CPython 3.12 Linux x86_64. Opt-in, disposable comparison images only.
CVC5 = "cvc5==1.4.0 --hash=sha256:dd4f7bf0007f3dadd224415a9a26311b243105996397c256af7bd640c9a9d04e"


def recipe(original, mode):
    if original.count("maturin build --release") != 2 or "FROM scratch AS wheels" not in original:
        raise ValueError("review the changed native wheel recipe")
    data = original.replace(
        "maturin build --release", "maturin build --features pyo3,cache-trial --release"
    )
    if mode == "solver":
        # Use the same native stage as the HIP trial without pulling ROCm or
        # installing Torch. No exposed device for the standalone solver study.
        base = original.split(" AS native", 1)[0]
        data = (
            data.split("FROM scratch AS wheels", 1)[0]
            + f"""
{base}
RUN python3 -m pip install --no-cache-dir z3-solver==5.4.1.0 && \\
    echo '{CVC5}' | python3 -m pip install --no-cache-dir --no-deps --require-hashes -r /dev/stdin
RUN --mount=type=bind,from=native,source=/dist,target=/wheels \\
    python3 -m pip install --no-deps --no-index /wheels/*.whl
ARG OEIS_CODE_REVISION
LABEL org.opencontainers.image.revision="${{OEIS_CODE_REVISION}}"
"""
        )
    elif mode == "combined-solvers":
        data += f"""
RUN echo '{CVC5}' | python3 -m pip install --no-cache-dir --no-deps --only-binary=:all: --require-hashes -r /dev/stdin
RUN python3 -c 'from oeis_learn import _native; import cvc5; assert hasattr(_native, "trial_fit")'
"""
    # Bake the exact assessment code into the private image. No mutable bind
    # of the working tree during a long run.
    return (
        data
        + """
COPY assessment/ /trial/assessment/
COPY scripts/ /trial/scripts/
COPY src/oeis_learn/archive_reader.py /trial/src/oeis_learn/archive_reader.py
"""
    )


def build(root, revision, mode):
    tag = f"localhost/oeis-learn:short-{mode}-{revision[:12]}"
    exists = subprocess.run(["podman", "image", "exists", tag], check=False)
    if exists.returncode == 1:
        with checkout(root, revision) as tree:
            dockerfile = tree / "Dockerfile"
            dockerfile.write_text(recipe(dockerfile.read_text(), mode))
            with (tree / ".dockerignore").open("a") as stream:
                stream.write("\n!assessment/\n!assessment/**\n!scripts/\n!scripts/**\n")
            subprocess.run(
                [
                    "podman",
                    "build",
                    "--build-arg",
                    f"OEIS_CODE_REVISION={revision}",
                    "-t",
                    tag,
                    str(tree),
                ],
                check=True,
            )
    else:
        exists.check_returncode()
    return inspect_image(tag, revision)


def attempt(root, name, key, execute):
    """Never skip an interrupted step or silently replace a changed success."""
    base = root / "attempts" / name
    receipt = captures.reusable(root, name, key)
    if receipt is None:
        selected = base / "selected.json"
        if selected.exists():
            number = int(json.loads(selected.read_bytes())["number"])
            previous = json.loads((base / f"{number:04}" / "receipt.json").read_bytes())
            if previous["key"] != key or previous["status"] not in ("interrupted", "failed"):
                raise ValueError(f"{name} receipt changed, use a new output")
        current = captures.Attempt(root, name, key)
        try:
            current.stage("measure")
            metrics = execute(current)
            receipt = current.finish("completed", metrics)
        except BaseException as exc:
            current.finish(
                "interrupted" if isinstance(exc, KeyboardInterrupt) else "failed",
                None,
                type(exc).__name__,
            )
            raise
    path = base / f"{receipt['number']:04}"
    return dict(
        name=name,
        attempt=receipt["number"],
        wall_s=(receipt["end_ns"] - receipt["start_ns"]) / 1e9,
        metrics=receipt["result"],
    ), path


def solver_seal(state):
    files = []
    for rel in ("archive.sqlite", "history/lineage.sqlite"):
        db = state / rel
        if not db.is_file() or db.is_symlink() or db.resolve() != db:
            raise ValueError(f"missing or redirected {rel}")
        for suffix in ("-journal", "-wal"):
            sidecar = Path(str(db) + suffix)
            if sidecar.is_symlink() or (sidecar.exists() and sidecar.stat().st_size):
                raise ValueError("close the database before replay")
        files.append(db)
    return dict(
        publication=checkpoint(state), identity=dict(files=captures.files_digest(state, files))
    )


@contextmanager
def private_copy(source, seal, progress):
    """A successful FICLONE already guarantees an independent byte-exact snapshot."""
    expected = seal["identity"]["files"]
    with workspace(source.root, "copy") as clone:
        start = time.monotonic()
        result = subprocess.run(
            ["cp", "--reflink=always", "--parents", "--", *expected, clone],
            cwd=source.state,
            check=False,
            stderr=subprocess.PIPE,
        )
        if result.returncode == 0:
            for name, meta in expected.items():
                path = clone / name
                if (
                    path.is_symlink()
                    or path.samefile(source.state / name)
                    or path.stat().st_size != meta["size"]
                ):
                    raise ValueError("bad private snapshot")
            progress.show(f"private snapshot ready in {time.monotonic() - start:.1f}s")
            yield clone
            return
    progress.show("reflinks unavailable, making and verifying a full private copy")
    with source.clone(seal, report=progress.show) as clone:
        yield clone


def guest(source, image, render, progress, current, task, clone, inputs):
    path, root = current.path, source.root
    out = path / "result"
    out.mkdir()
    write_json(out / "task.json", task)
    cid = path / "guest.cid"
    kind = task["arm"]["kind"]
    cmd = [
        "podman",
        "--runtime=crun",
        "run",
        "--rm",
        "--init",
        "--network=none",
        "--userns=keep-id",
        "--label",
        f"{hip.CONTAINER_LABEL}={root}",
        "--cidfile",
        str(cid),
        "--workdir",
        "/result",
        *mount(out, "/result", False),
    ]
    if kind != "qualification":
        cmd.extend(mount(clone, "/clone", kind not in ("application", "capture")))
    if render and kind != "qualification":
        hip.require_idle(render, root, wait=progress.show)
        cmd.extend(
            [
                "--group-add=keep-groups",
                "--device",
                "/dev/kfd",
                "--device",
                str(render),
                *mount(source.catalog, "/catalog"),
            ]
        )
    else:
        if kind == "qualification":
            cmd.extend(mount(source.catalog, "/catalog"))
        cache = root / "replay" / task["arm"]["name"]
        cache.mkdir(parents=True, exist_ok=True)
        cmd.extend(mount(cache, "/replay", False))
    if inputs is not None:
        cmd.extend(mount(inputs, "/cases.json"))
    for value in (
        "PYTHONDONTWRITEBYTECODE=1",
        "OMP_NUM_THREADS=1",
        "MKL_NUM_THREADS=1",
        "OPENBLAS_NUM_THREADS=1",
        "PYTHONPATH=/trial:/trial/scripts",
        "TRITON_HOME=/tmp/triton",
        "TORCHINDUCTOR_CACHE_DIR=/tmp/torchinductor",
        "OEIS_PROFILE_TRACEBACK=1",
        f"OEIS_IMAGE_DIGEST={image}",
    ):
        cmd.extend(["-e", value])
    cmd.extend(
        ["--entrypoint", "python3", image, "-c", "from assessment.short.guest import main; main()"]
    )
    progress.show(f"running | {path / 'guest.log'}")
    try:
        result = run_guest(cmd, path, progress)
    finally:
        if cid.exists():
            if sys.exc_info()[0] is not None:
                recover_guests(root)
            else:
                hip.check_containers([cid], timeout=None)
    if result.returncode:
        raise RuntimeError(f"guest exit {result.returncode}, see {path / 'guest.log'}")
    measurement = json.loads((out / "measurement.json").read_bytes())
    if measurement["task"] != digest(task):
        raise ValueError("wrong guest receipt")
    return measurement["metrics"]


def collect(source, plan, render, revision, progress, requests=None):
    root = source.root
    progress.show("checking previous attempts")
    recover_guests(root)
    recover_workspace(root)
    if (root / "invalid.json").exists():
        raise ValueError("inputs previously changed, use a fresh output")
    progress.show("sealing stopped inputs")

    def read_inputs():
        sealed = source.seal() if render else solver_seal(source.state)
        if requests:
            sealed["requests"] = file_digest(requests)
        return sealed

    seal = read_inputs()
    mode = "combined-solvers" if plan.get("compare_solvers") else plan["mode"]
    progress.show(f"preparing one {mode} image for {revision[:12]}")
    image = build(root, revision, mode)
    manifest = freeze(
        root / "manifest.json",
        dict(plan=plan, revision=revision, image=image, seal=digest(seal), render=str(render)),
    )
    key = manifest["id"]
    common = dict(
        revision=revision,
        opening=digest(publication_identity(seal["publication"])),
        render=render.name if render else None,
    )
    rows, cases, signature = [], requests, seal.get("requests")
    path = root / "review.zip"
    try:
        # Isolated panels share one read-only copy. Each live learner needs
        # its own mutable opening. Lazy creation keeps a completed resume cheap.
        with ExitStack() as stack:
            shared = None
            for i, arm in enumerate(plan["arms"], 1):
                name, kind = arm["name"], arm["kind"]
                if kind == "application" and shared is not None:
                    stack.close()
                    shared = None
                with progress.lock:
                    progress.began = time.monotonic()
                    progress.current = f"{i}/{len(plan['arms'])} {name} | "
                    progress.show("checking receipts", phase=name)
                uses_cases = kind in (*report.PANELS, "requests", "qualification")
                task = dict(
                    common,
                    arm=arm,
                    cases=signature if uses_cases else None,
                    templates=plan.get("templates"),
                )

                reused = True

                def execute(current, task=task, kind=kind, inputs=cases if uses_cases else None):
                    nonlocal shared, reused
                    reused = False
                    progress.show(f"attempt {current.number} | preparing inputs")
                    if kind in ("capture", "application"):
                        progress.show("preparing private state")
                        context = private_copy(source, seal, progress)
                    elif kind == "qualification":
                        # The two engines replay visible assignments from the
                        # sealed capture. No model or mutable archive is needed.
                        context = nullcontext()
                    else:
                        if shared is None:
                            shared = stack.enter_context(private_copy(source, seal, progress))
                        context = nullcontext(shared)
                    with context as clone:
                        metrics = guest(
                            source,
                            image,
                            render,
                            progress,
                            current,
                            task,
                            clone,
                            inputs,
                        )
                        # Invalidate a bad response before a successful receipt
                        # could make it impossible to retry this stage.
                        if kind == "qualification":
                            report.validate_pair(rows[0]["metrics"], metrics)
                        elif kind == "capture" and plan.get("compare_solvers"):
                            report.validate_pair(metrics)
                        return metrics

                row, folder = attempt(root, name, digest([key, task]), execute)
                if kind == "capture":
                    cases = folder / "result/cases.json"
                    signature = file_digest(cases)
                    if signature != row["metrics"]["signature"]:
                        raise ValueError("capture differs from receipt")
                rows.append(row)
                progress.finish(name, "ok", reuse=reused)
                report.write(path, key, plan, rows, False, revision)
    finally:
        progress.show("rechecking stopped inputs")
        if read_inputs() != seal:
            write_json(root / "invalid.json", dict(reason="stopped input changed"))
            raise ValueError("stopped inputs changed")
        review = report.write(path, key, plan, rows, True, revision)
    return review


def run(state, root, plan, *, catalog=None, requests=None):
    if git("status", "--porcelain"):
        raise ValueError("use a clean committed checkout")
    revision = git("rev-parse", "HEAD")
    render = None
    if plan["mode"] in ("hip", "combined"):
        render = Path(os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve()
        if not hip.device_available(render):
            raise ValueError(f"HIP device unavailable on {render}")
        catalog = catalog or profile()["source_files"](state)[0].expanduser().absolute()
    else:
        # No catalog or GPU needed. Lock the same stopped state and use the
        # read-only checkout as the second disjoint directory.
        catalog = ROOT
    check_paths(state, catalog, root)
    if requests and (requests.resolve() != requests or requests.is_relative_to(root)):
        raise ValueError("use an independent private capture")
    source = Source(state, catalog, root)
    bootstrap(root, plan["mode"])
    with (
        hip.device_lock(render) if render else nullcontext(),
        captures.locked(state, catalog, root),
    ):
        progress = Progress(root, time.monotonic())
        progress.thread.start()
        try:
            return collect(source, plan, render, revision, progress, requests)
        except BaseException:
            with (root / "failure.log").open("a") as log:
                traceback.print_exc(file=log)
            progress.show(f"stopped | see {root / 'failure.log'}")
            raise
        finally:
            progress.close()
