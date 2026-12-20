"""Closed checkout-only experiment schedule and restartable arm collection."""

import json
import os
import re
import runpy
import shutil
import subprocess
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from uuid import uuid4

from scripts import profile_capture as host

from .sampler_files import checkpoint, write_json
from .trial_metrics import contention, tail_gaps
from .trial_records import CONTROL, Attempt, digest, measured_status, outcome, reusable

ROOT = Path(__file__).resolve().parents[1]
BUILDS = {
    "R": CONTROL,
    "K": "05b45dd88c880af50d4eaca4d79ccc706895390a",
    "B": "39c99e8c0455a0944ce3adfa0df54b2f307197d4",
    "KB": "78943070b97c7b945b65babf021a2fa9b2e3c524",
    "inputs": "d3e4a67a6e8e0c5456398248e5959e0fae8917a6",
}
MILESTONE = "007 | "
ROUTES = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")


def schedule(mode):
    if mode not in ("screen", "cpu"):
        raise ValueError("qualification requires a reviewed combination and screen digest")
    hip = mode == "screen"

    def compare(left, right, conditional=False):
        return dict(left=left, right=right, conditional=conditional)

    return dict(
        version=3,
        mode=mode,
        unit="cost",
        gain=0.03,
        orders=["rc", "cr", "rc"],
        reader=digest(
            {
                str(p.relative_to(ROOT)): p.read_bytes()
                for p in (
                    *(ROOT / "assessment").glob("*.py"),
                    *(ROOT / "scripts").glob("profile*.py"),
                    ROOT / "scripts/validate-007.py",
                    ROOT / "scripts/validate_005_hip.py",
                    ROOT / "src/oeis_learn/archive_reader.py",
                )
            }
        ),
        builds=BUILDS.copy() if hip else {},
        # The reference predates the cache correctness fix. R-relative effects
        # are effects of these whole bundles, even on non-aliasing prompts.
        factors=(
            dict(
                R=[],
                K=["visible_prompt_key", "worker_recovery", "comparison"],
                B=["visible_prompt_key", "worker_recovery", "native_workers"],
                KB=["visible_prompt_key", "worker_recovery", "comparison", "native_workers"],
                inputs=[
                    "visible_prompt_key",
                    "worker_recovery",
                    "comparison",
                    "native_workers",
                    "feature_inputs",
                ],
            )
            if hip
            else {}
        ),
        simpler=(
            dict(KB=["K", "B"], inputs=["K", "B", "KB"], allocationKB=["K", "B", "KB", "allocation"])
            if hip
            else dict(combined=["cached"])
        ),
        approvals=[],
        solver="z3",
        scoring=False,
        panels=["capture", "pressure"] if hip else [],
        pressure=dict(
            loads=["128x128-f32-mm-flop/s", "64MiB-copy-bytes/s"],
            repeats=[4, 8, 64, 4],
            warm=2,
            units="ns",
        ),
        timing=["summary", "off", "handoff"],
        solver_replay="ordered chunks of <=8 per idle seat, separate stateful",
        solver_evaluation="capture only, no scoring agreement",
        guards=dict(direct_wait=0.05, refill=0, arrival_to_owner=0, errors=0, model="exact"),
        allocation_trigger=dict(orders=2, repeats=3, minimum=0.05, max_idle_ratio=1.15),
        split=[2, 12, 12],
        alternate=[2, 12, 14],
        seed=731,
        limit=30,
        batches=[64, 32],
        waves=[48, 128] * 11,
        minimum_tail=100,
        capture_pages=640,
        warm_jobs=64,
        positions=[22000, 155000],
        audit_count=160,
        audit_loads=dict(sparse=1, burst=8),
        contrasts=(
            {
                "K": compare("R", "K"),
                "B": compare("R", "B"),
                "KB": compare("R", "KB"),
                "inputs": compare("KB", "inputs"),
                "allocation": compare("R", "allocation", True),
                "allocationKB": compare("KB", "allocationKB", True),
            }
            if hip
            else {
                "cached": compare("scalar", "memo"),
                "extra": compare("memo", "scalar"),
                "combined": compare("scalar", "grouped"),
            }
        ),
    )


def arm_count(plan, *, allocation):
    contrasts = sum(allocation or not spec["conditional"] for spec in plan["contrasts"].values())
    return len(plan["panels"]) + 2 * len(plan["orders"]) * contrasts


def milestone(note):
    """Only the trial guest emits these private progress messages."""
    print(MILESTONE + note, flush=True)


@cache
def profile():
    return runpy.run_path(str(ROOT / "scripts/profile-hip.py"))


def check_paths(*paths):
    for i, path in enumerate(paths):
        if (
            path.is_symlink()
            or path.absolute() != path.resolve()
            or any(path.is_relative_to(other) for j, other in enumerate(paths) if i != j)
        ):
            raise ValueError("use disjoint paths without links")


def bootstrap(root, mode):
    """Only an empty output can start a trial. A prepared directory can resume before sealing."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    marker = root / "manifest.json"
    if not any(root.iterdir()):
        write_json(marker, dict(pending=mode))
    if not marker.is_file() or marker.is_symlink():
        raise ValueError("unrecognized trial, fresh output required")
    current = json.loads(marker.read_bytes())
    if "pending" in current:
        if current != {"pending": mode} or (root / "attempts").exists():
            raise ValueError("ambiguous trial, fresh output required")
    elif current["inputs"]["plan"]["mode"] != mode:
        raise ValueError("different trial, fresh output required")


def recover_workspace(root):
    """Call only after obtaining the output lock and resolving guest ownership."""
    path = root / "workspace.json"
    if not path.exists():
        return
    record = json.loads(path.read_bytes())
    if record["root"] != str(root) or not re.fullmatch(
        r"(copy|build|replay)-[a-f0-9]{32}", record["directory"]
    ):
        raise ValueError("unrecognized workspace")
    folder = root / record["directory"]
    if folder.exists():
        shutil.rmtree(folder)
    path.unlink()


@contextmanager
def workspace(root, prefix):
    folder = root / (prefix + "-" + uuid4().hex)
    record = root / "workspace.json"
    if record.exists():
        raise Disrupted("unresolved private workspace")
    write_json(record, dict(root=str(root), directory=folder.name))
    folder.mkdir(mode=0o700)
    try:
        yield folder
    finally:
        # A guest may still be writing. Its ID must be reconciled first.
        if not any(root.glob("attempts/*/*/guest.cid")):
            recover_workspace(root)


@dataclass
class Source:
    state: Path
    catalog: Path
    root: Path

    def lock(self):
        check_paths(self.state, self.catalog, self.root)
        bootstrap(self.root, "screen")
        return host.locked(self.state, self.catalog, self.root)

    def seal(self):
        check_paths(self.state, self.catalog, self.root)
        selected, files = profile()["source_files"](self.state)
        if (self.state / "launch.json").exists() and selected != self.catalog:
            raise ValueError("managed catalog mismatch")
        if (
            os.getenv("OEIS_TESTED_SEED")
            or Path(os.getenv("OEIS_HISTORY_DIR") or self.state / "history") != self.state / "history"
        ):
            raise ValueError("external history or cache is unsupported")
        for path in files:
            if (
                path.name.endswith("-journal") or path.name == "archive.sqlite-wal"
            ) and path.stat().st_size:
                raise ValueError("unsettled archive or SQLite journal")
        if not (self.state / "history/lineage.sqlite").is_file():
            raise ValueError("missing lineage database")
        publication = checkpoint(self.state)
        identity = host.source_identity(self.state, self.catalog, files)
        bundle = "generation-%08d.pt" % publication["generation"]
        if identity["files"][bundle]["sha256"] != publication["digest"]:
            raise ValueError("generation digest mismatch")
        return dict(identity=identity, publication=publication)

    @contextmanager
    def clone(self, seal, *, report=None):
        expected = seal["identity"]["files"]
        files = [self.state / name for name in expected]
        with workspace(self.root, "copy") as path:
            try:
                subprocess.run(
                    ["cp", "--reflink=auto", "--sparse=always", "--parents", "--", *expected, path],
                    cwd=self.state,
                    check=True,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            except subprocess.CalledProcessError as exc:
                raise Disrupted(f"private copy failed | {exc.stderr or exc}") from exc
            if report:
                report("verifying private copy")
            copies = [path / k for k in expected]
            if (
                any(f.is_symlink() or f.samefile(old) for f, old in zip(copies, files))
                or host.files_digest(path, copies) != expected
            ):
                raise ValueError("copy verification failed")
            yield path


def groups(plan):
    for name in plan["panels"]:
        yield name, [dict(name=name, contrast=name, pair=0, role="panel", build="R")]
    for name, spec in plan["contrasts"].items():
        for i, order in enumerate(plan["orders"]):
            yield (
                name,
                [
                    dict(
                        name=f"{name}-{i}-{role}",
                        contrast=name,
                        pair=i,
                        role=role,
                        build=spec["left" if role == "r" else "right"],
                    )
                    for role in order
                ],
            )


class Disrupted(RuntimeError):
    """An external interruption, never a measured candidate failure."""


def attempt_path(root, row):
    return root / "attempts" / row["name"] / f"{row['attempt']:04}"


def dependencies(name, deps):
    if name == "capture":
        return ()
    return tuple(
        deps[k]["signature"]
        for k in ("capture", "pressure")
        if k in deps and (k == "capture" or name.startswith("allocation"))
    )


def failed_pair(rows):
    if any(measured_status(r) in ("crash", "guard") for r in rows):
        return True
    if len(rows) != 2:
        return False
    a, b = rows
    if any(a[k] != b[k] for k in ("signature", "work")):
        return True
    if "metrics" in a:
        from .trial_review import comparable

        l, r = a["metrics"], b["metrics"]
        return (
            any(l[k] != r[k] for k in ("tokens", "updates", "off_work", "parity"))
            or comparable(l["checks"]) != comparable(r["checks"])
            or any(
                l["audits"][load]["signature"] != r["audits"][load]["signature"]
                or comparable(l["audits"][load]["checks"]) != comparable(r["audits"][load]["checks"])
                for load in l["audits"]
            )
        )
    return False


def attempt_paths(root, name):
    folder = root / "attempts" / name
    return sorted(folder.glob("[0-9]*"), key=lambda path: int(path.name))


def preflight(root, plan, seal, deps, groups_to_run):
    """Check every dependent pair before replacing any interrupted or stale work."""
    scheduled = []
    for name, arms in groups_to_run:
        dependency = dependencies(name, deps)
        keys = [digest([plan, seal, arm, dependency]) for arm in arms]
        previous = [reusable(root, a["name"], key) for a, key in zip(arms, keys)]
        attempts = [attempt_paths(root, a["name"]) for a in arms]
        counts = list(map(len, attempts))
        reusable_pair = all(previous) and len({p["result"]["group"] for p in previous}) == 1
        for paths, receipt in zip(attempts, previous):
            if [x.name for x in paths] != [f"{i + 1:04}" for i in range(len(paths))]:
                raise Disrupted("ambiguous attempt numbering, fresh output required")
            if receipt and receipt["number"] != len(paths):
                reusable_pair = False
            for i, path in enumerate(paths):
                status = outcome(path)
                if status not in ("ok", "interrupted", "crash", "guard") or (
                    status in ("crash", "guard") and i + 1 < len(paths)
                ):
                    raise Disrupted("ambiguous measured outcome, fresh output required")
        if not reusable_pair and max(counts):
            for paths in attempts:
                for path in paths:
                    if (
                        outcome(path) in ("crash", "guard")
                        or (path.parent / ("rejected-" + str(int(path.name)))).exists()
                    ):
                        raise Disrupted("cannot repeat a failed candidate, fresh output required")
            if all(paths and outcome(paths[-1]) == "ok" for paths in attempts):
                old = [
                    json.loads((paths[-1] / "receipt.json").read_bytes())["result"] for paths in attempts
                ]
                if failed_pair(old):
                    raise Disrupted("cannot repeat a failed candidate, fresh output required")
        scheduled.append((name, arms, dependency, keys, counts, previous if reusable_pair else None))
    return scheduled


def execute(root, plan, seal, run, *, rows=None, progress=None):
    """Re-evaluate sealed dependencies after each independently recoverable panel."""
    rows = [] if rows is None else rows
    deps = {}
    allocate = False
    total = arm_count(plan, allocation=allocate)

    def schedule_groups():
        pending = []
        for name, arms in groups(plan):
            if name == "pressure" and deps["capture"]["status"] != "ok":
                return
            if name == "pressure":
                from .trial_review import check_coverage

                capture = deps["capture"]
                check_coverage(capture["metrics"], capture["work"], plan)
                gaps = tail_gaps(capture["metrics"]["coverage"], plan)
                note = f"Frozen tail coverage | deferred claims {gaps} | retain independent measurements"
                if progress:
                    progress.show(note)
                else:
                    print(note, flush=True)
                # A changed capture can invalidate every pair. Check all
                # unconditional dependencies before replacing the pressure panel.
                preflight(
                    root,
                    plan,
                    seal,
                    deps,
                    [
                        (k, v)
                        for k, v in groups(plan)
                        if k in plan["contrasts"] and not plan["contrasts"][k]["conditional"]
                    ],
                )
            if name in plan["panels"]:
                yield from preflight(root, plan, seal, deps, [(name, arms)])
            elif not plan["contrasts"][name]["conditional"] or allocate:
                pending.append((name, arms))
        yield from preflight(root, plan, seal, deps, pending)

    for name, arms, dependency, keys, counts, previous in schedule_groups():
        panel = name in plan["panels"]
        if previous:
            batch = [dict(p["result"], receipt=host.digest(p)) for p in previous]
            if progress:
                for i, row in enumerate(batch, len(rows) + 1):
                    progress.arm(row, i, total, row["attempt"], reuse=True)
        else:
            batch = []
            group = digest([keys, counts])
            for arm, key in zip(arms, keys):
                if progress:
                    progress.arm(arm, len(rows) + len(batch) + 1, total, counts[len(batch)] + 1)
                attempt = Attempt(root, arm["name"], key)
                attempt.stage("measure")
                try:
                    data = run(arm, attempt.path)
                    outcome = "ok"
                except (Disrupted, KeyboardInterrupt):
                    attempt.finish("interrupted", {})
                    raise
                except Exception:
                    (attempt.path / "failure.log").write_text(traceback.format_exc())
                    print(f"Measured failure {arm['name']} | {attempt.path}", flush=True)
                    outcome = "crash"
                    data = {}
                row = dict(
                    arm,
                    dependencies=list(dependency),
                    attempt=attempt.number,
                    group=group,
                    status=outcome,
                    **{
                        k: data[k]
                        for k in ("ns", "work", "signature", "brackets", "metrics", "identity")
                        if k in data
                    },
                )
                write_json(attempt.path / "values.json", row)
                receipt = attempt.finish("completed", row)
                batch.append(dict(row, receipt=host.digest(receipt)))
                if progress:
                    progress.finish(arm["name"], measured_status(row))
            if failed_pair(batch):
                for r in batch:
                    write_json(
                        attempt_path(root, r).parent / ("rejected-" + str(r["attempt"])),
                        dict(group=group),
                    )
        rows.extend(batch)
        if panel:
            deps[name] = batch[0]
            if name == "pressure":
                allocate = contention(batch[0].get("brackets", []))["allocate"]
                total = arm_count(plan, allocation=allocate)
                if progress:
                    progress.show(f"allocation trigger {allocate} | {total} runs scheduled")
    return rows


def cpu_arm(arm, path):
    from .trial_replay import execute_fixture

    start = time.monotonic_ns()
    answers = execute_fixture(arm["build"])
    elapsed = time.monotonic_ns() - start
    return dict(ns=elapsed, work=len(answers), signature=digest(answers))


def rehearse(root, plan):
    import fcntl

    from .sampler_files import file_digest
    from .trial_records import freeze
    from .trial_review import read, write_archive

    check_paths(root)
    bootstrap(root, "cpu")
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any(p.is_symlink() for p in root.rglob("*")):
            raise ValueError("redirected output")
        from oeis_learn import _native

        from .trial_replay import continuation

        recover_workspace(root)
        rows = []
        seal = digest(plan)
        verified = False
        reason = "collection"
        try:
            receipt = root / "restart.json"
            native = file_digest(Path(_native.__file__))
            binding = dict(fixture="format-6-continuation-v3", controller=plan["reader"], native=native)
            if not receipt.exists():
                with workspace(root, "replay") as folder:
                    result = dict(binding, signature=continuation(folder), status="passed")
                    write_json(receipt, dict(result, checksum=digest(result)))
            try:
                saved = json.loads(receipt.read_bytes())
                signature = saved["signature"]
                expected = dict(binding, signature=signature, status="passed")
                if not re.fullmatch("[0-9a-f]{64}", signature) or saved != dict(
                    expected, checksum=digest(expected)
                ):
                    raise ValueError("receipt mismatch")
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError("invalid continuation receipt, fresh output required") from exc
            seal = freeze(
                root / "manifest.json",
                dict(plan=plan, native=native, restart=file_digest(receipt)),
            )["id"]
            execute(root, plan, seal, cpu_arm, rows=rows)
            verified = True
            reason = None
        except KeyboardInterrupt:
            reason = "interrupted"
            raise
        finally:
            if (
                verified
                or json.loads((root / "manifest.json").read_bytes()).get("pending")
                or seal != digest(plan)
            ):
                write_archive(root, plan, rows, verified, seal, reason=reason)
        return read(root / "review.zip")["complete"]
    finally:
        os.close(fd)


def resume_state(root, plan):
    last = "none"
    fresh = (root / "invalid.json").exists()
    for _, arms in groups(plan):
        rejected = False
        intact = []
        for arm in arms:
            name = arm["name"]
            history = attempt_paths(root, name)
            if not history:
                continue
            path = history[-1]
            status = outcome(path)
            if status == "ambiguous" or status == "crash" and arm["role"] != "c":
                fresh = True
            if status in ("guard", "crash"):
                rejected = True
            if status in ("ok", "guard", "crash"):
                info = json.loads((path / "receipt.json").read_bytes())
                if reusable(root, name, info["key"]):
                    intact.append(info["result"]["group"])
                    if status == "ok":
                        last = name
        if rejected and (len(intact) != len(arms) or len(set(intact)) != 1):
            fresh = True
    return last, fresh
