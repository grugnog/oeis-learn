"""Optional updates for the workstation wrapper, separate from result streams."""

import json
import os
import time


def report(message, *, started=None, done=0, total=0):
    path = os.environ.get("OEIS_VALIDATION_PROGRESS")
    if not path:
        return
    event = dict(message=message)
    if total:
        event["message"] += f" ({done:,}/{total:,})"
        if started is not None and 0 < done < total:
            event["eta_s"] = (time.monotonic() - started) * (total - done) / done
    with open(path, "a") as log:
        print(json.dumps(event), file=log)


def duration(seconds):
    hours, remainder = divmod(round(seconds), 3600)
    minutes, seconds = divmod(remainder, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}"


class Progress:
    """Flush human-readable stderr and a machine-readable local timeline."""

    steps = ("image", "capture", "device", "parity", "history", "recovery", "storage",
             "pair1", "pair2", "pair3", "continuation", "recheck", "review")

    def __init__(self, output, wall, summary, *, interval=30):
        import threading

        self.start = self.since = time.monotonic()
        self.path = output / "progress.jsonl"
        self.wall, self.summary = wall, summary
        self.interval = interval
        self.stage, self.message, self.eta = "preflight", "Preparing validation", None
        self.stop = threading.Event()
        self.lock = threading.RLock()
        self.thread = threading.Thread(target=self.heartbeat, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()

    def heartbeat(self):
        while not self.stop.wait(self.interval):
            with self.lock:
                self.emit("running")

    def note(self, stage, message, *, status="progress", eta_s=None):
        with self.lock:
            if self.stage != stage:
                self.since = time.monotonic()
            self.stage, self.message = stage, message
            self.eta = time.monotonic() + eta_s if eta_s else None
            self.emit(status)

    def emit(self, status):
        import sys

        now = time.monotonic()
        elapsed = now - self.start
        left = max(0, self.wall - elapsed)
        peak = self.summary.get("peak_bytes", 0)
        step = self.steps.index(self.stage) + 1 if self.stage in self.steps else 0
        stamp = time.strftime("%H:%M:%S UTC", time.gmtime())
        row = dict(stage=self.stage, status=status, step=step, steps=len(self.steps), time=stamp,
                   elapsed_s=elapsed, stage_s=now-self.since, wall_left_s=left, peak_bytes=peak,
                   message=self.message)
        line = (f"[{stamp}] {step:02}/{len(self.steps)} {self.stage} {status} | {self.message}"
                f" | stage {duration(now-self.since)}, elapsed {duration(elapsed)}")
        if self.eta:
            row["eta_s"] = max(0, self.eta-now)
            line += " | current task estimate " + (duration(row["eta_s"]) + " left" if self.eta > now else "overrun")
        line += f" | wall budget left {duration(left)}, peak {peak/(1<<30):.2f} GiB"
        print(line, file=sys.stderr, flush=True)
        with self.path.open("a") as log:
            print(json.dumps(row), file=log)
