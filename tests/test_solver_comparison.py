import json
from zipfile import ZipFile

import pytest

from assessment.solver import compare


def fixture(path):
    square = "(program (return (mul (param.get p0) (param.get p0))))"
    case = dict(
        id="a" * 64, group=1, structure=square, terms=[["-1", "9"], ["1", "9"]], subset=[0, 1]
    )
    req = dict(case, id="b" * 64, assigned=True, retry=True, skipped=False, subset=[0])
    rows = dict(
        format="visible-007-v1",
        population=dict(
            incoming=3, sampled=3, without_parameters=1, capacity_skips=1, distinct_templates=1
        ),
        archive=[case],
        extra=[dict(case, id="d" * 64)],
        requests=[req, dict(req, id="c" * 64, assigned=False, retry=False, skipped=True)],
    )
    dump(path, rows)
    return rows


def dump(path, rows):
    with ZipFile(path, "w") as z:
        z.writestr("visible.json", json.dumps(rows))


def test_only_visible_inputs_and_cohorts(tmp_path):
    path = tmp_path / "panel.zip"
    fixture(path)
    groups = compare.load(path)
    assert [len(groups[k]) for k in ("archive", "pilot", "requests")] == [1, 0, 2]
    assert groups["requests"][0]["subset"] == [0]
    assert groups["archive"][0]["known"]
    assert not groups["requests"][0]["known"]
    for field, value in [
        ("subset", [1, 0]),
        ("terms", []),
        ("assigned", 1),
        ("assignment", ["-3"]),
        ("id", "a" * 64),
    ]:
        original = fixture(path)
        original["requests"][0][field] = value
        dump(path, original)
        with pytest.raises(ValueError):
            compare.load(path)


def test_on_disk_comparison_protects_prior_results_and_limits_disclosure(tmp_path):
    pytest.importorskip("cvc5")
    from oeis_learn import _native

    if not hasattr(_native, "trial_fit"):
        pytest.skip("trial extension required")
    path = tmp_path / "panel.zip"
    root = tmp_path / "study"
    fixture(path)
    result = compare.run(path, root, orders=1)
    assert compare.run(path, root, orders=1) == result
    for label in ("requests", "assigned", "archive"):
        assert len(result[label]) == 1
        panel = result[label][0]["arms"]
        assert len(panel) == 6
        assert panel["cv100_z3"]["calls"]["cvc5"] == panel["reference"]["engine_calls"]
    assert result["assigned"][0]["arms"]["reference"]["n"] == 1
    assert result["requests"][0]["arms"]["reference"]["n"] == 2
    assert result["requests"][0]["arms"]["reference"]["retries"]["n"] == 1
    text = json.dumps(result)
    assert "(param.get " not in text and "a" * 64 not in text
    assert json.loads((root / "summary.json").read_bytes()) == result
    with pytest.raises(ValueError, match="incompatible"):
        compare.run(path, root, orders=2)


def test_costs_include_exhaustion_and_recovered_calls():
    rows = [
        dict(
            status="verified",
            service_ns=10,
            stages=[
                dict(
                    mode="policy",
                    calls=2,
                    attempts=[
                        dict(engine="cvc5", calls=1, outcome="timeout", ns=5, overrun_ns=1),
                        dict(engine="z3", calls=1, outcome="fitted", ns=4, overrun_ns=0),
                    ],
                )
            ],
        ),
        dict(
            status="inconsistent",
            service_ns=8,
            stages=[dict(mode="z3", calls=1, outcome="inconsistent", ns=6)],
        ),
    ]
    result = compare.engines(rows)
    assert result["calls"] == {"z3": 2, "cvc5": 1}
    assert result["overruns"] == 1 and result["rescued"] == 1
    assert result["second_attempts"] == 1 and result["nonwin_service_ns"] == 8
