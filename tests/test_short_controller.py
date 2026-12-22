"""Operator contract for short, supplemental screens."""

import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from assessment.short import host, report


def test_frozen_schedule_and_order_controls():
    plan = report.schedule("hip", pages=12000)
    arms = plan["arms"]
    app = [a for a in arms if a["kind"] == "application"]
    assert len(app) == 17
    assert [a["variant"] for a in app if a["block"] == 1] == list("ABCDEFGH")
    assert [a["variant"] for a in app if a["block"] == 2] == list("HGFEDCBA")
    assert {tuple(a["split"]) for a in app} == {(2, 12, 12), (2, 12, 14)}
    assert {a["warmup"] for a in app} == {1200}
    assert {a["kind"] for a in arms if a.get("pressure")} == {
        "admission",
        "cache",
        "allocation",
        "compilation",
    }
    assert len({a["name"] for a in arms}) == len(arms)
    assert [a["kind"] for a in report.schedule("solver")["arms"]] == ["archive"]
    with pytest.raises(ValueError):
        report.schedule("hip", pages=0)


def test_temporary_trial_builds():
    original = Path("Dockerfile").read_text()
    for mode in ("hip", "solver"):
        data = host.recipe(original, mode)
        assert data.count("maturin build --features pyo3,cache-trial") == 2
        assert ("cvc5==" in data) == (mode == "solver")
        assert ("FROM rocm" in data) == (mode == "hip")
    with pytest.raises(ValueError):
        host.recipe("FROM scratch", "hip")


def test_archive_is_aggregate_only_and_recomputes(tmp_path):
    plan = report.schedule("solver")
    row = dict(
        name="archive",
        attempt=1,
        wall_s=1.0,
        metrics=dict(population=dict(sampled=5), result=None),
    )
    path = tmp_path / "review.zip"
    review = report.write(path, "f" * 64, plan, [row], True, "e" * 40)
    assert report.read(path) == review and review["complete"]
    with ZipFile(path) as z:
        data = json.loads(z.read("measurements.json"))
    row["metrics"]["structure"] = "private"
    with pytest.raises(ValueError):
        report.write(path, "f" * 64, plan, [row], True, "e" * 40)
    data["rows"][0]["metrics"]["population"]["sampled"] += 1
    with ZipFile(path, "w") as z:
        z.writestr("measurements.json", json.dumps(data))
    with pytest.raises(ValueError):
        report.read(path)


def test_resume_validates_private_artifacts_and_keys(tmp_path):
    def exercise(attempt):
        (attempt.path / "data").write_text("private")
        called.append(attempt.number)
        return {"counter": 1}

    called = []
    for _ in range(2):
        row, path = host.attempt(tmp_path, "capture", "key", exercise)
        assert row["metrics"] == {"counter": 1}
    assert called == [1]
    (path / "data").write_text("unexpected")
    with pytest.raises(ValueError, match="receipt"):
        host.attempt(tmp_path, "capture", "key", exercise)
    with pytest.raises(ValueError, match="receipt"):
        host.attempt(tmp_path, "capture", "other", exercise)
    assert called == [1]


def test_interruption_can_resume(tmp_path):
    def interrupt(a):
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        host.attempt(tmp_path, "test", "key", interrupt)
    row, _ = host.attempt(tmp_path, "test", "key", lambda a: dict(ok=True))
    assert row["attempt"] == 2


def test_application_contrasts_and_mismatched_work():
    arms = [a for a in report.schedule("hip")["arms"] if a["kind"] == "application"]
    data = {}
    for a in arms:
        data[a["name"]] = dict(
            ns=10**9,
            proposals=100 if a["manager"] == "python" else 120,
            completed=191,
            optimizer_steps=1,
            pages=a["pages"],
            worker_failures=0,
            replacements=0,
            stages={"fast": dict(residual=0, opening=2, closing=3)},
        )
    results = report.compare(arms, data)
    assert results["B/A"]["submissions_per_s_gain"] == pytest.approx([0.2, 0.2])
    assert results["B/A"]["pending_change"] == [1, 1]
    data[arms[-1]["name"]]["pages"] += 1
    with pytest.raises(ValueError, match="work"):
        report.compare(arms, data)


def test_solver_controller_owns_copy_rechecks_and_reuses(tmp_path, monkeypatch):
    from types import SimpleNamespace

    state, root = tmp_path / "state", tmp_path / "results"
    state.mkdir()
    (state / "history").mkdir()
    (state / "archive.sqlite").write_bytes(b"sealed")
    (state / "history/lineage.sqlite").write_bytes(b"history")
    (state / "writer.lock").touch()
    monkeypatch.setattr(host, "git", lambda *a: "" if a[0] == "status" else "a" * 40)
    monkeypatch.setattr(
        host,
        "checkpoint",
        lambda state: {
            "generation": 1,
            "digest": "b" * 64,
            "status": dict(
                run_id="trial",
                model_version=12,
                compact_weights_sha256="0" * 64,
                catalog_revision="fixed",
            ),
        },
    )
    monkeypatch.setattr(host, "build", lambda *a: "sha256:" + "c" * 64)
    calls = []

    def emulate(cmd, path, progress):
        assert "--network=none" in cmd and "--device" not in cmd
        (clone,) = [Path(s.removesuffix(":/clone:ro")) for s in cmd if s.endswith(":/clone:ro")]
        assert (clone / "archive.sqlite").read_bytes() == b"sealed"
        assert not (clone / "archive.sqlite").samefile(state / "archive.sqlite")
        calls.append(path)
        folder = path / "result"
        task = json.loads((folder / "task.json").read_text())
        host.write_json(
            folder / "measurement.json",
            dict(
                task=host.digest(task),
                metrics=dict(population=dict(sampled=0), result=None),
            ),
        )
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host, "run_guest", emulate)
    plan = report.schedule("solver")
    result = host.run(state, root, plan)
    assert result["complete"] and result == host.run(state, root, plan)
    assert len(calls) == 1 and not (root / "workspace.json").exists()
    (state / "archive.sqlite").write_bytes(b"changed")
    with pytest.raises(ValueError, match="incompatible trial"):
        host.run(state, root, plan)
    assert len(calls) == 1


def test_solver_guest_uses_one_allowed_cpu_and_reports_denied_affinity(monkeypatch):
    from assessment.short import guest

    applied = []
    monkeypatch.setattr(guest.os, "sched_getaffinity", lambda pid: {18, 3, 25}, raising=False)
    monkeypatch.setattr(
        guest.os,
        "sched_setaffinity",
        lambda pid, mask: applied.append((pid, mask)),
        raising=False,
    )
    assert guest.solver_cpu() == 18
    assert applied == [(0, {18})]

    def denied(*args):
        raise PermissionError

    monkeypatch.setattr(guest.os, "sched_setaffinity", denied)
    assert guest.solver_cpu() is None


def test_combined_command_is_a_separate_application_only_screen():
    import runpy

    cli = runpy.run_path("scripts/benchmark-007.py")
    args = cli["parse"](["combined"])
    assert args.output == Path.home() / "oeis-007-combined"
    assert args.pages == 12000
    plan = report.schedule(args.mode)
    assert [a["variant"] for a in plan["arms"]] == list("AABEFHIIHFEBA")
    assert all(a["kind"] == "application" and a["coverage"] for a in plan["arms"])
    assert [
        (a["manager"], a["runtime"], a["split"]) for a in plan["arms"] if a["variant"] == "I"
    ] == [("rust", "pooled", [2, 12, 14])] * 2
    assert "FROM rocm" in host.recipe(Path("Dockerfile").read_text(), args.mode)
    assert "cvc5==" not in host.recipe(Path("Dockerfile").read_text(), args.mode)
    assert all(not a.get("coverage") for a in report.schedule("hip")["arms"])


def test_combined_controller_requires_device_before_copy(monkeypatch, tmp_path):
    monkeypatch.setattr(host, "git", lambda *a: "" if a[0] == "status" else "a" * 40)
    monkeypatch.setattr(host.hip, "device_available", lambda _: False)
    with pytest.raises(ValueError, match="HIP device unavailable"):
        host.run(tmp_path / "state", tmp_path / "results", report.schedule("combined"))
    assert not (tmp_path / "results").exists()
