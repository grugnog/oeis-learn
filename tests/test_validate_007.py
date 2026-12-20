import json
import subprocess
import sys
from pathlib import Path


def cli(*args):
    script = Path(__file__).parents[1] / "scripts" / "validate-007.py"
    return subprocess.run(
        [sys.executable, str(script), *args], capture_output=True, text=True, timeout=90
    )


def test_cpu_round_reopens_offline_and_reuses_all(tmp_path):
    job = tmp_path / "cpu"
    args = ("cpu", "--output", job)
    assert cli("bogus").returncode == 2
    assert cli("qualify", "--output", job).returncode == 2
    for i in range(2):
        p = cli(*args)
        assert p.returncode == 0, p.stderr
        assert len(list((job / "attempts").glob("*/[0-9]*/receipt.json"))) == 18
    report = tmp_path / "review"
    p = cli("review", job / "review.zip", "--output", report)
    assert p.returncode == 0, p.stderr
    summary = json.loads((report / "summary.json").read_text())
    assert summary["complete"] and not summary["adopt"]
    assert summary["comparisons"]["extra"]["status"] == "rejected"
    assert cli("review", job / "review.zip", "--output", report).returncode == 2


def test_replay_rejects_changed_choice_without_adoption(tmp_path, monkeypatch):
    from assessment import trial_workstation as controller
    from assessment.trial_review import reduce_rows

    plan = controller.schedule("cpu")

    def measure(a, path):
        candidate = a["role"] == "c"
        changed = candidate and a["contrast"] == "cached"
        return dict(ns=2 if candidate else 100, work=16, signature=("f" if changed else "a") * 64)

    rows = controller.execute(tmp_path, plan, "a" * 64, measure)
    report = reduce_rows(plan, rows, True)
    assert report["comparisons"]["cached"]["status"] == "rejected"
    assert not report["adopt"]
    for _ in range(2):
        assert controller.execute(tmp_path, plan, "a" * 64, measure) == rows


def test_exit_guidance_keeps_manual_stops_resumable(tmp_path, monkeypatch, capsys):
    import runpy

    from assessment import trial_workstation as t

    main = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "validate-007.py"))["main"]

    def stop(a, p):
        if a["role"] == "c":
            raise KeyboardInterrupt
        return dict(work=1, ns=2, signature="a" * 64)

    def rehearse(root, plan):
        t.execute(root, plan, "e" * 64, stop)

    monkeypatch.setattr(t, "rehearse", rehearse)
    args = ["cpu", "--output", str(tmp_path / "round")]
    assert main(args) == 130
    error = capsys.readouterr().err
    assert "last valid cached-0-r" in error and "resume with" in error
    assert main(args) == 130
    assert "resume with" in capsys.readouterr().err
    assert main(args) == 130
    captured = capsys.readouterr()
    assert "resume with" in captured.err and "hard limit" not in captured.out


def test_interrupted_initial_restart_writes_receipt(monkeypatch, tmp_path):
    import pytest

    from assessment import trial_replay
    from assessment import trial_workstation as t
    from assessment.trial_review import read

    def stop(folder):
        raise KeyboardInterrupt

    monkeypatch.setattr(trial_replay, "continuation", stop)
    with pytest.raises(KeyboardInterrupt):
        t.rehearse(tmp_path, t.schedule("cpu"))
    assert read(tmp_path / "review.zip")["reason"] == "interrupted"


def test_pending_cpu_resume_checks_continuation_receipt(tmp_path, monkeypatch):
    import pytest

    from assessment import trial_records as records, trial_replay as replay, trial_workstation as ws

    plan = ws.schedule("cpu")
    calls = []

    def verified(folder):
        calls.append(folder)
        return "f" * 64

    def interrupt(*a, **kw):
        raise KeyboardInterrupt

    monkeypatch.setattr(replay, "continuation", verified)
    monkeypatch.setattr(ws, "cpu_arm", lambda *_: dict(work=1, ns=10, signature="c" * 64))
    with monkeypatch.context() as m:
        m.setattr(records, "freeze", interrupt)
        with pytest.raises(KeyboardInterrupt):
            ws.rehearse(tmp_path, plan)
    receipt = tmp_path / "restart.json"
    original = receipt.read_bytes()
    assert json.loads((tmp_path / "manifest.json").read_bytes()) == {"pending": "cpu"}
    for bad in [b"arbitrary text", b'{"signature":"pass"}', original.replace(b"ffff", b"eeee")]:
        receipt.write_bytes(bad)
        with pytest.raises(ValueError, match="continuation"):
            ws.rehearse(tmp_path, plan)
    for field in ("controller", "fixture", "native"):
        stale = json.loads(original)
        del stale["checksum"]
        stale[field] = "d" * 64
        receipt.write_text(json.dumps(dict(stale, checksum=records.digest(stale))))
        with pytest.raises(ValueError, match="continuation"):
            ws.rehearse(tmp_path, plan)
    receipt.write_bytes(original)
    for _ in range(2):
        assert ws.rehearse(tmp_path, plan)
    assert len(calls) == 1
