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


class Trace:
    """Record ordered publications and learner permits, then replay outside the window."""

    def __init__(self):
        self.actions = []
        self.points = []
        self.epoch = 1  # Standalone traces can replay an initial publisher without a Run.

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

    def replay(self, image=""):
        from contextlib import closing
        from random import Random
        from oeis_learn import _native, publication

        with closing(_native.Store(image)) as db:
            owner = publication.Publisher(db, self.snapshot, self.epoch)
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
                    rng = Random(0)
                    rng.setstate(state)
                    if view is None:
                        view = owner.training()
                    ticket, _ = view.sample_batch(rng, sizes, version)
                    if not view.apply(ticket, version, lambda: None):
                        raise ValueError("replay lost a learner permit")
            return owner.verify()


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


def windows(points, start, wall, duration):
    """Keep all thirds, with late and whole selected in advance."""
    end = duration or wall
    result = []
    previous = (0, 0, 0)
    for i in range(1, 4):
        if duration:
            elapsed = end*i/3
        elif i < 3:
            elapsed = next(t-start for t, done, _ in points if done*3 >= points[-1][1]*i)
        else:
            elapsed = wall
        values = [(t, n, version) for t, n, version in points if t-start <= elapsed]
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
            accelerator="cpu"):
    from fixtures.drivers import drain_run
    from oeis_learn.run import Run

    if waves is not None:
        return sustained(base, mode, depth, duration, waves, held_out, accelerator)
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
    finally:
        resumed.close()
    if audit:
        stats["replay"] = trace.replay()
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

    if variant not in ("original", "receipts", "steps", "combined", "combined-parallel"):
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
        run.archive.points.range_workers = 2 if variant == "combined-parallel" else 1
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
            if (points.root / marker["work"]).is_file() != (number >= 4):
                raise ValueError("unexpected standalone image inventory")
            cuts.append((marker["inputs"]["roots"], marker["step_history"]))
        first = training_snapshot.learning_step(archive.db, 1)
        last = training_snapshot.learning_step(archive.db, steps)
        if not first or not last or cuts[-1][0] != trace.replay():
            raise ValueError("live replay changed a root or dropped a step")
        training = dict(steps=steps, fresh=fresh, attempts=attempts, chain=digest([cuts, first, last]),
                        learner=digest(resumed.learner.capture()), rng=digest(resumed.learning_rng.getstate()))
        image_bytes = (points.root / points.head["work"]).stat().st_size
        recovery_bytes = sum(p.stat().st_blocks * 512 for p in points.root.rglob("*") if p.is_file())
    finally:
        resumed.close()
    return dict(variant=variant, training=training, wall=wall, cpu=cpu, restore=restore, outside_save_ns=outside,
                image_bytes=image_bytes, recovery_bytes=recovery_bytes,
                save_ns=[s["end_ns"] - s["start_ns"] for s in saves],
                checkpoint_phases=[s["phases"] for s in saves])


def variety_trial(base, variant, count, history):
    """Time the observer on actual independent submissions. Never use operator state."""
    from unittest.mock import patch
    from fixtures.catalog import fixture_catalog
    from fixtures.drivers import drain_run
    from fixtures.storage_oracle import digest
    from fixtures.storage_variety import LEGACY, compact_trial_schema, draws, estimate, registers, storage_key
    from oeis_learn import _native, novelty
    from oeis_learn.run import Run

    if variant not in ("exact", "compact", "estimated") or count < 2 or history < 0:
        raise ValueError("invalid observer trial")
    root = fixture_catalog(base)({"A000001": [(i, i) for i in range(24)],
                                  "A000002": [(i, i*i + 11*(i % 3)) for i in range(24)]})
    state = base / "state"
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=1)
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
        run.run_id = "00000000000000000000000000008181"
        db = run.archive.db
        if variant == "compact":
            compact_trial_schema(db)
        observer = run.novelty
        observer.period = period
        if variant == "estimated":
            observer = run.novelty = novelty.Novelty.experimental_estimate(period)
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
        behavior = digest([offered, fits, keys, saved["history"], saved["counts"], resumed.rng.getstate(),
                           resumed.learning_rng.getstate(), resumed.learner.capture(), a.publisher.verify(),
                           stats["new_verdicts"], stats["learning_step"]])
        image = (a.points.root / a.points.head["work"]).stat().st_size
        return dict(variant=variant, behavior=behavior, submitted=len(offered), failures=failures, steps=steps,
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


def sustained(base, mode, depth, duration, waves, held_out, accelerator):
    from fixtures.drivers import drain_run
    from fixtures.storage_oracle import digest
    from oeis_learn.run import Run

    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=2)
    root, fits = sustained_inputs(base, options, depth, waves, held_out, accelerator)
    state, oracle = base / "state", base / "oracle.sqlite"
    due = [i * .125 if mode == "paced" else 0. for i in range(waves)]
    saves_at = [waves//3, 2*waves//3]
    trace = Trace()
    flow, queue, pauses, save_ids = [], [], [], []
    routine_windows = []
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
        roots = archive.publisher.verify()
        opening = digest([roots, counts, archive.generation, run.learner.capture(), run.learning_rng.getstate()])
        archive.db.backup_to(oracle)
        initial_bytes = sum(p.stat().st_blocks*512 for p in state.rglob("*") if p.is_file())
        retained = len(archive.points._records())
        target = archive.execution_target
        failed = run.worker_failures
        # The full arrival trace is locked before the clock. A burst is
        # continuously backlogged. Paced demand uses absolute deadlines.
        worker_start = helper_clock(run.workers.slots)
        cpu, start = time.process_time(), time.monotonic()
        n = 0
        while n < waves:
            release = due[n]
            # Submit multiple independent groups to both check workers in
            # burst mode. Preserve the same exact checkpoint boundaries.
            limit = next(k for k in [*saves_at, waves] if k > n)
            batch = fits[n:min(n + (4 if mode == "burst" else 1), limit)]
            remaining = start + release - time.monotonic()
            if remaining > 0:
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
            if n in saves_at:
                before = time.monotonic()
                run.save()
                after = time.monotonic()
                routine_windows.append([before-start, after-start])
                pauses.append(after-before)
                save_ids.append(archive.generation)
                routine_version = run.writer.version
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
                                                   "guest_calls", "pairs", "programs")}
        result = dict(deltas, version=resumed.writer.version, eligible=len(a.entry_ids), failed=0,
                      roots=final_roots, verdicts=evidence.hexdigest(), learning=digest(resumed.learner.capture()),
                      rng=digest(resumed.learning_rng.getstate()), final_steps=resumed.writer.version-routine_version,
                      pending=end["pending"], pending_visible=end["pending_visible"], parked=end["parked"],
                      maint_done=not (end["pending"] or end["pending_visible"]), read_keys=sorted(a.view.support)[:64])
    finally:
        resumed.close()
    result["replay"] = trace.replay(oracle)
    if result["replay"] != final_roots:
        raise ValueError("delivery replay mismatch")
    return dict(result, start=opening, start_counts=counts, execution_target=target, retained_saves=retained,
                accelerator=accelerator, held_out=held_out,
                starting_bytes=initial_bytes, schedule=_digest([fits, due, saves_at]), startup=startup,
                demand=[r["cursor"] for r in fits], offered_ids=[r[0] for r in flow], flow=flow,
                depth=depth, mode=mode, steps=steps, resolved=checks, backlog=counts["pending"],
                wall=wall, cpu=spent-cpu, startup_cpu=cpu, cpu_stop=spent, first_update=first,
                helper_start_ns=worker_start, helper_stop_ns=worker_stop, save_ids=save_ids,
                save_ns=[round(p*1e9) for p in pauses], routine=round(pauses[0]*1e9)/1e9,
                final=round(pauses[-1]*1e9)/1e9, cleanup=stop-final_start, stop=stop-final_start,
                restore=restore, clock_resolution=time.get_clock_info("monotonic").resolution,
                queue=queue, duration=duration, thirds=parts, cutoff=at_cut, routine_windows=routine_windows,
                demand_exhausted=bool(duration and at_cut["completed"] == waves),
                drain=wall-duration if duration else shutdown["drain_seconds"],
                drain_checks=checks-sum(p["checks"] for p in parts),
                drain_steps=steps-sum(p["steps"] for p in parts))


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

        def read():
            if operation == "restore":
                return archive.generation
            if operation == "point":
                return archive.publisher.verdict(archive.view.support[keys[0]])
            if operation == "donor":
                return [archive.view.donor(*key) for key in keys]
            raise ValueError("unsupported read operation")

        value = read()
        cold = time.monotonic_ns()-start
        if (archive.generation != report["save_ids"][-1] or archive.rejected
                or archive.publisher.verify() != report["roots"]):
            raise ValueError("independent restore lost the durable cut")
        if operation != "restore" and (len(keys) != 64 or len(set(keys)) != 64):
            raise ValueError("need 64 distinct donor keys")
        if "fanout" in report and (len({entry for entry, _ in keys}) != 1
                                  or len(archive.view.support) != report["fanout"]):
            raise ValueError("changed donor cut")
        root = _digest(value)
        warm = []
        for _ in range(repeats):
            before = time.monotonic_ns()
            answer = read()
            warm.append(time.monotonic_ns()-before)
            if value != answer:
                raise ValueError("changed warm read")
        return dict(cold=cold, warm=warm, restore=restore, pid=os.getpid(),
                    keys=_digest(keys), result=root, fanout=len(archive.view.support))
    finally:
        run.close()


if __name__ == "__main__":
    import resource
    import sys
    from pathlib import Path
    from oeis_learn import _native
    base = Path(sys.argv[1])
    settings = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
    if sys.argv[2] == "read":
        (base / "read.json").write_text(json.dumps(read_block(base, **settings)))
        sys.exit(0)
    if sys.argv[2] == "grow":
        report = grow_entry(base, **settings)
    elif sys.argv[2] == "variety":
        report = variety_trial(base, **settings)
    elif sys.argv[2] == "live":
        report = live_trial(base, **settings)
    else:
        report = execute(base, sys.argv[2], **settings)
    report['revision'] = _native.build_revision()
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    process = time.process_time()
    if "cpu_stop" in report:
        report["after_cpu"] = process - report.pop("cpu_stop")
    report.update(children=child.ru_utime + child.ru_stime,
                  child_peak_kib=child.ru_maxrss, process=process, pid=os.getpid(),
                  peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    (base / "report").write_text(json.dumps(report))
