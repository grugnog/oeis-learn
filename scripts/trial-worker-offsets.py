#!/usr/bin/env python3
"""Compare fast-worker notifications and audit single-offset recovery on the pinned catalog."""

import argparse
from collections import Counter
from contextlib import ExitStack, closing
import hashlib
import json
import math
import os
from pathlib import Path
import runpy
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
REFERENCE = "990726e488b9685731d115c34acad63c716a5394"
SCENARIOS = ("sparse", "bursty", "backlogged")
ORDER = ("A", "B", "B", "A")


def fixed_inputs(path):
    if path.is_file():
        return json.loads(path.read_text())
    programs = ["$index", "(int 0)", "(param.get p0)", "(add $index (param.get p0))"]
    jobs = [dict(cursor=i, structure=f"(program (return {programs[i % 4]}))",
                 prompt=dict(terms=[[str(n), str(n + i % 7)] for n in range(4)]), subset=list(range(4)))
            for i in range(1024)]
    batch = dict(jobs=jobs, pauses=[0.001, 0.004, 0.002], cadence=32)
    return dict(endpoints=batch, verified=batch)


class CountLock:
    """Count actual owner and relay acquisitions only in the untimed verification pass."""
    def __init__(self, lock):
        self.lock = lock
        self.owner = threading.get_ident()
        self.counts = Counter()

    def __enter__(self):
        self.lock.acquire()
        self.counts["owner" if threading.get_ident() == self.owner else "relay"] += 1

    def __exit__(self, *exc):
        self.lock.release()


def workload(pool, batch, scenario):
    from assessment.replay_fast import measure
    jobs = batch["jobs"]
    width = 32 if scenario == "bursty" else len(jobs)
    backlog = {"sparse": 2, "bursty": 32, "backlogged": 96}[scenario]
    delays, receipts = [], []
    for start in range(0, len(jobs), width):
        # Each burst drains completely. measure() verifies every local cursor.
        wave = [dict(job, cursor=i) for i, job in enumerate(jobs[start:start + width])]
        row = measure(pool, wave, batch["pauses"], batch["cadence"], True, backlog)
        receipts.append(row)
        delays.extend(pool.delays)
    delays.sort()
    seconds = sum(r["seconds"] for r in receipts)
    return dict(jobs=len(jobs), cpu_ns_per_job=sum(r["cpu_ns"] for r in receipts) / len(jobs),
                jobs_per_second=len(jobs) / seconds, refills=len(delays),
                p99_refill_ms=delays[math.ceil(len(delays) * .99) - 1] if delays else None,
                output_sha256=hashlib.sha256("".join(r["result_sha256"] for r in receipts).encode()).hexdigest())


def worker_block():
    from assessment.replay_fast import TimedWorkers
    from oeis_learn.timing import CoordinatorTiming
    batches = fixed_inputs(Path("/inputs/jobs.json"))
    result = {}
    with closing(TimedWorkers(2, solver_workers=16, check_workers=8, timing=CoordinatorTiming(True))) as pool:
        warm = dict(batches["endpoints"], jobs=batches["endpoints"]["jobs"][:64])
        workload(pool, warm, "sparse")
        for scenario in SCENARIOS:
            batch = batches["endpoints" if scenario == "sparse" else "verified"]
            original = pool._wake_lock
            counted = CountLock(original)
            pool._wake_lock = counted
            try:
                verify = workload(pool, batch, scenario)
            finally:
                pool._wake_lock = original
            timed = workload(pool, batch, scenario)
            if verify["output_sha256"] != timed["output_sha256"]:
                raise ValueError(f"{scenario} verification and timing outputs differ")
            result[scenario] = dict(**timed, lock_acquisitions=dict(counted.counts),
                                    relay_locks_per_job=counted.counts["relay"] / timed["jobs"])
    return result


def child(action, arm, revision):
    from oeis_learn import _native
    if _native.build_revision() != revision:
        raise ValueError("loaded learner differs from the requested revision")
    if action == "index":
        builder = _native.VisibleIndexBuilder("/catalog", f"/receipts/{arm}.sqlite")
        while not builder.step():
            pass
        return dict(index_format=_native.VISIBLE_INDEX_FORMAT)
    return worker_block()


def catalog_result(catalog, work):
    with closing(sqlite3.connect(":memory:", uri=True)) as db:
        for name, path in (("ref", work / "A.sqlite"), ("candidate", work / "B.sqlite"),
                           ("inventory", catalog / "inventory.sqlite")):
            db.execute(f"ATTACH DATABASE ? AS {name}", (path.resolve().as_uri() + "?mode=ro",))
        db.row_factory = sqlite3.Row
        metadata = {name: dict(db.execute(f"SELECT * FROM {name}.metadata").fetchone())
                    for name in ("ref", "candidate")}
        if metadata["ref"]["revision"] != metadata["candidate"]["revision"]:
            raise ValueError("the two catalog revisions differ")
        for name in metadata:
            db.execute(f"""CREATE TEMP VIEW {name}_terms AS SELECT m.entry, l.indices, m.digest
                           FROM {name}.members m JOIN {name}.layouts l ON l.id=m.layout""")
        if db.execute("SELECT * FROM ref_terms EXCEPT SELECT * FROM candidate_terms LIMIT 1").fetchone():
            raise ValueError("a previously indexed ID disappeared or changed its ordered visible terms")
        recovered = [r[0] for r in db.execute("SELECT entry FROM candidate_terms EXCEPT SELECT entry FROM ref_terms")]
        flagged = dict(db.execute("SELECT aid, entry_oid FROM inventory.entries WHERE error='malformed explicit offset'"))
        if set(recovered) - flagged.keys():
            raise ValueError("new indexed IDs outside the legacy offset exclusions")
        if metadata["ref"]["invalid_rows"] - metadata["candidate"]["invalid_rows"] != len(recovered):
            raise ValueError("invalid-row and recovered-ID counts disagree")
        left = sorted(flagged.keys() - set(recovered))
        examples = {}
        for aid in [*recovered[:8], *left[:8]]:
            blob = subprocess.check_output(["git", "--git-dir", str(catalog / "oeisdata.git"),
                                            "cat-file", "blob", flagged[aid]])
            examples[aid] = [line for line in blob.decode("utf-8", errors="replace").splitlines()
                             if line.startswith(f"%O {aid} ")]
    return dict(metadata=metadata, flagged=len(flagged), recovered=len(recovered), still_excluded=len(left),
                recovered_ids=recovered, pinned_offset_examples=examples)


def worker_result(blocks):
    summary = {}
    for case in SCENARIOS:
        rows = [r[case] for r in blocks]
        if len({r["output_sha256"] for r in rows}) != 1 or any(not r["refills"] for r in rows):
            raise ValueError(f"{case} changed per-cursor outputs or lacks refill observations")
        a, b, c, d = rows

        def pairs(metric):
            return [round(100 * (y[metric] / x[metric] - 1), 2) for x, y in ((a, b), (d, c))]

        summary[case] = dict(cpu_percent_change=pairs("cpu_ns_per_job"),
                             relay_lock_percent_change=pairs("relay_locks_per_job"),
                             throughput_percent_change=pairs("jobs_per_second"),
                             refill_p99_ms=[r["p99_refill_ms"] for r in rows])
    sparse = summary["sparse"]["refill_p99_ms"]
    busy = summary["backlogged"]
    a, b, c, d = (r["backlogged"]["cpu_ns_per_job"] for r in blocks)
    spread = 100 * abs(a-d) / min(a,d)
    if min(sparse[1:3]) > max(sparse[0], sparse[3]):
        decision = "sparse_refill_regression"
    elif (max(busy["cpu_percent_change"]) < -spread and max(busy["relay_lock_percent_change"]) < 0
          and max(sparse[1:3]) <= max(sparse[0], sparse[3])
          and all(max(m["throughput_percent_change"]) >= 0 for m in summary.values())):
        decision = "advance_to_live_pair"
    else:
        decision = "inconclusive"
    return dict(order=ORDER, scenarios=summary, backlogged_reference_cpu_spread_percent=spread, decision=decision)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=Path(os.getenv("OEIS_CATALOG", "/home/owen/oeis-corpus-001")))
    parser.add_argument("--jobs", type=Path, help="existing focused inputs/jobs.json (normally auto-detected)")
    parser.add_argument("--output", type=Path, help="new results directory (default: unique directory under home)")
    args = parser.parse_args()
    catalog = args.catalog.expanduser().resolve()
    if not all((catalog / f).exists() for f in ("inventory.sqlite", "snapshot.json", "oeisdata.git")):
        parser.error(f"expected the pinned inventory, snapshot and Git cache under {catalog}; use --catalog or OEIS_CATALOG")
    if args.jobs and not args.jobs.expanduser().is_file():
        parser.error(f"missing requested jobs file: {args.jobs}")
    if not shutil.which("podman"):
        parser.error("this workstation trial needs Podman")
    jobs = (args.jobs or Path.home() / "oeis-g95-focused/inputs/jobs.json").expanduser().resolve()
    candidate = subprocess.check_output(["git", "-C", REPO, "rev-parse", "HEAD"], text=True).strip()
    if args.output:
        out = args.output.expanduser().resolve()
        if out.is_relative_to(catalog):
            parser.error("choose an output directory outside the input catalog")
        if out.exists():
            parser.error(f"output already exists: {out}; omit --output for a fresh directory")
        out.mkdir(parents=True)
    else:
        out = Path(tempfile.mkdtemp(prefix="oeis-worker-offsets-", dir=Path.home()))
    print(f"Results: {out}", flush=True)
    trial = runpy.run_path(str(REPO / "scripts/trial-focused.py"))
    if os.environ.get("OEIS_HIP_IMAGE"):
        os.environ.pop("OEIS_HIP_IMAGE")  # Each arm must use its own revision-labelled image.
    report = dict(reference=REFERENCE, candidate=candidate, catalog=str(catalog), worker_blocks=[])
    def save():
        path = out / "result.pending"
        path.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
        path.replace(out / "result.json")
    with ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=out)))
        receipts = work / "receipts"
        receipts.mkdir()
        inputs = work / "inputs"
        inputs.mkdir()
        if jobs.is_file():
            shutil.copyfile(jobs, inputs / "jobs.json")
            report["jobs"] = dict(source=str(jobs), sha256=hashlib.sha256((inputs / "jobs.json").read_bytes()).hexdigest())
        else:
            report["jobs"] = dict(source="built-in deterministic native fits")
        revisions = dict(A=REFERENCE, B=candidate)
        images = trial["images_for"](revisions, work, stack)
        report["images"] = images
        def run(action, arm):
            print(f"{action} {arm}", flush=True)
            # A lost notification is itself a possible trial failure. Keep a
            # stuck worker block from preventing the independent catalog audit.
            entry = ["timeout", "--kill-after=5", "600", "python3"] if action == "workers" else ["python3"]
            command = ["podman", "--runtime=crun", "run", "--rm", "--init", "--network=none", "--userns=keep-id",
                       "--entrypoint", entry[0], "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "OMP_NUM_THREADS=1",
                       "--volume", f"{REPO / 'scripts'}:/trial/scripts:ro", "--volume", f"{REPO / 'assessment'}:/trial/assessment:ro",
                       "--volume", f"{inputs}:/inputs:ro", "--volume", f"{catalog}:/catalog:ro",
                       "--volume", f"{receipts}:/receipts:rw", images[arm], *entry[1:], "/trial/scripts/trial-worker-offsets.py",
                       "_child", action, arm, revisions[arm]]
            return json.loads(subprocess.check_output(command, text=True))
        save()
        errors = {}
        try:
            for arm in ORDER:
                report["worker_blocks"].append(run("workers", arm))
                save()
            report["workers"] = worker_result(report["worker_blocks"])
        except (subprocess.CalledProcessError, ValueError) as exc:
            errors["workers"] = str(exc)
        save()
        try:
            for arm in ("A", "B"):
                run("index", arm)
            report["catalog_result"] = catalog_result(catalog, receipts)
        except (subprocess.CalledProcessError, sqlite3.Error, ValueError) as exc:
            errors["catalog"] = str(exc)
        report.update(complete=not errors, errors=errors)
        save()
        if errors:
            raise SystemExit(f"Trial failed: {errors}. Partial results: {out / 'result.json'}")
    print(f"Workers: {report['workers']['decision']}. Newly usable catalog IDs: {report['catalog_result']['recovered']}.")
    print(f"Return {out / 'result.json'}")


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "_child":
        print(json.dumps(child(*sys.argv[2:])))
    else:
        main()
