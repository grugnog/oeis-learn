"""Child-only observation of TestedStore. Keep the hot path free of Torch imports."""

import os
import sqlite3
from contextlib import contextmanager
from time import monotonic_ns, thread_time_ns
from unittest.mock import patch

OPERATIONS = ("read", "write", "other")


@contextmanager
def observe(directory):
    """Use a connection factory only while this worker opens its tested cache."""
    from oeis_learn import tested

    connect = sqlite3.connect
    log = directory / f"{os.getpid()}.sql"

    class Connection(sqlite3.Connection):
        def execute(self, statement, *args, **kwargs):
            op = {"SELECT": "read", "INSERT": "write", "DELETE": "write"}.get(
                statement.lstrip().split(None, 1)[0].upper(), "other"
            )
            self.marker = code = 0
            start, cpu = monotonic_ns(), thread_time_ns()
            try:
                return super().execute(statement, *args, **kwargs)
            except sqlite3.Error as exc:
                code = getattr(exc, "sqlite_errorcode", -1)
                raise
            finally:
                wall, cost = monotonic_ns() - start, thread_time_ns() - cpu
                # Worker shutdown may use SIGKILL. Do not wait for a later
                # successful job to flush data from a failed statement.
                with log.open("a") as stream:
                    print(start, op, wall, cost, code, self.marker, file=stream)

    class Observed(tested.TestedStore):
        def __init__(self, *args, **kwargs):
            from functools import partial

            with patch.object(sqlite3, "connect", partial(connect, factory=Connection)):
                super().__init__(*args, **kwargs)

            # This temporary trigger is local to one disposable connection.
            # The first interval includes scheduling and SQL setup as well as
            # lock acquisition. The second includes the statement and commit.
            self.db.create_function("entered", 0, self.entered)
            self.db.execute(
                "CREATE TEMP TRIGGER observe_insert BEFORE INSERT ON completed "
                "BEGIN SELECT entered(); END"
            )

        def entered(self):
            self.db.marker = monotonic_ns()

    with patch.object(tested, "TestedStore", Observed):
        yield


def worker(pipe, catalog, handler, *, directory):
    # Both managers spawn a fresh interpreter and unpickle this entry point.
    from oeis_learn.workers import worker as run

    with observe(directory):
        run(pipe, catalog, handler)


def reduce_sql(directory, start):
    from ..trial_device import summary_ns

    samples = {k: [] for k in OPERATIONS}
    for path in directory.glob("*.sql"):
        for line in path.read_text().splitlines():
            at, op, wall, cpu, code, marker = line.split()
            if int(at) >= start:
                samples[op].append((int(at), int(wall), int(cpu), int(code) & 255, int(marker)))
    result = {}
    for op, rows in samples.items():
        walls = [w for _, w, *_ in rows]
        events = [(t, 1) for t, *_ in rows] + [(t + w, -1) for t, w, *_ in rows]
        peak = current = 0
        for _, delta in sorted(events):
            current += delta
            peak = max(peak, current)
        result[op] = dict(
            wall=summary_ns(walls),
            wall_ns=sum(walls),
            cpu_ns=sum(r[2] for r in rows),
            concurrent=peak,
            busy=sum(r[3] == sqlite3.SQLITE_BUSY for r in rows),
            locked=sum(r[3] == sqlite3.SQLITE_LOCKED for r in rows),
            other=sum(r[3] not in (0, sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) for r in rows),
        )
        if op == "write":
            waits = [marker - t for t, _, _, _, marker in rows if marker]
            commits = [t + w - marker for t, w, _, _, marker in rows if marker]
            result[op].update(
                before=summary_ns(waits),
                after=summary_ns(commits),
                marked_ns=sum(waits) + sum(commits),
                before_ns=sum(waits),
            )
    return result
