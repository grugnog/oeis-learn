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
from scripts import validate_005_hip as hip

from .sampler_files import checkpoint, write_json
from .trial_metrics import contention, tail_gaps
from .trial_records import CONTROL, Attempt, digest, outcome, reusable

ROOT = Path(__file__).resolve().parents[1]
BUILDS = {
    "R": CONTROL,
    "K": "064ea509a7ac2ad91c78ba53453f0f12ea35f113",
    "B": "dcdbaf9724aa51c29516d6478c605ba66e01f357",
    "KB": "4df1cb14250bb59c065a71f5650aace03ab640b6",
    "inputs": "96d27880eccaf6ceb148c8b8e7d28eb34a44c1c7",
}
ROUTES = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")


def schedule(mode):
    if mode not in ("screen", "cpu"):
        raise ValueError("qualification requires a reviewed combination and screen digest")
    hip = mode == "screen"

    def compare(left, right, conditional=False):
        return dict(left=left, right=right, conditional=conditional)

    return dict(
        version=2,
        mode=mode,
        unit="cost",
        gain=0.03,
        orders=["rc", "cr", "rc"],
        reader=digest(
            {
                str(p.relative_to(ROOT)): p.read_bytes()
                for p in (
                    *(ROOT / "assessment").glob("trial_*.py"),
                    *(
                        ROOT / k
                        for k in (
                            "scripts/validate-007.py",
                            "scripts/validate_005_hip.py",
                            "scripts/profile-hip.py",
                            "scripts/profile_capture.py",
                            "scripts/profile_report.py",
                            "assessment/sampler_files.py",
                            "assessment/sampler_workstation.py",
                            "src/oeis_learn/archive_reader.py",
                        )
                    ),
                )
            }
        ),
        attempts=2,
        replacements=1,
        arm_seconds=540 if hip else 10,
        wall=43200 if hip else 300,
        overhead=3600 if hip else 30,
        build_seconds=1500 if hip else 0,
        reserve_bytes=(4 << 30) if hip else 0,
        copy_rate=512 << 20,
        builds=BUILDS.copy() if hip else {},
        approvals=[],
        solver="z3",
        scoring=False,
        panels=["capture", "pressure"] if hip else [],
        panel_seconds=1500,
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


def budget(plan):
    return (
        plan["overhead"]
        + len(plan["builds"]) * plan["build_seconds"]
        + len(plan["panels"]) * plan["panel_seconds"] * plan["attempts"]
        + len(plan["contrasts"]) * 2 * (len(plan["orders"]) + plan["replacements"]) * plan["arm_seconds"]
    )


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
    def clone(self, seal, timeout=None):
        expected = seal["identity"]["files"]
        host.space(self.root, sum(v["size"] for v in expected.values()))
        files = [self.state / name for name in expected]
        with workspace(self.root, "copy") as path:
            try:
                subprocess.run(
                    ["cp", "--reflink=auto", "--sparse=always", "--parents", "--", *expected, path],
                    cwd=self.state,
                    check=True,
                    timeout=timeout,
                )
            except subprocess.TimeoutExpired as exc:
                raise Disrupted("copy exceeded arm budget") from exc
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
    if any(r["status"] == "crash" for r in rows):
        return True
    if len(rows) != 2:
        return False
    a, b = rows
    if any(a[k] != b[k] for k in ("signature", "work")):
        return True
    for row in rows:
        m = row.get("metrics")
        if m and (
            m["errors"]
            or m["pending"]
            or m["replacements"]
            or not m["off_match"]
            or not m["hooks"]
            or any(u["errors"] for u in m["audits"].values())
        ):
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


def preflight(root, plan, seal, deps, groups_to_run):
    """Price every dependent replacement before spending the first one."""
    scheduled = []
    spent = set()
    for name, arms in groups_to_run:
        dependency = dependencies(name, deps)
        keys = [digest([plan, seal, arm, dependency]) for arm in arms]
        previous = [reusable(root, a["name"], key) for a, key in zip(arms, keys)]
        attempts = [sorted((root / "attempts" / a["name"]).glob("[0-9][0-9][0-9][0-9]")) for a in arms]
        counts = list(map(len, attempts))
        reusable_pair = all(previous) and len({p["result"]["group"] for p in previous}) == 1
        for paths, receipt in zip(attempts, previous):
            if [x.name for x in paths] != [f"{i + 1:04}" for i in range(len(paths))]:
                raise Disrupted("ambiguous attempt numbering, fresh output required")
            if receipt and receipt["number"] != len(paths):
                reusable_pair = False
            for i, path in enumerate(paths):
                status = outcome(path)
                if status not in ("ok", "interrupted", "crash") or (
                    status == "crash" and i + 1 < len(paths)
                ):
                    raise Disrupted("ambiguous measured outcome, fresh output required")
        if max(counts) > 1 or (max(counts) and not reusable_pair):
            if (
                name in spent
                or max(counts) > plan["attempts"]
                or (not reusable_pair and max(counts) >= plan["attempts"])
            ):
                raise Disrupted(f"{name} retry budget exhausted, fresh output required")
            spent.add(name)
        if not reusable_pair and max(counts):
            for paths in attempts:
                for path in paths:
                    if (
                        outcome(path) == "crash"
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


def execute(root, plan, seal, run, *, rows=None):
    """Re-evaluate sealed dependencies after each independently recoverable panel."""
    rows = [] if rows is None else rows
    deps = {}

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
                print(
                    f"Frozen tail coverage | deferred claims {gaps} | retain independent measurements",
                    flush=True,
                )
                # A changed capture can invalidate every pair. Check all
                # unconditional costs before even replacing the pressure panel.
                preflight(
                    root,
                    plan,
                    seal,
                    deps,
                    [
                        (k, v)
                        for k, v in groups(plan)
                        if k in plan["contrasts"] and not k.startswith("allocation")
                    ],
                )
            if name in plan["panels"]:
                yield from preflight(root, plan, seal, deps, [(name, arms)])
            elif (
                not name.startswith("allocation")
                or contention(deps["pressure"].get("brackets", []))["allocate"]
            ):
                pending.append((name, arms))
        yield from preflight(root, plan, seal, deps, pending)

    for name, arms, dependency, keys, counts, previous in schedule_groups():
        panel = name in plan["panels"]
        if previous:
            batch = [dict(p["result"], receipt=host.digest(p)) for p in previous]
        else:
            batch = []
            group = digest([keys, counts])
            for arm, key in zip(arms, keys):
                attempt = Attempt(root, arm["name"], key)
                attempt.stage("measure")
                try:
                    data = run(arm, attempt.path)
                    outcome = "ok"
                except (Disrupted, KeyboardInterrupt, hip.ValidationBudget):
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
            if failed_pair(batch):
                for r in batch:
                    write_json(
                        attempt_path(root, r).parent / ("rejected-" + str(r["attempt"])),
                        dict(group=group),
                    )
        rows.extend(batch)
        if panel:
            deps[name] = batch[0]
    return rows


def cpu_arm(arm, path):
    from .trial_replay import execute_fixture

    start = time.monotonic_ns()
    answers = execute_fixture(arm["build"])
    elapsed = time.monotonic_ns() - start
    return dict(ns=elapsed, work=len(answers), signature=digest(answers))


def rehearse(root, plan):
    with hip.limits(plan["wall"] - 10):
        return _rehearse(root, plan)


def _rehearse(root, plan):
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
            if not receipt.exists():
                with workspace(root, "replay") as folder:
                    write_json(receipt, dict(signature=continuation(folder)))
            seal = freeze(
                root / "manifest.json",
                dict(
                    plan=plan, native=file_digest(Path(_native.__file__)), restart=file_digest(receipt)
                ),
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
        for arm in arms:
            name = arm["name"]
            history = sorted((root / "attempts" / name).glob("[0-9][0-9][0-9][0-9]"))
            for path in history:
                status = outcome(path)
                if status == "ambiguous" or status == "crash" and arm["role"] != "c":
                    fresh = True
                elif status == "interrupted":
                    fresh |= int(path.name) >= plan["attempts"]
                elif status == "ok":
                    info = json.loads((path / "receipt.json").read_bytes())
                    if reusable(root, name, info["key"]):
                        last = name
                    elif path == history[-1] and len(history) >= plan["attempts"]:
                        fresh = True
    return last, fresh
