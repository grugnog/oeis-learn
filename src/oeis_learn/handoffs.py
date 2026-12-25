"""Durable handoffs and opt-in diagnostics for the supervising thread."""

from collections import Counter, defaultdict, deque
from math import ceil
from time import monotonic_ns

from . import OPTIONAL_AUDIT_CAPACITY
from .obligations import Lease, StaleLease, WorkLedger, WorkPressure
from .timing import WorkerResources

__all__ = ["Handoffs", "Lease", "StaleLease", "WorkLedger", "WorkPressure"]

POOLS = {"fast": ("fast",), "solver": ("solver", "stateful"), "check": ("visible", "admit", "cross_admit", "evaluation")}
LANES = {stage: lane for lane, stages in POOLS.items() for stage in stages}


def percentile(values, fraction):
    return sorted(values)[ceil(len(values) * fraction) - 1] / 1e6 if values else None


class Handoffs:
    def __init__(self, *, window_s=60, detailed=False):
        self.window_ns = round(window_s * 1e9)
        self.latency_bits = 5 if detailed else 0
        self.counts = Counter()
        self.bins = {}
        self.samples = deque(maxlen=32)
        self.enqueued = {}
        self.check_waiting = {}
        self.started = self.window_start = self.last = monotonic_ns()
        self.resources = WorkerResources()
        self.windows = deque(maxlen=90)
        self.window_index = 0
        self.baseline = Counter()
        self.queue_start = Counter()
        self.latencies = defaultdict(lambda: deque(maxlen=4096))
        self.window_latencies = defaultdict(lambda: deque(maxlen=4096))
        self.ready = {}
        self.busy = {}
        self.eligible_since = {}
        self.selected = set()
        self.skipped = set()

    def latency(self, stage, name, ns):
        self.observe(stage, name, ns)
        if ns >= 0:
            self.counts[f"{stage}.{name}"] += ns
            key = LANES[stage], name
            self.latencies[key].append(ns)
            self.window_latencies[key].append(ns)
            if stage == "admit" and name == "wait_ns":
                self.latencies["direct", name].append(ns)

    def deferred(self, pool, stages, *, waiting=()):
        for lane in {LANES[s] for s in stages if pool.depth(s) or s in waiting}:
            self.counts[f"{lane}.deferrals"] += 1

    def retired(self, slot, cause):
        self.counts[f"{slot.lane}.failure.{cause}"] += 1
        if slot.active and (slot.running or slot.timeout):
            self.enqueued.pop((slot.stage, id(slot.active[0])), None)
            if slot.metric_start is not None:
                finish = max(slot.metric_start, slot.cutoff_ns or monotonic_ns())
                self.adjust_boundary(slot.stage, finish, -1)
                self.counts[f"{slot.stage}.interrupted_ns"] += finish - slot.metric_start
                slot.metric_start = None

    def frame(self, slot, metadata):
        published = metadata.pop("published")
        if "dequeued" in metadata:
            self.observe(slot.stage, "owner_queue_ns", metadata.pop("dequeued")-slot.metric_dispatch)
        self.observe(slot.stage, "drain_ns", monotonic_ns()-published)
        for key, value in metadata.items():
            self.counts[slot.stage + "." + key] += value
            if key.endswith(("_ns", "_bytes")):
                self.observe(slot.stage, key, value)

    def observe(self, stage, metric, ns):
        if ns < 0:
            self.counts["invalid_intervals"] += 1
            return
        # During a detailed profile split each power-of-two time range
        # into 32 equal bins. Sizing still uses the original rolling samples.
        bins = self.bins.setdefault(f"{stage}.{metric}", Counter())
        if self.latency_bits and metric.endswith("_ns"):
            shift = max(0, ns.bit_length() - 1 - self.latency_bits)
            bins[(shift << self.latency_bits) + (ns >> shift)] += 1
        else:
            bins[min(ns.bit_length(), 63)] += 1

    def check_ready(self, work_id):
        if len(self.check_waiting) < 4096 or work_id in self.check_waiting:
            self.check_waiting[work_id] = monotonic_ns()
        else:
            self.counts["queue_stamps_dropped"] += 1

    def arrival(self, stage, job):
        self.counts[f"{stage}.arrived"] += 1
        # Fitted checks can wait for capacity before reaching the worker pool.
        stamp = monotonic_ns()
        if stage in ("visible", "evaluation") and (lease := job.get("lease")) is not None:
            stamp = self.check_waiting.pop(lease.work_id, stamp)
        if len(self.enqueued) < 4096:
            self.enqueued[stage, id(job)] = stamp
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
        self.resources.sample(pool.slots)
        if now - self.window_start >= self.window_ns:
            counts = self.current(pool)
            split, pools = self.summarize(pool, counts - self.baseline, self.window_start, self.window_latencies)
            for lane, fields in pools.items():
                self.windows.append(dict(window=self.window_index, pool=lane, split=split, cap=OPTIONAL_AUDIT_CAPACITY,
                                         queue_start=self.queue_start[lane], **fields))
                self.queue_start[lane] = fields["queue_end"]
            self.window_index += 1
            self.window_start = now
            self.baseline = counts
            self.window_latencies.clear()

    def dispatched(self, slot, batch):
        stage, now = slot.stage, monotonic_ns()
        slot.metric_batch += 1
        slot.metric_dispatch = now
        slot.received_ns = None
        self.counts[f"{stage}.assigned"] += len(batch)
        self.counts[f"{stage}.batches"] += 1
        self.bins.setdefault(f"{stage}.batch_items", Counter())[len(batch)] += 1
        since = self.eligible_since.pop((slot.incarnation, stage), None)
        if since is not None:
            self.observe(stage, "ready_refill_ns", now - since)
        for job in batch:
            t = self.enqueued.get((stage, id(job)))
            if t is not None:
                self.latency(stage, "queue_ns", now - t)

    def reply(self, slot, event, data, stamp):
        stage = slot.stage
        if event == "received":
            slot.received_ns = data
            self.observe(stage, "delivery_ns", data - slot.metric_dispatch)
        elif event == "started":
            self.counts[f"{stage}.started"] += 1
            if self.latency_bits:
                self.observe(stage, "dispatch_to_start_ns", stamp - slot.metric_dispatch)
            if slot.received_ns is not None:
                self.observe(stage, "batch_wait_ns", stamp-slot.received_ns)
            slot.metric_start = stamp
            self.adjust_boundary(stage, stamp, 1)
            queued = self.enqueued.pop((stage, id(slot.active[0])), None)
            if queued is not None:
                self.latency(stage, "wait_ns", slot.metric_start - queued)
        elif event == "done":
            now = monotonic_ns()
            self.counts[f"{stage}.completed"] += len(data)
            if slot.metric_start is not None and type(stamp) is int:
                # A delayed receipt can finish before the last provisional
                # boundary. Return the excess to the original windows.
                if stamp >= slot.metric_start:
                    self.adjust_boundary(stage, stamp, -1)
                self.latency(stage, "native_ns", stamp - slot.metric_start)
                self.latency(stage, "collection_ns", now - stamp)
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

    def adjust_boundary(self, stage, stamp, sign):
        # A pause can delay both ends of several calls from one batch.
        # Charge an unseen start through the last boundary, then undo any
        # provisional time after its finish. Apply both to the baseline so
        # the next delta contains exactly the work in the new window.
        remaining = self.window_start - stamp
        if remaining <= 0:
            return
        self.baseline[f"{stage}.service_ns"] += sign * remaining
        lane = LANES[stage]
        position = list(POOLS).index(lane)
        for row in reversed(self.windows):
            if row["pool"] != lane:
                continue
            duration = round(row["seconds"] * 1e9)
            overlap = min(remaining, duration)
            service = round(row["busy_worker_s"] * 1e9) + sign * overlap
            row["busy_worker_s"] = service / 1e9
            capacity = row["split"][position] * duration
            row["busy"] = service / capacity if capacity else None
            remaining -= overlap
            if not remaining:
                break

    def current(self, pool):
        counts = self.counts.copy()
        # Counter subtraction drops negative deltas. Combine before taking
        # the difference when provisional native time becomes interrupted.
        for stage in LANES:
            counts[f"{stage}.service_ns"] = counts[f"{stage}.native_ns"] + counts[f"{stage}.interrupted_ns"]
        for slot in pool.slots:
            if slot.active and slot.metric_start is not None:
                counts[f"{slot.stage}.service_ns"] += max(0, self.last - slot.metric_start)
        return counts

    def summarize(self, pool, counts, start, samples):
        sizes = Counter(s.lane for s in pool.slots)
        seconds = (self.last - start) / 1e9
        pools = {}
        depths = pool.queue_depths()
        for lane, stages in POOLS.items():
            def total(key):
                return sum(counts[f"{stage}.{key}"] for stage in stages)
            busy = total("service_ns") / 1e9
            queued = sum(depths.get(stage, 0) for stage in stages)
            assigned = sum(len(s.active) for s in pool.slots if s.lane == lane)
            oldest = min((t for (s, _), t in self.enqueued.items() if s in stages), default=None)
            # Optional witness probes are rebuilt from the archive on restore.
            recoverable = sum(depths.get(stage, 0) for stage in stages if stage != "stateful")
            recoverable += sum(len(s.active) for s in pool.slots if s.lane == lane and s.stage != "stateful")
            prefix = f"{lane}.failure."
            pools[lane] = dict(seconds=seconds, queue_end=queued, pending=assigned + queued,
                recoverable_pending=recoverable,
                arrivals=total("arrived"), completed=total("completed"), deferrals=counts[f"{lane}.deferrals"],
                busy_worker_s=busy, busy=busy / (sizes[lane] * seconds) if sizes[lane] and seconds else None,
                assigned_worker_s=total("busy_slot_ns") / 1e9, handler_delay_s=total("collection_ns") / 1e9,
                oldest_wait_ms=(self.last - oldest) / 1e6 if oldest is not None else None,
                p95_queue_ms=percentile(samples[lane, "queue_ns"], .95),
                p95_wait_ms=percentile(samples[lane, "wait_ns"], .95),
                median_service_ms=percentile(samples[lane, "native_ns"], .5),
                failures={k[len(prefix):]: v for k, v in counts.items() if k.startswith(prefix)})
        return [sizes[name] for name in POOLS], pools

    def snapshot(self, pool):
        self.transition(pool)
        self.resources.sample(pool.slots, force=True)
        split, pools = self.summarize(pool, self.current(pool), self.started, self.latencies)
        return dict(pools=pools, split=split, cap=OPTIONAL_AUDIT_CAPACITY, windows=list(self.windows),
                    **({"latency_bits": self.latency_bits} if self.latency_bits else {}),
                    resources=self.resources.snapshot(), direct_p95_ms=percentile(self.latencies["direct", "wait_ns"], .95),
                    counts=dict(self.counts), histograms={k: dict(v) for k, v in self.bins.items()},
                    recent=list(self.samples), queued=pool.queue_depths(),
                    distinct_recipients=dict(selected=len(self.selected), skipped=len(self.skipped)))
