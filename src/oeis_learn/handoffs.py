"""Opt-in scheduler diagnostics. All state belongs to the supervising thread."""

from collections import Counter, deque
from time import monotonic_ns


class Handoffs:
    def __init__(self):
        self.counts = Counter()
        self.bins = {}
        self.samples = deque(maxlen=32)
        self.enqueued = {}
        self.last = monotonic_ns()
        self.ready = {}
        self.busy = {}
        self.eligible_since = {}
        self.selected = set()
        self.skipped = set()

    def observe(self, stage, metric, ns):
        if ns < 0:
            self.counts["invalid_intervals"] += 1
            return
        # Upper bounds 0, 1, 3, 7, ... ns. The overflow bin also holds very long stalls.
        bins = self.bins.setdefault(f"{stage}.{metric}", Counter())
        bins[min(ns.bit_length(), 63)] += 1

    def arrival(self, stage, job):
        self.counts[f"{stage}.arrived"] += 1
        if len(self.enqueued) < 4096:
            self.enqueued[stage, job["cursor"]] = monotonic_ns()
        else:
            self.counts["queue_stamps_dropped"] += 1

    def transition(self, pool):
        now = monotonic_ns()
        for stage, slots in self.ready.items():
            self.counts[f"{stage}.eligible_slot_ns"] += slots * (now - self.last)
        for stage, slots in self.busy.items():
            self.counts[f"{stage}.busy_slot_ns"] += slots * (now - self.last)
        self.last = now
        ready = {}
        for slot in pool.slots:
            if not slot.active:
                stage = pool.next_stage(slot.lane)
                if stage is not None:
                    ready[slot.incarnation] = stage
        self.eligible_since = {key: self.eligible_since.get(key, now) for key in ready.items()}
        self.ready = Counter(ready.values())
        self.busy = Counter(s.stage for s in pool.slots if s.active)

    def dispatched(self, slot, batch):
        stage, now = slot.stage, monotonic_ns()
        slot.metric_batch += 1
        slot.metric_dispatch = now
        slot.measured = slot.metric_batch % 32 == 1
        self.counts[f"{stage}.assigned"] += len(batch)
        self.counts[f"{stage}.batches"] += 1
        self.bins.setdefault(f"{stage}.batch_items", Counter())[len(batch)] += 1
        since = self.eligible_since.pop((slot.incarnation, stage), None)
        if since is not None:
            self.observe(stage, "ready_refill_ns", now - since)
        for job in batch:
            t = self.enqueued.pop((stage, job["cursor"]), None)
            if t is not None and slot.measured:
                self.observe(stage, "queue_ns", now - t)

    def reply(self, slot, event, data, stamp):
        stage = slot.stage
        if event == "received":
            self.observe(stage, "delivery_ns", data - slot.metric_dispatch)
        elif event == "started":
            self.counts[f"{stage}.started"] += 1
            slot.metric_start = stamp if slot.measured else None
        elif event == "done":
            now = monotonic_ns()
            self.counts[f"{stage}.completed"] += len(data)
            if slot.measured and slot.metric_start is not None and type(stamp) is int:
                self.observe(stage, "native_ns", stamp - slot.metric_start)
                self.observe(stage, "collection_ns", now - stamp)
                job = slot.active[0]
                origin = job.get("origin", {})
                group = f"{stage}.{origin.get('operation', 'unknown')}.{origin.get('route', 'unknown')}"
                self.counts[group + ".sampled_completions"] += 1
                self.counts[group + ".sampled_service_ns"] += stamp - slot.metric_start
                if len(self.samples) == self.samples.maxlen:
                    self.counts["recent_receipts_overwritten"] += 1
                self.samples.append(dict(stage=stage, pid=slot.process.pid, incarnation=slot.incarnation,
                                         batch=slot.metric_batch, cursor=job["cursor"], reserved=job.get("reserved"),
                                         operation=origin.get("operation"), route=origin.get("route"), start_ns=slot.metric_start,
                                         finish_ns=stamp, collected_ns=now))
            slot.metric_start = None

    def snapshot(self, pool):
        self.transition(pool)
        return dict(counts=dict(self.counts), histograms={k: dict(v) for k, v in self.bins.items()},
                    recent=list(self.samples), queued={s: len(q) for s, q in pool.queues.items()},
                    distinct_recipients=dict(selected=len(self.selected), skipped=len(self.skipped)))
