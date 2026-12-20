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
from .trial_metrics import PANELS
from .trial_records import digest
from .trial_replay import capture
from .trial_workstation import ROUTES, schedule


def decode(d):
    return bytes.fromhex(d["__trial_bytes__"]) if set(d) == {"__trial_bytes__"} else d


class Work:
    """Restore a fixed model with fresh optimizer and the same 32 verified examples."""

    def __init__(self, state, cases, device):
        stream = json.loads(cases.read_bytes(), object_hook=decode)
        self.examples = stream["examples"]
        self.revision = stream["revision"]
        self.jobs = stream["jobs"]
        self.device = device
        self.learner = Learner(device)
        self.learner.load_compact(read_model(state, immutable=True))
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
            memory, padding = self.learner.encode(self.prompts[:len(draw["budgets"])])
            out = sample_case(self.learner.writer, dict(draw, memory=memory, padding=padding), "reference")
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
        worker.join(10)
    finally:
        if worker.is_alive():
            worker.terminate()
        worker.join()
        parent.close()
    return dict(ns=time.monotonic_ns() - start, work=len(rows), signature=digest(rows), brackets=rows)


def summary_ns(values):
    d = distribution(values)
    return [d[x] for x in ("n", "p50", "p95", "p99", "max")] if d else [0] * 5


def audit_batches(jobs, limit, width):
    """Two ordered queues from the unused suffix, independent of whether the attempt won."""
    from collections import deque

    from oeis_learn import DISCOVERY_ALLOCATIONS, OPTIONAL_AUDIT_CAPACITY

    cap = DISCOVERY_ALLOCATIONS["reserved_recipient_slots"]
    queues = {"cross_admit": deque(), "admit": deque()}
    for stage, job, *_ in jobs:
        if stage in queues and len(queues[stage]) < limit:
            queues[stage].append(job)
    while any(queues.values()):
        batch = []
        reserved = set()
        general = 0
        for stage, queue in queues.items():
            for _ in range(min(len(queue), width)):
                job = queue[0]
                if job.get("reserved"):
                    entry = job["prompt"]["entry"]
                    if entry in reserved or len(reserved) == cap:
                        break
                    reserved.add(entry)
                elif stage == "cross_admit":
                    if general == OPTIONAL_AUDIT_CAPACITY - cap:
                        break
                    general += 1
                batch.append((stage, queue.popleft()))
        yield batch


def audit_trial(pool, jobs, limit, width):
    """Untimed by the mixed arm. Observe both routes through owner collection."""
    samples = defaultdict(list)
    receipts, results, failures = [], [], Counter()
    pool.on_verified = lambda e, **kw: receipts.append((e, kw))
    pool.on_failures = failures.update
    probe = pool.timing.handoffs
    original, reply = probe.observe, probe.reply
    live = {s.process.pid for s in pool.slots}
    next_id = errors = 0
    arrivals = {}

    def observe(stage, key, value):
        if key in ("native_ns", "ready_refill_ns"):
            samples[stage + "." + key].append(value)
        original(stage, key, value)

    def record(slot, event, data, stamp):
        if event == "started":
            key = slot.active[0]["_trial"]
            samples[slot.stage + ".wait_ns"].append(stamp - arrivals[key])
        reply(slot, event, data, stamp)

    with patch.object(probe, "observe", observe), patch.object(probe, "reply", record):
        for batch in audit_batches(jobs, limit, width):
            for stage, job in batch:
                arrivals[next_id] = time.monotonic_ns()
                pool.submit(stage, dict(job, _trial=next_id))
                next_id += 1
            while arrivals:
                for stage, job, result, error in pool.poll(0.05):
                    key = job["_trial"]
                    samples[stage + ".arrival_ns"].append(time.monotonic_ns() - arrivals.pop(key))
                    results.append((key, stage, bool(error)))
                    errors += int(error is not None)
    if pool.depth() or live != {s.process.pid for s in pool.slots}:
        raise ValueError("incomplete admission replay or worker replacement")
    return dict(
        errors=errors,
        signature=digest([sorted(results), sorted(digest(v) for v in receipts), dict(failures)]),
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
    pool.on_verified = lambda e, **kw: receipts.append((e, kw))
    pool.on_failures = failures.update
    submitted = errors = tokens = 0
    trajectories = []
    arrived = {}

    def collect():
        nonlocal errors
        for stage, job, result, error in pool.poll(0.05):
            key = job["_trial"]
            latency[stage].append(time.monotonic_ns() - arrived.pop(key))
            completed.append((key, result, bool(error)))
            errors += int(error is not None)

    work.reset()
    cpu = time.process_time_ns()
    start = time.monotonic_ns()
    for i, n in enumerate(waves):
        t = time.monotonic_ns()
        target = submitted + n
        for stage, job, *_ in work.jobs[submitted:target]:
            while blocked(pool, stage, job):
                collect()
            job = job.copy()
            # An attempt key is distinct even for a repeated cursor and subset.
            job["_trial"] = submitted
            arrived[submitted] = time.monotonic_ns()
            pool.submit(stage, job)
            submitted += 1
        if submitted != target:
            raise ValueError("too few captured jobs")
        pool.dispatch()
        units, programs = work.step("sparse" if i % 2 else "full")
        tokens += units
        completed.append((-i - 1, programs, None))
        work.step("update")
        while arrived:
            collect()
        work.sync()
        trajectories.append([n, time.monotonic_ns() - t, pool.depth(), units])
        incidents.update(incarnations() - first)
    elapsed = time.monotonic_ns() - start
    process = time.process_time_ns() - cpu
    routes = {}
    for k in ROUTES:
        routes[k] = summary_ns(latency[k])
    signature = digest(
        [
            sorted(completed),
            sorted(digest(v) for v in receipts),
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
        errors=errors,
        pending=pool.depth(),
        routes=routes,
        waves=trajectories,
        tokens=tokens,
        updates=len(waves),
    )
    return dict(ns=elapsed, work=submitted, signature=signature, metrics=m)


def mixed(catalog, state, device, cases, build, plan):
    from oeis_learn.matching import prepare_index

    cls = Workers
    if build in ("B", "KB", "inputs", "allocationKB"):
        from oeis_learn.native_workers import NativeWorkers

        cls = NativeWorkers
    split = plan["alternate" if build.startswith("allocation") else "split"]
    work = Work(state, cases, device)
    idx, _ = prepare_index(str(catalog), state, work.revision, lambda: False)
    for panel in PANELS:
        work.step(panel)
    # Components are synchronized separately and never added to mixed work.
    components = {}
    for panel, repeat in (("inputs", 16), ("update", 4)):
        work.reset()
        components[panel] = list(block(work, panel, repeat))
    # Hold all timing modes to the opening cache bytes, including WAL state.
    spare = state / "off"
    spare.mkdir()
    diagnostic = state / "diagnostic"
    diagnostic.mkdir()
    original = state / "history"
    files = list(original.glob("tested-v2.sqlite*"))
    if files:
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", *files, spare], check=True)
        subprocess.run(["cp", "--reflink=auto", "--sparse=always", "--", *files, diagnostic], check=True)

    samples = defaultdict(list)

    def measure(mode, directory, waves):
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
            pool.tested_path = str(directory / "tested-v2.sqlite")
            # Start interpreters before measuring any worker.
            pool.on_verified = lambda *a, **k: None

            def warm():
                if any(error is not None for _, _, _, error in pool.poll(0.05)):
                    raise ValueError("failed warm-up job")

            for stage, job, *_ in work.jobs[:64]:
                while blocked(pool, stage, job):
                    warm()
                pool.submit(stage, job.copy())
            while pool.depth():
                warm()
            pool.flow.clear()
            if mode is True:
                probe = timing.handoffs
                observe = probe.observe

                def record(stage, metric, ns):
                    if metric in ("wait_ns", "ready_refill_ns", "native_ns", "queue_ns"):
                        samples[stage + "." + metric].append(ns)
                    observe(stage, metric, ns)

                probe.observe = record
            result = one_pass(pool, work, waves, split)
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
                suffix = work.jobs[sum(waves) :]
                result["audits"] = {
                    load: audit_trial(pool, suffix, plan["audit_count"], width)
                    for load, width in plan["audit_loads"].items()
                }
            return result, hooks

    with patch.dict(os.environ):
        summary, on = measure("summary", original, plan["waves"])
        off, disabled = measure(False, spare, plan["waves"])
        detail, observed = measure(True, diagnostic, plan["waves"])
    detail_match = detail["signature"] == summary["signature"]
    observed &= detail_match and bool(samples)
    summary["metrics"]["handoffs"] = {}
    for key, values in samples.items():
        summary["metrics"]["handoffs"][key] = summary_ns(values)
    summary["metrics"].update(
        components=components,
        audits=detail["audits"],
        off_ns=off["ns"],
        off_work=off["work"],
        off_match=summary["signature"] == off["signature"],
        hooks=on and disabled and observed,
    )
    return summary


def main():
    name, build, render = sys.argv[1:]
    plan = schedule("screen")
    state, catalog, out = map(Path, ("/clone", "/catalog", "/result"))
    cases = Path("/inputs/cases.json")
    device = torch.device("cuda")
    if name == "capture":
        row = capture(catalog, state, "cuda", out / "cases.json", plan)
    elif name == "pressure":
        row = pressure(Work(state, cases, device), Path("/sys/class/drm") / render / "device")
    else:
        row = mixed(catalog, state, device, cases, build, plan)
    write_json(out / "measurement.json", row)


if __name__ == "__main__":
    main()
