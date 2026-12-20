"""Closed checkout-only experiment schedule and restartable arm collection."""

import os
import runpy
import tempfile
import time
import traceback
from contextlib import contextmanager
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from scripts import profile_capture as host

from .sampler_files import checkpoint, write_json
from .trial_metrics import contention
from .trial_records import CONTROL, Attempt, digest, reusable

ROOT = Path(__file__).resolve().parents[1]
BUILDS = {
    "R": CONTROL,
    "K": "5071c2570742d9fc2ae1f52d8c3388d5e9d98817",
    "B": "c021ff30bd6605d28cc01781b75348048d66d064",
    "KB": "04c7c9ba2eb777fd373968e50bf78c3aa122b8f2",
    "inputs": "48a32f5e91a9c3d8407d472e036600806fd7a08b",
}
ROUTES = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")


def schedule(mode):
    if mode not in ("screen", "cpu"):
        raise ValueError("qualification requires a reviewed combination and screen digest")
    hip = mode == "screen"

    def compare(left, right, conditional=False):
        return dict(left=left, right=right, conditional=conditional)

    return dict(
        version=1,
        mode=mode,
        unit="cost",
        gain=0.03,
        orders=["rc", "cr", "rc"],
        reader=digest(
            {
                name: (ROOT / "assessment" / name).read_bytes()
                for name in (
                    "trial_workstation.py",
                    "trial_review.py",
                    "trial_metrics.py",
                    "trial_device.py",
                    "trial_replay.py",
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
                "cached": compare("repeat", "once"),
                "extra": compare("once", "repeat"),
                "combined": compare("repeat", "twice"),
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


@dataclass
class Source:
    state: Path
    catalog: Path
    root: Path

    def lock(self):
        check_paths(self.state, self.catalog, self.root)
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
    def clone(self, seal):
        expected = seal["identity"]["files"]
        host.space(self.root, sum(v["size"] for v in expected.values()))
        files = [self.state / name for name in expected]
        with tempfile.TemporaryDirectory(dir=self.root, prefix="copy-") as dest:
            profile()["prepare"](self.state, files, dest)
            path = Path(dest)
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


def execute(root, plan, seal, run, *, rows=None):
    """Pairs are the smallest reusable unit. Failures are durable observations."""
    rows = [] if rows is None else rows
    deps = {}
    replacements = set()
    for name, arms in groups(plan):
        panel = name in plan["panels"]
        if (
            name.startswith("allocation")
            and not contention(deps.get("pressure", {}).get("brackets", []))["allocate"]
        ):
            continue
        if name != "capture" and plan["panels"] and deps["capture"]["status"] != "ok":
            break
        dependency = (
            ()
            if name == "capture"
            else tuple(
                deps[k]["signature"] if k == "capture" else deps[k]["receipt"]
                for k in (("capture", "pressure") if name.startswith("allocation") else ("capture",))
                if k in deps
            )
        )
        keys = [digest([plan, seal, arm, dependency]) for arm in arms]
        previous = [reusable(root, a["name"], k) for a, k in zip(arms, keys)]
        counts = [len(host.history(root, a["name"])) for a in arms]
        if max(counts) > 1:
            if name in replacements:
                raise ValueError("pair replacement budget exceeded")
            replacements.add(name)
        if all(previous) and len({p["result"]["group"] for p in previous}) == 1:
            batch = [dict(p["result"], receipt=host.digest(p)) for p in previous]
        else:
            if max(counts):
                if any(p and p["result"]["status"] == "crash" for p in previous) or any(
                    list((root / "attempts" / a["name"]).glob("[0-9]*/failure.log")) for a in arms
                ):
                    raise Disrupted("cannot repeat a failed candidate")
                if max(counts) >= plan["attempts"] or name in replacements:
                    raise Disrupted("retry budget exhausted")
                replacements.add(name)
            batch = []
            group = digest([keys, counts])
            for arm, key in zip(arms, keys):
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
                        for k in ("ns", "work", "signature", "brackets", "metrics")
                        if k in data
                    },
                )
                write_json(attempt.path / "values.json", row)
                receipt = attempt.finish("completed", row)
                batch.append(dict(row, receipt=host.digest(receipt)))
        rows.extend(batch)
        if panel:
            deps[name] = batch[0]
    return rows


def cpu_arm(arm, path):
    from .trial_replay import fixed_replay

    runs = {"once": 1, "twice": 2, "repeat": 4}[arm["build"]]
    before = fixed_replay()
    start = time.monotonic_ns()
    results = [fixed_replay() for _ in range(runs)]
    elapsed = time.monotonic_ns() - start
    if any(events != before or events[-1]["pending"] for events in results):
        raise ValueError("continuation drift")
    return dict(ns=elapsed, work=len(before), signature=digest(before))


def rehearse(root, plan):
    import fcntl

    from .sampler_files import file_digest
    from .trial_records import freeze
    from .trial_review import read, write_archive

    check_paths(root)
    if root.exists() and not (root / "manifest.json").is_file():
        raise ValueError("use a fresh output")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(root, os.O_DIRECTORY | os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if any(p.is_symlink() for p in root.rglob("*")):
            raise ValueError("redirected output")
        from oeis_learn import _native

        seal = freeze(
            root / "manifest.json",
            dict(
                plan=plan,
                native=file_digest(Path(_native.__file__)),
                code={p.name: file_digest(p) for p in Path(__file__).parent.glob("trial_*.py")},
            ),
        )["id"]
        rows = []
        try:
            execute(root, plan, seal, cpu_arm, rows=rows)
        finally:
            write_archive(root, plan, rows, True, seal)
        return read(root / "review.zip")["complete"]
    finally:
        os.close(fd)
