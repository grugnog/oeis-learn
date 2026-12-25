"""One isolated check seat, one committed lease per poll, no learner.

Use a fresh output directory for every run. Verify each result against direct
single-recipient WASM outside the measured interval. The interrupted run
discards one complete but unpublished reply and replaces its process.
"""
import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import resource
import time

from fixtures.admission import proposal
from fixtures.catalog import fixture_catalog
from oeis_learn import _native
from oeis_learn.evaluation import FittedReplay
from oeis_learn.workers import Workers
from replay import digest, verify


def inputs(base, small):
    n, late = (2, 703) if small else (8, 11_362)
    rows = {"A000001": [(k, k + int(k == 3)) for k in range(24)],
            "A000002": [(k, k + 1) for k in range(-7, 17)],
            "A000003": [(k, k + 1 + (k == late - 1)) for k in range(late)]}
    for i in range(2, n + 1):
        count = 520 if small else 1024
        rows[f"A{i+2:06d}"] = [(k, k + i + (k == count - 1 and i % 4 == 0)) for k in range(count)]
    fits = [proposal(i, "(program (return (add $index (param.get p0))))", [str(i)])
            for i in range(1, n + 1)]
    return fixture_catalog(base)(rows), fits, late, digest([rows, fits])


def children_cpu():
    usage = resource.getrusage(resource.RUSAGE_CHILDREN)
    return usage.ru_utime + usage.ru_stime


def run(root, policy, interrupted, small):
    catalog, fits, late, identity = inputs(root, small)
    limit = 256 if policy == "adaptive" else int(policy)
    stats, sizes, stages, counts = Counter(), Counter(), Counter(), Counter()
    returned = {}
    started = time.monotonic_ns()
    with FittedReplay(catalog, root / "state", slice_limit=limit) as session:
        session.ledger._adaptive = policy == "adaptive"
        child = children_cpu()
        with closing(Workers(str(catalog), fast_workers=1, solver_workers=1, check_workers=1)) as pool:
            begin = time.monotonic_ns()
            cpu = time.process_time_ns()
            stats["setup_ns"] = begin - started
            assert session.enqueue(fits) == len(fits)
            while True:
                lease = session.claim("check")
                if lease is None:
                    break
                assert lease.allowance == 1
                work = lease.work_id
                stages[lease.queue] += 1
                sizes[lease.limit] += 1
                counts[work] += lease.queue == "check"
                if work in returned:
                    wall, ordinal = returned[work]
                    stats["longest_gap_ns"] = max(stats["longest_gap_ns"], time.monotonic_ns() - wall)
                    stats["most_intervening_claims"] = max(stats["most_intervening_claims"],
                                                          stats["replies"] - ordinal)
                sent = time.monotonic_ns()
                session._send_leases(pool, [lease])
                replies = []
                while not replies:
                    replies = pool.poll(.1)
                (stage, job, result, failure), = replies
                assert stage == "evaluation" and not failure and job["lease"] == lease
                ready = time.monotonic_ns()
                stats["longest_reply_ns"] = max(stats["longest_reply_ns"], ready - sent)
                stats["replies"] += 1
                if (interrupted and counts[work] == 2 and lease.queue == "check"
                        and "lost_limit" not in stats):
                    stats.update(lost_limit=lease.limit, lost_dispatch_ns=ready - sent)
                    session.complete(job, None, "worker_failure")
                    prior = session.ledger.get(work)
                    assert prior.cursor == lease.cursor and prior.results == lease.results
                    assert prior.limit == max(1, lease.limit // 2)
                    # Discard the uncommitted reply and reap its sender. The
                    # next lease must start at the last committed position.
                    cancel = time.monotonic_ns()
                    assert not pool.cancel(2)
                    stats["replacement_ns"] = time.monotonic_ns() - cancel
                else:
                    session.complete_batch([(job, result)])
                returned[work] = (time.monotonic_ns(), stats["replies"])
                if "short_ns" not in stats:
                    short, long_result = session.db.execute("""
                        SELECT EXISTS(SELECT 1 FROM current_support WHERE entry='A000002'),
                               EXISTS(SELECT 1 FROM recipient_verdicts WHERE entry='A000003')
                    """).fetchone()
                    if short:
                        assert not long_result
                        stats["short_ns"] = time.monotonic_ns() - begin
                        stats["short_reply"] = stats["replies"]
            stats["drain_ns"] = time.monotonic_ns() - begin
            stats["owner_cpu_ns"] = time.process_time_ns() - cpu
            stats["worker_service_ns"] = pool.occupancy()["pools"]["check"]["service_ns"]
        stats["close_ns"] = time.monotonic_ns() - begin - stats["drain_ns"]
        stats["children_cpu_ns"] = int((children_cpu() - child) * 1e9)
        assert ("lost_limit" in stats) == interrupted
        assert "short_reply" in stats and not session.ledger.pending()
        if policy == "adaptive":
            assert sizes[512], sizes
        summary = session.stats()
        assert summary["work_added"] == summary["work_removed"] == len(fits)
        assert summary["bytes"] == summary["active_bytes"] == 0
        result, = session.db.execute("SELECT result FROM recipient_verdicts WHERE entry='A000003'").fetchone()
        mismatch = json.loads(result)
        assert mismatch["matched"] == mismatch["first_failure"]["ordinal"] == late - 1
        verify(session.db, catalog)
        receipts = session.db.execute("SELECT entry,evaluation,digest FROM recipient_verdicts ORDER BY 1,2").fetchall()
        assert len(receipts) == len(fits) + 1
        if small:
            stats = {k: v for k, v in stats.items() if not k.endswith("_ns")}
        return dict(policy=policy, interrupted=interrupted, inputs=identity, receipts=digest(receipts),
                    publication=digest(session.publisher.verify()), stages=stages,
                    selected={str(k): v for k, v in sizes.items()}, stats=stats,
                    outcome={k: summary[k] for k in ("pairs", "guest_calls", "checked", "work_added",
                                                     "work_removed", "slices", "pending", "bytes")},
                    oracle_recipients=len(receipts), matched=mismatch["matched"],
                    revision=_native.build_revision())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("policy", choices=("64", "256", "512", "adaptive"))
    parser.add_argument("--interrupt", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    root = args.directory.resolve()
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    result = run(root, args.policy, args.interrupt, args.verify)
    partial = root / "trial.partial"
    partial.write_text(json.dumps(result, sort_keys=True))
    partial.replace(root / "trial.json")
    print(json.dumps(result, sort_keys=True))
