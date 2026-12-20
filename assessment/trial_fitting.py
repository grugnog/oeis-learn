"""Private discovery replay and fixture-only solver decision checks."""

import json
import re
from collections import Counter, defaultdict
from math import ceil
from random import Random

from scripts.profile_report import distribution

from .trial_metrics import positive
from .trial_records import digest

FIT_STAGES = ("fast", "solver")
RETRYABLE = {"inconsistent", "invalid_operation", "resource_exhausted"}
FIT_OUTCOMES = RETRYABLE | {"invalid_source", "indeterminate", "unsupported", "fitted", "needs_solver"}
TERMINAL = {
    "verified",
    "inconsistent",
    "unsupported",
    "indeterminate",
    "skipped",
    "abandoned",
    "resource_exhausted",
    "timeout",
    "invalid_source",
    "invalid_operation",
    "infrastructure",
    "invalid",
    "oracle",
}


def account(requests):
    seen = {}
    for row in requests:
        key = row["id"]
        if (
            key in seen
            or not positive(row["cost"])
            or row["result"] not in TERMINAL | {"fitted"}
            or row["calls"] not in (0, 1)
            or row["calls"] > int(row["assigned"])
            or row["replaced"] < 0
            or not row["subset"]
            or sorted(set(row["subset"])) != row["subset"]
        ):
            raise ValueError("invalid fitting request")
        if row["parent"] is not None:
            parent = seen.get(row["parent"])
            if (
                not parent
                or any(parent[k] != row[k] for k in ("entry", "structure"))
                or not set(row["subset"]) < set(parent["subset"])
                or parent["result"] not in RETRYABLE
            ):
                raise ValueError("unlinked retry")
        seen[key] = row
    return dict(
        total=len(seen),
        assigned=sum(r["assigned"] for r in requests),
        calls=sum(r["calls"] for r in requests),
        skipped=sum(r["result"] == "skipped" for r in requests),
        reassigned=sum(r["replaced"] for r in requests),
        retries=sum(r["parent"] is not None for r in requests),
        cost=sum(r["cost"] for r in requests),
    )


def cohort(requests):
    account(requests)
    return [r["id"] for r in requests if r["assigned"]]


def selection(reference, candidate, *, matched):
    """Changes of eligibility or downstream choices require independent review."""

    def choices(rows):
        return [{k: v for k, v in r.items() if k not in ("cost", "calls")} for r in rows]

    return (
        matched
        and cohort(reference) == cohort(candidate)
        and digest(choices(reference)) == digest(choices(candidate))
    )


def partition(pairs):
    """Connected entry and exact repeated-problem components, before assigning splits."""
    parent = {}

    def root(k):
        parent.setdefault(k, k)
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for entry, problem in pairs:
        a, b = root((0, entry)), root((1, problem))
        parent[max(a, b)] = min(a, b)
    return [digest(root((0, entry))) for entry, _ in pairs]


def _positions(subset, length):
    if (
        not isinstance(subset, list)
        or not subset
        or any(type(i) is not int or not 0 <= i < length for i in subset)
        or subset != sorted(set(subset))
    ):
        raise ValueError("invalid selected positions")
    return tuple(subset)


def verify(case, assignment):
    from oeis_learn import _native

    terms = case["terms"]
    positions = _positions(case["subset"], len(terms))
    try:
        ground = _native.validate_assignment(case["structure"], assignment)
    except (ValueError, TypeError):
        return dict(status="invalid", full=False)
    try:
        values = json.loads(_native.execute(ground, [x for x, _ in terms]))
        if len(values) != len(terms) or any(got["index"] != x for got, (x, _) in zip(values, terms)):
            raise ValueError("oracle order")
        equal = [got["outcome"] == "value" and got["value"] == y for got, (_, y) in zip(values, terms)]
    except (RuntimeError, TypeError, ValueError, KeyError):
        return dict(status="oracle", full=False)
    return dict(status="verified" if all(equal[i] for i in positions) else "invalid", full=all(equal))


def outcomes(cases, left, right):
    if not isinstance(cases, dict) or not cases:
        raise ValueError("frozen original cases required")
    ids = list(cases)
    if len(set(ids)) != len(ids) or set(ids) != set(left) or set(left) != set(right):
        raise ValueError("original assignments are required")
    result = dict(alternatives=[], wins=[], losses=[], shared=[], disputed=[], unresolved=[], safe=True)
    for key in ids:
        a, b = left[key], right[key]
        for r in (a, b):
            if (
                r["status"] not in TERMINAL
                or not positive(r["cost"])
                or not 0 <= r.get("recovery", 0) <= r["cost"]
            ):
                raise ValueError("invalid outcome")
            if r["status"] == "verified":
                if "binding" not in r or not isinstance(r["binding"], list):
                    raise ValueError("missing binding")
                if verify(cases[key], r["binding"])["status"] != "verified":
                    raise ValueError("unsafe or unresolved binding")
            elif r.get("binding") is not None:
                raise ValueError("unscored binding")
            if r["status"] in {"invalid", "oracle", "infrastructure"}:
                result["safe"] = False
        l, r = a["status"] == "verified", b["status"] == "verified"
        if l and r:
            result["shared"].append(key)
            if a["binding"] != b["binding"]:
                result["alternatives"].append(key)
        elif l != r:
            result["wins" if r else "losses"].append(key)
            if "inconsistent" in (a["status"], b["status"]):
                result["disputed"].append(key)
                result["safe"] = False
        else:
            result["unresolved"].append(key)
    result["costs"] = [distribution([r[k]["cost"] for k in ids]) for r in (left, right)]
    return result


def bounds_pass(lower, upper):
    return lower > -0.005 and upper < 1.05


def decide(rows, *, fixture=False, seed=731, replicates=10000):
    """No scoring path for a private pilot or evaluation before agreement."""
    if not fixture:
        return dict(status="unscored", eligible=False)
    failure = dict(status="inconclusive", eligible=False)
    ordinary = [r for r in rows if not r["stress"]]
    if len(set(r["id"] for r in rows)) != len(rows) or not ordinary or replicates < 40:
        return failure
    summaries = {}
    for stress in (False, True):
        families = {}
        for family in sorted({r["family"] for r in rows if r["stress"] == stress}):
            selected = [r for r in rows if r["stress"] == stress and r["family"] == family]
            cases = {r["id"]: r for r in selected}
            arms = [{r["id"]: r[k] for r in selected} for k in ("reference", "candidate")]
            try:
                checked = outcomes(cases, *arms)
            except (TypeError, ValueError, KeyError):
                return failure
            if not checked["safe"]:
                return failure
            families[family] = dict(
                {k: len(checked[k]) for k in ("wins", "losses", "alternatives", "shared", "unresolved")},
                costs=checked["costs"],
                timeouts=[sum(v["status"] == "timeout" for v in arm.values()) for arm in arms],
                recovery=[sum(v.get("recovery", 0) for v in arm.values()) for arm in arms],
            )
        summaries["stress" if stress else "families"] = families
    ids = partition([(r["entry"], digest([r["structure"], r["terms"], r["subset"]])) for r in ordinary])
    blocks = defaultdict(lambda: defaultdict(lambda: [0.0] * 5))
    strata = defaultdict(set)
    weights = defaultdict(float)
    for key, r in zip(ids, ordinary):
        a, b = r["reference"], r["candidate"]
        w = r["weight"]
        if not positive(w):
            return failure
        stratum = r["stratum"]
        strata[stratum].add(key)
        weights[stratum] += w
        for j, v in enumerate(
            (1, a["status"] == "verified", b["status"] == "verified", a["cost"], b["cost"])
        ):
            blocks[key][stratum][j] += v * w
    if min(map(len, strata.values())) < 20:
        return failure
    groups = list(blocks.values())
    n = len(ordinary)
    rng = Random(seed)

    def estimate(draw, exclude=None):
        sums = [0.0] * 5
        # Resample a connected block once, even across family/stratum boundaries.
        totals = defaultdict(lambda: [0.0] * 5)
        for block in rng.choices(groups, k=len(groups)) if draw else groups:
            if block is exclude:
                continue
            for k, values in block.items():
                for i, v in enumerate(values):
                    totals[k][i] += v
        if totals.keys() != weights.keys():
            raise ValueError("missing stratum")
        for k, values in totals.items():
            for i, v in enumerate(values):
                sums[i] += v * weights[k] / values[0]
        w, r, c, a, b = sums
        return (c - r) / w, b / a, [r / w, c / w]

    diff, ratio, rates = estimate(False)
    try:
        samples = [estimate(True) for _ in range(replicates)]
    except ValueError:
        return failure
    k = ceil(0.025 * replicates) - 1
    gains = sorted(s[0] for s in samples)
    costs = sorted(s[1] for s in samples)
    lower, upper = gains[k], costs[-1 - k]
    stable = gains[k] < gains[-1 - k] and costs[k] < costs[-1 - k]
    # A single expensive block must not decide noninferiority. Keep the
    # predeclared strata weights when dropping the most costly cluster.
    influential = max(groups, key=lambda g: sum(v[3] + v[4] for v in g.values()))
    trimmed = estimate(False, exclude=influential)
    stable &= (ratio < 1.05) == (trimmed[1] < 1.05) and (diff > -0.005) == (trimmed[0] > -0.005)
    eligible = stable and bounds_pass(lower, upper)
    return dict(
        status="fixture" if stable else "inconclusive",
        n=n,
        clusters=len(groups),
        **summaries,
        rates=rates,
        difference=diff,
        without_costliest=trimmed[:2],
        ratio=ratio,
        lower=lower,
        upper=upper,
        eligible=eligible,
    )


class FitTrace:
    """Bind live assignments and completions to the frozen submission tape."""

    def __init__(self, jobs, completed):
        self.jobs = jobs
        self.completed = completed
        self.pending = {}
        self.fast_batches = Counter()
        self.dispatches = []

    def enqueue(self, stage, job):
        if stage in FIT_STAGES:
            key = stage, job["cursor"]
            if key in self.pending:
                raise ValueError("duplicate pending fit")
            self.pending[key] = len(self.jobs), len(self.completed)

    def _match(self, stage, job):
        key = stage, job["cursor"]
        if key not in self.pending or self.jobs[self.pending[key][0]][1] != job:
            raise ValueError("changed or unknown fitting job")
        return self.pending[key]

    def finish(self, stage, job):
        if stage in FIT_STAGES:
            index, _ = self._match(stage, job)
            del self.pending[stage, job["cursor"]]
            return index

    def observe(self, workers):
        # The untouched reference has no _send hook. Its dispatch fills idle
        # slots in order, and only the owner can remove an assigned member.
        dispatch = workers.dispatch

        def assigned(*, fast_only=False):
            idle = [i for i, slot in enumerate(workers.slots) if not slot.active]
            dispatch(fast_only=fast_only)
            for i in idle:
                slot = workers.slots[i]
                if slot.active and slot.stage in FIT_STAGES:
                    # Solver batch numbers are shared with timeout receipts.
                    batch = slot.batch
                    if slot.stage == "fast":
                        self.fast_batches[slot.incarnation] += 1
                        batch = self.fast_batches[slot.incarnation]
                    for member, job in enumerate(slot.active):
                        index, queued = self._match(slot.stage, job)
                        self.dispatches.append(
                            dict(
                                job=index,
                                worker=slot.incarnation,
                                batch=batch,
                                member=member,
                                queued_after=queued,
                                sent_after=len(self.completed),
                            )
                        )

        workers.dispatch = assigned


def fit_identity(job):
    prompt = job["prompt"]
    terms = prompt["terms"]
    if (
        not isinstance(terms, list)
        or not 1 <= len(terms) <= 20
        or any(
            not isinstance(pair, (list, tuple))
            or len(pair) != 2
            or any(not isinstance(s, str) or not re.fullmatch(r"[+-]?[0-9]+", s) for s in pair)
            for pair in terms
        )
        or type(job["cursor"]) is not int
        or type(job.get("fast_only", False)) is not bool
        or not all(
            isinstance(s, str) and s
            for s in (prompt.get("entry"), prompt.get("revision"), job.get("structure"))
        )
    ):
        raise ValueError("invalid fitting identity")
    if "retry_position" in job:
        _positions([job["retry_position"]], len(terms))
    return dict(
        entry=prompt["entry"],
        revision=prompt["revision"],
        terms=terms,
        structure=job["structure"],
        fast_only=job.get("fast_only", False),
        retry_position=job.get("retry_position"),
    )


def fit_dispatches(dispatches, attempts, finished, predecessors, timeouts):
    """Keep physical dispatch order separately from the logical solver cohort."""
    if dispatches is None:
        return None, None
    if isinstance(dispatches, dict):
        # Historical fixture counts contain no evidence of interleaving.
        counts = dispatches
        order = None
    else:
        counts = Counter()
        order = dispatches
        seen = set()
        last = {}
        previous = 0
        for event in order:
            i = event["job"]
            key = event["worker"], event["batch"], event["member"]
            if type(i) is not int or i not in attempts or key in seen:
                raise ValueError("unknown or repeated fit dispatch")
            seen.add(key)
            last[i] = event
            prior = predecessors.get(i)
            if prior is not None and prior not in counts:
                raise ValueError("fit dispatched before its predecessor")
            if "queued_after" in event or "sent_after" in event:
                queued, sent = event.get("queued_after"), event.get("sent_after")
                if type(queued) is not int or type(sent) is not int:
                    raise ValueError("invalid fit dispatch boundary")
                if not (0 <= queued <= sent <= finished[i] and previous <= sent) or (
                    prior is not None and finished[prior] >= queued
                ):
                    raise ValueError("out-of-order fitting assignment")
                previous = sent
            counts[i] += 1
        for i, receipt in timeouts.items():
            if i not in last or any(receipt.get(k) != last[i][k] for k in ("worker", "batch", "member")):
                raise ValueError("timeout on a different dispatch")
    if counts.keys() != attempts.keys() or any(type(n) is not int or n < 1 for n in counts.values()):
        raise ValueError("unassigned request")
    return counts, order


def population(jobs, completed, dispatches=None, *, revision=None):
    """Reconcile pre-routing requests with legal deferrals, retries and replacement work."""
    rows = []
    latest = {}
    attempts = {}
    terminals = {}
    for i, (stage, job, submitted, page) in enumerate(jobs):
        if stage not in FIT_STAGES:
            continue
        identity = fit_identity(job)
        if revision is None:
            revision = identity["revision"]
        if identity["revision"] != revision:
            raise ValueError("wrong fitting revision")
        cursor = job["cursor"]
        subset = _positions(job["subset"], len(identity["terms"]))
        previous = latest.get(cursor)
        if previous is not None and any(previous[k] != v for k, v in identity.items()):
            raise ValueError("changed fitting assignment")
        if previous is None or previous["subset"] != job["subset"]:
            row = dict(
                id=len(rows),
                cursor=cursor,
                **identity,
                subset=job["subset"],
                parent=None if previous is None else previous["id"],
                submitted=submitted,
                page=page,
                attempts={},
                outcomes={},
                engine_calls=None,
            )
            latest[cursor] = row
            rows.append(row)
        else:
            row = previous
        key = stage, cursor, subset
        if key in terminals:
            raise ValueError("duplicate stage assignment")
        attempts[i] = row
        terminals[key] = i
        row["attempts"][stage] = i

    finished, timeouts = {}, {}
    for index, (stage, cursor, subset, value, error) in enumerate(completed):
        if stage not in FIT_STAGES:
            continue
        if type(cursor) is not int or cursor not in latest:
            raise ValueError("unknown fit terminal")
        key = stage, cursor, _positions(subset, len(latest[cursor]["terms"]))
        i = terminals.pop(key, None)
        if i is None:
            raise ValueError("unknown or duplicate fit terminal")
        finished[i] = index
        if error is not None:
            if value is not None:
                raise ValueError("fit returned both a failure and an answer")
            outcome = "failure"
            if isinstance(error, dict) and error.get("cause") == "solver_wall_timeout":
                row = attempts[i]
                receipt = error.get("attempt", {})
                if (
                    stage != "solver"
                    or receipt.get("catalog_revision") != revision
                    or any(receipt.get(k) != row[k] for k in ("entry", "cursor", "subset"))
                ):
                    raise ValueError("timeout on a different fitting request")
                timeouts[i] = receipt
                outcome = "timeout"
        else:
            outcome = value.get("outcome") if isinstance(value, dict) else None
            if outcome not in FIT_OUTCOMES:
                raise ValueError("unknown fitting outcome")
        attempts[i]["outcomes"][stage] = outcome
    if terminals:
        raise ValueError("missing fit terminal")

    predecessors = {}
    for row in rows:
        stages = row["attempts"]
        outcomes = row["outcomes"]
        first = next(iter(stages))
        if row["parent"] is None:
            if first != "fast":
                raise ValueError("missing fast assignment")
        else:
            parent = rows[row["parent"]]
            last = next(reversed(parent["attempts"]))
            if (
                first != last
                or parent["parent"] is not None
                or parent["outcomes"][last] not in RETRYABLE
                or len(parent["subset"]) != len(parent["terms"])
                or len(row["subset"]) >= len(parent["subset"])
                or (row["retry_position"] is not None and row["subset"] != [row["retry_position"]])
            ):
                raise ValueError("invalid retry parent")
            predecessors[stages[first]] = parent["attempts"][last]
        deferred = outcomes.get("fast") == "needs_solver"
        if outcomes.get("solver") == "needs_solver" or (first == "solver" and "fast" in stages):
            raise ValueError("invalid solver transition")
        if first == "fast" and "solver" in stages:
            if not deferred:
                raise ValueError("solver without deferral")
            predecessors[stages["solver"]] = stages["fast"]
        row["skipped"] = deferred and "solver" not in stages
        if row["skipped"] and not row["fast_only"]:
            raise ValueError("ordinary solver deferral lost")
        if (
            latest[row["cursor"]] is row
            and 1 < len(row["subset"]) == len(row["terms"])
            and outcomes[next(reversed(stages))] in RETRYABLE
        ):
            raise ValueError("missing subset retry")
    if any(finished[p] >= finished[i] for i, p in predecessors.items()):
        raise ValueError("out-of-order fit terminal")

    counts, order = fit_dispatches(dispatches, attempts, finished, predecessors, timeouts)
    groups = partition([(r["entry"], digest([r["structure"], r["terms"], r["subset"]])) for r in rows])
    for row, group in zip(rows, groups, strict=True):
        row["group"] = group
        row["dispatched"] = (
            None if counts is None else {stage: counts[i] for stage, i in row["attempts"].items()}
        )
    sequence = attempts if order is None else (d["job"] for d in order)
    assigned = dict.fromkeys(attempts[i]["id"] for i in sequence if jobs[i][0] == "solver")
    return dict(
        requests=rows,
        assignment_ids=list(assigned),
        dispatches=None if counts is None else sum(rows[i]["dispatched"]["solver"] for i in assigned),
        dispatch_order=order,
        skips=sum(r["skipped"] for r in rows),
    )


SQUARE = "(program (return (mul (param.get p0) (param.get p0))))"
OFFSET = "(program (return (add (mul (param.get p0) (param.get p0)) (int 1))))"


def fixture_handler(reader, stage, items, *, placement):
    """Synthetic cases only. Both placements share one bounded first pass."""
    import signal
    from math import isqrt
    from time import monotonic_ns, thread_time_ns

    from oeis_learn import _native
    from oeis_learn.workers import native_stage

    if stage not in FIT_STAGES:
        return native_stage(reader, stage, items)
    (job,) = items
    if stage == "solver" and job["prompt"]["entry"] == "A000004":
        # The worker has sent 'started'. Only the real solver watchdog can
        # end this attempt and return the untouched sibling to the queue.
        signal.raise_signal(signal.SIGSTOP)
    started = thread_time_ns()
    check = (stage == "fast" and placement == "early") or (stage == "solver" and placement == "inside")
    miss = 0
    if check:
        t = monotonic_ns()
        y = int(job["prompt"]["terms"][job["subset"][0]][1])
        if (
            job["structure"] == SQUARE
            and 0 <= y < 2**62
            and isqrt(y) ** 2 == y
            and all(job["prompt"]["terms"][i][1] == str(y) for i in job["subset"])
        ):
            binding = [str(isqrt(y))]
            return [
                dict(
                    outcome="fitted",
                    structure=SQUARE,
                    assignment=binding,
                    ground=_native.validate_assignment(SQUARE, binding),
                    first=True,
                    miss=0,
                    miss_cpu=0,
                    cpu=thread_time_ns() - started,
                    fallback=0,
                )
            ]
        miss = monotonic_ns() - t
    native = thread_time_ns()
    (value,) = native_stage(reader, stage, items)
    end = thread_time_ns()
    return [
        dict(
            value,
            first=False,
            miss=miss,
            miss_cpu=native - started if check else 0,
            cpu=end - started,
            fallback=end - native if stage == "solver" else 0,
        )
    ]


def route_fixture(placement):
    """Run the production capacity, retry, timeout and restore decisions on CPU."""
    from contextlib import closing
    from copy import deepcopy
    from functools import partial
    from pathlib import Path
    from resource import RUSAGE_CHILDREN, getrusage
    from tempfile import TemporaryDirectory
    from time import monotonic_ns, process_time_ns
    from unittest.mock import patch

    import torch

    from oeis_learn.run import Run
    from oeis_learn.workers import Workers

    from .trial_fixtures import fixture_catalog

    if placement not in ("early", "inside", "current"):
        raise ValueError("invalid placement")

    jobs, completed = [], []
    trace = FitTrace(jobs, completed)
    released, finished = [], {}
    replacements = []
    verified = set()

    def open_run():
        handler = partial(fixture_handler, placement=placement)
        with patch("oeis_learn.run.Workers", partial(Workers, handler=handler)):
            run = Run(
                catalog,
                root / "state",
                "cpu",
                seed=731,
                fast_workers=1,
                solver_workers=1,
                check_workers=1,
                solver_fit_seconds=2,
            )
        pool = run.workers
        trace.observe(pool)
        submit, accept, cancel = pool.submit, run.accept_results, pool.cancel

        def enqueue(stage, job):
            if stage in FIT_STAGES:
                released.append(monotonic_ns())
                trace.enqueue(stage, job)
                jobs.append((stage, deepcopy(job), run.submitted, 0))
            submit(stage, job)

        def settle(results):
            settled = []
            for stage, job, value, error in results:
                if stage in FIT_STAGES:
                    i = trace.finish(stage, job)
                    if error is None and value["outcome"] == "fitted":
                        case = dict(job, terms=job["prompt"]["terms"])
                        if verify(case, value["assignment"])["status"] != "verified":
                            raise ValueError("unsafe fixture solve")
                        verified.add(i)
                    completed.append((stage, job["cursor"], job["subset"], value, error))
                    settled.append(i)
            accept(results)
            finished.update(dict.fromkeys(settled, monotonic_ns()))

        def replace(index):
            slot = pool.slots[index]
            begin = monotonic_ns()
            results = cancel(index)
            if pool.slots[index].incarnation != slot.incarnation:
                replacements.append(monotonic_ns() - begin)
            return results

        pool.submit, pool.cancel, run.accept_results = enqueue, replace, settle
        return run

    def children_cpu():
        # Read after joining *all* workers, including the killed child. Handler
        # subsets below are diagnostic and never added to this process total.
        usage = getrusage(RUSAGE_CHILDREN)
        return round((usage.ru_utime + usage.ru_stime) * 1e9)

    with TemporaryDirectory() as directory, torch.random.fork_rng(devices=[]):
        root = Path(directory)
        catalog = fixture_catalog(root)(
            {
                f"A{i:06}": list(enumerate([a, b, 0, 0], -1))
                for i, (a, b) in enumerate([(81, 0), (26, 0), (10, 17), (50, 0), (82, 0)], 1)
            }
        )
        start, owner, children = monotonic_ns(), process_time_ns(), children_cpu()
        with closing(open_run()) as run:
            _pressure(run)
            pending = _interrupt(run)
            restart = monotonic_ns()
            run.save()
        with closing(open_run()) as reopened:
            restart = monotonic_ns() - restart
            if reopened.archive.generation != 1 or reopened.workers.pending() != pending:
                raise ValueError("lost interrupted solver assignment")
            reopened.drain(learn=False)
            remaining = reopened.workers.depth()
        elapsed = monotonic_ns() - start
        owner = process_time_ns() - owner
        children = children_cpu() - children

    pop = population(jobs, completed, trace.dispatches, revision=reopened.reader.revision)
    if remaining or pop["skips"] != reopened.solver_capacity_skips:
        raise ValueError("unreconciled routing fixture")
    costs = _routing_costs(pop, completed, released, finished)
    return dict(
        **costs,
        verified=len(verified),
        elapsed_ns=elapsed,
        owner_cpu_ns=owner,
        children_cpu_ns=children,
        cpu_ns=owner + children,
        replacements=len(replacements),
        recovery_ns=sum(replacements),
        restart=True,
        restart_ns=restart,
        failures=reopened.worker_failures,
        pending=remaining,
        deadline=reopened.workers.solver_fit_seconds,
        recoveries=reopened.solver_capacity_recoveries,
    )


def _fast_results(workers):
    results = []
    while workers.depth("fast"):
        results.extend(workers.poll(0.1))
    return results


def _pressure(run):
    """Control release times. The owner alone decides capacity and retries."""
    from time import sleep

    from oeis_learn.run import FIT_BACKLOG_LIMIT

    square, offset, conflict, *_ = run.page()
    for prompt, source, fast_only in (
        (offset, OFFSET, True),
        (square, SQUARE, True),
        (offset, OFFSET, False),
        (offset, OFFSET, True),
    ):
        run.submit(prompt, source, subset=[0], fast_only=fast_only)
    fast = _fast_results(run.workers)
    # Price the actual background jobs. Each is a single odd value which
    # cannot equal twice an integer, so no additional solver work is needed.
    even = "(program (return (mul (int 2) (param.get p0))))"
    for _ in range(3):
        run.propose(square, even, subset=[0])
    run.workers.dispatch(fast_only=True)
    for _ in range(FIT_BACKLOG_LIMIT - 3):
        run.propose(square, even, subset=[0])
    for answer in fast[:3]:
        run.accept_results([answer])
    # Collect just the dispatched three. The two occupied solver places and
    # 93 queued fast jobs put the final unreserved deferral one below the gate.
    while any(s.active for s in run.workers.slots if s.lane == "fast"):
        if not run.collect_results():
            sleep(0.001)
    run.accept_results(fast[3:])
    run.drain(learn=False)
    run.propose(square, SQUARE, subset=[0])
    run.propose(conflict, OFFSET)  # either one-term retry has a valid solution
    run.drain(learn=False)


def _interrupt(run):
    """Timeout a started fit and checkpoint its redispatched batch sibling."""
    import os
    import signal

    pool = run.workers
    for entry in ("A000004", "A000005"):
        run.propose(json.loads(run.reader.prompt(entry)), OFFSET, subset=[0])
    run.accept_results(_fast_results(pool))
    while not run.timeout_receipts and pool.depth("solver"):
        run.poll_results(0.1)
    if len(run.timeout_receipts) != 1 or pool.depth("solver") != 1:
        raise ValueError("missing started-fit timeout or requeue")
    slot = next(s for s in pool.slots if s.lane == "solver")
    # Interrupt after assignment, before the new started-fit deadline begins.
    os.kill(slot.process.pid, signal.SIGSTOP)
    os.waitpid(slot.process.pid, os.WUNTRACED)
    pool.dispatch()
    if len(slot.active) != 1:
        raise ValueError("replacement did not receive the sibling")
    return pool.pending()


def _routing_costs(pop, completed, released, finished):
    elapsed = []
    stages = defaultdict(list)
    terminal = Counter()
    assignments = {}
    for row in pop["requests"]:
        attempts = row["attempts"]
        for stage, i in attempts.items():
            stages[stage].append(finished[i] - released[i])
            assignments[i] = dict(stage=stage, id=row["id"], cursor=row["cursor"])
        last = next(reversed(attempts))
        elapsed.append(finished[attempts[last]] - released[next(iter(attempts.values()))])
        terminal["skipped" if row["skipped"] else row["outcomes"][last]] += 1
    answers = [v for _, _, _, v, e in completed if e is None]
    errors = [e for *_, e in completed if e is not None]
    if len(errors) != 1 or errors[0]["cause"] != "solver_wall_timeout":
        raise ValueError("unexpected fixture failure")
    return dict(
        requests=len(elapsed),
        assignments=len(pop["assignment_ids"]),
        dispatches=pop["dispatches"],
        events=[dict(d, **assignments[d["job"]]) for d in pop["dispatch_order"]],
        calls=None,
        noncalls=sum(v["first"] for v in answers),
        tail=distribution(elapsed),
        stages={k: distribution(v) for k, v in stages.items()},
        terminal=dict(terminal),
        skips=pop["skips"],
        retries=sum(r["parent"] is not None for r in pop["requests"]),
        handler_cpu_ns=sum(v["cpu"] for v in answers),
        fallback_cpu_ns=sum(v["fallback"] for v in answers),
        misses=sum(v["miss"] > 0 for v in answers),
        miss_ns=sum(v["miss"] for v in answers),
        miss_cpu_ns=sum(v["miss_cpu"] for v in answers),
        timeouts=terminal["timeout"],
        timeout=errors[0],
    )
