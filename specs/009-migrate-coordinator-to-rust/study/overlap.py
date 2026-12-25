"""Freeze an independent evaluation batch around a deterministic real decode."""
from pathlib import Path
from time import monotonic_ns
from types import SimpleNamespace
import json
import os
import sys

from fixtures.admission import proposal
from oeis_learn import workers
from learner_replay import Run, run_case


def exercise(mode, detail, root, expect):
    # The comparison build can also turn off the helper. The cleaned
    # release always uses the same bounded preparation queue.
    if hasattr(workers, "_OVERLAP"):
        workers._OVERLAP = mode == "overlap"
    os.environ.update(OEIS_PHASE_TIMING=str(int(detail)), OEIS_HANDOFF_METRICS=str(int(detail)))
    measurements = {}
    original = Run.decode_pages

    def decode(run):
        archive, pool = run.archive, run.workers
        def dispatch(offsets):
            archive.enqueue([dict(proposal(50+i, "(program (return (add $index (param.get p0))))", [str(i)]),
                                  run=run.run_id, model_version=run.writer.version) for i in offsets])
            capture = pool.submit
            del pool.submit
            archive.dispatch_training(pool, 1)
            pool.submit = capture

        replies = []

        def collect(count):
            started = monotonic_ns()
            while pool.pending():
                for stage, job, result, error in pool.poll(.1):
                    assert stage == "evaluation" and not error
                    replies.append((job, result))
            measurements["collect_ns"] = monotonic_ns() - started
            assert len(replies) == count

        # Run the first cold assignment before measuring shared service.
        dispatch([9])
        collect(1)
        archive.complete_batch(replies)
        archive.drain()
        list(archive.deliveries())
        replies.clear()
        dispatch(range(1, 9))
        if mode == "serial":
            collect(8)
        start = monotonic_ns()
        original(run)
        end = monotonic_ns()
        if mode == "overlap":
            collect(8)
        archive.complete_batch(replies)
        archive.drain()
        assert not archive.ledger.pending()
        list(archive.deliveries())
        assert not archive.feedback_ready()
        measurements.update(decode_ns=end-start, order=[job["lease"].work_id for job, _ in replies])
        if detail:
            service = [(job["sent_ns"] + wait, work) for job, (_, wait, work) in replies]
            assert all(left + duration <= right for (left, duration), (right, _) in zip(service, service[1:]))
            measurements.update(worker_ns=sum(duration for _, duration in service),
                                overlap_ns=sum(max(0,min(end,t+duration)-max(start,t)) for t,duration in service))
            if mode == "serial":
                assert measurements["overlap_ns"] == 0

    Run.decode_pages = decode
    result = run_case(SimpleNamespace(seed=447,root=root,expect=expect,observe=False))
    return dict(mode=mode, detail=detail, **measurements, **result)


if __name__ == "__main__":
    folder, mode, detail = sys.argv[1:4]
    root = Path(folder) / (mode + detail)
    expected = Path(sys.argv[4]) / "events.json" if len(sys.argv)>4 else None
    print(json.dumps(exercise(mode, int(detail), root, expected)))
