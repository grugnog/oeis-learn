"""One stopped, supervised diagnostic round with independently resumable blocks."""

import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
import traceback
from pathlib import Path
from zipfile import ZipFile

from scripts import profile_capture as host
from scripts import validate_005_hip as hip

from .. import trial_review
from ..sampler_files import file_digest, write_json
from ..trial_hip import Progress, git, recover_guests, run_guest
from ..trial_records import Attempt, digest, freeze, outcome, reusable
from ..trial_replay import publication_identity
from ..trial_workstation import (
    ROOT,
    Disrupted,
    Source,
    attempt_path,
    attempt_paths,
    bootstrap,
    check_paths,
    profile,
    recover_workspace,
    workspace,
)
from . import report


def inputs(screen, seal):
    archive = screen / "review.zip"
    if archive.is_symlink() or file_digest(archive) != report.SCREEN:
        raise ValueError("expected the original completed round-two review.zip")
    reviewed = trial_review.read(archive)
    if not reviewed["complete"] or reviewed["archive"] != report.SCREEN:
        raise ValueError("unverified previous screen")
    with ZipFile(archive) as z:
        capture = json.loads(z.open("windows.jsonl").readline())
    folder = attempt_path(screen, capture) / "result"
    cases = folder / "cases.json"
    opening = publication_identity(seal["publication"])
    if (
        cases.resolve() != cases
        or file_digest(cases) != capture["signature"]
        or digest(capture["metrics"]["identities"]) != report.ATTEMPTS
        or digest(opening) != capture["identity"]["opening"]
        or digest(seal["identity"]) != capture["identity"]["history"]
    ):
        raise ValueError("stopped source, catalog or private capture differs from the screen")
    proof = dict(
        record=reviewed["builds"]["records"]["KB"],
        opening=opening,
        cases=capture["signature"],
        reader=report.reader(),
    )
    return folder, proof, capture["metrics"]["identities"]


def copy_cache(source, seal, dest):
    """Copy only the WAL database and its sidecars, once in the snapshot block."""
    expected = {
        Path(k).name: v
        for k, v in seal["identity"]["files"].items()
        if k.startswith("history/tested-v2.sqlite")
    }
    if "tested-v2.sqlite" not in expected:
        raise ValueError("missing historical tested cache")
    paths = [source.state / "history" / name for name in expected]
    subprocess.run(["cp", "--sparse=always", "--reflink=auto", "--", *paths, dest], check=True)
    copies = [dest / name for name in expected]
    if (
        any(p.is_symlink() or p.samefile(old) for p, old in zip(copies, paths))
        or host.files_digest(dest, copies) != expected
    ):
        raise ValueError("private tested cache verification failed")


def command(source, render, image, name, path, cache, folder):
    return [
        *hip.podman(render, image, ROOT, source.state, source.catalog),
        "--volume",
        f"{ROOT}/scripts:/trial/scripts:ro",
        "--volume",
        f"{ROOT}/src/oeis_learn/archive_reader.py:/trial/src/oeis_learn/archive_reader.py:ro",
        "--volume",
        f"{folder}:/inputs:ro",
        "--volume",
        f"{path}/proof.json:/proof.json:ro",
        "--volume",
        f"{path}/result:/result:rw",
        "--volume",
        f"{cache}:/cache:rw",
        "--label",
        f"{hip.CONTAINER_LABEL}={source.root}",
        "--cidfile",
        str(path / "guest.cid"),
        "-e",
        "PYTHONPATH=/trial:/trial/scripts",
        "-e",
        "MKL_NUM_THREADS=1",
        "-e",
        "OPENBLAS_NUM_THREADS=1",
        "-e",
        "OEIS_PROFILE_TRACEBACK=1",
        "--entrypoint",
        "python3",
        image,
        "-c",
        "from assessment.focus.guest import main; main()",
        name,
    ]


def guest(source, render, seal, folder, proof, progress, name, path):
    image = "sha256:" + proof["record"]["runtime"]["image"]
    (path / "result").mkdir()
    write_json(path / "proof.json", proof)
    try:
        hip.require_idle(render, source.root, wait=progress.show)
        with workspace(source.root, "copy") as cache:
            if name == "snapshot":
                progress.show("copying and verifying the tested cache once")
                copy_cache(source, seal, cache)
            cmd = command(source, render, image, name, path, cache, folder)
            progress.show(f"starting guest | {path / 'guest.log'}")
            try:
                result = run_guest(cmd, path, progress)
            finally:
                if (path / "guest.cid").exists():
                    if sys.exc_info()[0] is not None:
                        recover_guests(source.root)
                    else:
                        hip.check_containers([path / "guest.cid"], timeout=None)
            if result.returncode in (125, 126, 127):
                raise Disrupted(f"Podman failed, inspect {path / 'guest.log'}")
            result.check_returncode()
    except (OSError, hip.IncompleteEvidence) as exc:
        raise Disrupted(str(exc)) from exc


def receipt(path, name, key, identities, *, partial):
    file = path / "result/measurement.json"
    if partial and not file.exists():
        return []
    data = trial_review.parse(file.read_bytes())
    if data["key"] != key:
        raise ValueError("measurement from another block")
    report.validate_block(name, data["results"], identities, partial=partial)
    return data["results"]


def collect(root, key, run, rows, *, names=None, progress=None, identities=None):
    """Never rerun a failed block. Only an external interruption can retry a clean prefix."""
    names = names or list(report.blocks())
    for i, name in enumerate(names, 1):
        token = digest([key, name])
        paths = attempt_paths(root, name)
        prior = reusable(root, name, token)
        for number, path in enumerate(paths, 1):
            if (
                path.name != f"{number:04}"
                or json.loads((path / "started.json").read_bytes())["key"] != token
            ):
                raise ValueError("inconsistent diagnostic attempts")
            if number == len(paths) and prior and prior["number"] == number:
                if outcome(path) not in ("ok", "crash"):
                    raise ValueError("damaged diagnostic verdict")
                break
            # A missing receipt after a recorded terminal verdict is damage,
            # even if no cell reached the measurement file before the crash.
            recorded = any((path / f).exists() for f in ("verdict.json", "receipt.json"))
            if recorded and outcome(path) != "interrupted":
                raise ValueError("completed evidence changed, refusing to repeat")
            prefix = receipt(path, name, token, identities, partial=True)
            if any(report.problems(c) for c in prefix):
                raise ValueError(
                    "adverse evidence in an interrupted block, retain the original directory"
                )
        if progress:
            progress.arm(
                dict(role="panel", contrast=name, build="KB"),
                i,
                len(names),
                len(paths) if prior else len(paths) + 1,
            )
        if prior:
            row = prior["result"]
        else:
            attempt = Attempt(root, name, token)
            attempt.stage("measure")
            status, cells = "ok", []
            interrupted = None
            try:
                cells = run(name, attempt.path)
            except (Disrupted, KeyboardInterrupt) as exc:
                interrupted = exc
                status = "interrupted"
            except Exception:
                status = "crash"
                (attempt.path / "failure.log").write_text(traceback.format_exc())
            if status != "ok":
                try:
                    cells = receipt(attempt.path, name, token, identities, partial=True)
                except (ValueError, KeyError, TypeError, OSError, IndexError):
                    # Keep malformed evidence private and terminal, even after a restart.
                    status = "crash"
                    with (attempt.path / "failure.log").open("a") as log:
                        traceback.print_exc(file=log)
                if any(report.problems(c) for c in cells):
                    status = "crash"
            row = dict(name=name, status=status, attempt=attempt.number, cells=cells)
            attempt.finish("interrupted" if status == "interrupted" else "completed", row)
            if interrupted is not None:
                rows.append(row)
                raise interrupted
        rows.append(row)
        if progress:
            outcome_name = (
                "guard" if any(report.problems(c) for c in row["cells"]) else row["status"]
            )
            progress.finish(name, outcome_name, reuse=bool(prior))
            if outcome_name == "crash":
                progress.show(f"retaining failed block | inspect {attempt_path(root, row)}")


def revision():
    if git("status", "--porcelain"):
        raise ValueError("use a clean checkout")
    return git("rev-parse", "HEAD")


def locked(source, screen, render, progress):
    root = source.root
    if (root / "invalid.json").exists():
        raise ValueError("input drift invalidated this directory")
    progress.show("reconciling previous Podman guests")
    recover_guests(root)
    recover_workspace(root)
    rows, ids, reason, seal = [], {}, None, None
    key = digest(report.reader())
    rev = revision()
    try:
        progress.show("checking stopped publication, history, catalog and original capture")
        seal = source.seal()
        folder, proof, ids = inputs(screen, seal)
        image = proof["record"]["runtime"]["image"]
        if subprocess.run(["podman", "image", "exists", image]).returncode:
            raise ValueError(f"original KB image {image[:12]} is unavailable")
        files = seal["identity"]["files"]
        total = sum(f["size"] for f in files.values())
        tested = sum(
            f["size"] for k, f in files.items() if k.startswith("history/tested-v2.sqlite")
        )
        progress.show(
            f"verified {source.state} and {source.catalog} | state {total / 2**30:.2f} GiB | "
            f"tested cache {tested / 2**30:.2f} GiB | output {root}"
        )
        quota = Path("/sys/fs/cgroup/cpu.max")
        machine = dict(
            node=platform.node(),
            release=platform.release(),
            cpu=os.cpu_count(),
            render=str(render),
            quota=quota.read_text().strip() if quota.exists() else None,
            podman=subprocess.check_output(["podman", "--version"], text=True).strip(),
            runtime=subprocess.check_output(
                ["podman", "info", "--format", "{{json .Host.OCIRuntime}}"], text=True
            ).strip(),
        )
        key = freeze(
            root / "manifest.json",
            dict(
                plan=dict(mode="focus", reader=proof["reader"], screen=report.SCREEN),
                controller=rev,
                source=digest(seal),
                build=digest(proof["record"]),
                host=machine,
            ),
        )["id"]

        def run(name, path):
            token = digest([key, name])
            guest(source, render, seal, folder, dict(proof, key=token), progress, name, path)
            return receipt(path, name, token, ids, partial=False)

        collect(root, key, run, rows, progress=progress, identities=ids)
    except BaseException as exc:
        reason = "interrupted" if isinstance(exc, KeyboardInterrupt) else "collection"
        raise
    finally:
        progress.current = ""
        if seal is not None:
            progress.show("rechecking stopped source, private capture and controller")
            try:
                if (
                    source.seal() != seal
                    or revision() != rev
                    or (
                        ids
                        and (
                            file_digest(folder / "cases.json") != proof["cases"]
                            or file_digest(screen / "review.zip") != report.SCREEN
                        )
                    )
                ):
                    reason = "drift"
            except (
                ValueError,
                KeyError,
                FileNotFoundError,
                NotADirectoryError,
                sqlite3.DatabaseError,
            ) as exc:
                reason = "recheck" if isinstance(exc, sqlite3.OperationalError) else "drift"
                with (root / "failure.log").open("a") as log:
                    traceback.print_exc(file=log)
            except (Exception, KeyboardInterrupt):
                reason = "recheck"
                with (root / "failure.log").open("a") as log:
                    traceback.print_exc(file=log)
            if reason == "drift":
                write_json(root / "invalid.json", dict(reason=reason))
        if rows or reason == "drift" or not (root / "review.zip").exists():
            report.write(root, key, rows, reason is None, reason, ids)
            progress.show(f"review {reason or 'collected'} | {root / 'review.zip'}")
    return report.read(root / "review.zip")


def run(state, catalog, screen, root):
    start = time.monotonic()
    selected, _ = profile()["source_files"](state)
    source = Source(state, catalog or selected, root)
    check_paths(state, source.catalog, screen, root)
    render = Path(os.getenv("OEIS_RENDER_NODE", "/dev/dri/renderD128")).resolve()
    if not hip.device_available(render):
        raise ValueError(f"HIP device unavailable on {render}")
    bootstrap(root, "focus")
    with hip.device_lock(render), host.locked(state, source.catalog, root):
        progress = Progress(root, start)
        progress.thread.start()
        try:
            return locked(source, screen, render, progress)
        except BaseException:
            with (root / "failure.log").open("a") as log:
                traceback.print_exc(file=log)
            raise
        finally:
            progress.close()
