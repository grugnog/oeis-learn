"""Inspect waiting jobs and supply deterministic worker replies in tests."""

from itertools import batched

from oeis_learn.handoffs import LANES


def waiting(pool, stage):
    return [pool.jobs[key] for key in pool.scheduler.snapshot(stage)]


def take_handles(pool, stage, count):
    """Claim and complete a queue prefix without sending it to a child."""
    seat = next(s.active for s in pool.slots if s.lane == LANES[stage] and not s.active)
    keys = pool.scheduler.snapshot(stage)[:count]
    assert len(keys) == count
    done = []
    for batch in batched(keys, 8):
        pool.scheduler.assign(seat.index, seat.token, stage, list(batch))
        done.extend(pool.scheduler.complete(seat.index, seat.token) for _ in batch)
    return done


def take_job(pool, stage):
    key, = take_handles(pool, stage, 1)
    return pool.jobs.pop(key)
