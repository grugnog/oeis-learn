"""Real process replay adapted from the Spec 009 driver at b16194b3."""

import hashlib
import json
import os
import time


def coordinator_inputs(directory, case):
    """Pinned successful fits, including an origin miss and a decisive late sibling."""
    from fixtures.catalog import fixture_catalog
    from fixtures.admission import proposal

    sizes = {"wide": (1000, 24), "small": (96, 24), "tail": (8, 1024), "mixed": (96, 24)}
    n, length = sizes[case]
    rows = {"A000001": [(k, k + (k == 3)) for k in range(24)]}
    requests = []
    for i in range(1, n + 1):
        shift = 0 if case == "wide" else i
        count = 1024 if case == "mixed" and i > 88 else length
        rows[f"A{i+1:06}"] = [(k, k + shift + (k == count - 1 and i % 4 == 0))
                               for k in range(count)]
        if shift:
            requests.append(proposal(i, "(program (return (add $index (param.get p0))))", [str(i)]))
    if case == "mixed":
        rows.update({f"A{1000+i:06}": [(k, k + (k == 23 and i % 4 == 0)) for k in range(24)]
                     for i in range(1000)})
        rows["A003000"] = [(k, k + (k == 11361)) for k in range(11362)]
        rows["A003001"] = [(k, k) for k in range(-50, 100, 3)]
        requests += [proposal(97), proposal(98), proposal(99, "(program (return (add $index (int 0))))")]
    if case == "wide":
        requests.append(proposal())
    for req in requests:
        req.update(run="replay", model_version=12, policy="standard", rng_ref="seed/8/" + str(req["cursor"]))
    return fixture_catalog(directory)(rows), requests


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def torch_state(device):
    import torch
    return torch.get_rng_state(), (torch.cuda.get_rng_state(device) if torch.device(device).type == "cuda" else None)


def learner_proof(learner, rng, view, first, last):
    """On a private, disposable writer only. Never publish the look-ahead step."""
    from fixtures.storage_oracle import digest
    from oeis_learn.training_snapshot import learning_step

    chain = hashlib.sha256()
    for n in range(first, last+1):
        step = learning_step(view._db, n)
        if not step or step["step"] != n:
            raise ValueError("missing ordered support receipt")
        chain.update(bytes.fromhex(digest(step)))
    saved = learner.capture()
    result = dict(learning=digest(saved), optimizer=digest(saved["optimizer"]),
                  rng=digest(rng.getstate()), version=saved["version"], draws=chain.hexdigest(),
                  torch_rng=digest(torch_state(learner.device)))
    if not learner.update(view, rng, (8, 8)):
        raise ValueError("missing next deterministic update")
    result["next_step"] = digest([learning_step(view._db, last+1), learner.capture(),
                                  rng.getstate(), torch_state(learner.device)])
    return result


class Trace:
    """Record ordered publications and learner permits, then replay outside the window."""

    def __init__(self):
        self.actions = []
        self.points = []
        self.epoch = 1  # Standalone traces can replay an initial publisher without a Run.

    def pin(self, learner, rng, step):
        from copy import deepcopy
        self.initial = deepcopy(learner.capture())
        self.device = learner.device
        self.initial_rng = rng.getstate()
        self.initial_torch = torch_state(self.device)
        self.first = step+1

    def attach(self, run):
        publisher = run.archive.publisher
        publish, update = publisher.publish, run.update_learner
        self.snapshot = publisher.snapshot
        self.epoch = getattr(publisher, "epoch", 1)

        def counters():
            # Read the indexed publication counter. Counting the entire verdict
            # table after each batch adds work proportional to archive size.
            row = run.archive.db.execute("SELECT n FROM evaluation_counts WHERE key='new_verdicts'").fetchone()
            return (0 if row is None else row[0]), run.training_metrics["optimizer_steps"]

        opening_checks, opening_steps = counters()
        if hasattr(run, "learner") and not hasattr(self, "initial"):
            self.pin(run.learner, run.learning_rng,
                     run.archive.db.execute("SELECT step FROM learning_state").fetchone()[0])

        def point():
            when = time.monotonic()
            checks, steps = counters()
            checks -= opening_checks
            steps -= opening_steps
            previous_checks, previous_steps = self.points[-1][1:] if self.points else (0, 0)
            if checks < previous_checks or steps < previous_steps:
                raise ValueError("replay work counter reset")
            self.points.append((when, checks, steps))

        def record(batch=None, *, withdraw=()):
            result = publish(batch, withdraw=withdraw)
            self.actions.append(("publish", batch, tuple(withdraw)))
            point()
            return result

        def learn(*sizes):
            state, version = run.learning_rng.getstate(), run.writer.version
            result = update(*sizes)
            if run.writer.version != version:
                self.actions.append(("learn", state, sizes, version))
                point()
            return result

        publisher.publish, run.update_learner = record, learn

    def verify_learner(self, resumed, image=""):
        """Check the actual saved optimizer and prefix against a fresh ordered replay."""
        from scripts.profile_workload import learner_error

        a = resumed.archive
        step, = a.db.execute("SELECT step FROM learning_state").fetchone()
        proof = learner_proof(resumed.learner, resumed.learning_rng, a.view, self.first, step)
        roots = self.replay(image, verify_step=step)
        order = [(act[0], act[1] and act[1]["seal"], act[2]) if act[0] == "publish"
                 else (act[0], act[2], act[3]) for act in self.actions]
        result = dict(proof, replay=roots, learner_replay=self.proof, delivery_order=_digest(order))
        if error := learner_error(result):
            raise ValueError(error)
        return result

    def replay(self, image="", *, verify_step=None):
        from contextlib import closing
        from random import Random
        import torch
        from oeis_learn import _native, publication
        from oeis_learn.learning import Learner

        device = torch.device(getattr(self, "device", "cpu"))
        with torch.random.fork_rng(devices=[device] if device.type == "cuda" else []), closing(_native.Store(image)) as db:
            owner = publication.Publisher(db, self.snapshot, self.epoch)
            if hasattr(self, "initial"):
                learner = Learner(device)
                learner.restore(self.initial, trained=bool(self.initial["optimizer"]["state"]))
                rng = Random(0)
                rng.setstate(self.initial_rng)
                torch.set_rng_state(self.initial_torch[0])
                if device.type == "cuda":
                    torch.cuda.set_rng_state(self.initial_torch[1], device)
            view = None
            for action in self.actions:
                if action[0] == "publish":
                    # Rebuild independently of live incremental refresh, even on
                    # an origin-only change. Consecutive tickets change usage,
                    # never the ordered membership or suppliers.
                    view = None
                    owner.publish(action[1], withdraw=action[2])
                else:
                    _, state, sizes, version = action
                    if state != rng.getstate() or version != learner.writer.version:
                        raise ValueError("learner replay RNG or input version mismatch")
                    if view is None:
                        view = owner.training()
                    if not learner.update(view, rng, sizes):
                        raise ValueError("replay lost a learner permit")
            roots = owner.verify()
            if verify_step is not None:
                self.proof = learner_proof(learner, rng, view or owner.training(), self.first, verify_step)
            return roots


def prepare_cut(root, state, options, depth, trace):
    """Grow unrelated misses in deterministic cursor order, save and reopen."""
    from fixtures.admission import proposal
    from fixtures.drivers import drain_run
    from oeis_learn.run import Run
    if depth:
        with Run(root, state, "cpu", **options) as run:
            trace.attach(run)
            for i in range(1, depth+1):
                row = proposal(1000+i, "(program (return (add $index (param.get p0))))", [str(-i)])
                run.archive.enqueue([row])
                run.advance_evaluation([])
                drain_run(run)
    trace.points.clear()


def completions(points, start):
    """Offsets in nanoseconds and increments from the opening cut, excluding idle polls."""
    events = []
    checks = steps = 0
    for when, settled, applied in points:
        if (settled, applied) != (checks, steps):
            events.append([round((when-start)*1e9), settled-checks, applied-steps])
            checks, steps = settled, applied
    return events


def windows(points, start, wall, duration):
    """Keep all thirds, with late and whole selected in advance."""
    end = duration or wall
    # Fixed work includes the publication that crosses each count boundary.
    # Timed windows are half open, including at the transition to drain.
    samples = [(round((t-start)*1e9)/1e9, n, s) for t, n, s in points]
    result = []
    previous = (0, 0, 0)
    for i in range(1, 4):
        if duration:
            elapsed = end*i/3 if i < 3 else end
        elif i < 3:
            elapsed = next(t for t, done, _ in samples if done*3 >= points[-1][1]*i)
        else:
            elapsed = wall
        values = [row for row in samples if (row[0] < elapsed if duration else row[0] <= elapsed)]
        _, n, version = values[-1] if values else (0, 0, 0)
        result.append(dict(seconds=elapsed-previous[0], checks=n-previous[1], steps=version-previous[2]))
        previous = elapsed, n, version
    return result


def cutoff(flow, duration):
    """The common offered prefix, including queued and not-yet-due arrivals."""
    due, entered, completed = (sum(row[i] < duration for row in flow) for i in (1, 2, 3))
    return dict(due=due, entered=entered, completed=completed, owned=entered-completed,
                waiting=due-entered, future=len(flow)-due)


def helper_clock(slots=()):
    """Linux process clocks of live workers plus already reaped children."""
    import resource
    import sys

    if sys.platform != "linux":
        raise ValueError("worker CPU clocks require Linux")
    waited = resource.getrusage(resource.RUSAGE_CHILDREN)
    # Linux MAKE_PROCESS_CPUCLOCK(pid, CPUCLOCK_SCHED), all threads of that pid.
    live = sum(time.clock_gettime_ns((~slot.process.pid << 3) | 2) for slot in slots)
    return live + round((waited.ru_utime + waited.ru_stime) * 1e9)


def execute(base, mode="paced", *, depth=0, duration=None, audit=False, waves=None, held_out=False,
            accelerator="cpu", diagnostic=False, periodic=False):
    from fixtures.drivers import drain_run
    from oeis_learn.run import Run

    if waves is not None:
        return sustained(base, mode, depth, duration, waves, held_out, accelerator, diagnostic, periodic)
    root, requests = coordinator_inputs(base, "mixed")
    state = base / "state"
    schedule = [(0, 8), (.5, 16), (1., 24), (1.5, 32), (2., 64), (2., 88), (2.01, 97),
                 (2.02, 98), (2.03, 99)]
    if mode == "burst":
        schedule = [(0, end) for _, end in schedule]
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=2)
    stats = {"schedule": hashlib.sha256(json.dumps((requests, schedule), sort_keys=True).encode()).hexdigest()}
    trace = Trace()
    prepare_cut(root, state, options, depth, trace)
    begin = time.monotonic()
    with Run(root, state, "cpu", **options) as run:
        if audit:
            from fixtures.storage_oracle import digest
            trace.attach(run)
            baseline = run.archive.stats()
            opening_steps = run.training_metrics["optimizer_steps"]
            opening_version = run.writer.version
            stats["start"] = digest([run.archive.publisher.verify(), depth, options, run.learner.capture(),
                                     run.learning_rng.getstate(), baseline["pending"]])
            stats["start_counts"] = {k: baseline.get(k, 0) for k in ("programs", "work_removed", "pending")}
            stats["execution_target"] = run.archive.execution_target
            stats["retained_saves"] = len(run.archive.points._records())
            stats["starting_bytes"] = sum(p.stat().st_blocks*512 for p in state.rglob("*") if p.is_file())
        if audit:
            stats["helper_start_ns"] = helper_clock(run.workers.slots)
        start, cpu = time.monotonic(), time.process_time()
        run.archive.enqueue(requests[:1])
        run.advance_evaluation([])
        stats["startup"] = start - begin
        releases = [(1, 0)]
        offered = [requests[0]["cursor"]]
        at = 1
        queue = []
        for delay, end in schedule:
            while run.archive.defer_intake(run.archive.ledger.ready_training(), 2):
                run.poll_results(.01)
            while time.monotonic() < start + delay:
                run.poll_results(max(0, min(.01, start + delay - time.monotonic())))
            releases.append((end, time.monotonic()-start))
            run.archive.enqueue(requests[at:end])
            offered.extend(r["cursor"] for r in requests[at:end])
            at = end
            run.advance_evaluation([])
            queue.append(run.archive.ledger.pending())
            if end in (32, 88):
                drain_run(run)
            if end == 32:
                t = time.monotonic()
                run.save()
                stats["routine_version"] = run.writer.version
                stats["routine"] = time.monotonic() - t
                if audit:
                    stats["save_ids"] = [run.archive.points.head["generation"]]
        t = time.monotonic()
        drain_run(run)
        stats["drain"] = time.monotonic() - t
        t = time.monotonic()
    stop, used = time.monotonic(), time.process_time()
    if audit:
        stats["startup_cpu"] = cpu
        stats["helper_stop_ns"] = helper_clock()
        stats["cleanup"] = stats["stop"] = stop-t
        stats["first_update"] = next(when-start for when, _, version in trace.points if version)
        stats["clock_resolution"] = time.get_clock_info("monotonic").resolution
        stats["duration"] = duration
        stats["demand"] = [r["cursor"] for r in requests]
        stats["thirds"] = windows(trace.points, start, stop-start, duration)
        stats["demand_exhausted"] = bool(duration and trace.points[-1][0] < start+duration)
    stats.update(wall=stop-start, cpu=used-cpu, final=run.shutdown_timing["publication_seconds"], queue=queue)
    stats.update(options=options, mode=mode, depth=depth, offered_ids=offered, releases=releases)
    t = time.monotonic()
    resumed = Run(root, state, "cpu", **options)
    try:
        stats["restore"] = time.monotonic() - t
        a = resumed.archive
        res = a.stats()
        if audit:
            stats["save_ids"].append(a.points.head["generation"])
            stats["maint_done"] = not (res["pending"] or res["pending_visible"] or resumed.ready_fits)
            stats["read_keys"] = sorted(a.view.support)[:64]
        stats.update({k: res.get(k) for k in ("pending", "pending_visible", "work_added", "work_removed",
                                               "programs", "pairs", "checked", "reused", "guest_calls")})
        stats.update(version=resumed.writer.version, failed=resumed.worker_failures,
                     eligible=len(a.entry_ids), roots=a.publisher.verify(),
                     usage=a.db.execute("SELECT offered,sampled,used FROM learning_state").fetchone())
        rows = a.db.execute("SELECT entry,evaluation,digest FROM recipient_verdicts ORDER BY 1,2").fetchall()
        stats["resolved"] = len(rows)
        stats["verdicts"] = hashlib.sha256(json.dumps(rows).encode()).hexdigest()
        if audit:
            stats.update(inventory=a.snapshot["inventory"], recipients=_digest([r[0] for r in rows]),
                         members=_digest(sorted(a.entry_ids)))
            for name in ("work_added", "work_removed", "checked", "reused", "programs", "pairs", "guest_calls"):
                stats[name] -= baseline.get(name, 0)
            checks = res["new_verdicts"] - baseline["new_verdicts"]
            steps = resumed.training_metrics["optimizer_steps"] - opening_steps
            if (trace.points[-1][1:] != (checks, steps)
                    or (checks, steps) != (stats["resolved"], stats["version"] - opening_version)):
                raise ValueError("replay counters disagree with restored work")
            stats.update(parked=res["parked"], steps=steps, backlog=baseline["pending"],
                         final_steps=stats["version"]-stats["routine_version"])
        expected = dict(resolved=1098, reused=2004, eligible=823, version=3, work_added=99,
                        work_removed=99, pending=0, pending_visible=0, failed=0)
        bad = {k: stats[k] for k in expected if stats[k] != expected[k]}
        if bad or stats["routine_version"] >= stats["version"]:
            raise ValueError(f"unexpected replay endpoint {bad} or no learning after save")
        if audit:
            stats.update(trace.verify_learner(resumed))
    finally:
        resumed.close()
    if audit:
        if stats["roots"] != stats["replay"]:
            raise ValueError(f"delivery replay mismatch {stats['roots']} {stats['replay']}")
    if audit:
        stats["cpu_stop"] = used
    return stats


def live_trial(base, variant, repeats, updates):
    """Five equal waves on a disposable run, including real optimizer updates."""
    from fixtures.drivers import drain_run
    from fixtures.storage_oracle import digest
    from oeis_learn import compact, training_snapshot
    from oeis_learn.run import Run

    if variant not in ("original", "receipts", "steps", "combined", "combined-parallel", "split", "split-parallel"):
        raise ValueError("unknown live trial")
    if not 1 <= repeats <= 4 or updates < 1:
        raise ValueError("need 1–4 copies per fit and positive updates")
    root, requests = coordinator_inputs(base, "small")
    state = base / "state"
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=1)
    trace = Trace()
    with Run(root, state, "cpu", **options) as run:
        if variant != "original":
            compact.enable_live_trial(run.archive.db, receipts=variant != "steps", steps=variant != "receipts")
        split = variant.startswith("split")
        run.archive.points.split = split
        run.archive.points.range_workers = 2 if variant.endswith("-parallel") else 1
        trace.attach(run)
        timing = run.timing
        timing.switch(timing.phase)
        start, cpu = timing.wall, time.process_time()
        initial = {name: value[0] for name, value in timing.totals.items()}
        for wave in range(5):
            # Keep each producing cursor distinct, including identical fits.
            batch = []
            for i in range(16 * wave, 16 * (wave + 1)):
                for copy in range(repeats):
                    cursor = 1 + i * repeats + copy
                    batch.append(dict(requests[i], cursor=cursor, rng_ref=f"seed/8/{cursor}"))
            run.archive.enqueue(batch)
            run.advance_evaluation([])
            drain_run(run)
            for _ in range(updates):
                run.update_learner(8, 8)
            if wave < 4:
                run.save()
        # The fifth publication is the normal stop, including the final drain.
    timing.switch(timing.phase)
    wall, cpu = (timing.wall - start) / 1e9, time.process_time() - cpu
    saves = list(timing.publications)
    if ([s["generation"] for s in saves] != list(range(1, 6))
            or any(s["outcome"] != "complete" for s in saves)
            or any("verify_ranges" not in s["phases"] for s in saves[2:])):
        raise ValueError("missing save or incomplete rotation")
    # Charge each nanosecond once, even when a save polls for worker results.
    outside = {name: value[0] - initial.get(name, 0) for name, value in timing.totals.items()}
    for save in saves:
        for name, (elapsed, _) in save["phases"].items():
            outside[name] -= elapsed
    if (min(outside.values()) < 0 or sum(outside.values()) + sum(
            s["end_ns"] - s["start_ns"] for s in saves) != timing.wall - start):
        raise ValueError("inconsistent live timing boundaries")

    # Keep the readback and independent replay outside the training clock.
    t = time.monotonic()
    resumed = Run(root, state, "cpu", **options)
    try:
        restore = time.monotonic() - t
        archive = resumed.archive
        points = archive.points
        stats = archive.stats()
        attempts, = archive.db.execute("SELECT count(*) FROM proposals_seen").fetchone()
        steps = resumed.training_metrics["optimizer_steps"]
        fresh = stats["new_verdicts"]
        if (archive.generation != 5 or archive.rejected or resumed.ready_fits or stats["pending"]
                or stats["pending_visible"] or resumed.worker_failures or steps < updates * 5
                or attempts != repeats * 80 or trace.points[-1][1:] != (fresh, steps)):
            raise ValueError("changed endpoint or incomplete live trial")
        cuts = []
        for number in range(1, 6):
            marker, _ = points.record(number, require_learner=number >= 4)
            if (("ranges" in marker) != split
                    or (points.root / marker["work"]).is_file() != (number >= 4 and not split)):
                raise ValueError("unexpected standalone image inventory")
            cuts.append((marker["inputs"]["roots"], marker["step_history"]))
        first = training_snapshot.learning_step(archive.db, 1)
        last = training_snapshot.learning_step(archive.db, steps)
        proof = trace.verify_learner(resumed)
        if not first or not last or cuts[-1][0] != proof["replay"]:
            raise ValueError("live replay changed a root or dropped a step")
        training = dict(steps=steps, fresh=fresh, attempts=attempts, chain=digest([cuts, first, last]),
                        learner=proof["learning"], rng=proof["rng"])
        image_bytes = points.head["ranges"]["bytes"] if split else (points.root / points.head["work"]).stat().st_size
        recovery_bytes = sum(p.stat().st_blocks * 512 for p in points.root.rglob("*") if p.is_file())
    finally:
        resumed.close()
    return dict(variant=variant, training=training, wall=wall, cpu=cpu, restore=restore, outside_save_ns=outside,
                image_bytes=image_bytes, recovery_bytes=recovery_bytes,
                save_ns=[s["end_ns"] - s["start_ns"] for s in saves],
                checkpoint_phases=[s["phases"] for s in saves],
                checkpoint_counts={k: v for k, v in timing.counters.items()
                                   if k.endswith(("_written_bytes", "_reused_bytes"))})


def variety_trial(base, variant, count, history, *, seed=8181, recording=None):
    """Time the observer on actual independent submissions. Never use operator state."""
    from unittest.mock import patch
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_run
    from fixtures.storage_oracle import digest
    from fixtures.storage_variety import (
        LEGACY, compact_trial_schema, draws, estimate, estimated_observer, registers, storage_key,
    )
    from oeis_learn import _native, novelty
    from oeis_learn.run import Run

    if variant not in ("exact", "compact", "estimated") or count < 2 or history < 0:
        raise ValueError("invalid observer trial")
    root = fixture_catalog(base)({"A000001": [(i, i) for i in range(24)],
                                  "A000002": [(i, i*i + 11*(i % 3)) for i in range(24)]})
    state = base / "state"
    options = dict(seed=seed, fast_workers=1, solver_workers=1, check_workers=1)
    period = "trial-period"
    initial = [*LEGACY, *draws(history, 30001, "unique")]
    timings = dict(promotion=0, probe=0, normalization=0)
    offered, fits, keys, pauses = [], [], [], []

    def timed(name, fn, *args):
        before = time.monotonic_ns()
        value = fn(*args)
        timings[name] += time.monotonic_ns()-before
        return value

    promote = _native.promote_templates

    def measure_promotion(*args):
        return timed("promotion", promote, *args)

    with patch.object(_native, "promote_templates", measure_promotion), Run(root, state, "cpu", **options) as run:
        run.run_id = f"{seed:032d}"
        db = run.archive.db
        if variant == "compact":
            compact_trial_schema(db)
        observer = run.novelty
        observer.period = period
        if variant == "estimated":
            observer = run.novelty = estimated_observer(period)
            observer.attach(run.archive)

        def compact_probe(key):
            # Only this disposable arm has an indexed binary key. Promotion
            # still uses the real writer and its uncommitted staging table.
            if db.execute("""SELECT 1 FROM trial_members WHERE
                         period=(SELECT id FROM trial_periods WHERE name=?) AND key=? AND generation<=?""",
                          (period, storage_key(key), run.archive.generation)).fetchone():
                return
            if db.execute("INSERT OR IGNORE INTO templates VALUES(?,?)", (period, key)).rowcount:
                observer.template_count += 1
                observer.template_sum += novelty.template_term(period, key)

        record = compact_probe if variant == "compact" else observer.record_template
        before = time.monotonic_ns()
        for key in initial:
            record(key)
        seed_ns = time.monotonic_ns()-before
        run.save()
        seed_promotion = timings["promotion"]
        timings["promotion"] = 0
        observe, fit = observer.observe, run._fit_result

        def track(key):
            keys.append(key)
            timed("probe", record, key)

        def receipt(stage, job, result):
            if job.get("proposal_source") == "independent":
                fits.append((job["cursor"], stage, job["structure"], job["subset"], result["outcome"],
                             result.get("assignment")))
            return fit(stage, job, result)

        observer.record_template = track
        observer.observe = lambda *args: timed("normalization", observe, *args)
        run._fit_result = receipt
        # Freeze the companion model tree and isolate independent opportunities.
        # The regular release path still generates all raw draws and handles fitting.
        run.edit_proposals = lambda prompts, rows: {}
        run.budget = lambda: 8
        propose = run.propose

        def submission(prompt, tree, *args, **kwargs):
            if kwargs.get("source") == "independent":
                offered.append((prompt, tree, kwargs["tags"]))
            return propose(prompt, tree, *args, **kwargs)

        run.propose = submission
        prompt = next(p for p in run.catalog_pages(1)[0] if p["entry"] == "A000002")
        start = time.monotonic_ns()
        for i in range(1, count+1):
            run.decoded_pages.append([(prompt, "(program (return $index))")])
            run.release_page()
            drain_run(run)
            if i in (count//2, count):
                run.update_learner(8, 8)
            if i == count//2:
                t = time.monotonic_ns()
                run.save()
                pauses.append(time.monotonic_ns()-t)
    end = time.monotonic_ns()
    pauses.append(round(run.shutdown_timing["publication_seconds"]*1e9))
    t = time.monotonic_ns()
    resumed = Run(root, state, "cpu", **options)
    try:
        restore = time.monotonic_ns()-t
        a = resumed.archive
        stats = a.stats()
        saved, report = resumed.novelty.snapshot(), resumed.novelty.report()
        members = set(initial).union(keys)
        persisted = {key for key, in a.db.execute("SELECT digest FROM proposal_templates WHERE period=?", (period,))}
        failures = sum(item[4] not in ("fitted", "needs_solver") for item in fits)
        steps = resumed.training_metrics["optimizer_steps"]
        if (a.rejected or a.generation != 3 or resumed.ready_fits or resumed.worker_failures
                or stats["pending"] or stats["pending_visible"] or len(offered) != count or len(keys) != count
                or steps < 2 or not failures or saved != observer.snapshot()):
            raise ValueError("incomplete independent draw, failure, save or recovery control")
        observer_bytes = None
        if variant == "estimated":
            blob = saved["template_variety"]
            raw = registers(members)
            metadata = dict(template_period=period, template_method=saved["template_method"],
                            variety=report["variety"],
                            estimated_canonical_submissions=report["estimated_canonical_submissions"])
            observer_bytes = len(blob) + len(novelty.encode(metadata))
            if (persisted or blob[-32768-32:-32] != raw or report["estimated_canonical_submissions"] != estimate(raw)
                    or observer_bytes > 65536 or timings["promotion"] or seed_promotion):
                raise ValueError("unbounded or incorrect observer")
        else:
            if persisted != members or saved["template_count"] != len(members):
                raise ValueError("changed exact diagnostic membership")
        from fixtures.storage_oracle import observer_cut
        checkpoints = [observer_cut(a.points, g, initial + keys[:n], method=variant, period=period)
                       for g, n in ((2, count//2), (3, count))]
        failed_receipts = list(a.db.execute("SELECT id,digest,failed FROM proposals_seen WHERE failed IS NOT NULL ORDER BY rowid"))
        behavior = digest([offered, fits, keys, saved["history"], saved["counts"], resumed.rng.getstate(),
                           resumed.learning_rng.getstate(), resumed.learner.capture(), a.publisher.verify(),
                           stats["new_verdicts"], stats["learning_step"]])
        image = (a.points.root / a.points.head["work"]).stat().st_size
        # The private writer is discarded below. Check its next real draw
        # and optimizer permit only after measuring and freezing the cut.
        next_update = learner_proof(resumed.learner, resumed.learning_rng, a.view, steps, steps)
        if recording is not None:
            # Record once from the exact run, after the timed window and
            # independent next-update checks. Never rewrite the held-out draws.
            if variant != "exact":
                raise ValueError("record from exact membership only")
            with recording.open("x") as stream:
                json.dump(dict(period=period, initial=initial, keys=keys), stream)
        return dict(variant=variant, behavior=behavior, submitted=len(offered), failures=failures, steps=steps,
                    checkpoints=checkpoints, failed_receipts=digest(failed_receipts), next_update=next_update,
                    retained_keys=len(persisted), distinct=len(members), observer_bytes=observer_bytes,
                    probe_ns=timings["probe"], normalization_ns=timings["normalization"],
                    seed_ns=seed_ns, seed_promotion_ns=seed_promotion, promotion_ns=timings["promotion"],
                    elapsed_ns=end-start, training_ns=end-start-sum(pauses),
                    checkpoint_ns=sum(pauses), restore_ns=restore, save_ns=pauses,
                    image_bytes=image)
    finally:
        resumed.close()


def donor_program(number):
    """Distinct grammar-compatible structures returning the index on this cut."""
    if not 0 <= number < 2**16:
        raise ValueError("structure outside fixture range")
    # Constant-only trees can disappear under the normal rewrite policy.
    term = "(add $index (int 1))"
    for bit in f"{number:016b}":
        op = "mul" if bit == "1" else "add"
        term = f"({op} $index {term})"
    return f"(program (return (select (lt $index (int 0)) {term} $index)))"


def sustained_inputs(base, options, depth, waves, held_out, accelerator):
    """Warm a real populated archive, or consume only a verified disposable copy."""
    from fixtures.admission import proposal
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_run
    from oeis_learn.run import Run

    if not 6 <= waves <= 8192:
        raise ValueError("use 6–8192 waves per replay")
    if depth == "stopped":
        fits = json.loads((base / "fits.json").read_text())
        if len(fits) != waves or len({r["cursor"] for r in fits}) != waves:
            raise ValueError("need one distinct stopped fit per wave")
        return base / "catalog", fits
    if depth not in (0, 1, 10):
        raise ValueError("unknown history size")
    offset = 32768 if held_out else 0
    rows = {"A000001": [(k, -k) for k in range(24)]}
    rows.update({f"A{j:06}": [(k, k) for k in range(24)] for j in range(2, 18)})
    root = fixture_catalog(base)(rows)
    if depth:
        with Run(root, base / "state", accelerator, **options) as run:
            for i in range(depth * 8):
                run.archive.enqueue([proposal(i+1, donor_program(offset+i))])
                run.advance_evaluation([])
                drain_run(run)
            if run.archive.stats()["new_verdicts"] != depth * 8 * 16 or run.worker_failures:
                raise ValueError("incomplete history")
    # Identical suffix and cursor space for all three ages.
    return root, [proposal(1000+i, donor_program(offset+1000+i)) for i in range(waves)]


class Ownership:
    """Observe accepted leases and their actual releases, independently of offers."""

    def __init__(self, run):
        from oeis_learn.evaluation import unpack

        self.events, self.training = [], []
        owners = {}
        ledger = run.archive.ledger
        submit, finish, advance = ledger.submit, ledger.finish, ledger.yield_work
        deliveries = run.archive.deliveries

        def admit(key, *args, **kwargs):
            accepted = submit(key, *args, **kwargs)
            if accepted:
                # The controlled workload prescribes one distinct fit per group.
                proposal, = unpack(kwargs["results"][0])["proposals"]
                cursor = owners[key] = proposal["cursor"]
                self.events.append((time.monotonic(), cursor, "fresh"))
            return accepted

        def move(lease, **kwargs):
            advance(lease, **kwargs)
            self.events.append((time.monotonic(), owners[lease.work_id], kwargs.get("queue") or lease.queue))

        def release(lease):
            finish(lease)
            self.events.append((time.monotonic(), owners.pop(lease.work_id), "release"))

        def observed(*args, **kwargs):
            for proposals, delta in deliveries(*args, **kwargs):
                yield proposals, delta
                for proposal in proposals:
                    self.events.append((time.monotonic(), proposal["cursor"], "visible"))

        ledger.submit, ledger.finish, ledger.yield_work = admit, release, move
        run.archive.deliveries = observed
        self.training.append((None, list(run.pending_training_draws), run.learn_due))

        def track(fn):
            def wrapper(*args, **kwargs):
                result = fn(*args, **kwargs)
                state = list(run.pending_training_draws), run.learn_due
                if self.training[-1][1:] != state:
                    self.training.append((time.monotonic(), *state))
                return result
            return wrapper
        run.advance_evaluation = track(run.advance_evaluation)
        run.train_pending = track(run.train_pending)

    def report(self, start, resumed, stats):
        closing = {k: stats[k] for k in ("ready", "leased", "parked", "pending_checks", "pending_layouts",
                                         "pending_visible", "pending_audits", "pending_repairs", "oldest_age")}
        closing.update(ready_fits=len(resumed.ready_fits), inflight=resumed.workers.depth())
        return dict(ownership=[[round((t-start)*1e9), cursor, op] for t, cursor, op in self.events],
                    training_queue=[[round((t-start)*1e9) if t else 0, draws, due] for t, draws, due in self.training],
                    pending_training=list(resumed.pending_training_draws), learn_due=resumed.learn_due,
                    closing_work=closing, maint_done=not any(closing.values()))


def restore_identity(run):
    a = run.archive
    return _digest([a.generation, a.points.head["work"], a.points.head["learner"],
                    run.writer.version, a.publisher.verify(), run.learning_rng.getstate()])


def sustained(base, mode, depth, duration, waves, held_out, accelerator, diagnostic, periodic=False):
    from fixtures.drivers import drain_run
    from fixtures.storage_oracle import digest
    from oeis_learn.run import Run

    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=2)
    preparation = time.monotonic_ns()
    root, fits = sustained_inputs(base, options, depth, waves, held_out, accelerator)
    state, oracle = base / "state", base / "oracle.sqlite"
    due = [i * .125 if mode == "paced" else 0. for i in range(waves)]
    saves_at = [waves//3, 2*waves//3]
    trace = Trace()
    flow, queue, pauses, save_ids = [], [], [], []
    routine_windows, settlements = [], []
    prepare_ns = time.monotonic_ns()-preparation
    start_open = time.monotonic()
    with Run(root, state, accelerator, **options) as run:
        archive = run.archive
        startup = time.monotonic() - start_open
        baseline = archive.stats()
        if (archive.rejected or bool(depth) != bool(archive.generation) or run.ready_fits
                or any(baseline[k] for k in ("pending", "pending_visible", "parked", "pending_audits"))):
            raise ValueError("need an intact drained starting cut")
        trace.attach(run)
        steps0, version0 = run.training_metrics["optimizer_steps"], run.writer.version
        counts = {k: baseline[k] for k in ("new_verdicts", "work_removed", "pending", "programs", "learning_step")}
        counts.update(generation=archive.generation, version=version0)
        roots = archive.publisher.verify()
        opening = digest([roots, counts, archive.generation, run.learner.capture(), run.learning_rng.getstate()])
        if depth == "stopped":
            from oeis_learn import compact, evidence
            for item in fits:
                key = evidence.receipt_key("proposal/v1", item["run"].encode(), str(item["cursor"]).encode())
                if compact.proposal_seen(archive.db, key):
                    raise ValueError("stopped trace reuses a completed cursor")
            # Compare the saved continuation, including parked ownership,
            # epoch and review cursors, before starting either timed writer.
            from fixtures.storage_oracle import opening_digest
            opening = digest([opening, opening_digest(archive), archive.configuration])
        archive.db.backup_to(oracle)
        initial_bytes = sum(p.stat().st_blocks*512 for p in state.rglob("*") if p.is_file())
        retained = len(archive.points._records())
        target = archive.execution_target
        limits = _digest([archive.configuration, archive.ledger.allowances, archive.ledger.slice_limit,
                          archive.ledger.max_bytes, archive.ledger.max_pending])
        failed = run.worker_failures
        # The full arrival trace is locked before the clock. A burst is
        # continuously backlogged. Paced demand uses absolute deadlines.
        owners = Ownership(run)
        from contextlib import nullcontext
        timing = nullcontext()
        if diagnostic:
            from fixtures.storage_trace import GroupTrace
            timing = GroupTrace(run)
        if periodic:
            settle = run.settle_checkpoint
            def settle_cut(*, wait=True):
                pending = archive.points.pending
                if pending is None:
                    return settle(wait=wait)
                before = time.monotonic()
                result = settle(wait=wait)
                if archive.points.pending is None:
                    after = time.monotonic()
                    if archive.generation != pending.generation or settlements[-1] is not None:
                        raise ValueError("unbound settlement")
                    settlements[-1] = [before-start, after-start]
                    pauses[-1] += after-before
                    save_ids.append(archive.generation)
                return result
            run.settle_checkpoint = settle_cut
        with timing as detail:
            worker_start = helper_clock(run.workers.slots)
            cpu, start = time.process_time(), time.monotonic()
            n = 0
            while n < waves:
                if detail:
                    detail.begin(n)
                release = due[n]
                # Submit multiple independent groups to both check workers in
                # burst mode. Preserve the same exact checkpoint boundaries.
                limit = next(k for k in [*saves_at, waves] if k > n)
                batch = fits[n:min(n + (4 if mode == "burst" else 1), limit)]
                remaining = start + release - time.monotonic()
                if remaining > 0:
                    with run.timing.span("scheduled_wait"):
                        time.sleep(remaining)
                admitted = time.monotonic() - start
                archive.enqueue(batch)
                n += len(batch)
                run.advance_evaluation([])
                queue.append(archive.ledger.pending())
                drain_run(run)
                completed = time.monotonic() - start
                flow.extend([request["cursor"], release, admitted, completed] for request in batch)
                # A deterministic opportunity per wave even when membership
                # already existed at the starting cut.
                for _ in batch:
                    run.update_learner(8, 8)
                if detail:
                    detail.end(n, start, trace, queue[-1])
                if n in saves_at:
                    if periodic:
                        run.settle_checkpoint()  # Charge backpressure to the prior capture.
                        run.last_save = run.clock()-3601
                    before = time.monotonic()
                    if periodic:
                        if not run.maybe_save():
                            raise ValueError("missing due save")
                    else:
                        run.save()
                    after = time.monotonic()
                    routine_windows.append([before-start, after-start])
                    settlements.append(None)
                    pauses.append(after-before)
                    if not periodic or archive.points.pending is None:
                        save_ids.append(archive.generation)
                    routine_version = run.writer.version
            if periodic:
                run.settle_checkpoint()
        final_start = time.monotonic()
    stop, spent = time.monotonic(), time.process_time()
    worker_stop = helper_clock()
    wall = stop - start
    shutdown = run.shutdown_timing
    pauses.append(shutdown["publication_seconds"])
    parts = windows(trace.points, start, wall, duration)
    at_cut = cutoff(flow, duration) if duration else None
    first = next(t-start for t, _, steps in trace.points if steps)
    t = time.monotonic()
    resumed = Run(root, state, accelerator, **options)
    try:
        restore = time.monotonic() - t
        a = resumed.archive
        end = a.stats()
        steps = resumed.training_metrics["optimizer_steps"] - steps0
        checks = end["new_verdicts"] - baseline["new_verdicts"]
        save_ids.append(a.generation)
        if (a.rejected or resumed.ready_fits or resumed.worker_failures != failed or end["pending_audits"]
                or trace.points[-1][1:] != (checks, steps) or steps < waves or checks <= 0
                or steps != resumed.writer.version-version0 or steps != end["learning_step"]-counts["learning_step"]
                or save_ids != list(range(save_ids[0], save_ids[0]+3))):
            raise ValueError("unreconciled durable replay")
        final_roots = a.publisher.verify()
        evidence = hashlib.sha256()
        for row in a.db.execute("SELECT entry,evaluation,digest FROM recipient_verdicts ORDER BY 1,2"):
            evidence.update(json.dumps(row, separators=(",", ":")).encode() + b"\n")
        deltas = {k: end[k] - baseline[k] for k in ("work_added", "work_removed", "checked", "reused",
                                                   "guest_calls", "pairs", "programs", "positions", "fuel",
                                                   "resident_hits")}
        result = dict(deltas, version=resumed.writer.version, eligible=len(a.entry_ids), failed=0,
                      roots=final_roots, verdicts=evidence.hexdigest(), final_steps=resumed.writer.version-routine_version,
                      pending=end["pending"], pending_visible=end["pending_visible"], parked=end["parked"],
                      read_keys=sorted(a.view.support)[:64])
        result.update(owners.report(start, resumed, end), final_cut=restore_identity(resumed), limits=limits)
        before_replay = time.monotonic_ns()
        result.update(trace.verify_learner(resumed, oracle))
        if detail:
            result["diagnostics"] = dict(groups=detail.groups, preparation_ns=prepare_ns,
                                         verification_ns=before_replay-round((t+restore)*1e9),
                                         replay_ns=time.monotonic_ns()-before_replay)
    finally:
        resumed.close()
    if result["replay"] != final_roots:
        raise ValueError("delivery replay mismatch")
    from scripts.profile_workload import work_cut
    row = dict(result, start=opening, start_counts=counts, execution_target=target, retained_saves=retained,
                active_interval=[round(start*1e9), round(stop*1e9)],
                accelerator=accelerator, held_out=held_out,
                starting_bytes=initial_bytes, schedule=_digest([fits, due, saves_at]), startup=startup,
                demand=[r["cursor"] for r in fits], offered_ids=[r[0] for r in flow], flow=flow,
                depth=depth, mode=mode, steps=steps, resolved=checks, backlog=counts["pending"],
                wall=wall, cpu=spent-cpu, startup_cpu=cpu, cpu_stop=spent, first_update=first,
                helper_start_ns=worker_start, helper_stop_ns=worker_stop, save_ids=save_ids,
                save_ns=[round(p*1e9) for p in pauses], routine=round(pauses[0]*1e9)/1e9,
                final=round(pauses[-1]*1e9)/1e9, cleanup=stop-final_start, stop=stop-final_start,
                restore=restore, clock_resolution=time.get_clock_info("monotonic").resolution,
                queue=queue, duration=duration, thirds=parts, cutoff=at_cut, routine_windows=routine_windows, settlement_windows=settlements,
                completions=completions(trace.points, start),
                demand_exhausted=bool(duration and at_cut["completed"] == waves),
                drain=wall-duration if duration else shutdown["drain_seconds"],
                drain_checks=checks-sum(p["checks"] for p in parts),
                drain_steps=steps-sum(p["steps"] for p in parts))
    row["owned_cut"] = work_cut(row)
    return row


def grow_entry(base, extra, accelerator="cpu"):
    """Build once per arm and size, outside the measured read processes."""
    from fixtures.admission import proposal
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_run
    from oeis_learn.run import Run

    entry = "A000002"
    root = fixture_catalog(base)({"A000001": [(i, -i) for i in range(24)],
                                  entry: [(i, i) for i in range(24)]})
    keys = [(entry, donor_program(i)) for i in range(64)]
    with Run(root, base / "state", accelerator, seed=8181, fast_workers=1, solver_workers=1, check_workers=2) as run:
        for start in range(0, 64 + extra, 16):
            run.archive.enqueue([proposal(i+1, donor_program(i)) for i in range(start, min(start+16, 64+extra))])
            run.advance_evaluation([])
            drain_run(run, learn=False)
        support = run.archive.view.support
        if len(support) != 64 + extra or not all(key in support for key in keys) or run.worker_failures:
            raise ValueError("same-entry donor population changed")
        ordered = sorted(support)
        keys = [ordered[i*(len(ordered)-1)//63] for i in range(64)]
        roots = run.archive.publisher.verify()
        generation = run.archive.generation + 1
    return dict(read_keys=keys, fanout=len(support), roots=roots, save_ids=[generation], accelerator=accelerator)


def read_block(base, operation, repeats):
    """One cold process, followed by warm requests. Leave the OS cache alone."""
    from oeis_learn.run import Run

    report = json.loads((base / "report").read_text())
    keys = [tuple(x) for x in report["read_keys"]]
    start = time.monotonic_ns()
    run = Run(base / "catalog", base / "state", report.get("accelerator", "cpu"), seed=8181,
              fast_workers=1, solver_workers=1, check_workers=2)
    try:
        restore = time.monotonic_ns() - start
        archive = run.archive

        def read(page):
            if operation == "restore":
                return archive.generation
            if operation == "point":
                return archive.publisher.verdict(archive.view.support[page[0]])
            if operation == "donor":
                return [archive.view.donor(*key) for key in page]
            raise ValueError("unsupported read operation")

        pages = []
        for i in range(repeats + 1):
            if not keys:
                pages.append([])
                continue
            offset = (0, len(keys)//2, len(keys)-1)[i % 3]
            order = keys[offset:] + keys[:offset]
            if i % 2:
                order = [order[0], *order[:0:-1]]
                order[-1] = order[0]
            pages.append(order)
        before = time.monotonic_ns()
        value = read(pages[0])
        first = time.monotonic_ns()-before
        cold = restore + first
        if (archive.generation != report["save_ids"][-1] or archive.rejected
                or archive.publisher.verify() != report["roots"]):
            raise ValueError("independent restore lost the durable cut")
        if operation != "restore" and (len(keys) != 64 or len(set(keys)) != 64):
            raise ValueError("need 64 distinct donor keys")
        if "fanout" in report and (len({entry for entry, _ in keys}) != 1
                                  or len(archive.view.support) != report["fanout"]):
            raise ValueError("changed donor cut")
        warm, results = [], [value]
        for page in pages[1:]:
            before = time.monotonic_ns()
            answer = read(page)
            warm.append(time.monotonic_ns()-before)
            results.append(answer)
        # Repeat the same requests with SQL accounting outside the timer.
        # The original reader is scalar and may serve repeated keys from memory.
        counts = []
        for page, answer in zip(pages, results, strict=True):
            archive.db.trace(True)
            try:
                if read(page) != answer:
                    raise ValueError("changed warm read")
            finally:
                sql = [" ".join(s.lower().split()) for s in archive.db.trace(False)]
            details = sum("select e.binding,p.data from fitted_proposals" in q for q in sql)
            scans = sum("from current_examples c" in q for q in sql)
            if operation == "donor" and (details > len(page) or scans > len(page) or any(
                    b["structure"] != key[1] or p["id"] != archive.view.origins[key]
                    for key, (b, p) in zip(page, answer, strict=True))):
                raise ValueError("unrelated or out of order donor payload")
            counts.append(dict(metadata=scans, payload=details, queries=len(sql)))
        return dict(cold=cold, first=first, warm=warm, restore=restore, pid=os.getpid(), restored=restore_identity(run),
                    keys=_digest(pages), result=_digest(results), loads=counts, fanout=len(archive.view.support))
    finally:
        run.close()


if __name__ == "__main__":
    import resource
    import sys
    from pathlib import Path
    from oeis_learn import _native
    base = Path(sys.argv[1])
    settings = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    from scripts.profile_storage import observed_install, installed_build
    if sys.argv[2] == "read":
        result = read_block(base, **settings)
        accelerator = json.loads((base / "report").read_text()).get("accelerator", "cpu")
        result["observed"] = observed_install(installed_build(accelerator), base, os.environ)
        (base / "read.json").write_text(json.dumps(result))
        sys.exit(0)
    if sys.argv[2] == "grow":
        report = grow_entry(base, **settings)
    elif sys.argv[2] == "variety":
        report = variety_trial(base, **settings)
    elif sys.argv[2] == "retention":
        from fixtures.storage_replay import retention_replay
        from fixtures.storage_oracle import digest
        report = retention_replay(base, **settings)
        report["work"] = digest(report.pop("semantic"))
        report["save_ns"] = [report["elapsed_ns"]["save"]]
    elif sys.argv[2] == "live":
        report = live_trial(base, **settings)
    else:
        report = execute(base, sys.argv[2], **settings)
    report['revision'] = _native.build_revision()
    if "ownership" in report or "fanout" in report:
        report["observed"] = observed_install(installed_build(report["accelerator"]), base, os.environ)
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    process = time.process_time()
    if "cpu_stop" in report:
        report["after_cpu"] = process - report.pop("cpu_stop")
    report.update(children=child.ru_utime + child.ru_stime,
                  child_peak_kib=child.ru_maxrss, process=process, pid=os.getpid(),
                  peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    (base / "report").write_text(json.dumps(report))


def arrival_control(base, catalog, *, pages, period):
    """Bounded CPU check of the ordinary decoder and backpressure, outside the fixed-fit gate."""
    from oeis_learn.run import Run

    if pages <= 0 or period < 0:
        raise ValueError("invalid arrival control")
    state = base / "state"
    releases, saves, depth = [], [], []
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=2, proposal_batch_size=8)
    with Run(catalog, state, "cpu", **options) as run:
        generation = run.archive.generation
        before = run.submitted
        steps = run.writer.version
        release = run.release_page

        def receipt():
            release()
            releases.append(time.monotonic_ns())
            depth.append(run.workers.depth())

        run.release_page = receipt
        start = time.monotonic_ns()
        waited = 0
        while len(releases) < pages:
            due = start + round(len(releases)*period*1e9)
            now = time.monotonic_ns()
            if now < due:
                time.sleep((due-now)/1e9)
                waited += time.monotonic_ns()-now
            run.batch()
            if run.maybe_save():
                # The synchronous reference returns a published generation.
                if getattr(run.archive.points, "pending", None) is not None:
                    run.settle_checkpoint()
                saves.append(run.archive.generation)
        active_end = time.monotonic_ns()
        while not run.drain_step():
            pass
        run.train_pending()
        submitted = run.submitted-before
        updates = run.writer.version-steps
        deferrals = run.proposal_deferrals
        roots = run.archive.publisher.verify()
        if run.execution_full or run.worker_failures or run.ready_fits or run.archive.ledger.pending():
            raise ValueError("arrival control did not drain")
    end = time.monotonic_ns()
    resumed = Run(catalog, state, "cpu", **options)
    try:
        if resumed.archive.rejected or resumed.archive.publisher.verify() != roots or resumed.writer.version != steps+updates:
            raise ValueError("arrival control did not restore")
        return dict(generation=generation, pages=len(releases), depth=depth, deferrals=deferrals,
                    submissions=submitted, updates=updates, saves=saves, restored=resumed.archive.generation,
                    wall_ns=end-start, pacing_ns=waited, processing_ns=active_end-start-waited,
                    drain_and_save_ns=end-active_end)
    finally:
        resumed.close()


def retention_replay(base, *, terminal=False, hours=24, mode="normal"):
    """Disposable CPU trace with independent admission and WASM oracles.

    Durations cover the local operations only. Oracle construction, direct
    execution, fixture damage and learner look-ahead are outside those spans.
    """
    from contextlib import closing, contextmanager
    from pathlib import Path
    from tempfile import TemporaryDirectory
    from types import SimpleNamespace
    from unittest.mock import patch

    from fixtures.admission import proposal
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_checks
    from fixtures.evaluation import evaluate
    from fixtures.storage_oracle import digest, retention_deliveries, verify_deliveries
    from oeis_learn import attempt_samples, compact, repack, review
    from oeis_learn.run import Run

    if mode == "binary" and (terminal or hours):
        raise ValueError("binary control must retain all payloads without capture")
    if mode not in ("normal", "binary", "changed", "full", "expired", "absent", "inaccessible"):
        raise ValueError("unknown diagnostic case")
    elapsed_ns, cpu_ns = {}, {}

    @contextmanager
    def measure(name):
        wall, cpu = time.monotonic_ns(), time.process_time_ns()
        yield
        cpu_ns[name] = time.process_time_ns() - cpu
        elapsed_ns[name] = time.monotonic_ns() - wall

    base.mkdir(parents=True, exist_ok=True)
    rows = {"A000001": [(i, i + (i == 3)) for i in range(40)],
            "A000002": [(i, i) for i in range(40)],
            "A000003": [(i, i + (i == 27)) for i in range(40)]}
    prompts = {key: [[str(i), str(v)] for i, v in terms[:20]] for key, terms in rows.items()}
    catalog = fixture_catalog(base)(rows)
    state = base / "state"
    state.mkdir()
    folder = state / "attempt-samples"
    now = 2000000000
    resume_hours = hours + 7 if mode == "changed" else hours
    options = dict(seed=831, fast_workers=1, solver_workers=1, check_workers=1)
    # Non-monotone cursors, independent origins, two retries, one old-style
    # failure, a missed screen, an origin near miss and a hidden counterexample.
    failed = dict(proposal(8, "(program (return (param.get p0)))", solver="solver"),
                  assignment=None, terminal_reason="inconsistent")
    fit = proposal(1)
    arrivals = [failed, fit, dict(failed, cursor=7, terminal_reason="invalid_source"),
                proposal(6, "(program (return (int 0)))"), dict(proposal(5), assignment=None),
                dict(fit, cursor=2, entry="A000002"), failed]
    retries = [failed, fit]
    def retry(archive):
        archive.rules = ()  # Retry with the exact creating policy.
        redelivered = [archive.enqueue([row]) for row in retries]
        conflicts = 0
        for changed in (dict(failed, terminal_reason="invalid_operation"), dict(failed, rng_ref="other")):
            try:
                archive.enqueue([changed])
            except ValueError as exc:
                if "conflicting proposal" not in str(exc):
                    raise
                conflicts += 1
            else:
                raise ValueError("accepted a changed delivery")
        return redelivered, conflicts

    trace = Trace()
    if mode == "inaccessible":
        folder.write_bytes(b"not a directory")
    if mode == "full":
        # A valid but exhausted UTC bucket, including its JSONL terminator.
        store = attempt_samples.Examples(state, hours, clock=lambda: now)
        store.observe([dict(failed, prompt=dict(entry="A000001", terms=prompts["A000001"]))])
        bucket, = folder.glob("*.jsonl")
        bucket.write_bytes(bucket.read_bytes()[:-1].ljust(attempt_samples.BUDGET - 1) + b"\n")

    def samples_size():
        files = list(folder.glob("*.jsonl")) if folder.is_dir() else []
        return (sum(p.stat().st_size for p in files),
                sum(p.stat().st_blocks * 512 for p in files + ([folder] if folder.is_dir() else [])))

    clock = SimpleNamespace(time=lambda: now)
    # A fresh run and exact observer normally draw independent UUIDs. Pin
    # both before construction, retaining their identities in the comparison.
    with (patch.object(attempt_samples, "time", clock),
          patch("oeis_learn.run.uuid4", return_value=SimpleNamespace(hex="1"*32)),
          patch("oeis_learn.novelty.uuid4", return_value=SimpleNamespace(hex="2"*32)),
          closing(Run(catalog, state, "cpu", attempt_sample_hours=hours, **options)) as run):
        archive = run.archive
        if terminal or mode == "binary":
            compact.enable_live_trial(archive.db, receipts=True, terminal=terminal)
        # Freeze an earlier selection policy so the installed review reader
        # has real, eligible sources under today's rules.
        archive.rules = ()
        trace.attach(run)
        wire = list(retention_deliveries(arrivals + retries, prompts, "pinned-fixture", archive.rules))
        expected = {}
        for is_failure, raw in wire:
            delivery = json.loads(raw)
            if not is_failure:
                expected[delivery["id"]] = evaluate(
                    catalog, delivery["rewrite"]["selected"]["executable"], [delivery["prompt"]["entry"]])
        initial_bytes, _ = samples_size()
        with measure("admit"):
            accepted = [archive.enqueue([row]) for row in arrivals]
        if accepted != [0, 1, 0, 1, 0, 1, 0]:
            raise ValueError("changed admission or retry")
        feedback = []
        deliveries = archive.deliveries

        def visible():
            for proposals, delta in deliveries():
                feedback.append(([p["id"] for p in proposals], delta))
                yield proposals, delta

        with measure("check"), patch.object(archive, "deliveries", visible):
            drain_checks(archive)
            run.accept_results([])
        if [ids for ids, _ in feedback] != [[key] for key in expected]:
            raise ValueError("lost or reordered visible feedback")
        for (identity,), delta in feedback:
            reference = expected[identity]
            if any(delta[field] != reference[field] for field in ("origins", "survivors")):
                raise ValueError("visible feedback differs from direct execution")
        with measure("learn"):
            run.update_learner(1)
        with measure("save"):
            run.save()
        written = archive.attempt_samples.report()
        file_bytes, allocated = samples_size()
        if file_bytes != initial_bytes + written["bytes"]:
            raise ValueError("unaccounted sample writes")
        before = dict(archive.db.execute("SELECT * FROM evaluation_counts"))
        opening = verify_deliveries(archive.db, wire[:len(arrivals)])
        if (before.get("failed_fits") != 3 or before.get("arrivals") != 3
                or before.get("no_assignment.solver.inconsistent") != 1
                or before.get("no_assignment.solver.invalid_source") != 1
                or before.get("no_assignment.fast.unknown") != 1):
            raise ValueError("incorrect committed event counts")
        review_cut = review.watermark(archive.db)
        review_rows = list(review.sources(archive.db, "both", through=review_cut))

    if mode == "absent":
        folder.rename(base / "detached-samples")
    if mode == "expired":
        now += hours * 3600
    with patch.object(attempt_samples, "time", clock):
        with measure("restore"):
            resumed = Run(catalog, state, "cpu", attempt_sample_hours=resume_hours, **options)
        with closing(resumed):
            archive, db = resumed.archive, resumed.archive.db
            if archive.rejected or archive.generation != 1:
                raise ValueError("lost recovery generation")
            store = archive.attempt_samples
            with measure("retry"):
                redelivered, conflicts = retry(archive)
            with measure("read"):
                offers = list(db.execute("SELECT id,evaluation,data FROM fitted_proposals ORDER BY rowid"))
                checks = list(db.execute("SELECT * FROM recipient_verdicts ORDER BY rowid"))
                proof = [archive.publisher.verdict(row[0]) for row in checks]
                pins = list(review.sources(db, "both", through=review_cut))
                counts = dict(db.execute("SELECT * FROM evaluation_counts"))
                steps = list(db.execute("SELECT * FROM learning_steps ORDER BY step"))
            if (any(redelivered) or counts != before or opening != verify_deliveries(db, wire)
                    or review_cut != review.watermark(db) or pins != review_rows or not pins
                    or not steps or archive.ledger.pending() or archive.feedback_ready()):
                raise ValueError("retry or restoration changed required work")
            if {key: raw.encode() for key, _, raw in offers} != {
                    json.loads(raw)["id"]: raw for is_failure, raw in wire if not is_failure}:
                raise ValueError("changed fitted evidence")
            wanted = {entry: check for outcome in expected.values() for entry, check in outcome["checks"].items()}
            if [row[2] for row in checks] != sorted(wanted):
                raise ValueError("changed qualification recipients")
            for row, verdict in zip(checks, proof, strict=True):
                record = wanted[row[2]]
                if {key: verdict["check"][key] for key in record} != record:
                    raise ValueError("qualification differs from direct execution")
            with measure("cleanup"):
                store.sweep()
                sizes = samples_size()
                store.sweep()
            active = store.rows()
            stable = sizes == samples_size()
            expired = sum(row["expires"] <= now for row in active)
            if (expired or not stable or mode in ("absent", "expired", "inaccessible") and active
                    or not hours and written["bytes"] or store.report()["captured"]):
                raise ValueError("incorrect sample lifetime or retry capture")
            if mode == "changed" and any(row["expires"] != row["captured"] + hours * 3600 for row in active):
                raise ValueError("restart renewed a diagnostic")
            # Check the complete saved search continuation before taking the
            # disposable extra learner step. Read all support references in order.
            semantic = dict(receipts=digest(opening), offers=digest(offers), qualification=digest([checks, proof]),
                            feedback=digest(feedback), counters=counts, retries=redelivered,
                            reviews=digest([archive.generation, review_cut, pins]), steps=digest(steps),
                            continuation=digest(resumed.capture()), roots=archive.publisher.verify())
            semantic["learner"] = trace.verify_learner(resumed)
            if semantic["roots"] != semantic["learner"]["replay"]:
                raise ValueError("replayed publication roots differ")
            # Retained failure payloads only. Keys, dispositions, lengths and
            # indexes are charged by the separate stopped-image inventory.
            raw_count, raw_bytes = db.execute(
                "SELECT count(failed),coalesce(sum(length(failed)),0) FROM proposals_seen").fetchone()
            if raw_count != (1 if terminal else 3):
                raise ValueError("wrong retained no-assignment payload count")
            diagnostics = dict(raw_count=raw_count, raw_bytes=raw_bytes,
                               policy="terminal-experiment" if terminal else
                                      ("binary-control" if mode == "binary" else "full"),
                               conflicts=conflicts, counters=digest(counts), next_step=semantic["learner"]["next_step"],
                               written=written["captured"], bytes=written["bytes"], allocated=allocated,
                               hours=hours, resumed_hours=resume_hours, visible=len(active), expired_visible=expired,
                               cleanup_stable=stable, failures=counts["failed_fits"], deliveries=len(opening),
                               budget_per_hour=written["budget_per_hour"], omitted=written["omitted"],
                               deferred_cleanup=written["deferred_cleanup"] or store.report()["deferred_cleanup"])
    # A copied checkpoint must continue independently with every diagnostic
    # unavailable. Include its own restore and verification cost separately.
    with TemporaryDirectory(dir=base) as directory, measure("portable"):
        portable = Path(directory) / "portable"
        repack.repack(state, portable)
        if (portable / "attempt-samples").exists():
            raise ValueError("portable recovery copied optional samples")
        detached = state.rename(base / "offline")
        try:
            with closing(Run(catalog, portable, "cpu", attempt_sample_hours=0, **options)) as copy:
                archive = copy.archive
                if (archive.rejected or archive.generation != 1 or retry(archive) != (redelivered, conflicts)
                        or dict(archive.db.execute("SELECT * FROM evaluation_counts")) != counts
                        or verify_deliveries(archive.db, wire) != opening
                        or archive.publisher.verify() != semantic["roots"]
                        or digest(copy.capture()) != semantic["continuation"]):
                    raise ValueError("portable recovery changed delivery or continuation")
                step = learner_proof(copy.learner, copy.learning_rng, archive.view, trace.first,
                                     semantic["learner"]["version"])
                if any(semantic["learner"][k] != v for k, v in step.items()):
                    raise ValueError("portable recovery changed the next update")
                diagnostics.update(portable=True, portable_next_step=step["next_step"])
        finally:
            detached.rename(state)
    return dict(source=digest(wire), semantic=semantic, diagnostics=diagnostics,
                elapsed_ns=elapsed_ns, cpu_ns=cpu_ns)
