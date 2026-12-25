"""Exercise the retained controls without treating test timing as a measurement."""

from replay import Unit
import scheduling


def test_repeat_control_resets_all_execution_and_verdict_tiers():
    unit = Unit("multi-hit", 1, ("owner", "no-cache", "spill"))
    for arm in unit.order:
        trial = scheduling.execute(unit, arm)
        assert trial.outcomes == trial.expected
        work = trial.work
        cold, warm = work["cold"], work["warm"]
        assert cold["checked"] == warm["checked"] == 98
        assert cold["guest_calls"] > 0
        if arm == "no-cache":
            assert cold["guest_calls"] == warm["guest_calls"]
            assert cold["pairs"] == warm["pairs"] and not warm.get("reused")
        else:
            assert warm["reused"] == 98 and not warm.get("guest_calls")
        if arm == "spill":
            assert work["staged_bytes"] == cold["spill_bytes"] + warm["spill_bytes"] > 0
        else:
            assert not work["staged_bytes"]


def test_arrival_controls_include_waiting_inputs_and_drain_qualified_siblings():
    import arrivals

    schedules = arrivals.panel(count=12)
    assert len(schedules) == 8
    assert set(s.cache for s in schedules.values()) == {"cold", "warm"}
    for cache in ("cold", "warm"):
        name = "burst-" + cache
        unit = Unit(name, 1, arrivals.ARMS)
        trace = schedules[name]
        results = []
        for arm in unit.order:
            with arrivals.Trial(trace, unit.seed, arm, capacity=4) as trial:
                result = trial.execute()
            results.append(result)
            assert result.outcomes == result.expected
            assert result.outcomes["accepted"] == 12 and result.outcomes["parked"] == 2
            series = result.work["samples"]
            assert series[0]["external"] == 12 and series[0]["accepted"] == 0
            assert result.work["backlog_at_last_release"] == result.work["external_at_last_release"] == 12
            assert any(row["pressured"] and row["external"] for row in series)
            assert all(row["backlog"] == row["offered"] - row["completed"] - row["parked"]
                       for row in series)
            assert series[-1]["backlog"] == 0 and series[-1]["parked"] == 2
            assert result.work["drain_ns"] == result.work["elapsed_ns"]
            assert result.work["oldest_ns"] == max(row["oldest_ns"] for row in series)
        assert results[0].outcomes == results[1].outcomes
