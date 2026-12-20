"""Matched owner-visible queue replay. Run timings outside concurrent tests."""

from collections import defaultdict
from contextlib import closing
import resource
import time

from scripts.profile_report import distribution


def echo(reader, stage, jobs):
    return [job["cursor"] for job in jobs]


def exercise(pool, streams, *, timeout=120, handler=echo):
    """Bound outstanding work, measuring each logical job through owner collection."""
    pending = {}
    latency = defaultdict(list)
    jobs = iter(streams)
    batch = next(jobs, None)
    deadline = time.monotonic() + timeout
    cpu, wall = time.process_time_ns(), time.monotonic_ns()
    while pending or batch:
        if not pending and batch:
            for stage, job in batch:
                key = (stage, job["cursor"])
                if key in pending:
                    raise ValueError("duplicate cursor in stream")
                pending[key] = time.monotonic_ns()
                pool.submit(stage, job)
            batch = next(jobs, None)
        for stage, job, result, failure in pool.poll(0.05):
            key = (stage, job["cursor"])
            if failure or (
                handler is echo
                and stage not in ("admit", "cross_admit")
                and result != key[1]
            ):
                raise ValueError(f"unsettled worker reply on {stage}")
            latency[stage].append(time.monotonic_ns() - pending.pop(key))
        if time.monotonic() > deadline:
            raise TimeoutError("unfinished queue replay")
    elapsed = time.monotonic_ns() - wall
    process = time.process_time_ns() - cpu
    n = sum(map(len, latency.values()))
    return dict(
        work=n,
        elapsed_ns=elapsed,
        cpu_ns=process,
        cpu_per_job=process / n,
        rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        arrival_to_owner_ns={k: distribution(v) for k, v in latency.items()},
    )


def local(manager, load, repeat=5):
    sizes = {"sparse": [1] * 120, "burst": [8, 96, 1, 40], "saturated": [97] * 5}[load]
    stages = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")

    def blocks():
        cursor = 0
        for n in sizes * repeat:
            rows = []
            for _ in range(n):
                rows.append((stages[cursor % 6], dict(cursor=cursor)))
                cursor += 1
            yield rows

    with closing(
        manager(None, handler=echo, fast_workers=1, solver_workers=2, check_workers=2)
    ) as pool:
        exercise(
            pool,
            [
                [
                    ("fast", dict(cursor=-1)),
                    ("solver", dict(cursor=-2)),
                    ("visible", dict(cursor=-3)),
                ]
            ],
        )
        exercise(
            pool,
            [
                [("solver", dict(cursor=i)) for i in range(4)]
                + [("visible", dict(cursor=i + 4)) for i in range(4)]
            ],
        )
        return exercise(pool, blocks())
