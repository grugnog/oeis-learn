import pytest

from oeis_learn.autoscale import StartupScaler


FREE = dict(cpu_headroom=2., minimum_available_bytes=2 << 30)


def frame(solver=0., check=0., wait=10., service=2., seconds=5.):
    return {lane: dict(seconds=seconds, busy=busy, p95_queue_ms=wait, median_service_ms=service,
                       p95_wait_ms=100., queue_end=99, failures={})
            for lane, busy in (("solver", solver), ("check", check))}


def test_warmup_sustained_pressure_cooldown_and_frozen_budget():
    a = StartupScaler(32)
    assert a.split == (2, 12, 12) and a.budget == 30
    calls = []
    for lane in ("solver", "check", "check", "solver"):
        for i in range(3):
            before = len(calls)
            a.observe(frame(**{lane: .88}), FREE, calls.append)
            assert len(calls) - before == int(i == 2)
    assert calls == ["solver", "check", "check", "solver"]
    assert a.split == (2, 14, 14)
    assert not a.settled  # last process must warm up
    a.observe(frame(.95, .95), FREE, calls.append)
    assert a.settled and a.reason == "budget"
    a.observe(frame(.95, .95), FREE, calls.append)
    assert len(calls) == 4 and a.elapsed == 65


@pytest.mark.parametrize("sample", [frame(.74, .74), frame(.95, wait=1., service=.5),
                                     frame(.98, wait=5., service=6.), frame(.99, wait=None),
                                     frame(check=None), frame(.95, service=None)])
def test_depth_or_work_already_assigned_does_not_trigger_growth(sample):
    a = StartupScaler(32)
    for _ in range(4):
        a.observe(sample, FREE, pytest.fail)
    assert a.settled and a.reason == "stable"


@pytest.mark.parametrize("missing", [dict(cpu_headroom=.99), dict(cpu_headroom=None),
                                     dict(minimum_available_bytes=None), dict(minimum_available_bytes=2**30-1)])
def test_congestion_requires_cpu_and_memory_headroom(missing):
    a = StartupScaler(4)
    assert a.split == (2, 1, 1) and a.budget == 6
    for _ in range(4):
        a.observe(frame(.9, .95), FREE | missing, pytest.fail)
    assert a.settled and a.reason == "headroom"


def test_no_chasing_alternating_bursts_or_stalled_coordinator():
    a = StartupScaler(32)
    for i in range(18):
        a.observe(frame(i % 2, 1 - i % 2), FREE, pytest.fail)
    assert a.settled and a.elapsed <= 90
    b = StartupScaler(32)
    b.observe(frame(.99, seconds=101.), FREE, pytest.fail)
    assert b.reason == "deadline"


def test_resource_failure_keeps_the_existing_split():
    def fail_start(_):
        raise OSError("too many open files")
    a = StartupScaler(32)
    for _ in range(3):
        a.observe(frame(check=.91), FREE, fail_start)
    assert a.settled and a.reason == "start_failed"
    assert "open files" in a.report()["error"]
    assert a.split == (2, 12, 12)


def test_busiest_delayed_pool_has_priority_and_growth_is_bounded():
    a = StartupScaler(64)
    calls = []
    for _ in range(18):
        a.observe(frame(.78, .96), FREE, calls.append)
    assert a.split == (2, 12, 16) and calls == ["check"] * 4
    assert a.report()["elapsed_s"] == 65
