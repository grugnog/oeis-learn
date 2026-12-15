"""Exercise normal training with a real resource regression from the G52 study."""

from contextlib import closing

from oeis_learn.rewrite_metrics import RewriteMetrics
from oeis_learn.run import Run
from oeis_learn.state import saved_status

# A015936, G52 audit 6ab8d8. At index 1226 only the proposed program runs out of fuel.
PROGRAM = (
    "(program (local $b0 bigint) (local $c0 control) (set $b0 (to_bigint (select "
    "(le (to_bigint (to_control (get $b0))) (int 1)) (control 1) (to_control (select "
    "(le (int 1) (select (false) (select (eq (int 1) (int 1)) $index (to_bigint (control 0))) "
    "(select (true) (add $index $index) (int 1)))) (int 0) (int 1)))))) "
    "(loop $c0 (to_control $index) (set $b0 (add (mul (sub $index (int 1)) (sub (int 0) "
    "(get $b0))) (to_bigint (control 1))))) (return (int 1)))"
)


def test_breakdown_and_denominators():
    counts = RewriteMetrics()

    def record(disposition, left, right, mode="fresh"):
        pair = [{"outcome": left}, {"outcome": right}] if left else None
        counts.observe(dict(disposition=disposition, trace=["branch", "compare", "branch"],
                            comparison=dict(first_difference=pair), coverage=dict(mode=mode)))

    record("agreement", None, None)
    record("improvement", None, None)
    record("rejected", "value", "value", "reused")
    record("rejected", "value", "invalid_operation")
    record("inconclusive", "fuel_exhausted", "memory_exhausted")
    record("inconclusive", "worker_failure", "value")
    counts.observe(dict(disposition="inconclusive", retry=True, detail="comparison worker interrupted"))
    counts.observe(dict(disposition="identical", trace=[], declined=["cost"]))
    counts.observe(dict(disposition="unchecked"))
    stats = counts.snapshot(7)
    assert stats["attempts"] == 7 and stats["comparisons"] == 6
    assert stats["fresh"] == 5 and stats["reused"] == 1
    assert stats["rejected"] == 2 and stats["inconclusive"] == 3 and stats["retryable"] == 1
    assert stats["alerts"] == dict(numeric_disagreement=1, resource_exhaustion=1)
    assert stats["by_reason"] == dict(numeric_disagreement=1, dual_exhaustion=1, worker_failure=1,
                                     worker_interrupted=1, value_to_invalid_operation=1)
    assert stats["by_rule"]["unattributed"]["attempts"] == 1
    rule = stats["by_rule"]["branch"]
    assert rule == stats["by_rule"]["compare"]
    assert rule["comparisons"] == 6 and rule["rejected"] == 2 and rule["inconclusive"] == 2
    assert "worker_interrupted" not in rule["by_reason"]


def test_live_rejection_save_and_restart(catalog, tmp_path):
    root = catalog({"A015936": [(i, 1) for i in range(24)] + [(1226, 1)]})
    state = tmp_path / "state"
    with closing(Run(root, state, "cpu")) as run:
        prompt, = run.page()
        run.submit(prompt, PROGRAM)
        run.drain()
        live = run.progress()["pending_rewrite_metrics"]
        assert live["generation"] == live["comparisons"] == live["rejected"] == 1
        assert live["alerts"] == dict(numeric_disagreement=0, resource_exhaustion=1)
        assert live["by_reason"] == {"value_to_fuel_exhausted": 1}
        assert live["by_rule"]["select"]["rejected"] == 1
        assert saved_status(state)["save_generation"] is None
        run.save()
        status = saved_status(state)
        assert status["rewrite_metrics"] == live
        assert "pending_rewrite_metrics" not in status
        assert saved_status(state, "A015936")["first_solution"]["structure"] == PROGRAM
        assert run.progress()["pending_rewrite_metrics"]["attempts"] == 0
    with Run(root, state, "cpu") as resumed:
        assert resumed.progress()["rewrite_metrics"] == live
        assert resumed.progress()["pending_rewrite_metrics"]["generation"] == 2
    assert saved_status(state)["rewrite_metrics"]["rejected"] == 0
