"""Replay stopped native fast fits with two and four workers and recorded training pauses."""

import argparse
import hashlib
import json
import math
import statistics
import time
from collections import Counter
from pathlib import Path

from oeis_learn.workers import Workers


class TimedWorkers(Workers):
    """Observe eligibility at collection and dispatch in the coordinator's clock."""
    def __init__(self, count, *, solver_workers=1, check_workers=1, timing=None):
        super().__init__(None, fast_workers=count, solver_workers=solver_workers, check_workers=check_workers, timing=timing)
        self.fast_count = count
        self.arrival_ns = None
        self.free = {}
        self.delays = []

    def collect(self, slot):
        busy = bool(slot.active)
        done, closed = super().collect(slot)
        if busy and not closed and not slot.active and slot.lane == "fast" and self.queues["fast"]:
            self.free[slot.incarnation] = time.monotonic_ns()
        return done, closed

    def dispatch(self, **options):
        super().dispatch(**options)
        if self.arrival_ns is not None and not self.queues["fast"]:
            self.delays.append((time.monotonic_ns() - self.arrival_ns) / 1e6)
            self.arrival_ns = None
        if self.free:
            now = time.monotonic_ns()
            for slot in self.slots:
                if slot.active and slot.incarnation in self.free:
                    self.delays.append((now - self.free.pop(slot.incarnation)) / 1e6)


def workload(core, copies, mix, *, solutions=None):
    panel = json.loads((core / "panel.json").read_text())
    terms = {row["entry"]: row["visible"] for row in panel["fresh"]}
    frozen = json.loads((core / "frozen.json").read_text())
    rows = [row for arm in ("baseline", "trial") for row in frozen["arms"][arm]["fresh"]["rows"]]
    if not rows or any(not row["complete"] for row in rows):
        raise ValueError("expected completed fixed draws from both endpoints")
    inputs = [(row["structure"], terms[row["entry"]]) for row in rows]
    if mix == "verified":
        with (solutions or core / "evidence/first-solutions.jsonl").open() as stream:
            archive = [json.loads(line) for line in stream]
        # Spread the same number of jobs over the full exported generation range.
        inputs = [(r["structure"], r["visible_pairs"])
                  for r in (archive[i * len(archive) // len(rows)] for i in range(len(rows)))]
    jobs = [dict(cursor=i, structure=source, prompt=dict(terms=pairs), subset=list(range(len(pairs))))
            for i, (source, pairs) in enumerate(inputs * copies)]
    with (core / "capture/trace.jsonl").open() as stream:
        events = list(map(json.loads, stream))
    spans = [(s["ns"] - s["start_ns"]) / 1e9 for s in events
             if s["event"] == "coordinator" and s["activity"] == "training"]
    if not spans:
        raise ValueError("expected recorded coordinator training spans")
    collected = sum(s["event"] == "collected" for s in events)
    if not collected:
        raise ValueError("expected sampled fast-worker completions")
    # Native tracing samples every 32nd fast batch. This estimates the update cadence.
    return jobs, spans, max(1, round(32 * collected / len(spans)))


def measure(workers, jobs, pauses, cadence, refill, backlog=96):
    workers.free.clear()
    workers.delays.clear()
    answers = {}
    submitted = updates = 0
    cpu_start = time.thread_time_ns()
    started = time.monotonic()
    while len(answers) < len(jobs):
        limit = min(len(jobs), len(answers) + backlog)
        if backlog <= workers.fast_count and submitted < limit:
            # An idle slot is eligible when new work arrives after the queue emptied.
            workers.arrival_ns = time.monotonic_ns()
        while submitted < limit:
            workers.submit("fast", jobs[submitted])
            submitted += 1
        for stage, job, fit, error in workers.poll(0.02):
            if stage != "fast" or error or job["cursor"] in answers:
                raise ValueError(f"unexpected completion for cursor {job['cursor']}: {error}")
            answers[job["cursor"]] = fit
        # The same number and duration of coordinator updates in every arm.
        while len(answers) >= (updates + 1) * cadence:
            if refill and workers.queues["fast"]:
                workers.dispatch(fast_only=True)
            time.sleep(pauses[updates % len(pauses)])
            updates += 1
    seconds = time.monotonic() - started
    cpu_ns = time.thread_time_ns() - cpu_start
    digest = hashlib.sha256(json.dumps([answers[i] for i in range(len(jobs))],
                                       sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    delays = sorted(workers.delays)
    outcomes = dict(Counter(answer["outcome"] for answer in answers.values()))
    return dict(outcomes=outcomes, seconds=seconds, cpu_ns=cpu_ns, jobs=len(answers), jobs_per_second=len(answers) / seconds, updates=updates,
                refills=len(delays), p50_refill_ms=statistics.median(delays) if delays else None,
                p95_refill_ms=delays[math.ceil(.95 * len(delays)) - 1] if delays else None,
                p99_refill_ms=delays[math.ceil(.99 * len(delays)) - 1] if delays else None, result_sha256=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--copies", type=int, default=4)
    parser.add_argument("--workload", choices=("endpoints", "verified"), default="endpoints")
    args = parser.parse_args()
    if min(args.rounds, args.copies) < 1:
        parser.error("rounds and copies must be positive")
    jobs, spans, cadence = workload(args.core, args.copies, args.workload)
    arms = [(2, False), (2, True), (4, False), (4, True)]
    expected = None
    for repeat in range(args.rounds):
        # Take consecutive recorded pauses, offset each round equally for all arms.
        offset = (repeat * (len(jobs) // cadence)) % len(spans)
        pauses = spans[offset:] + spans[:offset]
        # Rotate the starting arm so each position occurs once in four rounds.
        for count, refill in arms[repeat % 4:] + arms[:repeat % 4]:
            workers = TimedWorkers(count)
            try:
                measure(workers, jobs[:min(256, len(jobs))], pauses, cadence, refill)
                row = measure(workers, jobs, pauses, cadence, refill)
            finally:
                workers.close()
            if expected is not None and expected != row["result_sha256"]:
                raise ValueError("fixed native fit results differ across arms")
            expected = row["result_sha256"]
            print(json.dumps(dict(round=repeat + 1, fast_workers=count, refill=refill, workload=args.workload, jobs_per_update=cadence, **row)), flush=True)


if __name__ == "__main__":
    main()
