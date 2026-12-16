"""Replay frozen admission opportunities without writing training state."""

from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import math
import os
from statistics import median
import time

# The workstation wrapper can compare receipts without installing the native wheel.
from . import study

CAP, FANOUT, RESERVED = 8, 4, 2


def select(row):
    """Reconstruct the two lanes independently of the captured dispositions."""
    outstanding = row.get("outstanding", 0)
    room = row["reserved_slots"]
    general = outstanding - (RESERVED - room)
    if (not 0 <= room <= RESERVED or not 0 <= general <= CAP - RESERVED
            or row.get("fanout", FANOUT) != FANOUT or row.get("cap", CAP) != CAP):
        raise ValueError("invalid admission capacity")
    pending = {key[0] for key in row["pending"] if key[1:] == [row["structure"], row["assignment"]]}
    eligible = set(row["eligible"])
    priority, ordinary, reserved = [], [], set()
    for terms, entries in row["hits"]:
        for entry in entries:
            if (len(terms) == 20 and len(priority) < room and entry in eligible
                    and entry not in reserved and entry not in pending):
                priority.append((entry, True))
                reserved.add(entry)
            else:
                ordinary.append((entry, False))
    selected, decisions, skipped = [], [], Counter()
    for entry, special in priority + ordinary:
        if entry in pending:
            action = "pending_skips"
        elif len(selected) >= FANOUT:
            action = "fanout_skips"
        elif outstanding + len(selected) >= CAP or (not special and general >= CAP - RESERVED):
            action = "capacity_skips"
        else:
            action = "checks_submitted"
            selected.append((entry, "reserved" if special else "general"))
            general += int(not special)
            pending.add(entry)
        if action != "checks_submitted":
            skipped[action] += 1
        decisions.append([entry, action, special])
    if row.get("decisions", decisions) != decisions or row.get("skipped", skipped) != skipped:
        raise ValueError("recipient selection or skips differ")
    return selected, skipped


def prepare(reader, rows):
    from oeis_learn import _native
    jobs = []
    for pos, row in enumerate(rows):
        source = row["entry"]
        structure, assignment = row["structure"], row["assignment"]
        package = json.loads(_native.frozen_package(structure, assignment))
        if package != row["executable"]:
            raise ValueError("unverified recipient package")
        if row["direct"] not in ([], [source]):
            raise ValueError("invalid direct work")
        prompts = {source: row["prompt"]}
        for terms, entries in row["hits"]:
            for entry in entries:
                prompts[entry] = dict(entry=entry, terms=terms, revision=reader.revision)
        for entry, prompt in prompts.items():
            if json.loads(reader.prompt(entry)) != prompt:
                raise ValueError(f"prompt mismatch for {entry}")
        selected, _ = select(row)
        queues = dict(admit=deque((e, "direct") for e in row["direct"]),
                      cross_admit=deque(selected))
        stages = row["opportunities"]
        dispatch = row.get("dispatch")
        if (Counter(stages) != Counter({k: len(v) for k, v in queues.items()})
                or dispatch is not None and len(dispatch) != len(stages)):
            raise ValueError("missing or extra dispatch opportunities")
        if dispatch and any(a["order"] >= b["order"] for a, b in zip(dispatch, dispatch[1:])):
            raise ValueError("out-of-order dispatch opportunities")
        arrival = row.get("arrival", len(jobs))
        for i, stage in enumerate(stages):
            entry, lane = queues[stage].popleft()
            slot = dispatch[i] if dispatch is not None else dict(order=len(jobs), worker="single")
            if not 0 <= arrival <= slot["order"]:
                raise ValueError("dispatch preceding arrival")
            jobs.append(dict(order=slot["order"], worker=slot["worker"], arrival=arrival, row=pos,
                             cursor=row["cursor"], lane=lane, entry=entry, prompt=prompts[entry],
                             groupable=lane != "direct" and slot.get("ordinary_waiting") is False,
                             structure=structure, assignment=assignment, executable=package,
                             archived=entry in row.get("archived", []), producer=row.get("producer")))
    jobs.sort(key=lambda j: j["order"])
    if not jobs or len({j["order"] for j in jobs}) != len(jobs):
        raise ValueError("empty or repeated dispatch opportunities")
    return jobs


def admit(reader, job, guest):
    from oeis_learn import qualification
    from oeis_learn.rewrite import review
    evidence = review(reader, job["prompt"], job["structure"], job["assignment"], job["executable"], guest)
    q = evidence["qualification"]
    if evidence["rewrite"]["retry"] or qualification.unresolved(q):
        raise ValueError("interrupted admission or unavailable source")
    if q["matched"] < len(job["prompt"]["terms"]):
        raise ValueError("recorded visible match does not replay")
    return evidence


def reconcile(jobs, answers):
    seen = set()
    outcomes = []
    for job, evidence in zip(jobs, answers, strict=True):
        entry, q = job["entry"], evidence["qualification"]
        if entry != q["entry"]:
            raise ValueError("recipient identity changed")
        credit = q["eligible"] and not job["archived"] and entry not in seen
        if q["eligible"]:
            seen.add(entry)
        outcomes.append(dict(cursor=job["cursor"], entry=entry, lane=job["lane"], producer=job["producer"],
                             structure=evidence["structure"], assignment=evidence["assignment"],
                             qualification=q, rewrite=evidence["rewrite"], credit=credit))
    return outcomes


def control(reader, jobs, guest):
    from oeis_learn import _native
    _native.start_indexed(guest, False)
    try:
        return reconcile(jobs, [admit(reader, job, guest) for job in jobs])
    finally:
        _native.clear_indexed()


LIMITS = dict(repeats=3, primary="completed proposals per second through drain",
              margin=.03, exceed_baseline_range=True, regression=.05, fanout=FANOUT, cap=CAP,
              guards=["direct_p95_ms", "peak_rss", "save_pause_ms"], permitted_failures=0)


def order(arms):
    for repeat in range(LIMITS["repeats"]):
        for arm in arms[::-1] if repeat % 2 else arms:
            yield repeat, arm


def fingerprint(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


MATCHED = ("inputs", "outcomes", "proposals", "required", "skipped", "new_ids")


def validate_trial(row):
    if (row["pending"] or row["timeouts"] or row["failures"] or row.get("starvation")
            or row["cap"] != CAP or row["fanout"] != FANOUT
            or not row["completed"] == row["proposals"] > 0
            or not row["required"] == row["attempted"] == row["visible_hits"] - sum(row["skipped"].values())
            or any(value < 0 for value in row["skipped"].values())
            or not all(math.isfinite(row[k]) and row[k] > 0 for k in ("seconds", "check_busy_s"))):
        raise ValueError("failed or incomplete work")


def compare_pairs(rows, arms=("uncached", "shared"), *, allocation=False, reverse=False):
    """Check the work itself before any throughput calculation."""
    common = MATCHED if allocation else (*MATCHED, "unique")
    if len(rows) != 2 * LIMITS["repeats"]:
        raise ValueError("missing paired repeat")
    requests = None
    for row, (repeat, arm) in zip(rows, order(arms), strict=True):
        validate_trial(row)
        if row["repeat"] != repeat or row["arm"] != arm or any(row[k] != rows[0][k] for k in common):
            raise ValueError("unmatched work or repeat order")
        if not allocation:
            work = [row[key] for key in ("unique", "duplicate", "hits")]
            if min(work) < 0 or requests is not None and sum(work) != requests:
                raise ValueError("indexed executions do not reconcile")
            requests = sum(work)

    def values(arm, key):
        return [row[key] for row in rows if row["arm"] == arm]

    def rates(arm):
        return [row["completed"] / row["seconds"] for row in rows if row["arm"] == arm]

    if reverse:
        arms = arms[::-1]
    guards = {}
    for key in LIMITS["guards"]:
        series = [values(arm, key) for arm in arms]
        if any(x is None or not math.isfinite(x) or x < 0 for group in series for x in group):
            guards[key] = False
        else:
            base, candidate = map(median, series)
            guards[key] = candidate <= (1 + LIMITS["regression"]) * base
    if not allocation:
        guards["less_work"] = median(values(arms[1], "duplicate")) < median(values(arms[0], "duplicate"))
    return dict(study.paired(*map(rates, arms), guards_ok=all(guards.values())), guards=guards)


def execution_keys(reader, reference):
    # Independent denominator. Count both sides of comparisons, even beyond
    # the selected program's first failure. Extension probes are not indexed.
    keys = set()
    count = 0
    for item in reference:
        lineage = item["rewrite"]
        q = item["qualification"]
        side = "proposed" if lineage["disposition"] in ("agreement", "improvement", "identical") else "original"
        calls = [(side, q["checked_indices"])]
        if "comparison" in lineage:
            compared = lineage["comparison"]["executed"]
            indices = json.loads(reader.comparison_inputs(item["entry"], q["revision"]))["indices"][:compared]
            calls.extend((name, indices) for name in ("original", "proposed"))
        for name, indices in calls:
            package = fingerprint(lineage[name]["executable"])
            keys.update((package, i) for i in indices)
            count += len(indices)
    return len(keys), count


def grouped_workers(jobs):
    # Consecutive, already-dispatched siblings only. Never cross a waiting
    # ordinary job, a direct assignment, or an arrival boundary.
    result = []
    for i, job in enumerate(jobs):
        prior = jobs[i-1] if i else None
        together = (prior and prior["groupable"] and job["groupable"] and prior["row"] == job["row"]
                    and prior["order"] + 1 == job["order"])
        result.append(result[-1] if together else job["worker"])
    return result


def _execute(reader, job, guest, arrival):
    start = time.monotonic_ns()
    answer = admit(reader, job, guest)
    return answer, start - arrival, time.monotonic_ns() - start


def trial(workers, jobs, guest, arm, repeat, reference, metrics, out):
    from oeis_learn import _native
    from oeis_learn.handoffs import percentile
    from oeis_learn.timing import WorkerResources
    assignments = grouped_workers(jobs) if arm == "grouped" else [job["worker"] for job in jobs]
    for executor, _ in workers.values():
        executor.submit(_native.start_indexed, guest, arm != "uncached").result()
    resources = WorkerResources()
    resources.sample([])
    submitted, arrivals = [], {}
    start = time.monotonic_ns()
    for worker, job in zip(assignments, jobs):
        executor, reader = workers[worker]
        arrivals[job["order"]] = time.monotonic_ns()
        arrival = arrivals.get(job["arrival"], start)
        submitted.append(executor.submit(_execute, reader, job, guest, arrival))
    results = [future.result() for future in submitted]
    seconds = (time.monotonic_ns() - start) / 1e9
    resources.sample([], force=True)
    work = [ex.submit(_native.indexed_work).result() for ex, _ in workers.values()]
    hits, executions = map(sum, zip(*work))
    answers, waits, service = zip(*results)
    check_busy_s = sum(service) / 1e9
    actual = reconcile(jobs, answers)
    differences = [i for i, pair in enumerate(zip(reference, actual, strict=True)) if pair[0] != pair[1]]
    if differences or hits + executions != metrics["requests"]:
        raise ValueError(f"recipient outcomes or execution counts changed at {differences[:8]}")
    direct = [w for w, j in zip(waits, jobs) if j["lane"] == "direct"]
    # This is the study receipt stall. Trainer checkpoint stalls are measured separately.
    stamp = time.monotonic_ns()
    with (out / "last-replay.json").open("w") as stream:
        json.dump(actual, stream)
        stream.flush()
        os.fsync(stream.fileno())
    pause = (time.monotonic_ns() - stamp) / 1e6
    return dict(metrics, arm=arm, repeat=repeat, seconds=seconds, check_busy_s=check_busy_s,
                hits=hits, duplicate=executions - metrics["unique"], executions=executions,
                outcomes=fingerprint(actual), completed=metrics["proposals"], pending=0,
                attempted=sum(j["lane"] != "direct" for j in jobs), failures=0, timeouts=0,
                recipients_per_busy_second=metrics["required"] / check_busy_s,
                new_ids_per_busy_second=metrics["new_ids"] / check_busy_s,
                direct_p95_ms=percentile(direct, .95), save_pause_ms=pause,
                peak_rss=resources.peak, throughput=metrics["proposals"] / seconds)


def recipients(reader, revision, path, guest, out, catalog):
    from oeis_learn import _native
    if reader.revision != revision:
        raise ValueError("recipient catalog revision mismatch")
    rows = study.panel(path)
    jobs = prepare(reader, rows)
    reference = control(reader, jobs, guest)
    (out / "control.jsonl").write_text("".join(json.dumps(r) + "\n" for r in reference))
    unique, requests = execution_keys(reader, reference)
    required = sum(j["lane"] != "direct" for j in jobs)
    visible = sum(len(entries) for r in rows for _, entries in r["hits"])
    skipped = sum((select(r)[1] for r in rows), Counter())
    metrics = dict(inputs=study.digest(path), proposals=len(rows), required=required, visible_hits=visible,
                   skipped=skipped, fanout=FANOUT, cap=CAP, requests=requests, unique=unique,
                   new_ids=sum(r["credit"] and r["lane"] != "direct" for r in reference),
                   coverage=required / visible if visible else None,
                   recipients=len({j["entry"] for j in jobs if j["lane"] != "direct"}),
                   lanes=Counter(j["lane"] for j in jobs),
                   fanout_counts=Counter(len(select(r)[0]) for r in rows))
    settings = dict(LIMITS, group_below_fraction_of_duplicates=.5, cache="empty results, warm modules")
    (out / "settings.json").write_text(json.dumps(settings))
    with ExitStack() as stack:
        workers = {}
        for job in jobs:
            key = job["worker"]
            if key not in workers:
                if len(workers) >= 32:
                    raise ValueError("too many captured worker incarnations")
                workers[key] = (stack.enter_context(ThreadPoolExecutor(1)), _native.CatalogReader(str(catalog)))
            executor, local = workers[key]
            executor.submit(admit, local, job, guest).result()

        def pairs(arms):
            trials = []
            for repeat, arm in order(arms):
                row = trial(workers, jobs, guest, arm, repeat, reference, metrics, out)
                with (out / "trials.jsonl").open("a") as stream:
                    stream.write(json.dumps(row, allow_nan=False) + "\n")
                trials.append(row)
            return trials, compare_pairs(trials, arms)

        trials, comparison = pairs(("uncached", "shared"))
        duplicates = requests - unique
        overlap = median(r["hits"] for r in trials if r["arm"] == "shared") / duplicates if duplicates else None
        grouping = dict(triggered=overlap is not None and overlap < .5, fraction_reused=overlap)
        if grouping["triggered"]:
            if grouped_workers(jobs) == [j["worker"] for j in jobs]:
                grouping.update(reason="No consecutive eligible siblings on separate workers.")
            else:
                grouped, stats = pairs(("shared", "grouped"))
                grouping.update(trials=grouped, comparison=stats, decision="defer" if stats["material"] else "keep")
    return dict(question=7, panel=rows, guest_sha256=hashlib.sha256(guest).hexdigest(),
                catalog_revision=revision, settings=settings, baseline="uncached",
                trials=trials, differences=[], comparison=comparison, grouping=grouping,
                scope="Fixed admission replay. Save stall measures local receipts only.",
                missing=["Integrated training and checkpoint confirmation"],
                decision="defer" if comparison["material"] else "keep",
                reason="Confirm isolated gain during training." if comparison["material"]
                else "Keep existing scheduling. No guarded material gain on this panel.")

# Study 8. Each arm consumes the three streams in the same order on a fresh pin.
SPLITS = ((2, 16, 12), (2, 12, 16))
MIXES = {"solver-heavy": 7, "check-heavy": 1, "mixed": 4}


ALLOCATION = dict(start=[2, 12, 12], minimum=12, maximum=16, budget=30, cooldown=3,
                  windows=3, seconds=60, busy=.90, wait_above_median_service=True, growing_queue=True)


def worker_settings(seconds):
    return dict(LIMITS, allocation=ALLOCATION, splits=[list(s) for s in SPLITS], solver_per_eight=MIXES,
                proposals_per_stream=8 * max(1, min(1024, seconds // 4)),
                arm_seconds=seconds, wave=96, updates_per_wave=1, reserved=RESERVED,
                stopping="complete all waves and drain, then save and reopen the arm",
                cache="private per arm, same restored pin and stream order")


def worker_coefficient(value):
    """Build a positive constant from writer tokens, doubling once per binary digit."""
    if value < 1:
        raise ValueError("expected a positive worker coefficient")
    one = "(int 1)"
    two = "(add (int 1) (int 1))"
    expr = one
    for bit in format(value, "b")[1:]:
        expr = two if expr == one else f"(mul {expr} {two})"
        if bit == "1":
            expr = f"(add {expr} {one})"
    return expr


def frozen_streams(run, settings):
    """Select a fixed fast-fit control and vary the amount of nonlinear fitting."""
    from oeis_learn import _native, DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY
    if (OPTIONAL_AUDIT_CAPACITY != CAP or DISCOVERY_ALLOCATIONS["reserved_recipient_slots"] != RESERVED):
        raise ValueError("unexpected admission settings")
    controls = []
    for entry in sorted(run.archive.entry_ids)[:128]:
        prompt = json.loads(run.reader.prompt(entry))
        for source in sorted(run.archive.examples[entry], key=lambda s: (len(s), s))[:4]:
            fit, = json.loads(_native.fit_batch([(source, prompt["terms"])], False))
            if fit["outcome"] == "fitted":
                (_, visible), = json.loads(_native.visible_batch([(fit["ground"], prompt["terms"])]))
                if all(visible["match_mask"]):
                    controls.append((prompt, source))
                    break
        if len(controls) >= 8:
            break
    if not controls:
        raise ValueError("no fast exact control in pinned examples")
    streams = {}
    for workload, solver in MIXES.items():
        jobs = []
        for i in range(settings["proposals_per_stream"]):
            prompt, structure = controls[(i // 8 + i) % len(controls)]
            subset = None
            if i % 8 < solver:
                # With one term, p0*p1 can fit any integer residual. Vary the
                # visible position and coefficient to avoid a single hot fit.
                structure = ("(program (return (add (mul (param.get p0) (param.get p1)) "
                             f"(mul $index {worker_coefficient(i + 2)}))))")
                subset = [i % len(prompt["terms"])]
            jobs.append((prompt, structure, subset))
        streams[workload] = jobs
    # Even a miss on its own prompt can become a cross-target training
    # example. Check the writer grammar before starting the arm timer.
    for structure in {s for jobs in streams.values() for _, s, _ in jobs}:
        _native.tokens(structure)
    return streams


def completion_key(reply):
    stage, job, answer, error = reply
    if stage == "stateful":
        return (2, job["cursor"], job["audit_id"])
    # Fill the solver queue before any subset retries refill the fast queue.
    # Otherwise a restored fast_only job can hit the combined cap with only
    # 12–15 solver jobs outstanding and be dropped by just one split.
    if stage == "fast" and error is None and answer.get("outcome") == "needs_solver":
        return (0, job["cursor"], stage)
    return (1, job["cursor"], stage)


def audit_key(item):
    evidence, source = item
    original = evidence["rewrite"]["original"]
    return fingerprint([evidence["entry"], evidence["qualification"], evidence["structure"],
                        evidence["assignment"], evidence.get("origin"), source,
                        original["structure"], original["assignment"]])


def drain_ordered(run, workload, *, rewrites=None):
    """Collect a complete dispatch wave before scheduling any follow-on jobs.

    The ordinary training drain admits results in arrival order. In a paired
    trial that can change retry draws, probe serials, recipient reservations
    and the training pool before the first measured proposal.
    """
    pool = run.workers
    verified = pool.on_verified
    prior = Counter(run.match_metrics)
    audits = []
    pool.on_verified = lambda evidence, source=None: audits.append((evidence, source))
    fits, visible, admissions, probes = [], [], [], []
    expected_direct = expected_visible = 0
    try:
        while pool.depth():
            batch = []
            while pool.depth():
                batch.extend(pool.poll(.05))
            batch.sort(key=completion_key)
            for stage, job, answer, error in batch:
                if error:
                    raise ValueError(f"{workload} {stage} failed at {job['cursor']}: {error}")
                if stage == "stateful":
                    probes.append((job["cursor"], job["audit_id"], answer))
                elif stage in ("solver", "fast"):
                    expected_visible += int(answer["ground"] is not None)
                    fits.append((stage, job["cursor"], answer["outcome"], answer["assignment"]))
                elif stage == "visible":
                    expected_direct += int(all(answer[1]["match_mask"]))
                    # Capture before accept_hits consumes the probe. Retain the
                    # layout and serial even for probes with no exact hits.
                    probe = answer[2] if len(answer) > 2 else {}
                    visible.append((job["cursor"], job.get("probe_serial"), answer[1]["match_mask"],
                                    probe.get("layouts", []), probe.get("hits", [])))
            run.accept_results(batch)
            for evidence, source in sorted(audits, key=audit_key):
                rewrite = evidence["rewrite"]
                if rewrites is not None:
                    rewrites.observe(evidence, f"{workload}/{evidence['entry']}/{len(admissions)}")
                admissions.append((evidence["entry"], evidence["structure"], evidence["assignment"],
                                   evidence["qualification"], evidence.get("origin"), source, rewrite["disposition"],
                                   rewrite.get("trace"), rewrite.get("comparison", {}).get("first_difference")))
                verified(evidence, source=source)
            audits.clear()
    finally:
        pool.on_verified = verified
    return dict(fits=fingerprint(fits), visible=fingerprint(visible), admissions=fingerprint(admissions),
                probes=fingerprint(probes), expected_direct=expected_direct, expected_visible=expected_visible,
                delivered=len(admissions), stateful_probes=len(probes),
                matching=Counter(run.match_metrics) - prior)


def prepare_workers(run):
    """Drain the restored backlog outside the timed streams, with the same ordering."""
    pending = run.workers.depth()
    before = run.match_metrics["grounded"]
    evidence = drain_ordered(run, "restored")
    return dict(pending=pending, cursor=run.ordinal, grounded_before=before,
                grounded=run.match_metrics["grounded"], search_rng=fingerprint(run.rng.getstate()),
                outcomes=evidence)


def worker_stream(run, workload, jobs, settings, synchronize, *, rewrites=None):
    """Replay in deterministic waves. Count every follow-on check before stopping."""
    from oeis_learn.handoffs import Handoffs
    from oeis_learn.run import ORDINARY_STAGES

    pool = run.workers
    if pool.depth() or pool.timing is None:
        raise ValueError("need a drained instrumented worker pool")
    prior = Counter(run.match_metrics)
    initial_ids = set(run.archive.entry_ids)
    waves = []
    pool.timing.handoffs = metrics = Handoffs()
    started = time.monotonic()
    for start in range(0, len(jobs), settings["wave"]):
        for prompt, structure, subset in jobs[start:start+settings["wave"]]:
            run.submit(prompt, structure, subset, source="independent")
        pool.dispatch()
        if start + settings["wave"] < len(jobs):
            metrics.deferred(pool, ORDINARY_STAGES)
        run.update_learner(8)
        wave = drain_ordered(run, f"{workload}/{start}", rewrites=rewrites)
        wave.update(start=start, grounded=run.match_metrics["grounded"], cursor=run.ordinal,
                    learning_rng=fingerprint(run.learning_rng.getstate()))
        waves.append(wave)
    synchronize()
    seconds = time.monotonic() - started
    delivered = sum(w["delivered"] for w in waves)
    expected_visible = sum(w["expected_visible"] for w in waves)
    expected_direct = sum(w["expected_direct"] for w in waves)
    probes = sum(w["stateful_probes"] for w in waves)
    snapshot = metrics.snapshot(pool)
    match = Counter(run.match_metrics) - prior
    skipped = {k: match[k] for k in ("pending_skips", "capacity_skips", "fanout_skips") if match[k]}
    failures = Counter()
    for row in snapshot["pools"].values():
        failures.update(row["failures"])
    timeouts = sum(v for k, v in failures.items() if k.endswith("timeout"))
    counts = snapshot["counts"]
    solver = sum(subset is not None for _, _, subset in jobs)
    if (counts.get("stateful.completed", 0) != probes or counts.get("stateful.arrived", 0) != probes
            or counts.get("fast.completed", 0) != len(jobs) or counts.get("solver.completed", 0) != solver
            or counts.get("visible.completed", 0) != expected_visible
            or counts.get("admit.completed", 0) != expected_direct or expected_direct < len(jobs) - solver
            or counts.get("cross_admit.completed", 0) != match["checks_submitted"] or failures or pool.depth()
            or match["checks_submitted"] != match["checks_completed"]
            or delivered != counts.get("admit.completed", 0) + counts.get("cross_admit.completed", 0)):
        raise ValueError(f"{workload} incomplete work or failures: {dict(failures)}, {dict(counts)}")
    return dict(workload=workload, inputs=fingerprint(jobs),
                outcomes=fingerprint(waves), waves=waves,
                stateful_probes=probes, probe_digest=fingerprint([w["probes"] for w in waves]),
                proposals=len(jobs), solver_proposals=solver, completed=counts["fast.completed"],
                pending=pool.depth(), seconds=seconds, throughput=len(jobs)/seconds,
                failures=sum(failures.values())-timeouts, timeouts=timeouts, fanout=FANOUT,
                visible_hits=match["exact_hits"], skipped=skipped, required=match["checks_submitted"],
                attempted=match["checks_completed"], new_ids=len(set(run.archive.entry_ids) - initial_ids),
                check_busy_s=snapshot["pools"]["check"]["busy_worker_s"],
                peak_rss=snapshot["resources"]["peak_rss"], counts=counts,
                **{key: snapshot[key] for key in ("direct_p95_ms", "split", "cap", "pools", "windows", "resources")})


def split_name(split):
    return "/".join(map(str, split))


def worker_evidence(arm):
    """Exclude the worker split, scheduling statistics and timings from equality."""
    evidence = dict(restored=arm.get("restored"), recipients=arm.get("recipients"))
    for row in arm["streams"]:
        evidence[row["workload"]] = {key: row[key] for key in (*MATCHED, "visible_hits")}
    return evidence


def worker_difference(reference, actual):
    """Summarize the changed counters and localize the first divergent wave."""
    def changed(left, right):
        return {key: [left.get(key), right.get(key)] for key in sorted(left.keys() | right.keys())
                if left.get(key) != right.get(key)}

    before, after = worker_evidence(reference), worker_evidence(actual)
    differences = {k: changed(before[k] or {}, after[k] or {}) for k in before if before[k] != after[k]}
    for left, right in zip(reference["streams"], actual["streams"], strict=True):
        name = left["workload"]
        if name in differences:
            for a, b in zip(left.get("waves", []), right.get("waves", [])):
                if a != b:
                    differences[name]["first_wave"] = dict(start=a["start"], fields=changed(a, b))
                    break
    return differences


def arm_signature(arm, settings):
    if (arm["settings"] != settings or arm["pending"] or arm["submitted"] !=
            settings["proposals_per_stream"] * len(MIXES)
            or [row["workload"] for row in arm["streams"]] != list(MIXES)):
        raise ValueError("worker settings or workload changed")
    for row in arm["streams"]:
        name = row["workload"]
        validate_trial(row)
        if (row["proposals"] != settings["proposals_per_stream"]
                or row["solver_proposals"] != row["proposals"] * MIXES[name] // 8
                or set(row["pools"]) != {"fast", "solver", "check"}
                or any(p["pending"] or p["failures"] for p in row["pools"].values())):
            raise ValueError(f"incomplete {name} or worker failures")
    return fingerprint(worker_evidence(arm))


def compare_splits(pairs, settings):
    names = tuple(map(split_name, SPLITS))
    trials = {workload: [] for workload in MIXES}
    reference = None
    for repeat, pair in enumerate(pairs):
        if pair["repeat"] != repeat + 1 or len(pair["arms"]) != 2:
            raise ValueError("missing worker pair")
        for arm in pair["arms"]:
            signature = arm_signature(arm, settings)
            if reference is not None and signature != reference:
                raise ValueError("unmatched worker restoration, outcomes or credit")
            reference = signature
            for row in arm["streams"]:
                trials[row["workload"]].append(dict(row, arm=split_name(row["split"]), repeat=repeat,
                                                    startup_s=arm["startup_s"]))
    comparisons, winners = {}, {}
    for workload, rows in trials.items():
        forward = compare_pairs(rows, names, allocation=True)
        backward = compare_pairs(rows, names, allocation=True, reverse=True)
        winner = names[1] if forward["material"] else names[0] if backward["material"] else None
        winners[workload] = winner
        comparisons[workload] = dict(forward=forward, reverse=backward, winner=winner)
    report = dict(question=8, settings=settings, trials=trials, comparisons=comparisons, winners=winners)
    failures = {pool: Counter() for pool in ("fast", "solver", "check")}
    for rows in trials.values():
        for row in rows:
            for pool, data in row["pools"].items():
                failures[pool].update(data["failures"])
    consistent = all(winner == names[1] for winner in winners.values())
    decision = dict(decision="defer" if consistent else "keep", reason=(
        "Candidate won each panel. Review SC-008 and SC-009 on representative device work before adoption."
        if consistent else "No consistent guarded gain across all three workloads. Keep the fixed split."))
    return dict(report, allocation=allocation_study(report), worker_decision=decision,
                worker_failures_by_pool=failures)


def cpu_workers(out, seconds, seed):
    """Use the same disposable canary as device validation, with a small artificial publication."""
    from pathlib import Path
    import shutil
    import subprocess
    import sys
    import tempfile
    from .storage_study import fixture

    settings = worker_settings(seconds)
    (out / "settings.json").write_text(json.dumps(settings, indent=2))
    pairs = []
    with tempfile.TemporaryDirectory(dir=out) as work:
        root = Path(work)
        catalog, pin = root / "catalog", root / "pin"
        # A local study must never inherit the operator's live lineage/cache destinations.
        paths = ("OEIS_HISTORY_DIR", "OEIS_CONVERSION_HISTORY", "OEIS_TESTED_SEED")
        external = {key: os.environ.pop(key) for key in paths if key in os.environ}
        try:
            fixture(catalog, pin, 10, seed=seed)
        finally:
            os.environ.update(external)
        canary = Path(__file__).resolve().parents[1] / "scripts/clean-state-canary.py"
        for repeat, split in order(SPLITS):
            if repeat == len(pairs):
                pairs.append(dict(arms=[], repeat=repeat + 1))
            name = f"pair{repeat+1}-{split[1]}"
            print(name, file=sys.stderr, flush=True)
            with tempfile.TemporaryDirectory(dir=work) as clone:
                state = Path(clone) / "state"
                shutil.copytree(pin, state)
                (state.parent / "disposable").touch()
                command = [sys.executable, str(canary), "--candidate-stage", "workers", "--device", "cpu",
                           "--catalog", str(catalog), "--state", str(state), "--run-seconds", str(seconds),
                           "--solver-workers", str(split[1]), "--check-workers", str(split[2])]
                log = out / (name + ".json")
                with log.open("w") as stream:
                    process = subprocess.run(command, stdout=stream, env=dict(os.environ, PYTHONPATH=str(canary.parents[1])))
                if process.returncode:
                    raise ValueError(f"worker arm {name} failed")
                pairs[-1]["arms"].append(json.loads(log.read_bytes()))
    report = compare_splits(pairs, settings)
    return dict(report, scope="Artificial CPU publication, fixed proposals and optimizer updates",
                **report["worker_decision"], missing=["Representative device confirmation"])


def congested(window):
    load, wait, service = (window[k] for k in ("busy", "p95_wait_ms", "median_service_ms"))
    return (window["seconds"] >= ALLOCATION["seconds"]
            and None not in (load, wait, service) and load > ALLOCATION["busy"]
            and wait > service and window["queue_end"] > window["queue_start"])


def allocation_trigger(winners, windows):
    if len({tuple(v) if isinstance(v, list) else v for v in winners.values() if v}) < 2:
        return False
    streaks, prior = Counter(), {}
    for w in windows:
        lane = w["pool"]
        if lane not in ("solver", "check"):
            continue
        attempt = (w.get("repeat"), w.get("arm"), w.get("workload"), w.get("split"))
        last, previous = prior.get(lane, (-1, None))
        index = w.get("window", last + 1)
        if attempt != previous or index != last + 1 or not congested(w):
            streaks[lane] = 0
        if congested(w):
            streaks[lane] += 1
        if streaks[lane] >= ALLOCATION["windows"]:
            return True
        prior[lane] = index, attempt
    return False


def _project(frames, startup, fixed=None, down=False):
    """Fluid queue estimate on measured arrivals. Never changes the live pool."""
    lanes = ("fast", "solver", "check")
    sizes = list(fixed or ALLOCATION["start"])
    elapsed = startup
    charged = boot = sum(sizes) * startup
    idle = 0.
    backlog, starting, streak, slack = Counter(), Counter(), Counter(), Counter()
    changes = []
    saturated = idle_opportunity = False
    cooldown = 0
    for i, frame in enumerate(frames, 1):
        seconds = frame["fast"]["seconds"]
        elapsed += seconds
        charged += sum(sizes) * seconds
        for j, lane in enumerate(lanes):
            w = frame[lane]
            cost = min(seconds, starting[lane])
            starting[lane] -= cost
            boot += cost
            capacity = sizes[j] * seconds - cost
            demand = w["busy_worker_s"] * w["arrivals"] / w["completed"] if w["completed"] else 0
            required = backlog[lane] + demand
            idle += max(0, capacity - required)
            backlog[lane] = max(0, required - capacity)
            streak[lane] = streak[lane] + 1 if congested(w) and backlog[lane] > 0 else 0
            spare = (sizes[j] > ALLOCATION["minimum"] and w["busy"] is not None
                     and w["busy"] < ALLOCATION["busy"] and not w["queue_end"]
                     and capacity - required >= seconds)
            slack[lane] = slack[lane] + 1 if spare else 0
        cooldown = max(0, cooldown - 1)
        if fixed or cooldown or i == len(frames):
            continue
        up = [j for j in (1, 2) if sizes[j] < ALLOCATION["maximum"]
              and streak[lanes[j]] >= ALLOCATION["windows"] and sum(sizes) < ALLOCATION["budget"]]
        lower = [j for j in (1, 2) if slack[lanes[j]] >= ALLOCATION["windows"]]
        idle_opportunity |= bool(lower)
        if up:
            index, delta = max(up, key=lambda j: backlog[lanes[j]]), 1
            starting[lanes[index]] += startup
        elif down and lower:
            index, delta = lower[0], -1
        else:
            continue
        sizes[index] += delta
        saturated |= sum(sizes) == ALLOCATION["budget"]
        changes.append(dict(after_window=i, split=sizes.copy(), delta=delta))
        cooldown = ALLOCATION["cooldown"]
        streak.clear()
        slack.clear()
    drain = max(backlog[lane] / n for lane, n in zip(lanes, sizes))
    idle += sum(sizes) * drain - sum(backlog.values())
    return dict(seconds=elapsed + drain, charged_worker_s=charged + drain * sum(sizes),
                idle_worker_s=idle, startup_worker_s=boot, changes=changes,
                saturated=saturated, idle_opportunity=idle_opportunity)


def allocation_study(report):
    winners = report["winners"]
    simulations = []
    for name, rows in report["trials"].items():
        for row in rows:
            windows = row["windows"]
            if not allocation_trigger(winners, windows):
                continue
            frames = {}
            for w in windows:
                frames.setdefault(w["window"], {})[w["pool"]] = w
            frames = list(frames.values())
            if (not frames or any(set(f) != {"fast", "solver", "check"} or
                    any(not w["completed"] and (w["arrivals"] or w["busy_worker_s"]) for w in f.values())
                    for f in frames)):
                simulations.append(dict(workload=name, missing="Incomplete service observations"))
                continue
            # Conservative startup charge per new worker, using the observed
            # startup of the entire arm. Price every allocated second including idle.
            def simulate(fixed=None, down=False):
                return _project(frames, row["startup_s"], fixed, down)

            fixed = [simulate(split) for split in SPLITS]
            best = min(fixed, key=lambda r: (r["seconds"], r["charged_worker_s"]))
            result = dict(workload=name, arm=row.get("arm"), repeat=row.get("repeat"),
                          fixed=fixed, increase=simulate())
            if result["increase"]["idle_opportunity"]:
                result["scale_down"] = simulate(down=True)
            for key in ("increase", "scale_down"):
                if key in result:
                    run = result[key]
                    run["beats_fixed"] = bool(run["changes"] and not run["saturated"]
                        and run["seconds"] < (1 - LIMITS["margin"]) * best["seconds"]
                        and run["charged_worker_s"] < best["charged_worker_s"])
            simulations.append(result)
    return dict(triggered=bool(simulations), simulations=simulations, decision="keep",
                reason="Offline sensitivity estimates only." if simulations else
                "No differing guarded winners with three consecutive congested minutes.")
