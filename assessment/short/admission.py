"""Private admission costing and one-way visible answer reuse on the capture tape."""

import cProfile
import json
from collections import Counter, OrderedDict
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from hashlib import sha256
from itertools import islice
from multiprocessing import get_context
from time import monotonic_ns, thread_time_ns

from oeis_learn import _native
from oeis_learn.tested import encode
from oeis_learn.workers import audit_job


def _profile(profile):
    """Exclusive CPU in a separate diagnostic pass. Include PyO3 conversion in native."""
    totals = Counter()
    for entry in profile.getstats():
        name = entry.code
        category = "other"
        if isinstance(name, str):
            if "_native.compare_frozen" in name:
                category = "compare"
            elif "CatalogReader" in name:
                category = "catalog"
            elif "_native." in name:
                category = "native"
        elif "/json/" in name.co_filename:
            category = "json"
        totals[category] += round(entry.inlinetime * 1e9)
    return totals


def _audit(reader, rows):
    from ..trial_checks import audit_check

    # Control and profile both start without indexed answers or durable receipts.
    def evaluate():
        return [audit_job(reader, job) for _, _, job in rows]

    _native.clear_indexed()
    warm = monotonic_ns()
    answers = evaluate()
    work = Counter(audit_warmup_ns=monotonic_ns() - warm)
    _native.clear_indexed()
    start, cpu = monotonic_ns(), thread_time_ns()
    control = evaluate()
    work.update(audit_cpu_ns=thread_time_ns() - cpu, audit_service_ns=monotonic_ns() - start)
    if control != answers:
        raise ValueError("repeated admission drift")
    work["indexed_hits"], work["indexed_executions"] = _native.indexed_work()
    _native.clear_indexed()
    profile = cProfile.Profile(thread_time_ns, 1e-9)
    if profile.runcall(evaluate) != answers:
        raise ValueError("profiled admission drift")

    checks, comparisons = [], {}
    for (key, stage, job), (evidence, _) in zip(rows, answers, strict=True):
        if evidence is None:
            raise ValueError("missing admission evidence")
        check, _ = audit_check(reader, stage, key, job, evidence)
        checks.append(check)
        work["qualified"] += evidence["qualification"]["executed"]
        count = check[5]  # positions actually reached before any comparison stop
        if not count:
            continue
        work["comparisons"] += 1
        work["compared"] += count
        fit = job["fit"]
        if (
            json.loads(_native.frozen_package(fit["structure"], fit["assignment"]))
            != job["executable"]
        ):
            # execute() uses the fixed guest and current rules. Never replay
            # a queued historical budget as if its answers were interchangeable.
            work["legacy_positions"] += count
            continue
        inputs = reader.comparison_inputs(evidence["entry"], evidence["revision"])
        comparisons[key] = json.loads(inputs)["indices"][:count]
    return work, _profile(profile), checks, comparisons


def _execute(ground, indices):
    if not indices:
        return []
    answers = json.loads(_native.execute(ground, indices))
    if [r["index"] for r in answers] != indices:
        raise ValueError("execution position drift")
    if any(r["outcome"] == "worker_failure" for r in answers):
        raise ValueError("guest execution failed")
    return answers


def _replay(tape, scoped):
    # Measure only the original side of fresh comparisons. The proposal
    # and independent qualification still run in the actual admission above.
    cache = OrderedDict()
    output = []
    executed = reused = negative = 0
    start, cpu = monotonic_ns(), thread_time_ns()
    for region, ground, terms, indices in tape:
        key = region, ground, terms
        if indices is None:
            if key not in cache:
                visible = _execute(ground, [i for i, _ in terms])
                output.append(visible)
                executed += len(visible)
                exact = all(
                    row["outcome"] == "value" and row["value"] == target
                    for row, (_, target) in zip(visible, terms, strict=True)
                )
                cache[key] = visible if exact else []
                if len(cache) > 32:
                    cache.popitem(last=False)
            continue
        prefix = cache.get(key, [])[: len(indices)] if scoped else []
        if [r["index"] for r in prefix] != indices[: len(prefix)]:
            prefix = []
        tail = _execute(ground, indices[len(prefix) :])
        output.append(prefix + tail)
        reused += len(prefix)
        negative += sum(r["index"].startswith("-") for r in prefix)
        executed += len(tail)
    timing = Counter(cpu_ns=thread_time_ns() - cpu, service_ns=monotonic_ns() - start)
    return output, timing, executed, reused, negative


def _worker(lane, *, catalog, revision, repeats):
    reader = _native.CatalogReader(str(catalog))
    if reader.revision != revision:
        raise ValueError("wrong admission replay catalog")
    for _, _, stage, job in lane:
        prompt = job["prompt"]
        if stage == "visible" and json.loads(reader.prompt(prompt["entry"])) != prompt:
            raise ValueError("unverified visible prompt")
    work, profile, checks, comparisons = _audit(
        reader, [(key, stage, job) for _, key, stage, job in lane if stage != "visible"]
    )
    tape = []
    for region, key, stage, job in lane:
        work[stage] += 1
        if stage == "visible" or key in comparisons:
            fit = job["fit"]
            ground = _native.validate_assignment(
                fit["structure"], fit["assignment"], fit.get("ground")
            )
            terms = tuple(map(tuple, job["prompt"]["terms"]))
            tape.append((region, ground, terms, comparisons.get(key)))

    # Warm compiled modules. Each replay builds a fresh answer cache.
    expected, *_ = _replay(tape, False)
    arms = []
    order = [False, True]
    for _ in range(repeats):
        for scoped in order:
            output, timing, executed, reused, negative = _replay(tape, scoped)
            if expected != output:
                raise ValueError("scoped execution result drift")
            if scoped:
                work["reused"], work["negative_reused"] = reused, negative
            arms.append(dict(timing, scoped=scoped, executions=executed))
        order.reverse()
    return work, profile, arms, sha256(encode([checks, expected])).hexdigest()


def run(cases, workers, *, catalog, repeats=3):
    """Model round-robin locality in submission order. Report summed worker service."""
    if any(type(n) is not int or n < 1 for n in (workers, repeats)):
        raise ValueError("invalid admission panel dimensions")
    start = monotonic_ns()
    jobs = cases["jobs"]
    cut = cases.get("order", [0, len(jobs)])[1]
    if not 0 <= cut <= len(jobs):
        raise ValueError("invalid admission region cut")
    lanes = [[] for _ in range(workers)]
    for region, (lo, hi) in enumerate(((0, cut), (cut, len(jobs)))):
        rows = (
            (region, i, jobs[i][0], jobs[i][1])
            for i in range(lo, hi)
            if jobs[i][0] in ("visible", "admit", "cross_admit")
        )
        for ordinal, row in enumerate(islice(rows, 128)):
            lanes[ordinal % workers].append(row)
    worker = partial(_worker, catalog=catalog, revision=cases["revision"], repeats=repeats)
    if workers == 1:
        results = [worker(lanes[0])]
    else:
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            results = list(pool.map(worker, lanes))
    work, profile, timings, signatures = zip(*results, strict=True)
    totals = Counter(
        visible=0,
        admit=0,
        cross_admit=0,
        compared=0,
        comparisons=0,
        qualified=0,
        legacy_positions=0,
    )
    for row in work:
        totals.update(row)
    arms = [
        dict(
            scoped=rows[0]["scoped"],
            **{k: sum(r[k] for r in rows) for k in ("executions", "cpu_ns", "service_ns")},
        )
        for rows in zip(*timings, strict=True)
    ]
    return {
        "workers": workers,
        "work": dict(totals),
        "arms": arms,
        "profile_cpu_ns": dict(sum(profile, Counter())),
        "signature": sha256(encode(signatures)).hexdigest(),
        "ns": monotonic_ns() - start,
    }
