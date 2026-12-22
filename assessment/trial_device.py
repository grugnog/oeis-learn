"""Private device/worker replay run inside one pinned wheel image per arm."""

import json
import os
import random
import subprocess
import sys
import time
from collections import Counter, defaultdict
from contextlib import closing
from copy import deepcopy
from multiprocessing import get_context
from pathlib import Path
from unittest.mock import patch

import torch

from oeis_learn.learning import Learner, compact_weights_digest
from oeis_learn.timing import CoordinatorTiming
from oeis_learn.workers import Workers
from scripts.profile_report import clocks, distribution

from .replay_sampler import optimizer_digest, read_model, sample_case
from .sampler_files import write_json
from .sampler_validation import fixed_layout
from .trial_checks import audit_check, footprint, update_evidence
from .trial_metrics import FRAMES, PANELS
from .trial_records import digest
from .trial_replay import attempt_id, capture, opening
from .trial_workstation import ROUTES, milestone, schedule


def decode(d):
    return bytes.fromhex(d["__trial_bytes__"]) if set(d) == {"__trial_bytes__"} else d


class Work:
    """Restore a fixed model with fresh optimizer and the same 32 verified examples."""

    def __init__(self, state, cases, device, *, verified=None):
        stream = json.loads(cases.read_bytes(), object_hook=decode)
        proof = opening(state) if verified is None else verified
        if stream["opening"] != digest(proof) or stream["revision"] != proof["catalog"]:
            raise ValueError("captured jobs differ from sealed publication")
        self.examples = stream["examples"]
        self.revision = stream["revision"]
        jobs = stream["jobs"]
        n, cut, m = stream["order"]
        self.jobs = jobs[:n] + jobs[cut : cut + m] + jobs[n:cut] + jobs[cut + m :]
        self.device = device
        self.learner = Learner(device)
        self.learner.load_compact(read_model(state, immutable=True))
        if (
            self.learner.writer.version != proof["version"]
            or self.learner.writer.backend != "reference"
            or compact_weights_digest(self.learner.capture()) != proof["weights"]
            or any(p.device.type != device.type for p in self.learner.parameters)
        ):
            raise ValueError("wrong model or device")
        self.initial = deepcopy(self.learner.capture())
        self.prompts = stream["prompts"]
        self.draws = {}
        for name, idx in (("full", 0), ("sparse", 5)):
            budgets = fixed_layout()[idx][2]
            self.draws[name] = dict(budgets=budgets, seed=95000 + idx)
        self.sync = torch.cuda.synchronize if device.type == "cuda" else lambda: None
        self.reset()

    def sample_examples(self, rng, size):
        start = self.pos
        self.pos = (start + size) % 32
        return self.examples[start : start + size]

    def reset(self):
        self.learner.restore(deepcopy(self.initial))
        self.rng = random.Random(731)
        self.pos = 0
        torch.manual_seed(731)
        self.sync()

    def step(self, panel):
        if panel in self.draws:
            draw = self.draws[panel]
            memory, padding = self.learner.encode(self.prompts[: len(draw["budgets"])])
            out = sample_case(
                self.learner.writer, dict(draw, memory=memory, padding=padding), "reference"
            )
            if out["fallback"]:
                raise ValueError("unplanned writer fallback")
            return out["tokens"], out["programs"]
        if panel == "inputs":
            with torch.no_grad():
                return len(self.prompts), self.learner.encoder(self.learner.inputs(self.prompts))
        return self.learner.update(self, self.rng, (8, 8, 8, 8)), None


def block(work, panel, repeat):
    work.sync()
    start = time.monotonic_ns()
    outputs = [work.step(panel) for _ in range(repeat)]
    issue = time.monotonic_ns() - start
    work.sync()
    elapsed = time.monotonic_ns() - start
    return elapsed, issue, sum(n for n, _ in outputs)


def load_process(pipe):
    # Same two working sets and work units as profile_roofline.pressure_trial.
    torch.set_num_threads(1)
    a = torch.full((128, 128), 0.1)
    b = torch.empty_like(a)
    x = torch.ones(64 * 1024**2, dtype=torch.uint8)
    y = torch.empty_like(x)
    while load := pipe.recv():
        n = 0
        start = time.monotonic()
        while True:
            if load == "compute":
                torch.mm(a, a, out=b)
                n += 2 * 128**3
            else:
                y.copy_(x)
                n += 2 * x.numel()
            if n == (2 * 128**3 if load == "compute" else 2 * x.numel()):
                pipe.send(True)
            if pipe.poll():
                pipe.recv()
                pipe.send(n / (time.monotonic() - start))
                break


def pressure(work, device_path):
    ctx = get_context("spawn")
    parent, child = ctx.Pipe()
    worker = ctx.Process(target=load_process, args=(child,), daemon=True)
    worker.start()
    child.close()
    start = time.monotonic_ns()
    rows = []
    try:
        for panel in PANELS:
            milestone(f"pressure | {panel} | {len(rows)}/24 brackets complete")
            work.reset()
            block(work, panel, 2)
            for i in range(3):
                for order in (0, 1):
                    row = dict(panel=panel, i=i, order=order, idle=[], clocks=[], issue=[])
                    rates = {}
                    units = []
                    loads = ["compute", "copy"]
                    if order:
                        loads.reverse()
                    for load in ["idle", *loads, "idle"]:
                        work.reset()
                        if load != "idle":
                            parent.send(load)
                            parent.recv()
                        ns, issue, n = block(
                            work, panel, {"full": 4, "sparse": 8, "inputs": 64, "update": 4}[panel]
                        )
                        units.append(n)
                        if load == "idle":
                            row["idle"].append(ns)
                        else:
                            parent.send("stop")
                            rates[load] = parent.recv()
                            row[load] = ns
                        row["issue"].append(issue)
                        row["clocks"].append(clocks(device_path))
                    if len(set(units)) != 1:
                        raise ValueError("unequal device work")
                    rows.append(dict(row, units=units[0], pressure=[rates["compute"], rates["copy"]]))
        parent.send(None)
        worker.join()
    finally:
        if worker.is_alive():
            worker.terminate()
        worker.join()
        parent.close()
    return dict(ns=time.monotonic_ns() - start, work=len(rows), signature=digest(rows), brackets=rows)


def summary_ns(values):
    d = distribution(values)
    return [d[x] for x in ("n", "p50", "p95", "p99", "max")] if d else [0] * 5


def audit_batches(jobs, limit, width, *, pool=None, observer=None):
    """Refill the cross queue on completions, release directs in distinct bursts."""
    from collections import deque

    from oeis_learn import DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY

    cap = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]
    cross, direct = deque(), deque()
    queues = {"cross_admit": cross, "admit": direct}
    for stage, job, *_ in jobs:
        if stage in queues and len(queues[stage]) < limit:
            queues[stage].append(job)
    while cross or direct:
        batch = []
        reserved = set(pool.reserved_recipients) if pool else set()
        general = pool.depth("cross_admit") - len(reserved) if pool else 0
        while cross and general + len(reserved) < width:
            job = cross[0]
            if job.get("reserved"):
                entry = job["prompt"]["entry"]
                if entry in reserved or len(reserved) >= cap:
                    break
                reserved.add(entry)
            elif general >= OPTIONAL_AUDIT_CAPACITY - cap:
                break
            else:
                general += 1
            batch.append(("cross_admit", cross.popleft()))
        waiting = bool(direct and pool and pool.depth("admit"))
        if not waiting:
            batch.extend(("admit", direct.popleft()) for _ in range(min(len(direct), width)))
        if observer:
            observer.release(batch, len(reserved), general, waiting, width > 1 and bool(cross))
        yield batch


def audit_trial(pool, jobs, limit, width, *, on_collected=None):
    """Untimed by the mixed arm. Observe both routes through owner collection."""
    from .trial_overlap import AuditOverlap

    samples = defaultdict(list)
    receipts, results, failures = [], [], Counter()

    def publish(stage, job, evidence):
        receipts.append((stage, job["_trial"], job, evidence))

    pool.publish_audit = publish
    before = pool.flow.copy()
    pool.on_verified = lambda e, **kw: receipts.append((e, kw))
    pool.on_failures = failures.update
    probe = pool.timing.handoffs
    original, reply, dispatched = probe.observe, probe.reply, probe.dispatched
    live = {s.process.pid for s in pool.slots}
    overlap = AuditOverlap(width, pool.ordinary_since_optional)
    errors = 0
    arrivals = {}

    def observe(stage, key, value):
        if key in ("native_ns", "ready_refill_ns"):
            samples[stage + "." + key].append(value)
        original(stage, key, value)

    def record(slot, event, data, stamp):
        if event in ("started", "done"):
            key = slot.active[0]["_trial"]
            if event == "started":
                samples[slot.stage + ".wait_ns"].append(stamp - arrivals[key])
                overlap.start(key, stamp, arrivals[key])
            else:
                overlap.finish(key, stamp)
        reply(slot, event, data, stamp)

    def assign(slot, batch):
        dispatched(slot, batch)
        overlap.assign(slot.stage, batch)

    def collect():
        nonlocal errors
        while not (finished := pool.poll(0.05)):
            if not pool.depth():
                raise ValueError("missing admission completion")
        for stage, job, result, error in finished:
            key = job["_trial"]
            samples[stage + ".arrival_ns"].append(time.monotonic_ns() - arrivals.pop(key))
            results.append((key, stage, bool(error)))
            errors += int(error is not None)

    with (
        patch.object(probe, "observe", observe),
        patch.object(probe, "reply", record),
        patch.object(probe, "dispatched", assign),
    ):
        for batch in audit_batches(jobs, limit, width, pool=pool, observer=overlap):
            for stage, job in batch:
                arrivals[job["_trial"]] = time.monotonic_ns()
                pool.submit(stage, job)
            collect()
            # Keep singleton controls isolated. Bursts refill as soon as a seat opens.
            while width == 1 and arrivals:
                collect()
        while arrivals:
            collect()
        # Poll can return before the owner timestamps the last reply.
        # End the diagnostic interval here, before independent verification.
        if on_collected is not None:
            on_collected()
    if pool.depth() or live != {s.process.pid for s in pool.slots}:
        raise ValueError("incomplete admission replay or worker replacement")
    checks, oracle = [], [0] * 3
    from oeis_learn import _native

    reader = _native.CatalogReader(pool.catalog)
    for receipt in receipts:
        check, cost = audit_check(reader, *receipt)
        checks.append(check)
        oracle = [a + b for a, b in zip(oracle, cost)]
    if len(checks) + errors != len(results):
        raise ValueError("missing admission receipt")
    checks.sort()
    flow = pool.flow - before
    return dict(
        checks=checks,
        overlap=overlap.evidence(),
        oracle_ns=oracle,
        costs={
            k: v
            for k, v in flow.items()
            if k.startswith(("cache.", "admit.", "cross_admit."))
            and k.endswith(("_ns", "_bytes", ".evictions"))
        },
        errors=errors,
        signature=digest([sorted(results), [r[:2] + r[3:] for r in checks], dict(failures)]),
        samples={k: summary_ns(v) for k, v in samples.items()},
        service_ns={k: sum(samples[k + ".native_ns"]) for k in ("admit", "cross_admit")},
    )


def blocked(pool, stage, job):
    # Replaying an ordered list compresses time between successive releases.
    # Do not overlap reservations that had already cleared in the capture.
    if stage != "cross_admit":
        return False
    from oeis_learn import DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY

    cap = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]
    busy = pool.reserved_recipients
    if job.get("reserved"):
        return len(busy) >= cap or job["prompt"]["entry"] in busy
    return pool.depth(stage) - len(busy) >= OPTIONAL_AUDIT_CAPACITY - cap


def release_wave(pool, items, base, solvers, submit, collect, deferrals):
    """Freeze Z3 session histories without waiting for the fast and audit lanes.

    Release each solver chunk into empty seats. Otherwise identical calls can
    pick different valid bindings after a different sequence of earlier calls.
    The real scheduler still chooses assignments. Keep its eight-job limit.
    """
    from itertools import batched, groupby

    lanes = ("solver", "stateful")
    rows = [(stage, dict(job, _trial=base + i)) for i, (stage, job, *_) in enumerate(items)]
    for stage, group in groupby((row for row in rows if row[0] in lanes), key=lambda r: r[0]):
        for batch in batched(group, 8 * solvers):
            while pool.depth(*lanes):
                deferrals[stage] += 1
                collect()
            for _, job in batch:
                submit(stage, job)
            pool.dispatch()
    for stage, job in rows:
        if stage not in lanes:
            while blocked(pool, stage, job):
                deferrals[stage] += 1
                collect()
            submit(stage, job)


def frame_delta(before, after):
    return {k: sum(after[f"{s}.{k}"] - before[f"{s}.{k}"] for s in ROUTES) for k in FRAMES}


def relay_clocks(pool):
    """Only the relay threads or the native supervisor, never model or child CPU."""
    tasks = Path("/proc/self/task")
    try:
        if hasattr(pool, "io"):
            tids = [
                p.name for p in tasks.iterdir() if (p / "comm").read_text().strip() == "oeis-worker-io"
            ]
            if len(tids) != 1:
                return None
        else:
            tids = [str(s.transport.native_id) for s in pool.slots]
        return {t: int((tasks / t / "schedstat").read_text().split()[0]) for t in tids}
    except (OSError, ValueError, IndexError):
        return None


def one_pass(pool, work, waves, split):
    def incarnations():
        live = [s for s in pool.slots if s.process.is_alive()]
        if [sum(s.lane == k for s in live) for k in ("fast", "solver", "check")] != split:
            raise ValueError("worker allocation did not settle")
        return {s.process.pid for s in live}

    first = incarnations()
    incidents = set()
    latency = defaultdict(list)
    completed = []
    receipts = []
    failures = Counter()

    def publish(stage, job, evidence):
        receipts.append((stage, job["_trial"], job, evidence))

    pool.publish_audit = publish
    pool.on_verified = lambda *args, **kw: None
    pool.on_failures = failures.update
    submitted = errors = tokens = 0
    trajectories = []
    deferrals = Counter()
    resources = []

    def sample():
        if pool.timing and pool.timing.handoffs:
            resources.append(footprint(pool, work.device))

    arrived = {}

    def collect():
        nonlocal errors
        for stage, job, result, error in pool.poll(0.05):
            key = job["_trial"]
            latency[stage].append(time.monotonic_ns() - arrived.pop(key))
            completed.append((key, result, bool(error)))
            errors += int(error is not None)

    work.reset()
    sample()
    # Two sets of thread counters per pass. Poll CPU inside release_wave
    # already belongs to the release interval and must not be counted twice.
    opening_clocks = relay_clocks(pool)
    owner_ns = 0
    cpu = time.process_time_ns()
    start = time.monotonic_ns()
    for i, n in enumerate(waves):
        t = time.monotonic_ns()
        target = submitted + n

        def submit(stage, job):
            key = job["_trial"]
            arrived[key] = time.monotonic_ns()
            if pool.timing and pool.timing.handoffs:
                job["_arrived"] = arrived[key]
            pool.submit(stage, job)

        items = work.jobs[submitted:target]
        began = time.thread_time_ns()
        release_wave(pool, items, submitted, split[1], submit, collect, deferrals)
        submitted += len(items)
        if submitted != target:
            raise ValueError("too few captured jobs")
        pool.dispatch()
        peak = pool.depth()
        owner_ns += time.thread_time_ns() - began
        units, programs = work.step("sparse" if i % 2 else "full")
        tokens += units
        completed.append((-i - 1, programs, None))
        work.step("update")
        began = time.thread_time_ns()
        # Keep live cross traffic across direct bursts. Bound the carried
        # backlog and drain only the final wave.
        carry = 0 if i == len(waves) - 1 else max(waves)
        while len(arrived) > carry:
            collect()
        owner_ns += time.thread_time_ns() - began
        work.sync()
        sample()
        trajectories.append(
            [
                n,
                time.monotonic_ns() - t,
                pool.depth(),
                units,
                peak,
                [pool.depth(stage) for stage in ROUTES],
            ]
        )
        incidents.update(incarnations() - first)
    elapsed = time.monotonic_ns() - start
    process = time.process_time_ns() - cpu
    closing_clocks = relay_clocks(pool)
    relay_ns = None
    if opening_clocks and closing_clocks and opening_clocks.keys() == closing_clocks.keys():
        delta = sum(closing_clocks.values()) - sum(opening_clocks.values())
        if delta > 0:
            relay_ns = delta
    routes = {}
    for k in ROUTES:
        routes[k] = summary_ns(latency[k])
    checks = []
    if pool.timing and pool.timing.handoffs:
        from oeis_learn import _native

        reader = _native.CatalogReader(pool.catalog)
        checks = sorted(audit_check(reader, *receipt)[0] for receipt in receipts)

    def semantic(item):
        stage, key, job, e = item
        line = e["rewrite"]
        return digest(
            [
                attempt_id(key, stage, job),
                e["qualification"],
                e["structure"],
                e["assignment"],
                line["disposition"],
                line.get("comparison"),
            ]
        )

    signature = digest(
        [
            sorted(completed),
            sorted(semantic(item) for item in receipts),
            dict(failures),
            compact_weights_digest(work.learner.capture()),
            optimizer_digest(work),
            work.learner.writer.version,
        ]
    )
    m = dict(
        split=split,
        replacements=len(incidents),
        cpu_ns=process,
        coordination=dict(owner_ns=owner_ns, relay_ns=relay_ns),
        errors=errors,
        pending=pool.depth(),
        routes=routes,
        waves=trajectories,
        deferrals={s: deferrals[s] for s in ROUTES},
        resources=resources,
        checks=checks,
        tokens=tokens,
        updates=len(waves),
    )
    return dict(ns=elapsed, work=submitted, signature=signature, metrics=m)


def mixed(catalog, state, device, cases, build, plan, *, verified=None, private=None):
    from oeis_learn.matching import prepare_index

    cls = Workers
    if build in ("B", "KB", "inputs", "allocationKB"):
        from oeis_learn.native_workers import NativeWorkers

        cls = NativeWorkers
    split = plan["alternate" if build.startswith("allocation") else "split"]
    milestone("replay | loading fixed work, weights and visible index")
    work = Work(state, cases, device, verified=verified)
    idx, _ = prepare_index(str(catalog), state, work.revision, lambda: False)
    for panel in PANELS:
        work.step(panel)
    milestone("replay | measuring inputs and optimizer components")
    # Components are synchronized separately and never added to mixed work.
    components = {}
    for panel, repeat in (("inputs", 16), ("update", 4)):
        work.reset()
        components[panel] = list(block(work, panel, repeat))
    # Hold all timing modes to the opening cache bytes, including WAL state.
    original = state / "history"
    files = list(original.glob("tested-v2.sqlite*"))
    controls = {}
    for load in ("off", "diagnostic", *plan["audit_loads"]):
        milestone(f"preparing {load} cache")
        directory = state / load
        directory.mkdir()
        if files:
            subprocess.run(
                ["cp", "--reflink=auto", "--sparse=always", "--", *files, directory], check=True
            )
        controls[load] = directory
    samples = defaultdict(list)

    def measure(mode, directory, waves, load=None):
        label = (
            f"{load} admissions" if load else {True: "handoff", False: "off", "summary": "summary"}[mode]
        )
        milestone(f"{label} | warming {sum(split)} workers with {plan['warm_jobs']} jobs")
        # These flags are sampled when children start, including during warm-up.
        os.environ["OEIS_PHASE_TIMING"] = {True: "1", False: "", "summary": "summary"}[mode]
        os.environ["OEIS_HANDOFF_METRICS"] = "1" if mode is True else "0"
        timing = CoordinatorTiming(mode)
        work.learner.timing = work.learner.writer.timing = work.learner.encoder.timing = timing
        with closing(
            cls(
                str(catalog),
                fast_workers=split[0],
                solver_workers=split[1],
                check_workers=split[2],
                index_path=idx,
                solver_fit_seconds=plan["limit"],
                timing=timing,
            )
        ) as pool:
            if pool.solver_fit_seconds != plan["limit"]:
                raise ValueError("unexpected worker solver limit")
            pool.tested_path = str(directory / "tested-v2.sqlite")
            # Start interpreters before measuring any worker.
            pool.on_verified = lambda *a, **k: None

            def warm():
                if any(error is not None for _, _, _, error in pool.poll(0.05)):
                    raise ValueError("failed warm-up job")

            end = sum(waves)
            warm_end = end + plan["warm_jobs"]
            release_wave(pool, work.jobs[end:warm_end], end, split[1], pool.submit, warm, Counter())
            while pool.depth():
                warm()
            pool.flow.clear()
            if load:
                milestone(f"{label} | up to {plan['audit_count']} jobs per route")
                jobs = (
                    (stage, dict(job, _trial=key))
                    for key, (stage, job, *_) in enumerate(work.jobs[warm_end:], warm_end)
                )
                return audit_trial(pool, jobs, plan["audit_count"], plan["audit_loads"][load])
            if mode is True:
                # Cross-version diagnostics must distinguish retries even on
                # the older reference whose queue stamp uses cursor only.
                probe = timing.handoffs
                warm_counts = probe.counts.copy()
                original = probe.reply
                from oeis_learn import _native

                legacy = _native.build_revision() == plan["builds"]["R"]
                if legacy:
                    # R predates handle-based handoffs. Adapt only its
                    # diagnostic queue stamps, never the submitted jobs.
                    arrival, dispatched = probe.arrival, probe.dispatched
                    probe.arrival = lambda stage, job: arrival(stage, dict(job, cursor=id(job)))
                    probe.dispatched = lambda slot, batch: dispatched(
                        slot, [dict(j, cursor=id(j)) for j in batch]
                    )

                def timed(slot, event, data, stamp):
                    if event == "started":
                        samples[slot.stage + ".wait_ns"].append(stamp - slot.active[0]["_arrived"])
                    original(
                        slot, event, id(slot.active[0]) if event == "started" and legacy else data, stamp
                    )

                probe.reply = timed
            if mode is True:
                probe = timing.handoffs
                observe = probe.observe

                def record(stage, metric, ns):
                    if metric in ("ready_refill_ns", "native_ns", "queue_ns"):
                        samples[stage + "." + metric].append(ns)
                    observe(stage, metric, ns)

                probe.observe = record
            milestone(f"{label} | running {sum(waves)} jobs in {len(waves)} waves")
            result = one_pass(pool, work, waves, split)
            milestone(f"{label} | completed {result['work']} jobs in {result['ns'] / 1e9:.2f}s")
            hooks = (
                all(
                    pool.flow[k + ".entered"] == pool.flow[k + ".exited"] == v[0]
                    for k, v in result["metrics"]["routes"].items()
                )
                if mode
                else not pool.flow
            )
            if mode is True:
                probe.observe = observe
                observed = probe.counts
                frames = FRAMES
                result["frames"] = frame_delta(warm_counts, observed)
                hooks &= (
                    all(result["frames"][k] > 0 for k in frames[:-1])
                    and observed["invalid_intervals"] == warm_counts["invalid_intervals"]
                )
                result["payload"] = timing.counters["input_bytes"]
            return result, hooks

    with patch.dict(os.environ):
        summary, on = measure("summary", original, plan["waves"])
        off, disabled = measure(False, controls["off"], plan["waves"])
        detail, observed = measure(True, controls["diagnostic"], plan["waves"])
        audits = {
            load: measure(True, controls[load], plan["waves"], load) for load in plan["audit_loads"]
        }
    milestone("checking replay parity and next update")
    detail_match = detail["signature"] == summary["signature"]
    observed &= detail_match and bool(samples)
    summary["metrics"]["handoffs"] = {}
    for key, values in samples.items():
        summary["metrics"]["handoffs"][key] = summary_ns(values)
    summary["metrics"].update(
        components=components,
        audits=audits,
        checks=detail["metrics"]["checks"],
        frames=detail["frames"],
        parity=update_evidence(work.initial, device, prompts=work.prompts, private=private),
        resources=dict(
            samples=detail["metrics"]["resources"],
            input_bytes=detail["payload"],
            synchronization_ns={k: v[0] - v[1] for k, v in components.items()},
            traffic=None,
            tpu=None,
        ),
        passes={
            name: dict(
                work=r["work"], **{k: r["metrics"][k] for k in ("errors", "pending", "replacements")}
            )
            for name, r in (("off", off), ("diagnostic", detail))
        },
        off_ns=off["ns"],
        off_work=off["work"],
        off_match=summary["signature"] == off["signature"],
        hooks=on and disabled and observed,
    )
    return summary


def collect(name, build, render, plan, verified):
    state, catalog, out = map(Path, ("/clone", "/catalog", "/result"))
    cases = Path("/inputs/cases.json")
    device = torch.device("cuda")
    if name == "capture":
        row = capture(catalog, state, "hip", out / "cases.json", plan, verified=verified)
    elif name == "pressure":
        row = pressure(
            Work(state, cases, device, verified=verified), Path("/sys/class/drm") / render / "device"
        )
    else:
        row = mixed(catalog, state, device, cases, build, plan, verified=verified, private=out)
    return row


def main():
    from oeis_learn import _native

    from .sampler_files import file_digest
    from .trial_builds import verify_installed

    milestone("checking installed image, device and sealed inputs")
    name, build, render = sys.argv[1:]
    plan = schedule("screen")
    arm = {"allocation": "R", "allocationKB": "KB"}.get(build, build)
    if (
        _native.build_revision() != plan["builds"][arm]
        or not torch.version.hip
        or not torch.cuda.is_available()
        or torch.cuda.device_count() != 1
    ):
        raise ValueError("wrong installed runtime or HIP device")
    proof = json.loads(Path("/opening.json").read_bytes())
    verify_installed(proof["record"], plan, arm)
    milestone("verifying private generation and cases")
    verified = opening(Path("/clone"))
    actual = digest(verified)
    if (
        proof["controller"] != plan["reader"]
        or actual != proof["opening"]
        or (name != "capture" and file_digest(Path("/inputs/cases.json")) != proof["cases"])
    ):
        raise ValueError("unsealed guest inputs")
    row = collect(name, build, render, plan, verified)
    row["identity"] = dict(
        opening=actual,
        history=proof["history"],
        runtime=_native.build_revision(),
        build=digest(proof["record"]),
        device="hip",
        index=torch.cuda.current_device(),
    )
    milestone("writing measurement")
    write_json(Path("/result/measurement.json"), row)


if __name__ == "__main__":
    main()
