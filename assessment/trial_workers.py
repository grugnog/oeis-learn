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
                handler is echo and stage not in ("admit", "cross_admit") and result != key[1]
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

    with closing(manager(None, handler=echo, fast_workers=1, solver_workers=2, check_workers=2)) as pool:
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


def replay_events(manager):
    """Drive the real owners and selectors with the same external event tape."""
    from queue import SimpleQueue
    from unittest.mock import patch
    from oeis_learn.autoscale import StartupScaler

    events, callbacks, credited = [], [], []
    scaler = StartupScaler(4)
    with closing(
        manager(
            None,
            fast_workers=2,
            solver_workers=2,
            check_workers=1,
            handler=echo,
            on_verified=callbacks.append,
        )
    ) as pool:

        def record(action, rows=()):
            credited.extend((s, j["handle"], v, e) for s, j, v, e in rows)
            events.append(
                dict(
                    action=action,
                    fairness=pool.ordinary_since_optional,
                    assignments=[(s.lane, s.stage, [j["handle"] for j in s.active]) for s in pool.slots],
                    queues={k: [j["handle"] for j in q] for k, q in pool.queues.items()},
                    pending=[(s, j["handle"]) for s, j in pool.pending()],
                    probes=sorted(pool.pending_probes()),
                    depth=pool.depth(),
                    reservations=sorted(pool.reserved_recipients),
                    sizing=scaler.report(),
                    callbacks=callbacks.copy(),
                    credit=credited.copy(),
                )
            )

        def assign(slot, stage):
            slot.replies = SimpleQueue()
            record("dispatch")

        pool._send = assign
        stages = list(pool.queues)
        for i in range(96):
            stage = stages[i % 6]
            job = dict(handle=i, cursor=i // 12, subset=[i % 3], audit_id=str(i))
            if stage == "cross_admit" and i < 12:
                job.update(
                    reserved=True, prompt={"entry": str(i)}, fit={"structure": "s", "assignment": []}
                )
            pool.submit(stage, job)
            record("submit")
            if i == 0:
                pool.dispatch(fast_only=True)
        pool.dispatch()
        for tick in range(64):
            if tick == 1:
                pool.add_worker("check")
                record("growth")
            if tick == 2:
                with patch.object(pool, "_start", side_effect=OSError("exhausted")):
                    try:
                        pool.add_worker("solver")
                    except OSError:
                        record("failed growth")
            if tick < 4:
                frame = dict(
                    seconds=5,
                    busy=0.9,
                    p95_queue_ms=8,
                    median_service_ms=1,
                    assigned_worker_s=0,
                    queue_end=1,
                    failures={},
                )
                scaler.observe(
                    dict(solver=frame, check=frame),
                    dict(cpu_headroom=2, minimum_available_bytes=2 << 30),
                    pool.add_worker,
                )
                record("sizing")
            for i, slot in enumerate(pool.slots):
                if not slot.active:
                    continue
                job = slot.active[0]
                slot.replies.put(("started", job["cursor"], 1))
                if tick == 0 and i == 2:
                    slot.replies.put(("closed", None, None))
                else:
                    slot.replies.put(("done", [job["handle"]], 2))
            # No notify byte. The owner must drain all simultaneous completions.
            record("poll", pool.poll(0))
            if tick == 2:
                pending = pool.pending()
                record("snapshot")
                with closing(manager(None, handler=echo)) as reopened:
                    for stage, job in pending:
                        reopened.submit(stage, job)
                    assert sorted((s, j["handle"]) for s, j in reopened.pending()) == sorted(
                        (s, j["handle"]) for s, j in pending
                    )
                record("reopen")
            if not pool.depth():
                break
            pool.dispatch()
        if pool.depth() or sorted(j for _, j, _, _ in credited) != list(range(96)):
            raise ValueError("lost or duplicate credit")
    return events


def socket_cost(manager, split, repeat=10):
    """Isolated diagnostic. Include the supervisor thread and count actual reads."""
    from oeis_learn.timing import CoordinatorTiming
    import os
    from unittest.mock import patch

    timing = CoordinatorTiming(True)
    with (
        patch.dict(os.environ, OEIS_HANDOFF_METRICS="1"),
        closing(
            manager(
                None,
                handler=echo,
                fast_workers=split[0],
                solver_workers=split[1],
                check_workers=split[2],
                timing=timing,
            )
        ) as pool,
    ):

        def stream(size):
            for tick in range(size):
                yield [
                    (stage, dict(cursor=i * 3 + j))
                    for i in range(48)
                    for j, stage in enumerate(("fast", "solver", "visible"))
                ]

        exercise(pool, stream(2))
        probe = timing.handoffs
        samples = []
        before = probe.counts.copy()
        observe = probe.observe

        def record(stage, metric, ns):
            if metric == "ready_refill_ns":
                samples.append(ns)
            observe(stage, metric, ns)

        probe.observe = record
        cost = exercise(pool, stream(repeat))
        delta = probe.counts - before
        return dict(
            cpu=cost["cpu_per_job"],
            work=cost["work"],
            reads=sum(v for k, v in delta.items() if k.endswith(".socket_reads")),
            refill=distribution(samples),
        )


def scheduler_cost(count, repeats=3000):
    """Isolate owner crossings and temporary allocations on a fixed queue prefix."""
    import tracemalloc

    from oeis_learn import _native
    from oeis_learn.native_workers import Assignment

    class Owner:
        scheduler = _native.Scheduler()
        jobs = {}

    owner = Owner()
    scheduler = owner.scheduler
    seats = [
        Assignment(owner, scheduler.open(i, "check"), i) for i in range(12)
    ]
    items = list(range(count))
    scheduler.submit_many("admit", items)
    lengths = []
    gaps = []
    for _ in range(repeats):
        start = time.thread_time_ns()
        choices = scheduler.select(False)
        for i, stage, handles in choices:
            scheduler.assign(i, i, stage, handles)
        mid = time.thread_time_ns()
        if sum(map(len, seats)) != count:
            raise ValueError("missing assignment")
        lengths.append(time.thread_time_ns() - mid)
        gaps.append(mid - start)
        for i, stage, handles in reversed(choices):
            scheduler.requeue(stage, scheduler.take(i, i, len(handles)))
    tracemalloc.start()
    try:
        for i, stage, handles in scheduler.select(False):
            scheduler.assign(i, i, stage, handles)
        tracemalloc.reset_peak()
        baseline = tracemalloc.get_traced_memory()[0]
        for seat in seats:
            len(seat)
        peak = tracemalloc.get_traced_memory()[1] - baseline
    finally:
        tracemalloc.stop()
    return dict(
        slots=len(seats), handles=count, length_crossings=len(seats),
        refill_crossings=1 + len(choices), length_peak_bytes=peak,
        refill_cpu_ns=distribution(gaps), length_cpu_ns=distribution(lengths),
    )
