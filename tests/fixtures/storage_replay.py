"""Finite, paced inputs through real worker processes and the shared learner."""

import hashlib
import json
import time
from fixtures.drivers import drain_run
from oeis_learn.run import Run


def coordinator_inputs(directory, case):
    """Pinned successful fits, including an origin miss and a decisive late sibling."""
    from fixtures.catalog import fixture_catalog
    from fixtures.admission import proposal

    sizes = {"wide": (1000, 24), "small": (96, 24), "tail": (8, 1024), "mixed": (96, 24)}
    n, length = sizes[case]
    rows = {"A000001": [(k, k + (k == 3)) for k in range(24)]}
    requests = []
    for i in range(1, n + 1):
        shift = 0 if case == "wide" else i
        count = 1024 if case == "mixed" and i > 88 else length
        rows[f"A{i+1:06}"] = [(k, k + shift + (k == count - 1 and i % 4 == 0))
                               for k in range(count)]
        if shift:
            requests.append(proposal(i, "(program (return (add $index (param.get p0))))", [str(i)]))
    if case == "mixed":
        rows.update({f"A{1000+i:06}": [(k, k + (k == 23 and i % 4 == 0)) for k in range(24)]
                     for i in range(1000)})
        rows["A003000"] = [(k, k + (k == 11361)) for k in range(11362)]
        rows["A003001"] = [(k, k) for k in range(-50, 100, 3)]
        requests += [proposal(97), proposal(98), proposal(99, "(program (return (add $index (int 0))))")]
    if case == "wide":
        requests.append(proposal())
    for req in requests:
        req.update(run="replay", model_version=12, policy="standard", rng_ref="seed/8/" + str(req["cursor"]))
    return fixture_catalog(directory)(rows), requests


def execute(base, mode="paced"):
    root, requests = coordinator_inputs(base, "mixed")
    state = base / "state"
    schedule = [(0, 8), (.5, 16), (1., 24), (1.5, 32), (2., 64), (2., 88), (2.01, 97),
                 (2.02, 98), (2.03, 99)]
    if mode == "burst":
        schedule = [(0, end) for _, end in schedule]
    options = dict(seed=8181, fast_workers=1, solver_workers=1, check_workers=2)
    stats = {"schedule": hashlib.sha256(json.dumps((requests, schedule), sort_keys=True).encode()).hexdigest()}
    begin = time.monotonic()
    with Run(root, state, "cpu", **options) as run:
        start, cpu = time.monotonic(), time.process_time()
        run.archive.enqueue(requests[:1])
        run.advance_evaluation([])
        stats["startup"] = start - begin
        releases = [(1, 0)]
        at = 1
        queue = []
        for delay, end in schedule:
            while run.archive.defer_intake(run.archive.ledger.ready_training(), 2):
                run.poll_results(.01)
            while time.monotonic() < start + delay:
                run.poll_results(max(0, min(.01, start + delay - time.monotonic())))
            releases.append((end, time.monotonic()-start))
            run.archive.enqueue(requests[at:end])
            at = end
            run.advance_evaluation([])
            queue.append(run.archive.ledger.pending())
            if end in (32, 88):
                drain_run(run)
            if end == 32:
                t = time.monotonic()
                run.save()
                stats["routine_version"] = run.writer.version
                stats["routine"] = time.monotonic() - t
        t = time.monotonic()
        drain_run(run)
        stats["drain"] = time.monotonic() - t
        t = time.monotonic()
    stats.update(wall=time.monotonic()-start, cpu=time.process_time()-cpu, final=time.monotonic()-t, queue=queue)
    stats.update(options=options, mode=mode, offered_ids=[r["cursor"] for r in requests], releases=releases)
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
        expected = dict(resolved=1098, reused=2004, eligible=823, version=3, work_added=99,
                        work_removed=99, pending=0, pending_visible=0, failed=0)
        bad = {k: stats[k] for k in expected if stats[k] != expected[k]}
        if bad or stats["routine_version"] >= stats["version"]:
            raise ValueError(f"unexpected replay endpoint {bad} or no learning after save")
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
                  child_peak_kib=child.ru_maxrss, process=time.process_time(),
                  peak_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    (base / "report").write_text(json.dumps(report))
