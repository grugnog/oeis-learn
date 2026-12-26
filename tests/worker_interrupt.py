"""Stop the second fit in the production native batch and resume its saved siblings."""

import os
from pathlib import Path
import signal
import tempfile
import time
from unittest.mock import patch

from fixtures.drivers import next_page
from oeis_learn import _native, workers


def pause_second_fit(pipe, catalog, handler):
    native_fit = _native.fit_batch

    def gated(jobs, solver, progress=None):
        if progress is None:
            return native_fit(jobs, solver)
        def observe(index, encoded):
            progress(index, encoded)
            if index == 1 and encoded is None:
                os.kill(os.getpid(), signal.SIGSTOP)
        return native_fit(jobs, solver, observe)

    with patch.object(_native, "fit_batch", gated):
        workers.worker(pipe, catalog, handler)


def exercise(root, state, interrupt):
    from oeis_learn.run import Run

    # Use the real batch binding and worker transport. Only the initial children
    # have the gate. Replacement and resume both run the ordinary worker.
    with patch.object(workers, "worker", pause_second_fit):
        run = Run(root, state, "cpu")
    completed = []
    deadline = time.monotonic() + 90
    def poll(owner):
        assert time.monotonic() < deadline, owner.workers.activity()
        replies = owner.workers.poll(0.1)
        completed.extend(job["cursor"] for stage, job, result, error in replies if stage == "fast" and not error)
        owner.accept_results(replies)
    with run:
        prompt = next_page(run)[0]
        for expr in ("$index", "(add $index (int 0))", "(sub $index (int 0))", "(mul $index (int 1))"):
            run.submit(prompt, f"(program (return {expr}))")
        fast = next(slot for slot in run.workers.slots if slot.lane == "fast")
        while True:
            poll(run)
            active = next((w for w in run.workers.activity() if w["stage"] == "fast" and w["cursor"] == 2), None)
            # The next assigned cursor is visible as soon as the first reply is collected.
            # Wait for the second fit's started notification before interrupting it.
            if active and fast.running:
                break
        assert completed == [1]
        interrupt(active["pid"])
        while not run.last_worker_failure:
            poll(run)
        assert run.last_worker_failure == {"cursor": 2, "stage": "fast"}
        assert all(slot.process.pid != active["pid"] for slot in run.workers.slots)
        assert [job["cursor"] for stage, job in run.workers.pending() if stage == "fast"] == [3, 4]
    with Run(root, state, "cpu") as resumed:
        assert resumed.progress()["last_worker_failure"] == {"cursor": 2, "stage": "fast"}
        while resumed.workers.depth():
            poll(resumed)
        assert completed == [1, 3, 4]
        assert resumed.progress()["worker_failures"] == 1


if __name__ == "__main__":
    import sys
    # A fresh interpreter imports the injected gate by module name.
    from worker_interrupt import exercise
    from workstation_smoke import check_pinned_main

    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        check_pinned_main(root)
        exercise(root, root / "state", lambda pid: Path(sys.argv[1]).write_text(str(pid)))
