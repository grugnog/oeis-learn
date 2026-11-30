"""Reusable CPU processes. The supervisor owns cursors until it receives a result."""

from collections import deque
from dataclasses import dataclass, field
from multiprocessing import get_context
from multiprocessing.connection import wait
import json

from . import _native


def native_stage(reader, stage, items):
    if stage in ("fast", "solver"):
        pairs = [
            (j["structure"], [j["prompt"]["terms"][i] for i in j["subset"]])
            for j in items
        ]
        return json.loads(_native.fit_batch(pairs, stage == "solver"))
    if stage == "visible":
        return json.loads(
            _native.visible_batch(
                [(j["fit"]["ground"], j["prompt"]["terms"]) for j in items]
            )
        )
    checks = [
        (j["prompt"]["entry"], j["fit"]["structure"], json.dumps(j["executable"]))
        for j in items
    ]
    return [
        json.loads(x) if x else None
        for x in reader.check_batch(reader.revision, checks)
    ]


def worker(pipe, catalog, handler):
    reader = None
    try:
        while True:
            message = pipe.recv()
            if message is None:
                return
            stage, jobs = message
            # Fast fits share one native batch. A symbolic fit or a candidate
            # compilation can be interrupted independently at its original cursor.
            chunk = len(jobs) if stage == "fast" else 1
            for offset in range(0, len(jobs), chunk):
                items = jobs[offset : offset + chunk]
                try:
                    if reader is None and catalog is not None:
                        reader = _native.CatalogReader(catalog)
                    answers = handler(reader, stage, items)
                    if len(answers) != len(items):
                        raise ValueError("native batch length mismatch")
                    pipe.send((answers, None))
                except Exception as exc:
                    pipe.send(([None] * len(items), str(exc)))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        pipe.close()


@dataclass
class Slot:
    lane: str
    process: object
    pipe: object
    stage: str = ""
    active: deque = field(default_factory=deque)


class Workers:
    def __init__(self, catalog, *, handler=native_stage):
        self.ctx = get_context("spawn")
        self.catalog = catalog
        self.handler = handler
        self.queues = {s: deque() for s in ("fast", "solver", "visible", "admit")}
        self.slots = [
            self.start(lane) for lane in ("fast", "solver", "solver", "check", "check")
        ]

    def start(self, lane):
        parent, child = self.ctx.Pipe()
        process = self.ctx.Process(
            target=worker, args=(child, self.catalog, self.handler), daemon=True
        )
        process.start()
        child.close()
        return Slot(lane, process, parent)

    def submit(self, stage, job):
        self.queues[stage].append(job)

    def dispatch(self):
        for slot in self.slots:
            if slot.active:
                continue
            stages = ("admit", "visible") if slot.lane == "check" else (slot.lane,)
            stage = next((s for s in stages if self.queues[s]), None)
            if stage is None:
                continue
            queue = self.queues[stage]
            shared = sum(s.lane == slot.lane and not s.active for s in self.slots)
            count = min(8, (len(queue) + shared - 1) // shared)
            slot.stage = stage
            slot.active.extend(queue.popleft() for _ in range(count))
            try:
                slot.pipe.send((stage, list(slot.active)))
            except (OSError, EOFError):
                # poll observes the closed pipe and replaces this worker.
                pass

    def stop_slot(self, slot):
        if slot.process.is_alive():
            slot.process.kill()
        slot.process.join()
        slot.pipe.close()
        slot.process.close()

    def cancel(self, index):
        slot = self.slots[index]
        self.stop_slot(slot)
        failed = []
        if slot.active:
            failed = [(slot.stage, slot.active.popleft(), None, "worker_failure")]
            self.queues[slot.stage].extendleft(reversed(slot.active))
        self.slots[index] = self.start(slot.lane)
        return failed

    def poll(self, timeout=0):
        self.dispatch()
        ready = wait([s.pipe for s in self.slots], timeout)
        results = []
        for i, slot in enumerate(self.slots):
            if slot.pipe not in ready:
                continue
            try:
                answers, error = slot.pipe.recv()
                for answer in answers:
                    results.append((slot.stage, slot.active.popleft(), answer, error))
            except (EOFError, OSError):
                results.extend(self.cancel(i))
        return results

    def depth(self):
        return sum(map(len, self.queues.values())) + sum(
            len(s.active) for s in self.slots
        )

    def pending(self):
        # Work in a private process has no durable side effects. Requeue active
        # items, including any unconsumed replies, at the same search cursor.
        jobs = [(s.stage, j) for s in self.slots for j in s.active]
        jobs.extend((s, j) for s, q in self.queues.items() for j in q)
        return sorted(jobs, key=lambda item: item[1]["cursor"])

    def close(self):
        for slot in self.slots:
            self.stop_slot(slot)
