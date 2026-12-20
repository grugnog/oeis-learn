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


def replay_events(manager, directory=None):
    """Drive the real owners and selectors with the same external event tape."""
    from pathlib import Path
    from queue import SimpleQueue
    from tempfile import TemporaryDirectory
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
                    **_owner_state(pool, "handle"),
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
            if not pool.depth():
                break
            pool.dispatch()
        if pool.depth() or sorted(j for _, j, _, _ in credited) != list(range(96)):
            raise ValueError("lost or duplicate credit")
    # Repeated cursors above exercise scheduler handles. A restart needs real,
    # independently recoverable search jobs, probes and archived winners.
    with TemporaryDirectory(dir=directory) as root:
        return events + _restart_events(manager, Path(root), directory)


def _interrupt_fit(pipe, catalog, handler):
    """Initial child only. Exit after the second member of the burst starts."""
    from oeis_learn.workers import worker

    send = pipe.send

    def forward(message):
        send(message)
        if message[:2] == ("started", 3):
            raise SystemExit

    pipe.send = forward
    worker(pipe, catalog, handler)


def _collect_batch(pool):
    """Make the complete assigned batches available at one logical poll.

    Wait on the actual child transports, preserving each stream's frame order.
    Let the manager visit the ready slots, retire failures and publish callbacks.
    """
    from contextlib import ExitStack
    from queue import Empty, SimpleQueue
    from unittest.mock import patch

    with ExitStack() as frames:
        for slot in pool.slots:
            left = len(slot.active)
            if not left:
                continue
            ready = SimpleQueue()
            while left:
                try:
                    msg = slot.replies.get(timeout=None)
                except Empty:
                    continue  # A different native seat woke the shared reader.
                ready.put(msg)
                if msg[0] in ("closed", "timeout"):
                    break
                if msg[0] == "done":
                    left -= len(msg[1])
                    if left < 0:
                        raise ValueError("extra completion in assigned batch")
            frames.enter_context(patch.object(slot, "replies", ready))
        rows = pool.poll(0)
        if not rows or any(s.active for s in pool.slots):
            raise ValueError("incomplete controlled poll")
        return rows


def _owner_state(pool, key="cursor"):
    return {
        "fairness": pool.ordinary_since_optional,
        "assignments": [
            (s.lane, s.stage if s.active else "", [j[key] for j in s.active]) for s in pool.slots
        ],
        "queues": {s: [j[key] for j in q] for s, q in pool.queues.items()},
        "pending": [(s, j[key]) for s, j in pool.pending()],
        "audits": sorted(pool.pending_audits.items()),
        "probes": sorted(pool.pending_probes()),
        "reservations": sorted(pool.reserved_recipients),
        "depth": pool.depth(),
    }


def _resume_schedule(run):
    """Replay identical completion boundaries on the live or recovered owner."""
    from collections import Counter
    from unittest.mock import patch

    from .replay_sampler import evidence_seals, run_state
    from .trial_records import digest

    pool = run.workers
    submit, verify = pool.submit, pool.on_verified
    events, callbacks, completions = [], [], []

    def identity(stage, job):
        # Retries share a cursor. Bind the exact subset, fit, origin and evidence.
        return stage, job["cursor"], digest(job)

    pending = [identity(s, j) for s, q in pool.queues.items() for j in q]
    arrivals = []

    def enqueue(stage, job):
        arrivals.append(identity(stage, job))
        submit(stage, job)

    def publish(evidence, **kwargs):
        # The cache stamp includes the fixture file's inode and timestamps.
        # Validate it against its own source before comparing portable evidence.
        payload = evidence.copy()
        stamp = payload.pop("dependency")
        entry = evidence["entry"]
        if not stamp or stamp != run.reader.reuse_identity(entry, evidence["revision"]):
            raise ValueError("changed continuation catalog")
        callbacks.append((entry, evidence["structure"], digest(payload), kwargs))
        verify(evidence, **kwargs)

    def record(action, **detail):
        events.append(dict(action=action, **_owner_state(pool), callbacks=callbacks.copy(), **detail))

    def checkpoint(action):
        archive = run.archive
        record(
            action,
            format=archive.db.execute("PRAGMA user_version").fetchone()[0],
            generation=archive.generation,
            failure=run.last_worker_failure,
            model=run_state(run),
            order=(run.cursor, run.passes, run.ordinal, run.pass_usable, list(archive.entry_ids)),
            pages=list(run.decoded_pages),
            proposal_version=run.proposal_version,
            submitted=run.submitted,
            training=digest(archive.training_rows),
            loops=digest(archive.capture_loops(pool.pending_probes())),
            credit=[(entry, src) for entry in archive.entry_ids for src in archive.examples[entry]],
            historical=evidence_seals(run),
            jobs=pending if action == "snapshot" else arrivals.copy(),
        )

    def drain():
        while pool.depth():
            pool.dispatch()
            record("dispatch")
            rows = _collect_batch(pool)
            replies = [(identity(s, j), digest(v), e) for s, j, v, e in rows]
            completions.extend(key for key, _, _ in replies)
            run.accept_results(rows)
            record("poll", replies=replies)

    with patch.object(pool, "submit", enqueue), patch.object(pool, "on_verified", publish):
        checkpoint("snapshot")
        drain()
        for name in ("buffered", "fresh"):
            submitted, version = run.submitted, run.writer.version
            if name == "fresh":
                run.decode_pages()
            while run.decoded_pages:
                run.release_page()
                drain()
            run.train_pending()
            drain()
            if run.submitted <= submitted or run.writer.version <= version:
                raise ValueError(f"missing {name} submissions or update")
            checkpoint(name)
    audits = sum(s in ("admit", "cross_admit") for s, _, _ in completions)
    # Compare individual observations before checking the aggregate invariant,
    # so even an extra callback can be located at its first divergent poll.
    events[-1]["reconciled"] = (
        run.worker_failures == 1
        and len(callbacks) == audits
        and Counter(pending + arrivals) == Counter(completions)
    )
    return events


def _restart_events(manager, directory, cases):
    """Cut after a published prefix, a started failure and ordered requeue."""
    import json
    import random
    from unittest.mock import patch

    import torch

    from oeis_learn import _native, workers
    from oeis_learn import run as owner
    from oeis_learn.native_workers import NativeRecoveryWorker, NativeWorkers
    from oeis_learn.rewrite import review

    from .replay_sampler import evidence_seals
    from .trial_fixtures import fixture_catalog
    from .trial_replay import check_run, compare, opening

    catalog = fixture_catalog(directory)(
        {f"A{i:06d}": [(j, j) for j in range(0 if i <= 5 else -3, 40)] for i in range(1, 18)}
    )
    state = directory / "state"
    recovery = NativeRecoveryWorker if manager is NativeWorkers else workers.RecoveryWorker

    def open_run():
        with patch.object(owner, "Workers", manager), patch.object(owner, "RecoveryWorker", recovery):
            return owner.Run(
                catalog,
                state,
                "cpu",
                fast_workers=1,
                solver_workers=1,
                check_workers=1,
                cross_target_matching=True,
                proposal_batch_size=8,
                seed=731,
            )

    def prepare(run):
        prompt = json.loads(run.reader.prompt("A000001"))
        identity = "(program (return $index))"
        loop = (
            "(program (local $b bigint) (local $c control) (loop $c (to_control $index) "
            "(set $b (add (get $b) (int 1)))) (return (get $b)))"
        )
        # Replay an older, independently qualified loop without a cached witness.
        for program in (identity, loop):
            frozen = json.loads(_native.frozen_package(program, []))
            run.verified(
                review(run.reader, prompt, program, [], frozen, _native.guest_bytes(), rules=[])
            )
            if program == identity:
                run.train_pending()
        run.decode_pages()
        run.submit(prompt, identity)
        run.workers.dispatch()
        run.accept_results(_collect_batch(run.workers))
        for i in range(2, 6):
            run.submit(json.loads(run.reader.prompt(f"A{i:06d}")), identity)
        run.workers.dispatch()
        rows = _collect_batch(run.workers)
        run.accept_results(rows)
        if [(s, j["cursor"], e) for s, j, _, e in rows] != [
            ("fast", 2, None),
            ("fast", 3, "worker_failure"),
            ("visible", 1, None),
        ]:
            raise ValueError("missing completed prefix or interrupted sibling")
        # A real draw queues the separately persisted loop probe.
        next(run.archive.sample_examples(run.learning_rng, 1))
        run.save()

    previous = random.getstate()
    try:
        with torch.random.fork_rng():
            random.seed(731)
            with patch.object(workers, "worker", _interrupt_fit):
                live = open_run()
            # Close without the normal context manager's final publication.
            # Only the cut point may be visible to the resumed owner.
            with closing(live):
                prepare(live)
                # No audit has run yet. Do not let the uninterrupted branch warm
                # the restarted branch's comparison and qualification cache.
                live.workers.tested_path = str(directory / "control.sqlite")
                expected = _resume_schedule(live)
            proof = opening(state)
            with closing(open_run()) as restored:
                check_run(restored, proof, "cpu", [1, 1, 1])
                actual = _resume_schedule(restored)
                if diff := compare(expected, actual, cases):
                    raise ValueError(f"continuation drift at {diff['field']} ({diff['case']})")
                if not actual[-1]["reconciled"]:
                    raise ValueError("unreconciled worker completions")
                restored.save()
                sealed = evidence_seals(restored)
            before, after = actual[0], actual[-1]
            if not (
                before["format"] == 6
                and before["probes"]
                and before["reservations"]
                and before["fairness"]
                and before["pages"]
                and before["historical"]
                and set(before["historical"]) < set(sealed)
                and sorted(after["credit"]) == [(entry, src) for entry, src, _ in sealed]
            ):
                raise ValueError("incomplete restart or duplicate credit")
            return [expected[0], dict(before, action="reopen"), *actual[1:]]
    finally:
        random.setstate(previous)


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
    seats = [Assignment(owner, scheduler.open(i, "check"), i) for i in range(12)]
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
        slots=len(seats),
        handles=count,
        length_crossings=len(seats),
        refill_crossings=1 + len(choices),
        length_peak_bytes=peak,
        refill_cpu_ns=distribution(gaps),
        length_cpu_ns=distribution(lengths),
    )
