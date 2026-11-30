"""Reusable CPU processes. The supervisor owns cursors until it receives a result."""

import json
import signal
from collections import deque
from dataclasses import dataclass, field
from multiprocessing import get_context
from queue import Empty, SimpleQueue
from threading import Event, Thread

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
                [(j["fit"]["ground"], j["prompt"]["terms"]) for j in items], perfect_only=True
            )
        )
    checks = [
        (
            j["prompt"]["entry"],
            j["fit"]["structure"],
            j["fit"]["assignment"],
            json.dumps(j["executable"]),
        )
        for j in items
    ]
    revision = items[0]["prompt"]["revision"]
    if any(j["prompt"]["revision"] != revision for j in items):
        raise ValueError("incompatible catalog revisions")
    return json.loads(reader.audit_batch(revision, checks))


def worker(pipe, catalog, handler):
    signal.signal(signal.SIGUSR1, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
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
                pipe.send(("started", len(items), None))
                try:
                    if reader is None and catalog is not None:
                        reader = _native.CatalogReader(catalog)
                    answers = handler(reader, stage, items)
                    if len(answers) != len(items):
                        raise ValueError("native batch length mismatch")
                    pipe.send(("done", answers, None))
                except Exception as exc:
                    pipe.send(("done", [None] * len(items), str(exc)))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        pipe.close()


def relay(pipe, requests, replies, ready):
    """One blocking transport per worker. Only the owner changes search state."""
    try:
        while (message := requests.get()) is not None:
            pipe.send(message)
            outstanding = len(message[1])
            while outstanding:
                event, data, error = pipe.recv()
                if event == "done":
                    outstanding -= len(data)
                replies.put((event, data, error))
                ready.set()
    except (OSError, EOFError):
        replies.put(("closed", None, None))
        ready.set()
    finally:
        pipe.close()


@dataclass
class Slot:
    lane: str
    process: object
    pipe: object
    requests: SimpleQueue
    replies: SimpleQueue
    transport: Thread
    stage: str = ""
    active: deque = field(default_factory=deque)
    running: bool = False


class Workers:
    def __init__(self, catalog, *, handler=native_stage, on_verified=None, on_failures=None):
        self.ctx = get_context("spawn")
        self.catalog = catalog
        self.handler = handler
        self.on_verified = on_verified
        self.on_failures = on_failures
        self.ready = Event()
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
        requests, replies = SimpleQueue(), SimpleQueue()
        transport = Thread(target=relay, args=(parent, requests, replies, self.ready), daemon=True)
        transport.start()
        return Slot(lane, process, parent, requests, replies, transport)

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
            slot.requests.put((stage, list(slot.active)))

    def stop_process(self, slot):
        slot.requests.put(None)
        if slot.process.is_alive():
            slot.process.kill()
        slot.process.join()
        slot.transport.join()
        slot.process.close()

    def receive(self, slot, event, data, error):
        slot.running = event == "started"
        if slot.running:
            return []
        results = []
        for answer in data:
            if slot.stage == "admit":
                if answer is not None and self.handler is native_stage:
                    evidence, failures = answer
                    if failures and self.on_failures is not None:
                        self.on_failures(failures)
                    if evidence is not None and self.on_verified is not None:
                        self.on_verified(evidence)
                elif answer is not None and self.on_verified is not None:
                    self.on_verified(answer)
                answer = None
            results.append((slot.stage, slot.active.popleft(), answer, error))
        return results

    def collect(self, slot):
        results = []
        closed = False
        while True:
            try:
                event, data, error = slot.replies.get_nowait()
            except Empty:
                return results, closed
            if event == "closed":
                closed = True
            else:
                results.extend(self.receive(slot, event, data, error))

    def cancel(self, index):
        slot = self.slots[index]
        self.stop_process(slot)
        # Joining the relay makes every complete reply available, including a
        # started notification for a native call interrupted by external kill.
        results, _ = self.collect(slot)
        if slot.running and slot.active:
            results.append((slot.stage, slot.active.popleft(), None, "worker_failure"))
        if slot.active:
            self.queues[slot.stage].extendleft(reversed(slot.active))
        self.slots[index] = self.start(slot.lane)
        return results

    def poll(self, timeout=0):
        self.dispatch()
        self.ready.clear()
        if timeout and all(s.replies.empty() and s.process.is_alive() for s in self.slots):
            self.ready.wait(timeout)
        results = []
        for i, slot in enumerate(self.slots):
            done, closed = self.collect(slot)
            results.extend(done)
            if closed or not slot.process.is_alive():
                results.extend(self.cancel(i))
        return results

    def activity(self):
        return [
            dict(pid=s.process.pid, stage=s.stage, cursor=s.active[0]["cursor"])
            for s in self.slots
            if s.active
        ]

    def depth(self, *stages):
        included = stages or self.queues
        return sum(len(self.queues[s]) for s in included) + sum(
            len(s.active) for s in self.slots if s.stage in included
        )

    def pending(self):
        # Work in a private process has no durable side effects. Requeue active
        # items, including any unconsumed replies, at the same search cursor.
        jobs = [(s.stage, j) for s in self.slots for j in s.active]
        jobs.extend((s, j) for s, q in self.queues.items() for j in q)
        return sorted(jobs, key=lambda item: item[1]["cursor"])

    def close(self):
        for slot in self.slots:
            self.stop_process(slot)
