"""Use the live Python owner as a scheduler oracle on fixed events."""

from collections import deque
from types import SimpleNamespace
from queue import SimpleQueue

from oeis_learn.workers import Workers
from oeis_learn import _native


def test_native_decisions_at_the_release_gate():
    stages = ("fast", "solver", "visible", "admit", "cross_admit", "stateful")
    lanes = ["fast", "solver", "check", "check"]
    native = _native.Scheduler()
    pool = Workers.__new__(Workers)
    pool.handler = object()
    pool.run_id = pool.timing = pool.index_path = None
    pool.ordinary_since_optional = 0
    pool.queues = {s: deque() for s in stages}
    pool.slots = [
        SimpleNamespace(
            lane=lane,
            active=deque(),
            requests=SimpleQueue(),
            stage="",
            incarnation="a",
            batch=0,
            process=SimpleNamespace(pid=42),
        )
        for lane in lanes
    ]
    for i in range(97):
        stage = stages[i % 6]
        pool.queues[stage].append(i)
        native.submit(stage, i)
    for tick in range(40):
        if tick == 3:
            lanes.append("check")
            pool.slots.append(
                SimpleNamespace(lane="check", active=deque(), requests=SimpleQueue(), stage="")
            )
        busy = [bool(s.active) for s in pool.slots]
        assignments = native.dispatch(lanes, busy, tick == 0)
        pool.dispatch(fast_only=tick == 0)
        assert assignments == [
            (i, s.stage, list(s.active)) for i, s in enumerate(pool.slots) if s.active and not busy[i]
        ]
        assert native.ordinary == pool.ordinary_since_optional
        for stage in stages:
            assert native.snapshot(stage) == list(pool.queues[stage])
        for slot in pool.slots:
            if slot.active:
                slot.active.popleft()
    assert not pool.depth()


def test_external_event_oracle_and_first_drift(tmp_path, monkeypatch):
    import pytest

    from assessment import trial_workers
    from assessment.trial_replay import compare, continuation
    from oeis_learn.native_workers import NativeWorkers

    expected = trial_workers.replay_events(Workers)
    actual = trial_workers.replay_events(NativeWorkers)
    assert compare(expected, actual) is None
    cut = next(i for i, r in enumerate(actual) if r["action"] == "snapshot")
    before, after = actual[cut : cut + 2]
    assert after["action"] == "reopen"
    assert before == dict(after, action="snapshot")
    assert before["format"] == 6 and before["fairness"] > 0
    assert before["probes"] and before["audits"] and before["reservations"]
    assert before["queues"]["fast"] == [4, 5]
    assert before["failure"] == {"cursor": 3, "stage": "fast"}
    resumed = actual[cut + 2 :]
    first = next(r for r in resumed if r["action"] == "dispatch")
    assert first["assignments"][0] == ("fast", "fast", [4, 5])
    assert first["assignments"][1][1] == "stateful"
    cross = next(r for r in resumed if r["assignments"][2][1] == "cross_admit")
    assert cross["fairness"] == 0 and cross["reservations"]
    assert not any(resumed[-1][k] for k in ("depth", "reservations", "probes", "audits"))
    buffered, fresh = [r for r in resumed if r["action"] in ("buffered", "fresh")]
    assert before["submitted"] < buffered["submitted"] < fresh["submitted"]
    for field in ("optimizer_steps", "version"):
        assert before["model"][field] < buffered["model"][field] < fresh["model"][field]
    for field in ("optimizer_sha256", "learning_rng_sha256", "search_rng_sha256"):
        assert len({r["model"][field] for r in (before, buffered, fresh)}) == 3
    assert before["model"]["torch_rng_sha256"] != fresh["model"]["torch_rng_sha256"]
    assert set(before["credit"]) < set(fresh["credit"])
    assert len(set(fresh["credit"])) == len(fresh["credit"]) < len(fresh["callbacks"])

    # Run the controller's real comparator on a reordered callback and duplicate
    # discovery, both after reopening. Retain the private case under its digest.
    tapes = {Workers: expected[cut + 2 :]}
    monkeypatch.setattr(trial_workers, "replay_events", lambda manager, path: tapes[manager])
    i = next(i for i, r in enumerate(resumed) if len(r["callbacks"]) > 1)
    for tick, field, replacement in (
        (i, "callbacks", resumed[i]["callbacks"][::-1]),
        (len(resumed) - 1, "credit", fresh["credit"] + fresh["credit"][:1]),
    ):
        changed = resumed.copy()
        changed[tick] = dict(resumed[tick], **{field: replacement})
        tapes[NativeWorkers] = changed
        with pytest.raises(ValueError, match=rf"worker drift at \[{tick}\]\.{field}") as exc:
            continuation(tmp_path)
        (case,) = [p for p in tmp_path.iterdir() if p.name in str(exc.value)]
        assert len(case.name) == 64 and case.is_file()


def test_stale_slot_with_reused_pid_has_no_credit():
    import pytest

    s = _native.Scheduler()
    i = s.open(101, "solver")
    s.submit_many("solver", [0, 1])
    s.assign(i, 101, "solver", [0, 1])
    assert s.take(i, 101, 1) == [0]
    s.retire(i, 101)
    assert s.open(102, "solver") == i
    with pytest.raises(ValueError):
        s.take(i, 101, 1)
    assert s.pending(["solver"]) == [("solver", 1)]
