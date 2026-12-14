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

from oeis_learn import DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY, _native
from oeis_learn.handoffs import percentile
from oeis_learn.timing import WorkerResources
from oeis_learn.rewrite import review

from . import study

CAP, FANOUT = OPTIONAL_AUDIT_CAPACITY, 4
RESERVED = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]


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
    evidence = review(reader, job["prompt"], job["structure"], job["assignment"], job["executable"], guest)
    if evidence["rewrite"]["retry"] or evidence["qualification"]["stop_reason"] == "worker_failure":
        raise ValueError("interrupted admission")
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


def compare_pairs(rows, arms=("uncached", "shared"), *, allocation=False):
    """Check the work itself before any throughput calculation."""
    common = ["inputs", "outcomes", "proposals", "required", "skipped", "new_ids"]
    if not allocation:
        common.append("unique")
    if len(rows) != 2 * LIMITS["repeats"]:
        raise ValueError("missing paired repeat")
    requests = None
    for row, (repeat, arm) in zip(rows, order(arms), strict=True):
        if (row["repeat"] != repeat or row["arm"] != arm or row["pending"] or row["timeouts"]
                or row["failures"] or row.get("starvation") or row["cap"] != CAP or row["fanout"] != FANOUT
                or not row["completed"] == row["proposals"] > 0
                or not row["required"] == row["attempted"] == row["visible_hits"] - sum(row["skipped"].values())
                or any(row[k] != rows[0][k] for k in common)
                or not all(math.isfinite(row[k]) and row[k] > 0 for k in ("seconds", "check_busy_s"))):
            raise ValueError("unmatched, failed or incomplete work")
        if not allocation:
            work = [row[key] for key in ("unique", "duplicate", "hits")]
            if min(work) < 0 or requests is not None and sum(work) != requests:
                raise ValueError("indexed executions do not reconcile")
            requests = sum(work)

    def values(arm, key):
        return [row[key] for row in rows if row["arm"] == arm]

    def rates(arm):
        return [row["completed"] / row["seconds"] for row in rows if row["arm"] == arm]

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
