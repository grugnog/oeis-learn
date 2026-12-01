import json

from oeis_learn import _native
from oeis_learn.run import Run
from oeis_learn.state import replay, saved_status

IDENTITY = "(program (return $index))"
ZERO = "(program (return (int 0)))"
ONE = "(program (return (int 1)))"


def test_history_at_decode_parent_handoff_and_duplicate_coverage(catalog, tmp_path, monkeypatch):
    terms = [(i, i) for i in range(100)]
    root = catalog({"A000001": terms, "A000002": terms})
    dest = tmp_path / "state"
    with Run(root, dest, "cpu", seed=3) as run:
        a, b = run.page()
        run.submit(a, ZERO, source="independent")
        run.submit(b, ZERO, source="independent")
        run.drain(learn=False)
        monkeypatch.setattr(run.writer, "sample", lambda *_: [IDENTITY, IDENTITY])
        run.decode_pages()
        for prompt in (a, b):
            parent = run.parents[prompt["entry"]].winner
            run.submit(prompt, ONE, source="edit",
                       tags=run.child_origin("expression_mutation", prompt["entry"], parent))
        run.drain(learn=False)
        assert run.tags.milestones[a["entry"]]["expression_mutation"]["milestone"] == "new_position"
        assert set(run.decoded_history[a["entry"]]) == {"independent"}
        run.submit(a, ONE, source="model")
        run.drain(learn=False)
        assert "model" not in run.tags.milestones[a["entry"]]
        # A producer that consumes a selected prefix has an actual parent.
        parent = run.parents[b["entry"]].by_position[1]
        produced = parent["structure"].split("(int 1)")[0] + "$index))"
        run.submit(b, produced, source="model", tags=run.child_origin("model", b["entry"], parent))
        run.drain(learn=False)
        run.batch()
        run.drain(learn=False)
    first = saved_status(dest, a["entry"])["first_solution"]
    assert first["operation"] == "model" and first["parents"] == [] and first["parent"] is None
    assert set(first["earlier"]) == {"independent"}
    inherited = saved_status(dest, b["entry"])["first_solution"]
    assert inherited["parents"] == ["expression_mutation", "independent"]
    assert set(inherited["earlier"]) == set(inherited["parents"])
    assert inherited["parent"]["entry"] == b["entry"]
    with Run(root, dest, "cpu") as run:
        run.submit(b, IDENTITY, source="independent")
        run.submit(b, "(program (return (add $index (int 0))))", source="independent")
        run.drain()
        counts = run.progress()["strategy_metrics"]["by_strategy"]
        assert counts["model"]["first_full"] == 2
        assert counts["expression_mutation"]["parent_full"] == 1
        assert counts["independent"]["contributed_full"] == 1
        assert counts["independent"]["earlier_full"] == 2
        assert counts["independent"]["full_coverage"] >= 1
        assert counts["model"]["hits_20"] >= 2
    assert saved_status(dest, b["entry"])["first_solution"] == inherited
    assert all(row["outcome"] == "pass" for row in replay(root, dest, b["entry"]))
