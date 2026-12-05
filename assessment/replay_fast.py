"""Replay stopped native fast fits with two and four workers and recorded training pauses."""

import argparse
import hashlib
import json
import math
import statistics
import time
from pathlib import Path

from oeis_learn.workers import Workers


class TimedWorkers(Workers):
    """Observe eligibility at collection and dispatch in the coordinator's clock."""
    def __init__(self, count):
        super().__init__(None, fast_workers=count, solver_workers=1, check_workers=1)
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
        if self.free:
            now = time.monotonic_ns()
            for slot in self.slots:
                if slot.active and slot.incarnation in self.free:
                    self.delays.append((now - self.free.pop(slot.incarnation)) / 1e6)


def workload(core, copies):
    panel = json.loads((core / "panel.json").read_text())
    terms = {row["entry"]: row["visible"] for row in panel["fresh"]}
    frozen = json.loads((core / "frozen.json").read_text())
    rows = [row for arm in ("baseline", "trial") for row in frozen["arms"][arm]["fresh"]["rows"]]
    if not rows or any(not row["complete"] for row in rows):
        raise ValueError("expected completed fixed draws from both endpoints")
    jobs = [dict(cursor=i, structure=row["structure"], prompt=dict(terms=terms[row["entry"]]),
                 subset=list(range(len(terms[row["entry"]])))) for i, row in enumerate(rows * copies)]
    with (core / "capture/trace.jsonl").open() as stream:
        spans = [(s["ns"] - s["start_ns"]) / 1e9 for s in map(json.loads, stream)
                 if s["event"] == "coordinator" and s["activity"] == "training"]
    if not spans:
        raise ValueError("expected recorded coordinator training spans")
    return jobs, spans


def measure(workers, jobs, pauses, refill):
    workers.free.clear()
    workers.delays.clear()
    answers = {}
    submitted = updates = 0
    started = time.monotonic()
    while len(answers) < len(jobs):
        while submitted < min(len(jobs), len(answers) + 96):
            workers.submit("fast", jobs[submitted])
            submitted += 1
        for stage, job, fit, error in workers.poll(0.02):
            if stage != "fast" or error or job["cursor"] in answers:
                raise ValueError(f"unexpected completion for cursor {job['cursor']}: {error}")
            answers[job["cursor"]] = fit
        # The same number and duration of coordinator updates in every arm.
        while len(answers) >= (updates + 1) * 80:
            if refill and workers.queues["fast"]:
                workers.dispatch(fast_only=True)
            time.sleep(pauses[updates % len(pauses)])
            updates += 1
    seconds = time.monotonic() - started
    digest = hashlib.sha256(json.dumps([answers[i] for i in range(len(jobs))],
                                       sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    delays = sorted(workers.delays)
    return dict(seconds=seconds, jobs=len(answers), jobs_per_second=len(answers) / seconds, updates=updates,
                refills=len(delays), p50_refill_ms=statistics.median(delays) if delays else None,
                p95_refill_ms=delays[math.ceil(.95 * len(delays)) - 1] if delays else None, result_sha256=digest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--copies", type=int, default=4)
    args = parser.parse_args()
    if min(args.rounds, args.copies) < 1:
        parser.error("rounds and copies must be positive")
    jobs, spans = workload(args.core, args.copies)
    arms = [(2, False), (2, True), (4, False), (4, True)]
    expected = None
    for repeat in range(args.rounds):
        # Rotate the starting arm so each position occurs once in four rounds.
        for count, refill in arms[repeat % 4:] + arms[:repeat % 4]:
            workers = TimedWorkers(count)
            try:
                measure(workers, jobs[:min(256, len(jobs))], spans, refill)
                row = measure(workers, jobs, spans, refill)
            finally:
                workers.close()
            if expected is not None and expected != row["result_sha256"]:
                raise ValueError("fixed native fit results differ across arms")
            expected = row["result_sha256"]
            print(json.dumps(dict(round=repeat + 1, fast_workers=count, refill=refill, **row)), flush=True)


if __name__ == "__main__":
    main()
