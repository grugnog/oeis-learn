from contextlib import closing
import pytest
from oeis_learn.native_workers import NativeWorkers
from oeis_learn.workers import Workers
from oeis_learn.timing import CoordinatorTiming
from worker_fixture import handle
from test_worker_transport import run_jobs


@pytest.mark.parametrize("mode", [False, True, "summary"])
@pytest.mark.parametrize("observed", [False, True])
def test_candidate_reports(mode, observed, monkeypatch):
    if observed:
        monkeypatch.setenv("OEIS_HANDOFF_METRICS", "1")

    def oracle(cls):
        timing = CoordinatorTiming(mode)
        with closing(cls(None, handler=handle, timing=timing)) as pool:
            for i in range(18):
                pool.submit(
                    ("fast", "solver", "visible")[i % 3], dict(cursor=i, block=False)
                )
            out = sorted(run_jobs(pool), key=lambda row: row[2])
            if mode and observed:
                handoffs = timing.handoffs.snapshot(pool)
                assert {r["stage"] for r in handoffs["recent"]} == {
                    "fast",
                    "solver",
                    "visible",
                }
            return (
                out,
                {k: v for k, v in pool.flow.items() if not k.endswith("_ns")},
                set(pool.occupancy()["pools"]),
            )

    assert oracle(Workers) == oracle(NativeWorkers)
