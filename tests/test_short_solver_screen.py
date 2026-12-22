"""Compatibility checks for archived solver comparisons."""

import json
import runpy

import pytest

from assessment.short import report
from assessment.solver import qualification


def test_historical_solver_schedule():
    arms = report.schedule("combined", compare_solvers=True)["arms"]
    assert len(arms) == 17
    assert [a["kind"] for a in arms[:2]] == ["capture", "qualification"]
    assert [a["variant"] for a in arms[2:]] == list("AABEFJHIIHJFEBA")
    for a in arms[2:]:
        assert (a["solver"] == "cv100_z3") == (a["variant"] == "J")
        if a["variant"] in "FJ":
            assert (a["manager"], a["runtime"], a["split"]) == ("rust", "pooled", [2, 12, 12])
    old = report.schedule("combined")
    assert "compare_solvers" not in old and all("solver" not in a for a in old["arms"])


def test_qualification_and_capture_must_share_opening_and_identity(tmp_path):
    path = tmp_path / "review.zip"
    plan = report.schedule("combined", compare_solvers=True)
    capture = dict(
        signature="a" * 64, metrics=dict(opening="c" * 64, assignments=1, retries=0, pages=256)
    )
    rows = [dict(name="capture", metrics=capture)]
    review = report.write(path, "e" * 64, plan, rows, False, "f" * 40)
    assert not review["complete"] and report.read(path) == review
    with pytest.raises(ValueError, match="qualification"):
        report.write(
            path, "e" * 64, plan, rows + [dict(name="qualification", metrics=None)], False, "f" * 40
        )
    rows.append(
        dict(
            name="qualification",
            metrics=dict(opening="b" * 64, signature=capture["signature"], engines=report.ENGINES),
        )
    )
    with pytest.raises(ValueError, match="capture"):
        report.write(path, "e" * 64, plan, rows, True, "f" * 40)
    rows[-1]["metrics"].update(opening="c" * 64)
    with pytest.raises(ValueError, match="qualification"):
        report.write(path, "e" * 64, plan, rows, True, "f" * 40)
    rows[-1]["metrics"].update(opening="c" * 64, signature="d" * 64)
    with pytest.raises(ValueError, match="capture"):
        report.write(path, "e" * 64, plan, rows, True, "f" * 40)


def test_qualification_end_to_end_preserves_hidden_checks_and_resume(catalog, tmp_path, capsys):
    from oeis_learn import _native

    pytest.importorskip("cvc5")
    if not hasattr(_native, "trial_fit"):
        pytest.skip("requires the trial extension")
    db = catalog({"A000001": [(i, 4) for i in range(-8, 32)]})
    reader = _native.CatalogReader(str(db))
    request = dict(
        **json.loads(reader.prompt("A000001")),
        id=0,
        parent=None,
        skipped=False,
        structure="(program (return (mul (param.get p0) (param.get p0))))",
        subset=[0],
        attempts={"solver": 1},
    )
    opened = "c" * 64
    data = dict(
        opening=opened,
        revision=reader.revision,
        fitting=dict(assignment_ids=[0], requests=[request]),
    )
    signature = "a" * 64

    def run():
        return dict(
            signature=signature,
            opening=opened,
            engines=report.ENGINES.copy(),
            result=qualification.run(data, db, tmp_path / "replay"),
        )

    metrics = run()
    assert run() == metrics
    for arm in metrics["result"]["arms"].values():
        assert arm["eligible"] == arm["full"] == 1
    assert metrics["result"]["paired"]["both"] == 1
    assert "A000001" not in json.dumps(metrics)
    capture = dict(
        signature=signature, metrics=dict(opening=opened, assignments=1, retries=0, pages=256)
    )
    rows = [dict(name="capture", metrics=capture), dict(name="qualification", metrics=metrics)]
    dest = tmp_path / "review.zip"
    plan = report.schedule("combined", compare_solvers=True)
    report.write(dest, "e" * 64, plan, rows, True, "f" * 40)
    cli = runpy.run_path("scripts/benchmark-007.py")
    cli["describe"](report.read(dest))
    assert "1/1" in capsys.readouterr().out
    metrics["raw_data"] = "unexpected"
    with pytest.raises(ValueError, match="qualification"):
        report.write(dest, "e" * 64, plan, rows, True, "f" * 40)
    del metrics["raw_data"]
    metrics["engines"]["cvc5"] = "other"
    with pytest.raises(ValueError, match="engine"):
        report.write(dest, "e" * 64, plan, rows, True, "f" * 40)


def test_validate_activity_rejects_unsubstantiated_counts():
    counts = dict(
        completed=2,
        cvc5_calls=1,
        fallbacks=1,
        z3_calls=1,
        rescued=1,
        cvc5_overruns=0,
        outcomes={"fitted": 1, "unsupported": 1},
    )
    row = dict(
        solver="cv100_z3",
        stages={"solver": {"completed": 2, "failed": 0}},
        solver_activity=counts,
    )
    report.validate_activity(row)
    for key, value in (
        ("completed", 1),
        ("cvc5_calls", 3),
        ("cvc5_calls", True),
        ("fallbacks", 0),
        ("rescued", 2),
        ("z3_calls", -1),
        ("outcomes", {"unknown": 2}),
        ("outcomes", {}),
    ):
        with pytest.raises(ValueError):
            report.validate_activity(dict(row, solver_activity=dict(counts, **{key: value})))
    with pytest.raises(ValueError):
        report.validate_activity(dict(row, solver="z3"))
    with pytest.raises(ValueError):
        report.validate_activity(dict(solver="cv100_z3"))
    report.validate_activity(dict(solver="z3"))
