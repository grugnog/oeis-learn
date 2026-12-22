"""One opt-in workstation run for application throughput and matched qualification."""

import json
import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

from assessment.short import guest, host, report


def test_compare_solvers_is_opt_in_and_adds_one_matched_live_variant():
    cli = runpy.run_path("scripts/benchmark-007.py")
    args = cli["parse"](["combined", "--compare-solvers"])
    assert args.output == Path.home() / "oeis-007-combined-solvers"
    assert (
        cli["parse"](["combined", "--compare-solvers", "--output", "trial"]).output
        == Path("trial").absolute()
    )
    with pytest.raises(ValueError):
        report.schedule("hip", compare_solvers=True)
    arms = report.schedule(args.mode, compare_solvers=args.compare_solvers)["arms"]
    assert len(arms) == 17
    assert [a["kind"] for a in arms[:2]] == ["capture", "qualification"]
    assert [a["variant"] for a in arms[2:]] == list("AABEFJHIIHJFEBA")
    for a in arms[2:]:
        assert (a["solver"] == "cv100_z3") == (a["variant"] == "J")
        if a["variant"] in "FJ":
            assert (a["manager"], a["runtime"], a["split"]) == ("rust", "pooled", [2, 12, 12])
    old = report.schedule("combined")
    assert "compare_solvers" not in old and all("solver" not in a for a in old["arms"])
    original = Path("Dockerfile").read_text()
    image = host.recipe(original, "combined-solvers")
    assert host.CVC5 in image and "--require-hashes" in image and "FROM rocm" in image
    assert "cvc5==" not in host.recipe(original, "combined")


def test_qualification_receives_only_readonly_catalog_capture_and_private_replay(
    tmp_path, monkeypatch
):
    source = SimpleNamespace(root=tmp_path, catalog=tmp_path / "catalog")
    current = SimpleNamespace(path=tmp_path / "attempt")
    current.path.mkdir()
    task = {"arm": {"name": "qualification", "kind": "qualification"}}
    capture = tmp_path / "cases.json"

    def emulate(cmd, path, progress):
        assert "--network=none" in cmd and "--device" not in cmd
        assert not any(":/clone:" in arg for arg in cmd)
        assert f"{source.catalog}:/catalog:ro" in cmd
        assert f"{capture}:/cases.json:ro" in cmd
        assert f"{tmp_path}/replay/qualification:/replay:rw" in cmd
        host.write_json(
            path / "result/measurement.json", dict(task=host.digest(task), metrics={"n": 1})
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host, "run_guest", emulate)
    progress = SimpleNamespace(show=lambda *_: None)
    assert host.guest(
        source, "image", Path("/dev/render"), progress, current, task, None, capture
    ) == {"n": 1}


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
    inputs = tmp_path / "cases.json"
    host.write_json(
        inputs,
        dict(
            opening=opened,
            revision=reader.revision,
            fitting=dict(assignment_ids=[0], requests=[request]),
        ),
    )
    task = dict(cases=host.file_digest(inputs), opening=opened)

    def run():
        return guest.qualify(task, inputs, db, tmp_path / "replay")

    metrics = run()
    assert run() == metrics
    for arm in metrics["result"]["arms"].values():
        assert arm["eligible"] == arm["full"] == 1
    assert metrics["result"]["paired"]["both"] == 1
    assert "A000001" not in json.dumps(metrics)
    capture = dict(
        signature=task["cases"], metrics=dict(opening=opened, assignments=1, retries=0, pages=256)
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
    task["opening"] = "a" * 64
    with pytest.raises(ValueError, match="opening"):
        run()
