"""Finite, paced inputs through real worker processes and the shared learner."""

import hashlib
import json
import time
from fixtures.evaluation import coordinator_inputs
from oeis_learn.run import Run


def execute(base, mode="mixed"):
    root, requests = coordinator_inputs(base, "mixed")
    state = base / "state"
    schedule = [(0, 8), (.5, 16), (1., 24), (1.5, 32), (2., 64), (2., 88), (2.01, 97),
                 (2.02, 98), (2.03, 99)]
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=2)
    stats = {"schedule": hashlib.sha256(json.dumps((requests, schedule), sort_keys=True).encode()).hexdigest()}
    begin = time.monotonic()
    with Run(root, state, "cpu", **options) as run:
        prompt = json.loads(run.reader.page("", 1))[0]["prompt"]
        run.archive.enqueue(requests[:1])
        run.advance_evaluation([])
        start = time.monotonic()
        stats["startup"] = start - begin
        cpu = time.process_time()
        at = 1
        queue = []
        for delay, end in schedule:
            while run.archive.defer_intake(run.archive.ledger.ready_training(), 2):
                run.poll_results(.01)
            while time.monotonic() < start + delay:
                run.poll_results(max(0, min(.01, start + delay - time.monotonic())))
            run.archive.enqueue(requests[at:end])
            at = end
            run.advance_evaluation([])
            queue.append(run.archive.ledger.pending())
            if end in (32, 88):
                run.drain()
            if end == 32:
                t = time.monotonic()
                run.save()
                stats["routine"] = time.monotonic() - t
        if mode == "live":
            for row in requests[:8]:
                run.submit(prompt, row["structure"], source="model")
            run.batch()
        t = time.monotonic()
        run.drain()
        stats["drain"] = time.monotonic() - t
        t = time.monotonic()
    stats.update(wall=time.monotonic()-start, cpu=time.process_time()-cpu, final=time.monotonic()-t, queue=queue)
    t = time.monotonic()
    resumed = Run(root, state, "cpu", **options)
    try:
        stats["restore"] = time.monotonic()-t
        a = resumed.archive
        res = a.stats()
        stats.update({k:res.get(k) for k in ("pending","pending_visible","work_added","work_removed",
                                            "programs","pairs","checked","reused","guest_calls")})
        stats.update(version=resumed.writer.version, failed=resumed.worker_failures,
                     eligible=len(a.entry_ids), roots=a.publisher.verify(),
                     usage=a.db.execute("SELECT offered,sampled,used FROM learning_state").fetchone())
        rows=a.db.execute("SELECT entry,evaluation,digest FROM recipient_verdicts ORDER BY 1,2").fetchall()
        stats["resolved"]=len(rows)
        stats["verdicts"]=hashlib.sha256(json.dumps(rows).encode()).hexdigest()
        stats["bytes"]=sum(p.stat().st_size for p in state.rglob("*") if p.is_file())
        assert not stats["pending"] and not stats["pending_visible"] and not stats["failed"]
        assert stats["version"] and (mode!="mixed" or len(rows)==1098), stats
    finally:
        resumed.close()
    return stats


if __name__ == "__main__":
    import sys, resource
    from pathlib import Path
    from oeis_learn import _native
    base = Path(sys.argv[1])
    report = execute(base, sys.argv[2])
    report['revision'] = _native.build_revision()
    child = resource.getrusage(resource.RUSAGE_CHILDREN)
    report.update(children=child.ru_utime + child.ru_stime,
                  peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    (base / "report").write_text(json.dumps(report))
