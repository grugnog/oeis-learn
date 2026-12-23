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
from ..trial_records import CONTROL, digest, freeze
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
    mount_step = "RUN --mount=type=bind,from=wheels,target=/wheels \\\n    "
    if (
        original.count("maturin build --release") != 2
        or "FROM scratch AS wheels" not in original
        or original.count(mount_step) != 1
    ):
        raise ValueError("review the changed native wheel recipe")
    # Both packages have the same filename and version. Make the actual wheel
    # bytes part of the install layer's parent even on builders that reuse a
    # RUN layer across changes to a bind-mounted stage.
    original = original.replace(mount_step, "COPY --from=wheels / /wheels/\nRUN ")
    if mode == "matched-control":
        # Build the untouched release. Only the external observer comes
        # from the same checkout as the candidate.
        return (
            original
            + """
COPY observer/ /trial/
COPY src/oeis_learn/archive_reader.py /trial/src/oeis_learn/archive_reader.py
"""
        )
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
COPY --from=native /dist/ /wheels/
RUN python3 -m pip install --no-deps --no-index /wheels/*.whl
ARG OEIS_CODE_REVISION
LABEL org.opencontainers.image.revision="${{OEIS_CODE_REVISION}}"
"""
        )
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
    control = mode == "matched-control"
    runtime = CONTROL if control else revision
    exists = subprocess.run(["podman", "image", "exists", tag], check=False)
    if exists.returncode == 1:
        with checkout(root, runtime) as tree:
            if control:
                observer = tree / "observer"
                observer.mkdir()
                with subprocess.Popen(
                    ["git", "-C", str(ROOT), "archive", revision, "assessment", "scripts"],
                    stdout=subprocess.PIPE,
                ) as archive:
                    subprocess.run(
                        ["tar", "-x", "-C", str(observer)], stdin=archive.stdout, check=True
                    )
                    if archive.wait():
                        raise ValueError("missing assessment sources")
                with (tree / ".dockerignore").open("a") as stream:
                    stream.write("\n!observer/\n!observer/**\n")
            dockerfile = tree / "Dockerfile"
            dockerfile.write_text(recipe(dockerfile.read_text(), mode))
            with (tree / ".dockerignore").open("a") as stream:
                stream.write("\n!assessment/\n!assessment/**\n!scripts/\n!scripts/**\n")
            subprocess.run(
                [
                    "podman",
                    "build",
                    "--build-arg",
                    f"OEIS_CODE_REVISION={runtime}",
                    "-t",
                    tag,
                    str(tree),
                ],
                check=True,
            )
    else:
        exists.check_returncode()
    image = inspect_image(tag, runtime)
    # The OCI label is assigned after pip install. Check the installed extension
    # by immutable image ID, including cached images, before copying any save.
    probe = subprocess.run(
        [
            "podman",
            "--runtime=crun",
            "run",
            "--rm",
            "--network=none",
            "--userns=keep-id",
            "-e",
            "PYTHONPATH=/trial:/trial/scripts",
            "--entrypoint",
            "python3",
            image,
            "-c",
            (
                "import sys; from assessment.short.guest import check_wheel; "
                f"check_wheel(sys.argv[1], control={control})"
            ),
            runtime,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if probe.returncode:
        raise RuntimeError(f"{mode} wheel probe failed for {image}\n{probe.stdout}")
    return image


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
    if "reopen" in task:
        path /= "restart"
        path.mkdir()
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
    cmd.extend(mount(clone, "/clone", kind != "application"))
    if render:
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


def reference_row(directory, seal, render):
    """Import the predeclared first reference only from a verified three-pair run."""
    manifest = json.loads((directory / "manifest.json").read_bytes())
    data = report.read(directory / "review.zip")
    inputs = manifest["inputs"]
    if (
        not data["complete"]
        or data["plan"] != report.schedule("matched")
        or data["plan"] != inputs["plan"]
        or data["revision"] != inputs["revision"]
        or data["key"] != manifest["id"]
        or captures.digest(inputs) != data["key"]
        or inputs["render"] != str(render)
        or inputs["seal"] != digest(seal)
    ):
        raise ValueError("previous study or stopped inputs differ, use a fresh confirm pair")
    row = data["rows"][0]
    historical = {k: data[k] for k in ("revision", "key", "digest")}
    historical.update(seal=inputs["seal"], observation=digest(row))
    return dict(row, historical=historical)


def collect(source, plan, render, revision, progress, requests=None, reference=None):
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
    mode = plan["mode"]
    prior = None
    if reference is not None:
        progress.show("verifying historical reference and complete stopped input seal")
        prior = reference_row(reference, seal, render)
    progress.show(f"preparing {mode} image for {revision[:12]}")
    image = build(root, revision, mode)
    if mode in ("matched", "latency", "confirm") and not prior:
        progress.show(f"preparing reference image for {CONTROL[:12]}")
        image = {"C": image, "R": build(root, revision, "matched-control")}
        progress.show("verified candidate and reference wheels")
    manifest = freeze(
        root / "manifest.json",
        dict(
            plan=plan,
            revision=revision,
            image=image,
            seal=digest(seal),
            render=str(render),
            **({"historical": prior["historical"]} if prior else {}),
        ),
    )
    key = manifest["id"]
    common = dict(
        revision=revision,
        opening=digest(publication_identity(seal["publication"])),
        render=render.name if render else None,
    )
    rows = []
    path = root / "review.zip"
    try:
        # Solver replays share one read-only copy. Each learner needs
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
                if prior and arm["variant"] == "R":
                    if prior["metrics"]["opening"] != common["opening"]:
                        raise ValueError("historical publication differs")
                    rows.append(prior)
                    report.write(path, key, plan, rows, False, revision)
                    progress.finish(name, "verified historical reference", reuse=True)
                    continue
                uses_cases = kind == "requests"
                task = dict(
                    common,
                    arm=arm,
                    cases=seal["requests"] if uses_cases else None,
                    templates=plan.get("templates"),
                )

                if rows and mode in ("latency", "confirm"):
                    task["expected_platform"] = rows[0]["metrics"].get("platform")
                selected_image = image
                if mode in ("matched", "latency", "confirm") and not prior:
                    selected_image = image["R" if arm["variant"] == "R" else "C"]
                    if arm["variant"] == "R":
                        task["revision"] = CONTROL
                if mode == "finalist" and arm["split"] is not None:
                    # Tie both the fixed run and its receipt to the observed
                    # automatic startup prefix, including growth and warm-up.
                    task["startup_pages"] = rows[0]["metrics"]["warmup"]
                reused = True

                def execute(
                    current,
                    task=task,
                    kind=kind,
                    selected_image=selected_image,
                    inputs=requests if uses_cases else None,
                ):
                    nonlocal shared, reused
                    reused = False
                    progress.show(f"attempt {current.number} | preparing inputs")
                    if kind == "application":
                        progress.show("preparing private state")
                        context = private_copy(source, seal, progress)
                    else:
                        if shared is None:
                            shared = stack.enter_context(private_copy(source, seal, progress))
                        context = nullcontext(shared)
                    with context as clone:
                        metrics = guest(
                            source,
                            selected_image,
                            render,
                            progress,
                            current,
                            task,
                            clone,
                            inputs,
                        )
                        if task["arm"].get("finalist"):
                            progress.show("checking saved weights and resuming in a fresh guest")
                            metrics["restart"] = guest(
                                source,
                                selected_image,
                                render,
                                progress,
                                current,
                                dict(task, reopen=metrics["checkpoint"]),
                                clone,
                                None,
                            )
                        if task["arm"].get("finalist") or task["arm"].get("latency"):
                            # Reject inconsistent work before sealing a reusable success.
                            report.validate_rows(
                                plan,
                                [*rows, dict(name=task["arm"]["name"], metrics=metrics)],
                                revision,
                            )
                        return metrics

                row, _ = attempt(root, name, digest([key, task]), execute)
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


def run(state, root, plan, *, catalog=None, requests=None, reference=None):
    if plan["mode"] not in (
        "combined",
        "finalist",
        "matched",
        "solver",
        "latency",
        "confirm",
    ) or plan.get("compare_solvers"):
        raise ValueError("historical screen, use review or its original revision")
    if git("status", "--porcelain"):
        raise ValueError("use a clean committed checkout")
    revision = git("rev-parse", "HEAD")
    render = None
    if plan["mode"] in ("finalist", "matched", "combined", "latency", "confirm"):
        render = Path(os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve()
        if not hip.device_available(render):
            raise ValueError(f"HIP device unavailable on {render}")
        catalog = catalog or profile()["source_files"](state)[0].expanduser().absolute()
    else:
        # No catalog or GPU needed. Lock the same stopped state and use the
        # read-only checkout as the second disjoint directory.
        catalog = ROOT
    if bool(reference) != bool(plan.get("reuse_reference")):
        raise ValueError("wrong historical reference configuration")
    check_paths(state, catalog, root, *([reference] if reference else []))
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
            return collect(source, plan, render, revision, progress, requests, reference)
        except BaseException:
            with (root / "failure.log").open("a") as log:
                traceback.print_exc(file=log)
            progress.show(f"stopped | see {root / 'failure.log'}")
            raise
        finally:
            progress.close()
